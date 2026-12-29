# V0.93 spec

This spec is for engineer A, who implements, and test author B, who writes acceptance tests. Both work from this text alone. Anything in quotes is an exact text and must match character for character. Wherever a refusal is listed, the engine raises the existing refusal exception (the same one `require_acting` raises), the Api returns it as the refusal message, and state is left unchanged.

Notation used below:
- `uid` for units means "team:Name", for example `"blue:DDG-56"`.
- `cat` is the unit catalogue and `cc` is the card catalogue, as in the current code.
- "Owner view" means the owning team's viewer and `"all"`. "Enemy" means the other team's viewer.
- Unless a section says otherwise, an event is public.

Helpers the tests may use (they exist already):
- `Dice(*rolls)`;
- `game(blue, red, blue2=(), ap=..., cp=...)`;
- `give(g, team, card, host=None)` (umpire add, so `bought_turn` is None);
- `use`, `commit`, `acting_red`, `advance`, `next_turn`, `buy_game(cp=50)`, `buy`, `to_turn3`;
- `api_buy`, `api_s1`, `MemoryStorage`, `view_as`, `canon`.

Rules carried over:
- No git or GitHub actions until Thomas says so.
- Nothing goes to the public repo without his approval.

---

## Common changes (all updates)

- **New unit keys:** `fired_turn` and `defended_turn` (int or None). They default to None and are set in `new_game`, in spawn, and in `migrate` through setdefault.
- **New card keys:**
  - `cap_rolls_turn` (None) and `cap_rolls_used` (0), for CAP cards;
  - `legacy_attach` (False), which `migrate` may set to True.
  - `bought_turn` already exists.
- **New state key:** `trackers = {"blue": {}, "red": {}}`. `migrate` adds it through setdefault.
- **`state["winner"]`:** may now be `"blue"`, `"red"` or `"tie"`, alongside the existing `win_reason`.
- **New Api actions:** `unbuy_card`, `track`, `track_undo`.
- **New umpire edit:** `card_attach`.
- **New view keys:**
  - `shop_hidden`;
  - `tracker`;
  - on each unit: `fired_this_turn` and `defended_this_turn`;
  - on each card (owner view only): `options_off`, `intercept_rolls_left`, `bought_turn`, `legacy_attach`;
  - `summary["trackers"]` once the game is over.

---

## Update 1: Remove a card from the cart during the buy step

**Behaviour.**
- While phase is `"buy"`, the team whose turn it is to buy (`buy_team`) can remove any of its own cards whose `bought_turn == state["turn"]`. This includes a card that has already been attached; removing it detaches it.
- Removal does the following:
  1. If the card is attached: lower the host's current HP by the card's HP bonus (never below 1), remove the card's modifiers, and call `_sync_host`.
  2. Delete the card from `state["cards"]` and delete every `card_uses` entry for its uid.
  3. Refund the full cost to the team's CP, in the same field that `buy_card` debits.
- `card_seq` is not rolled back, so uids are never reused.

**Engine.** `cards.unbuy_card(state, cat, cc, team, uid) -> events`. It checks in this order:
1. phase is not `"buy"`: "Cards can only be removed from the cart while buying"
2. `team != buy_team`: "It is {BuyTeam}'s turn to buy", where BuyTeam is capitalised, for example "It is Red's turn to buy"
3. the uid is not a card of `team`: "Unknown card: {uid}"
4. `bought_turn != turn`: "{name} was not bought in this buy step"

**Event.** It is private to the team and the umpire, with the same visibility as the buy event: "{Team} removed {name} from the cart: +{cost} CP ({cp} left)". Example: "Blue removed THAAD from the cart: +5 CP (6 left)".

**Api.**
- `action("unbuy_card", {"card": uid})`.
- Add it to `BUY_KINDS`.
- In `_check_viewer`, treat it like `buy_card` (the viewer must be `buy_team`).
- Include it in the card probe, so a uid belonging to the other team is refused with "Unknown card: {uid}" and does not leak existence.

**Privacy.**
- The enemy sees no event and no change in the card count. Existing P-invariants already hide CP and cards.

**Undo.** This is a normal undoable action.

**Save migration.** None.

**Edge cases.**
- Cards held from an earlier buy window cannot be removed.
- Umpire-given cards have `bought_turn` None, so they cannot be removed.
- Removing a card that was attached to a host whose HP was raised to 4/4 leaves the host at 3/3 (current HP minus bonus, floored at 1).

**Acceptance tests.**
1. `buy_game()`. Blue buys `thaad` and the CP drops by its cost. `unbuy_card(state,cat,cc,"blue",uid)` restores CP, removes the uid from `state["cards"]`, and adds the private event text above.
2. Blue buys `gator`, attaches it to "blue:1 Alpha", then unbuys it. The host's max and current HP go back to their values before the attachment. No `card_uses` entry for the uid remains, and the host's modifiers contain nothing from that uid.
3. Unbuying in the engage phase is refused with "Cards can only be removed from the cart while buying".
4. In Red's buy step, `unbuy_card(...,"blue",...)` is refused with "It is Red's turn to buy".
5. A card given by `give()` is refused with "{name} was not bought in this buy step".
6. A card bought on turn 1 is still held on turn 3 (`to_turn3`). Unbuying it is refused with the same "was not bought in this buy step" text.
7. Api: in `api_s1`, Blue buys and then calls `action("unbuy_card", ...)`. CP is restored. Then `undo` brings the card back with CP debited.
8. Api: the Red viewer calling `unbuy_card` with a Blue uid during Blue's buy step is refused by the viewer guard, and the text does not contain the card name.
9. After buy, unbuy, buy, the new card's uid differs from the first one (`card_seq` is not rolled back).

---

## Update 2: Hide unaffordable cards from the shop

**Behaviour.**
- `extra["shop"]` now lists only:
  - card ids the team currently holds (the value is the existing held-where marker), and
  - unheld ids with cost ≤ the team's current CP (the value is None).
- New `extra["shop_hidden"]` is an int: the number of buyable ids of that team that are not held and cost more than CP.
- Both keys appear only where `shop` appears today: the buyer's view and `"all"`, during the buy phase.

**Engine/Api.** This is a change to `api._view` only. Chip counts in the UI are derived from the shop keys.

**Privacy.** Unchanged: the enemy gets neither key.

**Undo and migration.** None.

**Edge cases.**
- With CP 0 the shop holds only held cards.
- The one-copy rule still makes held ids show as held, never as buyable.

**Acceptance tests.**
1. `api_s1` (Blue CP 6). Every Blue view shop id that is not held has cost ≤ 6. `shop_hidden` equals the count of Blue buyable ids with cost > 6.
2. Blue buys THAAD and has CP 1 left. The shop keys are exactly the 13 Blue cost-1 ids plus `"thaad"` (held). `shop_hidden == 77`.
3. The Red viewer during Blue's buy step has no `shop` key and no `shop_hidden` key.
4. After `unbuy_card` of THAAD, the shop again equals the test 1 set.

---

## Update 3: End-of-turn out-of-supply check

**Behaviour.** When `end_turn` rolls the game over to the next turn (after `check_influence_win` and initiative, before `turn += 1`), it evaluates both teams:

- `engine.unit_can_fire(cat, u) -> bool`: True if the unit has ANY weapon (every category: lrs, close, torpedo, intercept/ADA, BMD, including weapons given by attached cards) that is not switched off and whose supply slot is None (unlimited) or > 0. (User decision 2026-12-17: "all weapons".) Unattached cards do not count.
- `engine.team_out_of_supply(state, cat, team) -> bool`: True when both of these hold:
  - no living, can_play unit of the team passes `unit_can_fire`; and
  - the team has no logistics supply left. "Logistics supply left" means a living, can_play logistics unit with `s1 ≥ 1` exists, and some other living own unit has a finite weapon slot (any category) below its starting value.

Results:
- Both teams out: `winner = "tie"`, `win_reason = "supply"`. The event is "Both teams are out of supply: the game is a tie".
- One team out: winner is the other team, `win_reason = "supply"`. The event is "{Loser} is out of supply: {Winner} team has won, GG", for example "Red is out of supply: Blue team has won, GG".
- Neither team out: the rollover continues as today.

AP never ends the game. The check runs only at rollover, never mid-turn and never in the buy step.

**Summary.**
- `game_summary` must not call `other_team("tie")`. For a tie: the banner is "The game is a tie" and the reason is "Both teams are out of supply".
- For a one-sided result, the banner stays as today and the reason is "{Loser} is out of supply".

**Api.** After a tie, every refused action reads "The game is over: it is a tie". The existing text stays for a team win.

**UI.** Use a neutral banner style for a tie.

**Privacy.** Public.

**Undo.** Undoing the `end_turn` restores the game without a winner.

**Save migration.** None. Old saves never hold `"tie"`.

**Edge cases.**
- Annihilation in the same action still takes priority, because it is decided in `after_action` before `end_turn` runs.
- An influence win at rollover takes priority over supply.
- A team with only subs (unlimited torpedoes) is never out.
- A team with SOF (unlimited close) is never out.

**Acceptance tests.**
1. `unit_can_fire`:
   - True for "blue:1 Alpha" fresh;
   - False after all its close and lrs slots are set to 0;
   - True for a sub with unlimited torpedoes;
   - True for "blue:1:1 Delta" with `ada_long` 0 but `ada_close` > 0 (ADA counts); False once every one of its finite slots is 0 (if a slot is unlimited, True).
2. `game(["1 Alpha"], ["1 Fox"])`, with Red's 1 Fox slots set to 0 and no Red logistics. Ending the last activation of the turn sets `winner == "blue"`, `win_reason == "supply"`, and the event "Red is out of supply: Blue team has won, GG".
3. Same setup with both sides at 0: `winner == "tie"` and the event "Both teams are out of supply: the game is a tie". `game_summary` gives the banner "The game is a tie".
4. Red's slots are 0 but Red has a living logistics unit with `s1 ≥ 1`: no winner, and the turn increments.
5. Red's slots are 0 mid-turn while Red still has an activation to play: no winner after each `end_turn` that does not roll over.
6. Api: after the tie, `action("move_unit", ...)` is refused with "The game is over: it is a tie". `undo` clears the winner.
7. With AP 0 for both teams and supply left: no winner at rollover.

---

## Update 4: Space satellites can only be intercepted by a type 2 ship's air defense and PATRIOT/BMD weapons

**Data.** Both `space_satellites` and `red_space_satellites` get this in their detection profile:
`"only": {"unit_types": ["blue_ship2", "red_ship2"], "weapons": ["aegis"], "bmd": true}`.
Add to the card text: "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept this card."

**Engine.**
- `cards.responder_allowed(cat, u, w, prof) -> bool`. It returns True if the profile has no `only`. Otherwise it returns True if any of these holds:
  - the unit type is in `unit_types` and `w` is one of its intercept weapons;
  - `w` is in `weapons`;
  - `prof["only"]["bmd"]` is true and weapon `w` has `bmd` True (this covers PATRIOT, THAAD, and the BMD weapons on DDG and T-55).
- In `_check_defense` the order is: kind rule, then `only`, then `require_can_intercept`, then not-yet-defended (update 8), then supply.
- Refusal: "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept {name}", where name is the card name.
- The same check applies to every unit row in the intercept pool against the card.
- Card intercept rows (F-22, CAP) against a satellite are refused with the same text.
- PATRIOT rolls at its normal intercept rating of 14, not its BMD roll.

**Privacy.** No change.

**Undo.** Normal.

**Migration.** None. Catalogue data is loaded fresh.

**Acceptance tests.**
1. Red uses `red_space_satellites` against Blue. Responding with "blue:1:1 Delta" `ada_long` is refused with the text above, naming the Red card.
2. Responding with "blue:DDGX-101" `intercept` is accepted. Use `Dice(<detect ≤5>, <intercept ≤ rating>)`: the card is detected and intercepted.
3. Responding with "blue:DDG-56" `aegis` is accepted.
4. A PATRIOT card attached to a Blue unit and using weapon `patriot` is accepted, and the event shows a rating of 14.
5. Blue `space_satellites` against Red: "red:1:1 Kilo" `red_ada` is refused. "red:T-55-102" `ada1` and `ada2` are both accepted.
6. An intercept pool row with "blue:1:1 Delta" against `red_space_satellites` is refused with the same text.
7. `responder_allowed` returns True for the Delta against a profile without `only` (for example red_cap).

---

## Update 5: Hide CAP/fighter nullify-aviation options when the enemy has no such card

**Scope.** These are the options that contain a nullify effect whose target tags include "aviation": f22 option 0, cap option 0, valkyrie option 1, and red_cap option 0. Card exclusions such as Blue CAP and F-22 skipping unmanned cards apply.

**Engine.**
- `cards.options_off(state, cc, card) -> list[int]` returns the indexes of in-scope options for which `_nullify_candidates` among REVEALED enemy cards is empty. Unrevealed enemy cards never count, so no hidden information leaks.
- `_plan` refuses straight after the option is parsed: "No revealed enemy aviation card to nullify".

**View.** `card_view` adds `options_off` (a list) for the owner view only. The UI disables those option buttons and shows the same text as a hint.

**Undo and migration.** None.

**Acceptance tests.**
1. `rich()`-style game with no Red aviation card: `options_off` for a given Blue `cap` is `[0]`. `use(cap, {"option": 0})` is refused with "No revealed enemy aviation card to nullify".
2. Give Red `b52` without revealing it: the same refusal, and `options_off` is still `[0]`.
3. Reveal `b52`: `options_off == []` and option 0 is accepted.
4. Red has only an unmanned aviation card, revealed: Blue CAP option 0 is still off, because unmanned is excluded.
5. Valkyrie: `options_off == [1]` while no aviation card is revealed. Option 0 is not affected.
6. The Red viewer's view of a Blue card has no `options_off` key.

---

## Update 6: ADA supply spent after detection

**Behaviour.**
- The detect roll is free. Only when detection succeeds and the intercept roll is made does the responding weapon spend 1 supply.
- Declaring a response still needs the weapon to have ≥ 1 supply, so the existing refusal stays.
- This applies to every detection response. Unlimited weapons spend nothing.
- UI hint text: "Detection is free. If it succeeds, the intercept costs 1 supply."

**Engine.** In `detection_check`, move the spend from before the detect roll to just before the intercept roll.

**Acceptance tests.**
1. A detection miss leaves the responder's slot unchanged. Example: Blue detects Red `red_cap` with "blue:1:1 Delta" `ada_long` using `Dice(6)`, which fails against detect 5.
2. A detection hit followed by an intercept roll lowers the slot by exactly 1, whether the intercept hits or misses.
3. A responder slot at 0 is refused at declaration with the existing text.

---

## Update 7: CAP as an interceptor

**Data.** `cap` and `red_cap` get `"cap_intercept": {"attempts": 2, "roll": 12, "vs_tags": ["aviation"]}`. Add to the text: "Can intercept enemy aviation card strikes: up to 2 rolls at 12 per turn."

**Engine.**
- Intercept rows `{"card": uid, "attempts": n}` (the same shape as F-22 rows) are accepted for a CAP card.
- `_card_intercept_row(state, i, defending_teams, taken, attacker_tags=None, cc=None)` and `_intercept_pool(..., attacker_tags=None, cc=None)` take the new parameters. `_check_defense` passes the striking card's tags. Unit strikes pass None.
- Refusals, in order:
  1. the card is unknown or not on a defending team: "Unknown card: {uid}"
  2. `attacker_tags` is None, or does not intersect `vs_tags`: "{name} can only intercept enemy aviation card strikes"
  3. the card is destroyed, discarded or nullified: "{name} has only 0 intercept roll(s) left"
  4. `n > left`: "{name} has only {left} intercept roll(s) left"
- **Budget (user decision 2026-12-17: "2 intercept rolls per turn"):** a CAP card has 2 intercept rolls per turn in total, which may be split across several strikes in the same turn. Card keys `cap_rolls_turn` (int|None) and `cap_rolls_used` (int, default 0); `left = 2 - cap_rolls_used` if `cap_rolls_turn == turn` else 2. CAP cards do NOT use a `defended_turn` mark.
- Rating: the base is 12 through `card_roll_parts("intercept")`, so network and AEW&C +3 apply.
- On resolution the rolls made are added to the budget (`cap_rolls_turn = turn`, `cap_rolls_used += n`) and the card is revealed through `_pool_reveal`. There is no HP, AP or status change.
- Armed F-22 rows are not limited per turn.
- `pending_card_incoming` and `_redact_pending` add `"tags"`.
- `card_view` shows `intercept_rolls_left` (int) for CAP cards in the owner view only.

**Undo.** Normal.

**Migration.** setdefault `cap_rolls_turn` None, `cap_rolls_used` 0.

**Acceptance tests.**
1. Red uses an aviation strike card (for example `red` b52-type, revealed or not) against Blue. Blue commits `{"intercepts": [{"card": cap, "attempts": 2}]}` with `Dice(..., 12, 13)`: one intercept succeeds, the event shows "≤12", the CAP is revealed, and its `intercept_rolls_left` is 0.
2. Budget split: first strike uses `attempts: 1`; a second aviation strike in the same turn with `attempts: 1` is accepted; a third with `attempts: 1` is refused with "{CAP name} has only 0 intercept roll(s) left". After a first strike using 1, `attempts: 2` is refused with "{CAP name} has only 1 intercept roll(s) left".
3. Attempts 3 is refused with "... has only 2 intercept roll(s) left".
4. A CAP row against a unit LRS (`lrs(g, "red:T-55-102", ...)`) is refused with "... can only intercept enemy aviation card strikes".
5. A nullified CAP is refused with "... has only 0 intercept roll(s) left".
6. With AEW&C used: the rating text shows "(intercepts on ≤15 (base 12, Airborne early warning and control +3)".
7. On the next turn the same CAP has 2 rolls again.

---

## Update 8: Per-unit fired and defended marks

**Behaviour.**
- A unit fires in at most one attack per turn and makes at most one defence per turn.
- One attack may combine LRS and close assault rows by the same unit.
- Marks are set at resolution for every row with shots or attempts > 0:
  - `long_range_strike`, `close_combat` attackers and `_resolve_attack` set `fired_turn = turn`;
  - close-combat defenders that roll, the detection responder, and intercept pool units set `defended_turn = turn`.
- **Checks:**
  - at declaration (`declare_lrs`, `declare_close`, `declare_attack`) and again at resolution, through `engine.require_not_fired(state, u)` with the text "{name} has already fired this turn";
  - at `commit_defense` and resolution, through `engine.require_not_defended(state, u)` with the text "{name} has already defended this turn".
- Rows with 0 shots are neither checked nor marked.
- Fixed return fire (SOF) is exempt and not marked.
- Torpedo/ASW actions are not limited.
- `cancel_pending` sets no marks.

**View.** Each unit gets `fired_this_turn` and `defended_this_turn` booleans (public). The UI greys out marked units in the picker.

**Undo.** Restores the snapshot, marks included.

**Migration.** setdefault None.

**Acceptance tests.**
1. "red:T-55-103" fires LRS, then declaring a second LRS with it in the same activation is refused with "T-55-103 has already fired this turn". After `next_turn` it can fire again.
2. "red:T-55-102" defends against a Blue card detection, then a second detection response with it in the same turn is refused with "T-55-102 has already defended this turn".
3. One `declare_attack` with LRS and assault rows for "blue:1 Alpha" is accepted. `fired_turn` is set once.
4. A 0-shot row for a fired unit is accepted.
5. MARSOC/SEAL fixed return fire defends twice in one turn without refusal, and `defended_turn` stays None.
6. `cancel_pending` after a declaration leaves `fired_turn` None.
7. The view for both teams shows `fired_this_turn` True after test 1.

---

## Update 9: Attachment cards attach only in the buy step they are bought in

**Behaviour.**
- A card with `bought_turn` not None and `legacy_attach` False can be attached only when phase is `"buy"`, `buy_team` is its owner, and `bought_turn == turn`. Otherwise the refusal is "{name} can only be attached in the buy step it was bought in".
- Attached cards can never move.
- Cards with `bought_turn` None (umpire-given) or `legacy_attach` True keep the V0.92 timing rules.
- `end_buy` refuses while the team holds unattached attach cards bought this step: "Attach {names} to a unit before you finish buying", with names joined by ", " in uid order.
- `buy_card` adds a final check: "{name} can't be bought: no {Team} unit can carry it", which applies when `_check_attachable` fails for every living own unit.

**Umpire.** The new edit `card_attach {card, unit}` attaches regardless of timing. Its private event is "Umpire attached {name} to {host}".

**Migration.** A save without a `trackers` key (pre-0.93) gets `legacy_attach = True` on every card whose host is None.

**View.** `bought_turn` and `legacy_attach` appear in the owner view only.

**Acceptance tests.**
1. `buy_game()`: Blue buys THAAD and calls `end_buy`, which is refused with "Attach THAAD to a unit before you finish buying". After attaching, `end_buy` is accepted.
2. Two unattached cards give "Attach {A}, {B} ..." in uid order.
3. A card bought on turn 1 and left unattached (umpire skip through `card_attach` not used, or migrated): attaching in engage is refused with the timing text.
4. A `give()` card attaches in the engage phase during own activation (V0.92 rule).
5. Migrating a V0.92 save with an unattached `ugv`: `legacy_attach` is True, and it can still be attached in engage.
6. Umpire `card_attach` works in engage, and the event is visible to the owner and the umpire only.
7. A team with no unit that can carry the card: `buy_card` is refused with the carry text.

---

## Update 10: Move only units of the acting task force

**Behaviour.** This is already enforced by `require_acting` in `move_unit`. Joint fires with a live same-team modifier stays the only exception. No code change.

**Acceptance tests.**
1. Moving a unit of a non-acting Blue task force is refused with the existing `require_acting` text.
2. Moving an enemy unit is refused.
3. With joint_fires live, the same-team non-acting unit can move.
4. `resupply` outside phase `"resupply"` is refused with the existing text.

---

## Update 11: Submarine and ASW position tracker

**State.** `trackers[team][item] = [{"pos": "C07", "turn": 3}, ...]`. History is kept, and the last entry is the current position.

**Items.**
- `"unit:{uid}"` for the team's living subs (blue_sub_virginia, blue_sub_ohio, red_sub_sui, red_sub_shang).
- `"card:{uid}"` for held, in-play cards with id in: helo_asw, red_helo_asw, uuv_attack, red_uuv_attack, uuv_defense, red_uuv_defense, uuv_isr, red_uuv_isr, unmanned_boats.
- Helo ASW cards give two items, `"card:{uid}:1"` and `"card:{uid}:2"`.

**Labels.** The unit name, the card name, or "{name} cube {n}".

**Engine.**
- `engine.parse_grid(s)`:
  - regex `^\s*([A-Za-z]{1,2})\s*(\d{1,2})\s*$`, number 1 to 32, upper-cased, number zero-padded (so "c7" becomes "C07");
  - anything else is refused with "Position must be a map square from A01 to ZZ32, like C07".
- `engine.track_position(state, cat, cc, team, item, pos)`. Refusals:
  - "Unknown tracker item: {item}"
  - "{name} is destroyed" for a dead sub
  - "{label} is no longer in play"
- `engine.track_undo(state, team, item)` pops the last entry. It refuses with "Nothing to undo for {label}" when the history is empty.
- `engine.tracker_items(state, cat, cc, team) -> {item: label}`.

**Api.**
- `action("track", {"item", "pos"[, "team"]})` and `action("track_undo", {"item"[, "team"]})`.
- They are handled before the snapshot: no undo entry and no log, but the state is saved.
- Allowed in any phase. They are refused after game over with the standard text.
- The team is the viewer's team. The umpire must pass `team`; without it: "Choose a team for the tracker". With no viewer: "Hand the screen to a team first".
- Game `undo` keeps the current `trackers`.

**Privacy.**
- `trackers` goes into `PRIVATE_KEYS`.
- The view key `tracker` holds the viewer's team only, `{}` for nobody, and both teams for `"all"`.
- `summary["trackers"]` reveals both teams after game over.

**Acceptance tests.**
1. `parse_grid("c7") == "C07"`. `parse_grid("ZZ32") == "ZZ32"`. "A33", "AAA1" and "" are refused with the exact text.
2. Track a Red sub at "D12" and then "E12": the history has 2 entries with the turn. `track_undo` leaves "D12".
3. The Blue viewer sees no Red tracker data.
4. Helo ASW gives two cube items with independent histories.
5. Game `undo` after a tracked move keeps the tracker.
6. A destroyed sub is refused with "{name} is destroyed".
7. The game-over summary includes both teams' trackers.

---

## Update 12: Testing

**New invariants in tests/invariants.py.**
- S16: marks are None or ≤ turn.
- P10: tracker views contain only the viewer's own items.
- P11: the shop contains no unaffordable unheld card, and `shop_hidden` is consistent.
- P12: owner-only card keys (`options_off`, `intercept_rolls_left`, `bought_turn`, `legacy_attach`) never appear in the enemy view.
- S18 (in `check_progress`): no unattached bought attach card outside its buy step.
- T3: no new lrs/close record names a unit already fired this turn.

**Simulation.**
- Recover with unbuy or attach when `end_buy` is refused.
- Buy from the shop.
- Probe fired and defended refusals.
- Exercise tracker actions.
- The undo comparison uses canon without trackers.
- New `EVERY_KIND` keys: `unbuy_card`, `track`, `refused:fired`, `refused:defended`, `refused:end_buy_unattached`.

**Pair sweep.**
- `options_for` filters out `options_off`.
- `intercept_rows` skips units that have already defended and adds CAP rows.
- `responders` are filtered by `only`.

**Budget.** About 100 s. If the suite runs over, cut simulation games from 300 to 250.

---

## Existing tests that must change

**Repeated fire or defence in one turn (update 8).** Split each across turns, or use a fresh unit:
- tests/test_engine.py:346, :348 (test_lrs_uses_network_penalty)
- tests/test_cards.py:495, :503 (test_detection_destroys_card at :489)
- tests/test_card_pairs.py:610 (test_pair_14_hypersonic at :584)
- tests/test_card_pairs.py:777, :780 (test_pair_19_ads_blocks at :761)
- tests/test_cards_stage4.py:358, :363 (test_bmd_roll_only_when_ballistic at :348)
- tests/test_cards_stage4.py:618 and :652 (the patriot block run inside test_every_card_every_branch at :1714)

**End-of-turn supply (update 3).** tests/test_cards.py:659 (test_nullify_expiry_turn_vs_permanent): add "1 Alpha" to Blue.

**end_buy with an unattached bought attach card (update 9).** Attach before `end_buy`:
- tests/test_cards.py:153 (test_s4_grants_carry_to_next_window)
- tests/test_cards.py:244, :266-267 (test_buy_step_handoff_and_undo)
- tests/test_red_cards.py:849, :904, :993
- tests/test_stage7.py:401 (test_shop_reasons_private)

**Aviation nullify with no revealed target (update 5).** Give and reveal an enemy aviation card:
- tests/test_cards_stage4.py:127 (in test_option_level_detection at :121), :765, :773-782, :808
- tests/test_card_pairs.py:490, :496
- tests/test_card_pairs.py:570-580 (test_pair_13_cap_damaged_then_destroyed)
- tests/test_red_cards.py:274 (test_use_state_and_second_use[red_cap]) and :214 (test_every_red_card_every_branch[red_cap], setup_play)

Part A lines :153, :158, :176, :251, :260 and :322 already reveal their targets and stay as they are.

**Satellite responders not allowed (update 4).** Switch to DDGX-101, T-55-102 or DDG-56 aegis:
- tests/test_card_pairs.py:495 (the KILO case)
- tests/test_cards_stage4.py:1435-1442
- tests/test_red_cards.py:22 (DELTA_ADA used by defense_for ~:178)
- tests/test_red_cards.py:417 (test_blue_detects_red_cards)

**Detection-miss supply (update 6).** Re-check supply asserts near tests/test_cards.py:503.

---

## Browser checklist

1. Remove a card from the cart, then undo.
2. The shop hides unaffordable cards and shows the hidden count.
3. The tie banner uses the neutral style.
4. The satellite responder list only offers allowed units.
5. Option buttons are disabled with the hint.
6. The detection hint text is updated.
7. CAP intercept rows work.
8. Fired and defended units are greyed out.
9. `end_buy` is blocked with the attach message.
10. The tracker panel shows only own items and survives undo.

---

## Open questions (each with a recommended default)

1. Is THAAD included as a BMD interceptor? Default: yes.
2. What rating does PATRIOT use against satellites? Default: 14.
3. Does the T-55 count both ada1 and ada2? Default: yes.
4. What are CAP's intercept numbers? Default: 2 rolls at 12.
5. Do intercept weapons and cards count as "can fire"? Answered 2026-12-17: yes, all weapons count.
6. Are torpedo and ASW actions limited per turn? Default: no, unlimited.
7. Is fixed return fire limited? Default: no, it is exempt.
8. Should the umpire get an edit to clear fired/defended marks? Default: no.
9. Is the tracker revealed at game over? Default: yes.
10. Do umpire-added cards keep the old attach rules? Default: yes.

### Critical Files for Implementation
- /home/thomas/projects/lcip/lcip/engine.py
- /home/thomas/projects/lcip/lcip/cards.py
- /home/thomas/projects/lcip/lcip/api.py
- /home/thomas/projects/lcip/data/cards.json
- /home/thomas/projects/lcip/web/app.js
- /home/thomas/projects/lcip/tests/invariants.py
- /home/thomas/projects/lcip/tests/test_simulation.py
---

## User decisions after the spec (2026-12-17), these override the text above
1. CAP: "2 intercept rolls per turn" = a per-turn budget of 2 rolls (update 7 amended).
4. Out of supply: "all weapons" count as ammo, ADA/intercept/BMD included (update 3 amended). Open question 5 is answered: yes.
6. Tracker: "only reveal histories at the end of the game to other team but reveal to friendly units" = the owning team sees its own tracker at all times; the enemy sees it only in the game-over summary (as specified in update 11).
