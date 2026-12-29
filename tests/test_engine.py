"""Rules tests with scripted dice, so every branch of the pseudocode is checked deterministically."""
import json

import pytest

from lcip import engine
from lcip.api import Api
from lcip.catalog import Catalog
from lcip.engine import RuleError
from lcip.storage import Storage

CAT = Catalog()


class Dice:
    """Returns the given rolls in order and fails if the engine rolls more than expected."""
    def __init__(self, *rolls):
        self.rolls = list(rolls)

    def randint(self, a, b):
        assert self.rolls, "engine rolled more dice than the test expected"
        return self.rolls.pop(0)


def end_buying(g):
    """The game opens with the turn-1 buy step (and turns 3 and 5 have one too): end it for whoever is buying."""
    while g["phase"] == "buy":
        engine.end_buy(g)
    return g


def game(blue, red, blue2=(), ap=None, cp=None):
    """Build a game in listed order; ap / cp are merged into the scenario as action_points / command_points."""
    tfs = [{"name": "TF Miami", "team": "blue", "units": [f"blue:{n}" for n in blue]},
           {"name": "TF Beijing", "team": "red", "units": [f"red:{n}" for n in red]}]
    if blue2:
        tfs.append({"name": "TF SF", "team": "blue", "units": [f"blue:{n}" for n in blue2]})
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3}, "task_forces": tfs}
    if ap:
        sc["action_points"] = ap
    if cp:
        sc["command_points"] = cp
    g = end_buying(engine.new_game(CAT, sc, "t"))
    engine.set_round_order(g, range(len(tfs)))  # rule tests start mid-round in listed order
    return g


def test_catalog_starting_values():
    ddg = CAT.new_unit_state("blue:DDG-56")
    assert ddg["hp"] == 2 and ddg["supply"] == {"s1": 10, "s2": 10, "s3": 4}
    assert CAT.new_unit_state("red:T-55-103")["supply"] == {"s1": 16, "s2": 9, "s3": 6}
    assert CAT.types["red_sub_shang"]["detect"] == 16


def test_lrs_hit_miss_and_intercept():
    g = game(["DDG-56"], ["T-54-573"])
    # shot1 roll 3 on target -> intercept roll 15 fails -> hit; shot2 roll 20 miss; shot3 on target -> intercepted (5<=12)
    ev = engine.long_range_strike(g, CAT,
                                  [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 3}],
                                  [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 4}], Dice(3, 15, 20, 7, 5))
    assert g["units"]["red:T-54-573"]["hp"] == 1
    assert g["units"]["blue:DDG-56"]["supply"]["s1"] == 7
    assert g["units"]["red:T-54-573"]["supply"]["s2"] == 2  # all 4 declared attempts cost supply (only 2 rolled)
    assert any(e["kind"] == "intercept" for e in ev)


def test_lrs_without_intercepts_hits_and_stops_at_dead_target():
    g = game(["DDGX-101"], ["2:1 Echo"])
    engine.long_range_strike(g, CAT, [{"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:2:1 Echo", "shots": 5}],
                             [], Dice(1, 1))
    assert g["units"]["red:2:1 Echo"]["hp"] == 0
    assert g["units"]["blue:DDGX-101"]["supply"]["s1"] == 10  # all 5 declared shots cost supply, 3 wasted


def test_best_intercept_used_first():
    g = game(["1:1 Charlie"], ["T-76-201", "T-52-172"])
    engine.long_range_strike(g, CAT, [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:T-52-172", "shots": 1}],
                             [{"unit": "red:T-76-201", "weapon": "intercept", "attempts": 5},
                              {"unit": "red:T-52-172", "weapon": "intercept", "attempts": 1}], Dice(2, 10))
    # T-52 (≤14) outranks T-76 (≤4), so it rolls first: 10 ≤ 14 intercepts
    assert g["units"]["red:T-52-172"]["supply"]["s2"] == 6
    assert g["units"]["red:T-52-172"]["hp"] == 2


def test_lrs_rejects_over_supply_and_friendly_fire():
    g = game(["1 Alpha", "2 Alpha"], ["1 Lima"])
    with pytest.raises(RuleError, match="needs 2"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Lima", "shots": 2}], [])
    with pytest.raises(RuleError, match="same team"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "blue:2 Alpha", "shots": 1}], [])


def test_close_combat_rounds():
    g = game(["1:1 Bravo", "1 Alpha"], ["1 Fox"])
    # round 1: Bravo 2 (hit), Alpha 19 (miss), Fox fires at Bravo 1 (hit); round 2: Bravo 4 (hit) -> Fox dead
    ev = engine.close_combat(g, CAT, [{"unit": "blue:1:1 Bravo", "shots": 3}, {"unit": "blue:1 Alpha", "shots": 1}],
                             {"unit": "red:1 Fox", "shots": 2}, Dice(2, 19, 1, 4))
    assert g["units"]["red:1 Fox"]["hp"] == 0
    assert g["units"]["blue:1:1 Bravo"]["hp"] == 1
    assert g["units"]["blue:1:1 Bravo"]["supply"]["s1"] == 2   # declared 3 (fired 2): all 3 spent
    assert g["units"]["red:1 Fox"]["supply"]["s1"] == 3        # declared 2 (fired 1): both spent
    assert any(e["kind"] == "kill" for e in ev)
    assert "2 shot(s) not fired" in ev[-1]["text"]


def test_close_combat_attack_stops_when_attackers_die():
    g = game(["1 Alpha"], ["1 Delta"])
    g["units"]["blue:1 Alpha"]["hp"] = 1
    ev = engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 3}], {"unit": "red:1 Delta", "shots": 3}, Dice(20, 1))
    assert g["units"]["blue:1 Alpha"]["hp"] == 0
    assert any("attack stops" in e["text"] for e in ev)
    assert g["units"]["red:1 Delta"]["supply"]["s1"] == 2      # declared 3, fired 1


def test_asw_detect_then_kill_or_evade():
    g = game(["DDG-56"], ["Sui-1"])
    engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(14))         # 14 > 13: not detected
    assert g["units"]["red:Sui-1"]["hp"] == 1
    engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(13, 11))     # detected, 11 > 10 evades
    assert g["units"]["red:Sui-1"]["hp"] == 1
    engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(1, 10))      # detected, sunk
    assert g["units"]["red:Sui-1"]["hp"] == 0


def test_torpedo_asw_target_checks_first_and_torpedoes_are_unlimited():
    g = game(["Virginia"], ["T-55-102", "T-76-201"])
    engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-55-102", 2, Dice(8, 3))  # undetected (8>7), torpedo hits
    assert g["units"]["red:T-55-102"]["hp"] == 1
    engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-76-201", 1, Dice(14))  # no ASW: straight to torpedo, 14 ≤ 14
    assert g["units"]["red:T-76-201"]["hp"] == 1
    assert g["units"]["blue:Virginia"]["supply"]["s1"] == 6  # torpedoes cost nothing; s1 is LRS only
    g["units"]["blue:Virginia"]["supply"]["s1"] = 0
    engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-55-102", 1, Dice(2, 5))  # still fires with 0 LRS supply; sunk first
    assert g["units"]["blue:Virginia"]["hp"] == 0


def test_torpedo_range_and_target_rules():
    g = game(["Ohio"], ["T-55-102", "1 Lima"])
    with pytest.raises(RuleError, match="range"):
        engine.torpedo_attack(g, CAT, "blue:Ohio", "red:T-55-102", 3)
    with pytest.raises(RuleError, match="ships"):
        engine.torpedo_attack(g, CAT, "blue:Ohio", "red:1 Lima", 1)


def test_resupply_only_after_engagements_and_across_task_forces():
    g = game(["Lima", "1 Alpha"], ["1 Fox"], blue2=["2 Alpha", "Kilo"])
    g["units"]["blue:1 Alpha"]["supply"]["s1"] = 1
    g["units"]["blue:2 Alpha"]["supply"]["s1"] = 0
    with pytest.raises(RuleError, match="after engagements"):
        engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 4)
    engine.end_engagements(g)
    with pytest.raises(RuleError, match="Engagements are finished"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}], [])
    engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 4)
    engine.resupply(g, CAT, "blue:Lima", "blue:2 Alpha", "s1", 5)  # other task force, same team
    assert g["units"]["blue:1 Alpha"]["supply"]["s1"] == 5
    assert g["units"]["blue:2 Alpha"]["supply"]["s1"] == 5
    assert g["units"]["blue:Lima"]["supply"]["s1"] == 11
    with pytest.raises(RuleError, match="only take 0"):
        engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 1)
    with pytest.raises(RuleError, match="is acting"):        # source must be in the active task force
        engine.resupply(g, CAT, "blue:Kilo", "blue:1 Alpha", "s2", 1)
    engine.end_turn(g)
    assert g["phase"] == "engage"


def test_supply_messages_follow_pseudocode():
    ada = CAT.new_unit_state("blue:1:1 Delta")
    assert "Intercept type 1 (close range) supply: ∞ at 6" in engine.supply_report(CAT, ada)
    assert "Torpedo supply: ∞ at 14" in engine.supply_report(CAT, CAT.new_unit_state("blue:Virginia"))
    inf = CAT.new_unit_state("red:1 Fox")
    inf["supply"]["s1"] = 0
    assert "consider resupplying" in engine.supply_report(CAT, inf)[0]
    log = CAT.new_unit_state("red:1 Lima")
    log["supply"]["s1"] = 0
    assert engine.supply_report(CAT, log) == ["Out of supply"]
    log["hp"] = 0
    assert engine.supply_report(CAT, log) == ["UNIT DEAD"]


def test_rounds_skip_dead_task_forces_and_pick_chooser():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"])   # Miami, Beijing, SF
    g["units"]["red:1 Fox"]["hp"] = 0                     # Beijing out: skipped
    g["task_forces"].append({"name": "TF Reserve", "team": "red", "units": ["red:2 Fox"], "requires_landing": False, "landed": True, "ap": 0})
    g["units"]["red:2 Fox"] = CAT.new_unit_state("red:2 Fox")   # V0.93: Red keeps a unit that can fire, or it would be out of supply at the rollover
    engine.end_turn(g)                                    # Miami -> (Beijing skipped) -> SF
    assert g["active_tf"] == 2 and g["turn"] == 1
    engine.end_turn(g)                                    # SF -> Reserve
    assert g["active_tf"] == 3 and g["turn"] == 1
    engine.end_turn(g)                                    # Reserve (Red) went last -> round 2 starts with ordering
    assert g["phase"] == "order" and g["turn"] == 2 and g["chooser"] == "blue"
    with pytest.raises(RuleError, match="turn order"):
        engine.end_turn(g)


def test_round_order_must_alternate():
    g = engine.new_game(CAT, {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3}, "task_forces": [
        {"name": "A", "team": "blue", "units": ["blue:1 Alpha"]}, {"name": "B", "team": "blue", "units": ["blue:2 Alpha"]},
        {"name": "C", "team": "blue", "units": ["blue:3 Alpha"]}, {"name": "X", "team": "red", "units": ["red:1 Fox"]},
        {"name": "Y", "team": "red", "units": ["red:2 Fox"]}]}, "t")
    assert g["phase"] == "buy"                              # V0.91 stage 3: the game opens with the buy step
    end_buying(g)
    assert g["phase"] == "order"
    with pytest.raises(RuleError, match="set the turn order|Set the turn order"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}], [])
    with pytest.raises(RuleError, match="alternate"):
        engine.set_round_order(g, [0, 1, 3, 2, 4])          # A B ... two Blue in a row with Red left
    engine.set_round_order(g, [3, 0, 4, 1, 2])              # X A Y B C: Red ran out, so B C back to back is OK
    assert [tf["name"] for tf in g["task_forces"]] == ["X", "A", "Y", "B", "C"] and g["active_tf"] == 0
    for _ in range(5):
        engine.end_turn(g)
    assert g["phase"] == "order" and g["chooser"] == "red"  # C (Blue) went last


def test_task_force_must_land_before_playing():
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3}, "task_forces": [
        {"name": "TF Shanghai", "team": "red", "units": ["red:1 Alpha"], "requires_landing": True},
        {"name": "TF Miami", "team": "blue", "units": ["blue:1 Alpha"]},
        {"name": "TF Beijing", "team": "red", "units": ["red:1 Fox"]}]}
    g = end_buying(engine.new_game(CAT, sc, "t"))
    engine.set_round_order(g, [1, 2, 0])                  # Miami, Beijing; Shanghai sits out
    with pytest.raises(RuleError, match="not landed"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 1}], [])
    engine.end_turn(g)                                    # Miami -> Beijing
    engine.end_turn(g)                                    # Beijing last; Shanghai skipped
    assert g["phase"] == "order" and g["chooser"] == "blue"
    engine.umpire_edit(g, CAT, {"what": "landed", "tf": 2, "value": True})
    with pytest.raises(RuleError, match="alternate"):
        engine.set_round_order(g, [1, 2, 0])              # Beijing, Shanghai, Miami: two Red while Blue still waits
    engine.set_round_order(g, [1, 0, 2])                  # Beijing, Miami, Shanghai
    assert g["task_forces"][g["active_tf"]]["name"] == "TF Beijing"


def test_umpire_edit_overrides_everything():
    g = game(["1 Alpha"], ["1 Fox"])
    g["units"]["red:1 Fox"]["hp"] = 0
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "red:1 Fox", "field": "hp", "value": 2})   # revive
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "blue:1 Alpha", "field": "s2", "value": 0})
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 1})
    engine.umpire_edit(g, CAT, {"what": "turn", "value": 5})
    assert g["units"]["red:1 Fox"]["hp"] == 2 and g["units"]["blue:1 Alpha"]["supply"]["s2"] == 0
    assert g["active_tf"] == 1 and g["turn"] == 5
    engine.umpire_edit(g, CAT, {"what": "order", "value": [1, 0]})          # Beijing first; it still has the turn
    assert [tf["name"] for tf in g["task_forces"]] == ["TF Beijing", "TF Miami"] and g["active_tf"] == 0
    with pytest.raises(RuleError, match="exactly once"):
        engine.umpire_edit(g, CAT, {"what": "order", "value": [0, 0]})
    engine.umpire_edit(g, CAT, {"what": "unit", "unit": "red:1 Fox", "field": "hp", "value": 99})
    assert g["units"]["red:1 Fox"]["hp"] == 2                     # capped at max HP


def test_initiative_ends_game():
    g = game(["1 Alpha"], ["1 Fox"])
    engine.adjust_initiative(g, 3)
    engine.end_turn(g)
    assert g["winner"] == "blue"


def test_presets_are_valid(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    for sc in api.list_scenarios()["data"]:
        assert api.save_scenario(sc)["ok"], sc["name"]           # every unit exists, no unit in two task forces
        assert api.new_game(sc["name"])["ok"], sc["name"]
    s2 = api.new_game("Situation 2")["data"]
    assert s2["ap_rules"] == {"mode": "team", "per_turn": 11} and s2["ap_pool"] == {"blue": 11, "red": 11}
    s6 = api.new_game("Situation 6")["data"]
    assert api._game["command_points"] == {"blue": 20, "red": 30}
    assert s6["command_points"] == {"blue": None, "red": None}   # nobody holds the screen: a team's CP is private to it
    shanghai = next(tf for tf in s6["task_forces"] if tf["name"] == "TF Shanghai")
    assert not shanghai["in_play"]


def test_preset_refresh_backs_up_edited_copy(tmp_path):
    store = Storage(tmp_path)
    edited = {**store.get_scenario("Situation 1"), "map": "my map"}
    store.save_scenario(edited)
    (tmp_path / "presets_version").write_text("1")              # pretend an older preset set is installed
    Storage(tmp_path)
    assert store.get_scenario("Situation 1")["map"] == ""
    assert (tmp_path / "scenarios" / "situation-1.json.bak").exists()


def test_umpire_pin_and_permissions(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    api.new_game("Situation 1")
    edit = {"what": "unit", "unit": "blue:DDG-56", "field": "hp", "value": 1}
    assert "Only the umpire" in api.action("umpire", edit)["error"]
    assert api.action("umpire", {"what": "landed", "tf": 0, "value": True})["ok"] is False  # landing is umpire-only
    assert "Unknown action" in api.action("land", {"tf": 0})["error"]
    assert api.umpire_unlock("12")["ok"] is False                 # too short to set
    assert api.umpire_unlock("1234")["ok"]                        # first unlock sets the PIN
    assert api.action("umpire", edit)["data"]["game"]["units"]["blue:DDG-56"]["hp"] == 1
    api.umpire_lock()
    assert api.umpire_unlock("9999")["error"] == "Wrong umpire PIN"
    assert "1234" not in (tmp_path / "umpire.json").read_text()   # stored hashed
    assert api.umpire_unlock("1234")["ok"]


def test_api_roundtrip_and_undo(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    view = api.new_game("Situation 1")["data"]
    assert view["phase"] == "buy" and view["buy_team"] == "blue"          # the game opens with Blue's buy step
    finish_buying(api)
    assert api._game["phase"] == "order"
    assert api.action("round_order", {"order": [0, 2, 1, 3]})["ok"]       # Miami, Beijing, SF, Shanghai
    assert api.action("adjust", {"unit": "blue:DDG-56", "field": "s1", "delta": -2})["ok"] is False  # players can't edit supply
    api.handoff("blue")                                                  # the screen is with the attacker
    assert api.action("declare_lrs", {"attacks": [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 1}]})["ok"]
    api.handoff("red")                                                   # ... then the defender
    assert api.action("commit_defense", {"intercepts": []})["ok"]
    assert api.handoff("blue")["data"]["units"]["blue:1 Alpha"]["supply"]["s2"] == 0   # back with Blue: values visible
    api.undo()                                                           # undo hides the screen again
    assert api.handoff("blue")["data"]["units"]["blue:1 Alpha"]["supply"]["s2"] == 1
    assert api.list_games()["data"][0]["id"] == view["id"]


# ---------------------------------------------------------------- V0.91 stage 1

PER_TF = {"mode": "per_tf", "per_turn": 3}
S4_CP = {"start": {"blue": 15, "red": 10},
         "grants": [{"turn": 2, "blue": 5, "red": 9}, {"turn": 4, "blue": 5, "red": 9}]}


def tf_ap(g):
    """AP of every task force, in order."""
    return [tf["ap"] for tf in g["task_forces"]]


def test_network_penalty_bands():
    assert [engine.network_penalty(n) for n in (0, 1)] == [0, 0]
    assert [engine.network_penalty(n) for n in (2, 3)] == [4, 4]
    assert [engine.network_penalty(n) for n in (4, 9)] == [7, 7]


def test_effective_roll_only_penalizes_lrs_and_intercept():
    g = game(["DDG-56", "Virginia"], ["T-55-102"])
    g["network"] = {"blue": 0, "red": 4}
    red, ddg, sub = g["units"]["red:T-55-102"], g["units"]["blue:DDG-56"], g["units"]["blue:Virginia"]
    assert engine.effective_roll(g, red, engine.weapon(CAT, red, "lrs")) == 7        # 14 - 7
    assert engine.effective_roll(g, red, engine.weapon(CAT, red, "ada1")) == 7       # intercept too
    assert engine.effective_roll(g, ddg, engine.weapon(CAT, ddg, "lrs")) == engine.weapon(CAT, ddg, "lrs")["roll"]  # Blue unaffected
    g["network"]["blue"] = 4
    assert engine.effective_roll(g, sub, engine.weapon(CAT, sub, "torpedo")) == 14  # torpedoes are not penalized


def test_lrs_uses_network_penalty():
    g = game(["DDG-56"], ["T-55-103"])
    g["network"]["red"] = 2                                   # T-55 LRS 14 -> 10
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 1})
    shot = [{"shooter": "red:T-55-103", "weapon": "lrs", "target": "blue:DDG-56", "shots": 1}]
    ev = engine.long_range_strike(g, CAT, shot, [], Dice(11))
    assert g["units"]["blue:DDG-56"]["hp"] == 2 and "base 14, network −4" in ev[0]["text"]
    g["turn"] += 1                                            # V0.93: a unit fires in one attack per turn
    engine.long_range_strike(g, CAT, shot, [], Dice(10))
    assert g["units"]["blue:DDG-56"]["hp"] == 1


def test_intercept_uses_network_penalty():
    g = game(["DDG-56"], ["T-54-573"])
    g["network"]["red"] = 4                                   # T-54 intercept 12 -> 5
    engine.long_range_strike(g, CAT, [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 1}],
                             [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 1}], Dice(3, 6))
    assert g["units"]["red:T-54-573"]["hp"] == 1              # 6 would have intercepted at 12, but fails at 5


def test_natural_one_always_succeeds():
    g = game(["DDG-56"], ["T-76-201", "Sui-1"])
    g["network"]["red"] = 4                                   # T-76 intercept 4 -> -3
    ev = engine.long_range_strike(g, CAT, [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-76-201", "shots": 1}],
                                  [{"unit": "red:T-76-201", "weapon": "intercept", "attempts": 1}], Dice(3, 1))
    assert g["units"]["red:T-76-201"]["hp"] == 2 and any("natural 1 only" in e["text"] for e in ev)
    engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(1, 1))   # detect 1 and kill 1 both succeed
    assert g["units"]["red:Sui-1"]["hp"] == 0
    assert engine.succeeds(1, -5) and not engine.succeeds(2, -5)


def test_ap_per_tf_spend_and_refuse():
    g = game(["DDG-56", "Virginia"], ["Sui-1", "T-55-102"], ap=PER_TF)
    engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice(14))
    engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-55-102", 1, Dice(8, 3))
    ev = engine.move_unit(g, CAT, "blue:DDG-56")
    assert ev[0]["kind"] == "ap" and "0 left (TF Miami)" in ev[0]["text"] and "move it on the map" in ev[-1]["text"]
    before = copy_state(g)
    with pytest.raises(RuleError, match="Not enough action points: ASW attack costs 1 AP, TF Miami has 0 left"):
        engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice())
    assert g == before                                        # nothing spent, nothing rolled


def copy_state(g):
    import copy
    return copy.deepcopy(g)


def test_lrs_ap_counts_distinct_shooters():
    g = game(["DDG-56", "DDGX-101"], ["T-54-573", "2:1 Echo"], ap=PER_TF)
    ev = engine.long_range_strike(g, CAT, [
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 2},
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:2:1 Echo", "shots": 1},
        {"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:T-54-573", "shots": 1}], [], Dice(20, 20, 20, 20))
    assert g["task_forces"][0]["ap"] == 1 and ev[0]["kind"] == "ap"


def test_close_combat_costs_one_ap_return_fire_free():
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 1}, Dice(20, 20))
    assert g["task_forces"][0]["ap"] == 2 and g["task_forces"][1]["ap"] == 3


def test_resupply_costs_one_ap_per_transfer():
    g = game(["Lima", "1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap=PER_TF)
    g["units"]["blue:1 Alpha"]["supply"]["s1"] = 1
    g["units"]["blue:2 Alpha"]["supply"]["s1"] = 1
    engine.end_engagements(g)
    engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 1)
    ev = engine.resupply(g, CAT, "blue:Lima", "blue:2 Alpha", "s1", 1)
    assert g["task_forces"][0]["ap"] == 1 and ev[0]["kind"] == "ap"


def test_ap_refill_at_turn_rollover_not_on_reorder():
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    engine.move_unit(g, CAT, "blue:1 Alpha")
    engine.move_unit(g, CAT, "blue:1 Alpha")
    assert tf_ap(g) == [1, 3]
    engine.end_turn(g)
    assert tf_ap(g) == [1, 3]                                 # moving to the next task force does not refill
    engine.end_turn(g)                                        # rollover to turn 2
    assert g["turn"] == 2 and tf_ap(g) == [3, 3]
    engine.umpire_edit(g, CAT, {"what": "ap", "tf": 0, "value": 1})
    engine.set_round_order(g, [0, 1])
    assert tf_ap(g) == [1, 3]                                 # re-setting the order does not refill


def test_team_pool_shared_across_task_forces():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap={"mode": "team", "per_turn": 11})
    assert g["ap_pool"] == {"blue": 11, "red": 11}
    engine.move_unit(g, CAT, "blue:1 Alpha")
    engine.end_turn(g)
    engine.end_turn(g)                                        # now TF SF, same Blue pool
    ev = engine.move_unit(g, CAT, "blue:2 Alpha")
    assert g["ap_pool"] == {"blue": 9, "red": 11} and "(Blue pool)" in ev[0]["text"]
    engine.end_turn(g)                                        # rollover refills both pools
    assert g["ap_pool"] == {"blue": 11, "red": 11}


def test_ap_off_charges_nothing():
    g = game(["1 Alpha"], ["1 Fox"])
    assert g["ap_rules"]["mode"] == "off" and engine.ap_left(g) is None
    assert engine.spend_ap(g, 5, "anything") == []
    assert [e["kind"] for e in engine.move_unit(g, CAT, "blue:1 Alpha")] == ["info"]
    g2 = engine.new_game(CAT, {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3},
                               "action_points": {"mode": "team", "per_turn": 11, "optional": True},
                               "task_forces": [{"name": "A", "team": "blue", "units": ["blue:1 Alpha"]},
                                               {"name": "B", "team": "red", "units": ["red:1 Fox"]}]}, "t", use_ap=False)
    assert g2["ap_rules"]["mode"] == "off"                    # players declined optional AP


def test_action_requires_acting_task_force():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"])
    with pytest.raises(RuleError, match="2 Alpha is not in TF Miami, which is acting"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:2 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}], [])
    with pytest.raises(RuleError, match="which is acting"):
        engine.close_combat(g, CAT, [{"unit": "blue:2 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 0})
    with pytest.raises(RuleError, match="which is acting"):
        engine.move_unit(g, CAT, "blue:2 Alpha")


def test_cp_start_and_grants():
    g = game(["1 Alpha"], ["1 Fox"], cp=S4_CP)
    assert g["command_points"] == {"blue": 15, "red": 10}

    def next_turn():
        engine.end_turn(g)
        engine.end_turn(g)
        end_buying(g)                                         # turns 3 and 5 open with the buy step
        engine.set_round_order(g, [0, 1])
    next_turn()                                               # turn 2
    assert g["command_points"] == {"blue": 20, "red": 19}
    next_turn()                                               # turn 3: no grant
    assert g["command_points"] == {"blue": 20, "red": 19}
    next_turn()                                               # turn 4
    assert g["command_points"] == {"blue": 25, "red": 28}
    engine.umpire_edit(g, CAT, {"what": "turn", "value": 6})
    assert g["command_points"] == {"blue": 25, "red": 28}     # editing the turn grants nothing


def test_umpire_edits_cp_ap_network_influence():
    g = game(["1 Alpha"], ["1 Fox"])
    with pytest.raises(RuleError, match="Action points are off in this game"):
        engine.umpire_edit(g, CAT, {"what": "ap", "tf": 0, "value": 2})
    engine.umpire_edit(g, CAT, {"what": "cp", "team": "red", "value": 40})
    assert g["command_points"]["red"] == 40
    ev = engine.umpire_edit(g, CAT, {"what": "network", "team": "blue", "value": 5})
    assert g["network"]["blue"] == 5 and "−7" in ev[0]["text"]
    engine.umpire_edit(g, CAT, {"what": "influence", "value": -4})
    assert g["influence"] == -4 and g["winner"] is None
    with pytest.raises(RuleError, match="whole number"):
        engine.umpire_edit(g, CAT, {"what": "cp", "team": "blue", "value": "x"})
    with pytest.raises(RuleError, match="blue or red"):
        engine.umpire_edit(g, CAT, {"what": "cp", "team": "green", "value": 1})
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    engine.umpire_edit(g, CAT, {"what": "ap", "tf": 1, "value": 7})
    assert tf_ap(g) == [3, 7]
    g = game(["1 Alpha"], ["1 Fox"], ap={"mode": "team", "per_turn": 11})
    engine.umpire_edit(g, CAT, {"what": "ap", "team": "red", "value": 2})
    assert g["ap_pool"] == {"blue": 11, "red": 2}


def test_influence_clamps_and_wins_immediately():
    g = game(["1 Alpha"], ["1 Fox"])
    engine.umpire_edit(g, CAT, {"what": "influence", "value": 12})
    assert g["influence"] == 10 and g["winner"] == "blue" and g["win_reason"] == "influence"
    engine.umpire_edit(g, CAT, {"what": "reopen"})
    assert g["winner"] is None and g["win_reason"] is None
    engine.end_turn(g)                                        # still at +10: the game re-ends
    assert g["winner"] == "blue" and g["win_reason"] == "influence"
    g = game(["1 Alpha"], ["1 Fox"])
    ev = engine.change_influence(g, -15, "Test")
    assert g["influence"] == -10 and g["winner"] == "red" and "influence 0 → -10" in ev[0]["text"]


def test_end_turn_checks_influence_before_initiative():
    g = game(["1 Alpha"], ["1 Fox"])
    engine.adjust_initiative(g, 3)                            # Blue's initiative win ...
    g["influence"] = -10                                      # ... but Red already hit -10
    engine.end_turn(g)
    assert g["winner"] == "red" and g["win_reason"] == "influence"
    g = game(["1 Alpha"], ["1 Fox"])
    engine.adjust_initiative(g, 3)
    engine.end_turn(g)
    assert g["winner"] == "blue" and g["win_reason"] == "initiative"


def test_migrate_v09_save():
    g = game(["DDG-56"], ["T-54-573"])
    for key in ("command_points", "cp_grants", "ap_rules", "ap_pool", "network", "influence", "win_reason", "phase"):
        del g[key]
    for tf in g["task_forces"]:
        del tf["ap"]
    engine.migrate(g)
    assert g["ap_rules"]["mode"] == "off" and g["command_points"] == {"blue": 0, "red": 0}
    assert g["network"] == {"blue": 0, "red": 0} and g["influence"] == 0 and g["phase"] == "engage"
    engine.long_range_strike(g, CAT, [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 1}], [], Dice(20))
    g["winner"] = "blue"
    del g["win_reason"]
    assert engine.migrate(g)["win_reason"] == "initiative"


def test_validate_scenario_keeps_and_checks_cp_ap(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    s4 = next(sc for sc in api.list_scenarios()["data"] if sc["name"] == "Situation 4")
    custom = {**s4, "name": "Mine", "preset": False}
    saved = next(sc for sc in api.save_scenario(custom)["data"] if sc["name"] == "Mine")
    assert saved["command_points"] == S4_CP and saved["action_points"] == {"mode": "per_tf", "per_turn": 3, "optional": False}
    bad = lambda **kw: api.save_scenario({**custom, **kw})
    assert not bad(action_points={"mode": "bogus", "per_turn": 3})["ok"]
    assert not bad(action_points={"mode": "team", "per_turn": 0})["ok"]
    assert not bad(command_points={"start": {"blue": -1, "red": 0}})["ok"]
    assert not bad(command_points={"start": {}, "grants": [{"turn": 1, "blue": 1, "red": 1}]})["ok"]
    assert "Two command point grants" in bad(command_points={"start": {}, "grants": [
        {"turn": 3, "blue": 1, "red": 1}, {"turn": 3, "blue": 2, "red": 2}]})["error"]
    plain = {k: v for k, v in custom.items() if k not in ("command_points", "action_points")}
    out = next(sc for sc in api.save_scenario(plain)["data"] if sc["name"] == "Mine")
    assert out["command_points"] == {"start": {"blue": 0, "red": 0}, "grants": []} and out["action_points"]["mode"] == "off"


def test_s5_optional_ap_choice(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    off = api.new_game("Situation 5", {"action_points": False})["data"]
    assert off["ap_rules"]["mode"] == "off" and off["ap_left"] is None
    on = api.new_game("Situation 5", {"action_points": True})["data"]
    assert on["ap_rules"] == {"mode": "team", "per_turn": 11} and on["ap_left"] == 11 and on["ap_payer"] == "Blue pool"


def test_api_move_action_and_undo_restores_ap(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    api.new_game("Situation 1")
    finish_buying(api)
    assert api.action("round_order", {"order": [0, 2, 1, 3]})["ok"]
    api.handoff("blue")                                                  # the acting team holds the screen
    r = api.action("move", {"unit": "blue:1 Alpha"})["data"]["game"]
    assert r["ap_left"] == 2 and r["ap_payer"] == "TF Miami"
    assert api.undo()["data"]["ap_left"] == 3
    api.handoff("blue")                                                  # undo hid the screen again
    assert "ends its activation" in api.action("end_turn", {})["data"]["game"]["log"][-1]["title"]


def test_supply_report_shows_effective_rating():
    g = game(["DDG-56"], ["T-55-102", "T-76-201"])
    t55 = g["units"]["red:T-55-102"]
    plain = engine.supply_report(CAT, t55, g)
    assert plain == engine.supply_report(CAT, t55)             # no penalty: the old text, unchanged
    g["network"]["red"] = 2                                    # -4 on LRS and intercept
    msgs = engine.supply_report(CAT, t55, g)
    assert any("rolls at 10 (base 14, network −4)" in m for m in msgs)
    g["network"]["red"] = 4                                    # T-76 intercept 4 -> -3: natural 1 only
    msgs = engine.supply_report(CAT, g["units"]["red:T-76-201"], g)
    assert any("natural 1 only (base 4, network −7)" in m for m in msgs)
    assert engine.supply_report(CAT, t55) == plain             # state=None still shows base ratings


def test_s5_defaults_to_ap_off_and_cp(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    s5 = api.new_game("Situation 5")["data"]                   # no options: AP are opt-in, so off
    assert s5["ap_rules"]["mode"] == "off" and s5["ap_left"] is None
    assert api._game["command_points"] == {"blue": 12, "red": 16}   # the view hides both while nobody holds the screen
    assert s5["cp_grants"] == [{"turn": 3, "blue": 10, "red": 8}, {"turn": 5, "blue": 10, "red": 8}]


def test_umpire_ap_off_error_comes_before_value_check():
    g = game(["DDG-56"], ["Sui-1"])
    with pytest.raises(RuleError, match="Action points are off"):
        engine.umpire_edit(g, CAT, {"what": "ap", "value": "abc"})


# ---------------------------------------------------------------- V0.91 stage 2: hidden shots

STRIKE = [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 1}]  # Situation 1, Blue acts first
FOX_BLOCK = ([{"unit": "blue:1:1 Bravo", "shots": 3}, {"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")


def finish_buying(api):
    """End the turn-1 buy step through the Api: each team that is buying takes the screen and clicks Done buying."""
    while api._game["phase"] == "buy":
        api.handoff(api._game["buy_team"])
        assert api.action("end_buy", {})["ok"]


def api_s1(tmp_path, store=None):
    """An Api with Situation 1 started, buying finished and the order set: Miami (Blue), Beijing (Red), SF (Blue), Shanghai (Red)."""
    api = Api(CAT, store or Storage(tmp_path))
    api.new_game("Situation 1")
    finish_buying(api)
    assert api.action("round_order", {"order": [0, 2, 1, 3]})["ok"]
    return api


def declare_as_blue(api, attacks=STRIKE):
    """Hand the screen to Blue and declare a strike; returns the action result."""
    api.handoff("blue")
    r = api.action("declare_lrs", {"attacks": attacks})
    assert r["ok"], r
    return r


def plain(g):
    """A game state without the autosave timestamp, for comparing before and after."""
    return {k: v for k, v in copy_state(g).items() if k != "saved"}


def test_declare_lrs_spends_and_rolls_nothing(monkeypatch):
    g = game(["DDG-56", "DDGX-101"], ["T-54-573", "2:1 Echo"], ap=PER_TF)
    before = copy_state(g)
    monkeypatch.setattr(engine, "_system_rng", Dice())          # any roll at all fails the test
    ev = engine.declare_lrs(g, CAT, [
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 2},
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:2:1 Echo", "shots": 0},       # zero-shot line is dropped
        {"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:2:1 Echo", "shots": "1"}])  # UI sends strings
    assert g["pending"] == {"kind": "lrs", "attacker": "blue", "defender": "red", "attacks": [
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 2},
        {"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:2:1 Echo", "shots": 1}]}
    assert {**g, "pending": None} == before                    # supply, AP and HP untouched
    assert ev == [engine.ev("info", "Blue declares a long-range strike: 3 shot(s) at 2 target(s). Waiting for Red to choose intercepts.")]


def test_declare_validates_attacker_only():
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap=PER_TF)
    shot = lambda **kw: [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1, **kw}]
    with pytest.raises(RuleError, match="needs 2"):
        engine.declare_lrs(g, CAT, shot(shots=2))
    with pytest.raises(RuleError, match="same team"):
        engine.declare_lrs(g, CAT, shot(target="blue:2 Alpha"))
    with pytest.raises(RuleError, match="2 Alpha is not in TF Miami, which is acting"):
        engine.declare_lrs(g, CAT, shot(shooter="blue:2 Alpha"))
    with pytest.raises(RuleError, match="Enter at least one shot"):
        engine.declare_lrs(g, CAT, shot(shots=0))
    with pytest.raises(RuleError, match="needs 6"):
        engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 6}], "red:1 Fox")
    g["task_forces"][0]["ap"] = 0
    with pytest.raises(RuleError, match="Not enough action points"):
        engine.declare_lrs(g, CAT, shot())
    with pytest.raises(RuleError, match="Not enough action points"):
        engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")
    assert g["pending"] is None
    g["task_forces"][0]["ap"] = 3
    g["units"]["red:1 Fox"]["supply"]["s1"] = 0                 # the defender's supply is not the declaration's business
    engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")
    assert g["pending"]["kind"] == "close"
    with pytest.raises(RuleError, match="1 Fox needs 2"):       # ... it is checked when the defender commits
        engine.commit_defense(g, CAT, {"shots": 2}, Dice())
    assert g["pending"]["kind"] == "close" and g["task_forces"][0]["ap"] == 3  # still waiting, nothing spent


def test_commit_lrs_matches_one_step():
    attacks = [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-54-573", "shots": 3}]
    intercepts = [{"unit": "red:T-54-573", "weapon": "intercept", "attempts": 4}]
    one, two = (game(["DDG-56"], ["T-54-573"], ap=PER_TF) for _ in range(2))
    ev_one = engine.long_range_strike(one, CAT, attacks, intercepts, Dice(3, 15, 20, 7, 5))
    engine.declare_lrs(two, CAT, attacks)
    ev_two = engine.commit_defense(two, CAT, {"intercepts": intercepts}, Dice(3, 15, 20, 7, 5))
    assert ev_two == ev_one and two["pending"] is None          # same events (the declaration event is separate)
    assert two["units"] == one["units"] and tf_ap(two) == tf_ap(one) == [2, 3]


def test_commit_close_matches_one_step():
    attackers = [{"unit": "blue:1:1 Bravo", "shots": 3}, {"unit": "blue:1 Alpha", "shots": 1}]
    one, two = (game(["1:1 Bravo", "1 Alpha"], ["1 Fox"], ap=PER_TF) for _ in range(2))
    ev_one = engine.close_combat(one, CAT, attackers, {"unit": "red:1 Fox", "shots": 2}, Dice(2, 19, 1, 4))
    engine.declare_close(two, CAT, attackers, "red:1 Fox")
    ev_two = engine.commit_defense(two, CAT, {"shots": 2}, Dice(2, 19, 1, 4))
    assert ev_two == ev_one and two["pending"] is None
    assert two["units"] == one["units"] and tf_ap(two) == tf_ap(one) == [2, 3]


def test_commit_bad_defense_keeps_pending(tmp_path):
    api = api_s1(tmp_path)
    declare_as_blue(api)
    api.handoff("red")
    before = plain(api._game)
    r = api.action("commit_defense", {"intercepts": [{"unit": "red:T-55-102", "weapon": "ada1", "attempts": 99}]})
    assert not r["ok"] and "supply" in r["error"]
    assert plain(api._game) == before and api._game["pending"]["kind"] == "lrs"   # pending, supply and AP unchanged
    r = api.action("commit_defense", {"intercepts": [{"unit": "blue:1 Alpha", "weapon": "lrs", "attempts": 1}]})
    assert not r["ok"] and plain(api._game) == before                              # wrong team / wrong weapon kind


def test_pending_blocks_other_actions():
    g = game(["DDG-56", "Virginia", "Lima"], ["Sui-1", "T-55-102"])
    engine.declare_lrs(g, CAT, [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-55-102", "shots": 1}])
    waiting = "long-range strike is waiting for Red. Resolve or cancel it first"
    blocked = [
        lambda: engine.asw_attack(g, CAT, "blue:DDG-56", "red:Sui-1", Dice()),
        lambda: engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-55-102", 1, Dice()),
        lambda: engine.move_unit(g, CAT, "blue:DDG-56"),
        lambda: engine.declare_lrs(g, CAT, [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-55-102", "shots": 1}]),
        lambda: engine.declare_close(g, CAT, [{"unit": "blue:DDG-56", "shots": 1}], "red:T-55-102"),
        lambda: engine.long_range_strike(g, CAT, [{"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:T-55-102", "shots": 1}], []),
        lambda: engine.end_engagements(g),
        lambda: engine.resupply(g, CAT, "blue:Lima", "blue:DDG-56", "s1", 1),
        lambda: engine.end_turn(g),
        lambda: engine.adjust_initiative(g, 1),
        lambda: engine.set_round_order(g, [0, 1]),
        lambda: engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 1}),
        lambda: engine.umpire_edit(g, CAT, {"what": "phase", "value": "resupply"}),
        lambda: engine.umpire_edit(g, CAT, {"what": "order", "value": [1, 0]}),
    ]
    for call_it in blocked:
        with pytest.raises(RuleError, match=waiting):
            call_it()
    ev = engine.umpire_edit(g, CAT, {"what": "unit", "unit": "blue:DDG-56", "field": "hp", "value": 1})
    assert g["units"]["blue:DDG-56"]["hp"] == 1 and ev        # other umpire edits still work
    assert g["pending"]["kind"] == "lrs" and g["initiative"]["value"] == 0


def test_cancel_pending_spends_nothing():
    g = game(["1 Alpha"], ["1 Fox"], ap=PER_TF)
    with pytest.raises(RuleError, match="No engagement is waiting"):
        engine.cancel_pending(g)
    with pytest.raises(RuleError, match="No engagement is waiting"):
        engine.commit_defense(g, CAT, {})
    before = copy_state(g)
    engine.declare_lrs(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Fox", "shots": 1}])
    ev = engine.cancel_pending(g)
    assert ev[0]["text"] == "Blue cancels the long-range strike: nothing spent"
    assert g == before                                         # supply, AP and pending exactly as before
    engine.declare_close(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], "red:1 Fox")
    assert "close assault" in engine.cancel_pending(g)[0]["text"] and g == before


def test_pending_incoming_totals():
    g = game(["DDG-56", "DDGX-101"], ["T-54-573", "2:1 Echo"])
    assert engine.pending_incoming(g) is None
    engine.declare_lrs(g, CAT, [
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:2:1 Echo", "shots": 1},
        {"shooter": "blue:DDGX-101", "weapon": "lrs", "target": "red:T-54-573", "shots": 2},
        {"shooter": "blue:DDG-56", "weapon": "lrs", "target": "red:2:1 Echo", "shots": 2}])
    assert engine.pending_incoming(g) == [{"target": "red:2:1 Echo", "name": "2:1 Echo", "shots": 3},
                                          {"target": "red:T-54-573", "name": "T-54-573", "shots": 2}]
    engine.cancel_pending(g)
    g = game(["1:1 Bravo", "1 Alpha"], ["1 Fox"])
    engine.declare_close(g, CAT, FOX_BLOCK[0], FOX_BLOCK[1])
    assert engine.pending_incoming(g) == {"target": "red:1 Fox", "name": "1 Fox", "shots": 4,
                                          "attackers": [{"unit": "blue:1:1 Bravo", "name": "1:1 Bravo"},
                                                        {"unit": "blue:1 Alpha", "name": "1 Alpha"}]}


def test_migrate_adds_pending(tmp_path):
    g = game(["1 Alpha"], ["1 Fox"])
    del g["pending"]
    assert engine.migrate(g)["pending"] is None
    store = Storage(tmp_path)
    api = api_s1(tmp_path, store)
    game_id = declare_as_blue(api)["data"]["game"]["id"]
    again = Api(CAT, store).load_game(game_id)["data"]           # a fresh app, as after a restart
    assert again["viewer"] is None and again["screen_team"] == "red"   # behind the handoff screen
    assert again["pending"] == {"kind": "lrs", "attacker": "blue", "defender": "red"}
    api2 = Api(CAT, store)
    api2.load_game(game_id)
    assert api2.handoff("blue")["data"]["pending"]["attacks"] == STRIKE   # the attacker can still see (and cancel) it
    assert api2.action("cancel_pending", {})["ok"] and api2._game["pending"] is None


def test_attacker_view_has_no_enemy_supply(tmp_path):
    api = api_s1(tmp_path)
    view = api.handoff("blue")["data"]
    for uid, u in view["units"].items():
        if u["team"] == "red":
            assert u["supply"] is None and u["hidden"] is True
            assert all("value" not in s and "cap" in s for s in u["supplies"])
            assert all("left" not in w for w in u["weapons"])
            assert u["messages"] == ["Supply hidden"]
        else:
            assert u["hidden"] is False and isinstance(u["supply"], dict)
            assert all("value" in s for s in u["supplies"]) and u["messages"] != ["Supply hidden"]
    assert any("left" in w for w in view["units"]["blue:DDG-56"]["weapons"])
    assert view["units"]["red:T-55-102"]["weapons"][0]["roll"] == 14   # ratings stay public
    # declare, then look at the log and target lists once more as Blue
    declare_as_blue(api)
    view = api.handoff("blue")["data"]
    blob = json.dumps({"log": view["log"], "pending": view["pending"]})
    assert "supply" not in blob.replace("Supply hidden", "") and view["pending"]["attacks"] == STRIKE


def test_defender_view_has_no_attacker_supply(tmp_path):
    api = api_s1(tmp_path)
    declare_as_blue(api)
    view = api.handoff("red")["data"]
    assert all(u["hidden"] and u["supply"] is None for u in view["units"].values() if u["team"] == "blue")
    assert any(not u["hidden"] and u["supply"] for u in view["units"].values() if u["team"] == "red")
    assert set(view["pending"]) == {"kind", "attacker", "defender", "incoming"}
    assert view["pending"]["incoming"] == [{"target": "red:1 Alpha", "name": "1 Alpha", "shots": 1}]
    blob = json.dumps(view["pending"]) + json.dumps(view["log"])
    for word in ("shooter", "weapon", "blue:1 Alpha", "supply"):
        assert word not in blob
    assert json.dumps(view["units"]["blue:1 Alpha"]["supplies"]) == json.dumps(
        [{"key": "s1", "label": view["units"]["blue:1 Alpha"]["supplies"][0]["label"], "cap": 5},
         {"key": "s2", "label": view["units"]["blue:1 Alpha"]["supplies"][1]["label"], "cap": 1}])
    # a close assault shows the attackers' names and the total only
    api.handoff("blue")
    assert api.action("cancel_pending", {})["ok"]
    api.handoff("blue")
    assert api.action("declare_close", {"attackers": [{"unit": "blue:1 Alpha", "shots": 2}, {"unit": "blue:1:1 Bravo", "shots": 1}],
                                        "target": "red:1 Alpha"})["ok"]
    pend = api.handoff("red")["data"]["pending"]
    assert pend["incoming"] == {"target": "red:1 Alpha", "name": "1 Alpha", "shots": 3,
                                "attackers": [{"unit": "blue:1 Alpha", "name": "1 Alpha"}, {"unit": "blue:1:1 Bravo", "name": "1:1 Bravo"}]}
    assert '"shots": 2' not in json.dumps(pend)


def test_viewer_resets_when_screen_team_changes(tmp_path):
    api = api_s1(tmp_path)
    assert api.handoff("blue")["data"]["viewer"] == "blue"
    view = declare_as_blue(api)["data"]["game"]
    assert view["viewer"] is None and view["screen_team"] == "red"
    assert all(u["hidden"] and u["supply"] is None for u in view["units"].values())
    api.handoff("red")
    view = api.action("commit_defense", {"intercepts": []})["data"]["game"]
    assert view["viewer"] is None and view["screen_team"] == "blue" and view["pending"] is None
    # make two Blue task forces follow each other (the umpire may reorder), then check the viewer is kept
    assert api.umpire_unlock("1234")["ok"]
    assert api.action("umpire", {"what": "order", "value": [0, 2, 1, 3]})["ok"]   # Miami, SF, Beijing, Shanghai
    api.umpire_lock()
    assert api.handoff("blue")["data"]["viewer"] == "blue"
    view = api.action("end_turn", {})["data"]["game"]
    assert view["task_forces"][view["active_tf"]]["name"] == "TF SF" and view["viewer"] == "blue"
    view = api.action("end_turn", {})["data"]["game"]                              # now Red's task force: hand over again
    assert view["viewer"] is None and view["screen_team"] == "red"


def test_declare_and_commit_need_the_right_viewer(tmp_path):
    api = api_s1(tmp_path)
    payload = {"attacks": STRIKE}
    assert api.action("declare_lrs", payload)["error"] == "Hand the screen to Blue first"   # nobody holds the screen
    api.handoff("red")
    assert api.action("declare_lrs", payload)["error"] == "Hand the screen to Blue first"
    assert api.action("declare_close", {"attackers": [], "target": "red:1 Alpha"})["error"] == "Hand the screen to Blue first"
    declare_as_blue(api)
    assert api.action("commit_defense", {"intercepts": []})["error"] == "Hand the screen to Red first"   # nobody
    api.handoff("blue")
    assert api.action("commit_defense", {"intercepts": []})["error"] == "Hand the screen to Red first"   # the attacker
    api.handoff("red")
    assert api.action("cancel_pending", {})["error"] == "Only the attacking team or the umpire can cancel"
    assert api._game["pending"] is not None
    api.handoff("blue")
    assert api.action("cancel_pending", {})["ok"] and api._game["pending"] is None
    declare_as_blue(api)                                        # nothing was spent, so the same strike can be declared again
    api.handoff("red")
    assert api.action("commit_defense", {"intercepts": []})["ok"]


def test_one_undo_reverts_whole_engagement(tmp_path):
    api = api_s1(tmp_path)
    before = plain(api._game)
    declare_as_blue(api)
    api.handoff("red")
    assert api.undo()["error"] == "An engagement is waiting for Red. Use Cancel instead"
    assert api.action("commit_defense", {"intercepts": []})["ok"]
    assert api._game["units"]["blue:1 Alpha"]["supply"]["s2"] == 0
    api.handoff("blue")                                         # the result goes back to the acting team, who may undo
    assert api.undo()["ok"] and plain(api._game) == before      # one Undo: back to before the declaration
    declare_as_blue(api)
    assert api.umpire_unlock("1234")["ok"]
    assert api.undo()["ok"] and plain(api._game) == before      # the umpire may undo a waiting engagement
    assert api.handoff("blue")["data"]["pending"] is None


def test_umpire_sees_all_and_handoff_locks(tmp_path):
    api = api_s1(tmp_path)
    assert api.umpire_unlock("1234")["ok"]
    view = api.game()["data"]
    assert view["viewer"] == "all" and view["umpire"] is True
    assert all(not u["hidden"] and isinstance(u["supply"], dict) for u in view["units"].values())
    assert api.action("declare_lrs", {"attacks": STRIKE})["ok"]                  # the umpire may act for either team
    full = api.game()["data"]["pending"]
    assert full["attacks"] == STRIKE and full["incoming"][0]["shots"] == 1
    view = api.handoff("red")["data"]                                             # any handoff locks umpire mode
    assert view["umpire"] is False and view["viewer"] == "red" and api.umpire_status()["data"]["unlocked"] is False
    assert view["units"]["blue:1 Alpha"]["supply"] is None and "attacks" not in view["pending"]
    assert api.handoff("green")["error"] == "Team must be blue or red"
    # a finished game is open to everyone, but only the umpire and cancel_pending act on it
    api.handoff("blue")
    assert api.action("cancel_pending", {})["ok"]
    api.umpire_unlock("1234")
    assert api.action("umpire", {"what": "influence", "value": 12})["ok"]
    view = api.handoff("blue")["data"]
    assert view["viewer"] == "all" and isinstance(view["units"]["red:1 Alpha"]["supply"], dict)
    assert "game is over" in api.action("move", {"unit": "blue:1 Alpha"})["error"]


def test_resupply_event_private_in_log(tmp_path):
    api = Api(CAT, Storage(tmp_path))
    api.new_game("Situation 1")
    finish_buying(api)
    assert api.action("round_order", {"order": [1, 2, 0, 3]})["ok"]               # SF first: it has Lima
    api.umpire_unlock("1234")
    assert api.action("umpire", {"what": "unit", "unit": "blue:DDG-56", "field": "s1", "value": 3})["ok"]
    api.handoff("blue")
    assert api.action("end_engagements", {})["ok"]
    r = api.action("resupply", {"from": "blue:Lima", "to": "blue:DDG-56", "slot": "s1", "amount": 2})
    assert r["ok"]
    api.handoff("red")
    entries = {e["title"]: [x["text"] for x in e["events"]] for e in api.game()["data"]["log"]}
    assert "Lima resupplied DDG-56" in entries["Resupply"]
    assert "Umpire edited DDG-56's supply" in entries["Umpire edit"]
    assert not any("gave" in t or "set to" in t for texts in entries.values() for t in texts)
    api.handoff("blue")
    mine = {e["title"]: [x["text"] for x in e["events"]] for e in api.game()["data"]["log"]}
    assert any("gave 2" in t and "has 18 left" in t for t in mine["Resupply"])
    assert any("supply set to 3" in t for t in mine["Umpire edit"])


def test_lrs_close_kinds_removed(tmp_path):
    api = api_s1(tmp_path)
    api.handoff("blue")
    assert api.action("lrs", {"attacks": STRIKE, "intercepts": []})["error"] == "Unknown action lrs"
    assert api.action("close", {"attackers": [], "defender": {}})["error"] == "Unknown action close"
    assert api._game["units"]["blue:1 Alpha"]["supply"]["s2"] == 1


# ---------------------------------------------------------------- V0.91 stage 2 review: screen guards, leaks, undo

def test_team_actions_need_the_acting_team_at_the_screen(tmp_path):
    api = api_s1(tmp_path)                                       # Blue's Miami acts; nobody holds the screen yet
    steps = len(api._undo)                                       # the buy step and the order already pushed undo steps
    team_payloads = {"move": {"unit": "blue:1 Alpha"}, "asw": {"hunter": "blue:DDG-56", "sub": "red:Sui-1"},
                     "torpedo": {"sub": "blue:Virginia", "target": "red:T-55-102", "distance": 1},
                     "end_engagements": {}, "end_turn": {}, "initiative": {"delta": 1},
                     "resupply": {"from": "blue:Lima", "to": "blue:DDG-56", "slot": "s1", "amount": 1}}
    for view in (None, "red"):                                   # the gate, and the wrong team
        api.handoff(view)
        before = plain(api._game)
        for kind, payload in team_payloads.items():
            assert api.action(kind, payload)["error"] == "Hand the screen to Blue first", (view, kind)
        assert plain(api._game) == before and len(api._undo) == steps   # a refusal leaves no trace, not even an undo step
    api.handoff("blue")
    assert api.action("initiative", {"delta": 1})["ok"]          # the right team passes the guard
    api.umpire_unlock("1234")                                    # the umpire may act for either team
    assert api.action("end_engagements", {})["ok"]


def test_round_order_open_to_every_perspective(tmp_path):
    for view in (None, "blue", "red"):
        api = Api(CAT, Storage(tmp_path / str(view)))
        api.new_game("Situation 1")
        finish_buying(api)
        api.handoff(view)
        assert api.action("round_order", {"order": [0, 2, 1, 3]})["ok"], view


def test_pending_message_beats_screen_message(tmp_path):
    api = api_s1(tmp_path)
    declare_as_blue(api)                                         # viewer is now None (red holds the screen)
    assert "is waiting for Red" in api.action("end_turn", {})["error"]


def test_undo_needs_the_team_that_acted(tmp_path):
    api = api_s1(tmp_path)
    api.handoff("blue")
    assert api.action("move", {"unit": "blue:1 Alpha"})["ok"]
    api.handoff("red")
    assert api.undo()["error"] == "Hand the screen to Blue first"
    api.handoff(None)
    assert api.undo()["error"] == "Hand the screen to Blue first"
    assert api.handoff("blue") and api.undo()["ok"]
    # the order step has no acting team: any perspective may take it back
    api.handoff("red")
    assert api.undo()["ok"] and api._game["phase"] == "order"


def test_player_cannot_undo_back_into_a_waiting_engagement(tmp_path):
    api = api_s1(tmp_path)
    declare_as_blue(api)
    api.umpire_unlock("1234")
    assert api.action("umpire", {"what": "unit", "unit": "red:1 Alpha", "field": "hp", "value": 1})["ok"]  # snapshot holds pending
    api.handoff("red")
    assert api.action("commit_defense", {"intercepts": []})["ok"]
    api.handoff("blue")
    assert "Ask the umpire" in api.undo()["error"]               # otherwise the defender could choose again after the dice
    assert api._game["pending"] is None


def test_no_hidden_data_in_any_view_after_declaration(tmp_path):
    api = api_s1(tmp_path)
    attacks = [{"shooter": "blue:1:1 Bravo", "weapon": "lrs", "target": "red:1 Delta", "shots": 1},
               {"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 1}]
    r = declare_as_blue(api, attacks)
    # the events returned to the attacker's declaration contain no supply either
    assert "supply" not in json.dumps(r["data"]["events"]).lower()
    for view in ("red", None):
        data = api.handoff(view)["data"]
        pend = json.dumps(data["pending"])
        for word in ("shooter", "weapon", "attacks", "blue:1:1 Bravo", "Bravo", "blue:1 Alpha"):
            assert word not in pend, (view, word)
        for uid, u in data["units"].items():
            if u["team"] == "blue":
                assert u["supply"] is None and "value" not in json.dumps(u["supplies"]) and "left" not in json.dumps(u["weapons"]), (view, uid)
        assert "Lima" not in json.dumps(data["log"]) and "shot(s) at" in json.dumps(data["log"])
        assert "rolls at" not in json.dumps({k: u["messages"] for k, u in data["units"].items() if u["team"] == "blue"})
    # the attacker sees no enemy supply either, and the red perspective sees only its own
    data = api.handoff("blue")["data"]
    for u in data["units"].values():
        if u["team"] == "red":
            assert u["supply"] is None and "left" not in json.dumps(u["weapons"]) and "value" not in json.dumps(u["supplies"])


def test_result_events_hide_nothing_private_and_torpedo_stays_immediate(tmp_path):
    api = api_s1(tmp_path)
    declare_as_blue(api)
    api.handoff("red")
    res = api.action("commit_defense", {"intercepts": []})
    assert res["ok"] and res["data"]["game"]["viewer"] is None
    text = json.dumps(res["data"]["events"])
    assert "supply" not in text.replace("supply is still spent", "")   # AP and HP left are public; supply numbers are not
    # torpedo / ASW resolve at once and their events carry no supply
    g = game(["Virginia", "DDG-56"], ["T-55-102", "Sui-1"])
    ev = engine.torpedo_attack(g, CAT, "blue:Virginia", "red:T-55-102", 1, Dice(15, 20))
    assert g["pending"] is None and "supply" not in json.dumps(ev)


def test_catalog_holds_no_live_state(tmp_path):
    api = api_s1(tmp_path)
    declare_as_blue(api)
    cat = json.dumps(api.catalog()["data"])
    assert "pending" not in cat and "hidden" not in cat and "viewer" not in cat


def test_failed_declare_leaves_no_pending_and_no_undo_step(tmp_path):
    api = api_s1(tmp_path)
    api.handoff("blue")
    before, steps = plain(api._game), len(api._undo)
    bad = [{"shooter": "blue:1 Alpha", "weapon": "lrs", "target": "red:1 Alpha", "shots": 99}]
    assert not api.action("declare_lrs", {"attacks": bad})["ok"]
    assert plain(api._game) == before and api._game["pending"] is None and len(api._undo) == steps
