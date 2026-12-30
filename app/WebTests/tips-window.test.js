// Pacenote 0.26.3: tests of the tips window in a real browser engine (app/Resources/tips: index.html + tips.js).
// feed.test.js covers the feed adapter; this file covers the window itself: what the PM clicks and sees.
// Run: node app/WebTests/tips-window.test.js   (Node 22+, no packages; needs Google Chrome or Chromium)
//   CHROME=<path to the browser>   another browser binary
//   TIPS_DIR=<folder>              test another copy of app/Resources/tips (the gate uses it to prove a test catches a bug)
//   PACENOTE_STRICT_WEB=1          a missing browser is a failure, not a skip (the gate sets it on the Mac)
// The page runs on its built-in demo data (opened outside the app). Native messages are caught by a stand-in for
// window.webkit.messageHandlers.liveTips, so the test sees what the window would send to Swift.
'use strict';
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const TIPS = process.env.TIPS_DIR || path.join(__dirname, '../Resources/tips');
const STRICT = process.env.PACENOTE_STRICT_WEB === '1';
const CANDIDATES = [process.env.CHROME, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium', '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'];
const CHROME = CANDIDATES.find((p) => p && fs.existsSync(p));

let failures = 0, passed = 0;
async function test(name, fn) { try { await fn(); passed++; } catch (e) { failures++; console.log('FAIL', name, '\n ', e.message); } }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function launch() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pn-tips-'));
  const p = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + dir, '--no-first-run',
    '--no-default-browser-check', '--disable-gpu', '--allow-file-access-from-files', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
  return new Promise((resolve, reject) => {
    let err = '';
    const t = setTimeout(() => reject(new Error('browser did not start: ' + err.slice(-300))), 20000);
    p.stderr.on('data', (d) => {
      err += d;
      const m = err.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) { clearTimeout(t); resolve({ proc: p, port: new URL(m[1]).port, dir }); }
    });
  });
}

async function connect(port) {
  const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const page = list.find((x) => x.type === 'page');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let id = 0; const wait = new Map(); const events = [];
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id && wait.has(d.id)) { wait.get(d.id)(d); wait.delete(d.id); } else if (d.method) events.push(d);
  };
  const send = (method, params = {}) => new Promise((r) => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const evaluate = async (expr) => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result.exceptionDetails) throw new Error('page: ' + r.result.exceptionDetails.text + ' ' + JSON.stringify(r.result.exceptionDetails.exception || ''));
    return r.result.result.value;
  };
  return { ws, send, evaluate, events };
}

// What a check needs from the page, read in one call.
const SNAPSHOT = `(() => {
  const $ = (id) => document.getElementById(id);
  const pane = $('pane');
  return {
    askForm: !!$('ask') && $('ask').tagName === 'FORM',
    askInput: !!$('askInput'), askLbl: !!$('askLbl') && $('askLbl').textContent.trim().length > 0,
    paneTabs: pane ? pane.querySelectorAll('.tabs .tab').length : 0,
    paneBody: pane && pane.querySelector('.panebody') ? pane.querySelector('.panebody').textContent.trim().length : 0,
    paneClose: !!(pane && pane.querySelector('[data-act="pane-close"]')),
    selectedTab: (pane && pane.querySelector('.tab[aria-selected="true"]') || {}).dataset ? pane.querySelector('.tab[aria-selected="true"]').dataset.tab : null,
    paneOff: $('app').classList.contains('pane-off'),
    wide: $('app').clientWidth,
    posts: (window.__posts || []).map((m) => ({ action: m.action, on: m.on, where: m.where, msg: m.msg }))
  };
})()`;
const CATCH = `window.__posts = []; window.webkit = { messageHandlers: { liveTips: { postMessage: (m) => window.__posts.push(m) } } }; true`;

async function open(b, width) {
  await b.send('Emulation.setDeviceMetricsOverride', { width, height: 820, deviceScaleFactor: 1, mobile: false });
  await b.send('Page.navigate', { url: 'file://' + path.resolve(TIPS, 'index.html') });
  for (let i = 0; i < 50; i++) { await sleep(100); if (await b.evaluate('document.readyState') === 'complete') break; }
  await sleep(400);
  await b.evaluate(CATCH);             // after the demo data is in: the page keeps running as "in a browser"
}
const jsErrors = (b, s) => s.posts.filter((m) => m.action === 'jserror').map((m) => m.where + ': ' + m.msg)
  .concat(b.events.filter((e) => e.method === 'Runtime.exceptionThrown').map((e) => e.params.exceptionDetails.text))
  .concat(b.events.filter((e) => e.method === 'Runtime.consoleAPICalled' && JSON.stringify(e.params.args).includes('jserror'))
    .map((e) => JSON.stringify(e.params.args).slice(0, 200)));

(async () => {
  if (!CHROME) {
    console.log('tips window tests: no Chrome found' + (STRICT ? '' : ' (skipped)'));
    process.exit(STRICT ? 1 : 0);
  }
  const br = await launch();
  const b = await connect(br.port);
  await b.send('Page.enable'); await b.send('Runtime.enable');
  try {
    // Regression 20.11 (0.26.0-0.26.2): the inline question strip took the id of the question form, so the form was
    // emptied, render stopped on askLbl, and the side panel (Transcript, On me, Brief) stayed empty.
    await open(b, 1100);
    const s0 = await b.evaluate(SNAPSHOT);
    await test('wide window: the question form at the bottom is intact', () => {
      assert.ok(s0.askForm, 'form#ask exists'); assert.ok(s0.askInput, 'the question field exists'); assert.ok(s0.askLbl, 'the field has its label');
    });
    await test('wide window: the side panel has tabs, content and a Close button', () => {
      assert.ok(s0.paneTabs >= 2, 'tabs: ' + s0.paneTabs); assert.ok(s0.paneBody > 0, 'panel body is not empty'); assert.ok(s0.paneClose, 'Close button');
    });
    await test('wide window: no script errors after the first render', () => {
      assert.deepStrictEqual(jsErrors(b, s0), []);
    });
    await test('wide window: On me opens the On me tab, Close hides the panel', async () => {
      await b.evaluate(`document.getElementById('onmeBtn').click(); true`); await sleep(150);
      const s1 = await b.evaluate(SNAPSHOT);
      assert.strictEqual(s1.selectedTab, 'onme');
      await b.evaluate(`document.querySelector('#pane [data-act="pane-close"]').click(); true`); await sleep(150);
      const s2 = await b.evaluate(SNAPSHOT);
      assert.ok(s2.paneOff, 'panel hidden after Close');
      await b.evaluate(`document.getElementById('onmeBtn').click(); true`); await sleep(150);
      assert.ok(!(await b.evaluate(SNAPSHOT)).paneOff, 'On me shows the panel again');
    });

    // Narrow window: the panel asks the native side to widen the window, and to give the width back on Close.
    await open(b, 600);
    await test('narrow window: On me asks to widen the window, a second click gives the width back', async () => {
      await b.evaluate(`document.getElementById('onmeBtn').click(); true`); await sleep(150);
      const s1 = await b.evaluate(SNAPSHOT);
      assert.deepStrictEqual(s1.posts.filter((m) => m.action === 'transcript').map((m) => m.on), [true]);
      await b.evaluate(`document.getElementById('onmeBtn').click(); true`); await sleep(150);
      const s2 = await b.evaluate(SNAPSHOT);
      assert.deepStrictEqual(s2.posts.filter((m) => m.action === 'transcript').map((m) => m.on), [true, false]);
      assert.deepStrictEqual(jsErrors(b, s2), []);
    });

    // PB-49: the Transcript button, the call-language chip and menu, the two rows below 760 px.
    const rect = (id) => `(() => { const r = document.getElementById('${id}').getBoundingClientRect(); return { top: Math.round(r.top), left: Math.round(r.left), w: Math.round(r.width), h: Math.round(r.height) }; })()`;
    const openQ = async (width, qs) => {
      await b.send('Emulation.setDeviceMetricsOverride', { width, height: 820, deviceScaleFactor: 1, mobile: false });
      await b.send('Page.navigate', { url: 'file://' + path.resolve(TIPS, 'index.html') + (qs || '') });
      for (let i = 0; i < 50; i++) { await sleep(100); if (await b.evaluate('document.readyState') === 'complete') break; }
      await sleep(400); await b.evaluate(CATCH);
    };
    // 23.12: the menu ticks a draft and Done sends it; "Only this" (data-act=lang-set) switches in one click
    const tick = (...cs) => b.evaluate(`document.getElementById('langBtn').click(); ${cs.map((c) => `document.querySelector('#langMenu .lpick[data-c="${c}"]').click();`).join(' ')} document.getElementById('langDone').click(); true`);
    const only = (c) => b.evaluate(`document.getElementById('langBtn').click(); document.querySelector('#langMenu [data-act="lang-set"][data-v="${c}"]').click(); true`);
    const posted = () => b.evaluate(`window.__posts.filter((m) => m.action === 'setting').map((m) => m.key + '=' + m.value)`);
    await open(b, 1100);
    await test('wide window: Transcript button sits right next to the mic (PB-125), is pressed while the panel shows it, a second click closes the panel', async () => {
      const tb = await b.evaluate(rect('trBtn')), mic = await b.evaluate(rect('micBtn'));
      assert.ok(tb.left + tb.w <= mic.left && mic.left - (tb.left + tb.w) <= 12, 'right before the mic ' + JSON.stringify({ tb, mic }));
      assert.ok(Math.abs((tb.top + tb.h / 2) - (mic.top + mic.h / 2)) <= 4, 'same row as the mic'); assert.strictEqual(tb.w, 28);
      assert.strictEqual(await b.evaluate(`document.getElementById('trBtn').getAttribute('aria-expanded')`), 'true');
      await b.evaluate(`document.getElementById('trBtn').click(); true`); await sleep(150);
      assert.ok((await b.evaluate(SNAPSHOT)).paneOff, 'closed by the second click');
      assert.strictEqual(await b.evaluate(`document.getElementById('trBtn').getAttribute('aria-expanded')`), 'false');
      await b.evaluate(`document.getElementById('trBtn').click(); true`); await sleep(150);
      assert.strictEqual((await b.evaluate(SNAPSHOT)).selectedTab, 'transcript');
    });
    await test('wide window: a click on Transcript while the panel shows On me switches to Transcript and does not close', async () => {
      await b.evaluate(`document.getElementById('onmeBtn').click(); true`); await sleep(150);
      await b.evaluate(`document.getElementById('trBtn').click(); true`); await sleep(150);
      const s1 = await b.evaluate(SNAPSHOT); assert.strictEqual(s1.selectedTab, 'transcript'); assert.ok(!s1.paneOff);
    });
    await test('Cmd+Shift+T toggles the transcript panel', async () => {
      await b.evaluate(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'T', metaKey: true, shiftKey: true, bubbles: true })); true`); await sleep(150);
      assert.ok((await b.evaluate(SNAPSHOT)).paneOff, 'closed');
      await b.evaluate(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 't', metaKey: true, shiftKey: true, bubbles: true })); true`); await sleep(150);
      assert.ok(!(await b.evaluate(SNAPSHOT)).paneOff, 'open again');
    });
    await test('language chip: UA/EN code at 12 px, a menu with every language and ticks, Done sends call_lang', async () => {
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'EN');
      assert.strictEqual(await b.evaluate(`getComputedStyle(document.getElementById('langBtn')).fontSize`), '12px');
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(150);
      const rows = await b.evaluate(`Array.from(document.querySelectorAll('#langMenu .lpick')).map((x) => x.dataset.c + ':' + x.getAttribute('aria-checked'))`);
      assert.deepStrictEqual(rows.slice(0, 2), ['en:true', 'uk:false'], 'the call and the project languages first');
      assert.strictEqual(rows.length, 100, 'every language of the speech model, each once'); assert.strictEqual(new Set(rows).size, 100);
      assert.deepStrictEqual(await b.evaluate(`Array.from(document.querySelectorAll('#langMenu .tipsin button')).map((x) => x.dataset.l || x.dataset.act)`), ['en', 'lang-tips-open'], 'PB-381: a one-language call has Tips in too: its language and More');
      await b.evaluate(`document.querySelector('#langMenu .lpick[data-c="uk"]').click(); true`); await sleep(100);
      assert.deepStrictEqual(await posted(), [], 'a tick alone sends nothing');
      await b.evaluate(`document.getElementById('langDone').click(); true`); await sleep(150);
      const s1 = await b.evaluate(SNAPSHOT);
      assert.deepStrictEqual(await posted(), ['call_lang=en+uk']);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'EN+UA', 'the chip follows at once, main language first');
      assert.strictEqual(await b.evaluate(`document.getElementById('langBtn').getAttribute('aria-busy')`), 'true');
      assert.deepStrictEqual(jsErrors(b, s1), []);
    });
    await test('language chip: a recorder that never echoes puts the chip back after 4 s and says so', async () => {
      await sleep(4400);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'EN');
      assert.strictEqual(await b.evaluate(`document.getElementById('langBtn').getAttribute('aria-busy')`), null);
      assert.ok(/Could not change the language/.test(await b.evaluate(`document.getElementById('toast').textContent`)));
    });
    await test('language chip: a status echo confirms the switch; a mixed call has the Tips in row; Esc closes the menu', async () => {
      await tick('uk'); await sleep(150);
      await b.evaluate(`window.setStatus({ state: 'recording', call_lang: 'en+uk', me_lang: 'en', langs: ['en', 'uk'] }); true`); await sleep(200);
      assert.strictEqual(await b.evaluate(`document.getElementById('langBtn').getAttribute('aria-busy')`), null, 'echo cleared the pending state');
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'EN+UA');
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(150);
      assert.strictEqual(await b.evaluate(`document.querySelectorAll('#langMenu .tipsin [data-l]').length`), 2);
      assert.strictEqual(await b.evaluate(`document.querySelectorAll('#langMenu .tipsin [data-act="lang-tips-open"]').length`), 1, 'and More for the whole list');
      await b.evaluate(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); true`); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('langMenu').hidden`), true, 'Esc closes the menu');
      assert.strictEqual(await b.evaluate(`document.activeElement.id`), 'langBtn', 'focus returns to the chip');
    });
    await openQ(520, '?call_lang=uk+en');
    await test('520 px: two deliberate rows; Transcript and the chip on row 2, the exit group on row 1, no overflow', async () => {
      const home = await b.evaluate(rect('moreBtn')), tr = await b.evaluate(rect('trBtn')), ch = await b.evaluate(rect('langBtn')), rec = await b.evaluate(rect('rec'));
      assert.ok(home.top < tr.top, 'the menu button (exit group) is above the Transcript button');
      assert.ok(tr.top > rec.top && ch.top > rec.top, 'views and language controls on the second row ' + JSON.stringify({ home, tr, ch, rec }));
      assert.ok(ch.left + ch.w <= 520, 'chip inside the window');
      const mic = await b.evaluate(rect('micBtn'));
      assert.ok(tr.left + tr.w <= mic.left && mic.left - (tr.left + tr.w) <= 12, 'Transcript right before the mic (PB-125) ' + JSON.stringify({ tr, mic }));
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'UA+EN');
      assert.ok(await b.evaluate(`document.documentElement.scrollWidth <= 520`), 'no horizontal overflow');
    });
    await openQ(1100, '?call_lang=uk+en');
    await test('a mixed call: the menu has the Tips in segment and both languages ticked, the main one marked', async () => {
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(150);
      assert.deepStrictEqual(await b.evaluate(`Array.from(document.querySelectorAll('#langMenu .lpick[aria-checked=true]')).map((x) => x.dataset.c)`), ['uk', 'en']);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langMenu .lmain').closest('.lrow').querySelector('.lpick').dataset.c`), 'uk');
      await b.evaluate(`document.querySelector('#langMenu [data-l="en"]').click(); true`); await sleep(100);
      assert.ok((await posted()).includes('tips_lang=en'));
    });
    await openQ(1100, '?call_lang=uk+en');
    await test('a single-language pick keeps the Start Call set at the top of the menu and changes tips only after the recorder confirms', async () => {
      await tick('uk'); await sleep(150);
      assert.ok((await posted()).includes('call_lang=en'), 'call_lang sent at once');
      assert.ok(!(await posted()).some((x) => x === 'tips_lang=en'), 'no tips change before the echo');
      await b.evaluate(`window.setStatus({ state: 'recording', call_lang: 'en', me_lang: 'en', langs: ['en'] }); true`); await sleep(200);
      assert.ok((await posted()).includes('tips_lang=en'), 'tips follow after the echo');
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(150);
      const rows = await b.evaluate(`Array.from(document.querySelectorAll('#langMenu .lpick')).slice(0, 2).map((x) => x.dataset.c + ':' + x.getAttribute('aria-checked'))`);
      assert.deepStrictEqual(rows, ['en:true', 'uk:false']);
    });
    await test('a failed single-language pick never changes the tips language', async () => {
      await openQ(1100, '?call_lang=uk+en');
      await tick('uk'); await sleep(4400);
      assert.ok(!(await posted()).some((x) => x.indexOf('tips_lang') === 0), await posted());
    });
    await openQ(520, '?call_lang=uk+en');
    await test('520 px: Tab goes through the narrow header in the order it is drawn (row 1, then row 2)', async () => {
      const ids = ['endBtn', 'homeBtn', 'moreBtn', 'onmeBtn', 'trBtn', 'micBtn', 'langBtn'];
      const pos = await b.evaluate(`(${JSON.stringify(ids)}).map((id) => { const e = document.getElementById(id), r = e.getBoundingClientRect(); return { id, mid: r.top + r.height / 2, left: Math.round(r.left), hidden: e.hidden || !r.width }; })`);
      const dom = await b.evaluate(`Array.from(document.querySelectorAll('header.bar button')).map((e) => e.id)`);
      // buttons on one row differ in height, so compare vertical centres: within 10 px is the same row
      const vis = pos.filter((x) => !x.hidden).sort((a, c) => (Math.abs(a.mid - c.mid) > 10 ? a.mid - c.mid : a.left - c.left)).map((x) => x.id);
      assert.deepStrictEqual(dom.filter((id) => vis.includes(id)), vis, 'DOM order ' + dom.join() + ' vs drawn ' + vis.join());
    });
    await openQ(1100, '?call_lang=en');
    await test('quick switch uk then back to en: tips end in English, no toast for the superseded switch', async () => {
      const pick = only;
      await pick('uk'); await sleep(100);
      await b.evaluate(`window.setStatus({ state: 'recording', call_lang: 'uk', me_lang: 'uk', langs: ['uk'] }); true`); await sleep(200);
      assert.ok((await posted()).includes('tips_lang=uk'), 'tips follow the first confirmation');
      await pick('en'); await sleep(100);
      await b.evaluate(`window.setStatus({ state: 'recording', call_lang: 'en', me_lang: 'en', langs: ['en'] }); true`); await sleep(200);
      assert.strictEqual((await posted()).filter((x) => x.indexOf('tips_lang=') === 0).pop(), 'tips_lang=en', 'the last tips request is English');
      await b.evaluate(`window.addItems([{ t: '10:00:00', kind: 'ack', key: 'tips_lang', value: 'uk' }, { t: '10:00:01', kind: 'ack', key: 'tips_lang', value: 'en' }]); true`); await sleep(300);
      assert.ok(!/Ukrainian|українськ/i.test(await b.evaluate(`document.getElementById('toast').textContent`)), 'no toast for the superseded switch');
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(100);
    });
    await openQ(1100, '?call_lang=en');
    await test('a quick reversal before the recorder answers waits its turn and is not confirmed by the old echo', async () => {
      const pick = only;
      await pick('uk'); await pick('en'); await sleep(200);
      assert.deepStrictEqual((await posted()).filter((x) => x.indexOf('call_lang=') === 0), ['call_lang=uk'], 'the second write is held back');
      await b.evaluate(`window.setStatus({ state: 'recording', call_lang: 'uk', me_lang: 'uk', langs: ['uk'] }); true`); await sleep(400);
      assert.ok((await posted()).includes('call_lang=en'), 'the held pick goes out after the first answer');
    });
    await openQ(1100, '?call_lang=uk+en');
    await test('a standalone Tips in pick that is never acknowledged is dropped after 4 s with a retry message and the radio reverts', async () => {
      // the page drops the pick from a 4.1 s timer (tipsLangSet), so the toast lands a little after 4.1 s, later under load: wait for the state, not a fixed sleep
      const t0 = Date.now(); let toastText = '';   // taken before the click, so the elapsed time can only over-read
      await b.evaluate(`document.getElementById('langBtn').click(); document.querySelector('#langMenu [data-l="en"]').click(); true`);
      while (Date.now() - t0 < 9000) { toastText = await b.evaluate(`document.getElementById('toast').textContent`); if (/Try again/.test(toastText)) break; await sleep(100); }
      assert.ok(/Try again/.test(toastText), 'retry toast, got: ' + toastText);
      assert.ok(Date.now() - t0 >= 4000,'the pick is dropped only after 4 s, took ' + (Date.now() - t0));
      assert.strictEqual(await b.evaluate(`document.getElementById('langMenu').hidden`), false, 'the menu is still open');
      assert.notStrictEqual(await b.evaluate(`document.querySelector('#langMenu [data-l="en"]').getAttribute('aria-checked')`), 'true', 'the unanswered pick is not shown as selected');
    });
    // 23.12 (owner): the call language is always in sight, the whole list with a search, several at once
    const ticked = () => b.evaluate(`Array.from(document.querySelectorAll('#langMenu .lpick[aria-checked=true]')).map((x) => x.dataset.c)`);
    const find = (v) => b.evaluate(`(() => { const f = document.getElementById('langFind'); f.focus(); f.value = ${JSON.stringify(v)}; f.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
    const found = () => b.evaluate(`Array.from(document.querySelectorAll('#langMenu .lpick')).map((x) => x.dataset.c)`);
    const key = (k) => b.evaluate(`document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: '${k}', bubbles: true })); true`);
    // PB-381 (owner 24.12): the tips language is any of the list, for a one-language call too
    await openQ(1100, '?call_lang=en');
    await test('PB-381: an English call gets tips in Polish through More and the search; the call language and Done leave it', async () => {
      const act = (a) => b.evaluate(`document.querySelector('#langMenu [data-act="${a}"]').click(); true`);
      const tips = () => b.evaluate(`Array.from(document.querySelectorAll('#langMenu .tipsin [data-l]')).map((x) => x.dataset.l + ':' + x.getAttribute('aria-checked'))`);
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await act('lang-tips-open'); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('langHead').textContent`), 'Tips language');
      assert.strictEqual(await b.evaluate('document.activeElement.id'), 'langFind', 'the search is ready to type');
      const all = await found(); assert.strictEqual(all.length, 100); assert.strictEqual(new Set(all).size, 100); assert.strictEqual(all[0], 'en', 'the call language on top');
      assert.deepStrictEqual(await ticked(), ['en'], 'the default is the call language');
      await find('polish'); await key('Enter'); await sleep(100);
      assert.deepStrictEqual(await posted(), ['tips_lang=pl'], 'only the tips language is sent');
      assert.deepStrictEqual(await tips(), ['en:false', 'pl:true'], 'back on the call languages, the pick shows as a button');
      await b.evaluate(`window.addItems([{ t: '10:00:00', kind: 'ack', key: 'tips_lang', value: 'pl' }]); true`); await sleep(200);
      await b.evaluate(`document.getElementById('langDone').click(); true`); await sleep(200);
      assert.deepStrictEqual(await posted(), ['tips_lang=pl'], 'Done does not put the tips back to English');
      await only('uk'); await sleep(100);
      await b.evaluate(`window.setStatus({ state: 'recording', call_lang: 'uk', me_lang: 'uk', langs: ['uk'] }); true`); await sleep(300);
      assert.deepStrictEqual(await posted(), ['tips_lang=pl', 'call_lang=uk'], 'a new call language leaves the hand pick');
    });
    await test('PB-381: without a setTipsLang from the shell (Windows) the ack confirms the pick', async () => {
      await openQ(1100, '?call_lang=en');
      await b.evaluate(`LiveTips.setTipsLang(null); window.setStatus({ state: 'recording', call_lang: 'en', me_lang: 'en', langs: ['en'] }); document.getElementById('langBtn').click(); document.querySelector('#langMenu [data-act="lang-tips-open"]').click(); document.querySelector('#langMenu .lpick[data-c="de"]').click(); true`);
      await b.evaluate(`window.addItems([{ t: '10:00:00', kind: 'ack', key: 'tips_lang', value: 'de' }]); true`); await sleep(4400);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langMenu [data-l="de"]').getAttribute('aria-checked')`), 'true');
      assert.ok(!/Try again/.test(await b.evaluate(`document.getElementById('toast').textContent`)), 'no failure message');
    });
    await test('PB-381: Esc and Back leave the tips list without a change, and the ticks stay', async () => {
      await openQ(1100, '?call_lang=en');
      await b.evaluate(`document.getElementById('langBtn').click(); document.querySelector('#langMenu .lpick[data-c="uk"]').click(); true`);
      for (const leave of [() => key('Escape'), () => b.evaluate(`document.getElementById('langDone').click(); true`)]) {
        await b.evaluate(`document.querySelector('#langMenu [data-act="lang-tips-open"]').click(); true`); await leave(); await sleep(50);
        assert.strictEqual(await b.evaluate(`document.getElementById('langMenu').hidden`), false, 'the menu stays open');
        assert.deepStrictEqual(await ticked(), ['en', 'uk']); assert.deepStrictEqual(await posted(), []);
      }
    });
    await openQ(1100, '?call_lang=en');
    await test('language menu: search by the English name, the own name or the code; the text and focus survive a redraw; Enter ticks', async () => {
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(100);
      assert.strictEqual(await b.evaluate('document.activeElement.id'), 'langFind', 'the search is ready to type');
      await find('deutsch'); assert.deepStrictEqual(await found(), ['de']);
      await find('FREN'); assert.strictEqual((await found())[0], 'fr');
      await find('zzz'); assert.deepStrictEqual(await found(), []); assert.ok(/No such language/.test(await b.evaluate(`document.getElementById('langList').textContent`)));
      await find('pol'); await b.evaluate(`window.setStatus({ state: 'recording', me_lang: 'en', langs: ['en'] }); true`); await sleep(1200);
      assert.deepStrictEqual(await b.evaluate(`[document.activeElement.id, document.activeElement.value]`), ['langFind', 'pol']);
      await key('Enter'); await find(''); assert.deepStrictEqual(await ticked(), ['en', 'pl'], 'a language found by search moves to the top of the list');
    });
    await test('language menu: Make main, at most five, never zero; Esc sends nothing, a click outside sends the ticks once', async () => {
      await b.evaluate(`document.querySelector('#langMenu [data-act="lang-main"][data-c="pl"]').click(); true`);
      for (const c of ['uk', 'de', 'fr']) await b.evaluate(`document.querySelector('#langMenu .lpick[data-c="${c}"]').click(); true`);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langMenu .lpick[data-c="es"]').disabled`), true, 'a sixth cannot be ticked');
      assert.ok(/Up to 5/.test(await b.evaluate(`document.getElementById('langFoot').textContent`)));
      await key('Escape'); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('langMenu').hidden`), true); assert.deepStrictEqual(await posted(), []);
      await b.evaluate(`document.getElementById('langBtn').click(); document.querySelector('#langMenu .lpick[data-c="en"]').click(); true`);
      assert.strictEqual(await b.evaluate(`document.getElementById('langDone').disabled`), true, 'no language: nothing to send');
      await b.evaluate(`document.querySelector('#langMenu .lpick[data-c="de"]').click(); document.querySelector('#langMenu .lpick[data-c="en"]').click(); document.getElementById('stream').click(); true`); await sleep(150);
      assert.deepStrictEqual(await posted(), ['call_lang=de+en']);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'DE+EN');
    });
    await test('language menu: the arrows go from the search to the rows and wrap to Done', async () => {
      await b.evaluate(`document.getElementById('langBtn').click(); true`); await sleep(100);
      await key('ArrowDown'); assert.strictEqual(await b.evaluate('document.activeElement.className'), 'lpick');
      await key('ArrowUp'); await key('ArrowUp'); assert.strictEqual(await b.evaluate('document.activeElement.id'), 'langDone');
      await key('Escape');
    });
    await test('the list of languages is the one of the Mac app (CallLanguage.all, PB-381)', async () => {
      const page = fs.readFileSync(path.join(TIPS, 'tips.js'), 'utf8').match(/const LANG_ALL = \('([^']+)'\)/)[1].split('|');
      const core = fs.readFileSync(path.join(__dirname, '../Sources/LiveTipsCore/CallLanguage.swift'), 'utf8');
      const swift = Array.from(core.slice(core.indexOf('public static let all'), core.indexOf('public static let names')).matchAll(/\("([a-z]{2,3})", "([^"]+)"\)/g), (m) => m[1] + ' ' + m[2]);
      assert.deepStrictEqual(page, swift);
    });
    const line = () => b.evaluate(`(() => { const e = document.getElementById('langLine'); return e && !e.hidden ? e.querySelector('.st').textContent : ''; })()`);
    await openQ(520, '?call_lang=en&since=13');
    await test('"This call is in English" shows in the first 16 s of a call and leaves by itself', async () => {
      assert.strictEqual(await line(), 'This call is in English');
      await sleep(3200); assert.strictEqual(await line(), '');
    });
    await openQ(520, '?call_lang=uk+en&since=1&lang=uk');
    await test('the start line: Change opens the menu and closes the line; close keeps it closed; never next to "Sounds like"', async () => {
      assert.strictEqual(await line(), 'Мова цього дзвінка: українська + англійська');
      await b.evaluate(`document.querySelector('#langLine [data-act="lang-line-change"]').click(); true`); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('langMenu').hidden`), false); assert.strictEqual(await line(), '');
      await openQ(520, '?call_lang=en&since=1');
      await b.evaluate(`document.querySelector('#langLine [data-act="lang-line-close"]').click(); true`); await sleep(1200); assert.strictEqual(await line(), '');
      assert.deepStrictEqual(await posted(), []);
      await openQ(520, '?call_lang=en&since=1');
      await b.evaluate(`window.LiveTips._state.call.langOffer = { lang: 'uk', add: 'en+uk', switch: 'uk' }; window.LiveTips.setState({}); true`); await sleep(100); assert.strictEqual(await line(), '');
    });
    await openQ(1100, '?call_lang=en');
    await test('a live call whose language is not known yet still has the language button', async () => {
      await b.evaluate(`window.LiveTips._state.callLangSeed = { langs: [], main: '', cands: [] }; window.LiveTips.setState({}); true`); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('langBtn').hidden`), false);
      assert.strictEqual(await b.evaluate(`document.querySelector('#langBtn .lc').textContent`), 'Language');
    });
    await openQ(480, '?mode=card&since=1');
    await test('compact card: the start line too; Change opens the window with the menu', async () => {
      assert.ok(/This call is in English/.test(await b.evaluate(`document.getElementById('tcard').textContent`)));
      await b.evaluate(`document.querySelector('#tcard [data-act="lang-line-change"]').click(); true`); await sleep(100);
      assert.ok((await b.evaluate(`window.__posts.map((m) => m.action)`)).includes('expand'));
      await b.evaluate(`window.LiveTips.setView('window'); true`); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('langMenu').hidden`), false);
    });
    // 23.12: Daybook, one view at a time under a coloured head; every function of the window stays reachable
    const day = async (w, qs) => { await openQ(w, qs); await b.evaluate(`window.LiveTips.setStyle('daybook'); true`); await sleep(150); };
    const seen = (sel) => b.evaluate(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return false; const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 && getComputedStyle(e).visibility !== 'hidden'; })()`);
    const go = async (t) => { await b.evaluate(`document.querySelector('#dayTabs [data-tab="${t}"]').click(); true`); await sleep(120); };
    for (const w of [300, 520, 700]) {   // PB-376: from 768 px the window has two panes (tested below)
      await day(w, '?speech=1&call_lang=uk+en');
      await test(`Daybook ${w} px: the tabs show one view at a time and the controls stay in the head`, async () => {
        const views = { tips: '#hero', speech: '#daySpeech', brief: '#pane .brief', transcript: '#pane .tl', onme: '#pane .onme-item' };
        for (const t of Object.keys(views)) {
          await go(t);
          for (const [k, sel] of Object.entries(views)) assert.strictEqual(await seen(sel), k === t, `${k} while ${t} is picked`);
          for (const id of ['timer', 'langBtn', 'micBtn', 'pauseBtn', 'bulbBtn', 'recCtl', 'moreBtn', 'endBtn', 'askInput', 'helpBtn']) assert.ok(await seen('#' + id), `${id} on ${t}`);
        }
        assert.ok(await b.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'no horizontal overflow');
        const out = await b.evaluate(`Array.from(document.querySelectorAll('header.bar button')).filter((e) => e.offsetWidth).filter((e) => { const r = e.getBoundingClientRect(); return r.left < 0 || r.right > innerWidth; }).map((e) => e.id || e.dataset.act)`);
        assert.deepStrictEqual(out, [], 'cut head buttons');
        assert.ok(!(await b.evaluate(`window.__posts.map((m) => m.action)`)).includes('transcript'), 'the window is never asked to grow');
      });
    }
    await day(520, '?speech=1');
    await test('Daybook: speakers, agenda, preparation, Cmd+Shift+T, Help and the menu work from their tabs', async () => {
      await go('transcript'); assert.ok(await seen('#pane .spkbar'), 'speakers above the transcript');
      await b.evaluate(`document.querySelector('#pane .tl [data-act="name"]').click(); true`); await sleep(100); assert.strictEqual(await b.evaluate(`document.getElementById('pop').hidden && document.getElementById('sheet').hidden && !document.querySelector('#spkCardName')`), false, 'a speaker can be changed');
      await go('speech'); assert.ok(await seen('#agendaList li button'));
      await go('brief'); assert.ok(await seen('#briefBar [data-act="liveprep"]')); assert.ok(await seen('#briefBar [data-act="correct-context"]'));
      const T = `document.dispatchEvent(new KeyboardEvent('keydown', { key: 't', metaKey: true, shiftKey: true, bubbles: true })); true`;
      await b.evaluate(T); await sleep(100); assert.ok(await seen('#pane .tl')); await b.evaluate(T); await sleep(100); assert.ok(await seen('#hero'));
      await go('onme'); await b.evaluate(`document.getElementById('helpBtn').click(); true`); await sleep(100); assert.ok(await seen('#hero'), 'Help shows the tip it asked for');
      await b.evaluate(`document.getElementById('moreBtn').click(); true`); await sleep(100);
      const items = await b.evaluate(`Array.from(document.querySelectorAll('#menu [data-item]')).map((x) => x.dataset.item)`);
      for (const i of ['present', 'hero', 'open-sheet', 'clear-speakers', 'switch-call', 'home', 'settings']) assert.ok(items.includes(i), i + ' in ' + items.join());
      await go('speech'); await b.evaluate(`document.querySelector('#agendaList [data-act="agenda"]').click(); true`);   // last: the demo data leaves with the feed's redraw
      assert.ok((await b.evaluate(`window.__posts.map((m) => m.action)`)).includes('agenda'));
    });
    await test('Daybook: one tip with the earlier ones folded, a rating, and a question that opens Questions', async () => {
      await day(520, ''); assert.strictEqual(await b.evaluate(`document.querySelectorAll('#earlier .row').length`), 0);
      await b.evaluate(`document.querySelector('[data-act="day-earlier"]').click(); true`); await sleep(100); assert.strictEqual(await b.evaluate(`document.querySelectorAll('#earlier .row').length`), 6);
      await b.evaluate(`document.querySelector('#hero [data-act="rate"][data-v="not_useful"]').click(); true`); await sleep(100); assert.ok(await seen('#hero [data-act="rate-reason"][data-r="wrong_fact"]'));
      await b.evaluate(`document.getElementById('askInput').value = 'Who tests?'; document.getElementById('ask').requestSubmit(); true`); await sleep(150);
      assert.strictEqual(await b.evaluate(`document.querySelector('#dayTabs [aria-selected=true]').dataset.tab`), 'questions'); assert.ok(await seen('#pane .th-wait'));
      assert.deepStrictEqual(jsErrors(b, await b.evaluate(SNAPSHOT)), []);
    });
    // PB-376 (owner 24.12): two panes in a wide window (each side keeps 380 px: the breakpoint is 768 px)
    const resize = async (w) => { await b.send('Emulation.setDeviceMetricsOverride', { width: w, height: 820, deviceScaleFactor: 1, mobile: false }); await sleep(300); };
    const box = (sel) => b.evaluate(`(() => { const r = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return { l: Math.round(r.left), r: Math.round(r.right), t: Math.round(r.top), b: Math.round(r.bottom), w: Math.round(r.width) }; })()`);
    const forget = () => b.evaluate(`['day_tab', 'day_right_off', 'day_split'].forEach((k) => localStorage.removeItem('pacenote.' + k)); true`);
    const prefPosts = (k) => b.evaluate(`window.__posts.filter((m) => m.action === 'pref' && m.k === ${JSON.stringify(k)}).map((m) => m.v)`);
    const manyCards = (n) => Array.from({ length: n }, (_, i) => ({ id: 'e' + i, kind: 'answer', who: 'Emily C.', question: 'Question ' + i + '?', say: 'Answer ' + i, at: Date.now() - (n - i + 5) * 60000, state: 'done', raw: {} }));
    const manyLines = (n) => Array.from({ length: n }, (_, i) => ({ speakerId: i % 2 ? 'me' : 'S1', text: 'Line number ' + i + ' of the call, long enough to take a row of its own in the transcript.' }));
    await forget();
    await day(1100, '?speech=1&call_lang=uk+en');
    await test('Daybook 1100 px: tips stay on the left, Speech, Brief, Transcript and Tasks are tabs on the right, no Tips tab', async () => {
      const tabs = await b.evaluate(`Array.from(document.querySelectorAll('#dayTabs [data-tab]')).map((x) => x.dataset.tab)`);
      assert.deepStrictEqual(tabs, ['speech', 'brief', 'transcript', 'onme']);
      assert.ok(await b.evaluate(`document.getElementById('dayR').contains(document.getElementById('dayTabs'))`), 'the tab strip is over the right side');
      assert.strictEqual(await b.evaluate(`document.getElementById('app').classList.contains('two')`), true);
      const views = { speech: '#daySpeech', brief: '#pane .brief', transcript: '#pane .tl', onme: '#pane .onme-item' };
      for (const t of Object.keys(views)) {
        await go(t);
        assert.ok(await seen('#hero') && await seen('#earlier .row') && await seen('#next, #stream'), `tips in sight on ${t}`);
        for (const [k, sel] of Object.entries(views)) assert.strictEqual(await seen(sel), k === t, `${k} while ${t} is picked`);
        const L = await box('#dayL'), Rr = await box('#dayR'), hero = await box('#hero'), tab = await box('#dayTabs');
        assert.ok(L.w >= 380 && Rr.w >= 380, `each side keeps 380 px (${L.w}, ${Rr.w})`);
        assert.ok(hero.r <= L.r && tab.l >= L.r, 'tips left, tabs right');
      }
      assert.strictEqual(await b.evaluate(`document.querySelectorAll('#earlier .dayfold').length`), 0, 'the earlier tips are listed, not folded');
      assert.strictEqual(await b.evaluate(`document.querySelectorAll('#earlier .row').length > 0`), true);
      // the head, the question field and Help stay one row for the whole window
      const ask = await box('#ask'), L = await box('#dayL'), Rr = await box('#dayR'), head = await box('header.bar'), help = await box('#helpBtn'), inp = await box('#askInput');
      assert.ok(ask.w >= 1080 && ask.t >= Math.max(L.b, Rr.b) - 1, `the question row spans the window (${ask.w})`);
      assert.ok(Math.abs(help.t - inp.t) < 30 && help.r <= ask.r, 'the question field and Help share a row');
      assert.ok(head.w >= 1090 && head.b <= L.t + 1 && head.b <= Rr.t + 1, 'one head over both sides');
      for (const id of ['timer', 'langBtn', 'micBtn', 'pauseBtn', 'bulbBtn', 'recCtl', 'moreBtn', 'endBtn', 'askInput', 'helpBtn', 'dayRtog']) assert.ok(await seen('#' + id), id);
      assert.ok(await b.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'no horizontal overflow');
      assert.deepStrictEqual(jsErrors(b, await b.evaluate(SNAPSHOT)), []);
    });
    await test('Daybook: the breakpoint is 768 px, below it the tabs are as before with Tips', async () => {
      await resize(768); assert.strictEqual(await b.evaluate(`document.getElementById('app').classList.contains('two')`), true, '768 px is two panes');
      const L = await box('#dayL'), Rr = await box('#dayR'); assert.ok(L.w >= 380 && Rr.w >= 380, `${L.w} and ${Rr.w} at 768`);
      await resize(767); assert.strictEqual(await b.evaluate(`document.getElementById('app').classList.contains('two')`), false, '767 px is one view');
      assert.strictEqual(await b.evaluate(`document.querySelector('#dayTabs [data-tab="tips"]') !== null && document.getElementById('dayTabs').parentNode.id === 'shell'`), true);
      await resize(1100);
    });
    await test('Daybook: crossing the breakpoint keeps the tab, the transcript scroll, the typed text and the focus', async () => {
      await b.evaluate(`window.LiveTips.setState({ transcript: ${JSON.stringify(manyLines(60))} }); true`);
      await go('transcript');
      // the divider is placed so that the right side is 700 px wide: the same as the one-view pane at 700 px, so the lines wrap alike
      await b.evaluate(`(() => { const d = document.getElementById('dayDiv'); d.setPointerCapture = () => {}; const a = document.getElementById('app').getBoundingClientRect().left;
        d.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 1, bubbles: true, cancelable: true, clientX: a + 396 }));
        d.dispatchEvent(new PointerEvent('pointermove', { pointerId: 1, bubbles: true, clientX: a + 396 }));
        d.dispatchEvent(new PointerEvent('pointerup', { pointerId: 1, bubbles: true })); return true; })()`);
      assert.strictEqual((await box('#dayR')).w, 700);
      await b.evaluate(`(() => { const p = document.querySelector('#pane .panebody'); p.scrollTop = 140; p.dispatchEvent(new Event('scroll')); const i = document.getElementById('askInput'); i.focus(); i.value = 'Mike asked about'; return true; })()`); await sleep(120);
      const before = await b.evaluate(`document.querySelector('#pane .panebody').scrollTop`); assert.ok(before > 100, 'the transcript is scrolled up: ' + before);
      // the line at the top of the view (the lines re-wrap in a wider or narrower side, so the pixels move, the reading place does not)
      const topLine = `(() => { const p = document.querySelector('#pane .panebody'), pr = p.getBoundingClientRect(), ls = Array.from(p.querySelectorAll('.tl')); return ls.findIndex((e) => e.getBoundingClientRect().bottom > pr.top + 1); })()`;
      const line0 = await b.evaluate(topLine); assert.ok(line0 > 0);
      try {
        for (const w of [700, 1100, 520, 1000]) {
          await resize(w);
          const s = await b.evaluate(`({ tab: document.querySelector('#dayTabs [aria-selected=true]').dataset.tab, typed: document.getElementById('askInput').value, focus: document.activeElement.id })`);
          assert.strictEqual(s.tab, 'transcript', `tab at ${w}`); assert.strictEqual(s.typed, 'Mike asked about', `typed text at ${w}`);
          assert.strictEqual(s.focus, 'askInput', `focus at ${w}`);
          if (w === 700 || w === 1100) assert.strictEqual(await b.evaluate(`document.querySelector('#pane .panebody').scrollTop`), before, `scroll position at ${w}`);
          else assert.ok(Math.abs((await b.evaluate(topLine)) - line0) <= 3, `the reading place at ${w}`);
        }
      } finally { await resize(1100); await b.evaluate(`document.getElementById('dayDiv').dispatchEvent(new MouseEvent('dblclick', { bubbles: true })); true`); await forget(); }
      await go('brief'); await resize(700);
      assert.strictEqual(await b.evaluate(`document.querySelector('#dayTabs [aria-selected=true]').dataset.tab`), 'brief', 'a tab picked in two panes stays in one view');
      await resize(1100); assert.strictEqual(await b.evaluate(`document.querySelector('#dayTabs [aria-selected=true]').dataset.tab`), 'brief');
      await b.evaluate(`document.getElementById('askInput').value = ''; true`);
    });
    await test('Daybook: a new tip never moves the transcript, a new line never moves the tips, each side scrolls on its own', async () => {
      await resize(1100); await b.evaluate(`window.LiveTips.setState({ cards: ${JSON.stringify(manyCards(40))} }); true`); await go('transcript');
      await b.evaluate(`(() => { const p = document.querySelector('#pane .panebody'); p.scrollTop = 140; p.dispatchEvent(new Event('scroll')); document.getElementById('stream').scrollTop = 200; return true; })()`); await sleep(100);
      const s0 = await b.evaluate(`({ pane: document.querySelector('#pane .panebody').scrollTop, stream: document.getElementById('stream').scrollTop, hero: document.getElementById('hero').textContent })`);
      assert.ok(s0.pane > 100 && s0.stream > 100, JSON.stringify([s0.pane, s0.stream]));
      await b.evaluate(`window.LiveTips.setState({ cards: [{ id: 'fresh1', kind: 'answer', who: 'Emily C.', question: 'Fresh tip?', say: 'A brand new tip', at: Date.now(), state: 'active', raw: {} }].concat(${JSON.stringify(manyCards(40))}) }); true`); await sleep(150);
      const s1 = await b.evaluate(`({ pane: document.querySelector('#pane .panebody').scrollTop, hero: document.getElementById('hero').textContent })`);
      assert.notStrictEqual(s1.hero, s0.hero, 'the new tip is in the hero'); assert.strictEqual(s1.pane, s0.pane, 'the transcript did not move');
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .panebody').scrollHeight > document.querySelector('#pane .panebody').clientHeight`), true);
      const st = await b.evaluate(`document.getElementById('stream').scrollTop;`);
      await b.evaluate(`window.LiveTips.setState({ transcript: ${JSON.stringify(manyLines(70))} }); true`); await sleep(150);
      assert.strictEqual(await b.evaluate(`document.getElementById('stream').scrollTop`), st, 'the tips did not move');
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .panebody').scrollTop`), s0.pane, 'a transcript that is not followed stays');
      await b.evaluate(`document.querySelector('#pane [data-act="follow"]').click(); true`); await sleep(120);
      assert.strictEqual(await b.evaluate(`(() => { const p = document.querySelector('#pane .panebody'); return Math.abs(p.scrollHeight - p.clientHeight - p.scrollTop) < 3; })()`), true, 'Jump to latest still works');
    });
    await test('Daybook: the divider moves with the mouse and the arrow keys, double click resets, the place is remembered', async () => {
      await forget(); await day(1100, '');
      const dv = await b.evaluate(`(() => { const d = document.getElementById('dayDiv'); return { role: d.getAttribute('role'), o: d.getAttribute('aria-orientation'), tab: d.tabIndex, label: d.getAttribute('aria-label'), now: +d.getAttribute('aria-valuenow'), min: +d.getAttribute('aria-valuemin'), max: +d.getAttribute('aria-valuemax') }; })()`);
      assert.deepStrictEqual([dv.role, dv.o, dv.tab, dv.min], ['separator', 'vertical', 0, 380]); assert.ok(dv.label && dv.max >= 700);
      const half = (await box('#dayL')).w; assert.ok(Math.abs(half - 546) <= 2, 'half and half at the start: ' + half); assert.strictEqual(dv.now, half);
      const key = (k) => b.evaluate(`document.getElementById('dayDiv').dispatchEvent(new KeyboardEvent('keydown', { key: '${k}', bubbles: true, cancelable: true })); true`);
      await key('ArrowRight'); await sleep(60); assert.strictEqual((await box('#dayL')).w, half + 24);
      assert.strictEqual(await b.evaluate(`+document.getElementById('dayDiv').getAttribute('aria-valuenow')`), half + 24);
      await key('ArrowLeft'); await key('ArrowLeft'); await sleep(60); assert.strictEqual((await box('#dayL')).w, half - 24);
      for (let i = 0; i < 30; i++) await key('ArrowLeft'); await sleep(60);
      assert.strictEqual((await box('#dayL')).w, 380, 'the left side keeps 380 px'); assert.ok((await box('#dayR')).w >= 380);
      for (let i = 0; i < 60; i++) await key('ArrowRight'); await sleep(60);
      assert.ok((await box('#dayR')).w >= 380, 'the right side keeps 380 px: ' + (await box('#dayR')).w);
      assert.strictEqual(await b.evaluate('document.documentElement.scrollWidth <= innerWidth'), true);
      // the mouse
      await b.evaluate(`(() => { const d = document.getElementById('dayDiv'); d.setPointerCapture = () => {}; const a = document.getElementById('app').getBoundingClientRect().left;
        d.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 1, bubbles: true, cancelable: true, clientX: a + 500 }));
        d.dispatchEvent(new PointerEvent('pointermove', { pointerId: 1, bubbles: true, clientX: a + 450 }));
        d.dispatchEvent(new PointerEvent('pointerup', { pointerId: 1, bubbles: true })); return true; })()`); await sleep(80);
      assert.ok(Math.abs((await box('#dayL')).w - 446) <= 2, 'dragged to 446: ' + (await box('#dayL')).w);
      assert.strictEqual((await prefPosts('day_split')).pop(), String((await box('#dayL')).w), 'the place goes to the prefs');
      // a window narrower than the saved place clamps it, a reload keeps it
      await openQ(1100, ''); await b.evaluate(`window.LiveTips.setStyle('daybook'); true`); await sleep(200);
      assert.ok(Math.abs((await box('#dayL')).w - 446) <= 2, 'remembered after a reload: ' + (await box('#dayL')).w);
      await resize(800); assert.ok((await box('#dayL')).w >= 380 && (await box('#dayR')).w >= 380, 'clamped in a narrower window');
      await resize(1100);
      await b.evaluate(`document.getElementById('dayDiv').dispatchEvent(new MouseEvent('dblclick', { bubbles: true })); true`); await sleep(80);
      assert.ok(Math.abs((await box('#dayL')).w - 546) <= 2, 'double click: half and half'); assert.strictEqual((await prefPosts('day_split')).pop(), '');
      assert.ok(await b.evaluate(`document.getElementById('dayDiv').tabIndex === 0`));
      await forget();
    });
    await test('Daybook: one button hides and shows the right side, the last tab and Close are remembered', async () => {
      await forget(); await day(1100, '');
      await go('onme'); assert.deepStrictEqual(await prefPosts('day_tab'), ['onme']);
      const tog = () => b.evaluate(`(() => { const t = document.getElementById('dayRtog'); return { e: t.getAttribute('aria-expanded'), l: t.getAttribute('aria-label'), c: t.getAttribute('aria-controls') }; })()`);
      const t0 = await tog(); assert.deepStrictEqual([t0.e, t0.c], ['true', 'dayR']);
      await b.evaluate(`document.getElementById('dayRtog').click(); true`); await sleep(120);
      assert.strictEqual(await seen('#dayR'), false); assert.strictEqual(await seen('#pane'), false);
      const t1 = await tog(); assert.strictEqual(t1.e, 'false'); assert.notStrictEqual(t1.l, t0.l);
      assert.ok((await box('#dayL')).w >= 1000, 'the tips take the window: ' + (await box('#dayL')).w);
      assert.deepStrictEqual(await prefPosts('day_right_off'), ['1']);
      // nothing is drawn for the hidden side
      const muts = await b.evaluate(`(async () => { let n = 0; const o = new MutationObserver((m) => { n += m.length; }); ['pane', 'daySpeech', 'dayTabs'].forEach((id) => o.observe(document.getElementById(id), { childList: true, subtree: true, characterData: true, attributes: true }));
        for (let i = 0; i < 6; i++) { window.LiveTips.setState({ transcript: ${JSON.stringify(manyLines(5))}.concat([{ speakerId: 'me', text: 'x'.repeat(i + 1) }]) }); await new Promise((r) => setTimeout(r, 30)); } o.disconnect(); return n; })()`);   // the agenda strip is drawn as in any view; the panel, the speech and the tabs are not
      assert.strictEqual(muts, 0, 'the hidden side was redrawn ' + muts + ' times');
      // a question opens Questions and shows the side again
      await b.evaluate(`document.getElementById('askInput').value = 'Who tests?'; document.getElementById('ask').requestSubmit(); true`); await sleep(150);
      assert.strictEqual(await seen('#dayR'), true); assert.strictEqual(await b.evaluate(`document.querySelector('#dayTabs [aria-selected=true]').dataset.tab`), 'questions');
      assert.deepStrictEqual((await prefPosts('day_right_off')).slice(-1), ['']);
      // Cmd+Shift+T closes the open transcript view (hides the side) and opens it again
      const T = `document.dispatchEvent(new KeyboardEvent('keydown', { key: 't', metaKey: true, shiftKey: true, bubbles: true })); true`;
      await go('transcript'); await b.evaluate(T); await sleep(100); assert.strictEqual(await seen('#dayR'), false, 'closed');
      await b.evaluate(T); await sleep(100); assert.strictEqual(await seen('#pane .tl'), true, 'opened again'); assert.ok(await seen('#hero'));
      // the last tab is remembered: a new page opens on it
      await openQ(1100, ''); await b.evaluate(`window.LiveTips.setStyle('daybook'); true`); await sleep(200);
      assert.strictEqual(await b.evaluate(`document.querySelector('#dayTabs [aria-selected=true]').dataset.tab`), 'transcript');
      await forget();
    });
    await test('Daybook: two panes cost no more to draw than one view (Dark and Light, English and Ukrainian too)', async () => {
      await forget(); await day(1100, '?speech=1');
      const run = (w) => b.evaluate(`(async () => { const n = []; for (let i = 0; i < 40; i++) { const t0 = performance.now(); window.LiveTips.setState({ transcript: ${JSON.stringify(manyLines(30))}.concat([{ speakerId: 'me', text: 'tick ' + i }]) }); n.push(performance.now() - t0); } n.sort((a, c) => a - c); return n[20]; })()`);
      await go('transcript'); const two = await run(1100);
      await resize(700); await go('transcript'); const one = await run(700);
      assert.ok(two <= one * 1.5 + 4, `two panes ${two.toFixed(2)} ms vs one view ${one.toFixed(2)} ms`);
      await resize(1100);
      for (const [theme, lang] of [['dark', 'uk'], ['light', 'uk'], ['dark', 'en'], ['light', 'en']]) {
        await b.evaluate(`window.LiveTips.setTheme('${theme}'); window.LiveTips.setLang('${lang}'); true`); await sleep(150);
        assert.strictEqual(await b.evaluate(`document.documentElement.dataset.theme`), theme);
        for (const id of ['#dayRtog', '#dayDiv', '#dayTabs', '#pane']) assert.ok(await seen(id), id + ' in ' + theme + ' ' + lang);
        assert.ok((await box('#dayL')).w >= 380 && ((await seen('#hero')) || (await seen('#empty')) || (await seen('#earlier .row'))), 'the left side in ' + theme + ' ' + lang);   // setLang makes the feed draw its own cards again
        assert.ok((await b.evaluate(`document.getElementById('dayRtog').getAttribute('aria-label')`)).length > 3);
        if (lang === 'uk') assert.ok(/[а-яіїє]/i.test(await b.evaluate(`document.getElementById('dayDiv').getAttribute('aria-label')`)));
      }
      await b.evaluate(`window.LiveTips.setTheme('auto'); window.LiveTips.setLang('en'); true`);
    });
    await test('Daybook: a failed preparation shows its strip over the right side, and Help keeps a brief edit', async () => {
      await forget(); await day(1100, '');
      await b.evaluate(`window.LiveTips.setState({ call: { state: 'live', tipsOff: false, prep: 'failed', prepInfo: {} } }); true`); await go('transcript'); await sleep(120);
      assert.strictEqual(await seen('#briefBar'), true, 'the strip of a failed preparation on the Transcript tab');
      await b.evaluate(`window.LiveTips.setState({ call: { state: 'live', tipsOff: false, prep: 'none', prepInfo: {} } }); true`); await sleep(120);
      assert.strictEqual(await seen('#briefBar'), false, 'no strip on Transcript otherwise'); await go('brief');
      assert.strictEqual(await seen('#briefBar'), true, 'the strip belongs to Brief');
      await b.evaluate(`document.getElementById('dayRtog').click(); true`); await sleep(100);
      assert.strictEqual(await seen('#briefBar'), false, 'hidden with the right side'); await b.evaluate(`document.getElementById('dayRtog').click(); true`); await sleep(100);
      const ed = await b.evaluate(`(() => { const e = document.querySelector('#pane [data-act="brief-edit"]'); if (e) e.click(); return !!e; })()`); await sleep(100);
      if (ed) {
        await b.evaluate(`document.getElementById('helpBtn').click(); true`); await sleep(100);
        assert.strictEqual(await b.evaluate(`!!document.querySelector('#pane textarea, #pane [contenteditable="true"], #pane [data-edit]')`), true, 'Help kept the brief edit');
      }
      await forget();
    });
    await test('Daybook: the presentation split and the card view stay as they are at 1100 px', async () => {
      await openQ(1100, '?mode=presentation'); await b.evaluate(`window.LiveTips.setStyle('daybook'); true`); await sleep(200);
      assert.strictEqual(await b.evaluate(`document.getElementById('app').classList.contains('two')`), true);
      await b.evaluate(`document.querySelector('[data-act="dk-split"]').click(); true`); await sleep(300);
      assert.deepStrictEqual(await b.evaluate(`[document.getElementById('app').classList.contains('pm-split'), document.getElementById('app').classList.contains('two')]`), [true, false], 'the split view has no two panes');
      assert.ok(await seen('#present'));
      await b.evaluate(`document.querySelector('[data-act="dk-split"]').click(); true`); await sleep(300);
      assert.deepStrictEqual(await b.evaluate(`[document.getElementById('app').classList.contains('pm-split'), document.getElementById('app').classList.contains('two')]`), [false, true]);
      await openQ(1100, '?mode=card'); await b.evaluate(`window.LiveTips.setStyle('daybook'); true`); await sleep(200);
      assert.deepStrictEqual(await b.evaluate(`[document.body.classList.contains('card'), document.getElementById('app').classList.contains('two'), !!document.getElementById('dayL')]`), [true, false, false]);
      assert.ok(await seen('#tcard'));
    });
    await test('Daybook: another style puts every part back where it was', async () => {
      await day(1100, ''); await go('transcript'); await b.evaluate(`window.LiveTips.setStyle('broadsheet'); true`); await sleep(150);
      assert.deepStrictEqual(await b.evaluate(`[!!document.getElementById('dayTabs'), !!document.getElementById('daySpeech'), document.getElementById('pane').parentNode.id, document.getElementById('app').className, document.body.className]`), [false, false, 'app', 'app', '']);
      assert.ok(await seen('#hero') && await seen('#pane .tl') && await seen('#trBtn'));
    });
    await openQ(1100, '?state=ready&call_lang=uk+en');
    await test('Ready: the language chip is hidden', async () => {
      assert.strictEqual(await b.evaluate(`document.getElementById('langBtn').hidden`), true);
    });
    await openQ(600, '?mode=card');
    await test('compact card: a transcript icon before Expand and no language chip', async () => {
      const order = await b.evaluate(`Array.from(document.querySelectorAll('.tc-bar [data-act]')).map((x) => x.dataset.act)`);
      assert.ok(order.indexOf('card-transcript') >= 0 && order.indexOf('card-transcript') === order.indexOf('card-expand') - 1, order.join());
      assert.strictEqual(await b.evaluate(`document.querySelectorAll('.tc-bar .langbtn').length`), 0);
      await b.evaluate(`document.querySelector('[data-act=card-transcript]').click(); true`); await sleep(100);
      assert.ok((await b.evaluate(`window.__posts.map((m) => m.action)`)).includes('expand'));
    });

    // ---------- ask threads, B2 rest (spec 07.12): the small card creates a thread too ----------
    await openQ(600, '?mode=card');
    await test('card threads: a one-line field asks a thread (own id, no parent); an empty line posts nothing', async () => {
      assert.ok(await b.evaluate(`!!document.querySelector('#tcard form#cardAsk input#cardAskInput')`), 'field on the card');
      await b.evaluate(`window.__posts = []; document.getElementById('cardAskInput').value = '   '; document.getElementById('cardAsk').requestSubmit(); true`); await sleep(80);
      assert.strictEqual((await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread').length, 0, 'blank is ignored');
      await b.evaluate(`document.getElementById('cardAskInput').value = 'Was Stripe in Phase 2?'; document.getElementById('cardAsk').requestSubmit(); true`); await sleep(120);
      const posts = await b.evaluate(`window.__posts`);
      assert.ok(!posts.some((m) => m.action === 'ask'), 'no old ask');
      const th = posts.filter((m) => m.action === 'thread');
      assert.strictEqual(th.length, 1); assert.strictEqual(th[0].text, 'Was Stripe in Phase 2?');
      assert.ok(typeof th[0].id === 'string' && th[0].id.length >= 4 && !th[0].parent, 'own id, no parent');
    });
    await test('card threads: after asking the card says "Asked, answer in the Questions tab" with a link, and the field is gone', async () => {
      const txt = await b.evaluate(`(document.querySelector('#tcard .tc-asked') || {}).innerText || ''`);
      assert.ok(/Asked, answer in the Questions tab/.test(txt), 'state text: ' + txt);
      assert.ok(await b.evaluate(`!!document.querySelector('#tcard [data-act="card-open-thread"]')`), 'link');
      assert.ok(!(await b.evaluate(`!!document.getElementById('cardAskInput')`)), 'field replaced by the state');
    });
    await test('card threads: the link expands the window and the Questions tab opens on that thread', async () => {
      const id = (await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread')[0].id;
      await b.evaluate(`window.__posts = []; document.querySelector('#tcard [data-act="card-open-thread"]').click(); true`); await sleep(80);
      assert.ok((await b.evaluate(`window.__posts.map((m) => m.action)`)).includes('expand'), 'expand posted');
      await b.evaluate(`window.addThreadEvents([{ schema_version: 1, engine: 'app', kind: 'thread', at: '10:40:00', thread: '${id}', step: '${id}', event: 'status', status: 'searching', q: 'Was Stripe in Phase 2?' }]); window.LiveTips.setView('window'); true`); await sleep(200);
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .tab[aria-selected="true"]').dataset.tab`), 'questions');
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .thread').dataset.thread`), id);
    });
    await openQ(600, '?mode=card');
    await test('card threads: with other threads present, the link waits for the new thread instead of jumping to the first one', async () => {
      await b.evaluate(`window.addThreadEvents([{ schema_version: 1, engine: 'app', kind: 'thread', at: '10:40:00', thread: 'q1', step: 'q1', event: 'status', status: 'searching', q: 'Was Stripe in Phase 2?' }]); document.getElementById('cardAskInput').value = 'and the price sync?'; document.getElementById('cardAsk').requestSubmit(); true`); await sleep(120);
      const id = (await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread').pop().id;
      await b.evaluate(`document.querySelector('#tcard [data-act="card-open-thread"]').click(); window.LiveTips.setView('window'); true`); await sleep(200);
      assert.ok(await b.evaluate(`!!document.querySelector('#pane .th-wait')`), 'waiting for the new thread');
      assert.ok(!(await b.evaluate(`!!document.querySelector('#pane .thread[data-thread="q1"]')`)), 'not the first thread');
      await b.evaluate(`window.addThreadEvents([{ schema_version: 1, engine: 'app', kind: 'thread', at: '10:41:00', thread: '${id}', step: '${id}', event: 'status', status: 'searching', q: 'and the price sync?' }]); true`); await sleep(150);
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .thread').dataset.thread`), id);
    });
    await openQ(600, '?mode=card');
    await test('card threads: a half-typed question survives a redraw of the card', async () => {
      await b.evaluate(`document.getElementById('cardAskInput').dataset.old = '1'; document.getElementById('cardAskInput').focus(); document.getElementById('cardAskInput').value = 'and the pri'; window.LiveTips.setLang('en'); window.setStatus({ state: 'recording' }); true`); await sleep(150);
      assert.ok(!(await b.evaluate(`document.getElementById('cardAskInput').dataset.old`)), 'the field was really redrawn');
      assert.strictEqual(await b.evaluate(`document.getElementById('cardAskInput').value`), 'and the pri');
      assert.strictEqual(await b.evaluate(`document.activeElement && document.activeElement.id`), 'cardAskInput', 'focus kept');
    });
    await test('card threads: Ukrainian strings, and the card still has no script errors', async () => {
      await b.evaluate(`LiveTips.setLang('uk'); true`); await sleep(120);
      assert.ok(/Спитати|Запитай/.test(await b.evaluate(`document.getElementById('cardAskInput').placeholder + document.querySelector('#cardAsk button').textContent`)), 'uk field');
      await b.evaluate(`document.getElementById('cardAskInput').value = 'Чи був Stripe?'; document.getElementById('cardAsk').requestSubmit(); true`); await sleep(120);
      assert.ok(/відповідь у вкладці «Питання»/.test(await b.evaluate(`(document.querySelector('#tcard .tc-asked') || {}).innerText || ''`)), 'uk asked state');
      await b.evaluate(`LiveTips.setLang('en'); true`);
      assert.deepStrictEqual(jsErrors(b, await b.evaluate(SNAPSHOT)), []);
    });

    // ---------- ask threads, B2 (spec 07.12): the Questions tab ----------
    const TH = `(() => { const T = (o) => Object.assign({ schema_version: 1, engine: 'app', kind: 'thread', at: '10:40:00' }, o); return [
      T({ thread: 'q1', step: 'q1', event: 'status', status: 'searching', q: 'Was Stripe in Phase 2?' }),
      T({ thread: 'q1', step: 'q1', event: 'preliminary', preliminary: true, gist: 'No, Stripe was not in Phase 2' }),
      T({ thread: 'q1', step: 'q1', event: 'final', answered: true, short: 'Yes, Stripe subscriptions were in Phase 2', say: 'Yes, Stripe subscriptions were part of Phase 2.',
        details: 'Phase 2 covered subscriptions.\\n\\nThe price sync moved to Phase 3.', facts: [{ text: 'Stripe subscriptions in Phase 2', date: '2026-10-02', owner: 'Mike' }],
        sources: [{ ref: 'research/phase-2-scope.md', quote: 'Stripe subscriptions: in scope' }], route: 'api', model: 'claude-opus-5-5',
        replaces: 'preliminary', changed: { was: 'No, Stripe was not in Phase 2', now: 'Yes, Stripe subscriptions were in Phase 2' } }),
      T({ thread: 'q1', step: 'q1', event: 'status', status: 'found' }),
      T({ thread: 'q2', step: 'q2', event: 'status', status: 'searching', q: 'Budget left?' }),
      T({ thread: 'q2', step: 'q2', event: 'preliminary', preliminary: true, gist: 'About 40 hours' }),
      T({ thread: 'q2', step: 'q2', event: 'final', answered: false, short: 'Nothing on the budget in the folders', route: 'codex', model: 'codex/default', model_fixed: true }),
      T({ thread: 'q2', step: 'q2', event: 'status', status: 'not_found' }),
      T({ thread: 'q3', step: 'q3', event: 'status', status: 'searching', q: 'the price?' }),
      T({ thread: 'q3', step: 'q3', event: 'clarify', options: ['Phase 2 price', 'Pilot price'] }),
      T({ thread: 'q3', step: 'q3', event: 'status', status: 'clarify' }),
      T({ thread: 'q4', step: 'q4', event: 'status', status: 'searching', q: 'Who owns the rollout?' }),
      T({ thread: 'q4', step: 'q4', event: 'final', answered: false, error: 'server_sources_unavailable', route: 'api', model: 'claude-opus-5-5' }),
      T({ thread: 'q4', step: 'q4', event: 'status', status: 'failed' }),
      T({ thread: 'q5', step: 'q5', event: 'status', status: 'searching', q: 'When is the demo?' }),
      T({ thread: 'q5', step: 'q5', event: 'final', answered: false, error: 'the search took too long', route: 'code', model: 'sonnet' }),
      T({ thread: 'q5', step: 'q5', event: 'status', status: 'failed' })]; })()`;
    const qTab = `document.querySelector('#pane .tab[data-tab="questions"]')`;
    const openThread = async (id) => {
      await b.evaluate(`${qTab}.click(); true`); await sleep(120);
      await b.evaluate(`document.querySelector('#pane [data-act="thread-open"][data-thread="${id}"]').click(); true`); await sleep(120);
    };
    await open(b, 1100);
    // ---------- 08.12 (owner): the side tabs scroll sideways; Questions has its own field and numbered chips ----------
    const tabsEl = `document.querySelector('#pane .tabs')`;
    await test('tabs: a narrow pane keeps every tab in one row that scrolls sideways with the wheel, without a scrollbar', async () => {
      await b.evaluate(`document.querySelector('#pane .tab[data-tab="transcript"]').click(); document.getElementById('pane').style.setProperty('width', '200px'); document.getElementById('pane').style.setProperty('min-width', '200px'); true`); await sleep(150);
      const st = await b.evaluate(`(() => { const e = ${tabsEl}, cs = getComputedStyle(e); return { ox: cs.overflowX, sw: cs.scrollbarWidth, wrap: e.scrollWidth > e.clientWidth, rows: new Set(Array.from(e.querySelectorAll('.tab')).map((t) => t.offsetTop)).size }; })()`);
      assert.ok(st.ox === 'auto' || st.ox === 'scroll', 'overflow-x: ' + st.ox);
      assert.strictEqual(st.sw, 'none', 'no scrollbar');
      assert.ok(st.wrap, 'the tabs are wider than the pane here');
      assert.strictEqual(st.rows, 1, 'one row');
      await b.evaluate(`${tabsEl}.dispatchEvent(new WheelEvent('wheel', { deltaY: 120, bubbles: true, cancelable: true })); true`); await sleep(60);
      const left = await b.evaluate(`${tabsEl}.scrollLeft`);
      assert.ok(left > 0, 'the wheel moved the tabs: ' + left);
      await b.evaluate(`LiveTips.setLang('uk'); LiveTips.setLang('en'); true`); await sleep(150);
      assert.ok(await b.evaluate(`${tabsEl}.scrollLeft`) > 0, 'a redraw keeps where the tabs were scrolled');
      await b.evaluate(`document.querySelector('#pane .tab[data-tab="brief"]').click(); true`); await sleep(150);
      const vis = await b.evaluate(`(() => { const e = ${tabsEl}, t = e.querySelector('.tab[aria-selected="true"]'), a = e.getBoundingClientRect(), r = t.getBoundingClientRect(); return r.left >= a.left - 1 && r.right <= a.right + 1; })()`);
      assert.ok(vis, 'the picked tab is scrolled into view');
      await b.evaluate(`document.getElementById('pane').style.removeProperty('width'); document.getElementById('pane').style.removeProperty('min-width'); true`); await sleep(100);
    });
    await test('questions: with no threads the tab has its own field and the chips "1" and "+"', async () => {
      await b.evaluate(`window.__posts = []; document.querySelector('#pane .tab[data-tab="questions"]').click(); true`); await sleep(150);
      assert.ok(await b.evaluate(`!!document.querySelector('#pane #thInput')`), 'a field in the tab');
      const chips = await b.evaluate(`Array.from(document.querySelectorAll('#pane .thtabs .thtab')).map((x) => x.textContent.trim())`);
      assert.deepStrictEqual(chips, ['1', '+']);
      await b.evaluate(`document.getElementById('thInput').value = 'Who signs the pilot?'; document.getElementById('thForm').requestSubmit(); true`); await sleep(120);
      const th = (await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread');
      assert.strictEqual(th.length, 1); assert.strictEqual(th[0].text, 'Who signs the pilot?'); assert.ok(!th[0].parent, 'a new question, no parent');
      assert.ok(await b.evaluate(`!!document.querySelector('#pane .th-wait')`), 'waits for the answer');
      await b.evaluate(`window.__posts = []; document.querySelector('#pane .tab[data-tab="transcript"]').click(); true`); await sleep(120);
    });
    await test('threads: a typed question posts a thread with its own id, never the old ask, and the field is free again', async () => {
      await b.evaluate(`document.getElementById('askInput').value = 'Was Stripe in Phase 2?'; document.getElementById('ask').requestSubmit(); true`); await sleep(120);
      const posts = await b.evaluate(`window.__posts`);
      assert.ok(!posts.some((m) => m.action === 'ask'), 'no old ask');
      const th = posts.filter((m) => m.action === 'thread');
      assert.strictEqual(th.length, 1); assert.strictEqual(th[0].text, 'Was Stripe in Phase 2?');
      assert.ok(typeof th[0].id === 'string' && th[0].id.length >= 4, 'own id: ' + th[0].id); assert.ok(!th[0].parent);
      assert.strictEqual(await b.evaluate(`document.getElementById('askInput').value`), '');
    });
    await test('threads: the Questions tab sits with Transcript, On me and Brief, with the count of threads at work', async () => {
      await b.evaluate(`window.addThreadEvents(${TH}); true`); await sleep(150);
      assert.ok(await b.evaluate(`!!${qTab}`), 'Questions tab');
      assert.ok(/Questions · 1/.test(await b.evaluate(`${qTab}.textContent`)), 'one thread at work (clarify)');
      assert.ok(await b.evaluate(`!!${qTab}.querySelector('.newdot')`), 'a new answer marks the closed tab');
    });
    await test('threads: one sub-tab per thread with its status; opening the tab clears the mark', async () => {
      await b.evaluate(`${qTab}.click(); true`); await sleep(120);
      const subs = await b.evaluate(`Array.from(document.querySelectorAll('#pane [data-act="thread-open"]')).map((x) => x.dataset.thread + ':' + x.dataset.status)`);
      assert.deepStrictEqual(subs.sort(), ['q1:found', 'q2:not_found', 'q3:clarify', 'q4:failed', 'q5:failed']);
      assert.ok(!(await b.evaluate(`!!${qTab}.querySelector('.newdot')`)), 'the mark is gone');
    });
    await test('questions: the chips are numbered from the first question, "+" last; the question is in the tooltip', async () => {
      await b.evaluate(`document.querySelector('#pane [data-act="thread-open"][data-thread="q1"]').click(); true`); await sleep(120);
      const chips = await b.evaluate(`Array.from(document.querySelectorAll('#pane .thtabs .thtab')).map((x) => [x.textContent.trim(), x.dataset.thread || ''])`);
      assert.deepStrictEqual(chips.map((c) => c[0]), ['1', '2', '3', '4', '5', '+']);
      assert.deepStrictEqual(chips.slice(0, 5).map((c) => c[1]), ['q1', 'q2', 'q3', 'q4', 'q5']);
      assert.ok(/Was Stripe in Phase 2\?/.test(await b.evaluate(`document.querySelector('#pane [data-thread="q1"].thtab').title`)), 'tooltip');
      const ov = await b.evaluate(`getComputedStyle(document.querySelector('#pane .thtabs')).overflowX`);
      assert.ok(ov === 'auto' || ov === 'scroll', 'the chips scroll: ' + ov);
    });
    await test('questions: "+" opens a new chat; a question asked there starts a new thread', async () => {
      await b.evaluate(`window.__posts = []; document.querySelector('#pane [data-act="thread-new"]').click(); true`); await sleep(120);
      assert.ok(!(await b.evaluate(`!!document.querySelector('#pane .thread[data-thread]:not([data-thread=""])')`)), 'no old thread shown');
      assert.strictEqual(await b.evaluate(`document.getElementById('thInput').value`), '');
      assert.ok(await b.evaluate(`document.activeElement && document.activeElement.id === 'thInput'`), 'the field has focus');
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .thtab[aria-selected="true"]').textContent.trim()`), '6', 'the new chat is number 6');
      await b.evaluate(`document.getElementById('thInput').value = 'Who owns QA?'; document.getElementById('thForm').requestSubmit(); true`); await sleep(100);
      const th = (await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread');
      assert.strictEqual(th.length, 1); assert.ok(!th[0].parent, 'no parent'); assert.strictEqual(th[0].text, 'Who owns QA?');
    });
    await test('threads: the final answer shows short, say, details, facts and sources, and what changed', async () => {
      await openThread('q1');
      const body = await b.evaluate(`document.querySelector('#pane .thread').innerText`);
      for (const x of ['Yes, Stripe subscriptions were in Phase 2', 'Yes, Stripe subscriptions were part of Phase 2.', 'The price sync moved to Phase 3.',
        'Stripe subscriptions in Phase 2', 'Mike', 'research/phase-2-scope.md', 'Stripe subscriptions: in scope']) assert.ok(body.includes(x), 'shows: ' + x);
      assert.strictEqual(await b.evaluate(`document.querySelectorAll('#pane .thread .details p').length`), 2, 'details as paragraphs');
      const ch = await b.evaluate(`(document.querySelector('#pane .thread .changed') || {}).innerText || ''`);
      assert.ok(ch.includes('No, Stripe was not in Phase 2') && ch.includes('Yes, Stripe subscriptions were in Phase 2'), 'changed: ' + ch);
      assert.ok(!(await b.evaluate(`!!document.querySelector('#pane .thread .prelim')`)), 'no preliminary next to the final answer');
    });
    await test('threads: a click on a source asks the app to open it', async () => {
      await b.evaluate(`window.__posts = []; document.querySelector('#pane .thread [data-act="open-source"]').click(); true`); await sleep(80);
      assert.deepStrictEqual((await b.evaluate(`window.__posts`)).map((m) => [m.action, m.ref]), [['open-source', 'research/phase-2-scope.md']]);
    });
    await test('threads: a follow-up in the thread posts a step with the thread as parent', async () => {
      await b.evaluate(`window.__posts = []; document.getElementById('thInput').value = 'and the price sync?'; document.getElementById('thForm').requestSubmit(); true`); await sleep(80);
      const th = (await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread');
      assert.strictEqual(th.length, 1); assert.strictEqual(th[0].parent, 'q1'); assert.strictEqual(th[0].text, 'and the price sync?');
      assert.ok(th[0].id && th[0].id !== 'q1');
    });
    await test('threads: nothing found keeps the preliminary marked, and Codex says its model is fixed', async () => {
      await openThread('q2');
      assert.ok(/About 40 hours/.test(await b.evaluate(`(document.querySelector('#pane .thread .prelim') || {}).innerText || ''`)), 'preliminary shown, marked');
      assert.ok(await b.evaluate(`!!document.querySelector('#pane .thread .modelfixed')`), 'model fixed note');
    });
    await test('threads: a search that broke says so and never reads as not found (review PB-179 r3, B1)', async () => {
      await openThread('q4');
      const srv = await b.evaluate(`(document.querySelector('#pane .thread .th-error') || {}).innerText || ''`);
      assert.ok(/server are not available yet/.test(srv), 'server files: ' + srv);
      await openThread('q5');
      const err = await b.evaluate(`(document.querySelector('#pane .thread .th-error') || {}).innerText || ''`);
      assert.ok(/did not finish/.test(err), 'failed: ' + err);
      assert.ok(/Search failed/.test(await b.evaluate(`document.querySelector('#pane [data-act="thread-open"][data-thread="q5"]').getAttribute('aria-label')`)), 'status label');
      await openThread('q2');
      assert.ok(!(await b.evaluate(`!!document.querySelector('#pane .thread .th-error')`)), 'a plain not found has no error line');
    });
    await test('threads: a question too vague to search offers its readings as buttons that ask again in the thread', async () => {
      await openThread('q3');
      await b.evaluate(`window.__posts = []; document.querySelector('#pane .thread [data-act="thread-clarify"]').click(); true`); await sleep(80);
      const th = (await b.evaluate(`window.__posts`)).filter((m) => m.action === 'thread');
      assert.strictEqual(th.length, 1); assert.strictEqual(th[0].parent, 'q3'); assert.strictEqual(th[0].text, 'Phase 2 price');
    });
    await test('threads: the thin row in the feed opens its thread', async () => {
      await b.evaluate(`window.addItems([{ kind: 'thread_ref', thread: 'q2', q: 'Budget left?', t: '10:40:00', at: '10:40:00' }]); document.querySelector('#pane .tab[data-tab="transcript"]').click(); true`); await sleep(150);
      await b.evaluate(`document.querySelector('[data-act="open-thread"][data-thread="q2"]').click(); true`); await sleep(150);
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .tab[aria-selected="true"]').dataset.tab`), 'questions');
      assert.strictEqual(await b.evaluate(`document.querySelector('#pane .thread').dataset.thread`), 'q2');
    });
    await test('threads: Ukrainian labels and no script errors', async () => {
      await b.evaluate(`LiveTips.setLang('uk'); true`); await sleep(120);
      assert.ok(/Питання/.test(await b.evaluate(`${qTab}.textContent`)));
      await b.evaluate(`LiveTips.setLang('en'); true`);
      assert.deepStrictEqual(jsErrors(b, await b.evaluate(SNAPSHOT)), []);
    });
    // PB-294: LT_PREFS.unsupported (the Windows shell) hides what has nothing behind it; without it the page is as before.
    await test('no unsupported prefs (the Mac): nothing is hidden and no style is added', async () => {
      await open(b, 1100);
      assert.strictEqual(await b.evaluate(`!document.getElementById('platformLimits')`), true);
      assert.notStrictEqual(await b.evaluate(`getComputedStyle(document.getElementById('homeBtn')).display`), 'none');
    });
    const WIN_PREFS = { platform: 'windows', unsupported: { acts: ['home', 'liveprep', 'rec-menu'], menu: ['open-sheet', 'settings'], hide: ['#recCtl', '#projBar'] } };
    const { identifier } = await b.send('Page.addScriptToEvaluateOnNewDocument', { source: `window.LT_PREFS = ${JSON.stringify(WIN_PREFS)};` }).then((r) => r.result);
    await open(b, 1100);
    await test('windows prefs: the listed controls, menu items and boxes are hidden, the rest stays', async () => {
      assert.strictEqual(await b.evaluate(`getComputedStyle(document.getElementById('homeBtn')).display`), 'none');
      assert.strictEqual(await b.evaluate(`getComputedStyle(document.getElementById('recCtl')).display`), 'none');
      assert.strictEqual(await b.evaluate(`document.documentElement.dataset.platform`), 'windows');
      assert.notStrictEqual(await b.evaluate(`getComputedStyle(document.getElementById('pauseBtn')).display`), 'none');   // PB-405: mic and proactive tips moved into the three dots on Windows
      await b.evaluate(`document.getElementById('moreBtn').click(); true`); await sleep(120);
      const items = await b.evaluate(`[...document.querySelectorAll('#menu [data-act="menu"]')].filter((e) => getComputedStyle(e).display !== 'none').map((e) => e.dataset.item)`);
      assert.ok(items.length > 0 && !items.includes('open-sheet') && !items.includes('settings'), 'menu: ' + items);
      await b.evaluate(`document.getElementById('moreBtn').click(); true`);
    });
    await test('windows prefs: a click on a hidden control sends nothing to the shell', async () => {
      await b.evaluate(`window.__posts = []; document.getElementById('homeBtn').click(); true`); await sleep(80);
      assert.deepStrictEqual(await b.evaluate(`window.__posts.filter((m) => m.action === 'menu')`), []);
    });
    await test('windows prefs: a shown control still works (End call)', async () => {
      await b.evaluate(`window.__posts = []; document.querySelector('[data-act="end-call"]').click(); true`); await sleep(80);
      const p = await b.evaluate(`window.__posts.filter((m) => m.action === 'menu').map((m) => m.item)`);
      assert.deepStrictEqual(p, ['end-call']);
    });
    // the Windows shell calls these guarded (`window.toastMsg && ...`): a renamed hook would fail silently there
    await test('windows prefs: ask threads and tips reach the page through the hooks the shell calls', async () => {
      assert.strictEqual(await b.evaluate(`typeof window.toastMsg === 'function' && typeof window.addThreadEvents === 'function' && typeof window.addItems === 'function'`), true);
    });
    // Exactly the JS the shell sends for HELP NOW or a question without a Claude key (tips::no_engine_reply). The Rust
    // test help_and_questions_without_a_key_show_the_key_line_in_the_window checks these strings are its own output.
    const SHELL_NO_KEY = {
      en: ['window.toastMsg && window.toastMsg("Tips need a Claude API key. Add it in the main Pacenote window.")', /Claude API key/],
      uk: ['window.toastMsg && window.toastMsg("Для підказок потрібен ключ Claude API. Додайте його в головному вікні Pacenote.")', /ключ Claude API/],
    };
    for (const [lang, [js, want]] of Object.entries(SHELL_NO_KEY)) {
      await test(`windows prefs: the shell's no-key line (${lang}) shows in the window`, async () => {
        await b.evaluate(`LiveTips.setLang('${lang}'); ${js}; true`); await sleep(80);
        assert.ok(want.test(await b.evaluate(`document.getElementById('toast').textContent`)));
        assert.ok(/show/.test(await b.evaluate(`document.getElementById('toast').className`)));
      });
    }
    // The line when the engine did not start or stopped (tips::engine_failed_line); String.raw keeps its backslashes.
    const SHELL_ENGINE_FAILED = {
      en: [String.raw`window.toastMsg && window.toastMsg("Tips are not running for this call. The reason is in logs\\window.log and logs\\tips-engine.log.")`, /Tips are not running for this call/],
      uk: [String.raw`window.toastMsg && window.toastMsg("Підказки для цього дзвінка не працюють. Причина в logs\\window.log і logs\\tips-engine.log.")`, /не працюють/],
    };
    for (const [lang, [js, want]] of Object.entries(SHELL_ENGINE_FAILED)) {
      await test(`windows prefs: the shell's failed-engine line (${lang}) shows in the window`, async () => {
        await b.evaluate(`LiveTips.setLang('${lang}'); ${js}; true`); await sleep(80);
        const text = await b.evaluate(`document.getElementById('toast').textContent`);
        assert.ok(want.test(text) && /logs\\window\.log/.test(text), text);
      });
    }
    await b.evaluate(`LiveTips.setLang('en'); true`);
    await b.send('Page.removeScriptToEvaluateOnNewDocument', { identifier });

    // PB-312: the prefs the Windows shell really sends (the lists in tips.rs), so the test cannot drift from the shell.
    const RS = fs.readFileSync(path.join(__dirname, '../../win/app/src-tauri/src/tips.rs'), 'utf8');
    const rsList = (name) => [...(RS.match(new RegExp('pub const ' + name + ': &\\[&str\\] = &\\[([\\s\\S]*?)\\];')) || [, ''])[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
    const REAL_PREFS = { platform: 'windows', unsupported: { acts: rsList('UNSUPPORTED_ACTS'), menu: rsList('UNSUPPORTED_MENU'), hide: rsList('UNSUPPORTED_HIDE') } };
    // a control the shell acts on must not sit in a box that LT_PREFS.unsupported hides whole (fails if #briefBar is listed again)
    await test('windows prefs: no hidden box (unsupported.hide) holds the Correct context button', () => {
      assert.ok(REAL_PREFS.unsupported.hide.length > 0, 'lists parsed');
      assert.ok(!REAL_PREFS.unsupported.acts.includes('correct-context'), 'correct-context is listed unsupported');
      assert.ok(!REAL_PREFS.unsupported.hide.includes('#briefBar'), '#briefBar is hidden whole');
    });
    const { identifier: realId } = await b.send('Page.addScriptToEvaluateOnNewDocument', { source: `window.LT_PREFS = ${JSON.stringify(REAL_PREFS)};` }).then((r) => r.result);
    await open(b, 1100);
    const CC = `document.querySelector('#briefBar [data-act="correct-context"]')`;
    const visible = (sel) => `(() => { const e = ${sel}; if (!e) return false; for (let n = e; n && n !== document; n = n.parentElement) if (getComputedStyle(n).display === 'none' || n.hidden) return false; return e.getClientRects().length > 0; })()`;
    for (const prep of ['none', 'ready', 'failed']) {
      await test(`windows prefs: Correct context is visible in a live call (preparation ${prep}), the Prepare buttons and strip text are not`, async () => {
        await b.evaluate(`LiveTips.setState({ call: { state: 'live', tipsOff: false, prep: '${prep}', prepInfo: {} } }); true`); await sleep(120);
        assert.strictEqual(await b.evaluate(visible(CC)), true, 'button visible');
        assert.strictEqual(await b.evaluate(visible(`document.querySelector('#briefBar [data-act="liveprep"]')`)), false, 'Prepare button hidden');
        assert.strictEqual(await b.evaluate(visible(`document.querySelector('#briefBar .bb-main')`)), false, 'strip text hidden');
      });
    }
    await test('windows prefs: no empty strip while a preparation runs', async () => {
      await b.evaluate(`LiveTips.setState({ call: { state: 'live', tipsOff: false, prep: 'running', prepInfo: { progress: 0.3 } } }); true`); await sleep(120);
      assert.strictEqual(await b.evaluate(`getComputedStyle(document.getElementById('briefBar')).display`), 'none');
      await b.evaluate(`LiveTips.setState({ call: { state: 'live', tipsOff: false, prep: 'none', prepInfo: {} } }); true`); await sleep(120);
    });
    await test('windows prefs: Correct context fills the field, Enter posts the correction to the shell', async () => {
      await b.evaluate(`window.__posts = []; ${CC}.click(); true`); await sleep(80);
      assert.strictEqual(await b.evaluate(`document.getElementById('askInput').value`), '/context ');
      await b.evaluate(`document.getElementById('askInput').value = '/context Emily joins, not Mike'; document.getElementById('ask').requestSubmit(); true`); await sleep(80);
      const p = await b.evaluate(`window.__posts.filter((m) => m.action === 'correct-context')`);
      assert.deepStrictEqual(p.map((m) => m.text), ['Emily joins, not Mike']);
    });
    for (const [style, theme] of [['modern', 'light'], ['modern', 'dark'], ['classic', 'light'], ['classic', 'dark']]) {
      await test(`windows prefs: Correct context contrast is at least 4.5:1 (${style}, ${theme})`, async () => {
        await b.evaluate(`LiveTips.setStyle('${style}'); LiveTips.setTheme('${theme}'); true`); await sleep(150);
        const ratio = await b.evaluate(`(() => {
          // computed colors come as rgb(0..255) or, for color-mix and srgb tokens, color(srgb 0..1 / alpha); any other
          // format (display-p3, oklch, lab) fails the test instead of being misread (PB-312 round 1)
          const rgb = (c) => {
            let m = c.match(/^rgba?\\(([^)]*)\\)$/);
            if (m) return m[1].split(/[\\s,\\/]+/).filter(Boolean).map(Number);
            m = c.match(/^color\\(srgb ([^)]*)\\)$/);
            if (m) return m[1].split(/[\\s\\/]+/).filter(Boolean).map((x, i) => (i < 3 ? Number(x) * 255 : Number(x)));
            throw new Error('unknown color format: ' + c);
          };
          const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
          const el = ${CC};
          const fg = rgb(getComputedStyle(el).color);
          let bg = null;
          for (let n = el; n; n = n.parentElement) { const c = rgb(getComputedStyle(n).backgroundColor); if (c.length >= 3 && (c.length === 3 || c[3] === 1)) { bg = c; break; } }
          bg = bg || [255, 255, 255];
          const [a, b2] = [lum(fg), lum(bg)].sort((x, y) => y - x);
          return { r: (a + 0.05) / (b2 + 0.05), fg: fg.join(','), bg: bg.join(',') };
        })()`);
        assert.ok(ratio.r >= 4.5, `contrast ${ratio.r.toFixed(2)} (text ${ratio.fg}, background ${ratio.bg})`);
      });
    }
    await b.evaluate(`LiveTips.setStyle('modern'); LiveTips.setTheme('auto'); true`);
    await b.send('Page.removeScriptToEvaluateOnNewDocument', { identifier: realId });
    // PB-405: the tips window of the Windows client: one thing at a time. The head keeps On me, pause, End call and the
    // three dots, in every look; the rest is in the three dots; words and key names are Windows ones. Platform-gated: the
    // Mac block below checks that nothing changed there.
    const WIN_KEYS = { help: 'Ctrl+Alt+H', pause: 'Ctrl+Alt+P', mute: 'Ctrl+Alt+M' };
    const WIN405 = { platform: 'windows', keys: WIN_KEYS, unsupported: REAL_PREFS.unsupported };
    const { identifier: id405 } = await b.send('Page.addScriptToEvaluateOnNewDocument', { source: `window.LT_PREFS = ${JSON.stringify(WIN405)};` }).then((r) => r.result);
    await open(b, 1100);
    const LIVE405 = `LiveTips.setState({ call: { state: 'live', startedAt: Date.now() - 65000, paused: false, micOff: false, tipsOff: false, prep: 'none', prepInfo: {} } }); true`;
    const shown405 = `(() => { const out = []; document.querySelectorAll('header.bar button, header.bar [role=button]').forEach((e) => { let ok = true; for (let n = e; n && n !== document; n = n.parentElement) if (getComputedStyle(n).display === 'none' || n.hidden) { ok = false; break; } if (ok && e.getClientRects().length) out.push(e.id || e.dataset.act || e.className); }); return out; })()`;
    for (const style of ['daybook', 'broadsheet', 'classic']) {
      await test(`windows head (${style}): only On me, pause, End call and the three dots are buttons; the rest is in the menu`, async () => {
        await b.evaluate(`LiveTips.setStyle('${style}'); ${LIVE405}`); await sleep(150);
        const ids = await b.evaluate(shown405);
        for (const want of ['pauseBtn', 'endBtn', 'moreBtn']) assert.ok(ids.includes(want), `${want} missing: ${ids}`);
        const extra = ids.filter((x) => !['pauseBtn', 'endBtn', 'moreBtn', 'onmeBtn'].includes(x));
        assert.deepStrictEqual(extra, [], 'extra buttons in the head: ' + extra);
        if (await b.evaluate(`!document.getElementById('onmeBtn').hidden`)) assert.ok(ids.includes('onmeBtn'), 'On me has open items but is not shown');
      });
    }
    await b.evaluate(`LiveTips.setStyle('daybook'); ${LIVE405}`); await sleep(150);
    const menuItems405 = async () => { await b.evaluate(`document.getElementById('moreBtn').click(); true`); await sleep(100); const r = await b.evaluate(`[...document.querySelectorAll('#menu [data-act="menu"]')].map((e) => ({ item: e.dataset.item, text: e.textContent }))`); return r; };
    await test('windows menu: every control moved out of the head is in the three dots, with its state in the words', async () => {
      const items = await menuItems405(); const names = items.map((i) => i.item);
      for (const want of ['mute', 'proactive', 'lang-menu', 'rec-start-video', 'rec-start-audio', 'transcript', 'home']) assert.ok(names.includes(want), `${want} missing: ${names}`);
      assert.ok(/Turn mic off/.test(items.find((i) => i.item === 'mute').text), items.find((i) => i.item === 'mute').text);
      await b.evaluate(`document.getElementById('moreBtn').click(); true`);
    });
    await test('windows menu: a moved control acts (mute, proactive tips, Record the sound and the screen)', async () => {
      await menuItems405();
      await b.evaluate(`document.querySelector('#menu [data-item="mute"]').click(); true`); await sleep(100);
      assert.strictEqual(await b.evaluate(`document.getElementById('micBtn').getAttribute('aria-pressed')`), 'true');
      await b.evaluate(`LiveTips.toggleMute(); true`); await sleep(60);
      const was = await b.evaluate(`document.getElementById('bulbBtn').getAttribute('aria-pressed')`);
      await menuItems405(); await b.evaluate(`document.querySelector('#menu [data-item="proactive"]').click(); true`); await sleep(100);
      assert.notStrictEqual(await b.evaluate(`document.getElementById('bulbBtn').getAttribute('aria-pressed')`), was);
      await menuItems405(); await b.evaluate(`window.__posts = []; document.querySelector('#menu [data-item="rec-start-video"]').click(); true`); await sleep(100);
      assert.deepStrictEqual(await b.evaluate(`window.__posts.filter((m) => m.action === 'rec').map((m) => m.a + ':' + m.kind)`), ['start:video']);
      assert.deepStrictEqual(await b.evaluate(`window.__posts.filter((m) => m.action === 'menu')`), [], 'a moved item must not reach the shell as a menu item');
    });
    await test('windows menu: the call language opens its own list from the three dots', async () => {
      await menuItems405(); await b.evaluate(`document.querySelector('#menu [data-item="lang-menu"]').click(); true`); await sleep(150);
      assert.strictEqual(await b.evaluate(`!document.getElementById('langMenu').hidden`), true);
      await b.evaluate(`document.getElementById('langMenu').hidden = true; true`);
    });
    for (const lang of ['en', 'uk']) {
      await test(`windows words (${lang}): Screen recording and the audio problem never say Recording and Not recording together`, async () => {
        await b.evaluate(`LiveTips.setLang('${lang}'); LiveTips.setState({ rec: { state: 'recording', kind: 'video', elapsed: 755, source: '' }, sys: { kind: 'notRecording', mic: 0, call: 0, at: '12:00' } }); true`); await sleep(150);
        const head = await b.evaluate(`document.getElementById('recCtl').textContent`), sys = await b.evaluate(`document.getElementById('sys').textContent`);
        const screenWord = lang === 'en' ? /Screen recording/ : /Запис екрана/, bad = lang === 'en' ? /not recording|recording/i : /Запис не йде|запис/i;
        assert.ok(screenWord.test(head) && /12:35/.test(head), 'head: ' + head);
        const problem = await b.evaluate(`document.getElementById('sys').textContent`);
        assert.ok(!bad.test(problem), 'the problem line must not use the recording word: ' + problem);
        assert.ok(await b.evaluate(`getComputedStyle(document.getElementById('recCtl')).display !== 'none' && !document.querySelector('#recCtl .recstart') || getComputedStyle(document.querySelector('#recCtl .recstart')).display === 'none'`), 'the idle record button is not in the head');
        assert.ok(await b.evaluate(`!!document.querySelector('#recCtl .pill svg')`), 'the screen recording has its own mark (not the round dot)');
      });
    }
    await b.evaluate(`LiveTips.setLang('en'); LiveTips.setState({ rec: { state: 'off', kind: 'video', elapsed: 0, source: '' }, sys: null }); true`);
    await test('windows keys: no Mac sign in any shown text, title or label (menu open), the Windows names are there', async () => {
      await menuItems405();
      const bad = await b.evaluate(`(() => { const out = []; const vis = (e) => { for (let n = e; n && n !== document; n = n.parentElement) if (getComputedStyle(n).display === 'none' || n.hidden) return false; return true; };
        document.querySelectorAll('body *').forEach((e) => { if (!vis(e)) return; for (const t of [e.title, e.getAttribute('aria-label'), e.children.length ? '' : e.textContent]) if (t && /[\\u2318\\u2325\\u2303\\u21E7]/.test(t)) out.push(e.id || e.className || e.tagName); }); return out; })()`);
      assert.deepStrictEqual(bad, []);
      assert.ok(/Ctrl\+Alt\+M/.test(await b.evaluate(`document.querySelector('#menu [data-item="mute"]').textContent`)));
      assert.ok(/Ctrl\+Alt\+P/.test(await b.evaluate(`document.getElementById('pauseBtn').title`)));
      assert.ok(!/undefined/.test(await b.evaluate(`document.getElementById('menu').textContent`)));
      await b.evaluate(`LiveTips.setKeys({ transcript: '\\u2318\\u21E7T', help: 'Ctrl+Shift+F9' }); true`); await sleep(60);
      assert.ok(!/[⌘⌥⌃⇧]/.test(await b.evaluate(`document.getElementById('trBtn').title + document.getElementById('menu').textContent`)), 'setKeys with a Mac sign');
      await b.evaluate(`document.getElementById('moreBtn').click(); true`);
    });
    await test('windows tip card: a tall tip scrolls inside its card with a visible sign, the card fits the window', async () => {
      await b.send('Emulation.setDeviceMetricsOverride', { width: 520, height: 420, deviceScaleFactor: 1, mobile: false });
      const long = Array.from({ length: 60 }, (_, i) => 'Point ' + i + ' about the plan').join('. ');
      await b.evaluate(`window.addItems([{ id: 'long405', type: 'tip', kind: 'tip', key: 'Long tip', say: ${JSON.stringify(long)}, why: ${JSON.stringify(long)}, at: Date.now() / 1000 }]); LiveTips.setState({ ui: { heroOverride: null } }); true`); await sleep(300);
      const r = await b.evaluate(`(() => { const h = document.getElementById('hero'), s = document.getElementById('stream'); if (h.hidden) return { hidden: true }; const hb = h.getBoundingClientRect(), sb = s.getBoundingClientRect();
        return { fits: hb.bottom <= sb.bottom + 1, scrolls: h.scrollHeight > h.clientHeight + 1, sign: h.dataset.more === '1', after: getComputedStyle(h, '::after').content, oy: getComputedStyle(h).overflowY }; })()`);
      assert.ok(!r.hidden, 'the long tip is not the hero');
      assert.ok(r.fits, 'the card fits the window'); assert.ok(r.scrolls && /auto|scroll/.test(r.oy), JSON.stringify(r)); assert.ok(r.sign && r.after !== 'none', JSON.stringify(r));
      await b.send('Emulation.setDeviceMetricsOverride', { width: 1100, height: 820, deviceScaleFactor: 1, mobile: false });
    });
    await test('windows menu: a click on any moved item closes the menu', async () => {
      await b.evaluate(`LiveTips.setState({ rec: { state: 'recording', kind: 'video', elapsed: 5, source: '' } }); true`);
      for (const item of ['rec-pause', 'rec-source', 'rec-settings', 'rec-stop', 'proactive', 'mute', 'lang-menu']) {
        await menuItems405(); await b.evaluate(`document.querySelector('#menu [data-item="${item}"]').click(); true`); await sleep(80);
        assert.strictEqual(await b.evaluate(`document.getElementById('menu').hidden`), true, `${item} left the menu open`);
        await b.evaluate(`LiveTips.toggleMute && 0; document.getElementById('langMenu').hidden = true; true`);
        if (item === 'mute') await b.evaluate(`LiveTips.toggleMute(); true`);
        if (item === 'lang-menu') await b.evaluate(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); true`);
      }
      await b.evaluate(`LiveTips.setState({ rec: { state: 'off', kind: 'video', elapsed: 0, source: '' } }); true`);
    });
    await test('windows menu: the AI status and the Deal chip are in the three dots when there is something to open', async () => {
      await b.evaluate(`LiveTips.setState({ ai: { level: 'warn' }, deal: { chip: true, name: 'BANT', known: 2, total: 4, criteria: [] } }); true`); await sleep(100);
      const names = (await menuItems405()).map((i) => i.item);
      assert.ok(names.includes('ai-open') && names.includes('deal'), names + '');
      await b.evaluate(`document.getElementById('moreBtn').click(); LiveTips.setState({ ai: null, deal: null }); true`);
    });
    await test('windows menu: the last item (Settings) is reachable in a short window', async () => {
      await b.send('Emulation.setDeviceMetricsOverride', { width: 520, height: 480, deviceScaleFactor: 1, mobile: false });
      await menuItems405(); await sleep(100);
      const r = await b.evaluate(`(() => { const m = document.getElementById('menu'); const cs = getComputedStyle(m); return { fits: m.getBoundingClientRect().bottom <= window.innerHeight + 1, scroll: /auto|scroll/.test(cs.overflowY) }; })()`);
      assert.ok(r.fits && r.scroll, JSON.stringify(r));
      await b.evaluate(`document.getElementById('moreBtn').click(); true`);
      await b.send('Emulation.setDeviceMetricsOverride', { width: 1100, height: 820, deviceScaleFactor: 1, mobile: false });
    });
    for (const width of [400, 480]) {
      await test(`windows head (${width} px, Ukrainian, a paused recording): End call and the three dots stay inside the window`, async () => {
        await b.send('Emulation.setDeviceMetricsOverride', { width, height: 700, deviceScaleFactor: 1, mobile: false });
        await b.evaluate(`LiveTips.setStyle('daybook'); LiveTips.setLang('uk'); LiveTips.setState({ rec: { state: 'paused', kind: 'video', elapsed: 755, source: '' } }); ${LIVE405}`); await sleep(250);
        const r = await b.evaluate(`['endBtn', 'moreBtn', 'pauseBtn'].map((id) => { const e = document.getElementById(id).getBoundingClientRect(); return [id, e.left >= 0 && e.right <= window.innerWidth + 1 && e.width > 0]; })`);
        assert.deepStrictEqual(r.filter((x) => !x[1]), [], JSON.stringify(r));
        await b.evaluate(`LiveTips.setLang('en'); LiveTips.setState({ rec: { state: 'off', kind: 'video', elapsed: 0, source: '' } }); true`);
        await b.send('Emulation.setDeviceMetricsOverride', { width: 1100, height: 820, deviceScaleFactor: 1, mobile: false });
      });
    }
    await test('windows keys: presenting and the compact card show no Mac sign and no "undefined"', async () => {
      const scan = `(() => { const t = document.body.innerText + [...document.querySelectorAll('[title],[aria-label]')].map((e) => (e.title || '') + (e.getAttribute('aria-label') || '')).join(' '); return { glyph: /[⌘⌥⌃⇧]/.test(t), undef: /undefined/.test(t) }; })()`;
      await b.evaluate(`LiveTips.setState({ steps: [{ n: 1, title: 'Intro' }, { n: 2, title: 'Plan' }] }); LiveTips.presentKey('mode'); true`); await sleep(150);
      assert.deepStrictEqual(await b.evaluate(scan), { glyph: false, undef: false });
      await b.evaluate(`LiveTips.presentKey('mode'); LiveTips.setState({ steps: [] }); LiveTips.setView && LiveTips.setView('card'); true`); await sleep(150);
      assert.deepStrictEqual(await b.evaluate(scan), { glyph: false, undef: false });
      await b.evaluate(`LiveTips.setView && LiveTips.setView('window'); true`);
    });
    await test('windows tip card: the scroll place stays while the card redraws and goes back to the top for a new tip', async () => {
      await b.send('Emulation.setDeviceMetricsOverride', { width: 520, height: 420, deviceScaleFactor: 1, mobile: false });
      await sleep(150);
      const top = await b.evaluate(`(() => { const h = document.getElementById('hero'); if (h.hidden || h.scrollHeight <= h.clientHeight) return -1; h.scrollTop = 120; LiveTips.setState({ call: { paused: false } }); return h.scrollTop; })()`);
      assert.ok(top > 0, 'scroll kept: ' + top);
      await b.evaluate(`window.addItems([{ id: 'long405b', type: 'tip', kind: 'tip', key: 'Another long tip', say: ${JSON.stringify('Plan. '.repeat(400))}, why: '', at: Date.now() / 1000 + 5 }]); true`); await sleep(300);
      assert.strictEqual(await b.evaluate(`document.getElementById('hero').scrollTop`), 0, 'a new tip starts at the top');
      await b.send('Emulation.setDeviceMetricsOverride', { width: 1100, height: 820, deviceScaleFactor: 1, mobile: false });
    });
    await b.send('Page.removeScriptToEvaluateOnNewDocument', { identifier: id405 });
    // the Mac (no prefs): the head, the menu and the key names are as before (PB-405 changes nothing there)
    await open(b, 1100);
    await test('no windows prefs (the Mac, PB-405): the head keeps mic, proactive tips, Transcript and the menu has no moved items; Mac signs stay', async () => {
      await b.evaluate(`LiveTips.setStyle('broadsheet'); ${LIVE405}`); await sleep(150);
      const ids = await b.evaluate(shown405);
      for (const want of ['micBtn', 'pauseBtn', 'bulbBtn', 'trBtn', 'endBtn', 'moreBtn']) assert.ok(ids.includes(want), `${want} missing on the Mac: ${ids}`);
      const items = await menuItems405(); const names = items.map((i) => i.item);
      for (const no of ['mute', 'proactive', 'lang-menu', 'rec-start-video']) assert.ok(!names.includes(no), `${no} is in the Mac menu`);
      assert.ok(await b.evaluate(`document.getElementById('menu').textContent.includes('\\u2318,')`), 'the Mac settings key');
      await b.evaluate(`document.getElementById('moreBtn').click(); LiveTips.setStyle('modern'); true`);
    });
    // the Mac (no prefs): the strip is as before, with its text and Prepare button
    await open(b, 1100);
    await test('no unsupported prefs (the Mac): the preparation strip keeps its text and Prepare button next to Correct context', async () => {
      await b.evaluate(`LiveTips.setState({ call: { state: 'live', tipsOff: false, prep: 'none', prepInfo: {} } }); true`); await sleep(120);
      assert.strictEqual(await b.evaluate(visible(`document.querySelector('#briefBar .bb-main')`)), true);
      assert.strictEqual(await b.evaluate(visible(`document.querySelector('#briefBar [data-act="liveprep"]')`)), true);
      assert.strictEqual(await b.evaluate(visible(CC)), true);
      assert.strictEqual(await b.evaluate(`document.documentElement.dataset.platform === undefined && !document.getElementById('platformLimits')`), true);
    });

    // PB-467: the endless animations (ring, level bars, blinking dot) stop in Light mode, on battery and while the window
    // is covered or hidden; the state word and the dot's fill still tell recording from pause.
    await open(b, 1100);
    const endless = `document.getAnimations().filter((a) => a.effect && a.effect.getComputedTiming().iterations === Infinity && a.playState === 'running').length`;
    const LIVE467 = `LiveTips.setState({ call: { state: 'live', startedAt: Date.now() - 65000, paused: false, micOff: false, tipsOff: false, prep: 'none', prepInfo: {} } }); window.setStatus && window.setStatus({ state: 'recording', load_mode: 'full' }); true`;
    const calm467 = `document.documentElement.dataset.calm || ''`;
    const hide467 = (on) => `Object.defineProperty(document, 'hidden', { configurable: true, get: () => ${on} }); document.dispatchEvent(new Event('visibilitychange')); true`;
    await test('PB-467: a live call in full mode on power has endless animations (the baseline)', async () => {
      await b.evaluate(LIVE467); await sleep(200);
      assert.ok(await b.evaluate(endless) > 0, 'no endless animation at all: the test would prove nothing');
      assert.strictEqual(await b.evaluate(calm467), '');
    });
    await test('PB-467: Light mode from the recorder status makes every endless animation still, full mode brings them back', async () => {
      await b.evaluate(`window.setStatus({ state: 'recording', load_mode: 'light', load_reason: 'battery' }); true`); await sleep(200);
      assert.strictEqual(await b.evaluate(endless), 0);
      assert.strictEqual(await b.evaluate(calm467), 'light');
      await b.evaluate(`window.setStatus({ state: 'recording', load_mode: 'full' }); true`); await sleep(200);
      assert.ok(await b.evaluate(endless) > 0);
      assert.strictEqual(await b.evaluate(calm467), '');
    });
    await test('PB-467: the shell says battery or covered through LiveTips.setCalm, and the animations stop and return', async () => {
      for (const [arg, why] of [['{ battery: true }', 'battery'], ['{ covered: true }', 'covered']]) {
        await b.evaluate(`LiveTips.setCalm(${arg}); true`); await sleep(200);
        assert.strictEqual(await b.evaluate(endless), 0, why);
        assert.strictEqual(await b.evaluate(calm467), why);
        await b.evaluate(`LiveTips.setCalm({ battery: false, covered: false }); true`); await sleep(200);
        assert.ok(await b.evaluate(endless) > 0, 'back on power: ' + why);
      }
    });
    await test('PB-467: a hidden page (visibilitychange) is still, and the animations return when it shows again', async () => {
      await b.evaluate(hide467(true)); await sleep(200);
      assert.strictEqual(await b.evaluate(endless), 0); assert.strictEqual(await b.evaluate(calm467), 'hidden');
      await b.evaluate(hide467(false)); await sleep(200);
      assert.ok(await b.evaluate(endless) > 0);
    });
    await test('PB-467: still, recording and pause differ by the word, the dot fill and the timer, not by motion', async () => {
      await b.evaluate(`LiveTips.setCalm({ battery: true }); ${LIVE467}`); await sleep(200);
      const live = await b.evaluate(`({ word: document.getElementById('status').textContent, fill: getComputedStyle(document.getElementById('rec')).backgroundColor, ring: document.getElementById('rec').classList.contains('ring'), timer: getComputedStyle(document.getElementById('timer')).color, live: document.getElementById('status').getAttribute('aria-live') })`);
      await b.evaluate(`LiveTips.setState({ call: { paused: true } }); true`); await sleep(200);
      const paused = await b.evaluate(`({ word: document.getElementById('status').textContent, fill: getComputedStyle(document.getElementById('rec')).backgroundColor, ring: document.getElementById('rec').classList.contains('ring'), timer: getComputedStyle(document.getElementById('timer')).color })`);
      assert.notStrictEqual(live.word, paused.word); assert.ok(live.word && paused.word);
      assert.notStrictEqual(live.timer, paused.timer, 'the timer colour changes with pause');
      assert.notStrictEqual(live.fill, paused.fill, 'the dot is filled while recording and hollow while paused');
      assert.strictEqual(live.ring, true); assert.strictEqual(paused.ring, false);
      assert.strictEqual(live.live, 'polite');
      assert.strictEqual(await b.evaluate(endless), 0);
      await b.evaluate(`LiveTips.setCalm({ battery: false }); LiveTips.setState({ call: { paused: false } }); true`);
    });
    await test('PB-467: the level bars keep their resting heights while still (not collapsed to nothing)', async () => {
      await b.evaluate(`LiveTips.setCalm({ battery: true }); ${LIVE467}`); await sleep(200);
      const h = await b.evaluate(`[...document.querySelectorAll('#lvl i')].map((i) => Math.round(i.getBoundingClientRect().height * 10) / 10)`);
      assert.strictEqual(h.length, 5); assert.ok(h.every((x) => x > 1), 'bars: ' + h);
      assert.ok(new Set(h).size > 1, 'bars all equal: ' + h);
      await b.evaluate(`LiveTips.setCalm({ battery: false }); true`);
    });
  } finally {
    try { b.ws.close(); } catch (e) {}
    br.proc.kill('SIGKILL');
  }
  console.log(`tips window tests: ${passed} passed, ${failures} failed`);
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.log('tips window tests: crashed:', e.message); process.exit(1); });
