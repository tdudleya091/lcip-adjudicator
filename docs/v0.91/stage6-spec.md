# V0.91 stage 6 spec

Stage 6 runs the app end to end, finishes the README, checks packaging, and writes a report. Rules, card data and tests stay as they are. Small UI-only fixes are allowed only where section 4 marks them "fix".

## 0. Starting state (what I found)

- **README.md is already mostly V0.91.** It covers CP, AP, network, influence, handoff, cards and the Testing section from stage 5. Stage 6 adds to it and corrects it; it does not rewrite it.
- **No app version string exists anywhere.** The places that show the app's name have no version:
  - `main.py:35` (window title "LCIP Adjudicator")
  - `web/index.html:6` (`<title>`) and `web/index.html:10` (brand)
  - the `.desktop` entry in `install.sh` (`Name=`) and the shortcut in `install.bat`
  - `lcip.spec`
- **Only data-format version numbers exist:**
  - `data/scenarios.json:3` has `"version": 3`. This is the integer preset revision. It is already bumped from 2, which is what `dist/` holds.
  - `data/cards.json:1` has `"version": 1` (the schema version, read at `lcip/cards.py:89`).
- **`dist/` and `build/` are stale V0.9 builds from 11 Nov.** `dist/LCIP/_internal/data` has no `cards.json` and has scenarios version 2. Both folders are gitignored.
- **Node Playwright is cached** at `/home/thomas/.npm/_npx/9833c18b2d85bc59/node_modules/playwright`. Python Playwright is not installed, and must not be installed.
- **All imports are standard library plus pywebview.** The only `fetch` in `web/` goes to `/api/` on 127.0.0.1.

## 1. README update

### 1a. New section "What's new in V0.91"
Put it just under the intro, as about 10 bullets that link to the detailed steps further down:
- "Round" is now called a **turn**; one task force's go is an **activation**.
- **Command points:** per team, granted by situation, hidden from the other team.
- **Action points:** per task force, team pool, or off (Situation 5 asks at start).
- **Tactical network:** 2–3 cubes give −4 and 4+ give −7 to LRS and intercept ratings.
- **Influence meter:** −10 to +10; Blue wins at +10, Red at −10.
- **Pass-the-screen hidden shots** for LRS, close assault and card strikes.
- **91 Blue command cards** with buy steps at the start of turns 1, 3 and 5.
- **Reaction cards** played out of turn.
- **Select units after the roll** (card_select).
- **Shields, blocks and nullify**, and cards that can be destroyed.
- **Natural 1 always succeeds.**

### 1b. New section "Playing a hidden-information game: who sits at the screen"
A short table:

| Moment | At the screen | The other player |
|---|---|---|
| Buy step (turns 1, 3, 5) | Blue (Red has no cards yet, so it has no buy step) | looks away |
| Turn-order screen | both players (CP shows `?` for both, supply is hidden) | |
| Activation | the acting team | looks away |
| Strike, assault or detectable card declared | the defender, after "I am the Red player: continue" | the attacker looks away |
| Full-page result | both players | |
| Select-units step | the card's owner | |
| Reaction card | that team, via the header "Reaction card (Blue)" button, then "Hand back" | |
| "View as Blue/Red" | either team, to check its own supply | |
| Umpire | whoever has the PIN; any handoff locks umpire mode | |
| Game over | everyone sees everything | |

End the section with the courtesy note: the save files still hold everything.

### 1c. Corrections to the existing "Using it" text
- **Step 2:** it says every turn starts with the order screen. On turns 1, 3 and 5 the **buy step comes first**, and CP grants arrive before buying (`lcip/engine.py:1220-1223`).
- **Step 1:** add that Situation 5 asks "Use action points this game?".
- **Situation CP table:** add one, taken from `data/scenarios.json`.

  | Situation | Start (Blue / Red) | Grants |
  |---|---|---|
  | S1 | 6 / 6 | none |
  | S2 | 15 / 15 | +8 / +8 at turns 3 and 5 |
  | S3 | 5 / 5 | +5 / +5 at turns 3 and 5 |
  | S4 | 15 / 10 | +5 / +9 at turns 2 and 4 |
  | S5 | 12 / 16 | +10 / +8 at turns 3 and 5 |
  | S6 | 20 / 30 | +8 / +10 at turns 3 and 5 |

  S4's grants fall on turns 2 and 4, which are not buy turns. That CP can only be spent at the next buy step, so the README should say so.
- **Layout block:** add `tests/` and `docs/v0.91/`.

### 1d. "How the pseudocode was interpreted": add a "V0.91 decisions (from the user)" list
Copy from `docs/v0.91/decisions.md`. Each item is one line.

**Scope:**
- Pass-the-screen handoff on one computer.
- Blue-only cards; Red still has CP, AP and a network, and can be targeted.
- Map effects are rolled by the app and printed as a TABLE: instruction.

**Answers to the open questions:**
- V-BAT has no effect except that it can be intercepted.
- The Glide phase interceptor cancels the −8 BMD penalty from LRHW and HGV for its Aegis host.
- F-22 succeeds on ≤12.
- Influence runs −10 to +10, starts at 0; Blue wins at +10, Red at −10.
- AP costs:
  - 1 per firing unit in a strike
  - 1 per close assault
  - 1 per supply action
  - 1 per card use
  - 1 per move
  - intercepts and return fire are free
- Situation 5 AP is an on/off choice at the start; when on, it is an 11 AP team pool.
- A natural 1 always succeeds.
- Cards can be destroyed (1 HP unless stated) and die with their host.

**Later decisions:**
- Situation 5 CP: Blue 12 and Red 16; Blue +10 and Red +8 at turns 3 and 5.
- Cards are bought only at the start of turns 1, 3 and 5.
- Tactical cyber attack can select air-defense units **and ships**.
- Combat air patrols succeed on ≤12.
- JSTARS is detected on ≤10.
- Red sees Blue cards only after they are played.

### 1e. New subsection "Open questions: the defaults the tests pin"
**From `stage5-report.md`:**
1. A nullified card's one-shot effects that already resolved stay.
2. A shield that discards its own card skips the later nullify.
3. `hand_random` targets unattached ready or used cards, including nullified ones.
4. The win refusal lives in the Api only.
5. Valkyrie option numbering.
6. A refused `commit_defense` leaves the engagement waiting.

**From `stage4-spec.md:691-743`:** list only the defaults players will notice:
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

**Do not list** stage-4 #1 (CAP ≥13) or #20 (Tactical cyber attack: ADA only). Later decisions replaced both.

**Do not reuse** stage-1 assumption 1 ("Situation 5 has 0 CP"). The 2026-11-23 decision replaced it.

### 1f. Keep as they are
The unofficial-fan-project disclaimer, the Testing section exactly as stage 5 wrote it, the existing `git clone` instructions and the license. Add no download or release links.

### 1g. Version strings
**Required changes: none.**
- **Do not** set `data/scenarios.json` "version" to 0.91. `lcip/storage.py:57` does `int(marker.read_text())`, so "0.91" would make every later start crash. It stays at 3.
- `cards.json` "version" stays at 1 (schema).
- **Optional, Thomas's call** (stage 6 does nothing by default): a "V0.91" label in the brand at `web/index.html:10` and the window title at `main.py:35`. If he wants it, put one `VERSION = "0.91"` in `lcip/__init__.py` and use it in both places, so they can't drift.
- In the README, write "V0.91" only in the "What's new" heading.

## 2. Scripted end-to-end browser run (Playwright)

### Setup
All files go in the session scratchpad; nothing goes in the repo.
- **Server**, run in the background from `/home/thomas/projects/lcip`:
  ```
  LCIP_DATA_DIR=<scratch>/e2e-data .venv/bin/python -c "import random; from lcip import engine; engine._system_rng = random.Random(20261124); from lcip.api import Api; from lcip.server import serve; serve(Api(), 8765).serve_forever()"
  ```
  The seeded rng is optional but makes reruns repeatable. `engine.d20` and `cards._randint` both read `engine._system_rng` at call time.
- **Browser:** a Node script with `require('/home/thomas/.npm/_npx/9833c18b2d85bc59/node_modules/playwright')` and `chromium.launch({executablePath:'/usr/bin/chromium'})`. Do not run `npm install` or `pip install`.
- **Guards on every step:**
  - `page.on('pageerror')` and console errors fail the run.
  - `page.on('request')` fails on any host other than 127.0.0.1.
  - Take a screenshot at each numbered step.
- **Privacy probe** (`redView()`): call `fetch('/api/game',{method:'POST',body:'[]'})` from the page. It returns the current viewer's JSON and changes nothing.
- **Dice:** assertions must not depend on the dice. Check structure and text, not hit or miss.
- **Situation 2:** CP 15/15, +8/+8 at turns 3 and 5, team AP pool of 11, task forces Chicago (B), NY (B), Beijing (R), Shanghai (R).

### Steps
`[E]` = engine or API behaviour (pytest should already cover it; a failure here means glue or a regression). `[UI]` = only the browser can catch it.

1. **Start.** Home → Situation 2 → Start.
   - [UI] Gate reads "Hand the screen to the Blue player: buy cards".
   - [E] The log has "Turn 1: Blue is buying cards" and "Action points are on (team, 11 per turn)".
2. **Buy at turn 1** (after "I am the Blue player: continue").
   - [UI] Header "Turn 1: Blue is buying cards"; chip "CP Blue 15 · Red ?".
   - Buy Quadcopter drone (1), UGV (1) and Ground sensors (2). [E] Chip reads "CP Blue 11 · Red ?".
   - [UI] Buy buttons for cards costing more than 11 are disabled.
   - Attach UGV to `blue:1 Alpha` and Quadcopter to `blue:2 Alpha` with "Attach to…".
   - [UI] The 1 Alpha card reads "Cards: UGV" and HP "4/4", with close roll "≤ 11 (base 6)". The tiles carry a "Hidden" badge.
   - Click "Done buying". [E] Red never gets a buy step; the phase goes to order.
3. **Turn order.**
   - [UI] The listed order Chicago, NY, Beijing, Shanghai shows "✗ Two Blue task forces in a row…". "Make it alternate" changes it to "✓ Red and Blue alternate".
   - "Start turn 1". [E] The log has "Turn 1 order: TF Chicago → TF Beijing → TF NY → TF Shanghai".
   - Privacy while nobody holds the screen:
     - [UI] Tab reads "Blue cards (0 revealed)"; chip reads "CP Blue ? · Red ?".
     - [E] The view's `cards` is empty, `command_points` is {blue: null, red: null}, `units['blue:1 Alpha'].max_hp` is 2, and no `hp_bonus` key appears anywhere.
4. **Network penalty** (Chicago, Blue at the screen).
   - Unlock 🔒 Umpire (the first unlock sets a PIN through the in-page dialog), set "Cubes Red" to 2, then lock.
   - [UI] Chip reads "Network Blue 0 · Red 2 (−4)".
   - [E] On Red ship cards, T-55-103's intercept reads "≤ 10 (base 14)".
5. **Card use with select-after.** Cards tab → "Use Quadcopter drone (1 AP)".
   - [UI] "Quadcopter drone: select units" appears with Red units as checkboxes. Tick T-54-573 and click Apply.
   - [UI] The list is headed "Card result: Quadcopter drone".
   - [E] Chip reads "AP 10/11 · Blue pool".
   - [E] While the step is pending, the Undo refusal is "Select the units (or none) to finish the card first".
6. **Hidden LRS strike.**
   - Long-range strike tab: `1:1 Charlie` LRS ≤12 → T-54-573, 2 shots. Click "Declare strike → hand to Red (1 AP per firing unit, charged when resolved)".
   - [UI] Gate reads "Hand the screen to the Red player" with "Blue has declared a long-range strike." and a "Blue: cancel the strike" button.
   - **6a. Save and reload mid-turn.**
     - Reload the page → Home → Saved games → Resume. [E] It lands behind the same Red gate, and Undo is disabled (undo stack is empty after load).
     - Repeat with a server restart on the same data dir; the result must be identical.
   - Red continues.
     - [UI] Defense panel reads "2 incoming at T-54-573 (2/2 HP)". Neither the panel nor the banner shows "1:1 Charlie" or a weapon name.
     - [UI] Blue unit supply shows "?/…" and "supply hidden".
     - [UI] Intercept options show "≤10" ratings.
     - [E] Red's view `pending` has only kind, attacker, defender and incoming.
   - Red commits 1 attempt from T-55-103.
     - [UI] Full-page "Strike result" lists the rolls. Continue → Blue gate.
     - [E] Chip reads "AP 9/11 · Blue pool".
7. **Close combat.** `blue:1 Alpha` with 1 shot → `red:1 Delta`, "Declare assault → hand to Red (1 AP)".
   - [UI] Red's panel reads "1 Delta is assaulted by 1 Alpha: 1 shot incoming". Commit 1 return shot → "Assault result".
   - [E] AP reads 8/11.
   - [E] UGV is now revealed (its modifier changed a roll). Red's view shows "Blue cards (2 revealed)" (Quadcopter and UGV), and `blue:1 Alpha` `max_hp` is 4.
   - [E] Ground sensors is still absent from Red's view.
8. **Move and undo by the right team.**
   - Move → a Chicago unit. [E] AP reads 7/11.
   - "View as Red" → Red presses Undo. [E] Toast reads "Hand the screen to Blue first" and nothing changes.
   - Hand back to Blue → Undo. [E] AP is back to 8/11.
   - Move again.
9. **End activation → TF Beijing (Red).**
   - [UI] Gate is for Red; "Reaction card (Blue)" shows in the header.
   - Red takes one Move. [E] AP reads "AP 10/11 · Red pool".
10. **Reaction card on the enemy's turn.**
    - "Reaction card (Blue)" → gate "Hand the screen to the Blue player: reaction card" → continue.
    - [UI] Screen shows "Viewing as Blue." and a Ground sensors tile with the confirm checkbox. Tick it → "Use Ground sensors (reaction, free)".
    - [UI] The list is headed "Card result: Ground sensors". [E] The Red pool stays at 10 and the Blue pool at 8.
    - "Hand back to Red" → Red gate → Red continues.
    - [E] Red Undo is refused: "Hand the screen to Blue first" (the snapshot belongs to the Blue reaction).
    - [E] Red's view now lists Ground sensors as revealed.
11. **Rest of turn 1.**
    - End activation for NY and then Shanghai.
    - [UI] The order screen reads "Blue did not go last in the previous turn, so Blue chooses which task force goes first."
    - [E] The AP pools refill to 11/11.
12. **Turn 2.** Set the order and end all 4 activations.
13. **Turn 3 buy step.**
    - [UI] Gate reads "…Blue player: buy cards"; header reads "Turn 3: Blue is buying cards".
    - [E] Blue's log has "Turn 3: Blue +8 CP (19)"; chip reads "CP Blue 19 · Red ?".
    - [E] Quadcopter's status reads "Ready" again.
    - Buy OSINT (1). [E] CP reads 18.
    - Done buying.
    - [E] Red's view: the log has "Turn 3: Blue +8 CP" with no total, and "Turn 3: Red +8 CP (23)". Chip reads "CP Blue ? · Red 23".
    - [E] OSINT is absent from Red's view, and Red's log has no "Card bought" or "Card attached" entries.
14. **Turns 3 and 4.** End all activations.
15. **Turn 5 buy step.**
    - [UI] Header reads "Turn 5: Blue is buying cards".
    - [E] Blue's log has "Turn 5: Blue +8 CP (26)". Red's own view shows 31.

**Run the privacy probe after every handoff to Red** (steps 3, 6, 7, 9, 10, 13, 15). It must hold all of these:
- [E] No unrevealed Blue card in `cards`; `command_points.blue === null`; no `hp_bonus`, `card_slots` or `card_weapons` keys.
- [E] HP shown is no higher than base max HP plus the bonus of revealed cards.
- [UI] `document.body.innerText` contains no unrevealed bought-card name and no "Hidden" badge.

## 3. Packaging and startup check

- **Entry point.** `main.py` is launched by `run.sh`, `run.bat`, `install.sh`'s `.desktop` `Exec=` and `install.bat`'s shortcut. `--browser` goes to `lcip/server.py`.
  - Desktop check: `.venv/bin/python main.py` opens the pywebview window titled "LCIP Adjudicator", the 6 situations are listed, and one buy step and one handoff work.
  - Use `LCIP_DATA_DIR=<scratch>/desk-data` to keep Thomas's real `~/.local/share/lcip` untouched.
- **The spec includes the new files without changes.**
  - `lcip.spec:5` bundles whole directories: `datas=[("web","web"),("data","data")]`. So `data/cards.json` is included automatically.
  - `lcip/cards.py` is found through imports (`api.py:11`).
  - The only runtime file reads are `resource_dir()/data/{units,cards,scenarios}.json` and `web/` (`catalog.py:10`, `cards.py:88`, `storage.py:55`, `server.py:8`).
  - Verify without building: `grep -n "resource_dir()" lcip/*.py` and confirm every path is under `data/` or `web/`.
- **Optional build** (about 1–2 minutes). Build into the scratchpad, never into the repo's `dist/` or `build/`:
  ```
  .venv/bin/pyinstaller --noconfirm --distpath <scratch>/dist --workpath <scratch>/build lcip.spec
  ```
  Then check:
  - `<scratch>/dist/LCIP/_internal/data/cards.json` exists.
  - The bundled `scenarios.json` reads `"version": 3`.
  - Smoke test: `BROWSER=true LCIP_DATA_DIR=<scratch>/b-data <scratch>/dist/LCIP/LCIP --browser --port 8766`, then POST `[]` to `http://127.0.0.1:8766/api/card_catalog`. It should return 91 cards.
- **install.sh is unaffected.** It references only `requirements.txt` (unchanged: pywebview, pytest, pyinstaller), `assets/lcip.svg` and `main.py`. Read it; **do not run it**, because it writes the desktop and app-menu entries.
- **Upgrade path.** Start with `LCIP_DATA_DIR` holding `presets_version` = 2 and an edited preset.
  - The presets refresh, the edit is kept as `.json.bak`, and the marker becomes 3.
  - A V0.9 save resumes with AP off, 0 CP, 0 cubes and influence 0.
  - `tests/test_engine.py:272` already covers the marker; this is a live confirmation.
- **Note for the report:** `build.bat:8` runs `pytest -q tests` without `-p no:anyio`, while `build.sh:6` has it. Report only.

## 4. Unfinished or inconsistent UI found by reading web/app.js

1. **Fix.** The AP chip (`app.js:272-273`) shows during the buy and order phases with a stale payer. In turn 3's buy step it can read "AP 11/11 · Red pool" while Blue is buying. Hide it when `ordering || buying`.
2. **Fix.** The Cards tab on Red's activation says "Red has no usable cards. Cards are bought at the start of the game and of turns 3 and 5." (`app.js:963`). Red can't buy at all. When the catalog has no cards for the team, say "Red has no cards yet (cards are Blue only for now)".
3. **Report only.** The hint "Reaction cards are played before the enemy declares or after it resolves." is shown to Red, who has none (`app.js:440`, `app.js:1107`).
4. **Report only.** The chip denominator is `per_turn`, so AP gained from a card shows as e.g. "AP 13/11" (`app.js:273`).
5. **Report only.** The "Game started" log entry is filed under the first task force ("T1 · TF Chicago: Game started") while Blue is buying (`api.py:192`, `api.py:437`).
6. **Fixed in the README (1c):** the README's "Every turn starts with choosing the task force order" is wrong for turns 1, 3 and 5.
7. **No leftover "round" wording is visible.** Only the internal action kind `round_order` remains (`app.js:616`, `api.py:287`), plus the engine function `set_round_order`. Leave them; renaming would break old saves and tests.
8. **Checked and fine:**
   - Every CSS class app.js uses exists in `style.css`.
   - "Nullified until T{n+1}" matches the engine's "until turn N+1" (`cards.py:685`).
   - `lastEvents` is cleared when the viewer changes (`app.js:253`), so results don't follow the screen to the other team.

## 5. Acceptance criteria

- `.venv/bin/python -m pytest -q -p no:anyio tests` gives **283 passed, 2 skipped**, the result stage 5 recorded after its review, and no failures.
- The Playwright run completes steps 1–15 with every check passing, zero page errors and zero requests to any host other than 127.0.0.1. Screenshots go to the scratchpad.
- The desktop window launches and works (section 3).
- The README contains 1a–1f. Every number in it matches `data/scenarios.json` and `decisions.md`, and the disclaimer and Testing section are intact.
- The spec's data inclusion is verified (by grep, or by the scratch build).
- UI fixes 4.1 and 4.2 are applied, with tests still green and the E2E rerun.
- A report at `docs/v0.91/stage6-report.md`, in the same style as `stage5-report.md`, records:
  - the E2E results
  - any bugs, classed as UI or engine
  - the "report only" items
  - the open version-label question for Thomas
- Thomas reviews. Nothing is pushed unless he approves.

## What NOT to do

- **No git command of any kind:** no status, diff, log, add, commit, branch, merge or push.
- No new dependencies: no `pip install playwright`, no `npm install`, no npx downloads. Use the cached Node Playwright and `/usr/bin/chromium` only.
- No network access. The app stays offline, Playwright blocks requests to other hosts, and there are no CDN fonts or scripts.
- Do not change rules, `data/cards.json`, `data/units.json` values, `decisions.md` or existing tests.
- Do not set any data version to "0.91" (see 1g).
- Do not build into the repo's `dist/` or `build/`, do not run `install.sh`, `install.bat` or `uninstall.sh`, and do not touch `~/.local/share/lcip`. Always set `LCIP_DATA_DIR`.
- Do not invent download or release links, and do not remove the fan-project disclaimer.

### Critical Files for Implementation
- /home/thomas/projects/lcip/README.md
- /home/thomas/projects/lcip/web/app.js
- /home/thomas/projects/lcip/docs/v0.91/decisions.md
- /home/thomas/projects/lcip/lcip/api.py
- /home/thomas/projects/lcip/lcip.spec