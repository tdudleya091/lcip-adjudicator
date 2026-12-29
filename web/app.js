'use strict';

// ------------------------------------------------------------------ bridge to Python
// Desktop window: pywebview injects window.pywebview.api (fires 'pywebviewready' when it is ready).
// Browser fallback: lcip/server.py sets window.LCIP_BROWSER and we POST /api/<method> on 127.0.0.1.
const desktop = !window.LCIP_BROWSER;
const bridgeReady = new Promise(resolve => {
  if (!desktop || (window.pywebview && window.pywebview.api)) return resolve();
  window.addEventListener('pywebviewready', resolve, { once: true });
});

async function call(name, ...args) {
  await bridgeReady;
  let res;
  if (desktop) {
    res = await window.pywebview.api[name](...args);
  } else {
    const r = await fetch('/api/' + name, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args),
    });
    res = await r.json();
  }
  if (!res.ok) throw new Error(res.error);
  return res.data;
}

// ------------------------------------------------------------------ DOM helpers
// h('div', {class: 'x', onclick: fn}, child, ...) builds elements; text is always inserted as text, never HTML.
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'value' || k === 'checked' || k === 'disabled') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  return el;
}

const app = document.getElementById('app');
let toastTimer;
function toast(msg, good = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = good ? 'good' : '';
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, good ? 2000 : 5000);
}

async function guard(fn) {
  try { return await fn(); } catch (e) { toast(e.message); }
}

// Grouped <select>: groups = [{label, items: [{value, text}]}]; empty groups are skipped.
function groupedSelect(groups) {
  const s = h('select');
  for (const g of groups) {
    if (!g.items.length) continue;
    s.append(h('optgroup', { label: g.label }, g.items.map(i => h('option', { value: i.value, disabled: !!i.disabled }, i.text))));  // a disabled item is greyed out (a unit that already fired or defended)
  }
  return s;
}

const num = (value, min = 0) => h('input', { type: 'number', min, value });
const left = w => (w.left === undefined ? 'hidden' : w.left === null ? '∞' : `${w.left} left`);  // no key = hidden from this viewer
const teamName = t => (t === 'blue' ? 'Blue' : t === 'tie' ? 'Nobody' : 'Red');  // 'tie' is a possible winner (out of supply): the neutral word
const signed = v => (v > 0 ? `+${v}` : String(v));  // influence shows an explicit + for positive values
const cpText = team => (GAME.command_points[team] == null ? '?' : GAME.command_points[team]);  // the other team's CP are hidden
// " (1 AP)" style suffix for buttons; empty when action points are off in this game.
const apNote = text => (GAME.ap_rules.mode === 'off' ? '' : ` (${text})`);

// ------------------------------------------------------------------ state
let CAT = null;          // unit catalog
let GAME = null;         // current game view from Python
let viewTF = 0;          // task force shown in the unit grid
let tab = 'attack';      // open action panel
let lastEvents = [];     // result of the last combat action
let lastViewer = null;   // the viewer lastEvents were produced for (cleared when the screen changes hands)
let UMPIRE = false;      // umpire mode: can edit any value in the running game
let FINAL_BOARD = false; // game over: true shows the normal board instead of the end screen
let RESULTS = null;      // {title, events}: the full-page result of a strike / assault, shown before the handoff
let REACTION = false;    // the gate is for a reaction card played out of turn ("Reaction card (Blue)")
let GATE_TEAM = null;    // set by "View as Blue/Red": the handoff gate then asks for that team instead of the screen team
let CARDS = null;        // card catalog: every card definition with its form description
let cardsView = null;    // 'blue' / 'red' while a "Blue cards" / "Red cards" tab is open; null shows the task force's units
// The buy step's shop view state per team: the category chip that is on (null = all) and whether the shop is open. Client memory only.
const SHOP_UI = { blue: { cat: null, open: true }, red: { cat: null, open: true } };
let lastTitle = 'Result';  // heading of the result list under the action panel ("Card result: B-2 bomber" after a card)

document.getElementById('nav-home').onclick = () => showHome();

// ------------------------------------------------------------------ umpire mode
const umpireBtn = document.getElementById('nav-umpire');

function paintUmpire() {
  umpireBtn.textContent = UMPIRE ? '🔓 Umpire mode ON (click to lock)' : '🔒 Umpire';
  umpireBtn.classList.toggle('on', UMPIRE);
}

function setUmpire(status) {
  UMPIRE = status.unlocked;
  paintUmpire();
  umpireBtn.dataset.pinSet = status.pin_set ? '1' : '';
  if (GAME) renderGame();
}

// A handoff locks umpire mode on the server; follow it so the button and the editing controls match.
function syncUmpire() {
  if (GAME && GAME.umpire !== UMPIRE) { UMPIRE = GAME.umpire; paintUmpire(); }
}

// Umpire mode changes what the server hides, so fetch the game again after locking or unlocking.
umpireBtn.onclick = () => guard(async () => {
  if (UMPIRE) {
    const status = await call('umpire_lock');
    if (GAME) GAME = await call('game');
    return setUmpire(status);
  }
  const pin = await pinDialog(umpireBtn.dataset.pinSet
    ? 'Enter the umpire PIN'
    : 'Set an umpire PIN (at least 4 characters). It is needed to change HP or edit the game directly.');
  if (pin != null) {
    const status = await call('umpire_unlock', pin);
    if (GAME) GAME = await call('game');
    setUmpire(status);
  }
});

// Small in-page password prompt (native prompt() can't mask input). Resolves to the PIN, or null on cancel.
function pinDialog(message) {
  return new Promise(resolve => {
    const input = h('input', { type: 'password', autocomplete: 'off' });
    const close = value => { overlay.remove(); resolve(value); };
    const overlay = h('div', { class: 'overlay' }, h('form', { class: 'panel dialog', onsubmit: e => { e.preventDefault(); close(input.value); } },
      h('p', null, message), input,
      h('div', { class: 'row' }, h('button', { class: 'primary', type: 'submit' }, 'Unlock'),
        h('button', { type: 'button', onclick: () => close(null) }, 'Cancel'))));
    document.body.append(overlay);
    input.focus();
  });
}

// Small yes/no dialog in the page. Resolves to true (Yes) or false (No).
function askDialog(message) {
  return new Promise(resolve => {
    const close = value => { overlay.remove(); resolve(value); };
    const overlay = h('div', { class: 'overlay' }, h('div', { class: 'panel dialog' },
      h('p', null, message),
      h('div', { class: 'row' }, h('button', { class: 'primary', onclick: () => close(true) }, 'Yes'),
        h('button', { onclick: () => close(false) }, 'No'))));
    document.body.append(overlay);
  });
}

const umpire = (what, extra) => act('umpire', { what, ...extra }, false);

// ------------------------------------------------------------------ home
async function showHome() {
  GAME = null;
  const [scenarios, games] = await Promise.all([call('list_scenarios'), call('list_games')]);
  app.replaceChildren(h('div', { class: 'home' },
    h('section', { class: 'panel' },
      h('h2', null, 'Situations'),
      scenarios.map(sc => h('div', { class: 'list-item' },
        h('div', null,
          h('div', null, h('strong', null, sc.name), sc.map ? h('span', { class: 'muted' }, ` · ${sc.map}`) : null),
          h('div', { class: 'muted' }, sc.task_forces.map(tf => `${tf.name} (${tf.units.length})`).join(' · '))),
        h('div', { class: 'row' },
          h('button', { class: 'primary', onclick: () => guard(async () => { await startGame(sc); }) }, 'Start'),
          h('button', { onclick: () => showEditor(sc) }, 'Edit')))),
      h('div', { class: 'row', style: 'margin-top:10px' },
        h('button', { onclick: () => showEditor(null) }, '+ New custom situation'))),
    h('section', { class: 'panel' },
      h('h2', null, 'Saved games'),
      games.length ? null : h('p', { class: 'muted' }, 'No games yet. Games save automatically after every action.'),
      games.map(g => h('div', { class: 'list-item' },
        h('div', null,
          h('strong', null, g.scenario),
          h('div', { class: 'muted' }, `Turn ${g.turn}` + (g.winner ? (g.winner === 'tie' ? ' · tie' : ` · ${teamName(g.winner)} won`) : '') + ` · saved ${g.saved.replace('T', ' ')}`)),
        h('div', { class: 'row' },
          h('button', { class: 'primary', onclick: () => guard(async () => { GAME = await call('load_game', g.id); enterGame(); }) }, 'Resume'),
          h('button', { class: 'danger', title: 'Delete', onclick: () => guard(async () => {
            if (confirm(`Delete saved game "${g.scenario}" (turn ${g.turn})?`)) { await call('delete_game', g.id); showHome(); }
          }) }, '🗑')))))));
}

// Starts a situation. When its action points are optional, the players choose on or off first.
async function startGame(sc) {
  const ap = sc.action_points;
  const options = {};
  if (ap && ap.optional) options.action_points = await askDialog(`Use action points this game? (${ap.per_turn} per team per turn)`);
  GAME = await call('new_game', sc.name, options);
  enterGame();
}

function enterGame() {
  FINAL_BOARD = false;  // a finished game opened from the home screen starts on its end screen, not on the last game's board toggle
  viewTF = GAME.active_tf;
  lastEvents = [];
  RESULTS = GATE_TEAM = null;
  cardsView = null;
  for (const t of ['blue', 'red']) Object.assign(SHOP_UI[t], { cat: null, open: true });  // a new or resumed game starts with every shop open and unfiltered
  syncUmpire();
  renderGame();
}

// ------------------------------------------------------------------ game screen
const U = id => GAME.units[id];
const activeTF = () => GAME.task_forces[GAME.active_tf];
const myUnits = () => activeTF().units.map(U).filter(u => u.alive);
const enemyTeam = () => (activeTF().team === 'blue' ? 'red' : 'blue');

// Joint fires (a live joint_fires modifier of the acting team): units of every own playable task force may act, grouped by task force.
const jointFiresLive = () => GAME.modifiers.some(m => m.kinds.includes('joint_fires') && m.team === activeTF().team
  && m.uses_left !== 0 && (m.until_turn == null || m.until_turn >= GAME.turn));
const actingTFs = () => (jointFiresLive() ? GAME.task_forces.filter(tf => tf.team === activeTF().team && tf.in_play) : [activeTF()]);
// The acting units as <select> groups: the acting task force, or every own task force under joint fires.
const actingGroups = (filter = () => true, text = u => u.name) => actingTFs().map(tf => ({
  label: tf.name, items: tf.units.map(U).filter(u => u.alive && filter(u)).map(u => ({ value: u.id, text: text(u) })) }));

// Living units of a team (in task forces that are in play), grouped by task force for a <select>.
function teamGroups(team, filter = () => true, text = u => `${u.name} (${u.hp}/${u.max_hp} HP)`) {
  return GAME.task_forces.filter(tf => tf.team === team && tf.in_play).map(tf => ({
    label: tf.name,
    items: tf.units.map(U).filter(u => u.alive && filter(u)).map(u => ({ value: u.id, text: text(u) })),
  }));
}

// Unit+weapon pairs of a kind (or any of a list of kinds), as "unitId|weaponKey" options.
function weaponGroups(team, kind, onlyActive) {
  const kinds = [].concat(kind);
  const tfs = onlyActive ? actingTFs() : GAME.task_forces.filter(tf => tf.team === team && tf.in_play);
  return tfs.map(tf => ({
    label: tf.name,
    items: tf.units.map(U).filter(u => u.alive).flatMap(u => u.weapons.filter(w => kinds.includes(w.kind))
      .map(w => {
        const spent = (w.kind === 'intercept' && u.defended_this_turn) ? 'already defended this turn'
          : ((w.kind === 'lrs' || w.kind === 'close') && u.fired_this_turn) ? 'already fired this turn' : null;  // V0.93: one attack and one defence per unit per turn
        return { value: `${u.id}|${w.key}`, text: `${u.name}: ${w.label} ≤${w.roll} (${left(w)})${spent ? ` · ${spent}` : ''}`, disabled: !!spent };
      })),
  }));
}

async function act(kind, payload, showResult = true, title = 'Result') {
  await guard(async () => {
    const pendKind = GAME.pending && GAME.pending.kind;  // what commit_defense is about to resolve
    const pendCard = GAME.pending && GAME.pending.card_name;
    const r = await call('action', kind, payload);
    GAME = r.game;
    GATE_TEAM = null;
    if (showResult) { lastEvents = r.events; lastTitle = title; lastViewer = GAME.viewer; }
    if (kind === 'commit_defense') {
      RESULTS = { title: pendKind === 'card' ? `Card result: ${pendCard}` : pendKind === 'close' ? 'Assault result' : pendKind === 'attack' ? 'Attack result' : 'Strike result', events: r.events };
    }
    if (kind === 'end_turn') viewTF = GAME.active_tf;
    renderGame();
  });
}

function renderGame() {
  // A result belongs to the viewer who produced it: when the screen passes to someone else (a handoff, or the
  // shared turn-order screen after a private buy step), drop it so it is never shown to the other team.
  if (GAME.viewer !== lastViewer) { lastEvents = []; lastViewer = GAME.viewer; }
  if (RESULTS) return app.replaceChildren(resultsScreen(RESULTS));  // everyone sees every roll, then the screen moves on
  if (!GAME.winner) FINAL_BOARD = false;
  if (GAME.winner && GAME.summary && !FINAL_BOARD) return app.replaceChildren(gameOverScreen(GAME.summary));  // every win reason
  const gateTeam = GATE_TEAM || GAME.screen_team;
  if (GAME.viewer === null && gateTeam) return app.replaceChildren(handoffScreen(gateTeam));  // nothing else is drawn
  const tf = activeTF();
  const ini = GAME.initiative;
  const ordering = GAME.phase === 'order' && !GAME.winner;
  const engaging = GAME.phase === 'engage';
  const waiting = !!GAME.pending;  // an engagement waits for the defender: nothing else may happen
  const buying = GAME.phase === 'buy' && !GAME.winner;  // the buy step of turns 1, 3 and 5
  if (!ordering) ORDER_DRAFT = null;
  const shown = GAME.task_forces[viewTF];
  app.replaceChildren(...[
    h('div', { class: 'game-head' },
      h('div', null, h('strong', null, GAME.scenario), GAME.map ? h('span', { class: 'muted' }, ` · ${GAME.map}`) : null),
      h('div', null, `Turn ${GAME.turn}`),
      ordering ? h('div', { class: 'active' }, `Choosing the turn order for turn ${GAME.turn}`)
        : buying ? h('div', { class: `active team-${GAME.buy_team}` }, `Turn ${GAME.turn}: ${teamName(GAME.buy_team)} is buying cards`)
        : h('div', { class: `active team-${tf.team}` }, `▶ ${tf.name} is acting`),
      // hide the AP chip while ordering or buying: its payer is stale there (stage 6, 4.1)
      GAME.ap_payer && !(ordering || buying) ? h('div', { class: 'chip', title: 'Action points left for the acting task force or team pool' },
        `AP ${GAME.ap_left}/${GAME.ap_rules.per_turn} · ${GAME.ap_payer}`) : null,
      h('div', { class: 'chip', title: 'Command points' }, `CP Blue ${cpText('blue')} · Red ${cpText('red')}`),
      h('div', { class: 'chip', title: 'Tactical network cubes (and the LRS / intercept penalty they cause)' },
        `Network Blue ${networkText('blue')} · Red ${networkText('red')}`),
      h('div', { class: 'chip', title: 'Influence meter' }, `Influence ${signed(GAME.influence)}`,
        h('span', { class: 'muted' }, ' (Blue wins +10 · Red wins −10)')),
      h('div', { class: 'chip', title: 'Every 3rd loss moves influence 1 toward the other side' },
        `Losses Blue ${GAME.losses.blue} · Red ${GAME.losses.red}`),
      ordering || buying ? null : h('div', { class: 'phase' }, engaging ? 'Phase 1: Engagements' : 'Phase 2: Resupply',
        engaging && !GAME.winner ? h('button', { disabled: waiting, onclick: () => act('end_engagements', {}), title: 'Locks combat and opens resupply for this turn' },
          'Engagements done → Resupply') : null),
      h('div', { class: 'initiative', title: 'Initiative track: positive favours Blue, negative favours Red' },
        'Initiative',
        h('button', { class: 'small', onclick: () => act('initiative', { delta: -1 }, false), disabled: !!GAME.winner || waiting || buying }, '−'),
        h('span', { class: 'value' }, ini.value),
        h('button', { class: 'small', onclick: () => act('initiative', { delta: 1 }, false), disabled: !!GAME.winner || waiting || buying }, '+'),
        h('span', { class: 'muted' }, `Blue wins ≥ ${ini.blue_wins_at} · Red wins ≤ ${ini.red_wins_at}`)),
      h('button', { onclick: () => guard(async () => { GAME = await call('undo'); RESULTS = GATE_TEAM = null; renderGame(); }),
        disabled: !GAME.can_undo, title: waiting ? 'Not while an engagement is waiting: use Cancel' : '' }, '↶ Undo'),
      ['blue', 'red'].map(t => h('button', { class: 'small', title: `Hand the screen over to look at ${teamName(t)}'s own supply`,
        onclick: () => viewAs(t) }, `View as ${teamName(t)}`)),
      ['blue', 'red'].map(t => reactionButton(t)),
      ordering || buying ? null : h('button', { class: 'primary', disabled: !!GAME.winner || waiting, title: 'Checks influence and initiative, then passes play to the next task force',
        onclick: () => act('end_turn', {}) }, 'End activation')),
    GAME.winner ? h('div', { class: `winner team-${GAME.winner}`, style: `background:var(--${GAME.winner}-bg)` },
      GAME.summary ? `${GAME.summary.banner}. ${GAME.summary.reason_text}.` : (GAME.winner === 'tie' ? 'The game is a tie. Game over.' : `${teamName(GAME.winner)} wins. Game over.`),
      h('button', { style: 'margin-left:12px', onclick: () => { FINAL_BOARD = false; renderGame(); } }, 'Show the end screen'),
      UMPIRE ? h('button', { style: 'margin-left:12px', onclick: () => umpire('reopen') }, 'Reopen game') : null) : null,
    pendingBanner(),
    UMPIRE ? umpireBar() : null,
    ordering ? orderPanel() : null,
    h('div', { class: 'tf-tabs' }, GAME.task_forces.map((t, i) => {
      const alive = t.units.filter(id => U(id).alive).length;
      return h('button', { class: `${t.team} ${i === viewTF && !cardsView ? 'on' : ''}`, onclick: () => { viewTF = i; cardsView = null; renderGame(); } },
        `${i === GAME.active_tf && !ordering && !buying ? '▶ ' : ''}${t.name} (${alive}/${t.units.length})${GAME.ap_rules.mode === 'per_tf' ? ` · AP ${t.ap}` : ''}${t.in_play ? '' : ' · not landed'}`);
    }), ['blue', 'red'].map(t => {
      const n = GAME.cards.filter(c => c.owner === t).length;
      const own = GAME.viewer === t || GAME.viewer === 'all';  // the other team's tab counts only what has been revealed
      return h('button', { class: `${t} cards-tab ${cardsView === t ? 'on' : ''}`, onclick: () => { cardsView = cardsView === t ? null : t; renderGame(); } },
        `${teamName(t)} cards (${n}${own ? '' : ' revealed'})`);
    })),
    cardsView ? null : landingBanner(shown, viewTF),
    h('div', { class: 'game' },
      cardsView ? cardGrid(cardsView) : h('div', { class: 'cards' }, shown.units.map(id => unitCard(U(id)))),
      h('div', { class: 'panel' }, actionPanel(), trackerPanel(), eventList(lastEvents, lastTitle), logView())),
  ].filter(Boolean));
}

// ------------------------------------------------------------------ submarine and ASW tracker (V0.93)
// Hand-entered map squares for a team's own subs and ASW / UUV / boat markers. It is shown only to its team (or the umpire);
// typing a position is not a game action (no undo entry, no log line) and survives Undo.
let TRACKER_OPEN = false;  // the panel is redrawn after every Set / Undo: remember whether it was open so it doesn't snap shut
async function trackAction(kind, payload) {
  await guard(async () => { const r = await call('action', kind, payload); GAME = r.game; renderGame(); });
}

function trackerPanel() {
  const teams = Object.keys(GAME.tracker || {});
  if (!teams.length || GAME.winner) return null;
  return h('details', { class: 'tracker', open: TRACKER_OPEN, ontoggle: e => { TRACKER_OPEN = e.target.open; } }, h('summary', null, 'Submarine and ASW tracker'),
    teams.map(team => {
      const items = (GAME.tracker_items || {})[team] || {}, hist = GAME.tracker[team] || {};
      const keys = Object.keys(items);
      return h('div', null,
        h('h3', null, `${teamName(team)} tracker`),
        keys.length ? keys.map(item => {
          const input = h('input', { type: 'text', size: 5, maxlength: 4, placeholder: 'C07' });
          const rows = hist[item] || [];
          const set = () => { trackAction('track', { item, pos: input.value, team }); };
          return h('div', { class: 'form-line' },
            h('strong', null, items[item]),
            h('span', { class: 'muted' }, rows.length ? `now ${rows[rows.length - 1].pos} · ${rows.map(r => `T${r.turn} ${r.pos}`).join(' → ')}` : 'no position yet'),
            input, h('button', { class: 'small', onclick: set }, 'Set'),
            h('button', { class: 'small', disabled: !rows.length, onclick: () => trackAction('track_undo', { item, team }) }, 'Undo'));
        }) : h('p', { class: 'muted' }, 'No submarines or markers to track.'));
    }));
}

// ------------------------------------------------------------------ game over
const ATTACK_KIND = { lrs: 'LRS', close: 'close assault', torpedo: 'torpedo', asw: 'ASW', card_strike: 'card strike', card_torpedo: 'card torpedo' };
const pct = v => (v == null ? '–' : `${(v * 100).toFixed(1)}%`);

// The end screen: the winner's banner, then what each side used, lost and the probability of kill of its attacks.
function gameOverScreen(sm) {
  const two = (render) => h('div', { class: 'side-by-side' }, ['blue', 'red'].map(t => h('div', { class: `side ${t}` }, h('h3', null, teamName(t)), render(t))));
  const cardRows = t => sm.cards[t].length ? h('ul', null, sm.cards[t].map(c =>
    h('li', null, `${c.name}: ${c.uses} use${c.uses === 1 ? '' : 's'}${c.turns.length ? ` (turn ${c.turns.join(', ')})` : ''} · ${c.status}`)))
    : h('p', { class: 'muted' }, 'No cards.');
  const combos = t => sm.combos[t].length ? h('p', null, sm.combos[t].join(' + ')) : h('p', { class: 'muted' }, 'No cards used.');
  const lossRows = Math.max(sm.losses.blue.length, sm.losses.red.length);
  const lossCell = (t, i) => { const l = sm.losses[t][i]; return l ? `${l.name} (${l.type_label}) · ${l.turn == null ? 'before this version' : `turn ${l.turn}`} · ${l.cause || '?'}` : ''; };
  const pkCols = row => ['blue', 'red'].flatMap(t => [row[t].attacks, pct(row[t].mean_pk), row[t].kills].map(v => h('td', null, String(v))));
  return h('div', { class: 'gameover' },
    h('div', { class: `gameover-banner team-${sm.winner}`, style: `background:var(--${sm.winner}-bg); border-color:var(--${sm.winner})` },  // a tie has its own neutral colours
      h('h1', null, sm.banner), h('p', null, sm.reason_text)),
    h('div', { class: 'gameover-buttons' },
      h('button', { onclick: () => { FINAL_BOARD = true; renderGame(); } }, 'Show the final board'),
      h('button', { disabled: !GAME.can_undo, onclick: () => guard(async () => { GAME = await call('undo'); RESULTS = GATE_TEAM = null; renderGame(); }) }, '↶ Undo'),
      UMPIRE ? h('button', { onclick: () => umpire('reopen') }, 'Reopen game') : null),
    h('h2', null, 'Cards used'), two(cardRows),
    h('h2', null, 'Submarine and ASW tracker'), h('p', { class: 'muted' }, 'Both sides\' hand-entered positions, revealed now that the game is over.'),
    two(t => { const hist = (sm.trackers || {})[t] || {}; const keys = Object.keys(hist).filter(k => hist[k].length);
      return keys.length ? h('ul', null, keys.map(k => h('li', null, `${k.replace(/^(unit|card):/, '')}: ${hist[k].map(r => `T${r.turn} ${r.pos}`).join(' → ')}`))) : h('p', { class: 'muted' }, 'No positions entered.'); }),
    h('h2', null, 'Combinations'), h('p', { class: 'muted' }, 'Every card each side used over the whole game, together.'), two(combos),
    h('h2', null, 'Losses'),
    sm.legacy_losses ? h('p', { class: 'muted' }, 'Attack records start with this version: earlier losses have no turn or cause.') : null,
    h('table', { class: 'side-by-side-table' },
      h('thead', null, h('tr', null, h('th', null, 'Blue'), h('th', null, 'Red'))),
      h('tbody', null, Array.from({ length: lossRows }, (_, i) => h('tr', null, h('td', null, lossCell('blue', i)), h('td', null, lossCell('red', i)))),
        h('tr', { class: 'total' }, h('td', null, `Total ${sm.loss_totals.blue}`), h('td', null, `Total ${sm.loss_totals.red}`)))),
    h('h2', null, 'Probability of kill per turn'),
    h('table', null,
      h('thead', null, h('tr', null, h('th', null, 'Turn'), ['Blue', 'Red'].flatMap(n => [`${n} attacks`, `${n} avg Pk`, `${n} kills`].map(x => h('th', null, x))))),
      h('tbody', null, sm.pk_by_turn.map(r => h('tr', null, h('td', null, String(r.turn)), pkCols(r))),
        h('tr', { class: 'total' }, h('td', null, 'All turns'), pkCols(sm.pk_all)))),
    h('details', null, h('summary', null, `Every attack (${sm.attacks.length})`),
      sm.attacks.length ? h('ul', { class: 'attack-list' }, sm.attacks.map(a => h('li', { class: a.team },
        `T${a.turn} · ${a.by.join(', ')} ${ATTACK_KIND[a.kind] || a.kind} → ${a.target_name} (${a.target_hp} HP): ${a.shots} shot${a.shots === 1 ? '' : 's'}`
        + `${a.intercepts ? `, pool ${a.intercepts} intercepts` : ''} · Pk ${pct(a.pk)} · ${a.killed ? 'destroyed' : 'survived'}`)))
        : h('p', { class: 'muted' }, 'No attacks were recorded.')));
}

// ------------------------------------------------------------------ handoff, results and pending engagements
const KIND = { lrs: 'long-range strike', close: 'close assault', attack: 'attack', card: 'card use', card_select: 'card selection' };
const KIND_SHORT = { lrs: 'strike', close: 'assault', attack: 'attack', card: 'card use', card_select: 'card selection' };
const article = word => (/^[aeiou]/i.test(word) ? 'an' : 'a');  // "an attack", "a close assault"

// Header button: the team may have a reaction card (mines, sensors, Signal management) to play out of turn. It depends only
// on the catalog, never on the hand, so pressing it tells the other team nothing.
function reactionButton(team) {
  const open = !GAME.winner && !GAME.pending && ['order', 'engage', 'resupply'].includes(GAME.phase);
  if (!open || GAME.viewer === team || !CARDS.cards.some(d => d.team === team)) return null;
  return h('button', { class: 'small', title: `Play a reaction card out of turn: ${teamName(team)} takes the screen, then hands it back`,
    onclick: () => viewAs(team, true) }, `Reaction card (${teamName(team)})`);
}

// "View as Blue": hide everything, then ask the Blue player to take the screen.
function viewAs(team, reaction = false) {
  guard(async () => { GAME = await call('handoff', null); syncUmpire(); GATE_TEAM = team; REACTION = reaction; renderGame(); });
}

// Hand the screen back to whoever should hold it now (the gate for the screen team appears).
function handBack() {
  guard(async () => { GAME = await call('handoff', null); syncUmpire(); GATE_TEAM = null; REACTION = false; renderGame(); });
}

// Full-page, opaque screen so the previous player's values are never visible to the next one.
function handoffScreen(team) {
  const pend = GAME.pending;
  const defending = pend && pend.defender === team;  // the defender is taking over from the attacker
  const buying = GAME.phase === 'buy' && !pend && GAME.buy_team === team;  // the buy step: a team picks its cards in private
  // The "reaction card" wording only applies while GATE_TEAM is set by the header button; act() and undo clear GATE_TEAM, so a stale REACTION flag can't relabel a later ordinary handoff.
  const selecting = pend && pend.kind === 'card_select';  // the owner returns to pick units after the roll: nothing to cancel
  return h('div', { class: `handoff ${team}` },
    h('h1', null, `Hand the screen to the ${teamName(team)} player${buying ? ': buy cards' : REACTION && GATE_TEAM === team && !pend ? ': reaction card' : selecting ? ': select units' : ''}`),
    defending && !selecting ? h('p', null, `${teamName(pend.attacker)} has declared ${article(KIND[pend.kind])} ${KIND[pend.kind]}.`) : null,
    h('button', { class: 'primary big', onclick: () => guard(async () => {
      GAME = await call('handoff', team);
      GATE_TEAM = null;
      syncUmpire();
      renderGame();
    }) }, `I am the ${teamName(team)} player: continue`),
    defending && !selecting ? h('button', { class: 'big', onclick: () => act('cancel_pending', {}) },
      `${teamName(pend.attacker)}: cancel the ${KIND_SHORT[pend.kind]}`) : null);
}

// Every roll of a resolved strike or assault, shown to both players before the screen goes back.
function resultsScreen(r) {
  return h('div', { class: 'results' },
    h('h1', null, r.title),
    h('div', { class: 'events' }, r.events.map(e => h('div', { class: `ev ${e.kind}` }, e.text))),
    h('button', { class: 'primary big', onclick: () => { RESULTS = null; renderGame(); } }, 'Continue'));
}

// "5 shots at 2 targets" for a list of per-target strike totals.
function strikeText(strikes) {
  const shots = strikes.reduce((n, i) => n + i.shots, 0);
  return `${shots} shot${shots === 1 ? '' : 's'} at ${strikes.length} target${strikes.length === 1 ? '' : 's'}`;
}

// "5 shots at 2 targets": what the attacker (or umpire) can say about their own waiting engagement.
function pendingSummary(pend) {
  const inc = pend.incoming;
  if (!inc) return '';
  if (pend.kind === 'card') {  // incoming is the per-target list (empty for a card that only has a detection profile)
    const shots = inc.reduce((n, i) => n + i.shots, 0);
    return `${pend.card_name}${shots ? `: ${shots} shot${shots === 1 ? '' : 's'} at ${inc.length} target${inc.length === 1 ? '' : 's'}` : ''}`;
  }
  if (pend.kind === 'lrs') return strikeText(inc);
  if (pend.kind === 'attack') {  // "5 shots at 2 targets + 2 assaults (4 shots)"
    const shots = inc.assaults.reduce((n, a) => n + a.shots, 0), k = inc.assaults.length;
    return [inc.strikes.length ? strikeText(inc.strikes) : null,
      k ? `${k} assault${k === 1 ? '' : 's'} (${shots} shot${shots === 1 ? '' : 's'})` : null].filter(Boolean).join(' + ');
  }
  return `${inc.shots} shot${inc.shots === 1 ? '' : 's'} at ${inc.name}`;
}

// The full declaration, for the umpire only: "DDG-56 5×LRS → T-54-573, …".
function pendingDetail(pend) {
  if (pend.kind === 'card') return `${pend.card_name}${pend.payload ? ' → ' + (pend.payload.targets.map(t => `${U(t.unit).name} ${t.shots}`).join(', ') || 'no targets') : ''}`;
  if (!pend.attacks && !pend.attackers) return '';
  const strikes = () => pend.attacks.map(a => {
    const w = U(a.shooter).weapons.find(x => x.key === a.weapon);
    return `${U(a.shooter).name} ${a.shots}×${w ? w.label : a.weapon} → ${U(a.target).name}`;
  }).join(', ');
  if (pend.kind === 'lrs') return strikes();
  if (pend.kind === 'attack') {
    return [pend.attacks.length ? strikes() : null, ...pend.assaults.map(a =>
      `${a.attackers.map(x => `${U(x.unit).name} ${x.shots}`).join(', ')} → ${U(a.target).name}`)].filter(Boolean).join('; ');
  }
  return `${pend.attackers.map(a => `${U(a.unit).name} ${a.shots}`).join(', ')} → ${U(pend.target).name}`;
}

function pendingBanner() {
  const pend = GAME.pending;
  if (!pend) return null;
  const sees = GAME.viewer === pend.attacker || GAME.viewer === 'all';  // the attacker and the umpire know the details
  if (pend.kind === 'card_select') {  // nothing to cancel: the roll is done. Only the owner and the umpire are told the card
    return h('div', { class: 'pending-banner' }, `⏳ ${teamName(pend.attacker)} is selecting units${pend.card_name ? ` for ${pend.card_name}` : ''}`);
  }
  return h('div', { class: 'pending-banner' },
    `⏳ ${teamName(pend.attacker)} ${KIND[pend.kind]} waiting for ${teamName(pend.defender)}`,
    sees ? h('span', { class: 'muted' }, ` · ${pendingSummary(pend)}`) : null,
    sees ? h('button', { onclick: () => act('cancel_pending', {}) }, 'Cancel engagement') : null);
}

// What the action panel shows while an engagement waits: the defense form for the defender, else a waiting note.
function pendingPanel() {
  const pend = GAME.pending;
  if (GAME.viewer === pend.defender || (pend.kind === 'card_select' && GAME.viewer === 'all')) return defensePanel();
  return h('div', null, h('h3', null, `Waiting for ${teamName(pend.defender)}`),
    h('p', { class: 'muted' }, `The ${KIND[pend.kind]} is declared. Nothing is spent until ${teamName(pend.defender)} commits.`),
    h('button', { class: 'primary', onclick: handBack }, `Hand the screen to ${teamName(pend.defender)}`));
}

// The defender's side: incoming totals only, then their own intercepts or return fire with their own supply.
function defensePanel() {
  const pend = GAME.pending, me = pend.defender;
  if (pend.kind === 'card') return cardDefensePanel(pend);
  if (pend.kind === 'card_select') return cardSelectPanel(pend);
  if (pend.kind === 'attack') return attackDefensePanel(pend);
  if (pend.kind === 'lrs') {
    const groups = interceptGroups(me);
    const has = groups.some(g => g.items.length);
    const intercepts = rowList(() => {
      const d = groupedSelect(groups), n = num(0, 0);
      return { el: h('span', { class: 'form-line', style: 'flex:1' }, d, n), read: () => readIntercept(d, n) };
    }, '+ add interceptor');
    return h('div', null,
      h('h3', null, `Incoming at ${teamName(me)}`),
      h('ul', { class: 'incoming' }, pend.incoming.map(i => {
        const t = U(i.target);
        return h('li', null, `${i.shots} incoming at ${i.name} (${t.hp}/${t.max_hp} HP)`);
      })),
      h('h3', null, `Intercept attempts (${teamName(me)})`),
      has ? intercepts.el : h('p', { class: 'muted' }, 'You have no intercept units left.'),
      h('p', { class: 'hint' }, 'Every attempt costs supply even if not needed. The best rating rolls first. You will not see hits or misses until it resolves.'),
      h('p', { class: 'hint' }, 'Reaction cards are played before the enemy declares or after it resolves.'),
      h('button', { class: 'primary', onclick: () => act('commit_defense', {
        intercepts: has ? intercepts.read().filter(i => i.unit || i.card) : [] }) }, 'Commit intercepts and resolve'));
  }
  const inc = pend.incoming, def = U(inc.target), w = def.weapons.find(x => x.kind === 'close');
  const shots = num(0, 0);
  const fixed = (CAT.types.find(t => t.id === def.type) || {}).fixed_return_fire;  // card-made special forces always return exactly this many
  return h('div', null,
    h('h3', null, `Assault on ${teamName(me)}`),
    h('p', null, `${inc.name} is assaulted by ${inc.attackers.map(a => a.name).join(', ')}: ${inc.shots} shot${inc.shots === 1 ? '' : 's'} incoming`),
    h('h3', null, 'Return shots'),
    fixed ? h('p', null, `${def.name} returns ${fixed} shots (fixed), at ≤${w.roll}.`)
      : w ? h('div', { class: 'form-line' }, shots, h('span', { class: 'muted' }, `${def.name} fires back at ≤${w.roll} (${left(w)})`))
      : h('p', { class: 'muted' }, `${def.name} cannot fire back (no close assault weapon).`),
    h('p', { class: 'hint' }, 'Every return shot costs supply even if the fight ends first. You will not see hits or misses until it resolves.'),
    h('button', { class: 'primary', onclick: () => act('commit_defense', { shots: fixed || (w ? shots.value : 0) }) }, 'Commit and resolve'));
}

// The defender's form for a combined attack: the strike list with intercept rows (when shots are incoming at all), then
// every assault with its own return-shots input. One button sends {intercepts, returns}.
function attackDefensePanel(pend) {
  const me = pend.defender, inc = pend.incoming;
  const groups = interceptGroups(me);
  const has = groups.some(g => g.items.length);
  const intercepts = rowList(() => {
    const d = groupedSelect(groups), n = num(0, 0);
    return { el: h('span', { class: 'form-line', style: 'flex:1' }, d, n), read: () => readIntercept(d, n) };
  }, '+ add interceptor');
  const fights = inc.assaults.map(a => {
    const def = U(a.target), w = def.weapons.find(x => x.kind === 'close');
    const fixed = (CAT.types.find(t => t.id === def.type) || {}).fixed_return_fire;
    const shots = num(0, 0);
    return { a, def, w, fixed, shots };
  });
  return h('div', null,
    inc.strikes.length ? h('div', null,
      h('h3', null, `Incoming strike at ${teamName(me)}`),
      h('ul', { class: 'incoming' }, inc.strikes.map(i => {
        const t = U(i.target);
        return h('li', null, `${i.shots} incoming at ${i.name} (${t.hp}/${t.max_hp} HP)`);
      })),
      h('h3', null, `Intercept attempts (${teamName(me)})`),
      has ? intercepts.el : h('p', { class: 'muted' }, 'You have no intercept units left.')) : null,
    fights.length ? h('h3', null, 'Incoming assaults') : null,
    fights.map(f => h('div', null,
      h('p', null, `${f.a.name} is assaulted by ${f.a.attackers.map(x => x.name).join(', ')}: ${f.a.shots} shot${f.a.shots === 1 ? '' : 's'} incoming`),
      f.fixed ? h('p', null, `${f.def.name} returns ${f.fixed} shots (fixed), at ≤${f.w.roll}.`)
        : f.w ? h('div', { class: 'form-line' }, f.shots, h('span', { class: 'muted' }, `${f.def.name} fires back at ≤${f.w.roll} (${left(f.w)})`))
        : h('p', { class: 'muted' }, `${f.def.name} cannot fire back (no close assault weapon).`))),
    h('p', { class: 'hint' }, 'Every attempt and return shot costs supply even if not needed. The strike resolves first, then each assault in order. You will not see hits or misses until it resolves.'),
    h('button', { class: 'primary', onclick: () => act('commit_defense', {
      intercepts: inc.strikes.length && has ? intercepts.read().filter(i => i.unit || i.card) : [],
      returns: fights.map(f => ({ target: f.a.target, shots: f.fixed || (f.w ? f.shots.value : 0) })) }) },
    'Commit intercepts and return fire, then resolve'));
}

// The intercept choices of a team: its units' intercept weapons, plus a "Cards" group with every own card that has armed
// intercept rolls (F-22 escorts). Card entries are "card|uid".
// attackerTags = the tags of the striking card (a CAP card may only intercept an aviation card strike); none for a unit strike.
function interceptGroups(team, attackerTags = null) {
  const groups = weaponGroups(team, 'intercept', false);
  const armed = GAME.cards.filter(c => c.owner === team && c.interceptor && c.interceptor.left > 0 && !GONE.includes(c.status) && c.nullified_until == null);
  const cap = c => cardDef(c.card).cap_intercept;
  const caps = GAME.cards.filter(c => c.owner === team && cap(c) && attackerTags && cap(c).vs_tags.some(t => attackerTags.includes(t))
    && (c.intercept_rolls_left || 0) > 0 && !GONE.includes(c.status) && c.nullified_until == null);  // V0.93: CAP, a per-turn budget of rolls
  const items = armed.map(c => ({ value: `card|${c.uid}`, text: `${cardDef(c.card).name} (≤${c.interceptor.roll}, ${c.interceptor.left} left)` }))
    .concat(caps.map(c => ({ value: `card|${c.uid}`, text: `${cardDef(c.card).name} (≤${cap(c).roll}, ${c.intercept_rolls_left} left this turn)` })));
  if (items.length) groups.push({ label: 'Cards', items });
  return groups;
}

// One intercept row as the server wants it: {unit, weapon, attempts} or, for a card, {card, attempts}.
function readIntercept(sel, n) {
  const [a, b] = sel.value.split('|');
  return a === 'card' ? { card: b, attempts: n.value } : { unit: a, weapon: b, attempts: n.value };
}

// The owner's follow-up after a roll that opened a selection: tick the enemy units the effect applies to (zero is fine).
function cardSelectPanel(pend) {
  const sel = pend.select, side = sel.team === 'enemy' ? (pend.defender === 'blue' ? 'red' : 'blue') : pend.defender;
  const cats = sel.categories;
  const groups = teamGroups(side, u => !cats || cats.includes(u.category)).filter(g => g.items.length);
  const boxes = [];
  return h('div', null,
    h('h3', null, `${pend.card_name}: select units`),
    h('p', null, `${pend.card_name} succeeded. Select the ${teamName(side)}${cats ? ' ' + cats.join('/') : ''} units it applies to (${sel.count == null ? 'any number' : `up to ${sel.count}`}).`),
    groups.length ? groups.map(g => h('div', null, h('strong', null, g.label), g.items.map(i => {
      const b = h('input', { type: 'checkbox', value: i.value });
      boxes.push(b);
      return h('label', { class: 'row' }, b, i.text);
    }))) : h('p', { class: 'muted' }, 'No matching units: apply with none selected.'),
    h('button', { class: 'primary', onclick: () => act('card_select', { units: boxes.filter(b => b.checked).map(b => b.value) }, true, `Card result: ${pend.card_name}`) }, 'Apply'));
}

// The reaction cards the viewer can play right now, each with its use form, then the hand-back button.
function reactionPanel() {
  const me = GAME.viewer;
  const mine = GAME.cards.filter(c => c.owner === me && cardDef(c.card).form.reaction && c.status === 'ready' && c.nullified_until == null
    && (!cardDef(c.card).attach || c.host));
  return h('div', null, h('h3', null, `Reaction cards (${teamName(me)})`),
    mine.length ? mine.map(c => cardTile(c, cardUseForm(c))) : h('p', { class: 'muted' }, 'No reaction cards ready.'));
}

// "2 (−4)": cube count with the rating penalty it causes, when there is one.
const networkText = team => {
  const pen = GAME.network_penalty[team];
  return `${GAME.network[team]}${pen ? ` (−${pen})` : ''}`;
};

// Umpire-only controls for the game as a whole; unit values are edited on the cards.
function umpireBar() {
  const numberEdit = (label, value, what, extra = {}) => h('label', { class: 'row' }, label,
    h('input', { type: 'number', value, onchange: e => umpire(what, { ...extra, value: e.target.value }) }));
  // Action point inputs: one per task force (per_tf) or one per team pool (team); none when AP are off.
  const apEdits = GAME.ap_rules.mode === 'per_tf'
    ? GAME.task_forces.map((t, i) => numberEdit(`AP ${t.name}`, t.ap, 'ap', { tf: i }))
    : GAME.ap_rules.mode === 'team'
      ? ['blue', 'red'].map(t => numberEdit(`AP ${teamName(t)} pool`, GAME.ap_pool[t], 'ap', { team: t }))
      : [];
  return h('div', { class: 'umpire-bar' },
    h('strong', null, 'Umpire'),
    numberEdit('Turn', GAME.turn, 'turn'),
    numberEdit('Initiative', GAME.initiative.value, 'initiative'),
    numberEdit('Influence', GAME.influence, 'influence'),
    numberEdit('CP Blue', GAME.command_points.blue, 'cp', { team: 'blue' }),
    numberEdit('CP Red', GAME.command_points.red, 'cp', { team: 'red' }),
    numberEdit('Cubes Blue', GAME.network.blue, 'network', { team: 'blue' }),
    numberEdit('Cubes Red', GAME.network.red, 'network', { team: 'red' }),
    apEdits,
    h('label', { class: 'row' }, 'Acting task force',
      h('select', { value: String(GAME.active_tf), onchange: e => { viewTF = Number(e.target.value); umpire('active_tf', { value: e.target.value }); } },
        GAME.task_forces.map((t, i) => h('option', { value: String(i) }, t.name)))),
    h('label', { class: 'row' }, 'Phase',
      h('select', { value: GAME.phase || 'engage', onchange: e => umpire('phase', { value: e.target.value }) },
        h('option', { value: 'buy' }, 'Buy cards'), h('option', { value: 'order' }, 'Choose turn order'),
        h('option', { value: 'engage' }, 'Engagements'), h('option', { value: 'resupply' }, 'Resupply'))),
    addCardBar(),
    h('span', { class: 'muted' }, 'HP and supply are editable on every card, including destroyed units.'),
    GAME.pending ? h('div', { class: 'umpire-pending' },
      `Pending: ${teamName(GAME.pending.attacker)} ${GAME.pending.kind === 'lrs' ? 'LRS' : KIND[GAME.pending.kind]}, ${pendingDetail(GAME.pending)}, waiting for ${teamName(GAME.pending.defender)} `,
      h('button', { onclick: () => act('cancel_pending', {}) }, 'Cancel engagement')) : null,
    h('span', { class: 'muted' }, 'Umpire mode shows hidden information. Handing the screen to a player locks it.'),
    GAME.phase === 'order' ? null : turnOrderEditor());
}

// ------------------------------------------------------------------ turn order
// At the start of every turn the players drag the task forces into order. Playing task forces
// must alternate Red/Blue until one team runs out (mirrors engine.check_alternation).
let ORDER_DRAFT = null;  // task force indexes in the order being arranged; kept across re-renders
let dragFrom = null;

function alternationError(indexes) {
  const teams = indexes.map(i => GAME.task_forces[i].team);
  for (let k = 1; k < teams.length; k++) {
    if (teams[k] === teams[k - 1] && teams.slice(k).some(t => t !== teams[k])) {
      return `Two ${teamName(teams[k])} task forces in a row while ${teamName(teams[k] === 'blue' ? 'red' : 'blue')} still has one to place.`;
    }
  }
  return null;
}

// Interleave the teams, keeping each team's own order, starting with whoever is first now.
function makeAlternate(indexes) {
  const first = GAME.task_forces[indexes[0]].team;
  const a = indexes.filter(i => GAME.task_forces[i].team === first);
  const b = indexes.filter(i => GAME.task_forces[i].team !== first);
  const out = [];
  while (a.length || b.length) {
    if (a.length) out.push(a.shift());
    if (b.length) out.push(b.shift());
  }
  return out;
}

function orderPanel() {
  const tfs = GAME.task_forces;
  const playing = tfs.map((_, i) => i).filter(i => tfs[i].playable);
  const sitting = tfs.map((_, i) => i).filter(i => !tfs[i].playable);
  if (!ORDER_DRAFT || ORDER_DRAFT.length !== playing.length || ORDER_DRAFT.some(i => !tfs[i].playable)) ORDER_DRAFT = playing;
  const draft = ORDER_DRAFT;
  const moveTo = (from, to) => {
    if (to < 0 || to >= draft.length || from === to) return;
    const [item] = draft.splice(from, 1);
    draft.splice(to, 0, item);
    renderGame();
  };
  const error = alternationError(draft);
  const chooser = GAME.chooser;
  const items = draft.map((i, pos) => {
    const t = tfs[i];
    const alive = t.units.filter(id => U(id).alive).length;
    const li = h('li', { class: `order-item ${t.team}`, draggable: 'true' },
      h('span', { class: 'grip', title: 'Drag to reorder' }, '⠿'),
      h('span', { class: 'pos' }, `${pos + 1}`),
      h('strong', null, t.name),
      h('span', { class: 'muted' }, `${teamName(t.team)} · ${alive} unit(s)`),
      h('span', { class: 'spacer' }),
      h('button', { class: 'small', title: 'Move up', disabled: pos === 0, onclick: () => moveTo(pos, pos - 1) }, '▲'),
      h('button', { class: 'small', title: 'Move down', disabled: pos === draft.length - 1, onclick: () => moveTo(pos, pos + 1) }, '▼'));
    li.addEventListener('dragstart', e => { dragFrom = pos; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(pos)); li.classList.add('dragging'); });
    li.addEventListener('dragend', () => li.classList.remove('dragging'));
    li.addEventListener('dragover', e => { e.preventDefault(); li.classList.add('drop-target'); });
    li.addEventListener('dragleave', () => li.classList.remove('drop-target'));
    li.addEventListener('drop', e => { e.preventDefault(); if (dragFrom != null) moveTo(dragFrom, pos); dragFrom = null; });
    return li;
  });
  return h('div', { class: 'panel order-panel' },
    h('h2', null, `Turn ${GAME.turn}: set the task force order`),
    h('p', null, chooser
      ? h('span', null, h('strong', { class: `team-${chooser}` }, teamName(chooser)),
          ' did not go last in the previous turn, so ', h('strong', { class: `team-${chooser}` }, teamName(chooser)),
          ' chooses which task force goes first.')
      : 'Players choose the order for the first turn.'),
    h('p', { class: 'hint' }, 'Drag task forces (or use ▲ ▼). Red and Blue must alternate; once one team has no task forces left, the other team\'s remaining ones go back to back.'),
    h('ol', { class: 'order-list' }, items),
    sitting.length ? h('p', { class: 'muted' }, 'Not playing this turn: ',
      sitting.map(i => `${tfs[i].name} (${tfs[i].in_play ? 'no units left' : 'not landed'})`).join(', ')) : null,
    h('div', { class: `order-status ${error ? 'bad' : 'good'}` }, error ? `✗ ${error}` : '✓ Red and Blue alternate'),
    h('div', { class: 'row' },
      error ? h('button', { onclick: () => { ORDER_DRAFT = makeAlternate(draft); renderGame(); } }, 'Make it alternate') : null,
      h('button', { class: 'primary', disabled: !!error, onclick: () => act('round_order', { order: [...draft, ...sitting] }) },
        `Start turn ${GAME.turn}`)));
}

// Umpire reorders task forces mid-game; the one with the turn keeps it.
function turnOrderEditor() {
  const tfs = GAME.task_forces;
  const move = (i, d) => {
    const order = tfs.map((_, k) => k);
    [order[i], order[i + d]] = [order[i + d], order[i]];
    viewTF = order.indexOf(viewTF);  // keep showing the same task force
    umpire('order', { value: order });
  };
  return h('div', { class: 'turn-order' }, h('span', null, 'Turn order:'),
    tfs.map((t, i) => h('span', { class: `order-chip ${t.team}` },
      h('button', { class: 'small', title: 'Earlier', disabled: i === 0, onclick: () => move(i, -1) }, '◀'),
      `${i + 1}. ${t.name}`,
      h('button', { class: 'small', title: 'Later', disabled: i === tfs.length - 1, onclick: () => move(i, 1) }, '▶'))));
}

function landingBanner(t, i) {
  if (t.in_play && !(UMPIRE && t.requires_landing)) return null;
  if (t.in_play) {
    return h('div', { class: 'landing' }, `${t.name} has landed.`,
      h('button', { onclick: () => umpire('landed', { tf: i, value: false }) }, 'Mark not landed'));
  }
  return h('div', { class: 'landing' },
    `${t.name} has not landed. Until it does, it skips its activation and its units cannot act, be targeted or be resupplied.`,
    UMPIRE ? h('button', { class: 'primary', onclick: () => umpire('landed', { tf: i, value: true }) }, `Mark ${t.name} landed`)
      : h('span', { class: 'muted' }, 'Only the umpire can mark it landed.'));
}

function unitCard(u) {
  // Players see supply and HP as values; supply changes through combat and the resupply menu.
  // The umpire gets −/+ on everything, including destroyed units.
  // Hidden supply has no value (the server removed it): show "?/cap" and no editing buttons.
  const edit = UMPIRE && !u.hidden;
  const value = (field, v, cap) => h('div', { class: 'val' },
    edit ? h('button', { class: 'small', disabled: v <= 0, onclick: () => umpire('unit', { unit: u.id, field, value: v - 1 }) }, '−') : null,
    `${v === undefined ? '?' : v}/${cap}`,
    edit ? h('button', { class: 'small', disabled: v >= cap, onclick: () => umpire('unit', { unit: u.id, field, value: v + 1 }) }, '+') : null);
  const cell = (label, body, empty) => h('div', { class: `stat${empty ? ' empty' : ''}` }, h('div', { class: 'label', title: label }, label), body);
  return h('div', { class: `card ${u.team}${u.alive ? '' : ' dead'}${u.alive && (u.fired_this_turn || u.defended_this_turn) ? ' spent' : ''}` },
    h('div', { class: 'name' }, u.name),
    h('div', { class: 'type' }, u.type_label + (u.asw ? ' · ASW' : '')),
    u.attached && u.attached.length ? h('div', { class: 'attached' }, 'Cards: ' + u.attached.map(a => a.name).join(', ')) : null,
    u.alive && (u.fired_this_turn || u.defended_this_turn) ? h('div', { class: 'spent-line' },
      [u.fired_this_turn ? 'Fired this turn' : null, u.defended_this_turn ? 'Defended this turn' : null].filter(Boolean).join(' · ')) : null,
    GAME.modifiers.filter(m => m.kinds.includes('block') && m.uses_left !== 0 && m.units && m.units.includes(u.id) && (m.until_turn == null || m.until_turn >= GAME.turn))
      .map(m => h('div', { class: 'blocked-line' }, m.blocks === 'intercept' ? `Can't intercept this turn (${m.label})` : `Can't act this turn (${m.label})`)),
    h('div', { class: 'stats' },
      cell('Health points', value('hp', u.hp, u.max_hp), u.hp === 0),
      u.supplies.map(s => cell(`Supply: ${s.label}`, value(s.key, s.value, s.cap), s.value === 0)),
      u.weapons.map(w => cell(`Roll: ${w.label}`, h('div', { class: 'val' }, `≤ ${w.roll}${w.base_roll !== w.roll ? ` (base ${w.base_roll})` : ''}`, h('span', { class: 'muted' }, w.left === undefined ? 'supply hidden' : left(w))))),
      u.detect != null ? cell('Detect (ASW finds on ≤)', h('div', { class: 'val' }, `≤ ${u.detect}`)) : null),
    u.alive ? h('ul', { class: 'msgs' }, u.messages.map(m => h('li', null, m))) : h('div', { class: 'dead-banner' }, 'UNIT DEAD'));
}

function eventList(events, title = 'Result') {
  if (!events.length) return null;
  return h('div', { class: 'events' }, h('h3', null, title), events.map(e => h('div', { class: `ev ${e.kind}` }, e.text)));
}

function logView() {
  return h('div', { class: 'log' }, h('h3', null, 'Game log'),
    GAME.log.slice().reverse().map(entry => h('details', null,
      h('summary', null, `T${entry.turn} · ${entry.tf}: ${entry.title}`),
      entry.events.map(e => h('div', { class: `ev ${e.kind}` }, e.text)))));
}

// ------------------------------------------------------------------ action panels
const TABS = [['attack', 'Attack'], ['sub', 'Subs / ASW'], ['move', 'Move'], ['cards', 'Cards']];

function actionPanel() {
  if (GAME.winner) return h('p', { class: 'muted' }, 'Game over. Use Undo if the last result was a mistake.');
  if (GAME.phase === 'order') {
    const peeking = GAME.viewer === 'blue' || GAME.viewer === 'red';  // a team took the screen for a reaction card
    return h('div', null, h('p', { class: 'muted' }, 'Set the turn order above to start the turn.'),
      peeking ? [reactionPanel(), h('button', { class: 'primary', onclick: handBack }, 'Hand back')] : null);
  }
  if (GAME.pending) return pendingPanel();  // replaces every other action until it resolves or is cancelled
  if (GAME.screen_team && GAME.viewer && GAME.viewer !== 'all' && GAME.viewer !== GAME.screen_team) {  // peeking at the other team
    return h('div', null, h('p', null, `Viewing as ${teamName(GAME.viewer)}.`), reactionPanel(),
      h('button', { class: 'primary', onclick: handBack }, `Hand back to ${teamName(GAME.screen_team)}`));
  }
  if (GAME.phase === 'buy') return buyPanel();
  if (GAME.phase === 'resupply') return supplyPanel();
  const panels = { attack: attackPanel, sub: subPanel, move: movePanel, cards: cardsPanel };
  return h('div', null,
    h('div', { class: 'tabs' }, TABS.map(([k, label]) =>
      h('button', { class: tab === k ? 'on' : '', onclick: () => { tab = k; lastEvents = []; renderGame(); } }, label))),
    panels[tab](),
    h('p', { class: 'hint' }, 'Resupply opens after "Engagements done".'));
}

// A list of form rows with "+ add" and per-row remove. makeRow() returns {el, read}.
function rowList(makeRow, addLabel) {
  const rows = [];
  const box = h('div');
  const add = () => {
    const r = makeRow();
    const line = h('div', { class: 'form-line' }, r.el, h('button', { class: 'small', title: 'Remove', onclick: () => {
      rows.splice(rows.indexOf(r), 1); line.remove();
    } }, '×'));
    rows.push(r);
    box.append(line);
  };
  add();
  return { el: h('div', null, box, h('button', { onclick: add }, addLabel)), read: () => rows.map(r => r.read()) };
}

// The Attack tab: long-range shots and close assaults declared together (shots default to 0; rows with 0 are dropped).
function attackPanel() {
  const foe = enemyTeam();
  const shooters = weaponGroups(activeTF().team, 'lrs', true);
  const hasLrs = shooters.some(g => g.items.length);
  const mine = actingGroups(u => u.weapons.some(w => w.kind === 'close'), u => {
    const w = u.weapons.find(x => x.kind === 'close');
    return `${u.name}: ≤${w.roll} (${left(w)})`;
  });
  const hasClose = mine.some(g => g.items.length > 0);
  if (!hasLrs && !hasClose) return h('p', { class: 'muted' }, 'No living unit in this task force can strike or assault.');
  const attacks = hasLrs ? rowList(() => {
    const s = groupedSelect(shooters), t = groupedSelect(teamGroups(foe)), n = num(0, 0);
    return {
      el: h('span', { class: 'form-line attack-line', style: 'flex:1' }, s, '→', t, n),
      read: () => { const [shooter, weapon] = s.value.split('|'); return { shooter, weapon, target: t.value, shots: n.value }; },
    };
  }, '+ add shot line') : null;
  const blocks = [];  // one block per assault: a target and its attacker rows
  const blockBox = h('div');
  const addBlock = () => {
    const attackers = rowList(() => {
      const s = groupedSelect(mine), n = num(0, 0);
      return { el: h('span', { class: 'form-line', style: 'flex:1' }, s, n), read: () => ({ unit: s.value, shots: n.value }) };
    }, '+ add attacker');
    const def = groupedSelect(teamGroups(foe));
    const block = { read: () => ({ target: def.value, attackers: attackers.read() }) };
    const el = h('div', { class: 'assault-block' },
      h('div', { class: 'form-line' }, h('strong', null, 'Assault on'), def,
        h('button', { class: 'small', title: 'Remove this assault', onclick: () => { blocks.splice(blocks.indexOf(block), 1); el.remove(); } }, '×')),
      attackers.el);
    blocks.push(block);
    blockBox.append(el);
  };
  if (hasClose) addBlock();
  return h('div', null,
    hasLrs ? h('div', null, h('h3', null, `Long-range strike (${teamName(activeTF().team)}): shooter → target, shots`), attacks.el) : null,
    hasClose ? h('div', null, h('h3', null, 'Close assaults'), blockBox, h('button', { onclick: addBlock }, '+ add assault')) : null,
    h('p', { class: 'hint' }, `Long-range shots resolve first, then each assault in order. ${teamName(foe)} sees only the incoming totals and chooses intercepts and return fire without seeing your shooters or supply. Every shot entered costs supply, even if the fight ends first.`),
    h('button', { class: 'primary', onclick: () => act('declare_attack', {
      attacks: attacks ? attacks.read() : [], assaults: blocks.map(b => b.read()) }, false) },
    `Declare attack → hand to ${teamName(foe)}${apNote('1 AP per firing unit + 1 per assault, charged when resolved')}`));
}

// Move tab: pick a unit of the acting task force; the engine charges the AP and the table moves the piece.
function movePanel() {
  const units = actingGroups();
  if (!units.some(g => g.items.length)) return h('p', { class: 'muted' }, 'No living unit in this task force.');
  const sel = groupedSelect(units);
  return h('div', null, h('h3', null, 'Move a unit'), h('div', { class: 'form-line' }, sel),
    h('p', { class: 'hint' }, 'The app only charges the action point. Move the unit on the physical map yourself.'),
    h('button', { class: 'primary', onclick: () => act('move', { unit: sel.value }) }, `Move a unit${apNote('1 AP')}`));
}

function subPanel() {
  const foe = enemyTeam();
  const hunters = actingGroups(u => u.asw);
  const enemySubs = teamGroups(foe, u => u.category === 'sub', u => `${u.name} (detect ≤${u.detect})`);
  const subs = actingGroups(u => u.category === 'sub', u => `${u.name}${u.supply ? ` (${u.supply.s1} supply)` : ''}`);
  const ships = teamGroups(foe, u => u.category === 'ship', u => `${u.name}${u.asw ? ' · ASW' : ''} (${u.hp}/${u.max_hp} HP)`);
  const has = g => g.some(x => x.items.length);

  let asw = h('p', { class: 'muted' }, 'Needs an ASW-capable unit here and a living enemy submarine.');
  if (has(hunters) && has(enemySubs)) {
    const hs = groupedSelect(hunters), ss = groupedSelect(enemySubs);
    asw = h('div', null, h('div', { class: 'form-line' }, hs, '→', ss),
      h('button', { class: 'primary', onclick: () => act('asw', { hunter: hs.value, sub: ss.value }) }, `ASW attack${apNote('1 AP')}`));
  }
  let torp = h('p', { class: 'muted' }, 'Needs a submarine here and a living enemy ship.');
  if (has(subs) && has(ships)) {
    const ss = groupedSelect(subs), ts = groupedSelect(ships), dist = num(1, 0);
    torp = h('div', null, h('div', { class: 'form-line' }, ss, '→', ts),
      h('div', { class: 'form-line' }, 'Distance (hexes)', dist),
      h('button', { class: 'primary', onclick: () => act('torpedo', { sub: ss.value, target: ts.value, distance: dist.value }) }, `Fire torpedo${apNote('1 AP')}`));
  }
  return h('div', null,
    h('h3', null, 'ASW hunt'), asw,
    h('p', { class: 'hint' }, 'Detect roll ≤ sub\'s detect rating, then ASW roll ≤ 10 sinks it.'),
    h('h3', null, 'Torpedo (range ≤ 2)'), torp,
    h('p', { class: 'hint' }, 'ASW-capable targets get an ASW check first. Submarine long-range strikes are in the Long-range strike tab.'));
}

// Resupply phase: draw down a supply unit of the active task force to refill any unit on the team.
function supplyPanel() {
  const head = h('h3', null, `Resupply phase: ${activeTF().name}`);
  const sources = myUnits().filter(u => u.category === 'logistics' && u.supply && u.supply.s1 > 0);
  if (!sources.length) return h('div', null, head, h('p', { class: 'muted' }, 'No supply unit with supply left in this task force. End the activation when ready.'));
  const needy = teamGroups(activeTF().team, u => u.supplies.some(s => s.value < s.cap), u => u.name);
  if (!needy.some(g => g.items.length)) return h('div', null, head, h('p', { class: 'muted' }, 'Every unit on your team is fully supplied.'));

  const from = groupedSelect([{ label: activeTF().name, items: sources.map(u => ({ value: u.id, text: `${u.name}${u.supply ? ` (${u.supply.s1} supply)` : ''}` })) }]);
  const to = groupedSelect(needy);
  const slot = h('select');
  const amount = h('select', { size: 1 });
  const fillAmounts = () => {
    const s = U(to.value).supplies.find(x => x.key === slot.value);
    const max = Math.min(U(from.value).supply.s1, s.cap - s.value);
    amount.replaceChildren(...Array.from({ length: max }, (_, k) => h('option', { value: String(k + 1) }, `${k + 1}`)));
    amount.value = String(max);  // default: fill it up as far as possible
    submit.disabled = to.value === from.value || max < 1;
  };
  const fillSlots = () => {
    const short = U(to.value).supplies.filter(s => s.value < s.cap);
    slot.replaceChildren(...short.map(s => h('option', { value: s.key }, `${s.label} ${s.value}/${s.cap}`)));
    fillAmounts();
  };
  const submit = h('button', { class: 'primary', onclick: () => act('resupply', {
    from: from.value, to: to.value, slot: slot.value, amount: amount.value }) }, `Resupply${apNote('1 AP')}`);
  from.onchange = fillAmounts;
  to.onchange = fillSlots;
  slot.onchange = fillAmounts;
  fillSlots();
  return h('div', null, head,
    h('div', { class: 'form-line' }, 'From', from),
    h('div', { class: 'form-line' }, 'To', to),
    h('div', { class: 'form-line' }, slot, 'Amount', amount),
    h('p', { class: 'hint' }, 'Draws from the supply unit, one point per roll. Any unit on your team can be refilled, up to its starting supply. Repeat for more units, then End activation.'),
    submit);
}

// ------------------------------------------------------------------ cards
const CARD_CATS = ['purple', 'red', 'blue', 'green', 'yellow'];
const GONE = ['spent', 'destroyed', 'discarded'];  // statuses of a card that can't be used any more
const STATUS_TEXT = { ready: 'Ready', used: 'Used this turn', spent: 'Spent', destroyed: 'Destroyed', discarded: 'Discarded' };
const cardDef = id => CARDS.cards.find(c => c.id === id)
  || { id, name: id, category: 'blue', cost: 0, tags: [], text: '', hp: 1, uses: null, kind: '', attach: null, form: { needs: {} } };

// "Ready" / "Used this turn" / "Spent" / "Destroyed", plus "Nullified until T3" or "Nullified" when it applies.
function cardBadges(c) {
  const out = [h('span', { class: `badge st-${c.status}` }, STATUS_TEXT[c.status] || c.status)];
  if (c.nullified_until === 'permanent') out.push(h('span', { class: 'badge st-nullified' }, 'Nullified'));
  else if (c.nullified_until != null) out.push(h('span', { class: 'badge st-nullified' }, `Nullified until T${c.nullified_until + 1}`));
  if (c.deployed && !['destroyed', 'discarded'].includes(c.status)) out.push(h('span', { class: 'badge st-deployed' }, 'Deployed'));
  if (c.interceptor && c.interceptor.left > 0) out.push(h('span', { class: 'badge st-armed' }, `${c.interceptor.left} intercepts at ≤${c.interceptor.roll} this turn`));
  if (GAME.modifiers.some(m => m.source === c.uid && m.kinds.includes('shield') && m.uses_left !== 0)) out.push(h('span', { class: 'badge st-armed' }, 'Shield armed'));
  return out;
}

// The face every card shares: category stripe, name, cost, kind and tags, rules text.
function cardFace(d, ...extra) {
  const kind = [d.kind, d.uses ? d.uses.replace('_', ' ') : null, d.tags.length ? d.tags.join(', ') : null].filter(Boolean).join(' · ');
  return h('div', { class: `card-tile cat-${d.category}` },
    h('div', { class: 'name' }, d.name, h('span', { class: 'cost' }, `${d.cost} CP`)),
    h('div', { class: 'type' }, kind),
    h('div', { class: 'ctext' }, d.text),
    ...extra);
}

// A card in play: the face plus HP, charges, the unit it is on, and status badges.
function cardTile(c, ...extra) {
  const d = cardDef(c.card);
  const tile = cardFace(d,
    h('div', { class: 'cmeta' }, `HP ${c.hp}/${d.hp}`, c.charges != null ? ` · ${c.charges} charge${c.charges === 1 ? '' : 's'} left` : '',
      c.host && U(c.host) ? ` · on ${U(c.host).name}` : ''),
    h('div', { class: 'badges' }, cardBadges(c),
      c.revealed ? null : h('span', { class: 'badge st-hidden', title: 'The other team cannot see this card yet' }, 'Hidden')),
    ...extra);
  if (GONE.includes(c.status)) tile.classList.add('dead');
  return tile;
}

// Units that may carry a card: its attach categories, types and needed weapon (e.g. Aegis).
function attachGroups(d, team) {
  const a = d.attach;
  return teamGroups(team, u => a.categories.includes(u.category) && (!a.types || a.types.includes(u.type))
    && (!a.needs_weapon || u.weapons.some(w => w.key === a.needs_weapon)));
}

// "Attach to…" picker for a card in the hand: during its owner's buy step (any unit) or activation (the acting task force).
function attachPicker(c) {
  const d = cardDef(c.card);
  if (!d.attach || c.host || c.status !== 'ready') return null;
  const mine = GAME.viewer === c.owner || GAME.viewer === 'all';
  const buying = GAME.phase === 'buy' && GAME.buy_team === c.owner;
  const acting = GAME.phase === 'engage' && !GAME.pending && activeTF().team === c.owner;
  if (c.bought_turn != null && !c.legacy_attach && !(buying && c.bought_turn === GAME.turn)) return null;  // V0.93: a bought card attaches in its own buy step only
  if (!mine || !(buying || acting)) return null;
  let groups = attachGroups(d, c.owner);
  if (!buying) groups = groups.filter(g => g.label === activeTF().name);
  if (!groups.some(g => g.items.length)) return h('div', { class: 'muted' }, 'No unit can carry this card.');
  const sel = groupedSelect(groups);
  return h('div', { class: 'form-line' }, h('span', null, 'Attach to…'), sel,
    h('button', { class: 'small', onclick: () => act('attach_card', { card: c.uid, unit: sel.value }) }, 'Attach'));
}

// "Remove from cart" for a card bought in this buy step (an attached one is detached; the full cost comes back).
function removeButton(c, team) {
  if (c.bought_turn == null || c.bought_turn !== GAME.turn || !(GAME.viewer === team || GAME.viewer === 'all')) return null;
  return h('button', { class: 'small', title: 'Take this card back out of the cart and get its CP back', onclick: () => act('unbuy_card', { card: c.uid, team }, false) }, 'Remove from cart');
}

// The buy step: a collapsible shop with coloured category chips, the hand (each card with its Attach picker), and Done buying.
function buyPanel() {
  const team = GAME.buy_team;
  const cp = GAME.command_points[team];
  const ui = SHOP_UI[team];                      // chip and open/closed state are kept apart for Blue and Red
  // V0.93: the shop lists only held cards and cards the team can afford; shop_hidden counts the rest
  const teamCards = CARDS.cards.filter(d => d.team === team && (!GAME.shop || d.id in GAME.shop));
  const shop = teamCards.filter(d => ui.cat == null || d.category === ui.cat);
  const hidden = GAME.shop_hidden || 0;
  const hand = GAME.cards.filter(c => c.owner === team && !GONE.includes(c.status));
  const redHasCards = CARDS.cards.some(d => d.team === 'red');
  const loose = hand.filter(c => cardDef(c.card).attach && !c.host && c.status === 'ready' && c.bought_turn === GAME.turn).map(c => cardDef(c.card).name);  // bought now, still unattached
  const chip = (k, label, n) => h('button', {
    class: `small chip-btn ${k ? 'cat-' + k : ''} ${(ui.cat || null) === k ? 'on' : ''}`,
    // clicking the active chip again, or "All", shows every category
    onclick: () => { ui.cat = ui.cat === k ? null : k; renderGame(); } }, `${label} (${n})`);
  const nextHint = team === 'blue' && redHasCards ? 'When you click Done, the screen passes to Red, who buys in private.'
    : 'When you click Done, the turn order is chosen.';
  return h('div', null,
    h('h3', null, `${teamName(team)} is buying cards · ${cp == null ? '?' : cp} CP`),
    h('p', { class: 'hint' }, 'Cards are bought only at the start of the game and of turns 3 and 5. The other team never sees what you buy; a card is shown to them only once it is played. ' + nextHint),
    h('div', { class: 'row' },
      h('button', { class: 'small', onclick: () => { ui.open = !ui.open; renderGame(); } }, ui.open ? 'Shop ▾' : `Shop ▸ (${teamCards.length} cards)`),
      hidden ? h('span', { class: 'muted' }, `${hidden} more card${hidden === 1 ? '' : 's'} cost more than your ${cp} CP and ${hidden === 1 ? 'is' : 'are'} hidden`) : null),
    ui.open ? h('div', { class: 'chips' }, h('button', { class: `small chip-btn ${ui.cat == null ? 'on' : ''}`, onclick: () => { ui.cat = null; renderGame(); } }, `All (${teamCards.length})`),
      CARD_CATS.filter(k => teamCards.some(d => d.category === k)).map(k => chip(k, k[0].toUpperCase() + k.slice(1), teamCards.filter(d => d.category === k).length))) : null,
    ui.open ? h('div', { class: 'shop' }, shop.map(d => {
      const held = GAME.shop ? GAME.shop[d.id] : null;  // where the team's copy is, or null when it holds none
      const poor = cp != null && d.cost > cp;
      return cardFace(d,
        held ? h('button', { class: 'small', disabled: true }, 'Held') : h('button', { class: 'primary small', disabled: cp == null || poor,
          title: poor ? `Needs ${d.cost} CP` : '', onclick: () => act('buy_card', { card: d.id, team }) }, `Buy (${d.cost} CP)`),
        held ? h('div', { class: 'muted' }, `You hold this card (${held}). Buy it again once it is used up, destroyed or discarded.`) : null,
        !held && poor ? h('div', { class: 'muted' }, `Needs ${d.cost} CP (you have ${cp})`) : null);
    })) : null,
    h('h3', null, 'Hand'),
    hand.length ? h('div', { class: 'shop' }, hand.map(c => cardTile(c, attachPicker(c), removeButton(c, team), UMPIRE ? umpireCardControls(c) : null)))
      : h('p', { class: 'muted' }, 'No cards yet.'),
    loose.length ? h('p', { class: 'hint' }, `Attach ${loose.join(', ')} to a unit before you finish buying (or remove it from the cart).`) : null,
    h('button', { class: 'primary', disabled: loose.length > 0, title: loose.length ? `Attach ${loose.join(', ')} to a unit before you finish buying` : '', onclick: () => act('end_buy', {}, false) },
      team === 'blue' && redHasCards ? 'Done buying: hand the screen to Red' : 'Done buying'));
}

// "Blue cards" / "Red cards" tab: a grid of the cards this viewer may see.
function cardGrid(team) {
  const mine = GAME.cards.filter(c => c.owner === team);
  const own = GAME.viewer === team || GAME.viewer === 'all';
  return h('div', null,
    h('h2', null, `${teamName(team)} cards`),
    own ? null : h('p', { class: 'muted' }, `${teamName(team)} cards appear here once they are played.`),
    mine.length ? h('div', { class: 'cards' }, mine.map(c => cardTile(c, attachPicker(c), UMPIRE ? umpireCardControls(c) : null)))
      : h('p', { class: 'muted' }, 'No cards to show.'));
}

// Umpire: card HP −/+, status, nullify and Remove under a card tile.
function umpireCardControls(c) {
  const edit = (what, value) => umpire(what, { card: c.uid, value });
  const nullValue = c.nullified_until == null ? 'none' : c.nullified_until === 'permanent' ? 'permanent' : String(GAME.turn);
  return h('div', { class: 'umpire-card' },
    h('button', { class: 'small', disabled: c.hp <= 0, onclick: () => edit('card_hp', c.hp - 1) }, '−'), `HP ${c.hp}`,
    h('button', { class: 'small', onclick: () => edit('card_hp', c.hp + 1) }, '+'),
    h('select', { value: c.status, title: 'Status', onchange: e => edit('card_status', e.target.value) },
      Object.keys(STATUS_TEXT).map(k => h('option', { value: k }, k))),
    h('select', { value: nullValue, title: 'Nullify', onchange: e => edit('card_nullify', e.target.value === 'none' ? null : e.target.value) },
      h('option', { value: 'none' }, 'not nullified'), h('option', { value: String(GAME.turn) }, 'nullified this turn'),
      h('option', { value: 'permanent' }, 'nullified for good')),
    h('button', { class: 'small danger', onclick: () => edit('card_remove', null) }, 'Remove'));
}

// Umpire bar: add a card of either team (no CP), to a hand or straight onto a unit.
function addCardBar() {
  const team = h('select', null, h('option', { value: 'blue' }, 'Blue'), h('option', { value: 'red' }, 'Red'));
  const card = h('select', null, CARDS.cards.map(d => h('option', { value: d.id }, d.name)));
  const host = h('select', null, h('option', { value: '' }, '(in the hand)'),
    Object.values(GAME.units).map(u => h('option', { value: u.id }, `${teamName(u.team)}: ${u.name}`)));
  return h('span', { class: 'row' }, 'Add card', team, card, host,
    h('button', { class: 'small', onclick: () => umpire('card_add', { team: team.value, card: card.value, host: host.value || null }) }, 'Add'));
}

// The Cards action tab: every usable card of the acting team, each with the inputs its form_spec asks for.
function cardsPanel() {
  const team = activeTF().team;
  const mine = GAME.cards.filter(c => c.owner === team && !GONE.includes(c.status)  // usable cards, and attach-only cards still in the hand
    && (cardDef(c.card).uses || (cardDef(c.card).attach && !c.host)));
  if (!mine.length) return h('p', { class: 'muted' }, `${teamName(team)} has no usable cards. Cards are bought at the start of the game and of turns 3 and 5.`);
  return h('div', null, mine.map(c => cardTile(c, cardUseForm(c))),
    h('p', { class: 'hint' }, 'A card with a strike or a detection profile is handed to the other team first; any other card resolves at once.'));
}

// The inputs one card needs, built from its form_spec. Changing the option radio rebuilds the form.
function cardUseForm(c) {
  const d = cardDef(c.card), f = d.form;
  const team = c.owner, foe = team === 'blue' ? 'red' : 'blue';
  if (d.attach && !c.host) return attachPicker(c) || h('p', { class: 'muted' }, c.bought_turn != null && !c.legacy_attach
    ? `${d.name} can only be attached in the buy step it was bought in` : 'Attach it to a unit first.');
  if (c.status !== 'ready') return h('p', { class: 'muted' }, c.status === 'used' ? 'Already used this turn.' : `This card is ${c.status}.`);
  if (c.nullified_until != null) return h('p', { class: 'muted' }, 'This card is nullified.');
  const box = h('div', { class: 'card-form' });
  const off = c.options_off || [];  // V0.93: options with no revealed enemy aviation card to nullify
  let option = f.options ? Math.max(0, f.options.findIndex((o, i) => !off.includes(i))) : null, confirmed = false;
  const build = () => {
    const readers = [];  // each adds its part to the payload when the button is pressed
    const need = { ...f.needs, ...(option != null ? f.options[option].needs : {}) };
    const parts = [];
    let blocked = null;  // a reason the card can't be used right now (the button is then disabled)
    if (f.options) {
      parts.push(h('div', null, f.options.map((o, i) => h('label', { class: 'row' },
        h('input', { type: 'radio', name: `opt-${c.uid}`, checked: i === option, disabled: off.includes(i), onchange: () => { option = i; build(); } }), o.label,
        off.includes(i) ? h('span', { class: 'muted' }, ' · No revealed enemy aviation card to nullify') : null))));
      readers.push(p => { p.option = option; });
    }
    if (f.confirm) {
      parts.push(h('label', { class: 'row' }, h('input', { type: 'checkbox', checked: confirmed, onchange: e => { confirmed = e.target.checked; } }), f.confirm));
      readers.push(p => { p.confirm = confirmed; });
    }
    if (f.check != null) parts.push(h('p', { class: 'hint' }, `Roll ≤${f.check} to succeed (a natural 1 always does).`));
    if (f.select && f.select.when === 'after') {  // picked in a follow-up step, once the dice have rolled
      parts.push(h('p', { class: 'hint' }, 'You will select the units after the roll.'));
    } else if (f.select) {  // the units a hex effect or modifier applies to
      const side = f.select.team === 'enemy' ? foe : team;
      const cats = f.select.categories;
      const groups = teamGroups(side, u => !cats || cats.includes(u.category));
      const sels = Array.from({ length: f.select.count }, () => groupedSelect(groups));
      const all = groups.flatMap(g => g.items.map(i => i.value));
      sels.forEach((sel, k) => { if (all.length) sel.value = all[Math.min(k, all.length - 1)]; });  // start on different units
      parts.push(h('div', null, h('h3', null, `Select ${f.select.count} ${f.select.team} unit${f.select.count === 1 ? '' : 's'}`),
        sels.map(sel => h('div', { class: 'form-line' }, sel))));
      readers.push(p => { p.units = sels.map(sel => sel.value); });
    }
    if (need.strike) {  // target rows that must add up to the card's shots
      const cats = need.strike.categories;
      const groups = teamGroups(foe, u => !cats || cats.includes(u.category));
      const rows = rowList(() => {
        const t = groupedSelect(groups), n = num(1, 1);
        return { el: h('span', { class: 'form-line', style: 'flex:1' }, t, n), read: () => ({ unit: t.value, shots: n.value }) };
      }, '+ add target');
      parts.push(h('div', null, h('h3', null, need.strike.from_charges ? `Assign 1 to ${c.charges} shots` : `Assign exactly ${need.strike.shots} shots`), rows.el));
      readers.push(p => { p.targets = rows.read(); });
    }
    if (need.nullify) {  // the revealed enemy cards this could hit; with none revealed the app picks one at random
      const n = need.nullify;
      const cands = GAME.cards.filter(x => x.owner === foe && x.revealed && (!GONE.includes(x.status) || (x.status === 'spent' && x.deployed)) && x.nullified_until !== 'permanent'
        && (!n.tags.length || cardDef(x.card).tags.some(t => n.tags.includes(t))) && !cardDef(x.card).tags.some(t => n.exclude_tags.includes(t))
        && (n.attached == null || (x.host != null) === n.attached));
      const order = [];  // the checkboxes in the order they were clicked: that is the priority list
      const boxes = cands.map(x => h('input', { type: 'checkbox', value: x.uid, onchange: e => {
        const i = order.indexOf(x.uid);
        if (e.target.checked && i < 0) order.push(x.uid);
        if (!e.target.checked && i >= 0) order.splice(i, 1);
        marks.forEach((m, k) => { m.textContent = order.includes(cands[k].uid) ? ` #${order.indexOf(cands[k].uid) + 1}` : ''; });
      } }));
      const marks = cands.map(() => h('span', { class: 'muted' }));
      const exact = n.priority ? null : Math.min(n.count, cands.length);
      parts.push(h('div', null, h('h3', null, `Nullify ${n.count} enemy ${n.tags.join('/') || 'card'}${n.count === 1 ? '' : 's'}`),
        cands.length ? [cands.map((x, i) => h('label', { class: 'row' }, boxes[i], `${cardDef(x.card).name}${x.host ? ` on ${U(x.host).name}` : ''}`, marks[i])),
          h('p', { class: 'hint' }, n.priority ? 'Tick cards in the order you want them nullified. Any count beyond your picks is filled at random.'
            : `Choose ${exact}. Any count beyond your picks is filled at random.`)]
          : h('p', { class: 'hint' }, 'No matching card has been revealed: one unrevealed card is picked at random, if there is one.')));
      readers.push(p => { p.cards = order.slice(); });
    }
    if (need.own_card) {  // one of your own cards the effect protects (Combat air patrols option B)
      const mineCards = GAME.cards.filter(x => x.owner === team && !['destroyed', 'discarded'].includes(x.status) && cardDef(x.card).tags.some(t => need.own_card.tags.includes(t)));
      const sel = h('select', null, mineCards.map(x => h('option', { value: x.uid }, `${cardDef(x.card).name}${x.host ? ` on ${U(x.host).name}` : ''}`)));
      if (!mineCards.length) blocked = `You have no ${need.own_card.tags.join('/')} card to protect.`;
      parts.push(h('div', { class: 'form-line' }, `Protect one of your ${need.own_card.tags.join('/')} cards`, sel));
      readers.push(p => { p.own_card = sel.value; });
    }
    if (need.resupply) {  // units, supply slot and amount
      const r = need.resupply;
      const groups = teamGroups(r.team === 'own' ? team : foe, u => !r.categories || r.categories.includes(u.category));
      const rows = rowList(() => {
        const u = groupedSelect(groups), slot = h('select'), amt = num(r.each || 1, 1);
        const fill = () => slot.replaceChildren(...(U(u.value) ? U(u.value).supplies : []).map(x => h('option', { value: x.key }, x.label)));  // no unit to pick: no slots, not a crash
        u.onchange = fill;
        fill();
        return { el: h('span', { class: 'form-line', style: 'flex:1' }, u, slot, amt), read: () => ({ unit: u.value, slot: slot.value, amount: amt.value }) };
      }, '+ add unit');
      parts.push(h('div', null, h('h3', null, `${r.team === 'own' ? 'Resupply' : 'Drain'} up to ${r.count} units${r.each ? `, ${r.each} each` : r.total ? `, ${r.total} in total` : ", from the host's supply"}${r.categories ? ` (${r.categories.join('/')} only)` : ''}`), rows.el));
      readers.push(p => { p.supply = rows.read(); });
    }
    if (need.torpedo) {  // an own submarine (unless the card is the sub) and up to N attacks
      const t = need.torpedo;
      const subs = actingGroups(u => u.category === 'sub');
      const subSel = groupedSelect(subs);
      const ships = teamGroups(foe, u => u.category === 'ship', u => `${u.name}${u.asw ? ' · ASW' : ''} (${u.hp}/${u.max_hp} HP)`);
      const rows = rowList(() => {
        const tg = groupedSelect(ships), dist = num(1, 0);
        return { el: h('span', { class: 'form-line', style: 'flex:1' }, tg, 'range', dist), read: () => ({ target: tg.value, distance: dist.value }) };
      }, '+ add attack');
      if (t.shooter === 'own_sub' && !subs[0].items.length) blocked = 'No living submarine in the acting task force.';
      parts.push(h('div', null, t.shooter === 'own_sub' ? h('div', { class: 'form-line' }, 'Submarine', subSel) : null,
        h('h3', null, `Up to ${t.attacks} torpedo attacks (range ≤ 2)`), rows.el,
        blocked ? h('p', { class: 'muted' }, blocked) : null));
      readers.push(p => { if (t.shooter === 'own_sub') p.sub = subSel.value; p.attacks = rows.read(); });
    }
    if (need.asw) {  // enemy submarines to search for
      const subs = teamGroups(foe, u => u.category === 'sub', u => `${u.name} (detect ≤${u.detect})`);
      const rows = rowList(() => {
        const sel = groupedSelect(subs);
        return { el: h('span', { class: 'form-line', style: 'flex:1' }, sel), read: () => sel.value };
      }, '+ add search');
      parts.push(h('div', null, h('h3', null, `Search up to ${need.asw.max_targets} naval hexes (pick the submarines there)`), rows.el));
      readers.push(p => { p.subs = rows.read().filter(Boolean); });
    }
    if (need.ap_tf) {  // which task force gets the action points
      const side = need.ap_tf.who === 'own' ? team : foe;
      const sel = h('select', null, GAME.task_forces.map((t, i) => (t.team === side ? h('option', { value: String(i) }, t.name) : null)));
      parts.push(h('div', { class: 'form-line' }, 'Task force', sel));
      readers.push(p => { p.tf = sel.value; });
    }
    const hands = !!f.hands || (option != null && !!f.options[option].hands);  // the other team must respond: hand over the screen
    const cost = f.reaction ? ' (reaction, free)' : apNote(`${f.ap} AP`);
    parts.push(h('button', { class: 'primary', disabled: !!blocked, onclick: () => {
      const payload = { card: c.uid };
      readers.forEach(r => r(payload));
      act('use_card', payload, !hands, `Card result: ${d.name}`);
    } }, `Use ${d.name}${hands ? ` → hand to ${teamName(foe)}` : ''}${cost}`));
    box.replaceChildren(...parts);
  };
  build();
  return box;
}

// The defender's side of a card use: what is coming, then (if the card has a detection profile) a detect try, and intercepts.
function cardDefensePanel(pend) {
  const me = pend.defender, inc = pend.incoming, det = pend.detection;
  const shots = inc.reduce((n, i) => n + i.shots, 0);
  const what = `${teamName(pend.attacker)} uses ${pend.card_name}`
    + (shots ? `: ${shots} shot${shots === 1 ? '' : 's'} incoming at ${inc.map(i => i.name).join(', ')}` : '')
    + (pend.bmd_penalty ? ` (${teamName(me)} BMD −${pend.bmd_penalty})` : '')
    + (pend.ballistic && !pend.bmd_penalty ? ' (ballistic: PATRIOT uses its BMD rating)' : '');
  const parts = [h('h3', null, `Card use against ${teamName(me)}`), h('p', null, what),
    h('p', { class: 'hint' }, 'Reaction cards are played before the enemy declares or after it resolves.')];
  let detSel = null;
  if (det) {  // an intercept weapon answers a fighter or air-defense profile, an LRS weapon an lrs profile
    const kinds = [...(det.by.some(b => b === 'fighter' || b === 'ada') ? ['intercept'] : []), ...(det.by.includes('lrs') ? ['lrs'] : [])];
    const only = det.only;  // V0.93: a satellite is answered by certain responders only
    const allowed = (u, w) => !only || (only.unit_types.includes(u.type) && w.kind === 'intercept') || only.weapons.includes(w.key) || (only.bmd && w.bmd);
    const wg = weaponGroups(me, kinds, false).map(g => ({ ...g, items: g.items.filter(i => { const [uid, wk] = i.value.split('|'); return allowed(U(uid), U(uid).weapons.find(w => w.key === wk)); }) }));
    detSel = groupedSelect(wg);
    detSel.prepend(h('option', { value: '' }, "Don't respond"));
    detSel.value = '';
    parts.push(h('h3', null, `Try to detect (≤${det.detect})`), h('div', { class: 'form-line' }, detSel),
      h('p', { class: 'hint' }, `Detection is free. If it succeeds, the intercept costs 1 supply. The intercept needs ${det.intercept != null ? `≤${det.intercept}` : "the responder's own rating"}`
        + ` and ${det.on_detect === 'damage' ? 'damages' : 'nullifies'} the card.`),
      only ? h('p', { class: 'hint' }, "Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept this card.") : null);
  }
  let intercepts = null;
  if (inc.length) {
    const groups = interceptGroups(me, pend.tags || []);
    if (groups.some(g => g.items.length)) {
      intercepts = rowList(() => {
        const d = groupedSelect(groups), n = num(0, 0);
        return { el: h('span', { class: 'form-line', style: 'flex:1' }, d, n), read: () => readIntercept(d, n) };
      }, '+ add interceptor');
      parts.push(h('h3', null, `Intercept attempts (${teamName(me)})`), intercepts.el,
        h('p', { class: 'hint' }, 'Every attempt costs supply even if not needed. You will not see hits or misses until it resolves.'));
    } else {
      parts.push(h('p', { class: 'muted' }, 'You have no intercept units left.'));
    }
  }
  parts.push(h('button', { class: 'primary', onclick: () => {
    const payload = { intercepts: intercepts ? intercepts.read().filter(i => i.unit || i.card) : [] };
    if (detSel && detSel.value) { const [unit, weapon] = detSel.value.split('|'); payload.detect = { unit, weapon }; }
    act('commit_defense', payload);
  } }, 'Commit and resolve'));
  return h('div', null, parts);
}

// ------------------------------------------------------------------ situation editor
function showEditor(original) {
  const draft = original ? structuredClone(original) : {
    name: '', map: '', preset: false,
    initiative: { start: 0, blue_wins_at: 10, red_wins_at: -10 },
    task_forces: [{ name: 'TF 1', team: 'blue', units: [] }, { name: 'TF 2', team: 'red', units: [] }],
  };
  // Older situations may lack the CP / AP settings; give them defaults so the editor fields exist.
  draft.command_points = draft.command_points || { start: { blue: 0, red: 0 }, grants: [] };
  draft.action_points = draft.action_points || { mode: 'off', per_turn: 0, optional: false };
  const openGroups = new Map();  // task force object -> open unit-type groups; follows the TF when reordered
  const move = (i, d) => {
    const tfs = draft.task_forces;
    [tfs[i], tfs[i + d]] = [tfs[i + d], tfs[i]];
    render();
  };

  const render = () => {
    const owner = {};  // unit id -> task force name, to grey out units already used
    draft.task_forces.forEach(tf => tf.units.forEach(id => { owner[id] = tf.name; }));
    const field = (label, obj, key, type = 'text') => h('label', { class: 'row' }, label,
      h('input', { type, value: obj[key], oninput: e => { obj[key] = e.target.value; } }));

    app.replaceChildren(h('div', { class: 'editor panel' },
      h('h2', null, original ? `Edit situation: ${original.name}` : 'New custom situation'),
      h('div', { class: 'row' }, field('Name', draft, 'name'), field('Map', draft, 'map')),
      h('div', { class: 'row' }, 'Initiative:',
        field('start', draft.initiative, 'start', 'number'),
        field('Blue wins at ≥', draft.initiative, 'blue_wins_at', 'number'),
        field('Red wins at ≤', draft.initiative, 'red_wins_at', 'number')),
      h('div', { class: 'row' }, 'Command points:',
        field('Blue start', draft.command_points.start, 'blue', 'number'),
        field('Red start', draft.command_points.start, 'red', 'number')),
      draft.command_points.grants.map((g, i) => h('div', { class: 'row' }, `Grant ${i + 1}:`,
        field('at turn', g, 'turn', 'number'), field('Blue +', g, 'blue', 'number'), field('Red +', g, 'red', 'number'),
        h('button', { class: 'small', title: 'Remove grant', onclick: () => { draft.command_points.grants.splice(i, 1); render(); } }, '×'))),
      h('div', { class: 'row' }, h('button', { onclick: () => {
        draft.command_points.grants.push({ turn: 2, blue: 0, red: 0 }); render();
      } }, '+ Add command point grant'), h('span', { class: 'muted' }, 'Granted when that turn begins (turn 2 or later).')),
      h('div', { class: 'row' }, 'Action points:',
        h('label', { class: 'row' }, 'Mode',
          h('select', { value: draft.action_points.mode, onchange: e => { draft.action_points.mode = e.target.value; } },
            h('option', { value: 'off' }, 'Off'), h('option', { value: 'per_tf' }, 'Per task force'),
            h('option', { value: 'team' }, 'Shared team pool'))),
        field('Per turn', draft.action_points, 'per_turn', 'number'),
        h('label', { class: 'row' },
          h('input', { type: 'checkbox', checked: !!draft.action_points.optional, onchange: e => { draft.action_points.optional = e.target.checked; } }),
          'Players choose on/off when starting')),
      h('p', { class: 'hint' }, 'Task forces activate in the order listed. Use ▲ ▼ to change it.'),
      draft.task_forces.map((tf, i) => taskForceEditor(tf, i)),
      h('div', { class: 'row', style: 'margin-top:12px' },
        h('button', { onclick: () => { draft.task_forces.push({ name: `TF ${draft.task_forces.length + 1}`, team: 'red', units: [] }); render(); } }, '+ Add task force'),
        h('button', { class: 'primary', title: 'Save', onclick: () => guard(async () => {
          await call('save_scenario', draft, original ? original.name : null);
          toast('Situation saved', true);
          showHome();
        }) }, '💾 Save'),
        original ? h('button', { class: 'danger', title: 'Delete', onclick: () => guard(async () => {
          if (confirm(`Delete situation "${original.name}"? Saved games are kept.`)) { await call('delete_scenario', original.name); showHome(); }
        }) }, '🗑 Delete') : null,
        h('button', { onclick: () => showHome() }, 'Cancel'))));

    function taskForceEditor(tf, i) {
      const types = CAT.types.filter(t => t.team === tf.team);
      const last = draft.task_forces.length - 1;
      if (!openGroups.has(tf)) openGroups.set(tf, new Set());
      const open = openGroups.get(tf);
      return h('div', { class: 'panel tf-edit' },
        h('div', { class: 'row' },
          h('strong', { title: 'Turn order' }, `#${i + 1}`),
          h('button', { class: 'small', title: 'Move earlier in the turn order', disabled: i === 0, onclick: () => move(i, -1) }, '▲'),
          h('button', { class: 'small', title: 'Move later in the turn order', disabled: i === last, onclick: () => move(i, 1) }, '▼'),
          h('input', { value: tf.name, oninput: e => { tf.name = e.target.value; } }),
          h('select', { value: tf.team, onchange: e => { tf.team = e.target.value; tf.units = []; render(); } },
            h('option', { value: 'blue' }, 'Blue'), h('option', { value: 'red' }, 'Red')),
          h('span', { class: 'muted' }, `${tf.units.length} unit(s)`),
          h('label', { class: 'row', title: 'Skipped in turn order and untouchable until the umpire marks it landed during the game' },
            h('input', { type: 'checkbox', checked: !!tf.requires_landing, onchange: e => { tf.requires_landing = e.target.checked; } }),
            'Must land before it plays'),
          draft.task_forces.length > 2 ? h('button', { class: 'danger', onclick: () => { draft.task_forces.splice(i, 1); render(); } }, 'Remove task force') : null),
        types.map(t => {
          const ids = t.units.map(n => `${t.team}:${n}`);
          const mine = ids.filter(id => tf.units.includes(id)).length;
          const det = h('details', { class: 'type-group', open: open.has(t.id) },
            h('summary', null, `${t.label} (${mine}/${ids.length})`),
            h('div', { class: 'unit-checks' }, ids.map(id => {
              const takenBy = owner[id] && !tf.units.includes(id) ? owner[id] : null;
              return h('label', { class: takenBy ? 'taken' : '', title: takenBy ? `In ${takenBy}` : '' },
                h('input', { type: 'checkbox', checked: tf.units.includes(id), disabled: !!takenBy, onchange: e => {
                  if (e.target.checked) tf.units.push(id); else tf.units.splice(tf.units.indexOf(id), 1);
                  render();
                } }), ' ', CAT.units.find(u => u.id === id).name);
            })));
          det.addEventListener('toggle', () => { det.open ? open.add(t.id) : open.delete(t.id); });
          return det;
        }));
    }
  };
  render();
}

// ------------------------------------------------------------------ boot
guard(async () => {
  CAT = await call('catalog');
  CARDS = await call('card_catalog');
  setUmpire(await call('umpire_status'));
  await showHome();
});
