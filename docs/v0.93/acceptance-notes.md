# V0.93 acceptance notes (independent test author)

File: `tests/test_v093_acceptance.py`. It holds 90 test functions (91 collected, because u6_2 is parametrised over a hit and a miss). Every numbered acceptance test in updates 1 to 11 has its own function, named `test_u{update}_{n}_…`. The edge-case extras are named `test_u{n}_extra_…`, and there is one `test_common_extra_…`. The file was written from `spec.md` (with the amendments of 2026-12-17: update 3, update 7 and the closing "User decisions" section) and `decisions.md`. Only collect-only was run. None of the tests has been executed.

I read `lcip/*.py` only to confirm the signatures of helpers that already existed (`card_view`, `end_buy`, `migrate`, `game_summary`, the Api action kinds and `_view`). While I was confirming `_close_defense`, I briefly saw the engineer's in-progress `require_not_defended` call. No test was shaped around it.

## Spec ambiguities and the reading tested

1. **Update 1 tests 1 and 7, update 2 test 1: "api_s1".** `api_s1` ends the buy step, but unbuying and the shop only exist during the buy step. These tests use Situation 1 in its buy step on a MemoryStorage Api (`api_buy_mem`), which has the same 6/6 CP.
2. **Update 1 event visibility.** "Same visibility as the buy event" is tested as `team == "blue"` with no `public` text, as `test_buy_card_cp_and_refusals` checks for the buy event. Red's and nobody's views must not contain "removed", "THAAD" or "from the cart".
3. **Update 3 test 6: `action("move_unit", …)`.** The Api kind for a move is `"move"`. The test sends both, and both must read "The game is over: it is a tie", because the game-over guard runs before the kind is dispatched.
4. **Update 3 test 1 (amended).** The Delta always has unlimited `ada_close`, so it is always True. The "False once every finite slot is 0" case is tested on T-55-102, whose slots are all finite. T-76-201, with its unlimited intercept, is the True case. An attached card weapon (`unmanned_boats` on DDG-56 with every slot at 0) must count.
5. **Update 3 "logistics supply left".** Test 4 relies on 1 Fox's empty slot (0 < 5) satisfying the "some other unit below its start" clause.
6. **Update 4: `responder_allowed(cat, u, w, prof)`.** The spec does not say whether `w` is the weapon dict or its key. The test helper tries the dict first and falls back to the key.
7. **Update 4 test 6 (intercept-pool row against a satellite).** Satellites fire no shots, so a generic "nothing to intercept" refusal could come first. The test asserts the satellite text, as the spec says.
8. **Update 4 against update 7: a CAP row against a satellite.** Update 4 gives the satellite text. Update 7's refusal 2 ("can only intercept enemy aviation card strikes") also applies, and the spec does not order the two. The extra test accepts either text.
9. **Update 5: `options_off(state, cc, card)`.** `card` is read as the card's state dict (as with `card_gone`, `destroy_card` and `nullify_card`), not its uid.
10. **Update 5 test 3: "option 0 is accepted".** The existing nullify payload needs `"cards": [uid]` (see `test_nullify_priority_list…`), so the test sends it and checks that the b52 ends up nullified.
11. **Update 6 test 3: "the existing text".** It is not quoted, so the test matches `supply` only and checks that the state is unchanged.
12. **Update 7: rolls left in the view.** `intercept_rolls_left` is read through `cards.card_view(g, CC, card, "blue")`. In the enemy view, `cap_rolls_used` and `cap_rolls_turn` must not appear either.
13. **Update 7: CAP rows and the strike dice.** The test assumes the dice order seen in the stage-4 F-22 tests: shot roll, then one intercept roll for each shot that hits. It uses `Rolls` (20 after the script runs out), so extra dice are harmless.
14. **Update 8 test 2: "a Blue card detection".** The test uses b52 (a fighter profile, which ADA and ship intercept weapons may answer, as in pair 13). Two b52 copies are used in one turn, and both ada1 and ada2 of T-55-102 are refused the second time.
15. **Update 8 test 5.** Red's 1 Fox and 2 Fox each assault the spawned MARSOC HALO once, so the SOF defends twice. The SOF's `shots` input is 2 and is ignored anyway.
16. **Update 9 test 3: how an unattached card bought on turn 1 survives.** The umpire switches the phase to engage, which skips the end_buy check. The test also checks that the turn-3 buy step is not "its" buy step.
17. **Update 9 test 5: a "V0.92 save".** This is an engage-phase game with a `ugv` whose `bought_turn` is 1 and which was never attached. `trackers`, `legacy_attach`, `fired_turn` and `defended_turn` are stripped, and the save goes through a JSON round trip before `migrate`.
18. **Update 9 test 6.** The umpire edit is sent through the Api (`action("umpire", {"what": "card_attach", …})`), so the routing is the engineer's choice. "Visible to the owner and umpire only" is checked as: the Blue view's log has the text, and the Red and nobody views do not.
19. **Update 9 test 2: "uid order".** It is read as numeric card order (c1 before c3). The two cards are THAAD (c1) and UGV (c3).
20. **Update 10 test 2: the enemy-move refusal.** It has no quoted text, so the test checks only that a RuleError is raised and the state is unchanged.
21. **Update 10 test 3: "joint_fires live".** Only `red_joint_fires` has the `joint_fires` modifier (Blue's `joint_fires` gives AP only), so the test plays it in `red_game2` and moves `red:2:1 Echo` of TF Tianjin.
22. **Update 11: the shape of `tracker`.** The spec says "viewer's team only, {} for nobody, both for all" but not whether the team view is `{item: history}` or `{team: {...}}`. The tests check content only: positions and item ids, through JSON dumps.
23. **Update 11: whether the helo item is also `card:{uid}`.** The spec does not say whether a Helo ASW card also has a plain `card:{uid}` item. The test checks only the two cube items and their labels.
24. **Update 11: refusal order for a position that is both out of range and for a valid item.** The test sends a bad position on a valid item (`unit:blue:Ohio`, "C99") and expects the grid text.
25. **Update 11: tracking during the buy step by the team that is not buying.** "Allowed in any phase" is read as: no buy-step viewer guard applies. A Red viewer gets "Unknown tracker item" for a Blue card, and Blue (the buyer) can track.

## Contradictions, with the data or within the spec

1. **`buy_game()` has no Blue air defense unit** (its units are 1 Alpha, DDG-56 and 1:1 Charlie). THAAD attaches only to `ada`, so under update 9's carry check, "Blue buys THAAD" in `buy_game()` (update 1 test 1, update 9 test 1) must be refused. The tests use `buy_game_ada()`, which adds 1:1 Delta. Update 9 test 7 uses exactly that refusal ("THAAD can't be bought: no Blue unit can carry it") on the plain `buy_game()`.
2. **Update 1 test 2 attaches `gator` to "blue:1 Alpha".** GATOR radar attaches to `ada` only, and it gives no HP bonus, so the HP part of the test would be empty. The test uses `ugv` (cost 1, ground, +2 HP and a persistent close modifier) instead.
3. **Update 1 edge case: "4/4 leaves the host at 3/3".** That needs a bonus of 1 on a 3-HP base. The test instead checks the "never below 1" floor with THAAD on the Delta (2 + 1 = 3/3, current HP set to 1, then 1 and 2 max after the unbuy).
4. **Update 4 test 5: "red:1:1 Kilo `red_ada`".** `red_ada` is the unit type. The Kilo's weapon key is `intercept`.
5. **Update 4: "the BMD weapons on DDG and T-55".** No unit weapon in `data/units.json` has a `bmd` flag. Only the THAAD and PATRIOT card weapons do. DDG-56 is covered by `"weapons": ["aegis"]`, and T-55 (red_ship2) by `unit_types`, so the tests still pass as long as `only` is used. The `bmd` route itself is tested only through PATRIOT.
6. **Update 2 numbers agree with the data:** 13 Blue cost-1 ids, 91 Blue cards, and `91 − 13 − 1 = 77` hidden after THAAD. Test 1's `shop_hidden` is 0, because no Blue card costs more than 5. The tests compute all of these values from `cards.json`.
7. **Open question 5 still reads "Default: no"** but is overridden by the closing "User decisions" section (all weapons count). The tests follow the decision.
8. **The "Common changes / New card keys" list is malformed after the amendment** (`-   - legacy_attach`): the `defended_turn` card key was removed, which left an empty bullet. The tests assume that cards have no `defended_turn` (update 7 amended) and do not test its absence.
9. **Update 7 text.** The amended data line says "… up to 2 rolls at 12 per turn." Before the amendment it said "… once per turn." The test asserts the amended text in both `cap` and `red_cap`.

## Tests I could not write, or wrote only partly

- **The UI and browser checklist** (neutral tie banner, disabled option buttons, greyed-out units, hint texts such as "Detection is free. If it succeeds, the intercept costs 1 supply."). These have no Python surface.
- **Update 12 (new invariants, simulation, pair sweep).** These are changes to the engineer's test infrastructure, not behaviour with acceptance tests. They are not duplicated here.
- **Update 3 "Annihilation in the same action takes priority".** Annihilation is decided in `after_action` before `end_turn` runs, so it can't happen inside a rollover. I wrote no test for it.
- **Update 3 "never in the buy step".** It isn't directly observable apart from the rollover tests already present.
- **Update 4 "PATRIOT rolls at 14, not its BMD roll".** This is checked only through the event text "intercept roll 14 ≤ 14". A strict check would need the event to print the rating, which the existing format does.
- **Update 9 "Attached cards can never move".** It is tested only as "a second `attach_card` is refused" (any text), because the spec gives no wording.
- **The `migrate` setdefaults for `cap_rolls_turn` and `cap_rolls_used`** are not tested on their own. They are only covered indirectly by the CAP budget tests.
