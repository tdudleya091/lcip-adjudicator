# LCIP Adjudicator V0.91, stage 5 spec: pair tests, pair sweep, random-game simulator

Written by the project-management agent. The binding user decisions are in `docs/v0.91/decisions.md`. This spec cites a decision only where that file contains it. Everything else is either the design already in the code (stages 1 to 4 are done) or a proposed default. The proposed defaults are collected under "Open questions" at the end.

## Overview
Stage 5 adds tests only. The engine changes only where these tests find a real bug (section 5).

| File | Contents |
|---|---|
| `tests/invariants.py` (new) | State, privacy, undo and refusal invariants shared by both new test files, plus a memory storage and rng helpers |
| `tests/test_card_pairs.py` (new) | (a) the 22 interacting-pair groups from stage-4 spec section 9, as scripted tests with exact numbers; (b) a generated sweep over every ordered pair of the 91 cards |
| `tests/test_simulation.py` (new) | Seeded random games through `Api`, the same path the UI uses, on all 6 preset situations |
| `README.md` | A "Testing" section (section 6) |
| `docs/v0.91/stage5-report.md` (new) | The engineer's report (section 5) |

Binding decisions used here:
- **Testing:** "every card on every dice branch, every interacting pair of cards, and thousands of random simulated games checking invariants. (Testing every subset of cards is impossible.)"
- **Cards are Blue only.** Red copies exist only through the umpire `card_add` edit, as the stage-4 tests already do. The simulator gives Red cards only in its setup (section 4.2).
- **#2:** GPI cancels the −8 hypersonic BMD penalty.
- **#4:** influence runs from −10 to +10.
- **#5:** AP costs.
- **#7:** a natural 1 always succeeds.
- **#8:** cards can be destroyed, and die with their host.
- **Card visibility:** Red sees Blue's cards only after they are played.
- **Buying:** only at turns 1, 3 and 5.
- **No Git or GitHub actions** until Thomas says so. The engineer runs no git commands.

**No new dependencies.** Use only pytest and the standard library: no hypothesis, no pytest-xdist.

---

## 1. `tests/invariants.py`

All helpers are plain functions. Each `check_*` returns a list of violation strings (empty means OK), so that one failure message shows every broken rule. Each `assert_*` wraps a `check_*` and adds `where`, the context string (seed, pair, step).

### 1.1 Helpers
| Name | Behaviour |
|---|---|
| `canon(g) -> str` | `json.dumps(g, sort_keys=True)` of the state without `"saved"`. Used for every equality check: faster than a deepcopy compare, and it also shows a state that isn't plain JSON. |
| `MemoryStorage(Storage)` | Overrides `__init__`: it loads the presets from `resource_dir()/data/scenarios.json` into a dict and creates no folders. `get_scenario` returns a deepcopy. `save_game` stores `json.dumps(g)` and counts the calls in `self.saves`. `load_game` returns `json.loads`. The PIN methods keep a plain string, so there is no PBKDF2 (200,000 rounds would dominate the runtime). The simulator never writes to disk. |
| `raw(api, name, *args)` | `getattr(Api, name).__wrapped__(api, *args)`: the endpoint without the `_endpoint` wrapper. A `RuleError` propagates as a refusal. Any other exception, including a bare `ValueError` or `KeyError` that `_endpoint` would have turned into an error message, fails the test. That makes it a bug, not a refusal. |
| `view_as(api, viewer) -> dict` | Saves `api._viewer` and `api._umpire`, sets the viewer (`"blue"`, `"red"`, `None`) with umpire off, returns `api._view()`, then restores both. It doesn't change the game or the Api's state. |
| `CountingRng(seed)` | A `random.Random` subclass that counts `randint` calls in `.calls`. |
| `NoSystemRng` | Its `randint` fails with "engine used the system rng: an rng was not passed through". The pair sweep installs it as `engine._system_rng` (section 3.4). |
| `seed_of(*parts) -> int` | `zlib.crc32("|".join(map(str, parts)).encode())`. Never use `hash()`, because string hashes change from run to run. |

### 1.2 `check_state(g, cat, cc)`: the state invariants
The first nine rows are the stage-4 section 9 list. The rest are structural rules that the code already promises in its docstrings.

| Id | Rule |
|---|---|
| S1 | Every unit: `hp` is an int and `0 ≤ hp ≤ engine.max_hp(cat, u)`. |
| S2 | Every supply value is an int ≥ 0. The supply keys are exactly the type's slot keys plus the keys in `u["card_slots"]`, so no slot of a gone card is left behind. |
| S3 | `network[t]` is an int ≥ 0 for both teams. |
| S4 | `-10 ≤ influence ≤ 10`. At ±10, `winner` is the matching team and `win_reason == "influence"` (decision #4). |
| S5 | AP: in `per_tf` mode every `tf["ap"] ≥ 0`; in `team` mode both pool values are ≥ 0; in `off` mode every AP value is 0. There is no upper bound, because Joint Fires adds AP. |
| S6 | `command_points[t] ≥ 0`. |
| S7 | Every card's `status` is in `{"ready","used","spent","destroyed","discarded"}`. Its `card` id is in `cc.cards`, its `owner` is `blue`/`red`, `hp ≥ 0`, `uid` equals its key and its number is below `next_card`, and `nullified_until` is `None`, `"permanent"` or an int. |
| S8 | Every modifier's `source` exists in `g["cards"]` and is **not** destroyed or discarded (`_drop_modifiers` runs on both). Modifier ids are unique and below `next_modifier`. `uses_left` is `None` or ≥ 0. A **block** modifier never has `uses_left == 0`, because `_use_up` removes it. `until_turn` is `None` or ≥ `turn` (expired modifiers are dropped at turn start). Every id in `units`, `against` and `against_cards` exists. |
| S9 | `interceptor` is `None`, or has `left ≥ 0` and `until_turn ≥ turn`. |
| S10 | A card with a host: the host exists and is on the owner's team. If the card is not destroyed or discarded, the host is alive (decision #8; `sweep` runs after every action). |
| S11 | Host bookkeeping matches its cards: `u["hp_bonus"]` = the sum of `cards._hp_bonus` over attached cards that are not destroyed or discarded. Every `card_slots` and `card_weapons` entry names such a card. |
| S12 | `charges` is `None` or ≥ 0, and a card whose defn has charges, with `charges == 0`, is not `ready`. |
| S13 | `pending` is `None`, or `kind` is in `engine.PENDING_NAMES` and every unit, card and shooter id it names exists. For `card_select`, attacker == defender == the card's owner. For the other kinds, attacker != defender. |
| S14 | Task forces: every unit id is listed in at most one task force and exists in `units`. Every spawned unit (`spawned_by`) is listed in a task force. `0 ≤ active_tf < len`. `phase` is one of buy, order, engage, resupply. During `buy`, `turn` is in `engine.BUY_TURNS` (decision: buying) and `buy_team` is set. |
| S15 | `json.loads(json.dumps(g)) == g`: plain JSON only, so a save loads back identical. |

### 1.3 `check_privacy(g, view, viewer, cc, baseline)`: the privacy invariants
- Run it for `viewer in ("red", "blue", None)` after every action, skipping it once `g["winner"]` is set (the view is then "all" by design).
- "Other" means the team that isn't the viewer. With `viewer None`, both teams count as other.
- `baseline` = the lowercase card names that already occur in that situation's view with no cards held (unit and weapon labels). Build it once per situation.

| Id | Rule |
|---|---|
| P1 | `view["command_points"][other]` is `None` for each other team. |
| P2 | For every card of the other team with `revealed == False`, neither `'"cN"'` nor `'"cN.'` (a slot key) appears in `json.dumps(view)`. |
| P3 | Hidden names. Take each card id held only unrevealed by the other team. Skip it if a copy of that id is visible to the viewer (its own, or revealed). Skip it if its name is in `baseline`. Otherwise its name must not match `\b<name>\b` (case-insensitive) anywhere in the view. This is the stage-4 `test_no_secrets_all_91_cards` rule, made safe for revealed copies. |
| P4 | Private events. Collect every event in `g["log"]` with `team == other` whose `text` differs from its `public` text and from every team-less event text. None of those texts appears in the view. This covers CP totals ("bought X for 4 CP (8 left)"), drain amounts and attachments. |
| P5 | The keys `card_slots`, `card_weapons`, `hp_bonus`, `next_card`, `next_modifier`, `scheduled` and `log`-raw fields never appear at the top level or in a unit. `interceptor` appears only on cards whose owner is the viewer. |
| P6 | For every unit of the other team: `supply is None`, and no weapon has a `left` key. `max_hp` = type HP + the bonus of its **revealed** attached cards that are not destroyed or discarded. `attached` lists only revealed cards. Every weapon or supply with a `card` key names a revealed card. |
| P7 | `view["modifiers"]`: each source is the viewer's own card or a revealed card. For a non-owner, `against_cards` holds only revealed uids. |
| P8 | `view["pending"]`. For `card_select`, a viewer that isn't the owner sees exactly the keys `{kind, attacker, defender}`. For lrs, close and card, the defender sees no `attacks`, `attackers` or `payload` key. A `None` viewer sees only the head keys. |

`assert_private(api, baseline, where)` runs P1 to P8 for the three viewers, using `view_as`.

### 1.4 Refusal and undo helpers
- `refused_cleanly(before_canon, g, where)`: `canon(g) == before_canon`.
- At the Api level: `api_refusal_clean(api, before)`. `before = (canon(api._game), len(api._undo), api._viewer, api._store.saves)`, and all four must be unchanged after a refused action.

---

## 2. Scripted pair tests (`tests/test_card_pairs.py`, part A)

- Import the helpers from `tests.test_cards_stage4`: `big_game4`, `give`, `use`, `commit`, `run`, `acting_red`, `next_turn`, `advance_rng`, `reveal`, `hit`, `DET`, `KILO`, `Dice`, `blob`, `CC`, `CAT`.
- Add two helpers:
  - `rich()` = `big_game4(ap={"mode": "per_tf", "per_turn": 20})`, so AP never interferes;
  - `blue_acts(g)` = `engine.umpire_edit(g, CAT, {"what": "active_tf", "value": 0})`.
- Each test ends with `assert_state(g, CAT, CC)`.
- Dice follow the stage-4 order: detection (detect, intercept), card-level check, effect or choice check, effect dice, random picks, shield.

**The expected numbers below come from `data/cards.json` and the unit data.** The PM checked the marked (✓) ones against the current engine. If a number disagrees with the engine, don't edit the number to make the test pass. Decide which one is right from the card data and decisions.md, then follow section 5.

| # | Test | Setup → dice | Expected |
|---|---|---|---|
| 1 | `test_pair_01_lrs_stacking` | `rich()`. ANGLICO on 1 Alpha, units [1 Fox]. Quadcopter on 2 Alpha → select [1 Fox, T-76-201]. MUX opt 0 (pending, commit Dice(15)) → select [1 Fox, T-76-201]. Behind enemy lines Dice(14) → [1 Fox]. MDTF opt 0 Dice(13). Valkyrie opt 0. | ✓ 1:1 Charlie lrs1 at 1 Fox: "≤29 (base 12, ANGLICO +3, Quadcopter drone +4, MUX +4, Behind enemy lines +2, Multi-domain task force +4)". ✓ At 2 Fox: "≤16 (base 12, Multi-domain task force +4)". ✓ CAP opt 2 at T-76-201, commit Dice(12, 20, 20): "≤29 (base 13, Quadcopter drone +4, MUX +4, Multi-domain task force +4, Valkyrie +4)". B-2 at 1 Fox: 32 with no Valkyrie part. ✓ `network.blue = 4`: Charlie "≤22 (base 12, network −7, …)". Next turn: Charlie at 1 Fox is ≤12. |
| 1b | same | GPS spoofing opt 1, units [1:1 Echo, T-76-201], Dice(11). Then `acting_red`, and Echo fires its LRS at 1 Alpha. | ✓ "≤-1 (base 6, GPS spoofing −7) (natural 1 only)": Dice(2) misses, Dice(1) hits (decision #7). ✓ `network.red = 2` → "≤-5 (base 6, network −4, GPS spoofing −7)". |
| 2 | `test_pair_02_intercept_stacking` | `rich()`. PATRIOT on 1:1 Delta, GPI on DDG-56, GATOR on Delta (used), MDTF opt 1 Dice(13), `network.blue = 2`. | ✓ Delta ada_long: plain "≤17 (base 13, network −4, GATOR radar +4, Multi-domain task force +4)"; with `{"bmd_penalty": 8, "ballistic": True}`: "≤9 (… BMD −8)". ✓ PATRIOT: plain ≤18; hypersonic "≤8 (… PATRIOT BMD −2, BMD −8)". ✓ DDG-56 aegis and intercept: "≤14 (base 14, network −4, Multi-domain task force +4, Glide phase interceptor ignores BMD)" (decision #2). ✓ THAAD alone on Delta: "≤6 (base 14, BMD −8)", Delta max HP 3. Then a Red LRHW (4 shots) at DDG-56 with an aegis intercept: the event text contains "ignores BMD". |
| 3 | `test_pair_03_aewc` | AEW&C used (pending, commit `{}` Dice()). | F-22 opt 0 on a revealed Red b52: Dice(15) nullifies, Dice(16) "rolled 16 > 15". CAP opt 0 (pending) commit Dice(15) nullifies. F-22 opt 1 arming check stays 12: Dice(13) doesn't arm, Dice(12) arms. A Red T-55-102 unit LRS at DDG-56 with `{card: f22, attempts: 1}` gives Dice(5, 15) "INTERCEPTED" and the rating text "≤15 (base 12, Airborne early warning and control +3)". Valkyrie opt 1 (not a fighter) commit Dice(10) lands, Dice(11) fails. |
| 4 | `test_pair_04_valkyrie_fighter_bonus` | Valkyrie **payload option 0** (the "LRS +4" option; stage 4 numbers this group's options from 1). | CAP opt 2 at T-76-201 ×2, commit Dice(12, 17, 18): "≤17 (base 13, Valkyrie +4)", T-76-201 HP 2 → 1. B-2 and B-52 at 1 Fox: "hits on ≤15" and no "Valkyrie" in the text. |
| 5 | `test_pair_05_cyber_exploit` | Cyber exploit Dice(14) first; one new game per row. | ✓ GPS spoofing passes at 15 (16 fails). ✓ Attack on C2 opt 1 at 15. ✓ Tactical cyber attack at 16. ✓ Tactical cyber defense opt 1 at 14. ✓ Unmanned hacking Dice(17, 18, 20, 20): "vs ≤17: 1 success". ✓ Offensive cyber at 17. MDTF (tag cyber) at 17. ✓ EMS defense opt 1 stays 12: Dice(13) "rolled 13 > 12". Attacking AI (ai) stays 12. Next turn GPS is back to 11. |
| 6 | `test_pair_06_nullify_vs_shield` | Blue Logistics resiliency opt 1 armed, then `acting_red`. | ✓ Red F-22 opt 0 on revealed Heavy lift, Dice(12, 12): blocked, LR discarded. ✓ Dice(12, 13): Heavy lift nullified permanently, LR discarded. Red Valkyrie opt 1 on revealed Seaplane: commit Dice(10, 12) blocked. Red Unmanned hacking, cards [Logistics unmanned on Lima]: Dice(13, 20, 20, 20, 12) blocked. ✓ Red NGAD on LR itself: commit Dice(14, 20, 20, 20, 12) blocked and LR discarded; Dice(…, 13): LR discarded (Open question 2 decides the nullify line). Red NGAD on Host nation logistics and on Expeditionary logistics: shield rolls 12/13. ✓ Red Cut the link Dice(12, 1, 12) on a hand of [Heavy lift, LR used]: blocked. Red NGAD on a Blue PAO (not logistics): no shield roll, PAO nullified, LR still armed. |
| 7 | `test_pair_07_ea18_cap_b_stack` | Revealed Blue B-2. EA-18 (commit Dice(14)), CAP opt 1 `own_card` = B-2 (commit Dice(12)), then `acting_red`. A Red F-22 opt 0 targets [B-2]. | ✓ Check 12 − 9 = 3, target 3 − 8 = −5 (−17 in total). Dice(4) → "rolled 4 > 3, no effect". Dice(3) and Dice(2) → "B-2 bomber resists: rolled 3 > -5" (and 2). Dice(1) → nullified permanently (decision #7). |
| 8 | `test_pair_08_ngad_resist_with_red_exploit` | Blue NGAD in hand. Red Cyber exploit Dice(14), then Red Unmanned hacking. | ✓ Dice(10, 20, 20, 20, 1) → NGAD nullified (17 − 7 = 10). ✓ Dice(11, …) → "NGAD resists: no die of 11, 20, 20, 20 makes ≤10". Without Cyber exploit: 6 lands, 7 resists. |
| 9 | `test_pair_09_mdtf` | MDTF opt 0 used Dice(13), then `acting_red`. | ✓ Red Tactical cyber defense opt 0 `cards=[mdtf]` Dice(10) → "nullified until turn 2" (the 1-turn cap); next turn Blue can use MDTF again. ✓ Red MEF opt 0 Dice(12): same. ✓ Red Defensive cyber opt 0 and Attacking AI opt 0 naming MDTF are refused: "Pick only revealed enemy cards that can be nullified". ✓ The MDTF LRS +4 modifier stays after the nullify (Open question 1). ✓ Red Coordinated degradation Dice(5) → Blue network 0 → 3 → MDTF refused "needs the tactical network at 1 cube(s) or fewer". ✓ EMS defense opt 1 Dice(12) → 1 → MDTF usable. The same recovery, one game each: Network resiliency opt 2 Dice(11) → 1; Tactical cyber defense opt 1 Dice(10) → 1; Defensive cyber opt 1 Dice(12) → 0 (floored). |
| 10 | `test_pair_10_self_healing_network` | SHN Dice(12), then `acting_red`. | Red Coordinated degradation Dice(2): "Self-healing network blocks Red's attempt to add 4 cubes", network stays 0. A second one Dice(2) → 4. One game each, first attempt blocked and the second landing: Red Attacking AI opt 1 Dice(12) (+3), Red MUX opt 1 commit Dice(15) (+1), Red MEF opt 1 Dice(12) (+1). If SHN is not yet used, Red Attacking AI opt 0 Dice(12, 1) nullifies it, and Blue's SHN use is refused "is nullified". If SHN is used first and then nullified, the block still works (Open question 1). |
| 11 | `test_pair_11_network_resiliency_vs_ems` | `big_game4()` (per_tf 3). `acting_red`, Red NR opt 0 Dice(11), `blue_acts`. | ✓ Blue EMS attack opt 1 Dice(14) → "Network resiliency blocks the AP loss", nothing scheduled. ✓ A second EMS attack opt 1 → scheduled −1 for Red on turn 2. Reverse case (Blue NR, Red EMS attack opt 0 `tf=0` Dice(14)): blocked, TF Miami AP unchanged; a second one → TF Miami AP −2. |
| 12 | `test_pair_12_offensive_cyber_lock` | Blue holds PAO and Maritime mines in hand, Naval swarm (charges 2) in hand, Quadcopter on 2 Alpha. `acting_red`, Red Offensive cyber Dice(13) (costs 2 AP), then `blue_acts`. | PAO, Mines and Naval swarm are refused "is blocked by Offensive cyber". Quadcopter (attached) can be used. After `next_turn`, all can be used. |
| 13 | `test_pair_13_detection_matrix` | Table-driven over the 20 detection cards in stage-4 group 13 (F-22 opt 1 and Valkyrie opt 1 by option). Per card: (a) DET at `detect`/`detect+1` (skip +1 when detect is 20); (b) intercept rating; (c) `network.red = 2`; (d) EA-18 used first; (e) EA-18 + CAP opt 1 on that card (aviation cards only); (f) KILO responder blocked by Tactical cyber attack → refused "can't intercept this turn". | Write each expected rating as a **literal** in the table; the test must not compute it. Rule: the profile `intercept` if set (network not applied), else the responder's effective rating, plus card_attack modifiers, plus nullify-kind modifiers when `on_detect == "nullify"` (U-2, Heavy lift). ✓ Anchors for B-52 (detect 9) with T-55-102: 14; network 2: "≤10 (base 14, network −4)"; EA-18: "≤5 (base 14, EA-18 Growler −9)"; EA-18 + CAP B: "≤-3 (… ) (natural 1 only)", where intercept roll 1 hits and 2 misses; KILO: 7. CAP (HP 2) is damaged once, then destroyed on a second detection next turn. |
| 14 | `test_pair_14_hypersonic` | Blue LRHW (16) and HGV (17), 4 shots each, at T-55-102. Then Red copies at Blue. | T-55-102 ada1 "≤6 (base 14, BMD −8)"; Red network 2 → "≤2 (…)"; KILO → "≤-1 … (natural 1 only)", intercept roll 1 intercepts, 2 doesn't. Red copies: Blue THAAD ≤6, PATRIOT "≤4 (base 14, PATRIOT BMD −2, BMD −8)", GPI on DDG-56 "ignores BMD" at 14. |
| 15 | `test_pair_15_f22_pool` | F-22 opt 1 armed Dice(12), AEW&C used, `network.blue = 2`, `acting_red`, Red HGV 4 shots at DDG-56. Commit intercepts [DDG-56 intercept ×2, f22 ×2] with Dice(5, 3, 5, 4, 5, 2, 5, 3). | ✓ F-22 "≤3 (base 12, network −4, Airborne early warning and control +3, BMD −8)" rolls first, DDG "≤2" second. Shots 1 and 3 are intercepted, shots 2 and 4 hit, DDG-56 is destroyed, `interceptor.left == 2`. Without AEW&C: DDG (≤2) rolls before the F-22 (≤0, natural 1 only). After `advance_rng`, `interceptor is None`. |
| 16 | `test_pair_16_undersea` | | UUV attack on DDG-56 at T-55-102: (12, 10) → card destroyed, host intact. Red UUV defense Dice(15) on revealed Blue UUV attack → nullified; next turn its use is refused "is nullified". The same against UUV ISR on Virginia. Blue Mine clearing against Red Maritime + Scatterable mines: Dice(10, 11, 1) → 1 nullified, Dice(1, 1) → 2; a nullified Red mine reaction is refused. |
| 17 | `test_pair_17_cards_die_with_host` | | ✓ Combat engineers on 1 Alpha Dice(10, 20): 1 Alpha dead, CE destroyed. ✓ With ANGLICO also on 1 Alpha (+1 HP): 1 Alpha 1 HP, CE used, ANGLICO ready. ✓ With Quadcopter instead: both destroyed. ✓ MARSOC HALO + UGV + Anti-tank on it: HP 3/3, close "≤17 (base 6, UGV +5, Anti-tank missile +6)". A Red T-55-102 LRS 3 shots Dice(1, 1, 1) at it: unit dead, UGV and Anti-tank destroyed, UGV revealed ("extra HP"). Helo ASW on DDG-56, then DDG-56 destroyed: `advance_rng(g, Dice())` rolls nothing (decision #8). |
| 18 | `test_pair_18_hand_random` | Blue hand: a used per-turn card (GATOR is attached, so use F-22 opt 0, now "used"), a card nullified by an umpire edit, PATRIOT attached to Delta, a ready PAO. `acting_red`. | Red Cut the link Dice(12, k): the hand is the 3 unattached cards with status ready or used, in uid order. k = 1, 2, 3 picks each of them; PATRIOT is never picked. Red Attack on C2 opt 0 Dice(11, k) nullifies until turn 2; opt 1 Dice(11, a, b) reveals 2. |
| 19 | `test_pair_19_ads_blocks` | ADS on 1 Alpha Dice(13) → select [1 Fox, T-55-102, 1 Lima]; `acting_red`. | Refused with "can't act this turn (Active denial system)": T-55-102 `declare_lrs`, `move`, `asw` on Virginia; 1 Fox `declare_close`; resupply from 1 Lima (in its phase). Allowed, back in Blue's activation: a Blue LRS at T-76-201 with a T-55-102 intercept row; a B-52 detected by DET; a Blue close assault on 1 Fox with 1 Fox returning 2 shots. |
| 20 | `test_pair_20_supply_caps` | PRSM on Charlie, Tomahawk on 1 Alpha. | Host nation logistics 2 on `{prsm}.s` at 6/6 → "can only take 0 more (full is 6)". After 2 PRSM shots: accepted → 6/6. The same for `{tomahawk}.s` (4). Seaplane: 3 refused, 2 accepted. Heavy lift total 5 refused. Logistics unmanned on Lima: more than Lima has is refused. Expeditionary logistics: Lima 20 → 30 (over cap); then an engine resupply from Lima works. Raider sabotage Dice(14): red:1 Lima 7 → 4; then a Red resupply of 5 from 1 Lima is refused "only has 4 supply", and 4 is accepted. |
| 21 | `test_pair_21_influence_win_via_api` | `api_s1` + `MemoryStorage`. Set the influence with `engine.umpire_edit` on `api._game` (setup, not an Api action), and `engine._system_rng` = Dice. | Influence 7, Blue SFAB roll 5 (+3) → 10, Blue wins (decision #4); the next `use_card` is refused "The game is over: Blue won". Influence 9, Combat camera roll 4 (+4) → clamped to 10. Influence −7, Blue SFAB roll 19 (−4) → clamped to −10: Red wins on Blue's own card. A Red SFAB copy roll 5 at −7 → −10, Red wins. |
| 22 | `test_pair_22_ap_modes` | Joint Fires, then Offensive cyber Dice(13), then Network resiliency opt 1 `tf=0` Dice(11). | ✓ per_tf 3: TF Miami 3 → 2 → 5 → 3 → 2 → 5. ✓ team 11: the Blue pool goes 11 → 10 → 13 → 11 → 10 → 13. ✓ off: "Action points are off: no effect" and AP values stay 0. EMS attack opt 0 per_tf: Red TF −2; team: Red pool −2 (decision #5 costs). |

Add a `REGRESSION` section at the end of the file for the section-5 bug tests.

---

## 3. Generated pair sweep (`tests/test_card_pairs.py`, part B)

### 3.1 Which pairs, and which side plays them
`IDS = list(CC.cards)` gives 91 ids, so there are 91 × 91 = 8,281 ordered pairs (A, B), including A == B.

`RED_CAPABLE` holds every card whose flattened effects (choice options and dice/opposed_roll branches included) contain any of:
- `nullify`;
- `hand_random`;
- a `modifier` with `card_lock`;
- a `card_strike`.

These cards target enemy cards, or fire on units that enemy cards defend. Compute the set from the data. Don't hard-code it.

Variants for each ordered pair:
- **`same`** (always): Blue plays A, then Blue plays B.
- **`answer`** (B is in `RED_CAPABLE`): Blue plays A, then Red plays a Red copy of B, aimed at A where possible.
- **`provoke`** (B is in `RED_CAPABLE`): Red plays a Red copy of A, then Blue plays B, aimed at it.

This adds about 91 × |RED_CAPABLE| × 2 runs. With about 29 such cards, the total is about 13,600 runs.

### 3.2 One run
1. **Setup.**
   - `rng = CountingRng(seed_of(base, A, B, variant))`, where `base` = env `LCIP_SEED` (default `20261124`).
   - `g = big_game4(ap={"mode": "per_tf", "per_turn": 20})`.
   - With probability 0.3, set each team's network to `rng.randint(1, 5)`, to exercise the penalties and MDTF.
   - Install `NoSystemRng`.
2. **Play the first card (X).**
   - `give` it to its team. If it attaches, give it a host (3.3).
   - Make that team act: `acting_red` or `blue_acts`.
   - Build the payload (3.3) and call `step(use_card)`.
   - Then resolve whatever is pending:
     - `card` → the other team's auto-defense (3.3), `step(commit_card)`;
     - `card_select` → a random subset (0 to all) of eligible units, `step(commit_select)`.
   - An attach-only card (`uses is None`) is played by the **host exercise** instead (3.3).
3. **Play the second card (Y)** the same way.
4. **Turn rollover.**
   - `advance_rng(g, rng)`;
   - `end_buying` if a buy step opened;
   - `engine.set_round_order(g, [0, 1])`.
5. **Replay.** Try one more use of X and Y with fresh payloads. A refusal is fine.
6. **Privacy.** Build an `Api(CAT, MemoryStorage(), CC)`, set `api._game = g`, and run `assert_private` once.
7. **Game over.** If `g["winner"]` is set after any step, stop the run and record it as `game_over`. The winner refusal is an Api rule, covered by pair test 21.

**`step(fn)`:**
- record `canon(g)` and `rng.calls`;
- call `fn`;
- on `RuleError`: assert the state is unchanged **and `rng.calls` is unchanged**. A refusal after a die was rolled would let a player re-roll through the Api's rollback. That is a bug (section 5).
- on any other exception: fail.
- after a success: `assert_state`.

**Empty answers must always work.** If an auto-defense or selection is refused, retry with `{}` or `[]`. The retry must succeed. An engagement that can't be resolved leaves the game stuck.

### 3.3 Automatic payloads, built from `CC.form_spec(defn)`
- Choose `option` = `rng.randrange(len(spec["options"]))` when there are options.
- In the `answer` and `provoke` variants, the Red-capable card picks only among options whose effects contain a nullify, hand_random, card_lock or card_strike.
- `needs` = the card-level `spec["needs"]` merged with the chosen option's `needs`.
- **Eligibility is computed by the test** with simple filters: team, alive, `tf_in_play`, category. Don't call the engine's `_pick_units` or `_plan` helpers. The one exception is `cards._nullify_candidates`, which may be used to find nullify targets.

| Form entry | Payload |
|---|---|
| `spec["confirm"]` | `confirm: True` |
| `select` with `when` = `"before"` | `units`: exactly `min(count, eligible)` eligible units (enemy side, categories). Prefer units that host cards of the other run card. |
| `select` with `when` = `"after"` | nothing in the use payload; the units are picked in the `card_select` step |
| `needs.strike {shots, categories}` | `targets`: the shots spread over 1 or 2 eligible enemy units. Prefer the host of the partner card, or units in the partner's `against` list. |
| `needs.nullify {tags, exclude_tags, count, attached, priority}` | Candidates = `cards._nullify_candidates(g, CC, owner, {...})`; the revealed ones go first, with the partner card at the front. Without `priority`: exactly `min(count, revealed)`. With `priority`: a random-length ordered prefix. |
| `needs.own_card {tags}` | An own card that isn't destroyed or discarded and has a matching tag; prefer the partner card. If there is none, leave it out: the refusal is then expected. |
| `needs.resupply {each,total,count,team,over_cap,categories,source}` | 1 to `count` distinct units of the right team and category; slot `s1` if present, else the first slot. Amount 1 up to the rule (`each`, the remaining `total`, the room to the cap unless `over_cap`, and the host's `s1` for `source == "host"`). Skip a unit with no room. For the enemy team, use any amount (the engine fixes it). |
| `needs.torpedo {shooter, attacks}` | `own_sub`: `sub` = an own sub in the acting task force. `attacks`: 1 to n rows with an enemy ship `target` and `distance` 1 or 2. |
| `needs.asw {max_targets}` | `subs`: 1 to max enemy subs. |
| `needs.ap_tf {who}` | `tf`: the index of a task force on that side. |
| attach host | A random own unit that passes `cards._check_attachable`, from the acting task force. If there is none, the variant is skipped with the reason `no host`. |
| auto-defense (pending `card`) | 50%: `detect` = a random responder of the defending team whose weapon matches the profile (an intercept weapon for fighter or ada; an lrs weapon for lrs), not blocked from intercepting, with supply. For strikes: `intercepts` = 0 to 2 rows, each a unit intercept weapon with supply (attempts 1 or 2), or a live card interceptor. |
| noise | In 10% of steps, damage one payload field (drop a required key, name an own unit as an enemy target, set `confirm: False`, or name an unknown uid). These steps exercise the refusal path; the refusal must be clean. |

**Host exercise for attach-only cards** (THAAD, PATRIOT, PRSM, Tomahawk, GPI, UGV, Anti-tank, Unmanned boats):
- **The card adds an intercept weapon or ignores BMD:** the enemy declares a 2-shot unit LRS at the host (`engine.declare_lrs`). The owner commits one attempt with each intercept weapon of the host that has supply.
- **The card adds an LRS weapon:** the owner declares 1 shot with it at a random enemy unit, and the enemy commits a random defense.
- **The card adds a close modifier:** the host assaults a random enemy ground unit with 1 shot, and the defender returns 0 or 1.

All of these go through `step`, with `rng` passed to `commit_defense`.

### 3.4 What is skipped, and why
1. **Red copies of `spawn_unit` cards** (MARSOC HALO, SEAL insertion). Their unit type is Blue (stage-4 validation rule 3), so a Red copy would put a Blue unit in a Red task force. These variants are skipped with the reason `blue-only unit type`.
2. **Red copies with no legal Red host** (for example, GPI needs an `aegis` weapon, and Helo ASW needs Blue ship types). These are skipped as `no host`.
3. **Any step after a win** (3.2 step 7).
4. **Not skipped:** a card whose payload can't be satisfied in the fixture. The use is still attempted and must be refused cleanly. It counts as `refused`.

**Counters.** Every run records `resolved` or `refused` for each card play, with the refusal message.
- After the sweep, assert that **every card id resolved at least once as X and once as Y**, minus the documented skips. Assert the same per variant for the Red-capable cards.
- Print the 15 most frequent refusal messages (use `-s`). The engineer reviews them in the report (section 5). A message that shows the test's eligibility logic is wrong gets the generator fixed. A message that shows an engine refusal that is too strict is a bug.

**`NoSystemRng`.** The sweep always passes `rng`. Any fallback to `engine._system_rng` means an rng wasn't passed through, and that breaks replays. Fix it in the engine.

### 3.5 Test layout, runtime and replay
- `test_pair_sweep[A]` is parametrized over the 91 A ids. Each runs every B and every variant for its A, and collects up to 20 failures before it asserts. That makes 91 test items, not 8,281.
- Each failure message has this form: `pair A=<id> B=<id> variant=<v> seed=<n> step=<k> payload=<json> | <violations>`.
- **Default run:** every ordered pair and every variant, one seed, one random option choice, privacy once per run.
  - The PM measured a single card use at about 0.15 ms in memory.
  - Budget: **≤ 25 s for the file**.
  - If it is over budget, keep every pair and drop the replay step (3.2 step 5) first. Then sample the `same` variant deterministically (`seed_of(A, B) % 2 == 0`), keeping all `answer` and `provoke` runs. Record the choice in the README.
- **`LCIP_FULL=1`:** 5 seeds per run; **every option combination** of X and Y (the product of the option counts); privacy after every step.
- **Replay:**
  - `LCIP_PAIR=a,b` (with `LCIP_SEED`, and optionally `LCIP_VARIANT`) runs only that pair. It prints every step's payload, the dice consumed and the events (`-s`).
  - A single `test_pair_replay` collects the replay env vars, and is skipped when `LCIP_PAIR` isn't set.

---

## 4. Random-game simulator (`tests/test_simulation.py`)

### 4.1 Harness
- `api = Api(CAT, MemoryStorage(), CC)`.
- Dice: `monkeypatch.setattr(engine, "_system_rng", random.Random(seed ^ 0x5EED))`.
- Choices: a separate `gen = random.Random(seed)`, so a change in how many dice the engine rolls doesn't change the choices of later steps more than it has to.
- Every call goes through `raw(api, …)` (1.1).
- **Never iterate a `set`** when making a choice. Sort the candidates first, so a replay doesn't depend on `PYTHONHASHSEED`.
- Seeds: game i has seed `base + i` (base = `LCIP_SEED`, default `20261124`). It plays preset `i % 6` (Situations 1 to 6).
- Situation 5 picks `{"action_points": gen.random() < 0.5}` (decision #6: on/off at game start).

### 4.2 Setup (before the first action; not an Api action, not on the undo stack)
- **Red cards.** In 50% of games, give Red 0 to 5 random Red copies (`cards.umpire_card_edit` `card_add`, attached to a random legal Red host when the card attaches; never `spawn_unit` cards). This is the only way Red holds cards, because cards are Blue only (decisions.md).
- **Rich hand.** In 25% of games, give Blue 3 to 8 extra random cards the same way, to raise card coverage beyond what the CP buys.
- **Baseline names.** Compute `baseline` (1.3) from a cards-free view of the same preset.

### 4.3 Each step
1. **Screen.** Find the screen team (`Api._screen_team`) and call `raw(api, "handoff", team)`, as the UI does after the handoff gate.
2. **Choose an action** for the state (weights below). Before it, record `before` (1.4) and `canon`.
3. **Act.**
   - **Success:** `assert_state`, then `assert_private` (skipped after a win).
     - If the action pushed an undo snapshot (every kind except `commit_defense` and `card_select`), push `before_canon` onto `shadow`. Trim `shadow` to `api.UNDO_DEPTH`, as the Api does.
   - **Undo success:** `canon(api._game) == shadow.pop()`. That is the exact previous state, the log included.
   - **`RuleError`:** `api_refusal_clean(api, before)`.
   - **Any other exception:** fail.
4. **Trace.** Append `(i, turn, phase, viewer, kind, payload, "ok"|error text)` to the trace.

**Stop** when there is a winner (after one more random action, which must be refused with "The game is over" and leave no trace), or when `turn > MAX_TURN`, or after `MAX_ACTIONS` actions.

**Action menu**, from the state. Every payload is built from the state as in 3.3, so most actions are legal:

| State | Actions (approximate weights) |
|---|---|
| `buy` | `buy_card` for a random Blue card (sometimes one too expensive: refusal) 40; `attach_card` for a card in the hand on a legal host 20; `end_buy` 40 |
| `order` | `round_order` with a random permutation (often refused by the alternation rule) until one is accepted; at most 20 tries per step |
| `engage`, nothing pending | `use_card` 25; `declare_lrs` (1 or 2 lines, shots 1 up to supply) 15; `declare_close` 10; `attach_card` 4; `move` 5; `asw` 3; `torpedo` 3; `initiative` (±1) 1; `undo` 5; **reaction**: hand-off to the non-acting team, play a ready reaction card, hand back, 5; **wrong viewer**: hand-off to the wrong team and try a team action, which must be refused cleanly, 3; **umpire landing** (Situation 6, a task force that hasn't landed, turn ≥ 2): `umpire_unlock("1234")`, then `umpire` `{what: "landed", tf, value: true}`, 2; `end_engagements` / `end_turn`, rising by 10 for each action already taken in this activation |
| `resupply` | `resupply` (from a logistics unit in the acting task force, to a same-team unit and slot with room) 50; `undo` 5; `end_turn` 45 |
| pending `lrs` | the defender commits random `intercepts` (unit rows with supply, plus live card interceptor rows) 85; the attacker cancels 15 |
| pending `close` | the defender commits `shots` 0 to 3 85; the attacker cancels 15 |
| pending `card` | the defender's auto-defense (3.3) 85; the attacker cancels 15 |
| pending `card_select` | the owner picks a random subset 90; an illegal pick (refusal) 10 |

If a random defense or selection is refused, the next step retries with `{}` or `[]`. That retry must succeed.

### 4.4 Counts and runtime
| | Games | `MAX_ACTIONS` | `MAX_TURN` |
|---|---|---|---|
| Default | 300 | 60 | 3 (reaches the turn-3 buy step) |
| `LCIP_FULL=1` | 5,000 | 400 | 6 |

- `LCIP_SIM_GAMES` overrides the number of games.
- Budget: **≤ 25 s** for the default file. If it is over, lower `MAX_ACTIONS` first (not below 40), then the number of games (not below 150). Record the final numbers in the README and the report.

**Coverage assertions** at the end of the run (one summary test, which runs after the games):
- **Default run:** every action kind in the menu succeeded at least once, along with a reaction card use, a `card_select`, a `commit_defense` of each pending kind, an undo, a turn rollover and a buy step on turn 3. Print the card ids used successfully.
- **Full run:** also assert that all 91 cards were used or attached successfully at least once, and that every preset reached turn 3.

### 4.5 Failure output and replay
- On any failure, raise an `AssertionError` containing:
  - the seed and the situation;
  - the failing step and its violations;
  - the **last 40 trace lines**;
  - the replay command.
- Write nothing to disk.
- Replay command: `LCIP_SIM_SEED=<seed> .venv/bin/python -m pytest tests/test_simulation.py -k replay -s`. It plays that one game and prints the whole trace with every event.
- `test_sim_replay_is_deterministic`: play seeds `base`, `base+1` and `base+2` twice each and assert identical traces and identical final `canon` values.

---

## 5. When a test finds a real engine bug
1. **Reproduce** it with the smallest scripted case (Dice, `big_game4`, or `api_s1`).
2. **Fix the engine** (`lcip/cards.py`, `lcip/engine.py` or `lcip/api.py`). Follow the existing patterns; the fix may touch nothing else.
3. **Add a focused regression test** under `REGRESSION` in `tests/test_card_pairs.py`, named `test_regression_<short_name>`, with scripted dice and exact expected values. Rerun the sweep or the seed that found it.
4. **List it in `docs/v0.91/stage5-report.md`:** the symptom, the seed or pair, the cause, the fix and the regression test.
5. **Never weaken an invariant, a budget assertion or a coverage assertion to make a test pass.** Never delete a failing case, and never add `xfail` or `skip` to one. The only legal skips are those in 3.4. If an invariant itself is wrong (it contradicts the code's documented design or decisions.md), say so in the report with the reasoning before you change it.
6. **If the right behaviour is a rules question** (not answered in decisions.md or the requirements):
   - add it to the report's open questions with a proposed default;
   - implement the default;
   - test it;
   - say in the test's docstring that it pins an open question.

   Never present the default as a user decision.
7. **Test-generator bugs** (an eligibility filter is wrong, for example) are fixed in the test. Note them briefly in the report.

The report also lists:
- the measured runtimes (default and full);
- the default counts chosen (4.4, 3.5);
- the top refusal messages from the sweep, with a one-line verdict each;
- the coverage summary;
- the open questions.

---

## 6. README "Testing" section
Replace the one-line "Tests:" note with a `## Testing` section:
- `.venv/bin/python -m pytest tests`: the default run. It covers every card branch, the 22 pair groups, every ordered card pair, and 300 short random games through the Api.
- `LCIP_FULL=1 .venv/bin/python -m pytest tests`: the full run. It adds 5 seeds and every option combination per pair, and 5,000 random games up to turn 6. Give the measured time.
- `LCIP_SEED=<n>`: a different base seed for both the sweep and the simulator.
- Replay one failure:
  - `LCIP_SIM_SEED=<seed> … -k replay -s`;
  - `LCIP_PAIR=a,b LCIP_SEED=<n> … tests/test_card_pairs.py -k replay -s`.
- One sentence on the invariants (state, privacy, undo, clean refusals), pointing to `tests/invariants.py`.

---

## 7. Acceptance criteria
1. **The default run is green and fast.**
   - `.venv/bin/python -m pytest tests` passes.
   - The two new files each finish within their 25 s budget, and the whole default suite within about 60 s, on the development machine.
   - The report gives the measured times.
2. **`LCIP_FULL=1` passes** and its runtime is documented in the README and the report.
3. **All 22 pair groups** exist as tests with literal expected numbers. Every ✓ number in section 2 holds, or its difference is explained in the report.
4. **The sweep** runs every ordered pair of the 91 cards in the variants of 3.1, minus only the 3.4 skips (the counts are printed). Every card resolves at least once as X and as Y. No exception other than `RuleError` occurs. Every refusal leaves the state and the dice count unchanged.
5. **The simulator** plays the configured number of seeded games on all 6 presets, with every phase and action kind in 4.3. After every action:
   - S1 to S15 hold;
   - P1 to P8 hold for Red, Blue and nobody;
   - every undo restores the exact previous state;
   - every refusal leaves no trace (state, undo stack, viewer, save count).
6. **Determinism.** `test_sim_replay_is_deterministic` passes. A failure message is enough to replay it.
7. **Every engine bug found** has a fix, a regression test and a report entry (section 5). No invariant has been weakened.
8. **No existing test changes,** except where a section-5 fix changes a pinned behaviour. Each such case is listed in the report.
9. **No git or GitHub actions** (decisions.md).

---

## Open questions (each has a proposed default; the default is what this spec tests)
1. **Nullifying a card whose effect already resolved.** Examples: the MDTF +4, a Self-healing network block, EA-18's −9.
   - Today only modifiers of attached cards and shields stop when their card is nullified (`while_active`). A one-shot effect that already resolved keeps running until it expires.
   - *Default:* keep this; tests 9 and 10 pin it.
   - The alternative: a nullify also ends the card's live modifiers this turn.
2. **A shield that discards its own card and then fails** (Logistics resiliency protecting itself). Today the log reads "Logistics resiliency is discarded", then "… is nullified permanently", on a card that is already gone.
   - *Default:* skip the nullify of a card that is destroyed or discarded (one guard line in `_h_nullify` after `_shielded`). No "nullified" line is printed and `nullified_until` stays `None`.
   - Test 6 asserts this. The engineer implements it as a section-5 change.
3. **`hand_random` targets.** Today it picks from unattached cards that are ready or used, including nullified ones; spent and attached cards are excluded. *Default:* keep this; test 18 pins it.
4. **Winner refusal.** It lives only in `Api.action`, while `cards.use_card` called directly still runs after a win. *Default:* keep it, because the Api is the only entry point; the sweep stops at a win. The alternative is a `require_no_winner` in the engine.
5. **Valkyrie's option numbering in stage-4 group 4.** "Valkyrie option 1 with CAP option C" is read as the "Fighter cards' LRS +4" option (payload `option: 0`). *Default:* as read. Group 3's "Valkyrie (no bonus)" is the nullify option (payload `option: 1`).

---

### Critical Files for Implementation
- /home/thomas/projects/lcip/tests/test_cards_stage4.py
- /home/thomas/projects/lcip/tests/test_cards.py
- /home/thomas/projects/lcip/lcip/cards.py
- /home/thomas/projects/lcip/lcip/api.py
- /home/thomas/projects/lcip/lcip/engine.py