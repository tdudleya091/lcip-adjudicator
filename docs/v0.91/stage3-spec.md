# LCIP Adjudicator V0.91, stage 3 spec: the card engine

Written by the project-management agent; amendments A and B are merged in. Binding decisions are in decisions.md
(cards are bought only at turns 1, 3 and 5; Red sees Blue's cards only after they are played). Stages 1 and 2 are done.

## Overview
- **A data-driven card engine for Blue.** Cards are defined in `data/cards.json`, validated when loaded, and run by small
  effect handlers in the new `lcip/cards.py`.
- **`engine.py` stays the core rules.** It gains only small data hooks: card weapons and slots on units, roll modifiers
  inside `effective_roll`, refactored strike and torpedo parts, and expiry at the start of a turn.
- **Stage 3 makes 16 sample cards fully playable**, covering every stage-3 effect type. Stage 4 adds the other 75, which
  are mostly data plus the 7 handlers named below.
- **Everything goes through `Api.action`**, so undo, the log and autosave keep working.
- **Card strikes and cards with a detection profile** use the stage-2 flow: pending → handoff → commit.

## data/cards.json schema
The file is `{"version": 1, "cards": [ … ]}`. Each card has these fields (`=` gives the default):

| Field | Meaning |
|---|---|
| `id`, `name`, `text` | snake_case id, display name, rules text shown on the card |
| `team` | `"blue"` (only Blue cards can be bought for now) |
| `category` | `purple` \| `red` \| `blue` \| `green` \| `yellow` |
| `cost`, `extra_ap`=0 | CP to buy. Using the card costs `1 + extra_ap` AP (Offensive cyber has `extra_ap: 1`) |
| `kind` | `persistent` \| `temporary` (a temporary card is spent after its last use) |
| `uses` | `once` \| `per_turn` \| `unlimited` \| `null` (no Use button; the card only attaches) |
| `charges`=null | how many uses before the card is spent (Naval swarm: 2) |
| `timing`=`action` | `action`: used during the owner's activation in the engage phase, and costs AP. `reaction`: used any time nothing is pending, at 0 AP (mines, sensors, Signal management) |
| `hp`=1 | |
| `tags` | any of: `fighter aviation unmanned uuv ai tactical_cyber strategic_cyber cyber ems space mine naval bomber hypersonic recon logistics militia` |
| `attach`=null | `{"categories": [unit categories], "types": [type ids]?, "needs_weapon": "aegis"?}`. If set, the card must be attached before it can be used |
| `requires`=null | `{"network_max": 1}` (MDTF) or `{"confirm": "A FARP is on the map"}` (shown as a checkbox) |
| `select`=null | `{"count": 2, "team": "enemy"\|"own", "categories": [...]?}`. The player picks units, which effects refer to as `"selected"` |
| `detection`=null | `{"by": ["fighter","ada","lrs"], "detect": 4, "intercept": 13?, "on_detect": "damage"\|"nullify"}`. If `intercept` is null, the responder's own rating is used |
| `nullify_max_turns`=null | MDTF: a nullify lasts at most this turn |
| `on_attach`, `effects`, `on_turn_start` | lists of typed effects |

**Checks.** Any effect may have `"check": V`. The app rolls a d20 first and the effect happens only on a roll ≤ V
(a natural 1 always succeeds). A failed check logs "Card X: rolled 15 > 14, no effect".

**Stage-3 effect types**

| Type | Parameters |
|---|---|
| `attach_bonus` (on_attach) | `hp`, `slots` [{key, label, start}], `weapons` [{key, kind, label, roll, slot, bmd?}], `modifiers` [modifier specs scoped to the host], `ignore_bmd_penalty` |
| `card_strike` | `shots`, `roll`, `targets` {categories}?, `bmd_penalty`? |
| `roll_table` | `track`: `influence` \| `enemy_network` \| `own_network`. `bands`: [[max_roll, delta], …], ascending, ending at 20. Influence deltas are counted from the owner's side (×−1 for Red) |
| `network_delta` | `who` (own/enemy), `delta`. The count can't go below 0 |
| `ap_delta` | `who`, `delta`, `tf` (`acting` \| `choose` \| `each`), `at` (`now` \| `next_turn`). AP can't go below 0. If AP are off: "Action points are off: no effect" |
| `influence_delta` | `delta`, counted from the owner's side |
| `nullify` | `tags`, `exclude_tags`?, `count`, `duration` (`turn` \| `permanent`; default permanent), `attached`? (true/false/null) |
| `resupply` | `each` or `total`, `count`, `team` (own, or enemy to subtract), `categories`?, `source` (none/host), `over_cap`=false |
| `modifier` | `kinds` (`lrs intercept close torpedo card_check card_attack nullify card_lock shield`), `delta`, `who` (own/enemy), `units` (null/`"host"`/`"selected"`), `categories`?, `against` (null/`"selected"`), `card_tags`?, `block`?, `duration` (`turn`/`persistent`) |
| `torpedo` | `shooter`: `own_sub` (the sub in the payload, using its torpedo rating and the normal ASW pre-check) or `card` (`roll`, `asw_detect`); plus `attacks` |
| `asw` | `max_targets`, `kill` (default ASW_KILL_ROLL) |
| `instruction` | `text`. Logged as event kind `instruction`, "TABLE: …" |
| `choice` | `options` [{label, effects}]. The player picks the option in the use payload, before any roll |

The validator must accept the stage-4 handler names, so they can be added later: `dice`, `hand_random`,
`direct_damage`, `damage_host`, `spawn_unit`, `opposed_roll`, `card_interceptor`.

### The 16 stage-3 sample cards
(`team: "blue"` and `text` are left out here; each card needs a short `text` with its rules.)
```json
{"id":"thaad","name":"THAAD","category":"purple","cost":5,"kind":"persistent","uses":null,"tags":["ada"],"attach":{"categories":["ada"]},
 "on_attach":[{"type":"attach_bonus","hp":1,"slots":[{"key":"s","label":"THAAD","start":4}],
   "weapons":[{"key":"thaad","kind":"intercept","label":"THAAD intercept","roll":14,"slot":"s","bmd":true}]}],"effects":[]}
{"id":"prsm","name":"PRSM","category":"red","cost":1,"kind":"persistent","uses":null,"tags":[],"attach":{"categories":["rocket"]},
 "on_attach":[{"type":"attach_bonus","slots":[{"key":"s","label":"PRSM","start":6}],"weapons":[{"key":"prsm","kind":"lrs","label":"PRSM","roll":14,"slot":"s"}]}],"effects":[]}
{"id":"ugv","name":"UGV","category":"red","cost":1,"kind":"persistent","uses":null,"tags":["unmanned"],"attach":{"categories":["ground"]},
 "on_attach":[{"type":"attach_bonus","hp":2,"modifiers":[{"kinds":["close"],"delta":5,"units":"host","duration":"persistent"}]}],"effects":[]}
{"id":"b2","name":"B-2 bomber","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["aviation","bomber"],
 "detection":{"by":["fighter"],"detect":4,"on_detect":"damage"},"effects":[{"type":"card_strike","shots":4,"roll":15}]}
{"id":"lrhw","name":"Long-range hypersonic weapon","category":"red","cost":5,"kind":"temporary","uses":"once","tags":["hypersonic"],
 "effects":[{"type":"card_strike","shots":4,"roll":16,"bmd_penalty":8}]}
{"id":"gpi","name":"Glide phase interceptor","category":"red","cost":5,"kind":"persistent","uses":null,"tags":["naval"],
 "attach":{"categories":["ship"],"needs_weapon":"aegis"},"on_attach":[{"type":"attach_bonus","ignore_bmd_penalty":true}],"effects":[]}
{"id":"pao","name":"Public affairs officer","category":"blue","cost":2,"kind":"temporary","uses":"once","tags":[],
 "effects":[{"type":"roll_table","track":"influence","bands":[[2,2],[8,1],[14,0],[18,-1],[20,-3]]}]}
{"id":"coord_degradation","name":"Coordinated degradation","category":"blue","cost":5,"kind":"temporary","uses":"once","tags":["ems"],
 "effects":[{"type":"roll_table","track":"enemy_network","bands":[[2,4],[7,3],[11,2],[20,0]]}]}
{"id":"joint_fires","name":"Joint Fires","category":"red","cost":3,"kind":"temporary","uses":"once","tags":[],
 "effects":[{"type":"ap_delta","who":"own","delta":3,"tf":"acting","at":"now"}]}
{"id":"host_nation_log","name":"Host nation logistics","category":"green","cost":4,"kind":"temporary","uses":"once","tags":["logistics"],
 "effects":[{"type":"resupply","each":2,"count":5,"team":"own","source":"none"}]}
{"id":"mil_intel","name":"Military intelligence","category":"yellow","cost":1,"kind":"temporary","uses":"once","tags":["recon"],
 "effects":[{"type":"instruction","check":14,"text":"Temporarily reveal 5 opposing units, then conceal them again."}]}
{"id":"attacking_ai","name":"Attacking AI","category":"blue","cost":4,"kind":"temporary","uses":"once","tags":["ai"],
 "effects":[{"type":"choice","check":12,"options":[
   {"label":"Nullify 1 AI-enabled enemy card","effects":[{"type":"nullify","tags":["ai"],"count":1}]},
   {"label":"Add 3 cubes to the enemy network","effects":[{"type":"network_delta","who":"enemy","delta":3}]}]}]}
{"id":"vbat","name":"V-BAT","category":"yellow","cost":1,"kind":"persistent","uses":"per_turn","tags":["aviation","unmanned"],
 "detection":{"by":["fighter","ada"],"detect":20,"on_detect":"damage"},"effects":[]}
{"id":"gps_spoofing","name":"GPS spoofing","category":"blue","cost":3,"kind":"temporary","uses":"once","tags":["tactical_cyber","cyber"],
 "select":{"count":2,"team":"enemy"},"effects":[{"type":"choice","check":11,"options":[
   {"label":"Immobilize both","effects":[{"type":"instruction","text":"The 2 selected units cannot move this turn."}]},
   {"label":"Their LRS −7 this turn","effects":[{"type":"modifier","kinds":["lrs"],"delta":-7,"who":"enemy","units":"selected","duration":"turn"}]}]}]}
{"id":"torpedo_attack","name":"Torpedo attack","category":"red","cost":4,"kind":"temporary","uses":"once","tags":["naval"],
 "effects":[{"type":"torpedo","shooter":"own_sub","attacks":2}]}
{"id":"p8a","name":"P-8A surveillance","category":"yellow","cost":3,"kind":"persistent","uses":"per_turn","tags":["aviation"],
 "effects":[{"type":"choice","options":[
   {"label":"Reveal up to 4 naval units","effects":[{"type":"instruction","check":14,"text":"Reveal up to 4 naval units on the map or in one naval zone."}]},
   {"label":"Reveal 3 adjacent land hexes","effects":[{"type":"instruction","check":11,"text":"Reveal enemy units on 3 adjacent land hexes."}]},
   {"label":"Search up to 4 naval hexes","effects":[{"type":"asw","max_targets":4,"kill":13}]}]}]}
```

### Coverage
All 91 cards were checked against this schema. The project-management agent's table maps each card to its effect
types; it will be rebuilt in the stage-4 spec. Hard cases:
- **F-22:** a choice, with check ≤12, between nullifying an enemy aviation card that isn't unmanned and a
  `card_interceptor` (4 attempts, rating 12).
- **Combat air patrols:** HP 2. Detection is by fighter/ADA at ≤6, intercept 13.
- **Offensive cyber:** a `card_lock` modifier on the enemy's hand, plus 1 extra AP.
- **Cut the link:** `hand_random` discard.
- **Logistics resiliency:** a choice between resupply and a `shield` modifier.
- **MUX:** an instruction plus "+4 LRS against" the selected units, or +1 to the enemy network.
- **P-8A option 3:** an ASW search with a kill roll of 13.
- **MDTF:** needs the network at ≤1 cube; a nullify against it lasts at most one turn.
- **U-2:** detection that nullifies it permanently.

## Game state
`new_game` sets these up, and `migrate` adds each with `setdefault`.

**Cards**
- `cards: {uid: instance}`, with `next_card: 1` (uids are `"c1"`, `"c2"`, …).
- An instance holds: `uid`, `card` (the id), `owner`, `host` (a unit id, or null when in hand), `hp`, `status`,
  `nullified_until`, `charges`, `revealed`, `deployed`, `host_hp`.
  - `status` is `ready` \| `used` (once-per-turn card already used this turn) \| `spent` \| `destroyed` \| `discarded`.
  - `nullified_until` is null, a turn number, or `"permanent"`.

**Modifiers**
- `modifiers: []`, with `next_modifier: 1`.
- A modifier holds: `id`, `source` (a card uid), `label`, `team` (whose rolls it changes), `kinds`, `delta`, `units`,
  `against`, `card_tags`, `block`, `ignore_bmd_penalty`, `until_turn` (null means persistent), `while_active`.
- Categories are turned into lists of units when the modifier is created.

**Other new fields**
- `scheduled: []` holds effects due on a later turn (stage 4).
- `phase` can now also be `"buy"`. A new field `buy_team` is `"blue"`, `"red"` or `None`.

**Units**
- New optional fields, read with `.get`: `hp_bonus`, `card_slots` [{key: `"c3.s"`, label, start, card}], `card_weapons`.
- **Card supply is stored in `u["supply"]["c3.s"]`**, so stage-2 hiding, `check_supply`, `spend`, resupply and umpire
  edits all treat it like any other supply.

**At the start of each turn** (in `begin_turn`, via `_card_turn_reset`):
- `used` becomes `ready`.
- Modifiers whose `until_turn` is before this turn are dropped.
- Expired turn-length nullifies end, logged as "Turn 4: GPS spoofing effect ended".

**Cards die with their host.** `cards.sweep(state)` runs after every action. It destroys every attached card whose host
has HP 0 ("THAAD destroyed with 1:1 Delta"), and it also handles the reveal-on-HP-loss rule in the hidden-information
section below.

## The buy step (amendment A)
- **Constant:** `BUY_TURNS = (1, 3, 5)`.
- **`new_game`:** starts at turn 1 in `phase = "buy"`, then calls `_next_buyer(state, None)`.
- **Turn rollover in `end_turn`:**
  1. `turn += 1`.
  2. `begin_turn` runs: AP refill, CP grants and the card turn reset. Grants come **before** buying, so they can be spent at once.
  3. The phase becomes `"buy"` if the new turn is in `BUY_TURNS`, otherwise `"order"`. Then `_next_buyer` runs.
- **`_next_buyer(state, after)`:** Blue buys first, then Red. It skips any team with no buyable cards in the catalog
  (Red, for now). When no team is left, it sets `phase = "order"` and `buy_team = None`.
- **Action `end_buy`:** logs "{Team} finished buying". The public event "Blue has finished buying" doesn't say what or
  how many. Then `_next_buyer` runs.
- **`require_phase` in the buy phase:** every other action is refused with "Finish buying cards first".
- **Umpire:** `umpire_edit phase` also accepts `"buy"`, which sets `buy_team = "blue"`.
- **Old saves:** they keep their current phase, so a game in progress doesn't jump into a buy step.
- **Command points:** Situation 4's grants at turns 2 and 4 simply carry over to the next buy step. The grants
  themselves aren't changed.

## lcip/engine.py changes
Every existing signature keeps working.

**Units**
- `unit_weapons(cat, u)` returns the type's weapons plus card weapons that aren't switched off. `weapon`,
  `first_weapon` and `supply_report` use it.
- `slot_def(cat, u, key)` replaces `cat.supply_def(u["type"], …)` in `check_supply`, `resupply` and `umpire_edit`.
- `max_hp(cat, u)` is the type's HP plus `hp_bonus`, used in `umpire_edit` and `_view`.

**Ratings**
- `roll_parts(state, u, w, target=None, ctx=None, public=False)` returns `(eff, [(label, delta)])`. It adds, in order:
  - the network penalty;
  - each live modifier that matches (team, kind, `units`, `against` contains the target, `until_turn` hasn't passed,
    and its source card is ready and not nullified if it is `while_active`);
  - `("BMD", −ctx["bmd_penalty"])` on intercepts, unless the unit has a live `ignore_bmd_penalty` modifier.
- With `public=True`, modifiers from unrevealed cards are skipped. Red's view uses this.
- `effective_roll(state, u, w, target=None, ctx=None)` returns `roll_parts(...)[0]`.
- `rating_text` prints e.g. `≤6 (base 14, BMD −8)`, keeping the stage-1 network wording.
- `reveal_sources(state, u, w, target=None, ctx=None)` marks the cards behind every modifier used in a roll as revealed.
  Call it wherever combat events call `rating_text`: LRS shooters, the intercept pool, both sides of close combat,
  and torpedoes.

**Refactors**
- `long_range_strike` is split into:
  - `_intercept_pool(state, cat, intercepts, defending_teams, demand)`;
  - `_fire(state, shots, pool, events, rng, ctx)`, where each shot is `{who, label, eff, text, target, n}`. The pool
    uses `effective_roll(..., ctx=ctx)`.
- `torpedo_attack` gets a `_torpedo_shot` core.
- `_asw_check(..., kill=ASW_KILL_ROLL)`.

**Engagements and events**
- `PENDING_NAMES["card"] = "card use"`.
- `pending_incoming` for cards gives the per-target totals plus `card_name` and `detection`.
- New event kind `instruction`.

## lcip/cards.py
- **`CardCatalog(path=None, unit_cat)`**
  - Validates: unique ids; valid categories, `kind` and `uses`; known tags; attach categories and types that exist in
    units.json; known effect types (stage-4 names allowed); required parameters; checks between 1 and 20; roll tables
    ascending and ending at 20.
  - `form_spec(defn)` describes the inputs the UI must draw. It is served by `to_json()`.
- **`buy_card(state, cc, team, card_id)`** refuses with:
  - "Cards can only be bought at the start of the game and at the start of turns 3 and 5" (not in the buy phase);
  - "It is Blue's turn to buy";
  - "Red has no cards to buy yet";
  - "Not enough command points: THAAD costs 5 CP, Blue has 3".

  Otherwise it takes the CP and puts the card in the hand. It costs no AP. The event is private to the buyer, with
  **no** public text.
- **`attach_card(state, cat, cc, uid, unit)`**
  - The card must be in the hand, ready, and attachable.
  - The host must be one of the owner's own units, alive and landed, and eligible (categories, types, `needs_weapon`).
  - Allowed during the owner's buy step (any own unit), or during the owner's activation in the engage phase (a host in
    the acting task force).
  - Runs the `on_attach` effects and `_sync_host`, and records `host_hp`. It costs no AP.
  - The event is private, with no public text. A card can't be moved once attached.
- **`use_card(state, cat, cc, uid, payload, rng)`**
  1. **Checks:**
     - no engagement is pending; owner; status `ready`; not nullified;
     - not blocked by a `card_lock`; `requires` met; attached, if the card must be;
     - timing: an action card needs the engage phase and the owner acting, with its host in the acting task force;
     - payload validation.
  2. `check_ap(1 + extra_ap)`, or 0 for reaction cards.
  3. Sets `revealed`.
  4. If the card **needs a defender** (it has a detection profile, or the chosen option contains a `card_strike`), it
     sets `pending = {kind: "card", attacker, defender, card, payload}` and returns
     "Blue uses B-2 bomber: 4 shot(s) at 2 target(s). Waiting for Red."
  5. Otherwise it calls `_resolve`.
- **`commit_card(state, cat, cc, defense, rng)`** clears `pending` first, then calls `_resolve`.
- **`_resolve`**
  1. `spend_ap`.
  2. Mark the use: `per_turn` cards become `used`; `once` cards, or cards out of charges, become `spent`.
  3. `detection_check`.
  4. If the card is still active, run its effects. Each effect does its check and then runs its handler.
  5. `sweep`.
- **`detection_check(ctx, profile, response)`**
  - `response` is the defender's `{unit, weapon}`, or null.
  - The responder must be an enemy unit, alive and landed, with an `intercept` weapon (for `fighter`/`ada`) or an `lrs`
    weapon (for `lrs`), and it spends 1 supply.
  - Detection succeeds on d20 ≤ `detect`. Then the intercept succeeds on d20 ≤ the profile's `intercept`, or the
    responder's effective rating, with `card_attack` modifiers applied.
  - `on_detect` either damages the card (−1 HP, destroyed at 0) or nullifies it permanently.
  - **For now, Red's air-defense units also act as fighters**: any Red unit with an intercept weapon may respond to a
    `fighter` or `ada` profile. A later `response = {card: uid}` will let Red use its own fighter cards.
- **Helpers:**
  - `damage_card`, `destroy_card`, `discard_card`, and `nullify_card(state, card, duration)`, which respects
    `nullify_max_turns`.
  - `_sync_host` rebuilds the host's `hp_bonus`, `card_slots` and `card_weapons` (weapons are switched off while the
    card is nullified). It drops destroyed cards' slots and lowers the host's HP if it is now above its maximum. A
    nullified card keeps its HP bonus.
  - `card_roll(state, card, kind, base, target)` gives a card's own LRS rating, after the network penalty, team-wide
    modifiers and `card_tags` modifiers.
- **Handlers:**
  - `card_strike`: the player must assign exactly N shots across enemy targets that are alive, landed and in the
    allowed categories. It then uses `_intercept_pool`, `check_supply` on the defender, spends the supply, and runs
    `_fire` with `ctx={"bmd_penalty"}`.
  - `roll_table`: uses `change_influence` or edits the network.
  - `nullify`: the player picks among the enemy's **revealed** matching cards. If none are revealed, a random
    unrevealed matching card is picked and then revealed. If nothing matches: "Red has no ai card to nullify: no effect".
  - `resupply`: takes the units and amounts from the payload and checks the count and the room left (unless
    `over_cap`). The event is private, with the public text "Host nation logistics resupplied 5 units".
  - The others (`modifier`, `network_delta`, `ap_delta`, `influence_delta`, `torpedo`, `asw`, `instruction`, `choice`)
    work as described in the effect-type table.
- **`umpire_card_edit`:** `card_add {team, card, host?}` (no CP; any team, so tests and later Red cards can use it),
  `card_remove`, `card_status`, `card_hp`, `card_nullify`, `card_charges`. Edits to unrevealed cards are private.

## Hidden information (amendment B: Red sees Blue's cards only after they are played)
- **Before a card is played, Red sees nothing about it:** no cards and no count.
  - `_redact_cards` gives a player only their own cards plus the enemy's **revealed** ones; there is no hand count.
  - `_view` shows the other team's `command_points` as `null` to a player, because a drop in CP would give purchases
    away. The UI shows `CP Blue 7 · Red ?`. Both values show in umpire mode and after the game ends.
  - **This changes stage 1**, which showed both teams' CP to everyone.
- **Events stay private** to the owner, with no public text, for:
  - buying and attaching;
  - an unplayed card destroyed along with its host;
  - umpire edits to unrevealed cards.
- **Modifiers** from unrevealed cards are left out of the other team's view.
- **`revealed` never goes back to false.** A card is revealed when:
  1. it is used (set at declaration, so the defender's screen names the card);
  2. a weapon it grants fires or intercepts (set when the engagement resolves);
  3. one of its modifiers changes a roll (`reveal_sources`);
  4. its host loses HP while the card's bonus HP is present. `sweep` reveals it when the host's HP drops below
     `host_hp` ("1:1 Delta's THAAD is revealed (extra HP)") and then updates `host_hp`. Without this, Red would see
     "hit: 2 HP left" on a unit it had been shown as 2/2;
  5. an enemy card reveals, discards or nullifies it.
- **What Red sees of a host with unrevealed cards**:
  - HP: only revealed cards count toward max HP, and HP is capped at that max;
  - no card weapons, slots or attachments;
  - ratings from `roll_parts(public=True)`;
  - umpire HP edits on that host are private, with the public text "Umpire edited {name}'s HP".
- **Effects that act on enemy cards** (written generically; Red's cards in tests come from the umpire's `card_add`):
  - `hand_random` picks among the enemy's unattached cards with status `ready` or `used`, using `rng.randint(1, n)`.
    If there are none: "Red has no cards in hand: no effect".
  - `reveal` sets `revealed` and the public event names the card.
  - `discard` sets the status to `discarded` and reveals the card, named publicly.
  - `nullify` (Attack on C2 option A) nullifies the card for the turn and reveals it.
- **Card events once a card is played**:
  - Card use, detection and strike results are public.
  - Resupply amounts and reveals from Attack on C2 stay private to the team that used the card.
- **The defender's view of a pending card** is `{kind, attacker, defender, card_name, detection, bmd_penalty, incoming}`.

## API (lcip/api.py)
| Kind | Payload | Notes |
|---|---|---|
| `buy_card` | `{card}` (the umpire passes `team`) | needs the viewer to be `buy_team` or `"all"` |
| `end_buy` | `{}` | same viewer rule |
| `attach_card` | `{card: uid, unit}` | the owner must have the screen |
| `use_card` | `{card, option?, targets?: [{unit, shots}], units?, cards?, supply?: [{unit, slot, amount}], sub?, attacks?: [{target, distance}], tf?, confirm?}` | an action card goes in `TEAM_ACTIONS`; a reaction card needs the viewer to be its owner |
| `commit_defense` | for cards: `{detect?: {unit, weapon}, intercepts: [...]}` | when `pending.kind == "card"`, calls `cards.commit_card` |
| `umpire` with `what: card_*` | | calls `cards.umpire_card_edit` |

- **Screen:** during the buy phase, `_screen_team` returns `buy_team`.
- **Undo:** buy, attach and use each push an undo snapshot. A card's `commit_defense` doesn't. A snapshot taken in
  the buy phase belongs to that snapshot's `buy_team`.
- **After every action:** `events += cards.sweep(g)`.
- **Other additions:**
  - endpoint `card_catalog()`;
  - `Api(catalog, storage, card_catalog=None)`;
  - `_view` adds `cards`, `modifiers` and, on each unit, `attached`. Card weapons appear in `weapons` with `card` set.

## UI (web/app.js, style.css)
- **Buy step:**
  - The handoff gate asks "Hand the screen to the Blue player: buy cards"; the header shows "Turn 3: Blue is buying cards".
  - The buy panel has:
    - a shop: category filter chips, and per card its cost, tags, text and a Buy button, disabled when CP are short;
    - the hand, with an "Attach to…" picker on each card;
    - a **Done buying** button.
  - The shop appears only during the buy step.
- **Card tabs:** "Blue cards" and "Red cards" next to the task-force tabs. They show a grid of `cardTile` styled like
  unit cards:
  - a category colour stripe (`--cat-purple` … `--cat-yellow`);
  - name, cost, HP, tags, rules text and charges;
  - status badges: Ready, Used this turn, Spent, Nullified until T3, Nullified, Destroyed;
  - "on 1:1 Delta" for attached cards, and an "Attach to…" picker during the owner's activation.
  - The other team's tab shows only revealed cards.
- **Cards action tab:**
  - It is built from `form_spec` and offers, as the card needs:
    - target rows that must add up to N shots;
    - unit pickers;
    - option radio buttons;
    - supply rows;
    - sub, target and distance rows;
    - a task-force select;
    - the FARP checkbox.
  - The button reads "Use B-2 bomber → hand to Red (1 AP)" or "Use Joint Fires (1 AP)".
- **Unit cards:** a "Cards: THAAD" line. Card weapons and slots appear among the unit's stats.
- **Defense panel for cards:**
  - "Blue uses B-2 bomber: 4 shots incoming at T-55-102 (Red BMD −8)";
  - a "Try to detect (≤4)" unit and weapon picker, or "Don't respond";
  - the usual intercept rows.
- **Results:** titled "Card result: X". Instruction events show in a large highlighted box.
- **Umpire:** each card tile has HP −/+, a status select, a nullify select and Remove. The umpire bar gets "Add card".

## Acceptance criteria
1. cards.json holds the 16 sample cards and loads. A bad field gives a clear error that names the card and the field.
2. Buying is possible only in the buy step at turns 1, 3 and 5, Blue first. It takes CP and is refused when CP are short. Undo refunds.
3. THAAD gives its host +1 max HP and a "THAAD intercept ≤14, 4 left" weapon. That weapon can be used in an LRS defense and spends `c?.s`.
4. UGV: the host's close assault shows as "≤11 (base 6, UGV +5)" to its owner, plus 2 extra HP.
5. B-2 and LRHW go through declare → handoff → commit. Declaring spends nothing.
6. Against LRHW, Red's intercepts are −8. A Blue host with GPI ignores a Red hypersonic penalty (tested with a Red copy added by the umpire).
7. A successful detection and intercept destroys the B-2 before it fires. CAP survives one interception (once added in stage 4).
8. A card dies with its host whichever way the host dies (LRS, ASW, umpire HP 0), and its weapons disappear.
9. A once-per-turn card can't be used twice in a turn and is ready again the next turn. A "turn" nullify ends at the next turn; a permanent one doesn't.
10. Using a card costs `1 + extra_ap` AP. Reaction cards are free.
11. Red sees no unplayed Blue card: no count, Blue's CP hidden, no buy or attach log lines, and the host shows its unchanged HP and ratings. Once played, a card stays revealed.
12. All existing tests pass. Tests that start a game must account for the turn-1 buy step: add a helper that ends the buy step.

## Test list (new tests/test_cards.py; uses `Dice` and `game()`)
Helpers: `CC = CardCatalog(unit_cat=CAT)`, and `give(g, team, card, host=None)` via `umpire_card_edit`.

| Test | Checks |
|---|---|
| `test_catalog_loads_and_rejects_bad_cards` | Rejects an unknown effect, bad band order, an unknown attach category and a duplicate id |
| `test_buy_only_in_buy_turns` | Buying works only in the buy step at turns 1, 3 and 5 |
| `test_s4_grants_carry_to_next_window` | Situation 4's turn-2 and turn-4 grants carry over |
| `test_buy_step_order_and_end_buy` | Blue buys first; Red is skipped; "Finish buying cards first" |
| `test_buy_card_cp_and_refusals` | CP taken; short CP refused |
| `test_buy_step_handoff_and_undo` (Api) | Handoff for the buy step; undo refunds |
| `test_attach_rules` | Wrong category, enemy host, dead host, already attached, GPI needs aegis |
| `test_attach_bonus_hp_slots_weapons` | THAAD, PRSM; PRSM fires through `declare_lrs`/`commit` |
| `test_card_supply_is_supply` | Over-draw check, capped resupply, hidden in Red's view |
| `test_ugv_close_modifier_and_rating_text` | |
| `test_card_strike_goes_through_pending` | B-2: empty `Dice()` at use; AP charged at commit |
| `test_card_strike_shot_count_and_target_rules` | |
| `test_bmd_penalty_and_gpi_cancel` | Red intercept 14 → 6 against LRHW; a GPI host is unaffected |
| `test_detection_destroys_card` | |
| `test_detection_u2_style_nullify_permanent` | |
| `test_vbat_no_effect_but_detectable` | |
| `test_roll_table_bands` | PAO and Coordinated degradation at every band edge: 1, 2, 3, 8, 9, 14, 15, 18, 19, 20 |
| `test_influence_owner_sign_and_win` | |
| `test_ap_delta_joint_fires` | per_tf, team and off modes |
| `test_nullify_choice_attacking_ai` | Both options, a failed check, and no matching card |
| `test_nullify_expiry_turn_vs_permanent` | |
| `test_resupply_host_nation` | Count, room, own team; private event |
| `test_gps_spoofing_modifier_expires` | |
| `test_instruction_military_intel` | |
| `test_torpedo_card_two_shots_reuses_asw_precheck` | |
| `test_p8a_options_and_asw_kill_13` | |
| `test_once_per_turn_reset_in_begin_turn` | |
| `test_card_dies_with_host` | By LRS, ASW and umpire |
| `test_destroyed_card_removes_host_weapons_and_clamps_hp` | |
| `test_card_use_costs_ap_plus_extra` | |
| `test_card_lock_blocks_hand_cards` | |
| `test_red_sees_no_unplayed_cards` (Api) | |
| `test_unrevealed_attachment_hidden_on_host` (Api) | |
| `test_reveal_triggers` | Use, a fired weapon, a modifier roll, HP loss; `revealed` stays set |
| `test_cut_the_link_and_attack_on_c2_generic` | |
| `test_card_events_redaction` (Api) | |
| `test_card_pending_defender_view` (Api) | |
| `test_card_viewer_guards` (Api) | |
| `test_undo_after_card_commit_reverts_declaration` (Api) | |
| `test_umpire_card_edits` (Api) | |
| `test_migrate_adds_card_fields` | |
| `test_every_sample_card_every_branch` | Every sample card, both sides of its check, and every option |

## Defaults in use until the user answers
1. **Hex effects:** the app prints the instruction, then the player selects the enemy units it applies to.
2. **Red's response to Blue's aircraft cards:** Red's air-defense units also act as fighters.
3. **Missing values:**
   - V-BAT is persistent and always detected (≤20).
   - F-22 option B intercepts on ≤12.
   - Card resupply never goes over the starting amount, except Expeditionary logistics.
4. **Bonus HP:** when an unplayed card's bonus HP takes a hit, the card counts as revealed.
