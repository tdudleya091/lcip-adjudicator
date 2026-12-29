# LCIP Adjudicator V0.91, stage 5 report (tests)

Written by the engineer. No git or GitHub command was run. No new dependency: pytest and the standard library only.

## What was built
| File | Contents |
|---|---|
| `tests/invariants.py` (new) | State invariants S1-S15, privacy invariants P1-P8, refusal helpers, `MemoryStorage`, `raw`, `view_as`, `CountingRng`, `NoSystemRng`, `seed_of` |
| `tests/test_card_pairs.py` (new) | Part A: the 22 scripted pair groups (group 13 is 20 parametrized cases). Part B: the generated sweep over all 91 x 91 ordered pairs, a coverage test and a replay test. `REGRESSION` section |
| `tests/test_simulation.py` (new) | Seeded games through `Api` on all 6 presets, coverage test, determinism test, replay test |
| `lcip/cards.py` | One guard line in `_h_nullify` and one in `_h_hand_random` (open question 2, below) |
| `README.md` | The "Testing" section replaces the one-line "Tests:" note |

No existing test file was changed.

## Runtimes and counts
Measured on the development machine (16 cores, one used by pytest).

| Run | Result | Time |
|---|---|---|
| Default, whole suite `pytest -q -p no:anyio tests` | 282 passed, 2 skipped (the two replay tests, skipped unless their env var is set) | 50.9 s |
| `tests/test_card_pairs.py`, default | 136 passed, 1 skipped | 25.3 s |
| `tests/test_simulation.py`, default | 8 passed, 1 skipped | 24.5 s |
| `LCIP_FULL=1`, `test_card_pairs.py` | 136 passed, 1 skipped | 684 s (11 min 24 s) |
| `LCIP_FULL=1`, `test_simulation.py` | 8 passed, 1 skipped (5,000 games, 459,252 steps; all 91 cards used; 4,996 games reached turn 7, i.e. played turn 6 out; 4 wins) | 1,269 s (21 min 9 s) |

The two FULL files were run as separate processes at the same time (the machine has 16 cores), so each time is the file's own. The spec asked for a single `LCIP_FULL=1` run of everything; the sum of the two is the sequential time (1,953 s, about 32.5 minutes).

### Counts chosen (defaults)
- **Pair sweep:** every ordered pair and variant, one seed, one random option choice, privacy once per run. Runs: 8,281 `same` + 2,548 `answer` + 2,548 `provoke` = 13,377 (28 cards are Red-capable, computed from the data; the spec guessed about 29). 26,530 card plays; 112 runs skipped, all documented in spec 3.4 (56 `blue-only unit type`: Red copies of MARSOC HALO and SEAL insertion; 56 `no host`: Red copies of GPI and Helo ASW).
- **The replay step (spec 3.2 step 5) is off in the default run.** With it the file took 29.3 s, without it 25.3 s, so the first fallback of spec 3.3 was taken: every pair is kept. `LCIP_REPLAY=1` or `LCIP_FULL=1` turns it on. The `same` variant is not sampled.
- **Simulator:** 300 games, `MAX_ACTIONS` 40 (spec 60), `MAX_TURN` 3. With 60 actions the 300 games took 31 s (the file about 32 s); the spec's first fallback is to lower `MAX_ACTIONS` (not below 40), so it is 40 and the file takes 24.5 s. 10,968 steps; 251 of the 300 games reached turn 3 or later (151 ended in turn 3, 100 in turn 4 or beyond), and the coverage test counts 428 steps in the turn-3 buy step.
- **FULL:** 5 seeds, every option combination of A and B, replay on, privacy after every step; 5,000 games, 400 actions, turn 6.

### Coverage summary (default run)
- Sweep: every card resolved at least once as X and as Y; every Red-capable card resolved as the Red answer and as the Red provocation (the only exceptions are the documented skips).
- Simulator: every action kind of the menu succeeded (use_card, declare_lrs, declare_close, attach_card, move, asw, torpedo, initiative, undo, reaction, wrong-viewer refusal, umpire landing, end_engagements, end_turn, resupply, round_order, buy_card, end_buy), a commit of each pending kind (lrs, close, card, card_select), a turn rollover and a buy step on turn 3. 88 of the 91 cards were used or attached (the FULL run uses all 91, asserted).

## Top refusals of the sweep (default run) with verdicts
| Count | Message | Verdict |
|---|---|---|
| 357 / 207 / 191 / 179 | `Give supply to 1 to N unit(s)` | The test's eligibility filter found no unit with room (units start full; the fixture wears 3 units per team in half of the runs). Correct refusal. These are the four own-resupply cards (Seaplane, Logistics unmanned, Heavy lift, Host nation logistics) and they still resolve in 10 to 30 percent of their plays. Not a bug. |
| 113 | `1:1 Delta is on your own team: pick an enemy target` | The 10 percent noise (an own unit named as a target). Correct. |
| 89 | `Pick one of your own aviation cards` | CAP option B with no own aviation card held. Correct. |
| 74 / 37 | `Assign exactly 4 (2) shot(s) to targets (assigned 0)` | Noise that drops `targets`. Correct. |
| 68 | `Multi-domain task force needs the tactical network at 1 cube(s) or fewer` | The 30 percent random network. Correct. |
| 33 / 24 / 20 | `Select 1 enemy unit(s) for Maritime mines / ANGLICO / Scatterable mines` | Noise that drops or breaks `units`. Correct. |
| 24 / 22 / 17 | `Choose an option for Attack on C2 / F-22 escorts / Defensive cyber` | Noise that drops `option`. Correct. |

No refusal showed an engine rule that is too strict. No refusal showed a wrong eligibility filter, except the two generator bugs listed below.

## Engine bugs found and fixed
**None** was found by the generated tests: 13,377 sweep runs (and 5 seeds x all option combinations in FULL), 300 default games and the FULL games all kept every invariant. A mutation check confirmed that the tests would notice (a card that keeps its modifiers after it is destroyed, a view that leaks `hp_bonus`, an undo that changes influence, a refusal that saves: each was caught within a few games, then removed).

The only engine change is the open question 2 default:

| | |
|---|---|
| Symptom | Logistics resiliency shielding itself: the log read "Logistics resiliency is discarded", then "... is nullified permanently", on a card that was already gone |
| Cause | `_h_nullify` and `_h_hand_random` carried on after `_shielded` had discarded the card |
| Fix | `lcip/cards.py`: `if c["status"] in DEAD: continue` after `_shielded` in `_h_nullify`, and the same `elif` in `_h_hand_random` (the spec named only `_h_nullify`; Cut the link hits the same card the same way, and without it the discard line printed twice) |
| Tests | `test_pair_06_nullify_vs_shield`; `test_regression_shield_discard_then_fail_skips_nullify` (NGAD and Cut the link). Both say in their text that they pin an open question |

## Spec numbers that did not hold
1. **Group 1b**: `≤-5 (base 6, network −4, GPS spoofing −7)` has no ` (natural 1 only)`. The engine always adds it when the rating is below 1 (as it does for `≤-1` in the same group). The test uses the engine's text.
2. **Group 8**: `NGAD resists: no die of 11, 20, 20, 20 makes ≤10`. The engine lists only the dice that passed the roll (`no die of 11 makes ≤10`); the 20s were failures and were never candidates. The engine is right.
3. **Group 13 (f)** for Expeditionary logistics. It is detected by an LRS, so KILO (an intercept weapon) is refused with "can't detect", not "can't intercept this turn"; and Tactical cyber attack blocks only intercept weapons, so T-55-102's LRS answer is unaffected. The test checks the "can't detect" refusal. All other 19 cards check the "can't intercept this turn" refusal.
4. **Group 18**: Attack on C2 option 0 "nullifies until turn 2" for the picks Cut-the-link-style k = 1 and 3, but the card at k = 2 (NGAD) was already nullified for good by the umpire edit, and a new nullify never shortens a longer one (existing rule in `nullify_card`). The test expects `permanent` there.
5. **Group 22, EMS attack**: Red loses 2 as the spec says, and Blue pays 1 AP for the card, so the task force totals are `[2, 1]` (per task force) and `{"blue": 10, "red": 9}` (team). The spec listed only the Red part.
6. **Group 9**: the "MDTF refused: network above 1" case needs a game where MDTF was not used first (otherwise "was already used this turn" comes first), so it is its own game.
7. **Group 13 anchors and every other numbered result** (the ✓ ones included) held as written.

## Test-generator bugs fixed (not engine bugs)
- The simulator tried to resupply a unit with no supply slot (a spawned special-forces unit): `random.choice` on an empty list. Found by the first FULL run. Fixed in `action_resupply`.
- The fallback turn order of the simulator did not skip task forces that cannot play (dead or not landed). Fixed (it alternates the playing ones).
- The simulator's payload chooser held the game object of the setup; `Api` swaps its state object on a refusal or an undo. It now reads the live one.
- Privacy rule P3 flagged the card "Torpedo attack" because the Api logs every torpedo action under the public title "Torpedo attack". That title says only that a submarine fired.
  - **The engineer's first fix was too broad, and the review replaced it.** The engineer added the name to P3's baseline, which switched P3 off for that card's name everywhere in Red's view.
  - **What P3 does now:** `_scrub_titles` in `tests/invariants.py` blanks only two public fields: a log entry's `title` when it equals an `API_TITLES` entry, and the leading "Torpedo attack: " of that entry's AP line.
  - **The guard test:** `test_privacy_torpedo_title_exemption_is_narrow` confirms that the same name anywhere else in Red's view, including the card list, still fails P2 and P3.

## Review (error-corrector)
- **P3 exemption narrowed:** see the bullet above.
- **Simulator `action_wrong_viewer`:** it now fails unless the refusal is "Hand the screen to …". Before, any refusal counted as proof that the wrong team at the screen was blocked.
- **Confirmed by the review:**
  - the `cards.py` guard skips no legitimate nullify;
  - seeded runs never use the system random generator;
  - no test contradicts `decisions.md`.
- **Noted but not changed:**
  - Cosmetic: a card that an earlier pick's shield discarded still logs a "resists" roll before it is skipped.
  - `hand_random` "reveal" can reveal a card that a shield discarded earlier in the same loop.
- **Result after the review:** 283 passed, 2 skipped.

## Open questions (each with the default the tests pin; none is a user decision)
1. **Nullifying a card whose effect already resolved** (MDTF +4, a Self-healing network block, EA-18 −9). Default: kept as is, the one-shot effects stay. Pinned by groups 9 and 10.
2. **A shield that discards its own card and then fails.** Default: skip the nullify (and the second discard) of a card that is already destroyed or discarded. Implemented and pinned (see above).
3. **`hand_random` targets**: unattached cards that are ready or used, including nullified ones. Default: kept. Pinned by group 18.
4. **Winner refusal** lives only in `Api.action`; `cards.use_card` called directly still runs after a win. Default: kept. The sweep stops at a win. The simulator checks the Api refusal ("The game is over") after every win.
5. **Valkyrie option numbering**: stage-4 group 4 "option 1" is read as the "fighter cards' LRS +4" option (payload `option: 0`); group 3's "no bonus" is the nullify option (payload `option: 1`). Default: as read. Pinned by groups 3 and 4.
6. **New:** the sweep and simulator wear some units' supply and set random network cubes in the fixtures. That is test setup, not a rules question.
7. **New:** a `commit_defense` that the Api refuses (for example `2 Lima has no close assault weapon to fire back with`) leaves the engagement waiting, and `{}` always resolves it. The tests rely on that; it matches the design.

## How to run
See the README "Testing" section.
