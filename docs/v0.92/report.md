# V0.92 report
Status: all chunks (a)-(g) done. Default suite: 782 passed, 2 skipped, 86 s (`.venv/bin/python -m pytest -p no:anyio tests -q`). LCIP_FULL not run. No git commands used.
Supersedes (noted here, not in v0.91/decisions.md): "Cards are Blue only" and "V-BAT has no effect".

Files: lcip/{__init__,cards,engine,api}.py, data/{cards,units}.json, web/{app.js,style.css,index.html}, tests/{invariants,test_cards,test_cards_stage4,test_stage7,test_card_pairs,test_simulation,test_red_cards}.py.

Existing tests changed (spec 1.4 / section 3 / 7.4): test_cards (give(), 174-card count, buy-step tests now expect Red's step, handoff/undo test, V-BAT rewritten as test_vbat_instruction, Api helpers add Red end_buy and use c3 for Blue's 2nd card, SECRETS c2->c3, pending key set += ballistic, migrate test += card_seq, newest-card lookup); test_cards_stage4 (NEW_IDS and counts Blue-only, no_secrets Blue-only); test_stage7 (c2->c3, newest-card lookups, end_buy loop); test_card_pairs (native variant, 174 ids, one-copy per team, damage(), spawn skip, ENEMY_CAPABLE, same-team sampling %6); test_simulation (own pools, coverage keys); invariants (S7 parity+card_seq, P3 scrub, P9, card_seq forbidden).

Spec deviations: same-team pair sampling is %6 not %3 (file took 49 s at %6; %3 was over the 40 s budget). Browser pass (34 checks) used Situation 1 for HQ-9B and Proxy forces (Situation 5 has no Red rocket unit).

## Review (correctness pass, 2026-12-15)
Final: `.venv/bin/python -m pytest -q -p no:anyio tests` gave **795 passed, 2 skipped, 88 s** (before the review: 782 passed, 2 skipped, 86 s; +13 tests). `node --check web/app.js` is clean. LCIP_FULL not run. No git commands, no installs, no network, no server started.

### Issues found and fixed
1. **S7 had no working exemption for migrated saves** (`tests/invariants.py:176-187`). The old test read `g.get("migrated_cards")`, a key nothing ever set, so a V0.91 save holding 2+ Blue cards failed S7 (a Blue card with an even uid such as `c2`). Fix: `engine.migrate` (`lcip/engine.py:1661-1665`) now sets `uid_legacy = next_card` only when it adds `card_seq` (a V0.91 save). S7 skips the parity rule only for uid numbers below `uid_legacy`, and refuses a `uid_legacy` that is not an int in 0..next_card. `uid_legacy` is added to `api.PRIVATE_KEYS` (`lcip/api.py:24`) and `invariants._FORBIDDEN_KEYS` (`:391`), so it never reaches a page. New test `test_v091_save_migrates_plays_on_and_buys_for_both_teams` loads a V0.91-style save (3 Blue cards uid c1-c3, one attached, one used, no `card_seq`, no V0.92 modifier fields) through `Api.load_game`, then buys for Blue and Red in turn 1 and turn 3 and uses a legacy card. Every step runs `assert_state` (all S rules) and `assert_private`. New uids start at 2N+1 / 2N+2 with no collision. I confirmed S7 fails on this save with the marker removed.
2. **No test compared the Red card data with the user's notes** (`tests/test_red_cards.py`). The generic runner reads every threshold out of cards.json, so a wrong roll, dice count, HP or attach target passed. New `NOTES` table plus `test_red_card_numbers_match_the_notes`, typed from requirements.md: cost, uses, attach categories and types, every d20 gate, dice counts, strike shots and rolls, host HP, slot supply, weapon rolls, detection, charges, modifier / AP / network / influence deltas and bands. It rejects an invented detection profile. I mutated three values to confirm it fails, then restored them.
3. **Card data check (item 1): no mismatch found.** I diffed all 83 Red cards in `data/cards.json` against the spec JSON (identical) and against requirements.md (costs, check values, dice counts, HP, attach targets, once vs per-turn, charges, detection values all match). Influence direction is right: `_h_roll_table` and `_h_influence_delta` negate the file's owner-side number for Red, so "subtract 3" is -3 on the US meter. This is pinned for all 4 band cards plus Strong arm by `test_red_influence_bands` and `test_strong_arm`. V-BAT's effect line equals the notes word for word (see decisions below for the "Once per turn" prefix).
4. **16 Red cards passed `test_every_red_card_every_branch` with nothing asserted.** The runner added a card to `COVERED` even when no gate, detection, strike, dice or table edge ran (`test_red_cards.py:218-270`). It now counts asserted edges and adds a card only if it checked one. Seven of those cards had no other test at all, so I added `test_red_cards_without_a_gate`: UUV attack (torpedo 12/13, ASW detect 14/15, sink 10/11), Signal management (ties go to the other team, once per turn), Logistics resiliency (+2 to one logistics unit only, shield 12/13, discarded either way), Logistics unmanned (2 units from the host's supply), Quadcopter (+4 to the selected units only, `≤10 (base 6, Quadcopter drone +4)`), Torpedo attack (2 attacks, range, ASW search), Tactical UAS text. `test_every_red_card_covered` is moved to the end of the file, which it needs (it reads what the others recorded).
5. **Simulator coverage key `use_card:red` counted the acting team, not the card's owner** (`tests/test_simulation.py:97-100`). A Blue reaction card played on Red's activation satisfied "Red used a card". It now uses the card's owner. I added `buy_card:blue:turn3+` and `buy_card:red:turn3+` (both teams buying in the later buy steps) to `EVERY_KIND`. Default run: Red 240 buys (79 on turn 3+), 309 Red card uses.
6. **Undo of the new mechanics was not tested.** New `test_undo_restores_what_the_new_mechanics_change` (10 cards, through the Api, every die forced to 1): Breaking Link 16, Censorship, Logistics attack, Joint fires, AI planning, Proxy forces, HALO, Disinformation, EMS jamming, Offensive cyber. Each use changes the state and Undo restores the whole state exactly (`canon` equal) with all invariants holding. All passed, so no engine change was needed.
7. **Shop state survived into the next game** (`web/app.js:208`). `SHOP_UI` is client-only and per team, but never reset, so a filter or a collapsed shop from a previous game carried over. `enterGame` now resets both teams to all-open, no filter. Chip logic checked by reading: chip click sets the category, a second click on the active chip clears it, "All" clears, collapse hides chips and grid but not Hand or Done, and the state is read only from `SHOP_UI[GAME.buy_team]`.
8. Added the missing docstring on `cards._ap_cost` (`lcip/cards.py:888`).

### Checked, no bug
- **Mechanics:** Breaking Link 16 (halve once, rounded down, after the additive parts; extend once, either order, a failed or earlier-turn mate does not count), Censorship (blocks only the enemy's card moves; milestones and Red's own cards untouched), Logistics attack (resupply block plus a logistics card lock, attached cards included), Joint fires (`require_acting`; AP paid by the acting task force), AI planning (other playable task forces, team-pool mode multiplies), `from_charges` (1..left, spends the rolls fired), Proxy forces `count 4`, ballistic (PATRIOT uses its BMD 12, THAAD and Aegis keep their rating, no penalty text), hypersonic -8 against Blue (ADA, PATRIOT, GPI ignore, F-22 card). All reviewed against the code and the existing tests.
- **Privacy, probed through the Api:** after Red buys and attaches HQ-9B in the buy step, Blue's view and the nobody view contain no card name, uid, "Card bought" / "Card attached" log entry, bonus HP (the host reads 2/2) or card weapon; CP of the other team is `null`; `shop` exists only for the buying team; pending card strikes give the Blue defender only name, detection, `bmd_penalty`, `ballistic` and per-target totals.
- **Client after handoff:** `lastEvents` is cleared when the viewer changes, `GAME` is replaced by the server's view for the new viewer, `RESULTS` events are redacted for the post-action perspective. Nothing of the other team is kept.

### For Thomas to decide (not changed)
1. **Revealed uids leak a lower bound on the other team's card count.** Uids are per team (Blue odd, Red even) in purchase order, so a played Red card `c10` tells Blue that Red has bought at least 5 cards. Hidden cards stay hidden. Closing it needs random or per-reveal ids, which touches saves and tests.
2. **V-BAT text and limit:** the card text and `uses: per_turn` add "Once per turn." The notes say only "can reveal any enemy unit in a hex that this isr marker passes over." The effect line matches. Spec section 3 chose the limit, so I left it.
3. **Tactical UAS** says "place 1 ISR marker on the host unit" but has no attach rule and no host, so it is an unattached instruction card. Attach target is not stated in the notes (any unit? air? ground?).
4. **Behind enemy lines** is "while used" in the notes, which the spec's own kind rule maps to persistent, but it was built as temporary / once, like Blue's. **Combat engineers** and **Combat air patrols** (HP 2) are per-turn / persistent by analogy with the Blue cards; the notes give neither.
5. **Whose tactical network:** High altitude balloons "remove a cube from tactical network" is built as Red's own; GJ-2 "add 1 to a tactical network" as the enemy's. Both are readings.
6. **Joint fires:** the +3 AP to the acting task force is invented (spec open question 1). The notes only say it gives action points to units not in the given task force.
7. **Same-team pair sampling is 1 in 6, not 1 in 3** (spec deviation, already in this report). Every cross-team pair is played. The new hostile modifier cards (Breaking Link 16, Censorship) are not in `ENEMY_CAPABLE`, so they are not required to resolve as the aimed cross-team Y; they do resolve as Y in the full cross-team sweep.

### Not verified
- No browser run: the shop chips, collapse, the new texts and the joint-fires pickers were read and syntax-checked (`node --check`), not clicked. The spec's 34-check browser pass from the build is the only UI run.
- LCIP_FULL (5 seeds, all option combinations, every card used by the simulator) was not run, as instructed.
- Commenting: functions and lines I added or changed carry what/why comments. I did not re-comment the roughly 16,000 untouched lines.

## Follow-up: decisions 4-7 (2026-12-15)
Applies `docs/v0.92/decisions.md`, "Answers after the review", items 4-7. Resolves review items 2 (V-BAT), 3 (Tactical UAS host), the Behind enemy lines part of 4, and 5 (whose network) above. Notes line numbers: B = `docs/v0.91/requirements.md` (Blue), R = `docs/v0.92/requirements.md` (Red and V-BAT).

Engine change: `attach` accepts `{"any": true}` (any own unit). `CardCatalog._check_attach` expands it to every unit category at load, so `_check_attachable` and the page are unchanged. Data: `data/cards.json`.

### Rule applied to all 174 cards
- `per_turn` only where the notes say "once per turn" or "while used": 42 cards (24 Blue, 18 Red). Helo ASW (both teams) is also "while used" and is kept as it was (see below).
- A persistent card whose notes say neither became `unlimited` (13 cards below). Charges are kept (Naval swarm 2, Patrol boats 4, CH-901 8: unchanged).
- One-shot cards and attach-only cards were not touched.

### Cards whose kind, uses, attach or text changed (21)
| Card | Before | After | Notes wording that justifies it |
|---|---|---|---|
| V-BAT | persistent / per_turn, "Once per turn. Can reveal..." | temporary / once, "Can reveal any enemy unit in a hex that this ISR marker passes over." | R top: "can reveal any enemy unit in a hex that this isr marker passes over." No limit stated; B 550-551 only a cost |
| GATOR radar | per_turn, "Once per turn: ..." | unlimited, "Reusable: ..." | B 55-58: "increase all air defense unit roll values by 4 this turn when used by a unit", "persistent" |
| EA-18 Growler | per_turn, "Once per turn roll..." | unlimited, "Roll 1 die..." | B 211-217: "persistent", "roll 1 dice" |
| Combat engineers (Blue) | per_turn, "Once per turn roll 2 dice" | unlimited, "Roll 2 dice" | B 445-452: "attach to a ground unit", "roll 2 dice to clear mines" |
| Combat engineers (Red) | same | same | R 168-175: same wording |
| Heavy lift (Blue) | per_turn, "Persistent. Once per turn: 4 supply" | unlimited, "Persistent. 4 supply" | B 466-469: "provides 4 supply to any nearby units, persistent" |
| Heavy lift (Red) | same | same | R 133-136: same wording |
| Logistics unmanned (Blue) | per_turn, "Once per turn: resupply" | unlimited, "Resupply" | B 491-494: "attach to a supply unit", "supply 2 units from the host unit's supply" |
| Logistics unmanned (Red) | same | same | R 152-155: same wording |
| Active denial system (Blue) | per_turn, "Once per turn roll 1 die" | unlimited, "Roll 1 die" | B 502-507: "attach to a ground unit", "roll 1 dice" |
| Active denial system (Red) | same | same | R 162-167: same wording |
| MDTF | per_turn, "Once per turn roll 1 die" | unlimited, "Roll 1 die" | B 557-563: "enemy cyber or ems defense only nullify this card for one turn", "roll 1" (see ambiguity 2) |
| U-2: Recon | per_turn, "Once per turn: reveal" | unlimited, "Reveal" | B 564-572: "if used", "can be nullified permanantly" (see ambiguity 2) |
| Combat air patrols (Red) | per_turn, "Once per turn roll 1 die" | unlimited, "Roll 1 die" | R 12-26: "while num_intercepted<2: card still live". Not "once per turn" and not "while used" |
| Network resiliency | temporary / once | persistent / per_turn, text starts "Stays in play; once per turn." | B 582-584: "while used" (decision 7) |
| Behind enemy lines (Blue) | temporary / once | persistent / per_turn, same text prefix | B 594-597: "while used" |
| Behind enemy lines (Red) | same | same | R 73-76: "while used" |
| High altitude balloons (Blue) | option 2 "Remove 1 cube from your network" = `network_delta` -1 | option 2 "Remove 1 cube from a tactical network" = `instruction`; text "remove 1 cube from a tactical network (a table instruction)". per_turn kept | B 609-617: "once per turn", `print("remove a cube from tactical network")`; decision 6 |
| High altitude balloons (Red) | same | same | R 40-48: same wording |
| GJ-2 unmanned (Red) | option b "Add 1 cube to the enemy network" = `network_delta` +1 | option b "Add 1 cube to a tactical network" = `instruction`; text "or add 1 cube to a tactical network (a table instruction)". Once kept | R 294-301: "add 1 to a tactical network"; decision 6 |
| Tactical UAS (Red) | no attach, text "Place 1 ISR marker on the host unit..." | `attach: {"any": true}`, text "Attach to one of your units (the host). Place 1 ISR marker..." temporary / once kept | R 96-98: "place 1 ISR market on the host unit prior to first movement". No unit kind named, so any own unit (decision 5) |

Host-unit check (all 174): the only card whose notes name a host unit and had no attach rule was Tactical UAS. The other host-unit cards (Helo ASW, Quadcopter, UUV ISR, UGV, Logistics unmanned, HQ-9B/22/16B, YJ-12B/18, DF-10A, Active denial, Combat engineers) already attach. "Host nation" cards are not units.

Helo ASW (both teams): "while used" in the notes, but kept as built: attach to a DDG/DDGX, one use deploys the cubes, then the card rolls the detection at the start of every turn (`on_turn_start`). It stays in play after its use, so it does not contradict decision 7. It is the one card that is "while used" and not `per_turn`.

### Tests
- Changed: `test_card_pairs.py` (pair 17: Combat engineers is `ready` after a use), `test_cards.py` (`test_vbat_instruction` and the sample-card row: V-BAT is `spent`, refused again, not back next turn), `test_cards_stage4.py` (Behind enemy lines is `used`; HAB option 2 is an instruction and leaves the network alone), `test_red_cards.py` (NOTES rows: cap, hab, gj2, logistics_unmanned, active_denial now typed from the notes; new rows for behind_enemy_lines, tactical_uas, helo_asw, heavy_lift, combat_engineers; `red_play` takes a host; Red CAP is `ready` after a use; `test_use_state_and_second_use` also covers unlimited cards).
- Added: `test_per_turn_rule_for_every_card`, `test_vbat_is_a_single_use`, `test_while_used_cards_are_once_per_turn` (3 cases), `test_reusable_card_twice_in_one_turn_costs_ap_each_time`, `test_hab_leaves_both_networks_unchanged`, `test_tactical_uas_attaches_to_any_own_unit`, `test_red_hab_and_gj2_leave_both_networks_unchanged`.
- Result: 809 passed, 2 skipped, 88 s. `node --check web/app.js` clean. LCIP_FULL not run. No git, install, network or server.

### Ambiguous (for Thomas)
1. **"Once per turn" text on the two cards with a stricter reading:** Network resiliency and Behind enemy lines say "Stays in play; once per turn." because decision 7 defines "while used" that way. Say if you want different wording.
2. **MDTF and U-2** are persistent in the build but their notes have no persistence word, no "once per turn" and no "while used". I read "nullify this card for one turn" and "nullified permanently" as proof they stay in play, so they are `unlimited`. If you read them as one-shots they should be temporary / once.
3. **Red Combat air patrols** I made `unlimited` from "card still live". Blue CAP says "once per turn" in the notes and stays `per_turn`.
4. **Helo ASW** stays once (above).
5. **Tactical UAS** is a single use that must be attached first; the marker rules stay a table instruction. Allowed hosts: every unit category.
6. The card text of GJ-2 option b no longer says whose network. The players pick on the table.
