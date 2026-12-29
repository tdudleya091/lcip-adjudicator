# Stage 7 progress (updates before going live)

Baseline before any change: 286 passed, 2 skipped, 57.5 s.

## Done
- (a) Engine refactor, no behaviour change: `_lrs_fight`, `_close_defense`, `_close_fight` split out of `long_range_strike` / `close_combat`. Suite: 286 passed, 2 skipped, 57.5 s.

- (b) Combined attack: `engine.declare_attack`, `_resolve_attack`, pending kind `attack` (cancel, incoming, article in refusals), `Api.action` kind `declare_attack`, Attack tab and defender form in `web/app.js`, 14 new tests in `tests/test_stage7.py`. Suite: 300 passed, 2 skipped, 57.7 s. Browser pass not yet done.

- (c) One copy: `cards.card_gone`, `held_copy`, `held_where`, `bought_turn`, refusal in `buy_card`, `shop` in the buyer's view, "Held" button in the buy panel, migrate sets `bought_turn`. Existing tests changed (the spec's one-copy rule): `tests/test_cards.py` `test_buy_only_in_buy_turns`, `test_s4_grants_carry_to_next_window`, `test_buy_card_cp_and_refusals` each bought a second copy of a card still held; they now buy a different card of the same cost. Suite: 311 passed + 1 fixed.

- (d) `engine.after_action` (sweep, deaths, loss milestones, annihilation counting only units in task forces that can play via `engine.can_play`, pending dropped on a win), new state fields (`loss_steps`, `deaths`, `attack_log`, `card_uses`), migrate, `Api.action` calls the hook, PRIVATE_KEYS extended. Invariant S4 now also accepts `annihilation` (spec change). Tests in `tests/test_stage7.py`.

- (e) Attack records (`engine._record`, `strike_pk`, `close_pk`, `p_roll`; written in `_fire`, `_close_fight`, `_torpedo_shot`, `asw_attack`, card torpedo, card ASW), `card_uses` (`cards._log_use` in `_resolve` and `attach_card`), `engine.game_summary`, `summary` and `losses` in `Api._view`. Combinations are whole-game: `combos` = one sorted list of distinct card names per team; `combo_counts` dropped. Tests added.
- (f) End screen (`gameOverScreen`), losses chip, "Show the final board" toggle, new CSS. Browser pass over checklist items 1, 2, 4, 5, 6: 46 checks, 0 failed (`docs/v0.91/e2e_stage7.js`, a copy of the scratch script; needs `s7/start.sh`).

- (g) Invariants: S4 (annihilation allowed), S13 (assaults), P8 (assaults), API_TITLES, new `check_progress` (L1-L5) and `check_step` (T1, T2). Pair sweep: `Run.step` and the rollover call `after_action` + `check_progress` + `check_step`; new `test_pair_23/24/25`. Simulator: `declare_attack` (15), lrs/close lowered to 5, attack defense with returns, 25% held-card buys (`refused:one_copy`), L/T checks and summary check at a win, EVERY_KIND extended (incl. `win:annihilation`, seen 4 of 300 games).

Final: 441 passed, 2 skipped, 62 s (baseline 286 passed, 57.5 s). `node --check web/app.js` ok. Browser: 46 checks, 0 failed.

## Next
- Nothing open in the spec. LCIP_FULL not run (left to the user). Browser checklist items 3 and 7 are covered by tests, not by the browser pass.

## Review (2026-11-25)
Reviewed against the spec, `decisions.md` (including the user's overrides: whole-game combinations, only units in task forces that can play count) and the code. Final: 446 passed, 2 skipped, 62.8 s (before the review: 441 passed, 62.2 s). `node --check web/app.js` ok. `docs/v0.91/e2e_stage6.js` run in the browser: 177 checks, 0 failed.

### Fixed
- `tests/test_stage7.py` `test_pk_matches_monte_carlo` (close case) could not fail. Attackers had 2 HP and the defender fired at 50%, so removing the return fire from the model, or inverting its hit chance, still passed (checked by mutating `close_pk`). Now the attackers have 1 HP and the defender is `1 Fox` (a 25% return rating). Both mutations are caught.
- New `test_close_pk_matches_exhaustive_enumeration` (4 cases): the engine is run on every possible roll sequence with every rating patched to 10, and the exact kill chance is compared with the recorded Pk (to 1e-4). The Monte Carlo test cannot see a wrong return-fire turn order (the gap is about 0.01, under its noise); this one does (a model that always fires at the first attacker is caught).
- `lcip/engine.py` `_close_fight`: an assault whose attackers were all killed by an earlier assault's return fire (same combined attack) still wrote an attack record with Pk 0. That counted a fight that never happened and pulled the end screen's average Pk down. It now writes no record. Test: `test_assault_with_only_dead_attackers_writes_no_attack_record`.
- `web/app.js` `enterGame`: `FINAL_BOARD` was never reset, so after "Show the final board" in one game, resuming another finished game from the home screen opened the board instead of its end screen. It is reset now.
- `docs/v0.91/e2e_stage6.js`: steps 6 and 7 now use the Attack tab (a strike with the assault block left at 0 shots, then an assault with the strike rows left at 0 shots). Texts changed: gate "Blue has declared an attack.", "Blue: cancel the attack", button "Declare attack → hand to Red (…)", "Commit intercepts and return fire, then resolve", result heading "Attack result". New check that the old tabs are gone. The scratch helpers (`server.py`, `start.sh`, `restart.sh`, seed 20261124) are in `scratchpad/s6/`.

### Checked and found correct
- Defender's pending view is exactly `{kind, attacker, defender, incoming}` (strikes as per-target totals; assaults show target, attacker names and a shot total, as the old `close` kind always did). `shop` only for the buyer and the umpire. `summary`, `deaths`, `attack_log`, `card_uses` only after game over. The losses chip counts dead units only (their death is public already). The client replaces `GAME` as a whole on every call, and clears `lastEvents` when the viewer changes.
- Combined attack: supply and AP are summed over both parts, all validation happens before any spend, a refused defender input leaves the engagement waiting (and the Api rolls back to the snapshot anyway), LRS runs first and an assault on a dead target is called off. Undo, cancel and old `lrs`/`close` saves are covered by tests.
- Pk model against the engine's dice process (shared pool order, dead interceptors skipped, natural 1, hp vector). Mutation check: ignoring dead interceptors or ignoring the pool is caught by the LRS Monte Carlo test.
- Every preset (Situations 1 to 6) is not over at the start, also after the first `after_action`. Situation 6 with Shanghai unlanded and all landed Red units dead is a Blue win, by the user's override (tested).
- One copy: `card_gone` counts a permanent nullify as gone and a turn-limited nullify as held; a second buy in the same buy step is refused (the new copy is ready, so held).

### For the user's decision
- **Milestones skipped when a win is already set earlier in the same action** (`after_action`): sensible. Only rare paths hit it (a card that changes influence to +/-10 and also kills; an umpire edit). It freezes the meter once the game is decided. The cost is that those deaths are not paid, so after the umpire's "Reopen" the next action pays them late and can move the meter. The alternative is to advance `loss_steps` without moving the meter. Left as built.
- **Annihilation overrides an influence or initiative win in the same action**, including a win for the other side (Red's 3rd loss gives Blue +10, but Blue's last unit also died: Red wins). It is the spec's rule. Invariant S4 now accepts `annihilation` with either winner at +/-10; it is as loose as the rule.
- **A custom situation whose only task forces for one team all have "requires landing"** ends on the first action (that team has no unit that can play). The presets are fine. `new_game` only requires one task force in play in total, not one per team. A guard would be a design decision.
- **Reopen after an annihilation** is undone by the next action unless the umpire has revived a unit first (the catch-up rule).
- The defender's view of an assault shows the attacker names (as for the old `close` kind). The task's wording ("per-target totals") could be read as hiding them; say if it should.
- **Combinations**: the whole-game list includes cards that were only attached in a buy step, as well as cards used.
