# LCIP Adjudicator V0.91, stage 6 report (end-to-end run, README, packaging)

Written by the engineer. No git or GitHub command was run. No new dependency (cached Node Playwright and `/usr/bin/chromium` only). No network; every run used a scratch `LCIP_DATA_DIR`; `~/.local/share/lcip`, `dist/` and `build/` were not touched.

## What changed
| File | Change |
|---|---|
| `README.md` | 1a "What's new in V0.91"; 1b "who sits at the screen" table; 1c step 1 (Situation 5 AP question), step 2 (buy step first on turns 1, 3, 5), the CP table (checked against `data/scenarios.json`), layout block (`tests/`, `docs/v0.91/`); 1d "V0.91 decisions (from the user)"; 1e "Open questions: the defaults the tests pin". Disclaimer, Testing section, `git clone` text and license untouched. |
| `web/app.js` | Fix 4.1: the AP chip is hidden while ordering or buying. Fix 4.2: Red's Cards tab, when Red owns no card at all, says "Red has no cards yet (cards are Blue only for now)." `node --check` passes. |
| `docs/v0.91/e2e_stage6.js` (new) | The Playwright script, kept as a reference. Not run by pytest, nothing to install. |
| `docs/v0.91/stage6-report.md` (new) | This report. |

No rules, `data/*.json`, `decisions.md` or existing test file was changed. No data version was changed (`scenarios.json` stays at 3, `cards.json` at 1).

## E2E run (Playwright, seeded server, Situation 2)
Result: **176 checks, all pass** after the review pass (the first run had 175 checks and 1 failure, the spec's pool figure, mismatch B; the script now asserts the correct 7 instead). Zero page errors, zero console errors (apart from the browser's own `/favicon.ico` 404, see below), zero requests to any host other than 127.0.0.1. Screenshots: one per step in the scratchpad `s6/shots/`.

| Step | Result |
|---|---|
| 1 Start | pass. Gate "Hand the screen to the Blue player: buy cards"; log has "Turn 1: Blue is buying cards" and "Action points are on (team, 11 per turn)". |
| 2 Buy at turn 1 | pass. CP 15, then 11 after the three buys. UGV on `blue:1 Alpha` shows "Cards: UGV", HP 4/4, close roll "≤ 11 (base 6)"; tiles carry "Hidden"; Red never gets a buy step. Spec mismatch A (disabled buy buttons). |
| 3 Turn order | pass. "✗ Two Blue task forces in a row…", "Make it alternate" gives "✓ Red and Blue alternate"; log "Turn 1 order: TF Chicago → TF Beijing → TF NY → TF Shanghai". Privacy with nobody at the screen: tab "Blue cards (0 revealed)", chip "CP Blue ? · Red ?", `cards` empty, CP both null, `max_hp` 2, no `hp_bonus`. Privacy probe passes. |
| 4 Network penalty | pass. Umpire PIN dialog, Cubes Red 2, lock; chip "Network Blue 0 · Red 2 (−4)"; T-55-103 reads "≤ 10 (base 14)". |
| 5 Card with select-after | pass. "Quadcopter drone: select units" with Red units only; Undo refused with "Select the units (or none) to finish the card first"; list headed "Card result: Quadcopter drone"; chip "AP 10/11 · Blue pool". |
| 6 Hidden LRS strike | pass. Red gate with "Blue has declared a long-range strike." and "Blue: cancel the strike". Defense panel "2 incoming at T-54-573 (2/2 HP)"; neither panel nor banner names the shooter or the weapon; Blue supply shows "?/…" and "supply hidden"; intercept options show "≤10"; Red's `pending` has only kind, attacker, defender, incoming. "Strike result" page, Continue gives the Blue gate. Probe passes. |
| 6a Save, reload, server restart | pass. Reload, Home, Resume lands behind the same Red gate, Undo empty, the view is identical (except `can_undo`). Same after a server restart on the same data dir. |
| 7 Close combat | pass. Panel "1 Delta is assaulted by 1 Alpha: 1 shot incoming"; "Assault result"; chip "AP 8/11". After the assault Red's view shows "Blue cards (2 revealed)" (Quadcopter, UGV), `blue:1 Alpha` `max_hp` 4, Ground sensors absent. Probe passes. |
| 8 Move and undo by the right team | pass. AP 7/11; Red's Undo toast "Hand the screen to Blue first", nothing changes; Blue's Undo restores 8/11; Move again. See note on Undo below. |
| 9 End activation, TF Beijing | pass. Red gate; "Reaction card (Blue)" in the header; Red Move gives "AP 10/11 · Red pool". Fix 4.2 verified: Red's Cards tab reads "Red has no cards yet (cards are Blue only for now)." Probe passes. |
| 10 Reaction card | pass except the spec figure (mismatch B). Gate "…Blue player: reaction card", "Viewing as Blue.", confirm checkbox, "Card result: Ground sensors", pools unchanged by the free reaction, Red's Undo refused, Ground sensors now revealed in Red's view. Probe passes. |
| 11 Rest of turn 1 | pass. "Blue did not go last in the previous turn, so Blue chooses which task force goes first."; pools refill to 11/11. |
| 12 Turn 2 | pass. Order set, 4 activations ended, turn 3 buy step reached. |
| 13 Turn 3 buy step | pass. Header "Turn 3: Blue is buying cards"; Blue log "Turn 3: Blue +8 CP (19)"; chip "CP Blue 19 · Red ?"; Quadcopter Ready again; buy OSINT, CP 18. Red's view: "Turn 3: Blue +8 CP" with no total, "Turn 3: Red +8 CP (23)", chip "CP Blue ? · Red 23", the card absent, no "Card bought" or "Card attached" lines. Probe passes. Spec mismatch C (OSINT name). Fix 4.1 verified: no AP chip during the buy step. |
| 14 Turns 3 and 4 | pass. |
| 15 Turn 5 buy step | pass. Header "Turn 5: Blue is buying cards"; Blue log "Turn 5: Blue +8 CP (26)"; Red's own view 31. Probe passes. |

The privacy probe ran after every handoff to Red (steps 3, 6, 7, 8, 9, 10, 13, 15) and held every time: no unrevealed Blue card in `cards`, `command_points.blue` null, no `hp_bonus`/`card_slots`/`card_weapons` key, no HP above base, no unrevealed card name in the page text, no "Hidden" badge.

### Spec mismatches (behaviour is right, spec text differs)
- **A (step 2):** "buy buttons for cards costing more than 11 are disabled" is vacuous: the dearest card costs 5. The script checks that the rule holds (none disabled, none above 11).
- **B (step 10):** the spec says the Blue pool stays at 8. In the run it is 7, because the spec's own step 8 has two successful Moves (8 after the assault, 7 after the first Move, 8 after Undo, 7 after "Move again"). The check "pools unchanged by the free reaction" passes. The script first asserted the spec's 8 and failed; after review it asserts 7.
- **C (step 13):** the card is called "Open source intelligence", not "OSINT" (cost 1, as the spec says).
- **D (step 5 and others):** card headings are drawn in upper case by CSS (`h3 { text-transform: uppercase }`), so text checks must read `textContent`, not `innerText`.
- **E (step 6):** the Chicago unit cards, which Red can see, do carry the name "1:1 Charlie" (unit names are public by design). The spec's check holds for the defense panel and the banner, which is what the script tests.
- **F:** the browser requests `/favicon.ico` and gets a 404 (`web/` has no icon). Harmless; excluded from the "zero console errors" check. Report only.

### Behaviour worth the user's look (not changed)
- **Undo always re-gates the screen.** After any Undo (a plain one or one after a Red peek) the game shows "Hand the screen to the Blue player" again, and Blue confirms before the chip shows. It is the conservative choice (no value shows without a confirmed player). The spec's step 8 does not mention the extra confirmation.

## Review pass fixes
- README S4 note said the turn 2 and turn 4 grants "can only be spent at the next buy step (turn 5)"; the turn 2 grant is spent at turn 3. Corrected.
- `app.js` 4.2: the Red message now shows only when Red owns no card at all, so an umpire-added Red card that is spent does not get a wrong "no cards yet".
- `e2e_stage6.js` step 13: the check for "Card bought"/"Card attached" could never fail (the engine writes "bought" and "attached to"). Now matches the real text, also checks the card name is absent, and has a positive control on Blue's own log. Three step-8 checks were labelled step 7.

## Bugs found
- **UI:** none beyond the two the spec listed (4.1, 4.2, both fixed and verified in the run).
- **Engine/API:** none. No regression test was needed, so there is no `tests/test_stage6.py`.

## Report-only items from spec section 4
- 4.3 The hint "Reaction cards are played before the enemy declares or after it resolves." is shown to Red, who has none (`app.js:441`, `app.js:1110`).
- 4.4 The AP chip denominator is `per_turn`, so AP gained from a card would show as e.g. "AP 13/11".
- 4.5 The "Game started" log entry is filed under the first task force ("T1 · TF Chicago: Game started") while Blue is buying.
- 4.6 Fixed in the README (1c).
- 4.7 No "round" wording is visible; only the internal action kind `round_order` and `set_round_order` remain.
- `build.bat` runs `pytest -q tests` without `-p no:anyio`, while `build.sh` has it.
- The README says "V0.91" in three more headings than the spec's one ("V0.91 decisions (from the user)" is named by the spec itself; "V0.91 rules notes" and "Cards (V0.91 stages 3 and 4)" were already there).

## Stage 5 full run
The `LCIP_FULL` run finished: 145 passed, 2 skipped, in 38.5 minutes (reported by the coordinator).

## Packaging and startup check (spec section 3)
- **Data inclusion, by grep:** `grep -n "resource_dir()" lcip/*.py main.py` shows only `data/units.json` (`catalog.py:10`), `data/cards.json` (`cards.py:88`), `data/scenarios.json` (`storage.py:55`) and `web/` (`server.py:8`, `main.py:36`). `lcip.spec` bundles the whole `web` and `data` folders, so `cards.json` is included with no change.
- **Scratch build** (into the scratchpad, not `dist/` or `build/`): `pyinstaller --noconfirm --distpath <scratch>/dist --workpath <scratch>/build lcip.spec` took about 11 seconds, exit 0. `_internal/data` holds `cards.json`, `scenarios.json` (`"version": 3`) and `units.json`. The bundled binary in `--browser --port 8766` mode answered `card_catalog` with **91 cards**.
- **`main.py`** imports cleanly (`import main`, no window; the launch is behind `if __name__ == "__main__"`). The **desktop window launch was not run** (left to the user, as instructed).
- **install.sh** was read, not run: it uses `requirements.txt` (pywebview, pytest, pyinstaller; unchanged), `assets/lcip.svg` and `main.py`.
- **Upgrade path (live):** a data dir with `presets_version` = 2 and an edited Situation 1: the presets were refreshed, the edit was kept as `situation-1.json.bak`, the marker became 3. A V0.9-style save (every V0.91 key removed) resumed with AP off (`mode: off`), 0 CP (the view shows `null` behind the handoff gate, as designed), 0 cubes, influence 0, no cards, phase `engage`.
- **Report only:** `build.bat:8` runs `pytest -q tests` without `-p no:anyio`; `build.sh:6` has it.

## Open question for the user: the version label
Nothing in the app shows a version. The user has not been asked yet, and has not answered, whether the window title and brand should carry a "V0.91" label. The data-format numbers are `data/scenarios.json` `"version": 3` (integer preset revision; **must stay an integer**, `storage.py:57` does `int(marker.read_text())`) and `data/cards.json` `"version": 1` (schema). The name appears without a version in `main.py:35` (window title), `web/index.html:6` and `:10`, the `install.sh` `.desktop` `Name=`, the `install.bat` shortcut and `lcip.spec`.

Following the spec (1g) **no label was added**. If you want "V0.91" shown, the suggested change is one `VERSION = "0.91"` in `lcip/__init__.py`, used by the brand in `web/index.html` and the window title in `main.py`, so they cannot drift. This is the user's decision and is still open.

## Tests
`.venv/bin/python -m pytest -q -p no:anyio tests`: **283 passed, 2 skipped** in 57.8 s (the two skipped are the replay tests, off unless `LCIP_REPLAY` or `LCIP_FULL` is set). No tests were added, because no engine or API bug was found. The Playwright script is a reference (`docs/v0.91/e2e_stage6.js`) and is not collected by pytest.

## Acceptance
- pytest 283 passed, 2 skipped: met.
- E2E steps 1-15 with the probe: met, 176 of 176 checks pass (mismatch B is now asserted as 7), with zero page errors and zero foreign requests.
- Desktop window launch: not done by the engineer (left to the user).
- README 1a-1f: done; numbers checked against `data/scenarios.json` and `decisions.md`.
- Data inclusion: verified by grep and by a scratch build.
- UI fixes 4.1 and 4.2: applied, tests green, E2E rerun.

## After the review: version label (user decision, 2026-11-25)
The user answered "yes" to adding a version label.
- `VERSION = "0.91"` is in `lcip/__init__.py`.
- The window title reads it: "LCIP Adjudicator V0.91".
- `web/index.html` shows "V0.91" in the page title and the brand.
- `tests/test_version.py` checks that the page matches `VERSION` and that `scenarios.json`'s version stays a whole number.

Tests: 286 passed, 2 skipped.
