"""V0.93 review 2 (privacy): wrong-viewer refusals of unbuy_card / track / track_undo must not reveal a card, a unit or an item of the other team."""
import json

from lcip.api import Api
from lcip.storage import Storage
from tests.invariants import view_as
from tests.test_cards import CC, api_buy
from tests.test_engine import CAT


def _blue_buys(tmp_path, card="thaad"):
    """An Api in Blue's buy step where Blue (CP 6) holds one bought card; returns (api, uid)."""
    api = api_buy(tmp_path)
    api.handoff("blue")
    assert api.action("buy_card", {"card": card})["ok"]
    return api, next(iter(api._game["cards"]))


def test_unbuy_probe_by_wrong_viewer_is_indistinguishable(tmp_path):
    """Red probing a real Blue uid and a made-up uid during Blue's buy step must get the same text (shape, not the uid)."""
    api, uid = _blue_buys(tmp_path)
    name = CC.cards[api._game["cards"][uid]["card"]]["name"]
    api.handoff("red")
    real = api.action("unbuy_card", {"card": uid})["error"]
    fake = api.action("unbuy_card", {"card": "c999"})["error"]
    assert real.replace(uid, "X") == fake.replace("c999", "X")        # the same refusal whether the card exists or not
    assert name not in real
    assert uid in api._game["cards"]                                   # and nothing was removed


def test_unbuy_probe_with_nobody_at_the_screen(tmp_path):
    """With nobody holding the screen a real and a made-up uid also read the same."""
    api, uid = _blue_buys(tmp_path)
    api.handoff(None)
    real = api.action("unbuy_card", {"card": uid})["error"]
    fake = api.action("unbuy_card", {"card": "c999"})["error"]
    assert real.replace(uid, "X") == fake.replace("c999", "X")


def test_track_refusals_do_not_distinguish_enemy_items(tmp_path):
    """Blue naming a Red sub / Red card marker gets the same text as a made-up item, and no name appears."""
    api = Api(CAT, Storage(tmp_path), CC)
    api.new_game("Situation 1")
    g = api._game
    red_sub = next((uid for uid, u in g["units"].items() if u["team"] == "red" and CAT.types[u["type"]]["category"] == "sub"), None)
    items = [f"unit:{red_sub}"] if red_sub else []
    api.handoff("blue")
    fake = api.action("track", {"item": "unit:red:Nope", "pos": "C07"})["error"]
    assert fake == "Unknown tracker item: unit:red:Nope"
    for item in items:
        got = api.action("track", {"item": item, "pos": "C07"})["error"]
        assert got == f"Unknown tracker item: {item}"
        assert api.action("track_undo", {"item": item})["error"] == f"Unknown tracker item: {item}"
    assert api.action("track_undo", {"item": "unit:red:Nope"})["error"] == "Unknown tracker item: unit:red:Nope"
    assert all(not h for t in api._game["trackers"].values() for h in t.values())


def test_tracker_and_shop_keys_stay_with_their_team(tmp_path):
    """The enemy and the nobody view get no tracker data, shop or owner-only card keys; the owner does."""
    api, uid = _blue_buys(tmp_path)
    blue, red, nobody = (view_as(api, v) for v in ("blue", "red", None))
    assert "shop" in blue and "shop_hidden" in blue
    for v in (red, nobody):
        assert "shop" not in v and "shop_hidden" not in v and "trackers" not in v and "summary" not in v
        assert not v["cards"] or all("bought_turn" not in c for c in v["cards"])
    assert set(red["tracker"]) <= {"red"} and nobody["tracker"] == {} and nobody["tracker_items"] == {}
    assert "trackers" not in json.dumps(red) and uid not in json.dumps(red["cards"])
    assert any("bought_turn" in c for c in blue["cards"])


def test_p3_excuses_own_unbought_card_with_same_name_as_hidden_enemy_card():
    """Full-run false alarm (2026-12-28): Red holds a hidden 'Offensive cyber'; Blue buys and removes its own 'Offensive cyber'.
    Blue's own private buy/unbuy events name it; that is no leak. The same text in Red's view still is."""
    from lcip.api import Api
    from tests.invariants import MemoryStorage, baseline_names, check_privacy, raw, view_as
    from tests.test_engine import CAT
    from lcip import cards as _cards
    cc = _cards.default_catalog()
    api = Api(CAT, MemoryStorage(), cc)
    raw(api, "new_game", "Situation 6")
    base = baseline_names(api, cc)
    _cards.umpire_card_edit(api._game, CAT, cc, {"what": "card_add", "team": "red", "card": "red_offensive_cyber", "host": None})
    raw(api, "handoff", "blue")
    raw(api, "action", "buy_card", {"card": "offensive_cyber"})
    uid = next(k for k, c in api._game["cards"].items() if c["card"] == "offensive_cyber")
    raw(api, "handoff", "blue")
    raw(api, "action", "unbuy_card", {"card": uid})
    for viewer in ("red", "blue", None):
        assert check_privacy(api._game, view_as(api, viewer), viewer, cc, base) == [], viewer
    # A real leak is still caught: a fresh game where Blue never bought it, and the name shows in Blue's view.
    api2 = Api(CAT, MemoryStorage(), cc)
    raw(api2, "new_game", "Situation 6")
    _cards.umpire_card_edit(api2._game, CAT, cc, {"what": "card_add", "team": "red", "card": "red_offensive_cyber", "host": None})
    leaked = view_as(api2, "blue")
    leaked["log"] = list(leaked["log"]) + [{"turn": 1, "tf": "", "title": "x", "events": [{"kind": "info", "text": "Red holds Offensive cyber"}]}]
    assert any("P3 hidden card name 'offensive cyber'" in b for b in check_privacy(api2._game, leaked, "blue", cc, base))
