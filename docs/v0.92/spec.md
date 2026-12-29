# V0.92 spec

Sources: `docs/v0.92/requirements.md`, `docs/v0.92/decisions.md` and `docs/v0.91/decisions.md`. This version supersedes the V0.91 rules "Cards are Blue only" and "V-BAT has no effect".

## 0. What already works (no change)
- **Buy order.** `engine._next_buyer` already runs Blue, then Red, and skips a team for which `cc.buyable(team)` is false. Once Red cards exist in `cards.json`, Red gets its buy step automatically: new game, `end_turn` on turns 3 and 5, and the event "Turn N: Red is buying cards".
- **Handoff.** `Api._screen_team` returns `buy_team` during the buy step. A change of screen team resets `_viewer`, so the gate "Hand the screen to the Red player: buy cards" already appears.
- **Redaction is already keyed on the viewer, not on Blue.** This covers `_unit_view`, `_redact_unit`, `roll_parts(public=…)`, `public_cards`, `public_modifiers`, `_redact_events`, `_redact_pending`, CP in `_view` and `extra["shop"]`.
- **Card play is owner/foe symmetric.** This covers `use_card`, `_check_defense`, `_intercept_pool` (including F-22 card rows, with defending team = `foe`), `detection_check`, BMD and GPI, and `cardDefensePanel`.
- **Influence sign.** `_h_roll_table` and `_h_influence_delta` flip the sign for a Red owner. **In JSON, influence numbers are counted from the owner's side.** So a Red `+3` moves the US meter −3.

## 1. Red buy step, symmetric privacy, Blue as defender

### 1.1 Buy step
- **Engine:** no change to the flow.
- **`cards.buyable` docstring:** drop "(Only Blue does for now.)".
- **Gate and UI texts (`web/app.js`, `buyPanel`):**
  - Blue's hint ends: "When you click Done, the screen passes to Red, who buys in private."
  - Red's hint ends: "When you click Done, the turn order is chosen."
  - The button reads **"Done buying: hand the screen to Red"** when `GAME.buy_team === 'blue'` and a Red card exists in `CARDS`. Otherwise it reads "Done buying".
  - Delete the special message in `cardsPanel` ("Red has no cards yet (cards are Blue only for now)", app.js:1076-1078).

### 1.2 New privacy leak to close: card uids and modifier ids
Today one counter (`next_card`) numbers every card. Now that both teams buy, a team can count the other team's hidden cards from the gaps in its own uids.
- **`cards.new_card`:**
  - add `state["card_seq"] = {"blue": 0, "red": 0}`;
  - the uid number is `2*k+1` for Blue and `2*k+2` for Red, where `k = card_seq[owner]`, and the uid is `f"c{n}"`;
  - then `card_seq[owner] += 1`;
  - set `state["next_card"] = max(next_card, n + 1)`. It stays "1 + highest uid number", so invariant S7 still holds.
- **`engine.new_game`** adds `"card_seq": {"blue": 0, "red": 0}`.
- **`engine.migrate`** does `setdefault("card_seq", {"blue": N, "red": N})`, where `N = next_card`. New uids then never collide with old ones.
- **`api.PRIVATE_KEYS`** and `tests/invariants._FORBIDDEN_KEYS` gain `"card_seq"`.
- **`cards.public_modifiers`:** for a viewer other than `"all"`, drop the `"id"` key from each row. The UI never reads `m.id`, and gaps in the ids reveal hidden attach-bonus modifiers.

### 1.3 Blue as defender
The mechanics are already symmetric. Add these small pieces:
- **`card_strike` `ballistic: true`** (DF-21D, DF-16, DF-26):
  - In `_h_card_strike`: `ctx_roll = {"bmd_penalty": e.get("bmd_penalty") or 0, "ballistic": True} if e.get("bmd_penalty") or e.get("ballistic") else None`.
  - Print the "intercepts are −N" line only when `bmd_penalty` is set.
  - Result: PATRIOT uses its `bmd_roll` 12, THAAD and Aegis keep their rating, and there is no penalty.
- **`pending_card_incoming`** also returns `"ballistic": bool`. `_redact_pending` passes it with `bmd_penalty`.
- **`cardDefensePanel` hint:** "(ballistic: PATRIOT uses its BMD rating)".

### 1.4 Every "cards are Blue only" assumption, and what to do

| Where | Change |
|---|---|
| `lcip/cards.py:352` `buyable` docstring | Reword |
| `lcip/cards.py:39` `DEFAULTS["team"]="blue"` | Keep. Every Red entry states `"team":"red"` |
| `lcip/cards.py:488-497` `new_card` global uid | 1.2 |
| `lcip/cards.py:1908` `public_modifiers` | 1.2 |
| `lcip/engine.py:1339` umpire `phase=buy` sets Blue | Keep (Blue first) |
| `web/app.js:1008-1031` `buyPanel` | 1.1 and section 5 |
| `web/app.js:1076-1078` `cardsPanel` Red message | Delete |
| `tests/test_cards.py:37` `give()` returns `f"c{next_card-1}"` | `return list(g["cards"])[-1]`. Same fix at `tests/test_stage7.py:504`. Replace literal `"c1"`/`"c2"` with returned uids wherever a test creates cards of both teams or several of one team |
| `tests/test_cards.py:86` and `tests/test_cards_stage4.py:66-67` (`len == 91`, `NEW_IDS`) | Count Blue cards only: `NEW_IDS = {Blue ids} - STAGE3`; total `len(CC.cards) == 174` |
| `tests/test_cards.py:123, 186, 230` ("Red has no cards…", Red skipped) | Red now buys: use `end_buying(g)`, and assert `("buy","red")` after Blue's `end_buy`. The "no cards to buy" refusal moves to the existing custom-catalog block |
| `tests/test_cards.py:524` V-BAT test | Rewrite (section 3) |
| `tests/test_card_pairs.py:908-943` `one_copy_game` / `test_pair_23` | Red starts with 50 CP. Buy as `defn["team"]`, after Blue's `end_buy` for Red cards. The refusal text uses that team |
| `tests/test_card_pairs.py:1295` `damage()` "own" uses Blue units | Use the playing team's units |
| `tests/test_card_pairs.py:1405, 1631-1632` spawn skip | Skip when the spawned `unit_type` team ≠ the playing team |
| `tests/test_simulation.py:175-183` | Section 7 |
| `tests/invariants.py` P3 | Section 7 |
| `docs/v0.91/decisions.md` "Cards are Blue only" | Superseded. Note it in the V0.92 report, not in that file |

## 2. Red cards (83) and new mechanics

**Id rule:** every Red card id is prefixed `red_`. 45 of the 83 names collide with Blue names, so a mixed scheme invites mistakes. Names stay as in the notes.

**Kind and uses rule** (as in stage 4):
- "once per turn", "persistent" or "while used" → `persistent` / `per_turn`;
- attach-only → `uses: null`;
- otherwise `temporary` / `once`.

**Tactical cyber attack** is listed twice in the notes. It is one card.

**Totals:** purple 5 · yellow 15 · green 14 · red 22 · blue 27 = **83**, so 174 cards in all.

### 2.1 New schema fields (no new handlers)
Add each to `CardCatalog._check_effect` and `_validate`. Each defaults so that the 91 Blue cards load unchanged.

| Field | Validation | Behaviour |
|---|---|---|
| `TAGS` += `"ballistic"`, `"host_nation"` | | Blue `host_nation_log` tags become `["logistics","host_nation"]` |
| `card_strike.ballistic` (bool) | | 1.3 |
| `card_strike.from_charges` (bool) | Card must have `charges`, and `shots == charges` | In `_plan`, the total is `1 ≤ shots ≤ card["charges"]`. Otherwise refuse with "Assign 1 to {n} shot(s) ({n} left)". In `_resolve`, `charges -= total shots` (instead of 1). `_needs.strike` carries `from_charges`. The UI header reads "Assign 1 to {c.charges} shots" and does not demand an exact total |
| `spawn_unit.count` (int ≥ 1, default 1) | | Loop `count` times. Names follow the existing " 2", " 3" rule |
| `ap_delta.tf = "others"` | Only with `who: "own"` | `tfs` = own task forces that are `playable` and are not `active_tf`. With none: "{name}: no other task force, no effect". In team mode, `_apply_ap(team, delta*len(tfs))` |
| `modifier.halve` (bool) | Needs `kinds == ["lrs"]` and `delta == 0` | See below |
| `modifier.extend_if_tags` (list of tags) | | See below |
| `BLOCKS` += `"influence"`, `"resupply"` | | See below |
| `MOD_KINDS` += `"joint_fires"` | | See below |

**`modifier.halve`:**
- `add_modifier` stores `halve`.
- `engine.roll_parts` and `cards.card_roll_parts`, for kind `lrs`, after the additive parts: if any live halve modifier applies (`modifier_applies(..., "lrs", unit, target)`, and `public` is respected) and `cur > 0`, add `(label, cur//2 - cur)`. This halves once, rounding down.
- `reveal_sources` and `card_roll_parts` "used" include the halve source.
- `_h_modifier` text: "{name}: {Team} LRS ratings halved this turn".

**`modifier.extend_if_tags`** (Breaking Link 16):
- Stored as `m["extend_tags"]`, with `m["extended"] = False`.
- **`_resolve`:** after the effects, set `state["card_uses"][-1]["ok"] = ok`. `ok` is true when the card was not destroyed or nullified by detection, the card-level check passed, and no `_check` failed. `_check` sets `ctx["missed"]`, and `_h_dice` sets it when there are 0 successes.
- **Then `_extend_pairs(state, cc, owner, events)`:** for each live modifier of the owner's card with `extend_tags`, `until_turn == turn` and `not extended`, look for a `card_uses` entry of the same team and turn with `ok`, a different uid, and tags ∩ `extend_tags`. If one exists:
  - `until_turn += 1`, `extended = True`;
  - public event: "Breaking Link 16 lasts until the end of turn {t+1} (paired with {name})".
- This covers both orders of play.

**`block` / `"influence"`** (Censorship):
- In `_h_roll_table` (track `influence`) and `_h_influence_delta`, before `change_influence`: `m = _find_block(state, ctx["foe"], "influence")`.
- If `m`: reveal it, `_use_up`, and log "{label} blocks {Owner}'s attempt to move the influence meter".
- Loss milestones and umpire edits are never blocked.

**`block` / `"resupply"`** (Logistics attack):
- `engine.resupply` calls `m = blocked(state, src, "resupply")` after `require_not_blocked`.
- It then raises "{src} can't resupply this turn ({label})".

**`MOD_KINDS` `"joint_fires"`:**
- `engine.require_acting(u)` also passes when `u["team"]` equals the acting team and a live `joint_fires` modifier of that team exists.
- `engine.resupply`'s own source check is unchanged.
- `_h_modifier` text: "{name}: {Team} units in other task forces may act this turn, paying from the acting task force's AP".
- UI: when such a modifier is live for the acting team, the unit pickers for attack, assault, move, ASW and torpedo list the units of every own playable task force, grouped by task force.

**`_h_modifier` text for `card_lock`:** "{Team} can't play {tags or 'any'} cards {when}".

**`data/units.json`** gets two new types:
```json
{"id":"red_sof","team":"red","label":"Special operations (card)","category":"ground","hp":1,"fixed_return_fire":2,"supplies":[],"weapons":[{"key":"close","kind":"close","label":"Ground assault","roll":5,"supply":null}],"units":[],"notes":"Created by the Red HALO card."},
{"id":"red_proxy","team":"red","label":"Proxy force (card)","category":"ground","hp":1,"supplies":[],"weapons":[{"key":"close","kind":"close","label":"Close assault","roll":3,"supply":null}],"units":[],"notes":"Created by the Proxy forces card."}
```

### 2.2 The entries
Append them after `p8a` in this order.

**Purple**
```json
{"id":"red_cap","name":"Combat air patrols","text":"Fighter, 2 HP. Once per turn roll 1 die; on 1-12 choose: nullify up to 2 enemy aviation cards; enemy attack rolls against 1 of your aviation cards -7 this turn; or reveal all units in 1 naval hex. Enemy fighters or air defense detect it on 1-5, then intercept at their own rating (-1 HP).","team":"red","category":"purple","cost":3,"kind":"persistent","uses":"per_turn","hp":2,"tags":["fighter","aviation"],"detection":{"by":["fighter","ada"],"detect":5,"on_detect":"damage"},"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify up to 2 enemy aviation cards","effects":[{"type":"nullify","tags":["aviation"],"count":2}]},{"label":"Enemy attacks on 1 of your aviation cards -7 this turn","effects":[{"type":"modifier","kinds":["card_attack","nullify"],"delta":-7,"who":"enemy","against":"own_card","pick_tags":["aviation"],"duration":"turn"}]},{"label":"Reveal all units in 1 naval hex","effects":[{"type":"instruction","text":"Reveal all units in 1 naval hex."}]}]}]},
{"id":"red_aewc","name":"Airborne early warning and control","text":"Once per turn: +3 to your fighter cards' nullify and intercept values this turn. An enemy fighter detects it on 1-12.","team":"red","category":"purple","cost":4,"kind":"persistent","uses":"per_turn","tags":["aviation"],"detection":{"by":["fighter"],"detect":12,"on_detect":"damage"},"effects":[{"type":"modifier","kinds":["nullify","intercept"],"delta":3,"who":"own","card_tags":["fighter"],"duration":"turn"}]},
{"id":"red_hq9b","name":"HQ-9B IAMD","text":"Attach to a rocket unit: +2 HP and 4 intercept rolls at 1-14.","team":"red","category":"purple","cost":2,"kind":"persistent","uses":null,"tags":["ada"],"attach":{"categories":["rocket"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"HQ-9B","start":4}],"weapons":[{"key":"hq9b","kind":"intercept","label":"HQ-9B intercept","roll":14,"slot":"s"}]}],"effects":[]},
{"id":"red_hq22","name":"HQ-22 IAMD","text":"Attach to a rocket unit: +2 HP and 4 intercept rolls at 1-15.","team":"red","category":"purple","cost":4,"kind":"persistent","uses":null,"tags":["ada"],"attach":{"categories":["rocket"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"HQ-22","start":4}],"weapons":[{"key":"hq22","kind":"intercept","label":"HQ-22 intercept","roll":15,"slot":"s"}]}],"effects":[]},
{"id":"red_hq16b","name":"HQ-16B IAMD","text":"Attach to a rocket unit: +2 HP and 6 intercept rolls at 1-13.","team":"red","category":"purple","cost":2,"kind":"persistent","uses":null,"tags":["ada"],"attach":{"categories":["rocket"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"HQ-16B","start":6}],"weapons":[{"key":"hq16b","kind":"intercept","label":"HQ-16B intercept","roll":13,"slot":"s"}]}],"effects":[]},
```
**Yellow**
```json
{"id":"red_space_satellites","name":"Space satellites","text":"Once per turn roll 1 die; on 1-15 reveal all hidden enemy units in a 3x3 hex area, or reveal 2 enemy ships. Enemy air defense may detect it on 1-5, then intercept it.","team":"red","category":"yellow","cost":4,"kind":"persistent","uses":"per_turn","tags":["space"],"detection":{"by":["ada"],"detect":5,"on_detect":"damage"},"effects":[{"type":"instruction","check":15,"text":"Reveal all hidden enemy units in a 3x3 hex area, or reveal 2 enemy ships."}]},
{"id":"red_hab","name":"High altitude balloons","text":"Once per turn choose, then roll 1 die; on 1-14: reveal enemy units in 2 adjacent hexes, or remove 1 cube from your tactical network. Enemy air defense may intercept it.","team":"red","category":"yellow","cost":3,"kind":"persistent","uses":"per_turn","tags":["recon"],"detection":{"by":["ada"],"detect":20,"on_detect":"damage"},"effects":[{"type":"choice","check":14,"options":[{"label":"Reveal enemy units in 2 adjacent hexes","effects":[{"type":"instruction","text":"Reveal enemy units in 2 adjacent hexes."}]},{"label":"Remove 1 cube from your network","effects":[{"type":"network_delta","who":"own","delta":-1}]}]}]},
{"id":"red_ai_sigint","name":"AI-enabled signal intelligence","text":"AI, EMS. Roll 1 die; on 1-15 revealed enemy units cannot conceal this turn.","team":"red","category":"yellow","cost":3,"kind":"temporary","uses":"once","tags":["ai","ems"],"effects":[{"type":"instruction","check":15,"text":"All revealed enemy units cannot conceal this turn."}]},
{"id":"red_y8q","name":"Y-8Q surveillance","text":"Once per turn choose 1: reveal up to 4 naval units (roll 1-13); reveal enemy units on 3 adjacent land hexes (roll 1-11); or search up to 4 naval hexes for subs (detect, then 1-13 sinks it).","team":"red","category":"yellow","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation"],"effects":[{"type":"choice","options":[{"label":"Reveal up to 4 naval units","effects":[{"type":"instruction","check":13,"text":"Reveal up to 4 naval units on the map or in one naval zone."}]},{"label":"Reveal 3 adjacent land hexes","effects":[{"type":"instruction","check":11,"text":"Reveal enemy units on 3 adjacent land hexes."}]},{"label":"Search up to 4 naval hexes","effects":[{"type":"asw","max_targets":4,"kill":13}]}]}]},
{"id":"red_maritime_militia","name":"Maritime militia","text":"Roll 4 dice: for each roll of 1-11 reveal 1 enemy naval unit anywhere on the map.","team":"red","category":"yellow","cost":1,"kind":"temporary","uses":"once","tags":["militia","naval"],"effects":[{"type":"dice","count":4,"roll":11,"success":[{"type":"instruction","text":"Reveal {n} enemy naval unit(s) anywhere on the map."}]}]},
{"id":"red_behind_enemy_lines","name":"Behind enemy lines","text":"Roll 1 die; on 1-12 reveal all hidden units in one land hex; your LRS values against the units you select there +2 this turn.","team":"red","category":"yellow","cost":1,"kind":"temporary","uses":"once","tags":[],"check":12,"select":{"when":"after","count":null,"team":"enemy","categories":["ground","rocket","ada","logistics"]},"effects":[{"type":"instruction","text":"Reveal all hidden units in one land hex. Select the units you target."},{"type":"modifier","kinds":["lrs"],"delta":2,"who":"own","against":"selected","duration":"turn"}]},
{"id":"red_humint","name":"Human intelligence","text":"Roll 1 die; on 1-14 reveal all land units in any 2 hexes.","team":"red","category":"yellow","cost":2,"kind":"temporary","uses":"once","tags":["recon"],"effects":[{"type":"instruction","check":14,"text":"Reveal all land units in any 2 hexes."}]},
{"id":"red_ai_planning","name":"AI-enabled planning","text":"AI. Every other task force of your team gets 1 more AP this turn.","team":"red","category":"yellow","cost":3,"kind":"temporary","uses":"once","tags":["ai"],"effects":[{"type":"ap_delta","who":"own","delta":1,"tf":"others","at":"now"}]},
{"id":"red_intelligized_networks","name":"Intelligized networks","text":"AI. Roll 1 die; on 1-11 choose: every enemy attack on your action points this turn is nullified, or one of your task forces gets 3 more AP this turn.","team":"red","category":"yellow","cost":3,"kind":"temporary","uses":"once","tags":["ai"],"effects":[{"type":"choice","check":11,"options":[{"label":"Block enemy attacks on your AP this turn","effects":[{"type":"modifier","kinds":["block"],"blocks":"ap_loss","delta":0,"who":"own","duration":"turn"}]},{"label":"One task force +3 AP","effects":[{"type":"ap_delta","who":"own","delta":3,"tf":"choose","at":"now"}]}]}]},
{"id":"red_tactical_uas","name":"Tactical UAS","text":"Place 1 ISR marker on the host unit before its first move. It moves up to 3 hexes per turn within 6 hexes of the host and reveals any enemy unit it flies over.","team":"red","category":"yellow","cost":1,"kind":"temporary","uses":"once","tags":["aviation","unmanned"],"effects":[{"type":"instruction","text":"Place 1 ISR marker on the host unit before its first move. It moves up to 3 hexes per turn within 6 hexes of the host and reveals any enemy unit it flies over."}]},
{"id":"red_ai_targeting","name":"AI-enabled targeting","text":"AI. Once per turn roll 1 die; on 1-12 ground assaults and LRS attacks ignore all MILDEC counters in any 2 hexes (intercepts are not affected).","team":"red","category":"yellow","cost":3,"kind":"persistent","uses":"per_turn","tags":["ai"],"effects":[{"type":"instruction","check":12,"text":"Ignore all MILDEC effects in any 2 hexes: ground assault and LRS attacks disregard MILDEC counters. This does not affect intercepts."}]},
{"id":"red_mil_intel","name":"Military intelligence","text":"Roll 1 die; on 1-12 temporarily reveal 5 opposing units, then conceal them again.","team":"red","category":"yellow","cost":1,"kind":"temporary","uses":"once","tags":["recon"],"effects":[{"type":"instruction","check":12,"text":"Temporarily reveal 5 opposing units, then conceal them again."}]},
{"id":"red_helo_asw","name":"Helo ASW","text":"Attach to a DDG. Use once to deploy 2 cubes in 2 adjacent hexes within 5 hexes of the host; then at the start of each turn roll 1 die: on 1-15 a submarine there is detected.","team":"red","category":"yellow","cost":1,"kind":"persistent","uses":"once","tags":["aviation"],"attach":{"categories":["ship"],"types":["red_ship2","red_ship4"]},"effects":[{"type":"instruction","text":"Deploy 2 cubes in 2 adjacent hexes within 5 hexes of the host."}],"on_turn_start":[{"type":"instruction","check":15,"text":"A submarine in the Helo ASW hexes is detected."}]},
{"id":"red_quadcopter","name":"Quadcopter drone","text":"Attach to a ground unit. Once per turn target 1 hex within 2 hexes of the host: your assault and LRS values against the units in it +4 this turn (select them).","team":"red","category":"yellow","cost":1,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],"attach":{"categories":["ground"]},"select":{"when":"after","count":null,"team":"enemy"},"effects":[{"type":"instruction","text":"Target 1 hex within 2 hexes of the host. Select its enemy units."},{"type":"modifier","kinds":["lrs","close"],"delta":4,"who":"own","against":"selected","duration":"turn"}]},
{"id":"red_uuv_isr","name":"Unmanned underwater ISR","text":"Attach to a naval unit. Once per turn roll 1 die; on 1-15 reveal all hidden units in a naval hex within 10 hexes of the host.","team":"red","category":"yellow","cost":1,"kind":"persistent","uses":"per_turn","tags":["uuv","unmanned","naval","recon"],"attach":{"categories":["ship","sub"]},"effects":[{"type":"instruction","check":15,"text":"Reveal all hidden units in a naval hex within 10 hexes of the host."}]},
```
**Green**
```json
{"id":"red_ugv","name":"UGV","text":"Attach to a ground unit: +2 HP and +6 to its close assault roll, permanently.","team":"red","category":"green","cost":1,"kind":"persistent","uses":null,"tags":["unmanned"],"attach":{"categories":["ground"]},"on_attach":[{"type":"attach_bonus","hp":2,"modifiers":[{"kinds":["close"],"delta":6,"units":"host","duration":"persistent"}]}],"effects":[]},
{"id":"red_heavy_lift","name":"Heavy lift","text":"Persistent. Once per turn: 4 supply split among nearby units. An enemy fighter detects it on 1-15 and, if it intercepts, nullifies it.","team":"red","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation","logistics"],"detection":{"by":["fighter"],"detect":15,"on_detect":"nullify"},"effects":[{"type":"resupply","total":4,"count":4,"team":"own"}]},
{"id":"red_mine_clearing","name":"Mine clearing","text":"Unmanned. Roll 2 dice: each roll of 1-10 nullifies 1 enemy naval mine card.","team":"red","category":"green","cost":3,"kind":"temporary","uses":"once","tags":["unmanned"],"effects":[{"type":"dice","count":2,"roll":10,"success":[{"type":"nullify","tags":["mine"],"count":1}]}]},
{"id":"red_patrol_boats","name":"Patrol boats","text":"Put 1 ISR marker on the map. 4 LRS rolls at 1-14 in total, against naval targets only; each use fires any number of the rolls left.","team":"red","category":"green","cost":3,"kind":"persistent","uses":"unlimited","charges":4,"tags":["naval"],"effects":[{"type":"card_strike","shots":4,"roll":14,"from_charges":true,"targets":{"categories":["ship","sub"]}}]},
{"id":"red_seaplane","name":"Seaplane","text":"Once per turn: +2 supply to one unit. An enemy fighter must roll 1-16 to detect it.","team":"red","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation","logistics"],"detection":{"by":["fighter"],"detect":16,"on_detect":"damage"},"effects":[{"type":"resupply","each":2,"count":1,"team":"own"}]},
{"id":"red_logistics_unmanned","name":"Logistics unmanned","text":"Attach to a supply unit. Once per turn: resupply 2 units from the host's supply.","team":"red","category":"green","cost":2,"kind":"persistent","uses":"per_turn","tags":["unmanned","logistics"],"attach":{"categories":["logistics"]},"effects":[{"type":"resupply","count":2,"team":"own","source":"host"}]},
{"id":"red_halo","name":"HALO","text":"Adds a 1 HP special operations unit to the acting task force: ground assault only, hits on 1-5, unlimited rolls; it fires back 2 times each time it is assaulted.","team":"red","category":"green","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"spawn_unit","unit_type":"red_sof","name":"HALO team"}]},
{"id":"red_active_denial","name":"Active denial system","text":"Attach to a ground unit. Once per turn roll 1 die; on 1-13 enemy units in the host's hex cannot take any core action this turn (select them).","team":"red","category":"green","cost":2,"kind":"persistent","uses":"per_turn","tags":[],"attach":{"categories":["ground"]},"check":13,"select":{"when":"after","count":null,"team":"enemy"},"effects":[{"type":"instruction","text":"Enemy units in the host's hex cannot take core actions this turn. Select them."},{"type":"modifier","kinds":["block"],"blocks":"actions","delta":0,"who":"enemy","units":"selected","duration":"turn"}]},
{"id":"red_combat_engineers","name":"Combat engineers","text":"Attach to a ground unit. Once per turn roll 2 dice to clear mines: each 1-8 removes 1 mine; each other roll costs the host 1 HP.","team":"red","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":[],"attach":{"categories":["ground"]},"effects":[{"type":"dice","count":2,"roll":8,"success":[{"type":"instruction","text":"Remove {n} mine(s)."}],"fail":[{"type":"damage_host","amount":1}]}]},
{"id":"red_sof_sabotage","name":"SOF sabotage","text":"Roll 1 die; on 1-12 one enemy logistics unit loses 3 supply.","team":"red","category":"green","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"resupply","check":12,"each":3,"count":1,"team":"enemy","categories":["logistics"]}]},
{"id":"red_logistics_resiliency","name":"Logistics resiliency","text":"Once per turn choose: +2 supply to one logistics unit; or arm it: the next enemy card attack on your logistics cards is nullified on a roll of 1-12, and this card is then discarded.","team":"red","category":"green","cost":5,"kind":"persistent","uses":"per_turn","tags":["logistics"],"effects":[{"type":"choice","options":[{"label":"+2 supply to one logistics unit","effects":[{"type":"resupply","each":2,"count":1,"team":"own","categories":["logistics"]}]},{"label":"Shield your logistics cards","effects":[{"type":"modifier","kinds":["shield"],"delta":0,"who":"own","card_tags":["logistics"],"shield_check":12,"consume":"discard","count":1,"duration":"persistent"}]}]}]},
{"id":"red_uuv_defense","name":"UUV defense","text":"Once per turn roll 1 die; on 1-11 nullify 1 enemy UUV card.","team":"red","category":"green","cost":3,"kind":"persistent","uses":"per_turn","tags":[],"effects":[{"type":"nullify","check":11,"tags":["uuv"],"count":1}]},
{"id":"red_expeditionary_log","name":"Expeditionary logistics","text":"Single use: +8 supply to one of your logistics units (it may go over its starting amount). The enemy may first target it with LRS.","team":"red","category":"green","cost":5,"kind":"temporary","uses":"once","tags":["logistics"],"detection":{"by":["lrs"],"detect":20,"on_detect":"damage"},"effects":[{"type":"resupply","each":8,"count":1,"team":"own","categories":["logistics"],"over_cap":true}]},
{"id":"red_proxy_forces","name":"Proxy forces","text":"Adds 4 proxy units (1 HP each) to the acting task force: close assault at 1-3 with unlimited supply.","team":"red","category":"green","cost":5,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"spawn_unit","unit_type":"red_proxy","name":"Proxy force","count":4}]},
```
**Red**
```json
{"id":"red_yj12b","name":"YJ-12B anti-ship missile","text":"Attach to a rocket unit: +2 HP and 4 LRS rolls at 1-14.","team":"red","category":"red","cost":2,"kind":"persistent","uses":null,"tags":[],"attach":{"categories":["rocket"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"YJ-12B","start":4}],"weapons":[{"key":"yj12b","kind":"lrs","label":"YJ-12B","roll":14,"slot":"s"}]}],"effects":[]},
{"id":"red_hgv","name":"Hypersonic glide vehicle","text":"Hypersonic. 4 LRS rolls at 1-18. The enemy's intercept values are reduced by 8. Removed after use.","team":"red","category":"red","cost":5,"kind":"temporary","uses":"once","tags":["hypersonic"],"effects":[{"type":"card_strike","shots":4,"roll":18,"bmd_penalty":8}]},
{"id":"red_h6k_cluster","name":"H-6K cluster bomb","text":"6 LRS rolls at 1-11. An enemy fighter must roll 1-14 to detect it, then intercept it, or it fires. Removed after use.","team":"red","category":"red","cost":3,"kind":"temporary","uses":"once","tags":["aviation","bomber"],"detection":{"by":["fighter"],"detect":14,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":6,"roll":11}]},
{"id":"red_df10a","name":"DF-10A Long Sword","text":"Attach to a rocket unit: +2 HP and 4 LRS rolls at 1-14.","team":"red","category":"red","cost":3,"kind":"persistent","uses":null,"tags":[],"attach":{"categories":["rocket"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"DF-10A","start":4}],"weapons":[{"key":"df10a","kind":"lrs","label":"DF-10A Long Sword","roll":14,"slot":"s"}]}],"effects":[]},
{"id":"red_df21d","name":"DF-21D ballistic missile","text":"Ballistic. 4 LRS rolls at 1-16. Removed after use.","team":"red","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["ballistic"],"effects":[{"type":"card_strike","shots":4,"roll":16,"ballistic":true}]},
{"id":"red_df16","name":"DF-16 ballistic missile","text":"Ballistic. 4 LRS rolls at 1-15. Removed after use.","team":"red","category":"red","cost":3,"kind":"temporary","uses":"once","tags":["ballistic"],"effects":[{"type":"card_strike","shots":4,"roll":15,"ballistic":true}]},
{"id":"red_gj11","name":"GJ-11 unmanned","text":"Unmanned. 1 LRS roll at 1-12. An enemy fighter must first roll 1-9 to detect it. Removed after use.","team":"red","category":"red","cost":2,"kind":"temporary","uses":"once","tags":["aviation","unmanned"],"detection":{"by":["fighter"],"detect":9,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":1,"roll":12}]},
{"id":"red_h6k_strike","name":"H-6K aerial strike","text":"4 LRS rolls at 1-14. An enemy fighter must roll 1-14 to detect it, then intercept it, or it fires. Removed after use.","team":"red","category":"red","cost":3,"kind":"temporary","uses":"once","tags":["aviation","bomber"],"detection":{"by":["fighter"],"detect":14,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":4,"roll":14}]},
{"id":"red_naval_swarm","name":"Naval swarm","text":"2 uses. Each use: 4 LRS rolls at 1-8 against naval units only.","team":"red","category":"red","cost":2,"kind":"temporary","uses":"unlimited","charges":2,"tags":["naval"],"effects":[{"type":"card_strike","shots":4,"roll":8,"targets":{"categories":["ship","sub"]}}]},
{"id":"red_uuv_attack","name":"UUV attack","text":"Unmanned. Attach to a naval unit. Once per turn: up to 2 torpedo attacks on enemy ships (range 2), hitting on 1-12. An ASW-capable target first searches for the UUV on 1-14.","team":"red","category":"red","cost":4,"kind":"persistent","uses":"per_turn","tags":["uuv","unmanned","naval"],"attach":{"categories":["ship","sub"]},"effects":[{"type":"torpedo","shooter":"card","roll":12,"asw_detect":14,"attacks":2}]},
{"id":"red_ch7","name":"CH-7 unmanned","text":"Unmanned. Once per turn roll 1 die; on 1-13 choose: your fighter cards' LRS values +4 this turn, or reveal 3 adjacent hexes. Enemy fighters or air defense detect it on 1-9.","team":"red","category":"red","cost":4,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],"detection":{"by":["fighter","ada"],"detect":9,"on_detect":"damage"},"effects":[{"type":"choice","check":13,"options":[{"label":"Fighter cards' LRS +4 this turn","effects":[{"type":"modifier","kinds":["lrs"],"delta":4,"who":"own","card_tags":["fighter"],"duration":"turn"}]},{"label":"Reveal 3 adjacent hexes","effects":[{"type":"instruction","text":"Reveal 3 adjacent hexes on the map."}]}]}]},
{"id":"red_maritime_mines","name":"Maritime mines","text":"Reaction. Place the minefield on the map. When an enemy naval unit triggers a mine, select it and roll 1 die: on 1-10 it loses 1 HP.","team":"red","category":"red","cost":3,"kind":"persistent","uses":"unlimited","timing":"reaction","tags":["mine","naval"],"select":{"count":1,"team":"enemy","categories":["ship","sub"]},"effects":[{"type":"direct_damage","check":10,"amount":1,"target":"selected"}]},
{"id":"red_scatterable_mines","name":"Scatterable mines","text":"Reaction. As maritime mines, but the roll is 1-9: when an enemy naval unit triggers a mine, select it and roll 1 die; on 1-9 it loses 1 HP.","team":"red","category":"red","cost":2,"kind":"persistent","uses":"unlimited","timing":"reaction","tags":["mine","naval"],"select":{"count":1,"team":"enemy","categories":["ship","sub"]},"effects":[{"type":"direct_damage","check":9,"amount":1,"target":"selected"}]},
{"id":"red_torpedo_attack","name":"Torpedo attack","text":"One use: 2 torpedo attacks from one of your submarines (range 2, normal ASW check first).","team":"red","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["naval"],"effects":[{"type":"torpedo","shooter":"own_sub","attacks":2}]},
{"id":"red_gj2","name":"GJ-2 unmanned","text":"Unmanned. Roll 1 die; on 1-14 choose: reveal all units in 2 hexes and +4 to your LRS values against the units you select there this turn; or add 1 cube to the enemy tactical network. Enemy fighters or air defense detect it on 1-16.","team":"red","category":"red","cost":3,"kind":"temporary","uses":"once","tags":["aviation","unmanned"],"select":{"when":"after","count":null,"team":"enemy"},"detection":{"by":["fighter","ada"],"detect":16,"on_detect":"damage"},"effects":[{"type":"choice","check":14,"options":[{"label":"Reveal 2 hexes, LRS +4 against their units","effects":[{"type":"instruction","text":"Reveal all units in 2 hexes. Select those units."},{"type":"modifier","kinds":["lrs"],"delta":4,"who":"own","against":"selected","duration":"turn"}]},{"label":"Add 1 cube to the enemy network","effects":[{"type":"network_delta","who":"enemy","delta":1}]}]}]},
{"id":"red_joint_fires","name":"Joint fires","text":"Your acting task force gets 3 more AP this turn, and this turn your units in other task forces may act during your activations, paying from the acting task force's AP.","team":"red","category":"red","cost":5,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"ap_delta","who":"own","delta":3,"tf":"acting","at":"now"},{"type":"modifier","kinds":["joint_fires"],"delta":0,"who":"own","duration":"turn"}]},
{"id":"red_gj1d","name":"GJ-1D","text":"Unmanned. Roll 1 die; on 1-12 choose: reveal all units in 1 hex, or hit 1 enemy unit (1 LRS roll at 1-12). Enemy fighters or air defense detect it on 1-17.","team":"red","category":"red","cost":2,"kind":"temporary","uses":"once","tags":["aviation","unmanned"],"detection":{"by":["fighter","ada"],"detect":17,"on_detect":"damage"},"effects":[{"type":"choice","options":[{"label":"Reveal all units in 1 hex","effects":[{"type":"instruction","check":12,"text":"Reveal all units in 1 hex."}]},{"label":"Hit 1 unit","effects":[{"type":"card_strike","shots":1,"roll":12}]}]}]},
{"id":"red_h20","name":"H-20 bomber","text":"6 LRS rolls at 1-15. An enemy fighter must roll 1-6 to detect it, then intercept it, or it fires. Removed after use.","team":"red","category":"red","cost":5,"kind":"temporary","uses":"once","tags":["aviation","bomber"],"detection":{"by":["fighter"],"detect":6,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":6,"roll":15}]},
{"id":"red_yj18","name":"YJ-18 anti-ship missile","text":"Attach to a rocket unit: +2 HP and 4 LRS rolls at 1-13.","team":"red","category":"red","cost":1,"kind":"persistent","uses":null,"tags":[],"attach":{"categories":["rocket"]},"on_attach":[{"type":"attach_bonus","hp":2,"slots":[{"key":"s","label":"YJ-18","start":4}],"weapons":[{"key":"yj18","kind":"lrs","label":"YJ-18","roll":13,"slot":"s"}]}],"effects":[]},
{"id":"red_ch901","name":"CH-901 swarm","text":"Unmanned. 8 LRS rolls at 1-12 in total; each use fires any number of the rolls left.","team":"red","category":"red","cost":2,"kind":"persistent","uses":"unlimited","charges":8,"tags":["aviation","unmanned"],"effects":[{"type":"card_strike","shots":8,"roll":12,"from_charges":true}]},
{"id":"red_df26","name":"DF-26 ballistic missile","text":"Ballistic. 6 LRS rolls at 1-16. Ballistic missile defense, including Aegis, may intercept it. Removed after use.","team":"red","category":"red","cost":5,"kind":"temporary","uses":"once","tags":["ballistic"],"effects":[{"type":"card_strike","shots":6,"roll":16,"ballistic":true}]},
{"id":"red_z10","name":"Z-10 attack helicopter","text":"Only if a FARP is on the map. Once per turn: 2 LRS rolls at 1-11. An enemy fighter must first roll 1-15 to detect it.","team":"red","category":"red","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation"],"requires":{"confirm":"A FARP is on the map"},"detection":{"by":["fighter"],"detect":15,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":2,"roll":11}]},
```
**Blue** (influence bands are counted from Red's side: +3 moves the US meter −3)
```json
{"id":"red_disinformation","name":"Disinformation operations","text":"Roll 1 die: 1-5 influence -3, 6-11 -2, 12 no change, 13-16 +1, 17-20 +4.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[5,3],[11,2],[12,0],[16,-1],[20,-4]]}]},
{"id":"red_tactical_cyber_attack","name":"Tactical cyber attack","text":"Tactical cyber. Roll 1 die; on 1-14 reveal one hex's units; its air defense units and ships cannot intercept this turn (select them).","team":"red","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"check":14,"select":{"when":"after","count":null,"team":"enemy","categories":["ada","ship"]},"effects":[{"type":"instruction","text":"Reveal the units in one hex. Select its air defense units and ships: they cannot intercept this turn."},{"type":"modifier","kinds":["block"],"blocks":"intercept","delta":0,"who":"enemy","units":"selected","duration":"turn"}]},
{"id":"red_cut_the_link","name":"Cut the link","text":"Roll 1 die; on 1-13 a random enemy card that is not attached to a unit is discarded.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"hand_random","check":13,"action":"discard","count":1}]},
{"id":"red_offensive_cyber","name":"Offensive cyber","text":"Strategic cyber; using it costs 2 AP. Roll 1 die; on 1-13 the enemy cannot play any card this turn except cards attached to units. Removed after use.","team":"red","category":"blue","cost":4,"extra_ap":1,"kind":"temporary","uses":"once","tags":["strategic_cyber","cyber"],"effects":[{"type":"modifier","check":13,"kinds":["card_lock"],"delta":0,"who":"enemy","duration":"turn"}]},
{"id":"red_defensive_cyber","name":"Defensive cyber","text":"Strategic cyber. Roll 1 die; on 1-12 choose: nullify 1 enemy strategic cyber card, or remove 4 cubes from your tactical network. Removed after use.","team":"red","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":["strategic_cyber","cyber"],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify 1 enemy strategic cyber card","effects":[{"type":"nullify","tags":["strategic_cyber"],"count":1}]},{"label":"Remove 4 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-4}]}]}]},
{"id":"red_ems_defense","name":"EMS defense","text":"EMS. Roll 1 die; on 1-12 choose: nullify 1 enemy EMS (jamming) card, or remove 2 cubes from your tactical network.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["ems"],"effects":[{"type":"choice","check":12,"options":[{"label":"Nullify 1 enemy EMS card","effects":[{"type":"nullify","tags":["ems"],"count":1}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"red_ems_jamming","name":"Electromagnetic spectrum jamming","text":"EMS. Roll 1 die; on 1-14 choose: one enemy task force you pick loses 2 AP this turn, or each enemy task force loses 1 AP this turn.","team":"red","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":["ems"],"effects":[{"type":"choice","check":14,"options":[{"label":"One enemy task force loses 2 AP this turn","effects":[{"type":"ap_delta","who":"enemy","delta":-2,"tf":"choose","at":"now"}]},{"label":"Each enemy task force loses 1 AP this turn","effects":[{"type":"ap_delta","who":"enemy","delta":-1,"tf":"each","at":"now"}]}]}]},
{"id":"red_blindspot","name":"Blindspot","text":"Roll 1 die; on 1-14 nullify the enemy's space satellites card.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"nullify","check":14,"tags":["space"],"count":1}]},
{"id":"red_gps_spoofing","name":"GPS spoofing","text":"Select 2 enemy units and roll 1 die; on 1-11 choose: immobilize both, or their LRS values are -7 this turn.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"select":{"count":2,"team":"enemy"},"effects":[{"type":"choice","check":11,"options":[{"label":"Immobilize both","effects":[{"type":"instruction","text":"The 2 selected units cannot move this turn."}]},{"label":"Their LRS −7 this turn","effects":[{"type":"modifier","kinds":["lrs"],"delta":-7,"who":"enemy","units":"selected","duration":"turn"}]}]}]},
{"id":"red_attack_on_c2","name":"Attack on C2","text":"Tactical cyber. Roll 1 die; on 1-11 choose: nullify 1 random enemy card not attached to a unit this turn, or reveal 2 random enemy cards not attached to a unit.","team":"red","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"effects":[{"type":"choice","check":11,"options":[{"label":"Nullify 1 enemy hand card this turn","effects":[{"type":"hand_random","action":"nullify","count":1,"duration":"turn"}]},{"label":"Reveal 2 enemy hand cards","effects":[{"type":"hand_random","action":"reveal","count":2}]}]}]},
{"id":"red_tactical_cyber_defense","name":"Tactical cyber defense","text":"Tactical cyber. Roll 1 die; on 1-11 choose: nullify 1 enemy cyber card, or remove 2 cubes from your tactical network.","team":"red","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"effects":[{"type":"choice","check":11,"options":[{"label":"Nullify 1 enemy cyber card","effects":[{"type":"nullify","tags":["cyber"],"count":1}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"red_strong_arm","name":"Strong arm diplomacy","text":"Roll 1 die; on 1-14 choose: nullify the enemy's host nation support card, or influence -2.","team":"red","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"choice","check":14,"options":[{"label":"Nullify the enemy host nation card","effects":[{"type":"nullify","tags":["host_nation"],"count":1}]},{"label":"Influence -2","effects":[{"type":"influence_delta","delta":2}]}]}]},
{"id":"red_cyber_exploit","name":"Cyber exploit","text":"Roll 1 die; on 1-14 your cyber cards' roll values are +4 this turn. Removed after use.","team":"red","category":"blue","cost":5,"kind":"temporary","uses":"once","tags":["cyber"],"effects":[{"type":"modifier","check":14,"kinds":["card_check"],"delta":4,"who":"own","card_tags":["cyber"],"duration":"turn"}]},
{"id":"red_coord_degradation","name":"Coordinated degradation","text":"Tactical cyber and EMS. Roll 1 die: 1-2 add 4 cubes to the enemy tactical network, 3-7 add 3, 8-11 add 2, 12-20 nothing.","team":"red","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber","ems"],"effects":[{"type":"roll_table","track":"enemy_network","bands":[[2,4],[7,3],[11,2],[20,0]]}]},
{"id":"red_self_healing_network","name":"Self-healing network","text":"AI. Once per turn roll 1 die; on 1-12 the next enemy attempt this turn to add cubes to your tactical network is nullified.","team":"red","category":"blue","cost":4,"kind":"persistent","uses":"per_turn","tags":["ai"],"effects":[{"type":"modifier","check":12,"kinds":["block"],"blocks":"network_add","count":1,"delta":0,"who":"own","duration":"turn"}]},
{"id":"red_deep_fakes","name":"Deep fakes","text":"Roll 1 die: 1-6 influence -4, 7-13 -2, 14-15 no change, 16-17 +1, 18-20 +4.","team":"red","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[6,4],[13,2],[15,0],[17,-1],[20,-4]]}]},
{"id":"red_false_death","name":"False death notifications","text":"Once per turn roll 1 die: 1-6 influence -3, 7-12 -2, 13-15 no change, 16-18 +1, 19-20 +4.","team":"red","category":"blue","cost":4,"kind":"persistent","uses":"per_turn","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[6,3],[12,2],[15,0],[18,-1],[20,-4]]}]},
{"id":"red_breaking_link16","name":"Breaking Link 16","text":"EMS. Roll 1 die; on 1-13 all enemy LRS values are halved (rounded down) this turn. If another of your EMS or cyber cards succeeds this turn, the effect lasts 1 more turn.","team":"red","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":["ems"],"effects":[{"type":"modifier","check":13,"kinds":["lrs"],"halve":true,"delta":0,"who":"enemy","duration":"turn","extend_if_tags":["ems","cyber"]}]},
{"id":"red_counter_narratives","name":"Counter narratives","text":"Once per turn roll 1 die: 1-3 influence -3, 4-10 -2, 11-12 no change, 13-16 +1, 17-20 +4.","team":"red","category":"blue","cost":3,"kind":"persistent","uses":"per_turn","tags":[],"effects":[{"type":"roll_table","track":"influence","bands":[[3,3],[10,2],[12,0],[16,-1],[20,-4]]}]},
{"id":"red_censorship","name":"Censorship","text":"Roll 1 die; on 1-15 every enemy card's attempt to move the influence meter this turn is nullified.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"modifier","check":15,"kinds":["block"],"blocks":"influence","delta":0,"who":"own","duration":"turn"}]},
{"id":"red_big_brother","name":"Big brother is watching","text":"Roll 4 dice: for each roll of 1-12 reveal 1 enemy unit within or adjacent to a hex with a major city or town.","team":"red","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":["recon"],"effects":[{"type":"dice","count":4,"roll":12,"success":[{"type":"instruction","text":"Reveal {n} enemy unit(s) within or adjacent to a hex with a major city or town."}]}]},
{"id":"red_social_media","name":"Social media exploitation","text":"Roll 5 dice: for each roll of 1-8 reveal 1 enemy unit anywhere on the map.","team":"red","category":"blue","cost":1,"kind":"temporary","uses":"once","tags":["recon"],"effects":[{"type":"dice","count":5,"roll":8,"success":[{"type":"instruction","text":"Reveal {n} enemy unit(s) anywhere on the map."}]}]},
{"id":"red_signal_management","name":"Signal management","text":"Reaction, once per turn. When the enemy tries to reveal one of your units with a card, both teams roll 1 die: if you roll higher, the units stay concealed.","team":"red","category":"blue","cost":3,"kind":"persistent","uses":"per_turn","timing":"reaction","tags":["ems"],"effects":[{"type":"opposed_roll","win":[{"type":"instruction","text":"The targeted units stay concealed."}],"lose":[{"type":"instruction","text":"The reveal goes ahead."}]}]},
{"id":"red_logistics_attack","name":"Logistics attack","text":"Tactical cyber. Roll 1 die; on 1-12 the enemy cannot resupply or use logistics cards this turn.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],"check":12,"effects":[{"type":"modifier","kinds":["block"],"blocks":"resupply","delta":0,"who":"enemy","duration":"turn"},{"type":"modifier","kinds":["card_lock"],"block":"all","card_tags":["logistics"],"delta":0,"who":"enemy","duration":"turn"}]},
{"id":"red_pla_ssf","name":"PLA Strategic Support Force","text":"Tactical cyber and EMS. Roll 1 die; on 1-14 choose: nullify 1 enemy tactical cyber or EMS card; add 1 cube to the enemy tactical network; or remove 2 cubes from yours.","team":"red","category":"blue","cost":5,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber","ems"],"effects":[{"type":"choice","check":14,"options":[{"label":"Nullify 1 enemy tactical cyber or EMS card","effects":[{"type":"nullify","tags":["tactical_cyber","ems"],"count":1}]},{"label":"Add 1 cube to the enemy network","effects":[{"type":"network_delta","who":"enemy","delta":1}]},{"label":"Remove 2 cubes from your network","effects":[{"type":"network_delta","who":"own","delta":-2}]}]}]},
{"id":"red_j16","name":"J-16","text":"Fighter. Roll 1 die; on 1-13 enemy LRS and nullify values against your cards are -9 this turn. Enemy fighters or air defense must first roll 1-11 to detect it.","team":"red","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["fighter","aviation"],"detection":{"by":["fighter","ada"],"detect":11,"on_detect":"damage"},"effects":[{"type":"modifier","check":13,"kinds":["card_attack","nullify"],"delta":-9,"who":"enemy","duration":"turn"}]},
{"id":"red_coord_deception","name":"Coordinated deception","text":"Roll 1 die; on 1-15 conceal 3 of your ground unit stacks.","team":"red","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":[],"effects":[{"type":"instruction","check":15,"text":"Conceal 3 Red unit stacks."}]}
```

### 2.3 Red cost check (`test_red_card_costs` asserts this dict)
- **purple:** cap 3, aewc 4, hq9b 2, hq22 4, hq16b 2
- **yellow:** space_satellites 4, hab 3, ai_sigint 3, y8q 3, maritime_militia 1, behind_enemy_lines 1, humint 2, ai_planning 3, intelligized_networks 3, tactical_uas 1, ai_targeting 3, mil_intel 1, helo_asw 1, quadcopter 1, uuv_isr 1
- **green:** ugv 1, heavy_lift 3, mine_clearing 3, patrol_boats 3, seaplane 3, logistics_unmanned 2, halo 3, active_denial 2, combat_engineers 3, sof_sabotage 3, logistics_resiliency 5, uuv_defense 3, expeditionary_log 5, proxy_forces 5
- **red:** yj12b 2, hgv 5, h6k_cluster 3, df10a 3, df21d 4, df16 3, gj11 2, h6k_strike 3, naval_swarm 2, uuv_attack 4, ch7 4, maritime_mines 3, scatterable_mines 2, torpedo_attack 4, gj2 3, joint_fires 5, gj1d 2, h20 5, yj18 1, ch901 2, df26 5, z10 3
- **blue:** disinformation 3, tactical_cyber_attack 2, cut_the_link 3, offensive_cyber 4, defensive_cyber 4, ems_defense 3, ems_jamming 2, blindspot 3, gps_spoofing 3, attack_on_c2 2, tactical_cyber_defense 2, strong_arm 4, cyber_exploit 5, coord_degradation 4, self_healing_network 4, deep_fakes 4, false_death 4, breaking_link16 4, counter_narratives 3, censorship 3, big_brother 4, social_media 1, signal_management 3, logistics_attack 3, pla_ssf 5, j16 3, coord_deception 2

All ids carry the `red_` prefix.

## 3. V-BAT (Blue)
Replace the entry with:
```json
{"id":"vbat","name":"V-BAT","text":"Once per turn. Can reveal any enemy unit in a hex that this ISR marker passes over.","team":"blue","category":"yellow","cost":1,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],"effects":[{"type":"instruction","text":"Reveal any enemy unit in a hex that this ISR marker passes over."}]}
```
- It has no detection: it is now an instruction card, which supersedes V0.91 decision #1.
- Rewrite `tests/test_cards.py::test_vbat_no_effect_but_detectable` as `test_vbat_instruction`. A use resolves at once with no pending step, costs 1 AP, prints the TABLE line, and a second use in the same turn is refused.
- Check `tests/test_cards.py:954`, which uses a Red V-BAT in a hand.

## 4. AP rule check
The rule: "using a card costs 1 AP, except bonus cards attached to units". Reactions stay free.

The engine already complies, so no card changes:
- `_ap_cost` = 0 for a reaction, otherwise `1 + extra_ap`. Offensive cyber, Blue and Red, costs 2, as the notes say.
- Attach-only cards (`uses: null`) have no use. Their weapons fire as part of the host's attack, at 1 AP per unit.
- Attaching costs 0.
- Helo ASW's turn-start roll, card interceptors spent in defense, detection responses and `card_select` follow-ups all cost 0.
- Per-turn attached cards (GATOR, ANGLICO, Quadcopter, UUV attack and so on) cost 1 per use. That is correct, because they are used, not passive.

No card differs from the rule.

**New test `test_ap_rule_every_card`:**
- for all 174 cards, `form_spec(d)["ap"] == _ap_cost(d)`, which is `0` if reaction, else `1 + extra_ap`;
- in per_tf mode with 20 AP, one use of each usable card drops the acting task force's AP by exactly that amount;
- `attach_card` costs 0.

## 5. Shop UI (`web/app.js` `buyPanel`, `style.css`)
- **State:** replace `shopCat` with `const SHOP_UI = { blue: { cat: null, open: true }, red: { cat: null, open: true } }`, keyed by `GAME.buy_team`. It lives only in client memory and is never sent to the server.
- **Header row:** a toggle button "Shop ▾" or "Shop ▸ (n cards)" flips `open`. When the shop is collapsed, hide the chips and the grid. The Hand and "Done buying" stay visible.
- **Chips:**
  - one "All" chip, then one chip per `CARD_CATS` category with at least one card of the buying team;
  - each chip has class `cat-{k}`, a coloured left border or dot from `var(--cat)`, and the label `{Category} ({count})`;
  - clicking a chip sets `cat = k`; clicking the active chip again, or "All", sets `cat = null`;
  - CSS: `.chip-btn[class*="cat-"] { border-left: 6px solid var(--cat); }` and `.chip-btn.cat-*.on { background: var(--cat); color: #fff; }`.
- **Filter:** `cat == null || d.category === cat`.

## 6. Version
- `lcip/__init__.py`: `VERSION = "0.92"`.
- `web/index.html`: the `<title>` and the brand `V0.92`.
- `tests/test_version.py` is unchanged.

## 7. Tests

### 7.1 New `tests/test_red_cards.py`
Reuse the helpers from `test_cards` and `test_cards_stage4`.
- **Fixture:** `red_game(**kw)` = `big_game4(ap={"mode":"per_tf","per_turn":20})`, then `acting_red(g)`. A variant `red_game2()` adds a second Red task force `TF Tianjin ["2:1 Echo","2 Lima"]` for the AP and joint-fires cases.
- **Generic rule** (as in stage 4):
  - every `check` passes at V and fails at V+1;
  - every detection detects at D and misses at D+1, with Blue `1:1 Delta` `ada_long` as the responder;
  - every option runs;
  - every `roll_table` band edge;
  - every `dice` count boundary.
- `test_every_red_card_every_branch` asserts that its coverage equals all 83 `red_` ids.
- **Mechanism tests:**

| Test | Checks |
|---|---|
| `test_red_catalog_83_and_costs` | 174 cards in total; Red 5/15/14/22/27; the cost dict in 2.3; Blue still 91 |
| `test_v092_validation_errors` | `from_charges` without charges; `halve` with a delta or non-lrs kinds; `tf: "others"` with `who: "enemy"`; unknown `blocks`; `spawn_unit.count` 0 |
| `test_hypersonic_and_ballistic_vs_blue` | `red_hgv` 18 hit / 19 miss. Blue intercepts: `ada_long` "≤5 (base 13, BMD −8)", PATRIOT "≤4 (base 14, PATRIOT BMD −2, BMD −8)", DDG-56 with GPI on `aegis` "ignores BMD", armed F-22 ≤4. `red_df26`: PATRIOT ≤12, THAAD ≤14, aegis ≤14, and no "BMD" text |
| `test_blue_detects_red_cards` | Each Red detection card answered by Blue ADA and by a ship intercept weapon. A Blue TCA-blocked responder is refused. Blue EA-18 −9 on the intercept. `red_cap` dies after 2 successful intercepts |
| `test_from_charges` | CH-901: 3 shots → 5 left; 6 refused "Assign 1 to 5 shot(s)"; 5 → spent; 1 AP per use. Patrol boats: a ground target is refused |
| `test_spawn_count_and_red_units` | Proxy forces: `red:Proxy force` through `… 4` in TF Beijing, HP 1, close ≤3 with unlimited supply, normal return fire. HALO: `red:HALO team` ≤5, fixed return of 2 |
| `test_ap_others_and_joint_fires` | AI planning with 2 Red TFs: the other TF +1, the acting TF −1; team mode pool +1×others; AP off "no effect". Joint fires: +3, then a `TF Tianjin` unit declares LRS during TF Beijing's activation; refused on the next turn |
| `test_breaking_link16` | 13 → Blue `1:1 Charlie` lrs1 "≤6 (base 12, Breaking Link 16 −6)"; a Blue B-2 strike at 15 becomes 7; it ends at the next turn. A successful Red EMS jamming in the same turn (before or after) extends it one turn, once only. A failed jamming (15) does not. A cyber card from the previous turn does not count |
| `test_censorship` | 15 → Blue PSYOP and Riverine +1 are blocked. Red's own Disinformation still moves the meter. A loss milestone still moves it. No block next turn or on a 16 |
| `test_logistics_attack` | 12 → a Blue resupply action is refused "… can't resupply this turn (Logistics attack)"; Blue Heavy lift and an attached Logistics unmanned are refused; Blue PSYOP is allowed; all allowed next turn; 13 → nothing |
| `test_strong_arm` | Option 0 nullifies Blue `host_nation_log`; option 1 moves influence 0 → −2 |
| `test_red_influence_bands` | Disinformation, Deep fakes, False death and Counter narratives: every band edge, with meter values as in the card text |
| `test_red_vs_blue_cross` | Blue Blindspot nullifies Red Space satellites; Blue Riverine nullifies Maritime militia; Red UUV defense nullifies Blue UUV attack; Red Blindspot nullifies Blue Space satellites; Red Cut the link against a Blue hand with a shield |

- **Per-card rows** for every other Red card follow the stage-4 table pattern (V and V+1, options, hosts, refusals). In particular:
  - HQ cards: the host on `1:1 Echo` reads max HP 4 to Red and 2 to Blue until the card fires;
  - attached YJ/DF missiles fire through `declare_lrs` at V and V+1;
  - Red Helo ASW: `T-55-102` accepted, `T-54-573` refused;
  - Red Combat engineers: `[8,8]`, `[8,9]`, `[9,20]`.

### 7.2 Symmetric privacy
- **`test_no_secrets_all_red_cards` (Api):** the mirror of stage 4 `test_no_secrets_all_91_cards`. Every Red card is held unplayed by Red, attached where it can be. `check_privacy` holds for the Blue view and for the nobody view: no uid, name, bonus HP, modifier, interceptor or Red CP.
- **`test_card_uids_hide_the_other_teams_count`:** Blue's uids after buying 3 cards are identical whether Red bought 0 or 5 cards before (turn 3), and the reverse.
- **`test_modifier_ids_hidden_from_players`:** no `"id"` key in `modifiers` for a Blue or Red viewer; present for `"all"`.

### 7.3 Red buy step (`test_red_buy_step`, Api, Situation 5)
1. Blue buys, then `end_buy`. The state is `("buy","red")`, `screen_team` is `"red"` and the viewer is None. The public event is "Blue has finished buying", plus "Turn 1: Red is buying cards".
2. Refusals: as Blue, `buy_card` gives "Hand the screen to Red first". As Red, a Blue id gives "{name} is not a Red card".
3. Red buys within 16 CP. Blue's view shows Red CP as None, no Red card names and no "Card bought" log entries. `GAME.shop` is present only for Red.
4. Red undo works; Blue can't undo Red's buy.
5. Red `end_buy` leads to `order`.
6. The same steps work on turns 3 and 5. One-copy works for Red ids.

### 7.4 Updates to the shared harnesses
- **`tests/invariants.py`:**
  - **S7:** unchanged meaning, and also check `card_seq` (every uid number has parity matching its owner unless the uid came from a migrated save).
  - **P3:** before searching `low`, delete every occurrence of the names of cards the viewer can see (own cards, and revealed ones of any id), longest name first. Then search hidden names. Equal or overlapping names ("Combat air patrols", "HALO" inside "MARSOC HALO") then no longer cause false hits.
  - **New P9:** no modifier row has `"id"` for a player viewer.
  - Viewers stay `("red","blue",None)`.
- **`tests/test_card_pairs.py` part B:**
  - `IDS` = all 174 cards. The default variant is **`native`**: X = A played by A's team, Y = B played by B's team. Y aims at X when their teams differ and B is enemy-capable (rename `RED_CAPABLE` to `ENEMY_CAPABLE`).
  - The default run plays **every cross-team ordered pair** (2×91×83) plus **same-team pairs where `seed_of(BASE_SEED,a,b) % 3 == 0`**.
  - `LCIP_FULL` plays every ordered pair with 5 seeds and every option combination, plus the old `answer` and `provoke` copy variants generalised to both teams. Skips: spawn unit-type team mismatch, and "no host".
  - Coverage: every card resolved as X and as Y. Every enemy-capable card resolved as the native cross-team Y.
  - Budget: if the file takes more than 40 s by default, change the same-team sampling to `% 6`.
- **`tests/test_simulation.py`:**
  - `setup()` gives each team cards from its own pool only. Red 50% of the time, 0 to 5 cards; Blue 25% of the time, 3 to 8 cards. The spawn exclusion goes.
  - `step_buy` is unchanged (it already buys for `buy_team`).
  - Coverage adds `buy_card:red`, `use_card:red` and `commit:card` with Blue as defender (`commit:card:blue`).
  - FULL asserts `used == set(CC.cards)` (174).
- **Existing tests:** apply the edits in 1.4, and set `NEW_IDS` and the counts to Blue only. **Do not weaken any privacy assertion.**
- **Budget:** default suite at about 90 s or less. Check `-p no:anyio tests` time in the report.

## 8. Browser checklist
1. Situation 5 new game: the gate reads "Blue: buy cards".
   - Chips are coloured; clicking filters; clicking again clears; "All" clears.
   - Collapse and expand work, and the state is kept separately for Blue and Red.
   - "Done buying: hand the screen to Red".
2. The gate reads "Red: buy cards". Red's shop shows only Red cards and Red CP. Nothing of Blue's purchases is visible. Red attaches HQ-9B to an Echo, then clicks Done; the order phase starts.
3. Blue's view: the Echo shows its type HP and no HQ-9B; Red CP shows "?"; the "Red cards" tab is empty.
4. Red plays the hypersonic glide vehicle at a Blue ADA. Blue's defend screen shows "BMD −8". The result shows "≤… BMD −8".
5. Red DF-26: Blue's PATRIOT shows the BMD rating. Red H-6K: Blue's detection drop-down lists ADA and ship weapons.
6. Red Breaking Link 16: Blue unit LRS ratings are halved in Blue's unit cards.
7. Blue plays a reaction card during Red's turn, and Red plays one during Blue's turn.
8. V-BAT prints its instruction. Red Proxy forces add 4 units to the task-force tab.
9. The header and title show V0.92.

## 9. Open questions
The build uses each default and does not wait for an answer.
1. **Red Joint fires** has no number in the notes. *Default:* +3 AP to the acting task force (as Blue's), and this turn Red units in other task forces may act, paying from the acting task force's AP.
2. **Logistics attack "logistics actions or JCC".** *Default:* resupply actions are blocked, plus Blue cards tagged `logistics` (attached ones too). Other cards stay playable.
3. **CH-901 "lrs supply 8" and Patrol boats "lrs supply 4"** on unattached cards. *Default:* a pool of rolls (`charges`); each use fires 1 to all of the rolls left, for 1 AP.
4. **GJ-11** gives no dice count. *Default:* 1 LRS roll.
5. **DF-26 "BMD can intercept including Aegis".** *Default:* any intercept weapon may answer, as with V0.91 hypersonics. The ballistic flag only makes PATRIOT use its BMD 12. There is no penalty and no "BMD-only" restriction.
6. **Breaking Link 16.** *Default:* halved and rounded down. "Successful" = no failed check, not stopped by detection, and at least 1 die succeeded. It extends by one turn, once.
7. **Censorship.** *Default:* it blocks only enemy card effects on the meter, not loss milestones or umpire edits.

### Critical Files for Implementation
- /home/thomas/projects/lcip/data/cards.json
- /home/thomas/projects/lcip/lcip/cards.py
- /home/thomas/projects/lcip/lcip/engine.py
- /home/thomas/projects/lcip/web/app.js
- /home/thomas/projects/lcip/tests/test_card_pairs.py