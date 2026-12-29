"""V0.93 acceptance tests, written from docs/v0.93/spec.md (and decisions.md) alone, by the independent test author.

One test per numbered acceptance test of updates 1-11 (test_u{update}_{n}_...), plus a few edge cases the spec implies
(test_u{n}_extra_...). Where the spec contradicts the data, the test follows the data and the stated rule; every such
place is noted in a comment and in docs/v0.93/acceptance-notes.md.
"""
import copy
import json

import pytest

from lcip import cards, engine
from lcip.api import Api
from lcip.engine import RuleError
from tests.invariants import MemoryStorage, api_before, api_refusal_clean, canon, raw, view_as
from tests.test_card_pairs import api_mem, lrs, rich
from tests.test_cards import CC, acting_red, advance, blob, commit, give, texts, use
from tests.test_cards_stage4 import DET, big_game4, hit, reveal
from tests.test_engine import CAT, PER_TF, Dice, end_buying, game
from tests.test_red_cards import DELTA_ADA, Rolls, red_game, red_game2, red_play
from tests.test_red_cards import next_turn as red_next_turn
from tests.test_stage7 import assault, buy, buy_game, combo_game, shoot, to_turn3


# ---------------------------------------------------------------- helpers

def name_of(card_id):
    return CC.cards[card_id]["name"]


def refused(g, fn, text):
    """fn() must raise the refusal with exactly `text`, and leave the state exactly as it was."""
    before = canon(g)
    with pytest.raises(RuleError) as e:
        fn()
    assert str(e.value) == text
    assert canon(g) == before, "a refusal changed the state"


def refused_like(g, fn, pattern):
    """As refused(), for the places where the spec says 'the existing text' without quoting it."""
    before = canon(g)
    with pytest.raises(RuleError, match=pattern):
        fn()
    assert canon(g) == before, "a refusal changed the state"


def buy_game_ada(blue_cp=50, red_cp=10):
    """buy_game() plus a Blue air defense unit (1:1 Delta), so THAAD and PATRIOT have a carrier (update 9's carry check),
    and some Red CP so Red gets a buy step of its own."""
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 10, "red_wins_at": -10},
          "command_points": {"start": {"blue": blue_cp, "red": red_cp}, "grants": []},
          "task_forces": [{"name": "TF Miami", "team": "blue",
                           "units": ["blue:1 Alpha", "blue:DDG-56", "blue:1:1 Charlie", "blue:1:1 Delta"]},
                          {"name": "TF Beijing", "team": "red", "units": ["red:1 Fox", "red:T-54-573"]}]}
    g = engine.new_game(CAT, sc, "t", cc=CC)
    assert g["phase"] == "buy" and g["buy_team"] == "blue"
    return g


def new_uid(g, before):
    """The uid of the one card created since `before` (a set of uids)."""
    (uid,) = set(g["cards"]) - set(before)
    return uid


def api_buy_mem():
    """Situation 1 (CP 6/6) on an Api with a memory storage, in Blue's turn-1 buy step, Blue at the screen."""
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 1")
    raw(api, "handoff", "blue")
    assert api._game["phase"] == "buy" and api._game["buy_team"] == "blue"
    return api


def api_on(g):
    """An Api (memory storage) that plays the given engine game."""
    api = Api(CAT, MemoryStorage(), CC)
    api._game = g
    api._undo = []
    api._viewer = None
    api._umpire = False
    return api


def card_entries(view, uid=None, owner=None):
    out = []
    for c in view["cards"]:
        if uid is not None and c.get("uid") == uid:
            out.append(c)
        elif owner is not None and c.get("owner") == owner:
            out.append(c)
    return out


OWNER_ONLY = ("options_off", "intercept_rolls_left", "bought_turn", "legacy_attach")


def zero_supply(g, uid):
    u = g["units"][uid]
    u["supply"] = {k: 0 for k in u["supply"]}


def responder_allowed(u, w, prof):
    """cards.responder_allowed(cat, u, w, prof). The spec does not say whether w is the weapon dict or its key:
    try the dict first, then the key."""
    try:
        return cards.responder_allowed(CAT, u, w, prof)
    except (TypeError, AttributeError, KeyError):
        return cards.responder_allowed(CAT, u, w["key"], prof)


SAT_TEXT = "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept {}"
CAP = "Combat air patrols"  # name of both cap and red_cap


# ---------------------------------------------------------------- common changes

def test_common_extra_new_keys_and_migration():
    g = buy_game_ada()
    assert g["trackers"] == {"blue": {}, "red": {}}
    assert all(u["fired_turn"] is None and u["defended_turn"] is None for u in g["units"].values())
    buy(g, "osint")
    c = next(iter(g["cards"].values()))
    assert c["legacy_attach"] is False and c["bought_turn"] == 1
    old = json.loads(json.dumps(g))
    old.pop("trackers")
    for u in old["units"].values():
        u.pop("fired_turn")
        u.pop("defended_turn")
    for c in old["cards"].values():
        c.pop("legacy_attach")
    engine.migrate(old)
    assert old["trackers"] == {"blue": {}, "red": {}}
    assert all(u["fired_turn"] is None and u["defended_turn"] is None for u in old["units"].values())


# ---------------------------------------------------------------- update 1: remove a card from the cart

def test_u1_1_unbuy_restores_cp_and_private_event():
    # Spec: buy_game(). buy_game has no Blue air defense unit, so under update 9 THAAD can't be bought there at all
    # ("no Blue unit can carry it"); buy_game_ada adds 1:1 Delta. See the notes.
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "thaad")
    uid = new_uid(g, before)
    assert g["command_points"]["blue"] == 50 - CC.cards["thaad"]["cost"]
    ev = cards.unbuy_card(g, CAT, CC, "blue", uid)
    assert g["command_points"]["blue"] == 50 and uid not in g["cards"]
    want = f"Blue removed THAAD from the cart: +{CC.cards['thaad']['cost']} CP (50 left)"
    assert want in texts(ev)
    e = next(e for e in ev if e["text"] == want)
    assert e.get("team") == "blue" and e.get("public") is None  # same visibility as the buy event


def test_u1_2_unbuy_attached_card_detaches():
    # Spec: gator on "blue:1 Alpha". GATOR radar attaches only to an air defense unit and gives no HP, so it can't go on
    # 1 Alpha (infantry). UGV (cost 1, ground, +2 HP and a persistent close modifier) tests what the spec asks.
    g = buy_game()
    alpha = g["units"]["blue:1 Alpha"]
    hp0, max0, mods0 = alpha["hp"], engine.max_hp(CAT, alpha), copy.deepcopy(g["modifiers"])
    before = set(g["cards"])
    buy(g, "ugv")
    uid = new_uid(g, before)
    cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha")
    assert engine.max_hp(CAT, alpha) == max0 + 2 and any(u["card"] == uid for u in g["card_uses"])
    assert g["modifiers"] != mods0
    cards.unbuy_card(g, CAT, CC, "blue", uid)
    alpha = g["units"]["blue:1 Alpha"]
    assert alpha["hp"] == hp0 and engine.max_hp(CAT, alpha) == max0
    assert not any(u["card"] == uid for u in g["card_uses"])
    assert g["modifiers"] == mods0 and uid not in json.dumps(g["modifiers"])
    assert g["command_points"]["blue"] == 50


def test_u1_3_unbuy_refused_outside_buy():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "osint")
    uid = new_uid(g, before)
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "engage"})
    refused(g, lambda: cards.unbuy_card(g, CAT, CC, "blue", uid), "Cards can only be removed from the cart while buying")


def test_u1_4_unbuy_refused_in_reds_buy_step():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "osint")
    uid = new_uid(g, before)
    engine.end_buy(g, CC)
    assert (g["phase"], g["buy_team"]) == ("buy", "red")
    refused(g, lambda: cards.unbuy_card(g, CAT, CC, "blue", uid), "It is Red's turn to buy")


def test_u1_5_unbuy_refused_for_given_card():
    g = buy_game_ada()
    uid = give(g, "blue", "osint")
    assert g["cards"][uid]["bought_turn"] is None
    refused(g, lambda: cards.unbuy_card(g, CAT, CC, "blue", uid), f"{name_of('osint')} was not bought in this buy step")


def test_u1_6_unbuy_refused_for_earlier_window():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "osint")
    uid = new_uid(g, before)
    end_buying(g)
    to_turn3(g)
    assert (g["turn"], g["phase"], g["buy_team"]) == (3, "buy", "blue") and uid in g["cards"]
    refused(g, lambda: cards.unbuy_card(g, CAT, CC, "blue", uid), f"{name_of('osint')} was not bought in this buy step")


def test_u1_7_api_unbuy_and_undo():
    # Spec: "in api_s1". api_s1 has the buy step finished already, so this uses Situation 1 in its buy step.
    api = api_buy_mem()
    g = api._game
    before = set(g["cards"])
    assert raw(api, "action", "buy_card", {"card": "thaad"})
    uid = new_uid(api._game, before)
    assert api._game["command_points"]["blue"] == 1
    raw(api, "handoff", "blue")
    r = api.action("unbuy_card", {"card": uid})
    assert r["ok"], r
    assert api._game["command_points"]["blue"] == 6 and uid not in api._game["cards"]
    raw(api, "handoff", "blue")
    assert api.undo()["ok"]
    assert uid in api._game["cards"] and api._game["command_points"]["blue"] == 1


def test_u1_8_api_red_viewer_refused_without_leak():
    api = api_buy_mem()
    before = set(api._game["cards"])
    raw(api, "action", "buy_card", {"card": "thaad"})
    uid = new_uid(api._game, before)
    raw(api, "handoff", "red")
    state = api_before(api)
    r = api.action("unbuy_card", {"card": uid})
    # Spec update 1: the card probe answers a uid of the other team's unrevealed card with "Unknown card: {uid}" (the same text as a
    # made-up uid), so a "Hand the screen to Blue first" here would leak that the uid exists. Arbitration: the test was wrong.
    assert not r["ok"] and r["error"] == f"Unknown card: {uid}"
    assert "THAAD" not in r["error"] and "thaad" not in r["error"]
    api_refusal_clean(api, state)


def test_u1_9_uid_not_reused():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "osint")
    first = new_uid(g, before)
    cards.unbuy_card(g, CAT, CC, "blue", first)
    buy(g, "osint")
    second = new_uid(g, before)
    assert second != first


def test_u1_extra_other_teams_uid_is_unknown_via_api():
    api = api_buy_mem()
    before = set(api._game["cards"])
    raw(api, "action", "buy_card", {"card": "osint"})
    blue_uid = new_uid(api._game, before)
    raw(api, "handoff", "blue")
    raw(api, "action", "end_buy", {})
    assert api._game["buy_team"] == "red"
    raw(api, "handoff", "red")
    state = api_before(api)
    r = api.action("unbuy_card", {"card": blue_uid})
    assert not r["ok"] and r["error"] == f"Unknown card: {blue_uid}"
    api_refusal_clean(api, state)
    g = api._game
    refused(g, lambda: cards.unbuy_card(g, CAT, CC, "red", blue_uid), f"Unknown card: {blue_uid}")


def test_u1_extra_enemy_sees_nothing_of_the_unbuy():
    api = api_buy_mem()
    before = set(api._game["cards"])
    raw(api, "action", "buy_card", {"card": "thaad"})
    uid = new_uid(api._game, before)
    red_before = view_as(api, "red")
    raw(api, "handoff", "blue")
    raw(api, "action", "unbuy_card", {"card": uid})
    for viewer in ("red", None):
        dump = json.dumps(view_as(api, viewer))
        assert "removed" not in dump and "THAAD" not in dump and "from the cart" not in dump
    red_after = view_as(api, "red")
    assert len(red_after["cards"]) == len(red_before["cards"]) and red_after["command_points"]["blue"] is None
    assert "Blue removed THAAD from the cart" in json.dumps(view_as(api, "blue"))


def test_u1_extra_hp_floor_on_unbuy():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "thaad")
    uid = new_uid(g, before)
    cards.attach_card(g, CAT, CC, uid, "blue:1:1 Delta")
    delta = g["units"]["blue:1:1 Delta"]
    assert (delta["hp"], engine.max_hp(CAT, delta)) == (3, 3)
    delta["hp"] = 1
    cards.unbuy_card(g, CAT, CC, "blue", uid)
    delta = g["units"]["blue:1:1 Delta"]
    assert delta["hp"] == 1 and engine.max_hp(CAT, delta) == 2  # current HP minus the bonus, never below 1


# ---------------------------------------------------------------- update 2: hide unaffordable cards

BLUE_IDS = {i for i, d in CC.cards.items() if d["team"] == "blue"}


def test_u2_1_shop_lists_affordable_only():
    # Spec: "api_s1 (Blue CP 6)"; the shop only exists in the buy step, so this is Situation 1 in its buy step.
    api = api_buy_mem()
    v = raw(api, "game")
    cp = api._game["command_points"]["blue"]
    assert cp == 6
    shop = v["shop"]
    assert all(CC.cards[i]["cost"] <= cp for i, where in shop.items() if where is None)
    assert set(shop) == {i for i in BLUE_IDS if CC.cards[i]["cost"] <= cp}
    assert v["shop_hidden"] == sum(1 for i in BLUE_IDS if CC.cards[i]["cost"] > cp)  # 0 with the current data (max cost 5)


def test_u2_2_shop_after_thaad():
    api = api_buy_mem()
    raw(api, "action", "buy_card", {"card": "thaad"})
    raw(api, "handoff", "blue")
    v = raw(api, "game")
    assert api._game["command_points"]["blue"] == 1
    cost1 = {i for i in BLUE_IDS if CC.cards[i]["cost"] == 1}
    assert len(cost1) == 13  # matches the spec's "13 Blue cost-1 ids"
    assert set(v["shop"]) == cost1 | {"thaad"}
    assert v["shop"]["thaad"] == "in hand" and all(v["shop"][i] is None for i in cost1)
    hidden = sum(1 for i in BLUE_IDS if i != "thaad" and CC.cards[i]["cost"] > 1)
    assert hidden == 77  # matches the spec
    assert v["shop_hidden"] == hidden


def test_u2_3_enemy_has_no_shop_keys():
    api = api_buy_mem()
    for viewer in ("red", None):
        v = view_as(api, viewer)
        assert "shop" not in v and "shop_hidden" not in v


def test_u2_4_shop_back_after_unbuy():
    api = api_buy_mem()
    first = set(raw(api, "game")["shop"])
    before = set(api._game["cards"])
    raw(api, "action", "buy_card", {"card": "thaad"})
    uid = new_uid(api._game, before)
    raw(api, "handoff", "blue")
    raw(api, "action", "unbuy_card", {"card": uid})
    raw(api, "handoff", "blue")
    v = raw(api, "game")
    assert set(v["shop"]) == first and v["shop_hidden"] == 0


def test_u2_extra_cp_zero_and_umpire_view():
    api = api_buy_mem()
    raw(api, "action", "buy_card", {"card": "prsm"})
    raw(api, "handoff", "blue")
    raw(api, "action", "buy_card", {"card": "thaad"})
    assert api._game["command_points"]["blue"] == 0
    raw(api, "handoff", "blue")
    v = raw(api, "game")
    assert set(v["shop"]) == {"prsm", "thaad"} and all(w is not None for w in v["shop"].values())
    assert v["shop_hidden"] == len(BLUE_IDS) - 2
    api._umpire = True
    u = raw(api, "game")
    assert u["shop"] == v["shop"] and u["shop_hidden"] == v["shop_hidden"]
    api._umpire = False
    raw(api, "handoff", "blue")
    raw(api, "action", "attach_card", {"card": next(k for k, c in api._game["cards"].items() if c["card"] == "thaad"),
                                       "unit": "blue:1:1 Delta"})
    # Spec update 9: end_buy refuses while a bought attach card is loose, so PRSM (rocket units only) goes on the Charlie too.
    raw(api, "action", "attach_card", {"card": next(k for k, c in api._game["cards"].items() if c["card"] == "prsm"),
                                       "unit": "blue:1:1 Charlie"})
    raw(api, "handoff", "blue")
    raw(api, "action", "end_buy", {})
    v = view_as(api, "blue")
    assert "shop" not in v and "shop_hidden" not in v


# ---------------------------------------------------------------- update 3: end-of-turn out-of-supply check

def test_u3_1_unit_can_fire():
    g = big_game4()
    alpha = g["units"]["blue:1 Alpha"]
    assert engine.unit_can_fire(CAT, alpha) is True
    alpha["supply"]["s1"] = alpha["supply"]["s2"] = 0
    assert engine.unit_can_fire(CAT, alpha) is False
    sub = g["units"]["blue:Virginia"]
    zero_supply(g, "blue:Virginia")
    assert engine.unit_can_fire(CAT, sub) is True                          # unlimited torpedoes
    delta = g["units"]["blue:1:1 Delta"]
    delta["supply"]["s1"] = 0                                              # ada_long empty, ada_close is unlimited
    assert engine.unit_can_fire(CAT, delta) is True                        # amended: ADA counts
    zero_supply(g, "red:T-55-102")                                         # every slot finite (lrs, ada1, ada2)
    assert engine.unit_can_fire(CAT, g["units"]["red:T-55-102"]) is False
    zero_supply(g, "red:T-76-201")                                         # its intercept is unlimited
    assert engine.unit_can_fire(CAT, g["units"]["red:T-76-201"]) is True
    # a weapon given by an attached card counts too
    zero_supply(g, "blue:DDG-56")
    assert engine.unit_can_fire(CAT, g["units"]["blue:DDG-56"]) is False
    give(g, "blue", "unmanned_boats", "blue:DDG-56")
    assert engine.unit_can_fire(CAT, g["units"]["blue:DDG-56"]) is True


def test_u3_2_red_out_of_supply_blue_wins():
    g = game(["1 Alpha"], ["1 Fox"])
    zero_supply(g, "red:1 Fox")
    assert engine.team_out_of_supply(g, CAT, "red") and not engine.team_out_of_supply(g, CAT, "blue")
    ev = advance(g)
    assert (g["winner"], g["win_reason"]) == ("blue", "supply")
    assert "Red is out of supply: Blue team has won, GG" in texts(ev)
    sm = engine.game_summary(g, CC)
    assert sm["banner"] == "Blue team has won, GG" and sm["reason_text"] == "Red is out of supply"


def test_u3_3_both_out_is_a_tie():
    g = game(["1 Alpha"], ["1 Fox"])
    zero_supply(g, "red:1 Fox")
    zero_supply(g, "blue:1 Alpha")
    ev = advance(g)
    assert (g["winner"], g["win_reason"]) == ("tie", "supply")
    assert "Both teams are out of supply: the game is a tie" in texts(ev)
    sm = engine.game_summary(g, CC)
    assert sm["banner"] == "The game is a tie" and sm["reason_text"] == "Both teams are out of supply"


def test_u3_4_logistics_left_keeps_red_in():
    g = game(["1 Alpha"], ["1 Fox", "1 Lima"])
    zero_supply(g, "red:1 Fox")
    assert g["units"]["red:1 Lima"]["supply"]["s1"] >= 1
    assert not engine.team_out_of_supply(g, CAT, "red")
    advance(g)
    assert g["winner"] is None and g["turn"] == 2


def test_u3_5_no_check_mid_turn():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"])              # Miami, Beijing, SF
    zero_supply(g, "red:1 Fox")
    engine.end_turn(g)
    assert g["winner"] is None and g["turn"] == 1
    engine.end_turn(g)
    assert g["winner"] is None and g["turn"] == 1
    engine.end_turn(g)                                                 # the rollover
    assert g["winner"] == "blue" and g["win_reason"] == "supply"


def test_u3_6_api_tie_refusal_and_undo():
    g = game(["1 Alpha"], ["1 Fox"])
    zero_supply(g, "red:1 Fox")
    zero_supply(g, "blue:1 Alpha")
    api = api_on(g)
    raw(api, "handoff", "blue")
    raw(api, "action", "end_turn", {})
    raw(api, "handoff", "red")
    raw(api, "action", "end_turn", {})
    assert api._game["winner"] == "tie"
    # Spec: action("move_unit", ...). The Api kind for a move is "move"; the game-over check comes first either way.
    for kind in ("move", "move_unit"):
        r = api.action(kind, {"unit": "blue:1 Alpha"})
        assert not r["ok"] and r["error"] == "The game is over: it is a tie"
    raw(api, "handoff", "red")
    assert api.undo()["ok"]
    assert api._game["winner"] is None and api._game["turn"] == 1


def test_u3_7_ap_zero_never_ends_the_game():
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    for tf in g["task_forces"]:
        tf["ap"] = 0
    advance(g)
    assert g["winner"] is None and g["turn"] == 2


def test_u3_extra_influence_beats_supply():
    g = game(["1 Alpha"], ["1 Fox"])
    zero_supply(g, "red:1 Fox")
    g["influence"] = -10                                               # Red's influence win, Red also out of supply
    advance(g)
    assert (g["winner"], g["win_reason"]) == ("red", "influence")


def test_u3_extra_subs_and_sof_never_out():
    g = game(["Virginia"], ["1 Fox"])
    zero_supply(g, "blue:Virginia")
    assert not engine.team_out_of_supply(g, CAT, "blue")
    h = game(["1 Alpha"], ["1 Fox"])
    use(h, give(h, "blue", "marsoc_halo"), {})
    zero_supply(h, "blue:1 Alpha")
    assert not engine.team_out_of_supply(h, CAT, "blue")


# ---------------------------------------------------------------- update 4: space satellites

def red_sat():
    g = red_game()
    uid = give(g, "red", "red_space_satellites")
    use(g, uid, {}, Rolls())
    assert g["pending"]["kind"] == "card"
    return g, uid


def test_u4_1_delta_ada_refused_vs_red_satellites():
    g, _ = red_sat()
    refused(g, lambda: commit(g, {"detect": DELTA_ADA}, Rolls()), SAT_TEXT.format(name_of("red_space_satellites")))
    assert g["pending"]["kind"] == "card"


def test_u4_2_ddgx_intercept_accepted():
    g, uid = red_sat()
    ev = commit(g, {"detect": {"unit": "blue:DDGX-101", "weapon": "intercept"}}, Rolls(5, 14))
    assert "detect roll 5 ≤ 5" in blob(ev) and "intercept roll 14 ≤ 14" in blob(ev) and "intercepted" in blob(ev)


def test_u4_3_ddg_aegis_accepted():
    g, _ = red_sat()
    ev = commit(g, {"detect": {"unit": "blue:DDG-56", "weapon": "aegis"}}, Rolls(5, 1))
    assert "detect roll 5 ≤ 5" in blob(ev) and "intercepted" in blob(ev)


def test_u4_4_patriot_accepted_at_14():
    g = red_game()
    give(g, "blue", "patriot", "blue:1:1 Delta")
    uid = give(g, "red", "red_space_satellites")
    use(g, uid, {}, Rolls())
    ev = commit(g, {"detect": {"unit": "blue:1:1 Delta", "weapon": "patriot"}}, Rolls(5, 14))
    assert "intercept roll 14 ≤ 14" in blob(ev) and "intercepted" in blob(ev)   # 14, not the BMD roll of 12


def blue_sat():
    g = rich()
    uid = give(g, "blue", "space_satellites")
    use(g, uid, {}, Rolls())
    assert g["pending"]["kind"] == "card"
    return g, uid


def test_u4_5_red_responders_vs_blue_satellites():
    # Spec: "red:1:1 Kilo" `red_ada`. red_ada is the unit type; the Kilo's weapon key is "intercept".
    g, _ = blue_sat()
    refused(g, lambda: commit(g, {"detect": {"unit": "red:1:1 Kilo", "weapon": "intercept"}}, Rolls()),
            SAT_TEXT.format(name_of("space_satellites")))
    for w in ("ada1", "ada2"):
        g, _ = blue_sat()
        ev = commit(g, {"detect": {"unit": "red:T-55-102", "weapon": w}}, Rolls(5, 1))
        assert "detect roll 5 ≤ 5" in blob(ev) and "intercepted" in blob(ev), w


def test_u4_6_pool_row_refused_vs_red_satellites():
    g, _ = red_sat()
    refused(g, lambda: commit(g, {"intercepts": [{"unit": "blue:1:1 Delta", "weapon": "ada_long", "attempts": 1}]}, Rolls()),
            SAT_TEXT.format(name_of("red_space_satellites")))


def test_u4_7_responder_allowed_without_only():
    g = red_game()
    delta = g["units"]["blue:1:1 Delta"]
    w = engine.weapon(CAT, delta, "ada_long")
    assert responder_allowed(delta, w, CC.cards["red_cap"]["detection"]) is True
    assert responder_allowed(delta, w, CC.cards["red_space_satellites"]["detection"]) is False
    ddgx = g["units"]["blue:DDGX-101"]
    assert responder_allowed(ddgx, engine.weapon(CAT, ddgx, "intercept"), CC.cards["red_space_satellites"]["detection"]) is True


def test_u4_extra_data_profiles_and_text():
    only = {"unit_types": ["blue_ship2", "red_ship2"], "weapons": ["aegis"], "bmd": True}
    line = "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept this card."
    for cid in ("space_satellites", "red_space_satellites"):
        assert CC.cards[cid]["detection"]["only"] == only
        assert line in CC.cards[cid]["text"]


def test_u4_extra_card_row_refused_vs_satellites():
    g = red_game()
    cap = give(g, "blue", "cap")
    use(g, give(g, "red", "red_space_satellites"), {}, Rolls())
    # Update 4 says a CAP row against a satellite gets the satellite text; update 7's own refusal 2 ("can only intercept
    # enemy aviation card strikes") would also fit, as satellites are not aviation. The spec does not order the two: accept either.
    sat = SAT_TEXT.format(name_of("red_space_satellites"))
    refused_like(g, lambda: commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls()),
                 f"^({sat}|{CAP} can only intercept enemy aviation card strikes)$")


# ---------------------------------------------------------------- update 5: options_off for aviation nullify

NO_TARGET = "No revealed enemy aviation card to nullify"


def test_u5_1_cap_option0_off_without_target():
    g = rich()
    cap = give(g, "blue", "cap")
    assert cards.options_off(g, CC, g["cards"][cap]) == [0]
    refused(g, lambda: use(g, cap, {"option": 0}, Rolls()), NO_TARGET)


def test_u5_2_unrevealed_target_does_not_count():
    g = rich()
    cap = give(g, "blue", "cap")
    give(g, "red", "b52")                                              # the umpire add takes any card id for either team, as in stage 4
    refused(g, lambda: use(g, cap, {"option": 0}, Rolls()), NO_TARGET)
    assert cards.options_off(g, CC, g["cards"][cap]) == [0]


def test_u5_3_revealed_target_turns_option_on():
    g = rich()
    cap = give(g, "blue", "cap")
    bomber = give(g, "red", "b52")
    reveal(g, bomber)
    assert cards.options_off(g, CC, g["cards"][cap]) == []
    use(g, cap, {"option": 0, "cards": [bomber]}, Rolls())
    if g["pending"] and g["pending"]["kind"] == "card":
        commit(g, {}, Rolls(12))
    assert g["cards"][bomber]["nullified_until"] == "permanent"


def test_u5_4_unmanned_only_stays_off_for_blue_cap():
    g = rich()
    cap = give(g, "blue", "cap")
    reveal(g, give(g, "red", "red_gj11"))
    assert cards.options_off(g, CC, g["cards"][cap]) == [0]
    refused(g, lambda: use(g, cap, {"option": 0}, Rolls()), NO_TARGET)


def test_u5_5_valkyrie_option1_off():
    g = rich()
    valk = give(g, "blue", "valkyrie")
    assert cards.options_off(g, CC, g["cards"][valk]) == [1]
    refused(g, lambda: use(g, valk, {"option": 1}, Rolls()), NO_TARGET)
    use(g, valk, {"option": 0}, Rolls())                              # option 0 is not affected
    assert g["cards"][valk]["status"] == "used"


def test_u5_6_enemy_view_has_no_options_off():
    api = api_mem()
    g = api._game
    cap = give(g, "blue", "cap")
    reveal(g, cap)
    blue = card_entries(view_as(api, "blue"), uid=cap)
    assert blue and blue[0]["options_off"] == [0]
    red = card_entries(view_as(api, "red"), uid=cap) or card_entries(view_as(api, "red"), owner="blue")
    assert red, "the revealed Blue card should be in Red's view"
    assert all("options_off" not in c for c in red)


def test_u5_extra_f22_and_red_cap_scope():
    g = rich()
    f22 = give(g, "blue", "f22")
    assert cards.options_off(g, CC, g["cards"][f22]) == [0]
    rc = give(g, "red", "red_cap")
    assert cards.options_off(g, CC, g["cards"][rc]) == [0]
    reveal(g, give(g, "blue", "vbat"))                                 # Red CAP has no unmanned exclusion
    assert cards.options_off(g, CC, g["cards"][rc]) == []
    assert cards.options_off(g, CC, g["cards"][f22]) == [0]            # F-22 skips unmanned cards


def test_u5_extra_owner_only_keys_absent_for_enemy():
    api = api_mem()
    g = api._game
    uids = [give(g, "blue", "cap"), give(g, "blue", "osint")]
    g["cards"][uids[1]]["bought_turn"] = 1
    reveal(g, *uids)
    for viewer in ("red", None):
        v = view_as(api, viewer)
        for c in v["cards"]:
            if c.get("owner") != viewer:
                assert not set(OWNER_ONLY) & set(c), (viewer, c)
    own = card_entries(view_as(api, "blue"), uid=uids[0])[0]
    assert {"options_off", "bought_turn", "legacy_attach"} <= set(own)


# ---------------------------------------------------------------- update 6: ADA supply after detection

def red_cap_use(g):
    cap = give(g, "red", "red_cap")
    use(g, cap, {"option": 2}, Rolls())                                # option 2 (reveal a naval hex) is never off
    assert g["pending"]["kind"] == "card"
    return cap


def test_u6_1_detection_miss_is_free():
    g = red_game()
    red_cap_use(g)
    ev = commit(g, {"detect": DELTA_ADA}, Rolls(6))
    assert "not detected" in blob(ev)
    assert g["units"]["blue:1:1 Delta"]["supply"]["s1"] == 10


@pytest.mark.parametrize("intercept_roll", [1, 20])
def test_u6_2_detection_hit_spends_one(intercept_roll):
    g = red_game()
    red_cap_use(g)
    commit(g, {"detect": DELTA_ADA}, Rolls(5, intercept_roll))
    assert g["units"]["blue:1:1 Delta"]["supply"]["s1"] == 9


def test_u6_3_empty_slot_refused_at_declaration():
    g = red_game()
    red_cap_use(g)
    g["units"]["blue:1:1 Delta"]["supply"]["s1"] = 0
    refused_like(g, lambda: commit(g, {"detect": DELTA_ADA}, Rolls()), r"supply")
    assert g["pending"]["kind"] == "card"


def test_u6_extra_unlimited_responder_spends_nothing():
    g = red_game()
    red_cap_use(g)
    commit(g, {"detect": {"unit": "blue:1:1 Delta", "weapon": "ada_close"}}, Rolls(5, 1))
    assert g["units"]["blue:1:1 Delta"]["supply"] == {"s1": 10}


# ---------------------------------------------------------------- update 7: CAP as an interceptor

def red_strike(g, target=None):
    """Red plays a fresh H-6K strike on a living Blue infantry unit. The default target is the first living one of the four Alphas,
    because a strike that hits kills a 2-HP unit and the next strike in the same test would then name a destroyed target."""
    target = target or next(u for u in ("blue:1 Alpha", "blue:2 Alpha", "blue:3 Alpha", "blue:4 Alpha") if engine.is_alive(g["units"][u]))
    use(g, give(g, "red", "red_h6k_strike"), {"targets": [hit(target, 4)]}, Rolls())
    assert g["pending"]["kind"] == "card"


def rolls_left(g, cap):
    return cards.card_view(g, CC, g["cards"][cap], "blue")["intercept_rolls_left"]


def test_u7_1_cap_intercepts_aviation_strike():
    g = red_game()
    cap = give(g, "blue", "cap")
    assert g["cards"][cap]["revealed"] is False and rolls_left(g, cap) == 2
    red_strike(g)
    ev = commit(g, {"intercepts": [{"card": cap, "attempts": 2}]}, Rolls(5, 12, 5, 13))
    assert "≤12" in blob(ev) and blob(ev).count("INTERCEPTED") == 1
    assert g["cards"][cap]["revealed"] is True and rolls_left(g, cap) == 0
    assert g["cards"][cap]["status"] == "ready" and g["cards"][cap]["hp"] == CC.cards["cap"]["hp"]   # no HP or status change


def test_u7_2_budget_split_across_strikes():
    g = red_game()
    cap = give(g, "blue", "cap")
    red_strike(g)
    commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls(5, 20))
    assert rolls_left(g, cap) == 1
    red_strike(g)
    commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls(5, 20))
    assert rolls_left(g, cap) == 0
    red_strike(g)
    refused(g, lambda: commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls()), f"{CAP} has only 0 intercept roll(s) left")
    commit(g, {}, Rolls())
    h = red_game()
    cap = give(h, "blue", "cap")
    red_strike(h)
    commit(h, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls(5, 20))
    red_strike(h)
    refused(h, lambda: commit(h, {"intercepts": [{"card": cap, "attempts": 2}]}, Rolls()), f"{CAP} has only 1 intercept roll(s) left")


def test_u7_3_three_attempts_refused():
    g = red_game()
    cap = give(g, "blue", "cap")
    red_strike(g)
    refused(g, lambda: commit(g, {"intercepts": [{"card": cap, "attempts": 3}]}, Rolls()), f"{CAP} has only 2 intercept roll(s) left")


def test_u7_4_cap_refused_vs_unit_lrs():
    g = red_game()
    cap = give(g, "blue", "cap")
    refused(g, lambda: lrs(g, "red:T-55-102", "lrs", "blue:DDG-56", 1, [{"card": cap, "attempts": 1}], Rolls()),
            f"{CAP} can only intercept enemy aviation card strikes")


def test_u7_5_nullified_cap_refused():
    g = red_game()
    cap = give(g, "blue", "cap")
    cards.nullify_card(g, CC, g["cards"][cap], "turn")
    red_strike(g)
    refused(g, lambda: commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls()), f"{CAP} has only 0 intercept roll(s) left")


def test_u7_6_aewc_raises_cap_rating():
    g = rich()
    cap = give(g, "blue", "cap")
    use(g, give(g, "blue", "aewc"))
    commit(g, {}, Dice())
    acting_red(g)
    red_strike(g)
    ev = commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Rolls(5, 15))
    assert "(intercepts on ≤15 (base 12, Airborne early warning and control +3)" in blob(ev)


def test_u7_7_budget_resets_next_turn():
    g = red_game()
    cap = give(g, "blue", "cap")
    red_strike(g)
    commit(g, {"intercepts": [{"card": cap, "attempts": 2}]}, Rolls(5, 20, 5, 20))
    assert rolls_left(g, cap) == 0
    red_next_turn(g)
    assert rolls_left(g, cap) == 2
    red_strike(g)
    commit(g, {"intercepts": [{"card": cap, "attempts": 2}]}, Rolls(5, 20, 5, 20))
    assert rolls_left(g, cap) == 0


def test_u7_extra_data_and_privacy():
    for cid in ("cap", "red_cap"):
        assert CC.cards[cid]["cap_intercept"] == {"attempts": 2, "roll": 12, "vs_tags": ["aviation"]}
        assert "Can intercept enemy aviation card strikes: up to 2 rolls at 12 per turn." in CC.cards[cid]["text"]
    api = api_mem()
    g = api._game
    cap = give(g, "blue", "cap")
    reveal(g, cap)
    assert card_entries(view_as(api, "blue"), uid=cap)[0]["intercept_rolls_left"] == 2
    for c in card_entries(view_as(api, "red"), uid=cap) + card_entries(view_as(api, "red"), owner="blue"):
        assert "intercept_rolls_left" not in c and "cap_rolls_used" not in c and "cap_rolls_turn" not in c


def test_u7_extra_pending_incoming_has_tags():
    g = red_game()
    red_strike(g)
    assert "aviation" in cards.pending_card_incoming(g, CC)["tags"]


# ---------------------------------------------------------------- update 8: fired and defended marks

T55_SHOT = {"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:DDG-56", "shots": 1}


def t55_fired():
    g = red_game()
    engine.long_range_strike(g, CAT, [T55_SHOT], [], Rolls())
    assert g["units"]["red:T-55-103"]["fired_turn"] == g["turn"]
    return g


def test_u8_1_fired_once_per_turn():
    g = t55_fired()
    refused(g, lambda: engine.declare_lrs(g, CAT, [T55_SHOT]), "T-55-103 has already fired this turn")
    red_next_turn(g)
    engine.declare_lrs(g, CAT, [T55_SHOT])
    assert g["pending"]["kind"] == "lrs"


def b52_strike(g):
    uid = give(g, "blue", "b52")
    use(g, uid, {"targets": [hit("red:1 Fox", 4)]}, Rolls())
    assert g["pending"]["kind"] == "card"
    return uid


def test_u8_2_defended_once_per_turn():
    g = rich()
    b52_strike(g)
    commit(g, {"detect": DET}, Rolls(9, 1))
    assert g["units"]["red:T-55-102"]["defended_turn"] == g["turn"]
    b52_strike(g)
    for w in ("ada1", "ada2"):
        refused(g, lambda: commit(g, {"detect": {"unit": "red:T-55-102", "weapon": w}}, Rolls()),
                "T-55-102 has already defended this turn")
    assert g["pending"]["kind"] == "card"


def test_u8_3_one_attack_lrs_and_assault_same_unit():
    g = combo_game()
    engine.declare_attack(g, CAT, [shoot("1 Alpha", "T-54-573", 1)], [assault("1 Fox", ("1 Alpha", 1))])
    engine.commit_defense(g, CAT, {}, Dice(20, 20))
    assert g["units"]["blue:1 Alpha"]["fired_turn"] == g["turn"]


def test_u8_4_zero_shot_row_for_fired_unit():
    g = combo_game()
    engine.long_range_strike(g, CAT, [shoot("DDG-56", "T-54-573", 1)], [], Dice(20))
    engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 0), shoot("DDGX-101", "T-54-573", 1)], [])
    assert [a["shooter"] for a in g["pending"]["attacks"]] == ["blue:DDGX-101"]


def test_u8_5_sof_fixed_return_fire_exempt():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox"])
    use(g, give(g, "blue", "marsoc_halo"), {})
    acting_red(g)
    for attacker in ("red:1 Fox", "red:2 Fox"):
        engine.close_combat(g, CAT, [{"unit": attacker, "shots": 1}], {"unit": "blue:MARSOC HALO", "shots": 2}, Rolls())
    assert g["units"]["blue:MARSOC HALO"]["defended_turn"] is None and g["units"]["blue:MARSOC HALO"]["hp"] == 1


def test_u8_6_cancel_sets_no_mark():
    g = combo_game()
    engine.declare_lrs(g, CAT, [shoot("DDG-56", "T-54-573", 1)])
    engine.cancel_pending(g)
    assert g["units"]["blue:DDG-56"]["fired_turn"] is None
    engine.declare_lrs(g, CAT, [shoot("DDG-56", "T-54-573", 1)])          # not refused


def test_u8_7_view_shows_fired_for_both_teams():
    g = t55_fired()
    api = api_on(g)
    for viewer in ("blue", "red", None):
        units = view_as(api, viewer)["units"]
        assert units["red:T-55-103"]["fired_this_turn"] is True, viewer
        assert units["red:T-55-102"]["fired_this_turn"] is False and units["red:T-55-102"]["defended_this_turn"] is False


def test_u8_extra_refused_at_attack_declaration():
    g = combo_game()
    engine.long_range_strike(g, CAT, [shoot("DDG-56", "T-54-573", 1)], [], Dice(20))
    refused(g, lambda: engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 1)], []), "DDG-56 has already fired this turn")
    engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 0}, Dice(20))
    refused(g, lambda: engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Delta"),
            "1 Alpha has already fired this turn")


def test_u8_extra_intercept_pool_marks_and_refuses():
    g = combo_game()
    engine.long_range_strike(g, CAT, [shoot("DDG-56", "T-54-573", 1)], [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 1}],
                             Dice(1, 20))
    assert g["units"]["red:T-54-573"]["defended_turn"] == g["turn"]
    engine.declare_lrs(g, CAT, [shoot("DDGX-101", "T-54-573", 1)])
    refused(g, lambda: engine.commit_defense(g, CAT, {"intercepts": [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 1}]}, Dice()),
            "T-54-573 has already defended this turn")


def test_u8_extra_undo_restores_marks():
    api = api_mem()
    raw(api, "handoff", "blue")
    raw(api, "action", "declare_attack", {"attacks": [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 1}],
                                          "assaults": []})
    raw(api, "handoff", "red")
    raw(api, "action", "commit_defense", {"intercepts": [], "returns": []})
    assert api._game["units"]["blue:1 Alpha"]["fired_turn"] == 1
    raw(api, "handoff", "blue")
    raw(api, "undo")
    assert api._game["units"]["blue:1 Alpha"]["fired_turn"] is None


# ---------------------------------------------------------------- update 9: attach in the buy step only

def test_u9_1_end_buy_needs_attached_thaad():
    # Spec: buy_game(). See test_u1_1: buy_game has no carrier for THAAD.
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "thaad")
    uid = new_uid(g, before)
    refused(g, lambda: engine.end_buy(g, CC), "Attach THAAD to a unit before you finish buying")
    cards.attach_card(g, CAT, CC, uid, "blue:1:1 Delta")
    engine.end_buy(g, CC)
    assert g["buy_team"] != "blue"


def test_u9_2_two_unattached_names_in_uid_order():
    g = buy_game_ada()
    buy(g, "thaad")
    buy(g, "ugv")
    names = [name_of(g["cards"][u]["card"]) for u in sorted(g["cards"], key=lambda u: int(u[1:]))]
    assert names == ["THAAD", "UGV"]
    refused(g, lambda: engine.end_buy(g, CC), "Attach THAAD, UGV to a unit before you finish buying")


def test_u9_3_bought_card_cannot_attach_later():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "ugv")
    uid = new_uid(g, before)
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "engage"})  # the umpire skips the rest of the buy step
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    text = "UGV can only be attached in the buy step it was bought in"
    refused(g, lambda: cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha"), text)
    to_turn3(g)                                                         # a later buy step is not its buy step either
    refused(g, lambda: cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha"), text)


def test_u9_4_given_card_attaches_in_engage():
    g = game(["1 Alpha"], ["1 Fox"])
    assert g["phase"] == "engage"
    uid = give(g, "blue", "ugv")
    cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha")
    assert g["cards"][uid]["host"] == "blue:1 Alpha"


def test_u9_5_migrated_v092_card_keeps_old_rules():
    g = game(["1 Alpha"], ["1 Fox"])
    uid = give(g, "blue", "ugv")
    g["cards"][uid]["bought_turn"] = 1                                  # bought on turn 1 under V0.92, never attached
    save = json.loads(json.dumps(g))
    save.pop("trackers", None)
    for c in save["cards"].values():
        c.pop("legacy_attach", None)
    for u in save["units"].values():
        u.pop("fired_turn", None)
        u.pop("defended_turn", None)
    engine.migrate(save)
    assert save["cards"][uid]["legacy_attach"] is True
    cards.attach_card(save, CAT, CC, uid, "blue:1 Alpha")
    assert save["cards"][uid]["host"] == "blue:1 Alpha"


def test_u9_6_umpire_card_attach_private_event():
    api = api_mem()
    g = api._game
    uid = give(g, "blue", "ugv")
    g["cards"][uid]["bought_turn"] = 1
    raw(api, "umpire_unlock", "1234")
    raw(api, "action", "umpire", {"what": "card_attach", "card": uid, "unit": "blue:1 Alpha"})
    assert api._game["cards"][uid]["host"] == "blue:1 Alpha"
    text = "Umpire attached UGV to 1 Alpha"
    assert text in json.dumps(view_as(api, "blue"))
    for viewer in ("red", None):
        assert text not in json.dumps(view_as(api, viewer)) and "Umpire attached" not in json.dumps(view_as(api, viewer))


def test_u9_7_no_carrier_refused():
    g = buy_game()                                                      # no Blue air defense unit
    refused(g, lambda: buy(g, "thaad"), "THAAD can't be bought: no Blue unit can carry it")
    assert g["command_points"]["blue"] == 50


def test_u9_extra_attached_card_cannot_move():
    g = buy_game_ada()
    before = set(g["cards"])
    buy(g, "ugv")
    uid = new_uid(g, before)
    cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha")
    before = canon(g)
    with pytest.raises(RuleError):
        cards.attach_card(g, CAT, CC, uid, "blue:1:1 Delta")
    assert canon(g) == before


def test_u9_extra_bought_turn_owner_only():
    api = api_buy_mem()
    raw(api, "action", "buy_card", {"card": "osint"})
    uid = next(iter(api._game["cards"]))
    own = card_entries(view_as(api, "blue"), uid=uid)[0]
    assert own["bought_turn"] == 1 and own["legacy_attach"] is False
    reveal(api._game, uid)
    for c in card_entries(view_as(api, "red"), uid=uid):
        assert "bought_turn" not in c and "legacy_attach" not in c


# ---------------------------------------------------------------- update 10: move only acting units

def test_u10_1_non_acting_task_force_refused():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"])
    refused_like(g, lambda: engine.move_unit(g, CAT, "blue:2 Alpha"), "2 Alpha is not in TF Miami, which is acting")


def test_u10_2_enemy_unit_refused():
    g = game(["1 Alpha"], ["1 Fox"])
    refused_like(g, lambda: engine.move_unit(g, CAT, "red:1 Fox"), r".")


def test_u10_3_joint_fires_lets_other_task_force_move():
    g = red_game2()
    refused_like(g, lambda: engine.move_unit(g, CAT, "red:2:1 Echo"), "is not in TF Beijing, which is acting")
    red_play(g, "joint_fires")
    engine.move_unit(g, CAT, "red:2:1 Echo")


def test_u10_4_resupply_outside_phase_refused():
    g = game(["Lima", "1 Alpha"], ["1 Fox"])
    g["units"]["blue:1 Alpha"]["supply"]["s1"] = 1
    refused_like(g, lambda: engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 1), "after engagements")


# ---------------------------------------------------------------- update 11: tracker

GRID_TEXT = "Position must be a map square from A01 to ZZ32, like C07"


def test_u11_1_parse_grid():
    assert engine.parse_grid("c7") == "C07"
    assert engine.parse_grid("ZZ32") == "ZZ32"
    assert engine.parse_grid(" b 12 ") == "B12"
    for bad in ("A33", "AAA1", "", "A0", "A00", "7C", "C-7"):
        with pytest.raises(RuleError) as e:
            engine.parse_grid(bad)
        assert str(e.value) == GRID_TEXT, bad


def test_u11_2_history_and_undo():
    g = red_game()
    item = "unit:red:Sui-1"
    assert engine.tracker_items(g, CAT, CC, "red")[item] == "Sui-1"
    engine.track_position(g, CAT, CC, "red", item, "D12")
    engine.track_position(g, CAT, CC, "red", item, "e12")
    t = g["turn"]
    assert g["trackers"]["red"][item] == [{"pos": "D12", "turn": t}, {"pos": "E12", "turn": t}]
    engine.track_undo(g, "red", item)
    assert g["trackers"]["red"][item] == [{"pos": "D12", "turn": t}]
    engine.track_undo(g, "red", item)
    refused(g, lambda: engine.track_undo(g, "red", item), "Nothing to undo for Sui-1")


def test_u11_3_blue_sees_no_red_tracker():
    g = red_game()
    engine.track_position(g, CAT, CC, "red", "unit:red:Sui-1", "D12")
    engine.track_position(g, CAT, CC, "blue", "unit:blue:Virginia", "K20")
    api = api_on(g)
    blue = view_as(api, "blue")
    dump = json.dumps(blue)
    assert "D12" not in dump and "unit:red:Sui-1" not in dump and "trackers" not in blue
    assert "K20" in json.dumps(blue["tracker"])
    red = view_as(api, "red")
    assert "K20" not in json.dumps(red) and "D12" in json.dumps(red["tracker"])
    assert view_as(api, None)["tracker"] == {}
    api._umpire = True
    every = json.dumps(raw(api, "game")["tracker"])
    assert "D12" in every and "K20" in every


def test_u11_4_helo_asw_two_cubes():
    g = big_game4()
    helo = give(g, "blue", "helo_asw", "blue:DDGX-101")
    g["cards"][helo]["deployed"] = True   # user decision 2026-12-17: tracked cards show only once deployed
    items = engine.tracker_items(g, CAT, CC, "blue")
    one, two = f"card:{helo}:1", f"card:{helo}:2"
    assert items[one] == "Helo ASW cube 1" and items[two] == "Helo ASW cube 2"
    engine.track_position(g, CAT, CC, "blue", one, "A01")
    engine.track_position(g, CAT, CC, "blue", one, "A02")
    engine.track_position(g, CAT, CC, "blue", two, "B02")
    assert [e["pos"] for e in g["trackers"]["blue"][one]] == ["A01", "A02"]
    assert [e["pos"] for e in g["trackers"]["blue"][two]] == ["B02"]


def test_u11_5_game_undo_keeps_tracker():
    api = api_mem()
    g = api._game
    uid = give(g, "blue", "uuv_isr", "blue:DDG-56")
    item = f"card:{uid}"
    raw(api, "handoff", "blue")
    raw(api, "action", "move", {"unit": "blue:1 Alpha"})
    undo_len, saves = len(api._undo), api._store.saves
    raw(api, "handoff", "blue")
    raw(api, "action", "track", {"item": item, "pos": "c7"})
    assert len(api._undo) == undo_len and api._store.saves == saves + 1   # no undo entry, but saved
    assert api._game["trackers"]["blue"][item][-1]["pos"] == "C07"
    raw(api, "handoff", "blue")
    raw(api, "undo")                                                      # takes back the move, not the tracker
    assert api._game["trackers"]["blue"][item][-1]["pos"] == "C07"
    assert api._game["task_forces"][0]["ap"] == 3


def test_u11_6_destroyed_sub_refused():
    g = big_game4()
    g["units"]["blue:Virginia"]["hp"] = 0
    refused(g, lambda: engine.track_position(g, CAT, CC, "blue", "unit:blue:Virginia", "C07"), "Virginia is destroyed")


def test_u11_7_summary_reveals_both_trackers():
    g = red_game()
    engine.track_position(g, CAT, CC, "red", "unit:red:Sui-1", "D12")
    engine.track_position(g, CAT, CC, "blue", "unit:blue:Virginia", "K20")
    engine.umpire_edit(g, CAT, {"what": "influence", "value": 10})
    assert g["winner"] == "blue"
    sm = engine.game_summary(g, CC)
    assert sm["trackers"]["blue"] == g["trackers"]["blue"] and sm["trackers"]["red"] == g["trackers"]["red"]
    api = api_on(g)
    for viewer in ("blue", "red"):
        dump = json.dumps(view_as(api, viewer)["summary"]["trackers"])
        assert "D12" in dump and "K20" in dump


def test_u11_extra_item_refusals():
    g = big_game4()
    refused(g, lambda: engine.track_position(g, CAT, CC, "blue", "unit:red:Sui-1", "C07"), "Unknown tracker item: unit:red:Sui-1")
    refused(g, lambda: engine.track_position(g, CAT, CC, "blue", "card:c999", "C07"), "Unknown tracker item: card:c999")
    uid = give(g, "blue", "uuv_isr", "blue:DDG-56")
    engine.track_position(g, CAT, CC, "blue", f"card:{uid}", "C07")
    cards.destroy_card(g, CC, g["cards"][uid])
    refused(g, lambda: engine.track_position(g, CAT, CC, "blue", f"card:{uid}", "C08"),
            f"{name_of('uuv_isr')} is no longer in play")
    refused(g, lambda: engine.track_position(g, CAT, CC, "blue", "unit:blue:Ohio", "C99"), GRID_TEXT)


def test_u11_extra_api_team_rules():
    api = api_mem()
    item = "card:" + give(api._game, "blue", "uuv_isr", "blue:DDG-56")
    raw(api, "handoff", None)
    for kind, p in (("track", {"item": item, "pos": "C07"}), ("track_undo", {"item": item})):
        state = api_before(api)
        r = api.action(kind, p)
        assert r["error"] == "Hand the screen to a team first"
        api_refusal_clean(api, state)
    raw(api, "umpire_unlock", "1234")
    r = api.action("track", {"item": item, "pos": "C07"})
    assert r["error"] == "Choose a team for the tracker"
    assert api.action("track", {"item": item, "pos": "C07", "team": "blue"})["ok"]
    assert api.action("track_undo", {"item": item, "team": "blue"})["ok"]
    assert api._game["trackers"]["blue"].get(item, []) == []
    raw(api, "handoff", "red")                                            # Red can't track Blue's item, whatever the phase
    r = api.action("track", {"item": item, "pos": "C07"})
    assert r["error"] == f"Unknown tracker item: {item}"
    engine.umpire_edit(api._game, CAT, {"what": "influence", "value": 10})
    raw(api, "handoff", "blue")
    r = api.action("track", {"item": item, "pos": "C07"})
    assert r["error"] == "The game is over: Blue won"


def test_u11_extra_track_in_buy_phase():
    api = api_buy_mem()
    g = api._game
    uid = give(g, "blue", "uuv_isr", "blue:DDG-56")
    raw(api, "handoff", "red")                                            # not Red's buy step, and still allowed for Red's own items
    assert api.action("track", {"item": f"card:{uid}", "pos": "A01"})["error"] == f"Unknown tracker item: card:{uid}"
    raw(api, "handoff", "blue")
    assert api.action("track", {"item": f"card:{uid}", "pos": "A01"})["ok"]
