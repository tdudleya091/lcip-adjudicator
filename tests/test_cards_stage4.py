"""Stage 4 tests: the 75 new cards and the mechanisms behind them (scripted dice, so every branch is deterministic).

Helpers come from test_cards (give, use, commit, ...) and test_engine (Dice, game).
"""
import json

import pytest

from lcip import cards, engine
from lcip.api import Api
from lcip.cards import CardCatalog
from lcip.engine import RuleError
from lcip.paths import resource_dir
from lcip.storage import Storage
from tests.test_cards import (CAT, CC, PER_TF, Dice, acting_red, advance, api_buy, blob, card_data, catalog_plus, commit, give,
                              next_turn, texts, tf_ap, use)
from tests.test_engine import end_buying, game, plain

STAGE3 = {"thaad", "prsm", "ugv", "gpi", "b2", "lrhw", "pao", "coord_degradation", "joint_fires", "host_nation_log", "mil_intel",
          "attacking_ai", "vbat", "gps_spoofing", "torpedo_attack", "p8a"}
NEW_IDS = {i for i, c in CC.cards.items() if c["team"] == "blue"} - STAGE3  # V0.92: Blue cards only (the 83 Red cards are in test_red_cards)
COVERED = set()  # ids whose branches test_every_card_every_branch ran

COSTS = {
    "purple": dict(thaad=5, patriot=4, gator=1),
    "red": dict(prsm=1, tomahawk=2, lrhw=5, hgv=5, gpi=5, uuv_attack=4, ugv=1, anti_tank=1, f22=4, cap=4, aewc=4, b1b=4, stealth_helo=3,
                b2=4, b52=4, ngad=4, sub_strike=5, naval_swarm=2, unmanned_helo=1, maritime_mines=3, deep_strikes=3, valkyrie=2,
                torpedo_attack=4, cas=2, anglico=4, joint_fires=3, scatterable_mines=2),
    "blue": dict(ea18=1, coord_degradation=5, unmanned_hacking=3, sfg_advisors=4, tactical_cyber_attack=3, psyop=3, pao=2, civil_affairs=2,
                 sfab=4, cyber_exploit=5, signal_management=2, mef_info_group=4, false_death=4, attacking_ai=4, influence_ops=5,
                 humanitarian_ops=4, combat_camera=3, self_healing_network=4, sigint=3, coord_deception=1, cut_the_link=4, blindspot=4,
                 osint=1, gps_spoofing=3, ems_defense=3, attack_on_c2=3, tactical_cyber_defense=2, defensive_cyber=5, offensive_cyber=5,
                 ems_attack=2),
    "green": dict(marsoc_halo=3, combat_engineers=2, seal_insertion=4, unmanned_boats=2, expeditionary_log=4, heavy_lift=3, uuv_defense=3,
                  logistics_resiliency=5, raider_sabotage=2, mine_clearing=3, host_nation_log=4, logistics_unmanned=2,
                  riverine_squadron=2, active_denial=2, seaplane=3),
    "yellow": dict(space_satellites=5, jstars=5, mux=2, ai_targeting=3, vbat=1, quadcopter=1, mdtf=5, u2=4, helo_asw=1,
                   network_resiliency=4, behind_enemy_lines=2, ground_sensors=2, hab=3, mil_intel=1, uuv_isr=1, p8a=3),
}


def big_game4(**kw):
    """big_game plus Blue DDGX-101, Ohio and 1 Fox (log1), and Red 1 Lima (log), 1:1 Kilo (ADA) and 1:1 Echo (rocket)."""
    blue = ["1:1 Delta", "1:1 Charlie", "1 Alpha", "1:1 Bravo", "2 Alpha", "3 Alpha", "4 Alpha", "1 Victor", "DDG-56", "Virginia", "Lima",
            "DDGX-101", "Ohio", "1 Fox"]
    red = ["T-55-102", "T-76-201", "1 Fox", "2 Fox", "3 Fox", "Sui-1", "Sui-2", "Shang II", "T-52-172", "T-55-103", "1 Lima", "1:1 Kilo", "1:1 Echo"]
    g = game(blue, red, ap=kw.pop("ap", PER_TF), **kw)
    g["network"] = {"blue": 0, "red": 0}
    return g


def advance_rng(g, rng):
    """Every task force ends its activation; the rng feeds the start-of-turn rolls of the new turn."""
    events = []
    for _ in range(len(g["task_forces"])):
        events += engine.end_turn(g, None, rng)
    return events


def hit(unit, shots=1):
    return {"unit": unit, "shots": shots}


# ---------------------------------------------------------------- the catalog

def test_catalog_91_cards_categories_and_costs():
    assert len(CC.cards) == 174 and len(NEW_IDS) == 75 and sum(c["team"] == "blue" for c in CC.cards.values()) == 91
    for cat, costs in COSTS.items():
        assert {i for i, c in CC.cards.items() if c["category"] == cat and c["team"] == "blue"} == set(costs), cat
        assert {i: CC.cards[i]["cost"] for i in costs} == costs, cat
    assert [len([1 for c in CC.cards.values() if c["category"] == k and c["team"] == "blue"]) for k in ("purple", "red", "blue", "green", "yellow")] == [3, 27, 30, 15, 16]
    assert CAT.types["blue_sof"]["fixed_return_fire"] == 2 and CAT.types["blue_sof"]["units"] == []


def test_stage4_validation_errors():
    def bad(match, *extra, **over):
        with pytest.raises(ValueError, match=match):
            CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(**over), *extra]})
    instr = {"type": "instruction", "text": "t"}
    bad(r"Card x: resist.by: unknown card 'nope'", resist=[{"by": "nope", "delta": -1}])
    det = {"by": ["fighter"], "detect": 5, "on_detect": "damage"}
    bad(r"detection: give it on the card or on its options, not both", detection=det,
        effects=[{"type": "choice", "options": [{"label": "a", "detection": det, "effects": []}]}])
    bad(r"can't have its own check", select={"when": "after", "count": None, "team": "enemy"},
        effects=[{"type": "modifier", "kinds": ["lrs"], "delta": 1, "against": "selected", "check": 5}])
    bad(r"select.count", select={"count": None, "team": "enemy"}, effects=[])
    bad(r"Card x: effects\[0\]\.success: is required", effects=[{"type": "dice", "count": 1, "roll": 5}])
    bad(r"effects\[0\]\.success\[0\]", effects=[{"type": "dice", "count": 1, "roll": 5, "success": [{"type": "dice", "count": 1, "roll": 5, "success": [instr]}]}])
    bad(r"blocks", effects=[{"type": "modifier", "kinds": ["block"], "delta": 0, "blocks": "everything"}])
    bad(r"shield_check", effects=[{"type": "modifier", "kinds": ["shield"], "delta": 0}])
    bad(r"pick_tags", effects=[{"type": "modifier", "kinds": ["card_attack"], "delta": -1, "against": "own_card"}])
    bad(r"unknown unit type", effects=[{"type": "spawn_unit", "unit_type": "blue_nothing", "name": "N"}])
    bad(r"not a blue unit type", effects=[{"type": "spawn_unit", "unit_type": "red_inf1", "name": "N"}])
    bad(r"opposed_roll|win", effects=[{"type": "opposed_roll", "lose": []}])
    bad(r"bmd_roll", on_attach=[{"type": "attach_bonus", "slots": [{"key": "s", "label": "S", "start": 1}],
                                 "weapons": [{"key": "w", "kind": "intercept", "label": "W", "roll": 5, "bmd_roll": 40, "slot": "s"}]}])
    # a well-formed stage-4 card loads with its defaults
    ok = CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(check=10, resist=[{"by": "x", "delta": -2}], effects=[
        {"type": "direct_damage"}] and [instr])]})
    assert ok.cards["x"]["check"] == 10
    assert CC.cards["tactical_cyber_attack"]["select"] == {"when": "after", "count": None, "team": "enemy", "categories": ["ada", "ship"]}
    assert CC.cards["maritime_mines"]["effects"][0]["amount"] == 1 and CC.cards["maritime_mines"]["effects"][0]["target"] == "selected"
    form = CC.form_spec(CC.cards["cap"])
    assert form["hands"] and form["options"][1]["needs"]["own_card"] == {"tags": ["aviation"]}
    assert CC.form_spec(CC.cards["ngad"])["needs"]["nullify"]["priority"]
    valk = CC.form_spec(CC.cards["valkyrie"])
    assert not valk["hands"] and [o["hands"] for o in valk["options"]] == [False, True] and valk["options"][1]["detection"]["detect"] == 9
    assert CC.form_spec(CC.cards["behind_enemy_lines"])["check"] == 14


def test_card_level_check_gates_all_effects():
    for roll, ok in ((14, True), (15, False)):
        g = big_game4()
        uid = give(g, "blue", "behind_enemy_lines")
        ev = use(g, uid, {}, Dice(roll))
        assert (g["pending"] is not None) is ok and any(e["kind"] == "instruction" for e in ev) is ok
        assert (f"Card Behind enemy lines: rolled {roll} > 14, no effect" in blob(ev)) is (not ok)
        assert g["cards"][uid]["status"] == "used"                                    # "while used" = stays in play, once per turn (V0.92 decision 7), so not "spent"


def test_option_level_detection_only_for_that_option():
    g = big_game4()
    uid = give(g, "blue", "valkyrie")
    use(g, uid, {"option": 0})
    assert g["pending"] is None and g["modifiers"]                                    # option 0 resolves at once
    g = big_game4()
    target = give(g, "red", "b52")
    reveal(g, target)                                                                 # V0.93: option 1 needs a revealed enemy aviation card
    uid = give(g, "blue", "valkyrie")
    use(g, uid, {"option": 1, "cards": [target]})
    assert g["pending"]["kind"] == "card"
    assert cards.pending_card_incoming(g)["detection"]["detect"] == 9
    with pytest.raises(RuleError, match="can't be detected"):                         # no detection on option 0
        g2 = big_game4()
        u2 = give(g2, "blue", "valkyrie")
        use(g2, u2, {"option": 0})
        cards._check_defense(g2, CAT, g2["cards"][u2], CC.cards["valkyrie"], {"option": 0}, {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}})


# ---------------------------------------------------------------- nullify, deltas, shields, blocks

def reveal(g, *uids):
    for u in uids:
        g["cards"][u]["revealed"] = True


def test_nullify_priority_list_and_random_fill():
    g = big_game4()
    a, b, c = (give(g, "red", "b52"), give(g, "red", "b1b"), give(g, "red", "uuv_attack"))
    cap_tags = [give(g, "red", "ngad")]
    reveal(g, a)
    cap = give(g, "blue", "cap")
    # CAP option A: up to 2 aviation cards not unmanned. Candidates: b52 (revealed), b1b (hidden); ngad and uuv_attack are excluded.
    with pytest.raises(RuleError, match=r"Choose 1 revealed card\(s\) to nullify"):
        use(g, cap, {"option": 0}, Dice())
    with pytest.raises(RuleError, match="only revealed"):
        use(g, cap, {"option": 0, "cards": [b]}, Dice())
    use(g, cap, {"option": 0, "cards": [a]})                                         # declared: waits for detection
    ev = commit(g, {}, Dice(12, 1))                                                   # check 12, then randint(1, 1) for the second card
    assert g["cards"][a]["nullified_until"] == "permanent" and g["cards"][b]["nullified_until"] == "permanent"
    assert g["cards"][b]["revealed"] and g["cards"][c]["nullified_until"] is None and g["cards"][cap_tags[0]]["nullified_until"] is None
    # the priority list can name a card that is no longer a candidate: it is skipped and the random fill takes over
    g = big_game4()
    a, b = give(g, "red", "b52"), give(g, "red", "b1b")
    reveal(g, a, b)
    ngad = give(g, "blue", "ngad")
    use(g, ngad, {"cards": [b]})
    commit(g, {}, Dice(14, 14, 20, 20, 1))                                         # two successes: b first (priority), then the random one
    assert g["cards"][b]["nullified_until"] == "permanent" and g["cards"][a]["nullified_until"] == "permanent"


def test_target_delta_single_check_and_dice():
    # CAP option B on a Blue aviation card: a Red nullify must make 8 less
    g = big_game4()
    b2 = give(g, "blue", "b2")
    reveal(g, b2)                                                                     # a Red nullify can only be aimed at a revealed card
    cap = give(g, "blue", "cap")
    use(g, cap, {"option": 1, "own_card": b2})
    commit(g, {}, Dice(12))                                                           # CAP check 12 passes (user: less than 13)
    assert g["modifiers"][0]["against_cards"] == [b2]
    with pytest.raises(RuleError, match="Pick one of your own aviation cards"):
        use(g, give(g, "blue", "cap"), {"option": 1, "own_card": give(g, "blue", "pao")})
    acting_red(g)
    red_null = catalog_plus(card_data(id="rnull", name="Zapper", tags=["cyber"], effects=[{"type": "nullify", "check": 14, "tags": ["aviation"], "count": 1}]))
    z = give(g, "red", "rnull", cc=red_null)
    ev = use(g, z, {"cards": [b2]}, Dice(7), cc=red_null)                             # check 14 passes with a 7, but the CAP delta makes it 6
    assert g["cards"][b2]["nullified_until"] is None and "resists: rolled 7 > 6" in blob(ev)
    z2 = give(g, "red", "rnull", cc=red_null)
    use(g, z2, {"cards": [b2]}, Dice(6), cc=red_null)                                 # 6 <= 6: lands
    assert g["cards"][b2]["nullified_until"] == "permanent"
    # NGAD resists Unmanned hacking by 7; dice assignment
    for first, nullified in ((7, False), (6, True)):
        g = big_game4()
        ngad = give(g, "blue", "ngad")
        acting_red(g)
        uh = give(g, "red", "unmanned_hacking")
        ev = use(g, uh, {}, Dice(first, 20, 20, 20, 1))
        assert (g["cards"][ngad]["nullified_until"] == "permanent") is nullified
        assert ("NGAD resists" in blob(ev)) is (not nullified)
    # with two dice the target with a negative delta takes the lowest die
    g = big_game4()
    ngad, ai = give(g, "blue", "ngad"), give(g, "blue", "ugv")
    cc = catalog_plus(card_data(id="mn", name="Multi", tags=["cyber"], effects=[{"type": "dice", "count": 2, "roll": 13, "success": [{"type": "nullify", "tags": [], "count": 1}]}]))
    cc.cards["ngad"]["resist"] = [{"by": "mn", "delta": -7}]
    acting_red(g)
    mn = give(g, "red", "mn", cc=cc)
    use(g, mn, {}, Dice(12, 5, 1, 1), cc=cc)                                          # dice 12 and 5: NGAD (needs <=6) takes the 5, the other card the 12
    assert g["cards"][ngad]["nullified_until"] == "permanent" and g["cards"][ai]["nullified_until"] == "permanent"


def shield_game(shield_roll, tags_card="expeditionary_log"):
    """Blue holds an armed Logistics resiliency shield and an unrevealed logistics card; Red then nullifies it. Returns (g, events, ids)."""
    g = big_game4()
    log = give(g, "blue", tags_card)
    reveal(g, log)                                                                    # Red can only aim a nullify at a revealed card
    lr = give(g, "blue", "logistics_resiliency")
    use(g, lr, {"option": 1})
    acting_red(g)
    cc = catalog_plus(card_data(id="xnull", name="Saboteur", effects=[{"type": "nullify", "tags": ["logistics"], "count": 1}]))
    x = give(g, "red", "xnull", cc=cc)
    ev = use(g, x, {"cards": [log]}, Dice(shield_roll), cc=cc)                        # the picked card meets the shield roll
    return g, ev, (log, lr)


def test_shield_success_fail_and_discard():
    g, ev, (log, lr) = shield_game(12)
    assert g["cards"][log]["nullified_until"] is None and "shields Expeditionary logistics: rolled 12 ≤ 12, attack nullified" in blob(ev)
    assert g["cards"][lr]["status"] == "discarded" and not [m for m in g["modifiers"] if "shield" in m["kinds"]]
    g, ev, (log, lr) = shield_game(13)
    assert g["cards"][log]["nullified_until"] == "permanent" and "rolled 13 > 12, the shield fails" in blob(ev)
    assert g["cards"][lr]["status"] == "discarded"                                    # discarded either way
    # hand_random discard and nullify meet the shield too
    g = big_game4()
    log, lr = give(g, "blue", "heavy_lift"), give(g, "blue", "logistics_resiliency")
    use(g, lr, {"option": 1})
    acting_red(g)
    ev = use(g, give(g, "red", "cut_the_link"), {}, Dice(12, 1, 3))
    assert "attack nullified" in blob(ev) and g["cards"][log]["status"] == "ready"


def test_blocks_network_ap_intercept_actions():
    # network_add: exactly one attempt is cancelled
    g = big_game4()
    use(g, give(g, "blue", "self_healing_network"), {}, Dice(12))
    acting_red(g)
    ev = use(g, give(g, "red", "coord_degradation"), {}, Dice(2))
    assert g["network"]["blue"] == 0 and "Self-healing network blocks Red's attempt to add 4 cubes" in blob(ev)
    assert not [m for m in g["modifiers"] if "block" in m["kinds"]]
    use(g, give(g, "red", "coord_degradation"), {}, Dice(2))
    assert g["network"]["blue"] == 4
    # ap_loss: blocks the next enemy AP loss, once
    g = big_game4()
    use(g, give(g, "blue", "network_resiliency"), {"option": 0}, Dice(11))
    acting_red(g)
    before = tf_ap(g)
    ev = use(g, give(g, "red", "ems_attack"), {"option": 0, "tf": 0}, Dice(14))
    assert "Network resiliency blocks the AP loss" in blob(ev) and tf_ap(g)[0] == before[0]
    use(g, give(g, "red", "ems_attack"), {"option": 0, "tf": 0}, Dice(14))
    assert tf_ap(g)[0] == before[0] - 2
    # intercept and actions blocks on selected units
    g = big_game4()
    tca = give(g, "blue", "tactical_cyber_attack")
    use(g, tca, {}, Dice(12))
    assert g["pending"]["kind"] == "card_select"
    cards.commit_select(g, CAT, CC, ["red:1:1 Kilo"])
    with pytest.raises(RuleError, match=r"1:1 Kilo can't intercept this turn \(Tactical cyber attack\)"):
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:T-76-201", "shots": 1}],
                                 [{"unit": "red:1:1 Kilo", "weapon": "intercept", "attempts": 1}], Dice())
    b2 = give(g, "blue", "b2")
    use(g, b2, {"targets": [hit("red:T-76-201", 4)]})
    with pytest.raises(RuleError, match="can't intercept this turn"):
        commit(g, {"detect": {"unit": "red:1:1 Kilo", "weapon": "intercept"}}, Dice())
    assert g["pending"]["kind"] == "card"
    ads = big_game4()
    a = give(ads, "blue", "active_denial", "blue:1 Alpha")
    use(ads, a, {}, Dice(13))
    cards.commit_select(ads, CAT, CC, ["red:1 Fox"])
    acting_red(ads)
    with pytest.raises(RuleError, match=r"1 Fox can't act this turn \(Active denial system\)"):
        engine.declare_close(ads, CAT, [{"unit": "red:1 Fox", "shots": 1}], "blue:1 Alpha")
    with pytest.raises(RuleError, match="can't act this turn"):
        engine.move_unit(ads, CAT, "red:1 Fox")
    engine.umpire_edit(ads, CAT, {"what": "active_tf", "value": 0})
    ev = engine.close_combat(ads, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 1}, Dice(20, 20))
    assert "1 Fox fires at 1 Alpha" in blob(ev)                                       # return fire is a free defender action


def test_nullify_kind_on_checks_dice_and_detection():
    # EA-18 -9 on a Red nullify check; Cyber exploit +4 on a Blue cyber dice card
    g = big_game4()
    use(g, give(g, "blue", "ea18"), {})
    commit(g, {}, Dice(14))                                                           # nobody responds: no detection roll
    acting_red(g)
    ev = use(g, give(g, "red", "attacking_ai"), {"option": 0}, Dice(4))
    assert "rolled 4 > 3, no effect" in blob(ev)
    # detection by a Red unit against a Blue card: the intercept is -9 too
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    b2 = give(g, "blue", "b2")
    use(g, b2, {"targets": [hit("red:T-76-201", 4)]})
    ev = commit(g, {"detect": {"unit": "red:T-55-102", "weapon": "ada1"}}, Dice(4, 6, 20, 20, 20, 20))
    assert "intercept roll 6 > 5 (base 14, EA-18 Growler −9)" in blob(ev) and "gets through" in blob(ev)
    # the dice value of Unmanned hacking and its natural-1 rule
    g = big_game4()
    use(g, give(g, "blue", "cyber_exploit"), {}, Dice(14))
    r = give(g, "red", "vbat")
    ev = use(g, give(g, "blue", "unmanned_hacking"), {}, Dice(17, 18, 20, 20, 1))
    assert "vs ≤17: 1 success" in blob(ev) and g["cards"][r]["nullified_until"] == "permanent"


def test_card_interceptor_pool_spend_expiry():
    g = big_game4()
    f22 = give(g, "blue", "f22")
    use(g, f22, {"option": 1})
    ev = commit(g, {}, Dice(12))
    assert g["cards"][f22]["interceptor"] == {"left": 4, "roll": 12, "until_turn": 1}
    armed = [e for e in ev if "intercept rolls at" in e["text"]][0]
    assert armed["team"] == "blue" and "4" not in armed["public"] and "12" not in armed["public"]   # Red isn't told the count or rating
    acting_red(g)
    shot = [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:DDG-56", "shots": 2}]
    with pytest.raises(RuleError, match="F-22 escorts has only 4 intercept roll"):
        engine.long_range_strike(g, CAT, shot, [{"card": f22, "attempts": 5}], Dice())
    with pytest.raises(RuleError, match="Unknown card: c999"):
        engine.long_range_strike(g, CAT, shot, [{"card": "c999", "attempts": 1}], Dice())
    g["network"]["blue"] = 2                                                          # -4 on a card interceptor too
    ev = engine.long_range_strike(g, CAT, shot, [{"card": f22, "attempts": 2}, {"unit": "blue:DDG-56", "weapon": "intercept", "attempts": 1}], Dice(5, 8, 5, 8))
    assert g["cards"][f22]["interceptor"]["left"] == 2
    assert "F-22 escorts commits 2 intercept roll(s) (intercepts on ≤8 (base 12, network −4))" in blob(ev) and "INTERCEPTED by F-22 escorts" in blob(ev)
    assert g["units"]["blue:DDG-56"]["supply"]["s2"] == 9
    # a Red card can't name a Blue card, and a BMD penalty applies
    g["network"]["blue"] = 0
    hg = give(g, "red", "hgv")
    use(g, hg, {"targets": [hit("blue:DDG-56", 4)]})
    ev = commit(g, {"intercepts": [{"card": f22, "attempts": 1}]}, Dice(5, 4, 20, 20, 20))
    assert "≤4 (base 12, BMD −8)" in blob(ev)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    assert g["cards"][f22]["interceptor"] is None                                     # armed rolls last to the end of the turn
    with pytest.raises(RuleError, match="has only 0 intercept"):
        engine._intercept_pool(g, CAT, [{"card": f22, "attempts": 1}], {"blue"}, {})
    # the nullified card can't intercept
    g = big_game4()
    f22 = give(g, "blue", "f22")
    use(g, f22, {"option": 1})
    commit(g, {}, Dice(12))
    cards.nullify_card(g, CC, g["cards"][f22], "turn")
    with pytest.raises(RuleError, match="has only 0"):
        engine._intercept_pool(g, CAT, [{"card": f22, "attempts": 1}], {"blue"}, {})


def test_bmd_roll_only_when_ballistic():
    g = big_game4()
    p = give(g, "blue", "patriot", "blue:1:1 Delta")
    delta = g["units"]["blue:1:1 Delta"]
    assert engine.max_hp(CAT, delta) == 3 and delta["supply"][f"{p}.s"] == 4
    w = engine.weapon(CAT, delta, "patriot")
    assert engine.rating_text(g, delta, w) == "≤14" and w["label"] == "PATRIOT intercept"
    assert engine.rating_text(g, delta, w, ctx={"bmd_penalty": 8}) == "≤6 (base 14, BMD −8)"         # not ballistic: unit LRS style
    assert engine.rating_text(g, delta, w, ctx={"bmd_penalty": 8, "ballistic": True}) == "≤4 (base 14, PATRIOT BMD −2, BMD −8)"
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 1}],
                                  [{"unit": "blue:1:1 Delta", "weapon": "patriot", "attempts": 1}], Dice(5, 14))
    assert "intercepts on ≤14" in blob(ev) and "INTERCEPTED" in blob(ev)
    g["turn"] += 1                                                                    # V0.93: the Delta defended once this turn
    hg = give(g, "red", "hgv")
    use(g, hg, {"targets": [hit("blue:1:1 Delta", 4)]})
    ev = commit(g, {"intercepts": [{"unit": "blue:1:1 Delta", "weapon": "patriot", "attempts": 1}]}, Dice(5, 4, 20, 20, 20))
    assert "≤4 (base 14, PATRIOT BMD −2, BMD −8)" in blob(ev) and "INTERCEPTED" in blob(ev) and delta["supply"][f"{p}.s"] == 2


# ---------------------------------------------------------------- turn start, resupply, spawned units

def test_on_turn_start_runs_for_deployed_only():
    g = big_game4()
    helo = give(g, "blue", "helo_asw", "blue:DDGX-101")
    for bad in ("blue:1:1 Bravo", "blue:Ohio"):                                      # armor and a submarine can't carry it
        with pytest.raises(RuleError, match="can't attach|can only attach"):
            give(g, "blue", "helo_asw", bad)
    ev = advance_rng(g, Dice())                                                       # not deployed yet: no roll (an empty Dice fails on any roll)
    assert "Helo ASW" not in blob(ev)
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "engage"})
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    use(g, helo, {})
    assert g["cards"][helo]["deployed"] and g["cards"][helo]["status"] == "spent"
    ev = advance_rng(g, Dice(15))                                                     # turn 3 starts: its roll comes before the buy step
    end_buying(g)
    assert "TABLE: A submarine in the Helo ASW hexes is detected." in blob(ev) and "Card Helo ASW: rolled 15 ≤ 15" in blob(ev)
    engine.set_round_order(g, range(2))
    ev = advance_rng(g, Dice(16))
    end_buying(g)
    assert "rolled 16 > 15, no effect" in blob(ev) and "TABLE" not in blob(ev)
    engine.set_round_order(g, range(2))
    g["units"]["blue:DDGX-101"]["hp"] = 0                                             # the host died: silent from then on
    cards.sweep(g, CC)
    ev = advance_rng(g, Dice())
    assert "Helo ASW" not in blob(ev)


def test_resupply_categories_enforced_and_host_source():
    g = big_game4()
    g["units"]["blue:Lima"]["supply"]["s1"] = 10
    ex = give(g, "blue", "expeditionary_log")
    with pytest.raises(RuleError, match="only works on logistics units"):
        use(g, ex, {"supply": [{"unit": "blue:1 Alpha", "slot": "s1", "amount": 10}]})
    use(g, ex, {"supply": [{"unit": "blue:Lima", "slot": "s1", "amount": 10}]})
    commit(g, {})                                                                     # no response
    assert g["units"]["blue:Lima"]["supply"]["s1"] == 20
    # an enemy drain is exactly `each`, whatever the payload says, and a unit with less is emptied
    g["units"]["red:1 Lima"]["supply"]["s1"] = 2
    ev = use(g, give(g, "blue", "raider_sabotage"), {"supply": [{"unit": "red:1 Lima", "slot": "s1", "amount": 99}]}, Dice(14))
    assert g["units"]["red:1 Lima"]["supply"]["s1"] == 0
    drained = [e for e in ev if "drained" in e["text"]][0]
    assert drained["team"] == "blue" and drained["public"] == "Raider sabotage drained 1 unit"
    with pytest.raises(RuleError, match="only works on logistics units"):
        use(g, give(g, "blue", "raider_sabotage"), {"supply": [{"unit": "red:1 Fox", "slot": "s1", "amount": 3}]})
    # host source with no each / total: limited by the host's supply and the caps
    g["units"]["blue:Lima"]["supply"]["s1"] = 3
    for n in ("1 Alpha", "2 Alpha", "3 Alpha"):
        g["units"][f"blue:{n}"]["supply"]["s1"] = 0
    lu = give(g, "blue", "logistics_unmanned", "blue:Lima")
    rows = lambda *a: [{"unit": f"blue:{n}", "slot": "s1", "amount": k} for n, k in a]
    with pytest.raises(RuleError, match="doesn't have that much supply"):
        use(g, lu, {"supply": rows(("1 Alpha", 2), ("2 Alpha", 2))})
    with pytest.raises(RuleError, match="Give supply to 1 to 2 unit"):
        use(g, lu, {"supply": rows(("1 Alpha", 1), ("2 Alpha", 1), ("3 Alpha", 1))})
    use(g, lu, {"supply": rows(("1 Alpha", 2), ("2 Alpha", 1))})
    assert g["units"]["blue:Lima"]["supply"]["s1"] == 0 and g["units"]["blue:2 Alpha"]["supply"]["s1"] == 1


def api_s1(tmp_path, order=(0, 3, 1, 2)):
    """Situation 1, buying finished, order Miami (B), Shanghai (R), SF (B), Beijing (R)."""
    api = Api(CAT, Storage(tmp_path), CC)
    api.new_game("Situation 1")
    while api._game["phase"] == "buy":
        api.handoff(api._game["buy_team"])
        assert api.action("end_buy", {})["ok"]
    assert api.action("round_order", {"order": list(order)})["ok"]
    return api


def test_spawned_unit_lifecycle(tmp_path, monkeypatch):
    api = api_s1(tmp_path)
    g = api._game
    uid = give(g, "blue", "marsoc_halo")
    api.handoff("blue")
    before = plain(g)
    r = api.action("use_card", {"card": uid})
    assert r["ok"], r
    view = r["data"]["game"]
    u = view["units"]["blue:MARSOC HALO"]
    assert (u["hp"], u["max_hp"], u["category"]) == (1, 1, "ground") and "blue:MARSOC HALO" in view["task_forces"][0]["units"]
    assert u["weapons"][0]["roll"] == 6 and u["weapons"][0]["left"] is None            # unlimited
    assert [c for c in view["cards"] if c["uid"] == uid][0]["spawned"] == ["blue:MARSOC HALO"]
    assert any(e["kind"] == "instruction" and "joins TF Miami" in e["text"] for e in r["data"]["events"])
    api.handoff("blue")
    assert api.undo()["ok"] and "blue:MARSOC HALO" not in api._game["units"]
    assert plain(api._game) == before
    api.handoff("blue")
    assert api.action("use_card", {"card": uid})["ok"]
    api.load_game(api._game["id"])                                                    # saved games load it: its type is in units.json
    assert "blue:MARSOC HALO" in api.game()["data"]["units"]
    # a second copy gets a new name
    g = api._game
    a, b = give(g, "blue", "marsoc_halo"), give(g, "blue", "marsoc_halo")
    use(g, a)
    use(g, b)
    assert g["units"]["blue:MARSOC HALO 2"]["spawned_by"] == a and g["units"]["blue:MARSOC HALO 3"]["spawned_by"] == b


# ---------------------------------------------------------------- Api flows

def test_card_select_flow_and_guards(tmp_path, monkeypatch):
    api = api_s1(tmp_path)
    g = api._game
    tca = give(g, "blue", "tactical_cyber_attack")
    monkeypatch.setattr(engine, "_system_rng", Dice(12))
    before = plain(g)
    api.handoff("blue")
    r = api.action("use_card", {"card": tca})
    assert r["ok"] and api._game["pending"]["kind"] == "card_select"
    pend = r["data"]["game"]["pending"]                                               # the owner sees the card and the rule
    assert pend["card_name"] == "Tactical cyber attack" and pend["select"]["categories"] == ["ada", "ship"] and "deferred" not in pend
    assert any("select the units for Tactical cyber attack" in e["text"] for e in r["data"]["events"])
    api.handoff("red")
    red_pend = api.game()["data"]["pending"]
    assert set(red_pend) == {"kind", "attacker", "defender"}                         # Red sees only that Blue is selecting
    assert api.action("card_select", {"units": []})["error"] == "Hand the screen to Blue first"
    api.handoff("blue")
    assert api.action("cancel_pending", {})["error"] == "Select the units (or none) to finish Tactical cyber attack"
    assert "card selection" in api.action("commit_defense", {})["error"] or "card_select" in api.action("commit_defense", {})["error"]
    assert api.action("move", {"unit": "blue:1 Alpha"})["error"].startswith("A card selection is waiting")
    assert api.undo()["error"].startswith("Select the units")
    assert api.action("card_select", {"units": ["blue:1 Alpha"]})["error"]            # own units can't be picked
    assert api.action("card_select", {"units": ["red:1:1 Kilo", "red:1:1 Kilo"]})["error"] == "A unit is listed twice"
    assert api._game["pending"]["kind"] == "card_select"                              # a bad pick leaves it waiting
    api.handoff("blue")
    r = api.action("card_select", {"units": []})                                      # zero units is fine
    assert r["ok"] and api._game["pending"] is None and not api._game["modifiers"]
    assert "no units selected" in blob(r["data"]["events"])
    assert api.undo()["ok"] and plain(api._game) == before   # one Undo reverts the whole use
    monkeypatch.setattr(engine, "_system_rng", Dice(13))                              # a failed roll opens no selection
    api.handoff("blue")
    assert api.action("use_card", {"card": tca})["ok"] and api._game["pending"] is None
    # the umpire sees the card selection too
    g = api._game
    g2 = give(g, "blue", "behind_enemy_lines")
    monkeypatch.setattr(engine, "_system_rng", Dice(14))
    api.handoff("blue")
    assert api.action("use_card", {"card": g2})["ok"]
    api.umpire_unlock("1234")
    assert api.game()["data"]["pending"]["card_name"] == "Behind enemy lines"
    assert api.action("card_select", {"units": ["red:1 Alpha"]})["ok"] and api._game["modifiers"][0]["against"] == ["red:1 Alpha"]


def test_reaction_card_out_of_turn_api(tmp_path, monkeypatch):
    api = api_s1(tmp_path)
    g = api._game
    mines = give(g, "blue", "maritime_mines")
    secret = give(g, "blue", "pao")
    api.handoff("blue")
    assert api.action("end_turn", {})["ok"]                                           # Red's TF Shanghai is acting now
    ap = [tf["ap"] for tf in api._game["task_forces"]]
    api.handoff("blue")                                                               # "Reaction card (Blue)": Blue takes the screen
    assert api.action("move", {"unit": "red:T-55-102"})["error"] == "Hand the screen to Red first"
    monkeypatch.setattr(engine, "_system_rng", Dice(10))
    assert api.action("use_card", {"card": mines, "units": ["red:1:1 Kilo"]})["error"].startswith("Select 1 enemy")   # ships and subs only
    r = api.action("use_card", {"card": mines, "units": ["red:T-55-102"]})
    g = api._game
    assert r["ok"] and g["units"]["red:T-55-102"]["hp"] == 1 and [tf["ap"] for tf in g["task_forces"]] == ap   # 0 AP
    assert g["cards"][mines]["status"] == "ready"                                    # unlimited
    api.handoff("red")                                                                # hand back
    view = api.game()["data"]
    assert [c["card"] for c in view["cards"]] == ["maritime_mines"] and "bought" not in json.dumps(view["log"])
    assert "Maritime mines" in json.dumps(view["log"]) and secret not in json.dumps(view["cards"])
    assert api.action("use_card", {"card": secret})["error"] == f"Unknown card: {secret}"
    assert api.action("use_card", {"card": mines, "units": ["red:T-55-102"]})["error"] == "Hand the screen to Blue first"
    # Undo of a reaction belongs to the team that played it (Blue), not to the acting team (Red)
    assert api.undo()["error"] == "Hand the screen to Blue first"
    api.handoff("blue")
    assert api.undo()["ok"] and api._game["units"]["red:T-55-102"]["hp"] == 2
    api.handoff("blue")
    monkeypatch.setattr(engine, "_system_rng", Dice(10))
    assert api.action("use_card", {"card": mines, "units": ["red:T-55-102"]})["ok"]       # replay it
    api.handoff("red")
    # while an engagement is pending a reaction card can't be played
    assert api.action("declare_lrs", {"attacks": [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:DDG-56", "shots": 1}]})["ok"]
    api.handoff("blue")
    assert api.action("use_card", {"card": mines, "units": ["red:T-55-102"]})["error"] == "A long-range strike is waiting for Blue. Resolve or cancel it first"


# ---------------------------------------------------------------- privacy

def test_no_secrets_all_91_cards(tmp_path):
    """Blue holds every one of the 91 cards, unplayed (attached where one can be). Red's JSON, and the handoff gate's, hold no
    uid, card name, bonus HP, modifier, interceptor or Blue CP; and after Blue acts it still holds none."""
    import re
    api = api_s1(tmp_path)
    g = api._game
    blue_units = [u for u in g["units"] if u.startswith("blue:")]
    names, uids, attached = {}, [], 0
    for cid in [i for i, c in CC.cards.items() if c["team"] == "blue"]:  # V0.92: the Blue cards only (Red's mirror is in test_red_cards)
        host = None
        if CC.cards[cid]["attach"]:
            for uid in blue_units:
                try:
                    cards._check_attachable(g, CAT, CC, {"owner": "blue"}, CC.cards[cid], g["units"][uid])
                    host = uid
                    break
                except RuleError:
                    continue
            assert host, cid
            attached += 1
        uids.append(give(g, "blue", cid, host))
        names[cid] = CC.cards[cid]["name"]
    assert len(uids) == 91 and attached >= 15
    api.handoff("blue")
    assert api.action("move", {"unit": "blue:1 Alpha"})["ok"]
    words = ["card_slots", "card_weapons", "hp_bonus", "next_card", "interceptor", "against_cards", "uses_left", "shield_check"]
    def check(view, label):
        text = json.dumps(view)
        low = text.lower()
        for w in words:
            assert w not in low, (label, w)
        for cid, name in names.items():
            assert not re.search(r"\b" + re.escape(name.lower()) + r"\b", low), (label, name)
        for uid in uids:
            assert f'"{uid}"' not in text, (label, uid)
        assert view["cards"] == [] and view["modifiers"] == [] and view["command_points"]["blue"] is None, label
        for uid, u in view["units"].items():
            assert u["attached"] == [], (label, uid)
            if uid.startswith("blue:"):
                assert u["max_hp"] == CAT.types[g["units"][uid]["type"]]["hp"], (label, uid)
                assert all("card" not in w for w in u["weapons"]) and all("card" not in s for s in u["supplies"]), (label, uid)
    for viewer in ("red", None):
        check(api.handoff(viewer)["data"], f"{viewer} before")
    api.handoff("blue")
    assert api.action("end_turn", {})["ok"]
    for viewer in ("red", None):
        check(api.handoff(viewer)["data"], f"{viewer} after")
    mine = api.handoff("blue")["data"]
    assert len(mine["cards"]) == 91 and all(c["revealed"] is False for c in mine["cards"])


# ---------------------------------------------------------------- every new card, every branch

ROWS = []                                                                             # (ids, function): run by test_every_card_every_branch
DET = {"unit": "red:T-55-102", "weapon": "ada1"}                                      # Red's detecting unit (14 intercept, its own rating)
KILO = {"unit": "red:1:1 Kilo", "weapon": "intercept"}                                # Red air defense (7)


def card(*ids):
    def deco(fn):
        ROWS.append((ids, fn))
        return fn
    return deco


def run(g, uid, payload=None, rolls=(), defense=None, cc=CC):
    """Use a card; a card that waits for Red is then committed with the defense. Both get the same rolls (a declaration rolls nothing)."""
    ev = use(g, uid, payload or {}, Dice(*rolls), cc=cc)
    if g["pending"] and g["pending"]["kind"] == "card":
        ev += commit(g, defense or {}, Dice(*rolls), cc=cc)
    return ev


def instr(ev):
    return any(e["kind"] == "instruction" for e in ev)


def edge(cid, check, effect, payload=None, pre=(), post=(), setup=None, defense=None, host=None):
    """The card's check passes at `check` and fails at check + 1: effect(g, ev, ctx) must be True then False."""
    for roll in (check, check + 1):
        g = big_game4()
        ctx = setup(g) if setup else None
        uid = give(g, "blue", cid, host)
        pay = payload(g, ctx) if callable(payload) else (payload or {})
        ev = run(g, uid, pay, [*pre, roll, *post], defense)
        assert bool(effect(g, ev, ctx)) is (roll == check), (cid, roll)
        COVERED.add(cid)


def fox4(*units):
    """Four shots spread over the units."""
    n = 4 // len(units)
    return {"targets": [hit(u, n + (1 if i < 4 - n * len(units) else 0)) for i, u in enumerate(units)]}


@card("patriot")
def _():
    g = big_game4()
    p = give(g, "blue", "patriot", "blue:1:1 Delta")
    d = g["units"]["blue:1:1 Delta"]
    w = engine.weapon(CAT, d, "patriot")
    assert engine.max_hp(CAT, d) == 3 and (w["label"], w["roll"], d["supply"][f"{p}.s"]) == ("PATRIOT intercept", 14, 4)
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:1:1 Delta", "shots": 1}],
                                  [{"unit": "blue:1:1 Delta", "weapon": "patriot", "attempts": 1}], Dice(5, 14))
    assert "intercepts on ≤14" in blob(ev) and d["supply"][f"{p}.s"] == 3
    g["turn"] += 1                                                                    # V0.93: the Delta defended once this turn
    ev = run(g, give(g, "red", "hgv"), {"targets": [hit("blue:1:1 Delta", 4)]}, [5, 4, 20, 20, 20],
             {"intercepts": [{"unit": "blue:1:1 Delta", "weapon": "patriot", "attempts": 1}]})
    assert "≤4 (base 14, PATRIOT BMD −2, BMD −8)" in blob(ev)


@card("gator")
def _():
    g = big_game4()
    use(g, give(g, "blue", "gator", "blue:1:1 Delta"))
    delta, red = g["units"]["blue:1:1 Delta"], g["units"]["red:T-55-102"]
    assert engine.effective_roll(g, delta, engine.weapon(CAT, delta, "ada_long")) == 17
    assert engine.effective_roll(g, red, engine.weapon(CAT, red, "ada1")) == 14
    next_turn(g)
    assert engine.effective_roll(g, delta, engine.weapon(CAT, delta, "ada_long")) == 13
    g = game(["1 Alpha"], ["1 Fox"], blue2=["1:1 Delta"], ap=PER_TF)                  # the host is in another task force
    with pytest.raises(RuleError, match="not in TF Miami, which is acting"):
        use(g, give(g, "blue", "gator", "blue:1:1 Delta"))


@card("tomahawk")
def _():
    for roll, ok in ((13, True), (14, False)):
        g = big_game4()
        give(g, "blue", "tomahawk", "blue:1 Alpha")
        a = g["units"]["blue:1 Alpha"]
        assert engine.max_hp(CAT, a) == 4 and a["hp"] == 4
        engine.long_range_strike(g, CAT, [{"shooter": "blue:1 Alpha", "weapon": "tomahawk", "target": "red:1 Fox", "shots": 1}], [], Dice(roll))
        assert (g["units"]["red:1 Fox"]["hp"] == 1) is ok


@card("hgv")
def _():
    for roll, ok in ((17, True), (18, False)):
        g = big_game4()
        uid = give(g, "blue", "hgv")
        ev = run(g, uid, fox4("red:T-55-102", "red:T-76-201"), [roll] * 4)
        assert "hits on ≤17" in blob(ev) and (g["units"]["red:T-55-102"]["hp"] == 0) is ok and g["cards"][uid]["status"] == "spent"
    g = big_game4()
    ev = run(g, give(g, "blue", "hgv"), {"targets": [hit("red:T-55-102", 4)]}, [5, 7, 20, 20, 20], {"intercepts": [{"unit": "red:T-55-102", "weapon": "ada1", "attempts": 1}]})
    assert "intercepts on ≤6 (base 14, BMD −8)" in blob(ev)
    g = big_game4()                                                                   # a GPI host ignores the penalty
    give(g, "blue", "gpi", "blue:DDG-56")
    acting_red(g)
    ev = run(g, give(g, "red", "hgv"), {"targets": [hit("blue:DDG-56", 4)]}, [5, 14, 20, 20, 20], {"intercepts": [{"unit": "blue:DDG-56", "weapon": "aegis", "attempts": 1}]})
    assert "ignores BMD" in blob(ev) and "INTERCEPTED" in blob(ev)
    COVERED.add("hgv")


@card("uuv_attack")
def _():
    host = "blue:DDG-56"
    atk = lambda t: {"attacks": [{"target": t, "distance": 1}]}
    for roll, ok in ((12, True), (13, False)):
        g = big_game4()
        run(g, give(g, "blue", "uuv_attack", host), atk("red:T-76-201"), [roll])
        assert (g["units"]["red:T-76-201"]["hp"] == 1) is ok
    for rolls, destroyed, hp in (((13, 12), False, 1), ((12, 10), True, 2), ((12, 11, 12), False, 1)):
        g = big_game4()
        uid = give(g, "blue", "uuv_attack", host)
        run(g, uid, atk("red:T-55-102"), rolls)
        assert (g["cards"][uid]["status"] == "destroyed") is destroyed and g["units"]["red:T-55-102"]["hp"] == hp, rolls
    g = big_game4()
    uid = give(g, "blue", "uuv_attack", host)
    run(g, uid, atk("red:T-76-201"), [20])
    with pytest.raises(RuleError, match="already used this turn"):
        use(g, uid, atk("red:T-76-201"), Dice(1))
    COVERED.add("uuv_attack")


@card("anti_tank")
def _():
    g = big_game4()
    give(g, "blue", "anti_tank", "blue:1 Alpha")
    a, fox = g["units"]["blue:1 Alpha"], g["units"]["red:1 Fox"]
    w = engine.weapon(CAT, a, "close")
    assert engine.rating_text(g, a, w, fox) == "≤12 (base 6, Anti-tank missile +6)"
    give(g, "blue", "ugv", "blue:1 Alpha")
    assert engine.rating_text(g, a, w, fox) == "≤17 (base 6, Anti-tank missile +6, UGV +5)"


@card("f22")
def _():
    for roll, ok in ((12, True), (13, False)):                                        # option A
        g = big_game4()
        b52, vbat = give(g, "red", "b52"), give(g, "red", "vbat")
        g["cards"][b52]["revealed"] = g["cards"][vbat]["revealed"] = True            # the unmanned V-BAT is never a candidate
        run(g, give(g, "blue", "f22"), {"option": 0, "cards": [b52]}, [roll])
        assert (g["cards"][b52]["nullified_until"] == "permanent") is ok and g["cards"][vbat]["nullified_until"] is None
    for pre, roll, armed in (((), 12, True), ((), 13, False), ((8, 5), 12, False), ((9,), 12, True)):   # option B
        g = big_game4()
        uid = give(g, "blue", "f22")
        run(g, uid, {"option": 1}, [*pre, roll], {"detect": DET} if pre else {})
        assert bool(g["cards"][uid]["interceptor"]) is armed, (pre, roll)
        if pre == (8, 5):
            assert g["cards"][uid]["status"] == "destroyed"
    g = big_game4()
    uid = give(g, "blue", "f22")
    run(g, uid, {"option": 1}, [12])
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:DDG-56", "shots": 2}],
                                  [{"card": uid, "attempts": 2}], Dice(5, 12, 5, 13))
    assert g["cards"][uid]["interceptor"]["left"] == 2 and "INTERCEPTED by F-22 escorts" in blob(ev)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    assert g["cards"][uid]["interceptor"] is None


@card("cap")
def _():
    g = big_game4()
    uid = give(g, "blue", "cap")
    red_av = give(g, "red", "b52")
    reveal(g, red_av)                                                                 # V0.93: option 0 needs a revealed enemy aviation card
    ev = run(g, uid, {"option": 0, "cards": [red_av]}, [6, 13, 12], {"detect": DET})   # detected and intercepted: -1 HP, effects still run
    assert g["cards"][uid]["hp"] == 1 and "Card Cap" not in blob(ev) and "rolled 12 ≤ 12" in blob(ev)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    g["cards"][red_av]["nullified_until"] = None                                      # the first use nullified it: make it a target again
    ev = run(g, uid, {"option": 0, "cards": [red_av]}, [6, 13, 12], {"detect": DET})   # again: destroyed, no effects
    assert g["cards"][uid]["status"] == "destroyed" and "rolled" not in blob(ev).replace("roll 13", "")
    for opt, check, ok in ((0, 12, True), (0, 13, False), (1, 12, True), (1, 13, False), (2, 12, True), (2, 13, False)):
        g = big_game4()
        red = give(g, "red", "b52")
        b2 = give(g, "blue", "b2")
        uid = give(g, "blue", "cap")
        pay = {"option": opt, "own_card": b2} if opt == 1 else {"option": opt}
        if opt == 0:
            reveal(g, red)                                                            # V0.93: option 0 needs a revealed target
            pay["cards"] = [red]
        if opt == 2:
            pay["targets"] = [hit("red:T-76-201", 2)]
        rolls = [check, 1] if opt == 0 else [check, 20, 20]
        ev = run(g, uid, pay, rolls)
        effect = {0: g["cards"][red]["nullified_until"] == "permanent", 1: bool(g["modifiers"]), 2: "hits on ≤13" in blob(ev)}[opt]
        assert effect is ok, (opt, check)
    COVERED.add("cap")


@card("aewc")
def _():
    for roll, det in ((10, True), (11, False)):
        g = big_game4()
        uid = give(g, "blue", "aewc")
        run(g, uid, {}, [roll, 5], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is det and bool(g["modifiers"]) is (not det)
    g = big_game4()
    run(g, give(g, "blue", "aewc"), {}, [11], {"detect": DET})
    b52 = give(g, "red", "b52")
    g["cards"][b52]["revealed"] = True
    run(g, give(g, "blue", "f22"), {"option": 0, "cards": [b52]}, [15])              # 12 + 3
    assert g["cards"][b52]["nullified_until"] == "permanent"
    f = give(g, "blue", "f22")
    run(g, f, {"option": 1}, [12])                                                    # a non-nullify check isn't changed: its interceptor rating is
    acting_red(g)
    ev = engine.long_range_strike(g, CAT, [{"shooter": "red:T-55-102", "weapon": "lrs", "target": "blue:DDG-56", "shots": 1}],
                                  [{"card": f, "attempts": 1}], Dice(5, 15))
    assert "intercepts on ≤15 (base 12, Airborne early warning and control +3)" in blob(ev)
    g = big_game4()                                                                   # Valkyrie is not a fighter card: its check stays 10
    run(g, give(g, "blue", "aewc"), {}, [11], {"detect": DET})
    target = give(g, "red", "b52")
    reveal(g, target)                                                                 # V0.93: Valkyrie option 1 needs a revealed aviation card
    ev = run(g, give(g, "blue", "valkyrie"), {"option": 1, "cards": [target]}, [10, 99], {})
    assert "rolled 10 ≤ 10" in blob(ev) and "Valkyrie" in blob(ev)


@card("b1b")
def _():
    g = big_game4()
    uid = give(g, "blue", "b1b")
    ev = run(g, uid, {"targets": [hit("red:T-55-102", 2), hit("red:T-76-201", 2), hit("red:T-52-172", 2)]}, [9] + [15] * 6, {})
    assert "hits on ≤15" in blob(ev) and "6 × " not in blob(ev) and g["units"]["red:T-52-172"]["hp"] == 0
    for roll, seen in ((8, True), (9, False)):
        g = big_game4()
        uid = give(g, "blue", "b1b")
        run(g, uid, {"targets": [hit("red:T-76-201", 6)]}, [roll, 5] if seen else [roll, 15, 15], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen


@card("stealth_helo")
def _():
    g = big_game4()
    uid = give(g, "blue", "stealth_helo")
    with pytest.raises(RuleError, match="Confirm first: A FARP is on the map"):
        use(g, uid, {"targets": [hit("red:T-76-201", 2)]})
    for roll, seen in ((13, True), (14, False)):
        g = big_game4()
        uid = give(g, "blue", "stealth_helo")
        ev = run(g, uid, {"confirm": True, "targets": [hit("red:T-76-201", 2)]}, [roll, 5] if seen else [roll, 11, 12], {"detect": KILO})
        assert (g["cards"][uid]["status"] == "destroyed") is seen
        if not seen:
            assert "hits on ≤11" in blob(ev) and g["units"]["red:T-76-201"]["hp"] == 1


@card("b52")
def _():
    for roll, seen in ((9, True), (10, False)):
        g = big_game4()
        uid = give(g, "blue", "b52")
        ev = run(g, uid, {"targets": [hit("red:T-76-201", 2), hit("red:T-52-172", 2)]}, [roll, 5] if seen else [roll, 15, 15, 15, 15], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen
        assert seen or "hits on ≤15" in blob(ev)


@card("ngad")
def _():
    for dice, count in (([14, 15, 1, 20], 2), ([15, 16, 17, 18], 0)):
        g = big_game4()
        reds = [give(g, "red", "pao"), give(g, "red", "ugv")]
        ev = run(g, give(g, "blue", "ngad"), {}, [*dice, 1, 1], {})
        assert sum(g["cards"][r]["nullified_until"] == "permanent" for r in reds) == count, dice
    for first, nullified in ((7, False), (6, True)):                                  # Red's Unmanned hacking against NGAD
        g = big_game4()
        ngad = give(g, "blue", "ngad")
        acting_red(g)
        run(g, give(g, "red", "unmanned_hacking"), {}, [first, 20, 20, 20, 1])
        assert (g["cards"][ngad]["nullified_until"] == "permanent") is nullified


@card("sub_strike")
def _():
    g = big_game4()
    uid = give(g, "blue", "sub_strike")
    ev = run(g, uid, {"targets": [hit(u) for u in ("red:Sui-1", "red:Sui-2", "red:T-76-201", "red:T-52-172", "red:Shang II")]}, [15] * 5)
    assert "hits on ≤15" in blob(ev) and g["units"]["red:Sui-1"]["hp"] == 0 and g["units"]["red:Shang II"]["hp"] == 0
    g = big_game4()
    with pytest.raises(RuleError, match="1 Fox: it hits ship or sub units only"):
        use(g, give(g, "blue", "sub_strike"), {"targets": [hit("red:1 Fox", 5)]})


@card("naval_swarm")
def _():
    g = big_game4()
    uid = give(g, "blue", "naval_swarm")
    pay = {"targets": [hit("red:T-52-172", 4)]}
    ev = run(g, uid, pay, [20] * 4)
    assert "hits on ≤8" in blob(ev) and g["cards"][uid]["charges"] == 1 and g["cards"][uid]["status"] == "ready"
    run(g, uid, pay, [20] * 4)
    assert g["cards"][uid]["charges"] == 0 and g["cards"][uid]["status"] == "spent"
    with pytest.raises(RuleError, match="naval swarm|Naval swarm"):
        use(g, give(g, "blue", "naval_swarm"), {"targets": [hit("red:1 Fox", 4)]})


@card("unmanned_helo")
def _():
    for roll, ok in ((12, True), (13, False)):
        g = big_game4()
        ev = run(g, give(g, "blue", "unmanned_helo"), {"targets": [hit("red:T-52-172", 2)]}, [roll, 20, 20],
                 {"intercepts": [{"unit": "red:T-55-102", "weapon": "ada1", "attempts": 2}]})
        assert ("hits on ≤8" in blob(ev)) is ok
        assert g["units"]["red:T-55-102"]["supply"]["s2"] == 7                       # declared intercepts are spent either way


def mine(cid, V):
    for roll, ok in ((V, True), (V + 1, False)):
        g = big_game4()
        uid = give(g, "blue", cid)
        acting_red(g)
        ap = tf_ap(g)
        use(g, uid, {"units": ["red:T-76-201"]}, Dice(roll))
        assert (g["units"]["red:T-76-201"]["hp"] == 1) is ok and tf_ap(g) == ap and g["cards"][uid]["status"] == "ready"
        use(g, uid, {"units": ["red:T-76-201"]}, Dice(1))                            # unlimited
        with pytest.raises(RuleError, match="Select 1 enemy unit"):
            use(g, uid, {"units": ["red:1 Fox"]})
    COVERED.add(cid)


@card("maritime_mines")
def _():
    mine("maritime_mines", 10)


@card("scatterable_mines")
def _():
    mine("scatterable_mines", 9)


@card("deep_strikes")
def _():
    for roll, seen in ((6, True), (7, False)):
        g = big_game4()
        uid = give(g, "blue", "deep_strikes")
        ev = run(g, uid, fox4("red:T-76-201", "red:T-52-172"), [roll, 5] if seen else [roll, 13, 13, 13, 13], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen
        assert seen or "hits on ≤13" in blob(ev)


@card("valkyrie")
def _():
    g = big_game4()
    run(g, give(g, "blue", "valkyrie"), {"option": 0})
    ev = run(g, give(g, "blue", "cap"), {"option": 2, "targets": [hit("red:T-76-201", 2)]}, [12, 20, 20], {})
    assert "hits on ≤17 (base 13, Valkyrie +4)" in blob(ev)
    ev = run(g, give(g, "blue", "b2"), {"targets": [hit("red:T-52-172", 4)]}, [20] * 4, {})
    assert "hits on ≤15" in blob(ev) and "Valkyrie" not in blob(ev).split("B-2 bomber fires")[1]
    for roll, det in ((9, True), (10, False)):                                        # option 1: detection 9, check 10
        g = big_game4()
        b52 = give(g, "red", "b52")
        g["cards"][b52]["revealed"] = True
        uid = give(g, "blue", "valkyrie")
        run(g, uid, {"option": 1, "cards": [b52]}, [roll, 5, 10], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is det
    for check, ok in ((10, True), (11, False)):
        g = big_game4()
        b52 = give(g, "red", "b52")
        g["cards"][b52]["revealed"] = True
        run(g, give(g, "blue", "valkyrie"), {"option": 1, "cards": [b52]}, [10, check], {"detect": DET})
        assert (g["cards"][b52]["nullified_until"] == "permanent") is ok


@card("cas")
def _():
    for roll, seen in ((6, True), (7, False)):
        g = big_game4()
        uid = give(g, "blue", "cas")
        ev = run(g, uid, {"targets": [hit("red:1 Fox", 2)]}, [roll, 5] if seen else [roll, 14, 14], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen and (g["units"]["red:1 Fox"]["hp"] == 0) is (not seen)
    g = big_game4()
    with pytest.raises(RuleError, match="hits ground or rocket or ada or logistics units only"):
        use(g, give(g, "blue", "cas"), {"targets": [hit("red:T-76-201", 2)]})


@card("anglico")
def _():
    g = big_game4()
    uid = give(g, "blue", "anglico", "blue:1 Alpha")
    assert engine.max_hp(CAT, g["units"]["blue:1 Alpha"]) == 3
    run(g, uid, {"units": ["red:1 Fox"]})
    a = g["units"]["blue:1 Alpha"]
    w = engine.weapon(CAT, a, "lrs")
    assert engine.effective_roll(g, a, w, g["units"]["red:1 Fox"]) == 9 and engine.effective_roll(g, a, w, g["units"]["red:2 Fox"]) == 6
    ev = run(g, give(g, "blue", "b2"), {"targets": [hit("red:1 Fox", 4)]}, [20] * 4, {})
    assert "hits on ≤18 (base 15, ANGLICO +3)" in blob(ev)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    assert engine.effective_roll(g, a, w, g["units"]["red:1 Fox"]) == 6


@card("ea18")
def _():
    for roll, det in ((9, True), (10, False)):
        g = big_game4()
        uid = give(g, "blue", "ea18")
        run(g, uid, {}, [roll, 5, 14], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is det
    edge("ea18", 14, lambda g, ev, c: bool(g["modifiers"]), pre=[10], defense={"detect": DET})
    g = big_game4()                                                                   # Red's nullify check at 12 becomes 3
    run(g, give(g, "blue", "ea18"), {}, [10, 14], {"detect": DET})
    acting_red(g)
    ev = run(g, give(g, "red", "attacking_ai"), {"option": 0}, [3])
    assert "rolled 3 ≤ 3" in blob(ev)


@card("unmanned_hacking")
def _():
    g = big_game4()
    reds = [give(g, "red", "vbat"), give(g, "red", "ugv")]
    ev = run(g, give(g, "blue", "unmanned_hacking"), {}, [13, 14, 1, 20, 1, 1])
    assert "rolled 13, 14, 1, 20 vs ≤13: 2 successes" in blob(ev) and all(g["cards"][r]["nullified_until"] == "permanent" for r in reds)
    g = big_game4()
    r = give(g, "red", "vbat")
    run(g, give(g, "blue", "cyber_exploit"), {}, [14])
    run(g, give(g, "blue", "unmanned_hacking"), {}, [17, 18, 20, 20, 1])
    assert g["cards"][r]["nullified_until"] == "permanent"


INFLUENCE = {
    "sfg_advisors": [(1, 2), (4, 2), (5, 1), (10, 1), (11, 0), (14, 0), (15, -1), (18, -1), (19, -3), (20, -3)],
    "psyop": [(1, 2), (4, 2), (5, 1), (10, 1), (11, 0), (14, 0), (15, -1), (18, -1), (19, -3), (20, -3)],
    "civil_affairs": [(1, 2), (2, 2), (3, 1), (8, 1), (9, 0), (14, 0), (15, -1), (18, -1), (19, -3), (20, -3)],
    "sfab": [(5, 3), (6, 2), (11, 2), (12, 0), (15, 0), (16, -2), (18, -2), (19, -4), (20, -4)],
    "false_death": [(6, 3), (7, 2), (12, 2), (13, 0), (15, 0), (16, -1), (18, -1), (19, -4), (20, -4)],
    "influence_ops": [(3, 3), (4, 2), (9, 2), (10, 0), (12, 0), (13, -1), (16, -1), (17, -4), (20, -4)],
    "humanitarian_ops": [(3, 3), (4, 2), (12, 2), (13, 0), (17, 0), (18, -1), (20, -1)],
    "combat_camera": [(4, 4), (5, 2), (14, 2), (15, 0), (17, 0), (18, -1), (19, -1), (20, -4)],
}


@card(*INFLUENCE)
def _():
    for cid, table in INFLUENCE.items():
        for roll, delta in table:
            g = big_game4()
            run(g, give(g, "blue", cid), {}, [roll])
            assert g["influence"] == delta, (cid, roll)
        if CC.cards[cid]["uses"] == "per_turn":                                      # once per turn
            g = big_game4()
            uid = give(g, "blue", cid)
            run(g, uid, {}, [20])
            with pytest.raises(RuleError, match="already used this turn"):
                use(g, uid, {}, Dice(1))
    g = big_game4()                                                                  # a roll that reaches +10 ends the game at once
    g["influence"] = 8
    run(g, give(g, "blue", "sfab"), {}, [1])
    assert g["winner"] == "blue"


@card("tactical_cyber_attack")
def _():
    g = big_game4()
    uid = give(g, "blue", "tactical_cyber_attack")
    run(g, uid, {}, [12])
    assert g["pending"]["kind"] == "card_select"
    with pytest.raises(RuleError, match="Select"):
        cards.commit_select(g, CAT, CC, ["red:1 Fox"])                               # ground units can't be picked
    cards.commit_select(g, CAT, CC, ["red:1:1 Kilo", "red:T-76-201"])                 # air defense and ships both count (user, 2026-11-24)
    strike = [{"shooter": "blue:1:1 Charlie", "weapon": "lrs1", "target": "red:T-76-201", "shots": 1}]
    with pytest.raises(RuleError, match="1:1 Kilo can't intercept"):
        engine.long_range_strike(g, CAT, strike, [{**KILO, "attempts": 1}], Dice())
    ship_icpt = next(w["key"] for w in engine.unit_weapons(CAT, engine.get_unit(g, "red:T-76-201")) if w["kind"] == "intercept")
    with pytest.raises(RuleError, match="T-76-201 can't intercept"):
        engine.long_range_strike(g, CAT, strike, [{"unit": "red:T-76-201", "weapon": ship_icpt, "attempts": 1}], Dice())
    use(g, give(g, "blue", "b2"), {"targets": [hit("red:T-76-201", 4)]})
    with pytest.raises(RuleError, match="1:1 Kilo can't intercept"):
        commit(g, {"detect": KILO}, Dice())
    engine.cancel_pending(g)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)                                                                      # the block lasts this turn only
    engine.long_range_strike(g, CAT, strike, [{**KILO, "attempts": 1}], Dice(20))
    g = big_game4()
    run(g, give(g, "blue", "tactical_cyber_attack"), {}, [13])
    assert g["pending"] is None
    COVERED.add("tactical_cyber_attack")


@card("cyber_exploit")
def _():
    edge("cyber_exploit", 14, lambda g, ev, c: bool(g["modifiers"]))
    g = big_game4()
    run(g, give(g, "blue", "cyber_exploit"), {}, [14])
    units = ["red:T-55-102", "red:T-55-103"]
    ev = run(g, give(g, "blue", "gps_spoofing"), {"option": 0, "units": units}, [15])
    assert instr(ev) and "rolled 15 ≤ 15" in blob(ev)
    ev = run(g, give(g, "blue", "pao"), {}, [1])
    assert "Card PAO" not in blob(ev) and g["influence"] == 2
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    ev = run(g, give(g, "blue", "gps_spoofing"), {"option": 0, "units": units}, [15])
    assert not instr(ev) and "rolled 15 > 11" in blob(ev)


@card("signal_management")
def _():
    for rolls, win in (((12, 11), True), ((11, 11), False), ((5, 6), False)):
        g = big_game4()
        uid = give(g, "blue", "signal_management")
        ap = tf_ap(g)
        ev = run(g, uid, {}, rolls)
        assert (f"Blue rolled {rolls[0]}, Red rolled {rolls[1]}: {'Blue' if win else 'Red'} wins" in blob(ev)) and tf_ap(g) == ap
        assert ("stay concealed" in blob(ev)) is win and ("The reveal goes ahead" in blob(ev)) is (not win)
    with pytest.raises(RuleError, match="already used this turn"):
        use(g, uid, {}, Dice(1, 1))


@card("mef_info_group")
def _():
    edge("mef_info_group", 12, lambda g, ev, c: g["cards"][c]["nullified_until"] == 1, payload={"option": 0},
         setup=lambda g: give(g, "red", "coord_degradation"), post=[1])
    edge("mef_info_group", 12, lambda g, ev, c: g["network"]["red"] == 1, payload={"option": 1})
    for start, end in ((3, 1), (1, 0)):
        g = big_game4()
        g["network"]["blue"] = start
        run(g, give(g, "blue", "mef_info_group"), {"option": 2}, [12])
        assert g["network"]["blue"] == end


@card("self_healing_network")
def _():
    edge("self_healing_network", 12, lambda g, ev, c: bool(g["modifiers"]))
    g = big_game4()
    run(g, give(g, "blue", "self_healing_network"), {}, [12])
    acting_red(g)
    run(g, give(g, "red", "coord_degradation"), {}, [2])
    assert g["network"]["blue"] == 0
    run(g, give(g, "red", "coord_degradation"), {}, [2])
    assert g["network"]["blue"] == 4                                                  # only the first attempt was blocked
    g = big_game4()                                                                   # 13: no block; and the block expires next turn
    run(g, give(g, "blue", "self_healing_network"), {}, [13])
    acting_red(g)
    run(g, give(g, "red", "coord_degradation"), {}, [2])
    assert g["network"]["blue"] == 4
    g = big_game4()
    run(g, give(g, "blue", "self_healing_network"), {}, [12])
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    next_turn(g)
    acting_red(g)
    run(g, give(g, "red", "coord_degradation"), {}, [2])
    assert g["network"]["blue"] == 4


@card("sigint")
def _():
    edge("sigint", 11, lambda g, ev, c: instr(ev))


@card("coord_deception")
def _():
    edge("coord_deception", 15, lambda g, ev, c: instr(ev))


@card("ai_targeting")
def _():
    edge("ai_targeting", 12, lambda g, ev, c: instr(ev), host=None)


@card("cut_the_link")
def _():
    edge("cut_the_link", 12, lambda g, ev, c: g["cards"][c]["status"] == "discarded", setup=lambda g: give(g, "red", "pao"), post=[1])


@card("blindspot")
def _():
    edge("blindspot", 16, lambda g, ev, c: g["cards"][c]["nullified_until"] == "permanent", setup=lambda g: give(g, "red", "space_satellites"), post=[1])


@card("osint")
def _():
    g = big_game4()
    ev = run(g, give(g, "blue", "osint"), {}, [6, 7, 1, 20, 6])
    assert "TABLE: Reveal 3 enemy unit(s) anywhere on the map." in blob(ev)
    g = big_game4()
    ev = run(g, give(g, "blue", "osint"), {}, [7] * 5)
    assert not instr(ev) and "0 successes" in blob(ev)


@card("ems_defense")
def _():
    edge("ems_defense", 12, lambda g, ev, c: g["cards"][c]["nullified_until"] == "permanent", payload={"option": 0},
         setup=lambda g: give(g, "red", "coord_degradation"), post=[1])
    def net(g):
        g["network"]["blue"] = 3
    edge("ems_defense", 12, lambda g, ev, c: g["network"]["blue"] == 1, payload={"option": 1}, setup=net)


@card("attack_on_c2")
def _():
    edge("attack_on_c2", 11, lambda g, ev, c: g["cards"][c]["nullified_until"] == 1, payload={"option": 0},
         setup=lambda g: give(g, "red", "pao"), post=[1])
    def two(g):
        return [give(g, "red", "pao"), give(g, "red", "ugv")]
    edge("attack_on_c2", 11, lambda g, ev, c: all(g["cards"][u]["revealed"] for u in c), payload={"option": 1}, setup=two, post=[1, 1])


@card("tactical_cyber_defense")
def _():
    edge("tactical_cyber_defense", 10, lambda g, ev, c: g["cards"][c]["nullified_until"] == "permanent", payload={"option": 0},
         setup=lambda g: give(g, "red", "unmanned_hacking"), post=[1])
    def net(g):
        g["network"]["blue"] = 3
    edge("tactical_cyber_defense", 10, lambda g, ev, c: g["network"]["blue"] == 1, payload={"option": 1}, setup=net)


@card("defensive_cyber")
def _():
    edge("defensive_cyber", 12, lambda g, ev, c: g["cards"][c]["nullified_until"] == "permanent", payload={"option": 0},
         setup=lambda g: give(g, "red", "offensive_cyber"), post=[1])
    for start, end in ((6, 2), (2, 0)):                                               # -4, floored at 0
        g = big_game4()
        g["network"]["blue"] = start
        run(g, give(g, "blue", "defensive_cyber"), {"option": 1}, [12])
        assert g["network"]["blue"] == end
    COVERED.add("defensive_cyber")


@card("offensive_cyber")
def _():
    for roll, locked in ((13, True), (14, False)):
        g = big_game4()
        gator = give(g, "red", "gator", "red:1:1 Kilo")
        hand = give(g, "red", "joint_fires")
        ap = tf_ap(g)
        run(g, give(g, "blue", "offensive_cyber"), {}, [roll])
        assert tf_ap(g)[0] == ap[0] - 2                                               # 2 AP
        acting_red(g)
        if locked:
            with pytest.raises(RuleError, match="blocked by Offensive cyber"):
                use(g, hand, {})
            use(g, gator, {})                                                         # a card attached to a unit isn't locked
        else:
            use(g, hand, {})
    COVERED.add("offensive_cyber")


@card("ems_attack")
def _():
    g = big_game4()
    run(g, give(g, "blue", "ems_attack"), {"option": 0, "tf": 1}, [14])
    assert tf_ap(g)[1] == 1
    g = game(["1 Alpha"], ["1 Fox"], ap={"mode": "team", "per_turn": 11})
    run(g, give(g, "blue", "ems_attack"), {"option": 0, "tf": 1}, [14])
    assert g["ap_pool"]["red"] == 9
    g = game(["1 Alpha"], ["1 Fox"])
    assert "Action points are off: no effect" in blob(run(g, give(g, "blue", "ems_attack"), {"option": 0, "tf": 1}, [14]))
    g = big_game4()
    run(g, give(g, "blue", "ems_attack"), {"option": 1}, [14])
    advance(g)
    assert tf_ap(g)[1] == 2 and tf_ap(g)[0] == 3
    g = big_game4()
    run(g, give(g, "blue", "ems_attack"), {"option": 1}, [15])
    advance(g)
    assert tf_ap(g)[1] == 3
    g = big_game4()                                                                   # Red's Network resiliency blocks it
    acting_red(g)
    run(g, give(g, "red", "network_resiliency"), {"option": 0}, [11])
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    ev = run(g, give(g, "blue", "ems_attack"), {"option": 0, "tf": 1}, [14])
    assert "blocks the AP loss" in blob(ev) and tf_ap(g)[1] == 2                  # only the 1 AP Network resiliency cost


def spawn_row(cid, name):
    g = big_game4()
    uid = give(g, "blue", cid)
    ev = run(g, uid, {})
    u = g["units"][f"blue:{name}"]
    assert (u["hp"], u["team"], u["type"]) == (1, "blue", "blue_sof") and u["id"] in g["task_forces"][0]["units"]
    assert f"TABLE: {name} joins TF Miami: place its counter on the map" in blob(ev)
    assert engine.supply_left(u, engine.weapon(CAT, u, "close")) is None and engine.weapon(CAT, u, "close")["roll"] == 6
    run(g, give(g, "blue", cid), {})
    assert f"blue:{name} 2" in g["units"]                                             # a second copy is named "... 2"
    acting_red(g)
    ev = engine.close_combat(g, CAT, [{"unit": "red:1 Fox", "shots": 3}], {"unit": u["id"], "shots": 0}, Dice(20, 20, 20, 20, 20))
    assert "defender returns 2 at" in blob(ev) and blob(ev).count("fires at") == 2    # exactly 2, whatever the defender typed
    ev = engine.close_combat(g, CAT, [{"unit": "red:2 Fox", "shots": 1}], {"unit": u["id"], "shots": 9}, Dice(1))
    assert u["hp"] == 0 and "DESTROYED" in blob(ev)
    COVERED.add(cid)


@card("marsoc_halo")
def _():
    spawn_row("marsoc_halo", "MARSOC HALO")


@card("seal_insertion")
def _():
    spawn_row("seal_insertion", "SEAL team")


@card("combat_engineers")
def _():
    for rolls, text, hp, dead in (([9, 9], "Remove 2 mine(s).", 2, False), ([9, 10], "Remove 1 mine(s).", 1, False), ([10, 20], None, 0, True)):
        g = big_game4()
        uid = give(g, "blue", "combat_engineers", "blue:1 Alpha")
        ev = run(g, uid, {}, rolls)
        assert (text is None or f"TABLE: {text}" in blob(ev)) and g["units"]["blue:1 Alpha"]["hp"] == hp, rolls
        assert (g["cards"][uid]["status"] == "destroyed") is dead and (text is None) is (not instr(ev))


@card("unmanned_boats")
def _():
    g = big_game4()
    uid = give(g, "blue", "unmanned_boats", "blue:DDG-56")
    d = g["units"]["blue:DDG-56"]
    w = engine.weapon(CAT, d, "uboats")
    assert (w["roll"], d["supply"][f"{uid}.s"]) == (8, 6)
    with pytest.raises(RuleError, match="can only attach to a ship or sub unit"):
        give(g, "blue", "unmanned_boats", "blue:1:1 Bravo")


@card("expeditionary_log")
def _():
    g = big_game4()
    pay = {"supply": [{"unit": "blue:Lima", "slot": "s1", "amount": 10}]}
    run(g, give(g, "blue", "expeditionary_log"), pay, [], {})
    assert g["units"]["blue:Lima"]["supply"]["s1"] == 30                              # over its cap of 20
    g = big_game4()
    uid = give(g, "blue", "expeditionary_log")
    ev = run(g, uid, pay, [5, 5], {"detect": {"unit": "red:T-55-102", "weapon": "lrs"}})
    assert g["cards"][uid]["status"] == "destroyed" and g["units"]["blue:Lima"]["supply"]["s1"] == 20
    g = big_game4()
    with pytest.raises(RuleError, match="only works on logistics units"):
        use(g, give(g, "blue", "expeditionary_log"), {"supply": [{"unit": "blue:1 Alpha", "slot": "s1", "amount": 10}]})


@card("heavy_lift")
def _():
    rows = lambda *amts: [{"unit": f"blue:{n} Alpha", "slot": "s1", "amount": a} for n, a in zip((1, 2, 3, 4), amts)]
    def empty(g):
        for n in (1, 2, 3, 4):
            g["units"][f"blue:{n} Alpha"]["supply"]["s1"] = 0
    g = big_game4()
    empty(g)
    run(g, give(g, "blue", "heavy_lift"), {"supply": rows(1, 1, 1, 1)}, [16], {"detect": DET})
    assert [g["units"][f"blue:{n} Alpha"]["supply"]["s1"] for n in (1, 2, 3, 4)] == [1, 1, 1, 1]
    with pytest.raises(RuleError, match="gives 4 supply in total"):
        use(g, give(g, "blue", "heavy_lift"), {"supply": rows(2, 2, 1)})
    g = big_game4()
    empty(g)
    uid = give(g, "blue", "heavy_lift")
    ev = run(g, uid, {"supply": rows(1, 1, 1, 1)}, [15, 5], {"detect": DET})          # detected and intercepted: nullified for good
    assert g["cards"][uid]["nullified_until"] == "permanent" and g["units"]["blue:1 Alpha"]["supply"]["s1"] == 0


@card("uuv_defense")
def _():
    edge("uuv_defense", 15, lambda g, ev, c: g["cards"][c]["nullified_until"] == "permanent", setup=lambda g: give(g, "red", "uuv_attack"), post=[1])


@card("logistics_resiliency")
def _():
    g = big_game4()
    g["units"]["blue:Lima"]["supply"]["s1"] = 10
    uid = give(g, "blue", "logistics_resiliency")
    run(g, uid, {"option": 0, "supply": [{"unit": "blue:Lima", "slot": "s1", "amount": 3}]})
    assert g["units"]["blue:Lima"]["supply"]["s1"] == 13
    with pytest.raises(RuleError, match="only works on logistics units"):
        use(g, give(g, "blue", "logistics_resiliency"), {"option": 0, "supply": [{"unit": "blue:1 Alpha", "slot": "s1", "amount": 3}]})
    g, ev, (log, lr) = shield_game(12)                                                # option 1: shield cancels on 12, not 13
    assert g["cards"][log]["nullified_until"] is None and g["cards"][lr]["status"] == "discarded"
    g, ev, (log, lr) = shield_game(13)
    assert g["cards"][log]["nullified_until"] == "permanent" and g["cards"][lr]["status"] == "discarded"


@card("raider_sabotage")
def _():
    pay = {"supply": [{"unit": "red:1 Lima", "slot": "s1", "amount": 3}]}
    edge("raider_sabotage", 14, lambda g, ev, c: g["units"]["red:1 Lima"]["supply"]["s1"] == 4, payload=pay)
    g = big_game4()
    with pytest.raises(RuleError, match="only works on logistics"):
        use(g, give(g, "blue", "raider_sabotage"), {"supply": [{"unit": "red:1 Fox", "slot": "s1", "amount": 3}]})


@card("mine_clearing")
def _():
    for rolls, count in (([10, 11, 1], 1), ([11, 20], 0), ([1, 1, 1, 1], 2)):
        g = big_game4()
        mines = [give(g, "red", "maritime_mines"), give(g, "red", "scatterable_mines")]
        run(g, give(g, "blue", "mine_clearing"), {}, rolls)
        assert sum(g["cards"][m]["nullified_until"] == "permanent" for m in mines) == count, rolls


@card("logistics_unmanned")
def _():
    g = big_game4()
    for n in ("1 Alpha", "2 Alpha"):
        g["units"][f"blue:{n}"]["supply"]["s1"] = 0
    uid = give(g, "blue", "logistics_unmanned", "blue:Lima")
    run(g, uid, {"supply": [{"unit": "blue:1 Alpha", "slot": "s1", "amount": 2}, {"unit": "blue:2 Alpha", "slot": "s1", "amount": 3}]})
    assert g["units"]["blue:Lima"]["supply"]["s1"] == 15 and g["units"]["blue:2 Alpha"]["supply"]["s1"] == 3
    g["units"]["blue:Lima"]["supply"]["s1"] = 1
    g["cards"][uid]["status"] = "ready"
    with pytest.raises(RuleError, match="doesn't have that much supply"):
        use(g, uid, {"supply": [{"unit": "blue:1 Alpha", "slot": "s1", "amount": 2}]})


@card("riverine_squadron")
def _():
    edge("riverine_squadron", 12, lambda g, ev, c: "Red has no militia card to nullify: no effect" in blob(ev), payload={"option": 0})
    edge("riverine_squadron", 12, lambda g, ev, c: g["influence"] == 1, payload={"option": 1})


@card("active_denial")
def _():
    g = big_game4()
    run(g, give(g, "blue", "active_denial", "blue:1 Alpha"), {}, [13])
    cards.commit_select(g, CAT, CC, ["red:1 Fox"])
    acting_red(g)
    with pytest.raises(RuleError, match="1 Fox can't act this turn"):
        engine.declare_close(g, CAT, [{"unit": "red:1 Fox", "shots": 1}], "blue:1 Alpha")
    with pytest.raises(RuleError, match="can't act this turn"):
        engine.move_unit(g, CAT, "red:1 Fox")
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    ev = engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:1 Fox", "shots": 1}, Dice(20, 20))
    assert "1 Fox fires at 1 Alpha" in blob(ev)
    g = big_game4()
    run(g, give(g, "blue", "active_denial", "blue:1 Alpha"), {}, [14])
    assert g["pending"] is None and not g["modifiers"]


@card("seaplane")
def _():
    def low(g):
        g["units"]["blue:1 Alpha"]["supply"]["s1"] = 0
        g["units"]["blue:2 Alpha"]["supply"]["s1"] = 0
    pay = {"supply": [{"unit": "blue:1 Alpha", "slot": "s1", "amount": 2}]}
    for roll, seen in ((16, True), (17, False)):
        g = big_game4()
        low(g)
        uid = give(g, "blue", "seaplane")
        run(g, uid, pay, [roll, 5], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen and g["units"]["blue:1 Alpha"]["supply"]["s1"] == (0 if seen else 2)
    g = big_game4()
    low(g)
    uid = give(g, "blue", "seaplane")
    with pytest.raises(RuleError, match="Give supply to 1 to 1 unit"):
        use(g, uid, {"supply": pay["supply"] + [{"unit": "blue:2 Alpha", "slot": "s1", "amount": 2}]})
    with pytest.raises(RuleError, match="gives at most 2"):
        use(g, uid, {"supply": [{**pay["supply"][0], "amount": 3}]})


@card("space_satellites")
def _():
    for roll, seen in ((5, True), (6, False)):
        g = big_game4()
        uid = give(g, "blue", "space_satellites")
        run(g, uid, {}, [roll, 5] if seen else [roll, 13], {"detect": DET})   # V0.93: only a type 2 ship's air defense (T-55) may answer a satellite
        assert (g["cards"][uid]["status"] == "destroyed") is seen
    edge("space_satellites", 13, lambda g, ev, c: instr(ev), pre=[6], defense={"detect": DET})


@card("jstars")
def _():
    for roll, seen in ((10, True), (11, False)):                                    # user: a roll of 10 also detects
        g = big_game4()
        uid = give(g, "blue", "jstars")
        run(g, uid, {}, [roll, 5] if seen else [roll, 13], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen
    edge("jstars", 13, lambda g, ev, c: instr(ev), pre=[11], defense={"detect": DET})


@card("mux")
def _():
    g = big_game4()
    run(g, give(g, "blue", "mux"), {"option": 0}, [15], {})
    assert g["pending"]["kind"] == "card_select"
    cards.commit_select(g, CAT, CC, ["red:1 Fox"])
    a = g["units"]["blue:1 Alpha"]
    assert engine.effective_roll(g, a, engine.weapon(CAT, a, "lrs"), g["units"]["red:1 Fox"]) == 10
    assert engine.effective_roll(g, a, engine.weapon(CAT, a, "lrs"), g["units"]["red:2 Fox"]) == 6
    g = big_game4()
    run(g, give(g, "blue", "mux"), {"option": 1}, [15], {})
    assert g["network"]["red"] == 1 and g["pending"] is None
    g = big_game4()
    run(g, give(g, "blue", "mux"), {"option": 1}, [16], {})
    assert g["network"]["red"] == 0
    for roll, seen in ((16, True), (17, False)):
        g = big_game4()
        uid = give(g, "blue", "mux")
        run(g, uid, {"option": 1}, [roll, 5, 15], {"detect": DET})
        assert (g["cards"][uid]["status"] == "destroyed") is seen


@card("quadcopter")
def _():
    g = big_game4()
    run(g, give(g, "blue", "quadcopter", "blue:1 Alpha"), {})
    assert g["pending"]["kind"] == "card_select"
    cards.commit_select(g, CAT, CC, ["red:1 Fox", "red:2 Fox"])
    a = g["units"]["blue:1 Alpha"]
    assert engine.effective_roll(g, a, engine.weapon(CAT, a, "lrs"), g["units"]["red:2 Fox"]) == 10
    g = game(["1 Alpha"], ["1 Fox"], blue2=["2 Alpha"], ap=PER_TF)
    with pytest.raises(RuleError, match="not in TF Miami, which is acting"):
        use(g, give(g, "blue", "quadcopter", "blue:2 Alpha"))


@card("mdtf")
def _():
    g = big_game4()
    g["network"]["blue"] = 2
    with pytest.raises(RuleError, match="needs the tactical network at 1 cube"):
        use(g, give(g, "blue", "mdtf"), {"option": 0})
    for opt, kind in ((0, "lrs"), (1, "intercept")):
        g = big_game4()
        run(g, give(g, "blue", "mdtf"), {"option": opt}, [13])
        assert g["modifiers"][0]["kinds"] == [kind] and g["modifiers"][0]["delta"] == 4
        g = big_game4()
        run(g, give(g, "blue", "mdtf"), {"option": opt}, [14])
        assert not g["modifiers"]
    g = big_game4()
    m = give(g, "blue", "mdtf")
    acting_red(g)
    run(g, give(g, "red", "tactical_cyber_defense"), {"option": 0}, [10, 1])
    assert g["cards"][m]["nullified_until"] == g["turn"]                              # at most this turn, though the nullify was permanent


@card("u2")
def _():
    g = big_game4()
    uid = give(g, "blue", "u2")
    ev = run(g, uid, {}, [9, 5], {"detect": DET})
    assert g["cards"][uid]["nullified_until"] == "permanent" and not instr(ev)
    g = big_game4()
    ev = run(g, give(g, "blue", "u2"), {}, [10], {"detect": DET})
    assert instr(ev)


@card("helo_asw")
def _():
    g = big_game4()
    helo = give(g, "blue", "helo_asw", "blue:DDGX-101")
    for bad in ("blue:1:1 Bravo", "blue:Ohio"):
        with pytest.raises(RuleError):
            give(g, "blue", "helo_asw", bad)
    use(g, helo, {})
    assert g["cards"][helo]["deployed"] and g["cards"][helo]["status"] == "spent"
    assert "TABLE: A submarine" in blob(advance_rng(g, Dice(15)))
    end_buying(g)
    engine.set_round_order(g, range(2))
    assert "TABLE" not in blob(advance_rng(g, Dice(16)))


@card("network_resiliency")
def _():
    g = big_game4()
    run(g, give(g, "blue", "network_resiliency"), {"option": 0}, [11])
    assert g["modifiers"][0]["blocks"] == "ap_loss"
    g = big_game4()
    run(g, give(g, "blue", "network_resiliency"), {"option": 1, "tf": 0}, [11])
    assert tf_ap(g)[0] == 3 - 1 + 3
    g = big_game4()
    g["network"]["blue"] = 5
    run(g, give(g, "blue", "network_resiliency"), {"option": 2}, [11])
    assert g["network"]["blue"] == 3
    g = big_game4()
    run(g, give(g, "blue", "network_resiliency"), {"option": 0}, [12])
    assert not g["modifiers"]


@card("behind_enemy_lines")
def _():
    g = big_game4()
    run(g, give(g, "blue", "behind_enemy_lines"), {}, [14])
    with pytest.raises(RuleError):
        cards.commit_select(g, CAT, CC, ["red:T-76-201"])                            # a ship isn't one of the allowed categories
    cards.commit_select(g, CAT, CC, ["red:1 Fox"])
    a = g["units"]["blue:1 Alpha"]
    assert engine.effective_roll(g, a, engine.weapon(CAT, a, "lrs"), g["units"]["red:1 Fox"]) == 8
    g = big_game4()
    run(g, give(g, "blue", "behind_enemy_lines"), {}, [15])
    assert g["pending"] is None and not g["modifiers"]


@card("ground_sensors")
def _():
    g = big_game4()
    uid = give(g, "blue", "ground_sensors")
    with pytest.raises(RuleError, match="Confirm first: An enemy unit is on the sensor marker"):
        use(g, uid, {})
    edge("ground_sensors", 10, lambda g, ev, c: instr(ev), payload={"confirm": True})
    ap = tf_ap(g)
    acting_red(g)
    use(g, uid, {"confirm": True}, Dice(10))                                          # a reaction: any time, 0 AP, unlimited
    assert tf_ap(g) == ap and g["cards"][uid]["status"] == "ready"


@card("hab")
def _():
    g = big_game4()
    uid = give(g, "blue", "hab")
    run(g, uid, {"option": 0}, [5, 5], {"detect": KILO})                              # air defense: detect auto-passes at 20, then intercept
    assert g["cards"][uid]["status"] == "destroyed"
    edge("hab", 14, lambda g, ev, c: instr(ev), payload={"option": 0}, pre=[20, 20], defense={"detect": KILO})
    def net(g):
        g["network"]["blue"] = 2
    # V0.92 decision 6: option 2 is "Remove 1 cube from a tactical network" as a table instruction; the engine leaves both networks alone
    edge("hab", 14, lambda g, ev, c: instr(ev) and "TABLE: Remove 1 cube from a tactical network." in blob(ev) and g["network"] == {"blue": 2, "red": 0},
         payload={"option": 1}, setup=net, pre=[20, 20], defense={"detect": KILO})


@card("uuv_isr")
def _():
    edge("uuv_isr", 15, lambda g, ev, c: instr(ev), host="blue:Virginia")
    g = big_game4()
    uid = give(g, "blue", "uuv_isr", "blue:Virginia")
    run(g, uid, {}, [20])
    with pytest.raises(RuleError, match="already used this turn"):
        use(g, uid, {}, Dice(1))


def test_per_turn_rule_for_every_card():
    """V0.92 decision 4: a card is per_turn ONLY when the user's notes say "once per turn" or "while used". The ids below are typed from
    docs/v0.91/requirements.md (Blue) and docs/v0.92/requirements.md (Red), not read out of cards.json. Helo ASW (both teams) is "while used"
    too but has its own deploy-then-turn-start mechanism, so it stays once (see HELO)."""
    notes_per_turn = {                                                                # notes say "once per turn" or "while used" (Helo ASW aside)
        "uuv_attack", "f22", "cap", "aewc", "stealth_helo", "valkyrie", "anglico", "signal_management", "mef_info_group", "false_death",
        "self_healing_network", "uuv_defense", "logistics_resiliency", "seaplane", "space_satellites", "jstars", "mux", "ai_targeting",
        "quadcopter", "uuv_isr", "hab", "p8a", "network_resiliency", "behind_enemy_lines",                                   # Blue
        "red_space_satellites", "red_hab", "red_y8q", "red_behind_enemy_lines", "red_ai_targeting", "red_quadcopter", "red_uuv_isr",
        "red_seaplane", "red_logistics_resiliency", "red_uuv_defense", "red_aewc", "red_uuv_attack", "red_ch7", "red_z10",
        "red_self_healing_network", "red_false_death", "red_counter_narratives", "red_signal_management"}                    # Red
    helo = {"helo_asw", "red_helo_asw"}                                               # "while used" with its own mechanism: once, then turn-start rolls
    assert len(CC.cards) == 174 and notes_per_turn <= set(CC.cards) and helo <= set(CC.cards)
    for cid, defn in CC.cards.items():
        text = defn["text"].lower()
        if cid in notes_per_turn:
            assert defn["uses"] == "per_turn" and defn["kind"] == "persistent", cid   # a persistent card that can be used once per turn
        else:
            assert defn["uses"] != "per_turn", f"{cid}: the notes give no once-per-turn limit"
            assert "once per turn" not in text, f"{cid}: its text says 'once per turn' but the notes do not"
        if defn["uses"] == "unlimited" and defn["charges"] is None:
            assert defn["kind"] == "persistent", cid                                  # a reusable card with no charges stays in play
        if defn["uses"] is None:
            assert defn["attach"] is not None, f"{cid}: an attach-only card needs an attach rule"
    for cid in helo:
        assert CC.cards[cid]["uses"] == "once" and CC.cards[cid]["on_turn_start"], cid
    assert sum(d["uses"] == "per_turn" for d in CC.cards.values()) == len(notes_per_turn)
    # the cards that lost the limit (persistent, no once-per-turn in the notes) are reusable; charges are kept
    for cid in ("gator", "ea18", "heavy_lift", "combat_engineers", "logistics_unmanned", "active_denial", "mdtf", "u2",
                "red_cap", "red_heavy_lift", "red_logistics_unmanned", "red_active_denial", "red_combat_engineers"):
        assert CC.cards[cid]["uses"] == "unlimited" and CC.cards[cid]["kind"] == "persistent", cid
    assert [CC.cards[c]["charges"] for c in ("red_patrol_boats", "red_ch901", "naval_swarm", "red_naval_swarm")] == [4, 8, 2, 2]


def test_vbat_is_a_single_use():
    """V0.92 decision 4: V-BAT's notes give no limit, so it is a single use (temporary / once) and its text never says once per turn."""
    d = CC.cards["vbat"]
    assert (d["kind"], d["uses"]) == ("temporary", "once")
    assert d["text"] == "Can reveal any enemy unit in a hex that this ISR marker passes over."  # the user's wording, no "once per turn"
    g = big_game4()
    uid = give(g, "blue", "vbat")
    ev = use(g, uid, {})
    assert "TABLE: Reveal any enemy unit in a hex that this ISR marker passes over." in blob(ev)
    assert g["cards"][uid]["status"] == "spent"                                       # used up, not "used" (which resets next turn)
    with pytest.raises(RuleError, match="is spent"):
        use(g, uid, {})                                                               # a second use in the same turn is refused
    next_turn(g)
    assert g["cards"][uid]["status"] == "spent"                                       # and it does not come back next turn
    with pytest.raises(RuleError, match="is spent"):
        use(g, uid, {})


@pytest.mark.parametrize("team,cid", [("blue", "behind_enemy_lines"), ("red", "red_behind_enemy_lines"), ("blue", "network_resiliency")])
def test_while_used_cards_are_once_per_turn(team, cid):
    """V0.92 decision 7: "while used" = the card stays in play and can be used once per turn: used, then refused a second time in the same
    turn (and not charged), then usable again next turn."""
    d = CC.cards[cid]
    assert (d["kind"], d["uses"]) == ("persistent", "per_turn") and "once per turn" in d["text"].lower()
    g = big_game4()
    uid = give(g, team, cid)
    if team == "red":
        acting_red(g)
    ap0 = tf_ap(g)
    opt = {"option": 0} if cid == "network_resiliency" else {}
    run(g, uid, opt, [20])                                                            # a roll that fails the check: the use is still spent for the turn
    assert g["cards"][uid]["status"] == "used" and sum(tf_ap(g)) == sum(ap0) - 1
    with pytest.raises(RuleError, match="already used this turn"):
        use(g, uid, opt, Dice(1))                                                     # the second use is refused...
    assert sum(tf_ap(g)) == sum(ap0) - 1                                              # ...and costs no AP
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})                    # every task force ends its activation, whoever was acting
    next_turn(g)
    if team == "red":
        acting_red(g)
    assert g["cards"][uid]["status"] == "ready"                                       # next turn it is back
    run(g, uid, opt, [1])                                                             # and works again (the roll passes now)
    assert g["cards"][uid]["status"] == "used"
    if cid != "network_resiliency":                                                   # BEL waits for the units to select after a good roll
        assert g["pending"] and g["pending"]["kind"] == "card_select"
        cards.commit_select(g, CAT, CC, [])


def test_reusable_card_twice_in_one_turn_costs_ap_each_time():
    """V0.92 decision 4: a persistent card whose notes give no limit can be used again at once; each use costs its AP."""
    g = big_game4()
    uid = give(g, "blue", "ea18")                                                     # EA-18 Growler: persistent, "unlimited" use, 1 AP per use
    assert CC.cards["ea18"]["uses"] == "unlimited"
    ap0 = tf_ap(g)[0]
    run(g, uid, {}, [14])
    assert g["cards"][uid]["status"] == "ready" and tf_ap(g)[0] == ap0 - 1            # first use: ready again, 1 AP paid
    run(g, uid, {}, [14])
    assert g["cards"][uid]["status"] == "ready" and tf_ap(g)[0] == ap0 - 2            # second use in the same turn: another AP paid
    g["task_forces"][g["active_tf"]]["ap"] = 0                                        # with no AP left the use is refused: the AP is the only limit
    with pytest.raises(RuleError, match="AP"):
        use(g, uid, {}, Dice(14))


def test_hab_leaves_both_networks_unchanged():
    """V0.92 decision 6 (Blue High altitude balloons; the Red HAB and GJ-2 are in test_red_cards): option 2 is a table instruction."""
    d = CC.cards["hab"]
    assert not any(e["type"] == "network_delta" for e in cards._walk(d["effects"]))   # the data has no automatic network change at all
    assert CC.form_spec(d)["options"][1]["label"] == "Remove 1 cube from a tactical network"
    assert "remove 1 cube from a tactical network" in d["text"]                       # the card text matches the option
    for start in ({"blue": 0, "red": 0}, {"blue": 3, "red": 2}):                      # an empty pair and a pair with cubes on both sides
        g = big_game4()
        g["network"] = dict(start)
        ev = run(g, give(g, "blue", "hab"), {"option": 1}, [20, 20, 14], {"detect": KILO})  # detected, not intercepted, check passes at 14
        assert "TABLE: Remove 1 cube from a tactical network." in blob(ev)            # the players are told to do it on the table
        assert g["network"] == start, start                                           # and the engine moved neither network


def test_every_card_every_branch():
    for ids, fn in ROWS:
        fn()
        COVERED.update(ids)
    assert COVERED == NEW_IDS, sorted(NEW_IDS - COVERED)


def test_card_interceptor_natural_one_only_when_rating_below_one():
    """F-22 (12) under a 4-cube network (-7) and a hypersonic BMD penalty (-8) rates -3: only a natural 1 intercepts."""
    for ir, intercepted in ((2, False), (1, True)):
        g = big_game4()
        f22 = give(g, "blue", "f22")
        use(g, f22, {"option": 1})
        commit(g, {}, Dice(12))                                                       # armed: 4 rolls at <=12
        acting_red(g)
        g["network"]["blue"] = 4                                                      # network penalty -7
        hg = give(g, "red", "hgv")
        use(g, hg, {"targets": [hit("blue:DDG-56", 1)] + [hit("blue:Lima", 3)]})
        ev = commit(g, {"intercepts": [{"card": f22, "attempts": 1}]}, Dice(5, ir, 20, 20, 20))
        assert "natural 1 only" in blob(ev)                                           # the printed rating says so
        assert ("INTERCEPTED by F-22 escorts" in blob(ev)) is intercepted, ir
        assert g["cards"][f22]["interceptor"]["left"] == 3                           # the attempt is spent either way
