"""V0.91 stage 7 tests: the combined attack, one copy of each card, losses and annihilation, the end screen records.

Helpers come from the earlier stages: Dice (scripted rolls), game() (buy step ended, listed order), api_mem() (Situation 1 on
an Api with a memory storage) and the state invariants.
"""
import copy
import json

import pytest

from lcip import cards, engine
from lcip.api import Api
from lcip.engine import RuleError
from tests.invariants import MemoryStorage, api_before, api_refusal_clean, assert_state, canon, raw, view_as
from tests.test_card_pairs import api_mem
from tests.test_cards import CC, give
from tests.test_engine import CAT, PER_TF, Dice, game, tf_ap


def texts(events):
    return [e["text"] for e in events]


def blob(events):
    return "\n".join(texts(events))


def done(g):
    assert_state(g, CAT, CC, "end of test")


def combo_game(**kw):
    """Blue: two ships, two ground units. Red: a ship (intercepts), two ground units. AP per task force: 3."""
    return game(["DDG-56", "DDGX-101", "1 Alpha", "1:1 Bravo"], ["T-54-573", "1 Fox", "1 Delta"], ap=kw.pop("ap", PER_TF), **kw)


def shoot(shooter, target, shots, weapon="lrs"):
    return {"shooter": f"blue:{shooter}", "weapon": weapon, "target": f"red:{target}", "shots": shots}


def assault(target, *attackers):
    """attackers = (name, shots) pairs."""
    return {"target": f"red:{target}", "attackers": [{"unit": f"blue:{n}", "shots": s} for n, s in attackers]}


# ---------------------------------------------------------------- update 1: the combined attack

def test_declare_attack_spends_and_rolls_nothing(monkeypatch):
    g = combo_game()
    before = copy.deepcopy(g)
    monkeypatch.setattr(engine, "_system_rng", Dice())  # any roll at all fails the test
    ev = engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 2), shoot("DDG-56", "1 Fox", 0), shoot("DDGX-101", "1 Fox", "1")],
                               [assault("1 Delta", ("1 Alpha", 2)), assault("1 Fox", ("1:1 Bravo", 0))])
    assert g["pending"] == {"kind": "attack", "attacker": "blue", "defender": "red",
                            "attacks": [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 2},
                                        {"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}],
                            "assaults": [{"target": "red:1 Delta", "attackers": [{"unit": "blue:1 Alpha", "shots": 2}]}]}
    assert texts(ev) == ["Blue declares an attack: 3 long-range shot(s) at 2 target(s) and 1 close assault(s) with 2 shot(s). "
                         "Waiting for Red to choose intercepts and return fire."]
    after = copy.deepcopy(g)
    after["pending"] = None
    assert after == before  # nothing spent: supply, AP, hp
    with pytest.raises(RuleError, match="An attack is waiting for Red. Resolve or cancel it first"):
        engine.end_turn(g)
    with pytest.raises(RuleError, match="An attack is waiting for Red"):
        engine.declare_lrs(g, CAT, [shoot("DDG-56", "T-54-573", 1)])
    # the text for a close assault keeps its article
    g2 = combo_game()
    engine.declare_close(g2, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")
    with pytest.raises(RuleError, match="A close assault is waiting for Red"):
        engine.end_turn(g2)
    # the whole attack costs 3 AP (two shooters and one assault): refused at declaration when the task force has only 2
    g3 = combo_game()
    g3["task_forces"][0]["ap"] = 2
    with pytest.raises(RuleError, match=r"Not enough action points: Attack costs 3 AP, TF Miami has 2 left"):
        engine.declare_attack(g3, CAT, [shoot("DDG-56", "T-54-573", 1), shoot("DDGX-101", "T-54-573", 1)],
                              [assault("1 Fox", ("1 Alpha", 1))])
    assert g3["pending"] is None
    done(g)


def test_attack_lrs_only_matches_declare_lrs():
    rows = [shoot("DDG-56", "T-54-573", 3), shoot("DDGX-101", "1 Fox", 1)]
    icp = [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 2}]
    a, b = combo_game(), combo_game()
    ev_a = engine.declare_attack(a, CAT, rows, [])
    ev_b = engine.declare_lrs(b, CAT, rows)
    assert texts(ev_a) == texts(ev_b)
    assert a["pending"]["attacks"] == b["pending"]["attacks"]
    dice = (3, 9, 20, 4, 15, 2)
    out_a = engine.commit_defense(a, CAT, {"intercepts": icp}, Dice(*dice))
    out_b = engine.commit_defense(b, CAT, {"intercepts": icp}, Dice(*dice))
    assert texts(out_a) == texts(out_b)
    assert a["units"] == b["units"] and tf_ap(a) == tf_ap(b)


def test_attack_close_only_matches_declare_close():
    rows = [{"unit": "blue:1 Alpha", "shots": 3}, {"unit": "blue:1:1 Bravo", "shots": 2}]
    a, b = combo_game(), combo_game()
    ev_a = engine.declare_attack(a, CAT, [], [{"target": "red:1 Fox", "attackers": rows}])
    ev_b = engine.declare_close(b, CAT, rows, "red:1 Fox")
    assert texts(ev_a) == texts(ev_b)
    dice = (2, 7, 12, 3, 1, 20, 5)
    out_a = engine.commit_defense(a, CAT, {"returns": [{"target": "red:1 Fox", "shots": 2}]}, Dice(*dice))
    out_b = engine.commit_defense(b, CAT, {"shots": 2}, Dice(*dice))
    assert texts(out_a) == texts(out_b)
    assert a["units"] == b["units"] and tf_ap(a) == tf_ap(b)
    assert texts(out_a)[0] == "Close assault: 1 AP spent, 2 left (TF Miami)"


def test_attack_several_assaults_text_and_ap():
    g = combo_game()
    ev = engine.declare_attack(g, CAT, [], [assault("1 Fox", ("1 Alpha", 2)), assault("1 Delta", ("1:1 Bravo", 2))])
    assert texts(ev) == ["Blue declares 2 close assaults: 4 shot(s) at 2 target(s). Waiting for Red to choose return fire."]
    out = engine.commit_defense(g, CAT, {"returns": []}, Dice(*[20] * 4))
    assert texts(out)[0] == "Close assault: 2 AP spent, 1 left (TF Miami)"


def test_attack_resolves_lrs_then_assaults():
    g = combo_game()
    engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 1)], [assault("1 Fox", ("1 Alpha", 2))])
    out = engine.commit_defense(g, CAT, {"intercepts": [], "returns": []}, Dice(3, 2, 3))
    t = texts(out)
    assert t[0] == "Attack: 2 AP spent, 1 left (TF Miami)"
    assert t[1] == "Attack: the long-range strike resolves first, then 1 close assault(s) in the declared order"
    shot = next(i for i, x in enumerate(t) if x.startswith("Shot 1"))
    assert shot < t.index("Exchange 1")
    assert g["units"]["red:T-54-573"]["hp"] == 1 and g["units"]["red:1 Fox"]["hp"] == 0
    assert tf_ap(g)[0] == 1
    assert g["units"]["blue:DDG-56"]["supply"]["s1"] == 9 and g["units"]["blue:1 Alpha"]["supply"]["s1"] == 3
    done(g)


def test_assault_called_off_when_strike_kills_target():
    g = combo_game()
    engine.declare_attack(g, CAT, [shoot("DDGX-101", "1 Fox", 2)], [assault("1 Fox", ("1 Alpha", 2))])
    out = engine.commit_defense(g, CAT, {"returns": [{"target": "red:1 Fox", "shots": 3}]}, Dice(1, 1))
    assert "1 Fox is already destroyed: the close assault on it is called off; its 2 declared shot(s) are still spent" in texts(out)
    assert "Exchange 1" not in texts(out)
    assert g["units"]["blue:1 Alpha"]["supply"]["s1"] == 3          # the assault's supply is spent
    assert g["units"]["red:1 Fox"]["supply"]["s1"] == 2             # and so is the defender's return fire
    done(g)


def test_attack_return_fire_kills_attacker_of_the_next_assault():
    g = combo_game()
    g["units"]["blue:1 Alpha"]["hp"] = 1
    engine.declare_attack(g, CAT, [], [assault("1 Fox", ("1 Alpha", 1)), assault("1 Delta", ("1 Alpha", 2), ("1:1 Bravo", 1))])
    # assault 1: Alpha misses (20), Fox returns and hits Alpha (1) -> dead. Assault 2: Alpha is dead, Bravo fires once (20, miss)
    out = engine.commit_defense(g, CAT, {"returns": [{"target": "red:1 Fox", "shots": 1}]}, Dice(20, 1, 20))
    assert g["units"]["blue:1 Alpha"]["hp"] == 0
    assert texts(out).count("All attacking units destroyed: the attack stops") == 1  # only assault 1 lost all its attackers
    assert sum(1 for x in texts(out) if x.startswith("1 Alpha rolled")) == 1       # in assault 2 the dead Alpha does not fire
    assert sum(1 for x in texts(out) if x.startswith("1:1 Bravo rolled")) == 1
    assert g["units"]["blue:1 Alpha"]["supply"]["s1"] == 5 - 3     # all its declared shots (1 + 2) were spent
    done(g)


def test_assault_with_only_dead_attackers_writes_no_attack_record():
    """Return fire in assault 1 kills the only attacker of assault 2: that assault never happens, so it is not an attack
    for the end screen (a Pk-0 record would pull the average down)."""
    g = combo_game()
    g["units"]["blue:1 Alpha"]["hp"] = 1
    engine.declare_attack(g, CAT, [], [assault("1 Fox", ("1 Alpha", 1)), assault("1 Delta", ("1 Alpha", 2))])
    engine.commit_defense(g, CAT, {"returns": [{"target": "red:1 Fox", "shots": 1}]}, Dice(20, 1))
    assert g["units"]["blue:1 Alpha"]["hp"] == 0
    assert [(r["kind"], r["target"]) for r in g["attack_log"]] == [("close", "red:1 Fox")]


def test_one_unit_fires_and_assaults_pays_two_ap():
    g = combo_game()
    engine.declare_attack(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:T-54-573", "shots": 1}],
                          [assault("1 Fox", ("1 Alpha", 1))])
    out = engine.commit_defense(g, CAT, {}, Dice(20, 20))
    assert texts(out)[0] == "Attack: 2 AP spent, 1 left (TF Miami)"
    assert g["units"]["blue:1 Alpha"]["supply"] == {"s1": 4, "s2": 0}


def test_attack_supply_summed():
    g = combo_game()
    # 1 Alpha has 5 close rolls: two assaults of 3 each are fine alone but not together
    with pytest.raises(RuleError, match="1 Alpha needs 6 .* supply but has 5"):
        engine.declare_attack(g, CAT, [], [assault("1 Fox", ("1 Alpha", 3)), assault("1 Delta", ("1 Alpha", 3))])
    assert g["pending"] is None
    # the defender's side: a unit that both intercepts and returns fire draws on one supply slot
    g = combo_game()
    fox = g["units"]["red:1 Fox"]
    fox["card_weapons"] = [{"key": "icp", "kind": "intercept", "label": "Icp", "roll": 10, "supply": "s1", "card": None, "off": False}]
    engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 1)], [assault("1 Fox", ("1 Alpha", 1))])
    before = canon(g)
    bad = {"intercepts": [{"unit": "red:1 Fox", "weapon": "icp", "attempts": 3}], "returns": [{"target": "red:1 Fox", "shots": 3}]}
    with pytest.raises(RuleError, match="1 Fox needs 6 .* supply but has 5"):
        engine.commit_defense(g, CAT, bad, Dice())
    assert canon(g) == before and g["pending"]["kind"] == "attack"   # the engagement stays waiting, nothing spent
    good = {"intercepts": [{"unit": "red:1 Fox", "weapon": "icp", "attempts": 2}], "returns": [{"target": "red:1 Fox", "shots": 3}]}
    engine.commit_defense(g, CAT, good, Dice(*[20] * 5))
    assert g["units"]["red:1 Fox"]["supply"]["s1"] == 0 and g["pending"] is None


def test_attack_refusals():
    g = combo_game()
    with pytest.raises(RuleError, match="Enter at least one shot"):
        engine.declare_attack(g, CAT, [], [])
    with pytest.raises(RuleError, match="Enter at least one shot"):
        engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 0)], [assault("1 Fox", ("1 Alpha", 0))])
    with pytest.raises(RuleError, match="1 Fox is assaulted twice: put all its attackers in one assault"):
        engine.declare_attack(g, CAT, [], [assault("1 Fox", ("1 Alpha", 1)), assault("1 Fox", ("1:1 Bravo", 1))])
    with pytest.raises(RuleError, match="has no close assault weapon"):
        engine.declare_attack(g, CAT, [], [assault("1 Fox", ("DDG-56", 1))])
    assert g["pending"] is None
    engine.declare_attack(g, CAT, [], [assault("1 Fox", ("1 Alpha", 1))])
    with pytest.raises(RuleError, match="Nothing to intercept: no long-range shots are incoming"):
        engine.commit_defense(g, CAT, {"intercepts": [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 1}]}, Dice())
    with pytest.raises(RuleError, match="1 Delta is not being assaulted"):
        engine.commit_defense(g, CAT, {"returns": [{"target": "red:1 Delta", "shots": 1}]}, Dice())
    assert g["pending"]["kind"] == "attack"
    engine.commit_defense(g, CAT, {"intercepts": [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 0}]}, Dice(20))
    done(g)


def test_interceptor_that_is_also_a_target_dies():
    """An interceptor ship shot dead by the strike stops intercepting: the later attempts are skipped."""
    g = combo_game()
    g["units"]["red:T-54-573"]["hp"] = 1
    engine.declare_attack(g, CAT, [shoot("DDGX-101", "T-54-573", 2)], [])
    icp = [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 2}]
    # shot 1 on target (1), the ship's intercept fails (20) -> dead. Shot 2: target already destroyed
    out = engine.commit_defense(g, CAT, {"intercepts": icp}, Dice(1, 20))
    assert g["units"]["red:T-54-573"]["hp"] == 0
    assert "T-54-573 already destroyed: 1 shot(s) wasted; their supply is still spent" in texts(out)


def test_old_pending_kinds_load_and_resolve():
    for payload, kind in (({"intercepts": []}, "lrs"), ({"shots": 1}, "close"), ({"returns": [{"target": "red:1 Fox", "shots": 1}]}, "close"),
                          ({"intercepts": [], "returns": []}, "lrs")):
        g = combo_game()
        if kind == "lrs":
            engine.declare_lrs(g, CAT, [shoot("DDG-56", "1 Fox", 1)])
        else:
            engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")
        g = json.loads(json.dumps(g))  # a raw save
        engine.migrate(g)
        assert g["pending"]["kind"] == kind
        engine.commit_defense(g, CAT, payload, Dice(20, 20))
        assert g["pending"] is None
    a = combo_game()
    engine.declare_close(a, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")
    engine.commit_defense(a, CAT, {"returns": [{"target": "red:1 Fox", "shots": 1}]}, Dice(20, 20))
    assert a["units"]["red:1 Fox"]["supply"]["s1"] == 4            # the return row was read as the defender's shots


def test_attack_cancel_undo_and_viewer():
    api = api_mem()
    g = api._game
    rows = {"attacks": [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 1}], "assaults": []}
    raw(api, "handoff", "red")
    before = api_before(api)
    with pytest.raises(RuleError, match="Hand the screen to Blue first"):
        raw(api, "action", "declare_attack", rows)
    api_refusal_clean(api, before)
    raw(api, "handoff", "blue")
    res = raw(api, "action", "declare_attack", rows)
    assert g["pending"]["kind"] == "attack" and res["game"]["pending"]["kind"] == "attack"
    assert api._game["log"][-1]["title"] == "Attack declared"
    assert api._viewer is None  # the declaration hands the screen over: nobody holds it until Red confirms
    with pytest.raises(RuleError, match="Hand the screen to Red first"):
        raw(api, "action", "commit_defense", {})
    with pytest.raises(RuleError, match="An engagement is waiting for Red"):
        raw(api, "undo")
    raw(api, "handoff", "blue")
    raw(api, "action", "cancel_pending", {})
    assert g["pending"] is None and g["units"]["blue:1 Alpha"]["supply"] == {"s1": 5, "s2": 1} and tf_ap(g)[0] == 3
    # declare again, resolve, and one Undo goes back to before the declaration
    start = canon(api._game)
    raw(api, "handoff", "blue")
    raw(api, "action", "declare_attack", rows)
    raw(api, "handoff", "red")
    out = raw(api, "action", "commit_defense", {"intercepts": [], "returns": []})
    assert api._game["log"][-1]["title"] == "Attack" and api._game["pending"] is None
    assert any(e["text"].startswith("Attack: 1 AP spent") or e["text"].startswith("Long-range strike: 1 AP spent") for e in out["events"])
    raw(api, "handoff", "blue")
    raw(api, "undo")
    assert canon(api._game) == start


def test_defender_view_of_attack():
    api = api_mem()
    raw(api, "handoff", "blue")
    raw(api, "action", "declare_attack", {
        "attacks": [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:1 Delta", "shots": 2},
                    {"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Delta", "shots": 1}],
        "assaults": [{"target": "red:1 Alpha", "attackers": [{"unit": "blue:1:1 Bravo", "shots": 3}]}]})
    for viewer, full in (("red", False), ("blue", True)):
        raw(api, "handoff", viewer)
        p = raw(api, "game")["pending"]
        assert set(p) == ({"kind", "attacker", "defender", "attacks", "assaults", "incoming"} if full else {"kind", "attacker", "defender", "incoming"})
    raw(api, "handoff", "red")
    p = raw(api, "game")["pending"]
    assert p["incoming"]["strikes"] == [{"target": "red:1 Delta", "name": "1 Delta", "shots": 3}]
    assert p["incoming"]["assaults"] == [{"target": "red:1 Alpha", "name": "1 Alpha", "shots": 3,
                                          "attackers": [{"unit": "blue:1:1 Bravo", "name": "1:1 Bravo"}]}]
    dump = json.dumps(p)
    assert "shooter" not in dump and "weapon" not in dump and "Charlie" not in dump
    raw(api, "handoff", None)
    assert set(raw(api, "game")["pending"]) == {"kind", "attacker", "defender"}


# ---------------------------------------------------------------- update 2: one copy of each card

def buy_game(cp=50, ada=False):
    """A game in Blue's turn-1 buy step with plenty of command points (Situation 1 task forces). The spec's buy_game() has no
    Blue air defense unit, so THAAD has no host there (V0.93 carry check); pass ada=True to add 1:1 Delta as a carrier."""
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 10, "red_wins_at": -10},
          "command_points": {"start": {"blue": cp, "red": 0}, "grants": []},
          "task_forces": [{"name": "TF Miami", "team": "blue", "units": ["blue:1 Alpha", "blue:DDG-56", "blue:1:1 Charlie"] + (["blue:1:1 Delta"] if ada else [])},
                          {"name": "TF Beijing", "team": "red", "units": ["red:1 Fox", "red:T-54-573"]}]}
    g = engine.new_game(CAT, sc, "t", cc=CC)
    assert g["phase"] == "buy" and g["buy_team"] == "blue"
    return g


def buy(g, card_id, cc=CC):
    return cards.buy_card(g, cc, "blue", card_id)


def to_turn3(g):
    """The next buy step: turn 3, Blue buying (an umpire edit, so no CP grant)."""
    engine.umpire_edit(g, CAT, {"what": "turn", "value": 3})
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "buy"})


def set_held(g, how):
    """Put the single card of the game into one of the 'still held' states; returns the expected `where`."""
    c = next(iter(g["cards"].values()))
    if how == "ready":
        return "in hand"
    if how == "used":
        c["status"] = "used"
        return "used this turn"
    if how == "attached":
        engine.umpire_edit(g, CAT, {"what": "phase", "value": "buy"})
        cards.attach_card(g, CAT, CC, c["uid"], "blue:1 Alpha")
        return "on 1 Alpha"
    if how == "deployed":
        c["status"], c["deployed"] = "spent", True
        return "deployed"
    if how == "nullified":
        c["nullified_until"] = 3
        return "nullified until turn 4"
    raise AssertionError(how)


@pytest.mark.parametrize("how, card_id", [("ready", "osint"), ("used", "cap"), ("attached", "ugv"), ("deployed", "helo_asw"), ("nullified", "cap")])
def test_buy_refuses_held_copy(how, card_id):
    g = buy_game(ada=True)
    buy(g, card_id)
    where = set_held(g, how)
    name = CC.cards[card_id]["name"]
    before = canon(g)
    with pytest.raises(RuleError) as e:
        buy(g, card_id)
    assert str(e.value) == (f"Blue already holds {name} ({where}). A team holds one copy of each card: "
                            "buy it again once it is used up, destroyed or discarded")
    assert canon(g) == before  # nothing spent: the refusal comes before the CP check
    assert g["command_points"]["blue"] == 50 - CC.cards[card_id]["cost"]


@pytest.mark.parametrize("how", ["spent", "destroyed", "discarded", "permanent"])
def test_buy_again_after_gone(how):
    g = buy_game(ada=True)
    buy(g, "osint")
    c = next(iter(g["cards"].values()))
    assert c["bought_turn"] == 1
    if how == "spent":
        c["status"] = "spent"
    elif how == "destroyed":
        cards.destroy_card(g, CC, c)
    elif how == "discarded":
        cards.discard_card(g, CC, c)
    else:
        cards.nullify_card(g, CC, c, "permanent")
    assert cards.card_gone(g, c)
    to_turn3(g)
    buy(g, "osint")
    assert len(g["cards"]) == 2 and g["cards"]["c3"]["bought_turn"] == 3  # Blue's second card is c3 (V0.92)
    with pytest.raises(RuleError, match="already holds"):
        buy(g, "osint")  # the new copy is held again, in the same step
    done(g)


def test_card_gone_edges():
    g = buy_game(ada=True)
    buy(g, "cap")
    c = g["cards"]["c1"]
    for status, deployed, null, gone in (("ready", False, None, False), ("used", False, None, False), ("spent", False, None, True),
                                         ("spent", True, None, False), ("destroyed", False, None, True), ("discarded", False, None, True),
                                         ("ready", False, "permanent", True), ("ready", False, 5, False)):
        c["status"], c["deployed"], c["nullified_until"] = status, deployed, null
        assert cards.card_gone(g, c) is gone, (status, deployed, null)


def test_shop_reasons_private():
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 1")
    raw(api, "handoff", "blue")
    shop = raw(api, "game")["shop"]
    assert shop and all(v is None for v in shop.values()) and "gator" in shop
    raw(api, "action", "buy_card", {"card": "gator"})
    raw(api, "handoff", "blue")
    assert raw(api, "game")["shop"]["gator"] == "in hand"
    assert "shop" not in view_as(api, "red") and "shop" not in view_as(api, None)
    api._umpire = True
    assert raw(api, "game")["shop"]["gator"] == "in hand"  # the umpire sees what Blue's buyer sees
    api._umpire = False
    raw(api, "handoff", "blue")
    with pytest.raises(RuleError, match="already holds"):
        raw(api, "action", "buy_card", {"card": "gator"})
    raw(api, "handoff", "blue")
    raw(api, "action", "attach_card", {"card": "c1", "unit": "blue:1:1 Delta"})  # V0.93: attached in the buy step it was bought in
    raw(api, "handoff", "blue")
    raw(api, "action", "end_buy", {})
    assert "shop" not in raw(api, "game")  # only during the buy step


def test_umpire_card_add_ignores_one_copy():
    g = buy_game(ada=True)
    buy(g, "cap")
    uid = give(g, "blue", "cap")
    assert uid == "c3" and g["cards"][uid]["bought_turn"] is None  # V0.92: Blue uids are odd
    assert len([c for c in g["cards"].values() if c["card"] == "cap"]) == 2


# ---------------------------------------------------------------- updates 3 and 4: losses, influence, annihilation

from tests.test_cards import acting_red, advance, catalog_plus, card_data, commit, use  # noqa: E402
from tests.test_cards_stage4 import big_game4  # noqa: E402


def finish(g, ev=(), cause="test", over_before=False):
    """What Api.action does after every action."""
    return engine.after_action(g, CC, list(ev), over_before=over_before, cause=cause)


def kill(g, *names, side="red", finish_now=True, cause="umpire"):
    """Set units to 0 HP (the umpire's edit), then run the hook. Returns the hook's events."""
    for n in names:
        g["units"][f"{side}:{n}"]["hp"] = 0
    return finish(g, cause=cause) if finish_now else []


def test_three_losses_move_influence():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox", "3 Fox", "1 Alpha"])
    assert kill(g, "1 Fox", "2 Fox") == [] and g["influence"] == 0
    ev = kill(g, "3 Fox")
    assert texts(ev) == ["Red losses reach 3 units: influence 0 → 1"] and g["influence"] == 1 and g["loss_steps"] == {"blue": 0, "red": 1}
    assert "team" not in ev[0]  # public: both teams read the same text
    assert [d["unit"] for d in g["deaths"]] == ["red:1 Fox", "red:2 Fox", "red:3 Fox"]
    h = game(["1 Alpha", "2 Alpha", "3 Alpha", "4 Alpha"], ["1 Fox", "2 Fox"])
    ev = kill(h, "1 Alpha", "2 Alpha", "3 Alpha", side="blue")
    assert texts(ev) == ["Blue losses reach 3 units: influence 0 → -1"] and h["influence"] == -1
    done(g)
    done(h)


@pytest.mark.parametrize("path", ["lrs", "close_defender", "close_attacker", "torpedo", "asw", "mines", "damage_host", "spawned", "umpire", "turn_start"])
def test_every_kill_path_counts(path):
    g = big_game4()
    g["turn"] = 2
    cause, victim = "test", None
    if path == "lrs":
        engine.long_range_strike(g, CAT, [{"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:1:1 Echo", "shots": 2}], [], Dice(1, 1))
        victim = "red:1:1 Echo"
    elif path == "close_defender":
        g["units"]["red:1 Fox"]["hp"] = 1
        engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 0}, Dice(1))
        victim = "red:1 Fox"
    elif path == "close_attacker":
        g["units"]["blue:1 Alpha"]["hp"] = 1
        engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 1}, Dice(20, 1))
        victim = "blue:1 Alpha"
    elif path == "torpedo":
        g["units"]["red:T-76-201"]["hp"] = 1
        engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-76-201", 1, Dice(1))
        victim = "red:T-76-201"
    elif path == "asw":
        engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(1, 1))
        victim = "red:Sui-1"
    elif path == "mines":
        g["units"]["red:T-76-201"]["hp"] = 1
        use(g, give(g, "blue", "maritime_mines"), {"units": ["red:T-76-201"]}, Dice(10))
        victim = "red:T-76-201"
    elif path == "damage_host":
        use(g, give(g, "blue", "combat_engineers", "blue:1 Alpha"), {}, Dice(10, 20))
        victim = "blue:1 Alpha"
    elif path == "spawned":
        use(g, give(g, "blue", "marsoc_halo"), {})
        engine.damage(g["units"]["blue:MARSOC HALO"], [])  # a spawned 1 HP unit is hit
        victim = "blue:MARSOC HALO"
    elif path == "umpire":
        cause = "Umpire edit"
        engine.umpire_edit(g, CAT, {"what": "unit", "unit": "red:3 Fox", "field": "hp", "value": 0})
        victim = "red:3 Fox"
    else:  # a card with a start-of-turn effect that hurts its host
        cc = catalog_plus(card_data(id="bomb", name="Bomb", uses="once", attach={"categories": ["ship"]},
                                    effects=[{"type": "instruction", "text": "x"}], on_turn_start=[{"type": "damage_host", "amount": 3}]))
        cards.umpire_card_edit(g, CAT, cc, {"what": "card_add", "team": "blue", "card": "bomb", "host": "blue:DDG-56"})
        c = g["cards"][list(g["cards"])[-1]]  # V0.92: uids are per team, not next_card - 1
        c["status"], c["deployed"], c["revealed"] = "spent", True, True
        g["phase"] = "resupply"
        for _ in range(len(g["task_forces"])):
            ev = engine.end_turn(g, cc, Dice())
        victim, cause = "blue:DDG-56", "end of turn"
        engine.after_action(g, cc, ev, cause=cause)
        assert [d for d in g["deaths"] if d["unit"] == victim] == [{"unit": victim, "team": "blue", "turn": g["turn"], "cause": cause}]
        return
    finish(g, cause=cause)
    assert [d for d in g["deaths"] if d["unit"] == victim] == [{"unit": victim, "team": victim.split(":")[0], "turn": 2, "cause": cause}]
    assert len(g["deaths"]) >= 1 and not engine.is_alive(g["units"][victim])


def test_milestones_high_water_and_net():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox", "3 Fox", "4 Alpha", "1 Delta", "2 Delta", "3 Delta", "4 Delta"])
    ev = kill(g, "1 Fox", "2 Fox", "3 Fox", "4 Alpha", "1 Delta", "2 Delta")  # two milestones in one action: one move, one event
    assert texts(ev) == ["Red losses reach 3 and 6 units: influence 0 → 2"] and g["loss_steps"]["red"] == 2
    g["units"]["red:1 Fox"]["hp"] = 1  # a revival removes the death record but keeps the milestones
    finish(g, cause="revive")
    assert len(g["deaths"]) == 5 and g["loss_steps"]["red"] == 2 and g["influence"] == 2
    assert kill(g, "1 Fox") == [] and g["influence"] == 2  # back at 6 deaths: already paid
    ev = kill(g, "3 Delta")
    assert texts(ev) == [] and g["loss_steps"]["red"] == 2  # 7 deaths: no new milestone
    # both teams in one action: one meter move (the net), one event, Blue first in the text
    h = game(["1 Alpha", "2 Alpha", "3 Alpha", "4 Alpha", "1 Victor"], ["1 Fox", "2 Fox", "3 Fox", "4 Alpha", "1 Delta"])
    for n in ("1 Alpha", "2 Alpha", "3 Alpha"):
        h["units"][f"blue:{n}"]["hp"] = 0
    ev = kill(h, "1 Fox", "2 Fox", "3 Fox")
    assert texts(ev) == ["Blue losses reach 3 units, Red losses reach 3 units: influence 0 → 0"] and h["loss_steps"] == {"blue": 1, "red": 1}
    done(g)
    done(h)


def test_loss_milestone_influence_win():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox", "3 Fox", "4 Alpha"])
    engine.umpire_edit(g, CAT, {"what": "influence", "value": 9})
    ev = kill(g, "1 Fox", "2 Fox", "3 Fox")
    assert (g["winner"], g["win_reason"], g["influence"]) == ("blue", "influence", 10)
    assert "Blue reaches +10 influence: game over" in texts(ev)
    done(g)


def test_annihilation_win_via_api(monkeypatch):
    api = api_mem()
    g = api._game
    for uid in ("red:1 Alpha", "red:1:1 Kilo", "red:1 Delta", "red:3:1 Echo", "red:T-55-102"):
        g["units"][uid]["hp"] = 0  # only red:1 Lima is left
    monkeypatch.setattr(engine, "_system_rng", Dice(1))
    raw(api, "handoff", "blue")
    raw(api, "action", "declare_attack", {"attacks": [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:1 Lima", "shots": 1}], "assaults": []})
    raw(api, "handoff", "red")
    out = raw(api, "action", "commit_defense", {"intercepts": [], "returns": []})
    assert "All Red units are destroyed: Blue team has won, GG" in texts(out["events"])
    assert (g["winner"], g["win_reason"]) == ("blue", "annihilation") and g["loss_steps"]["red"] == 2 and g["influence"] == 2
    assert out["game"]["winner"] == "blue" and out["game"]["win_reason"] == "annihilation"
    with pytest.raises(RuleError, match="The game is over: Blue won"):
        raw(api, "action", "end_turn", {})
    done(g)


def test_annihilation_counts_only_task_forces_that_can_play():
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 10, "red_wins_at": -10},
          "task_forces": [{"name": "TF A", "team": "blue", "units": ["blue:1 Alpha", "blue:2 Alpha"]},
                          {"name": "TF R", "team": "red", "units": ["red:1 Fox", "red:2 Fox"]},
                          {"name": "TF L", "team": "red", "units": ["red:3 Fox", "red:4 Alpha"], "requires_landing": True}]}
    g = end_buy(engine.new_game(CAT, sc, "t", cc=CC))
    assert finish(g) == [] and g["winner"] is None                      # the game does not end at the start
    ev = kill(g, "1 Fox", "2 Fox")
    assert (g["winner"], g["win_reason"]) == ("blue", "annihilation")  # TF L has not landed: it does not count
    assert "All Red units are destroyed: Blue team has won, GG" in texts(ev)
    h = end_buy(engine.new_game(CAT, sc, "t", cc=CC))
    h["task_forces"][2]["landed"] = True                                # once it has landed, its units keep Red alive
    assert kill(h, "1 Fox", "2 Fox") == [] and h["winner"] is None
    ev = kill(h, "3 Fox", "4 Alpha")
    assert h["winner"] == "blue" and "All Red units are destroyed" in blob(ev)


def end_buy(g):
    while g["phase"] == "buy":
        engine.end_buy(g, CC)
    return g


@pytest.mark.parametrize("name", ["Situation 1", "Situation 2", "Situation 3", "Situation 4", "Situation 5", "Situation 6"])
def test_no_situation_ends_at_the_start(name):
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", name)
    g = api._game
    assert finish(g) == [] and g["winner"] is None
    if name == "Situation 6":
        red_in_play = [u for tf in g["task_forces"] if tf["team"] == "red" and tf["landed"] for u in tf["units"]]
        assert len(red_in_play) == 11 and any(not tf["landed"] for tf in g["task_forces"])


def test_situation_6_unlanded_shanghai_does_not_save_red():
    api = Api(CAT, MemoryStorage(), CC)
    raw(api, "new_game", "Situation 6")
    g = api._game
    for tf in g["task_forces"]:
        if tf["team"] == "red" and tf["landed"]:
            for uid in tf["units"]:
                g["units"][uid]["hp"] = 0
    ev = finish(g)
    assert (g["winner"], g["win_reason"]) == ("blue", "annihilation") and "All Red units are destroyed" in blob(ev)
    assert all(g["units"][uid]["hp"] > 0 for uid in next(tf for tf in g["task_forces"] if tf["name"] == "TF Shanghai")["units"])
    # after the umpire marks Shanghai landed and reopens, the game goes on
    g["winner"], g["win_reason"] = None, None
    next(tf for tf in g["task_forces"] if tf["name"] == "TF Shanghai")["landed"] = True
    assert finish(g, cause="later") == [] and g["winner"] is None


def test_spawned_unit_keeps_its_team_alive():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox"])
    use(g, give(g, "blue", "marsoc_halo"), {})
    assert "blue:MARSOC HALO" in g["task_forces"][0]["units"]
    kill(g, "1 Alpha", side="blue")
    assert g["winner"] is None                                          # the SOF is alive and its task force plays
    kill(g, "MARSOC HALO", side="blue")
    assert (g["winner"], g["win_reason"]) == ("red", "annihilation")


def test_double_wipe_out_goes_to_the_acting_team():
    g = game(["1 Alpha"], ["1 Fox"])
    g["units"]["blue:1 Alpha"]["hp"] = 0
    ev = kill(g, "1 Fox")
    assert (g["winner"], g["win_reason"]) == ("blue", "annihilation")  # TF Miami (Blue) is acting
    assert "All Red units are destroyed: Blue team has won, GG" in texts(ev)


def test_annihilation_overrides_influence():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox", "3 Fox"])
    engine.umpire_edit(g, CAT, {"what": "influence", "value": 9})
    ev = kill(g, "1 Fox", "2 Fox", "3 Fox")
    assert (g["winner"], g["win_reason"], g["influence"]) == ("blue", "annihilation", 10)
    assert "Red losses reach 3 units: influence 9 → 10" in texts(ev)
    done(g)


def test_no_new_win_after_game_over():
    g = game(["1 Alpha"], ["1 Fox", "2 Fox", "3 Fox", "4 Alpha"])
    engine.umpire_edit(g, CAT, {"what": "influence", "value": 10})
    assert g["winner"] == "blue"
    kill(g, "1 Fox", "2 Fox", "3 Fox", "4 Alpha", cause="umpire")  # over_before is False here: a win in the same action is overridden
    assert g["win_reason"] == "annihilation"
    h = game(["1 Alpha"], ["1 Fox", "2 Fox", "3 Fox", "4 Alpha"])
    engine.umpire_edit(h, CAT, {"what": "influence", "value": 10})
    for n in ("1 Fox", "2 Fox", "3 Fox", "4 Alpha"):
        h["units"][f"red:{n}"]["hp"] = 0
    assert finish(h, over_before=True) == []
    assert (h["winner"], h["win_reason"], h["influence"], h["loss_steps"]["red"]) == ("blue", "influence", 10, 0)
    assert len(h["deaths"]) == 4                                        # deaths are still recorded
    engine.umpire_edit(h, CAT, {"what": "reopen"})
    engine.umpire_edit(h, CAT, {"what": "influence", "value": 0})
    ev = finish(h)                                                      # the next action catches up
    assert h["winner"] == "blue" and h["win_reason"] == "annihilation" and h["loss_steps"]["red"] == 1


def test_pending_dropped_on_win():
    g = combo_game()
    engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 1)], [])
    ev = engine.umpire_edit(g, CAT, {"what": "influence", "value": 10})
    assert g["pending"] is not None and g["winner"] == "blue"
    out = finish(g, ev)
    assert g["pending"] is None and "The game is over: the waiting attack is dropped" in texts(out)


def test_undo_restores_losses():
    api = api_mem()
    raw(api, "umpire_unlock", "1234")
    g = api._game
    for uid in ("red:1 Alpha", "red:1 Delta"):
        raw(api, "action", "umpire", {"what": "unit", "unit": uid, "field": "hp", "value": 0})
    before = canon(api._game)
    out = raw(api, "action", "umpire", {"what": "unit", "unit": "red:1 Lima", "field": "hp", "value": 0})
    assert "Red losses reach 3 units: influence 0 → 1" in texts(out["events"])
    assert api._game["influence"] == 1 and api._game["loss_steps"]["red"] == 1 and len(api._game["deaths"]) == 3
    raw(api, "undo")
    assert canon(api._game) == before and api._game["loss_steps"]["red"] == 0 and api._game["influence"] == 0


def test_migrate_stage7():
    g = game(["1 Alpha", "2 Alpha", "3 Alpha", "4 Alpha"], ["1 Fox", "2 Fox"])
    for n in ("1 Alpha", "2 Alpha", "3 Alpha", "4 Alpha"):
        g["units"][f"blue:{n}"]["hp"] = 0
    buy_g = buy_game(ada=True)
    buy(buy_g, "cap")
    for key in ("loss_steps", "deaths", "attack_log", "card_uses"):
        g.pop(key)
    for c in buy_g["cards"].values():
        c.pop("bought_turn")
    old = json.loads(json.dumps(g))
    engine.migrate(old)
    engine.migrate(buy_g)
    assert old["loss_steps"] == {"blue": 1, "red": 0} and old["influence"] == 0   # no change of the meter after the fact
    assert len(old["deaths"]) == 4 and all(d["turn"] is None and d["cause"] == "before this version" for d in old["deaths"])
    assert old["attack_log"] == [] and old["card_uses"] == []
    assert all(c["bought_turn"] is None for c in buy_g["cards"].values())
    ev = finish(old)  # the first action after loading: nothing is paid; a wiped-out team with no winner is declared over
    assert old["influence"] == 0 and len(old["deaths"]) == 4
    assert (old["winner"], old["win_reason"]) == ("red", "annihilation")


# ---------------------------------------------------------------- update 4: attack records, probability of kill, the end screen

import random  # noqa: E402


def approx(a, b):
    return abs(a - b) < 1e-9


def test_pk_closed_forms():
    one = lambda hp, rating, attempts=(), n=1: engine.strike_pk([hp], [(0, n, engine.p_roll(rating))], list(attempts))[0]
    assert approx(one(1, 13), 0.65)
    assert approx(one(1, 10, [(engine.p_roll(15), None, True)], n=2), 0.375)           # worked by hand: .125 + .0625 + .1875
    assert approx(one(1, -3), 0.05) and approx(one(1, 25), 1.0)                         # a natural 1 always hits; 20 is the cap
    assert approx(one(2, 10, n=2), 0.25)                                                # two hits needed: 0.5 * 0.5
    assert approx(engine.close_pk(1, [1], [2], 1, [0.5], [0.5]), 0.625)                # .5 + .5 * .5 * .5
    assert approx(engine.close_pk(1, [1], [2], 0, [0.5], [0.5]), 0.75)                 # no return fire: two tries
    assert approx(engine.p_roll(8) * 0 + (1 - engine.p_roll(8) * engine.p_roll(10)) * engine.p_roll(12), 0.48)   # torpedo vs an ASW ship
    assert approx(engine.p_roll(6) * engine.p_roll(10), 0.15)                           # ASW at detect 6


def test_attack_records_are_written_before_the_dice():
    g = combo_game()
    engine.declare_attack(g, CAT, [shoot("DDG-56", "T-54-573", 2)], [assault("1 Fox", ("1 Alpha", 2))])
    seen = []

    class Peek(Dice):
        def randint(self, a, b):
            seen.append(len(g["attack_log"]))
            return super().randint(a, b)

    engine.commit_defense(g, CAT, {"returns": []}, Peek(20, 20, 20, 20, 20, 20))
    assert seen[0] == 1 and set(seen) == {1, 2}  # the strike record exists at its first die, the assault's at its first
    lrs, close = g["attack_log"]
    assert (lrs["kind"], lrs["team"], lrs["by"], lrs["target"], lrs["target_hp"], lrs["shots"], lrs["intercepts"]) == \
        ("lrs", "blue", ["DDG-56"], "red:T-54-573", 2, 2, 0)
    assert approx(lrs["pk"], 0.49 * 0.49) is False and lrs["pk"] == round(0.7 * 0.7, 4) and lrs["killed"] is False  # 14/20 twice, hp 2
    assert (close["kind"], close["by"], close["target"], close["shots"], close["intercepts"]) == ("close", ["1 Alpha"], "red:1 Fox", 2, 0)
    assert close["pk"] == round(0.3 * 0.3, 4)  # 6/20 twice vs hp 2 and no return fire


def test_record_kinds_and_pk_from_the_engine():
    g = big_game4()
    g["units"]["red:T-76-201"]["hp"] = 1
    engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-76-201", 1, Dice(20))
    assert g["attack_log"][-1]["kind"] == "torpedo" and g["attack_log"][-1]["pk"] == 0.7 and g["attack_log"][-1]["killed"] is False
    g["units"]["red:T-55-102"]["hp"] = 1  # an ASW-capable ship: the sub must also get through its search (detect 7 -> .35 * .5)
    engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-55-102", 2, Dice(20, 20))
    assert g["attack_log"][-1]["pk"] == round((1 - 0.35 * 0.5) * 0.7, 4)
    assert len(g["attack_log"]) == 2  # the ASW search in a torpedo attack is defence: no record
    engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(1, 1))
    rec = g["attack_log"][-1]
    assert (rec["kind"], rec["by"], rec["target"], rec["killed"]) == ("asw", ["DDG-56"], "red:Sui-1", True) and rec["pk"] == round(0.65 * 0.5, 4)
    # a card strike writes a card_strike record; BMD makes Red's intercepts 6 and the ship that intercepts is also the target
    h = game(["1:1 Charlie"], ["T-52-172"])
    use(h, give(h, "blue", "lrhw"), {"targets": [{"unit": "red:T-52-172", "shots": 4}]})
    commit(h, {"intercepts": [{"unit": "red:T-52-172", "weapon": "intercept", "attempts": 4}]}, Dice(5, 6, 5, 7, 5, 7))
    rec = h["attack_log"][-1]
    assert (rec["kind"], rec["team"], rec["shots"], rec["intercepts"], rec["target_hp"], rec["killed"]) == ("card_strike", "blue", 4, 4, 2, True)
    assert rec["by"] == [CC.cards["lrhw"]["name"]]
    assert rec["pk"] == round(engine.strike_pk([2], [(0, 4, 0.8)], [(0.3, 0, True)] * 4)[0], 4)
    assert [u["card"] for u in h["card_uses"]] == ["c1"] and h["card_uses"][0]["how"] == "use"


def stats(make, run, n, seed):
    """Run an engagement n times from a fresh copy of one state: (the recorded pk of each record, the kill frequencies)."""
    base = make()
    rng = random.Random(seed)
    first, kills, total = None, None, 0
    for _ in range(n):
        g = copy.deepcopy(base)
        run(g, rng)
        log = g["attack_log"]
        if first is None:
            first, kills = [r["pk"] for r in log], [0] * len(log)
        for i, r in enumerate(log):
            kills[i] += r["killed"]
        total += 1
    return first, [k / total for k in kills]


def test_pk_matches_monte_carlo():
    n = 3000

    def lrs_state():
        g = combo_game()
        g["units"]["red:T-52-172"] = CAT.new_unit_state("red:T-52-172")  # a second ship so the shared pool has two interceptors that are also targets
        return g

    def lrs_run(g, rng):
        icp = [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 2}, {"unit": "red:T-52-172", "weapon": "intercept", "attempts": 2}]
        engine.long_range_strike(g, CAT, [
            {"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:T-54-573", "shots": 4},
            {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-52-172", "shots": 3}], icp, rng)

    def close_state():
        g = combo_game()
        for u in ("blue:1 Alpha", "blue:1:1 Bravo"):
            g["units"][u]["hp"] = 1  # one return hit kills an attacker, so the return fire (and its turn order) really changes the Pk
        return g

    def close_run(g, rng):
        engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 3}, {"unit": "blue:1:1 Bravo", "shots": 3}],
                            {"unit": "red:1 Fox", "shots": 3}, rng)

    for make, run, seed in ((lrs_state, lrs_run, 11), (close_state, close_run, 12)):
        pks, freq = stats(make, run, n, seed)
        assert len(pks) >= 1
        for pk, f in zip(pks, freq):
            assert 0 < pk < 1
            assert abs(f - pk) < 4 * (pk * (1 - pk) / n) ** 0.5, (run.__name__, pk, f)


class _NeedMoreDice(Exception):
    """Raised by _ScriptedRolls when the engine asks for a die the script does not have yet."""


class _ScriptedRolls:
    """A die source that replays a fixed list of rolls and raises _NeedMoreDice when it runs out."""

    def __init__(self, seq):
        self.seq = list(seq)

    def randint(self, a, b):
        if not self.seq:
            raise _NeedMoreDice()
        return self.seq.pop(0)


def exact_kill_chance(base, run):
    """The exact chance that the last attack record kills, by running the engine on EVERY roll sequence. Every rating is
    patched to 10 (a 50% roll), so each die is a fair coin: 1 (success) or 20 (failure). Returns (exact chance, the
    model's recorded pk)."""
    def go(prefix, weight):
        g = copy.deepcopy(base)
        try:
            run(g, _ScriptedRolls(prefix))
        except _NeedMoreDice:  # one more die is needed: branch on success and failure
            a, b = go(prefix + [1], weight / 2), go(prefix + [20], weight / 2)
            return a[0] + b[0], a[1]
        rec = g["attack_log"][-1]
        return weight * rec["killed"], rec["pk"]
    return go([], 1.0)


@pytest.mark.parametrize("shots, hp, d_hp, ret", [((1, 4), (1, 1), 3, 4), ((4, 1), (1, 1), 3, 4), ((1, 3), (1, 1), 2, 3), ((3, 3), (1, 1), 3, 3)])
def test_close_pk_matches_exhaustive_enumeration(monkeypatch, shots, hp, d_hp, ret):
    """The return fire goes to the living attackers in turn, and an attacker it kills stops firing. The Monte Carlo test
    can't see a wrong turn order (the difference is under its noise), so compare with every possible roll sequence."""
    monkeypatch.setattr(engine, "effective_roll", lambda *a, **k: 10)
    base = combo_game()
    base["units"]["blue:1 Alpha"]["hp"], base["units"]["blue:1:1 Bravo"]["hp"] = hp
    base["units"]["red:1 Delta"]["hp"] = d_hp

    def run(g, rng):
        engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": shots[0]}, {"unit": "blue:1:1 Bravo", "shots": shots[1]}],
                            {"unit": "red:1 Delta", "shots": ret}, rng)

    exact, pk = exact_kill_chance(base, run)
    assert 0 < exact < 1 and abs(exact - pk) < 1e-4, (exact, pk)


def test_summary_only_at_game_over():
    api = api_mem()
    g = api._game
    v = view_as(api, "blue")
    assert not {"summary", "deaths", "attack_log", "card_uses"} & set(v) and v["losses"] == {"blue": 0, "red": 0}
    assert not {"summary", "deaths", "attack_log", "card_uses"} & set(raw(api, "game"))
    for uid in ("red:1 Alpha", "red:1:1 Kilo", "red:1 Delta", "red:3:1 Echo", "red:T-55-102"):
        g["units"][uid]["hp"] = 0
    raw(api, "umpire_unlock", "1234")
    raw(api, "action", "umpire", {"what": "unit", "unit": "red:1 Lima", "field": "hp", "value": 0})
    assert g["winner"] == "blue"
    view = raw(api, "game")
    sm = json.loads(json.dumps(view["summary"]))  # a JSON round trip
    assert sm["banner"] == "Blue team has won, GG" and sm["reason_text"] == "All Red units are destroyed" and sm["winner"] == "blue"
    assert set(sm) >= {"cards", "combos", "losses", "loss_totals", "pk_by_turn", "pk_all", "attacks", "banner", "reason_text", "win_reason"}
    assert sm["loss_totals"] == {"blue": 0, "red": 6} and {l["cause"] for l in sm["losses"]["red"]} == {"Umpire edit"}
    assert {"deaths", "attack_log", "card_uses"} & set(view) == set() and view["losses"] == {"blue": 0, "red": 6}
    for t in ("blue", "red"):
        assert sm["pk_all"][t]["attacks"] == 0 and sm["pk_all"][t]["mean_pk"] is None


def test_pk_by_turn_and_combinations():
    # whole-game card list: a buy-step attach and a card played in the engage phase both show up, once each, under the buying team
    g = buy_game(ada=True)
    buy(g, "ugv")
    buy(g, "osint")
    cards.attach_card(g, CAT, CC, "c1", "blue:1 Alpha")
    assert g["card_uses"] == [{"card": "c1", "id": "ugv", "name": CC.cards["ugv"]["name"], "team": "blue", "turn": 1, "tf": None, "how": "attach"}]
    while g["phase"] == "buy":  # V0.92: Red buys after Blue
        engine.end_buy(g, CC)
    engine.set_round_order(g, [0, 1])
    use(g, "c3", {}, Dice(*[1] * 10))
    assert g["card_uses"][-1]["how"] == "use" and g["card_uses"][-1]["tf"] == "TF Miami" and g["card_uses"][-1]["turn"] == 1
    # attacks in two turns: the mean pk per turn is the mean of that turn's records
    h = combo_game()
    h["units"]["red:T-54-573"]["hp"] = h["units"]["red:1 Fox"]["hp"] = 1                    # one hit kills, so one shot has a pk
    engine.long_range_strike(h, CAT, [shoot("DDG-56", "T-54-573", 1)], [], Dice(20))        # pk .7
    engine.close_combat(h, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 0}, Dice(20))  # pk .3
    h["turn"] = 2
    engine.long_range_strike(h, CAT, [shoot("DDGX-101", "T-54-573", 1)], [], Dice(1))      # pk .7, and it kills
    h["winner"], h["win_reason"] = "blue", "influence"
    h["card_uses"] = g["card_uses"]
    h["cards"] = g["cards"]
    sm = engine.game_summary(h, CC)
    t1, t2 = sm["pk_by_turn"]
    assert (t1["turn"], t1["blue"]["attacks"], t1["blue"]["mean_pk"], t1["blue"]["expected_kills"], t1["blue"]["kills"]) == (1, 2, 0.5, 1.0, 0)
    assert (t2["turn"], t2["blue"]["attacks"], t2["blue"]["mean_pk"]) == (2, 1, 0.7) and t2["blue"]["kills"] == 1 and t1["red"]["attacks"] == 0 and t1["red"]["mean_pk"] is None
    assert sm["pk_all"]["blue"]["attacks"] == 3 and sm["pk_all"]["blue"]["mean_pk"] == round(1.7 / 3, 4)
    assert sm["combos"] == {"blue": sorted([CC.cards["ugv"]["name"], CC.cards["osint"]["name"]]), "red": []}
    rows = {r["name"]: r for r in sm["cards"]["blue"]}
    assert rows[CC.cards["osint"]["name"]]["uses"] == 1 and rows[CC.cards["ugv"]["name"]]["turns"] == [1]
    assert sm["banner"] == "Blue team has won, GG" and sm["reason_text"] == "Influence reached +10"
    assert [a["target_name"] for a in sm["attacks"]] == ["T-54-573", "1 Fox", "T-54-573"]


def test_old_pending_saves_load_through_the_api():
    """An old save with a waiting lrs or close engagement loads behind the handoff screen and resolves with either payload shape."""
    for kind, payloads in (("lrs", ({"intercepts": []}, {"intercepts": [], "returns": []})), ("close", ({"shots": 0}, {"returns": []}))):
        for payload in payloads:
            src = Api(CAT, MemoryStorage(), CC)
            raw(src, "new_game", "Situation 1")
            g = src._game
            while g["phase"] == "buy":
                engine.end_buy(g, CC)
            engine.set_round_order(g, [0, 3, 1, 2])
            if kind == "lrs":
                engine.declare_lrs(g, CAT, [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:1 Delta", "shots": 1}])
            else:
                engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Alpha")
            save = json.loads(json.dumps(g))
            for k in ("loss_steps", "deaths", "attack_log", "card_uses"):
                save.pop(k)                                   # a save from before stage 7
            api = Api(CAT, MemoryStorage(), CC)
            api._store.games[save["id"]] = json.dumps(save)
            view = raw(api, "load_game", save["id"])
            assert view["viewer"] is None and view["pending"]["kind"] == kind and view["losses"] == {"blue": 0, "red": 0}
            raw(api, "handoff", "red")
            out = raw(api, "action", "commit_defense", payload)
            assert api._game["pending"] is None and out["events"]
            assert api._game["loss_steps"] == {"blue": 0, "red": 0}


# ---------------------------------------------------------------- user decision 2026-11-25: refuse a start that would end at once

@pytest.mark.parametrize("waiting", ["blue", "red"])
def test_new_game_refuses_team_with_no_playable_task_force(waiting):
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3}, "task_forces": [
        {"name": "TF Miami", "team": "blue", "units": ["blue:1 Alpha"], "requires_landing": waiting == "blue"},
        {"name": "TF Shanghai", "team": "red", "units": ["red:1 Alpha"], "requires_landing": waiting == "red"}]}
    with pytest.raises(RuleError, match=f"Every {waiting.title()} task force is waiting to land"):
        engine.new_game(CAT, sc, "t")


def test_every_preset_starts_with_both_teams_playable():
    api = api_mem()
    for sc in api.list_scenarios()["data"]:
        r = api.new_game(sc["name"], {"action_points": True})
        assert r["ok"], (sc["name"], r)
        g = api._game
        for team in ("blue", "red"):
            assert any(engine.can_play(g, u) and engine.is_alive(u) for u in g["units"].values() if u["team"] == team), sc["name"]
