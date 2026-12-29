# V0.91 stage 7 spec (updates before going live)

This spec covers the four updates in `docs/v0.91/decisions.md` → "Updates before going live (2026-11-25)". It builds on stages 2, 3 and 5. No git command of any kind may be run. Everything stays offline.

## 0. Design in one paragraph
Each of the four updates gets one engine entry point.
1. **Combined attack:** a new pending kind `"attack"`, made by `engine.declare_attack` and resolved by `commit_defense`. It reuses the existing validation and dice code, split into "validate" and "fight" helpers. The old `"lrs"` and `"close"` kinds still work, unchanged.
2. **One copy:** one predicate, `cards.card_gone`, used by `buy_card`, by the shop view and by an invariant.
3. **Losses and annihilation:** one post-action hook, `engine.after_action`. It replaces the bare `cards.sweep` call in `Api.action` and in the pair-sweep harness. It runs the sweep, records deaths, moves influence by loss milestones and checks annihilation.
4. **End screen:** per-attack records are written where the dice are rolled (`_fire`, `_close_fight`, torpedo, ASW). They are summarised by `engine.game_summary`, which is sent to the page only when the game is over.

---

## 1. Data and state changes

### 1.1 New state fields
`new_game` (engine.py:1266-1295) adds these fields. `migrate` (engine.py:1227-1246) adds them with `setdefault`.

| Key | Shape | Public? |
|---|---|---|
| `loss_steps` | `{"blue": int, "red": int}`: loss milestones (multiples of 3) already paid into the influence meter | yes (the counts follow from public HP) |
| `deaths` | `[{"unit": uid, "team", "turn": int\|None, "cause": str}]`: one entry per unit that is dead now | private (in `PRIVATE_KEYS`) |
| `attack_log` | `[AttackRecord]` (§5.3) | private |
| `card_uses` | `[{"card": uid, "id": card_id, "name", "team", "turn", "tf": str\|None, "how": "use"\|"attach"}]` | private |

Card instances get a new field, `"bought_turn": None`, in `cards.new_card` (cards.py:467). `buy_card` sets it to `state["turn"]`. `migrate` adds `setdefault("bought_turn", None)` to every card.

### 1.2 Migrating old saves
- `loss_steps[t] = dead(t) // 3`. Old losses never move the meter after the fact.
- `deaths` gets one entry per unit that is already dead: `{"turn": None, "cause": "before this version"}`.
- `attack_log = []` and `card_uses = []`. The end screen says "Attack records start with this version" when any death has `turn: None`.
- A pending `"lrs"` or `"close"` engagement is kept as it is. Both kinds stay fully supported (§2.6).
- Duplicate cards in an old save are kept. The one-copy rule applies only to new purchases.
- An old save in which one team is already wiped out, with no winner, is declared over by the next action's `after_action`.

### 1.3 The combined pending kind (ids and ints only, as in stage 2)
```
{"kind": "attack", "attacker": "blue", "defender": "red",
 "attacks":  [{"shooter", "weapon", "target", "shots"}],               # may be []
 "assaults": [{"target": uid, "attackers": [{"unit", "shots"}]}]}      # may be []; at least one part is non-empty
```
`PENDING_NAMES` (engine.py:426) adds `"attack": "attack"`.

---

## 2. Update 1: combined attack

### 2.1 Refactor in engine.py (no behaviour change; every existing test passes unchanged)
- `long_range_strike` (651-677): move lines 668-676 into `_lrs_fight(state, lines, pool, events, rng)`. This is the spend-free part: build the shots, reveal, call `_fire`.
- `close_combat` (706-778):
  - Move 719-727 into `_close_defense(state, cat, d, shots, demand) -> (dshots, dw, fixed)`.
  - Move 734-777 into `_close_fight(state, side, d, dshots, dw, events, rng)`.
  - Spending (730-733) stays in the callers.
- `_fire` (606) gains a keyword argument `record=None`, a `(kind, team, by_names)` tuple. When it is given, `_fire` writes the attack records (§5.3).

### 2.2 `declare_attack(state, cat, attacks, assaults)`
1. `require_phase(state, "engage")`.
2. **LRS part.** Keep the rows whose `whole_number(shots) > 0`. If any remain, call `_lrs_lines(rows)`.
3. **Assault part.** For each assault:
   - `d = get_unit(target)`, `require_ready(d)`, then `_close_side(attackers, d)`.
   - An assault whose shots are all 0 is dropped before `_close_side`.
   - If the same target appears twice, raise "{name} is assaulted twice: put all its attackers in one assault".
4. If both parts are empty, raise "Enter at least one shot".
5. Merge the demands by **summing** per `(unit, weapon)`, then call `check_supply` once.
6. AP: `n = distinct LRS shooters + number of assaults`, then `check_ap(state, n, label)`.
   - `label` is "Long-range strike" for LRS only, "Close assault" for assaults only, and "Attack" when both parts are present.
   - So a unit that both fires and assaults pays 2, as it does today with two separate actions.
7. Store the pending engagement (§1.3) and return the declaration event:
   - **LRS only:** exactly the `declare_lrs` text (800-801).
   - **One assault only:** exactly the `declare_close` text (816-817).
   - **Several assaults only:** `"Blue declares 2 close assaults: 4 shot(s) at 2 target(s). Waiting for Red to choose return fire."`
   - **Both parts:** `"Blue declares an attack: 5 long-range shot(s) at 2 target(s) and 2 close assault(s) with 4 shot(s). Waiting for Red to choose intercepts and return fire."`

### 2.3 Resolution: `_resolve_attack(state, cat, pend, defense, rng)`, called by `commit_defense`
`defense = {"intercepts": [...], "returns": [{"target": uid, "shots": n}]}`

**Validation, before anything is spent:**
1. Re-run steps 1-3 of §2.2 on the stored declaration.
2. Intercepts: `_intercept_pool(state, cat, intercepts, {defender}, demand)`, only if the LRS part is non-empty.
   - With no LRS part, any row with attempts > 0 raises "Nothing to intercept: no long-range shots are incoming".
3. Return fire: for each `returns` row, the target must be one of the assault targets. Otherwise raise "{name} is not being assaulted".
   - Then call `_close_defense` for that row. An assault target with no row returns 0 shots, and `fixed_return_fire` still applies.
4. Call `check_supply` once on the merged attacker and defender demand.

**Spending and resolution:**
1. `spend_ap(state, n, label)`. The texts are the same as in §2.2: "Attack: 3 AP spent, 8 left (TF Miami)".
2. Spend everything up front: the LRS lines, the intercept pool, and each assault's attacker shots and return shots.
3. If both parts are present, log `ev("info", "Attack: the long-range strike resolves first, then 2 close assault(s) in the declared order")`.
4. **Order: the LRS part first** (`_lrs_fight`, with one shared intercept pool), **then the assaults in declared order** (`_close_fight` each).
5. An assault whose target is already dead does not run. Log `ev("info", "{target} is already destroyed: the close assault on it is called off; its {n} declared shot(s) are still spent")`.
6. Attackers killed earlier, for example by an earlier assault's return fire, simply don't fire. The existing loop already handles this and prints "All attacking units destroyed: the attack stops".
7. Effective close ratings are computed when each assault starts.

### 2.4 Other engine changes
- **`commit_defense` (820-838):** add `elif pend["kind"] == "attack": return _resolve_attack(...)`.
  - Old kinds accept both payload shapes: `"lrs"` uses `p["intercepts"]`; `"close"` uses `p["shots"]` if it is present, otherwise the `returns` row for `pend["target"]`.
  - The `try`/`except` that restores the pending engagement on an error stays.
- **`cancel_pending` (852):** gives "Blue cancels the attack: nothing spent".
- **`require_no_pending` (433):** chooses the article, giving "An attack is waiting for Red. Resolve or cancel it first". The existing texts stay byte-identical ("A long-range strike…").
- **`pending_incoming` (855):** for `"attack"` it returns `{"strikes": [per-target totals as for lrs], "assaults": [{"target", "name", "attackers": [{"unit", "name"}], "shots"}]}`. The defender sees exactly what it sees today for each part.
- **Card strikes:** unchanged (they keep the `"card"` flow).

### 2.5 API (api.py)
- **`action` (254-261):**
  - New kind `declare_attack`, with payload `{attacks, assaults}` and title "Attack declared".
  - `commit_defense` with `pend_kind == "attack"` gets the title "Attack".
  - `declare_lrs` and `declare_close` stay, for compatibility and the simulator.
- **`_check_viewer` (350):** add `"declare_attack"` to the declare guard.
- **`_redact_pending` (407-426):** works as it is. The attacker and umpire get the full declaration plus `incoming`; the defender gets `{kind, attacker, defender, incoming}`.
- **Undo:** unchanged. `commit_defense` pushes no snapshot, so one Undo goes back to before the declaration.

### 2.6 UI (web/app.js)
- **Tabs (686):** replace the `lrs` and `close` tabs with `['attack', 'Attack']`.
- **`attackPanel()`** replaces `lrsPanel`/`closePanel` (726-761):
  - Section "Long-range strike": shot rows, with shots defaulting to **0**.
  - Section "Close assaults": assault blocks, each with a target select and attacker rows (shots default 0), plus "+ add assault".
  - Button: `Declare attack → hand to Red` + `apNote('1 AP per firing unit + 1 per assault, charged when resolved')`.
  - Hint: "Long-range shots resolve first, then each assault in order. Red sees only the incoming totals."
- **`KIND`/`KIND_SHORT` (320-321):** add `attack: 'attack'`. `handoffScreen` (351) picks the article: "Blue has declared an attack."
- **`act()` (243):** the results title for `attack` is "Attack result".
- **`pendingSummary`/`pendingDetail` (371-396):** for `attack`: "5 shots at 2 targets + 2 assaults (4 shots)". The detail joins both formats.
- **`defensePanel` (421-457):** for `attack`, one form:
  - the incoming strike list and intercept rows (shown only if `incoming.strikes.length`);
  - then, for each assault, the existing "X is assaulted by …: N shots incoming" line and a return-shots input (fixed or none as now);
  - one button "Commit intercepts and return fire, then resolve", sending `{intercepts, returns}`.
  - The old kinds keep their current forms, so a migrated save works.

---

## 3. Update 2: one copy of each card

### 3.1 Definition (cards.py, next to `DEAD` at line 43)
```python
def card_gone(state, c) -> bool:
    """Gone = the team may buy this card again."""
    return (c["status"] in DEAD                                        # destroyed, discarded
            or (c["status"] == "spent" and not c.get("deployed"))      # used up (once / last charge)
            or c.get("nullified_until") == "permanent")                # recommended default, see Q2
```
Not gone:
- `ready` and `used` (a per-turn card comes back next turn);
- a deployed card that is spent but still acting (Helo ASW);
- a card nullified for a limited number of turns;
- an attached persistent card.

### 3.2 Engine and API
- **`cards.held_copy(state, team, card_id)`** returns the first copy that is not gone, or None.
- **`cards.held_where(state, c)`** returns "in hand", "on {host}", "deployed", "used this turn" or "nullified until turn {n+1}".
- **`buy_card` (763-781):** after the team check and before the CP check, refuse a held card:
  `"Blue already holds {name} ({where}). A team holds one copy of each card: buy it again once it is used up, destroyed or discarded"`.
- **Umpire `card_add` and card edits are not restricted.** They are corrections, and the existing tests and the simulator's setup add duplicates through them (see Q3).
- **`Api._view` (472):** during the buy step, and only for `view in (buy_team, "all")`, add `"shop": {card_id: reason or None}` for every card of `buy_team`. Otherwise the key is absent, so the other team never learns what is held.

### 3.3 UI
In `buyPanel` (914-916), a held card shows a disabled button "Held", with a muted line under it: "You hold this card ({where}). Buy it again once it is used up, destroyed or discarded." The CP shortfall gets a visible line too: "Needs {cost} CP (you have {cp})".

---

## 4. Updates 3 and 4: losses, influence and annihilation

### 4.1 The hook: `engine.after_action(state, cc=None, events=(), over_before=False, cause=None) -> events`
1. `out = cards.sweep(state, cc, events)`.
2. **Deaths:**
   - Every unit with `hp < 1` that is not in `deaths` gets `{"unit", "team", "turn": state["turn"], "cause": cause}`, in `state["units"]` order.
   - Every entry whose unit is alive again (an umpire revival) is removed.
3. **Loss milestones** (skipped if `over_before`):
   - For each team, `new = len(deaths of t) // 3`.
   - If `new > loss_steps[t]`, record the milestones `3*(loss_steps[t]+1) … 3*new` and set `loss_steps[t] = new`.
   - **It is a high-water mark: a revival never lowers it.**
   - If any milestone was recorded, make one call: `change_influence(state, red_delta − blue_delta, source)`.
   - `source` lists the milestones in Blue-then-Red order, for example "Red losses reach 3 units" or "Blue losses reach 3 units, Red losses reach 6 and 9 units".
   - The event is public: `"Red losses reach 3 units: influence 0 → 1"`. `change_influence` clamps the meter and checks for a ±10 win.
4. **Annihilation** (skipped if `over_before`):
   - `alive(t)` = any unit of team `t` in `state["units"]` with `hp ≥ 1`. This **includes not-landed task forces and card-spawned units**. Cards are not units.
   - If a team has no living unit, set `winner = other`, `win_reason = "annihilation"`. This **overrides** any influence or initiative win set in the same action. Log `ev("kill", "All Red units are destroyed: Blue team has won, GG")`.
   - If both teams are wiped out, the acting task force's team wins (Q6).
5. If `state["winner"]` is set and `state["pending"]` is not None, clear the pending engagement and log `ev("info", "The game is over: the waiting {name} is dropped")`.

**Callers:**
- `Api.action` line 298 becomes `events = events + engine.after_action(g, cc, events, over_before=bool(snapshot.get("winner")), cause=title)`.
- `cards.commit_select` keeps its own sweep; the sweep is idempotent.

**Every kill path is covered automatically, because deaths are read from the state and not from the code that killed:**
- LRS (`_fire` → `damage`)
- close combat, both sides (`damage`)
- unit torpedo (`_torpedo_shot`)
- ASW (`_asw_check` sets `hp = 0`)
- card strikes (`_fire`)
- card torpedoes (`_h_torpedo`)
- `direct_damage`, `damage_host`, `on_turn_start` (Helo ASW at `end_turn`)
- **umpire HP edits**: these count (recommended, Q4). Table-applied effects such as mines are entered this way.

### 4.2 Undo, wins and the log
- **Undo:** the snapshot holds `loss_steps`, `deaths` and `influence`, so one Undo restores all three exactly.
- **Influence win at ±10:** unchanged. A loss milestone can trigger it immediately through `change_influence`.
- **Initiative win:** unchanged (end_turn, 1205-1208).
- **Log:** the milestone and annihilation events have no `team`, so both teams see the same text.
- `win_reason` values: `"initiative" | "influence" | "annihilation"`. Update the comment at engine.py:1276.

### 4.3 Game summary: `engine.game_summary(state, cc) -> dict`
```
{"winner", "win_reason", "banner": "Blue team has won, GG",
 "reason_text": "All Red units are destroyed" | "Influence reached +10" | "Influence reached −10" | "Initiative condition met",
 "cards": {team: [{"name", "uses": n, "turns": [..], "status"}]},   # every card the team held; uses = card_uses count
 "combos": {team: [{"turn", "tf", "names": [sorted]}]},               # see §5.2
 "combo_counts": {team: [{"names", "count"}]},                        # most frequent first
 "losses": {team: [{"name", "type_label", "turn", "cause"}]}, "loss_totals": {team: n},
 "pk_by_turn": [{"turn", team: {"attacks", "mean_pk", "expected_kills", "kills"}}],
 "pk_all": {team: {...same...}}, "attacks": [AttackRecord with names resolved]}
```
- **API:** `_view` adds `"summary": engine.game_summary(g, cc)` only when `g["winner"]`, where the perspective is already `"all"` (that is the existing reveal-everything rule). It also adds `"losses": {t: dead count}` (public) for a header chip. `PRIVATE_KEYS` (api.py:24) adds `"deaths", "attack_log", "card_uses"`.
- **The end screen is shown for every win reason** (recommended), with the same banner text "{Team} team has won, GG" and the reason underneath.

---

## 5. Records for the end screen

### 5.1 Card uses
- `cards._resolve` (1185) appends `{"how": "use"}` with `turn`, `tf` = the acting task force name, `team` = owner. A reaction played during the enemy's activation therefore has the enemy task force's name.
- `attach_card` (614) appends `{"how": "attach"}`. A buy-step attach has `tf: None`.
- Each record stores the card's name, so a card removed by the umpire still reads correctly.

### 5.2 Combinations (recommended definition, Q5)
A combination is **two or more different cards that one team used or attached during one activation** (the same turn and the same acting task force). Buy-step attaches are listed under "Cards used" but are not part of any combination.

### 5.3 Attack records and the theoretical probability of kill
`AttackRecord = {"turn", "team" (attacker), "kind": "lrs"|"close"|"torpedo"|"asw"|"card_strike"|"card_torpedo", "by": [names], "target": uid, "target_hp": hp at roll start, "shots": n, "intercepts": pool attempts (lrs/card_strike), "pk": float rounded to 4 dp, "killed": bool}`.

There is one record per target for each attack part. Each record is written just before the dice for that part are rolled, from the effective ratings the engine is about to use. `killed` is set right after. `direct_damage` and `damage_host` make no record: they don't roll at a target. Their kills still count as losses.

**Definitions:**
- `p(r) = min(20, max(1, r)) / 20` is the chance that a d20 succeeds at rating `r`. It includes the natural-1 rule and the network penalty, card modifiers and BMD, because `r` is the engine's effective rating.
- **LRS and card strike** (in `_fire`): this is an exact enumeration of the engine's own process over the whole `_fire` call.
  - The state is `(ptr, hp vector of all targets)`. `ptr` points into the intercept attempts, flattened in the engine's sorted pool order.
  - Shots go in line order. If the target is dead, the shot is skipped. Otherwise:
    - with probability `1−p`, it misses;
    - with probability `p`, it is on target. Advance `ptr` to the next attempt whose interceptor is alive (a pool unit that is also a target and has hp 0 is skipped, as `_pool_alive` does).
      - If there is one, with probability `q = p(eff_i)` it is intercepted (`ptr+1`); otherwise `ptr+1` and the target loses 1 HP.
      - If there is none, the target loses 1 HP.
  - `pk_j = P(hp_j = 0 at the end)`.
- **Close** (in `_close_fight`): the same idea, an exact memoised enumeration of the `_close_fight` loop.
  - The state is `(d_hp, attacker hp tuple, attacker shots-left tuple, dshots, exchange no.)`, with the defender's return-fire rating precomputed for each attacker.
  - `pk = P(defender destroyed)`. Return fire is modelled, but it is not recorded as an attack.
- **Torpedo:** `pk = s · p(eff) · [target_hp = 1]`.
  - `s = 1 − p(detect_sub)·p(10)` if the target is ASW-capable (for a card's own torpedo, `detect` is the card's `asw_detect`), else `s = 1`.
- **ASW** (`asw_attack`, `_h_asw`): `pk = p(detect) · p(kill)`, where `kill` = 10 unless the card says otherwise. The ASW search before a torpedo is defence and is not recorded.
- **Per-turn average:** `mean_pk(team, turn)` = the arithmetic mean of `pk` over that team's records in that turn. `expected_kills` = the sum of `pk`; `kills` = the count of `killed`. `pk_all` is the same over all turns.

---

## 6. UI for the end screen and the header
- **Header (266-295):** add a chip "Losses Blue 2 · Red 4", with the tooltip "Every 3rd loss moves influence 1 toward the other side".
- **Game over:** when `GAME.winner`, replace the banner at 296-298 with `gameOverScreen(GAME.summary)`:
  - a full-width banner in the winner's colour, with `<h1>` "Blue team has won, GG" and the reason line under it;
  - then, in order: "Cards used" (two columns), "Combinations" (per side, with counts), "Losses" (a side-by-side table, Blue | Red, rows of name, type, turn and cause, plus totals), and "Probability of kill per turn" (rows Turn | Blue attacks | Blue avg Pk | Blue kills | Red …, plus an "All turns" row);
  - then a collapsible "Every attack" list: `T2 · DDG-56, DDGX-101 LRS → T-54-573 (2 HP): 5 shots, pool 3 intercepts · Pk 41.2% · destroyed`.
  - Buttons: "Show the final board" (toggles the normal layout), Undo, and "Reopen game" for the umpire.
- **`actionPanel` (689):** unchanged.
- **style.css:** `.gameover`, `.gameover h1` (about 3rem), and a two-column `.side-by-side` table.

---

## 7. Edge cases (each one pinned by a test in §8)
1. The LRS kills an assault target, so that assault is called off and its supply is still spent.
2. Return fire in assault 1 kills an attacker who is also in assault 2, so that attacker doesn't fire.
3. One unit both fires and assaults: it pays 2 AP, and its supply is summed across the parts.
4. A defender unit both intercepts and returns fire: its supply is summed. A refusal leaves the engagement waiting, unchanged.
5. An interceptor that is also a target dies, so its remaining attempts are skipped (the engine and the Pk model agree).
6. Several milestones in one action, and both teams in one action, give one meter move and one event.
7. The influence was 9 and a third Red loss brings it to +10: Blue wins on influence. If Red's last unit died in that same action, Blue wins by annihilation instead.
8. Kills after a win (umpire edits) record deaths but don't move influence or declare a new win. After the umpire's "reopen", the next action catches up.
9. A revival removes the death record but keeps the milestone (high-water mark).
10. Situation 6: all landed Red units are dead and TF Shanghai has not landed, so the game is not over.
11. Blue's only living unit is a spawned SOF, so Blue is alive.
12. A win with a card selection still waiting: the pending engagement is dropped.
13. A one-copy rebuy is allowed after spent (once or last charge), destroyed, discarded or a permanent nullify. It is refused for ready, used, deployed, attached or turn-limited nullified copies, and for a second buy in the same buy step.
14. An old save with a pending `lrs` or `close` engagement loads behind the handoff screen and resolves with either payload shape.

---

## 8. Acceptance tests
**New file `tests/test_stage7.py`**, using `Dice`, `game()`, `api_mem` and `MemoryStorage` from the existing tests.

| Test | Checks |
|---|---|
| `test_declare_attack_spends_and_rolls_nothing` | Empty `Dice()`; supply and AP unchanged; pending is normalised (zero-shot rows and assaults dropped); "Not enough action points: Attack costs 3 AP, TF Miami has 2 left" |
| `test_attack_lrs_only_matches_declare_lrs` / `..._close_only_matches_declare_close` | The same dice give the same events after the declaration, the same units and the same AP as the legacy kinds |
| `test_attack_resolves_lrs_then_assaults` | Every "Shot k" line comes before "Exchange 1"; "Attack: 2 AP spent"; the order line is present |
| `test_assault_called_off_when_strike_kills_target` | Exact called-off text; supply spent |
| `test_attack_supply_summed` | Attacker over-demand only when summed raises at declare; defender intercept + return over-demand raises at commit with the pending engagement unchanged |
| `test_attack_refusals` | "assaulted twice", "is not being assaulted", "Nothing to intercept", "Enter at least one shot" |
| `test_attack_cancel_undo_and_viewer` (Api) | Cancel spends nothing; one Undo after the result restores the pre-declaration state; a player's Undo while pending is refused; "Hand the screen to Blue first" |
| `test_defender_view_of_attack` (Api) | `set(pending) == {kind, attacker, defender, incoming}`; `incoming.strikes` are per-target totals; the assaults show names and totals; the JSON has no "shooter"/"weapon" |
| `test_old_pending_kinds_load_and_resolve` | A raw save with `lrs`, then one with `close`; load; commit with `{intercepts}`, `{shots}` and `{returns}` |
| `test_buy_refuses_held_copy` (parametrized over ready/used/attached/deployed/nullified-until) | Exact text with `where` |
| `test_buy_again_after_gone` (spent/destroyed/discarded/permanent nullify) | The turn-3 buy succeeds; `bought_turn == 3` |
| `test_shop_reasons_private` (Api) | `shop` is present for the buyer and absent for Red's and nobody's view |
| `test_umpire_card_add_ignores_one_copy` | Pins Q3 |
| `test_three_losses_move_influence` | Red: +1 with the text "Red losses reach 3 units: influence 0 → 1"; Blue: −1 |
| `test_every_kill_path_counts` (parametrized: lrs, close attacker and defender, torpedo, asw, card direct_damage, damage_host, spawned unit, umpire HP edit, Helo ASW at end_turn) | A `deaths` entry with turn and cause |
| `test_milestones_high_water_and_net` | A revival keeps the step; two milestones in one action; both teams give one event and the net delta |
| `test_undo_restores_losses` (Api) | `canon` equals the state before |
| `test_loss_milestone_influence_win` | 9 → 10 gives a Blue influence win; S4 holds |
| `test_annihilation_win` (Api) | The text "All Red units are destroyed: Blue team has won, GG"; `win_reason` "annihilation"; the next action gives "The game is over: Blue won" |
| `test_unlanded_and_spawned_units_keep_team_alive` | Situation 6 Shanghai; a Blue SOF |
| `test_annihilation_overrides_influence`, `test_no_new_win_after_game_over`, `test_pending_dropped_on_win` | §7 items 7, 8 and 12 |
| `test_migrate_stage7` | No meter change; deaths have turn None; `bought_turn` None |
| `test_summary_only_at_game_over` (Api) | Before the win: no `summary`/`deaths`/`attack_log`/`card_uses` in the view; after: all summary keys, and a JSON round trip |
| `test_pk_closed_forms` | One shot at ≤13, hp 1: 0.65. Two shots at ≤10 vs one intercept at ≤15: **0.375**. Rating −3: 0.05. Rating 25: 1.0. Close: 2 shots at ≤10 vs hp 1 with 1 return shot at ≤10 against a 1-HP attacker: **0.625**. Torpedo vs an ASW ship (detect 8, hit ≤12, hp 1): (1−0.4·0.5)·0.6 = 0.48. ASW detect 6: 0.15 |
| `test_pk_matches_monte_carlo` | 3,000 seeded runs each (LRS with a shared pool where an interceptor is also a target; close with 2 attackers and return fire); `abs(freq − pk) < 4·sqrt(pk(1−pk)/N)`; under about 3 s |
| `test_pk_by_turn_and_combinations` | Means per turn; two cards in one activation make one combo; a buy-step attach is not in a combo |

**`tests/invariants.py`:**
- **S4 (144-151):** at ±10 the winner must be the matching influence win, **or** `win_reason == "annihilation"`.
- **S13 (246-247):** also walk `pend["assaults"]` targets and attackers.
- **P8 (420):** the forbidden defender keys add `"assaults"`.
- **`API_TITLES` (304):** add "Attack declared" and "Attack".
- **New `check_progress(g, cat, cc)`**, the rules that hold after `after_action`. It is called only by the sweep step, the rollover and the simulator, not by `done()`, because scripted engine tests skip the hook.
  - **L1:** the units in `deaths` are exactly the dead units, with no duplicates and the right teams.
  - **L2:** if there is no winner, `loss_steps[t] ≥ dead(t)//3`, and always `loss_steps[t] ≤ units(t)//3`.
  - **L3:** a team with no living unit implies a winner is set.
  - **L4 (one copy):** for each `(owner, card id)`, at most one copy with `bought_turn is not None` that is not `card_gone`.
  - **L5:** every attack record has `0 ≤ pk ≤ 1`, `turn ≤ g.turn`, a known target and a known kind.
- **New `check_step(before, after, events)`:**
  - **T1:** the sum of the milestones named in the events "(Blue|Red) losses reach … units" equals the change in `loss_steps`. The meter's change for that action equals the change in `red − blue` steps, unless a card or umpire influence event or the clamp is also in the action.
  - **T2:** a successful `buy_card` had no held copy in `before`.

**`tests/test_card_pairs.py`:**
- `Run.step` (1034) uses `engine.after_action(g, CC, ev, over_before=<winner before>, cause=label)` and then `check_progress`.
- `execute` (1424-1430) calls `after_action` after the rollover.
- New `test_pair_23_one_copy_every_card` (parametrized over `IDS`): buy, the second buy is refused with the exact text, then `destroy_card`, then the turn-3 rebuy works. Cards with `uses == "once"` are also bought again after being used.
- New `test_pair_24_combined_attack_with_modifiers`: UGV and a LRS modifier in one combined attack; both parts print their ratings, and each card is revealed once.
- New `test_pair_25_card_kills_move_influence`: direct-damage kills and a spawned SOF death count.

**`tests/test_simulation.py`:**
- **Menu (414-415):** add `("declare_attack", 15)` with a new `action_attack` (both parts, or one part empty, at random). Lower `declare_lrs`/`declare_close` to 5 each.
- **`step_pending` (494-499):** an `"attack"` defense with intercept rows plus `returns`.
- **`step_buy`:** 25 % of buys pick a card the team holds; count the refusal as `cover["refused:one_copy"]`.
- **`call()` (123):** add `check_progress` and `check_step`. At a win, check that the view has a `summary` with `pk` in [0, 1].
- **`EVERY_KIND`:** add `"declare_attack", "commit:attack", "refused:one_copy"`. In FULL, also assert `"loss_step"`. If the default run shows `"win:annihilation"`, assert it too; otherwise rely on the scripted test. The engineer measures and reports.

The default suite must stay within about 70 s. The engineer reports the times as in stage 5.

---

## 9. Browser check list
1. Attack tab: LRS only, then one assault only, then both. Check the handoff wording "an attack", the defender form (strike list plus each assault's return input) and one "Attack result" screen in LRS-then-assault order.
2. The defender's screen never shows shooters, weapons or per-unit shots. Cancel from the handoff screen works. Undo after the result goes back to before the declaration.
3. Load an old save (with a waiting `lrs`, and with a waiting `close`): it resolves.
4. Buy step: a held card shows "Held" with its reason. After it is spent or destroyed, it can be bought at turn 3. Red's buy screen never hints at Blue's cards.
5. The losses chip updates. The third loss shows "Red losses reach 3 units: influence 0 → 1" in both teams' logs.
6. Kill the last Red unit: the big "Blue team has won, GG" banner appears with all the sections. "Show the final board" toggles the normal layout. Undo removes the screen. Repeat for an influence win and an initiative win.
7. Situation 6: with Shanghai not landed and the other Red units dead, the game goes on.

## 10. Open questions (each with the recommended default the tests pin)
1. **Combined attack order:** LRS first, then the assaults in declared order; an assault on an already-destroyed target is called off with its supply spent. *Default: as stated.*
2. **Is a nullified card gone?** *Default: a permanent nullify counts as gone (the card can never act again); a nullify for a limited number of turns does not.* The alternative is the literal list: only used up, destroyed or discarded count.
3. **Do umpire card edits obey one-copy?** *Default: no, because they are corrections.* L4 counts only bought copies.
4. **Do umpire HP edits count as losses?** *Default: yes. Table effects such as mines are entered that way, and "all causes" covers it.* A revival removes the death record but does not undo the milestone.
5. **Combination:** *Default: two or more cards one team used or attached in the same activation.* The alternative is the cards that changed the same attack's rolls.
6. **Both teams wiped out in one action** (practically impossible with the current rules): *Default: the acting team wins.*
7. **End screen for initiative and influence wins:** *Default: yes, the same screen with the same banner and the reason below.*
8. **Units that count as alive:** *Default: every unit in the state, including not-landed task forces and card-spawned units; cards never count.*
9. **Loss milestones in migrated saves:** *Default: not counted after the fact.*

After the user answers, record the answers in `docs/v0.91/decisions.md` under the 2026-11-25 section.

### Critical Files for Implementation
- /home/thomas/projects/lcip/lcip/engine.py
- /home/thomas/projects/lcip/lcip/api.py
- /home/thomas/projects/lcip/lcip/cards.py
- /home/thomas/projects/lcip/web/app.js
- /home/thomas/projects/lcip/tests/invariants.py