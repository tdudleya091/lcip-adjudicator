// LCIP V0.91 stage 7 browser pass: checklist items 1, 2, 4, 5, 6 (cached Node Playwright, system chromium, nothing installed).
// Server: s7/start.sh (seeded, scratch LCIP_DATA_DIR, port 8793). Run: node e2e_stage7.js
const fs = require('fs');
const { chromium } = require('/home/thomas/.npm/_npx/9833c18b2d85bc59/node_modules/playwright');
const S = '/tmp/claude-1000/-home-thomas-projects/6d1ef5ee-5cdb-46f0-95ab-c212dcd5a63b/scratchpad/s7';
const SHOTS = S + '/shots';
const BASE = 'http://127.0.0.1:8793/';
fs.mkdirSync(SHOTS, { recursive: true });
const results = [], errors = [];
let page;
const jt = v => JSON.stringify(v);
const has = (s, t) => s.includes(t);
const check = (step, name, ok, detail = '') => {
  results.push({ step, name, ok: !!ok });
  console.log(`${ok ? 'PASS' : 'FAIL'} [${step}] ${name}${ok ? '' : '  -> ' + String(detail).slice(0, 500)}`);
};
const settle = (ms = 250) => page.waitForTimeout(ms);
const api = (name, args = []) => page.evaluate(async ([n, a]) => {
  const r = await fetch('/api/' + n, { method: 'POST', body: JSON.stringify(a) }); return r.json();
}, [name, args]);
const view = async () => (await api('game')).data;
const body = () => page.evaluate(() => document.body.innerText);
const shot = name => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const btn = (text, o = {}) => page.getByRole('button', { name: text, exact: o.exact === true }).first();
const click = async (text, o) => { await btn(text, o).click(); await settle(); };
const gate = () => page.evaluate(() => (document.querySelector('.handoff') || {}).innerText || '');
const continueAs = async team => { await click(`I am the ${team} player: continue`); };
const takeGate = async () => { const g = await gate(); const m = g.match(/Hand the screen to the (Blue|Red) player/); if (m) await continueAs(m[1]); };
const chips = () => page.evaluate(() => [...document.querySelectorAll('.game-head .chip')].map(c => c.innerText.replace(/\s+/g, ' ').trim()));
const logText = v => jt(v.log.map(e => [e.title, e.events.map(x => x.text)]));
const toast = () => page.evaluate(() => document.getElementById('toast').textContent);
// umpire edits without the UI: unlock, run act() in the page, lock again (a handoff also locks)
const ump = async (what, extra) => {
  await api('umpire_unlock', ['test1234']);
  await page.evaluate(([w, e]) => act('umpire', { what: w, ...e }, false), [what, extra]);
  await settle(300);
  await api('umpire_lock');
};
const hp0 = async (...ids) => { for (const id of ids) await ump('unit', { unit: id, field: 'hp', value: 0 }); };
// the Attack tab forms
const setShot = (i, shooterStart, target, n) => page.evaluate(([i, st, t, n]) => {
  const line = document.querySelectorAll('.attack-line')[i]; const [s, tt] = line.querySelectorAll('select');
  const so = [...s.options].find(o => o.textContent.startsWith(st)); if (!so) return 'no shooter ' + st;
  s.value = so.value; tt.value = t; line.querySelector('input').value = String(n); return true;
}, [i, shooterStart, target, n]);
const setAssault = (i, target, attackerStart, n) => page.evaluate(([i, t, st, n]) => {
  const blk = document.querySelectorAll('.assault-block')[i]; const sels = blk.querySelectorAll('select');
  sels[0].value = t;
  const so = [...sels[1].options].find(o => o.textContent.startsWith(st)); if (!so) return 'no attacker ' + st;
  sels[1].value = so.value; blk.querySelectorAll('input')[0].value = String(n); return true;
}, [i, target, attackerStart, n]);
const clearShot = () => page.evaluate(() => { document.querySelectorAll('.attack-line input').forEach(i => { i.value = '0'; }); });

(async () => {
  const browser = await chromium.launch({ executablePath: '/usr/bin/chromium' });
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 1100 } });
  page = await ctx.newPage();
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text() + ' @ ' + (m.location().url || '')); });
  page.on('request', r => { const u = new URL(r.url()); if (u.hostname !== '127.0.0.1') errors.push('foreign request: ' + r.url()); });
  page.on('dialog', d => d.accept());
  const cat = (await (async () => { await page.goto(BASE); await settle(400); return api('card_catalog'); })()).data;
  const NAME = Object.fromEntries(cat.cards.map(c => [c.id, c.name]));

  // ---------- item 4: the buy step (a held card)
  await page.locator('.list-item', { hasText: 'Situation 1' }).getByRole('button', { name: 'Start' }).first().click(); await settle(400);
  await continueAs('Blue');
  const tile = id => page.locator('.shop .card-tile', { hasText: NAME[id] }).first();
  let t = await tile('osint').innerText();
  check(4, 'shop: a card not yet held has a Buy button', /Buy \(1 CP\)/.test(t), t);
  await tile('osint').getByRole('button', { name: /^Buy/ }).click(); await settle();
  t = await tile('osint').innerText();
  const heldBtn = await tile('osint').getByRole('button', { name: 'Held' }).isDisabled();
  check(4, 'after the buy: disabled "Held" button', heldBtn, t);
  check(4, 'after the buy: the reason line', has(t, 'You hold this card (in hand). Buy it again once it is used up, destroyed or discarded.'), t);
  await tile('prsm').getByRole('button').first().isEnabled();
  let v = await view();
  check(4, 'view.shop says in hand for the buyer', v.shop && v.shop.osint === 'in hand' && v.shop.thaad === null, jt(v.shop).slice(0, 200));
  await api('handoff', ['red']);
  v = await view();
  check(4, "Red's view has no shop, no card name, no hint", v.shop === undefined && !jt(v).includes(NAME.osint) && !jt(v).includes('holds'), jt(Object.keys(v)));
  await api('handoff', ['blue']);
  await shot('item4_held');
  // the card is used up, the next buy step is turn 3: it can be bought again
  await ump('card_status', { card: 'c1', value: 'spent' });
  await ump('turn', { value: 3 });
  await ump('phase', { value: 'buy' });
  await api('handoff', ['blue']);
  v = await view();
  check(4, 'turn 3 buy step: the spent copy is gone from the shop reasons', v.shop && v.shop.osint === null, jt(v.shop).slice(0, 120));
  const r4 = await api('action', ['buy_card', { card: 'osint' }]);
  check(4, 'turn 3: the card can be bought again', r4.ok && Object.values(r4.data.game.cards).filter(c => c.card === 'osint').length === 2, jt(r4).slice(0, 300));
  await api('action', ['end_buy', {}]);

  // ---------- order phase
  await page.reload(); await settle(400);
  await page.locator('.list-item', { hasText: 'Situation 1' }).getByRole('button', { name: 'Start' }).first().click(); await settle(400);
  await continueAs('Blue');
  await click('Done buying');
  if ((await body()).includes('Make it alternate')) await click('Make it alternate');
  await page.getByRole('button', { name: /^Start turn \d/ }).first().click(); await settle();
  await takeGate();
  v = await view();
  check(1, 'game is in the engage phase with TF Miami acting', v.phase === 'engage' && v.task_forces[v.active_tf].name === 'TF Miami', v.phase + v.active_tf);
  await ump('ap', { tf: 0, value: 9 });
  await takeGate();

  // ---------- item 1/2: cancel from the handoff screen
  await click('Attack', { exact: true });
  const tabs = await page.evaluate(() => [...document.querySelectorAll('.tabs button')].map(b => b.textContent));
  check(1, 'tabs: Attack replaces Long-range strike and Close combat', jt(tabs) === jt(['Attack', 'Subs / ASW', 'Move', 'Cards']), jt(tabs));
  const before = await view();
  check(1, 'shots default to 0', await page.evaluate(() => [...document.querySelectorAll('.attack-line input, .assault-block input')].every(i => i.value === '0')));
  let r = await setShot(0, '1:1 Charlie', 'red:1 Delta', 2); check(1, 'set a strike line', r === true, r);
  r = await setAssault(0, 'red:1 Alpha', '1 Alpha', 2); check(1, 'set an assault', r === true, r);
  await click('Declare attack');
  let g = await gate();
  check(1, 'handoff says "Blue has declared an attack."', has(g, 'Blue has declared an attack.'), g);
  check(2, 'handoff offers "Blue: cancel the attack"', has(await body(), 'Blue: cancel the attack'));
  await click('Blue: cancel the attack');
  v = await view();
  await takeGate();
  v = await view();
  check(2, 'cancel: nothing pending, AP and HP unchanged', v.pending === null && v.ap_left === 9 && jt(Object.values(v.units).map(u => u.hp)) === jt(Object.values(before.units).map(u => u.hp)), jt([v.pending, v.ap_left]));
  check(2, 'cancel logged', has(logText(v), 'Blue cancels the attack: nothing spent'), logText(v).slice(-300));

  // ---------- item 1: LRS only
  await click('Attack', { exact: true });
  r = await setShot(0, '1:1 Charlie', 'red:1 Delta', 2);
  await click('Declare attack');
  g = await gate();
  check(1, 'LRS only: handoff wording "an attack"', has(g, 'Blue has declared an attack.'), g);
  await continueAs('Red');
  let panel = await page.evaluate(() => document.querySelector('.panel').innerText);
  check(1, 'defender form: incoming strike list and intercepts, no assaults', has(panel, 'incoming at 1 Delta') && !has(panel, 'Incoming assaults'), panel.slice(0, 400));
  v = await view();
  check(2, 'defender view: only head + incoming (no shooters, weapons, per-unit shots)', jt(Object.keys(v.pending).sort()) === jt(['attacker', 'defender', 'incoming', 'kind'])
    && !/shooter|"weapon"|Charlie/.test(jt(v.pending)) && !has(panel, 'Charlie'), jt(v.pending));
  await shot('item1_defender_lrs');
  await click('Commit intercepts and return fire, then resolve');
  let res = await page.evaluate(() => document.querySelector('.results') ? document.querySelector('.results').innerText : '');
  check(1, 'one "Attack result" screen (LRS only)', has(res, 'ATTACK RESULT') || has(res, 'Attack result'), res.slice(0, 200));
  check(1, 'result: AP line "Long-range strike: 1 AP spent"', has(res, 'Long-range strike: 1 AP spent'), res.slice(0, 300));
  await click('Continue'); await takeGate();

  // ---------- item 1: assault only
  await click('Attack', { exact: true });
  clearShot();
  r = await setAssault(0, 'red:1 Alpha', '1 Alpha', 2);
  await click('Declare attack');
  g = await gate(); await continueAs('Red');
  panel = await page.evaluate(() => document.querySelector('.panel').innerText);
  check(1, 'defender form: assault line with return input, no strike list', has(panel, 'is assaulted by') && has(panel, 'incoming') && !has(panel, 'Intercept attempts'), panel.slice(0, 400));
  await click('Commit intercepts and return fire, then resolve');
  res = await page.evaluate(() => document.querySelector('.results') ? document.querySelector('.results').innerText : '');
  check(1, 'one "Attack result" screen (assault only)', /attack result/i.test(res) && has(res, 'Close assault: 1 AP spent') && has(res, 'Exchange 1'), res.slice(0, 300));
  await click('Continue'); await takeGate();

  // ---------- item 1: both parts, LRS then assault, and Undo after the result
  await ump('ap', { tf: 0, value: 9 }); await takeGate();
  await click('Attack', { exact: true });
  const beforeBoth = await view();
  r = await setShot(0, '1:1 Charlie', 'red:1 Delta', 1);
  r = await setAssault(0, 'red:1 Alpha', '1 Alpha', 2);
  await click('Declare attack');
  await continueAs('Red');
  panel = await page.evaluate(() => document.querySelector('.panel').innerText);
  check(1, 'both: strike list, intercepts and the assault form in one screen', has(panel, 'incoming at 1 Delta') && /intercept attempts/i.test(panel) && has(panel, 'is assaulted by'), panel.slice(0, 500));
  check(2, 'both: defender text shows no weapon names or shooter', !has(panel, 'Charlie') && !/lrs1/.test(panel));
  await shot('item1_defender_both');
  await click('Commit intercepts and return fire, then resolve');
  res = await page.evaluate(() => document.querySelector('.results').innerText);
  const shotAt = res.indexOf('Shot 1'), exAt = res.indexOf('Exchange 1');
  check(1, 'one result screen, every strike shot before Exchange 1', /attack result/i.test(res) && shotAt >= 0 && exAt > shotAt, jt([shotAt, exAt]));
  check(1, 'result: Attack AP line and order line', has(res, 'Attack: 2 AP spent') && has(res, 'the long-range strike resolves first'), res.slice(0, 300));
  await shot('item1_result_both');
  await click('Continue'); await takeGate();
  const afterBoth = await view();
  await click('Undo');  // Blue took the action: Undo while Blue holds the screen
  v = await view();
  check(2, 'Undo after the result goes back to before the declaration (AP, HP, log)', v.ap_left === 9 && jt(Object.values(v.units).map(u => u.hp)) === jt(Object.values(beforeBoth.units).map(u => u.hp))
    && v.log.length === beforeBoth.log.length, jt([v.ap_left, v.log.length, beforeBoth.log.length]));
  await takeGate();

  // ---------- item 5: the losses chip and the milestone event in both logs
  let c = await chips();
  check(5, 'chip: Losses Blue 0 · Red 0 at the start', c.includes('Losses Blue 0 · Red 0'), jt(c));
  await hp0('red:1 Alpha', 'red:1 Delta');
  c = await chips();
  check(5, 'chip after 2 Red losses', c.includes('Losses Blue 0 · Red 2'), jt(c));
  await hp0('red:1 Lima');
  c = await chips();
  check(5, 'chip after the third loss + influence +1', c.includes('Losses Blue 0 · Red 3') && c.some(x => x.startsWith('Influence +1')), jt(c));
  for (const team of ['blue', 'red']) {
    await api('handoff', [team]);
    v = await view();
    check(5, `${team}'s log shows "Red losses reach 3 units: influence 0 → 1"`, has(logText(v), 'Red losses reach 3 units: influence 0 → 1'), logText(v).slice(-300));
  }
  await api('handoff', ['blue']);

  // ---------- item 6: kill the last Red unit
  await hp0('red:1:1 Kilo', 'red:3:1 Echo');
  check(6, 'no end screen while a Red unit lives', (await page.locator('.gameover').count()) === 0);
  await hp0('red:T-55-102');
  const ge = await page.evaluate(() => document.querySelector('.gameover') ? document.querySelector('.gameover').innerText : '');
  check(6, 'big banner "Blue team has won, GG" with the reason', has(ge, 'Blue team has won, GG') && has(ge, 'All Red units are destroyed'), ge.slice(0, 200));
  const h1 = await page.evaluate(() => { const e = document.querySelector('.gameover h1'); return e ? [e.textContent, getComputedStyle(e).fontSize] : null; });
  check(6, 'h1 is about 3rem', h1 && h1[0] === 'Blue team has won, GG' && parseFloat(h1[1]) >= 40, jt(h1));
  const heads = await page.evaluate(() => [...document.querySelectorAll('.gameover h2')].map(x => x.textContent));
  check(6, 'sections: Cards used, Combinations, Losses, Probability of kill per turn', ['Cards used', 'Combinations', 'Losses', 'Probability of kill per turn'].every(x => heads.includes(x)), jt(heads));
  check(6, 'losses table lists Red units and totals', has(ge, 'Total 0') && has(ge, 'Total 6'), ge.slice(0, 600));
  check(6, 'Every attack list is there', has(ge, 'Every attack ('));
  await shot('item6_gameover');
  await click('Show the final board');
  check(6, 'final board: normal layout back', (await page.locator('.game-head').count()) === 1 && (await page.locator('.gameover').count()) === 0 && has(await body(), 'Blue team has won, GG'));
  await click('Show the end screen');
  check(6, 'end screen again', (await page.locator('.gameover').count()) === 1);
  await click('Undo');
  check(6, 'Undo removes the screen', (await page.locator('.gameover').count()) === 0 && (await view()).winner === null);

  // influence win
  await ump('influence', { value: 10 });
  const gi = await page.evaluate(() => document.querySelector('.gameover') ? document.querySelector('.gameover').innerText : '');
  check(6, 'influence win: same screen, reason Influence reached +10', has(gi, 'Blue team has won, GG') && has(gi, 'Influence reached +10'), gi.slice(0, 200));
  await click('Undo');
  check(6, 'Undo again', (await page.locator('.gameover').count()) === 0);
  // initiative win
  await ump('initiative', { value: 10 });
  await api('handoff', ['blue']);
  await click('End activation');
  v = await view();
  const gn = await page.evaluate(() => document.querySelector('.gameover') ? document.querySelector('.gameover').innerText : '');
  check(6, 'initiative win: same screen, reason Initiative condition met', has(gn, 'Blue team has won, GG') && has(gn, 'Initiative condition met'), gn.slice(0, 200));
  await shot('item6_initiative');

  const errs = errors.filter(e => !(e.startsWith('console: Failed to load resource') && e.endsWith('/favicon.ico')));
  check('end', 'zero page/console errors, no foreign requests', errs.length === 0, jt(errs));
  console.log(`\nTOTAL ${results.length} checks, ${results.filter(r => !r.ok).length} failed`);
  fs.writeFileSync(S + '/results.json', JSON.stringify(results, null, 1));
  await browser.close();
})().catch(async e => { console.log('SCRIPT ERROR', e.message.slice(0, 300)); try { console.log('TOAST', await toast()); console.log((await body()).slice(0, 800)); await shot('error'); } catch (x) {} process.exit(1); });
