// LCIP V0.91 stage 6: scripted end-to-end browser run (reference script, not run by pytest, nothing to install).
// Updated for stage 7: the strike (step 6) and the assault (step 7) are declared on the combined Attack tab; the old
// "Long-range strike" and "Close combat" tabs no longer exist. The same seed gives the same dice as before.
//
// Needs the cached Node Playwright and the system chromium (nothing is installed by this script):
//   require('/home/thomas/.npm/_npx/9833c18b2d85bc59/node_modules/playwright'), /usr/bin/chromium
// Needs a seeded server on 127.0.0.1:8791 with a fresh scratch data dir. From a scratch folder $S:
//   server.py:  import random,sys; sys.path.insert(0,'/home/thomas/projects/lcip')
//               from lcip import engine; engine._system_rng = random.Random(20261124)
//               from lcip.api import Api; from lcip.server import serve; serve(Api(), int(sys.argv[1])).serve_forever()
//   start:      LCIP_DATA_DIR=$S/e2e-data .venv/bin/python $S/server.py 8791   (or $S/start.sh, which also wipes e2e-data)
//   restart.sh (used in step 6a): kills server.py and starts it again on the SAME data dir.
// Run:  S6=$S node e2e_stage6.js   (set STOP=n to end after step n). Screenshots go to $S/shots.
const fs = require('fs');
const { chromium } = require('/home/thomas/.npm/_npx/9833c18b2d85bc59/node_modules/playwright');
const S6 = process.env.S6 || '/tmp/claude-1000/-home-thomas-projects/6d1ef5ee-5cdb-46f0-95ab-c212dcd5a63b/scratchpad/s6';
const SHOTS = S6 + '/shots';
const BASE = 'http://127.0.0.1:8791/';
const STOP = Number(process.env.STOP || 99);
fs.mkdirSync(SHOTS, { recursive: true });

const results = [], errors = [];
let page;
const jt = v => JSON.stringify(v);
const has = (s, t) => s.includes(t);
const check = (step, name, ok, detail = '') => {
  results.push({ step, name, ok: !!ok, detail: String(detail).slice(0, 400) });
  console.log(`${ok ? 'PASS' : 'FAIL'} [${step}] ${name}${ok ? '' : '  -> ' + String(detail).slice(0, 400)}`);
};
const settle = (ms = 250) => page.waitForTimeout(ms);
const api = (name, args = []) => page.evaluate(async ([n, a]) => {
  const r = await fetch('/api/' + n, { method: 'POST', body: JSON.stringify(a) }); return r.json();
}, [name, args]);
const view = async () => (await api('game')).data;   // the privacy probe call: the current viewer's JSON, changes nothing
const body = () => page.evaluate(() => document.body.innerText);
const shot = name => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const btn = (text, o = {}) => page.getByRole('button', { name: text, exact: o.exact === true }).first();
const click = async (text, o) => { await btn(text, o).click(); await settle(); };
const tileBtn = (cardName, btnRe, sc = '.card-tile') => page.evaluate(([n, re, sc]) => {
  const tiles = [...document.querySelectorAll(sc)].filter(t => { const nm = t.querySelector('.name'); return nm && nm.firstChild && nm.firstChild.textContent === n; });
  for (const t of tiles) { const b = [...t.querySelectorAll('button')].find(x => new RegExp(re).test(x.textContent) && !x.disabled); if (b) { b.click(); return true; } }
  return false; }, [cardName, btnRe, sc]);

(async () => {
  const browser = await chromium.launch({ executablePath: '/usr/bin/chromium' });
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 1000 } });
  page = await ctx.newPage();
  const notFound = [];
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text() + ' @ ' + (m.location().url || '')); });
  page.on('request', r => { const u = new URL(r.url()); if (u.hostname !== '127.0.0.1') errors.push('foreign request: ' + r.url()); });
  page.on('response', r => { if (r.status() === 404) notFound.push(new URL(r.url()).pathname); });
  page.on('dialog', d => d.accept());

  const BASE_HP = {}, unrevealed = new Set(), ID = {};
  const probe = async (step, nobody = false) => {   // the privacy probe, run after every handoff to Red
    const v = await view(); const s = jt(v);
    const bad = v.cards.filter(c => c.owner === 'blue' && !c.revealed);
    check(step, nobody ? 'probe: nobody holds the screen' : 'probe: viewer is red', nobody ? v.viewer === null : v.viewer === 'red', v.viewer);
    check(step, 'probe: no unrevealed blue card in cards', bad.length === 0, jt(bad.map(c => c.card)));
    check(step, 'probe: command_points.blue null', v.command_points.blue === null, jt(v.command_points));
    for (const k of ['hp_bonus', 'card_slots', 'card_weapons']) check(step, `probe: no ${k} key`, !s.includes(`"${k}"`));
    const hosts = new Set(v.cards.filter(c => c.host).map(c => c.host));
    const over = Object.values(v.units).filter(u => BASE_HP[u.id] != null && u.max_hp > BASE_HP[u.id] && !hosts.has(u.id));
    check(step, 'probe: HP not above base (no revealed card on host)', over.length === 0, jt(over.map(u => [u.id, u.max_hp, BASE_HP[u.id]])));
    const t = await body(); const leaked = [...unrevealed].filter(n => t.includes(n));
    check(step, 'probe: body has no unrevealed card name', leaked.length === 0, jt(leaked));
    const hb = await page.evaluate(() => document.querySelectorAll('.badge.st-hidden').length);
    check(step, 'probe: no Hidden badge', hb === 0, hb);
  };
  const header = () => page.evaluate(() => (document.querySelector('.game-head') || {}).innerText || '');
  const chips = () => page.evaluate(() => [...document.querySelectorAll('.game-head .chip')].map(c => c.innerText.replace(/\s+/g, ' ').trim()));
  const logText = v => jt(v.log.map(e => [e.title, e.events.map(x => x.text)]));
  const gate = () => page.evaluate(() => (document.querySelector('.handoff') || {}).innerText || '');
  const continueAs = async team => { await click(`I am the ${team} player: continue`); };
  const status = () => page.evaluate(() => (document.querySelector('.order-status') || {}).innerText || '');
  const toastText = () => page.evaluate(() => document.getElementById('toast').textContent);
  const finish = async () => {
    const errs = errors.filter(e => !(e.startsWith('console: Failed to load resource') && e.endsWith('/favicon.ico')));
    if (notFound.length) console.log('404s:', jt(notFound));
    check('end', 'zero page/console errors, no foreign requests (favicon 404 excluded)', errs.length === 0, jt(errs));
    console.log(`\nTOTAL ${results.length} checks, ${results.filter(r => !r.ok).length} failed`);
    fs.writeFileSync(S6 + '/results.json', JSON.stringify(results, null, 1));
    await browser.close(); process.exit(0);
  };
  const done = async n => { await shot('step' + n); if (n >= STOP) await finish(); };
  const takeGate = async () => { const g = await gate(); const m = g.match(/Hand the screen to the (Blue|Red) player/); if (m) await continueAs(m[1]); };
  const playTurn = async () => {   // order screen -> Start turn -> 4 activations
    if ((await status()).includes('✗')) await click('Make it alternate');
    await page.getByRole('button', { name: /^Start turn \d/ }).first().click(); await settle();
    for (let i = 0; i < 4; i++) { await takeGate(); await click('End activation'); }
  };

  // ---------- step 1
  await page.goto(BASE); await settle(400);
  const cat = (await api('card_catalog')).data; for (const c of cat.cards) ID[c.name] = c.id;
  await page.locator('.list-item', { hasText: 'Situation 2' }).getByRole('button', { name: 'Start' }).first().click(); await settle(400);
  let g = await gate();
  check(1, 'gate: Hand the screen to the Blue player: buy cards', has(g, 'Hand the screen to the Blue player: buy cards'), g);
  let v = await view();
  check(1, 'log: Turn 1: Blue is buying cards', has(logText(v), 'Turn 1: Blue is buying cards'), logText(v).slice(0, 300));
  check(1, 'log: Action points are on (team, 11 per turn)', has(logText(v), 'Action points are on (team, 11 per turn)'), logText(v).slice(0, 300));
  for (const u of Object.values(v.units)) BASE_HP[u.id] = u.max_hp;
  await done(1);

  // ---------- step 2
  await continueAs('Blue');
  check(2, 'header: Turn 1: Blue is buying cards', has(await header(), 'Turn 1: Blue is buying cards'), await header());
  let c = await chips();
  check(2, 'chip CP Blue 15 · Red ?', c.includes('CP Blue 15 · Red ?'), jt(c));
  check(2, 'AP chip hidden while buying (fix 4.1)', !c.some(x => x.startsWith('AP ')), jt(c));
  for (const n of ['Quadcopter drone', 'UGV', 'Ground sensors']) { unrevealed.add(n); check(2, 'buy ' + n, await tileBtn(n, '^Buy', '.shop .card-tile'), n); await settle(); }
  c = await chips();
  check(2, 'chip CP Blue 11 · Red ?', c.includes('CP Blue 11 · Red ?'), jt(c));
  const dis = await page.evaluate(() => [...document.querySelectorAll('.shop .card-tile button')].filter(b => /^Buy/.test(b.textContent)).map(b => [Number(b.textContent.match(/\((\d+) CP/)[1]), b.disabled]));
  check(2, 'buy buttons: >11 CP disabled (vacuous: max card cost is 5), the rest enabled', dis.filter(d => d[0] > 11).every(d => d[1]) && dis.filter(d => d[0] <= 11).every(d => !d[1]) && dis.length > 50, jt([dis.length, dis.filter(d => d[1])]));
  const attach = (name, unit) => page.evaluate(([n, u]) => {
    for (const t of document.querySelectorAll('.card-tile')) {
      const nm = t.querySelector('.name'); if (!nm || nm.firstChild.textContent !== n) continue;
      const sel = t.querySelector('.form-line select'); if (!sel) continue;
      const o = [...sel.options].find(x => x.value === u); if (!o) return 'no option';
      sel.value = u; [...t.querySelectorAll('button')].find(b => b.textContent === 'Attach').click(); return true;
    } return 'no tile'; }, [name, unit]);
  let r = await attach('UGV', 'blue:1 Alpha'); check(2, 'attach UGV to blue:1 Alpha', r === true, r); await settle();
  r = await attach('Quadcopter drone', 'blue:2 Alpha'); check(2, 'attach Quadcopter to blue:2 Alpha', r === true, r); await settle();
  const alpha = await page.evaluate(() => { const c = [...document.querySelectorAll('.cards .card')].find(x => x.querySelector('.name').textContent === '1 Alpha'); return c ? c.innerText.replace(/\s+/g, ' ') : null; });
  check(2, '1 Alpha shows Cards: UGV', alpha && has(alpha, 'Cards: UGV'), alpha);
  check(2, '1 Alpha HP 4/4', alpha && has(alpha, '4/4'), alpha);
  check(2, '1 Alpha close roll ≤ 11 (base 6)', alpha && has(alpha, '≤ 11 (base 6)'), alpha);
  const hid = await page.evaluate(() => document.querySelectorAll('.card-tile .badge.st-hidden').length);
  check(2, 'tiles carry Hidden badge (3 cards)', hid >= 3, hid);
  await click('Done buying');
  v = await view();
  check(2, 'phase goes to order, Red never buys', v.phase === 'order' && !has(logText(v), 'Red is buying'), v.phase);
  await done(2);

  // ---------- step 3
  let st = await status();
  check(3, 'order shows ✗ Two Blue task forces in a row', has(st, '✗ Two Blue task forces in a row'), st);
  await click('Make it alternate');
  st = await status();
  check(3, 'after Make it alternate: ✓ Red and Blue alternate', has(st, '✓ Red and Blue alternate'), st);
  const tabs = await page.evaluate(() => [...document.querySelectorAll('.cards-tab')].map(b => b.innerText));
  c = await chips(); v = await view();
  check(3, 'tab: Blue cards (0 revealed)', tabs.some(x => x.trim() === 'Blue cards (0 revealed)'), jt(tabs));
  check(3, 'chip: CP Blue ? · Red ?', c.includes('CP Blue ? · Red ?'), jt(c));
  check(3, 'AP chip hidden while ordering (fix 4.1)', !c.some(x => x.startsWith('AP ')), jt(c));
  check(3, 'view.cards empty', v.cards.length === 0, v.cards.length);
  check(3, 'command_points null/null', v.command_points.blue === null && v.command_points.red === null, jt(v.command_points));
  check(3, "units['blue:1 Alpha'].max_hp is 2", v.units['blue:1 Alpha'].max_hp === 2, v.units['blue:1 Alpha'].max_hp);
  await probe(3, true);
  await click('Start turn 1');
  v = await view();
  check(3, 'log: Turn 1 order Chicago → Beijing → NY → Shanghai', has(logText(v), 'Turn 1 order: TF Chicago → TF Beijing → TF NY → TF Shanghai'), logText(v).slice(0, 500));
  await done(3);

  // ---------- step 4
  await continueAs('Blue');
  await click('🔒 Umpire');
  await page.locator('.overlay input[type=password]').fill('test1234'); await page.locator('.overlay').getByRole('button', { name: 'Unlock' }).click(); await settle();
  check(4, 'umpire unlocked (first unlock sets PIN)', has(await page.evaluate(() => document.getElementById('nav-umpire').textContent), 'Umpire mode ON'));
  const cubes = page.locator('label.row', { hasText: 'Cubes Red' }).locator('input');
  await cubes.fill('2'); await cubes.dispatchEvent('change'); await settle();
  await click('🔓 Umpire mode ON');
  check(4, 'umpire locked again', has(await page.evaluate(() => document.getElementById('nav-umpire').textContent), '🔒'));
  c = await chips();
  check(4, 'chip Network Blue 0 · Red 2 (−4)', c.includes('Network Blue 0 · Red 2 (−4)'), jt(c));
  v = await view();
  const w = v.units['red:T-55-103'].weapons.find(x => x.kind === 'intercept');
  check(4, 'T-55-103 intercept roll 10 base 14 (API)', w && w.roll === 10 && w.base_roll === 14, jt(v.units['red:T-55-103'].weapons));
  await click('TF Beijing');
  const t55 = await page.evaluate(() => { const c = [...document.querySelectorAll('.cards .card')].find(x => x.querySelector('.name').textContent === 'T-55-103'); return c ? c.innerText.replace(/\s+/g, ' ') : null; });
  check(4, 'T-55-103 card reads ≤ 10 (base 14)', t55 && has(t55, '≤ 10 (base 14)'), t55);
  await click('TF Chicago');
  await done(4);

  // ---------- step 5
  await click('Cards', { exact: true });
  await click('Use Quadcopter drone (1 AP)');
  const h3s = await page.evaluate(() => [...document.querySelectorAll('h3')].map(x => x.textContent));  // innerText is upper-cased by CSS
  check(5, 'select units panel: "Quadcopter drone: select units"', h3s.includes('Quadcopter drone: select units'), jt(h3s));
  const boxes = await page.evaluate(() => [...document.querySelectorAll('input[type=checkbox]')].map(b => b.value));
  check(5, 'Red units offered as checkboxes', boxes.length > 0 && boxes.every(x => x.startsWith('red:')), jt(boxes));
  const ur = await api('undo');
  check(5, 'Undo refused while select pending', !ur.ok && ur.error === 'Select the units (or none) to finish the card first', jt(ur));
  await page.locator('input[type=checkbox][value="red:T-54-573"]').check();
  await click('Apply');
  const hd = await page.evaluate(() => [...document.querySelectorAll('.events h3')].map(x => x.textContent));
  check(5, 'list headed "Card result: Quadcopter drone"', hd.includes('Card result: Quadcopter drone'), jt(hd));
  c = await chips();
  check(5, 'chip AP 10/11 · Blue pool', c.includes('AP 10/11 · Blue pool'), jt(c));
  unrevealed.delete('Quadcopter drone');
  await done(5);

  // ---------- step 6
  v = await view();
  const lrsLabel = v.units['blue:1:1 Charlie'].weapons.find(w => w.kind === 'lrs').label;
  const tabNames = await page.evaluate(() => [...document.querySelectorAll('.tabs button')].map(b => b.textContent));
  check(6, 'tabs: Attack replaces Long-range strike and Close combat', tabNames.includes('Attack') && !tabNames.includes('Long-range strike') && !tabNames.includes('Close combat'), jt(tabNames));
  await click('Attack', { exact: true });
  const setLrs = await page.evaluate(() => {
    const line = document.querySelector('.attack-line'); const [s, t] = line.querySelectorAll('select'); const n = line.querySelector('input');
    const so = [...s.options].find(o => o.textContent.startsWith('1:1 Charlie: ')); if (!so) return 'no shooter';
    s.value = so.value; t.value = 'red:T-54-573'; n.value = '2'; return so.textContent; });
  check(6, 'LRS form: 1:1 Charlie → T-54-573, 2 shots, LRS ≤12', /≤12/.test(setLrs), setLrs);
  await click('Declare attack → hand to Red (1 AP per firing unit + 1 per assault, charged when resolved)');   // the assault block keeps 0 shots, so only the strike is declared
  g = await gate();
  check(6, 'gate: Hand the screen to the Red player', has(g, 'Hand the screen to the Red player'), g);
  check(6, 'gate: Blue has declared an attack.', has(g, 'Blue has declared an attack.'), g);
  check(6, 'gate: Blue: cancel the attack button', has(g, 'Blue: cancel the attack'), g);
  const before = await view();
  const norm = x => { const y = JSON.parse(jt(x)); delete y.can_undo; return jt(y); };
  const resume = async () => { await page.reload(); await settle(500); await click('Home'); await settle(300);
    await page.locator('.list-item', { hasText: 'Situation 2' }).getByRole('button', { name: 'Resume' }).first().click(); await settle(400); };
  await resume();
  g = await gate(); v = await view();
  check('6a', 'reload+Resume lands behind the same Red gate', has(g, 'Hand the screen to the Red player') && has(g, 'Blue has declared an attack.'), g);
  check('6a', 'Undo empty after load (can_undo false)', v.can_undo === false, v.can_undo);
  check('6a', 'view identical to before reload (ignoring can_undo)', norm(v) === norm(before), 'differs');
  require('child_process').execFileSync(S6 + '/restart.sh');
  await resume();
  g = await gate(); const v2 = await view();
  check('6a', 'after server restart: same Red gate', has(g, 'Hand the screen to the Red player') && has(g, 'Blue has declared an attack.'), g);
  check('6a', 'after server restart: can_undo false', v2.can_undo === false);
  check('6a', 'after server restart: view identical', norm(v2) === norm(before), 'differs');
  await continueAs('Red');
  await probe(6);
  const defTxt = await page.evaluate(() => ({
    banner: (document.querySelector('.pending-banner') || {}).innerText || '',
    inc: [...document.querySelectorAll('ul.incoming li')].map(x => x.textContent),
    panel: [...document.querySelectorAll('.panel h3, .panel p')].map(x => x.textContent).join(' | ') }));
  check(6, 'defense panel: "2 incoming at T-54-573 (2/2 HP)"', defTxt.inc.includes('2 incoming at T-54-573 (2/2 HP)'), jt(defTxt.inc));
  check(6, 'banner/defense panel do not name "1:1 Charlie" (Chicago unit cards do, by design)', !has(jt(defTxt), '1:1 Charlie'), jt(defTxt));
  check(6, 'banner/defense panel do not name the weapon', !has(jt(defTxt), lrsLabel), lrsLabel);
  await click('TF Chicago');
  const bu = await page.evaluate(() => [...document.querySelectorAll('.cards .card.blue')].map(c => c.innerText.replace(/\s+/g, ' ')).join(' || '));
  check(6, 'Blue unit supply shows "?/…" and "supply hidden"', /\?\/\d+/.test(bu) && has(bu, 'supply hidden'), bu.slice(0, 300));
  const opts = await page.evaluate(() => [...document.querySelectorAll('.panel select option')].map(o => o.textContent));
  check(6, 'intercept options show ≤10 ratings', opts.some(o => o.includes('T-55-103') && o.includes('≤10')), jt(opts));
  v = await view();
  check(6, "Red's pending has only kind, attacker, defender, incoming", jt(Object.keys(v.pending).sort()) === jt(['attacker', 'defender', 'incoming', 'kind']), jt(Object.keys(v.pending)));
  await shot('step6-red-defense');
  const pick = await page.evaluate(() => {
    const sel = [...document.querySelectorAll('.panel .form-line select')].find(s => [...s.options].some(o => o.textContent.startsWith('T-55-103')));
    if (!sel) return 'no select'; const o = [...sel.options].find(o => o.textContent.startsWith('T-55-103') && o.textContent.includes('≤10'));
    sel.value = o.value; sel.parentElement.querySelector('input').value = '1'; return o.textContent; });
  check(6, 'pick T-55-103 intercept, 1 attempt', pick.startsWith('T-55-103'), pick);
  await click('Commit intercepts and return fire, then resolve');
  const r1 = await page.evaluate(() => ({ h: (document.querySelector('.results h1') || {}).textContent, ev: document.querySelectorAll('.results .ev').length }));
  check(6, 'full-page "Attack result" lists rolls', r1.h === 'Attack result' && r1.ev > 0, jt(r1));
  await click('Continue');
  g = await gate();
  check(6, 'Continue → Blue gate', has(g, 'Hand the screen to the Blue player'), g);
  await done(6);

  // ---------- step 7
  await continueAs('Blue');
  c = await chips();
  check(7, 'chip AP 9/11 · Blue pool (after strike)', c.includes('AP 9/11 · Blue pool'), jt(c));
  await click('Attack', { exact: true });
  const setClose = await page.evaluate(() => {   // the first assault block: its target select comes first, then the attacker row (select + shots)
    const b = document.querySelector('.assault-block'); if (!b) return 'no assault block';
    const sels = [...b.querySelectorAll('select')]; const t = sels[0], a = sels[1]; const n = b.querySelector('input[type=number]');
    if (![...a.options].some(o => o.value === 'blue:1 Alpha')) return 'no 1 Alpha';
    a.value = 'blue:1 Alpha'; t.value = 'red:1 Delta'; n.value = '1'; return true; });
  check(7, 'close form: 1 Alpha 1 shot → red:1 Delta', setClose === true, setClose);
  await click('Declare attack → hand to Red (1 AP per firing unit + 1 per assault, charged when resolved)');   // the strike rows keep 0 shots, so only the assault is declared
  await continueAs('Red');
  await probe(7);
  const asl = await page.evaluate(() => [...document.querySelectorAll('.panel p')].map(x => x.textContent));
  check(7, 'Red panel: "1 Delta is assaulted by 1 Alpha: 1 shot incoming"', asl.some(x => x.includes('1 Delta is assaulted by 1 Alpha: 1 shot incoming')), jt(asl));
  await page.evaluate(() => { const i = document.querySelector('.panel .form-line input[type=number]'); if (i) i.value = '1'; });
  await click('Commit intercepts and return fire, then resolve');
  const r2 = await page.evaluate(() => (document.querySelector('.results h1') || {}).textContent);
  check(7, 'full-page "Attack result" (the assault goes through the combined Attack form)', r2 === 'Attack result', r2);
  await click('Continue');
  await continueAs('Blue');
  c = await chips();
  check(7, 'chip AP 8/11 · Blue pool', c.includes('AP 8/11 · Blue pool'), jt(c));
  await done(7);

  // ---------- step 8
  await click('Move', { exact: true });
  await click('Move a unit (1 AP)');
  c = await chips();
  check(8, 'chip AP 7/11 after move', c.includes('AP 7/11 · Blue pool'), jt(c));
  await click('View as Red'); await continueAs('Red');
  v = await view();
  const rt = await page.evaluate(() => [...document.querySelectorAll('.cards-tab')].map(b => b.innerText.trim()));
  check(8, "Red's view: tab 'Blue cards (2 revealed)' (Quadcopter and UGV)", rt.includes('Blue cards (2 revealed)'), jt(rt));
  check(8, 'Red view: UGV revealed, Ground sensors absent', v.cards.some(x => x.card === ID['UGV'] && x.revealed) && !v.cards.some(x => x.card === ID['Ground sensors']), jt(v.cards.map(x => x.card)));
  check(8, 'Red view: blue:1 Alpha max_hp is 4', v.units['blue:1 Alpha'].max_hp === 4, v.units['blue:1 Alpha'].max_hp);
  unrevealed.delete('UGV');
  await probe(8);
  await click('Undo');
  let tx = await toastText();
  check(8, 'Red Undo toast: Hand the screen to Blue first', has(tx, 'Hand the screen to Blue first'), tx);
  c = await chips();
  check(8, 'AP still 7/11 after refused undo', c.includes('AP 7/11 · Blue pool'), jt(c));
  await click('Hand back to Blue'); await continueAs('Blue');
  await click('Undo');
  g = await gate();
  console.log('INFO undo after a Red peek re-gates the screen:', has(g, 'Hand the screen to the Blue player'));
  if (has(g, 'Hand the screen to the Blue player')) await continueAs('Blue');
  c = await chips();
  check(8, 'Blue Undo: AP back to 8/11', c.includes('AP 8/11 · Blue pool'), jt(c));
  await click('Move', { exact: true }); await click('Move a unit (1 AP)');
  await click('Undo');   // a plain undo with no Red peek in between
  g = await gate();
  console.log('INFO plain undo re-gates the screen:', has(g, 'Hand the screen'));
  if (has(g, 'Hand the screen')) await continueAs('Blue');
  c = await chips();
  check(8, 'plain Undo also gives AP 8/11', c.includes('AP 8/11 · Blue pool'), jt(c));
  await click('Move', { exact: true }); await click('Move a unit (1 AP)');
  await done(8);

  // ---------- step 9
  await click('End activation'); g = await gate();
  check(9, 'gate is for Red', has(g, 'Hand the screen to the Red player'), g);
  await continueAs('Red');
  await probe(9);
  check(9, 'header has "Reaction card (Blue)"', await btn('Reaction card (Blue)').count() > 0);
  await click('Move', { exact: true }); await click('Move a unit (1 AP)');
  c = await chips();
  check(9, 'chip AP 10/11 · Red pool', c.includes('AP 10/11 · Red pool'), jt(c));
  await click('Cards', { exact: true });
  tx = await body();
  check(9, 'Red Cards tab: "Red has no cards yet (cards are Blue only for now)." (fix 4.2)', has(tx, 'Red has no cards yet (cards are Blue only for now).') && !has(tx, 'no usable cards'), tx.slice(0, 300));
  await click('Move', { exact: true });
  await done(9);

  // ---------- step 10
  const poolsBefore = (await view()).ap_pool;
  await click('Reaction card (Blue)');
  g = await gate();
  check(10, 'gate: Hand the screen to the Blue player: reaction card', has(g, 'Hand the screen to the Blue player: reaction card'), g);
  await continueAs('Blue');
  tx = await body();
  check(10, '"Viewing as Blue." shown', has(tx, 'Viewing as Blue.'), tx.slice(0, 400));
  const gs = await page.evaluate(() => { const t = [...document.querySelectorAll('.card-tile')].find(t => t.querySelector('.name').firstChild.textContent === 'Ground sensors'); return t ? !!t.querySelector('input[type=checkbox]') : null; });
  check(10, 'Ground sensors tile with confirm checkbox', gs === true, gs);
  await page.evaluate(() => { const t = [...document.querySelectorAll('.card-tile')].find(t => t.querySelector('.name').firstChild.textContent === 'Ground sensors'); const cb = t.querySelector('input[type=checkbox]'); cb.checked = true; cb.dispatchEvent(new Event('change')); });
  await click('Use Ground sensors (reaction, free)');
  const hd2 = await page.evaluate(() => [...document.querySelectorAll('.events h3')].map(x => x.textContent));
  check(10, 'list headed "Card result: Ground sensors"', hd2.includes('Card result: Ground sensors'), jt(hd2));
  v = await view();
  check(10, 'pools unchanged by the free reaction (Red 10)', v.ap_pool.red === 10 && v.ap_pool.blue === poolsBefore.blue, jt([poolsBefore, v.ap_pool]));
  // the spec says 8, but its own step 8 makes two successful Moves after the assault (8 -> 7 -> undo 8 -> 7), so 7 is correct
  check(10, 'Blue pool is 7 (spec text says 8; see mismatch B in the report)', v.ap_pool.blue === 7, v.ap_pool.blue);
  unrevealed.delete('Ground sensors');
  await click('Hand back to Red'); g = await gate();
  check(10, 'Red gate after hand back', has(g, 'Hand the screen to the Red player'), g);
  await continueAs('Red');
  await click('Undo'); tx = await toastText();
  check(10, 'Red Undo refused: Hand the screen to Blue first', has(tx, 'Hand the screen to Blue first'), tx);
  v = await view();
  check(10, "Red's view lists Ground sensors as revealed", v.cards.some(x => x.card === ID['Ground sensors'] && x.revealed), jt(v.cards.map(x => [x.card, x.revealed])));
  await probe(10);
  await done(10);

  // ---------- step 11
  await click('End activation'); await takeGate(); await click('End activation'); await takeGate(); await click('End activation');
  tx = await body();
  check(11, 'order screen: Blue did not go last … Blue chooses which task force goes first.', has(tx, 'Blue did not go last in the previous turn, so Blue chooses which task force goes first.'), tx.slice(0, 500));
  v = await view();
  check(11, 'AP pools refilled 11/11', v.ap_pool.blue === 11 && v.ap_pool.red === 11, jt(v.ap_pool));
  await done(11);

  // ---------- step 12
  await playTurn();
  v = await view();
  check(12, 'turn 2 played: now turn 3 buy step', v.turn === 3 && v.phase === 'buy', jt([v.turn, v.phase]));
  await done(12);

  // ---------- step 13
  g = await gate();
  check(13, 'gate: …Blue player: buy cards', has(g, 'Hand the screen to the Blue player: buy cards'), g);
  await continueAs('Blue');
  check(13, 'header: Turn 3: Blue is buying cards', has(await header(), 'Turn 3: Blue is buying cards'), await header());
  v = await view(); c = await chips();
  check(13, 'Blue log: Turn 3: Blue +8 CP (19)', has(logText(v), 'Turn 3: Blue +8 CP (19)'), logText(v).slice(0, 400));
  check(13, 'chip CP Blue 19 · Red ?', c.includes('CP Blue 19 · Red ?'), jt(c));
  check(13, 'AP chip hidden while buying (fix 4.1)', !c.some(x => x.startsWith('AP ')), jt(c));
  check(13, 'Quadcopter status Ready again', v.cards.some(x => x.card === ID['Quadcopter drone'] && x.status === 'ready'), jt(v.cards.map(x => [x.card, x.status])));
  unrevealed.add('Open source intelligence');   // the spec calls it OSINT
  check(13, 'buy OSINT (Open source intelligence)', await tileBtn('Open source intelligence', '^Buy', '.shop .card-tile')); await settle();
  c = await chips();
  check(13, 'chip CP Blue 18', c.includes('CP Blue 18 · Red ?'), jt(c));
  const blueLog13 = logText(await view());   // Blue's own log, taken before the handoff: it must hold the buy line
  await click('Done buying');
  await click('View as Red'); await continueAs('Red');
  v = await view(); c = await chips();
  const lt = logText(v);
  check(13, "Red log: 'Turn 3: Blue +8 CP' with no total", has(lt, 'Turn 3: Blue +8 CP') && !has(lt, 'Blue +8 CP ('), lt.slice(0, 500));
  check(13, "Red log: 'Turn 3: Red +8 CP (23)'", has(lt, 'Turn 3: Red +8 CP (23)'), lt.slice(0, 500));
  check(13, 'Red chip CP Blue ? · Red 23', c.includes('CP Blue ? · Red 23'), jt(c));
  check(13, 'OSINT absent from Red view', !v.cards.some(x => x.card === ID['Open source intelligence']));
  // the engine's real texts are "<Team> bought <card> for ..." and "<card> attached to <unit>" (a "Card bought" regex could never match)
  check(13, 'Red log has no "bought"/"attached to" lines and never names the card', !/ bought | attached to /.test(lt) && !has(lt, 'Open source intelligence'), lt.slice(0, 300));
  check(13, 'control: Blue earlier saw its own buy line in the same log format (regex is not vacuous)', / bought | attached to /.test(blueLog13), blueLog13.slice(0, 300));
  await probe(13);
  await click('Hand back');
  await done(13);

  // ---------- step 14
  await playTurn();   // turn 3
  await playTurn();   // turn 4
  v = await view();
  check(14, 'turns 3 and 4 played: turn 5 buy step', v.turn === 5 && v.phase === 'buy', jt([v.turn, v.phase]));
  await done(14);

  // ---------- step 15
  await continueAs('Blue');
  check(15, 'header: Turn 5: Blue is buying cards', has(await header(), 'Turn 5: Blue is buying cards'), await header());
  v = await view();
  check(15, 'Blue log: Turn 5: Blue +8 CP (26)', has(logText(v), 'Turn 5: Blue +8 CP (26)'), logText(v).slice(-400));
  await click('View as Red'); await continueAs('Red');
  c = await chips(); v = await view();
  check(15, "Red's own view shows 31", c.includes('CP Blue ? · Red 31') && v.command_points.red === 31, jt(c));
  await probe(15);
  await done(15);
  await finish();
})().catch(e => { console.error('SCRIPT ERROR', e); process.exit(1); });
