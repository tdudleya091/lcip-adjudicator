"""V0.92: the 83 Red cards and the new mechanisms behind them (scripted dice, so every branch is deterministic).

Helpers come from test_cards, test_cards_stage4 and test_card_pairs. Red plays in TF Beijing, Blue answers from TF Miami.
"""
import copy
import random

import pytest

from lcip import cards, engine
from lcip.engine import RuleError
from tests.invariants import assert_private, assert_state, canon, check_state
from tests.test_card_pairs import Run
from tests.test_cards import CAT, CC, Dice, acting_red, advance, blob, card_data, catalog_plus, give, texts, tf_ap, use
from tests.test_cards import next_turn as _next_turn
from tests.test_cards import CardCatalog
from tests.test_cards_stage4 import big_game4, commit, hit, reveal, run
from tests.test_engine import end_buying, game

RED_IDS = sorted(i for i, d in CC.cards.items() if d["team"] == "red")
COVERED = set()                                                                     # red ids the generic runner / the rows touched
DELTA_ADA = {"unit": "blue:1:1 Delta", "weapon": "ada_long"}                       # Blue's responder (ADA, 13)
DDGX_ADA = {"unit": "blue:DDGX-101", "weapon": "intercept"}                         # V0.93: a type 2 ship's air defense (14) may answer a satellite
DDG_AEGIS = {"unit": "blue:DDG-56", "weapon": "aegis"}                              # V0.93: Aegis (BMD) may answer a satellite too
DDG_LRS = {"unit": "blue:DDG-56", "weapon": "lrs"}                                  # an LRS responder (for `by: lrs` profiles)

COSTS = {  # spec 2.3, checked against the user's notes in requirements.md
    "purple": dict(cap=3, aewc=4, hq9b=2, hq22=4, hq16b=2),
    "yellow": dict(space_satellites=4, hab=3, ai_sigint=3, y8q=3, maritime_militia=1, behind_enemy_lines=1, humint=2, ai_planning=3,
                   intelligized_networks=3, tactical_uas=1, ai_targeting=3, mil_intel=1, helo_asw=1, quadcopter=1, uuv_isr=1),
    "green": dict(ugv=1, heavy_lift=3, mine_clearing=3, patrol_boats=3, seaplane=3, logistics_unmanned=2, halo=3, active_denial=2,
                  combat_engineers=3, sof_sabotage=3, logistics_resiliency=5, uuv_defense=3, expeditionary_log=5, proxy_forces=5),
    "red": dict(yj12b=2, hgv=5, h6k_cluster=3, df10a=3, df21d=4, df16=3, gj11=2, h6k_strike=3, naval_swarm=2, uuv_attack=4, ch7=4,
                maritime_mines=3, scatterable_mines=2, torpedo_attack=4, gj2=3, joint_fires=5, gj1d=2, h20=5, yj18=1, ch901=2, df26=5, z10=3),
    "blue": dict(disinformation=3, tactical_cyber_attack=2, cut_the_link=3, offensive_cyber=4, defensive_cyber=4, ems_defense=3,
                 ems_jamming=2, blindspot=3, gps_spoofing=3, attack_on_c2=2, tactical_cyber_defense=2, strong_arm=4, cyber_exploit=5,
                 coord_degradation=4, self_healing_network=4, deep_fakes=4, false_death=4, breaking_link16=4, counter_narratives=3,
                 censorship=3, big_brother=4, social_media=1, signal_management=3, logistics_attack=3, pla_ssf=5, j16=3, coord_deception=2),
}


class Const:
    """A die that always shows the same number."""
    def __init__(self, v):
        self.v = v

    def randint(self, a, b):
        return self.v


class Rolls(Dice):
    """Scripted rolls, then the same number forever (so a test only scripts the rolls it cares about)."""
    def __init__(self, *rolls, then=20):
        super().__init__(*rolls)
        self.then = then

    def randint(self, a, b):
        return self.rolls.pop(0) if self.rolls else self.then


def red_game(**kw):
    """big_game4 with 20 AP per task force, and Red acting."""
    g = big_game4(ap=kw.pop("ap", {"mode": "per_tf", "per_turn": 20}), **kw)
    acting_red(g)
    return g


def red_game2():
    """red_game plus a second Red task force TF Tianjin ['2:1 Echo', '2 Lima'] (order Miami, Beijing, Tianjin)."""
    blue = ["1:1 Delta", "1:1 Charlie", "1 Alpha", "1:1 Bravo", "2 Alpha", "DDG-56", "Virginia", "Lima"]
    red = ["T-55-102", "T-76-201", "1 Fox", "1:1 Echo", "1 Lima", "1:1 Kilo", "Sui-1"]
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 3, "red_wins_at": -3},
          "action_points": {"mode": "per_tf", "per_turn": 20},
          "task_forces": [{"name": "TF Miami", "team": "blue", "units": [f"blue:{n}" for n in blue]},
                          {"name": "TF Beijing", "team": "red", "units": [f"red:{n}" for n in red]},
                          {"name": "TF Tianjin", "team": "red", "units": ["red:2:1 Echo", "red:2 Lima"]}]}
    g = end_buying(engine.new_game(CAT, sc, "t"))
    engine.set_round_order(g, [0, 1, 2])
    g["network"] = {"blue": 0, "red": 0}
    acting_red(g)
    return g


def next_turn(g):
    """Blue acts last in the round (so the rollover works), the turn changes, then Red acts again."""
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    _next_turn(g)
    acting_red(g)


def rid(short):
    return short if short.startswith("red_") else "red_" + short


def red_play(g, short, payload=None, rolls=(), defense=None, then=20, host=None):
    """Give Red the card (on `host` if one is named) and use it; a waiting card is answered with the defense (same rolls), a selection with no units."""
    uid = give(g, "red", rid(short), host)
    ev = use(g, uid, payload or {}, Rolls(*rolls, then=then))
    if g["pending"] and g["pending"]["kind"] == "card":
        ev += commit(g, defense or {}, Rolls(*rolls, then=then))
    if g["pending"] and g["pending"]["kind"] == "card_select":
        ev += cards.commit_select(g, CAT, CC, [], Rolls(then=then))
    return uid, ev


class Build(Run):
    """The payload builder of the pair sweep on a given game."""
    def __init__(self, g, seed=7):
        self.g, self.gen, self.opt = g, random.Random(seed), {}


def payload_for(g, uid, option):
    defn = CC.cards[g["cards"][uid]["card"]]
    return Build(g).build_payload(uid, defn, "red", option, None)


# ---------------------------------------------------------------- the catalog

def test_red_catalog_83_and_costs():
    assert len(CC.cards) == 174 and sum(c["team"] == "blue" for c in CC.cards.values()) == 91 and len(RED_IDS) == 83
    assert all(i.startswith("red_") for i in RED_IDS) and not any(i.startswith("red_") for i, c in CC.cards.items() if c["team"] == "blue")
    for cat, costs in COSTS.items():
        want = {rid(k) for k in costs}
        assert {i for i in RED_IDS if CC.cards[i]["category"] == cat} == want, cat
        assert {rid(k): CC.cards[rid(k)]["cost"] for k in costs} == {rid(k): v for k, v in costs.items()}, cat
    assert [sum(1 for i in RED_IDS if CC.cards[i]["category"] == k) for k in ("purple", "yellow", "green", "red", "blue")] == [5, 15, 14, 22, 27]
    assert CC.cards["red_offensive_cyber"]["extra_ap"] == 1
    assert CAT.types["red_sof"]["fixed_return_fire"] == 2 and CAT.types["red_proxy"]["weapons"][0]["roll"] == 3
    assert "ballistic" in CC.cards["red_df21d"]["tags"] and "host_nation" in CC.cards["host_nation_log"]["tags"]
    assert CC.cards["vbat"]["detection"] is None


def test_v092_validation_errors():
    def bad(match, **over):
        with pytest.raises(ValueError, match=match):
            CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(**over)]})
    strike = {"type": "card_strike", "shots": 4, "roll": 10}
    bad(r"from_charges", effects=[{**strike, "from_charges": True}])                                     # no charges
    bad(r"from_charges", charges=3, effects=[{**strike, "from_charges": True}])                          # shots != charges
    bad(r"halve", effects=[{"type": "modifier", "kinds": ["lrs"], "delta": -2, "halve": True}])           # a delta
    bad(r"halve", effects=[{"type": "modifier", "kinds": ["lrs", "close"], "delta": 0, "halve": True}])  # not only lrs
    bad(r"tf", effects=[{"type": "ap_delta", "who": "enemy", "delta": 1, "tf": "others", "at": "now"}])
    bad(r"blocks", effects=[{"type": "modifier", "kinds": ["block"], "delta": 0, "blocks": "weather"}])
    bad(r"count", effects=[{"type": "spawn_unit", "unit_type": "blue_sof", "name": "N", "count": 0}])
    ok = CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(charges=3, effects=[{**strike, "shots": 3, "from_charges": True}])]})
    assert ok.cards["x"]["effects"][0]["ballistic"] is False and CC.form_spec(CC.cards["red_ch901"])["needs"]["strike"]["from_charges"]


# ---------------------------------------------------------------- the generic rule, for every card and every option

def gate_of(defn, option):
    """The first d20 check a use passes before its effect: the card's, a choice's, or the first effect's of the chosen path."""
    if defn["check"]:
        return defn["check"]
    for e in defn["effects"]:
        if e["type"] == "choice":
            if e.get("check"):
                return e["check"]
            for x in e["options"][option or 0]["effects"]:
                if x.get("check"):
                    return x["check"]
        elif e.get("check") and e["type"] != "dice":
            return e["check"]
    return None


def path_effects(defn, option):
    out = []
    for e in defn["effects"]:
        out += e["options"][option]["effects"] if e["type"] == "choice" else [e]
    return out


def defense_for(prof):
    if prof.get("only"):                                                             # V0.93: a satellite only answers to some responders
        return {"detect": DDGX_ADA}
    return {"detect": DDG_LRS if prof["by"] == ["lrs"] else DELTA_ADA}


def setup_play(short, option=None, seed=7):
    """A red game with the card given (attached to a host if it attaches) and a valid payload for it."""
    g = red_game()
    defn = CC.cards[rid(short)]
    host = None
    if defn["attach"]:
        host = Build(g).host_for(defn, "red")
        assert host, short
    uid = give(g, "red", rid(short), host)
    if option is not None and option in cards.options_off(g, CC, g["cards"][uid]):   # V0.93: a nullify-aviation option needs a revealed Blue target
        give(g, "blue", "b52")
        g["cards"][list(g["cards"])[-1]]["revealed"] = True
    if any(e["type"] == "resupply" for e in cards._walk(defn["effects"])):         # leave room for supply to be handed out
        for u in g["units"].values():
            if u["team"] == "red" and u["id"] != host:
                u["supply"] = {k: 0 for k in u["supply"]}
    if "own_card" in CC.form_spec(defn)["options"][option]["needs"] if option is not None and CC.form_spec(defn)["options"] else False:
        give(g, "red", "red_gj11")                                                   # an own aviation card for the modifier to protect
    return g, uid, defn, Build(g, seed).build_payload(uid, defn, "red", option, None)


def play_with(short, option, rolls, then, defense=None):
    g, uid, defn, payload = setup_play(short, option)
    ev = use(g, uid, payload, Rolls(*rolls, then=then))
    if g["pending"] and g["pending"]["kind"] == "card":
        ev += commit(g, defense or {}, Rolls(*rolls, then=then))
    if g["pending"] and g["pending"]["kind"] == "card_select":
        ev += cards.commit_select(g, CAT, CC, [], Rolls(then=then))
    assert_state(g, CAT, CC, short)
    return g, uid, ev


def option_list(defn):
    form = CC.form_spec(defn)
    return list(range(len(form["options"]))) if form["options"] else [None]


USABLE = [i for i in RED_IDS if CC.cards[i]["uses"] is not None]


@pytest.mark.parametrize("cid", USABLE)
def test_every_red_card_every_branch(cid):
    """For each usable card and option: the gate passes at V and fails at V+1; a detection profile detects at D and misses at D+1
    (Blue's ADA, or a ship LRS, answers); a strike hits at its roll and misses one above; dice counts and roll tables at every edge."""
    defn = CC.cards[cid]
    asserted = 0                                                                     # edges this card really checked: a card with none is NOT covered by this test
    for option in option_list(defn):
        effs = path_effects(defn, option)
        V = gate_of(defn, option)
        if V:
            for roll in (V, V + 1):
                g, uid, ev = play_with(cid, option, [], roll)
                if V == 1:
                    continue
                asserted += 1
                text = blob(ev)
                if roll == V:
                    assert f"rolled {roll} ≤ {V}" in text, (cid, option)
                else:
                    assert f"rolled {roll} > {V}, no effect" in text, (cid, option)
        prof = cards.effective_detection(defn, option)
        if prof:
            for roll in (prof["detect"], prof["detect"] + 1):
                g, uid, ev = play_with(cid, option, [roll], 20, defense_for(prof))
                text = blob(ev)
                asserted += 1
                assert (f"detect roll {roll} ≤ {prof['detect']}" in text) is (roll == prof["detect"]), (cid, option, roll)
                if roll > prof["detect"]:
                    assert "not detected" in text
        for e in effs:
            if e["type"] == "card_strike":
                for roll, hits in ((e["roll"], True), (e["roll"] + 1, False)):
                    g, uid, defn2, payload = setup_play(cid, option)
                    hp = {u: g["units"][u]["hp"] for u in (t["unit"] for t in payload["targets"])}
                    use(g, uid, payload, Rolls(then=roll))
                    if g["pending"]:
                        commit(g, {}, Rolls(then=roll))
                    lost = sum(hp[u] - g["units"][u]["hp"] for u in hp)
                    asserted += 1
                    assert (lost > 0) is hits, (cid, option, roll)
                    assert g["cards"][uid]["status"] in ("spent", "used", "ready"), cid
            elif e["type"] == "dice":
                for k in range(e["count"] + 1):
                    rolls = [e["roll"]] * k + [e["roll"] + 1] * (e["count"] - k)
                    g, uid, ev = play_with(cid, option, rolls, 20)
                    want = f"{k} success{'' if k == 1 else 'es'}"
                    asserted += 1
                    assert want in blob(ev), (cid, option, k)
            elif e["type"] == "roll_table" and e["track"] != "influence":
                prev = 0
                for top, delta in e["bands"]:
                    for roll in {prev + 1, top}:
                        g, uid, ev = play_with(cid, option, [roll], 20)
                        asserted += 1
                        assert g["network"]["blue"] == max(0, delta), (cid, roll)
                    prev = top
    if asserted:                                                                     # the 16 cards with no gate, detection, strike or dice are covered by their own rows below
        COVERED.add(cid)


@pytest.mark.parametrize("cid", [i for i in USABLE if CC.cards[i]["uses"] in ("per_turn", "once", "unlimited")])
def test_use_state_and_second_use(cid):
    """A once-card is spent after its use; a per-turn card is used (and refused a second time) and ready again next turn; an unlimited
    card (V0.92 decision 4: no limit in the notes) is never marked used, so a second use in the same turn is not refused for that."""
    defn = CC.cards[cid]
    g, uid, ev = play_with(cid, option_list(defn)[0], [], 20)
    status = g["cards"][uid]["status"]
    if defn["uses"] == "once":
        assert status in ("spent", "destroyed", "nullified") or g["cards"][uid]["deployed"], cid
    elif defn["uses"] == "unlimited":
        assert status != "used", cid                                                 # "used" would lock it until next turn
        if status == "ready":
            try:
                use(g, uid, {}, Rolls())                                             # whatever else it refuses (an empty payload), it is not "already used"
            except RuleError as e:
                assert "already used this turn" not in str(e), cid
    else:
        assert status in ("used", "destroyed"), cid
        if status == "used":
            with pytest.raises(RuleError, match="already used this turn"):
                use(g, uid, {}, Rolls())
            next_turn(g)
            assert g["cards"][uid]["status"] == "ready"


def test_attach_only_red_cards_and_hosts():
    attach_only = [i for i in RED_IDS if CC.cards[i]["uses"] is None]
    assert sorted(attach_only) == sorted(rid(k) for k in ("hq9b", "hq22", "hq16b", "yj12b", "df10a", "yj18", "ugv"))
    for cid in attach_only:
        g = red_game()
        defn = CC.cards[cid]
        host = Build(g).host_for(defn, "red")
        with pytest.raises(RuleError, match="has no use button"):
            use(g, give(g, "red", cid, host), {}, Rolls())
        COVERED.add(cid)
    # HQ cards: the host on 1:1 Echo reads max HP 4 to Red and 2 to Blue until the card fires
    for short, roll, slots in (("hq9b", 14, 4), ("hq22", 15, 4), ("hq16b", 13, 6)):
        g = red_game()
        uid = give(g, "red", rid(short), "red:1:1 Echo")
        echo = g["units"]["red:1:1 Echo"]
        assert engine.max_hp(CAT, echo) == 4 and echo["hp"] == 4 and CAT.types["red_rocket3"]["hp"] == 2
        w = next(w for w in engine.unit_weapons(CAT, echo) if w["kind"] == "intercept")
        assert w["roll"] == roll and echo["supply"][f"{uid}.s"] == slots
    for short, roll in (("yj12b", 14), ("df10a", 14), ("yj18", 13)):   # attached missiles fire through declare_lrs at V and V+1
        for r, ok in ((roll, True), (roll + 1, False)):
            g = red_game()
            uid = give(g, "red", rid(short), "red:1:1 Echo")
            wk = next(w["key"] for w in engine.unit_weapons(CAT, g["units"]["red:1:1 Echo"]) if w.get("card") == uid)
            engine.long_range_strike(g, CAT, [{"shooter": "red:1:1 Echo", "weapon": wk, "target": "blue:1 Alpha", "shots": 1}], [], Const(r))
            assert (g["units"]["blue:1 Alpha"]["hp"] == 1) is ok, (short, r)
    g = red_game()                                                                   # the host reads 2 HP to Blue until it is revealed
    uid = give(g, "red", rid("hq9b"), "red:1:1 Echo")
    from lcip.api import Api
    from tests.invariants import MemoryStorage
    api = Api(CAT, MemoryStorage(), CC)
    api._game = g
    echo_blue = api.handoff("blue")["data"]["units"]["red:1:1 Echo"]
    echo_red = api.handoff("red")["data"]["units"]["red:1:1 Echo"]
    assert (echo_blue["max_hp"], echo_blue["hp"], echo_blue["attached"]) == (2, 2, []) and (echo_red["max_hp"], echo_red["hp"]) == (4, 4)
    assert not any("card" in w for w in echo_blue["weapons"])


def test_red_helo_asw_hosts_and_combat_engineers():
    g = red_game()
    helo = give(g, "red", "red_helo_asw")
    with pytest.raises(RuleError, match="can't attach to T-76-201"):
        cards.attach_card(g, CAT, CC, helo, "red:T-76-201")
    cards.attach_card(g, CAT, CC, helo, "red:T-55-102")
    for rolls, mines, hp in (([8, 8], 2, 2), ([8, 9], 1, 1), ([9, 20], 0, 0)):
        g = red_game()
        uid = give(g, "red", "red_combat_engineers", "red:1 Fox")
        ev = use(g, uid, {}, Dice(*rolls))
        assert f"Remove {mines} mine(s)." in blob(ev) or mines == 0
        assert g["units"]["red:1 Fox"]["hp"] == 2 - (2 - mines)
    COVERED.update({"red_helo_asw", "red_combat_engineers"})
    g = red_game()                                                                   # Helo ASW: deploys, then rolls at every turn start
    uid = give(g, "red", "red_helo_asw", "red:T-55-102")
    use(g, uid, {})
    assert g["cards"][uid]["deployed"]
    ev = advance_with(g, Rolls(15))
    assert "A submarine in the Helo ASW hexes is detected." in blob(ev)
    ev = advance_with(g, Rolls(16))
    assert "submarine" not in blob(ev)


def advance_with(g, rng):
    ev = []
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    for _ in range(len(g["task_forces"])):
        ev += engine.end_turn(g, None, rng)
    end_buying(g)
    engine.set_round_order(g, range(len(g["task_forces"])))
    acting_red(g)
    return ev


# ---------------------------------------------------------------- hypersonic, ballistic and Blue as the defender

def test_hypersonic_and_ballistic_vs_blue():
    g = red_game()
    give(g, "blue", "patriot", "blue:1:1 Delta")
    for roll, ok in ((18, True), (19, False)):
        g2 = red_game()
        uid, ev = red_play(g2, "hgv", {"targets": [hit("blue:1 Alpha", 4)]}, then=roll)
        assert (g2["units"]["blue:1 Alpha"]["hp"] == 0) is ok and g2["cards"][uid]["status"] == "spent"
    ev = red_play(g, "hgv", {"targets": [hit("blue:1:1 Delta", 4)]}, [5, 4, 20, 20, 20],
                  {"intercepts": [{"unit": "blue:1:1 Delta", "weapon": "ada_long", "attempts": 1},
                                  {"unit": "blue:1:1 Delta", "weapon": "patriot", "attempts": 1}]})[1]
    assert "≤5 (base 13, BMD −8)" in blob(ev) and "≤4 (base 14, PATRIOT BMD −2, BMD −8)" in blob(ev)
    assert "Blue intercepts are −8 against Hypersonic glide vehicle (BMD)" in blob(ev)
    g = red_game()                                                                   # a GPI host ignores the penalty
    give(g, "blue", "gpi", "blue:DDG-56")
    ev = red_play(g, "hgv", {"targets": [hit("blue:DDG-56", 4)]}, [5, 14, 20, 20, 20],
                  {"intercepts": [{"unit": "blue:DDG-56", "weapon": "aegis", "attempts": 1}]})[1]
    assert "ignores BMD" in blob(ev)
    g = red_game()                                                                   # an armed F-22 intercepts at its own 12 minus 8
    f22 = give(g, "blue", "f22")
    g["cards"][f22]["interceptor"] = {"left": 2, "roll": 12, "until_turn": g["turn"]}
    ev = red_play(g, "hgv", {"targets": [hit("blue:DDG-56", 4)]}, [5, 4, 20, 20, 20], {"intercepts": [{"card": f22, "attempts": 1}]})[1]
    assert "≤4 (base 12, BMD −8)" in blob(ev)
    # DF-26 is ballistic: PATRIOT uses its BMD rating 12, THAAD and Aegis keep theirs, and there is no penalty text
    g = red_game()
    give(g, "blue", "patriot", "blue:1:1 Delta")
    give(g, "blue", "thaad", "blue:1:1 Delta")
    uid, ev = red_play(g, "df26", {"targets": [hit("blue:1:1 Delta", 6)]}, [5, 5, 5, 20, 20, 20, 20],
                       {"intercepts": [{"unit": "blue:1:1 Delta", "weapon": "patriot", "attempts": 1},
                                       {"unit": "blue:1:1 Delta", "weapon": "thaad", "attempts": 1},
                                       {"unit": "blue:1:1 Delta", "weapon": "ada_long", "attempts": 1}]})
    t = blob(ev)
    assert "≤12 (base 14, PATRIOT BMD −2)" in t and "≤14" in t and "≤13" in t and "BMD −" not in t.replace("PATRIOT BMD −2", "") and "(BMD)" not in t
    g = red_game()
    use(g, give(g, "red", "red_df26"), {"targets": [hit("blue:1:1 Delta", 6)]}, Rolls())
    inc = cards.pending_card_incoming(g, CC)
    assert inc["ballistic"] is True and inc["bmd_penalty"] is None
    g = red_game()
    use(g, give(g, "red", "red_hgv"), {"targets": [hit("blue:1:1 Delta", 4)]}, Rolls())
    inc = cards.pending_card_incoming(g, CC)
    assert inc["ballistic"] is True and inc["bmd_penalty"] == 8
    g = red_game()
    use(g, give(g, "red", "red_h6k_strike"), {"targets": [hit("blue:1:1 Delta", 4)]}, Rolls())
    assert cards.pending_card_incoming(g, CC)["ballistic"] is False
    COVERED.update({"red_hgv", "red_df26"})


def test_blue_detects_red_cards():
    """Every Red card with a detection profile is answered by Blue ADA and by a ship intercept weapon (detect at D, intercept on 1);
    a responder that a card blocked from intercepting is refused; Red's J-16 lowers Blue's intercept by 9; CAP dies after 2 intercepts."""
    profiled = [i for i in RED_IDS if any(cards.effective_detection(CC.cards[i], o) for o in option_list(CC.cards[i]))]
    assert len(profiled) >= 15
    done_cards = 0
    for cid in profiled:
        defn = CC.cards[cid]
        for option in option_list(defn):
            prof = cards.effective_detection(defn, option)
            if not prof or "lrs" in prof["by"]:
                continue
            for responder in ((DDGX_ADA, DDG_AEGIS) if prof.get("only") else (DELTA_ADA, {"unit": "blue:DDG-56", "weapon": "intercept"})):
                g, uid, _, payload = setup_play(cid, option)
                use(g, uid, payload, Rolls())
                ev = commit(g, {"detect": responder}, Rolls(prof["detect"], 1, then=20))
                text = blob(ev)
                assert f"detect roll {prof['detect']} ≤ {prof['detect']}" in text and "intercepted" in text, (cid, option, responder)
                card = g["cards"][uid]
                if prof["on_detect"] == "nullify":
                    assert card["nullified_until"] == "permanent", cid
                else:
                    assert card["hp"] == defn["hp"] - 1 or card["status"] == "destroyed", cid
                done_cards += 1
    assert done_cards >= 30
    # a lrs-profile card (Expeditionary logistics) is answered by an LRS weapon, not an intercept weapon
    g, uid, _, payload = setup_play("expeditionary_log")
    use(g, uid, payload, Rolls())
    with pytest.raises(RuleError, match="can't detect"):
        commit(g, {"detect": DELTA_ADA}, Rolls())
    commit(g, {"detect": DDG_LRS}, Rolls(20))
    # a responder that Tactical cyber attack blocked from intercepting is refused
    g = red_game()
    red_play(g, "tactical_cyber_attack", rolls=[14])                                 # selects (after the roll) none: block it by hand
    g = red_game()
    block = give(g, "red", "red_tactical_cyber_attack")
    use(g, block, {}, Rolls(14))
    cards.commit_select(g, CAT, CC, ["blue:1:1 Delta"], Rolls())
    use(g, give(g, "red", "red_h6k_strike"), {"targets": [hit("blue:1 Alpha", 4)]}, Rolls())
    with pytest.raises(RuleError, match="can't intercept this turn"):
        commit(g, {"detect": DELTA_ADA}, Rolls())
    assert g["pending"] is not None
    commit(g, {"detect": {"unit": "blue:DDG-56", "weapon": "intercept"}}, Rolls(20))   # another responder is fine
    # J-16 (enemy card attack -9): Blue's next intercept of a Red card is 13 - 9 = 4
    for roll, through in ((4, False), (5, True)):
        g = red_game()
        red_play(g, "j16", rolls=[13])
        use(g, give(g, "red", "red_h6k_strike"), {"targets": [hit("blue:1 Alpha", 4)]}, Rolls())
        ev = commit(g, {"detect": DELTA_ADA}, Rolls(14, roll, then=20))
        assert "(base 13, J-16 −9)" in blob(ev) and f"intercept roll {roll} {'≤' if not through else '>'} 4" in blob(ev)
        assert ("gets through" in blob(ev)) is through
    # CAP dies after 2 successful intercepts
    g = red_game()
    cap = give(g, "red", "red_cap")
    for turn in range(2):
        use(g, cap, {"option": 2}, Rolls())
        commit(g, {"detect": DELTA_ADA}, Rolls(5, 1))
        if turn == 0:
            assert g["cards"][cap]["status"] == "ready" and g["cards"][cap]["hp"] == 1   # no once-per-turn in the notes (decision 4): ready at once
            next_turn(g)
    assert g["cards"][cap]["status"] == "destroyed"
    COVERED.add("red_cap")


# ---------------------------------------------------------------- charges, spawned units, AP

def test_from_charges():
    g = red_game()
    uid = give(g, "red", "red_ch901")
    assert g["cards"][uid]["charges"] == 8
    use(g, uid, {"targets": [hit("blue:1 Alpha", 3)]}, Rolls())
    commit(g, {}, Rolls(then=20))
    assert g["cards"][uid]["charges"] == 5 and g["cards"][uid]["status"] == "ready" and tf_ap(g)[1] == 19
    with pytest.raises(RuleError, match=r"Assign 1 to 5 shot\(s\) \(5 left\)"):
        use(g, uid, {"targets": [hit("blue:1 Alpha", 6)]}, Rolls())
    with pytest.raises(RuleError, match=r"Assign 1 to 5 shot\(s\)"):
        use(g, uid, {"targets": []}, Rolls())
    use(g, uid, {"targets": [hit("blue:1 Alpha", 5)]}, Rolls())
    commit(g, {}, Rolls(then=20))
    assert g["cards"][uid]["charges"] == 0 and g["cards"][uid]["status"] == "spent" and tf_ap(g)[1] == 18
    g = red_game()                                                                   # Patrol boats hit naval targets only
    uid = give(g, "red", "red_patrol_boats")
    with pytest.raises(RuleError, match="hits ship or sub units only"):
        use(g, uid, {"targets": [hit("blue:1 Alpha", 2)]}, Rolls())
    use(g, uid, {"targets": [hit("blue:DDG-56", 4)]}, Rolls())
    commit(g, {}, Rolls(then=14))
    assert g["units"]["blue:DDG-56"]["hp"] == 0 and g["cards"][uid]["charges"] == 0
    g = red_game()                                                                   # Naval swarm: 2 uses of exactly 4 rolls
    uid = give(g, "red", "red_naval_swarm")
    use(g, uid, {"targets": [hit("blue:DDG-56", 4)]}, Rolls())
    commit(g, {}, Rolls(then=20))
    assert g["cards"][uid]["charges"] == 1
    with pytest.raises(RuleError, match="Assign exactly 4"):
        use(g, uid, {"targets": [hit("blue:DDG-56", 3)]}, Rolls())
    COVERED.update({"red_ch901", "red_patrol_boats", "red_naval_swarm"})


def test_spawn_count_and_red_units():
    g = red_game()
    uid, ev = red_play(g, "proxy_forces")
    names = ["red:Proxy force"] + [f"red:Proxy force {k}" for k in (2, 3, 4)]
    assert all(n in g["units"] for n in names) and set(names) <= set(g["task_forces"][1]["units"])
    u = g["units"][names[0]]
    assert u["hp"] == 1 and u["supply"] == {} and CAT.types["red_proxy"]["weapons"][0]["roll"] == 3
    assert sum("joins TF Beijing" in t for t in texts(ev)) == 4
    fox = g["units"]["blue:1 Alpha"]
    ev = engine.close_combat(g, CAT, [{"unit": names[0], "shots": 3}], {"unit": "blue:1 Alpha", "shots": 1}, Rolls(3, 4, 1, then=20))
    assert fox["hp"] < 2 and "≤3" in blob(ev) and g["units"][names[0]]["supply"] == {}
    g = red_game()
    uid, ev = red_play(g, "halo")
    h = g["units"]["red:HALO team"]
    assert h["hp"] == 1 and CAT.types["red_sof"]["weapons"][0]["roll"] == 5 and CAT.types["red_sof"]["fixed_return_fire"] == 2
    ev = engine.close_combat(g, CAT, [{"unit": "red:HALO team", "shots": 2}], {"unit": "blue:1 Alpha", "shots": 0}, Rolls(5, 6, then=20))
    assert "≤5" in blob(ev) and g["units"]["blue:1 Alpha"]["hp"] == 1                # hits on 5, not on 6
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})                   # assaulted, it fires back exactly 2 times
    ev = engine.close_combat(g, CAT, [{"unit": "blue:1 Alpha", "shots": 1}], {"unit": "red:HALO team", "shots": 0}, Rolls(20, then=20))
    assert sum("1 Alpha" in e["text"] or "HALO" in e["text"] for e in ev) >= 2 and len([e for e in ev if "roll" in e["text"]]) >= 3
    COVERED.update({"red_proxy_forces", "red_halo"})


def test_ap_others_and_joint_fires():
    g = red_game2()
    uid, ev = red_play(g, "ai_planning", rolls=[])
    ap = {tf["name"]: tf["ap"] for tf in g["task_forces"]}
    assert ap["TF Tianjin"] == 21 and ap["TF Beijing"] == 19 and ap["TF Miami"] == 20                       # +1 to the other, -1 for the use
    g = red_game2()                                                                                          # team mode: the pool +1 per other TF
    g["ap_rules"] = {"mode": "team", "per_turn": 10}
    g["ap_pool"] = {"blue": 10, "red": 10}
    red_play(g, "ai_planning")
    assert g["ap_pool"]["red"] == 10 - 1 + 1
    g = red_game()                                                                   # no other task force: no effect
    uid, ev = red_play(g, "ai_planning")
    assert "no other task force, no effect" in blob(ev) and tf_ap(g)[1] == 19
    g = red_game(ap={"mode": "off", "per_turn": 0})
    uid, ev = red_play(g, "ai_planning")
    assert "Action points are off: no effect" in blob(ev)
    # joint fires: +3 AP, then a TF Tianjin unit declares LRS during TF Beijing's activation; refused on the next turn
    g = red_game2()
    shot = {"shooter": "red:2:1 Echo", "weapon": "lrs", "target": "blue:1 Alpha", "shots": 1}
    with pytest.raises(RuleError, match="is not in TF Beijing, which is acting"):
        engine.declare_lrs(g, CAT, [shot])
    uid, ev = red_play(g, "joint_fires")
    assert tf_ap(g)[1] == 20 - 1 + 3 and "units in other task forces may act this turn" in blob(ev)
    engine.declare_lrs(g, CAT, [shot])
    engine.commit_defense(g, CAT, {}, Rolls(then=20))
    assert tf_ap(g)[1] == 21                                                       # paid from the acting task force's AP
    next_turn(g)
    acting_red(g)
    with pytest.raises(RuleError, match="is not in TF Beijing, which is acting"):
        engine.declare_lrs(g, CAT, [shot])
    COVERED.update({"red_ai_planning", "red_joint_fires"})


# ---------------------------------------------------------------- Breaking Link 16, Censorship, Logistics attack, Strong arm

def blue_lrs(g, shooter="blue:1:1 Charlie", weapon="lrs1", target="red:1 Fox"):
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    return rt(g, shooter, weapon, target)


def rt(g, unit, weapon, target=None):
    u = g["units"][unit]
    return engine.rating_text(g, u, engine.weapon(CAT, u, weapon), g["units"][target] if target else None)


def test_breaking_link16():
    g = red_game()
    assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤12"
    uid, ev = red_play(g, "breaking_link16", rolls=[13])
    assert "Red LRS ratings halved" not in blob(ev) and "Blue LRS ratings halved this turn" in blob(ev)
    assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤6 (base 12, Breaking Link 16 −6)"
    assert rt(g, "red:1:1 Echo", "lrs") == "≤6"                                                          # its own team's ratings are untouched
    b2 = give(g, "blue", "b2")                                                                          # a Blue card strike at 15 becomes 7
    assert cards.card_roll(g, g["cards"][b2], "lrs", 15, cc=CC) == 7
    next_turn(g)
    assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤12"
    g = red_game()                                                                                      # a 14 fails
    red_play(g, "breaking_link16", rolls=[14])
    assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤12"
    # a successful Red EMS jamming in the same turn extends it one turn, once only (before or after)
    for order in ("before", "after"):
        g = red_game()
        if order == "before":
            uid_j, _ = red_play(g, "ems_jamming", {"option": 1}, [14])
            _, ev = red_play(g, "breaking_link16", rolls=[13])
        else:
            red_play(g, "breaking_link16", rolls=[13])
            _, ev = red_play(g, "ems_jamming", {"option": 1}, [14])
        assert "lasts until the end of turn 2 (paired with" in blob(ev), order
        next_turn(g)
        assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤6 (base 12, Breaking Link 16 −6)", order
        next_turn(g)
        assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤12", order
        acting_red(g)
        assert sum(m.get("extended", False) for m in g["modifiers"]) == 0
    g = red_game()                                                                                      # a failed jamming does not extend it
    red_play(g, "breaking_link16", rolls=[13])
    red_play(g, "ems_jamming", {"option": 1}, [15])
    next_turn(g)
    assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤12"
    g = red_game()                                                                                      # a cyber card from the previous turn does not count
    red_play(g, "ems_defense", {"option": 1}, [12])
    next_turn(g)
    acting_red(g)
    red_play(g, "breaking_link16", rolls=[13])
    next_turn(g)
    assert rt(g, "blue:1:1 Charlie", "lrs1") == "≤12"
    g = red_game()                                                                                      # a second pairing does not extend twice
    red_play(g, "breaking_link16", rolls=[13])
    red_play(g, "ems_jamming", {"option": 1}, [14])
    red_play(g, "ems_defense", {"option": 1}, [12])
    assert [m["until_turn"] for m in g["modifiers"] if m.get("halve")] == [2]
    COVERED.update({"red_breaking_link16"})


def test_censorship():
    g = red_game()
    red_play(g, "censorship", rolls=[15])
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    ev = use(g, give(g, "blue", "psyop"), {}, Rolls(1))                              # PSYOP rolled 1 would be +2: blocked
    assert g["influence"] == 0 and "Censorship blocks Blue's attempt to move the influence meter" in blob(ev)
    ev = use(g, give(g, "blue", "riverine_squadron"), {"option": 1}, Rolls(1))        # Riverine +1: blocked
    assert g["influence"] == 0 and "Censorship blocks Blue's attempt" in blob(ev)
    acting_red(g)                                                                    # Red's own Disinformation still moves the meter
    red_play(g, "disinformation", rolls=[1])
    assert g["influence"] == -3
    for k in range(3):                                                               # a loss milestone still moves it (never blocked)
        g["units"][f"blue:{k + 1} Alpha"]["hp"] = 0
    ev = engine.after_action(g, CC, [], cause="test")
    assert any("losses reach" in e["text"] for e in ev) and g["influence"] == -4
    next_turn(g)                                                                     # no block next turn
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    use(g, give(g, "blue", "psyop"), {}, Rolls(1))
    assert g["influence"] == -2
    g = red_game()
    red_play(g, "censorship", rolls=[16])                                            # a 16 arms nothing
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    use(g, give(g, "blue", "psyop"), {}, Rolls(1))
    assert g["influence"] == 2
    COVERED.add("red_censorship")


def test_logistics_attack():
    g = red_game()
    red_play(g, "logistics_attack", rolls=[12])
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    g["phase"] = "resupply"
    with pytest.raises(RuleError, match=r"blue:Lima|Lima can't resupply this turn \(Logistics attack\)"):
        engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 1)
    g["phase"] = "engage"
    hn = give(g, "blue", "heavy_lift")
    with pytest.raises(RuleError, match="blocked by Logistics attack"):
        use(g, hn, {}, Rolls())
    lu = give(g, "blue", "logistics_unmanned", "blue:Lima")
    with pytest.raises(RuleError, match="blocked by Logistics attack"):
        use(g, lu, {}, Rolls())
    use(g, give(g, "blue", "psyop"), {}, Rolls(1))                                    # other cards stay playable
    next_turn(g)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    g["units"]["blue:1 Alpha"]["supply"]["s1"] = 0
    g["phase"] = "resupply"
    engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 1)
    g = red_game()
    red_play(g, "logistics_attack", rolls=[13])
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    g["phase"] = "resupply"
    g["units"]["blue:1 Alpha"]["supply"]["s1"] = 0
    engine.resupply(g, CAT, "blue:Lima", "blue:1 Alpha", "s1", 1)
    COVERED.add("red_logistics_attack")


def test_strong_arm():
    g = red_game()
    hn = give(g, "blue", "host_nation_log")
    red_play(g, "strong_arm", {"option": 0}, [14, 1])
    assert g["cards"][hn]["nullified_until"] == "permanent"
    g = red_game()
    hn = give(g, "blue", "host_nation_log")
    red_play(g, "strong_arm", {"option": 1}, [14])
    assert g["influence"] == -2 and g["cards"][hn]["nullified_until"] is None
    COVERED.add("red_strong_arm")


INFLUENCE = {  # from the user's notes (requirements.md): (card, [(max roll, meter change)])
    "disinformation": [(5, -3), (11, -2), (12, 0), (16, 1), (20, 4)],
    "deep_fakes": [(6, -4), (13, -2), (15, 0), (17, 1), (20, 4)],
    "false_death": [(6, -3), (12, -2), (15, 0), (18, 1), (20, 4)],
    "counter_narratives": [(3, -3), (10, -2), (12, 0), (16, 1), (20, 4)],
}


def test_red_influence_bands():
    for short, bands in INFLUENCE.items():
        prev = 0
        for top, delta in bands:
            for roll in {prev + 1, top}:
                g = red_game()
                red_play(g, short, rolls=[roll])
                assert g["influence"] == delta, (short, roll)
            prev = top
        COVERED.add(rid(short))


# ---------------------------------------------------------------- cross-team

def test_red_vs_blue_cross():
    g = red_game()
    sat = give(g, "red", "red_space_satellites")
    reveal(g, sat)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    use(g, give(g, "blue", "blindspot"), {"cards": [sat]}, Rolls(14))
    assert g["cards"][sat]["nullified_until"] == "permanent"
    g = red_game()
    sat = give(g, "blue", "space_satellites")
    reveal(g, sat)
    red_play(g, "blindspot", {"cards": [sat]}, [14])
    assert g["cards"][sat]["nullified_until"] == "permanent"
    g = red_game()
    mil = give(g, "red", "red_maritime_militia")
    reveal(g, mil)
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    use(g, give(g, "blue", "riverine_squadron"), {"option": 0, "cards": [mil]}, Rolls(10))
    assert g["cards"][mil]["nullified_until"] is not None
    g = red_game()
    uuv = give(g, "blue", "uuv_attack", "blue:DDG-56")
    reveal(g, uuv)
    red_play(g, "uuv_defense", {"cards": [uuv]}, [11])
    assert g["cards"][uuv]["nullified_until"] == "permanent"
    g = red_game()                                                                   # Red Cut the link against a Blue hand with a shield
    shield = give(g, "blue", "logistics_resiliency")
    g["cards"][shield]["revealed"] = True
    engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
    use(g, shield, {"option": 1}, Rolls(1))
    acting_red(g)
    red_play(g, "cut_the_link", rolls=[13, 1])
    assert g["cards"][shield]["status"] in ("discarded", "used", "ready")
    COVERED.update({"red_space_satellites", "red_blindspot", "red_maritime_militia", "red_uuv_defense", "red_cut_the_link"})


# ---------------------------------------------------------------- symmetric privacy (V0.92)

import json  # noqa: E402
import re  # noqa: E402

from lcip.api import Api  # noqa: E402
from tests.invariants import MemoryStorage, baseline_names, check_privacy, view_as  # noqa: E402
from tests.test_cards_stage4 import api_s1  # noqa: E402


def test_no_secrets_all_red_cards(tmp_path):
    """The mirror of test_no_secrets_all_91_cards: Red holds every one of the 83 Red cards, unplayed (attached where one can be).
    Blue's JSON, and the handoff gate's, hold no uid, card name, bonus HP, modifier, interceptor or Red CP; and after Red acts none."""
    api = api_s1(tmp_path)
    g = api._game
    baseline = baseline_names(api, CC)
    red_units = [u for u in g["units"] if u.startswith("red:")]
    names, uids, attached = {}, [], 0
    for cid in RED_IDS:
        host = None
        if CC.cards[cid]["attach"]:
            for uid in red_units:
                try:
                    cards._check_attachable(g, CAT, CC, {"owner": "red"}, CC.cards[cid], g["units"][uid])
                    host = uid
                    break
                except RuleError:
                    continue
            assert host, cid
            attached += 1
        uids.append(give(g, "red", cid, host))
        names[cid] = CC.cards[cid]["name"]
    assert len(uids) == 83 and attached >= 9
    assert all(int(u[1:]) % 2 == 0 for u in uids)                                    # Red's uids are even
    words = ["card_slots", "card_weapons", "hp_bonus", "next_card", "card_seq", "interceptor", "against_cards", "uses_left", "shield_check"]

    def check(view, label, viewer):
        low = json.dumps(view).lower()
        for w in words:
            assert w not in low, (label, w)
        scrubbed = low
        for n in baseline:                                                           # names that occur in a cards-free view anyway
            scrubbed = scrubbed.replace(n, " ")
        for cid, name in names.items():
            if name.lower() in baseline:
                continue
            assert not re.search(r"\b" + re.escape(name.lower()) + r"\b", scrubbed), (label, name)
        for uid in uids:
            assert f'"{uid}"' not in json.dumps(view), (label, uid)
        assert view["cards"] == [] and view["modifiers"] == [] and view["command_points"]["red"] is None, label
        for uid, u in view["units"].items():
            assert u["attached"] == [], (label, uid)
            if uid.startswith("red:"):
                assert u["max_hp"] == CAT.types[g["units"][uid]["type"]]["hp"], (label, uid)
                assert all("card" not in w for w in u["weapons"]) and all("card" not in s for s in u["supplies"]), (label, uid)
        assert check_privacy(g, view, viewer, CC, baseline) == [], label

    for viewer in ("blue", None):
        check(api.handoff(viewer)["data"], f"{viewer} before", viewer)
    api.handoff("blue")
    assert api.action("end_turn", {})["ok"]                                          # Blue's activation ends; Red's task force acts now
    api.handoff("red")
    assert api._game["task_forces"][api._game["active_tf"]]["team"] == "red"
    assert api.action("move", {"unit": api._game["task_forces"][api._game["active_tf"]]["units"][0]})["ok"]
    for viewer in ("blue", None):
        check(api.handoff(viewer)["data"], f"{viewer} after", viewer)
    mine = api.handoff("red")["data"]
    assert len(mine["cards"]) == 83 and all(c["revealed"] is False for c in mine["cards"])


def buy_n(g, team, n, skip=()):
    ids = [i for i, d in CC.cards.items() if d["team"] == team and i not in skip and d["cost"] <= 2 and d["attach"] is None][:n]   # V0.93: no host needed
    assert len(ids) == n
    for cid in ids:
        cards.buy_card(g, CC, team, cid)
    return ids


def rich_buy_game(red_cp=100):
    sc = {"name": "t", "initiative": {"start": 0, "blue_wins_at": 10, "red_wins_at": -10},
          "command_points": {"start": {"blue": 100, "red": red_cp}, "grants": []},
          "task_forces": [{"name": "TF Miami", "team": "blue", "units": ["blue:1 Alpha", "blue:DDG-56"]},
                          {"name": "TF Beijing", "team": "red", "units": ["red:1 Fox", "red:T-54-573"]}]}
    return engine.new_game(CAT, sc, "t", cc=CC)


def to_turn3(g):
    """Turns 1 and 2 pass (both teams finish buying), then the turn-3 buy step opens with Blue."""
    end_buying(g)
    engine.umpire_edit(g, CAT, {"what": "turn", "value": 3})
    engine.umpire_edit(g, CAT, {"what": "phase", "value": "buy"})


def test_card_uids_hide_the_other_teams_count():
    """Blue's uids do not depend on how many cards Red bought before them, and the reverse."""
    blue_uids = []
    for red_turn1 in (0, 5):
        g = rich_buy_game()
        buy_n(g, "blue", 3, skip=())
        engine.end_buy(g, CC)
        buy_n(g, "red", red_turn1)
        engine.end_buy(g, CC)
        to_turn3(g)
        buy_n(g, "blue", 3, skip=[c["card"] for c in g["cards"].values()])
        blue_uids.append([u for u, c in g["cards"].items() if c["owner"] == "blue"])
    assert blue_uids[0] == blue_uids[1] == ["c1", "c3", "c5", "c7", "c9", "c11"]
    red_uids = []
    for blue_turn3 in (0, 5):
        g = rich_buy_game()
        engine.end_buy(g, CC)
        engine.end_buy(g, CC)
        to_turn3(g)
        buy_n(g, "blue", blue_turn3)
        engine.end_buy(g, CC)
        buy_n(g, "red", 3)
        red_uids.append([u for u, c in g["cards"].items() if c["owner"] == "red"])
    assert red_uids[0] == red_uids[1] == ["c2", "c4", "c6"]


def test_modifier_ids_hidden_from_players(tmp_path):
    api = api_s1(tmp_path)
    g = api._game
    host_r = next(u["id"] for u in g["units"].values() if u["team"] == "red" and CAT.types[u["type"]]["category"] == "ground")
    host_b = next(u["id"] for u in g["units"].values() if u["team"] == "blue" and CAT.types[u["type"]]["category"] == "ground")
    give(g, "red", "red_ugv", host_r)                                                # persistent modifiers, unrevealed
    give(g, "blue", "ugv", host_b)
    assert len(g["modifiers"]) == 2 and all("id" in m for m in g["modifiers"])
    revealed = give(g, "red", "red_aewc")                    # a played card's modifier, revealed
    acting_red(g)
    use(g, revealed, {}, Rolls())
    commit(g, {}, Rolls(20))                                                         # no Blue response to its detection profile
    assert len(g["modifiers"]) == 3 and g["cards"][revealed]["revealed"] and all("id" in m for m in g["modifiers"])
    assert all("id" in m for m in cards.public_modifiers(g, "all"))
    for viewer in ("blue", "red", None):
        assert all("id" not in m for m in cards.public_modifiers(g, viewer))
        assert all("id" not in m for m in view_as(api, viewer)["modifiers"])
    api.umpire_unlock("1234")
    assert all("id" in m for m in api.game()["data"]["modifiers"])


# ---------------------------------------------------------------- the Red buy step (Api, Situation 5)

def buy_api():
    api = Api(CAT, MemoryStorage(), CC)
    api.new_game("Situation 5")
    return api


def test_red_buy_step():
    api = buy_api()
    api.handoff("blue")
    assert api.action("buy_card", {"card": "pao"})["ok"] and api._game["command_points"] == {"blue": 10, "red": 16}
    r = api.action("end_buy", {})                                                    # 1. Blue is done: the screen passes to Red
    assert r["ok"] and (api._game["phase"], api._game["buy_team"]) == ("buy", "red")
    view = api.game()["data"]
    assert view["screen_team"] == "red" and view["viewer"] is None
    assert [e["text"] for e in r["data"]["events"]] == ["Blue has finished buying", "Turn 1: Red is buying cards"]
    # 2. refusals
    api.handoff("blue")
    assert api.action("buy_card", {"card": "red_uuv_isr"})["error"] == "Hand the screen to Red first"
    api.handoff("red")
    assert api.action("buy_card", {"card": "pao"})["error"] == "Public affairs officer is not a Red card"
    assert api.action("buy_card", {"card": "nope"})["error"].startswith("Unknown card")
    # 3. Red buys within 16 CP
    assert api.action("buy_card", {"card": "red_uuv_isr"})["ok"] and api.action("buy_card", {"card": "red_cap"})["ok"]   # V0.93: Situation 5 has no ground unit for a UGV
    assert api._game["command_points"]["red"] == 16 - 1 - 3
    assert api.action("buy_card", {"card": "red_h20"})["ok"] and api.action("buy_card", {"card": "red_df26"})["ok"] \
        and api._game["command_points"]["red"] == 2
    assert "Not enough command points" in api.action("buy_card", {"card": "red_aewc"})["error"]
    own = api.game()["data"]
    held = {"red_uuv_isr", "red_cap", "red_h20", "red_df26"}
    afford = {i for i in RED_IDS if CC.cards[i]["cost"] <= 2 and i not in held}      # V0.93: the shop hides what 2 CP can't buy
    assert own["command_points"] == {"blue": None, "red": 2} and "shop" in own and set(own["shop"]) == held | afford
    assert own["shop_hidden"] == len(RED_IDS) - len(held | afford)
    assert own["shop"]["red_uuv_isr"] == "in hand" and own["shop"]["red_ugv"] is None and "red_hgv" not in own["shop"]
    blue = api.handoff("blue")["data"]
    text = json.dumps(blue)
    assert blue["command_points"] == {"blue": 10, "red": None} and "shop" not in blue                  # GAME.shop only for the buying team
    assert text.count('"title": "Card bought"') == 1 and "Red bought" not in text           # only Blue's own purchase is in Blue's log
    nobody = json.dumps(api.handoff(None)["data"])
    assert "Card bought" not in nobody and "bought" not in nobody
    for cid in ("red_uuv_isr", "red_cap", "red_h20", "red_df26"):
        assert CC.cards[cid]["name"] not in text and cid not in text
    assert [c["owner"] for c in blue["cards"]] == ["blue"]
    # 4. undo: Red can undo its own buy, Blue can't
    assert api.undo()["error"] == "Hand the screen to Red first"
    api.handoff("red")
    assert api.undo()["ok"] and api._game["command_points"]["red"] == 7 and len(api._game["cards"]) == 4
    api.handoff("red")
    assert api.action("end_buy", {})["error"] == "Attach Unmanned underwater ISR to a unit before you finish buying"   # V0.93
    assert api.action("attach_card", {"card": "c2", "unit": "red:T-54-573"})["ok"]
    api.handoff("red")
    # 5. Red is done: the order phase starts
    assert api.action("end_buy", {})["ok"] and api._game["phase"] == "order" and api._game["buy_team"] is None
    assert api.game()["data"]["screen_team"] is None
    # 6. the same steps on turns 3 and 5, and one copy works for Red ids
    assert api.action("round_order", {"order": [0, 2, 1, 3]})["ok"]
    for turn, again in ((3, "red_uuv_isr"), (5, "red_aewc")):
        engine.umpire_edit(api._game, CAT, {"what": "turn", "value": turn})
        engine.umpire_edit(api._game, CAT, {"what": "phase", "value": "buy"})
        assert (api._game["phase"], api._game["buy_team"]) == ("buy", "blue")
        api.handoff("blue")
        assert api.action("end_buy", {})["ok"] and api._game["buy_team"] == "red"
        assert api.game()["data"]["screen_team"] == "red"
        api.handoff("red")
        api._game["command_points"]["red"] = 20
        if turn == 3:                                                                # held since turn 1: refused with the exact text
            assert api.action("buy_card", {"card": again})["error"] == (
                "Red already holds Unmanned underwater ISR (on T-54-573). A team holds one copy of each card: buy it again once it is used up, destroyed or discarded")
        else:                                                                        # not held: bought
            assert api.action("buy_card", {"card": again})["ok"]
        assert api.action("end_buy", {})["ok"] and api._game["phase"] == "order"
        r = api.action("round_order", {"order": [0, 1, 2, 3]})
        assert r["ok"], r


# ---------------------------------------------------------------- a V0.91 save (one shared uid counter) upgraded by engine.migrate

def v091_save():
    """A game saved by V0.91: Blue holds 3 cards (one attached, one used) whose uids came from ONE shared counter (c1, c2, c3),
    there is no card_seq, and its modifiers lack the V0.92 fields. Built from a current game, then renumbered and stripped."""
    g = rich_buy_game()
    for cid in ("ugv", "pao", "psyop"):
        cards.buy_card(g, CC, "blue", cid)
    old = list(g["cards"])                                                          # V0.92 numbering: c1, c3, c5 (Blue is odd)
    cards.attach_card(g, CAT, CC, old[0], "blue:1 Alpha")                           # the UGV: slots, hp bonus and a persistent modifier
    g["cards"][old[2]]["status"] = "used"
    assert len(g["modifiers"]) == 1
    text = json.dumps(g)
    for new_n, uid in enumerate(old, start=1):                                      # c1 c3 c5 -> c1 c2 c3 (whole-word, so "c3" never hits "c30")
        text = re.sub(rf"\b{uid}\b", f"c{new_n}", text)
    save = json.loads(text)
    for key in ("card_seq", "uid_legacy"):
        save.pop(key, None)
    save["next_card"] = 4
    for m in save["modifiers"]:                                                     # fields V0.91 modifiers did not have
        for key in ("halve", "extend_tags", "extended"):
            m.pop(key, None)
    assert list(save["cards"]) == ["c1", "c2", "c3"] and save["cards"]["c2"]["owner"] == "blue"   # an EVEN uid on a Blue card
    return save


def test_v091_save_migrates_plays_on_and_buys_for_both_teams():
    """No exemption existed for old uids, so S7 failed on c2 (Blue, even). Now migrate marks its baseline and S7 skips only uids below it."""
    save = v091_save()
    bad = check_state(json.loads(json.dumps(engine.migrate(copy.deepcopy(save)))), CAT, CC)
    assert bad == [], bad
    legacy_check = copy.deepcopy(engine.migrate(copy.deepcopy(save)))                # the exemption is narrow: a new uid with the wrong parity still fails
    cards.new_card(legacy_check, CC, "pao", "blue")
    legacy_check["cards"]["c9"]["owner"] = "red"                                     # c9 (2*4+1) is odd, but now claims to be Red's
    assert any("S7 c9 uid parity" in b for b in check_state(legacy_check, CAT, CC))
    legacy_check["uid_legacy"] = 99                                                  # a baseline above next_card is itself refused
    assert any("uid_legacy" in b for b in check_state(legacy_check, CAT, CC))

    api = Api(CAT, MemoryStorage(), CC)
    api._store.games[save["id"]] = json.dumps(save)
    assert api.load_game(save["id"])["ok"]
    g = api._game
    assert g["card_seq"] == {"blue": 4, "red": 4} and g["uid_legacy"] == 4
    baseline = baseline_names(api, CC)

    def step(kind, payload, who):
        api.handoff(who)
        r = api.action(kind, payload)
        assert r["ok"], (kind, payload, r)
        assert_state(api._game, CAT, CC, kind)                                       # every invariant, S7 included
        assert_private(api, baseline, kind)                                          # and no uid_legacy / card_seq / hidden card in any view
        return r

    assert (g["phase"], g["buy_team"]) == ("buy", "blue")
    step("buy_card", {"card": "osint"}, "blue")                                      # Blue goes on buying in the turn-1 buy step
    step("end_buy", {}, "blue")
    assert api._game["buy_team"] == "red"
    step("buy_card", {"card": "red_ugv"}, "red")
    step("attach_card", {"card": list(api._game["cards"])[-1], "unit": "red:1 Fox"}, "red")   # V0.93: attached in its own buy step
    step("end_buy", {}, "red")
    step("round_order", {"order": [0, 1]}, None)
    engine.umpire_edit(api._game, CAT, {"what": "turn", "value": 3})                 # the turn-3 buy step: Blue first, then Red
    engine.umpire_edit(api._game, CAT, {"what": "phase", "value": "buy"})
    step("buy_card", {"card": "civil_affairs"}, "blue")
    step("end_buy", {}, "blue")
    step("buy_card", {"card": "red_cap"}, "red")
    step("end_buy", {}, "red")
    g = api._game
    nums = {u: int(u[1:]) for u in g["cards"]}
    assert {"c1", "c2", "c3"} <= set(nums) and len(set(nums)) == len(nums)           # the legacy cards are untouched, no uid collided
    new = {u: n for u, n in nums.items() if n >= 4}
    assert len(new) == 4 and all(n % 2 == (1 if g["cards"][u]["owner"] == "blue" else 0) for u, n in new.items())
    assert min(new.values()) >= 2 * 4 + 1 and g["next_card"] == max(nums.values()) + 1
    step("round_order", {"order": [0, 1]}, None)
    step("use_card", {"card": "c2"}, "blue")                                         # the legacy Public affairs officer still works after the migration
    assert api._game["cards"]["c2"]["status"] == "spent" and check_state(api._game, CAT, CC) == []
    for viewer in ("blue", "red", None):                                             # the marker is bookkeeping: it never reaches a page
        assert "uid_legacy" not in view_as(api, viewer)


# ---------------------------------------------------------------- the card DATA against the user's notes (not against itself)
# The generic runner above reads every threshold from cards.json, so a wrong number in the file passes it. This table is typed
# from docs/v0.92/requirements.md ("red cards") and compared with the file. Influence is counted from the owner's side: a Red
# "subtract N from the influence meter" is +N in the file, and the engine flips it (test_red_influence_bands pins the direction).
# Keys: cost, attach (categories), types, uses, checks (every d20 gate, sorted), dice [(count, roll)], strikes [(shots, roll)], hp (host bonus),
# slots (starting supply of the attached slots), weapons [(kind, roll)], detect, charges, deltas (modifier deltas), ap (ap_delta deltas),
# net (network_delta deltas), infl (influence_delta deltas), bands (roll_table bands).
ANY_UNIT = ["ada", "ground", "logistics", "rocket", "ship", "sub"]                    # every unit category in units.json: "any own unit"
NOTES = {
    "cap": dict(cost=3, checks=[12], detect=5, uses="unlimited"),                  # notes: "while num_intercepted<2: card still live", no once per turn
    "aewc": dict(cost=4, detect=12, deltas=[3], uses="per_turn"),
    "hq9b": dict(cost=2, attach=["rocket"], hp=2, slots=[4], weapons=[("intercept", 14)], uses=None),
    "hq22": dict(cost=4, attach=["rocket"], hp=2, slots=[4], weapons=[("intercept", 15)], uses=None),
    "hq16b": dict(cost=2, attach=["rocket"], hp=2, slots=[6], weapons=[("intercept", 13)], uses=None),
    "space_satellites": dict(cost=4, checks=[15], detect=5, uses="per_turn"),
    "hab": dict(cost=3, checks=[14], uses="per_turn", net=[], detect=20),             # V0.92 decision 6: the network option is a table instruction, so no network_delta; "enemy can choose to intercept using ADA": always detected
    "ai_sigint": dict(cost=3, checks=[15]),
    "y8q": dict(cost=3, checks=[11, 13], uses="per_turn"),
    "maritime_militia": dict(cost=1, dice=[(4, 11)]),
    "behind_enemy_lines": dict(cost=1, checks=[12], deltas=[2], uses="per_turn"),   # notes: "while used" = stays in play, once per turn (decision 7)
    "humint": dict(cost=2, checks=[14]),
    "ai_planning": dict(cost=3, ap=[1]),
    "intelligized_networks": dict(cost=3, checks=[11], ap=[3]),
    "tactical_uas": dict(cost=1, uses="once", attach=ANY_UNIT),                      # notes: "the host unit", no kind named = any own unit (decision 5)
    "ai_targeting": dict(cost=3, checks=[12], uses="per_turn"),
    "mil_intel": dict(cost=1, checks=[12]),
    "helo_asw": dict(cost=1, attach=["ship"], types=["red_ship2", "red_ship4"], checks=[15], uses="once"),  # "while used" but its own deploy-then-turn-start rule
    "quadcopter": dict(cost=1, attach=["ground"], uses="per_turn", deltas=[4]),
    "uuv_isr": dict(cost=1, attach=["ship", "sub"], uses="per_turn", checks=[15]),
    "ugv": dict(cost=1, attach=["ground"], hp=2, uses=None),
    "heavy_lift": dict(cost=3, detect=15, uses="unlimited"),                        # notes: "persistent", no once per turn
    "mine_clearing": dict(cost=3, dice=[(2, 10)]),
    "patrol_boats": dict(cost=3, strikes=[(4, 14)], charges=4),
    "seaplane": dict(cost=3, uses="per_turn", detect=16),
    "logistics_unmanned": dict(cost=2, attach=["logistics"], uses="unlimited"),     # notes: no once per turn
    "halo": dict(cost=3),
    "active_denial": dict(cost=2, attach=["ground"], uses="unlimited", checks=[13]),  # notes: no once per turn
    "combat_engineers": dict(cost=3, attach=["ground"], dice=[(2, 8)], uses="unlimited"),  # notes: no once per turn
    "sof_sabotage": dict(cost=3, checks=[12]),
    "logistics_resiliency": dict(cost=5, uses="per_turn"),
    "uuv_defense": dict(cost=3, checks=[11], uses="per_turn"),
    "expeditionary_log": dict(cost=5, uses="once", detect=20),                          # "can be targeted by LRS before supply is provided"
    "proxy_forces": dict(cost=5, uses="once"),
    "yj12b": dict(cost=2, attach=["rocket"], hp=2, slots=[4], weapons=[("lrs", 14)], uses=None),
    "hgv": dict(cost=5, strikes=[(4, 18)], uses="once"),
    "h6k_cluster": dict(cost=3, strikes=[(6, 11)], detect=14),
    "df10a": dict(cost=3, attach=["rocket"], hp=2, slots=[4], weapons=[("lrs", 14)], uses=None),
    "df21d": dict(cost=4, strikes=[(4, 16)]),
    "df16": dict(cost=3, strikes=[(4, 15)]),
    "gj11": dict(cost=2, strikes=[(1, 12)], detect=9),
    "h6k_strike": dict(cost=3, strikes=[(4, 14)], detect=14),
    "naval_swarm": dict(cost=2, strikes=[(4, 8)], charges=2),
    "uuv_attack": dict(cost=4, attach=["ship", "sub"], uses="per_turn"),
    "ch7": dict(cost=4, checks=[13], uses="per_turn", deltas=[4], detect=9),
    "maritime_mines": dict(cost=3, checks=[10]),
    "scatterable_mines": dict(cost=2, checks=[9]),
    "torpedo_attack": dict(cost=4, uses="once"),
    "gj2": dict(cost=3, checks=[14], deltas=[4], net=[], detect=16),                # decision 6: "add 1 cube to a tactical network" is a table instruction
    "joint_fires": dict(cost=5),
    "gj1d": dict(cost=2, checks=[12], strikes=[(1, 12)], detect=17),
    "h20": dict(cost=5, strikes=[(6, 15)], detect=6),
    "yj18": dict(cost=1, attach=["rocket"], hp=2, slots=[4], weapons=[("lrs", 13)], uses=None),
    "ch901": dict(cost=2, strikes=[(8, 12)], charges=8),
    "df26": dict(cost=5, strikes=[(6, 16)]),
    "z10": dict(cost=3, strikes=[(2, 11)], detect=15, uses="per_turn"),
    "disinformation": dict(cost=3, bands=[[5, 3], [11, 2], [12, 0], [16, -1], [20, -4]]),
    "tactical_cyber_attack": dict(cost=2, checks=[14]),
    "cut_the_link": dict(cost=3, checks=[13]),
    "offensive_cyber": dict(cost=4, checks=[13], uses="once"),
    "defensive_cyber": dict(cost=4, checks=[12], net=[-4]),
    "ems_defense": dict(cost=3, checks=[12], net=[-2]),
    "ems_jamming": dict(cost=2, checks=[14], ap=[-2, -1]),
    "blindspot": dict(cost=3, checks=[14]),
    "gps_spoofing": dict(cost=3, checks=[11], deltas=[-7]),
    "attack_on_c2": dict(cost=2, checks=[11]),
    "tactical_cyber_defense": dict(cost=2, checks=[11], net=[-2]),
    "strong_arm": dict(cost=4, checks=[14], infl=[2]),
    "cyber_exploit": dict(cost=5, checks=[14], deltas=[4]),
    "coord_degradation": dict(cost=4, bands=[[2, 4], [7, 3], [11, 2], [20, 0]]),
    "self_healing_network": dict(cost=4, checks=[12], uses="per_turn"),
    "deep_fakes": dict(cost=4, bands=[[6, 4], [13, 2], [15, 0], [17, -1], [20, -4]]),
    "false_death": dict(cost=4, uses="per_turn", bands=[[6, 3], [12, 2], [15, 0], [18, -1], [20, -4]]),
    "breaking_link16": dict(cost=4, checks=[13]),
    "counter_narratives": dict(cost=3, uses="per_turn", bands=[[3, 3], [10, 2], [12, 0], [16, -1], [20, -4]]),
    "censorship": dict(cost=3, checks=[15]),
    "big_brother": dict(cost=4, dice=[(4, 12)]),
    "social_media": dict(cost=1, dice=[(5, 8)]),
    "signal_management": dict(cost=3, uses="per_turn"),
    "logistics_attack": dict(cost=3, checks=[12]),
    "pla_ssf": dict(cost=5, checks=[14], net=[1, -2]),
    "j16": dict(cost=3, checks=[13], deltas=[-9], detect=11),
    "coord_deception": dict(cost=2, checks=[15]),
}


def card_numbers(defn) -> dict:
    """Every number of a card that the notes state, read out of the data the way NOTES spells it."""
    effs = list(cards._walk(defn["effects"])) + list(cards._walk(defn["on_turn_start"] or []))
    bonus = [e for x in defn["on_attach"] for e in [x] if x["type"] == "attach_bonus"]
    gates = ([defn["check"]] if defn["check"] else []) + [e["check"] for e in effs if e.get("check") and e["type"] != "dice"]
    return dict(
        cost=defn["cost"], uses=defn["uses"], attach=defn["attach"]["categories"] if defn["attach"] else None,
        types=defn["attach"].get("types") if defn["attach"] else None, checks=sorted(gates),
        dice=[(e["count"], e["roll"]) for e in effs if e["type"] == "dice"], strikes=[(e["shots"], e["roll"]) for e in effs if e["type"] == "card_strike"],
        hp=sum(b.get("hp", 0) for b in bonus), slots=[s["start"] for b in bonus for s in b.get("slots", [])],
        weapons=[(w["kind"], w["roll"]) for b in bonus for w in b.get("weapons", [])],
        detect=defn["detection"]["detect"] if defn["detection"] else None, charges=defn["charges"],
        deltas=[e["delta"] for e in effs if e["type"] == "modifier" and e["delta"]], ap=[e["delta"] for e in effs if e["type"] == "ap_delta"],
        net=[e["delta"] for e in effs if e["type"] == "network_delta"], infl=[e["delta"] for e in effs if e["type"] == "influence_delta"],
        bands=next((e["bands"] for e in effs if e["type"] == "roll_table"), None))


def test_red_card_numbers_match_the_notes():
    assert set(NOTES) == {i[len("red_"):] for i in RED_IDS}, "NOTES must list exactly the 83 Red cards"
    wrong = []
    for short, want in NOTES.items():
        got = card_numbers(CC.cards[rid(short)])
        for key, value in want.items():
            if got[key] != value:
                wrong.append(f"{short}.{key}: notes say {value!r}, cards.json has {got[key]!r}")
        if "detect" not in want and got["detect"] is not None:                       # a profile the notes never mention would be an invented rule
            wrong.append(f"{short}.detect: the notes give none, cards.json has {got['detect']!r}")
    assert not wrong, "\n".join(wrong)
    # the shapes the table can't say in one number
    d = CC.cards
    assert d["red_helo_asw"]["attach"]["types"] == ["red_ship2", "red_ship4"]
    assert all(CAT.types[t]["label"].endswith("DDG)") for t in d["red_helo_asw"]["attach"]["types"])         # "use on a DDG"
    assert (d["red_patrol_boats"]["effects"][0]["targets"]["categories"], d["red_naval_swarm"]["effects"][0]["targets"]["categories"]) == (["ship", "sub"],) * 2
    assert d["red_hgv"]["effects"][0]["bmd_penalty"] == 8 and all(d[f"red_{k}"]["effects"][0]["ballistic"] for k in ("df21d", "df16", "df26"))
    assert d["red_proxy_forces"]["effects"][0]["count"] == 4 and CAT.types["red_proxy"]["hp"] == 1 and CAT.types["red_proxy"]["weapons"][0]["supply"] is None
    assert CAT.types["red_sof"]["hp"] == 1 and CAT.types["red_sof"]["weapons"][0]["roll"] == 5 and CAT.types["red_sof"]["fixed_return_fire"] == 2
    assert d["red_offensive_cyber"]["extra_ap"] == 1 and d["red_z10"]["requires"]["confirm"] == "A FARP is on the map"
    assert d["red_expeditionary_log"]["effects"][0]["each"] == 8 and d["red_heavy_lift"]["effects"][0]["total"] == 4
    assert d["red_logistics_resiliency"]["effects"][0]["options"][1]["effects"][0]["shield_check"] == 12
    assert d["red_uuv_attack"]["effects"][0]["roll"] == 12 and d["red_uuv_attack"]["effects"][0]["asw_detect"] == 14 and d["red_uuv_attack"]["effects"][0]["attacks"] == 2
    # V-BAT (Blue): the notes' sentence, and no detection profile
    assert d["vbat"]["effects"][0]["text"] == "Reveal any enemy unit in a hex that this ISR marker passes over." and d["vbat"]["cost"] == 1
    assert d["vbat"]["detection"] is None


# ---------------------------------------------------------------- Red cards the generic runner could not check (no gate, no strike, no dice)
# test_every_red_card_every_branch asserts nothing for these 7 (it only reached assert_state), so a wrong number in the engine for
# any of them used to pass. Each row below pins the edge the notes give.

def test_red_cards_without_a_gate():
    # UUV attack: torpedo on 1-12; an ASW-capable target first searches for the UUV on 1-14, then sinks it on 1-10
    host = "red:T-55-102"
    atk = {"attacks": [{"target": "blue:DDG-56", "distance": 1}]}
    for rolls, destroyed, hp in (((15, 12), False, 1), ((15, 13), False, 2), ((14, 10), True, 2), ((14, 11, 12), False, 1), ((14, 11, 13), False, 2)):
        g = red_game()
        uid = give(g, "red", "red_uuv_attack", host)
        use(g, uid, atk, Dice(*rolls))
        assert (g["cards"][uid]["status"] == "destroyed") is destroyed and g["units"]["blue:DDG-56"]["hp"] == hp, rolls
    # Signal management (reaction, free): both teams roll, Red wins only on a strictly higher roll; once per turn
    for rolls, red_wins in (((12, 11), True), ((11, 11), False), ((5, 6), False)):
        g = red_game()
        uid = give(g, "red", "red_signal_management")
        ap = tf_ap(g)
        ev = use(g, uid, {}, Dice(*rolls))
        assert f"Red rolled {rolls[0]}, Blue rolled {rolls[1]}: {'Red' if red_wins else 'Blue'} wins" in blob(ev) and tf_ap(g) == ap
        assert ("stay concealed" in blob(ev)) is red_wins
    with pytest.raises(RuleError, match="already used this turn"):
        use(g, uid, {}, Dice(1, 1))
    # Logistics resiliency: +2 to ONE logistics unit; the shield cancels a card attack on 1-12 and the card is discarded either way
    g = red_game()
    g["units"]["red:1 Lima"]["supply"]["s1"] = 3
    uid = give(g, "red", "red_logistics_resiliency")
    use(g, uid, {"option": 0, "supply": [{"unit": "red:1 Lima", "slot": "s1", "amount": 2}]})
    assert g["units"]["red:1 Lima"]["supply"]["s1"] == 5
    with pytest.raises(RuleError, match="only works on logistics units"):
        use(g, give(g, "red", "red_logistics_resiliency"), {"option": 0, "supply": [{"unit": "red:1 Fox", "slot": "s1", "amount": 2}]})
    with pytest.raises(RuleError, match="at most 2"):
        use(g, give(g, "red", "red_logistics_resiliency"), {"option": 0, "supply": [{"unit": "red:1 Lima", "slot": "s1", "amount": 3}]})
    for shield_roll, nullified in ((12, False), (13, True)):
        g = red_game()
        log = give(g, "red", "red_expeditionary_log")
        reveal(g, log)
        lr = give(g, "red", "red_logistics_resiliency")
        use(g, lr, {"option": 1})
        engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})
        cc = catalog_plus(card_data(id="xnull", name="Saboteur", effects=[{"type": "nullify", "tags": ["logistics"], "count": 1}]))
        use(g, give(g, "blue", "xnull", cc=cc), {"cards": [log]}, Dice(shield_roll), cc=cc)
        assert (g["cards"][log]["nullified_until"] == "permanent") is nullified and g["cards"][lr]["status"] == "discarded", shield_roll
    # Logistics unmanned: resupplies 2 units out of the HOST's own supply
    g = red_game()
    for n in ("1 Fox", "2 Fox", "3 Fox"):
        g["units"][f"red:{n}"]["supply"]["s1"] = 0
    uid = give(g, "red", "red_logistics_unmanned", "red:1 Lima")
    start = g["units"]["red:1 Lima"]["supply"]["s1"]
    use(g, uid, {"supply": [{"unit": "red:1 Fox", "slot": "s1", "amount": 2}, {"unit": "red:2 Fox", "slot": "s1", "amount": 3}]})
    assert g["units"]["red:1 Lima"]["supply"]["s1"] == start - 5 and g["units"]["red:2 Fox"]["supply"]["s1"] == 3
    with pytest.raises(RuleError, match="1 to 2 unit"):
        use(g, give(g, "red", "red_logistics_unmanned", "red:1 Lima"),
            {"supply": [{"unit": f"red:{n} Fox", "slot": "s1", "amount": 1} for n in ("1", "2", "3")]})
    # Quadcopter (a ground unit): +4 to the assault and LRS values against the units selected, this turn only
    g = red_game()
    host = "red:1 Fox"
    uid = give(g, "red", "red_quadcopter", host)
    use(g, uid, {}, Rolls())
    cards.commit_select(g, CAT, CC, ["blue:1 Alpha"], Rolls())
    assert [m["delta"] for m in g["modifiers"] if m["source"] == uid] == [4] and sorted(g["modifiers"][-1]["kinds"]) == ["close", "lrs"]
    assert rt(g, "red:1:1 Echo", "lrs", "blue:1 Alpha") == "≤10 (base 6, Quadcopter drone +4)"
    assert "+4" not in rt(g, "red:1:1 Echo", "lrs", "blue:1:1 Charlie")                       # only against the selected unit
    with pytest.raises(RuleError, match="must be attached"):
        use(g, give(g, "red", "red_quadcopter"), {}, Rolls())
    # Torpedo attack: 2 torpedo attacks from one of Red's submarines, once
    g = red_game()
    uid = give(g, "red", "red_torpedo_attack")
    two = [{"target": "blue:DDG-56", "distance": 1}, {"target": "blue:DDGX-101", "distance": 2}]
    with pytest.raises(RuleError, match="Give 1 to 2 torpedo attack"):
        use(g, uid, {"sub": "red:Sui-1", "attacks": two + two[:1]}, Rolls())
    with pytest.raises(RuleError, match="out of torpedo range"):
        use(g, uid, {"sub": "red:Sui-1", "attacks": [{"target": "blue:DDG-56", "distance": 3}]}, Rolls())
    ev = use(g, uid, {"sub": "red:Sui-1", "attacks": two}, Rolls(then=20))
    assert blob(ev).count("is ASW-capable and searches first") == 2 and g["cards"][uid]["status"] == "spent"
    # Tactical UAS prints the notes' sentence as a table instruction (one ISR marker, 3 hexes a turn, radius 6, reveals what it flies over)
    g = red_game()
    uid, ev = red_play(g, "tactical_uas", host=Build(g).host_for(CC.cards["red_tactical_uas"], "red"))        # it needs a host now (decision 5)
    assert "3 hexes per turn within 6 hexes of the host and reveals any enemy unit it flies over" in blob(ev)
    COVERED.update({"red_uuv_attack", "red_signal_management", "red_logistics_resiliency", "red_logistics_unmanned", "red_quadcopter",
                    "red_torpedo_attack", "red_tactical_uas"})


def test_tactical_uas_attaches_to_any_own_unit():
    """V0.92 decision 5: the notes say "the host unit" but name no kind, so Tactical UAS attaches to any own unit, and keeps its single use."""
    d = CC.cards["red_tactical_uas"]
    assert d["attach"]["categories"] == ANY_UNIT and (d["kind"], d["uses"]) == ("temporary", "once")
    assert CC.form_spec(d)["needs_attach"]                                           # the page offers the attach picker
    g = red_game()
    uid = give(g, "red", "red_tactical_uas")
    with pytest.raises(RuleError, match="must be attached to a unit first"):
        use(g, uid, {}, Rolls())                                                     # not usable while it is in the hand
    with pytest.raises(RuleError, match="is not one of Red's units"):
        cards.attach_card(g, CAT, CC, uid, "blue:1 Alpha")                           # own units only
    tf = g["task_forces"][g["active_tf"]]
    kinds = set()
    for unit in tf["units"]:                                                         # every unit of the acting task force is a legal host, whatever its category
        if not engine.is_alive(g["units"][unit]):
            continue
        spare = give(g, "red", "red_tactical_uas")
        cards.attach_card(g, CAT, CC, spare, unit)
        assert g["cards"][spare]["host"] == unit
        kinds.add(engine.unit_type(CAT, g["units"][unit])["category"])
    assert len(kinds) >= 3, kinds                                                    # the test game has several categories in the acting task force
    cards.attach_card(g, CAT, CC, uid, tf["units"][0])
    ev = use(g, uid, {}, Rolls())                                                    # once attached it is used like before: one table instruction
    assert "3 hexes per turn within 6 hexes of the host" in blob(ev) and g["cards"][uid]["status"] == "spent"
    with pytest.raises(RuleError, match="is spent"):
        use(g, uid, {}, Rolls())                                                     # the use is kept: a single one
    # the schema: {any: true} expands to every unit category; a typo is still an error
    ok = CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(attach={"any": True})]})
    assert ok.cards["x"]["attach"]["categories"] == ANY_UNIT
    with pytest.raises(ValueError, match="attach"):
        CardCatalog(unit_cat=CAT, data={"version": 1, "cards": [card_data(attach={"anything": True})]})


def test_red_hab_and_gj2_leave_both_networks_unchanged():
    """V0.92 decision 6: the network options of the Red High altitude balloons and GJ-2 are table instructions (the Blue HAB is in
    test_cards_stage4). The data has no network_delta, the label and text match, and neither network moves when the option fires."""
    want = {"red_hab": (1, "Remove 1 cube from a tactical network", 14), "red_gj2": (1, "Add 1 cube to a tactical network", 14)}
    for cid, (opt, label, gate) in want.items():
        d = CC.cards[cid]
        assert not any(e["type"] == "network_delta" for e in cards._walk(d["effects"])), cid
        assert CC.form_spec(d)["options"][opt]["label"] == label and label.lower() in d["text"].lower(), cid
        for start in ({"blue": 0, "red": 0}, {"blue": 3, "red": 2}):
            g = red_game()
            g["network"] = dict(start)
            prof = cards.effective_detection(d, opt)
            uid, ev = red_play(g, cid, {"option": opt}, rolls=[prof["detect"], 20, gate],                  # detected, then the intercept misses, then the check passes
                               defense=defense_for(prof))
            assert f"TABLE: {label}." in blob(ev), (cid, blob(ev))                    # the players are told to do it on the table
            assert g["network"] == start, (cid, start)                               # and the engine changed neither network


# ---------------------------------------------------------------- Undo through the Api restores what the new mechanics change

@pytest.mark.parametrize("short", ["breaking_link16", "censorship", "logistics_attack", "joint_fires", "ai_planning", "proxy_forces", "halo",
                                   "disinformation", "ems_jamming", "offensive_cyber"])
def test_undo_restores_what_the_new_mechanics_change(short, monkeypatch):
    """One Api use of each card (every die is a 1, so every check passes), then Undo: the whole state is exactly what it was.
    Covers halve + extend flags, the influence / resupply blocks, joint_fires, AP to the other task force, spawned units and uids."""
    monkeypatch.setattr(engine, "_system_rng", Const(1))
    api = Api(CAT, MemoryStorage(), CC)
    api.new_game("Situation 1")
    while api._game["phase"] == "buy":
        api.handoff(api._game["buy_team"])
        assert api.action("end_buy", {})["ok"]
    assert api.action("round_order", {"order": [3, 0, 2, 1]})["ok"]              # teams alternate: Red TF Shanghai acts first, Red TF Beijing is its other task force
    g = api._game
    uid = give(g, "red", rid(short))
    choice = {"option": 1} if short == "ems_jamming" else {}
    before = canon(g)
    api.handoff("red")
    r = api.action("use_card", {"card": uid, **choice})
    assert r["ok"], r
    assert canon(api._game) != before                                              # it changed something (otherwise undo proves nothing)
    api.handoff("red")
    assert api.undo()["ok"]
    assert canon(api._game) == before, short
    assert_state(api._game, CAT, CC, short)


def test_every_red_card_covered():
    """MUST stay the last test of the file (it reads what the others recorded). A card is covered only by a test that asserted an
    edge of it: the generic runner adds a card only if it checked a gate, a detection, a strike, a dice count or a roll table."""
    missing = sorted(set(RED_IDS) - COVERED)
    assert not missing, missing
