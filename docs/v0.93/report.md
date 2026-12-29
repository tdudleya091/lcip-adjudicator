# V0.93 engineer report

Implemented from docs/v0.93/spec.md, with the three user answers at the end of the spec and decisions.md applied (CAP budget of 2 rolls per turn, "all weapons" count as ammo for the supply check, tracker visibility). Line numbers are approximate (current file state).

## What changed, per update

Common: new unit keys `fired_turn` / `defended_turn` (engine.py `new_game` ~1900, `migrate` ~1870, `cards._h_spawn_unit`); new card keys `defended_turn`, `legacy_attach`, `cap_rolls_turn`, `cap_rolls_used` (cards.py `new_card` :567); `state["trackers"]` (new_game, migrate, api `PRIVATE_KEYS` :25). `winner` may be `"tie"`.

1. **Unbuy.** cards.py `unbuy_card` :939 (checks in spec order, refund, detach, HP drop floored at 1, `resync_host_hp` so other cards on the host are not revealed). api.py: `BUY_KINDS` :22, dispatch :273, `_check_viewer` probe :368 and buy-step guard :373. UI: `removeButton` app.js :1065.
2. **Shop.** api.py `_view` :520-534 (`shop` = held + affordable, `shop_hidden`). UI `buyPanel` chips and hidden-count text app.js :1075-1090.
3. **Out of supply.** engine.py `unit_can_fire` :1453, `team_out_of_supply` :1466, rollover check in `end_turn` ~:1680-1695, `game_summary` tie banner/reason :1802-1822, api game-over text :248. UI neutral banner (style.css :3, :184; app.js :72, :185, :317).
4. **Satellite `only`.** data/cards.json (both satellites: `only` + text). cards.py `responder_allowed` :69, `only_text` :82, `_check_detection` accepts `only` :246, `_check_defense` :1344 (kind rule, only, blocked, defended; intercept rows also checked against `only`, even though a satellite has no strike). UI responder filter app.js :1307.
5. **options_off.** cards.py `options_off` :87, refusal in `_plan` :1034, `card_view` (owner only). UI disabled radios + hint app.js :1168.
6. **Free detection.** cards.py `detection_check` :1458 (spend moved to :1490, just before the intercept roll). UI hint text app.js :1313.
7. **CAP.** data/cards.json (`cap_intercept`, text). cards.py catalog field + validation :220; engine.py `_card_intercept_row` :542, `_intercept_pool` :578, `_spend_pool` :605; `cap_rolls_left` :55; `pending_card_incoming` `tags` :1309 and api `_redact_pending` :451; `card_view` `intercept_rolls_left`. UI `interceptGroups` app.js :607.
8. **Marks.** engine.py `require_not_fired` :378 / `require_not_defended` :384, checks in `_lrs_lines` :534, `_close_side` :882, `_close_defense` :902, `_intercept_pool` :599; marks in `long_range_strike` :846, `close_combat` :981, `_resolve_attack` :1121-1129, `_spend_pool` :617, `detection_check`. Api unit view `fired_this_turn` / `defended_this_turn` :497. UI greyed picker items (`weaponGroups` app.js :244) and unit cards (:810, style.css :185).
9. **Attach in the buy step.** cards.py `attach_card` timing check :748, `buy_card` carry check :916 (`_can_carry` :928), `unattached_bought` :61, umpire `card_attach` :2086; engine.py `end_buy` :1649; `migrate` legacy flag :1862-1870. UI: attach picker hidden for bought non-legacy cards outside their buy step, Done button disabled with the attach message.
10. **Move.** No code change. Verified by `tests/test_v093.py::test_move_only_in_the_acting_task_force`.
11. **Tracker.** engine.py `parse_grid` :1489, `tracker_items` :1497, `track_position` :1542, `track_undo` :1559. api.py `_track` :323 (before the snapshot, saved, no undo/log), undo keeps trackers :225, view keys `tracker` / `tracker_items` :538, summary `trackers`. UI `trackerPanel` app.js :347 and the end screen.
12. **Tests.** tests/invariants.py: S16 :294, S17 (extra) :305, S18 :369, T3 :414, P10 :553, P11, P12, `canon_no_trackers`. tests/test_simulation.py: unbuy/attach recovery (`end_buy` helper), shop buying, fired/defended probes, tracker actions, undo comparison without trackers, new EVERY_KIND keys. tests/test_card_pairs.py: `options_for` (options_off), `intercept_rows` (defended skipped, CAP rows), `responders` (`only`). New file tests/test_v093.py (25 engineer tests, one or more per update). The acceptance file tests/test_v093_acceptance.py was not touched.

Existing tests changed (all to fit the new rules): test_engine (network penalty split across turns, dead-task-force test keeps a firing Red unit), test_cards (carry/attach before end_buy, defended splits, pending view keys), test_cards_stage4, test_card_pairs (one_copy_game has carriers; detection matrix gives CAP/Valkyrie a revealed target; satellite KILO case is None; Delta/T-55 second defence moved to a later turn or another responder), test_red_cards (Situation 5 buys a UUV ISR instead of a UGV because it has no ground unit; satellites answered by DDGX-101 / Aegis; shop assertions), test_stage7 (`buy_game` now includes `blue:1:1 Delta` so THAAD has a host; attach before end_buy).

## Deviations from the spec

- **`end_turn` supply check** takes its unit catalog from `cc.unit_cat` (`end_turn` has no `cat` argument).
- **`buy_card` carry check** counts only living units in a task force that is in play (spec: "living own unit"), so a buy can never leave an attach card with no legal host.
- **`team_out_of_supply`**: the "another living own unit short of supply" test is any living own unit (as in the spec), not only units in play.
- **View shape**: `tracker` is `{team: {item: [history]}}` (viewer's team only, `{}` for nobody, both for "all"). I added `tracker_items` (`{team: {item: label}}`, same visibility) so the UI can list items and labels.
- **`track` / `track_undo` return** `{"events": [], "game": view}`; the engine functions return `[]`. `track_undo` keeps an empty list (does not delete the key).
- **`unbuy_card` Api log title** is "Card removed from cart".
- **Spec acceptance example 2 of update 1** says Blue attaches GATOR to "blue:1 Alpha"; GATOR attaches to air defense units only, so that exact example is refused by the existing attach rule (not changed).
- `buy_game()` in tests/test_stage7.py was extended with `blue:1:1 Delta` (the spec's tests buy THAAD with it).
- An extra invariant S17 (tracker entries are valid squares and turns) was added.

## Tests

`.venv/bin/python -m pytest -q -p no:anyio tests --ignore=tests/test_v093_acceptance.py`: 834 passed, 2 skipped in about 89 s (the skips are the replay test without LCIP_SIM_SEED and one pre-existing skip). `node --check web/app.js` passes. The simulation (300 games) now also covers unbuy, trackers, fired/defended refusals and the end_buy attach refusal.

## Unresolved / for the reviewer

- The browser checklist was not run (no browser here); the UI was syntax-checked only (`node --check`). Check items 1-10 by hand, especially the tracker panel, the satellite responder filter and the disabled option radios.
- Open question 5 (intercept weapons count as "can fire") is now answered yes by the user; the Delta can always fire through its unlimited `ada_close`, so a Delta-only team is never out of supply.
- No simulated game ended by supply in the default seeds (annihilation wins only); supply endings are covered by tests/test_v093.py only.
- No git commands were run.

## Review 1 (rules/data)

Reviewer 1. Baseline before my changes: 86 of 91 acceptance tests passed and the rest of the suite was green. After: acceptance 91 of 91, full suite `933 passed, 2 skipped` in about 90 s. No git command was run.

### Arbitration of the 5 failures

| Test | Wrong side | Verdict |
|---|---|---|
| `test_u9_7_no_carrier_refused` | The engineer's test fixture (tests/test_stage7.py `buy_game`) | The spec's `buy_game()` has no Blue air defense unit, and update 9 test 7 depends on that. The engineer had added `1:1 Delta` to the shared helper, so THAAD became buyable. The code (`buy_card` carry check, cards.py:916) is right. I restored `buy_game(cp=50, ada=False)` to the spec fixture and added an `ada=True` switch. The engineer's own tests (tests/test_stage7.py, tests/test_v093.py) now pass `ada=True`, so they keep their behaviour. |
| `test_u1_8_api_red_viewer_refused_without_leak` | The test | It expected "Hand the screen to Blue first". The spec says `unbuy_card` goes in the card probe, so another team's unrevealed uid gives "Unknown card: {uid}", the same as a made-up uid. "Hand the screen" would reveal that the uid exists. The probe text is still "the viewer guard" and has no card name, which is what update 1 test 8 asks for. The code is right. I changed the expected text and kept the no-leak asserts. |
| `test_u2_extra_cp_zero_and_umpire_view` | The test | It bought PRSM and THAAD and attached only THAAD, then called `end_buy`. Update 9 makes `end_buy` refuse while a bought attach card is loose, so the refusal was correct. The test now also attaches PRSM (a rocket card) to `blue:1:1 Charlie`. |
| `test_u7_2_budget_split_across_strikes` and `test_u7_7_budget_resets_next_turn` | The test | The helper `red_strike` always hit `blue:1 Alpha`. Every strike hits (shot roll 5), and Alpha has 2 HP, so by the 3rd strike (or the 2nd, in u7_7) the target was destroyed and `_enemy_ready` refused it with "1 Alpha is destroyed". The CAP code is correct. `red_strike` now picks the first living Alpha of the four. The assertions are unchanged. |

No spec ambiguity needed a tie-break beyond the above. u1_8 followed the explicit "does not leak existence" text over the looser "refused by the viewer guard" wording.

### Bugs found and fixed

1. lcip/engine.py:1491-1492 (`parse_grid`): `\d` matched non-ASCII digits (Arabic-Indic, full-width) and `int()` accepted them, so "C" plus the Arabic-Indic digit 3 was stored as "C03". Added `re.ASCII`. The spec says anything else is refused.
2. lcip/cards.py:2089-2090 (umpire `card_attach`): it attached a destroyed, discarded or spent card, which put it back into play and gave the host its bonus HP. It now refuses with "{name} is {status}", the same check `attach_card` makes.
3. lcip/cards.py:959-961 (`unbuy_card`): a tracked card (Helo ASW cubes, UUV, boats) that was removed from the cart kept its tracker history. The history would then show up in `summary["trackers"]` at game over. It is now deleted with the card.
4. lcip/api.py:226-231 (`undo`): undo restores `card_seq`, so a card uid is reused. A tracker history kept from an undone buy then attached itself to the next card that got the same uid. Undo now drops tracker items whose unit or card no longer exists in the restored state. The api.py edit is only these lines, nothing else was changed there.
5. Test infrastructure, so the new rules are exercised:
   - tests/invariants.py:421 adds invariant T4. A rollover happens only while neither team is out of supply, and a supply win or tie names exactly the teams that were out. It runs on every step of the 300 simulated games (about 600 rollovers).
   - tests/test_card_pairs.py:1400 and :1684 add an outcome `cap_intercept` and an assertion that the pair sweep really had a CAP row accepted. Before, a rejected CAP row silently fell back to the empty answer and nothing would have noticed.
   - tests/test_simulation.py:689 adds a `cap_intercept` counter (not pinned, see below).
6. New tests, in tests/test_v093.py (end of file): `test_parse_grid_accepts_ascii_digits_only`, `test_umpire_card_attach_refuses_a_dead_card`, `test_unbuy_drops_the_tracker_history_of_the_removed_card`, `test_api_undo_drops_tracker_history_of_a_card_that_no_longer_exists`.

### Reviewed with no bug found

- End-of-turn supply check (engine.py:1453-1480, 1680-1695):
  - all weapons count, including ADA, intercept and card weapons, and weapons of a nullified card do not;
  - the logistics clause needs a living, can_play logistics unit with s1 >= 1 and some other unit below its starting supply;
  - influence and initiative are checked first, annihilation overrides in `after_action`, and undo restores the snapshot.
- CAP: the budget is spent at resolution and shared across strikes, resets next turn, and a nullified or destroyed CAP gets "0 left". Unit strikes pass no tags, so CAP is refused there. The reveal goes through `_pool_reveal`. CAP does not touch `defended_turn`.
- Marks: set at resolution only, so `cancel_pending` and refusals leave none. 0-shot rows are skipped, SOF return fire is exempt, and a combined attack marks a unit once. No unit type has both an intercept and a close weapon, so a unit cannot intercept and return fire inside one combined attack.
- Satellite `only`: the order is kind rule, only, blocked, defended, supply. Card rows and unit pool rows are both checked.
- Free detection: the spend is just before the intercept roll. A shared slot cannot overdraw because declaration demand counts both uses.
- `options_off`: it uses revealed enemy cards only, and it is in the owner and umpire view only.
- Attach in the buy step, `end_buy` refusal, legacy migration and unbuy (HP floor, modifiers, `card_uses`, `card_seq` kept).

### Open / flagged, not changed

- **Simulator reach.** The 5 new `EVERY_KIND` counters are all nonzero (unbuy 70, track 105, refused:fired 31, refused:defended 22, refused:end_buy_unattached 35). `track_undo` (9) is real but not pinned. The 300 default games never reach a supply win or tie, and never a CAP intercept (`cap_intercept` is 0), so I did not pin those two in `EVERY_KIND`. They are covered by deterministic tests (tests/test_v093.py, the acceptance file, the pair sweep CAP assertion) and by invariant T4 at every rollover.
- **Team "out" with a task force not yet landed.** `team_out_of_supply` follows the spec and counts only can_play units. A team whose in-play units are empty but which has a later landing TF with full ammo counts as out. Design decision for Thomas.
- **Cards in hand are trackable.** `tracker_items` lists a Helo ASW (and every tracked card) as soon as it is held, even before it is deployed or attached. The spec says "held, in-play". The acceptance tests rely on the current reading, so I left it.
- **Red USV.** The tracked-card list in the spec has `unmanned_boats` for Blue only. Red's analog, `red_patrol_boats`, is not in the list.
- **Legacy saves in a buy step.** A V0.92 save that is mid-buy-step with a loose bought attach card gets `legacy_attach` True, but `end_buy` still refuses until it is attached (the refusal does not look at `legacy_attach`). It matches the spec text, but it is stricter than "keep the V0.92 timing".
- **Spec text.** `defended_turn` is still a card key (cards.py:580, shown owner-only in `card_view`) although update 7 as amended says CAP cards do not use it. It is never read. Harmless dead state.
- **Combined attack.** One unit may be in several assaults of one attack, and in an LRS row and an assault. This follows "one attack may combine". Say so if the intent was one assault per unit.
- **Not run:** the browser checklist (no browser), and web/app.js was not reviewed (the other reviewer has it).

## Review 2 (privacy/UI)

### Leaks found and fixed
- **Card-uid probe (api.py `_check_viewer`).** A wrong viewer (or nobody at the screen) sending `unbuy_card` (also `attach_card`, `use_card`) with a real Blue uid got "Unknown card: {uid}", but with a made-up uid got "Hand the screen to Blue first". The two texts let a probe find which hidden card uids exist. Fix: any uid that is missing, or belongs to the other team and is unrevealed, now gets the same "Unknown card: {uid}" for a team viewer or no viewer. No card name appears in either text. Tests: tests/test_v093_privacy.py (4 tests: wrong-viewer probe, nobody-at-the-screen probe, track/track_undo refusals, tracker/shop/owner-only keys per viewer).
- Audited and found clean: `trackers` (PRIVATE_KEYS; view `tracker`/`tracker_items` own team only, both for the umpire/game over, `summary.trackers` only after game over); `shop`/`shop_hidden` (buyer and "all" only); `options_off`, `intercept_rolls_left`, `bought_turn`, `legacy_attach` (owner view only, P12); `fired_this_turn`/`defended_this_turn` public; unbuy event private (team only, no public text, log entry hidden from the enemy); `pending_card_incoming.tags` only tags of the card whose name the defender already sees; `track`/`track_undo` refusals for an enemy or made-up item are identical ("Unknown tracker item: {item}", no name). P10-P12 in tests/invariants.py match these rules.

### Browser checklist (docs/v0.93/e2e_v093.js, 62 checks, headless chromium, 62 pass, no JS console errors)
1. Remove from cart, then undo: PASS (CP refunded, card gone; Undo restores card and debit).
2. Shop hides unaffordable cards, shows the hidden count: PASS (5 CP: none hidden; after THAAD 0 CP: 90 hidden line, only held and free tiles).
3. Tie banner neutral: PASS (team-tie class, computed colours 38,40,44 / 156,163,175, "The game is a tie", reason text, later actions refused with the tie text).
4. Satellite responder list: PASS (only Delta THAAD, DDGX-101 intercept, DDG-56 Aegis; no ADA rows; satellite hint shown).
5. Nullify-aviation options: PASS (option 0 radio disabled with the hint, option 1 preselected, Api refuses option 0).
6. Detection hint text: PASS ("Detection is free. If it succeeds, the intercept costs 1 supply.").
7. CAP intercept rows: PASS ("Combat air patrols (<=12, 2 left this turn)" row against an aviation strike; two attempts leave 0 left; Red sees no owner-only keys).
8. Fired/defended greyed: PASS (picker option disabled "already fired this turn" / "already defended this turn", unit card `.card.spent` with the "Fired/Defended this turn" line).
9. end_buy blocked: PASS (Done disabled with the attach title, hint line, Api refusal text).
10. Tracker panel: PASS (own items only, "c7" stored as C07, "A33" refused with the message, survives game Undo, tracker Undo works; a UUV attack is not listed until attached, tracking it before is refused with "is not deployed yet"; Red's screen shows no Blue position).

### UI fixes
- web/app.js: the tracker `<details>` snapped shut after every Set/Undo (the page redraws). It now remembers its open state (`TRACKER_OPEN`).

### Screenshots (page screenshots only)
/tmp/claude-1000/s/410930833110/scratchpad/shots93/ : item1_removed, item2_shop_cp5, item2_shop_cp0, item9_blocked, item9_attached, item5_cap_options, item10_tracker_blue, item10_tracker_deployed, item8_fired_greyed, item4_responders, item8_defended_greyed, item7_cap_row, item3_tie_banner (.png). Layout looked sane in item3, item7 and item9.

### Notes
- favicon.ico returns 404 from the static server; the script ignores that one console line.
- The earlier "Cards in hand are trackable" flag above is superseded by the user rule (tracker lists a card only once deployed).
