"""Card engine tests (V0.91 stage 3): scripted dice, so every card branch is checked deterministically.

Helpers come from test_engine: Dice (scripted rolls), game() (a game with the buy step ended) and the Api setup.
"""
import copy
import json

import pytest

from lcip import cards, engine
from lcip.api import Api
from lcip.cards import CardCatalog
from lcip.engine import RuleError
from lcip.paths import resource_dir
from lcip.storage import Storage
from tests.test_engine import CAT, PER_TF, S4_CP, Dice, end_buying, game, plain, tf_ap

CC = CardCatalog(unit_cat=CAT)
BASE = {"id": "x", "name": "X", "category": "blue", "cost": 1, "kind": "temporary", "uses": "once", "effects": []}


def card_data(**over):
    """One bare card definition (valid), with overrides."""
    return {**BASE, **over}


def catalog_plus(*extra):
    """The real catalog plus extra test cards (dicts), validated like any other file."""
    real = json.loads((resource_dir() / "data" / "cards.json").read_text(encoding="utf-8"))
    ids = {c["id"] for c in extra}  # an extra card replaces a real card of the same id (stage 4 made cap, u2 and mdtf real cards)
    return CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [c for c in real["cards"] if c["id"] not in ids] + list(extra)})


def give(g, team, card, host=None, cc=CC):
    """Put a card in a team's hand (or on a host) through the umpire edit: no CP, no phase rules. Returns the uid."""
    cards.umpire_card_edit(g, CAT, cc, {"what": "card_add", "team": team, "card": card, "host": host})
    return list(g["cards"])[-1]  # V0.92: uids are per team (Blue odd, Red even), so the last created card is not "next_card - 1"


def use(g, uid, payload=None, rng=None, cc=CC):
    return cards.use_card(g, CAT, cc, uid, payload or {}, rng)


def commit(g, defense=None, rng=None, cc=CC):
    return cards.commit_card(g, CAT, cc, defense or {}, rng)


def texts(events):
    return [e["text"] for e in events]


def blob(events):
    return "\n".join(texts(events))


def acting_red(g):
    """Hand the activation to the Red task force (umpire edit)."""
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 1})


def advance(g, cc=None):
    """Every task force ends its activation: the next turn starts (with its buy step on turns 3 and 5). Returns the events."""
    events = []
    for _ in range(len(g["task_forces"])):
        events += engine.end_turn(g, cc)
    return events


def next_turn(g):
    """Advance one turn, end any buy step and set the order again."""
    advance(g)
    end_buying(g)
    engine.set_round_order(g, range(len(g["task_forces"])))


def big_game(**kw):
    """Blue and Red task forces with one of each unit kind the cards touch; AP per task force."""
    blue = ["1:1 Delta", "1:1 Charlie", "1 Alpha", "1:1 Bravo", "2 Alpha", "3 Alpha", "4 Alpha", "1 Victor", "DDG-56", "Virginia", "Lima"]
    red = ["T-55-102", "T-76-201", "1 Fox", "2 Fox", "3 Fox", "Sui-1", "Sui-2", "Shang II", "T-52-172", "T-55-103"]
    return game(blue, red, ap=kw.pop("ap", PER_TF), **kw)


# ---------------------------------------------------------------- the catalog

def test_catalog_loads_and_rejects_bad_cards():
    assert len(CC.cards) == 174 and sum(c["team"] == "blue" for c in CC.cards.values()) == 91 and CC.cards["b2"]["detection"]["detect"] == 4 and CC.cards["thaad"]["hp"] == 1
    assert CC.cards["pao"]["team"] == "blue" and "text" in CC.cards["pao"] and all(c["text"] for c in CC.cards.values())

    def bad(match, **over):
        with pytest.raises(ValueError, match=match):
            CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(**over)]})
    bad(r"Card x: effects\[0\]\.type: unknown effect type 'explode'", effects=[{"type": "explode"}])
    bad(r"ascending", effects=[{"type": "roll_table", "track": "influence", "bands": [[8, 1], [2, 2], [20, 0]]}])
    bad(r"must end at 20", effects=[{"type": "roll_table", "track": "influence", "bands": [[2, 1], [10, 0]]}])
    bad(r"Card x: attach.categories: unknown unit category 'tank'", attach={"categories": ["tank"]})
    bad(r"Card x: attach.types: unknown unit type 'tank'", attach={"categories": ["ground"], "types": ["tank"]})
    bad(r"Card x: category: must be one of", category="orange")
    bad(r"Card x: effects\[0\]\.check: must be between 1 and 20", effects=[{"type": "instruction", "text": "t", "check": 21}])
    bad(r"Card x: effects\[0\]\.shots: is required", effects=[{"type": "card_strike", "roll": 10}])
    bad(r"Card x: tags: unknown tag", tags=["nonsense"])
    bad(r"Card x: bogus: unknown field", bogus=1)
    bad(r"Card x: uses", uses="twice")
    with pytest.raises(ValueError, match="Card x: id: duplicate card id"):
        CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(), card_data()]})
    stage4 = card_data(effects=[{"type": "dice", "count": 2, "roll": 10, "success": [{"type": "instruction", "text": "t"}]},
                                {"type": "hand_random"}, {"type": "card_interceptor", "attempts": 2, "roll": 12}])  # stage-4 handlers validate
    bad(r"Card x: effects\[0\]\.success: is required", effects=[{"type": "dice", "count": 2, "roll": 10}])
    assert CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [stage4]}).cards["x"]["effects"][1]["action"] == "discard"
    form = CC.form_spec(CC.cards["gps_spoofing"])
    assert form["select"]["count"] == 2 and len(form["options"]) == 2 and CC.form_spec(CC.cards["b2"])["needs"]["strike"]["shots"] == 4


# ---------------------------------------------------------------- the buy step

def test_buy_only_in_buy_turns():
    g = engine.new_game(CAT, {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3},
                              "command_points": {"start": {"blue": 40, "red": 5}},
                              "task_forces": [{"name": "A", "team": "blue", "units": ["blue:1 Alpha"]},
                                              {"name": "B", "team": "red", "units": ["red:1 Fox"]}]}, "t")
    assert g["phase"] == "buy" and g["buy_team"] == "blue" and g["turn"] == 1       # the game opens with Blue's buy step
    cards.buy_card(g, CC, "blue", "pao")                                             # turn 1: allowed
    engine.end_buy(g)
    assert (g["phase"], g["buy_team"]) == ("buy", "red")                             # V0.92: Red buys after Blue
    end_buying(g)
    assert g["phase"] == "order" and g["buy_team"] is None
    with pytest.raises(RuleError, match="Cards can only be bought at the start of the game and at the start of turns 3 and 5"):
        cards.buy_card(g, CC, "blue", "pao")
    engine.set_round_order(g, [0, 1])
    advance(g)                                                                       # turn 2: no buy step
    assert g["turn"] == 2 and g["phase"] == "order"
    with pytest.raises(RuleError, match="start of turns 3 and 5"):
        cards.buy_card(g, CC, "blue", "pao")
    engine.set_round_order(g, [0, 1])
    advance(g)                                                                       # turn 3: Blue buys first
    assert g["turn"] == 3 and g["phase"] == "buy" and g["buy_team"] == "blue"
    cards.buy_card(g, CC, "blue", "civil_affairs")                                   # stage 7: pao from turn 1 is still held (one copy), so a same-cost card
    end_buying(g)
    engine.set_round_order(g, [0, 1])
    advance(g)                                                                       # turn 4: none
    with pytest.raises(RuleError, match="start of turns 3 and 5"):
        cards.buy_card(g, CC, "blue", "pao")
    engine.set_round_order(g, [0, 1])
    advance(g)                                                                       # turn 5: allowed again
    assert g["turn"] == 5 and g["phase"] == "buy"
    cards.buy_card(g, CC, "blue", "osint")                                           # stage 7: pao is still held (one copy)
    assert len(g["cards"]) == 3
    end_buying(g)
    engine.set_round_order(g, [0, 1])
    advance(g)
    assert g["turn"] == 6 and g["phase"] == "order"


def test_s4_grants_carry_to_next_window():
    g = game(["1 Alpha", "1:1 Delta"], ["1 Fox"], cp=S4_CP)                         # V0.93: THAAD needs an air defense unit to carry it
    assert g["command_points"] == {"blue": 15, "red": 10}
    advance(g)                                                                       # turn 2: +5 Blue, no buy step
    assert g["turn"] == 2 and g["phase"] == "order" and g["command_points"]["blue"] == 20
    engine.set_round_order(g, [0, 1])
    advance(g)                                                                       # turn 3: nothing granted, buy step opens
    assert g["phase"] == "buy" and g["command_points"]["blue"] == 20
    cards.buy_card(g, CC, "blue", "thaad")                                           # the carried-over CP are spent at once
    assert g["command_points"]["blue"] == 15
    cards.attach_card(g, CAT, CC, list(g["cards"])[-1], "blue:1:1 Delta")           # V0.93: attached in the buy step it was bought in
    end_buying(g)
    engine.set_round_order(g, [0, 1])
    advance(g)                                                                       # turn 4: +5 again, carried to turn 5
    assert g["turn"] == 4 and g["command_points"]["blue"] == 20 and g["phase"] == "order"
    engine.set_round_order(g, [0, 1])
    advance(g)
    assert g["turn"] == 5 and g["phase"] == "buy"
    cards.buy_card(g, CC, "blue", "lrhw")                                            # stage 7: thaad from turn 3 is still held (one copy):
    cards.buy_card(g, CC, "blue", "hgv")                                             # two other 5-CP cards keep the numbers
    assert g["command_points"]["blue"] == 10


def test_buy_step_order_and_end_buy():
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3},
          "task_forces": [{"name": "A", "team": "blue", "units": ["blue:1 Alpha"]}, {"name": "B", "team": "red", "units": ["red:1 Fox"]}]}
    g = engine.new_game(CAT, sc, "t")
    assert (g["phase"], g["buy_team"]) == ("buy", "blue")
    for refused in (lambda: engine.set_round_order(g, [0, 1]), lambda: engine.end_turn(g), lambda: engine.adjust_initiative(g, 1),
                    lambda: engine.move_unit(g, CAT, "blue:1 Alpha"), lambda: engine.end_engagements(g),
                    lambda: engine.declare_lrs(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}]),
                    lambda: use(g, give(g, "blue", "pao"))):
        with pytest.raises(RuleError, match="Finish buying cards first"):
            refused()
    ev = engine.end_buy(g)
    assert ev[0]["team"] == "blue" and ev[0]["text"] == "Blue finished buying" and ev[0]["public"] == "Blue has finished buying"
    assert (g["phase"], g["buy_team"]) == ("buy", "red")                             # V0.92: Red has cards now, so it buys next
    ev = engine.end_buy(g)
    assert ev[0]["team"] == "red" and ev[0]["public"] == "Red has finished buying"
    assert g["phase"] == "order" and g["buy_team"] is None
    with pytest.raises(RuleError, match="Nobody is buying"):
        engine.end_buy(g)
    # a catalog with Blue cards only: Red has nothing to buy, so it is skipped
    only_blue = CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data()]})
    g = engine.new_game(CAT, sc, "t", cc=only_blue)
    engine.end_buy(g, only_blue)
    assert g["phase"] == "order" and g["buy_team"] is None
    # a catalog where Red can buy too: Blue first, then Red
    both = CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(), card_data(id="r", team="red")]})
    g = engine.new_game(CAT, sc, "t", cc=both)
    assert g["buy_team"] == "blue"
    engine.end_buy(g, both)
    assert (g["phase"], g["buy_team"]) == ("buy", "red")
    with pytest.raises(RuleError, match="It is Red's turn to buy"):
        cards.buy_card(g, both, "blue", "x")
    engine.end_buy(g, both)
    assert (g["phase"], g["buy_team"]) == ("order", None)
    u = engine.umpire_edit(g, CAT, {"what": "phase", "value": "buy"})                # the umpire can reopen the buy step
    assert g["phase"] == "buy" and g["buy_team"] == "blue" and "buying" in u[0]["text"]
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "engage"})
    assert g["buy_team"] is None


def test_buy_card_cp_and_refusals():
    g = engine.new_game(CAT, {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3},
                              "command_points": {"start": {"blue": 8, "red": 8}},
                              "task_forces": [{"name": "A", "team": "blue", "units": ["blue:1 Alpha", "blue:1:1 Delta"]},
                                              {"name": "B", "team": "red", "units": ["red:1 Fox"]}]}, "t")
    ev = cards.buy_card(g, CC, "blue", "thaad")
    assert g["command_points"] == {"blue": 3, "red": 8}
    assert ev[0]["team"] == "blue" and ev[0].get("public") is None                   # private, with no public text
    c = g["cards"]["c1"]
    assert (c["card"], c["owner"], c["host"], c["status"], c["revealed"], c["hp"]) == ("thaad", "blue", None, "ready", False, 1)
    with pytest.raises(RuleError, match="Not enough command points: Long-range hypersonic weapon costs 5 CP, Blue has 3"):
        cards.buy_card(g, CC, "blue", "lrhw")                                        # stage 7: a second thaad would be refused first (one copy)
    assert g["command_points"]["blue"] == 3 and len(g["cards"]) == 1
    no_red = CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data()]})  # V0.92: the real catalog has Red cards now
    with pytest.raises(RuleError, match="Red has no cards to buy yet"):
        cards.buy_card(g, no_red, "red", "pao")
    with pytest.raises(RuleError, match="Unknown card"):
        cards.buy_card(g, CC, "blue", "nope")
    cards.buy_card(g, CC, "blue", "ugv")                                             # costs 1; buying costs no AP
    assert g["command_points"]["blue"] == 2


def api_buy(tmp_path):
    """An Api on Situation 1 (CP 6/6) at the start of the buy step."""
    api = Api(CAT, Storage(tmp_path), CC)
    api.new_game("Situation 1")
    return api


def test_buy_step_handoff_and_undo(tmp_path):
    api = api_buy(tmp_path)
    view = api.game()["data"]
    assert view["phase"] == "buy" and view["buy_team"] == "blue" and view["screen_team"] == "blue" and view["viewer"] is None
    assert api.action("buy_card", {"card": "prsm"})["error"] == "Hand the screen to Blue first"
    api.handoff("red")
    assert api.action("buy_card", {"card": "prsm"})["error"] == "Hand the screen to Blue first"
    assert api.action("end_buy", {})["error"] == "Hand the screen to Blue first"
    api.handoff("blue")
    assert api.action("move", {"unit": "blue:1 Alpha"})["error"] == "Finish buying cards first"
    r = api.action("buy_card", {"card": "prsm"})
    assert r["ok"] and r["data"]["game"]["command_points"] == {"blue": 5, "red": None}   # Red's CP are hidden from Blue
    assert api.action("buy_card", {"card": "thaad"})["ok"] and api._game["command_points"]["blue"] == 0
    assert api.action("buy_card", {"card": "ugv"})["error"] == "Not enough command points: UGV costs 1 CP, Blue has 0"
    undone = api.undo()["data"]                                                       # undo refunds the THAAD
    assert api._game["command_points"]["blue"] == 5 and len(api._game["cards"]) == 1 and undone["viewer"] is None
    api.handoff("blue")
    assert api.undo()["ok"] and api._game["command_points"]["blue"] == 6 and not api._game["cards"]   # ... and the PRSM
    assert api.undo()["error"] == "Nothing to undo"
    api.handoff("blue")
    assert api.action("buy_card", {"card": "ugv"})["ok"]
    assert api.action("end_buy", {})["error"] == "Attach UGV to a unit before you finish buying"   # V0.93
    assert api.action("attach_card", {"card": list(api._game["cards"])[-1], "unit": "blue:1 Alpha"})["ok"]
    assert api.action("end_buy", {})["ok"]
    view = api.game()["data"]
    assert (view["phase"], view["buy_team"], view["screen_team"], view["viewer"]) == ("buy", "red", "red", None)   # V0.92: Red buys next
    assert api.action("end_buy", {})["error"] == "Hand the screen to Red first"
    api.handoff("red")
    assert api.action("end_buy", {})["ok"]
    view = api.game()["data"]
    assert view["phase"] == "order" and view["screen_team"] is None
    assert api.undo()["error"] == "Hand the screen to Red first"                     # a buy-step snapshot belongs to its buyer
    api.handoff("red")
    assert api.undo()["ok"] and api._game["phase"] == "buy" and api._game["buy_team"] == "red"


# ---------------------------------------------------------------- attaching

def test_attach_rules():
    g = game(["1:1 Delta", "DDG-56", "1:1 Bravo", "DDGX-101"], ["1 Fox", "T-55-102"], blue2=["1 Alpha"])
    thaad = give(g, "blue", "thaad")
    with pytest.raises(RuleError, match="can only attach to a ada unit, not 1:1 Bravo"):
        cards.attach_card(g, CAT, CC, thaad, "blue:1:1 Bravo")
    with pytest.raises(RuleError, match="is not one of Blue's units"):
        cards.attach_card(g, CAT, CC, thaad, "red:T-55-102")
    g["units"]["blue:1:1 Delta"]["hp"] = 0
    with pytest.raises(RuleError, match="destroyed"):
        cards.attach_card(g, CAT, CC, thaad, "blue:1:1 Delta")
    g["units"]["blue:1:1 Delta"]["hp"] = 2
    ev = cards.attach_card(g, CAT, CC, thaad, "blue:1:1 Delta")
    assert ev[0]["team"] == "blue" and ev[0].get("public") is None and g["cards"][thaad]["host"] == "blue:1:1 Delta"
    with pytest.raises(RuleError, match="already attached to 1:1 Delta"):
        cards.attach_card(g, CAT, CC, thaad, "blue:1:1 Delta")
    gpi = give(g, "blue", "gpi")
    with pytest.raises(RuleError, match="needs a unit with aegis"):                   # a ship, but without the Aegis weapon
        cards.attach_card(g, CAT, CC, gpi, "blue:DDGX-101")
    with pytest.raises(RuleError, match="can only attach to a ship unit"):
        cards.attach_card(g, CAT, CC, gpi, "blue:1:1 Delta")
    cards.attach_card(g, CAT, CC, gpi, "blue:DDG-56")
    ugv = give(g, "blue", "ugv")
    with pytest.raises(RuleError, match="not in TF Miami, which is acting"):          # engage phase: a host in the acting task force
        cards.attach_card(g, CAT, CC, ugv, "blue:1 Alpha")
    red_card = give(g, "red", "ugv")
    with pytest.raises(RuleError, match="own activation"):
        cards.attach_card(g, CAT, CC, red_card, "red:1 Fox")
    # in the buy step any own unit works, but only for the team that is buying
    g2 = engine.new_game(CAT, {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3},
                               "task_forces": [{"name": "A", "team": "blue", "units": ["blue:1 Alpha"]},
                                               {"name": "B", "team": "blue", "units": ["blue:1:1 Delta"]},
                                               {"name": "C", "team": "red", "units": ["red:1 Fox"]}]}, "t")
    u = give(g2, "blue", "ugv")
    cards.attach_card(g2, CAT, CC, u, "blue:1 Alpha")
    r = give(g2, "red", "ugv")
    with pytest.raises(RuleError, match="It is Blue's turn to buy"):
        cards.attach_card(g2, CAT, CC, r, "red:1 Fox")
    done = give(g2, "blue", "prsm")
    with pytest.raises(RuleError, match="can only attach to a rocket unit"):
        cards.attach_card(g2, CAT, CC, done, "blue:1:1 Delta")
    ord_g = game(["1 Alpha"], ["1 Fox"])
    ord_g["phase"] = "resupply"
    with pytest.raises(RuleError, match="while buying or during your activation"):
        cards.attach_card(ord_g, CAT, CC, give(ord_g, "blue", "ugv"), "blue:1 Alpha")


def test_attach_bonus_hp_slots_weapons():
    g = game(["1:1 Delta", "1:1 Charlie"], ["T-55-103", "1 Fox"])
    delta = g["units"]["blue:1:1 Delta"]
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    assert delta["hp"] == 3 and engine.max_hp(CAT, delta) == 3 and delta["supply"][f"{thaad}.s"] == 4
    w = engine.weapon(CAT, delta, "thaad", "intercept")
    assert (w["label"], w["roll"], w["supply"], w["card"]) == ("THAAD intercept", 14, f"{thaad}.s", thaad)
    assert any("You have 4 THAAD intercept rolls at 14" in m for m in engine.supply_report(CAT, delta, g))
    assert engine.slot_def(CAT, delta, f"{thaad}.s")["label"] == "THAAD"
    # the THAAD weapon is used in an LRS defense and spends the card's supply
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 1}],
                                  [{"unit": "blue:1:1 Delta", "weapon": "thaad", "attempts": 2}], Dice(3, 4))
    assert delta["supply"][f"{thaad}.s"] == 2 and delta["hp"] == 3 and any(e["kind"] == "intercept" for e in ev)
    assert "THAAD intercept" in blob(ev) and g["cards"][thaad]["revealed"]            # a weapon it grants fired: revealed
    assert "1:1 Delta's THAAD is revealed" in blob(ev)
    # PRSM fires through declare_lrs / commit_defense
    g2 = game(["1:1 Charlie"], ["1 Fox", "2 Fox"])
    prsm = give(g2, "blue", "prsm", "blue:1:1 Charlie")
    rocket = g2["units"]["blue:1:1 Charlie"]
    assert rocket["supply"][f"{prsm}.s"] == 6
    shot = [{"shooter": "blue:1:1 Charlie", "weapon": "prsm", "target": "red:1 Fox", "shots": 2}]
    engine.declare_lrs(g2, CAT, shot)
    assert rocket["supply"][f"{prsm}.s"] == 6 and not g2["cards"][prsm]["revealed"]   # declaring spends nothing, reveals nothing
    ev = engine.commit_defense(g2, CAT, {"intercepts": []}, Dice(4, 9))
    assert rocket["supply"][f"{prsm}.s"] == 4 and g2["units"]["red:1 Fox"]["hp"] == 0 and g2["cards"][prsm]["revealed"]
    assert "PRSM" in blob(ev)
    over = [{"shooter": "blue:1:1 Charlie", "weapon": "prsm", "target": "red:2 Fox", "shots": 5}]
    g2["turn"] += 1                                                                   # V0.93: the rocket has fired this turn; the supply check is for a later turn
    with pytest.raises(RuleError, match=r"needs 5 PRSM supply but has 4"):
        engine.declare_lrs(g2, CAT, over)


def test_card_supply_is_supply():
    g = game(["Lima", "1:1 Delta"], ["T-55-103"])
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    key = f"{thaad}.s"
    acting_red(g)
    with pytest.raises(RuleError, match="needs 5 THAAD supply but has 4"):            # over-draw is checked like any supply
        engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 1}],
                                 [{"unit": "blue:1:1 Delta", "weapon": "thaad", "attempts": 5}])
    engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 1}],
                             [{"unit": "blue:1:1 Delta", "weapon": "thaad", "attempts": 3}], Dice(20))
    assert g["units"]["blue:1:1 Delta"]["supply"][key] == 1
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    engine.end_engagements(g)
    with pytest.raises(RuleError, match="only take 3 more"):                          # capped at the card's starting amount
        engine.resupply(g, CAT, "blue:Lima", "blue:1:1 Delta", key, 4)
    ev = engine.resupply(g, CAT, "blue:Lima", "blue:1:1 Delta", key, 3)
    assert g["units"]["blue:1:1 Delta"]["supply"][key] == 4 and "THAAD supply" in ev[-1]["text"]
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "blue:1:1 Delta", "field": key, "value": 9})
    assert g["units"]["blue:1:1 Delta"]["supply"][key] == 4                           # the umpire edit is capped too
    assert engine.slot_def(CAT, g["units"]["blue:1:1 Delta"], key)["start"] == 4


def test_ugv_close_modifier_and_rating_text():
    g = game(["1 Alpha"], ["1 Fox"])
    unit = g["units"]["blue:1 Alpha"]
    ugv = give(g, "blue", "ugv", "blue:1 Alpha")
    assert unit["hp"] == 4 and engine.max_hp(CAT, unit) == 4                          # +2 extra HP
    close = engine.first_weapon(CAT, unit, "close")
    assert engine.effective_roll(g, unit, close) == 11
    assert engine.roll_parts(g, unit, close) == (11, [("UGV", 5)])
    assert engine.roll_parts(g, unit, close, public=True) == (6, [])                 # Red sees the printed rating while it is hidden
    assert any("rolls at 11 (base 6, UGV +5)" in m for m in engine.supply_report(CAT, unit, g))
    ev = engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 0}, Dice(11))
    assert "≤11 (base 6, UGV +5)" in ev[0]["text"] and g["units"]["red:1 Fox"]["hp"] == 1   # 11 hits only with the UGV
    assert g["cards"][ugv]["revealed"] and "1 Alpha's UGV is revealed" in blob(ev)
    assert engine.roll_parts(g, unit, close, public=True) == (11, [("UGV", 5)])      # revealed: now public
    cards.umpire_card_edit(g, CAT, CC, {"what": "card_nullify", "card": ugv, "value": "permanent"})
    assert engine.effective_roll(g, unit, close) == 6 and unit["hp"] == 4             # nullified: the +5 stops, the HP stays


# ---------------------------------------------------------------- card strikes

def test_card_strike_goes_through_pending():
    g = game(["1:1 Charlie"], ["T-55-102", "1 Fox"], ap=PER_TF)
    b2 = give(g, "blue", "b2")
    before = copy.deepcopy(g)
    ev = use(g, b2, {"targets": [{"unit": "red:T-55-102", "shots": 4}]}, Dice())     # an empty Dice: nothing may be rolled
    assert ev[0]["text"] == "Blue uses B-2 bomber: 4 shot(s) at 1 target(s). Waiting for Red."
    assert g["pending"]["kind"] == "card" and g["pending"]["defender"] == "red"
    assert tf_ap(g) == [3, 3] and g["cards"][b2]["status"] == "ready" and g["cards"][b2]["revealed"]   # declaring spends nothing
    with pytest.raises(RuleError, match="A card use is waiting for Red"):
        engine.end_turn(g)
    with pytest.raises(RuleError, match="A card use is waiting for Red"):
        use(g, give(g, "blue", "pao"))
    ev = engine.cancel_pending(g)
    assert "cancels the card use: nothing spent" in ev[0]["text"] and tf_ap(g) == [3, 3]
    assert g["cards"][b2]["status"] == "ready" and g["pending"] is None and g["cards"][b2]["revealed"]
    use(g, b2, {"targets": [{"unit": "red:T-55-102", "shots": 4}]})
    ev = commit(g, {}, Dice(5, 6))                                                    # Red does not respond; two hits kill the ship
    assert tf_ap(g) == [2, 3] and ev[0]["kind"] == "ap" and g["cards"][b2]["status"] == "spent"   # AP charged at the commit
    assert g["units"]["red:T-55-102"]["hp"] == 0 and "Red does not respond" in blob(ev)
    assert "B-2 bomber fires 4 × LRS at T-55-102 (hits on ≤15)" in blob(ev) and g["pending"] is None
    with pytest.raises(RuleError, match="is spent"):
        use(g, b2, {"targets": [{"unit": "red:1 Fox", "shots": 4}]})
    assert before["pending"] is None


def test_card_strike_shot_count_and_target_rules():
    g = big_game()
    b2 = give(g, "blue", "b2")
    fox = {"unit": "red:1 Fox", "shots": 2}
    with pytest.raises(RuleError, match=r"Assign exactly 4 shot\(s\) to targets \(assigned 2\)"):
        use(g, b2, {"targets": [fox]})
    with pytest.raises(RuleError, match="Assign exactly 4"):
        use(g, b2, {"targets": [{"unit": "red:1 Fox", "shots": 3}, {"unit": "red:2 Fox", "shots": 3}]})
    with pytest.raises(RuleError, match="pick an enemy target"):
        use(g, b2, {"targets": [{"unit": "blue:1 Alpha", "shots": 4}]})
    g["units"]["red:2 Fox"]["hp"] = 0
    with pytest.raises(RuleError, match="2 Fox is destroyed"):
        use(g, b2, {"targets": [{"unit": "red:2 Fox", "shots": 4}]})
    with pytest.raises(RuleError, match="Assign exactly"):
        use(g, b2, {})
    assert g["pending"] is None and tf_ap(g) == [3, 3]
    engine.umpire_edit(g, CAT, {"what": "ap", "tf": 0, "value": 0})
    with pytest.raises(RuleError, match="Not enough action points: B-2 bomber costs 1 AP, TF Miami has 0 left"):
        use(g, b2, {"targets": [{"unit": "red:1 Fox", "shots": 4}]})
    engine.umpire_edit(g, CAT, {"what": "ap", "tf": 0, "value": 3})
    # two targets and a category rule (a custom card that only hits ships)
    cc = catalog_plus(card_data(id="ships", name="Ship hunter", effects=[{"type": "card_strike", "shots": 2, "roll": 15, "targets": {"categories": ["ship"]}}]))
    hunter = give(g, "blue", "ships", cc=cc)
    with pytest.raises(RuleError, match="hits ship units only"):
        use(g, hunter, {"targets": [{"unit": "red:1 Fox", "shots": 2}]}, cc=cc)
    use(g, hunter, {"targets": [{"unit": "red:T-55-102", "shots": 1}, {"unit": "red:T-76-201", "shots": 1}]}, cc=cc)
    assert [t["shots"] for t in g["pending"]["payload"]["targets"]] == [1, 1]
    engine.cancel_pending(g)
    engine.umpire_edit(g, CAT, {"what": "landed", "tf": 1, "value": False})
    g["task_forces"][1]["requires_landing"] = True
    with pytest.raises(RuleError, match="not landed"):
        use(g, b2, {"targets": [{"unit": "red:1 Fox", "shots": 4}]})


def test_bmd_penalty_and_gpi_cancel():
    g = game(["1:1 Charlie"], ["T-52-172"])
    lrhw = give(g, "blue", "lrhw")
    use(g, lrhw, {"targets": [{"unit": "red:T-52-172", "shots": 4}]})
    assert g["pending"]["payload"]["targets"] == [{"unit": "red:T-52-172", "shots": 4}]
    ev = commit(g, {"intercepts": [{"unit": "red:T-52-172", "weapon": "intercept", "attempts": 4}]}, Dice(5, 6, 5, 7, 5, 7))
    assert "intercepts on ≤6 (base 14, BMD −8)" in blob(ev)                           # Red's 14 becomes 6 against LRHW
    assert "fires 4 × LRS at T-52-172 (hits on ≤16)" in blob(ev)
    assert sum(e["kind"] == "intercept" for e in ev) == 1                             # 6 intercepts, 7 does not
    assert g["units"]["red:T-52-172"]["hp"] == 0 and g["units"]["red:T-52-172"]["supply"]["s2"] == 3
    # a Blue host with GPI ignores a Red hypersonic penalty (the Red copy comes from the umpire)
    g = game(["DDG-56", "DDG-85"], ["T-55-102"])
    gpi = give(g, "blue", "gpi", "blue:DDG-56")
    red_lrhw = give(g, "red", "lrhw")
    acting_red(g)
    use(g, red_lrhw, {"targets": [{"unit": "blue:DDG-56", "shots": 2}, {"unit": "blue:DDG-85", "shots": 2}]})
    ev = commit(g, {"intercepts": [{"unit": "blue:DDG-56", "weapon": "intercept", "attempts": 2},
                                   {"unit": "blue:DDG-85", "weapon": "intercept", "attempts": 2}]}, Dice(5, 10, 5, 10, 5, 10, 5, 10))
    text = blob(ev)
    assert "DDG-56 commits 2 ×" in text and "DDG-85 commits 2 ×" in text
    assert "(intercepts on ≤14 (base 14, Glide phase interceptor ignores BMD))" in text and "(intercepts on ≤6 (base 14, BMD −8))" in text
    assert g["units"]["blue:DDG-56"]["hp"] == 2 and g["units"]["blue:DDG-85"]["hp"] == 0   # GPI intercepts at 10; the other can't
    assert g["cards"][gpi]["revealed"] and "DDG-56's Glide phase interceptor is revealed" in text


def custom_detection(**det):
    return card_data(id="cap", name="Air patrol", hp=2, kind="persistent", uses="per_turn", detection={"by": ["fighter"], "detect": 6, "on_detect": "damage", **det},
                     effects=[{"type": "card_strike", "shots": 1, "roll": 12}])


def test_detection_destroys_card():
    g = game(["1:1 Charlie"], ["T-55-102"], ap=PER_TF)
    b2 = give(g, "blue", "b2")
    payload = {"targets": [{"unit": "red:T-55-102", "shots": 4}]}
    resp = {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}, "intercepts": [{"unit": "red:T-55-102", "weapon": "ada2", "attempts": 1}]}
    use(g, b2, payload)
    ev = commit(g, resp, Dice(3, 14))                                                 # detected (3 ≤ 4), intercepted (14 ≤ 14)
    assert g["cards"][b2]["status"] == "destroyed" and g["units"]["red:T-55-102"]["hp"] == 2   # it never fires
    assert "B-2 bomber detected" in blob(ev) and "B-2 bomber intercepted" in blob(ev) and "fires" not in blob(ev)
    assert g["units"]["red:T-55-102"]["supply"]["s2"] == 8 and g["units"]["red:T-55-102"]["supply"]["s3"] == 5   # the detection response AND the declared intercept attempt are spent, even though the card died first
    assert tf_ap(g) == [2, 3]                                                         # the AP are spent even though it was shot down
    g["task_forces"][0]["ap"] = 3
    g["turn"] += 1                                                                    # V0.93: T-55-102 defended once this turn; the next case is a later turn
    b2 = give(g, "blue", "b2")                                                        # detection fails: the strike goes on
    use(g, b2, payload)
    ev = commit(g, resp, Dice(5, 20, 20, 20, 20, 20))                                 # detect roll 5 > 4; then 4 shots, all miss (20 > 15)
    assert "not detected" in blob(ev) and "fires 4 × LRS" in blob(ev) and g["cards"][b2]["status"] == "spent"
    g["task_forces"][0]["ap"] = 3
    g["turn"] += 1                                                                    # V0.93: T-55-102 defended once this turn; the next case is a later turn
    b2 = give(g, "blue", "b2")                                                        # detected but the intercept fails
    use(g, b2, payload)
    ev = commit(g, resp, Dice(1, 15, 20, 20, 20, 20))
    assert "gets through" in blob(ev) and "fires 4 × LRS" in blob(ev)
    g["task_forces"][0]["ap"] = 3
    g["turn"] += 1                                                                    # V0.93: T-55-102 defended once this turn; the next case is a later turn
    b2 = give(g, "blue", "b2")
    use(g, b2, payload)
    with pytest.raises(RuleError, match="can't detect"):                              # an LRS weapon can't answer a fighter profile
        commit(g, {"detect": {"unit": "red:T-55-102", "weapon": "lrs"}})
    assert g["pending"]["kind"] == "card"                                             # a refused response leaves the use waiting
    # a card with 2 HP survives one interception (like the Combat air patrol)
    cc = catalog_plus(custom_detection())
    g = game(["1:1 Charlie"], ["T-55-102"])
    cap = give(g, "blue", "cap", cc=cc)
    use(g, cap, {"targets": [{"unit": "red:T-55-102", "shots": 1}]}, cc=cc)
    ev = commit(g, {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}}, Dice(2, 3, 9), cc=cc)
    assert g["cards"][cap]["hp"] == 1 and g["cards"][cap]["status"] == "used" and "hit: 1 HP left" in blob(ev)
    assert "Air patrol fires 1 × LRS" in blob(ev)                                     # and it still fires


def test_detection_u2_style_nullify_permanent():
    cc = catalog_plus(card_data(id="u2", name="U-2", kind="persistent", uses="unlimited", detection={"by": ["ada"], "detect": 20, "intercept": 10, "on_detect": "nullify"},
                                effects=[{"type": "instruction", "text": "Reveal the hexes."}]))
    g = game(["1:1 Charlie"], ["T-55-102"])
    u2 = give(g, "blue", "u2", cc=cc)
    use(g, u2, {}, cc=cc)
    assert g["pending"]["kind"] == "card"
    ev = commit(g, {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}}, Dice(7, 10), cc=cc)
    assert g["cards"][u2]["nullified_until"] == "permanent" and "nullified permanently" in blob(ev)
    assert "TABLE" not in blob(ev)                                                    # a nullified card does not run its effects
    with pytest.raises(RuleError, match="is nullified"):
        use(g, u2, {}, cc=cc)


def test_vbat_instruction():
    """V0.92 (supersedes V0.91 decision 1): V-BAT is an instruction card. It resolves at once, with nothing to detect."""
    g = game(["1:1 Charlie"], ["T-55-102"], ap=PER_TF)
    vbat = give(g, "blue", "vbat")
    assert CC.cards["vbat"]["detection"] is None
    ev = use(g, vbat)
    assert g["pending"] is None and tf_ap(g) == [2, 3]                               # resolved at once, 1 AP
    assert "TABLE: Reveal any enemy unit in a hex that this ISR marker passes over." in texts(ev)
    assert g["cards"][vbat]["status"] == "spent"                                     # V0.92 decision 4: a single use (no limit in the notes), not "used"
    with pytest.raises(RuleError, match="is spent"):
        use(g, vbat)
    next_turn(g)
    assert g["cards"][vbat]["status"] == "spent"                                     # and it does not come back next turn


# ---------------------------------------------------------------- effects

PAO_EDGES = {1: 2, 2: 2, 3: 1, 8: 1, 9: 0, 14: 0, 15: -1, 18: -1, 19: -3, 20: -3}
CD_EDGES = {1: 4, 2: 4, 3: 3, 7: 3, 8: 2, 9: 2, 11: 2, 12: 0, 14: 0, 15: 0, 18: 0, 19: 0, 20: 0}


def test_roll_table_bands():
    for roll, delta in PAO_EDGES.items():
        g = game(["1 Alpha"], ["1 Fox"])
        ev = use(g, give(g, "blue", "pao"), {}, Dice(roll))
        assert g["influence"] == delta, roll
        assert f"influence 0 → {delta}" in blob(ev)
    for roll, delta in CD_EDGES.items():
        g = game(["1 Alpha"], ["1 Fox"])
        use(g, give(g, "blue", "coord_degradation"), {}, Dice(roll))
        assert g["network"] == {"blue": 0, "red": delta}, roll
    g = game(["1 Alpha"], ["1 Fox"])                                                  # an own-network table, and no going below 0
    cc = catalog_plus(card_data(id="own", effects=[{"type": "roll_table", "track": "own_network", "bands": [[10, -5], [20, 2]]}]))
    g["network"]["blue"] = 3
    use(g, give(g, "blue", "own", cc=cc), {}, Dice(4), cc=cc)
    assert g["network"]["blue"] == 0


def test_influence_owner_sign_and_win():
    g = game(["1 Alpha"], ["1 Fox"])
    acting_red(g)
    use(g, give(g, "red", "pao"), {}, Dice(1))                                        # +2 counted from Red's side: −2 on the meter
    assert g["influence"] == -2
    g = game(["1 Alpha"], ["1 Fox"])
    g["influence"] = 9
    ev = use(g, give(g, "blue", "pao"), {}, Dice(2))
    assert g["influence"] == 10 and g["winner"] == "blue" and g["win_reason"] == "influence" and "game over" in blob(ev)
    g = game(["1 Alpha"], ["1 Fox"])
    g["influence"] = -9
    acting_red(g)
    use(g, give(g, "red", "pao"), {}, Dice(1))
    assert g["influence"] == -10 and g["winner"] == "red"
    cc = catalog_plus(card_data(id="inf", effects=[{"type": "influence_delta", "delta": 3}]))
    g = game(["1 Alpha"], ["1 Fox"])
    acting_red(g)
    use(g, give(g, "red", "inf", cc=cc), {}, cc=cc)
    assert g["influence"] == -3


def test_ap_delta_joint_fires():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap=PER_TF)
    use(g, give(g, "blue", "joint_fires"))
    assert tf_ap(g) == [3 - 1 + 3, 3, 3]                                              # costs 1 AP, then +3 on the acting task force
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap={"mode": "team", "per_turn": 11})
    use(g, give(g, "blue", "joint_fires"))
    assert g["ap_pool"] == {"blue": 11 - 1 + 3, "red": 11}                            # team mode: the pool
    g = game(["1 Alpha"], ["1 Fox"])
    ev = use(g, give(g, "blue", "joint_fires"))
    assert "Action points are off: no effect" in blob(ev) and g["ap_pool"] == {"blue": 0, "red": 0}
    cc = catalog_plus(
        card_data(id="drain", effects=[{"type": "ap_delta", "who": "enemy", "delta": -5, "tf": "each", "at": "now"}]),
        card_data(id="pick", effects=[{"type": "ap_delta", "who": "own", "delta": 2, "tf": "choose", "at": "now"}]),
        card_data(id="later", effects=[{"type": "ap_delta", "who": "own", "delta": 2, "tf": "acting", "at": "next_turn"}]))
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap=PER_TF)
    use(g, give(g, "blue", "drain", cc=cc), {}, cc=cc)
    assert tf_ap(g) == [2, 0, 3]                                                      # AP can't go below 0
    use(g, give(g, "blue", "pick", cc=cc), {"tf": 2}, cc=cc)
    assert tf_ap(g) == [1, 0, 5]
    with pytest.raises(RuleError, match="Pick one of Blue's task forces"):
        use(g, give(g, "blue", "pick", cc=cc), {"tf": 1}, cc=cc)
    use(g, give(g, "blue", "later", cc=cc), {}, cc=cc)
    assert tf_ap(g) == [0, 0, 5] and g["scheduled"][0]["turn"] == 2
    advance(g)
    assert g["turn"] == 2 and tf_ap(g) == [3 + 2, 3, 3] and g["scheduled"] == []     # the refill comes first, then the delayed +2


def test_nullify_choice_attacking_ai():
    ai_red = lambda g: give(g, "red", "attacking_ai")
    g = game(["1 Alpha"], ["1 Fox"])
    ai = give(g, "blue", "attacking_ai")
    with pytest.raises(RuleError, match="Choose an option"):
        use(g, ai, {})
    red_ai = ai_red(g)                                                                # an unrevealed Red AI card: a random pick
    ev = use(g, ai, {"option": 0}, Dice(12, 1))                                       # check 12 ≤ 12, then randint(1, 1)
    assert g["cards"][red_ai]["nullified_until"] == "permanent" and g["cards"][red_ai]["revealed"]
    assert "Attacking AI is nullified permanently" in blob(ev) and "rolled 12 ≤ 12" in blob(ev)
    assert g["cards"][ai]["status"] == "spent"
    ai2 = give(g, "blue", "attacking_ai")                                             # nothing matching left (the Red card is nullified for good)
    ev = use(g, ai2, {"option": 0}, Dice(3))
    assert "Red has no ai card to nullify: no effect" in blob(ev)
    # a revealed card: the player picks it; no random pick is rolled
    red2 = ai_red(g)
    g["cards"][red2]["revealed"] = True
    ai3 = give(g, "blue", "attacking_ai")
    with pytest.raises(RuleError, match=r"Choose 1 revealed card\(s\) to nullify"):
        use(g, ai3, {"option": 0})
    use(g, ai3, {"option": 0, "cards": [red2]}, Dice(1))
    assert g["cards"][red2]["nullified_until"] == "permanent"
    ai4 = give(g, "blue", "attacking_ai")                                             # option B: +3 cubes
    use(g, ai4, {"option": 1}, Dice(7))
    assert g["network"]["red"] == 3
    ai5 = give(g, "blue", "attacking_ai")                                             # a failed check: no effect, but the card is used
    ev = use(g, ai5, {"option": 1}, Dice(13))
    assert "rolled 13 > 12, no effect" in blob(ev) and g["network"]["red"] == 3 and g["cards"][ai5]["status"] == "spent"
    ai6 = give(g, "blue", "attacking_ai")                                             # a natural 1 always succeeds
    use(g, ai6, {"option": 1}, Dice(1))
    assert g["network"]["red"] == 6


def test_nullify_expiry_turn_vs_permanent():
    g = game(["1:1 Delta"], ["1 Fox"])
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    delta = g["units"]["blue:1:1 Delta"]
    ugv = give(g, "blue", "ugv")
    cards.nullify_card(g, CC, g["cards"][thaad], "turn")
    assert g["cards"][thaad]["nullified_until"] == 1 and g["cards"][thaad]["revealed"]
    assert engine.first_weapon(CAT, delta, "intercept")["key"] != "thaad" and delta["hp"] == 3   # weapons off, bonus HP kept
    with pytest.raises(RuleError, match="has no thaad weapon"):
        engine.weapon(CAT, delta, "thaad")
    cards.nullify_card(g, CC, g["cards"][ugv], "permanent")
    ev = advance(g)
    assert g["turn"] == 2 and g["cards"][thaad]["nullified_until"] is None and "Turn 2: THAAD effect ended" in blob(ev)
    assert engine.weapon(CAT, delta, "thaad")["card"] == thaad                        # the weapon is back
    assert g["cards"][ugv]["nullified_until"] == "permanent"
    # the log line at the rollover, and MDTF-style nullify_max_turns
    g = game(["1:1 Delta"], ["1 Fox"])
    cc = catalog_plus(card_data(id="mdtf", name="MDTF", nullify_max_turns=1, kind="persistent", uses="per_turn"))
    m = give(g, "blue", "mdtf", cc=cc)
    cards.nullify_card(g, cc, g["cards"][m], "permanent")
    assert g["cards"][m]["nullified_until"] == 1                                      # at most this turn
    ev = advance(g, cc)
    assert "Turn 2: MDTF effect ended" in blob(ev) and g["cards"][m]["nullified_until"] is None


def test_resupply_host_nation():
    names = ["1 Alpha", "2 Alpha", "3 Alpha", "4 Alpha", "1 Victor", "1:1 Bravo"]
    g = game(names, ["1 Fox"])
    for n in names:
        g["units"][f"blue:{n}"]["supply"]["s1"] = 1
    hn = give(g, "blue", "host_nation_log")
    rows = lambda ns, amount=2: [{"unit": f"blue:{n}", "slot": "s1", "amount": amount} for n in ns]
    with pytest.raises(RuleError, match=r"Give supply to 1 to 5 unit\(s\)"):
        use(g, hn, {"supply": rows(names)})                                           # 6 units: over the count
    with pytest.raises(RuleError, match="gives at most 2 to each unit"):
        use(g, hn, {"supply": rows(names[:2], 3)})
    with pytest.raises(RuleError, match="not on the blue team"):
        use(g, hn, {"supply": [{"unit": "red:1 Fox", "slot": "s1", "amount": 2}]})
    with pytest.raises(RuleError, match="listed twice"):
        use(g, hn, {"supply": rows(["1 Alpha", "1 Alpha"])})
    g["units"]["blue:1 Alpha"]["supply"]["s1"] = 4
    with pytest.raises(RuleError, match="can only take 1 more"):                      # room left: the starting amount is 5
        use(g, hn, {"supply": rows(["1 Alpha"])})
    assert g["cards"][hn]["status"] == "ready"
    ev = use(g, hn, {"supply": rows(names[1:6])})
    assert [g["units"][f"blue:{n}"]["supply"]["s1"] for n in names[1:5]] == [3, 3, 3, 3] and g["cards"][hn]["status"] == "spent"
    resupplied = [e for e in ev if e.get("team")][0]
    assert resupplied["team"] == "blue" and resupplied["public"] == "Host nation logistics resupplied 5 units"
    assert "supply" not in resupplied["public"] and "3" not in resupplied["public"]
    assert Api._redact_events([resupplied], "red") == [{"kind": "info", "text": "Host nation logistics resupplied 5 units"}]
    assert "2 Alpha" in Api._redact_events([resupplied], "blue")[0]["text"]


def test_gps_spoofing_modifier_expires():
    g = big_game()
    gps = give(g, "blue", "gps_spoofing")
    pick = ["red:T-55-102", "red:T-55-103"]
    with pytest.raises(RuleError, match=r"Select 2 enemy unit\(s\)"):
        use(g, gps, {"option": 1, "units": pick[:1]})
    with pytest.raises(RuleError, match="Select 2 enemy unit"):
        use(g, gps, {"option": 1, "units": ["red:T-55-102", "blue:1 Alpha"]})
    ev = use(g, gps, {"option": 1, "units": pick}, Dice(11))                          # check ≤ 11 passes
    assert "lrs -7 for units T-55-102, T-55-103 this turn" in blob(ev) and g["cards"][gps]["status"] == "spent"
    acting_red(g)
    shot = lambda who: [{"shooter": f"red:{who}", "weapon": "lrs", "target": "blue:1 Alpha", "shots": 1}]
    ev = engine.long_range_strike(g, CAT, shot("T-55-102"), [], Dice(8))
    assert "(hits on ≤7 (base 14, GPS spoofing −7))" in blob(ev) and g["units"]["blue:1 Alpha"]["hp"] == 4 - 2   # 8 > 7: a miss
    ev = engine.long_range_strike(g, CAT, shot("T-52-172"), [], Dice(8))             # not selected: unchanged
    assert "(hits on ≤14)" in blob(ev) and g["units"]["blue:1 Alpha"]["hp"] == 1
    assert engine.effective_roll(g, g["units"]["red:T-55-103"], engine.weapon(CAT, g["units"]["red:T-55-103"], "lrs")) == 7
    ev = engine.end_turn(g)                                                           # Red went last: the next turn starts
    assert g["turn"] == 2 and "Turn 2: GPS spoofing effect ended" in blob(ev) and g["modifiers"] == []
    assert engine.effective_roll(g, g["units"]["red:T-55-103"], engine.weapon(CAT, g["units"]["red:T-55-103"], "lrs")) == 14
    g = big_game()                                                                    # option A prints an instruction instead
    ev = use(g, give(g, "blue", "gps_spoofing"), {"option": 0, "units": pick}, Dice(4))
    assert any(e["kind"] == "instruction" and e["text"] == "TABLE: The 2 selected units cannot move this turn." for e in ev) and not g["modifiers"]
    ev = use(g, give(g, "blue", "gps_spoofing"), {"option": 0, "units": pick}, Dice(12))
    assert "rolled 12 > 11, no effect" in blob(ev)


def test_instruction_military_intel():
    g = game(["1 Alpha"], ["1 Fox"])
    ev = use(g, give(g, "blue", "mil_intel"), {}, Dice(14))
    inst = [e for e in ev if e["kind"] == "instruction"]
    assert inst and inst[0]["text"] == "TABLE: Temporarily reveal 5 opposing units, then conceal them again."
    ev = use(g, give(g, "blue", "mil_intel"), {}, Dice(15))
    assert not [e for e in ev if e["kind"] == "instruction"] and "Card Military intelligence: rolled 15 > 14, no effect" in blob(ev)
    g2 = game(["1 Alpha"], ["1 Fox"])                                                 # a card_check modifier changes the check; a natural 1 still succeeds
    c = give(g2, "blue", "mil_intel")
    cards.add_modifier(g2, CC, g2["cards"][c], {"kinds": ["card_check"], "delta": -20, "who": "own", "label": "Jamming"})
    assert [e["kind"] for e in use(g2, c, {}, Dice(1))].count("instruction") == 1
    c = give(g2, "blue", "mil_intel")
    assert "no effect" in blob(use(g2, c, {}, Dice(2)))


def test_torpedo_card_two_shots_reuses_asw_precheck():
    g = big_game()
    tc = give(g, "blue", "torpedo_attack")
    sub, ship, asw_ship = "blue:Virginia", "red:T-76-201", "red:T-55-102"
    attacks = [{"target": ship, "distance": 1}, {"target": asw_ship, "distance": 2}]
    with pytest.raises(RuleError, match="Pick one of your own submarines"):
        use(g, tc, {"sub": "blue:1 Alpha", "attacks": attacks})
    with pytest.raises(RuleError, match="out of torpedo range"):
        use(g, tc, {"sub": sub, "attacks": [{"target": ship, "distance": 3}]})
    with pytest.raises(RuleError, match="Torpedoes can only target ships"):
        use(g, tc, {"sub": sub, "attacks": [{"target": "red:1 Fox", "distance": 1}]})
    with pytest.raises(RuleError, match=r"Give 1 to 2 torpedo attack\(s\)"):
        use(g, tc, {"sub": sub, "attacks": attacks + attacks})
    ev = use(g, tc, {"sub": sub, "attacks": attacks}, Dice(3, 8, 4))
    # no ASW on the T-76: straight to the torpedo; the T-55 searches first (detect 8 > 7 misses), then the torpedo
    assert g["units"][ship]["hp"] == 1 and g["units"][asw_ship]["hp"] == 1 and tf_ap(g) == [2, 3]
    assert "T-55-102 is ASW-capable and searches first" in blob(ev) and "not detected" in blob(ev)
    assert g["cards"][tc]["status"] == "spent"
    tc = give(g, "blue", "torpedo_attack")
    ev = use(g, tc, {"sub": sub, "attacks": attacks[::-1]}, Dice(1, 1))               # the ASW ship finds and sinks the sub first
    assert g["units"][sub]["hp"] == 0 and "Torpedo not fired" in blob(ev) and tf_ap(g) == [1, 3]   # the 2nd attack never happens
    g2 = game(["1:1 Charlie", "Virginia"], ["T-76-201"], blue2=[], ap=PER_TF)
    engine.umpire_edit(g2, CAT, {"what": "active_tf", "value": 1})
    with pytest.raises(RuleError, match="which is acting"):                           # the sub must be in the acting task force
        use(g2, give(g2, "red", "torpedo_attack"), {"sub": "blue:Virginia", "attacks": [{"target": "red:T-76-201", "distance": 1}]})


def test_p8a_options_and_asw_kill_13():
    g = big_game()
    p8 = give(g, "blue", "p8a")
    with pytest.raises(RuleError, match="Choose an option"):
        use(g, p8, {})
    ev = use(g, p8, {"option": 0}, Dice(14))
    assert any(e["text"].startswith("TABLE: Reveal up to 4 naval units") for e in ev) and g["cards"][p8]["status"] == "used"
    with pytest.raises(RuleError, match="already used this turn"):
        use(g, p8, {"option": 0}, Dice())
    next_turn(g)
    ev = use(g, p8, {"option": 1}, Dice(12))
    assert "rolled 12 > 11, no effect" in blob(ev)
    next_turn(g)
    with pytest.raises(RuleError, match=r"Pick 1 to 4 enemy submarine\(s\)"):
        use(g, p8, {"option": 2, "subs": []})
    with pytest.raises(RuleError, match="is not a submarine"):
        use(g, p8, {"option": 2, "subs": ["red:1 Fox"]})
    # Sui-1 (detect 13): detected on 13, killed on 13 (the card's kill roll, not 10). Shang II (16): 17 is not detected.
    ev = use(g, p8, {"option": 2, "subs": ["red:Sui-1", "red:Shang II"]}, Dice(13, 13, 17))
    assert g["units"]["red:Sui-1"]["hp"] == 0 and g["units"]["red:Shang II"]["hp"] == 1
    assert "ASW attack roll 13 ≤ 13" in blob(ev) and "P-8A surveillance ASW: detect roll 17 > 16" in blob(ev)
    next_turn(g)
    ev = use(g, p8, {"option": 2, "subs": ["red:Sui-2"]}, Dice(2, 14))
    assert "ASW attack roll 14 > 13: Sui-2 evades" in blob(ev) and g["units"]["red:Sui-2"]["hp"] == 1


def test_once_per_turn_reset_in_begin_turn():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"])
    p8 = give(g, "blue", "p8a")
    use(g, p8, {"option": 0}, Dice(20))
    assert g["cards"][p8]["status"] == "used"
    with pytest.raises(RuleError, match="P-8A surveillance was already used this turn"):
        use(g, p8, {"option": 0}, Dice())
    spent = give(g, "blue", "pao")
    use(g, spent, {}, Dice(10))
    assert g["cards"][spent]["status"] == "spent"
    advance(g)                                                                        # begin_turn resets used cards only
    assert g["cards"][p8]["status"] == "ready" and g["cards"][spent]["status"] == "spent"
    cards.umpire_card_edit(g, CAT, CC, {"what": "card_status", "card": p8, "value": "used"})
    assert g["cards"][p8]["status"] == "used"


def test_card_dies_with_host():
    # by LRS: the unrevealed THAAD dies quietly with its host
    g = game(["1:1 Delta"], ["T-55-103"])
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 3}], [], Dice(5, 5, 5))
    assert g["units"]["blue:1:1 Delta"]["hp"] == 0
    sweep = cards.sweep(g, CC)                                                        # no hit lines were shown (e.g. an umpire kill)
    assert g["cards"][thaad]["status"] == "destroyed" and sweep[0]["text"] == "THAAD destroyed with 1:1 Delta"
    assert sweep[0]["team"] == "blue" and sweep[0].get("public") is None              # unplayed card: private, no public text
    assert not g["units"]["blue:1:1 Delta"]["card_weapons"] and f"{thaad}.s" not in g["units"]["blue:1:1 Delta"]["supply"]
    assert not g["modifiers"] and ev
    # by ASW: a card on a submarine (custom card)
    cc = catalog_plus(card_data(id="subcard", name="Sub kit", kind="persistent", uses=None, attach={"categories": ["sub"]},
                                on_attach=[{"type": "attach_bonus", "hp": 1}]))
    g = game(["Virginia"], ["T-55-102"])
    kit = give(g, "blue", "subcard", "blue:Virginia", cc=cc)
    assert g["units"]["blue:Virginia"]["hp"] == 2
    acting_red(g)
    engine.asw_attack(g, CAT, "red:T-55-102", "blue:Virginia", Dice(1, 1))
    assert g["units"]["blue:Virginia"]["hp"] == 0
    assert "Sub kit destroyed with Virginia" in blob(cards.sweep(g, cc)) and g["cards"][kit]["status"] == "destroyed"
    # by umpire HP 0, with a revealed card: the event is public
    g = game(["1:1 Delta"], ["T-55-103"])
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    g["cards"][thaad]["revealed"] = True
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "blue:1:1 Delta", "field": "hp", "value": 0})
    sweep = cards.sweep(g, CC)
    assert g["cards"][thaad]["status"] == "destroyed" and "team" not in sweep[0]


def test_destroyed_card_removes_host_weapons_and_clamps_hp():
    g = game(["1:1 Delta", "1 Alpha"], ["1 Fox"])
    delta = g["units"]["blue:1:1 Delta"]
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    ugv = give(g, "blue", "ugv", "blue:1 Alpha")
    assert delta["hp"] == 3 and len(engine.unit_weapons(CAT, delta)) == 3
    cards.umpire_card_edit(g, CAT, CC, {"what": "card_hp", "card": thaad, "value": 0})   # destroyed
    assert g["cards"][thaad]["status"] == "destroyed" and delta["hp"] == 2 and engine.max_hp(CAT, delta) == 2   # HP clamped to the new maximum
    assert len(engine.unit_weapons(CAT, delta)) == 2 and f"{thaad}.s" not in delta["supply"] and delta["card_slots"] == []
    alpha = g["units"]["blue:1 Alpha"]
    assert alpha["hp"] == 4
    cards.umpire_card_edit(g, CAT, CC, {"what": "card_remove", "card": ugv})
    assert alpha["hp"] == 2 and ugv not in g["cards"] and g["modifiers"] == []
    cards.umpire_card_edit(g, CAT, CC, {"what": "card_hp", "card": give(g, "blue", "ugv", "blue:1 Alpha"), "value": 0})
    assert alpha["hp"] == 2


def test_card_use_costs_ap_plus_extra():
    cc = catalog_plus(
        card_data(id="cyber", name="Offensive cyber", extra_ap=1, effects=[{"type": "network_delta", "who": "enemy", "delta": 1}]),
        card_data(id="mine", name="Sea mine", timing="reaction", kind="persistent", uses="unlimited",
                  effects=[{"type": "instruction", "text": "Mine."}]))
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    use(g, give(g, "blue", "joint_fires"))
    assert tf_ap(g) == [5, 3]                                                         # 1 AP
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    ev = use(g, give(g, "blue", "cyber", cc=cc), {}, cc=cc)
    assert tf_ap(g) == [1, 3] and "Offensive cyber: 2 AP spent, 1 left" in blob(ev)   # 1 + extra_ap
    before = copy.deepcopy(g)
    with pytest.raises(RuleError, match="Not enough action points: Offensive cyber costs 2 AP, TF Miami has 1 left"):
        use(g, give(g, "blue", "cyber", cc=cc), {}, cc=cc)
    assert g["network"] == before["network"] and tf_ap(g) == [1, 3]
    mine = give(g, "blue", "mine", cc=cc)
    acting_red(g)                                                                     # a reaction card works in the enemy's activation, free
    ev = use(g, mine, {}, cc=cc)
    assert tf_ap(g) == [1, 3] and "TABLE: Mine." in blob(ev) and g["cards"][mine]["status"] == "ready"
    with pytest.raises(RuleError, match="It is Red's activation"):                   # an action card is not
        use(g, give(g, "blue", "joint_fires"))


def test_card_lock_blocks_hand_cards():
    cc = catalog_plus(card_data(id="tool", name="Field kit", kind="persistent", uses="per_turn", attach={"categories": ["ground"]},
                                effects=[{"type": "instruction", "text": "Kit."}]),
                      card_data(id="lock", name="Offensive cyber", effects=[
                          {"type": "modifier", "kinds": ["card_lock"], "delta": 0, "who": "enemy", "duration": "turn"}]),
                      card_data(id="lockall", name="Total lock", effects=[
                          {"type": "modifier", "kinds": ["card_lock"], "delta": 0, "who": "enemy", "duration": "turn", "block": "all"}]))
    g = game(["1 Alpha"], ["1 Fox"])
    tool = give(g, "blue", "tool", "blue:1 Alpha", cc=cc)
    hand = give(g, "blue", "joint_fires", cc=cc)
    acting_red(g)
    use(g, give(g, "red", "lock", cc=cc), {}, cc=cc)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    with pytest.raises(RuleError, match="Joint Fires is blocked by Offensive cyber"):
        use(g, hand, {}, cc=cc)
    use(g, tool, {}, cc=cc)                                                           # an attached card is not a hand card
    next_turn(g)
    use(g, hand, {}, cc=cc)                                                           # the lock ended with the turn
    g = game(["1 Alpha"], ["1 Fox"])
    tool = give(g, "blue", "tool", "blue:1 Alpha", cc=cc)
    acting_red(g)
    use(g, give(g, "red", "lockall", cc=cc), {}, cc=cc)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    with pytest.raises(RuleError, match="Field kit is blocked by Total lock"):
        use(g, tool, {}, cc=cc)


def test_reveal_triggers():
    g = game(["1:1 Delta", "1:1 Charlie", "1 Alpha"], ["T-55-103", "1 Fox"])
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    prsm = give(g, "blue", "prsm", "blue:1:1 Charlie")
    ugv = give(g, "blue", "ugv", "blue:1 Alpha")
    joint = give(g, "blue", "joint_fires")
    hidden = lambda *ids: all(not g["cards"][i]["revealed"] for i in ids)
    assert hidden(thaad, prsm, ugv, joint)
    ev = use(g, joint)                                                                # 1. used: revealed at once
    assert g["cards"][joint]["revealed"] and hidden(thaad, prsm, ugv)
    engine.long_range_strike(g, CAT, [{"shooter": "blue:1:1 Charlie", "weapon": "prsm", "target": "red:1 Fox", "shots": 1}], [], Dice(20))
    assert g["cards"][prsm]["revealed"] and hidden(thaad, ugv)                        # 2. a weapon it grants fired
    ev = engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 0}, Dice(20))
    assert g["cards"][ugv]["revealed"] and hidden(thaad) and "UGV +5" in blob(ev)    # 3. a modifier changed a roll
    acting_red(g)
    engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 1}], [], Dice(5))
    ev = cards.sweep(g, CC)                                                           # 4. its host lost HP while the bonus HP is present
    assert g["units"]["blue:1:1 Delta"]["hp"] == 2 and g["cards"][thaad]["revealed"]
    assert ev[0]["text"] == "1:1 Delta's THAAD is revealed (extra HP)" and "team" not in ev[0]
    assert g["cards"][thaad]["host_hp"] == 2
    g["cards"][thaad]["status"] = "ready"
    cards.nullify_card(g, CC, g["cards"][thaad], "turn")
    cards.sweep(g, CC)
    assert all(g["cards"][i]["revealed"] for i in (thaad, prsm, ugv, joint))          # it never goes back to false
    # an HP edit by the umpire is not a hit, and a unit with no bonus HP card reveals nothing
    g = game(["1:1 Delta"], ["1 Fox"])
    t2 = give(g, "blue", "thaad", "blue:1:1 Delta")
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "blue:1:1 Delta", "field": "hp", "value": 1})
    assert cards.sweep(g, CC) == [] and not g["cards"][t2]["revealed"]


def test_cut_the_link_and_attack_on_c2_generic():
    cc = catalog_plus(
        card_data(id="cut", name="Cut the link", effects=[{"type": "hand_random", "action": "discard"}]),
        card_data(id="c2", name="Attack on C2", effects=[{"type": "hand_random", "action": "nullify", "duration": "turn"}]),
        card_data(id="peek", name="Peek", effects=[{"type": "hand_random", "action": "reveal"}]))
    g = game(["1 Alpha"], ["1 Fox"])
    cut = give(g, "blue", "cut", cc=cc)
    ev = use(g, cut, {}, Dice(), cc=cc)
    assert "Red has no cards in hand: no effect" in blob(ev)                          # nothing to pick
    r1, r2, r3 = (give(g, "red", c, cc=cc) for c in ("joint_fires", "pao", "prsm"))
    g["cards"][r3]["host"] = "red:1 Fox"                                              # attached: not in the hand
    g["cards"][r1]["status"] = "used"                                                 # ready or used both count
    ev = use(g, give(g, "blue", "cut", cc=cc), {}, Dice(2), cc=cc)                    # randint(1, 2) → the 2nd card in the hand
    assert g["cards"][r2]["status"] == "discarded" and g["cards"][r2]["revealed"] and not g["cards"][r1]["revealed"]
    assert "Public affairs officer is discarded" in blob(ev) and all("team" not in e for e in ev)   # named publicly
    ev = use(g, give(g, "blue", "c2", cc=cc), {}, Dice(1), cc=cc)
    assert g["cards"][r1]["nullified_until"] == 1 and g["cards"][r1]["revealed"] and "Joint Fires is nullified until turn 2" in blob(ev)
    r4 = give(g, "red", "vbat", cc=cc)                                                # the hand is now: the nullified Joint Fires, V-BAT
    ev = use(g, give(g, "blue", "peek", cc=cc), {}, Dice(2), cc=cc)
    assert g["cards"][r4]["revealed"] and "V-BAT is revealed (revealed by Peek)" in blob(ev)


def test_migrate_adds_card_fields():
    g = game(["1 Alpha"], ["1 Fox"])
    for key in ("cards", "next_card", "card_seq", "modifiers", "next_modifier", "scheduled", "buy_team"):
        del g[key]
    g["phase"] = "engage"
    engine.migrate(g)
    assert g["cards"] == {} and g["next_card"] == 1 and g["card_seq"] == {"blue": 1, "red": 1} and g["modifiers"] == [] and g["next_modifier"] == 1
    assert g["scheduled"] == [] and g["buy_team"] is None and g["phase"] == "engage"  # an old save keeps its phase
    old = game(["1 Alpha"], ["1 Fox"])
    for key in ("cards", "modifiers", "phase", "buy_team"):
        del old[key]
    engine.migrate(old)
    assert old["phase"] == "engage" and old["buy_team"] is None
    engine.long_range_strike(old, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}], [], Dice(20))


# ---------------------------------------------------------------- the Api: what each team may see

def api_with_cards(tmp_path):
    """Situation 1: Blue buys THAAD and PRSM (all 6 CP), attaches them (THAAD on 1:1 Delta in TF SF, PRSM on 1:1 Charlie in
    TF Miami), ends buying and sets the order Miami (B), Shanghai (R), SF (B), Beijing (R). Returns (api, thaad uid, prsm uid)."""
    api = api_buy(tmp_path)
    api.handoff("blue")
    for c in ("thaad", "prsm"):
        assert api.action("buy_card", {"card": c})["ok"]
    assert api.action("attach_card", {"card": "c1", "unit": "blue:1:1 Delta"})["ok"]
    assert api.action("attach_card", {"card": "c3", "unit": "blue:1:1 Charlie"})["ok"]   # V0.92: Blue's uids are odd (c1, c3, ...)
    assert api.action("end_buy", {})["ok"]
    api.handoff("red")                                                                # Red buys next (it buys nothing here)
    assert api.action("end_buy", {})["ok"]
    assert api.action("round_order", {"order": [0, 3, 1, 2]})["ok"]
    return api


SECRETS = ("thaad", "prsm", "card_slots", "card_weapons", "hp_bonus", "next_card", "c1.s", "c3.s", '"c1"', '"c3"')


def assert_no_secrets(data, label):
    text = json.dumps(data).lower()
    for word in SECRETS:
        assert word.lower() not in text, (label, word)


def test_red_sees_no_unplayed_cards(tmp_path):
    api = api_with_cards(tmp_path)
    for viewer in ("red", None):
        view = api.handoff(viewer)["data"]
        assert_no_secrets(view, viewer)                                               # no card name, uid, slot, weapon, counter or count
        assert view["cards"] == [] and view["modifiers"] == [] and "scheduled" not in view
        assert view["command_points"] == {"blue": None, "red": 6 if viewer == "red" else None}   # a drop in CP would give purchases away
        delta = view["units"]["blue:1:1 Delta"]
        assert (delta["hp"], delta["max_hp"], delta["attached"]) == (2, 2, [])        # the host shows its unchanged HP
        assert all("card" not in w for w in delta["weapons"]) and all("card" not in s for s in delta["supplies"])
        assert not any(k in view["units"]["blue:1:1 Charlie"] for k in ("card_slots", "hp_bonus"))
        log = json.dumps(view["log"])
        assert "bought" not in log and "attached" not in log and "Card" not in log   # no buy or attach lines; the entries are gone
        assert "Blue has finished buying" in log
        assert "Turn 1: Blue is buying cards" in log
    mine = api.handoff("blue")["data"]
    assert [c["name"] for c in mine["cards"]] == ["THAAD", "PRSM"] and mine["command_points"] == {"blue": 0, "red": None}
    delta = mine["units"]["blue:1:1 Delta"]
    assert (delta["hp"], delta["max_hp"]) == (3, 3) and delta["attached"][0]["name"] == "THAAD"
    assert any(w.get("card") == "c1" and w["roll"] == 14 and w["left"] == 4 for w in delta["weapons"])
    assert any(s.get("card") == "c1" and s["value"] == 4 for s in delta["supplies"])
    assert "bought THAAD" in json.dumps(mine["log"])
    api.umpire_unlock("1234")
    both = api.game()["data"]
    assert both["command_points"] == {"blue": 0, "red": 6} and len(both["cards"]) == 2   # the umpire sees everything


def test_no_secrets_for_the_other_team_after_any_action(tmp_path):
    """Walk through a whole buy, attach, order and play sequence; after EVERY action the views Red and the handoff gate would get
    contain nothing about Blue's unplayed cards (names, uids, slots, weapons, counters, CP), and neither does their log."""
    api = api_buy(tmp_path)
    steps = [("blue", "buy_card", {"card": "thaad"}), ("blue", "buy_card", {"card": "prsm"}),
             ("blue", "attach_card", {"card": "c1", "unit": "blue:1:1 Delta"}), ("blue", "attach_card", {"card": "c3", "unit": "blue:1:1 Charlie"}),
             ("blue", "end_buy", {}), ("red", "end_buy", {}), (None, "round_order", {"order": [0, 3, 1, 2]}),
             ("blue", "move", {"unit": "blue:1 Alpha"}), ("blue", "initiative", {"delta": 1}), ("blue", "end_engagements", {}),
             ("blue", "end_turn", {})]
    for viewer, kind, payload in steps:
        api.handoff(viewer)
        res = api.action(kind, payload)
        assert res["ok"], (kind, res)
        if res["data"]["game"]["viewer"] != "blue":                                   # the screen moved on: that response is for the next player
            assert_no_secrets(res["data"], f"response to {kind}")
        for other in ("red", None):
            view = api.handoff(other)["data"]
            assert_no_secrets(view, f"{other} view after {kind}")
            assert view["command_points"]["blue"] is None and view["cards"] == []
            assert all(not u["attached"] for u in view["units"].values())
    mine = api.handoff("blue")["data"]
    assert len(mine["cards"]) == 2 and mine["units"]["blue:1:1 Delta"]["max_hp"] == 3  # while Blue still has everything


def test_unrevealed_attachment_hidden_on_host(tmp_path, monkeypatch):
    api = api_with_cards(tmp_path)
    api.handoff("blue")
    assert api.action("end_turn", {})["ok"]                                          # Miami → Shanghai (Red)
    api.handoff("red")
    monkeypatch.setattr(engine, "_system_rng", Dice(5, 5))
    assert api.action("declare_lrs", {"attacks": [{"shooter": "red:3:1 Echo", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 2}]})["ok"]
    api.handoff("blue")
    r = api.action("commit_defense", {"intercepts": []})                              # both hit: 3 → 1
    assert r["ok"] and api._game["units"]["blue:1:1 Delta"]["hp"] == 1
    assert "1:1 Delta's THAAD is revealed (extra HP)" in json.dumps(r["data"]["events"])   # the HP loss revealed it, publicly
    view = api.handoff("red")["data"]
    assert [c["name"] for c in view["cards"]] == ["THAAD"] and view["units"]["blue:1:1 Delta"]["max_hp"] == 3
    assert view["units"]["blue:1:1 Delta"]["hp"] == 1 and any(w.get("card") for w in view["units"]["blue:1:1 Delta"]["weapons"])
    assert "PRSM" not in json.dumps(view) and "prsm" not in json.dumps(view)          # the other card stays hidden
    # ratings: the UGV +5 shows only once revealed
    g = api._game
    ugv = cards.new_card(g, CC, "ugv", "blue")
    cards._attach(g, CAT, CC, ugv, g["units"]["blue:1 Alpha"])
    close = lambda v: next(w for w in v["units"]["blue:1 Alpha"]["weapons"] if w["kind"] == "close")
    assert close(api.handoff("red")["data"])["roll"] == 6 and close(api.handoff("blue")["data"])["roll"] == 11
    ugv["revealed"] = True
    assert close(api.handoff("red")["data"])["roll"] == 11


def test_card_events_redaction(tmp_path):
    api = api_buy(tmp_path)
    api.handoff("blue")
    bought = api.action("buy_card", {"card": "thaad"})
    attached = api.action("attach_card", {"card": "c1", "unit": "blue:1:1 Delta"})
    assert bought["ok"] and attached["ok"]
    for res in (bought, attached):
        assert res["data"]["events"] and "THAAD" in res["data"]["events"][0]["text"]  # the owner sees it
    raw = [engine.ev("info", "Blue bought THAAD", team="blue"), engine.ev("info", "THAAD destroyed with X", team="blue")]
    for view in ("red", None):
        assert Api._redact_events(raw, view) == []                                    # no public text: nothing at all
    assert len(Api._redact_events(raw, "blue")) == 2 and len(Api._redact_events(raw, "all")) == 2
    done = api.action("end_buy", {})                                                  # the screen moves on: the other team's text
    assert done["data"]["events"] == [{"kind": "info", "text": "Blue has finished buying"},
                                      {"kind": "info", "text": "Turn 1: Red is buying cards"}]   # V0.92: Red buys next
    api.handoff("red")
    assert api.action("end_buy", {})["ok"]
    assert api.action("round_order", {"order": [0, 3, 1, 2]})["ok"]
    # umpire edits of an unrevealed card are private; an HP edit of its host is public only as "edited"
    api.umpire_unlock("1234")
    r = api.action("umpire", {"what": "card_add", "team": "blue", "card": "ugv", "host": "blue:1 Alpha"})
    assert r["ok"]
    r = api.action("umpire", {"what": "unit", "unit": "blue:1:1 Delta", "field": "hp", "value": 1})
    assert r["ok"]
    red_view = api.handoff("red")["data"]
    umpire_lines = [e["text"] for entry in red_view["log"] if entry["title"] == "Umpire edit" for e in entry["events"]]
    assert umpire_lines == ["Umpire edited 1:1 Delta's HP"]                          # the card add is gone; the HP edit has a public text
    assert_no_secrets(red_view, "red")
    assert "ugv" not in json.dumps(red_view).lower()
    api.umpire_unlock("1234")
    assert api.action("umpire", {"what": "cp", "team": "red", "value": 3})["ok"]
    texts_red = json.dumps(api.handoff("blue")["data"]["log"])
    assert "Red command points set to 3" not in texts_red                             # CP edits of the other team are private
    assert "Umpire edited Red's command points" in texts_red


def test_card_pending_defender_view(tmp_path, monkeypatch):
    api = api_s1_cards(tmp_path)
    api.handoff("blue")
    payload = {"card": "c1", "targets": [{"unit": "red:3:1 Echo", "shots": 3}, {"unit": "red:T-55-102", "shots": 1}]}
    r = api.action("use_card", payload)
    assert r["ok"] and api._game["pending"]["kind"] == "card"
    assert r["data"]["game"]["viewer"] is None and r["data"]["game"]["screen_team"] == "red"   # the handoff gate
    view = api.handoff("red")["data"]
    assert set(view["pending"]) == {"kind", "attacker", "defender", "card_name", "detection", "bmd_penalty", "ballistic", "tags", "incoming"}
    assert view["pending"]["card_name"] == "B-2 bomber" and view["pending"]["detection"]["detect"] == 4
    assert view["pending"]["bmd_penalty"] is None
    assert view["pending"]["incoming"] == [{"target": "red:3:1 Echo", "name": "3:1 Echo", "shots": 3},
                                           {"target": "red:T-55-102", "name": "T-55-102", "shots": 1}]
    text = json.dumps(view["pending"])
    for word in ("payload", "c1", "targets", "shooter"):
        assert word not in text
    assert [c["name"] for c in view["cards"]] == ["B-2 bomber"]                       # revealed at declaration: the defender may see it
    assert all(u["hidden"] for u in view["units"].values() if u["team"] == "blue")
    assert set(api.handoff(None)["data"]["pending"]) == {"kind", "attacker", "defender"}
    full = api.handoff("blue")["data"]["pending"]
    assert full["payload"]["targets"][0]["shots"] == 3 and full["incoming"][0]["shots"] == 3   # the attacker sees their own declaration
    api.handoff("red")
    monkeypatch.setattr(engine, "_system_rng", Dice(3, 14))                           # detected, then intercepted
    r = api.action("commit_defense", {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}, "intercepts": []})
    assert r["ok"] and api._game["cards"]["c1"]["status"] == "destroyed"
    assert "B-2 bomber intercepted" in json.dumps(r["data"]["events"])
    # LRHW tells the defender about the BMD penalty
    api2 = api_s1_cards(tmp_path / "second", card="lrhw")
    api2.handoff("blue")
    assert api2.action("use_card", {"card": "c1", "targets": [{"unit": "red:T-55-102", "shots": 4}]})["ok"]
    assert api2.handoff("red")["data"]["pending"]["bmd_penalty"] == 8


def api_s1_cards(tmp_path, card="b2"):
    """Situation 1 where Blue bought one card (default the B-2) and the order is set: Miami, Shanghai, SF, Beijing."""
    api = api_buy(tmp_path)
    api.handoff("blue")
    assert api.action("buy_card", {"card": card})["ok"]
    assert api.action("end_buy", {})["ok"]
    api.handoff("red")                                                                # V0.92: Red buys next (nothing here)
    assert api.action("end_buy", {})["ok"]
    assert api.action("round_order", {"order": [0, 3, 1, 2]})["ok"]
    return api


def test_card_viewer_guards(tmp_path):
    api = api_s1_cards(tmp_path)
    payload = {"card": "c1", "targets": [{"unit": "red:3:1 Echo", "shots": 4}]}
    before = plain(api._game)
    steps = len(api._undo)
    for viewer in (None, "red"):                                                      # an unplayed Blue card doesn't exist for them
        api.handoff(viewer)
        assert api.action("use_card", payload)["error"] == "Unknown card: c1"
        assert api.action("attach_card", {"card": "c1", "unit": "blue:1 Alpha"})["error"] == "Unknown card: c1"
        assert api.action("use_card", {**payload, "card": "c9"})["error"] == "Unknown card: c9"   # ... exactly as a card that isn't there
    assert plain(api._game) == before and len(api._undo) == steps                     # a refusal leaves no trace
    api.handoff("blue")
    assert api.action("use_card", {**payload, "card": "c9"})["error"] == "Unknown card: c9"
    assert api.action("use_card", {"card": "c1", "targets": []})["error"].startswith("Assign exactly 4")
    assert api.action("buy_card", {"card": "pao"})["error"].startswith("Cards can only be bought")
    assert api.action("use_card", payload)["ok"]
    assert api.action("commit_defense", {"intercepts": []})["error"] == "Hand the screen to Red first"   # the attacker can't answer
    api.handoff("red")
    assert api.action("use_card", payload)["error"] == "A card use is waiting for Red. Resolve or cancel it first"
    assert api.action("cancel_pending", {})["error"] == "Only the attacking team or the umpire can cancel"
    assert "supply" in api.action("commit_defense", {"intercepts": [{"unit": "red:T-55-102", "weapon": "ada1", "attempts": 99}]})["error"]
    assert api._game["pending"]["kind"] == "card" and api._game["cards"]["c1"]["status"] == "ready"   # a bad defense leaves it waiting
    assert api.action("commit_defense", {"detect": {"unit": "blue:1 Alpha", "weapon": "lrs"}})["ok"] is False
    assert api.action("commit_defense", {"intercepts": []})["ok"] and api._game["cards"]["c1"]["status"] == "spent"


def test_undo_after_card_commit_reverts_declaration(tmp_path, monkeypatch):
    api = api_s1_cards(tmp_path)
    before = plain(api._game)
    api.handoff("blue")
    assert api.action("use_card", {"card": "c1", "targets": [{"unit": "red:3:1 Echo", "shots": 4}]})["ok"]
    api.handoff("red")
    assert api.undo()["error"] == "An engagement is waiting for Red. Use Cancel instead"
    monkeypatch.setattr(engine, "_system_rng", Dice(5, 20, 20, 20, 20))              # not detected; the four shots miss
    r = api.action("commit_defense", {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}, "intercepts": []})
    assert r["ok"] and r["data"]["game"]["viewer"] is None and r["data"]["events"][0]["kind"] == "ap"
    assert api._game["cards"]["c1"]["status"] == "spent"
    api.handoff("blue")                                                               # the result goes back to the acting team
    assert api.undo()["ok"] and plain(api._game) == before                            # one Undo: before the declaration
    assert api._game["cards"]["c1"]["status"] == "ready" and not api._game["cards"]["c1"]["revealed"]


def test_umpire_card_edits(tmp_path):
    api = api_with_cards(tmp_path)
    assert "Only the umpire" in api.action("umpire", {"what": "card_add", "team": "blue", "card": "pao"})["error"]
    api.umpire_unlock("1234")
    ok = lambda **p: api.action("umpire", p)
    assert ok(what="card_add", team="red", card="b2")["ok"]
    new = list(api._game["cards"])[-1]  # the last created card (V0.92: uid numbers are per team, so the highest number is not the newest)
    assert api._game["cards"][new]["owner"] == "red" and api._game["command_points"]["red"] == 6   # no CP spent
    assert ok(what="card_hp", card=new, value=0)["ok"] and api._game["cards"][new]["status"] == "destroyed"
    assert ok(what="card_status", card=new, value="ready")["ok"] and api._game["cards"][new]["status"] == "ready"
    assert ok(what="card_status", card=new, value="bogus")["ok"] is False
    assert ok(what="card_nullify", card=new, value=3)["ok"] and api._game["cards"][new]["nullified_until"] == 3
    assert ok(what="card_nullify", card=new, value="permanent")["ok"] and api._game["cards"][new]["nullified_until"] == "permanent"
    assert ok(what="card_nullify", card=new, value=None)["ok"] and api._game["cards"][new]["nullified_until"] is None
    assert ok(what="card_charges", card=new, value=2)["ok"] and api._game["cards"][new]["charges"] == 2
    assert ok(what="card_add", team="green", card="b2")["ok"] is False
    assert ok(what="card_add", team="blue", card="thaad", host="blue:1 Alpha")["ok"] is False      # wrong category
    host = api._game["units"]["blue:1:1 Delta"]
    assert ok(what="card_hp", card="c1", value=0)["ok"] and host["hp"] == 2 and host["card_weapons"] == []
    assert ok(what="card_remove", card=new)["ok"] and new not in api._game["cards"]
    assert ok(what="card_remove", card="c99")["ok"] is False
    assert ok(what="card_bogus", card="c1")["ok"] is False
    view = api.game()["data"]
    assert any(c["uid"] == "c1" and c["status"] == "destroyed" for c in view["cards"]) and view["umpire"]
    assert api.undo()["ok"]                                                           # umpire edits can be undone


def test_every_sample_card_every_branch():
    """Every sample card, both sides of its check and every option: each branch runs and does what its text says."""
    ids = {"thaad", "prsm", "ugv", "gpi", "b2", "lrhw", "pao", "coord_degradation", "joint_fires", "host_nation_log", "mil_intel",
           "attacking_ai", "vbat", "gps_spoofing", "torpedo_attack", "p8a"}  # the 16 stage-3 sample cards (stage 4 covers the rest)
    seen = set()

    def fresh():
        g = big_game()
        g["network"] = {"blue": 0, "red": 0}
        return g

    def run(card_id, payload, rolls, defense=None):
        """Use a card; a card that waits for Red is then committed with the defense. The rolls feed the one that rolls."""
        g = fresh()
        uid = give(g, "blue", card_id)
        ev = use(g, uid, payload, Dice(*rolls))                                       # a declaration rolls nothing
        if g["pending"]:
            ev += commit(g, defense or {}, Dice(*rolls))
        seen.add(card_id)
        return g, uid, ev

    for cid, host in (("thaad", "blue:1:1 Delta"), ("prsm", "blue:1:1 Charlie"), ("ugv", "blue:1 Alpha"), ("gpi", "blue:DDG-56")):
        g = fresh()                                                                   # attach-only cards: no use button
        uid = give(g, "blue", cid, host)
        with pytest.raises(RuleError, match="only attaches"):
            use(g, uid)
        assert g["cards"][uid]["host"] == host
        seen.add(cid)
    foxes = {"targets": [{"unit": "red:1 Fox", "shots": 2}, {"unit": "red:2 Fox", "shots": 2}]}
    g, uid, ev = run("b2", foxes, [5, 20, 20, 20, 20])                                # no response: fires
    assert "fires 2 × LRS at 1 Fox" in blob(ev) and "fires 2 × LRS at 2 Fox" in blob(ev)
    g, uid, ev = run("b2", foxes, [3, 4], {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}})   # shot down
    assert g["cards"][uid]["status"] == "destroyed"
    g, uid, ev = run("lrhw", {"targets": [{"unit": "red:T-52-172", "shots": 4}]}, [20, 20, 20, 20])
    assert "hits on ≤16" in blob(ev) and g["cards"][uid]["status"] == "spent"
    for roll, delta in ((1, 2), (20, -3)):
        g, uid, ev = run("pao", {}, [roll])
        assert g["influence"] == delta
    for roll, delta in ((2, 4), (12, 0)):
        g, uid, ev = run("coord_degradation", {}, [roll])
        assert g["network"]["red"] == delta
    g, uid, ev = run("joint_fires", {}, [])
    assert tf_ap(g)[0] == 5
    rows = [{"unit": f"blue:{n}", "slot": "s1", "amount": 2} for n in ("1 Alpha", "2 Alpha")]
    g = fresh()
    for n in ("1 Alpha", "2 Alpha"):
        g["units"][f"blue:{n}"]["supply"]["s1"] = 0
    uid = give(g, "blue", "host_nation_log")
    use(g, uid, {"supply": rows})
    assert g["units"]["blue:1 Alpha"]["supply"]["s1"] == 2
    seen.add("host_nation_log")
    for roll, shown in ((14, True), (15, False)):                                     # both sides of the check
        g, uid, ev = run("mil_intel", {}, [roll])
        assert any(e["kind"] == "instruction" for e in ev) is shown
    for opt, roll, ok in ((0, 12, True), (0, 13, False), (1, 12, True), (1, 13, False)):
        g = fresh()
        red = give(g, "red", "attacking_ai")                                          # something for option A to hit
        uid = give(g, "blue", "attacking_ai")
        ev = use(g, uid, {"option": opt}, Dice(roll, 1))
        assert (g["cards"][red]["nullified_until"] == "permanent") == (ok and opt == 0)
        assert (g["network"]["red"] == 3) == (ok and opt == 1)
        seen.add("attacking_ai")
    g, uid, ev = run("vbat", {}, [], {})
    assert g["cards"][uid]["status"] == "spent"                                       # V-BAT is a single use (V0.92 decision 4)
    units = ["red:T-55-102", "red:T-55-103"]
    for opt, roll, ok in ((0, 11, True), (0, 12, False), (1, 11, True), (1, 12, False)):
        g, uid, ev = run("gps_spoofing", {"option": opt, "units": units}, [roll])
        assert any(e["kind"] == "instruction" for e in ev) == (ok and opt == 0) and bool(g["modifiers"]) == (ok and opt == 1)
    g, uid, ev = run("torpedo_attack", {"sub": "blue:Virginia", "attacks": [{"target": "red:T-76-201", "distance": 1}]}, [2])
    assert g["units"]["red:T-76-201"]["hp"] == 1
    for opt, roll, ok in ((0, 14, True), (0, 15, False), (1, 11, True), (1, 12, False)):
        g, uid, ev = run("p8a", {"option": opt}, [roll])
        assert any(e["kind"] == "instruction" for e in ev) is ok
    g, uid, ev = run("p8a", {"option": 2, "subs": ["red:Sui-1"]}, [13, 13])
    assert g["units"]["red:Sui-1"]["hp"] == 0
    assert seen == ids, ids - seen


# ---------------------------------------------------------------- stage 3 review: leaks and lifecycle

def test_intercept_row_on_enemy_unit_gives_the_same_error_whatever_its_weapons():
    """Red can't probe for a hidden card weapon (THAAD) by naming a Blue unit and weapon in its intercept rows."""
    g = game(["1:1 Delta", "1 Alpha"], ["T-55-102"])
    give(g, "blue", "thaad", "blue:1:1 Delta")
    msgs = set()
    for unit, wkey in (("blue:1:1 Delta", "thaad"), ("blue:1:1 Delta", "nope"), ("blue:1 Alpha", "thaad")):
        with pytest.raises(RuleError) as e:
            engine._intercept_pool(g, CAT, [{"unit": unit, "weapon": wkey, "attempts": 1}], {"red"}, {})
        msgs.add(str(e.value).replace(g["units"][unit]["name"], "X"))
    assert msgs == {"X is not on the defending team"}


def test_declared_intercepts_are_spent_when_detection_destroys_the_card():
    g = game(["1:1 Charlie"], ["T-52-172"], ap=PER_TF)
    lrhw = give(g, "blue", "lrhw")
    cc = catalog_plus(card_data(id="b2x", name="B2X", kind="temporary", uses="once", detection={"by": ["fighter"], "detect": 20, "on_detect": "nullify"},
                                effects=[{"type": "card_strike", "shots": 1, "roll": 12}]))
    card = give(g, "blue", "b2x", cc=cc)
    use(g, card, {"targets": [{"unit": "red:T-52-172", "shots": 1}]}, cc=cc)
    before = g["units"]["red:T-52-172"]["supply"]["s2"]
    ev = commit(g, {"detect": {"unit": "red:T-52-172", "weapon": "intercept"}, "intercepts": [{"unit": "red:T-52-172", "weapon": "intercept", "attempts": 2}]}, Dice(2, 2), cc=cc)
    assert g["cards"][card]["nullified_until"] == "permanent"
    assert g["units"]["red:T-52-172"]["supply"]["s2"] == before - 3     # 1 detection + 2 declared attempts
    assert "2 intercept attempt(s) not needed" in blob(ev) and lrhw


def test_kill_after_absorbed_hits_reveals_the_card_but_a_quiet_kill_does_not():
    g = game(["1:1 Delta"], ["T-55-103"])                               # THAAD host: 3 HP, shown as 2/2
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 3}], [], Dice(5, 5, 5))
    assert "hit: 2 HP left" in blob(ev)                                  # Red saw a hit that left more than the 2 it knew about
    sweep = cards.sweep(g, CC, ev)
    assert g["cards"][thaad]["revealed"] and "THAAD is revealed (extra HP)" in blob(sweep)
    assert all("team" not in e for e in sweep)                           # revealed: the destroy line is public too
    g = game(["1:1 Delta"], ["T-55-103"])                               # an umpire kill shows no hit lines: it stays hidden
    thaad = give(g, "blue", "thaad", "blue:1:1 Delta")
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "blue:1:1 Delta", "field": "hp", "value": 0})
    cards.sweep(g, CC, [])
    assert g["cards"][thaad]["status"] == "destroyed" and not g["cards"][thaad]["revealed"]


def test_a_shorter_nullify_never_replaces_a_longer_one():
    g = game(["1:1 Delta"], ["T-55-103"])
    c = cards.get_card(g, give(g, "blue", "pao"))
    cards.nullify_card(g, CC, c, "permanent")
    cards.nullify_card(g, CC, c, "turn")
    assert c["nullified_until"] == "permanent"
    c2 = cards.get_card(g, give(g, "blue", "pao"))
    c2["nullified_until"] = g["turn"] + 3
    cards.nullify_card(g, CC, c2, "turn")
    assert c2["nullified_until"] == g["turn"] + 3


def test_umpire_buy_without_team_is_a_clear_error():
    g = game(["1:1 Delta"], ["T-55-103"])
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "buy"})
    with pytest.raises(RuleError, match="Team must be blue or red"):
        cards.buy_card(g, CC, None, "pao")
