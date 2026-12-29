// LCIP V0.93 browser pass (review 2): checklist items 1-10 plus a console-error check. Cached Node Playwright, system chromium, nothing installed.
// Server (port 8797, scratch data dir):
//   LCIP_DATA_DIR=<fresh dir> .venv/bin/python -c "from lcip.api import Api; from lcip.server import serve; serve(Api(), 8797).serve_forever()" &
// Run: node docs/v0.93/e2e_v093.js   (screenshots are page screenshots of the headless browser only)
const fs = require('fs');
const { chromium } = require('/home/thomas/.npm/_npx/9833c18b2d85bc59/node_modules/playwright');
const SHOTS = '/tmp/claude-1000/s/410930833110/scratchpad/shots93';
const BASE = 'http://127.0.0.1:8797/';
fs.mkdirSync(SHOTS, { recursive: true });
const results = [], errors = [];
let jtOpts = '';
let page;
const jt = v => JSON.stringify(v);
const has = (s, t) => s.includes(t);
// record and print one check (step = the checklist item number)
const check = (step, name, ok, detail = '') => {
  results.push({ step, name, ok: !!ok });
  console.log(`${ok ? 'PASS' : 'FAIL'} [${step}] ${name}${ok ? '' : '  -> ' + String(detail).slice(0, 600)}`);
};
const settle = (ms = 250) => page.waitForTimeout(ms);
// call an Api method through the page's own HTTP bridge (the same route the UI uses)
const api = (name, args = []) => page.evaluate(async ([n, a]) => {
  const r = await fetch('/api/' + n, { method: 'POST', body: JSON.stringify(a) }); return r.json();
}, [name, args]);
const view = async () => (await api('game')).data;
const body = () => page.evaluate(() => document.body.innerText);
const panelText = () => page.evaluate(() => (document.querySelector('.panel') || document.body).innerText);
const shot = name => page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
const btn = (text, o = {}) => page.getByRole('button', { name: text, exact: o.exact === true }).first();
const click = async (text, o) => { await btn(text, o).click(); await settle(); };
const gate = () => page.evaluate(() => (document.querySelector('.handoff') || {}).innerText || '');
const continueAs = async team => { await click(`I am the ${team} player: continue`); };
const takeGate = async () => { const g = await gate(); const m = g.match(/Hand the screen to the (Blue|Red) player/); if (m) await continueAs(m[1]); };
// umpire edit without the UI: unlock, run act() in the page, lock again (a handoff also locks). The refreshed page then shows the edit.
const ump = async (what, extra) => {
  await api('umpire_unlock', ['test1234']);
  const r = await api('action', ['umpire', { what, ...extra }]);
  await api('umpire_lock');
  if (!r.ok) console.log('  umpire edit refused:', what, jt(extra), r.error);
  return r;
};
// refetch the game from the server (the page keeps its own copy) and redraw
const reload = async () => { await page.evaluate(async () => { GAME = await call('game'); renderGame(); }); await settle(200); };
// an action through the Api as the given team's screen
const as = async (team, kind, p) => { await api('handoff', [team]); return api('action', [kind, p]); };
// open a tab of the engage screen by its button text
const tab = async name => { await page.locator('.tabs button', { hasText: name }).first().click(); await settle(); };

(async () => {
  const browser = await chromium.launch({ executablePath: '/usr/bin/chromium' });
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 1100 } });
  page = await ctx.newPage();
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error' && !/favicon\.ico/.test(m.location().url || '')) errors.push('console: ' + m.text() + ' @ ' + (m.location().url || '')); });
  page.on('request', r => { const u = new URL(r.url()); if (u.hostname !== '127.0.0.1') errors.push('foreign request: ' + r.url()); });
  page.on('dialog', d => d.accept());
  await page.goto(BASE); await settle(400);
  const cat = (await api('card_catalog')).data;
  const NAME = Object.fromEntries(cat.cards.map(c => [c.id, c.name]));
  const COST = Object.fromEntries(cat.cards.map(c => [c.id, c.cost]));

  // ---------- scenarios: a main one (subs, ADA, type 2 ships) and a tiny one for the tie
  const mk = (name, blue, red, cpB) => ({ name, map: '', preset: false, initiative: { start: 0, blue_wins_at: 10, red_wins_at: -10 },
    command_points: { start: { blue: cpB, red: 8 }, grants: [] }, action_points: { mode: 'per_tf', per_turn: 9, optional: false },
    task_forces: [{ name: 'TF Blue', team: 'blue', units: blue }, { name: 'TF Red', team: 'red', units: red }] });
  await api('save_scenario', [mk('E2E main', ['blue:1 Alpha', 'blue:1:1 Delta', 'blue:DDGX-101', 'blue:DDG-56', 'blue:Virginia'],
    ['red:1 Fox', 'red:T-55-102', 'red:T-55-103', 'red:Sui-1', 'red:1:1 Kilo'], 5)]);
  await api('save_scenario', [mk('E2E tie', ['blue:1 Alpha'], ['red:1 Fox'], 0)]);
  await page.reload(); await settle(400);

  // ================= buy step: items 1, 2, 9
  await page.locator('.list-item', { hasText: 'E2E main' }).getByRole('button', { name: 'Start' }).first().click(); await settle(400);
  await continueAs('Blue');
  let txt, v = await view();
  // Blue starts with 5 CP (the dearest card costs 5), so nothing is hidden at first; after THAAD (5) only the free ones would show
  check(2, 'at 5 CP no card is hidden and the page shows no hidden line', v.shop_hidden === 0 && !has(await body(), 'are hidden'), v.shop_hidden);
  if (await page.locator('.shop .card-tile').count() === 0) { await page.getByRole('button', { name: /^Shop/ }).first().click(); await settle(); }
  await shot('item2_shop_cp5');
  const tile = id => page.locator('.shop .card-tile', { hasText: NAME[id] }).first();
  await tile('thaad').getByRole('button', { name: /^Buy/ }).click(); await settle();
  v = await view();
  const want0 = cat.cards.filter(c => c.team === 'blue' && c.cost > 0 && c.id !== 'thaad').length;
  check(2, 'after buying THAAD: CP 0, shop = held THAAD + free cards only', v.command_points.blue === 0 && v.shop.thaad === 'in hand' && Object.keys(v.shop).every(id => id === 'thaad' || COST[id] <= 0), jt(v.command_points) + jt(Object.keys(v.shop)));
  check(2, 'after buying THAAD: shop_hidden = every unheld card costing more than 0', v.shop_hidden === want0, `${v.shop_hidden} vs ${want0}`);
  txt = await body();
  check(2, 'page shows the hidden-count line', has(txt, `${want0} more cards cost more than your 0 CP and are hidden`), txt.slice(0, 300));
  const tiles = await page.locator('.shop').first().locator('.card-tile').count();  // the first .shop is the shop, the second the hand
  check(2, 'the shop shows exactly the shop-key tiles', tiles === Object.keys(v.shop).length, `${tiles} vs ${Object.keys(v.shop).length}`);
  await shot('item2_shop_cp0');
  // item 9: Done is blocked while THAAD is unattached
  const done = page.getByRole('button', { name: /^Done buying/ }).first();
  check(9, 'Done buying is disabled with the attach title', await done.isDisabled() && has(await done.getAttribute('title'), 'Attach THAAD to a unit before you finish buying'), await done.getAttribute('title'));
  txt = await body();
  check(9, 'the attach hint line is shown', has(txt, 'Attach THAAD to a unit before you finish buying (or remove it from the cart).'), txt.slice(-600));
  let r = await api('action', ['end_buy', {}]);
  check(9, 'Api end_buy refused with the attach message', !r.ok && r.error === 'Attach THAAD to a unit before you finish buying', jt(r));
  await shot('item9_blocked');
  // item 1: remove from cart, then undo
  await page.getByRole('button', { name: 'Remove from cart' }).first().click(); await settle();
  v = await view();
  check(1, 'Remove from cart refunds the cost and drops the card', v.command_points.blue === 5 && !v.cards.some(c => c.card === 'thaad'), jt(v.command_points));
  check(1, 'after removing, THAAD is buyable again and Done is enabled', await page.getByRole('button', { name: /^Done buying/ }).first().isEnabled() && v.shop.thaad === null, jt(v.shop.thaad));
  await shot('item1_removed');
  await click('Undo', { exact: false });
  await takeGate();                                              // an undo hands the screen back first
  v = await view();
  check(1, 'Undo brings the card back and takes the CP again', v.command_points.blue === 0 && v.cards.some(c => c.card === 'thaad'), jt(v.command_points) + jt(v.cards.map(c => c.card)));
  // attach THAAD to the Delta through the picker
  const picker = page.locator('.card-tile', { hasText: 'THAAD' }).last().locator('select').first();
  await picker.selectOption('blue:1:1 Delta'); await page.locator('.card-tile', { hasText: 'THAAD' }).last().getByRole('button', { name: 'Attach' }).click(); await settle();
  v = await view();
  check(9, 'THAAD attaches to the Delta in its buy step', v.cards.find(c => c.card === 'thaad').host === 'blue:1:1 Delta', jt(v.cards.map(c => [c.card, c.host])));
  check(9, 'Done buying is enabled once attached', await page.getByRole('button', { name: /^Done buying/ }).first().isEnabled());
  await shot('item9_attached');
  await click('Done buying');
  await continueAs('Red');
  v = await view();
  check(2, 'Red buy step: Red sees its own shop only', v.buy_team === 'red' && v.shop && !('trackers' in v) && !jt(v.cards).includes('THAAD'), jt(Object.keys(v)));
  await click('Done buying');
  // order phase, then turn 1 (Blue first)
  if ((await body()).includes('Make it alternate')) await click('Make it alternate');
  await page.getByRole('button', { name: /^Start turn \d/ }).first().click(); await settle();
  await takeGate();
  v = await view();
  check(0, 'engage phase, TF Blue acting', v.phase === 'engage' && v.task_forces[v.active_tf].name === 'TF Blue', v.phase + v.active_tf);
  await ump('ap', { tf: 0, value: 9 }); await ump('ap', { tf: 1, value: 9 });
  await takeGate();
  // ================= engage, Blue acting: give cards by umpire edit (bought_turn None keeps the V0.92 timing)
  const addCard = async (team, card) => {
    const before = new Set(Object.keys((await api('umpire_unlock', ['test1234']), (await view()).cards.reduce((o, c) => (o[c.uid] = 1, o), {}))));
    await api('action', ['umpire', { what: 'card_add', team, card }]);
    const after = (await view()).cards.map(c => c.uid).filter(u => !before.has(u));
    await api('umpire_lock');
    return after[0];
  };
  const capUid = await addCard('blue', 'cap');
  const satUid = await addCard('red', 'red_space_satellites');
  const h6kUid = await addCard('red', 'red_h6k_strike');
  console.log('cards', capUid, satUid, h6kUid);
  await api('handoff', ['blue']); await reload();

  // ---------- item 5: CAP option 0 is disabled with the hint (no revealed enemy aviation card)
  await tab('Cards');
  txt = await panelText(); if (process.env.DUMP) console.log('PANEL>>', txt.slice(0, 2500));
  const capTile = page.locator('.card-tile', { hasText: 'Combat air patrols' }).first();
  const radios = await capTile.locator('input[type=radio]').evaluateAll(els => els.map(e => ({ disabled: e.disabled, checked: e.checked })));
  check(5, 'CAP option 0 radio is disabled and option 1 is the checked one', radios.length >= 2 && radios[0].disabled && !radios[1].disabled && radios[1].checked && !radios[0].checked, jt(radios));
  const capText = await capTile.innerText();
  check(5, 'the hint text sits next to the disabled option', has(capText, 'No revealed enemy aviation card to nullify'), capText.slice(0, 500));
  check(7, 'CAP tile mentions the intercept ability', has(capText, 'Can intercept enemy aviation card strikes: up to 2 rolls at 12 per turn.'), capText.slice(0, 400));
  await shot('item5_cap_options');
  v = await view();
  const capView = v.cards.find(c => c.uid === capUid);
  check(5, 'owner view of the CAP: options_off [0] and 2 rolls left', jt(capView.options_off) === '[0]' && capView.intercept_rolls_left === 2, jt(capView));
  r = await api('action', ['use_card', { card: capUid, option: 0 }]);
  check(5, 'Api refuses option 0 with the hint text', !r.ok && r.error === 'No revealed enemy aviation card to nullify', jt(r));

  // ---------- item 10: tracker panel (Blue)
  await tab('Attack');
  const trk = () => page.locator('details.tracker');
  check(10, 'a tracker panel is on the page for Blue', await trk().count() === 1);
  await trk().locator('summary').click(); await settle();
  let tt = await trk().innerText();
  check(10, "the panel lists Blue's own sub only and no Red item", /blue tracker/i.test(tt) && has(tt, 'Virginia') && !has(tt, 'Sui-1') && !/red tracker/i.test(tt), tt);
  v = await view();
  check(10, 'view.tracker has only the blue key', jt(Object.keys(v.tracker)) === '["blue"]' && jt(Object.keys(v.tracker_items.blue)) === '["unit:blue:Virginia"]', jt(v.tracker) + jt(v.tracker_items));
  const line = () => trk().locator('.form-line').filter({ hasText: 'Virginia' }).first();
  await line().locator('input').fill('c7'); await line().getByRole('button', { name: 'Set' }).click(); await settle();
  v = await view();
  check(10, '"c7" is stored as C07', jt(v.tracker.blue['unit:blue:Virginia'].map(x => x.pos)) === '["C07"]', jt(v.tracker));
  tt = await trk().innerText();
  check(10, 'the panel shows the new position and stays open', has(tt, 'now C07') && await trk().evaluate(e => e.open), tt);
  await line().locator('input').fill('A33'); await line().getByRole('button', { name: 'Set' }).click(); await settle();
  const toast = await page.evaluate(() => document.getElementById('toast').textContent);
  v = await view();
  check(10, '"A33" is rejected with the map-square message and nothing is stored', has(toast, 'Position must be a map square from A01 to ZZ32, like C07') && v.tracker.blue['unit:blue:Virginia'].length === 1, toast);
  await line().locator('input').fill('d12'); await line().getByRole('button', { name: 'Set' }).click(); await settle();
  // game undo after a real action: a Blue move, then Undo; the tracker stays
  r = await api('action', ['umpire', { what: 'cp', team: 'blue', value: 0 }]);   // (umpire locked: refused, harmless)
  await api('umpire_unlock', ['test1234']);
  r = await api('action', ['umpire', { what: 'initiative', value: 1 }]); await api('umpire_lock');
  await api('handoff', ['blue']);
  r = await api('undo');
  await api('handoff', ['blue']);                       // an undo leaves nobody at the screen
  v = await view();
  check(10, 'a game Undo keeps the tracker history (C07, D12)', r.ok && jt(v.tracker.blue['unit:blue:Virginia'].map(x => x.pos)) === '["C07","D12"]', jt(r).slice(0, 200) + jt(v.tracker));
  await reload();
  check(10, 'the panel is still open after the Undo and redraw', await trk().evaluate(e => e.open));  // it remembers its open state
  await line().getByRole('button', { name: 'Undo' }).click(); await settle();
  v = await view();
  check(10, 'the tracker Undo button pops the last position', jt(v.tracker.blue['unit:blue:Virginia'].map(x => x.pos)) === '["C07"]', jt(v.tracker));
  await shot('item10_tracker_blue');
  // privacy of the panel: Red's screen shows Red items only
  await api('handoff', ['red']); await reload();
  v = await view();
  const redBody = (await body()).replace(/like C07/g, ''), at = redBody.indexOf('C07');  // the generic refusal toast text "like C07" is not a position
  check(10, "Red's view: only the red key, no Blue position anywhere in the page JSON or text", jt(Object.keys(v.tracker)) === '["red"]' && !jt(v).includes('C07') && at < 0, jt(v.tracker) + ' text: ' + (at < 0 ? '' : redBody.slice(Math.max(0, at - 60), at + 20).replace(/\n/g, '|')));
  await api('handoff', ['blue']); await reload();

  // ---------- item 10 (rule change): a tracker card is listed only once deployed (attach cards: once they have a host)
  const uuvUid = await addCard('blue', 'uuv_attack');
  await api('handoff', ['blue']); await reload();
  v = await view();
  check(10, 'an unattached UUV attack is not a tracker item', !(`card:${uuvUid}` in v.tracker_items.blue) && Object.keys(v.tracker_items.blue).length === 1, jt(v.tracker_items));
  check(10, 'the panel does not list the undeployed card', !has(await trk().innerText(), 'UUV attack'), await trk().innerText());
  r = await api('action', ['track', { item: `card:${uuvUid}`, pos: 'E05' }]);
  check(10, 'tracking an undeployed card is refused with the "not deployed yet" text', !r.ok && /is not deployed yet/.test(r.error), jt(r));
  await api('umpire_unlock', ['test1234']);
  r = await api('action', ['umpire', { what: 'card_attach', card: uuvUid, unit: 'blue:Virginia' }]); await api('umpire_lock');
  check(10, 'umpire attaches the UUV attack to Virginia', r.ok, jt(r));
  await api('handoff', ['blue']); await reload();
  v = await view();
  check(10, 'once attached it is listed (panel and view)', `card:${uuvUid}` in v.tracker_items.blue && has(await trk().innerText(), 'UUV attack'), jt(v.tracker_items));
  await line().locator('input').first().fill('b2').catch(() => {});
  await shot('item10_tracker_deployed');

  // ---------- item 8: a unit that fired is greyed out (Blue DDG-56 strikes, Red commits no intercepts)
  v = await view();
  const ddg = v.units['blue:DDG-56'], lrsW = ddg.weapons.find(w => w.kind === 'lrs' && w.left !== 0);
  r = await api('action', ['declare_lrs', { attacks: [{ shooter: 'blue:DDG-56', weapon: lrsW.key, target: 'red:T-55-102', shots: 1 }] }]);
  check(8, 'Blue declares an LRS with DDG-56', r.ok, jt(r));
  r = await as('red', 'commit_defense', { intercepts: [], returns: [] });
  check(8, 'Red commits and it resolves', r.ok, jt(r).slice(0, 300));
  await api('handoff', ['blue']); await reload();
  v = await view();
  check(8, 'view: DDG-56 fired_this_turn true, defended false; both teams see it', v.units['blue:DDG-56'].fired_this_turn === true && v.units['blue:DDG-56'].defended_this_turn === false
    && (await (async () => { await api('handoff', ['red']); const rv = await view(); await api('handoff', ['blue']); return rv.units['blue:DDG-56'].fired_this_turn; })()), '');
  await tab('Attack');
  const opt = await page.evaluate(() => [...document.querySelectorAll('.attack-line select option')].filter(o => o.textContent.includes('DDG-56')).map(o => ({ t: o.textContent, d: o.disabled })));
  check(8, 'the Attack picker shows DDG-56 disabled with "already fired this turn"', opt.length > 0 && opt.every(o => o.d && o.t.includes('already fired this turn')), jt(opt));
  await page.getByRole('button', { name: /^Units|Units/ }).first().click().catch(() => {});
  const spent = await page.evaluate(() => [...document.querySelectorAll('.card.spent')].map(e => e.innerText.replace(/\s+/g, ' ').slice(0, 160)));
  check(8, 'the unit card of DDG-56 is greyed (.card.spent) with "Fired this turn"', spent.some(t => t.includes('DDG-56') && t.includes('Fired this turn')), jt(spent));
  await shot('item8_fired_greyed');
  console.log('--- stage B done');

  // ================= Red's activation: satellites (items 4, 6, 8) then an aviation strike against the CAP (item 7)
  r = await as('blue', 'end_engagements', {}); check(0, 'Blue ends engagements', r.ok, jt(r));
  r = await as('blue', 'end_turn', {}); check(0, 'Blue ends its activation', r.ok, jt(r));
  v = await view();
  check(0, 'TF Red is acting', v.task_forces[v.active_tf].name === 'TF Red', v.active_tf);
  await api('handoff', ['red']); await reload();
  r = await api('action', ['use_card', { card: satUid, option: null }]);
  check(4, 'Red uses Space satellites (handed to Blue)', r.ok, jt(r).slice(0, 300));
  await api('handoff', ['blue']); await reload();
  let pp = await panelText();
  if (process.env.DUMP) console.log('PANEL2>>', pp.slice(0, 1800));
  const detSelect = page.locator('.panel select').first();
  const detOpts = await detSelect.evaluate(sel => [...sel.options].map(o => ({ t: o.textContent, d: o.disabled })));
  jtOpts = detOpts.map(o => o.t).join(' | ');
  check(4, 'responder list has DDGX-101 intercept and DDG-56 aegis', /DDGX-101: .*\bAEGIS|DDGX-101/i.test(jtOpts) && /DDG-56/.test(jtOpts), jtOpts);
  check(4, 'responder list is exactly: no response, Delta THAAD, DDGX-101 intercept, DDG-56 Aegis', detOpts.length === 4 && /THAAD/.test(detOpts[1].t) && /DDGX-101/.test(detOpts[2].t) && /Aegis/.test(detOpts[3].t) && !/ADA|close/i.test(jtOpts), jtOpts);
  const ids = await detSelect.evaluate(sel => [...sel.options].map(o => o.value));
  const unitsOffered = [...new Set(ids.filter(x => x).map(x => x.split('|')[0]))];
  v = await view();
  const allowedUnits = ['blue:DDGX-101', 'blue:DDG-56', 'blue:1:1 Delta'];
  check(4, 'offered units are limited to type 2 ships, AEGIS/BMD weapons', unitsOffered.every(u => allowedUnits.includes(u)), jt(unitsOffered));
  const deltaRows = ids.filter(x => x.startsWith('blue:1:1 Delta|'));
  check(4, 'the Delta is offered only through a BMD weapon (THAAD), never ada_long / ada_close', deltaRows.every(x => /thaad/i.test(x)) , jt(deltaRows));
  check(6, 'detection hint text updated', has(pp, 'Detection is free. If it succeeds, the intercept costs 1 supply.'), pp.slice(0, 600));
  check(4, 'the satellites-only hint is shown', has(pp, "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept this card."), pp.slice(0, 600));
  await shot('item4_responders');
  // respond with DDGX-101 (a type 2 ship) through the UI
  const dd = ids.find(x => x.startsWith('blue:DDGX-101|'));
  await detSelect.selectOption(dd);
  await page.getByRole('button', { name: /Commit|Respond|resolve/i }).last().click(); await settle(400);
  v = await view();
  check(8, 'DDGX-101 is marked defended this turn', v.units['blue:DDGX-101'].defended_this_turn === true, jt(v.units['blue:DDGX-101']).slice(0, 200));
  if (await btn('Continue', { exact: true }).count()) await click('Continue', { exact: true });
  await api('handoff', ['blue']); await reload();
  await page.locator('.tf-tabs button', { hasText: 'TF Blue' }).first().click(); await settle();
  const spent2 = await page.evaluate(() => [...document.querySelectorAll('.card.spent')].map(e => e.innerText.replace(/\s+/g, ' ').slice(0, 200)));
  check(8, 'the unit card of DDGX-101 is greyed with "Defended this turn"', (await page.evaluate(() => [...document.querySelectorAll('.card.spent')].map(e => e.innerText))).some(t => t.includes('DDGX-101') && t.includes('Defended this turn')), jt(spent2));
  await shot('item8_defended_greyed');
  // item 7: Red strikes with the H-6K; Blue's CAP appears among the intercept rows with its budget
  await api('handoff', ['red']); await reload();
  r = await api('action', ['use_card', { card: h6kUid, targets: [{ unit: 'blue:1 Alpha', shots: 4 }] }]);
  check(7, 'Red declares the aviation strike', r.ok, jt(r).slice(0, 300));
  await api('handoff', ['blue']); await reload();
  pp = await panelText();
  if (process.env.DUMP) console.log('PANEL3>>', pp.slice(0, 1800));
  const intSel = page.locator('.panel select').filter({ has: page.locator('option', { hasText: 'Combat air patrols' }) }).first();
  const intOpts = await intSel.evaluate(sel => [...sel.options].map(o => o.textContent));
  check(7, 'intercept rows offer the CAP with its 2-roll budget', intOpts.some(t => t.includes('Combat air patrols (≤12, 2 left this turn)')), jt(intOpts));
  check(7, 'the CAP row is not offered against a non-aviation strike (checked in Api tests); here DDGX-101 intercept is marked defended',
    intOpts.some(t => /DDGX-101.*already defended this turn/.test(t)) || !intOpts.some(t => t.startsWith('DDGX-101')), jt(intOpts));
  await shot('item7_cap_row');
  const capOpt = await intSel.evaluate(sel => [...sel.options].find(o => o.textContent.includes('Combat air patrols')).value);
  await intSel.selectOption(capOpt);
  await page.locator('.panel .form-line input[type=number]').last().fill('2');
  await page.getByRole('button', { name: /Commit/i }).last().click(); await settle(400);
  await api('handoff', ['blue']); v = await view();
  const cv = v.cards.find(c => c.uid === capUid);
  check(7, 'after 2 attempts the CAP has 0 rolls left and is revealed', cv && cv.intercept_rolls_left === 0 && cv.revealed === true, jt(cv));
  await api('handoff', ['red']); const rv = await view();
  check(7, "Red's view of the revealed CAP carries no owner-only keys", jt(rv.cards.find(c => c.uid === capUid) && Object.keys(rv.cards.find(c => c.uid === capUid)).filter(k => ['options_off', 'intercept_rolls_left', 'bought_turn', 'legacy_attach'].includes(k))) === '[]', jt(rv.cards.map(c => Object.keys(c))));
  console.log('--- stage C done');

  // ================= item 3: the tie banner uses the neutral style
  await page.reload(); await settle(400);
  await page.locator('.list-item', { hasText: 'E2E tie' }).getByRole('button', { name: 'Start' }).first().click(); await settle(400);
  v = await view();
  if (v.phase === 'buy') { for (const t of ['blue', 'red']) { await as(t, 'end_buy', {}); } }
  if ((await body()).includes('Make it alternate')) await click('Make it alternate');
  // zero every supply slot of both units as the umpire (the umpire view shows the supply that a player's view hides)
  await api('umpire_unlock', ['test1234']);
  v = await view();
  for (const u of Object.values(v.units)) for (const sl of Object.keys(u.supply || {})) await api('action', ['umpire', { what: 'unit', unit: u.id, field: sl, value: 0 }]);
  await api('umpire_lock');
  v = await view();
  console.log('tie game phase', v.phase, v.turn);
  for (let i = 0; i < 6 && !(await view()).winner; i++) {
    v = await view();
    const t = v.phase === 'order' ? null : v.task_forces[v.active_tf].team;
    if (v.phase === 'order') { await api('action', ['round_order', { order: [0, 1] }]); continue; }
    await as(t, 'end_engagements', {}); await as(t, 'end_turn', {});
  }
  v = await view();
  check(3, 'the game ends as a tie by supply', v.winner === 'tie' && v.win_reason === 'supply', jt([v.winner, v.win_reason, v.phase, v.turn]));
  await page.evaluate(async () => { GAME = await call('game'); renderGame(); }); await settle(300);
  const banner = page.locator('.gameover-banner');
  check(3, 'the banner has team-tie class and the neutral colours', await banner.count() === 1 && await banner.evaluate(e => e.classList.contains('team-tie') && /tie/.test(e.getAttribute('style') || '')), await banner.evaluate(e => e.outerHTML).catch(() => 'no banner'));
  const bt = await banner.innerText();
  check(3, 'banner text: "The game is a tie" + reason', has(bt, 'The game is a tie') && has(bt, 'Both teams are out of supply'), bt);
  const bg = await banner.evaluate(e => getComputedStyle(e).backgroundColor + ' / ' + getComputedStyle(e).borderTopColor);
  check(3, 'computed colours are the neutral grey, not blue/red', bg.includes('38, 40, 44') && bg.includes('156, 163, 175'), bg);
  await shot('item3_tie_banner');
  r = await api('action', ['move', { unit: 'blue:1 Alpha' }]);
  check(3, 'after the tie every action reads "The game is over: it is a tie"', !r.ok && r.error === 'The game is over: it is a tie', jt(r));
  await finish(browser);
})().catch(async e => { console.log('SCRIPT ERROR', e); process.exitCode = 1; process.exit(1); });

// print the summary and the console errors, close the browser
async function finish(browser) {
  const fails = results.filter(r => !r.ok);
  console.log(`\n${results.length - fails.length}/${results.length} checks passed`);
  console.log(errors.length ? 'JS ERRORS:\n' + errors.join('\n') : 'No JS console errors');
  await browser.close();
  process.exitCode = fails.length || errors.length ? 1 : 0;
}
