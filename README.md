# LCIP Adjudicator

A desktop companion for Littoral Commander. It tracks unit health and supply per task force and adjudicates
long-range strikes with intercepts, close combat, submarine and ASW engagements, resupply, initiative,
turn order, command points, action points, the tactical network, the influence meter and both teams' command cards. Runs on Linux and Windows. **Fully offline:** there is no network code, no CDN, and no telemetry.
The UI talks to Python in-process, and the optional `--browser` mode listens on `127.0.0.1` only.

> **Unofficial fan project.** Not affiliated with or endorsed by the publishers of *Littoral Commander*. You need
> the game itself to play. Unit values and situations in `data/` are house settings and can be edited freely.
> If you want to get the latest version you can go to the Dietz Foundation's website at [https://dietzfoundation-org.square.site/product/littoral-indo-pac-2nd-edition](https://dietzfoundation-org.square.site/product/littoral-indo-pac-2nd-edition/3IDU3GFKNYFFLLR3J3ER4YPC)
> This is for version 1.7 so if you have any rule updates, please understand it is for version 1.7 which I have.

## What's new in V0.93

- **Remove a card from the cart** during your own buy step. You get its CP back. Only cards bought in this buy step can be removed.
- **The shop hides cards you can't afford.** It shows a count of how many are hidden.
- **Attachment cards must be attached in the buy step they are bought in.** "Done buying" is refused until they are. They can't be attached later or moved.
- **Out of supply ends the game.** At the end of each turn, a team is out if none of its units in play has any weapon with supply left (air defense counts) and it has no logistics supply to hand out. Both out = tie; one out = the other team wins.
- **Each unit fires in one attack per turn and defends once per turn.** A task force can still attack several times with different units. AP costs are unchanged.
- **Space satellites** can only be intercepted by a type 2 ship's air defense, PATRIOT or ballistic missile defense (Aegis).
- **Fighter and CAP "nullify aviation" options are greyed out** until an enemy aviation card has been revealed.
- **Detection is free.** If it succeeds, the intercept costs 1 supply.
- **Combat air patrols can intercept enemy aviation card strikes:** 2 rolls at 12 per turn, which can be split across strikes.
- **Submarine and ASW tracker.** Type in map squares (A01 to ZZ32) for your own subs and deployed ASW, UUV and unmanned-boat cards. The positions are private and shown to the other team only at game over.

## What's new in V0.92

- **83 Red command cards.** Red buys in private after Blue at turns 1, 3 and 5.
- **Both teams' cards are hidden** from the other team until played.
- **The shop has colour filters**, and its sections collapse.

## What's new in V0.91

- **Turns and activations.** A "round" is now a **turn**; one task force's go is an **activation** (see [Using it](#using-it), step 2).
- **Command points:** per team, granted by situation, hidden from the other team (step 7).
- **Action points:** per task force, a team pool, or off; Situation 5 asks at the start (step 6).
- **Tactical network:** 2-3 cubes give -4 and 4+ give -7 to LRS and intercept ratings (step 8).
- **Influence meter:** -10 to +10; Blue wins at +10, Red at -10 (step 10).
- **Pass-the-screen hidden shots** for LRS, close assault and card strikes (step 4).
- **91 Blue command cards** with buy steps at the start of turns 1, 3 and 5 (step 12).
- **Reaction cards** played out of turn (step 12).
- **Select units after the roll** (`card_select`) for map-area cards (step 12).
- **Shields, blocks and nullify**, and cards that can be destroyed (step 12).
- **Natural 1 always succeeds** (step 9).

## Playing a hidden-information game: who sits at the screen

| Moment | At the screen | The other player |
|---|---|---|
| Buy step (turns 1, 3, 5) | Blue, then Red after a handoff | looks away |
| Turn-order screen | both players (CP shows `?` for both, supply is hidden) | |
| Activation | the acting team | looks away |
| Strike, assault or detectable card declared | the defender, after "I am the Red player: continue" | the attacker looks away |
| Full-page result | both players | |
| Select-units step | the card's owner | |
| Reaction card | that team, via the header "Reaction card (Blue)" button, then "Hand back" | |
| "View as Blue/Red" | either team, to check its own supply | |
| Umpire | whoever has the PIN; any handoff locks umpire mode | |
| Game over | everyone sees everything | |

This is a courtesy for a shared screen, not security: the save files still hold everything.

## Get it

```bash
git clone https://github.com/tdudleya091/lcip-adjudicator.git
cd lcip-adjudicator
./install.sh        # Linux; on Windows double-click install.bat
```

## Run

| | Linux | Windows |
|---|---|---|
| First-time prerequisite | `sudo apt install python3-gi gir1.2-webkit2-4.1` (Fedora: `python3-gobject webkit2gtk4.1`) | Python 3.10+ from python.org. Edge WebView2 ships with Windows 10/11 |
| **Desktop icon + app menu** | `./install.sh` (`./uninstall.sh` removes it) | `install.bat` |
| Run from source | `./run.sh` | `run.bat` |
| Build a standalone app | `./build.sh` → `dist/LCIP/LCIP` | `build.bat` → `dist\LCIP\LCIP.exe` (build on Windows) |
| No app window? | `./run.sh --browser` | `run.bat --browser` |

## Testing

```
.venv/bin/python -m pytest -q -p no:anyio tests          # the default run, about a minute
LCIP_FULL=1 .venv/bin/python -m pytest -q -p no:anyio tests   # the full run, about 2 hours (see below)
```

- **Default run** (`pytest tests`): every card on every dice branch (scripted dice), the 22 interacting-pair groups with exact numbers
  (`tests/test_card_pairs.py`, part A), a sweep over all 174 cards (part B: each card played against the others on its own team and the other team's answers), and 300 short random games through the Api on all 6
  presets (`tests/test_simulation.py`: up to 40 actions or the start of turn 4). Each of the two new files takes about 25 seconds.
  To stay inside that budget the pair sweep leaves out its replay step (one more use of each played card); `LCIP_REPLAY=1` puts it back.
- **Full run** (`LCIP_FULL=1`): the pair sweep with 5 seeds, every option combination of both cards, the replay step and a privacy check after every
  step; and 5,000 random games of up to 400 actions or turn 6. Measured for V0.93 (2026-12-29), run side by side: the pair file 2 h 6 min and the simulator file 41.5 min; the other files take a few seconds. Blue's Torpedo attack is the one card no preset game can play (no preset gives Blue a submarine); `tests/test_cards.py` covers it.
- `LCIP_SEED=<n>` sets a different base seed for both the sweep and the simulator (default 20261124). `LCIP_SIM_GAMES=<n>` changes the number of games.
- **Replay one failure.** Every failure message carries its seed and a replay command.
  - A simulated game: `LCIP_SIM_SEED=<seed> .venv/bin/python -m pytest -p no:anyio tests/test_simulation.py -k replay -s` prints the whole trace and every event.
  - A card pair: `LCIP_PAIR=a,b LCIP_SEED=<n> [LCIP_VARIANT=same|answer|provoke] .venv/bin/python -m pytest -p no:anyio tests/test_card_pairs.py -k replay -s`
    prints every step's payload, the dice rolled and the events.
- Four kinds of invariant are checked after every step (`tests/invariants.py`): the **state** (HP, supply, influence, AP, cards, modifiers, task forces, plain JSON),
  **privacy** (what Red, Blue and nobody at the screen can see of the other team's hidden cards, supply, command points and engagements),
  **undo** (an undo restores the exact previous state, log included) and **clean refusals** (a refused action changes nothing, rolls no die, and leaves no undo entry or save).

Saves live in `~/.local/share/lcip/` (Linux) or `%APPDATA%\LCIP\` (Windows): `scenarios/*.json` and `saves/*.json`.
Every action autosaves; Undo goes back up to 30 actions in the current session. When the bundled presets change, your copies are refreshed and any you had edited are kept as `.json.bak`.

## Layout

```
main.py            starts the window (pywebview) or --browser mode
lcip/engine.py     the rules: dice, supply checks, LRS, close combat, ASW, torpedo, resupply, turns
lcip/catalog.py    loads data/units.json
lcip/cards.py      the card engine: loads and validates data/cards.json, effect handlers, buying, attaching, hidden cards
lcip/api.py        methods the JS calls; validation, undo, autosave
lcip/storage.py    JSON files in the user data folder
lcip/server.py     127.0.0.1-only server for --browser mode
data/units.json    every unit type's HP, supply and roll values; edit to change stats
data/cards.json    the command cards (91 Blue, 83 Red); a bad field is reported with the card and field name
data/scenarios.json  Situations 1–6 (copied to your data folder on first run)
web/               index.html, app.js, style.css (plain JS, no build step)
tests/             pytest suite (see Testing)
docs/v0.91/        the V0.91 specs, decisions and stage reports
docs/v0.92/, docs/v0.93/  the later notes, decisions, specs and review reports
```

## Using it

1. **Start** a situation. Situations 1–6 come with the task forces from the spec. **Edit** changes units, map,
   initiative values, the **turn order** (▲▼ next to each task force) and whether a task force **must land before it plays**. **💾 Save** stores it, and
   **🗑 Delete** removes it. **+ New custom situation** supports 2 or more task forces. Situation 5 asks "Use action points this game?" at the start.
2. **Every turn starts with choosing the task force order**, except that on turns 1, 3 and 5 the **buy step comes first**
   (CP grants arrive before buying). (A *turn* is one full pass in which every playing
   task force acts once; a task force's own go is its *activation*.) Drag the task forces into order (or use ▲ ▼), then click
   **Start turn**. Red and Blue must alternate. If one team has more task forces, its extra ones go back to back
   at the end. **Make it alternate** fixes an invalid order in one click. Before turn 1 the players decide
   together. Before every later turn, the team that did *not* take the last turn chooses which task force goes
   first. The situation editor's ▲▼ order is only the suggested starting order.
3. On its activation ("▶ TF Miami is acting"), each task force has two phases:
   - **Phase 1, Engagements:** long-range strike, close combat, subs/ASW and **Move**. Each result lists every roll.
     Click **Engagements done → Resupply** when finished. Strikes and assaults hide supply (see step 4).
   - **Phase 2, Resupply:** pick a supply unit in the task force whose turn it is, then any unit on your team
     (any task force), a supply type, and an amount from the dropdown. The supply unit is drawn down by that amount.
4. **Strikes and assaults use a handoff, so supply stays hidden** (one computer, one shared screen):
   1. **Declare.** The attacking player picks shooters, targets and shots (or attackers, shots and a target) and clicks
      **Declare strike → hand to Red** (or **Declare assault**). Nothing is spent and no dice are rolled yet.
   2. **Hand over.** A full-screen **"Hand the screen to the Red player"** page appears. The defender clicks
      **I am the Red player: continue**. (The attacker can still click **Blue: cancel the strike** here.)
   3. **Defend.** The defender sees only the incoming shots ("5 incoming at DDG-56") and their own supply. They choose
      intercept attempts (strike) or return shots (assault), then **Commit … and resolve**. Zero is allowed.
   4. **Results.** Every roll is shown to both players on a full-page result. **Continue** hands the screen back to the
      acting team, and the next player confirms with the same kind of button.

   Each team sees its own supply (`3/5`) and only `?/5` for the enemy. Enemy HP, unit types and ratings stay visible.
   Whenever the team holding the screen changes, everything is hidden again until the next player confirms.
   **View as Blue / View as Red** lets a team look at its own supply at any time through the same handoff.
   While an engagement is waiting, nothing else can be done: the attacker (or the umpire) can **Cancel engagement**, the
   defender can't, and players can't Undo. After the result, one **Undo** goes back to before the declaration.
   Torpedo and ASW attacks resolve at once, because the defender has no choice to make. The resupply log line shows the
   other team only "X resupplied Y". If you close the app mid-engagement, the game reloads behind the handoff screen.
   This hides values on a shared screen as a courtesy. It is not security, and the save files still hold everything.
5. Adjust initiative with −/+, then **End activation**: it checks the win conditions and passes to the next task force. After the last one, the next turn's order screen opens.
6. **Action points (AP):** depending on the situation, AP are per task force (each gets its own number every turn),
   a shared team pool, or off. Each firing unit in a strike costs 1 (however many shots it fires), each close assault
   1, each ASW attack 1, each torpedo shot 1 (even if the ASW search sinks the sub first), each resupply transfer 1 and
   each **Move** 1. Intercepts and return fire are free. An action you can't pay for is refused and changes nothing.
   AP refill at the start of each new turn. In Situation 5 the players choose AP on or off when starting.
   Only units of the acting task force can attack, move or resupply.
7. **Command points (CP)** are tracked per team, granted on a schedule (set in the situation editor) and editable by the
   umpire. They buy cards (step 12). A team sees only its own CP (`CP Blue 7 · Red ?`), because a drop in the other team's
   CP would give its purchases away. The umpire and a finished game show both.

   Starting CP and grants per situation (from `data/scenarios.json`):

   | Situation | Start (Blue / Red) | Grants |
   |---|---|---|
   | S1 | 6 / 6 | none |
   | S2 | 15 / 15 | +8 / +8 at turns 3 and 5 |
   | S3 | 5 / 5 | +5 / +5 at turns 3 and 5 |
   | S4 | 15 / 10 | +5 / +9 at turns 2 and 4 |
   | S5 | 12 / 16 | +10 / +8 at turns 3 and 5 |
   | S6 | 20 / 30 | +8 / +10 at turns 3 and 5 |

   S4's grants fall on turns 2 and 4, which are not buy turns, so that CP can only be spent at the next buy step (the turn 2 grant at turn 3, the turn 4 grant at turn 5).
8. **Tactical network:** each team has a cube count (umpire-edited). 2-3 cubes lower that team's LRS and intercept ratings
   by 4, 4 or more by 7. Close combat and torpedo ratings are unchanged. Unit cards show `≤ 9 (base 13)` when changed.
9. **Natural 1 always succeeds** on every d20 success check, even when penalties push a rating below 1.
10. **Influence meter:** from −10 to +10, starting at 0 and edited by the umpire. Blue wins at +10 and Red wins at −10,
   checked the moment it changes (and again at End activation, before the initiative check).
11. A task force that must land (TF Shanghai in Situation 6) shows **not landed**. It skips its turns, and its
   units can't act, be targeted or be resupplied until the umpire clicks **Mark … landed**.

12. **Command cards (Blue only for now).** Cards are bought **only** at the start of the game and at the start of turns 3
    and 5. That turn begins with a **buy step**: Blue takes the screen, picks cards from the shop (category chips, cost,
    tags, rules text), **attaches** cards that need a host (the **Attach to…** picker: any own unit while buying, or a
    unit of the acting task force during your activation), then clicks **Done buying**. Buying and attaching cost no AP.
    CP grants come before buying, so they can be spent at once.
    - **Using a card** is on the **Cards** action tab and costs 1 AP (plus any extra the card names; reaction cards are free).
      A card with a strike (B-2, hypersonic weapon) or a detection profile (V-BAT) is declared and handed to the other team:
      they try to detect it, then intercept it or its shots (the defense panel names the card, the shots and any BMD
      penalty). Other cards resolve at once. A card with a **check** first rolls a d20 (natural 1 always succeeds).
      "Hex" effects (reveal, immobilize, mines) are printed as a **TABLE:** instruction for you to carry out on the map.
    - **Selecting units after the roll.** Some map-area cards (Tactical cyber attack, Active denial system, MUX, Quadcopter,
      Behind enemy lines) roll first. If the roll succeeds, the owner gets a **select units** step and ticks the enemy units
      the effect applies to (none is allowed); the other team only sees that Blue is selecting.
    - **Reaction cards** (mines, Ground sensors, Signal management) can be played out of turn at 0 AP: press **Reaction card
      (Blue)** in the header, play the card, then hand the screen back. They can't be played while an engagement is waiting.
    - **Hidden cards.** The other team sees nothing of a card until it is *played*: no cards, no count, no purchase or attach
      log lines, and an attached card's extra HP, weapons and rating changes stay out of their view. A card is revealed when it
      is used, when a weapon it grants fires, when one of its modifiers changes a roll, when its host loses HP while it
      carries bonus HP, or when an enemy card reveals, discards or nullifies it. It never goes back to hidden.
    - **Blue cards / Red cards** tabs (next to the task forces) show each card with its status (Ready, Used this turn, Spent,
      Nullified, Destroyed). A card **dies with its host**. A **nullified** card can't be used and its weapons switch off.
    - Undo refunds a purchase and takes back an attach or use (one Undo after a card result goes back to before the declaration).

### Umpire mode

Players can't type in HP or supply. Supply changes only through combat and resupply, and HP only through combat.
**🔒 Umpire** (top right) unlocks umpire mode with a PIN. The first unlock sets the PIN, which is stored as a
salted hash in `umpire.json` in the data folder; delete that file to reset it. In umpire mode the umpire can:

- Use −/+ on the HP and every supply value of any unit, including destroyed units (to bring them back).
- Set the turn number, initiative, influence, command points, network cubes and action points, choose which task
  force is acting, and switch the phase. Editing the turn or the acting task force does not refill AP or grant CP.
- Reorder the task forces mid-game with ◀ ▶ under **Turn order**. The task force whose turn it is keeps the turn.
- Mark a task force landed or not landed (umpire only), and reopen a finished game.
- Edit cards: **Add card** (either team, no CP, to a hand or straight onto a unit), card HP −/+, status, nullify and Remove
  under each card tile. Edits of unrevealed cards are private to their owner. The umpire can also set the phase to **Buy cards**.
- See hidden supply and every pending declaration, and **Cancel engagement**. Handing the screen to a player (including
  **View as Blue/Red**) locks umpire mode again. A finished game shows everything.

Anyone can edit situations and use Undo. Umpire edits are logged and can be undone. Umpire mode locks again when you click the button or restart the app.

## How the pseudocode was interpreted

Where the spec was ambiguous, these are the choices made. Each one is a small change in `engine.py`, `units.json` or `scenarios.json`.

- **Rolls:** a d20 succeeds on a roll at or under the rating (`randint(1, 20)` via the OS random source).
- **Blue air defense:** close-range intercept (≤6) has unlimited supply, and long-range intercept (≤13) uses the 10 supply.
  **Red T-76 ships:** intercept (≤4) is unlimited. **Red T-55:** supply 2 and 3 are its two intercept types.
- **Submarines (V0.9):** torpedoes are unlimited. The sub's supply is LRS only. Ohio, Sui and Shang II had no HP listed, so 1 is assumed.
- **LRS:** a shot that rolls on target uses the next intercept attempt (best rating first; unlimited before
  finite at equal rating). If the intercept fails, **or no attempts are left**, the target loses 1 HP. (The
  pseudocode only covered the case where intercepts remain.) **Every declared intercept attempt costs supply**, even ones that end up not needed.
  Every declared shot also costs supply; shots left over once the target is destroyed are wasted.
- **Close combat:** fought in exchanges. Each living attacker fires one shot, then the defender fires one shot back,
  targeting attackers in rotation. It stops when either side is wiped out or every shot is spent. Every declared
  shot, attacker's and defender's, costs supply even if the fight ends before it is fired.
- **ASW:** detect roll ≤ the sub's detect value, then a roll ≤10 sinks it. Units with ASW: Blue DDG and DDGX,
  Red T-55 and T-54. T-76 and **T-52 (not mentioned in the torpedo rule)** have none; set `"asw": true` in
  `units.json` to change that.
- **Torpedo:** "torpedo<=2" is read as range ≤2 hexes (you enter the distance). ASW-capable targets search first.
- **Resupply (V0.9):** only in the resupply phase. The source is a supply unit in the active task force. The
  target is any unit on the same team. 1 supply point refills 1 roll, never above the starting value.
- **Initiative:** a single track where positive favours Blue. Blue wins at ≥ the Blue value and Red at ≤ the Red value.
  Defaults are ±10 because the spec did not give numbers.
- **Turn order:** chosen by the players at the start of every turn (alternating Red/Blue; the team that didn't go last picks who goes first, and may put any task force first). The umpire can still reorder mid-turn. Dead or not-landed task forces sit the turn out. A task force with no living units, or not yet landed, is skipped.
- **Map:** there is no map data, so the map is a name field.

### V0.91 decisions (from the user)

Scope:
- Pass-the-screen handoff on one computer.
- Blue-only cards; Red still has CP, AP and a network, and can be targeted.
- Map effects are rolled by the app and printed as a TABLE: instruction.

Answers to the open questions:
- V-BAT has no effect except that it can be intercepted.
- The Glide phase interceptor cancels the -8 BMD penalty from LRHW and HGV for its Aegis host.
- F-22 succeeds on 12 or less.
- Influence runs -10 to +10 and starts at 0; Blue wins at +10, Red at -10.
- AP costs: 1 per firing unit in a strike; 1 per close assault; 1 per supply action; 1 per card use; 1 per move; intercepts and return fire are free.
- Situation 5 AP is an on/off choice at the start; when on, it is an 11 AP team pool.
- A natural 1 always succeeds.
- Cards can be destroyed (1 HP unless stated) and die with their host.

Later decisions:
- Situation 5 CP: Blue 12 and Red 16; Blue +10 and Red +8 at turns 3 and 5.
- Cards are bought only at the start of turns 1, 3 and 5.
- Tactical cyber attack can select air-defense units **and ships**.
- Combat air patrols succeed on 12 or less.
- JSTARS is detected on 10 or less.
- Red sees Blue cards only after they are played.

### Open questions: the defaults the tests pin

From the stage 5 report (`docs/v0.91/stage5-report.md`):
1. A nullified card's one-shot effects that already resolved stay.
2. A shield that discards its own card skips the later nullify.
3. `hand_random` targets unattached ready or used cards, including nullified ones.
4. The win refusal lives in the Api only.
5. Valkyrie option numbering (see the stage 5 report).
6. A refused `commit_defense` leaves the engagement waiting.

From the stage 4 spec (`docs/v0.91/stage4-spec.md`), the defaults players will notice:
- Reaction cards cost 0 AP.
- PATRIOT's BMD roll applies only against hypersonic card strikes.
- Mines and Ground sensors trigger until they are nullified.
- MARSOC HALO and SEAL always return exactly 2 shots.
- Hex selections may be any number of units, including 0.
- NGAD: each successful die nullifies one card.
- Signal management: a tie lets the reveal go ahead.
- Logistics resiliency is discarded after its roll.
- Expeditionary logistics may go over its cap.
- Helo ASW gives a table instruction only.
- ADS "core actions" are fire, assault, ASW, torpedo, move and resupply.
- Tomahawk may target any unit.
- GATOR is an action card.

### Situation unit names

The situation lists use different names from the unit catalog; they map as follows:

- `1-1 Bravo` is `1:1 Bravo`.
- Red hulls: `LHD-20x` is T-76-20x, `FFG-57x` is T-54-57x, `DDG-17x` is T-52-17x, and `DDG-10x` is T-55-10x.
  Ship cards show both names, e.g. "T-76 · LHD".
- Red infantry is named `1 Charlie` and `1 Fox`. Situation 3's two Sui-class boats are `Sui-1` and `Sui-2`.

Three entries in the spec conflict with other parts of it:

- Situation 5 lists FFG-574 in both Beijing and Tianjin. Beijing uses FFG-573, as in Situations 4 and 6.
- Situation 6's TF Shanghai lists 3 Victor, but Red armor only has 1–2 Victor. It is left out.
- Situation 5's header says "SF, NY" but the units are listed NY first. The listed order (NY, then SF) is used.

## V0.91 rules notes

- Rolls go through one helper (`effective_roll`) so network penalties, and later card modifiers, apply everywhere.
- LRS action points are counted per strike: a unit that fires in two separate strikes pays twice.
- Move is only allowed during Engagements. The app charges the AP; you move the piece on the table.
- Initiative is still checked only at End activation. Influence is checked at once when it changes.
- Older (V0.9) saves load with AP off, 0 CP, no cubes and influence 0.
- Hidden shots: the long-range strike and close combat rules are unchanged. Only the order is new: the attacker's side is
  checked at declaration, everything else (the defender's supply, AP, dice) at resolution. If the defender's choice is
  refused (for example over their supply), the engagement stays waiting and nothing changes.
- The LRS defender sees only "N incoming at {target}", not which units or weapons fire. The close-combat defender sees the
  attackers' names and the total shots, but not each unit's share.

### Cards (V0.91 stages 3 and 4)

- Cards live in `data/cards.json` (schema and effect types in `docs/v0.91/stage3-spec.md`). `lcip/cards.py` validates the file when
  the app starts and runs each effect with a small handler. `engine.py` only gained data hooks: card weapons and supply slots on
  units (a card's supply is stored as `unit["supply"]["c3.s"]`, so resupply, supply checks and umpire edits treat it like any other),
  rating modifiers inside `effective_roll`, and the buy step.
- Rating text shows every change: `≤11 (base 6, UGV +5)`, `≤6 (base 14, BMD −8)`, `≤14 (base 14, Glide phase interceptor ignores BMD)`.
- Stage 4 added the other 75 cards (`docs/v0.91/stage4-spec.md`): handlers for dice, direct damage, damage to the host, spawning a unit,
  opposed rolls and card interceptors (F-22), plus block, shield and nullify modifiers, per-target resistance, `on_turn_start` effects
  (Helo ASW) and a unit type with fixed return fire (the MARSOC HALO and SEAL units). Card values the notes didn't state are proposed
  defaults listed under "Open questions" in that spec, kept in `data/cards.json` so they are easy to change.
- Old saves keep their current phase, so a game in progress doesn't jump into a buy step; the card fields are added on load.
- Assumptions made where the notes were silent: V-BAT is persistent and always detectable (≤20); a card's resupply never goes over a
  unit's starting amount; when an unplayed card's bonus HP takes a hit, the card counts as revealed; a torpedo card needs a submarine
  of the acting task force.

## License

MIT. See [LICENSE](LICENSE).
