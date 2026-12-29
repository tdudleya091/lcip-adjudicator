# LCIP Adjudicator V0.91, stage 4 spec: the remaining 75 cards

Written by the project-management agent. The binding user decisions are in `docs/v0.91/decisions.md`. This spec cites a decision only where that file contains it. Everything else in this spec is either the stage-3 design already in the code or a proposed default, and the proposed defaults are collected under "Open questions" at the end. Stages 1 to 3 are done.

## Overview
- **`data/cards.json` grows from 16 cards to 91.** The 75 new entries are given below as exact JSON.
- **Six new effect handlers**, all in `lcip/cards.py`: `dice`, `direct_damage`, `damage_host`, `spawn_unit`, `opposed_roll` and `card_interceptor`. `hand_random` was already built in stage 3, so the seven planned stage-4 handlers are now all present.
- **Six small schema mechanisms**:
  - a card-level `check`;
  - a `detection` profile on a single choice option;
  - unit selection after the roll, `select.when = "after"` (gap 3a);
  - `on_turn_start` effects for deployed cards;
  - a `resist` field (NGAD);
  - a `bmd_roll` on card weapons (PATRIOT).
- **Enforcement of the `shield`, `nullify` and `block` modifier kinds** (gap 3b).
- **Reaction cards used out of turn** through the existing "View as" handoff, plus armed card interceptors in the defense panel (gap 3c).
- **The stage-2 privacy model is unchanged.** Red never sees an unplayed Blue card, its effect on unit stats, or Blue's CP. The new rules for state that could leak are under "Hidden information".

Binding decisions used here:
- #1: V-BAT has no effect except that it can be intercepted.
- #2: GPI cancels the −8 hypersonic BMD penalty.
- #3: F-22 succeeds on ≤12.
- #4: influence runs from −10 to +10.
- #5: AP costs.
- #7: a natural 1 always succeeds.
- #8: cards have HP and die with their host.
- Map effects work as "roll, apply what the app tracks, print a table instruction".
- Cards are bought only at turns 1, 3 and 5.
- Red sees Blue's cards only after they are played.
- Cards are Blue only.

---

## 1. Schema additions (`lcip/cards.py`, `CardCatalog._validate` / `_check_effect`)

All new fields default so that the 16 existing cards load unchanged.

| Where | Field | Meaning and validation |
|---|---|---|
| card | `check` = null | Card-level gate: one d20, rolled after detection and before any effect. On failure nothing in `effects` runs, and the log shows "Card X: rolled 15 > 14, no effect". 1 to 20. Add `check` and `resist` to `DEFAULTS` and `FIELDS`. |
| card | `resist` = [] | `[{"by": card_id, "delta": int}]`. When the named enemy card tries to nullify this card, the roll it needs changes by `delta`. `by` must be a known id; check it after all cards are loaded. |
| card.select | `when` = `"before"` | `"before"`: units are picked in the use payload (stage 3, as GPS spoofing does). `"after"`: picked in a follow-up step once the dice have rolled (section 4a). |
| card.select | `count` | May be `null` (any number, 0 or more) only when `when == "after"`. With `"before"` it stays an exact count, as in stage 3. |
| choice option | `detection` = absent | The same shape as the card-level profile, used only when this option is chosen. A card may not have both a card-level and an option-level profile (validation error "detection: give it on the card or on its options, not both"). |
| attach_bonus.weapons[] | `bmd_roll` = absent | A whole number from 1 to 20. Used instead of `roll` when the roll context is ballistic (section 2.7). |
| modifier | `blocks` | Required when `kinds` contains `"block"`: `network_add` \| `ap_loss` \| `intercept` \| `actions`. |
| modifier | `count` = null | For `block` and `shield` only: how many times it triggers before it is removed. null means unlimited while it lasts. |
| modifier | `shield_check` | Required when `kinds` contains `"shield"`, 1 to 20. It is deliberately not called `check`, because `_check` would roll it at use time. |
| modifier | `consume` = null | For `shield`: `"discard"` discards the source card after it has triggered. |
| modifier | `against` | Adds the value `"own_card"`: the player picks one of their own cards (payload `own_card`) whose tags meet `pick_tags`. |
| modifier | `pick_tags` | Required with `against: "own_card"`: the tags the picked own card must have. |
| modifier | `categories` | Already used by `add_modifier`. Now also validate that each entry is a known unit category. |
| nullify | `tags: []` | An empty list means any card. Update `_nullify_candidates`. |
| resupply | `categories` = null | Now **enforced** in `_plan_resupply`: each unit's category must be in the list. |
| resupply | `each`/`total` | Both may be left out when `source == "host"`: amounts are then limited only by the host's supply and by caps. |
| unit type (units.json) | `fixed_return_fire` = absent | When the unit defends in close combat, it always returns exactly this many shots. Its supply is unlimited, and the defender's input is ignored. |

**Changes to the constants:**
- `MOD_KINDS` gains `"block"`.
- `REQUIRED` gains:
  - `dice: (count, roll, success)`;
  - `spawn_unit: (unit_type, name)`;
  - `opposed_roll: (win, lose)`;
  - `card_interceptor: (attempts, roll)`.
  - `direct_damage` and `damage_host` have no required fields (`amount` defaults to 1, `target` defaults to `"selected"`).

**New validation rules:**
1. An effect that refers to `"selected"` (`units`, `against` or `target`) on a card with `select.when == "after"` must have **no** own `check`. Gate it with the card-level `check` or with the choice's `check`.
2. `dice.success` and `dice.fail` may not contain `choice`, `dice` or `card_strike`.
3. `spawn_unit.unit_type` must exist in units.json and have the card's team.
4. `opposed_roll.win` and `opposed_roll.lose` follow the same rule as dice branches.

**Changes to `form_spec`:**
- `select` is passed through as now, including `when`. The UI must not draw an `"after"` select in the use form.
- New `needs` entries:
  - `own_card: {tags}`, from a modifier with `against: "own_card"`;
  - `nullify` is now also collected from `dice.success` (it becomes a priority pick list, section 3.6).
- `spec["check"]` is the card-level check. Each option also carries `detection`.
- `spec["hands"]` = card-level detection, or any strike. The per-option value is `option.hands` = option detection or a strike in that option.

---

## 2. New effect handlers

Common to all handlers:
- The handler runs after its effect's own `check` (if any).
- `ctx` is the stage-3 dict.
- "Public" means an event with no `team`. "Private" means `ev(kind, text, team=owner, public=…)`.
- The card was revealed when it was used, so every event below is public unless it says otherwise.

### 2.1 `dice`
Parameters: `count` (number of d20), `roll` (the value each die must make), `success` (effects), `fail` (effects, default []).

1. **Value per die:**
   - `v = roll`;
   - plus live `card_check` modifiers of the owner whose `card_tags` match the card's tags;
   - plus live `nullify`-kind modifiers of the owner, if `success` contains a `nullify`;
   - reveal the sources of any modifier used.
2. **Roll** `count` d20 in order. Successes are dice with `succeeds(r, v)`. Failures are the rest.
3. **Event:** "Unmanned hacking: rolled 3, 15, 9, 13 vs ≤13: 3 successes".
4. **Run every effect in `success` once** with `ctx["times"] = len(successes)` and `ctx["dice"] = sorted(successes)`. Then run every effect in `fail` once with `ctx["times"] = len(failures)`. `times` scales each handler as follows:
   - `nullify`: count × times. The dice are assigned to targets (section 3.6).
   - `instruction`: skipped when times = 0, otherwise `{n}` in the text is replaced by times.
   - `damage_host`: amount × times.
5. **No branches:** if `times` is 0 for both branches, the only event is the roll line.

### 2.2 `direct_damage`
Parameters: `amount` = 1, `target` = `"selected"`.
- Each unit in `plan["units"]` gets `engine.damage(u, events, amount)`.
- Units already destroyed are skipped with "{name} already destroyed".
- Used by Maritime mines and Scatterable mines, with the `check` on the effect.

### 2.3 `damage_host`
Parameter: `amount` = 1 (× `times` inside a dice branch).
- `engine.damage(host, events, n)`.
- If the host dies, `sweep` destroys the card with it.
- If the card has no live host: "{card}: no host, no effect".

### 2.4 `spawn_unit`
Parameters: `unit_type`, `name`.

**State change:**
- Builds a new unit `{"id": f"{owner}:{name}", "name", "team": owner, "type": unit_type, "hp": type hp, "supply": {slot: start}, "spawned_by": card uid}`.
- If the id is taken, it adds " 2", " 3" and so on.
- Puts the unit in `state["units"]`, and appends its id to the units of the **acting** task force. The card is an action card, so its owner is acting.

**Event:**
- `instruction`: "TABLE: MARSOC HALO joins TF Miami: place its counter on the map".
- `_unit_view` already works from `cat.types`, so the new unit draws with no other change.
- Saved games load it, because the type is in units.json.

### 2.5 `opposed_roll`
Parameters: `win` (effects) and `lose` (effects).
- d20 for the owner, then d20 for the enemy. The owner wins only on a **strictly higher** roll.
- Event: "Signal management: Blue rolled 14, Red rolled 9: Blue wins". Then the `win` or the `lose` effects run.

### 2.6 `card_interceptor`
Parameters: `attempts` and `roll`.

**Arming:**
- State: `card["interceptor"] = {"left": attempts, "roll": roll, "until_turn": state["turn"]}`.
- Event: "F-22 escorts: 4 intercept rolls at ≤12 ready until the end of turn 3".
- `turn_reset` clears the interceptor once `until_turn < turn`.

**Use in a defense:**
- Any defense of the owner's team may add the row `{"card": uid, "attempts": n}` to `intercepts`. This covers unit LRS through `engine.commit_defense` → `long_range_strike`, and card strikes through `cards._check_defense`.

**`engine._intercept_pool`, for a row that has `card`:**
- The card must exist and belong to a defending team. Otherwise raise "Unknown card: {uid}", the same text as for an unrevealed card, so the uid can't be probed.
- The card must be in play and not nullified, with a live `interceptor` and `left ≥ n`. Otherwise raise "{name} has only {left} intercept roll(s) left".
- Pool entry: `{"unit": None, "card": c, "weapon": {"key": f"card:{uid}", "kind": "intercept", "label": name, "roll": roll, "supply": None, "card": uid}, "left": n}`.
- The entry is **not** added to the supply `demand`.

**Spending:**
- Add an `engine._spend_pool(state, pool)` helper and use it everywhere pools are spent: `long_range_strike` and `cards._resolve`.
- For a card entry it does `card["interceptor"]["left"] -= p["left"]`.

**`engine._fire`:**
- Replace `effective_roll` and `rating_text` on pool entries with `_pool_rating(state, p, ctx) -> (eff, text)`.
- For a card entry, use `cards.card_roll_parts(state, None, card, "intercept", roll)`. That covers the network penalty, team-wide intercept modifiers and `card_tags` modifiers such as AEW&C. Then add `("BMD", −bmd)` when `ctx["bmd_penalty"]`. GPI doesn't apply, because a card is not a unit.
- "Alive" for a card entry means the status is not DEAD and the card is not nullified.
- Reveal the modifier sources, as `reveal_sources` does.

### 2.7 Existing handlers: required changes
1. **`nullify`:**
   - `tags: []` matches any card.
   - Partial picks: the payload's `cards` list is a **priority list** of revealed candidates. The handler takes the first `count` entries that are still candidates, then fills any remaining count at random (`randint(1, n)`) from the other candidates.
   - Then apply section 3.6 (per-target deltas) and section 3.3 (shield) to each target.
2. **`_nullify_candidates`:** a `spent` card counts when `card.get("deployed")` is true (Helo ASW).
3. **`resupply`:**
   - enforce `categories`;
   - allow neither `each` nor `total` when `source == "host"`;
   - for `team: "enemy"`, the amount drained is exactly `each` and the payload amount is ignored. The event stays as in stage 3: private amounts, public "X drained 1 unit".
4. **`network_delta` and `roll_table`:** route every positive cube change on the **enemy** of the card's owner through `_add_cubes(ctx, team, delta, label)`, which applies the block in section 3.4.
5. **`ap_delta`:** with `who == "enemy"` and `delta < 0`, first check for an `ap_loss` block on the target team (section 3.4).
6. **`card_strike`:** when `bmd_penalty` is set, the roll context is `{"bmd_penalty": n, "ballistic": True}`.
7. **`engine.roll_parts`:** when `ctx.get("ballistic")` and `w.get("bmd_roll")`, add the part `(f"{label} BMD", w["bmd_roll"] − w["roll"])`. Example: "≤4 (base 14, PATRIOT BMD −2, BMD −8)". Unit LRS strikes are never ballistic (Open question 8).
8. **`hand_random`:** for `action` `discard` or `nullify`, apply the shield (section 3.3) to each picked card. `nullify`-kind modifiers apply to its check when `action == "nullify"`.
9. **`modifier`:**
   - `add_modifier` also stores `blocks`, `uses_left` (from `count`), `shield_check`, `consume` and `against_cards`. `against_cards` is `[plan["own_card"]]` when `against == "own_card"`, otherwise null.
   - Shield modifiers are always `while_active=True`.

---

## 3. Closing the stage-3 gaps

### 3.1 Card-level check, option detection, deployed cards (in `_resolve`)
The order inside `_resolve` becomes:
1. `spend_ap`;
2. mark the use (`used`, `spent`, charges);
3. if `defn["on_turn_start"]`, set `card["deployed"] = True`;
4. `detection_check` with the **effective profile** (option-level if the chosen option has one, else card-level);
5. if the card is still active: the card-level `check`, then `_run_effects`;
6. deferred selection (section 4a);
7. `sweep`.

`_needs_defender`, `_check_defense` and `pending_card_incoming` all use the effective profile.

### 3.2 `modifier_applies(state, m, team, kind, unit=None, target=None, tags=None, public=False, card=None)`
New rule:
- if `m.get("against_cards")` is not None and `card not in m["against_cards"]`, the modifier doesn't apply;
- skip `block` and `shield` modifiers whose `uses_left == 0`.

A caller that doesn't know the target card passes `card=None`, so modifiers scoped to one card stay out of rolls that aren't aimed at that card.

### 3.3 `shield` (gap 3b)
Helper: `_shielded(ctx, target_card) -> bool`.
- It looks for live `shield` modifiers of `target_card["owner"]`, using `modifier_applies(..., "shield", tags=target defn tags)`.
- It is called before a nullify, discard or hand_random nullify **from an enemy card** hits a card.

For the first matching shield:
1. Roll d20 ≤ `shield_check`.
2. On success, the hit is cancelled: "Logistics resiliency shields Expeditionary logistics: rolled 7 ≤ 12, attack nullified".
3. On failure: "… rolled 15 > 12, the shield fails".
4. Either way, decrement `uses_left`, and if `consume == "discard"`, call `discard_card` on the source card.

Shields are automatic, because the shielded team isn't at the screen. Detection by enemy *units* is not a card attack, so shields don't apply to it.

### 3.4 `block` (gap 3b)
| `blocks` | Hook | Effect |
|---|---|---|
| `network_add` | `_add_cubes` | The modifier's team is the team gaining cubes. The whole attempt is cancelled: "Self-healing network blocks Red's attempt to add 3 cubes". |
| `ap_loss` | `_h_ap_delta` (enemy, delta < 0), checked at use time, including `next_turn` | "Network resiliency blocks the AP loss". |
| `intercept` | `_intercept_pool` (unit rows) and `cards._check_defense` (a detection response with an intercept weapon) | `RuleError` "{unit} can't intercept this turn ({label})". |
| `actions` | new `engine.require_not_blocked(state, u)`, called in `_lrs_lines` (shooter), `_close_side` (attacker), `asw_attack` (hunter), `torpedo_attack` and `cards._plan` torpedo `own_sub` (sub), `move_unit` and `resupply` (source) | `RuleError` "{unit} can't act this turn ({label})". Free defender actions are **not** blocked: return fire, intercepts and detection responses. |

`network_add` and `ap_loss` decrement `uses_left`. When it reaches 0, the modifier is removed.

### 3.5 `nullify` kind (gap 3b)
`nullify`-kind modifiers change the value of every roll that nullifies a card:
1. The `check` of a `nullify` effect, of a `choice` whose **chosen** option contains a `nullify`, of a card-level check on a card whose effects contain a `nullify`, or of a `hand_random` with `action: "nullify"`. Use `team = rolling card's owner` and `tags = rolling card's tags`, as in `_check`'s `card_check` loop, and reveal the sources.
2. The value of each die in `dice` when `success` contains a `nullify`.
3. `detection_check` when `on_detect == "nullify"`.
   - Collect the responder team's modifiers whose kinds intersect `{"card_attack"}`, plus `"nullify"` when the profile nullifies. Count each modifier once.
   - Pass `card=card["uid"]` so that `against_cards` modifiers (CAP option B) count.

### 3.6 Per-target deltas (CAP option B, EA-18, NGAD `resist`)
`_target_delta(state, cc, rolling_card, target_card)` is the sum of:
- live `nullify`-kind modifiers of the rolling team with `against_cards` containing the target;
- the target definition's `resist` entries whose `by` equals the rolling card's id.

**When the check is a single die:**
- `_check` stores `ctx["last_check"] = (r, v)`.
- For each target with a non-zero delta, the hit lands only if `succeeds(r, v + delta)`. Otherwise: "NGAD resists: rolled 7 > 6".
- No new die is rolled. A natural 1 still lands.

**With `dice`:**
- Targets with a negative delta are ordered first.
- Each target takes the lowest unused success die that also meets `v + delta`.
- A target with no such die is skipped ("resists").

### 3.7 `on_turn_start` (Helo ASW)
- `end_turn(state, cc=None, rng=None)` → `begin_turn(state, cc, rng)` → `_card_turn_reset(state, cc, rng)` → `cards.turn_reset(state, cc, rng)`. Api passes nothing; tests pass `Dice`.
- At the end of `turn_reset`, run `on_turn_start` for every card that is `deployed`, not DEAD, not nullified and (if attached) has a living host, in uid order.
- The ctx has an empty plan. The events are public, because a deployed card was revealed when it was used.

---

## 4. Gaps (a) and (c): interaction flows

### 4a. Map-area effects: select the units after the roll
This is the default already shown to the user: the app prints the instruction, then the player selects the enemy units it applies to.

**Engine:**
- In `_run_effects`, an effect that refers to `"selected"` on a card with `select.when == "after"` is not run. Its dict is appended to `ctx["deferred"]`.
- After the effects, if `ctx["deferred"]`:
  - `state["pending"] = {"kind": "card_select", "attacker": owner, "defender": owner, "card": uid, "payload": plan, "deferred": [effect dicts]}`;
  - event (public): "Blue: select the units for Tactical cyber attack".
- If the gate failed, nothing is deferred and there is no follow-up step.
- `PENDING_NAMES["card_select"] = "card selection"`.
- `engine.commit_defense` refuses `card_select`.
- `cancel_pending` refuses it: "Select the units (or none) to finish Tactical cyber attack".
- `pending_incoming` returns `cards.pending_select_view(state)`: `{card_name, select}`.

**`cards.commit_select(state, cat, cc, units, rng=None)`:**
- Validation: no duplicate units; each is alive and in play, on the side given by `select.team`, and in `select.categories` if given; and `len ≤ count` when `count` is not null.
- Zero units is allowed.
- It clears `pending`, sets `plan["units"]`, runs the deferred effects (they carry no checks), sweeps and returns the events.

**Api:**
- New kind `card_select`, payload `{units: [...]}`.
- `_check_viewer`: `view in (pend["defender"], "all")`.
- No undo snapshot, as with `commit_defense`, so one Undo reverts the whole card use.
- Log title "Card: {name}".
- `_redact_pending`: the owner and the umpire get `{kind, attacker, defender, card_name, select}`; anyone else gets only the head.

**UI:** `pendingPanel` → `defensePanel` → a new `cardSelectPanel(pend)`:
- "Tactical cyber attack succeeded. Select the Red air defense units it applies to (any number)";
- checkboxes from `teamGroups(side, categories)`;
- an **Apply** button that sends `act('card_select', {units})`;
- `pendingBanner` text: "Blue is selecting units for Tactical cyber attack".

### 4c. Reaction cards out of turn, and card interceptors

**Reaction cards** are cards with `timing: "reaction"`: Maritime mines, Scatterable mines, Signal management and Ground sensors. The engine already allows them whenever nothing is pending, outside the buy step, at 0 AP.

**Header button:**
- Add a "Reaction card ({Team})" button.
- Shown when: no winner, no pending, the phase is `order`, `engage` or `resupply`, the team has buyable cards in `CARDS` (catalog-level, so it doesn't depend on the hand and leaks nothing), and `GAME.viewer !== team`.
- Click → `viewAs(team)`, with `GATE_TEAM = team` and a reaction flag. The gate reads "Hand the screen to the Blue player: reaction card".

**Peeking panel:**
- In `actionPanel`, the "peeking" branch (viewer ≠ screen team, no pending) shows `reactionPanel()`: the viewer's ready reaction cards, each with `cardUseForm`, or "No reaction cards ready".
- Below it, the existing "Hand back to {screen team}" button.
- After a use, the results show, then hand back.

**Server:** no new API rule.
- `_check_viewer` already requires the owner at the screen for `use_card` when nothing is pending.
- TEAM_ACTIONS and declarations still require the acting team, so the reacting team can't take any other action.

**While an engagement is pending**, reaction cards can't be played: `use_card` calls `require_no_pending`. The defense panel says so in a hint: "Reaction cards are played before the enemy declares or after it resolves".

**Card interceptors in the defense panel:**
- Both `defensePanel` (LRS) and `cardDefensePanel` add a "Cards" group to the interceptor select.
- One entry per own card with a live interceptor: `card|<uid>`, labelled "F-22 escorts (≤12, 4 left)".
- `read` sends `{card: uid, attempts: n}`.

---

## 5. The 75 cards

**Category totals (91):** purple 3 · red 27 · blue 30 · green 15 · yellow 16.

**Final file order:** requirements order, with the 16 existing cards moved into place.
- thaad, patriot, gator
- prsm, tomahawk, lrhw, hgv, gpi, uuv_attack, ugv, anti_tank, f22, cap, aewc, b1b, stealth_helo, b2, b52, ngad, sub_strike, naval_swarm, unmanned_helo, maritime_mines, deep_strikes, valkyrie, torpedo_attack, cas, anglico, joint_fires, scatterable_mines
- ea18, coord_degradation, unmanned_hacking, sfg_advisors, tactical_cyber_attack, psyop, pao, civil_affairs, sfab, cyber_exploit, signal_management, mef_info_group, false_death, attacking_ai, influence_ops, humanitarian_ops, combat_camera, self_healing_network, sigint, coord_deception, cut_the_link, blindspot, osint, gps_spoofing, ems_defense, attack_on_c2, tactical_cyber_defense, defensive_cyber, offensive_cyber, ems_attack
- marsoc_halo, combat_engineers, seal_insertion, unmanned_boats, expeditionary_log, heavy_lift, uuv_defense, logistics_resiliency, raider_sabotage, mine_clearing, host_nation_log, logistics_unmanned, riverine_squadron, active_denial, seaplane
- space_satellites, jstars, mux, ai_targeting, vbat, quadcopter, mdtf, u2, helo_asw, network_resiliency, behind_enemy_lines, ground_sensors, hab, mil_intel, uuv_isr, p8a

**How each card's kind, uses and tags were chosen:**
- Every value comes from requirements.md unless it is listed in Open questions 2, 3 and 7. Q2 covers tags that are inferred rather than stated in the notes.
- `kind` and `uses`: "once per turn" or "persistent" in the notes → `persistent` / `per_turn`.
- An attached card with no ability of its own → `uses: null`.
- Everything else → `temporary` / `once`.

### Purple
```json
{"id":"patriot","name":"PATRIOT","text":"Attach to one air defense unit: +1 HP and 4 intercept rolls: air defense at 1-14, ballistic missile defense at 1-12.","team":"blue","category":"purple","cost":4,"kind":"persistent","uses":null,"tags":["ada"],"attach":{"categories":["ada"]},"on_attach":[{"type":"attach_bonus","hp":1,"slots":[{"key":"s","label":"PATRIOT","start":4}],"weapons":[{"key":"patriot","kind":"intercept","label":"PATRIOT intercept","roll":14,"bmd_roll":12,"slot":"s","bmd":true}]}],"effects":[]},
{"id":"gator","name":"GATOR radar","text":"Attach to an air defense unit. Once per turn: all your air defense units' intercept values +4 this turn.","team":"blue","category":"purple","cost":1,"kind":"persistent","uses":"per_turn","tags":["ada"],"attach":{"categories":["ada"]},"effects":[{"type":"modifier","kinds":["intercept"],"delta":4,"who":"own","categories":["ada"],"duration":"turn"}]},
```
### Red
```json
{"id":"tomahawk","name":"Maritime Strike Tomahawk","text":"Attach to a ground unit: +2 HP and 4 LRS rolls at 1-13.","team":"blue","category":"red","cost":2,"kind":"persistent","uses":null,"tags":[],"attach":{"categories":["ground"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"Tomahawk","start":4}],"weapons":[{"key":"tomahawk","kind":"lrs","label":"Maritime Strike Tomahawk","roll":13,"slot":"s"}]}],"effects":[]},
{"id":"hgv","name":"Hypersonic glide vehicle","text":"4 LRS rolls at 1-17. The enemy's BMD intercept values are reduced by 8. Removed after use.","team":"blue","category":"red","cost":5,"kind":"temporary","uses":"once","tags":["hypersonic"],"effects":[{"type":"card_strike","shots":4,"roll":17,"bmd_penalty":8}]},
{"id":"uuv_attack","name":"UUV attack","text":"Unmanned. Attach to a naval unit. Once per turn: up to 2 torpedo attacks on enemy ships (range 2), hitting on 1-12. An ASW-capable target first searches for the UUV on 1-12.","team":"blue","category":"red","cost":4,"kind":"persistent","uses":"per_turn","tags":["uuv","unmanned","naval"],"attach":{"categories":["ship","sub"]},"effects":[{"type":"torpedo","shooter":"card","roll":12,"asw_detect":12,"attacks":2}]},
{"id":"anti_tank","name":"Anti-tank missile","text":"Attach to a ground unit: +6 to its close assault roll.","team":"blue","category":"red","cost":1,"kind":"persistent","uses":null,"tags":[],"attach":{"categories":["ground"]},"on_attach":[{"type":"attach_bonus","modifiers":[{"kinds":["close"],"delta":6,"units":"host","duration":"persistent"}]}],"effects":[]},
{"id":"f22","name":"F-22 escorts","text":"Fighter. Once per turn roll 1 die; on 1-12 choose: nullify 1 enemy aviation card that is not unmanned, or ready 4 intercept rolls at 1-12 against LRS this turn (an enemy fighter may first detect it on 1-8, then intercept it).","team":"blue","category":"red","cost":4,"kind":"persistent","uses":"per_turn","tags":["fighter","aviation"],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify 1 enemy aviation card (not unmanned)","effects":[{"type":"nullify","tags":["aviation"],"exclude_tags":["unmanned"],"count":1}]},{"label":"4 intercept rolls at 1-12 against LRS this turn","detection":{"by":["fighter"],"detect":8,"on_detect":"damage"},"effects":[{"type":"card_interceptor","attempts":4,"roll":12}]}]}]},
{"id":"cap","name":"Combat air patrols","text":"Fighter, 2 HP. Once per turn roll 1 die; on 1-13 choose: nullify up to 2 enemy aviation cards that are not unmanned; enemy attack rolls against 1 of your aviation cards -8 this turn; or reveal 1 naval hex and make 2 LRS rolls at 1-13. Enemy fighters or air defense detect it on 1-6, then intercept on 1-13 (-1 HP).","team":"blue","category":"red","cost":4,"kind":"persistent","uses":"per_turn","hp":2,"tags":["fighter","aviation"],"detection":{"by":["fighter","ada"],"detect":6,"intercept":13,"on_detect":"damage"},"effects":[{"type":"choice","check":13,"options":[{"label":"Nullify up to 2 enemy aviation cards (not unmanned)","effects":[{"type":"nullify","tags":["aviation"],"exclude_tags":["unmanned"],"count":2}]},{"label":"Enemy attacks on 1 of your aviation cards -8 this turn","effects":[{"type":"modifier","kinds":["card_attack","nullify"],"delta":-8,"who":"enemy","against":"own_card","pick_tags":["aviation"],"duration":"turn"}]},{"label":"Reveal 1 naval hex, then 2 LRS rolls at 1-13","effects":[{"type":"instruction","text":"Reveal all units in 1 naval hex."},{"type":"card_strike","shots":2,"roll":13,"targets":{"categories":["ship","sub"]}}]}]}]},
{"id":"aewc","name":"Airborne early warning and control","text":"Once per turn: +3 to your fighter cards' nullify and intercept values this turn. An enemy fighter detects it on 1-10.","team":"blue","category":"red","cost":4,"kind":"persistent","uses":"per_turn","tags":["aviation"],"detection":{"by":["fighter"],"detect":10,"on_detect":"damage"},"effects":[{"type":"modifier","kinds":["nullify","intercept"],"delta":3,"who":"own","card_tags":["fighter"],"duration":"turn"}]},
{"id":"b1b","name":"B-1B Lancer","text":"6 LRS rolls at 1-15. An enemy fighter must roll 1-8 to detect it, then intercept it, or it fires. Removed after use.","team":"blue","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["aviation","bomber"],"detection":{"by":["fighter"],"detect":8,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":6,"roll":15}]},
{"id":"stealth_helo","name":"Stealth helo","text":"Only if a FARP is on the map. Once per turn: 2 LRS rolls at 1-11. Enemy fighters or air defense must first roll 1-13 to detect it.","team":"blue","category":"red","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation"],"requires":{"confirm":"A FARP is on the map"},"detection":{"by":["fighter","ada"],"detect":13,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":2,"roll":11}]},
{"id":"b52","name":"B-52 bomber","text":"4 LRS rolls at 1-15. An enemy fighter must roll 1-9 to detect it, then intercept it, or it fires. Removed after use.","team":"blue","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["aviation","bomber"],"detection":{"by":["fighter"],"detect":9,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":4,"roll":15}]},
{"id":"ngad","name":"NGAD","text":"Unmanned. Roll 4 dice: each roll of 1-14 nullifies 1 enemy card. An enemy fighter must first roll 1-4 to detect it. Enemy Unmanned hacking needs a roll 7 lower to nullify it.","team":"blue","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["aviation","unmanned"],"detection":{"by":["fighter"],"detect":4,"on_detect":"damage"},"resist":[{"by":"unmanned_hacking","delta":-7}],"effects":[{"type":"dice","count":4,"roll":14,"success":[{"type":"nullify","tags":[],"count":1}]}]},
{"id":"sub_strike","name":"Submarine strike","text":"5 LRS rolls at 1-15 against naval units. Removed after use.","team":"blue","category":"red","cost":5,"kind":"temporary","uses":"once","tags":["naval"],"effects":[{"type":"card_strike","shots":5,"roll":15,"targets":{"categories":["ship","sub"]}}]},
{"id":"naval_swarm","name":"Naval swarm","text":"2 uses. Each use: 4 LRS rolls at 1-8 against naval units only.","team":"blue","category":"red","cost":2,"kind":"temporary","uses":"unlimited","charges":2,"tags":["naval"],"effects":[{"type":"card_strike","shots":4,"roll":8,"targets":{"categories":["ship","sub"]}}]},
{"id":"unmanned_helo","name":"Unmanned helo","text":"Unmanned. Roll 1 die; on 1-12 make 2 LRS rolls at 1-8 at the units in one hex.","team":"blue","category":"red","cost":1,"kind":"temporary","uses":"once","tags":["aviation","unmanned"],"effects":[{"type":"card_strike","check":12,"shots":2,"roll":8}]},
{"id":"maritime_mines","name":"Maritime mines","text":"Reaction. Place the minefield on the map. When an enemy naval unit triggers a mine, select it and roll 1 die: on 1-10 it loses 1 HP.","team":"blue","category":"red","cost":3,"kind":"persistent","uses":"unlimited","timing":"reaction","tags":["mine","naval"],"select":{"count":1,"team":"enemy","categories":["ship","sub"]},"effects":[{"type":"direct_damage","check":10,"amount":1,"target":"selected"}]},
{"id":"deep_strikes","name":"Deep strikes","text":"4 LRS rolls at 1-13. An enemy fighter must first roll 1-6 to detect it, then intercept it. Removed after use.","team":"blue","category":"red","cost":3,"kind":"temporary","uses":"once","tags":["aviation"],"detection":{"by":["fighter"],"detect":6,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":4,"roll":13}]},
{"id":"valkyrie","name":"Valkyrie","text":"Unmanned. Once per turn choose: your fighter cards' LRS values +4 this turn; or nullify 1 enemy aviation card on 1-10 (an enemy fighter may first detect it on 1-9).","team":"blue","category":"red","cost":2,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],"effects":[{"type":"choice","options":[{"label":"Fighter cards' LRS +4 this turn","effects":[{"type":"modifier","kinds":["lrs"],"delta":4,"who":"own","card_tags":["fighter"],"duration":"turn"}]},{"label":"Nullify 1 enemy aviation card (1-10)","detection":{"by":["fighter"],"detect":9,"on_detect":"damage"},"effects":[{"type":"nullify","check":10,"tags":["aviation"],"count":1}]}]}]},
{"id":"cas","name":"Close air support","text":"2 LRS rolls at 1-14 at any land hex. An enemy fighter must first roll 1-6 to detect it, then intercept it. Removed after use.","team":"blue","category":"red","cost":2,"kind":"temporary","uses":"once","tags":["aviation"],"detection":{"by":["fighter"],"detect":6,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":2,"roll":14,"targets":{"categories":["ground","rocket","ada","logistics"]}}]},
{"id":"anglico","name":"ANGLICO","text":"Attach to a ground unit: +1 HP. Once per turn: your LRS values against 1 enemy unit +3 this turn.","team":"blue","category":"red","cost":4,"kind":"persistent","uses":"per_turn","tags":[],"attach":{"categories":["ground"]},"select":{"count":1,"team":"enemy"},"on_attach":[{"type":"attach_bonus","hp":1}],"effects":[{"type":"modifier","kinds":["lrs"],"delta":3,"who":"own","against":"selected","duration":"turn"}]},
{"id":"scatterable_mines","name":"Scatterable mines","text":"Reaction. As maritime mines, but the roll is 1-9: when an enemy naval unit triggers a mine, select it and roll 1 die; on 1-9 it loses 1 HP.","team":"blue","category":"red","cost":2,"kind":"persistent","uses":"unlimited","timing":"reaction","tags":["mine","naval"],"select":{"count":1,"team":"enemy","categories":["ship","sub"]},"effects":[{"type":"direct_damage","check":9,"amount":1,"target":"selected"}]},
```
### Blue
```json
{"id":"ea18","name":"EA-18 Growler","text":"Once per turn roll 1 die; on 1-14 enemy LRS and nullify values against your cards are -9 this turn. An enemy fighter must first roll 1-9 to detect it.","team":"blue","category":"blue","cost":1,"kind":"persistent","uses":"per_turn","tags":["aviation","ems"],"detection":{"by":["fighter"],"detect":9,"on_detect":"damage"},"effects":[{"type":"modifier","check":14,"kinds":["card_attack","nullify"],"delta":-9,"who":"enemy","duration":"turn"}]},
{"id":"unmanned_hacking","name":"Unmanned hacking","text":"Roll 4 dice: each roll of 1-13 nullifies 1 enemy unmanned (drone) card; list the revealed ones you want first.","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["cyber"],"effects":[{"type":"dice","count":4,"roll":13,"success":[{"type":"nullify","tags":["unmanned"],"count":1}]}]},
{"id":"sfg_advisors","name":"Special forces group: advisors","text":"Roll 1 die: 1-4 +2 influence, 5-10 +1, 11-14 no change, 15-18 -1, 19-20 -3.","team":"blue","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[4,2],[10,1],[14,0],[18,-1],[20,-3]]}]},
{"id":"tactical_cyber_attack","name":"Tactical cyber attack","text":"Tactical cyber. Roll 1 die; on 1-12 reveal one hex's units; its air defense units cannot intercept this turn (select them).","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"check":12,"select":{"when":"after","count":null,"team":"enemy","categories":["ada"]},"effects":[{"type":"instruction","text":"Reveal the units in one hex. Select its air defense units: they cannot intercept this turn."},{"type":"modifier","kinds":["block"],"blocks":"intercept","delta":0,"who":"enemy","units":"selected","duration":"turn"}]},
{"id":"psyop","name":"PSYOP","text":"Roll 1 die: 1-4 +2 influence, 5-10 +1, 11-14 no change, 15-18 -1, 19-20 -3.","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[4,2],[10,1],[14,0],[18,-1],[20,-3]]}]},
{"id":"civil_affairs","name":"Civil affairs group","text":"Roll 1 die: 1-2 +2 influence, 3-8 +1, 9-14 no change, 15-18 -1, 19-20 -3.","team":"blue","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[2,2],[8,1],[14,0],[18,-1],[20,-3]]}]},
{"id":"sfab","name":"Special forces assistance brigade","text":"Roll 1 die: 1-5 +3 influence, 6-11 +2, 12-15 no change, 16-18 -2, 19-20 -4.","team":"blue","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[5,3],[11,2],[15,0],[18,-2],[20,-4]]}]},
{"id":"cyber_exploit","name":"Cyber exploit","text":"Roll 1 die; on 1-14 your cyber cards' roll values are +4 this turn. Removed after use.","team":"blue","category":"blue","cost":5,"kind":"temporary","uses":"once","tags":["cyber"],"effects":[{"type":"modifier","check":14,"kinds":["card_check"],"delta":4,"who":"own","card_tags":["cyber"],"duration":"turn"}]},
{"id":"signal_management","name":"Signal management","text":"Reaction, once per turn. When the enemy tries to reveal one of your units with a card, both teams roll 1 die: if you roll higher, the units stay concealed.","team":"blue","category":"blue","cost":2,"kind":"persistent","uses":"per_turn","timing":"reaction","tags":["ems"],"effects":[{"type":"opposed_roll","win":[{"type":"instruction","text":"The targeted units stay concealed."}],"lose":[{"type":"instruction","text":"The reveal goes ahead."}]}]},
{"id":"mef_info_group","name":"MEF information group","text":"Once per turn roll 1 die; on 1-12 choose: nullify 1 enemy tactical cyber or EMS card this turn; add 1 cube to the enemy tactical network; or remove 2 cubes from yours.","team":"blue","category":"blue","cost":4,"kind":"persistent","uses":"per_turn","tags":[],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify 1 enemy tactical cyber or EMS card this turn","effects":[{"type":"nullify","tags":["tactical_cyber","ems"],"count":1,"duration":"turn"}]},{"label":"Add 1 cube to the enemy network","effects":[{"type":"network_delta","who":"enemy","delta":1}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"false_death","name":"False death notifications","text":"Once per turn roll 1 die: 1-6 +3 influence, 7-12 +2, 13-15 no change, 16-18 -1, 19-20 -4.","team":"blue","category":"blue","cost":4,"kind":"persistent","uses":"per_turn","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[6,3],[12,2],[15,0],[18,-1],[20,-4]]}]},
{"id":"influence_ops","name":"Influence operations","text":"Roll 1 die: 1-3 +3 influence, 4-9 +2, 10-12 no change, 13-16 -1, 17-20 -4.","team":"blue","category":"blue","cost":5,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[3,3],[9,2],[12,0],[16,-1],[20,-4]]}]},
{"id":"humanitarian_ops","name":"Humanitarian operations","text":"Roll 1 die: 1-3 +3 influence, 4-12 +2, 13-17 no change, 18-20 -1.","team":"blue","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[3,3],[12,2],[17,0],[20,-1]]}]},
{"id":"combat_camera","name":"Combat camera","text":"Roll 1 die: 1-4 +4 influence, 5-14 +2, 15-17 no change, 18-19 -1, 20 -4.","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[4,4],[14,2],[17,0],[19,-1],[20,-4]]}]},
{"id":"self_healing_network","name":"Self-healing network","text":"AI. Once per turn roll 1 die; on 1-12 the next enemy attempt this turn to add cubes to your tactical network is nullified.","team":"blue","category":"blue","cost":4,"kind":"persistent","uses":"per_turn","tags":["ai"],"effects":[{"type":"modifier","check":12,"kinds":["block"],"blocks":"network_add","count":1,"delta":0,"who":"own","duration":"turn"}]},
{"id":"sigint","name":"Signal intelligence","text":"EMS. Roll 1 die; on 1-11 revealed enemy units cannot conceal this turn.","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["ems"],"effects":[{"type":"instruction","check":11,"text":"All revealed enemy units cannot conceal this turn."}]},
{"id":"coord_deception","name":"Coordinated deception","text":"Roll 1 die; on 1-15 conceal 3 of your ground unit stacks.","team":"blue","category":"blue","cost":1,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"instruction","check":15,"text":"Conceal 3 Blue unit stacks."}]},
{"id":"cut_the_link","name":"Cut the link","text":"Roll 1 die; on 1-12 a random enemy card that is not attached to a unit is discarded.","team":"blue","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"hand_random","check":12,"action":"discard","count":1}]},
{"id":"blindspot","name":"Blindspot","text":"Roll 1 die; on 1-16 nullify the enemy's space satellites card.","team":"blue","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"nullify","check":16,"tags":["space"],"count":1}]},
{"id":"osint","name":"Open source intelligence","text":"Roll 5 dice: for each roll of 1-6 reveal 1 enemy unit anywhere on the map.","team":"blue","category":"blue","cost":1,"kind":"temporary","uses":"once","tags":["recon"],"effects":[{"type":"dice","count":5,"roll":6,"success":[{"type":"instruction","text":"Reveal {n} enemy unit(s) anywhere on the map."}]}]},
{"id":"ems_defense","name":"EMS defense","text":"EMS. Roll 1 die; on 1-12 choose: nullify 1 enemy EMS (jamming) card, or remove 2 cubes from your tactical network.","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["ems"],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify 1 enemy EMS card","effects":[{"type":"nullify","tags":["ems"],"count":1}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"attack_on_c2","name":"Attack on C2","text":"Tactical cyber. Roll 1 die; on 1-11 choose: nullify 1 random enemy card not attached to a unit this turn, or reveal 2 random enemy cards not attached to a unit.","team":"blue","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"effects":[{"type":"choice","check":11,"options":[{"label":"Nullify 1 enemy hand card this turn","effects":[{"type":"hand_random","action":"nullify","count":1,"duration":"turn"}]},{"label":"Reveal 2 enemy hand cards","effects":[{"type":"hand_random","action":"reveal","count":2}]}]}]},
{"id":"tactical_cyber_defense","name":"Tactical cyber defense","text":"Tactical cyber. Roll 1 die; on 1-10 choose: nullify 1 enemy cyber card, or remove 2 cubes from your tactical network.","team":"blue","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"effects":[{"type":"choice","check":10,"options":[{"label":"Nullify 1 enemy cyber card","effects":[{"type":"nullify","tags":["cyber"],"count":1}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"defensive_cyber","name":"Defensive cyber","text":"Strategic cyber. Roll 1 die; on 1-12 choose: nullify 1 enemy strategic cyber card, or remove 4 cubes from your tactical network. Removed after use.","team":"blue","category":"blue","cost":5,"kind":"temporary","uses":"once","tags":["strategic_cyber","cyber"],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify 1 enemy strategic cyber card","effects":[{"type":"nullify","tags":["strategic_cyber"],"count":1}]},{"label":"Remove 4 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-4}]}]}]},
{"id":"offensive_cyber","name":"Offensive cyber","text":"Strategic cyber; using it costs 2 AP. Roll 1 die; on 1-13 the enemy cannot play any card this turn except cards attached to units. Removed after use.","team":"blue","category":"blue","cost":5,"extra_ap":1,"kind":"temporary","uses":"once","tags":["strategic_cyber","cyber"],"effects":[{"type":"modifier","check":13,"kinds":["card_lock"],"delta":0,"who":"enemy","duration":"turn"}]},
{"id":"ems_attack","name":"Electromagnetic spectrum","text":"Tactical EMS. Roll 1 die; on 1-14 choose: one enemy task force you pick loses 2 AP this turn, or each enemy task force loses 1 AP next turn.","team":"blue","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":["ems"],"effects":[{"type":"choice","check":14,"options":[{"label":"One enemy task force loses 2 AP this turn","effects":[{"type":"ap_delta","who":"enemy","delta":-2,"tf":"choose","at":"now"}]},{"label":"Each enemy task force loses 1 AP next turn","effects":[{"type":"ap_delta","who":"enemy","delta":-1,"tf":"each","at":"next_turn"}]}]}]},
```
### Green
```json
{"id":"marsoc_halo","name":"MARSOC HALO","text":"Adds a 1 HP special operations unit to the acting task force: ground assault only, hits on 1-6, unlimited rolls; it fires back 2 times each time it is assaulted.","team":"blue","category":"green","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"spawn_unit","unit_type":"blue_sof","name":"MARSOC HALO"}]},
{"id":"combat_engineers","name":"Combat engineers","text":"Attach to a ground unit. Once per turn roll 2 dice to clear mines: each 1-9 removes 1 mine; each other roll costs the host 1 HP.","team":"blue","category":"green","cost":2,"kind":"persistent","uses":"per_turn","tags":[],"attach":{"categories":["ground"]},"effects":[{"type":"dice","count":2,"roll":9,"success":[{"type":"instruction","text":"Remove {n} mine(s)."}],"fail":[{"type":"damage_host","amount":1}]}]},
{"id":"seal_insertion","name":"SEAL insertion","text":"As MARSOC HALO: adds a 1 HP special operations unit to the acting task force (ground assault 1-6, unlimited; fires back 2 times when assaulted).","team":"blue","category":"green","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"spawn_unit","unit_type":"blue_sof","name":"SEAL team"}]},
{"id":"unmanned_boats","name":"Unmanned boats","text":"Attach to a naval unit: 6 LRS rolls at 1-8.","team":"blue","category":"green","cost":2,"kind":"persistent","uses":null,"tags":["unmanned","naval"],"attach":{"categories":["ship","sub"]},"on_attach":[{"type":"attach_bonus","slots":[{"key":"s","label":"Unmanned boats","start":6}],"weapons":[{"key":"uboats","kind":"lrs","label":"Unmanned boats","roll":8,"slot":"s"}]}],"effects":[]},
{"id":"expeditionary_log","name":"Expeditionary logistics","text":"Single use: +10 supply to one of your logistics units (it may go over its starting amount). The enemy may first target it with LRS.","team":"blue","category":"green","cost":4,"kind":"temporary","uses":"once","tags":["logistics"],"detection":{"by":["lrs"],"detect":20,"on_detect":"damage"},"effects":[{"type":"resupply","each":10,"count":1,"team":"own","categories":["logistics"],"over_cap":true}]},
{"id":"heavy_lift","name":"Heavy lift","text":"Persistent. Once per turn: 4 supply split among nearby units. An enemy fighter detects it on 1-15 and, if it intercepts, nullifies it.","team":"blue","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation","logistics"],"detection":{"by":["fighter"],"detect":15,"on_detect":"nullify"},"effects":[{"type":"resupply","total":4,"count":4,"team":"own"}]},
{"id":"uuv_defense","name":"UUV defense","text":"Once per turn roll 1 die; on 1-15 nullify 1 enemy UUV card.","team":"blue","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":[],"effects":[{"type":"nullify","check":15,"tags":["uuv"],"count":1}]},
{"id":"logistics_resiliency","name":"Logistics resiliency","text":"Once per turn choose: +3 supply to one logistics unit; or arm it: the next enemy card attack on your logistics cards is nullified on a roll of 1-12, and this card is then discarded.","team":"blue","category":"green","cost":5,"kind":"persistent","uses":"per_turn","tags":["logistics"],"effects":[{"type":"choice","options":[{"label":"+3 supply to one logistics unit","effects":[{"type":"resupply","each":3,"count":1,"team":"own","categories":["logistics"]}]},{"label":"Shield your logistics cards","effects":[{"type":"modifier","kinds":["shield"],"delta":0,"who":"own","card_tags":["logistics"],"shield_check":12,"consume":"discard","count":1,"duration":"persistent"}]}]}]},
{"id":"raider_sabotage","name":"Raider sabotage","text":"Roll 1 die; on 1-14 one enemy logistics unit loses 3 supply.","team":"blue","category":"green","cost":2,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"resupply","check":14,"each":3,"count":1,"team":"enemy","categories":["logistics"]}]},
{"id":"mine_clearing","name":"Mine clearing","text":"Unmanned. Roll 2 dice: each roll of 1-10 nullifies 1 enemy naval mine card.","team":"blue","category":"green","cost":3,"kind":"temporary","uses":"once","tags":["unmanned"],"effects":[{"type":"dice","count":2,"roll":10,"success":[{"type":"nullify","tags":["mine"],"count":1}]}]},
{"id":"logistics_unmanned","name":"Logistics unmanned","text":"Attach to a supply unit. Once per turn: resupply 2 units from the host's supply.","team":"blue","category":"green","cost":2,"kind":"persistent","uses":"per_turn","tags":["unmanned","logistics"],"attach":{"categories":["logistics"]},"effects":[{"type":"resupply","count":2,"team":"own","source":"host"}]},
{"id":"riverine_squadron","name":"Riverine squadron","text":"Roll 1 die; on 1-12 choose: nullify an enemy maritime militia card, or +1 influence.","team":"blue","category":"green","cost":2,"kind":"temporary","uses":"once","tags":["naval"],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify enemy maritime militia","effects":[{"type":"nullify","tags":["militia"],"count":1}]},{"label":"+1 influence","effects":[{"type":"influence_delta","delta":1}]}]}]},
{"id":"active_denial","name":"Active denial system","text":"Attach to a ground unit. Once per turn roll 1 die; on 1-13 enemy units in the host's hex cannot take any core action this turn (select them).","team":"blue","category":"green","cost":2,"kind":"persistent","uses":"per_turn","tags":[],"attach":{"categories":["ground"]},"check":13,"select":{"when":"after","count":null,"team":"enemy"},"effects":[{"type":"instruction","text":"Enemy units in the host's hex cannot take core actions this turn. Select them."},{"type":"modifier","kinds":["block"],"blocks":"actions","delta":0,"who":"enemy","units":"selected","duration":"turn"}]},
{"id":"seaplane","name":"Seaplane","text":"Once per turn: +2 supply to one unit. An enemy fighter must roll 1-16 to detect it.","team":"blue","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation","logistics"],"detection":{"by":["fighter"],"detect":16,"on_detect":"damage"},"effects":[{"type":"resupply","each":2,"count":1,"team":"own"}]},
```
### Yellow
```json
{"id":"space_satellites","name":"Space satellites","text":"Once per turn roll 1 die; on 1-13 reveal all hidden enemy units in a 2x2 hex area, or reveal 2 enemy ships. Enemy air defense may detect it on 1-5, then intercept it.","team":"blue","category":"yellow","cost":5,"kind":"persistent","uses":"per_turn","tags":["space"],"detection":{"by":["ada"],"detect":5,"on_detect":"damage"},"effects":[{"type":"instruction","check":13,"text":"Reveal all hidden enemy units in a 2x2 hex area, or reveal 2 enemy ships."}]},
{"id":"jstars","name":"JSTARS E-8C","text":"Once per turn roll 1 die; on 1-13 reveal up to 3 adjacent hexes. An enemy fighter must roll 1-9 to detect it, then intercept it.","team":"blue","category":"yellow","cost":5,"kind":"persistent","uses":"per_turn","tags":["aviation","recon"],"detection":{"by":["fighter"],"detect":9,"on_detect":"damage"},"effects":[{"type":"instruction","check":13,"text":"Reveal up to 3 adjacent hexes on the map."}]},
{"id":"mux","name":"MUX","text":"Unmanned. Once per turn roll 1 die; on 1-15 choose: reveal all units in any 2 hexes and +4 to your LRS values against them this turn (select them); or add 1 cube to the enemy network. An enemy fighter detects it on 1-16, then intercepts.","team":"blue","category":"yellow","cost":2,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],"select":{"when":"after","count":null,"team":"enemy"},"detection":{"by":["fighter"],"detect":16,"on_detect":"damage"},"effects":[{"type":"choice","check":15,"options":[{"label":"Reveal 2 hexes, LRS +4 against their units","effects":[{"type":"instruction","text":"Reveal all units in any 2 hexes. Select those units."},{"type":"modifier","kinds":["lrs"],"delta":4,"who":"own","against":"selected","duration":"turn"}]},{"label":"Add 1 cube to the enemy network","effects":[{"type":"network_delta","who":"enemy","delta":1}]}]}]},
{"id":"ai_targeting","name":"AI-enabled targeting","text":"AI. Once per turn roll 1 die; on 1-12 ignore all MILDEC effects in any 2 hexes (intercepts are not affected).","team":"blue","category":"yellow","cost":3,"kind":"persistent","uses":"per_turn","tags":["ai"],"effects":[{"type":"instruction","check":12,"text":"Ignore all MILDEC effects in any 2 hexes. This does not affect any intercepts."}]},
{"id":"quadcopter","name":"Quadcopter drone","text":"Attach to a ground unit. Once per turn target 1 hex: your LRS values against the units in it +4 this turn (select them).","team":"blue","category":"yellow","cost":1,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],"attach":{"categories":["ground"]},"select":{"when":"after","count":null,"team":"enemy"},"effects":[{"type":"instruction","text":"Target 1 hex on the map. Select its enemy units."},{"type":"modifier","kinds":["lrs"],"delta":4,"who":"own","against":"selected","duration":"turn"}]},
{"id":"mdtf","name":"Multi-domain task force","text":"Only while your tactical network has 0-1 cubes. Once per turn roll 1 die; on 1-13 choose: your LRS values +4 or your intercept values +4 this turn. An enemy nullify lasts at most 1 turn.","team":"blue","category":"yellow","cost":5,"kind":"persistent","uses":"per_turn","tags":["cyber","ems"],"requires":{"network_max":1},"nullify_max_turns":1,"effects":[{"type":"choice","check":13,"options":[{"label":"LRS +4 this turn","effects":[{"type":"modifier","kinds":["lrs"],"delta":4,"who":"own","duration":"turn"}]},{"label":"Intercept +4 this turn","effects":[{"type":"modifier","kinds":["intercept"],"delta":4,"who":"own","duration":"turn"}]}]}]},
{"id":"u2","name":"U-2","text":"Recon. Once per turn: reveal a 3x3 square on the map. An enemy fighter may detect it on 1-9; if it then also intercepts, the U-2 is nullified for good.","team":"blue","category":"yellow","cost":4,"kind":"persistent","uses":"per_turn","tags":["aviation","recon"],"detection":{"by":["fighter"],"detect":9,"on_detect":"nullify"},"effects":[{"type":"instruction","text":"Reveal a 3x3 square on the map."}]},
{"id":"helo_asw","name":"Helo ASW","text":"Attach to a DDG or DDGX. Use once to deploy 2 cubes in 2 adjacent hexes within 5 hexes of the host; then at the start of each turn roll 1 die: on 1-15 a submarine there is detected.","team":"blue","category":"yellow","cost":1,"kind":"persistent","uses":"once","tags":["aviation"],"attach":{"categories":["ship"],"types":["blue_ship1","blue_ship2"]},"effects":[{"type":"instruction","text":"Deploy 2 cubes in 2 adjacent hexes within 5 hexes of the host."}],"on_turn_start":[{"type":"instruction","check":15,"text":"A submarine in the Helo ASW hexes is detected."}]},
{"id":"network_resiliency","name":"Network resiliency","text":"Roll 1 die; on 1-11 choose: nullify the next enemy attack on your action points this turn; one of your task forces gets 3 more AP; or remove 2 cubes from your tactical network.","team":"blue","category":"yellow","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"choice","check":11,"options":[{"label":"Block the next enemy attack on your AP this turn","effects":[{"type":"modifier","kinds":["block"],"blocks":"ap_loss","count":1,"delta":0,"who":"own","duration":"turn"}]},{"label":"One task force +3 AP","effects":[{"type":"ap_delta","who":"own","delta":3,"tf":"choose","at":"now"}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"behind_enemy_lines","name":"Behind enemy lines","text":"Roll 1 die; on 1-14 reveal all hidden units in one land hex; your LRS values against the units you select there +2 this turn.","team":"blue","category":"yellow","cost":2,"kind":"temporary","uses":"once","tags":[],"check":14,"select":{"when":"after","count":null,"team":"enemy","categories":["ground","rocket","ada","logistics"]},"effects":[{"type":"instruction","text":"Reveal all hidden units in one land hex. Select the units you target."},{"type":"modifier","kinds":["lrs"],"delta":2,"who":"own","against":"selected","duration":"turn"}]},
{"id":"ground_sensors","name":"Ground sensors","text":"Reaction. Place a Blue ISR marker on a land hex your units occupy. Each time an enemy unit enters it, roll 1 die: on 1-10 that unit is revealed.","team":"blue","category":"yellow","cost":2,"kind":"persistent","uses":"unlimited","timing":"reaction","tags":["recon"],"requires":{"confirm":"An enemy unit is on the sensor marker"},"effects":[{"type":"instruction","check":10,"text":"The enemy unit on the sensor marker is revealed."}]},
{"id":"hab","name":"High altitude balloons","text":"Once per turn choose, then roll 1 die; on 1-14: reveal enemy units in 2 adjacent hexes, or remove 1 cube from your tactical network. Enemy air defense may intercept it.","team":"blue","category":"yellow","cost":3,"kind":"persistent","uses":"per_turn","tags":["recon"],"detection":{"by":["ada"],"detect":20,"on_detect":"damage"},"effects":[{"type":"choice","check":14,"options":[{"label":"Reveal enemy units in 2 adjacent hexes","effects":[{"type":"instruction","text":"Reveal enemy units in 2 adjacent hexes."}]},{"label":"Remove 1 cube from your network","effects":[{"type":"network_delta","who":"own","delta":-1}]}]}]},
{"id":"uuv_isr","name":"Unmanned underwater ISR","text":"Attach to a naval unit. Once per turn roll 1 die; on 1-15 reveal all hidden units in a naval hex within 10 hexes of the host.","team":"blue","category":"yellow","cost":1,"kind":"persistent","uses":"per_turn","tags":["uuv","unmanned","naval","recon"],"attach":{"categories":["ship","sub"]},"effects":[{"type":"instruction","check":15,"text":"Reveal all hidden units in a naval hex within 10 hexes of the host."}]}
```

### Cost check (all 91; `test_card_costs_match_requirements` asserts this dict)
- **purple:** thaad 5, patriot 4, gator 1
- **red:** prsm 1, tomahawk 2, lrhw 5, hgv 5, gpi 5, uuv_attack 4, ugv 1, anti_tank 1, f22 4, cap 4, aewc 4, b1b 4, stealth_helo 3, b2 4, b52 4, ngad 4, sub_strike 5, naval_swarm 2, unmanned_helo 1, maritime_mines 3, deep_strikes 3, valkyrie 2, torpedo_attack 4, cas 2, anglico 4, joint_fires 3, scatterable_mines 2
- **blue:** ea18 1, coord_degradation 5, unmanned_hacking 3, sfg_advisors 4, tactical_cyber_attack 3, psyop 3, pao 2, civil_affairs 2, sfab 4, cyber_exploit 5, signal_management 2, mef_info_group 4, false_death 4, attacking_ai 4, influence_ops 5, humanitarian_ops 4, combat_camera 3, self_healing_network 4, sigint 3, coord_deception 1, cut_the_link 4, blindspot 4, osint 1, gps_spoofing 3, ems_defense 3, attack_on_c2 3, tactical_cyber_defense 2, defensive_cyber 5, offensive_cyber 5, ems_attack 2
- **green:** marsoc_halo 3, combat_engineers 2, seal_insertion 4, unmanned_boats 2, expeditionary_log 4, heavy_lift 3, uuv_defense 3, logistics_resiliency 5, raider_sabotage 2, mine_clearing 3, host_nation_log 4, logistics_unmanned 2, riverine_squadron 2, active_denial 2, seaplane 3
- **yellow:** space_satellites 5, jstars 5, mux 2, ai_targeting 3, vbat 1, quadcopter 1, mdtf 5, u2 4, helo_asw 1, network_resiliency 4, behind_enemy_lines 2, ground_sensors 2, hab 3, mil_intel 1, uuv_isr 1, p8a 3

---

## 6. File-by-file instructions

**`data/units.json`**
- Add this type, without changing any other entry:
  ```json
  {"id":"blue_sof","team":"blue","label":"Special operations (card)","category":"ground","hp":1,"fixed_return_fire":2,"supplies":[],"weapons":[{"key":"close","kind":"close","label":"Ground assault","roll":6,"supply":null}],"units":[],"notes":"Created by the MARSOC HALO and SEAL insertion cards."}
  ```
- Check that the scenario editor and `_validate_scenario` accept a type with no units.

**`data/cards.json`**
- Insert the 75 entries and reorder all 91 as listed in section 5.
- `version` stays 1.

**`lcip/cards.py`**
1. Constants: `MOD_KINDS` adds `block`; `REQUIRED` additions; `DEFAULTS` adds `check: None, resist: []`.
2. Validation: everything in section 1. Check `resist.by` after all cards are loaded.
3. `form_spec`/`_needs`: `own_card`, nullify from inside `dice`, `check`, option `detection` and `hands`.
4. `_plan`:
   - skip `select` when `when == "after"` and leave `plan["units"] = None`;
   - add `own_card` validation: an own card, not DEAD, with a tag in `pick_tags`; otherwise "Pick one of your own aviation cards";
   - make `cards` a priority list: every entry must be a revealed candidate, any length up to the candidate count;
   - call `require_not_blocked` for a torpedo `own_sub`.
5. `_needs_defender`, `_check_defense`, `pending_card_incoming`: use the effective detection profile. `_check_defense` refuses an intercept-weapon detection responder that is blocked from intercepting.
6. `_resolve`: the order in section 3.1, card-level check, and the deferred `card_select`.
7. `_check`: `nullify`-kind modifiers (section 3.5); store `ctx["last_check"]`.
8. `detection_check`: profile argument, the kinds set from section 3.5, `card=` for `against_cards`.
9. Handlers: the six new ones (section 2) and the changes in section 2.7. Add them to `HANDLERS`.
10. Helpers: `_shielded`, `_add_cubes`, `_target_delta`, `commit_select`, `pending_select_view`.
11. `turn_reset(state, cc=None, rng=None)`: interceptor expiry and `on_turn_start` (section 3.7).
12. `card_view(state, cc, c, view="all")`: adds `deployed`, `spawned`, and `interceptor` (only when `view in (owner, "all")`). `public_cards` passes the view.
13. `public_modifiers`: for a viewer other than the owner, filter `against_cards` down to revealed cards. Never pass the uid of an unrevealed card.

**`lcip/engine.py`**
1. `PENDING_NAMES["card_select"]`; `commit_defense` refuses it; `pending_incoming` branch.
2. `modifier_applies(..., card=None)`, plus the `uses_left` skip.
3. `roll_parts`: the `bmd_roll` part when ballistic.
4. `_intercept_pool`: card rows, and the intercept block on unit rows.
5. `_spend_pool` and `_pool_rating`; `_fire` and `long_range_strike` use them.
6. `require_not_blocked(state, u)`, called at the call sites in section 3.4. Add `blocked(state, u, what)` as well.
7. `close_combat`: `fixed_return_fire` overrides `dshots`, and its supply is unlimited.
8. `end_turn`, `begin_turn`, `_card_turn_reset`: thread `rng`.
9. `migrate`: no new top-level keys. Card fields are read with `.get`.

**`lcip/api.py`**
1. Action `card_select` → `cards.commit_select(g, cat, cc, p.get("units") or [])`. Title "Card: {name}", no undo snapshot.
2. `_check_viewer`: `card_select` needs `pend["defender"]` or the umpire.
3. `_redact_pending`: the `card_select` view (section 4a).
4. `_view`: pass the view to `public_cards`.
5. `commit_defense` already forwards `intercepts`; card rows go through unchanged.

**`web/app.js`** (and `style.css`)
1. Header button "Reaction card (Blue)", the reaction gate label, and `reactionPanel()` in the peeking branch of `actionPanel` (section 4c).
2. `cardSelectPanel(pend)`, the `pendingBanner` text for `card_select`, and a `KIND`/`KIND_SHORT` entry: "card selection".
3. `cardUseForm`:
   - skip `"after"` selects, and add the note "You will select the units after the roll";
   - "Roll ≤N" hint for `f.check`;
   - `own_card` picker (own non-gone cards with a matching tag);
   - `hands` comes from `f.hands` or the chosen option's `hands`;
   - the nullify picker becomes an ordered list (checkboxes in the order clicked) with the hint "Any count beyond your picks is filled at random".
4. Defense panels: a "Cards" interceptor group from own cards with `interceptor`. For a `fixed_return_fire` defender, show "{unit} returns 2 shots (fixed)" instead of the shots input.
5. Card tile badges: "Deployed"; "4 intercepts at ≤12 this turn"; "Shield armed" (from the viewer's `GAME.modifiers` with `shield`).
6. Unit card: a "Can't intercept this turn" / "Can't act this turn" line, from the viewer's `GAME.modifiers` blocks that include the unit.

**Tests**
- `tests/test_cards.py`:
  - `test_catalog_loads_and_rejects_bad_cards`: `len == 91`. Replace the `{"type": "dice"}` line, which is now invalid, with a valid dice effect plus a rejection case for a missing `success`.
  - `test_every_sample_card_every_branch`: restrict `ids` to the 16 stage-3 ids.
- New file `tests/test_cards_stage4.py`, which reuses the helpers from `tests/test_cards.py`. It needs a fixture `big_game4()` = `big_game()` plus Blue `DDGX-101`, `Ohio`, `1 Fox` (log1) and Red `1 Lima` (log), `1:1 Kilo` (ADA), `1:1 Echo` (rocket).

---

## 7. Hidden information (stage-2 model, unchanged)
1. **Unplayed cards:** buying, attaching and holding a new card stays private, exactly as in stage 3. Bonus HP and modifiers from unrevealed cards (Tomahawk, PATRIOT, Anti-tank, ANGLICO, Unmanned boats, attached UUV and Quadcopter) are left out of Red's unit view through the existing `_unit_view` and `roll_parts(public=True)`.
2. **The reaction button** depends only on the catalog, never on the hand. Pressing it, and seeing "No reaction cards ready", happens on Blue's screen only.
3. **`interceptor.left`** is visible only to the owner and the umpire. Red sees only what the public strike events say.
4. **`against_cards`** never names an unrevealed card in Red's view.
5. **`card_select`:** pending payloads and selections are visible to the owner and the umpire only, until the deferred effects resolve. Their events are public.
6. **Resupply and drain amounts** stay private to the card's owner (stage 3). Raider sabotage's public text: "Raider sabotage drained 1 unit".
7. **Red's CP:** stays `null` in Blue's view, and the reverse.
8. **Card-related refusals:** every refusal involving a card uid that the other team can't see gives "Unknown card: {uid}". That includes intercept rows with a `card`.

---

## 8. Acceptance criteria
1. **Catalog:** cards.json loads 91 cards (3/27/30/15/16 by category), and every cost matches section 5. A bad stage-4 field gives an error that names the card and the field.
2. **Every card works on every branch** listed in section 9. Each check passes at V and fails at V+1. Each option runs. Each roll-table band edge is tested.
3. **Selection after the roll:** Tactical cyber attack, ADS, MUX option 1, Quadcopter and Behind enemy lines open a selection step after a successful roll and none after a failed one. Zero units is accepted. Red sees only "Blue is selecting units".
4. **`shield`, `nullify` and `block` change outcomes:**
   - a Logistics resiliency shield cancels a hit on a 12 and not on a 13, and is discarded either way;
   - EA-18 lowers a Red detection intercept by 9;
   - Self-healing network cancels exactly one cube attempt;
   - a blocked ADA can't intercept or respond to detection;
   - an ADS-blocked unit can't fire, assault or move, but can still return fire.
5. **Reactions:**
   - during Red's activation, Blue takes the screen through "Reaction card (Blue)", plays Maritime mines at 0 AP, and hands back;
   - Red's view afterwards shows the mine result but no other Blue card;
   - reaction cards are refused while an engagement is pending.
6. **F-22 interceptors:** F-22 option B arms 4 intercepts at ≤12. They appear only in Blue's defense panel, join the pool in rating order, take the network penalty and the BMD penalty, and expire at the next turn.
7. **PATRIOT:** rates 14 against unit LRS, and 12−8 = 4 against a hypersonic card strike.
8. **MARSOC HALO and SEAL insertion:** create a 1 HP ground unit in the acting task force. It always returns exactly 2 shots.
9. **Helo ASW:** rolls at each turn start while deployed and its host lives, and is silent after that.
10. **Privacy:** the extended `test_no_secrets_for_the_other_team_after_any_action` passes for every one of the 91 cards held unplayed by Blue.
11. **Regression:** all existing tests pass, with only the two edits in section 6.

---

## 9. Test list (`tests/test_cards_stage4.py`)

**Dice conventions.** `Dice` values are consumed in this order:
1. detection: the detect roll, then the intercept roll;
2. the card-level check;
3. the effect or choice check;
4. the effect dice: strike shots interleaved with intercept rolls as in `_fire`, then torpedo and ASW rolls, then `dice` rolls;
5. random picks (`randint(1, n)`);
6. the shield roll.

Red-owned copies of cards come from `give(g, "red", …)`.

### Mechanism tests
| Test | Checks |
|---|---|
| `test_catalog_91_cards_categories_and_costs` | Counts per category; the cost dict from section 5 |
| `test_stage4_validation_errors` | `resist.by` unknown; detection on both the card and an option; `"after"` select with a checked selected-effect; `count: null` with `"before"`; dice missing `success`; unknown `blocks`; shield without `shield_check`; `own_card` without `pick_tags`; unknown `spawn_unit` type |
| `test_card_level_check_gates_all_effects` | Behind enemy lines 14/15 |
| `test_option_level_detection_only_for_that_option` | Valkyrie opt 0 resolves at once; opt 1 goes pending with detect 9 |
| `test_card_select_flow_and_guards` (Api) | Pending view per viewer; Red can't commit it; cancel refused; empty selection; undo reverts the whole use |
| `test_nullify_priority_list_and_random_fill` | CAP option A with 1 revealed and 2 unrevealed candidates |
| `test_target_delta_single_check_and_dice` | CAP option B against a picked card; NGAD `resist` on one die |
| `test_shield_success_fail_and_discard` | Section 3.3 |
| `test_blocks_network_ap_intercept_actions` | Section 3.4 |
| `test_nullify_kind_on_checks_dice_and_detection` | Section 3.5 |
| `test_card_interceptor_pool_spend_expiry` (engine and Api) | Section 2.6 |
| `test_bmd_roll_only_when_ballistic` | PATRIOT 14 against unit LRS, 4 against a hypersonic card |
| `test_on_turn_start_runs_for_deployed_only` | Helo ASW, using rng |
| `test_reaction_card_out_of_turn_api` | Section 4c, including the viewer guards |
| `test_spawned_unit_lifecycle` | View, undo, save and load |
| `test_resupply_categories_enforced_and_host_source` | |
| `test_no_secrets_all_91_cards` (Api) | Every card given to Blue unplayed (attached where it can be); Red's JSON has no uid, name, bonus HP, modifier, interceptor or CP |
| `test_every_card_every_branch` | Table-driven from the rows below; asserts that coverage equals all 75 new ids |

### Per-card branches (one test function per row, or rows in the table-driven test)
| Card | Branches (Dice → expected) |
|---|---|
| patriot | Attach to 1:1 Delta → max HP 3, "PATRIOT intercept ≤14, 4 left"; Red unit LRS defense rolls at 14; Red `hgv` strike → "≤4 (base 14, PATRIOT BMD −2, BMD −8)"; spends `c?.s` |
| gator | Use → Blue ADA ada_long ≤17 this turn, Red unchanged; next turn ≤13; refused when the host isn't in the acting TF |
| tomahawk | Host 1 Alpha HP 4; declare_lrs tomahawk 1 shot: 13 hit, 14 miss |
| hgv | Shots at 17 hit, 18 miss; Red intercept shows BMD −8; GPI-hosted Red copy unaffected; spent |
| uuv_attack | T-76-201: 12 hit, 13 miss. T-55-102 (ASW): (13, 12) → not detected, hits; (12, 10) → card destroyed, no torpedo; (12, 11, 12) → evades, hits. Second use in the same turn refused |
| anti_tank | 1 Alpha close "≤12 (base 6, Anti-tank missile +6)"; with UGV ≤17 |
| f22 | A: 12 nullifies a revealed Red b52, 13 no effect, a Red vbat (unmanned) is never a candidate. B: no response + 12 → armed; 13 → not armed; detect (8, 5) → destroyed, not armed; detect 9 → armed. A Red LRS on Blue with `{card: f22, attempts: 2}` → left 2; cleared next turn |
| cap | (6, 13) detected → HP 1, effects still run; again next turn → destroyed. Options 0/1/2 × checks 13/14; option 2 strike at 13 |
| aewc | Detect 10/11; F-22 option A passes on 15; F-22 interceptor rating 15; Valkyrie option 1 check unchanged |
| b1b | 6 shots at 15; detect 8 hit, 9 miss |
| stealth_helo | Refused without the confirm; ADA detect 13/14; 2 shots at 11 |
| b52 | Detect 9/10; 4 at 15 |
| ngad | Dice [14, 15, 1, 20] → 2 nullified; [15, 16, 17, 18] → none; Red unmanned_hacking on Blue NGAD: [7, 20, 20, 20] → resists, [6, …] → nullified |
| sub_strike | 5 at 15; red:1 Fox refused |
| naval_swarm | Charges 2 → 1 (still ready) → spent; ground target refused |
| unmanned_helo | 12 → strike; 13 → no strike, the defender's declared intercept supply is spent |
| maritime_mines | Red acting; Blue reacts on T-76-201: 10 → HP 1, 11 → none; 0 AP; unlimited; red:1 Fox refused |
| deep_strikes | Detect 6/7; 4 at 13 |
| valkyrie | Option 0: CAP option 2 strike shows "≤17 (base 13, Valkyrie +4)", B-2 doesn't; option 1: detect 9/10, check 10/11 |
| cas | 2 at 14; ship target refused |
| anglico | Host +1 HP; +3 only against the selected unit (unit LRS and card strike); ends next turn |
| scatterable_mines | 9 → hit, 10 → none |
| ea18 | Detect 9/10; check 14/15; Red detection of Blue b2 −9; a Red nullify check at 12 becomes 3 |
| unmanned_hacking | [13, 14, 1, 20] → 2; with cyber_exploit, 17 succeeds |
| sfg_advisors, psyop | Rolls 1, 4, 5, 10, 11, 14, 15, 18, 19, 20 → +2, +2, +1, +1, 0, 0, −1, −1, −3, −3 |
| civil_affairs | Same as the PAO edges |
| sfab | 5 → +3, 6 → +2, 11 → +2, 12 → 0, 15 → 0, 16 → −2, 18 → −2, 19 → −4, 20 → −4 |
| false_death | 6 → +3, 7 → +2, 12 → +2, 13 → 0, 15 → 0, 16 → −1, 18 → −1, 19 → −4, 20 → −4; once per turn |
| influence_ops | 3 → +3, 4 → +2, 9 → +2, 10 → 0, 12 → 0, 13 → −1, 16 → −1, 17 → −4, 20 → −4 |
| humanitarian_ops | 3 → +3, 4 → +2, 12 → +2, 13 → 0, 17 → 0, 18 → −1, 20 → −1 |
| combat_camera | 4 → +4, 5 → +2, 14 → +2, 15 → 0, 17 → 0, 18 → −1, 19 → −1, 20 → −4 |
| tactical_cyber_attack | 12 → select [red:1:1 Kilo] → its intercept row and its detection response refused; 13 → nothing selected; ship refused in the select; allowed again next turn |
| cyber_exploit | 14/15; GPS spoofing passes on 15 this turn, not next turn; PAO unaffected |
| signal_management | (12, 11) win; (11, 11) lose; (5, 6) lose; once per turn; 0 AP |
| mef_info_group | Option 0: 12 → Red ems card nullified until next turn, 13 → none; option 1: Red +1 cube; option 2: Blue 3 → 1, 1 → 0 |
| self_healing_network | 12 → a Red coord_degradation roll of 2 is blocked, the second attempt lands; 13 → no block; expires next turn |
| sigint | 11 instruction / 12 none |
| coord_deception | 15 instruction / 16 none |
| cut_the_link | 12 + pick → discarded; 13 → none |
| blindspot | 16 → Red space_satellites nullified; 17 → none |
| osint | [6, 7, 1, 20, 6] → "Reveal 3 enemy unit(s)"; all above 6 → no instruction |
| ems_defense | Options × 12/13 |
| attack_on_c2 | Option 0: (11, pick) → nullified until next turn; option 1: (11, p, p) → 2 revealed; 12 → none |
| tactical_cyber_defense | Options × 10/11 |
| defensive_cyber | Options × 12/13; −4 cubes, floored at 0 |
| offensive_cyber | 2 AP; 13 → a Red hand card is locked, an attached one isn't; 14 → none |
| ems_attack | Option 0: 14 → chosen Red TF −2 (per_tf), pool −2 (team mode), AP off "no effect"; option 1: −1 for each Red TF next turn; 15 → none; blocked by a Red network_resiliency |
| marsoc_halo, seal_insertion | Unit in TF Miami, HP 1, close ≤6 ∞; a second use is named "… 2"; when assaulted it returns 2 regardless of input; dies after 1 hit |
| combat_engineers | [9, 9] → "Remove 2"; [9, 10] → remove 1, host −1; [10, 20] → host −2 → dead, card destroyed |
| unmanned_boats | Attach DDG-56 → LRS ≤8 ×6; armor host refused |
| expeditionary_log | No response → Lima +10 over cap; Red T-55-102 lrs responds (detect auto, intercept at its LRS rating) → destroyed, no supply; non-logistics unit refused |
| heavy_lift | Total 4 over ≤4 units; 5 refused; detect 15 + intercept → permanently nullified |
| uuv_defense | 15 → Red uuv_attack nullified; 16 → none |
| logistics_resiliency | Option 0: Lima +3, 1 Alpha refused; option 1 shield: a Red nullify on Blue expeditionary_log, shield 12 → blocked, 13 → lands; discarded either way |
| raider_sabotage | 14 → red:1 Lima 7 → 4, clamped at 0; 15 → none; red:1 Fox refused; private amounts |
| mine_clearing | [10, 11] → 1 Red mine nullified; [11, 20] → none; [1, 1] → 2 |
| logistics_unmanned | 2 units from Lima's supply; host decreases; more than the host has refused |
| riverine_squadron | Option 0 → "no militia card"; option 1 → +1; 12/13 |
| active_denial | 13 → select red:1 Fox → its declare_close and move refused, return fire allowed; 14 → none |
| seaplane | Detect 16/17; +2 to one unit; 2 units or an amount of 3 refused |
| space_satellites | ADA detect 5/6; 13/14 |
| jstars | Detect 9/10; 13/14 |
| mux | Option 0: 15 → select → +4 against the selected units; option 1: Red +1 cube; 16 → none; detect 16/17 |
| ai_targeting | 12/13 |
| quadcopter | No roll → select → +4; refused when the host isn't acting |
| mdtf | Refused at Blue network 2; option 0 / option 1 at 13 → team +4; 14 → none; a Red tactical_cyber_defense nullify lasts this turn only |
| u2 | (9, rating) → nullified permanently, no instruction; 10 → instruction |
| helo_asw | DDGX-101 accepted, armor and Ohio refused; use → deployed and spent; next turn start 15 → instruction, 16 → miss; host dead → no roll |
| network_resiliency | Option 0: 11 → blocks a Red ems_attack; option 1: chosen TF +3; option 2: −2; 12 → none |
| behind_enemy_lines | 14 → select → +2; 15 → none; ship refused |
| ground_sensors | Confirm required; 10/11; reaction, 0 AP |
| hab | ADA auto-detect, then intercept; options × 14/15 |
| uuv_isr | Attach to a sub accepted; 15/16; once per turn |

### Interacting pairs for stage 5 (the decisions.md testing rule: "every interacting pair of cards")
1. **LRS stacking on one target:** ANGLICO +3, MUX +4, Quadcopter +4, Behind enemy lines +2, MDTF +4, Valkyrie +4 (fighter cards only), GPS spoofing −7 (on Red), and the network penalty. Check the natural 1 below 1.
2. **Intercept stacking:** GATOR +4, MDTF +4, network −4/−7, BMD −8 (LRHW, HGV), GPI cancel, the PATRIOT `bmd_roll`, THAAD.
3. **AEW&C** with F-22 (A and B), with CAP A, with Valkyrie (no bonus).
4. **Valkyrie option 1** with CAP option C (bonus) and with B-2 or B-52 (none).
5. **Cyber exploit** with GPS spoofing, Attack on C2, Tactical cyber attack, Tactical cyber defense, Unmanned hacking (dice) and Offensive cyber; with EMS defense (not cyber, no bonus).
6. **Nullify against shield:** a Red nullify, discard or hand_random against Blue logistics cards (Expeditionary logistics, Heavy lift, Seaplane, Logistics unmanned, Host nation logistics, Logistics resiliency itself).
7. **EA-18 and CAP option B** on the same card (−17), with a natural 1.
8. **NGAD resist** against a Red Unmanned hacking, together with a Red Cyber exploit.
9. **MDTF** with a Red Tactical cyber defense, Defensive cyber, Attacking AI or MEF option 1 (one-turn cap); MDTF's `requires` against a Red Coordinated degradation, and re-enabled by Network resiliency, EMS defense, Tactical cyber defense or Defensive cyber.
10. **Self-healing network** against Red Coordinated degradation, Attacking AI option B, MUX option 2 and MEF option 2 (only the first attempt is blocked); against a Red Attacking AI nullifying it first.
11. **Network resiliency option 0** against a Red EMS attack, both options.
12. **Offensive cyber lock** against Red hand cards, reaction cards in hand, and attached cards; against Naval swarm charges.
13. **Detection:** B-2, B-52, B-1B, NGAD, Stealth helo, CAP (HP 2), U-2, Heavy lift, Expeditionary logistics, HAB, Space satellites, Valkyrie, F-22 B, EA-18, AEW&C, JSTARS, MUX, Seaplane, Deep strikes, CAS. Each against a Red responder under the network penalty, a responder blocked by Tactical cyber attack, EA-18 −9 and CAP option B −8.
14. **Hypersonic penalty:** LRHW and HGV against Red intercepts; Red copies against Blue THAAD, PATRIOT and a GPI-equipped DDG.
15. **F-22 interceptors** mixed with unit intercepts in one pool, under BMD and the network penalty, with and without AEW&C.
16. **Undersea cards:** UUV attack against ASW targets; UUV defense against a Red UUV attack or UUV ISR; Mine clearing against Red mines.
17. **Cards dying with their host:** ANGLICO, Quadcopter, Combat engineers (its own `damage_host` kills the host), Helo ASW (turn-start roll stops), UUV attack (killed by ASW), Anti-tank and UGV on a MARSOC unit.
18. **`hand_random`:** Cut the link and Attack on C2 against Red hands with used, nullified and attached cards.
19. **ADS blocks** against defensive actions, which stay allowed.
20. **Supply caps:** Host nation logistics, Seaplane, Heavy lift and Logistics unmanned against card slots (PRSM, Tomahawk); Expeditionary logistics over cap; Raider sabotage followed by a Red resupply.
21. **Influence:** influence cards reaching ±10 in the middle of a turn end the game, and later card uses are refused.
22. **AP:** Joint Fires, Offensive cyber's extra AP, EMS attack, and Network resiliency option 1 in the per_tf, team and off modes.

**Random-game invariants** for the stage-5 simulator:
- HP is between 0 and the maximum;
- supply ≥ 0;
- network ≥ 0;
- influence is between −10 and +10;
- AP ≥ 0;
- card statuses are valid;
- every modifier's source exists;
- `interceptor.left` ≥ 0;
- no unrevealed Blue card appears in Red's view, and Blue's CP is hidden from Red.

---

## Open questions (each has a proposed default; the default is what this spec implements)
1. **CAP succeeds on "roll ≥ 13" in the notes.** decisions.md fixes only F-22's ≥ typo. *Default:* ≤13, like every other card. If the user confirms ≥13, add a `check_min` field.
2. **Tags inferred rather than stated in the notes:**
   - `ada` on PATRIOT and GATOR;
   - `aviation` on the aircraft cards;
   - `naval` on UUV attack, Submarine strike, Naval swarm, Mines, Riverine and Unmanned boats;
   - `bomber` on B-1B and B-52;
   - `cyber` on Unmanned hacking, Cyber exploit, MDTF (MDTF also gets `ems`), plus the stated tactical and strategic cyber cards;
   - `ems` on EA-18 and Signal management;
   - `recon` on OSINT, JSTARS, U-2, HAB, Ground sensors and UUV ISR;
   - `logistics` on Expeditionary logistics, Heavy lift, Seaplane, Logistics resiliency and Logistics unmanned.

   Tags decide which nullify cards can hit which. *Default:* as listed.
3. **"Fighter nullify must roll X to detect":** should a successful interception damage the card or nullify it? *Default:* `damage`, following B-2 in stage 3. `nullify` is used only for U-2 ("nullified permanently") and Heavy lift ("nullify by fighter detection").
4. **Which F-22 and Valkyrie options can be detected?** *Default:* only the option the detection text sits under: F-22 option B and Valkyrie option 2.
5. **F-22 option B's intercept rating of 12** is the stage-3 default, not in decisions.md. *Default:* 12, with arming lasting the rest of the turn.
6. **Reaction cards cost 0 AP**, following stage 3. Decision #5 says 1 AP per card use. *Default:* 0, because the reacting team isn't the one whose AP is being spent.
7. **Uses the notes don't state:**
   - *Defaults, once (temporary):* NGAD, B-1B, B-52, Deep strikes, CAS, Unmanned helo, Network resiliency, Behind enemy lines.
   - *Defaults, once per turn (persistent):* U-2, MDTF, EA-18, Heavy lift, Seaplane, ADS, Combat engineers, Logistics unmanned, Quadcopter, ANGLICO, AEW&C.
   - *Default:* Mines and Ground sensors trigger any number of times until nullified.
8. **When does PATRIOT use its BMD roll (12)?** *Default:* only against card strikes that carry a BMD penalty (the hypersonic cards). Ordinary Red unit LRS counts as air-breathing and meets 14.
9. **GATOR timing.** *Default:* an action card in the owner's activation, lasting to the end of the turn. The alternative is a reaction played in the defense panel.
10. **Tomahawk "Maritime" strike.** *Default:* it may target any unit. The alternative is ships only.
11. **NGAD "if roll ≤ 14, nullify an enemy JCC".** *Default:* each of the 4 dice that succeeds nullifies 1 card of any type. NGAD's resist means Red's Unmanned hacking needs ≤6 against it.
12. **"Choose which cards to nullify" for dice cards** (Unmanned hacking). *Default:* the player gives an ordered priority list of revealed cards before the roll. Successes go down the list, and any remainder is picked at random. The alternative is a second selection step after the roll.
13. **Strike cards with a pre-check** (Unmanned helo, CAP option C). *Default:* the check is rolled at resolution, after Red has committed intercepts. On a failure the declared intercepts are still spent, as for a detected bomber in stage 3. The alternative is to roll the check at declaration.
14. **Mines.** *Default:*
    - Scatterable mines also hit only ships and subs ("see sea mines");
    - the minefield lasts until nullified;
    - placement is a table instruction in the card text.
15. **Combat engineers "roll 2 dice; ≤9 remove 1 mine, else host loses 1 HP".** *Default:* judged per die.
16. **MARSOC HALO and SEAL "rolls 2 times per time attacked".** *Default:* always returns exactly 2 shots when assaulted, with unlimited supply. It joins the acting task force.
17. **Expeditionary logistics.** *Default:* one logistics unit, +10, may go over its cap. Red's LRS response detects automatically, then intercepts at the responder's own LRS rating.
18. **Heavy lift "4 supply to any nearby units".** *Default:* 4 in total, over up to 4 units, within caps.
19. **Logistics resiliency's second ability.** *Defaults:*
    - it is an option armed by using the card (stage-3 design), not a passive ability;
    - it protects logistics *cards* only, not logistics units;
    - the card is discarded after the shield roll, whether the roll passed or not.
20. **Tactical cyber attack "air defense unit".** *Default:* only units in the `ada` category, not ships with intercept weapons. The block also stops them from responding to detection.
21. **ADS "core actions".** *Default:* LRS fire, close assault, ASW, torpedo, move and resupply. Return fire, intercepts and detection responses stay allowed.
22. **Raider sabotage.** *Default:* exactly 3 is drained (less if the unit has less).
23. **Helo ASW "submarine is detected".** *Default:* a table instruction only. There is no automatic ASW kill roll.
24. **EA-18 effect length.** *Default:* this turn; the card is used once per turn.
25. **Signal management tie.** *Default:* the user's team must roll strictly higher, so a tie lets the reveal go ahead.
26. **Logistics unmanned amounts.** *Default:* any amount, limited by the host's supply and the receiving units' caps.
27. **Selection count for hex effects.** *Default:* any number of units, including 0.
28. **Valkyrie "pair with friendly fighter cards".** *Default:* no fighter card needs to be in play. The +4 only applies to fighter-card LRS.
29. **AEW&C "fighter nullify and intercept values".** *Default:* +3 to the checks of fighter cards' nullify effects and to fighter card interceptor ratings. It doesn't change unit intercepts.
30. **HAB "enemy can choose to intercept using ADA".** *Default:* detection is automatic (≤20), then the ADA unit's own intercept rating applies.
31. **Submarine strike "next action stage".** *Default:* it fires when used, during the owner's activation.
32. **UUV attack.** *Default:* it attaches to a ship or a sub, and its targets must be within the torpedo range of 2.

### Critical Files for Implementation
- /home/thomas/projects/lcip/lcip/cards.py
- /home/thomas/projects/lcip/lcip/engine.py
- /home/thomas/projects/lcip/data/cards.json
- /home/thomas/projects/lcip/lcip/api.py
- /home/thomas/projects/lcip/web/app.js