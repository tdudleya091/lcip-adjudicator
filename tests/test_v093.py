"""V0.93 engineer tests: one or more checks per update of docs/v0.93/spec.md (the independent acceptance suite is a separate file)."""
import json

import pytest

from lcip import cards, engine
from lcip.api import Api
from lcip.engine import RuleError
from tests.invariants import MemoryStorage, assert_state, raw, view_as
from tests.test_card_pairs import rich
from tests.test_cards import CC, acting_red, commit, give, next_turn, use
from tests.test_engine import CAT, Dice, game
from tests.test_stage7 import buy, buy_game, to_turn3


def blob(events):
    return "\n".join(e["text"] for e in events)


# ---------------------------------------------------------------- update 1: remove a card from the cart

def test_unbuy_refunds_detaches_and_never_reuses_a_uid():
    g = buy_game(ada=True)
    buy(g, "thaad")
    first = list(g["cards"])[0]
    assert g["command_points"]["blue"] == 45
    ev = cards.unbuy_card(g, CAT, CC, "blue", first)
    assert g["command_points"]["blue"] == 50 and first not in g["cards"]
    assert ev[0]["text"] == "Blue removed THAAD from the cart: +5 CP (50 left)" and ev[0]["team"] == "blue" and ev[0].get("public") is None
    buy(g, "gator")
    assert list(g["cards"])[0] != first                                              # card_seq is not rolled back
    host = g["units"]["blue:1:1 Delta"]
    hp0, max0 = host["hp"], engine.max_hp(CAT, host)
    buy(g, "thaad")
    thaad = list(g["cards"])[-1]
    cards.attach_card(g, CAT, CC, thaad, "blue:1:1 Delta")
    assert engine.max_hp(CAT, host) == max0 + 1 and host["hp"] == hp0 + 1
    cards.unbuy_card(g, CAT, CC, "blue", thaad)
    assert (host["hp"], engine.max_hp(CAT, host)) == (hp0, max0)                     # back to 3/3 ... from 4/4
    assert not any(u["card"] == thaad for u in g["card_uses"]) and not any(m["source"] == thaad for m in g["modifiers"])
    assert not any(k.startswith(thaad) for k in host["supply"])
    assert_state(g, CAT, CC, "unbuy")


def test_unbuy_refusals():
    g = buy_game(ada=True)
    buy(g, "thaad")
    uid = list(g["cards"])[0]
    given = give(g, "blue", "ugv")
    with pytest.raises(RuleError, match="UGV was not bought in this buy step"):
        cards.unbuy_card(g, CAT, CC, "blue", given)
    with pytest.raises(RuleError, match="Unknown card: c999"):
        cards.unbuy_card(g, CAT, CC, "blue", "c999")
    with pytest.raises(RuleError, match="It is Blue's turn to buy"):
        cards.unbuy_card(g, CAT, CC, "red", uid)
    g["phase"] = "engage"
    with pytest.raises(RuleError, match="Cards can only be removed from the cart while buying"):
        cards.unbuy_card(g, CAT, CC, "blue", uid)


def test_unbuy_not_from_an_earlier_window():
    g = buy_game(ada=True)
    buy(g, "ugv")
    uid = list(g["cards"])[0]
    cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha")
    engine.end_buy(g, CC)
    engine.end_buy(g, CC)
    to_turn3(g)
    with pytest.raises(RuleError, match="UGV was not bought in this buy step"):
        cards.unbuy_card(g, CAT, CC, "blue", uid)


def api_s1(tmp_path=None):
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 1")
    raw(api, "handoff", "blue")
    return api


def test_api_unbuy_undo_and_viewer_guard():
    api = api_s1()
    raw(api, "action", "buy_card", {"card": "gator"})
    uid = list(api._game["cards"])[0]
    cp = api._game["command_points"]["blue"]
    raw(api, "action", "unbuy_card", {"card": uid})
    assert api._game["command_points"]["blue"] == cp + CC.cards["gator"]["cost"] and not api._game["cards"]
    raw(api, "undo")
    assert uid in api._game["cards"] and api._game["command_points"]["blue"] == cp
    raw(api, "handoff", "red")
    with pytest.raises(RuleError) as e:
        raw(api, "action", "unbuy_card", {"card": uid})
    assert "GATOR" not in str(e.value) and "Unknown card" in str(e.value)            # no probing for blue's hidden card


# ---------------------------------------------------------------- update 2: the shop

def test_shop_hides_unaffordable_cards():
    api = api_s1()
    view = raw(api, "game")
    blue = [d for d in CC.cards.values() if d["team"] == "blue"]
    assert all(CC.cards[i]["cost"] <= 6 for i, where in view["shop"].items() if where is None)
    assert view["shop_hidden"] == sum(1 for d in blue if d["cost"] > 6)
    raw(api, "action", "buy_card", {"card": "thaad"})          # 5 CP: 1 left
    raw(api, "handoff", "blue")
    view = raw(api, "game")
    ones = {d["id"] for d in blue if d["cost"] == 1}
    assert set(view["shop"]) == ones | {"thaad"} and view["shop"]["thaad"] == "in hand" and view["shop_hidden"] == 77
    raw(api, "action", "unbuy_card", {"card": list(api._game["cards"])[0]})
    raw(api, "handoff", "blue")
    assert all(CC.cards[i]["cost"] <= 6 for i, w in raw(api, "game")["shop"].items())
    view = view_as(api, "red")
    assert "shop" not in view and "shop_hidden" not in view


# ---------------------------------------------------------------- update 3: out of supply

def drain(g, team):
    for u in g["units"].values():
        if u["team"] == team:
            u["supply"] = {k: 0 for k in u["supply"]}


def test_unit_can_fire_counts_all_weapons():
    g = game(["1 Alpha", "1:1 Delta", "Virginia"], ["1 Fox"])
    alpha, delta, sub = (g["units"][f"blue:{n}"] for n in ("1 Alpha", "1:1 Delta", "Virginia"))
    assert engine.unit_can_fire(CAT, alpha)
    alpha["supply"] = {k: 0 for k in alpha["supply"]}
    assert not engine.unit_can_fire(CAT, alpha)
    assert engine.unit_can_fire(CAT, sub)                                            # unlimited torpedoes
    delta["supply"]["s1"] = 0
    assert engine.unit_can_fire(CAT, delta)                                          # ada_close is unlimited: it counts (all weapons)


def end_round(g, n=2):
    ev = []
    for _ in range(n):
        ev += engine.end_turn(g)
    return ev


def test_out_of_supply_win_tie_and_logistics():
    g = game(["1 Alpha"], ["1 Fox"])
    drain(g, "red")
    ev = end_round(g)
    assert g["winner"] == "blue" and g["win_reason"] == "supply" and "Red is out of supply: Blue team has won, GG" in blob(ev)
    assert g["turn"] == 1
    g = game(["1 Alpha"], ["1 Fox"])
    drain(g, "red")
    drain(g, "blue")
    ev = end_round(g)
    assert g["winner"] == "tie" and "Both teams are out of supply: the game is a tie" in blob(ev)
    sm = engine.game_summary(g, CC)
    assert sm["banner"] == "The game is a tie" and sm["reason_text"] == "Both teams are out of supply"
    g = game(["1 Alpha"], ["1 Fox", "1 Lima"])                                       # a logistics unit with supply and a short unit
    drain(g, "red")
    g["units"]["red:1 Lima"]["supply"]["s1"] = 3
    end_round(g)
    assert g["winner"] is None and g["turn"] == 2
    g = game(["1 Alpha"], ["1 Fox"])                                                 # mid-turn: no check
    drain(g, "red")
    engine.end_turn(g)
    assert g["winner"] is None


def test_api_tie_text_and_undo():
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 1", None)
    g = api._game
    g["winner"], g["win_reason"] = "tie", "supply"
    with pytest.raises(RuleError, match="The game is over: it is a tie"):
        raw(api, "action", "move", {"unit": "blue:1 Alpha"})
    assert view_as(api, "blue")["summary"]["banner"] == "The game is a tie"


# ---------------------------------------------------------------- update 4: satellites

def test_satellite_responders():
    g = rich()
    acting_red(g)
    use(g, give(g, "red", "red_space_satellites"))
    only = "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept Space satellites"
    with pytest.raises(RuleError, match=only):
        commit(g, {"detect": {"unit": "blue:1:1 Delta", "weapon": "ada_long"}}, Dice(1))
    with pytest.raises(RuleError, match=only):
        commit(g, {"detect": {"unit": "blue:DDG-56", "weapon": "intercept"}}, Dice(1))
    with pytest.raises(RuleError, match=only):
        commit(g, {"intercepts": [{"unit": "blue:1:1 Delta", "weapon": "ada_long", "attempts": 1}]}, Dice(1))
    assert g["pending"]
    ev = commit(g, {"detect": {"unit": "blue:DDGX-101", "weapon": "intercept"}}, Dice(5, 6))
    assert "intercepted" in blob(ev)
    g = rich()
    use(g, give(g, "blue", "space_satellites"))
    with pytest.raises(RuleError, match="Only a type 2"):
        commit(g, {"detect": {"unit": "red:1:1 Kilo", "weapon": "intercept"}}, Dice(1))
    commit(g, {"detect": {"unit": "red:T-55-102", "weapon": "ada2"}}, Dice(5, 5))
    g = rich()
    give(g, "blue", "patriot", "blue:1:1 Delta")
    acting_red(g)
    use(g, give(g, "red", "red_space_satellites"))
    ev = commit(g, {"detect": {"unit": "blue:1:1 Delta", "weapon": "patriot"}}, Dice(5, 14))
    assert "intercept roll 14 ≤ 14" in blob(ev)
    g = rich()
    acting_red(g)
    use(g, give(g, "red", "red_space_satellites"))
    commit(g, {"detect": {"unit": "blue:DDG-56", "weapon": "aegis"}}, Dice(5, 5))


# ---------------------------------------------------------------- update 5: options off

def test_options_off_until_an_aviation_card_is_revealed():
    g = rich()
    cap = give(g, "blue", "cap")
    assert cards.options_off(g, CC, g["cards"][cap]) == [0]
    with pytest.raises(RuleError, match="No revealed enemy aviation card to nullify"):
        use(g, cap, {"option": 0})
    b52 = give(g, "red", "b52")
    assert cards.options_off(g, CC, g["cards"][cap]) == [0]                          # unrevealed: never counts
    g["cards"][b52]["revealed"] = True
    assert cards.options_off(g, CC, g["cards"][cap]) == []
    g["cards"][b52]["status"] = "destroyed"
    uav = give(g, "red", "valkyrie")
    g["cards"][uav]["revealed"] = True
    assert cards.options_off(g, CC, g["cards"][cap]) == [0]                          # unmanned is excluded for CAP
    val = give(g, "blue", "valkyrie")
    assert cards.options_off(g, CC, g["cards"][val]) == []                           # Valkyrie has no unmanned exclusion
    g["cards"][uav]["status"] = "destroyed"
    assert cards.options_off(g, CC, g["cards"][val]) == [1]


def test_options_off_is_owner_only():
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 1")
    g = api._game
    uid = cards.new_card(g, CC, "cap", "blue")["uid"]
    g["cards"][uid]["revealed"] = True
    mine, theirs = view_as(api, "blue"), view_as(api, "red")
    assert next(c for c in mine["cards"] if c["uid"] == uid)["options_off"] == [0]
    other = next(c for c in theirs["cards"] if c["uid"] == uid)
    assert not {"options_off", "defended_turn", "bought_turn", "legacy_attach", "intercept_rolls_left"} & set(other)


# ---------------------------------------------------------------- update 6: detection is free

def test_detection_spends_supply_only_after_a_hit():
    g = rich()
    use(g, give(g, "blue", "b2"), {"targets": [{"unit": "red:T-76-201", "shots": 4}]})
    resp = {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}}
    commit(g, resp, Dice(6, 20, 20, 20, 20))                                         # detect 4: a 6 misses
    assert g["units"]["red:T-55-102"]["supply"]["s2"] == 9
    g = rich()
    use(g, give(g, "blue", "b2"), {"targets": [{"unit": "red:T-76-201", "shots": 4}]})
    commit(g, resp, Dice(3, 20, 20, 20, 20, 20))                                     # detected, intercept misses: still 1 spent
    assert g["units"]["red:T-55-102"]["supply"]["s2"] == 8


# ---------------------------------------------------------------- update 7: CAP as an interceptor

def cap_game():
    g = rich()
    cap = give(g, "blue", "cap")
    acting_red(g)
    return g, cap


def test_cap_intercept_budget_split_and_refusals():
    g, cap = cap_game()
    use(g, give(g, "red", "b52"), {"targets": [{"unit": "blue:DDG-56", "shots": 4}]})
    with pytest.raises(RuleError, match="Combat air patrols has only 2 intercept roll\\(s\\) left"):
        commit(g, {"intercepts": [{"card": cap, "attempts": 3}]})
    ev = commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Dice(1, 1, 20, 20, 20, 20, 20, 20))
    assert "≤12" in blob(ev) and "INTERCEPTED by Combat air patrols" in blob(ev) and g["cards"][cap]["revealed"]
    assert cards.card_view(g, CC, g["cards"][cap], "blue")["intercept_rolls_left"] == 1
    assert g["cards"][cap]["defended_turn"] is None                                  # CAP gets no defended mark
    g["task_forces"][1]["ap"] = 20
    use(g, give(g, "red", "b1b"), {"targets": [{"unit": "blue:DDG-56", "shots": 6}]})
    with pytest.raises(RuleError, match="has only 1 intercept roll\\(s\\) left"):
        commit(g, {"intercepts": [{"card": cap, "attempts": 2}]})
    commit(g, {"intercepts": [{"card": cap, "attempts": 1}]}, Dice(*[20] * 12))
    g["task_forces"][1]["ap"] = 20
    assert cards.card_view(g, CC, g["cards"][cap], "blue")["intercept_rolls_left"] == 0
    use(g, give(g, "red", "b2"), {"targets": [{"unit": "blue:DDG-56", "shots": 4}]})
    with pytest.raises(RuleError, match="has only 0 intercept roll\\(s\\) left"):
        commit(g, {"intercepts": [{"card": cap, "attempts": 1}]})
    commit(g, {}, Dice(*[20] * 12))
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    assert cards.card_view(g, CC, g["cards"][cap], "blue")["intercept_rolls_left"] == 2


def test_cap_refused_against_unit_strikes_and_when_nullified():
    g, cap = cap_game()
    with pytest.raises(RuleError, match="can only intercept enemy aviation card strikes"):
        engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:DDG-56", "shots": 1}],
                                 [{"card": cap, "attempts": 1}], Dice(1))
    cards.nullify_card(g, CC, g["cards"][cap], "permanent")
    use(g, give(g, "red", "b52"), {"targets": [{"unit": "blue:DDG-56", "shots": 4}]})
    with pytest.raises(RuleError, match="has only 0 intercept roll\\(s\\) left"):
        commit(g, {"intercepts": [{"card": cap, "attempts": 1}]})


# ---------------------------------------------------------------- update 8: fired and defended marks

def test_fired_once_per_turn_and_zero_shot_rows():
    g = rich()
    acting_red(g)
    shot = [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:DDG-56", "shots": 1}]
    engine.long_range_strike(g, CAT, shot, [], Dice(20))
    assert g["units"]["red:T-55-103"]["fired_turn"] == 1
    with pytest.raises(RuleError, match="T-55-103 has already fired this turn"):
        engine.declare_lrs(g, CAT, shot)
    assert engine.declare_lrs(g, CAT, [{**shot[0], "shots": 0}, {**shot[0], "shooter": "red:T-55-102"}])   # a 0-shot row is not checked
    engine.cancel_pending(g)
    assert g["units"]["red:T-55-102"]["fired_turn"] is None                          # cancel sets no mark
    g["turn"] += 1
    engine.declare_lrs(g, CAT, shot)
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 1")
    api._game["units"]["red:T-55-102"]["fired_turn"] = 1
    for who in ("blue", "red"):
        assert view_as(api, who)["units"]["red:T-55-102"]["fired_this_turn"] is True


def test_combined_attack_marks_once_and_sof_return_fire_is_exempt():
    g = rich()
    engine.declare_attack(g, CAT, [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:1 Fox", "shots": 1}],
                          [{"target": "red:2 Fox", "attackers": [{"unit": "blue:1 Alpha", "shots": 1}]}])
    engine.commit_defense(g, CAT, {}, Dice(20, 20, 20, 20))
    assert g["units"]["blue:1:1 Charlie"]["fired_turn"] == 1 and g["units"]["blue:1 Alpha"]["fired_turn"] == 1
    assert g["units"]["red:2 Fox"]["defended_turn"] is None                          # no return fire declared


def test_defended_once_per_turn():
    g = rich()
    acting_red(g)
    row = {"unit": "blue:DDG-56", "weapon": "intercept", "attempts": 1}
    engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1 Alpha", "shots": 1}], [row], Dice(20))
    assert g["units"]["blue:DDG-56"]["defended_turn"] == 1
    with pytest.raises(RuleError, match="DDG-56 has already defended this turn"):
        engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:1 Alpha", "shots": 1}], [row], Dice(20))
    use(g, give(g, "red", "b2"), {"targets": [{"unit": "blue:1 Alpha", "shots": 4}]})
    with pytest.raises(RuleError, match="has already defended this turn"):
        commit(g, {"detect": {"unit": "blue:DDG-56", "weapon": "intercept"}})


# ---------------------------------------------------------------- update 9: attach in the buy step

def test_end_buy_needs_the_attach_and_bought_cards_cannot_attach_later():
    g = buy_game(ada=True)
    buy(g, "thaad")
    with pytest.raises(RuleError, match="Attach THAAD to a unit before you finish buying"):
        engine.end_buy(g, CC)
    cards.attach_card(g, CAT, CC, list(g["cards"])[0], "blue:1:1 Delta")
    engine.end_buy(g, CC)
    g = buy_game(ada=True)
    buy(g, "ugv")
    buy(g, "tomahawk")
    ugv, toma = list(g["cards"])
    with pytest.raises(RuleError, match="Attach UGV, Maritime Strike Tomahawk to a unit before you finish buying"):
        engine.end_buy(g, CC)
    cards.attach_card(g, CAT, CC, ugv, "blue:1 Alpha")
    cards.attach_card(g, CAT, CC, toma, "blue:1 Alpha")
    engine.end_buy(g, CC)
    a = game(["1:1 Delta", "1 Alpha"], ["1 Fox"])
    thaad = give(a, "blue", "thaad")
    a["cards"][thaad]["bought_turn"] = 1                                             # bought on turn 1, never attached
    with pytest.raises(RuleError, match="THAAD can only be attached in the buy step it was bought in"):
        cards.attach_card(a, CAT, CC, thaad, "blue:1:1 Delta")
    a["cards"][thaad]["legacy_attach"] = True
    cards.attach_card(a, CAT, CC, thaad, "blue:1:1 Delta")                           # a migrated V0.92 card keeps the old rule
    b = game(["1:1 Delta", "1 Alpha"], ["1 Fox"])
    cards.attach_card(b, CAT, CC, give(b, "blue", "thaad"), "blue:1:1 Delta")        # an umpire card (bought_turn None) too


def test_buy_refused_when_no_unit_can_carry_it_and_umpire_attach():
    g = game(["1 Alpha"], ["1 Fox"])
    g["phase"], g["buy_team"] = "buy", "blue"
    g["command_points"]["blue"] = 20
    with pytest.raises(RuleError, match="THAAD can't be bought: no Blue unit can carry it"):
        buy(g, "thaad")
    g = game(["1:1 Delta"], ["1 Fox"])
    uid = give(g, "blue", "thaad")
    ev = cards.umpire_card_edit(g, CAT, CC, {"what": "card_attach", "card": uid, "unit": "blue:1:1 Delta"})
    assert ev[0]["text"] == "Umpire attached THAAD to 1:1 Delta" and ev[0]["team"] == "blue" and ev[0].get("public") is None


def test_migrate_marks_old_unattached_cards_legacy():
    g = game(["1 Alpha"], ["1 Fox"])
    uid = give(g, "blue", "ugv")
    g["cards"][uid]["bought_turn"] = 1
    old = json.loads(json.dumps(g))
    for k in ("trackers",):
        old.pop(k)
    for u in old["units"].values():
        u.pop("fired_turn"), u.pop("defended_turn")
    for c in old["cards"].values():
        c.pop("legacy_attach"), c.pop("defended_turn")
    engine.migrate(old)
    assert old["cards"][uid]["legacy_attach"] is True and old["trackers"] == {"blue": {}, "red": {}}
    assert old["units"]["blue:1 Alpha"]["fired_turn"] is None
    cards.attach_card(old, CAT, CC, uid, "blue:1 Alpha")


# ---------------------------------------------------------------- update 10: move

def test_move_only_in_the_acting_task_force():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"])
    with pytest.raises(RuleError, match="not in TF Miami, which is acting"):
        engine.move_unit(g, CAT, "blue:2 Alpha")
    with pytest.raises(RuleError, match="is not in TF Miami, which is acting"):
        engine.move_unit(g, CAT, "red:1 Fox")
    with pytest.raises(RuleError, match="Resupply happens after engagements"):
        engine.resupply(g, CAT, "blue:1 Alpha", "blue:1 Alpha", "s1", 1)


# ---------------------------------------------------------------- update 11: tracker

def test_parse_grid():
    assert engine.parse_grid("c7") == "C07" and engine.parse_grid("ZZ32") == "ZZ32" and engine.parse_grid(" ab 12 ") == "AB12"
    for bad in ("A33", "AAA1", "", "A00", "7", None):
        with pytest.raises(RuleError, match="Position must be a map square from A01 to ZZ32, like C07"):
            engine.parse_grid(bad)


def test_tracker_engine_history_items_and_refusals():
    g = game(["1 Alpha", "Virginia"], ["Sui-1", "1 Fox"])
    engine.track_position(g, CAT, CC, "red", "unit:red:Sui-1", "d12")
    engine.track_position(g, CAT, CC, "red", "unit:red:Sui-1", "E12")
    assert g["trackers"]["red"]["unit:red:Sui-1"] == [{"pos": "D12", "turn": 1}, {"pos": "E12", "turn": 1}]
    engine.track_undo(g, "red", "unit:red:Sui-1")
    assert g["trackers"]["red"]["unit:red:Sui-1"] == [{"pos": "D12", "turn": 1}]
    with pytest.raises(RuleError, match="Unknown tracker item: unit:blue:Virginia"):
        engine.track_position(g, CAT, CC, "red", "unit:blue:Virginia", "A01")
    with pytest.raises(RuleError, match="Nothing to undo for Virginia"):
        engine.track_undo(g, "blue", "unit:blue:Virginia")
    g["units"]["red:Sui-1"]["hp"] = 0
    with pytest.raises(RuleError, match="Sui-1 is destroyed"):
        engine.track_position(g, CAT, CC, "red", "unit:red:Sui-1", "A01")
    helo = give(g, "red", "red_helo_asw", None)
    assert not any(k.startswith(f"card:{helo}") for k in engine.tracker_items(g, CAT, CC, "red"))  # only once deployed
    with pytest.raises(RuleError, match="cube 1 is not deployed yet"):
        engine.track_position(g, CAT, CC, "red", f"card:{helo}:1", "B02")
    g["cards"][helo]["deployed"] = True
    items = engine.tracker_items(g, CAT, CC, "red")
    assert f"card:{helo}:1" in items and items[f"card:{helo}:2"].endswith("cube 2") and "unit:red:Sui-1" not in items
    engine.track_position(g, CAT, CC, "red", f"card:{helo}:1", "B02")
    assert f"card:{helo}:2" not in g["trackers"]["red"]
    g["cards"][helo]["status"] = "destroyed"
    with pytest.raises(RuleError, match="cube 1 is no longer in play"):
        engine.track_position(g, CAT, CC, "red", f"card:{helo}:1", "B03")


def test_api_tracker_privacy_undo_and_summary():
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 3")
    with pytest.raises(RuleError, match="Hand the screen to a team first"):
        raw(api, "action", "track", {"item": "unit:red:Sui-1", "pos": "C07"})
    raw(api, "handoff", "red")
    saves = api._store.saves
    r = raw(api, "action", "track", {"item": "unit:red:Sui-1", "pos": "c7"})
    assert r["events"] == [] and api._store.saves == saves + 1 and not api._undo and api._game["log"][-1]["title"] != "Track"
    assert view_as(api, "red")["tracker"] == {"red": {"unit:red:Sui-1": [{"pos": "C07", "turn": 1}]}}
    assert view_as(api, "blue")["tracker"] == {"blue": {}} and view_as(api, None)["tracker"] == {}
    assert "C07" not in json.dumps(view_as(api, "blue"))
    with pytest.raises(RuleError, match="Unknown tracker item"):
        raw(api, "action", "track", {"item": "unit:blue:DDG-90", "pos": "C07"})
    raw(api, "handoff", "blue")
    raw(api, "action", "end_buy", {})
    raw(api, "handoff", "red")
    raw(api, "action", "end_buy", {})
    raw(api, "handoff", "red")
    raw(api, "action", "track", {"item": "unit:red:Sui-1", "pos": "D08"})
    n = len(api._undo)
    raw(api, "undo")                                                                 # takes back Red's end_buy, not the tracker entry
    assert len(api._undo) == n - 1
    assert api._game["trackers"]["red"]["unit:red:Sui-1"][-1]["pos"] == "D08"        # a game undo keeps the tracker
    api._umpire = True
    with pytest.raises(RuleError, match="Choose a team for the tracker"):
        raw(api, "action", "track", {"item": "unit:red:Sui-1", "pos": "C07"})
    raw(api, "action", "track", {"item": "unit:red:Sui-1", "pos": "C09", "team": "red"})
    api._umpire = False
    api._game["winner"], api._game["win_reason"] = "blue", "influence"
    assert view_as(api, "blue")["summary"]["trackers"]["red"]["unit:red:Sui-1"][-1]["pos"] == "C09"
    with pytest.raises(RuleError, match="The game is over: Blue won"):
        raw(api, "action", "track", {"item": "unit:red:Sui-1", "pos": "C07"})


# ---------------------------------------------------------------- catalogue data

def test_data_changes():
    for cid in ("space_satellites", "red_space_satellites"):
        d = CC.cards[cid]
        assert d["detection"]["only"] == {"unit_types": ["blue_ship2", "red_ship2"], "weapons": ["aegis"], "bmd": True}
        assert d["text"].endswith("Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept this card.")
    for cid in ("cap", "red_cap"):
        assert CC.cards[cid]["cap_intercept"] == {"attempts": 2, "roll": 12, "vs_tags": ["aviation"]}
        assert CC.cards[cid]["text"].endswith("Can intercept enemy aviation card strikes: up to 2 rolls at 12 per turn.")
    assert cards.responder_allowed(CAT, {"type": "blue_ada"}, {"key": "ada_long", "kind": "intercept"}, CC.cards["red_cap"]["detection"])


# ---------------------------------------------------------------- review 1 fixes

def test_parse_grid_accepts_ascii_digits_only():
    """\\d alone matches non-ASCII digits and int() reads them, so "C" + Arabic-Indic 3 used to be stored as C03."""
    assert engine.parse_grid("c7") == "C07" and engine.parse_grid(" zz 32 ") == "ZZ32"
    for bad in ("C٣", "C０７", "C0", "C33", "C007", "A", "", None, 7):
        with pytest.raises(RuleError, match="Position must be a map square"):
            engine.parse_grid(bad)


def test_umpire_card_attach_refuses_a_dead_card():
    """The umpire's attach must not bring a destroyed or spent card back into play with a host (and bonus HP)."""
    g = buy_game(ada=True)
    uid = give(g, "blue", "thaad")
    g["cards"][uid]["status"] = "destroyed"
    before = json.dumps(g, sort_keys=True)
    with pytest.raises(RuleError, match="is destroyed"):
        cards.umpire_card_edit(g, CAT, CC, {"what": "card_attach", "card": uid, "unit": "blue:1:1 Delta"})
    assert json.dumps(g, sort_keys=True) == before


def test_unbuy_drops_the_tracker_history_of_the_removed_card():
    """A tracked card taken out of the cart leaves no orphan history (it would be revealed in the game-over summary)."""
    g = buy_game(ada=True)
    buy(g, "helo_asw")
    uid = next(k for k, c in g["cards"].items() if c["card"] == "helo_asw")
    g["cards"][uid]["deployed"] = True  # stand-in: the tracker lists Helo ASW only once deployed
    engine.track_position(g, CAT, CC, "blue", f"card:{uid}:1", "C07")
    engine.track_position(g, CAT, CC, "blue", f"card:{uid}:2", "D08")
    assert set(g["trackers"]["blue"]) == {f"card:{uid}:1", f"card:{uid}:2"}
    cards.unbuy_card(g, CAT, CC, "blue", uid)
    assert g["trackers"]["blue"] == {}


def test_api_undo_drops_tracker_history_of_a_card_that_no_longer_exists():
    """Undoing a buy restores card_seq, so the uid is reused: the old card's tracker history must not carry over to the next card."""
    api = Api(CAT, MemoryStorage(), CC)
    api._game = buy_game(ada=True)
    api._undo, api._viewer, api._umpire = [], None, False
    raw(api, "handoff", "blue")
    raw(api, "action", "buy_card", {"card": "helo_asw"})
    uid = next(iter(api._game["cards"]))
    api._game["cards"][uid]["deployed"] = True  # stand-in: the tracker lists Helo ASW only once deployed
    raw(api, "handoff", "blue")
    raw(api, "action", "track", {"item": f"card:{uid}:1", "pos": "C07"})
    raw(api, "undo")
    assert uid not in api._game["cards"] and api._game["trackers"]["blue"] == {}
    raw(api, "handoff", "blue")
    raw(api, "action", "buy_card", {"card": "uuv_isr"})
    assert next(iter(api._game["cards"])) == uid and api._game["trackers"]["blue"] == {}   # the reused uid starts with no history


def test_tracker_lists_cards_only_once_deployed_and_subs_once_in_play():
    """User decision 2026-12-17: tracked cards show only when deployed; subs as soon as they are in play."""
    g = game(["1 Alpha", "Virginia"], ["1 Fox"])
    isr = give(g, "blue", "uuv_isr", None)
    assert f"card:{isr}" not in engine.tracker_items(g, CAT, CC, "blue")
    with pytest.raises(RuleError, match="Unmanned underwater ISR is not deployed yet"):
        engine.track_position(g, CAT, CC, "blue", f"card:{isr}", "C07")
    g["cards"][isr]["host"] = "blue:Virginia"
    assert f"card:{isr}" in engine.tracker_items(g, CAT, CC, "blue")
    assert engine.tracker_card_deployed({"uid": "c9", "card": "uuv_defense"}, {"c9"})
    assert not engine.tracker_card_deployed({"uid": "c9", "card": "uuv_defense"}, set())
    assert "unit:blue:Virginia" in engine.tracker_items(g, CAT, CC, "blue")
