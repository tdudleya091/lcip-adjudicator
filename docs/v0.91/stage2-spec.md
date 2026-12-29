# LCIP Adjudicator V0.91, stage 2 spec: hidden shots (pending engagements)

Written by the project-management agent. Binding decisions are in decisions.md (pass-the-screen handoff). Stage 1 is done.

## Overview
Long-range strikes (LRS) and close combat become a two-step **pending engagement**:
1. **Declare.** The acting team declares its shots. Only the attacker's side is checked. Nothing is spent and no dice are
   rolled. The declaration is stored in `state["pending"]`.
2. **Hand off.** A full-screen handoff screen appears: "Hand the screen to the Red player".
3. **Defend.** The defender sees only the incoming shot totals. They commit intercepts (LRS) or return fire (close
   combat), seeing only their own supply.
4. **Resolve.** The engine runs the **existing** `long_range_strike` / `close_combat` with the stored declaration and the
   defender's commitment. Supply, AP and dice work exactly as in stage 1.
5. **Results.** Every roll is shown to both players, then the screen goes back to the acting team.

Hiding is done **on the server**, in `Api._view()`, based on a **viewer**: the team that last confirmed a handoff. On one
shared screen this is a courtesy, not security. The guarantee is that hidden values never appear in the JSON sent to
the page, including in browser fallback mode.

**Torpedo and ASW stay immediate.** The defender has no choice to make in either, so a handoff would hide nothing.

## Engine (`lcip/engine.py`)

### Refactor
Old function signatures keep working, and the existing engine tests don't change.
- `check_ap(state, n, what)`: runs the check from `spend_ap` (same message). `spend_ap` calls it first.
- `_lrs_lines(state, cat, attacks) -> (lines, demand)`: the existing attack-validation loop from `long_range_strike`,
  moved unchanged (including "Enter at least one shot").
- `_close_side(state, cat, attackers, d) -> (side, demand)`: the existing attacker loop from `close_combat`, moved unchanged.

### New state field: `state["pending"]`
It is `None`, or holds only ids and ints:
```
{"kind": "lrs", "attacker": "blue", "defender": "red",
 "attacks": [{"shooter": uid, "weapon": key, "target": uid, "shots": int>0}]}   # normalised; zero-shot lines dropped
{"kind": "close", "attacker": "blue", "defender": "red",
 "attackers": [{"unit": uid, "shots": int>0}], "target": uid}
```
There is no "stage" field. The viewer is tracked by the API, so a reload always shows the handoff again.

### New functions
- **`require_no_pending(state)`:** raises "A {long-range strike|close assault} is waiting for {Red}. Resolve or cancel it
  first".
  - Call it at the top of `require_phase`. That covers LRS, close combat, ASW, torpedo, resupply, move and end_engagements.
  - Also call it in `end_turn`, `set_round_order` and `adjust_initiative`.
  - In `umpire_edit`, call it only for `active_tf`, `order` and `phase`. Every other umpire edit is allowed.
- **`declare_lrs(state, cat, attacks)`:**
  1. `require_phase(state, "engage")`.
  2. `_lrs_lines`, then `check_supply` on the attacker's demand only.
  3. `check_ap(state, number of distinct shooters, "Long-range strike")`.
  4. Set `pending`.
  5. Return the event "Blue declares a long-range strike: 5 shot(s) at 2 target(s). Waiting for Red to choose intercepts."
- **`declare_close(state, cat, attackers, target)`:**
  1. `require_phase(state, "engage")`, then `require_ready` on the target.
  2. `_close_side`, then `check_supply` for the attackers and `check_ap(state, 1, "Close assault")`.
  3. Set `pending` and return an event like the one above.
- **`commit_defense(state, cat, p, rng=None)`:**
  1. If nothing is pending, raise "No engagement is waiting".
  2. Store `pend` and set `state["pending"] = None` **first**, so the inner `require_phase` passes.
  3. LRS: `return long_range_strike(state, cat, pend["attacks"], p.get("intercepts", []), rng)`.
  4. Close: `return close_combat(state, cat, pend["attackers"], {"unit": pend["target"], "shots": p.get("shots", 0)}, rng)`.

  Everything is checked again by the existing code. If anything raises, `Api.action` rolls back the snapshot, so the
  engagement stays pending.
- **`cancel_pending(state)`:** raises if nothing is pending. Otherwise clears it and returns "Blue cancels the long-range
  strike: nothing spent".
- **`pending_incoming(state)`:** the summary the defender is allowed to see.
  - LRS: `[{"target": uid, "name": str, "shots": total}]`, summed per target in the order targets first appear.
  - Close: `{"target": uid, "name": str, "attackers": [{"unit": uid, "name": str}], "shots": total}`.

### What is checked when
| Check | Declare | Resolve |
|---|---|---|
| Phase; shooter ready and acting; target ready and an enemy; weapon kind; whole numbers; "at least one shot" | yes | yes (again) |
| Attacker supply | yes | yes |
| Enough AP | yes (`check_ap`) | charged (`spend_ap`) |
| Defender units, team and supply; return-fire weapon | no | yes |
| Supply or AP spent, dice rolled | **never** | yes, exactly as in stage 1 |

### Private events (to stop the log leaking supply)
- Extend `ev` to `ev(kind, text, team=None, public=None)`. If `team` is set, the event is private to that team.
- Use it for `resupply` (public text: "{src} resupplied {dst}").
- Use it for umpire **supply** edits on units (public text: "Umpire edited {name}'s supply").
- Combat results stay public. They show shots declared, never the supply left.

### Data
`new_game` adds `"pending": None`; `migrate` adds it with `setdefault`.

## What each viewer sees
Perspective `P` is `"all"` in umpire mode or once the game has a winner. Otherwise it is `Api._viewer`: `"blue"`,
`"red"`, or `None` (neutral). "Own" means `unit.team == P`.

| Data in `_view` | Own units | Enemy units | Neutral (P = None) | Umpire / game over |
|---|---|---|---|---|
| HP, max HP, alive, type, category, ASW, detect | shown | shown (public on the table) | shown | shown |
| Weapon ratings (`roll`, `base_roll`) | shown | shown (printed on counters; the network penalty is public) | shown | shown |
| `supply` dict | shown | `null` | `null` | shown |
| `supplies[].value` | shown | key removed (`cap` stays) | removed | shown |
| `weapons[].left` | shown | key removed (because `null` would mean ∞) | removed | shown |
| `messages` | shown | `["Supply hidden"]` (or `["UNIT DEAD"]`) | same | shown |
| `hidden` flag | `false` | `true` | `true` | `false` |
| `pending` | attacker: the full declaration plus `incoming`; defender: only `{kind, attacker, defender, incoming}`, with no shooters, weapons, per-unit split or ratings | | `{kind, attacker, defender}` | full |
| Log and action events with a `team` | the full text | the `public` text, or dropped if there is none | `public` | full |
| AP, CP, network, influence, initiative | shown to everyone | | | |

### Decisions
- **LRS defender:** learns only "N incoming at DDG-56". Naming the shooters or weapons would reveal which attacker units
  spent supply.
- **Close-combat defender:** learns the attacking units' names (they are next to it on the map) and the total shots, but
  not each unit's share.
- **The screen team:** whose turn it is to hold the screen.
  - The pending engagement's defender, while one is pending.
  - `None` during turn-order selection or after a win.
  - Otherwise the acting task force's team.
- **Viewer reset:**
  - After each successful action, if the screen team changed, set `_viewer = None` and show the handoff screen.
  - `new_game`, `load_game` and `undo` also reset the viewer.
  - Consecutive task forces from the same team keep the viewer.
- **"View my team":** either team can view its own supply at any time through a handoff. The next change of screen team
  resets the view.

## API (`lcip/api.py`)

### New endpoint `handoff(team)`
This is not an action: there is no undo, log or save.
- `team` must be `"blue"`, `"red"` or `None`. Anything else raises "Team must be blue or red".
- It sets `_viewer`, **locks umpire mode**, and returns `_view()`.

### `Api.action`
New action kinds:

| Kind | Payload | Engine call / log title |
|---|---|---|
| `declare_lrs` | `{attacks: [{shooter, weapon, target, shots}]}` | `engine.declare_lrs`; "Long-range strike declared" |
| `declare_close` | `{attackers: [{unit, shots}], target}` | `engine.declare_close`; "Close assault declared" |
| `commit_defense` | `{intercepts: [{unit, weapon, attempts}]}` for LRS, or `{shots}` for close | `engine.commit_defense`; logged as "Long-range strike" / "Close combat" under the acting task force |
| `cancel_pending` | `{}` | `engine.cancel_pending`; "Engagement cancelled" |

**Remove** the `lrs` and `close` kinds, because they would bypass the hiding. The engine functions themselves stay.

**Guards** (RuleError, checked before the undo snapshot is taken):
- `declare_*` needs `P` to be the acting team or `"all"`; otherwise "Hand the screen to {Blue} first".
- `commit_defense` needs `P` to be the defender or `"all"`; otherwise "Hand the screen to {Red} first".
- `cancel_pending` is refused when `P` is the defender (and not the umpire): "Only the attacking team or the umpire can
  cancel".
- After a win, only `umpire` and `cancel_pending` are allowed.

**Undo:**
- `commit_defense` does **not** push an undo snapshot. One Undo after a result therefore goes back to before the
  declaration, so the defender can never redo a choice after seeing the dice.
- A player pressing Undo while an engagement is pending gets "An engagement is waiting for Red. Use Cancel instead". The
  umpire may undo.

**Event redaction:** returned events go through `_redact_events(events, P)`, using `P` computed **after** the viewer reset.

### `_view()` additions
- Adds `viewer` (= `P`), `screen_team`, and `pending` in its redacted form.
- Units go through `_redact_unit(view_unit, P)` and the log through `_redact_events`.
- The raw `pending` must never pass through the `**g` spread unredacted.

## UI (`web/app.js`, `style.css`)
1. **Gate in `renderGame()`:** if `GAME.viewer === null && GAME.screen_team`, show only `handoffScreen(GAME.screen_team)`.
   Nothing else is drawn behind it.
2. **`handoffScreen(team)`:** a full-page, opaque panel in the team colour.
   - "Hand the screen to the Red player", plus the subtitle "Blue has declared a long-range strike." when the defender is
     taking over.
   - Button "I am the Red player: continue", which calls `call('handoff', team)`.
   - When an engagement is pending and `team` is the defender, a second button "Blue: cancel the strike" calls
     `act('cancel_pending')`.
3. **Declaration forms:**
   - `lrsPanel()` keeps the shooter → target → shots rows and drops the intercept section. Target options show only name
     and HP.
     - Button: "Declare strike → hand to Red (1 AP per firing unit, charged when resolved)".
     - Hint: "Red will choose intercepts without seeing your shooters or supply."
   - `closePanel()` keeps the attacker rows. The target shows only name and HP. Drop the return-shots input and the enemy
     supply hint. Button: "Declare assault → hand to Red (1 AP)".
4. **Pending banner:** "⏳ Blue long-range strike waiting for Red".
   - The attacker or umpire also sees "5 shots at 2 targets" and a **Cancel engagement** button.
   - While an engagement is pending, the action panel is replaced:
   - **`defensePanel()`** when the viewer is the defender:
     - LRS: an Incoming list ("5 incoming at DDG-56 (2/2 HP)"), then intercept rows using
       `weaponGroups(defender, 'intercept', false)` showing the defender's own ratings and supply.
       - Hint: "Every attempt costs supply even if not needed. The best rating rolls first. You will not see hits or misses
         until it resolves."
       - Button: "Commit intercepts and resolve". Zero attempts is allowed.
     - Close: "1 Fox is assaulted by 1:1 Bravo, 1 Alpha: 4 shots incoming", then a return-shots input with the
       defender's own rating and supply (or "cannot fire back"), then "Commit and resolve".
   - Otherwise: "Waiting for Red", with a "Hand the screen to Red" button (`call('handoff', null)`, which leads to the gate).
5. **Results screen:** after `commit_defense`, a full-page `resultsScreen(events)` titled "Strike result" / "Assault
   result", showing every roll, with a **Continue** button. Continue leads to the gate, which hands the screen back to the
   acting team. `lastEvents` keeps the results for the side panel.
6. **Unit cards when hidden:** supply shows `?/cap` and weapons show "supply hidden". `left(w)` returns 'hidden' when
   `w.left === undefined`. Umpire −/+ buttons only appear when the unit is not hidden.
7. **Header:** "View as Blue" / "View as Red" buttons (`call('handoff', null)`, then the gate for that team). While
   peeking (`viewer !== screen_team`), the action panel says only "Viewing as Red. Hand back to Blue".
8. **Umpire bar:** the full pending line ("Pending: Blue LRS, DDG-56 5×LRS → T-54-573 …, waiting for Red") with
   **Cancel engagement**, and the note "Umpire mode shows hidden information. Handing the screen to a player locks it."
9. **Subs tab:** add null guards (`u.supply && …`).

## Data and migration
- `pending: None` in `new_game`; `migrate` adds it with `setdefault`. No scenario-file change.
- A game saved mid-engagement loads behind the handoff screen, and the attacker can cancel from there.
- Save files on disk keep the full state, which is fine: they aren't shown on the shared screen.

## Acceptance criteria
1. Declaring an LRS or close assault spends no supply or AP and rolls no dice. It sets `pending` and shows the handoff
   screen.
2. While an engagement is pending:
   - Every other player action is refused with "…is waiting for Red. Resolve or cancel it first".
   - So are umpire edits to `active_tf`, `order` and `phase`. Other umpire edits still work.
3. The defender's view (and the page) contains no attacker supply, shooter, weapon or per-unit shot count. It shows only
   per-target totals (LRS), or attacker names and a total (close combat).
4. The attacker's view contains no enemy supply values, `left` values or supply messages, including in target lists and
   the log.
5. With the same dice, declare + commit gives the same events (after the declaration event), the same units and the same
   AP as the one-step functions.
6. Resolution charges AP as in stage 1 and spends all declared supply, the defender's included.
7. Invalid defender input (over supply, wrong team) gives an error and leaves the engagement pending and unchanged.
8. The attacker or the umpire can cancel before resolution, and nothing is spent. The defender can't cancel.
9. One Undo after a result restores the state from before the declaration. Players can't Undo while an engagement is
   pending.
10. A game saved mid-engagement loads with the engagement intact, behind the handoff screen.
11. Torpedo and ASW resolve immediately, as in stage 1.
12. The umpire sees everything, and any handoff locks umpire mode.
13. The other team sees resupply log lines only as "X resupplied Y".

## Test list (tests/test_engine.py, using `Dice` and `game()`)
| Test | Checks |
|---|---|
| `test_declare_lrs_spends_and_rolls_nothing` | Empty `Dice()`; supply and AP unchanged; `pending` normalised, zero-shot lines dropped |
| `test_declare_validates_attacker_only` | "needs 2", "same team", "not in … which is acting" and "Not enough action points" raise and leave `pending` as None; an over-supplied defender does **not** raise |
| `test_commit_lrs_matches_one_step` | Two games with `Dice(3,15,20,7,5)`: one-step vs declare+commit give equal events, units and AP |
| `test_commit_close_matches_one_step` | Same, with `Dice(2,19,1,4)` |
| `test_commit_bad_defense_keeps_pending` (Api) | Over-supplied intercepts give an error; `pending`, supply and AP are unchanged |
| `test_pending_blocks_other_actions` | ASW, torpedo, move, declare, end_engagements, end_turn, initiative, set_round_order and umpire active_tf/phase/order raise; an umpire HP edit works |
| `test_cancel_pending_spends_nothing` | Also: "No engagement is waiting" when nothing is pending |
| `test_migrate_adds_pending` | Also: declare, then a new `Api` on the same `Storage` loads with the engagement pending and `viewer` None |
| `test_attacker_view_has_no_enemy_supply` (Api) | After `handoff("blue")`, each red unit has `supply is None`, no `left`/`value` keys, and `messages == ["Supply hidden"]`; blue values are present |
| `test_defender_view_has_no_attacker_supply` (Api) | After declare and `handoff("red")`: blue units are hidden; `pending` has exactly `{kind, attacker, defender, incoming}`; `json.dumps(view["pending"])` contains no "shooter", "weapon" or blue supply numbers |
| `test_viewer_resets_when_screen_team_changes` (Api) | After declare, viewer is None and all units are hidden; a same-team end_turn keeps the viewer |
| `test_declare_and_commit_need_the_right_viewer` (Api) | "Hand the screen to Red first"; the defender can't cancel |
| `test_one_undo_reverts_whole_engagement` (Api) | Also: a player's undo while pending is refused; the umpire's undo is allowed |
| `test_umpire_sees_all_and_handoff_locks` (Api) | |
| `test_resupply_event_private_in_log` (Api) | Red's view of Blue's resupply shows only the public text |
| `test_lrs_close_kinds_removed` (Api) | `action("lrs", …)` gives "Unknown action lrs" |
| `test_api_roundtrip_and_undo` (**updated**) | Replace the `lrs` action with `handoff("blue")`, `declare_lrs`, `handoff("red")`, `commit_defense {intercepts: []}`, `handoff("blue")`, then the same supply and undo checks |

All other existing tests pass unchanged.

## Assumptions to confirm with the user
1. The LRS defender sees only "N incoming at {target}".
2. The close-combat defender sees the attacker names and the total shots, but not each unit's shots.
3. Enemy HP, unit types and ratings stay visible. Only supply is hidden.
4. Every LRS and assault goes through a handoff, even when the defender has nothing to respond with. Skipping it would
   reveal that.
5. Torpedo and ASW stay immediate.
