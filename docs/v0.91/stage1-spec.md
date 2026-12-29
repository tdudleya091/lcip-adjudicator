# LCIP Adjudicator V0.91, stage 1 spec: Turns, Command Points, Action Points, Tactical Network, Influence

Written by the project-management agent. Binding decisions are in decisions.md.

## Overview
Stage 1 adds the rules that the cards (stages 3–4) will build on:
1. **Wording:** the UI says **Turn** where V0.9 said "Round". A task force's own go is an **activation**:
   "▶ TF Miami is acting", with an **End activation** button.
2. **Command points (CP):** per team. They are stored, shown, granted on a schedule and editable by the umpire.
   Nothing spends them yet.
3. **Action points (AP):** in mode `per_tf`, `team` (a shared pool) or `off`. Attacks, assaults, resupply transfers
   and a new **Move** action spend them.
4. **Tactical network:** a cube count per team that lowers LRS and intercept ratings. All rating checks go through one helper.
5. **Natural 1 always succeeds**, on every d20 success check.
6. **Influence meter:** −10 to +10. Blue wins at +10 and Red wins at −10, checked as soon as the value changes.

All changes still go through `Api.action`, so undo, autosave and the log keep working. Undo snapshots are deep copies,
so they restore AP, CP, cubes and influence automatically.

## Data model (game state, `engine.new_game`)
| Field | Type / default | Notes |
|---|---|---|
| `command_points` | `{"blue": int, "red": int}`, default 0/0 | Taken from `scenario.command_points.start` |
| `cp_grants` | `[{"turn": int, "blue": int, "red": int}]`, default `[]` | Copied from the scenario |
| `ap_rules` | `{"mode": "off"\|"per_tf"\|"team", "per_turn": int}`, default `{"mode":"off","per_turn":0}` | `mode` is forced to `"off"` if the AP are optional and the players declined |
| `ap_pool` | `{"blue": int, "red": int}`, default 0/0 | Only used in `team` mode |
| `task_forces[i]["ap"]` | int, default 0 | Only used in `per_tf` mode |
| `network` | `{"blue": 0, "red": 0}` | Cube counts, ≥ 0 |
| `influence` | int, default 0 | Clamped to [−10, 10] |
| `win_reason` | `None \| "initiative" \| "influence"` | Set together with `winner` |

`new_game` fills the AP to full (`refill_ap`). Turn 1 has no grants, because grant turns must be ≥ 2.

## Engine functions (lcip/engine.py)
Constants: `INFLUENCE_MIN, INFLUENCE_MAX = -10, 10`; `NETWORK_KINDS = ("lrs", "intercept")`.

### Rolls
- `network_penalty(cubes)`: 0 if cubes ≤ 1, 4 if cubes ≤ 3, otherwise 7.
- `effective_roll(state, u, w)`: **the single place that turns a weapon into a rating.**
  - It returns `w["roll"]`, minus `network_penalty(state["network"][u["team"]])` when the weapon's kind is in `NETWORK_KINDS`.
  - The result can be below 1.
  - Stage 3 card modifiers will plug in here.
- `succeeds(r, value)`: returns `r == 1 or r <= value`.
- Every success check uses `succeeds()`:
  - LRS shots and intercepts, rated with `effective_roll`
  - the interceptor pool sort, which uses `effective_roll`
  - close-combat shots for both sides (`effective_roll`; close combat isn't penalized now, but this is where cards will plug in)
  - torpedoes (`effective_roll`)
  - ASW detect and kill (`succeeds(dr, detect)`, `succeeds(ar, ASW_KILL_ROLL)`)
- **Event text:** show the effective value. When it differs from the base, show both, e.g. `hits on ≤9 (base 13, network −4)`.
  When the value is below 1, add `(natural 1 only)`.
- **Natural 1 applies to all rolls.** All current ratings are ≥ 4, so this changes no existing result.

### Action points
- `ap_payer(state)` returns `(holder_dict, key, label)` or `None`:
  - `None` when the mode is `off`.
  - `per_tf`: `(active_tf, "ap", tf name)`.
  - `team`: `(state["ap_pool"], team, "Blue pool")`.
- `ap_left(state)` returns the AP left, or `None`.
- `spend_ap(state, n, what)`:
  - Does nothing if the mode is `off` or `n == 0`.
  - If `n > left`, raises `RuleError("Not enough action points: {what} costs {n} AP, {label} has {left} left")`.
  - Otherwise subtracts and returns `[ev("ap", "{what}: {n} AP spent, {left} left ({label})")]`.
- `refill_ap(state)`:
  - `per_tf`: sets every task force's `ap` to `per_turn`.
  - `team`: sets both pools to `per_turn`.
- `begin_turn(state)`:
  - Runs `refill_ap`.
  - Applies every grant whose turn equals `state["turn"]`, logging e.g. "Turn 3: Blue +8 CP (23), Red +8 CP (23)".
  - It is called **only** from `end_turn` at the rollover, after `turn += 1`.
- **AP refill at the start of each new turn, in both modes.** Re-running `set_round_order` does **not** refill.
- **What costs AP.** Each action checks its rules and supply first, then calls `spend_ap` before any spending or rolling.
  The AP events come first in the result.
  - `long_range_strike`: 1 AP per **distinct shooter unit** with shots > 0. Intercepts cost nothing.
  - `close_combat`: 1 AP per assault. Return fire costs nothing.
  - `asw_attack`: 1 AP.
  - `torpedo_attack`: 1 AP, charged even if the ASW search sinks the sub first.
  - `resupply`: 1 AP per transfer.
- **New `move_unit(state, cat, uid)`:**
  - Only in the engage phase, and the unit must pass `require_ready` and be in the acting task force.
  - Spends 1 AP and returns "{name} moves: move it on the map".
- **New `require_acting(state, u)`:** raises "{name} is not in {tf}, which is acting".
  - Used for LRS shooters, close-combat attackers, the ASW hunter, the torpedo sub and the moved unit.
  - V0.9 never checked this; only the UI limited the choices.

### Influence and winning
- `change_influence(state, delta, source)`:
  - Clamps the meter to [−10, 10].
  - Logs "{source}: influence {old} → {new}".
  - Then calls `check_influence_win`.
- `check_influence_win(state)`:
  - At ≥ 10, sets winner = blue; at ≤ −10, winner = red. Sets `win_reason` to `"influence"`.
  - Emits "Blue reaches +10 influence: game over".
  - It runs immediately on every change.
- `end_turn`: checks influence first, then `check_initiative`, and sets `win_reason` to match.
  - Initiative keeps its V0.9 behaviour: it is checked only at End activation.

### New `umpire_edit` variants (update the docstring)
- `cp {team, value}`: whole number, no cap.
- `ap {tf, value}` in `per_tf` mode, or `{team, value}` in `team` mode. When AP are off, raises "Action points are off in this game".
- `network {team, value}`: whole number, no cap. The event shows the new penalty.
- `influence {value}`: clamped to [−10, 10], then `check_influence_win`.
- `turn` and `active_tf` do **not** refill AP or grant CP.
- `reopen` also clears `win_reason`.

### Migrating V0.9 saves
- `migrate(state)` uses `setdefault` to add every field in the data model table above.
- It also sets `phase` to `"engage"` and each task force's `ap` to 0.
- `win_reason` becomes `"initiative"` if there is already a winner, otherwise `None`.

### Wording changes in engine messages
- "Round {n} order" → "Turn {n} order"
- "{tf} has the turn" → "{tf} is acting"
- "Round … complete … in round …" → "Turn …"
- `require_phase`: "Set the turn order for this turn first" and "Engagements are finished for this activation"
- `set_round_order`: "…at the start of a turn"
- `resupply`: "which has the turn" → "which is acting"
- `umpire_edit active_tf`: "{tf} is now acting"
- In close combat, "Round {k}" → "Exchange {k}"
- Function names and action kinds (`set_round_order`, `round_order`, `end_turn`) stay the same.

## API (lcip/api.py)
- `new_game(scenario_name, options=None)`:
  - `options = {"action_points": bool}`.
  - If the scenario's `action_points.optional` is set and the option isn't true, AP are off.
  - The start log says whether AP are on or off.
  - Calls `engine.new_game(cat, sc, game_id, use_ap=…)`.
- `load_game`: uses `engine.migrate(...)`.
- `action`:
  - New kind `"move"`, which calls `engine.move_unit(...)`.
  - The `end_turn` title becomes "{tf} ends its activation".
  - There is no player action for influence, CP or the network: those go through the umpire only.
- `_validate_scenario` must **keep and check** the new keys (it currently rebuilds the dict and drops them):
  - `command_points.start.{blue,red}`: ints ≥ 0.
  - `grants`: `{turn ≥ 2, blue ≥ 0, red ≥ 0}`, turns unique, sorted.
  - `action_points.mode` is `off`, `per_tf` or `team`; `per_turn` ≥ 1 unless off; `optional` is a bool.
  - Missing keys default to CP 0/0, no grants, AP off.
- `_view()` adds:
  - `ap_left` and `ap_payer` (the label or null)
  - `network_penalty: {blue, red}`
  - for each weapon: `roll` = the effective value, plus `base_roll`

## UI (web/app.js, style.css)
- **Wording:**
  - Turn instead of Round in the header, saved-games list, order panel ("Turn N: set the task force order", "Start turn N") and log (`T3 · TF Miami`).
  - "▶ {tf} is acting".
  - The button is "End activation".
  - In the umpire bar: "Acting task force", and the "Turn" input.
- **Header adds:**
  - An AP chip, e.g. `AP 2/3 · TF Miami` or `AP 7/11 · Blue pool`.
  - `CP Blue 15 · Red 10`.
  - `Network Blue 0 · Red 2 (−4)`.
  - `Influence +3 (Blue wins +10 · Red wins −10)`.
  - The winner banner says why the game was won (influence or initiative).
  - In per-TF mode, each task-force tab shows its AP.
- **Actions:**
  - A new **Move** tab with a unit select and a "Move a unit (1 AP)" button.
  - Every action button shows its AP cost.
- **Unit cards:** show `≤ 9 (base 13)` when a rating has been changed.
- **Umpire bar:** number inputs for CP (Blue/Red), cubes (Blue/Red) and influence. For AP: one input per task force, or one per team pool.
- **Starting a game:** when a situation's AP are optional, a dialog asks "Use action points this game? (11 per team per turn)".
- **Editor:**
  - Command points: start values for Blue and Red, and a grant list (turn, Blue +, Red +).
  - Action points: mode, per-turn amount, and "Players choose on/off when starting".
- **README:** update the wording and add notes on AP, the network, natural 1 and influence.

## Scenario data (data/scenarios.json → `"version": 3`)
| Situation | Command points | Action points |
|---|---|---|
| S1 | start 6/6, no grants | per_tf 3 |
| S2 | start 15/15, +8/+8 at turns 3 and 5 | team 11 |
| S3 | start 5/5, +5/+5 at turns 3 and 5 | per_tf 3 |
| S4 | start Blue 15 / Red 10, Blue +5 and Red +9 at turns 2 and 4 | per_tf 3 |
| S5 | start 0/0, no grants | team 11, optional |
| S6 | start Blue 20 / Red 30, Blue +8 and Red +10 at turns 3 and 5 | per_tf 3 |

JSON shape for each scenario:
- `"command_points": {"start": {"blue": N, "red": N}, "grants": [{"turn": T, "blue": N, "red": N}]}`
- `"action_points": {"mode": "...", "per_turn": N, "optional": bool}`

## Acceptance criteria
1. No visible text says "Round" for the full pass. The header shows "Turn N" and "▶ TF X is acting", and the button reads "End activation".
2. In S4: CP start at 15/10, are 20/19 at turn 2 and 25/28 at turn 4, and turn 3 grants nothing.
3. In S1, a task force with 3 AP gets three 1-AP actions. The 4th is refused with "Not enough action points…", and the state is unchanged (no supply spent, no dice rolled).
4. A strike with two shooter units (one firing 3 shots) costs exactly 2 AP. Intercepts are free.
5. In S2, Blue's task forces share 11 AP per turn, and both pools refill to 11 at the turn rollover.
6. Starting S5 asks about AP. "No" means the AP mode is off and nothing is charged.
7. Undo restores AP, CP and the previous state exactly.
8. With 2 Red cubes, a Red LRS rated 14 hits on ≤10; with 4 cubes, on ≤7. Blue is unaffected, and close-combat and torpedo ratings are unchanged.
9. A rolled 1 succeeds even when the effective rating is ≤ 0.
10. Influence reaching +10 (by umpire edit or a change) ends the game immediately as a Blue win by influence; −10 is a Red win. Values are clamped to the range.
11. Players cannot change CP, AP, cubes or influence. Umpire edits are logged and can be undone.
12. A V0.9 save loads and plays with AP off, CP 0, no cubes and influence 0.
13. Saving a situation in the editor keeps its CP and AP settings. Invalid values give a clear error.
14. Attacking with a unit outside the acting task force is refused.
15. All 21 existing tests pass. One message assertion is updated ("has the turn" → "is acting").

## Test list (tests/test_engine.py)
Extend `game(blue, red, blue2=(), ap=None, cp=None)` so it merges `action_points` and `command_points` into the scenario.

| Test | What it checks |
|---|---|
| `test_network_penalty_bands` | 0 and 1 cubes → 0; 2 and 3 → 4; 4 and 9 → 7 |
| `test_effective_roll_only_penalizes_lrs_and_intercept` | Only LRS and intercept drop, and only for the team with the cubes |
| `test_lrs_uses_network_penalty` | Red at 2 cubes, T-55 LRS 14: a roll of 11 misses, 10 is on target |
| `test_intercept_uses_network_penalty` | Red at 4 cubes, T-52 intercept 12 → 5: a roll of 6 fails and the target is hit |
| `test_natural_one_always_succeeds` | Red at 4 cubes, T-76 intercept 4 → −3: a roll of 1 still intercepts; an ASW detect roll of 1 succeeds |
| `test_ap_per_tf_spend_and_refuse` | 3 AP spent on ASW, torpedo and move; the 4th action raises with no dice rolled (empty `Dice()`) |
| `test_lrs_ap_counts_distinct_shooters` | Two lines from one shooter plus one from another cost 2 AP |
| `test_close_combat_costs_one_ap_return_fire_free` | An assault costs 1 AP and return fire is free |
| `test_resupply_costs_one_ap_per_transfer` | Each transfer costs 1 AP |
| `test_ap_refill_at_turn_rollover_not_on_reorder` | AP refill at the turn rollover, but not when the order is re-set |
| `test_team_pool_shared_across_task_forces` | One Blue pool is shared; Red's is untouched |
| `test_ap_off_charges_nothing` | No AP are charged when the mode is off |
| `test_action_requires_acting_task_force` | A unit outside the acting task force can't attack |
| `test_cp_start_and_grants` | S4 values at turns 2 and 4; an umpire `turn` edit grants nothing |
| `test_umpire_edits_cp_ap_network_influence` | Includes the "Action points are off" error |
| `test_influence_clamps_and_wins_immediately` | +12 is clamped to 10 and Blue wins by influence; a reopened game re-ends at the next `end_turn`; Red side too |
| `test_end_turn_checks_influence_before_initiative` | Influence is checked first |
| `test_migrate_v09_save` | A V0.9 state migrates and can play a strike |
| `test_validate_scenario_keeps_and_checks_cp_ap` (Api) | The keys survive a save; a bad mode, negative CP, a grant at turn 1 and duplicate turns are rejected |
| `test_s5_optional_ap_choice` (Api) | `False` turns AP off; `True` gives team mode with 11 |
| `test_api_move_action_and_undo_restores_ap` (Api, S1) | Move works and Undo restores the AP |
| `test_presets_are_valid` (updated) | S2 is team mode; S6 CP are 20/30 |

## Assumptions to confirm with the user
1. Situation 5 has 0 CP, and its action points are opt-in.
2. Both the initiative track and the influence meter are kept (could they be merged?).
3. AP refill at the start of each turn, not when each task force begins acting.
4. LRS AP are counted per strike: a unit firing in two separate strikes pays twice.
5. Move is only allowed during Engagements, and only for the acting task force.
6. Influence at ±10 ends the game immediately; initiative is still checked only at End activation.
7. Natural 1 applies to all d20 success rolls.
8. There is no upper limit on cubes or CP.
9. Umpire `turn` and `active_tf` edits don't trigger grants or refills.
