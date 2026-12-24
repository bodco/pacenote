// Pacenote 0.8 (F2): tests of the tips window's feed adapter (app/Resources/tips/feed.js).
// Run: node app/WebTests/feed.test.js   (Node 18+, no packages)
'use strict';
const assert = require('assert');
const path = require('path');
const { Feed, clean, hmsToMs, cardPage, cardNav, HOLD_MS } = require(path.join(__dirname, '../Resources/tips/feed.js'));

let failures = 0, passed = 0;
function test(name, fn) { try { fn(); passed++; } catch (e) { failures++; console.log('FAIL', name, '\n ', e.message); } }

const tr = (k, p) => ({ searched: `You searched: ${p && p.q}`, speakerN: `Speaker ${p && p.n}`, me: 'Me', them: 'Other side',
  yourTurn: 'Your turn', briefReady: 'Brief ready', noBrief: 'No brief yet', applied: 'Applied', prepReady: 'Brief ready',
  cantHear: "Can't hear", micStalled: 'Mic stopped', asrBehind: 'Behind', starting: 'Starting', ending: 'Ending', ended: 'Ended',
  engineDeaf: 'Deaf', briefPreparing: 'Preparing', briefFailed: 'Failed', shorterMeta: 'Shorter' }[k] || k);
const NOW = new Date(2026, 9, 28, 10, 45, 0).getTime();
function make() { let last = null; const f = new Feed({ setState: (s) => { last = s; }, tr, now: () => NOW }); return { f, get: () => last }; }

// The demo the app shows with --prompter-demo (main.swift), as the engine writes it.
const DEMO = [
  { t: '10:30:00', kind: 'speech', uid: 'speech', level: 'info', gist: '\u{1F7E2} Your speech: since Monday', phrase: 'Two projects, short: the export is on dev, the pilot starts Monday.', items: ['Export: on dev, production Tuesday', 'Pilot: 5 users from Monday', 'Blocker: test accounts from the client', 'Ask: confirm the pilot list today'], engine: 'app' },
  { t: '10:31:10', kind: 'situation', topic: 'export release plan', owner: 'Dana', mine: true, floor: 'Dana', asks: [{ t: '10:31:05', who: 'Dana', what: 'send the test account list', type: 'request' }], actions: [{ what: 'send the test account list', due: 'today', from: 'Dana' }, { what: 'confirm the pilot users', due: 'Friday', from: 'PM' }], decisions: ['export goes to production on Tuesday'], speech_done: [0] },
  { t: '10:31:40', src: '10:31:36', kind: 'tip', level: 'red', gist: '\u{1F3AF} Dana asks: when is the export live?', phrase: 'It is on dev now; production on Tuesday after the review.', items: ['Review: Monday 15:00'], note: 'brief, 24.10', engine: 'app' },
  { t: '10:33:12', src: '10:33:08', kind: 'tip', level: 'orange', gist: '\u{1F7E0} Room question: who tests the pilot?', phrase: 'Our QA covers the first week, then the client team.', engine: 'app' },
  { t: '10:34:00', kind: 'answer', level: 'info', q: 'find: pilot users', gist: '\u{1F50E} Pilot: 5 users, list from the client', items: ['Kick-off notes 21.10: 5 users, names by Friday'], note: 'Sources: kickoff-notes.md', engine: 'app' },
  { t: '10:40:00', kind: 'wrapup', uid: 'call-picture', level: 'info', gist: '\u{1F4CB} Call summary', items: ['Decision: export goes to production on Tuesday', 'On me: send the test account list (today)', 'Not said from the speech: Blocker: test accounts from the client'], note: 'from the call picture, unchecked', engine: 'app' }
];

test('clean removes emoji and long spaces', () => {
  assert.strictEqual(clean('\u{1F3AF}  Dana asks: hi ✅'), 'Dana asks: hi');
  assert.strictEqual(clean('❓ Who?'), 'Who?');
});

test('hh:mm:ss is today, a time far ahead is yesterday', () => {
  assert.strictEqual(new Date(hmsToMs('10:31:40', NOW)).getHours(), 10);
  assert.ok(hmsToMs('23:50:00', NOW) < NOW);
});

test('demo stream: cards, kinds, who and question, no emoji, no summary card', () => {
  const { f, get } = make();
  f.addItems(DEMO);
  const s = get();
  const kinds = s.cards.map((c) => c.kind);
  assert.deepStrictEqual(kinds, ['turn', 'answer', 'answer', 'docs']);
  const dana = s.cards.find((c) => c.who === 'Dana');
  assert.strictEqual(dana.question, 'when is the export live?');
  assert.strictEqual(dana.say, 'It is on dev now; production on Tuesday after the review.');
  assert.strictEqual(dana.source, 'brief, 24.10');
  const room = s.cards[2];
  assert.strictEqual(room.question, 'who tests the pilot?');
  const docs = s.cards[3];
  assert.strictEqual(docs.meta, 'You searched: pilot users');
  assert.strictEqual(docs.source, 'kickoff-notes.md');
  const all = JSON.stringify(s.cards.map((c) => [c.who, c.question, c.say, c.source, c.meta]));
  assert.ok(!/\p{Extended_Pictographic}/u.test(all), 'no emoji in card text');
  assert.ok(s.call.recap.includes('export goes to production on Tuesday'));
  assert.ok(!s.call.recap.includes('Not said'), 'the not-raised line is not part of the recap');
});

test('On me: an ask and the same action are shown once; the PM action stays', () => {
  const { f, get } = make();
  f.addItems(DEMO);
  const texts = get().onMe.map((o) => o.text);
  assert.deepStrictEqual(texts, ['send the test account list', 'confirm the pilot users']);
  f.toggleOnMe(get().onMe[1].id, true);
  assert.strictEqual(get().onMe[1].done, true);
});

test('a streamed gist is replaced by the full tip with the same uid, a retract removes it', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:40:00', kind: 'tip', level: 'red', uid: 'x1', partial: true, gist: 'Emily asks: budget?' }]);
  f.addItems([{ t: '10:40:02', kind: 'tip', level: 'red', uid: 'x1', gist: 'Emily asks: budget?', phrase: 'Within the estimate, 120 hours.' }]);
  assert.strictEqual(get().cards.length, 1);
  assert.strictEqual(get().cards[0].say, 'Within the estimate, 120 hours.');
  f.addItems([{ kind: 'retract', uid: 'x1' }]);
  assert.strictEqual(get().cards.length, 0);
});

// PB-316: a tip that updates an earlier one (the engine writes a retract with replaced_by) takes the old card's place
function tipRow(uid, t, gist, phrase, extra) { return Object.assign({ t, kind: 'tip', level: 'orange', uid, gist, phrase, topic: 'exports' }, extra || {}); }
function ids(get) { return get().cards.map((c) => c.id); }

test('PB-316: the retract comes before the new card: the new card takes the old place, not the bottom', () => {
  const { f, get } = make();
  f.addItems([tipRow('a1', '10:40:00', 'Mike asks: export?', 'Spring release.')]);
  f.addItems([tipRow('b1', '10:40:10', 'Emily asks: budget?', 'Within the estimate.', { topic: 'budget' })]);
  f.addItems([tipRow('c1', '10:40:20', 'Mike asks: rollout?', 'Plan it for April.', { topic: 'rollout' })]);
  f.addItems([{ kind: 'retract', uid: 'a1', replaced_by: 'd1' }]);
  f.addItems([tipRow('d1', '10:40:30', 'Mike asks: export date?', 'Spring release, around April.')]);
  assert.deepStrictEqual(ids(get), ['u:d1', 'u:b1', 'u:c1']);
});

test('PB-316: the new card already on screen moves into the old place when the retract arrives', () => {
  const { f, get } = make();
  f.addItems([tipRow('a1', '10:40:00', 'Mike asks: export?', 'Spring release.')]);
  f.addItems([tipRow('b1', '10:40:10', 'Emily asks: budget?', 'Within the estimate.', { topic: 'budget' })]);
  f.addItems([tipRow('d1', '10:40:30', 'Mike asks: export date?', 'Spring release, around April.', { partial: true })]);
  assert.deepStrictEqual(ids(get), ['u:a1', 'u:b1', 'u:d1']);
  f.addItems([{ kind: 'retract', uid: 'a1', replaced_by: 'd1' }]);
  assert.deepStrictEqual(ids(get), ['u:d1', 'u:b1']);
  f.addItems([tipRow('d1', '10:40:31', 'Mike asks: export date?', 'Spring release, around April.')]);
  assert.deepStrictEqual(ids(get), ['u:d1', 'u:b1']);
});

test('PB-316: the window orders by time: the replaced card stays at the old place, the hero is the newest other card', () => {
  const { f, get } = make();
  f.addItems([tipRow('a1', '10:40:00', 'Mike asks: export?', 'Spring release.')]);
  f.addItems([tipRow('b1', '10:40:10', 'Emily asks: budget?', 'Within the estimate.', { topic: 'budget' })]);
  f.addItems([{ kind: 'retract', uid: 'a1', replaced_by: 'd1' }]);
  f.addItems([tipRow('d1', '10:40:30', 'Mike asks: export date?', 'Spring release, around April.')]);
  const list = get().cards.slice().sort((a, b) => b.at - a.at);     // tips.js visibleCards: newest first by time
  assert.deepStrictEqual(list.map((c) => c.id), ['u:b1', 'u:d1']);
  const page = cardPage(list, { shown: 'u:a1', shownAt: NOW }, NOW);   // the shown id left: no crash, the newest shows
  assert.strictEqual(page.card.id, 'u:b1');
});

test('PB-316: the new card above the old one leaves no ghost of the old card', () => {
  const { f, get } = make();
  f.addItems([tipRow('d1', '10:40:00', 'Mike asks: export date?', 'Spring release.', { partial: true })]);
  f.addItems([tipRow('b1', '10:40:10', 'Emily asks: budget?', 'Within the estimate.', { topic: 'budget' })]);
  f.addItems([tipRow('a1', '10:40:20', 'Mike asks: export?', 'Spring release.')]);
  f.addItems([{ kind: 'retract', uid: 'a1', replaced_by: 'd1' }]);
  assert.deepStrictEqual(ids(get), ['u:d1', 'u:b1']);
});

test('PB-316: a pin and a done mark of the old card carry over to the card that takes its place', () => {
  const { f, get } = make();
  f.addItems([tipRow('a1', '10:40:00', 'Mike asks: export?', 'Spring release.')]);
  f.addItems([tipRow('b1', '10:40:10', 'Emily asks: budget?', 'Within the estimate.', { topic: 'budget' })]);
  f.mark('u:a1', { state: 'done' });
  f.addItems([{ kind: 'retract', uid: 'a1', replaced_by: 'd1' }]);
  f.addItems([tipRow('d1', '10:40:30', 'Mike asks: export date?', 'Spring release, around April.')]);
  assert.strictEqual(get().cards[0].id, 'u:d1');
  assert.strictEqual(get().cards[0].state, 'done');
});

test('PB-316: a plain retract still removes the card and leaves nothing waiting', () => {
  const { f, get } = make();
  f.addItems([tipRow('a1', '10:40:00', 'Mike asks: export?', 'Spring release.')]);
  f.addItems([tipRow('b1', '10:40:10', 'Emily asks: budget?', 'Within the estimate.', { topic: 'budget' })]);
  f.addItems([{ kind: 'retract', uid: 'a1' }]);
  f.addItems([tipRow('d1', '10:40:30', 'Mike asks: export date?', 'Spring release, around April.')]);
  assert.deepStrictEqual(ids(get), ['u:b1', 'u:d1']);
});

test('said, hide and an edit survive an update of the same card', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:40:00', kind: 'tip', level: 'red', uid: 'y', gist: 'Q?', phrase: 'A.' }]);
  f.mark('u:y', { state: 'done' });
  f.edit('u:y', 'A, corrected.');
  f.addItems([{ t: '10:40:05', kind: 'tip', level: 'red', uid: 'y', gist: 'Q?', phrase: 'A again.' }]);
  assert.strictEqual(get().cards[0].state, 'done');
  assert.strictEqual(get().cards[0].say, 'A, corrected.');
});

test('a tip rating (check, wave, cross) survives updates and a rebuild of the card', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:40:00', kind: 'tip', level: 'red', uid: 'r1', gist: 'Q?', phrase: 'A.' }]);
  f.mark('u:r1', { rating: { v: 'not_useful', reasons: [], comment: '' } });
  f.emit();
  assert.strictEqual(get().cards[0].rating.v, 'not_useful');          // the next state snapshot still carries it
  f.mark('u:r1', { rating: { v: 'not_useful', reasons: ['late'], comment: 'x' } });
  f.addItems([{ t: '10:40:05', kind: 'tip', level: 'red', uid: 'r1', gist: 'Q?', phrase: 'A again.' }]);   // same tip updated by the engine
  assert.deepStrictEqual(get().cards[0].rating.reasons, ['late']);
  assert.strictEqual(get().cards[0].rating.comment, 'x');
});

test('your turn: the speech card becomes the newest turn card', () => {
  const { f, get } = make();
  f.addItems([DEMO[0]]);
  const before = get().cards[0].at;
  f.addItems([{ kind: 'situation', asks: [{ who: 'Dana', what: 'your update', type: 'update' }] }]);
  const sp = get().cards.find((c) => c.id === 'u:speech');
  assert.strictEqual(sp.kind, 'turn');
  assert.ok(sp.at >= before);
});

test('agenda: the engine wins over the brief checklist; cur is now, a manual state sticks', () => {
  const { f, get } = make();
  f.setPrepDoc({ text: '# Brief\n\n**Goal:** agree the plan.\n\n## Checklist\n- [ ] Release date\n- [x] Who tests\n', at: '09:40' });
  assert.deepStrictEqual(get().agenda.map((a) => a.state), ['now', 'done']);
  assert.strictEqual(get().brief.goal, 'agree the plan.');
  f.addItems([{ kind: 'agenda', items: [{ text: 'Release date', done: true }, { text: 'Pilot', cur: true }, 'Accounts'] }]);
  assert.deepStrictEqual(get().agenda.map((a) => a.state), ['done', 'now', 'todo']);
  f.setAgendaState('a2', 'done');
  assert.strictEqual(get().agenda[2].state, 'done');
});

test('status: standby is ready, recording is live, problems become one alert', () => {
  const { f, get } = make();
  f.setStatus({ state: 'standby', title: 'Orbit weekly' });
  assert.strictEqual(get().call.state, 'ready');
  assert.strictEqual(get().call.title, 'Orbit weekly');
  f.setStatus({ state: 'recording', started_at: '2026-10-28T10:00:00+02:00', mic: 'muted', tips_paused: 'on' });
  assert.strictEqual(get().call.state, 'live');
  assert.strictEqual(get().call.micOff, true);
  assert.strictEqual(get().call.paused, true);
  f.setStatus({ state: 'recording', mic: 'stalled' });
  assert.strictEqual(get().call.alert.text, 'Mic stopped');
  f.rename('New name');
  f.setStatus({ state: 'recording', title: 'Old name' });
  assert.strictEqual(get().call.title, 'New name');
});

test('PB-268: after 30 s of the PM speaking in standby the window asks to start', () => {
  const { f, get } = make();
  f.setStatus({ state: 'standby', standby: true, standby_me_s: 12 });
  assert.strictEqual(get().call.meSpeaking, false);
  f.setStatus({ state: 'standby', standby: true, standby_me_s: 31.5 });
  assert.strictEqual(get().call.meSpeaking, true);
  f.setStatus({ state: 'recording', standby: false, standby_me_s: 31.5 });     // live: nothing to ask
  assert.strictEqual(get().call.meSpeaking, false);
});

test('PB-267: the recorder\'s language offer reaches the window while the call records, codes only', () => {
  const { f, get } = make();
  f.setStatus({ state: 'recording', langs: ['en'], lang_offer: { id: 1, lang: 'uk', add: 'en+uk', switch: 'uk', heard_s: 21 } });
  assert.deepStrictEqual(get().call.langOffer, { id: 1, lang: 'uk', add: 'en+uk', switch: 'uk' });
  f.setStatus({ state: 'recording', lang_offer: { id: 2, lang: 'pl', add: null, switch: 'pl' } });     // five languages: no Add
  assert.strictEqual(get().call.langOffer.add, null);
  f.setStatus({ state: 'recording', lang_offer: { id: 3, lang: '<b>x</b>', add: 'en+uk' } });
  assert.strictEqual(get().call.langOffer, null);
  f.setStatus({ state: 'stopped', lang_offer: { id: 1, lang: 'uk', add: 'en+uk', switch: 'uk' } });
  assert.strictEqual(get().call.langOffer, null);
  f.setStatus({ state: 'recording' });
  assert.strictEqual(get().call.langOffer, null);
});

test('PB-267: a redone row is written as spoken, also over a translated row, and no longer says translated', () => {
  const { f, get } = make();
  f.addTranscript(['[10:31:02] Other (en): Dobryi den (← ?)']);
  f.updateTranscript([{ event: 'row', t: '10:31:02', ch: 'them', seq: 1, text: 'Dobryi den' }]);
  f.updateTranscript([{ event: 'translated', seq: 1, t: '10:31:02', ch: 'them', translated_from: 'und', original: 'Dobryi den', text: 'Good day' }]);
  assert.strictEqual(get().transcript[0].text, 'Good day');
  f.updateTranscript([{ event: 'translated', redo: true, lang: 'uk', seq: 1, t: '10:31:02', ch: 'them', translated_from: null, original: 'Good day', text: 'Добрий день' }]);
  const row = get().transcript[0];
  assert.strictEqual(row.text, 'Добрий день');
  assert.strictEqual(row.translatedFrom, undefined);
  f.updateTranscript([{ event: 'translated', redo: true, seq: 1, t: '10:31:02', ch: 'them', original: 'x', text: 'again' }]);
  assert.strictEqual(get().transcript[0].text, 'Добрий день');      // a row is redone once
});

test('0.26.0 (C): a cold standby start is Ready with "Getting ready", Start pressed then is Starting', () => {
  const { f, get } = make();
  f.setStatus({ state: 'loading_model', standby: true, started_at: '2026-10-28T10:00:00+02:00' });
  assert.strictEqual(get().call.state, 'ready');
  assert.strictEqual(get().call.alert.text, 'gettingReady');
  f.starting = NOW; f.emit();                       // Start pressed while the model loads
  assert.strictEqual(get().call.state, 'live');
  assert.strictEqual(get().call.alert.text, 'Starting');
  f.setStatus({ state: 'recording' });
  assert.strictEqual(f.starting, 0);
  assert.strictEqual(get().call.alert, null);
  const b = make();                                  // not a standby call: loading is Starting, as before
  b.f.setStatus({ state: 'loading_model', standby: false });
  assert.strictEqual(b.get().call.state, 'live');
  assert.strictEqual(b.get().call.alert.text, 'Starting');
  const c = make();                                  // an older recorder without the standby field
  c.f.setStatus({ state: 'loading_model' });
  assert.strictEqual(c.get().call.state, 'live');
});

test('transcript: channels, clusters and unknown voices', () => {
  const { f, get } = make();
  f.addTranscript(['- Channels: Me = microphone, Other = system audio', '[10:31:02] Emily C. [S1] (en): When is the export live?',
                   '[10:31:09] Me (en): Tuesday.', '[10:31:20] Speaker 2 [S2] (en): Who tests?']);
  f.setSpeakers({ clusters: { S1: { name: 'Emily C.', side: 'client' } } });
  const s = get();
  assert.deepStrictEqual(s.transcript.map((l) => l.speakerId), ['S1', 'me', 'S2']);
  assert.strictEqual(s.speakers.S1.name, 'Emily C.');
  assert.strictEqual(s.speakers.S2.name, '');
  assert.strictEqual(s.speakers.me.name, 'Me');
});

test('transcript: a translation changes the shown row in place and keeps its marker (PB-30)', () => {
  const { f, get } = make();
  f.addTranscript(['[10:31:02] Emily C. [S1] (uk): Это очень хорошо', '[10:31:09] Me (uk): Добре']);
  const before = f.transcript[0];
  f.updateTranscript([{ event: 'row', t: '10:31:02', ch: 'them', seq: 1, text: 'Это очень хорошо' }, { event: 'row', t: '10:31:09', ch: 'me', seq: 2, text: 'Добре' }]);
  f.updateTranscript([{ event: 'translated', seq: 1, t: '10:31:02', ch: 'them', translated_from: 'ru', original: 'Это очень хорошо', text: 'Це дуже добре' },
                      { event: 'translated', t: '10:59:59', original: 'nothing', text: 'x' }]);
  const s = get();
  assert.strictEqual(s.transcript.length, 2);
  assert.strictEqual(f.transcript[0], before);                       // the same row, not a new one
  assert.strictEqual(s.transcript[0].text, 'Це дуже добре');
  assert.strictEqual(s.transcript[0].translatedFrom, 'ru');
  assert.strictEqual(s.transcript[0].speakerId, 'S1');
  assert.strictEqual(s.transcript[1].text, 'Добре');
});

test('transcript: a translation finds its row by the line seq, also for two speakers and a row read late (PB-30 round 7)', () => {
  const { f } = make();
  f.addTranscript(['[10:31:02] Me (uk): Это', '[10:31:02] Emily C. [S1] (uk): Это', '[10:31:02] Mike [S2] (uk): Это']);   // same second and words
  f.updateTranscript([{ event: 'row', t: '10:31:02', ch: 'me', seq: 1, text: 'Это' }, { event: 'row', t: '10:31:02', ch: 'them', seq: 2, text: 'Это' },
                      { event: 'row', t: '10:31:02', ch: 'them', seq: 3, text: 'Это' }]);
  f.updateTranscript([{ event: 'translated', seq: 3, t: '10:31:02', ch: 'them', translated_from: 'ru', original: 'Это', text: 'Це' }]);
  assert.deepStrictEqual(f.transcript.map((x) => x.text), ['Это', 'Это', 'Це']);          // the second "them" speaker, not the mic row or S1
  assert.strictEqual(f.transcript[0].translatedFrom, undefined);
  f.updateTranscript([{ event: 'translated', seq: 5, t: '10:31:20', ch: 'me', translated_from: 'ru', original: 'Хорошо', text: 'Добре' }]);
  assert.strictEqual(f.transcript.length, 3);                                             // no row yet: kept, nothing changes
  f.updateTranscript([{ event: 'row', t: '10:31:20', ch: 'me', seq: 5, text: 'Хорошо' }]);   // the row event before the transcript row
  f.addTranscript(['[10:31:20] Me (uk): Хорошо']);
  assert.strictEqual(f.transcript[3].text, 'Добре');                                      // applied when the row arrived
  assert.strictEqual(f.transcript[3].translatedFrom, 'ru');
});

test('transcript: a timing entry of a line the writer dropped as echo does not shift the seq of visible rows (PB-30 round 8)', () => {
  const { f } = make();
  // the recorder's timing file: seq 1 is a mic segment dropped as echo (a timing entry, no row event); rows 2 and 3 were written
  f.updateTranscript([{ t: '10:31:02', ch: 'me', seq: 1, dur: 1.2 },
                      { event: 'row', t: '10:31:02', ch: 'me', seq: 2, text: 'Хорошо' }, { t: '10:31:02', ch: 'me', seq: 2 },
                      { event: 'row', t: '10:31:02', ch: 'me', seq: 3, text: 'Добре' }, { t: '10:31:02', ch: 'me', seq: 3 }]);
  f.addTranscript(['[10:31:02] Me (uk): Хорошо', '[10:31:02] Me (uk): Добре']);
  f.updateTranscript([{ event: 'translated', seq: 2, t: '10:31:02', ch: 'me', translated_from: 'ru', original: 'Хорошо', text: 'Гаразд' }]);
  assert.deepStrictEqual(f.transcript.map((x) => x.text), ['Гаразд', 'Добре']);           // the second row is untouched
  assert.deepStrictEqual(f.transcript.map((x) => x.seq), [2, 3]);
});

test('transcript: the saved row says which language the speech was in, translated, SAME or no translator (PB-30 round 6)', () => {
  const { f } = make();
  f.addTranscript(['[10:31:02] Emily C. [S1] (en): Je voudrais un cafe (← fr)', '[10:31:05] Mike [S2] (en): Hello (← fr)',
                   '[10:31:08] Me (uk): Добре (← ?)', '[10:31:09] Me (uk): Так']);
  assert.deepStrictEqual(f.transcript.map((x) => [x.text, x.translatedFrom]),
    [['Je voudrais un cafe', 'fr'], ['Hello', 'fr'], ['Добре', 'und'], ['Так', undefined]]);   // the marker is not in the text
  f.updateTranscript([{ event: 'row', t: '10:31:02', ch: 'them', seq: 1, text: 'Je voudrais un cafe' }]);
  f.updateTranscript([{ event: 'translated', seq: 1, t: '10:31:02', ch: 'them', translated_from: 'fr', original: 'Je voudrais un cafe', text: 'I would like a coffee' }]);
  assert.deepStrictEqual([f.transcript[0].text, f.transcript[0].translatedFrom], ['I would like a coffee', 'fr']);   // translated
  assert.deepStrictEqual([f.transcript[1].text, f.transcript[1].translatedFrom], ['Hello', 'fr']);   // SAME: no event, still marked
  f.updateTranscript([{ event: 'translated', seq: 1, t: '10:31:02', ch: 'them', translated_from: 'fr', original: 'x', text: 'again' }]);
  assert.strictEqual(f.transcript[0].text, 'I would like a coffee');                              // one translation per row
});

for (const [name, rewrite] of [
  ['shorter', ['# Call', '[10:31:02] Emily C. [S1] (en): Hi (← fr)', '[10:31:02] Mike [S2] (en): Hello', '[10:31:05] Me (en): Okay']],
  ['longer', ['# Call', '[10:31:02] Emily C. [S1] (en): Hello, I would like a cup of coffee with milk and no sugar, please (← fr)',
              '[10:31:02] Mike [S2] (en): Hello', '[10:31:05] Me (en): Okay', '[10:31:09] Me (en): See you']],
]) {
  test(`transcript: a ${name} rewrite of the file after a partial read shows the new file once, in order (PB-30 round 6)`, () => {
    const { f } = make();
    f.addTranscript(['# Call', '[10:31:02] Emily C. [S1] (en): Bonjour (← fr)', '[10:31:02] Mike [S2] (en): Hello']);   // read so far
    f.setTranscript(rewrite);                                    // the app read the replaced file from its start
    const want = rewrite.filter((l) => l.startsWith('[')).map((l) => {
      const m = /^\[(\S+)\] .*?(?: \[(S\d)\])? \((\w+)\): (.*?)(?: \(← (\w+)\))?$/.exec(l);
      return [m[1], m[2] || 'me', m[4], m[5]];
    });
    assert.deepStrictEqual(f.transcript.map((x) => [x.t, x.speakerId, x.text, x.translatedFrom]), want);
  });
}

test('presentation steps from slides; a skippable step', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'slides', slides: [{ n: 1, title: 'Why', sec: 90, body: [{ k: 'p', t: 'Five users.' }, { k: 's', t: 'Skip if short.' }] }, { n: 2, title: 'Plan', sec: 120, body: [{ k: 'p', t: 'Monday.' }] }] }]);
  f.setStatus({ state: 'recording', call_type: 'presentation' });
  const s = get();
  assert.strictEqual(s.steps.length, 2);
  assert.strictEqual(s.steps[0].canSkip, true);
  // 0.9.7: the whole talk with its kinds for the slide cards; talk_min for the time bar
  assert.deepStrictEqual(s.steps[0].body.map((b) => b.k), ['p', 's']);
  assert.strictEqual(s.steps[0].say.length, 1);
  assert.strictEqual(s.call.presenting, true);
});

test('prepared cards: the same card twice in 10 minutes is shown once', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'card', card: 'c1', level: 'info', gist: '❓ Pilot size', phrase: '5 users' }]);
  f.addItems([{ kind: 'card', card: 'c1', level: 'info', gist: '❓ Pilot size', phrase: '5 users' }]);
  assert.strictEqual(get().cards.length, 1);
  assert.strictEqual(get().cards[0].kind, 'docs');
});

test('local facts match a typed question', () => {
  const { f } = make();
  f.addItems([{ kind: 'facts', facts: [{ title: 'Pilot', text: '5 users, names by Friday', source: 'kickoff-notes.md' }, 'Budget: 120 hours'] }]);
  const r = f.searchFacts('pilot users');
  assert.strictEqual(r[0].source, 'kickoff-notes.md');
});

test('Up next: the next call with minutes and readiness', () => {
  const { f, get } = make();
  f.setUpNext([{ id: 'n1', title: 'Team retro', prep: 'none', starts_in_min: 7.6 }]);
  assert.deepStrictEqual(get().next, { id: 'n1', title: 'Team retro', startsInMin: 8, prepared: false, preparing: false });
});

test('a commitment said to be done: one quiet On me card, Mark done closes it here', () => {
  const { f, get } = make();
  const it = { kind: 'commitment_done', id: 'c-1a2b3c', text: 'Send the test account list', owner: 'me', t: '10:30:00', gist: 'On me · Done? Send the test account list' };
  f.addItems([it]); f.addItems([it]);
  const cs = get().cards.filter((c) => c.commit);
  assert.strictEqual(cs.length, 1);
  assert.strictEqual(cs[0].quiet, true);
  assert.strictEqual(cs[0].kind, 'onme');
  assert.strictEqual(cs[0].commit.id, 'c-1a2b3c');
  assert.strictEqual(cs[0].say, 'Send the test account list');
  f.commitDone(cs[0].id);
  assert.strictEqual(get().cards.find((c) => c.commit).state, 'done');
  f.addItems([{ kind: 'commitment_done', id: 'c-9', text: 'Share the spec', owner: 'Dana', t: '10:31:00' }]);
  const other = get().cards.find((c) => c.commit && c.commit.id === 'c-9');
  assert.strictEqual(other.commit.mine, false);
  assert.strictEqual(other.who, 'Dana');
});

test('a risk is one quiet card without the label in its text', () => {
  const { f, get } = make();
  const it = { kind: 'risk', level: 'info', t: '10:30:00', who: 'Dana', gist: 'Risk: if the API slips, the pilot moves a week' };
  f.addItems([it]); f.addItems([it]);
  const rs = get().cards.filter((c) => c.kind === 'risk');
  assert.strictEqual(rs.length, 1);
  assert.strictEqual(rs[0].quiet, true);
  assert.strictEqual(rs[0].say, 'if the API slips, the pilot moves a week');
});

test('0.8.8: a decision conflict is one quiet card with the decision and one line to remind them', () => {
  const { f, get } = make();
  const it = { kind: 'decision_conflict', level: 'info', t: '10:32:00', who: 'Mike Johnson',
    gist: '12.10 decided: Orbit pilot goes to Northwind first (Emily Clark)', items: ['We agreed on 12.10 that Northwind goes first.'] };
  f.addItems([it]); f.addItems([it]);
  const cs = get().cards.filter((c) => c.kind === 'decision_conflict');
  assert.strictEqual(cs.length, 1);
  assert.strictEqual(cs[0].quiet, true);
  assert.strictEqual(cs[0].say, '12.10 decided: Orbit pilot goes to Northwind first (Emily Clark)');
  assert.deepStrictEqual(cs[0].items, ['We agreed on 12.10 that Northwind goes first.']);
  assert.strictEqual(cs[0].who, 'Mike Johnson');
});

test('PB-149: an agreement mismatch is one quiet card with the reply to say, the wording, the condition and the sources', () => {
  const { f, get } = make();
  const it = { kind: 'agreement_mismatch', level: 'info', t: '10:00:05', who: 'Mike', commitment: 'c-1',
    gist: 'Possible mismatch with what was agreed', phrase: 'Just to be precise: on 20.11 we agreed on the condition if we get the API credentials.',
    items: ['Agreed 20.11: send the API docs by Friday', 'Condition: if we get the API credentials (not confirmed)', 'Source: call 20.11 weekly sync'] };
  f.addItems([it]); f.addItems([Object.assign({}, it, { t: '10:03:00' })]);
  const cs = get().cards.filter((c) => c.kind === 'agreement_mismatch');
  assert.strictEqual(cs.length, 1);
  assert.strictEqual(cs[0].quiet, true);
  assert.strictEqual(cs[0].question, 'Possible mismatch with what was agreed');
  assert.strictEqual(cs[0].say, it.phrase);
  assert.deepStrictEqual(cs[0].items, it.items);
  assert.strictEqual(cs[0].raw.kind, 'agreement_mismatch');       // the analytics kind of Said it and the rating
  assert.strictEqual(cardPage(cs, {}, Date.now()).total, 1); // it reaches the compact card like a decision conflict
  // a card about another register item is its own card, even with the same gist (and without an id: its topic)
  f.addItems([Object.assign({}, it, { t: '10:05:00', commitment: 'c-2', items: ['Agreed 20.11: share the pilot schedule'] })]);
  f.addItems([Object.assign({}, it, { t: '10:06:00', commitment: '', topic: 'send the pricing page' })]);
  f.addItems([Object.assign({}, it, { t: '10:07:00', commitment: '', topic: 'send the beta notes' })]);
  assert.strictEqual(get().cards.filter((c) => c.kind === 'agreement_mismatch').length, 4);
});

test('PB-149: when the brief rule drops the reply, the agreement card still shows the gist and the facts', () => {
  const { f, get } = make();
  const items = ['Agreed 20.11: send the API docs by Friday', 'Condition: if we get the API credentials (not confirmed)'];
  f.addItems([{ kind: 'agreement_mismatch', level: 'info', t: '10:00:05', who: 'Mike', commitment: 'c-1',
    gist: 'Possible mismatch with what was agreed', items }]);
  const cs = get().cards.filter((c) => c.kind === 'agreement_mismatch');
  assert.strictEqual(cs.length, 1);
  assert.strictEqual(cs[0].question, 'Possible mismatch with what was agreed');
  assert.ok(!cs[0].say);
  assert.deepStrictEqual(cs[0].items, items);
  assert.strictEqual(cardPage(cs, {}, Date.now()).total, 1);
});

// 0.8.5 (rules/presentation.yaml): the recorder writes the time line and the advice once; the window shows the advice
// text verbatim. The cases are the shared fixture the recorder's tests use (rules/fixtures/presentation-advice.json).
const FIX = require(path.join(__dirname, '../../rules/fixtures/presentation-advice.json'));
test('presentation: the advice from the shared fixture is shown verbatim, steps keep who, skip and short', () => {
  for (const c of FIX.cases.filter((x) => x.expect)) {
    for (const lang of ['en', 'uk']) {
      const { f, get } = make();
      f.addItems([{ kind: 'slides', slides: FIX.slides }]);
      const text = c.expect[lang];
      f.addItems([{ kind: 'timeline', t: '10:40:00', at: '10:40:00', text: '12:30 of 25:00 · ' + text, plan: 1500, elapsed: 750, behind: c.behind, slide: c.cur,
                    slide_el: 20, slide_sec: 120, advice: { kind: c.expect.kind, slides: c.expect.slides, text } }]);
      const st = get();
      assert.strictEqual(st.pres.timeline.advice.text, text, `case cur ${c.cur} behind ${c.behind} ${lang}`);
      assert.strictEqual(st.pres.slide, c.cur);
      assert.strictEqual(st.pres.slideRx, NOW - 20000);
    }
  }
  const { f, get } = make();
  f.addItems([{ kind: 'slides', slides: FIX.slides }]);
  const steps = get().steps;
  assert.strictEqual(steps.length, FIX.slides.length);
  const five = steps.find((x) => x.n === 5), six = steps.find((x) => x.n === 6);
  assert.strictEqual(five.who, 'other'); assert.ok(five.speaker);
  assert.strictEqual(six.canSkip, true);
  assert.ok(steps.find((x) => x.n === 3).short);
});

test('presentation: Move to slide N? is kept until answered or the slide moves', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'slides', slides: FIX.slides }, { kind: 'move_ask', n: 3, topic: 'Results', section: 's3' }]);
  assert.deepStrictEqual(get().pres.moveAsk, { n: 3, topic: 'Results', section: 's3' });
  f.addItems([{ kind: 'outline_pos', cur: 's2', slide: 2 }]);
  assert.ok(get().pres.moveAsk === null);
  f.addItems([{ kind: 'move_ask', n: 3, topic: 'Results' }]);
  const a = f.answerMove(true);
  assert.strictEqual(a.n, 3); assert.strictEqual(get().pres.slide, 3); assert.strictEqual(get().pres.moveAsk, null);
  f.addItems([{ kind: 'outline_pos', cur: 's3', slide: 3, follow: 'keynote' }]);
  assert.strictEqual(get().pres.follow, 'keynote');
});

test('presentation: a Presentation call without a deck is still presentable (empty state)', () => {
  const { f, get } = make();
  f.setStatus({ state: 'recording', call_type: 'presentation' });
  assert.strictEqual(get().call.presType, true);
  assert.strictEqual(get().call.presenting, false);
  assert.strictEqual(get().call.presentable, true);
});

test('recording problems: a system state after 30 s, cleared by itself (rules/recording.yaml)', () => {
  const { f, get } = make();
  f.setStatus({ state: 'recording', system_audio: 'ok', mic_silent_s: 2, call_silent_s: 29, mic_level: 0.3, call_level: 0 });
  assert.strictEqual(get().sys, null);
  f.setStatus({ state: 'recording', system_audio: 'silent', mic_silent_s: 2, call_silent_s: 90, mic_level: 0.3, call_level: 0 });
  assert.strictEqual(get().sys, null);                       // 2026-11-02: the PM is talking, a silent call is normal
  f.setStatus({ state: 'recording', system_audio: 'silent', mic_silent_s: 10, call_silent_s: 50, mic_level: 0, call_level: 0 });
  assert.strictEqual(get().sys, null);                       // a short pause of the PM
  f.setStatus({ state: 'recording', system_audio: 'silent', mic_silent_s: 16, call_silent_s: 46, mic_level: 0, call_level: 0 });
  assert.strictEqual(get().sys.kind, 'cantHear'); assert.strictEqual(get().call.alert, null);
  f.setStatus({ state: 'recording', system_audio: 'silent', mic_silent_s: 61, call_silent_s: 65, mic_level: 0, call_level: 0 });
  assert.strictEqual(get().sys.kind, 'notRecording'); assert.ok(/^\d\d:\d\d$/.test(get().sys.at));
  f.setStatus({ state: 'recording', system_audio: 'ok', mic_silent_s: 0, call_silent_s: 0, mic_level: 0.2, call_level: 0.1 });
  assert.strictEqual(get().sys, null);
});

test('PB-245: a call never heard (exact zeros while the output runs) still gets Can\'t hear while recording', () => {
  const { f, get } = make();
  // never heard, no zeros report: quiet as before (the call may not have started)
  f.setStatus({ state: 'recording', system_audio: 'silent', call_audio: 'ok', mic_silent_s: 20, call_silent_s: 50 });
  assert.strictEqual(get().sys, null);
  // standby: never a strip, the zeros may be a call app holding the output open before anyone talks
  f.setStatus({ state: 'standby', standby: true, system_audio: 'silent', call_audio: 'zeros', call_zero_s: 60, mic_silent_s: 60, call_silent_s: 60 });
  assert.strictEqual(get().sys, null);
  // recording, never heard, zeros reported: the owner's 15 s rule still holds
  f.setStatus({ state: 'recording', system_audio: 'silent', call_audio: 'zeros', call_zero_s: 60, mic_silent_s: 2, call_silent_s: 60, mic_level: 0.3 });
  assert.strictEqual(get().sys, null);
  f.setStatus({ state: 'recording', system_audio: 'silent', call_audio: 'zeros', call_zero_s: 60, mic_silent_s: 16, call_silent_s: 60 });
  assert.strictEqual(get().sys.kind, 'cantHear');
  f.setStatus({ state: 'recording', system_audio: 'ok', call_audio: 'ok', mic_silent_s: 0, call_silent_s: 0, call_level: 0.1 });
  assert.strictEqual(get().sys, null);
});

test('speakers: the voice library suggestions of a speaker_ask are kept for one-click naming', () => {
  const { f, get } = make();
  f.setSpeakers({ clusters: { S4: { name: null, seconds: 19 } }, roster: [{ name: 'Anton S.', side: 'team' }] });
  f.addItems([{ kind: 'speaker_ask', sid: 'S4', quote: 'hello', suggestions: [{ name: 'Anton S.', score: 0.85 }, { name: 'Low', score: 0.3 }], known: ['Anton S.', 'a.sorokin', 'Olena S.'] }]);
  const st = get();
  assert.deepStrictEqual(st.speakers.S4.suggestions, [{ name: 'Anton S.', score: 0.85 }]);
  assert.strictEqual(st.rosterSide['Anton S.'], 'team');
  assert.deepStrictEqual(st.knownNames, ['Anton S.', 'Olena S.']);
});

test('0.26: the roster reaches the window with why each name is there, before any speaker_ask', () => {
  const { f, get } = make();
  f.setSpeakers({ clusters: { S2: { name: null, seconds: 8 } }, roster: [{ name: 'Mike R.', side: 'team', src: 'invited' }, { name: 'Emily C.', src: 'library' }, { name: 'Old' }] });
  assert.deepStrictEqual(get().roster, [{ name: 'Mike R.', src: 'invited' }, { name: 'Emily C.', src: 'library' }, { name: 'Old', src: 'library' }]);
  assert.deepStrictEqual(get().knownNames, []);
});

test('brief: numbered points, paragraphs, wrapped lines and tables are kept (each point keeps its sentences)', () => {
  const { f, get } = make();
  f.setPrepDoc({ text: '# Live Brief: X\n\n**Goal:** agree the plan.\n\n## Previous meetings\n1. Export scope agreed. Emily asked\n   for test accounts.\nA paragraph about risks.\n\n## Table\n| Who | What |\n|---|---|\n| Ann | Deck |\n\n## Checklist\n- [ ] Confirm the date\n', at: '09:40' });
  const b = get().brief;
  assert.strictEqual(b.goal, 'agree the plan.');
  assert.deepStrictEqual(b.sections[0].items, ['Export scope agreed. Emily asked for test accounts.', 'A paragraph about risks.']);
  assert.deepStrictEqual(b.sections[1].items, ['Who · What', 'Ann · Deck']);
  assert.strictEqual(get().agenda[0].title, 'Confirm the date');
});


// ---------- 0.8.6 (F): the speakers block above the tabs ----------
const SPK = require(path.join(__dirname, '../Resources/tips/speakers.js'));
const escT = (x) => String(x ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const tS = { speakersH: 'Speakers', mins: (o) => o.m < 1 ? '<1 min' : `${o.m} min`, toName: 'to name', secsSpoken: (o) => `${o.s} s`,
  soundsLike: (o) => `${o.name} · sounds like ${o.p}%`, notByVoice: 'not by voice', lastSaid: 'Last said:', typeName: 'Type a name',
  team: 'Team', client: 'Client', more: 'More:', samePerson: 'Same person as…', notNow: 'Not now' };
function spkState(over) {
  return Object.assign({ speakers: {}, spkPrompt: 15, ui: { spkOpen: null, spkCard: null, spkSnooze: {} } }, over || {});
}

test('speakers block: chips for every voice, an unnamed one says "to name" and opens its card', () => {
  const S = spkState({ speakers: { S1: { name: 'Emily Clark', side: 'client', seconds: 130 }, S2: { name: '', label: 'Speaker 2', seconds: 20, lastQuote: 'the Orbit launch', suggestions: [{ name: 'Ann Lee', score: 0.78 }] } } });
  const html = SPK.block(S, tS, escT);
  assert.ok(html.includes('Emily Clark') && html.includes('2 min'));
  assert.ok(/spk-chip unnamed[\s\S]*to name/.test(html), 'the unnamed chip is tinted and says to name');
  assert.ok(html.includes('class="spk-card"') && html.includes('Ann Lee · sounds like 78%') && html.includes('the Orbit launch'));
});

test('speakers block: opens by itself only after speaker_prompt_s, collapses when all are named', () => {
  const S = spkState({ speakers: { S1: { name: '', label: 'Speaker 1', seconds: 8 } } });
  assert.ok(!SPK.block(S, tS, escT).includes('class="spk-card"'), 'short speech: chips only');
  S.speakers.S1.seconds = 16;
  assert.ok(SPK.block(S, tS, escT).includes('class="spk-card"'), 'past the threshold the card opens');
  S.speakers.S1.name = 'Mike Johnson';
  const h = SPK.block(S, tS, escT);
  assert.ok(!h.includes('class="spk-card"') && h.includes('Mike Johnson'), 'all named: one row of chips');
});

test('speakers block: Not now hides a voice for its next 60 s; a manual close is remembered', () => {
  const S = spkState({ speakers: { S1: { name: '', label: 'Speaker 1', seconds: 30 } } });
  S.ui.spkSnooze.S1 = 30;
  assert.ok(!SPK.block(S, tS, escT).includes('class="spk-card"'));
  S.speakers.S1.seconds = 91;
  assert.ok(SPK.block(S, tS, escT).includes('class="spk-card"'), 'back after 60 s more of speech');
  S.ui.spkOpen = false;
  assert.ok(!SPK.block(S, tS, escT).includes('class="spk-card"'), 'closed by the PM stays closed');
});

test('speakers block: the same markup on every tab (rendered above the tabs, not inside Transcript)', () => {
  const fs = require('fs');
  const src = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  assert.ok(/\$\{speakersBlock\(\)\}\s*<div class="tabs"/.test(src), 'the block sits above the tab row of every pane');
  assert.ok(!/speakersSummary\(/.test(src), 'no second copy inside the Transcript tab');
});

test('On me: a "Mine" line keeps the raw text until the call picture words it (from = mine<n>)', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:31:10', kind: 'situation', topic: 'x', actions: [{ what: 'Send the Orbit invoice', due: '', from: 'mine1' }] }]);
  const s = get();
  assert.strictEqual(s.onMe[0].from, 'mine1');
});

test('speech: a point keeps its full text; a "> " line under a brief point joins it', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'speech', t: '10:00:00', at: '10:00:00', gist: 'Your speech', phrase: 'Short update.', items: ['Done', { text: '1. Release on Tuesday', full: 'The release goes out on Tuesday after the smoke test.' }] }]);
  const c = get().cards.find((x) => x.kind === 'turn');
  assert.deepStrictEqual(c.items, ['Done', '1. Release on Tuesday']);
  assert.deepStrictEqual(c.fulls, ['', 'The release goes out on Tuesday after the smoke test.']);
  f.setPrepDoc({ text: '## My update\n1. Release on Tuesday\n   > After the smoke test.\n', at: '09:40' });
  assert.deepStrictEqual(get().brief.sections[0].items, ['Release on Tuesday']);
  assert.deepStrictEqual(get().brief.sections[0].fulls, ['After the smoke test.']);
});

test('0.8.7 Sales: a deal item gives the Deal state with the chip numbers; without Sales there is none', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:00:00', kind: 'situation', topic: 'x' }]);
  assert.strictEqual(get().deal, null, 'no Deal without Sales mode');
  f.addItems([{ kind: 'deal', method: 'bant', name: 'BANT', chip: true, known: 2, total: 4,
    criteria: [{ key: 'budget', name: 'Budget', state: 'known', what: 'Northwind has a budget', quote: 'we set aside money', t: '10:04' },
               { key: 'authority', name: 'Authority', state: 'weird' }],
    objections: [{ what: 'Price is high' }], next_step: { what: 'Demo on Friday' }, signals: ['Asked about onboarding'] }]);
  const d = get().deal;
  assert.strictEqual(d.name, 'BANT'); assert.strictEqual(d.known, 2); assert.strictEqual(d.total, 4); assert.ok(d.chip);
  assert.strictEqual(d.criteria[1].state, 'unknown', 'an unknown state falls back to unknown');
  assert.deepStrictEqual(d.objections, ['Price is high']); assert.strictEqual(d.nextStep, 'Demo on Friday');
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  assert.ok(/S\.deal \? \['transcript', 'questions', 'onme', 'deal', 'brief'\] : \['transcript', 'questions', 'onme', 'brief'\]/.test(src),
    'the Deal tab only when there is a deal; the Questions tab always');
  assert.ok(/deal_fix/.test(src), 'a criterion edit goes to the engine');
  f.addItems([{ t: '10:05:00', kind: 'tip', sales: 'objection', uid: 'sales-objection-price', level: 'orange', gist: 'Price is high', phrase: 'Compare with the cost of the delay.' }]);
  assert.ok(get().cards.some((c) => c.kind === 'objection'), 'a sales tip keeps its kind for the label');
});

test('S1 Sales: the Deal tab gets stakeholders, the mutual plan, competitors, prices and the stage', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'deal', method: 'bant', name: 'BANT', known: 0, total: 4, criteria: [],
    stage_name: 'Qualification', stage_crm: 'Qualified to buy',
    stakeholders: [{ name: 'Emily', role: 'decider', stance: 'for', quote: 'I sign it' }, { name: 'Mike', role: 'boss', stance: 'x' }, { role: 'user' }],
    mutual_plan: [{ step: 'Security review', owner: 'them', due: 'Nov 30' }, { owner: 'us' }],
    competitors: [{ name: 'Northwind', what: 'in use now' }],
    price_talk: [{ who: 'us', what: '10% off' }, { who: '?', what: 'Budget 40k' }],
    limit_breach: [{ what: '30% off', limit: 'no more than 20%' }] }]);
  const d = get().deal;
  assert.strictEqual(d.stage, 'Qualification'); assert.strictEqual(d.stageCrm, 'Qualified to buy');
  assert.deepStrictEqual(d.stakeholders.map((p) => [p.name, p.role, p.stance]), [['Emily', 'decider', 'for'], ['Mike', 'unknown', 'unknown']]);
  assert.deepStrictEqual(d.plan, [{ step: 'Security review', owner: 'them', due: 'Nov 30' }]);
  assert.deepStrictEqual(d.prices.map((p) => p.who), ['us', 'them']);
  assert.strictEqual(d.breaches[0].limit, 'no more than 20%'); assert.strictEqual(d.competitors[0].name, 'Northwind');
  f.addItems([{ kind: 'deal', method: 'bant', name: 'BANT', criteria: [] }]);
  assert.deepStrictEqual(get().deal.stakeholders, [], 'an older engine without the blocks still works');
  f.addItems([{ t: '10:05:00', kind: 'tip', sales: 'price_limit', uid: 'sales-price_limit-30', level: 'red', gist: 'Over the limit', phrase: 'Let me check.' }]);
  assert.ok(get().cards.some((c) => c.kind === 'price_limit'), 'the new sales tips keep their kind');
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const fn = src.slice(src.indexOf('function renderDeal'), src.indexOf('function renderDeal') + 3000);
  assert.ok(/t\.deal\.stakeholders/.test(fn) && /t\.deal\.plan/.test(fn) && /t\.deal\.prices/.test(fn), 'the tab renders the blocks');
});

test('PB-114 Sales: the criteria map shows a chip per criterion (open, partly, covered, skipped) during the call', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'deal', method: 'general', name: 'Essentials', chip: false, criteria: [
    { key: 'budget', name: 'Budget', state: 'known' }, { key: 'need', name: 'Need', state: 'partial' },
    { key: 'timeline', name: 'Timeline', state: 'unknown' }, { key: 'authority', name: 'Authority', state: 'unknown', skip: true }] }]);
  const d = get().deal;
  assert.deepStrictEqual(d.criteria.map((c) => c.skip), [false, false, false, true], 'skip reaches the window');
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const at = src.indexOf('function renderCritMap');
  const body = src.slice(at, src.indexOf('\n  }\n', at) + 4);
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
  const bar = { hidden: true, dataset: {}, innerHTML: '' };
  const S = { deal: d, call: { state: 'live' } };
  const run = new Function('$', 'S', 'esc', 't', body + '\nrenderCritMap(t);');
  const en = { deal: { map: 'Criteria', mapState: { unknown: 'open', partial: 'partly', known: 'covered', skip: 'skipped' }, mapOpen: 'Open the Deal tab' } };
  run(() => bar, S, esc, en);
  assert.strictEqual(bar.hidden, false, 'shown for a method without the header chip too');
  assert.deepStrictEqual([...bar.innerHTML.matchAll(/cm-chip (\w+)/g)].map((m) => m[1]), ['known', 'partial', 'unknown', 'skip']);
  assert.ok(/●<\/span>Budget/.test(bar.innerHTML) && /◐<\/span>Need/.test(bar.innerHTML) && /○<\/span>Timeline/.test(bar.innerHTML));
  assert.ok(/aria-label="Criteria: Budget covered, Need partly, Timeline open, Authority skipped"/.test(bar.innerHTML));
  assert.ok(/data-act="crit-map"/.test(bar.innerHTML) && /case 'crit-map': openTab\('deal'\)/.test(src), 'a click opens the Deal tab');
  run(() => bar, { deal: d, call: { state: 'ended' } }, esc, en);
  assert.strictEqual(bar.hidden, true, 'only while the call runs');
  run(() => bar, { deal: null, call: { state: 'live' } }, esc, en);
  assert.strictEqual(bar.hidden, true, 'no map without Sales mode');
  assert.ok(/mapState: \{ unknown: 'відкрито', partial: 'частково', known: 'покрито', skip: 'пропущено' \}/.test(src), 'the uk texts');
  const html = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/index.html'), 'utf8');
  assert.ok(/id="critMap"/.test(html), 'the row sits in the window');
});

test('PB-125: the Transcript button sits right next to the microphone, stays in every call state, and the ⋯ menu keeps Transcript (EN+UK)', () => {
  const fs = require('fs');
  const html = fs.readFileSync(path.join(__dirname, '../Resources/tips/index.html'), 'utf8');
  const src = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const css = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.css'), 'utf8');
  const bar = html.slice(html.indexOf('<header class="bar">'), html.indexOf('</header>'));
  const tags = (bar.match(/<(button|span)\b[^>]*>/g) || []).filter((x) => /id="|class="tools"/.test(x));
  const at = (re) => tags.findIndex((x) => re.test(x));
  const tr = at(/id="trBtn"/), tools = at(/class="tools"/), mic = at(/id="micBtn"/), onme = at(/id="onmeBtn"/);
  assert.ok(tr >= 0 && tools === tr + 1 && mic === tools + 1, 'Transcript is the element right before the mic group: ' + tags.join(' '));
  assert.ok(onme >= 0 && onme < tr, 'On me no longer sits between Transcript and the mic');
  // before the group opens, so outside it: tips.js hides micBtn.parentElement in Ready and Ended, Transcript must stay
  assert.ok(/\$\('micBtn'\)\.parentElement\.hidden = isReady \|\| ended/.test(src), 'the mic group hides in Ready and Ended');
  assert.ok(!/trb\.hidden|\$\('trBtn'\)\.hidden/.test(src), 'nothing hides the Transcript button');
  // below 760 px the auto margin starts the right cluster at Transcript, so it does not drift away from the mic
  const narrow = css.slice(css.indexOf('@container app (max-width: 759px)'), css.indexOf('@container app (max-width: 459px)'));
  assert.ok(/\.bar \.trbtn\{margin-left:auto\}/.test(narrow) && !/\.bar \.tools\{margin-left:auto\}/.test(narrow), 'narrow: no gap between Transcript and the mic');
  // not only in the ⋯ menu: the menu keeps its Transcript item too
  assert.ok(/\['transcript', t\.transcript, ''\]/.test(src), 'the ⋯ menu still lists Transcript');
  for (const s of ["trAria: 'Transcript'", "trShow: 'Show transcript'", "trAria: 'Транскрипт'", "trShow: 'Показати транскрипт'"]) assert.ok(src.includes(s), 'label ' + s);
});

test('0.8.7 first-call banner: once, not in the demo, remembered through a pref', () => {
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const fn = src.slice(src.indexOf('function firstCallHint'), src.indexOf('function showToast'));
  assert.ok(/PREFS\.firstCallHintShown === '1'/.test(fn) && /PREFS\.demo === '1'/.test(fn), 'skipped when shown before and in the demo');
  assert.ok(/PREFS\.firstCallHintShown = '1'/.test(fn) && /post\('pref', \{ k: 'firstCallHintShown'/.test(fn), 'marked at once and remembered');
  assert.ok(/20000/.test(fn), '20 seconds');
});

test('late automatic tips retract their preview; manual answers and late red warnings remain visible', () => {
  const { f, get } = make();
  f.addItems([{kind:'tip',uid:'old',partial:true,t:'10:31:00',level:'orange',gist:'Old question'}]);
  f.addItems([{kind:'tip',uid:'old',late:true,t:'10:31:01',level:'orange',phrase:'Obsolete answer'}]);
  assert.strictEqual(get().cards.length, 0);
  f.addItems([{kind:'tip',uid:'red',late:true,t:'10:31:01',level:'red',phrase:'Do not promise Friday'}]);
  assert.strictEqual(get().cards.length, 1);
  f.addItems([{kind:'retract',uid:'red'}]);
  f.addItems([{kind:'answer',late:true,t:'10:31:02',phrase:'Requested history',q:'What happened?'}]);
  assert.strictEqual(get().cards.length, 1);
});

test('repeated noncritical topic updates one card; red warnings stay separate', () => {
  const { f, get } = make();
  const tip = {kind:'tip',level:'orange',topic:'Request priority',trigger:'direct_question',phrase:'Confirm the order'};
  f.addItems([{...tip,uid:'a',t:'10:31:00'}]);
  f.addItems([{...tip,uid:'b',t:'10:31:20',partial:true,gist:'Priority'}]);
  f.addItems([{...tip,uid:'b',t:'10:31:21',phrase:'The order has changed'}]);
  assert.strictEqual(get().cards.length, 1);
  assert.strictEqual(get().cards[0].say, 'The order has changed');
  f.addItems([{...tip,uid:'c',t:'10:31:22',level:'red',phrase:'Do not promise a date'}]);
  assert.strictEqual(get().cards.length, 2);
});

test('context correction removes obsolete automatic advice and agenda', () => {
  const { f, get } = make();
  f.addItems(DEMO);
  f.addItems([{kind:'context_reset'}]);
  assert.ok(get().cards.filter(c => c.raw.kind === 'tip').every(c => c.state === 'hidden'));
  assert.deepStrictEqual(get().agenda, []);
});

test('agenda identity and restore availability survive feed conversion', () => {
  const { f, get } = make();
  f.addItems([{kind:'agenda', can_undo:true, items:[{id:'q_stable', text:'Deployment', state:'now', cur:true}]}]);
  assert.strictEqual(get().agenda[0].id, 'q_stable');
  assert.strictEqual(get().agendaCanUndo, true);
  f.addItems([{kind:'agenda', can_undo:false, items:[{id:'q_stable', text:'Rollout', state:'done', done:true}]}]);
  assert.strictEqual(get().agenda[0].id, 'q_stable');
  assert.strictEqual(get().agendaCanUndo, false);
});

// 0.10.0 (Meeting Sheet, phase 7): the sheet's questions from the recorder, a checklist the PM can tick
test('sheet questions: todo and asked, the PM ticks one', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'questions', items: [{ id: 'ms-q-a', text: 'Which reports hurt the most?', state: 'todo' }, { id: 'ms-q-b', text: 'Is there a budget?', state: 'asked' }] }]);
  assert.deepStrictEqual(get().questions.map((q) => q.state), ['todo', 'asked']);
  f.toggleQuestion('ms-q-a');
  assert.deepStrictEqual(get().questions.map((q) => q.state), ['asked', 'asked']);
  f.addItems([{ kind: 'questions', items: [{ id: 'ms-q-a', text: 'Which reports hurt the most?', state: 'todo' }] }]);
  assert.strictEqual(get().questions[0].state, 'asked');                  // the PM's tick wins over the recorder
  assert.strictEqual(get().cards.length, 0);                              // a checklist, never a card
});

test('a stand-up sheet speech marks the call as a stand-up', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:00:01', kind: 'speech', standup: true, sheet: true, level: 'info', gist: 'My update', items: ['Finished the export screen', 'Today: Fix the date filter bug'] }]);
  assert.strictEqual(get().call.standup, true);
  assert.ok(get().cards.some((c) => c.id === 'u:speech'));
});

test('sheet questions already in the agenda show once (in the agenda)', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'agenda', items: [{ id: 'x1', text: 'Ask: Which reports hurt the most?', full: 'Ask: Which reports hurt the most?' }] },
              { kind: 'questions', items: [{ id: 'ms-q-a', text: 'Which reports hurt the most?' }, { id: 'ms-q-b', text: 'Is there a budget?' }] }]);
  assert.deepStrictEqual(get().questions.map((q) => q.id), ['ms-q-b']);
});

// 0.10.0 (Meeting Sheet, round 2): Prepare again failed during the call; the window says the previous sheet stays.
test('a failed refresh during the call shows its note, a plain failure the usual line', () => {
  const { f, get } = make();
  f.setPrep({ state: 'failed', note: 'Prepare again failed, the call keeps the previous Meeting Sheet: timeout' });
  assert.ok(JSON.stringify(get()).includes('keeps the previous Meeting Sheet'));
  f.setPrep({ state: 'failed' });
  assert.ok(JSON.stringify(get()).includes('"Failed"') || JSON.stringify(get()).includes('Failed'));
  assert.ok(!JSON.stringify(get()).includes('keeps the previous'));
});

// 2026-11-12 (owner, fix77): compact mode is gone (no use at all): no menu item, no key, no small window; an older
// caller or a stored mode still gets the full window.
test('compact mode is gone: no menu item, no key, setMode and setState keep the full window', () => {
  const fs = require('fs');
  const src = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const css = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.css'), 'utf8');
  assert.ok(!src.includes("['compact'") && !src.includes("post('compact'") && !src.includes('k.compact'));
  assert.ok(!src.includes("compact: '"), 'no compact strings or key');
  assert.ok(src.includes("function setMode() { S.call.mode = 'normal'; render(); }"));
  assert.ok(src.includes("S.call.mode = 'normal'; }   // a stored compact mode is ignored"));
  assert.ok(!css.includes('.compact'), 'no compact styles');
});

// 2026-11-12 (owner, fix77): the stand-up card carries only the lines the recorder sends (real lines, or the Tracker's
// On me list when the sheet has none); the feed shows them as they are.
test('a stand-up My update card from the Tracker fallback keeps its lines', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:00:01', kind: 'speech', standup: true, sheet: true, level: 'info', gist: 'My update',
    items: ['On me: Send Mike Carter the test accounts', 'On me: Review the release notes'] }]);
  const card = get().cards.find((c) => c.id === 'u:speech');
  assert.ok(card && get().call.standup === true);
  const all = JSON.stringify(card);
  assert.ok(all.includes('Send Mike Carter the test accounts') && all.includes('Review the release notes'));
  assert.ok(!/context mentions|not_found/.test(all));
});

// 0.10.0 (owner 12.11): the Speakers header has a large disclosure chevron, collapsed by default (a prompter pref)
test('speakers block: collapsed shows the header, the count and the chevron only; expanded keeps the to-name chips', () => {
  const t = Object.assign({}, tS, { spkCount: (o) => o.u ? `${o.n}, ${o.u} to name` : `${o.n}`, spkShow: 'Show the speakers', spkHide: 'Hide the speakers' });
  const speakers = { S1: { name: 'Emily Clark', side: 'client', seconds: 130 }, S2: { name: '', label: 'Speaker 2', seconds: 40 },
    S3: { name: '', label: 'Speaker 3', seconds: 20 }, S4: { name: 'Emily Clark', seconds: 10 } };
  const S = spkState({ speakers });
  S.ui.spkCollapsed = true;
  const c = SPK.block(S, t, escT);
  assert.ok(c.includes('class="spkbar collapsed"') && c.includes('data-act="spk-collapse"') && c.includes('aria-expanded="false"'));
  assert.ok(c.includes('\u00b7 3, 2 to name') && c.includes('spk-count todo'), 'the compact count: voices and how many to name');
  assert.ok(c.includes('class="spk-chev"') && c.includes('<svg') && c.includes('Show the speakers'), 'the chevron and its label');
  assert.ok(!c.includes('spk-chip') && !c.includes('class="spk-card"'), 'no chips and no card while collapsed');
  S.ui.spkCollapsed = false;
  const e = SPK.block(S, t, escT);
  assert.ok(e.includes('aria-expanded="true"') && e.includes('Hide the speakers'));
  assert.ok(/spk-chip unnamed[^>]*data-act="spk-card"[\s\S]*to name/.test(e), 'expanded: the to-name chips open the card');
  assert.ok(e.includes('class="spk-card"'), 'expanded: the card of the voice to name');
  S.speakers.S2.name = 'Mike Johnson'; S.speakers.S3.name = 'Ann Lee';
  S.ui.spkCollapsed = true;
  assert.ok(SPK.block(S, t, escT).includes('\u00b7 3</span>') && !SPK.block(S, t, escT).includes('spk-count todo'), 'all named: the number only');
});

test('speakers block: tips.js remembers the chevron in the prompter prefs, collapsed by default', () => {
  const fs = require('fs');
  const src = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  assert.ok(src.includes("spkCollapsed: PREFS.spk_collapsed !== '0'"), 'collapsed unless the PM opened it');
  assert.ok(/case 'spk-collapse'[\s\S]{0,300}post\('pref', \{ k: 'spk_collapsed'/.test(src), 'the choice goes to the prefs');
  const css = fs.readFileSync(path.join(__dirname, '../Resources/tips/tips.css'), 'utf8');
  assert.ok(/\.spk-chev\{[^}]*width:32px;height:32px/.test(css) && /\.spk-chev svg\{width:18px;height:18px/.test(css), '18 px glyph in a 32 px hit area');
});

test('co-driver: a heard question card is replaced in place by its answer (same uid)', () => {
  const tr2 = (k, p) => (k === 'heardMeta' ? `Heard from ${p.who}` : k === 'heardAnswer' ? `${p.who} asked: ${p.q}` : tr(k, p));
  let last = null; const f = new Feed({ setState: (s) => { last = s; }, tr: tr2, now: () => NOW });
  f.addItems([{ t: '10:44:00', kind: 'answer', uid: 'h7-1', level: 'orange', trigger: 'heard', pending: true, who: 'Mike', q: 'When does 3DS start?',
    gist: '\u{1F50E} Mike asks: When does 3DS start?', note: 'heard the question, searching the project', engine: 'app' }]);
  let docs = last.cards.filter((c) => c.kind === 'answer');
  assert.strictEqual(docs.length, 1, 'a heard question is an answer card (the big place), not a docs line');
  assert.strictEqual(docs[0].meta, 'Heard from Mike');
  assert.strictEqual(docs[0].who, 'Mike');
  assert.strictEqual(docs[0].question, 'When does 3DS start?');
  assert.strictEqual(docs[0].say, 'heard the question, searching the project');
  f.addItems([{ t: '10:44:09', kind: 'answer', uid: 'h7-1', level: 'info', trigger: 'heard_answer', who: 'Mike', q: 'When does 3DS start?',
    gist: '\u{1F50E} After Pomelo opens the sandbox', phrase: 'Once Pomelo gives us the sandbox, about 63 hours of work.', note: 'Sources: current state', engine: 'app' }]);
  docs = last.cards.filter((c) => c.kind === 'answer');
  assert.strictEqual(docs.length, 1, 'one card, not two');
  assert.strictEqual(docs[0].meta, 'Mike asked: When does 3DS start?');
  assert.ok(docs[0].say.startsWith('Once Pomelo'));
});

// Theme pass stage 3 (2026-11-19): a tip reads as key / detail / phrase / source.
test('stage 3: answer card: gist is the key, detail under it, source from the engine', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:41:00', kind: 'answer', level: 'info', q: 'when is the production release?', gist: 'Production release: Tue, Nov 24',
    detail: 'After the Nov 23 review', source: 'Release plan · Nov 14', engine: 'app' }]);
  const c = get().cards[0];
  assert.strictEqual(c.key, 'Production release: Tue, Nov 24');
  assert.strictEqual(c.detail, 'After the Nov 23 review');
  assert.strictEqual(c.why, 'After the Nov 23 review');
  assert.strictEqual(c.source, 'Release plan · Nov 14');
  assert.strictEqual(c.line, '');
});

test('stage 3: a statement tip with a phrase: gist is the key, the phrase goes under the detail and is what Edit changes', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:42:00', src: '10:41:58', kind: 'tip', level: 'orange', uid: 'k1', gist: '\u{1F7E0} Emily thinks the pilot starts Monday, it is the 10th',
    detail: 'The status report moved it after the review.', phrase: 'Small correction: the pilot starts on the 10th.', engine: 'app' }]);
  const c = get().cards[0];
  assert.strictEqual(c.key, 'Emily thinks the pilot starts Monday, it is the 10th');
  assert.strictEqual(c.line, 'Small correction: the pilot starts on the 10th.');
  assert.strictEqual(c.sayIsKey, false);
  assert.strictEqual(c.say, c.line);
  f.edit(c.id, 'The pilot starts on the 10th.');
  const e = get().cards[0];
  assert.strictEqual(e.line, 'The pilot starts on the 10th.');
  assert.strictEqual(e.key, 'Emily thinks the pilot starts Monday, it is the 10th');
});

test('stage 3: a question tip: the question is the small line, the answer is the key', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:43:00', src: '10:42:58', kind: 'tip', level: 'red', gist: '\u{1F3AF} Dana asks: when is the export live?',
    phrase: 'It is on dev now; production on Tuesday after the review.', engine: 'app' }]);
  const c = get().cards[0];
  assert.strictEqual(c.qline, 'Dana: when is the export live?');
  assert.strictEqual(c.key, 'It is on dev now; production on Tuesday after the review.');
  assert.strictEqual(c.sayIsKey, true);
});

test('stage 3: the old format still reads: why is the detail, note the source', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:44:00', kind: 'answer', level: 'info', q: 'find: pilot users', gist: 'Pilot: 5 users, list from the client',
    why: 'Names come from David by Friday.', note: 'Sources: kickoff-notes.md', engine: 'app' }]);
  const c = get().cards[0];
  assert.strictEqual(c.detail, 'Names come from David by Friday.');
  assert.strictEqual(c.source, 'kickoff-notes.md');
  assert.strictEqual(c.key, 'Pilot: 5 users, list from the client');
});

// Theme pass stage 4 (2026-11-19): the compact card's pager (feed.js cardPage). The list comes newest first.
const C = (id, at, extra) => Object.assign({ id, at, kind: 'answer', state: 'active' }, extra || {});
const LIST3 = [C('c', NOW - 10000), C('b', NOW - 120000), C('a', NOW - 300000)];

test('card pager: no tips, an empty page', () => {
  const p = cardPage([], {}, NOW);
  assert.strictEqual(p.card, null); assert.strictEqual(p.total, 0); assert.strictEqual(p.latest, true);
});

test('card pager: follows the newest; Tip 3 of 3; a tip under a minute old is new', () => {
  const p = cardPage(LIST3, {}, NOW);
  assert.strictEqual(p.card.id, 'c'); assert.strictEqual(p.index, 3); assert.strictEqual(p.total, 3);
  assert.strictEqual(p.latest, true); assert.strictEqual(p.fresh, true);
  assert.strictEqual(p.prevId, 'b'); assert.strictEqual(p.latestId, 'c');
  assert.strictEqual(cardPage(LIST3, {}, NOW + 120000).fresh, false);
});

test('card pager: paging back shows the older tip; the oldest has no previous', () => {
  const p = cardPage(LIST3, { pin: 'b', seen: 'c' }, NOW);
  assert.strictEqual(p.card.id, 'b'); assert.strictEqual(p.index, 2); assert.strictEqual(p.latest, false);
  assert.strictEqual(p.fresh, false); assert.strictEqual(p.prevId, 'a');
  const q = cardPage(LIST3, { pin: 'a', seen: 'c' }, NOW);
  assert.strictEqual(q.index, 1); assert.strictEqual(q.prevId, null);
});

test('card pager: a tip that arrives while paging back does not take the card, it is marked new', () => {
  const more = [C('d', NOW - 1000)].concat(LIST3);
  const p = cardPage(more, { pin: 'b', seen: 'c' }, NOW);
  assert.strictEqual(p.card.id, 'b'); assert.strictEqual(p.index, 2); assert.strictEqual(p.total, 4);
  assert.strictEqual(p.fresh, true); assert.strictEqual(p.latestId, 'd');
});

test('PB-120: a card shown less than 6 s ago stays, a newer tip waits marked new', () => {
  const more = [C('d', NOW - 500)].concat(LIST3);
  const p = cardPage(more, { shown: 'c', shownAt: NOW - 2000 }, NOW);
  assert.strictEqual(p.card.id, 'c'); assert.strictEqual(p.held, true); assert.strictEqual(p.latest, false);
  assert.strictEqual(p.fresh, true); assert.strictEqual(p.latestId, 'd');
  assert.strictEqual(HOLD_MS, 6000);
});

test('PB-120: after 6 s the newer tip takes the card', () => {
  const more = [C('d', NOW - 500)].concat(LIST3);
  const p = cardPage(more, { shown: 'c', shownAt: NOW - 6000 }, NOW);
  assert.strictEqual(p.card.id, 'd'); assert.strictEqual(p.held, false);
  assert.strictEqual(cardPage(more, { shown: 'c', shownAt: NOW - 5999 }, NOW).card.id, 'c');
});

test('PB-120: a card under the pointer stays however long it has been shown', () => {
  const more = [C('d', NOW - 500)].concat(LIST3);
  assert.strictEqual(cardPage(more, { shown: 'c', shownAt: NOW - 90000, hover: true }, NOW).card.id, 'c');
  assert.strictEqual(cardPage(more, { shown: 'c', shownAt: NOW - 90000, hover: false }, NOW).card.id, 'd');
});

test('PB-120: the shown card is the newest, or gone from the list: nothing is held', () => {
  assert.strictEqual(cardPage(LIST3, { shown: 'c', shownAt: NOW, hover: true }, NOW).held, false);
  assert.strictEqual(cardPage(LIST3, { shown: 'zz', shownAt: NOW, hover: true }, NOW).card.id, 'c');
});

test('PB-120: the hold wakes the card once at 6 s, not again while only the pointer holds it', () => {
  const more = [C('d', NOW - 500)].concat(LIST3);
  assert.strictEqual(cardPage(more, { shown: 'c', shownAt: NOW - 2000 }, NOW).wakeIn, 4000);
  assert.strictEqual(cardPage(more, { shown: 'c', shownAt: NOW - 2000, hover: true }, NOW).wakeIn, 4000);
  const hov = cardPage(more, { shown: 'c', shownAt: NOW - 6000, hover: true }, NOW);
  assert.strictEqual(hov.held, true); assert.strictEqual(hov.wakeIn, null);
  assert.strictEqual(cardPage(more, { shown: 'c', shownAt: NOW - 90000, hover: true }, NOW).wakeIn, null);
  assert.strictEqual(cardPage(more, { shown: 'd', shownAt: NOW - 2000 }, NOW).wakeIn, null);   // nothing held
});

test('PB-120: "Latest tip" opens the waiting tip at once, under the pointer or inside 6 s, and restarts the hold', () => {
  const more = [C('d', NOW - 500)].concat(LIST3);
  for (const v of [{ shown: 'c', shownAt: NOW - 90000, hover: true }, { shown: 'c', shownAt: NOW - 1000 }]) {
    const p = cardPage(more, v, NOW);
    assert.strictEqual(p.card.id, 'c'); assert.strictEqual(p.held, true);
    const ui = cardNav('latest', p, { pin: null, seen: null }, NOW);
    assert.strictEqual(ui.pin, null); assert.strictEqual(ui.seen, null); assert.deepStrictEqual(ui.shown, { id: 'd', at: NOW });
    const q = cardPage(more, { pin: ui.pin, seen: ui.seen, shown: ui.shown.id, shownAt: ui.shown.at, hover: v.hover }, NOW);
    assert.strictEqual(q.card.id, 'd'); assert.strictEqual(q.held, false); assert.strictEqual(q.latest, true);
  }
  // a tip 1 s later waits behind the tip just opened
  const later = [C('e', NOW + 1000), C('d', NOW - 500)].concat(LIST3);
  const r = cardPage(later, { shown: 'd', shownAt: NOW }, NOW + 1000);
  assert.strictEqual(r.card.id, 'd'); assert.strictEqual(r.held, true); assert.strictEqual(r.wakeIn, 5000);
});

test('PB-120: "Previous tip" during a hold keeps the waiting tip marked new', () => {
  const more = [C('d', NOW - 500)].concat(LIST3);
  const p = cardPage(more, { shown: 'c', shownAt: NOW - 1000 }, NOW);
  const ui = cardNav('prev', p, { pin: null, seen: null }, NOW);
  assert.strictEqual(ui.pin, 'b'); assert.strictEqual(ui.seen, 'c');
  const q = cardPage(more, { pin: ui.pin, seen: ui.seen }, NOW);
  assert.strictEqual(q.card.id, 'b'); assert.strictEqual(q.fresh, true);
  // not held: paging back from the newest marks it seen, as before
  const n = cardNav('prev', cardPage(LIST3, {}, NOW), { pin: null, seen: null }, NOW);
  assert.strictEqual(n.pin, 'b'); assert.strictEqual(n.seen, 'c');
});

test('card pager: a hidden pinned tip falls back to the newest', () => {
  const p = cardPage(LIST3.filter((c) => c.id !== 'b'), { pin: 'b', seen: 'c' }, NOW);
  assert.strictEqual(p.card.id, 'c'); assert.strictEqual(p.latest, true);
});

test('card pager: the N min left card and quiet cards are not paged; a pinned quiet card is', () => {
  const list = [C('__finish', NOW, { kind: 'finish' }), C('q', NOW - 5000, { quiet: true }), C('p', NOW - 6000, { quiet: true, pinned: true })].concat(LIST3);
  const p = cardPage(list, {}, NOW);
  assert.strictEqual(p.total, 4); assert.strictEqual(p.card.id, 'p');
});

test('0.25: a quiet risk and a decision conflict reach the card, a quiet Done? does not', () => {
  const list = [C('d', NOW - 3000, { quiet: true, kind: 'decision_conflict' }), C('r', NOW - 4000, { quiet: true, kind: 'risk' }), C('q', NOW - 5000, { quiet: true, kind: 'onme' })].concat(LIST3);
  const p = cardPage(list, {}, NOW);
  assert.strictEqual(p.total, 5); assert.strictEqual(p.card.id, 'd');
});

test('PB-49: a language-switch marker line becomes a divider, not a spoken line', () => {
  const { f, get } = make();
  f.addTranscript(['[10:31:09] Me (en): Tuesday.', '--- language: en+uk 10:32:00 ---', '--- мова: uk 10:33:00 ---', '--- microphone: the Mac\'s 10:34:00 ---']);
  const t = get().transcript;
  assert.deepStrictEqual(t.map((l) => l.marker || l.speakerId), ['me', 'lang', 'lang']);
  assert.deepStrictEqual(t[1].langs, ['en', 'uk']);
  assert.deepStrictEqual(t[2].langs, ['uk']);
});

test('PB-49: the call-language chip and menu come from the status echo, the tips switch is there for every call', () => {
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const body = src.slice(src.indexOf('function callLangNow'), src.indexOf('function renderMeetEnd'));
  assert.ok(/st\.langs/.test(body) && /st\.me_lang/.test(body), 'main language and set come from the recorder status echo');
  assert.ok(/l\.main && !d\.tips/.test(body) && /lang-tips-open/.test(body), 'PB-381: Tips in for any call, More opens the whole list');
  assert.ok(/call: \['uk','en'\]/.test(src) && /langs: Array\.isArray\(t\.langs\)/.test(src), 'setTipsLang carries the call languages');
  assert.ok(/key: 'call_lang'/.test(body), 'the chip sends call_lang');
  assert.ok(/langIndex\.rows/.test(body) && /LANG_ALL/.test(body), 'the menu lists every language (23.12)');
});

test('PB-49: an ack keeps the key and value it applied and counts, for the window to confirm a tips language', () => {
  const { f } = make();
  f.addItems([{ t: '10:40:00', kind: 'ack', key: 'tips_lang', value: 'en' }]);
  assert.deepStrictEqual({ k: f.ack.key, v: f.ack.value, n: f.ack.n }, { k: 'tips_lang', v: 'en', n: 1 });
  f.addItems([{ t: '10:40:05', kind: 'ack', key: 'tips_lang', value: 'uk' }]);
  assert.strictEqual(f.ack.n, 2);
});

test('PB-49: acks are kept per key, so a later ack in the same batch does not hide the tips language', () => {
  const { f } = make();
  f.addItems([{ t: '10:41:00', kind: 'ack', key: 'tips_lang', value: 'en' }, { t: '10:41:01', kind: 'ack', key: 'call_lang', value: 'en' }]);
  assert.strictEqual(f.acks.tips_lang.value, 'en');
  assert.strictEqual(f.acks.call_lang.value, 'en');
  assert.strictEqual(f.ack.key, 'call_lang');
});

test('0.27.2: the call is ending from End call until the recorder stops', () => {
  const { f } = make();
  f.status = { state: 'recording' };
  assert.strictEqual(f.state().call.ending, false);
  f.ending = true;
  assert.strictEqual(f.state().call.ending, true);
  f.ending = false; f.status = { state: 'stopping' };
  assert.strictEqual(f.state().call.ending, true);
  f.ending = true; f.status = { state: 'stopped' };
  const c = f.state().call;
  assert.strictEqual(c.ending, false); assert.strictEqual(c.state, 'ended');
});

test('PB-130: the call timer of a continued call counts from resumed_at, a normal call from started_at', () => {
  const { f } = make();
  f.status = { state: 'recording', started_at: '2026-11-26T14:30:00+00:00' };
  assert.strictEqual(f.state().call.startedAt, Date.parse('2026-11-26T14:30:00+00:00'));
  f.status = { state: 'recording', started_at: '2026-11-26T14:30:00+00:00', resumed_at: '2026-11-26T15:10:00+00:00' };
  assert.strictEqual(f.state().call.startedAt, Date.parse('2026-11-26T15:10:00+00:00'));
});

// PB-102: the Meeting Sheet's Verbatim blocks reach the window as one list, the text exactly as copied
test('PB-102: verbatim blocks replace the earlier list, keep the text exactly and never become cards', () => {
  const { f, get } = make();
  const text = '## 2. Export\r\n\r\nExports run   every night.\r\n\r\n- CSV  and PDF\r\n';
  f.addItems([{ kind: 'verbatim', sheet: true, items: [{ id: 'b-verbatim-aa11', title: '\u{1F3AF} Demo script', ok: true, text },
    { id: 'v-bad', title: 'Broken', ok: false, text: 'stale', error: 'file not found: gone.md' }] }]);
  const v = get().verbatim;
  assert.strictEqual(v.length, 2);
  assert.strictEqual(v[0].text, text);                                     // no clean(): spaces and line ends kept
  assert.strictEqual(v[0].title, 'Demo script');
  assert.deepStrictEqual([v[1].ok, v[1].text, v[1].error], [false, '', 'file not found: gone.md']);   // no old text
  assert.strictEqual(get().cards.length, 0);
  f.addItems([{ kind: 'verbatim', sheet: true, items: [] }]);              // a Refresh removed them
  assert.deepStrictEqual(get().verbatim, []);
  const { f: f2, get: g2 } = make();
  f2.addItems([{ kind: 'verbatim', items: [{ id: 'x', title: 'T', ok: true, text: '   ' }] }]);
  assert.strictEqual(g2().verbatim[0].ok, false);                          // nothing to show is not ok
});

test('PB-102: verbatimHtml keeps headings, lists and emphasis, escapes everything, changes no word', () => {
  const { verbatimHtml } = require(path.join(__dirname, '../Resources/tips/feed.js'));
  const md = '# Title\n\nThanks, **Emily**. We show *three* _things_ and `code`.\nSecond line.\n\n- one\n  - nested\n- two\n\n1. first\n2. second\n\n> Ask for the date.\n\n```\n<b>## not a heading</b>\n```\n\n<script>alert(1)</script> [docs](https://example.com) ~~old~~';
  const h = verbatimHtml(md);
  assert.ok(h.includes('<h3 class="vb-h">Title</h3>'), h);
  assert.ok(h.includes('Thanks, <strong>Emily</strong>. We show <em>three</em> <em>things</em> and <code>code</code>.<br>Second line.'), h);
  assert.ok(h.includes('<ul><li>one</li><li class="vb-d1">nested</li><li>two</li></ul>'), h);
  assert.ok(h.includes('<ol><li>first</li><li>second</li></ol>'), h);
  assert.ok(h.includes('<blockquote>Ask for the date.</blockquote>'), h);
  assert.ok(h.includes('<pre><code>&lt;b&gt;## not a heading&lt;/b&gt;</code></pre>'), h);
  assert.ok(h.includes('&lt;script&gt;alert(1)&lt;/script&gt; docs <del>old</del>'), h);
  assert.ok(!/<script|<b>|href=/.test(h), h);
  const words = (s) => s.replace(/<[^>]+>/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').match(/[A-Za-z0-9]+/g);
  for (const w of ['Thanks', 'Emily', 'three', 'things', 'Second', 'nested', 'first', 'Ask', 'date', 'alert', 'docs', 'old']) {
    assert.ok(words(h).includes(w), w);
  }
  assert.strictEqual(verbatimHtml('a\r\nb'), '<p>a<br>b</p>');
});

// PB-101: custom blocks come through the same list, marked custom, a checklist renders as boxes
test('PB-101: custom blocks travel with the verbatim ones and keep their custom mark', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'verbatim', sheet: true, items: [{ id: 'b-verbatim-1', title: 'Script', ok: true, text: 'Hi' },
    { id: 'b-custom-c', title: 'SSO checks', ok: true, text: '- [ ] SSO: Confirm Okta', custom: true },
    { id: 'b-custom-n', title: 'Budget', ok: false, text: '', error: 'No source says the budget', custom: true }] }]);
  const v = get().verbatim;
  assert.deepStrictEqual(v.map((x) => [x.id, x.custom]), [['b-verbatim-1', false], ['b-custom-c', true], ['b-custom-n', true]]);
  assert.strictEqual(v[2].ok, false); assert.strictEqual(v[2].error, 'No source says the budget');
  const { verbatimHtml } = require(path.join(__dirname, '../Resources/tips/feed.js'));
  assert.ok(verbatimHtml(v[1].text).includes('☐ SSO: Confirm Okta'));
});

// PB-119 r6 (owner 28.11): HELP NOW showed an answer card, then the model's answer takes its place, marked updated
test('PB-119: the model answer replaces the HELP NOW card in place and is marked updated', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:40:00', kind: 'tip', level: 'red', uid: 'h7-123', gist: '\u{1F198} Price is too high', phrase: 'Orbit pays back in 4 months.', source: 'Answer card: Price is too high' },
    { t: '10:41:00', kind: 'tip', level: 'orange', gist: '\u{1F7E0} Room question: who tests the pilot?', phrase: 'Our QA.' }]);
  const before = get().cards.map((c) => c.id);
  assert.strictEqual(get().cards.find((c) => c.id === 'u:h7-123').updated, false);
  f.addItems([{ t: '10:40:02', kind: 'tip', level: 'red', uid: 'h7-123', updated: true, gist: '\u{1F198} The pricing page is in English', phrase: 'Yes, in English and Ukrainian.' }]);
  const cards = get().cards, c = cards.find((x) => x.id === 'u:h7-123');
  assert.deepStrictEqual(cards.map((x) => x.id), before, 'same place, no new card');
  assert.strictEqual(c.updated, true);
  assert.strictEqual(c.say, 'Yes, in English and Ukrainian.');
  assert.strictEqual(c.source, '');
});

// PB-119 r7: what the PM did to the card before the model's answer came wins: a hidden card stays hidden, an edit stays
test('PB-119: an update keeps the PM hide and the PM edit of the HELP NOW card', () => {
  const { f, get } = make();
  const card = (uid) => ({ t: '10:40:00', kind: 'tip', level: 'red', uid, gist: '\u{1F198} Price is too high', phrase: 'Orbit pays back in 4 months.', source: 'Answer card: Price is too high' });
  const upd = (uid) => ({ t: '10:40:02', kind: 'tip', level: 'red', uid, updated: true, gist: '\u{1F198} The pricing page is in English', phrase: 'Yes, in English.' });
  f.addItems([card('h1-1'), card('h2-2')]);
  f.mark('u:h1-1', { state: 'hidden' });
  f.edit('u:h2-2', 'Mike will send the price sheet.');
  f.addItems([upd('h1-1'), upd('h2-2')]);
  const a = get().cards.find((x) => x.id === 'u:h1-1'), b = get().cards.find((x) => x.id === 'u:h2-2');
  assert.strictEqual(a.state, 'hidden');
  assert.strictEqual(a.updated, true);
  assert.strictEqual(b.say, 'Mike will send the price sheet.');
  assert.strictEqual(b.edited, true);
});

// PB-119 r10: a rating of the answer card is not carried over to the model answer that takes its place; a rating of
// the update itself survives the next update of that row
test('PB-119: a rating of the HELP NOW card does not carry over to its update', () => {
  const { f, get } = make();
  f.addItems([{ t: '10:40:00', kind: 'tip', level: 'red', uid: 'sos1-1', gist: '\u{1F198} Price is too high', phrase: 'Orbit pays back in 4 months.', source: 'Answer card: Price is too high' }]);
  f.mark('u:sos1-1', { rating: { v: 'not_useful', reasons: ['off_topic'], comment: '' } });
  const upd = { t: '10:40:02', kind: 'tip', level: 'red', uid: 'sos1-1', updated: true, gist: '\u{1F198} The pricing page is in English', phrase: 'Yes, in English.' };
  f.addItems([upd]);
  assert.strictEqual(get().cards[0].updated, true);
  assert.strictEqual(get().cards[0].rating, undefined);
  f.mark('u:sos1-1', { rating: { v: 'used', reasons: [], comment: '' } });
  f.addItems([upd]);
  assert.strictEqual(get().cards[0].rating.v, 'used');
});

// PB-176 (tester 04.12): HELP NOW's holding line shows at once as its own kind, and the answer under its uid replaces it
test('PB-176: the holding line is its own card and the answer takes its place', () => {
  const { f, get } = make();
  const hold = { t: '10:40:00', at: '10:40:00', kind: 'hold', uid: 'sos7-123', hold: 'question', lang: 'en', phrase: 'Good question, let me check that.' };
  f.addItems([hold]);
  let c = get().cards.find((x) => x.id === 'u:sos7-123');
  assert.strictEqual(c.kind, 'hold');
  assert.strictEqual(c.say, 'Good question, let me check that.');
  assert.strictEqual(c.key, 'Good question, let me check that.');
  f.mark('u:sos7-123', { state: 'hidden' });
  f.addItems([{ t: '10:40:02', kind: 'tip', level: 'red', uid: 'sos7-123', gist: '\u{1F198} A seat is 40 USD', phrase: 'A seat is 40 USD a month.' }]);
  const cards = get().cards.filter((x) => x.id === 'u:sos7-123');
  assert.strictEqual(cards.length, 1, 'one card: the answer replaced the line');
  c = cards[0];
  assert.strictEqual(c.kind, 'answer');
  assert.strictEqual(c.updated, false, 'not marked updated: the line was no answer');
  assert.strictEqual(c.state, 'active', 'hiding the line never hides the answer');
  f.addItems([hold]);
  assert.strictEqual(get().cards.find((x) => x.id === 'u:sos7-123').kind, 'answer', 'a repeated line never goes back over the answer');
  f.addItems([{ t: '10:41:00', at: '10:41:00', kind: 'hold', uid: 'sos8-1', phrase: 'One moment, let me check that.' }, { kind: 'retract', uid: 'sos8-1' }]);
  assert.strictEqual(get().cards.find((x) => x.id === 'u:sos8-1'), undefined, 'a line with no answer is taken back');
});

// PB-107 review round 2: the window holds the same "card" name back for 10 minutes, so the engine names each goal
// card by its line; a second goal card 6 minutes later is shown, a repeat of one name is not.
test('PB-107: each goal card has its own name and passes', () => {
  let t = NOW;
  const f = new Feed({ setState: () => {}, tr, now: () => t });
  const goal = (stamp) => ({ kind: 'card', card: 'brief-goal-' + stamp, uid: 'goal' + stamp, level: 'orange',
    gist: '\u{1F3AF} Your ask: the support contract', t: '10:00:10', at: '10:00:10' });
  assert.strictEqual(f.cardPasses(goal('100010')), true);
  t += 6 * 60 * 1000;
  assert.strictEqual(f.cardPasses(goal('100610')), true);
  assert.strictEqual(f.cardPasses(goal('100610')), false);
});

// ---------- ask threads, B2 (spec 07.12): the engine's .threads.jsonl events become the window's threads ----------
const TEV = (o) => Object.assign({ schema_version: 1, engine: 'app', kind: 'thread', at: '10:40:00' }, o);
const STRIPE = [
  TEV({ thread: 'q1', step: 'q1', event: 'status', status: 'searching', q: 'Was Stripe in Phase 2?' }),
  TEV({ thread: 'q1', step: 'q1', event: 'preliminary', preliminary: true, gist: 'No, Stripe was not in Phase 2', phrase: 'Stripe was not part of Phase 2.', model: 'claude-haiku-5-5' }),
  TEV({ thread: 'q1', step: 'q1', event: 'final', answered: true, short: 'Yes, Stripe subscriptions were in Phase 2', say: 'Yes, Stripe subscriptions were part of Phase 2.',
    details: 'Phase 2 covered subscriptions.\n\nThe price sync moved to Phase 3.', facts: [{ text: 'Stripe subscriptions in Phase 2', date: '2026-10-02', owner: 'Mike' }],
    sources: [{ ref: 'research/phase-2-scope.md', quote: 'Stripe subscriptions: in scope' }], route: 'api', model: 'claude-opus-5-5',
    replaces: 'preliminary', changed: { was: 'No, Stripe was not in Phase 2', now: 'Yes, Stripe subscriptions were in Phase 2' } }),
  TEV({ thread: 'q1', step: 'q1', event: 'status', status: 'found' })
];

test('threads: events build one thread with one current answer that replaced the preliminary', () => {
  const { f, get } = make();
  f.addThreadEvents(STRIPE.slice(0, 2));
  let th = get().threads;
  assert.strictEqual(th.length, 1);
  assert.strictEqual(th[0].id, 'q1'); assert.strictEqual(th[0].q, 'Was Stripe in Phase 2?'); assert.strictEqual(th[0].status, 'searching');
  assert.strictEqual(th[0].steps[0].preliminary.gist, 'No, Stripe was not in Phase 2');
  assert.strictEqual(th[0].steps[0].answer, null);
  f.addThreadEvents(STRIPE.slice(2));
  th = get().threads;
  const st = th[0].steps[0];
  assert.strictEqual(th[0].status, 'found');
  assert.strictEqual(st.answer.short, 'Yes, Stripe subscriptions were in Phase 2');
  assert.strictEqual(st.preliminary, null, 'the final answer replaced the preliminary one');
  assert.deepStrictEqual(st.changed, { was: 'No, Stripe was not in Phase 2', now: 'Yes, Stripe subscriptions were in Phase 2' });
  assert.strictEqual(st.answer.sources[0].ref, 'research/phase-2-scope.md');
  assert.strictEqual(th[0].finalAt > 0, true);
});

test('threads: a preliminary after the final never comes back', () => {
  const { f, get } = make();
  f.addThreadEvents([STRIPE[0], STRIPE[2], STRIPE[1]]);
  const st = get().threads[0].steps[0];
  assert.strictEqual(st.preliminary, null);
  assert.strictEqual(st.answer.short, 'Yes, Stripe subscriptions were in Phase 2');
});

test('threads: a follow-up is a step of its thread; clarify options; the newest thread first', () => {
  const { f, get } = make();
  f.addThreadEvents(STRIPE);
  f.addThreadEvents([TEV({ thread: 'q1', step: 'q2', event: 'status', status: 'searching', q: 'and the price sync?', parent: 'q1' }),
    TEV({ thread: 'q1', step: 'q2', event: 'clarify', options: ['Phase 2 price', 'Pilot price'] }),
    TEV({ thread: 'q1', step: 'q2', event: 'status', status: 'clarify' }),
    TEV({ thread: 'q3', step: 'q3', event: 'status', status: 'searching', q: 'Who signed the NDA?', at: '10:41:00' })]);
  const th = get().threads;
  assert.deepStrictEqual(th.map((x) => x.id), ['q3', 'q1']);
  const q1 = th[1];
  assert.strictEqual(q1.steps.length, 2); assert.strictEqual(q1.steps[1].q, 'and the price sync?');
  assert.deepStrictEqual(q1.steps[1].clarify, ['Phase 2 price', 'Pilot price']);
  assert.strictEqual(q1.status, 'clarify');
  assert.strictEqual(get().threadsOpen, 2, 'threads at work: searching or clarify');
});

test('threads: Codex says its model is fixed; a not found answer keeps the preliminary visible', () => {
  const { f, get } = make();
  f.addThreadEvents([TEV({ thread: 'q4', step: 'q4', event: 'status', status: 'searching', q: 'Budget left?' }),
    TEV({ thread: 'q4', step: 'q4', event: 'preliminary', preliminary: true, gist: 'About 40 hours' }),
    TEV({ thread: 'q4', step: 'q4', event: 'final', answered: false, short: 'Nothing on the budget in the folders', route: 'codex', model: 'codex/default', model_fixed: true }),
    TEV({ thread: 'q4', step: 'q4', event: 'status', status: 'not_found' })]);
  const th = get().threads[0], st = th.steps[0];
  assert.strictEqual(th.status, 'not_found');
  assert.strictEqual(st.answer.modelFixed, true);
  assert.strictEqual(st.preliminary.gist, 'About 40 hours', 'nothing found does not take the quick answer away');
});

test('threads: the spend limit in the middle of a search ends it with status limit and no answer (PB-179 r1)', () => {
  const { f, get } = make();
  f.addThreadEvents([TEV({ thread: 'q5', step: 'q5', event: 'status', status: 'searching', q: 'Budget left?' }),
    TEV({ thread: 'q5', step: 'q5', event: 'preliminary', preliminary: true, gist: 'About 40 hours' }),
    TEV({ thread: 'q5', step: 'q5', event: 'status', status: 'limit', route: 'api', model: 'claude-sonnet-5-5' })]);
  const th = get().threads[0], st = th.steps[0];
  assert.strictEqual(th.status, 'limit');
  assert.ok(!st.answer, 'no final answer');
  assert.strictEqual(st.preliminary.gist, 'About 40 hours');
  assert.strictEqual(get().threadsOpen, 0, 'a thread stopped by the limit is not at work');
});

test('threads: a search that broke is status failed with its error, not at work, never "not found" (PB-179 r3, B1)', () => {
  const { f, get } = make();
  f.addThreadEvents([TEV({ thread: 'q6', step: 'q6', event: 'status', status: 'searching', q: 'Who owns the rollout?' }),
    TEV({ thread: 'q6', step: 'q6', event: 'preliminary', preliminary: true, gist: 'Mike owns it' }),
    TEV({ thread: 'q6', step: 'q6', event: 'final', answered: false, error: 'server_sources_unavailable', route: 'api', model: 'claude-opus-5-5' }),
    TEV({ thread: 'q6', step: 'q6', event: 'status', status: 'failed' })]);
  const th = get().threads[0], st = th.steps[0];
  assert.strictEqual(th.status, 'failed');
  assert.strictEqual(st.answer.error, 'server_sources_unavailable');
  assert.strictEqual(st.preliminary.gist, 'Mike owns it', 'the quick answer stays, marked preliminary');
  assert.strictEqual(get().threadsOpen, 0, 'a failed search is not at work');
  // the window says so in both languages: its own status, a line for a broken search, its own line for the server
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  assert.ok(/failed: 'Search failed'/.test(src) && /failed: 'Пошук не вдався'/.test(src), 'status label EN and UK');
  assert.strictEqual((src.match(/serverNA: '/g) || []).length, 2, 'server line EN and UK');
  assert.ok(/!a\.answered && a\.error\)/.test(src) && /'server_sources_unavailable' \? th\.serverNA : th\.failed/.test(src), 'the error line is drawn');
});

test('threads: thread_ref is a thin quiet row in the feed, never an answer card or the hero', () => {
  const { f, get } = make();
  f.addItems([{ schema_version: 1, engine: 'app', kind: 'thread_ref', thread: 'q1', q: 'Was Stripe in Phase 2?', t: '10:40:00', at: '10:40:00' }]);
  const cards = get().cards;
  assert.strictEqual(cards.length, 1);
  assert.strictEqual(cards[0].kind, 'threadref'); assert.strictEqual(cards[0].thread, 'q1');
  assert.strictEqual(cards[0].question, 'Was Stripe in Phase 2?'); assert.strictEqual(cards[0].quiet, true);
});

// ---------- PB-253-D: agenda points, the engine's time budget, the owner and date card ----------
const LIST_BRIEF = '# Brief\n\n## Checklist\n- [ ] **Open items:** walk the 3 to confirm <!-- agenda:g1 -->\n  - [ ] Pilot date <!-- agenda:g1.1 -->\n  - [x] Test accounts <!-- agenda:g1.2 -->\n\t- [ ] Invoice owner <!-- agenda:g1.3 -->\n- [ ] Pricing <!-- agenda:g2 -->\n';

test('PB-253-D brief checklist: indented sub-lines are points of the item above, not items; markers never show', () => {
  const { f, get } = make();
  f.setPrepDoc({ text: LIST_BRIEF, at: '09:40' });
  const ag = get().agenda;
  assert.strictEqual(ag.length, 2);
  assert.deepStrictEqual(ag[0].points.map((p) => [p.text, p.covered]), [['Pilot date', false], ['Test accounts', true], ['Invoice owner', false]]);
  assert.strictEqual(ag[0].k, 1); assert.strictEqual(ag[0].n, 3);
  assert.strictEqual(ag[1].points.length, 0); assert.strictEqual(ag[1].n, 0);
  assert.ok(!JSON.stringify(ag).includes('agenda:'));
  assert.ok(!JSON.stringify(get().brief).includes('agenda:'));
});

test('PB-253-D brief checklist: an evenly indented list stays items; a heading ends the item above', () => {
  const { f, get } = make();
  f.setPrepDoc({ text: '## A\n  - [ ] One\n  - [ ] Two\n## B\n    - [ ] Three\n      - [ ] Three a\n', at: '09:40' });
  assert.deepStrictEqual(get().agenda.map((a) => a.title), ['One', 'Two', 'Three']);
  assert.deepStrictEqual(get().agenda[2].points.map((p) => p.text), ['Three a']);
});

test('PB-253-D engine agenda: points with covered marks come through; a plain item has none; k of n counts covered', () => {
  const { f, get } = make();
  f.addItems([{ kind: 'agenda', items: [
    { id: 'g1', text: 'Open items', cur: true, points: [{ id: 'g1.1', text: 'Pilot date', covered: true }, { id: 'g1.2', text: 'Accounts', covered: false }] },
    { id: 'g2', text: 'Pricing' }] }]);
  const ag = get().agenda;
  assert.deepStrictEqual(ag[0].points, [{ id: 'g1.1', text: 'Pilot date', covered: true }, { id: 'g1.2', text: 'Accounts', covered: false }]);
  assert.strictEqual(ag[0].k, 1); assert.strictEqual(ag[0].n, 2);
  assert.strictEqual(ag[1].n, 0); assert.deepStrictEqual(ag[1].points, []);
  assert.strictEqual(ag[0].state, 'now');
});

function makeAt() {
  let last = null, t = NOW;
  const f = new Feed({ setState: (s) => { last = s; }, tr, now: () => t });
  return { f, get: () => last, tick: (ms) => { t += ms; f.emit(); } };
}
const REC = { state: 'recording', system_audio: 'ok', started_at: new Date(NOW - 50 * 60000).toISOString() };

test('PB-253-D minutes_left: the engine budget wins over the calendar end, and counts down between records', () => {
  const { f, get, tick } = makeAt();
  f.setStatus(Object.assign({ minutes_left: 3 }, REC));                  // the calendar says 3
  assert.strictEqual(get().call.minutesLeft, 3);
  f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 20, budget_min: 70, budget_from: 'said' }]);
  assert.strictEqual(get().call.minutesLeft, 20);                         // the engine says 20: no finish card
  tick(5 * 60000 + 1000);
  assert.strictEqual(get().call.minutesLeft, 15);
  tick(30 * 60000);
  assert.ok(get().call.minutesLeft < 0);                                  // past the budget: no "N min left" card
  f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 0, budget_min: 70, budget_from: 'said' }]);
  assert.ok(get().call.minutesLeft < 0);                                  // the engine's 0 does not bring it back
});

test('PB-253-D minutes_left: a record replayed from earlier counts from its own time', () => {
  const { f, get } = make();                                              // now is 10:45:00
  f.setStatus(Object.assign({ minutes_left: 3 }, REC));
  f.addItems([{ kind: 'situation', topic: 'x', t: '10:30:00', at: '10:30:00', minutes_left: 20, budget_from: 'sheet' }]);
  assert.strictEqual(get().call.minutesLeft, 5);
});

test('PB-253-D minutes_left: an engine budget from the calendar does not beat the app calendar end', () => {
  // Event 10:00-10:30, recording from 10:08: at 10:25 the app says 5 (wall clock), the engine 13 (length from the start).
  const { f, get } = makeAt();
  f.setStatus(Object.assign({ minutes_left: 3 }, REC));
  f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 13, budget_min: 30, budget_from: 'calendar' }]);
  assert.strictEqual(get().call.minutesLeft, 3);
  f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 13, budget_min: 30, budget_from: 'config' }]);
  assert.strictEqual(get().call.minutesLeft, 3);
  const g = makeAt(); g.f.setStatus(REC);                                 // no calendar end in the app: the engine value
  g.f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 13, budget_min: 30, budget_from: 'config' }]);
  assert.strictEqual(g.get().call.minutesLeft, 13);
});

test('PB-253-D minutes_left: without the engine field (guessed budget) the calendar end stays', () => {
  const { f, get } = makeAt();
  f.setStatus(Object.assign({ minutes_left: 7 }, REC));
  f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 20 }]);      // no budget_from: not better than the calendar
  assert.strictEqual(get().call.minutesLeft, 7);
  f.addItems([{ kind: 'situation', topic: 'x', minutes_left: 20, budget_from: 'said' }]);
  assert.strictEqual(get().call.minutesLeft, 20);
  f.addItems([{ kind: 'situation', topic: 'y' }]);                        // the latest record has no budget field
  assert.strictEqual(get().call.minutesLeft, 7);
  const g = makeAt(); g.f.setStatus(REC); g.f.addItems([{ kind: 'situation', topic: 'z' }]);
  assert.strictEqual(g.get().call.minutesLeft, null);
});

test('PB-253-D owner and date card: an ordinary orange card, one per uid', () => {
  const { f, get } = make();
  const card = { kind: 'tip', level: 'orange', trigger: 'timer_checkpoint', uid: 'timecoach-owner-date', src: '11:30:00', t: '11:30:00', at: '11:30:00',
    gist: '\u23F1 No owner or date yet: 2', items: ['Pilot date (no owner, no date)', 'Invoice owner (no date)'], phrase: 'While we have time: who takes "Pilot date" and by when?', note: 'call time', engine: 'app' };
  f.addItems([card]); f.addItems([Object.assign({}, card)]);
  assert.strictEqual(get().cards.length, 1);
  assert.strictEqual(get().cards[0].items.length, 2);
  assert.ok(/No owner or date yet: 2/.test(get().cards[0].question));
  assert.ok(!/\u23F1/.test(get().cards[0].question));
});

test('PB-253-D the opened agenda: "k of n" and the points with a covered mark, no click on a point, text escaped', () => {
  const src = require('fs').readFileSync(path.join(__dirname, '../Resources/tips/tips.js'), 'utf8');
  const at = src.indexOf('function agendaRowHtml');
  const body = src.slice(at, src.indexOf('\n  }\n', at) + 4);
  const esc = (x) => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const row = new Function('esc', body + '\nreturn agendaRowHtml;')(esc);
  const en = { agState: { todo: 'not raised', now: 'now' }, agPoints: (k, n) => `${k} of ${n}`, agPointState: (c) => c ? 'covered' : 'not covered yet' };
  const a = { id: 'g1', title: 'Open items', full: 'Open items', state: 'now', k: 1, n: 2,
    points: [{ id: 'g1.1', text: 'Pilot <b>date</b>', covered: true }, { id: 'g1.2', text: 'Accounts', covered: false }] };
  const html = row(a, en);
  assert.ok(html.includes('<span class="kn">1 of 2</span>'));
  assert.ok(html.includes('class="pt covered"') && html.includes('class="pt open"'));
  assert.ok(html.includes('Pilot &lt;b&gt;date&lt;/b&gt;') && !html.includes('<b>'));
  assert.strictEqual((html.match(/data-act=/g) || []).length, 1);          // the item only
  assert.ok(html.includes('covered&quot;') === false && html.includes('Accounts, not covered yet'));
  const plain = row({ id: 'g2', title: 'Pricing', state: 'todo', k: 0, n: 0, points: [] }, en);
  assert.ok(!plain.includes('kn') && !plain.includes('pts'));
});

test('PB-250: the call type and mode reach the window state', () => {
  const { f, get } = make();
  f.addItems([DEMO[2]]);
  assert.strictEqual(get().call.callMode, null);                                  // no call type given: as before
  f.addItems([{ t: '10:30:00', kind: 'call_mode', call_kind: 'internal_daily', tips_mode: 'listener', source: 'calendar' }]);
  assert.deepStrictEqual(get().call.callMode, { kind: 'internal_daily', mode: 'listener', source: 'calendar' });
  assert.strictEqual(get().cards.length, 1);                                      // the row is no card
  f.addItems([{ t: '10:32:00', kind: 'call_mode', call_kind: 'client_call', tips_mode: 'full', source: 'series' }]);
  assert.strictEqual(get().call.callMode.source, 'series');
});

test('PB-250 r2: the recorder\'s own cards (prepared, Meeting Sheet) follow the mode; HELP NOW and engine cards stay', () => {
  const mode = (m) => ({ t: '10:30:00', kind: 'call_mode', call_kind: m === 'quiet' ? 'one_on_one' : 'internal_daily', tips_mode: m, source: 'calendar' });
  const rec = (id, extra) => Object.assign({ t: '10:31:00', at: '10:31:00', kind: 'card', card: id, level: 'orange', gist: 'Ask about the ' + id }, extra || {});
  const shown = (get, id) => get().cards.some((c) => c.card === id && c.state !== 'hidden');
  // no call_mode row, or full: as before
  { const { f, get } = make(); f.addItems([rec('pricing')]); assert.ok(shown(get, 'pricing')); }
  { const { f, get } = make(); f.addItems([mode('full'), rec('pricing')]); assert.ok(shown(get, 'pricing')); }
  for (const m of ['quiet', 'listener']) {
    const { f, get } = make();
    f.addItems([mode(m), rec('pricing')]);
    assert.ok(!shown(get, 'pricing'), m + ': a recorder card is held');
    f.addItems([rec('sos-1', { level: 'red', gist: '\u{1F198} Pricing', sos: true })]);
    assert.ok(shown(get, 'sos-1'), m + ': HELP NOW the PM asked for stays');
    f.addItems([rec('brief-goal-1', { engine: 'app', schema_version: 1 })]);
    assert.ok(shown(get, 'brief-goal-1'), m + ': an engine card was already checked by the engine');
  }
  // the PM's turn in a presentation is the PM's turn: listener keeps it, quiet does not
  { const { f, get } = make(); f.addItems([mode('listener'), rec('handoff-3', { level: 'red' })]); assert.ok(shown(get, 'handoff-3')); }
  { const { f, get } = make(); f.addItems([mode('quiet'), rec('handoff-3', { level: 'red' })]); assert.ok(!shown(get, 'handoff-3')); }
  // a card held in quiet is not counted as seen: back to full, the same card shows
  { const { f, get } = make(); f.addItems([mode('quiet'), rec('pricing'), mode('full'), rec('pricing')]); assert.ok(shown(get, 'pricing')); }
});

test('PB-337: no way translates -> one quiet info note, below every warning', () => {
  const { f } = make();
  f.setStatus({ state: 'recording', translate_off: true });
  assert.strictEqual(f.alert().text, 'translateOff');
  assert.strictEqual(f.alert().level, 'info');
  f.setStatus({ state: 'recording', translate_off: true, mic: 'stalled' });
  assert.strictEqual(f.alert().text, 'Mic stopped');
  f.setStatus({ state: 'recording', translate_off: false });
  assert.strictEqual(f.alert(), null);
});

test('PB-354: the transcript lag shows over 10 s, not at 4-10 s', () => {
  const { f } = make();
  f.setStatus({ state: 'recording', asr_lag_s: 8 });
  assert.strictEqual(f.alert(), null);
  f.setStatus({ state: 'recording', asr_lag_s: 10 });
  assert.strictEqual(f.alert(), null);
  f.setStatus({ state: 'recording', asr_lag_s: 12.4 });
  assert.strictEqual(f.alert().text, 'Behind');
  assert.strictEqual(f.alert().level, 'warn');
});

test('PB-354: Auto turned Light on -> one info note for 30 s, never for Light by hand', () => {
  let now = NOW, last = null;
  const f = new Feed({ setState: (s) => { last = s; }, tr: (k, p) => (k === 'lightOn' ? `light: ${p.why}` : k), now: () => now });
  f.setStatus({ state: 'loading_model', load_mode: 'light', load_reason: 'battery' });
  f.setStatus({ state: 'recording', load_mode: 'light', load_reason: 'battery' });
  assert.strictEqual(f.alert().text, 'light: lightBattery');
  assert.strictEqual(f.alert().level, 'info');
  f.setStatus({ state: 'recording', load_mode: 'light', load_reason: 'battery', asr_lag_s: 15 });
  assert.strictEqual(f.alert().text, 'asrBehind', 'a lag warning comes first');
  now += 31000;
  f.setStatus({ state: 'recording', load_mode: 'light', load_reason: 'battery' });
  assert.strictEqual(f.alert(), null, 'said once: gone after 30 s and not shown again');
  now += 60000;
  f.setStatus({ state: 'recording', load_mode: 'light', load_reason: 'battery' });
  assert.strictEqual(f.alert(), null);
  const g = make();
  g.f.setStatus({ state: 'recording', load_mode: 'light', load_reason: 'manual' });
  assert.strictEqual(g.f.alert(), null, 'the person chose Light: nothing to say');
  g.f.setStatus({ state: 'recording', load_mode: 'full', load_reason: null });
  assert.strictEqual(g.f.alert(), null);
  void last;
});

console.log(`feed tests: ${passed} passed, ${failures} failed`);
process.exit(failures ? 1 : 0);
