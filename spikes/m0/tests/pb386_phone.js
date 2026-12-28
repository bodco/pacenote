// PB-386 (PB-162 T18): the phone's own Ask client (the server's src/pacenote_server/phone/ask.js and askcrypto.js, from the
// export under test) against the real relay, for tests/test_ask_mac_e2e_pb386.py. Nothing of the phone is copied here: the
// two files are loaded from the export and driven through their exports (askMac, parseTokenString, pairHash, buildAsk).
// stdin: {phone_dir, base, token_string, messages, op: "ask" | "replay" | "routes", age_ms}
// stdout: one JSON object. Text only goes to stdout for the test; nothing is logged.
'use strict';
const path = require('path');

let raw = '';
process.stdin.on('data', (d) => { raw += d; });
process.stdin.on('end', async () => {
  const i = JSON.parse(raw);
  const AC = require(path.join(i.phone_dir, 'askcrypto.js'));
  globalThis.PNAskCrypto = AC;                        // ask.js reads it at load, as the page does
  const ASK = require(path.join(i.phone_dir, 'ask.js'));
  const token = AC.parseTokenString(i.token_string);
  if (!token) { process.stdout.write(JSON.stringify({ parsed: false })); return; }
  const pairHash = await AC.pairHash(token);
  const bearer = (await AC.splitSecret(token.secret)).bearer;
  const fetchFn = (u, o) => fetch(i.base + u, o);
  const state = { wiped: false };
  const store = { wipe: async () => { state.wiped = true; } };
  const sleep = (ms) => new Promise((r) => setTimeout(r, Math.min(ms, 300)));
  const now = i.age_ms ? new Date(Date.now() - i.age_ms) : undefined;
  const ask = () => ASK.askMac({ fetchFn, token, messages: i.messages, store, sleep, now });
  let out;
  if (i.op === 'routes') {
    const r = await fetch(i.base + '/v1/ai/routes', { headers: { Authorization: 'Bearer ' + bearer, Accept: 'application/json' } });
    out = { status: r.status, text: await r.text() };
  } else if (i.op === 'replay') {
    // the same sealed bytes twice: the first build is kept and handed out again (a relay that replays a copy)
    const build = AC.buildAsk;
    let first = null;
    const envelopes = [];
    AC.buildAsk = async (...a) => { if (!first) first = await build(...a); envelopes.push(JSON.stringify(first.envelope)); return first; };
    const a = await ask();
    const b = await ask();
    out = { first: a, second: b, same_bytes: envelopes.length === 2 && envelopes[0] === envelopes[1] };
  } else {
    out = await ask();
  }
  process.stdout.write(JSON.stringify({ parsed: true, pair_hash: pairHash, executor_id: token.executor_id, wiped: state.wiped, result: out }));
});
