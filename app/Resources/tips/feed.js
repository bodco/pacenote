/* Pacenote 0.8 (F2): the feed adapter of the tips window.
 *
 * The recorder and the tips engine write an item stream (<stem>.app.tips.jsonl) that is shared with the
 * live-tips skill and its own window (live-transcriber). The app keeps pushing those raw items, the
 * recorder status, the transcript and the speakers through the same calls as before (addItems, setStatus,
 * addTranscript, setSpeakers, setPrepDoc, setPrep, setUpNext). This file turns them into the state of the
 * new window (LiveTips.setState, REDESIGN-SPEC 3.10). Pure logic, no DOM: tested with node in
 * app/Tests/feed.test.js.
 */
(function (root) {
  'use strict';

  // Emoji are never shown (the engine and the recorder still put them in headlines).
  const EMOJI = /[\p{Extended_Pictographic}\u{1F1E6}-\u{1F1FF}\u{FE0F}\u{200D}\u{20E3}]/gu;
  function clean(s) { return String(s == null ? '' : s).replace(EMOJI, '').replace(/\s+/g, ' ').trim(); }
  function itemText(x) { return typeof x === 'string' ? x : (x && x.text) || ''; }

  /** "10:31:40" today, in ms; a time more than an hour ahead belongs to yesterday. */
  function hmsToMs(hms, now) {
    const m = /^(\d\d):(\d\d)(?::(\d\d))?$/.exec(String(hms || '').trim());
    if (!m) return now;
    const d = new Date(now);
    d.setHours(+m[1], +m[2], +(m[3] || 0), 0);
    let ms = d.getTime();
    if (ms - now > 3600000) ms -= 86400000;
    return ms;
  }

  const ASKS_RX = /^(.{1,48}?)\s+(?:asks|asked|wants to know|питає|запитує|питала|питав|просить)\s*[:,]?\s+(.+)$/i;
  const ROOM_RX = /^(?:room question|question from the room|питання із зали|питання залу|питання)\s*:\s*(.+)$/i;
  const TURN_RX = /(your turn|over to you|твоя черга|ваша черга|твій виступ|your speech)/i;
  const UNCHECKED_RX = /(call picture|unchecked|картин[аи] дзвінка|не перевірено)/i;

  function Feed(opts) {
    this.setState = opts.setState;
    this.tr = opts.tr || ((k) => k);
    this.now = opts.now || (() => Date.now());
    this.reset();
  }

  Feed.prototype.reset = function () {
    this.cards = [];            // newest last
    this.byId = {};
    this.takes = {};            // PB-316: new card id -> the place of the card it replaces (retract with replaced_by came first)
    this.edits = {};            // id -> {say} corrected in the window
    this.local = {};            // id -> {state, pinned, rating} set in the window
    this.cardSeen = {};
    this.sit = null;
    this.engineLeft = null;     // PB-253-D: {min, at, from} from the engine's situation record, else null
    this.onMeDone = {};
    this.onMeFix = {};          // 0.8.5: id -> the PM's own wording, or '' for "not mine"
    this.agendaEngine = null;   // from the engine's "agenda" item (wins over the brief's checklist)
    this.deal = null;           // 0.8.7 (H4): the engine's "deal" item in Sales mode (rules/sales.yaml), else null
    this.agendaBrief = [];
    this.agendaManual = {};     // id -> state, set by a click on a segment
    this.sheetQs = [];          // 0.10.0 (Meeting Sheet, phase 7): the sheet's questions from the recorder, todo | asked
    this.sheetQManual = {};     // id -> state the PM set with a click
    this.facts = [];
    this.slides = null;
    this.outline = null;
    this.outlinePos = null;
    // 0.8.5 (rules/presentation.yaml): the recorder's time line, the current slide and "Move to slide N?"
    this.timeline = null;
    this.slideN = null;
    this.slideRx = 0;
    this.follow = null;
    this.moveAsk = null;
    this.recap = '';
    this.status = {};
    this.heard = false;
    this.silentSince = null;
    this.speakers = {};
    this.transcript = [];
    this.channels = { me: null, them: null };
    this.brief = null;
    this.briefText = '';
    this.briefAt = '';
    this.prep = 'none';
    this.next = null;
    this.starting = 0;
    this.ending = false;
    this.title = '';
    this.renamed = false;
  };

  Feed.prototype.rename = function (t) { this.title = clean(t); this.renamed = true; this.emit(); };

  // ---------- cards ----------

  Feed.prototype.idOf = function (it) {
    if (it.uid) return 'u:' + it.uid;
    if (it.card) return 'c:' + it.card;
    return 'g:' + (it.kind || 'tip') + '|' + (it.t || '') + '|' + clean(it.gist).slice(0, 40);
  };

  Feed.prototype.kindOf = function (it) {
    const k = it.kind || 'tip', g = String(it.gist || '');
    // 0.10.0 co-driver: a question someone asked on the call (heard, then its answer) is an answer card, so it takes
    // the big place like any other answer, not a docs line under Earlier
    if (k === 'answer' && (it.trigger === 'heard' || it.trigger === 'heard_answer')) return 'answer';
    if (k === 'answer' || k === 'fact' || k === 'card') return 'docs';
    if (k === 'speech') return 'turn';
    // 0.8.7 (H4): sales tips keep their own kind and label (rules/sales.yaml > tips)
    if (['objection', 'qualify', 'pain', 'next_step', 'competitor', 'signal', 'price_limit', 'stakeholder'].includes(it.sales)) return it.sales;
    if (k === 'status') return 'neutral';
    if (k === 'wrapup') return 'neutral';
    if (/^\s*\u{1F50E}/u.test(g)) return 'docs';
    if (TURN_RX.test(g) || /^\s*\u{1F5E3}/u.test(g)) return 'turn';
    if (it.level === 'red' || it.level === 'orange' || /^\s*\u{1F198}/u.test(g)) return 'answer';
    return 'neutral';
  };

  // Theme pass stage 3 (2026-11-19): a card reads as key / detail / phrase / source. key = the strongest line (the
  // answer or what is going on), line = the ready phrase under the detail, qline = the small question line above.
  // say stays what the PM edits and what Earlier shows; sayIsKey says which of the two lines it is.
  function keyLines(c, o) {
    c.detail = c.why;
    c.qline = ''; c.key = c.say; c.line = ''; c.sayIsKey = true;
    if (o.answerKind) {
      if (o.heard || !o.gist) return;
      c.key = o.gist;
      if (c.say && c.say !== o.gist) { c.line = c.say; c.sayIsKey = false; }
      return;
    }
    if (o.asked && c.question) {
      c.qline = (c.who ? c.who + ': ' : '') + c.question;
      return;
    }
    if (o.phrase && c.question === o.gist && c.say === o.phrase) {
      c.key = o.gist; c.line = o.phrase; c.sayIsKey = false;
    }
  }

  Feed.prototype.toCard = function (it) {
    const kind = this.kindOf(it);
    // 2026-11-05: why = the context line. Theme pass stage 3 (2026-11-19): it is called detail now, why is still read.
    const gist = clean(it.gist), phrase = clean(it.phrase), why = clean(it.detail || it.why);
    // 0.8.5 (owner): a speech point may carry its full text ({text, full}, speech.md); it opens under the line.
    const pts = (it.items || []).map((x) => ({ t: clean(itemText(x)), f: x && typeof x === 'object' ? clean(x.full) : '' })).filter((p) => p.t);
    const items = pts.map((p) => p.t);
    let who = '', question = '', say = '', meta = '', source = '', unverified = false, asked = false, answerKind = false;
    if ((it.kind === 'answer' || it.kind === 'fact') && it.q != null) {
      const q = clean(it.q).replace(/^(find|знайди|пошук)\s*:\s*/i, '');
      const shorter = /^shorter\b|^коротше\b/i.test(q);
      meta = shorter ? this.tr('shorterMeta') : this.tr('searched', { q });
      // 0.10.0 co-driver: a question someone asked on the call (heard), searched by Pacenote, not typed by the PM
      if (it.trigger === 'heard' || it.trigger === 'heard_answer') {
        meta = this.tr(it.trigger === 'heard' ? 'heardMeta' : 'heardAnswer', { q, who: clean(it.who || '') });
        who = clean(it.who || ''); question = q;
      }
      answerKind = true;
      say = phrase || gist;
      if (!phrase && items.length) { say = gist; }
      if (it.trigger === 'heard') say = clean(it.note) || gist;     // 0.10.0: heard, searching, until the answer comes
    } else {
      let m;
      if ((m = ASKS_RX.exec(gist))) { who = clean(m[1]); question = clean(m[2]); say = phrase; asked = true; }
      else if ((m = ROOM_RX.exec(gist))) { question = clean(m[1]); say = phrase; asked = true; }
      else if (phrase) { question = gist; say = phrase; }
      else { say = gist; }
      if (!say) { say = question; question = ''; }
    }
    let note = clean(it.note);
    if (UNCHECKED_RX.test(note)) { unverified = true; note = ''; }
    note = note.replace(/^(sources?|джерела|джерело)\s*:\s*/i, '');
    // Theme pass stage 3: the engine's own source line first ("Release plan · Nov 14"), the old note after it
    const src = clean(it.source).replace(/^(sources?|джерела|джерело)\s*:\s*/i, '');
    source = src || note || (items.length && (kind === 'docs' || kind === 'answer') ? items[0] : '');
    if (it.trigger === 'heard') source = '';            // the note is already the line under the question
    const id = this.idOf(it);
    const c = {
      id, kind, who, question, why, say, source, meta, unverified, topic: clean(it.topic).toLowerCase(), level: it.level, trigger: it.trigger || '',
      items: kind === 'turn' ? items : items.slice(source === items[0] ? 1 : 0, 4),
      fulls: kind === 'turn' ? pts.map((p) => p.f) : [],
      at: hmsToMs(it.at || it.t, this.now()),
      // PB-119 r6: updated = the model's HELP NOW answer took the place of an answer card (same uid); the window marks it
      state: 'active', pinned: false, partial: !!it.partial, late: !!it.late, updated: !!it.updated, card: it.card || '', t: it.t || '',
      noAI: it.no_ai === true,      // PB-430: no AI is signed in: the window shows the shared sentence and Open Settings > AI
      raw: { kind: it.kind || 'tip', gist: it.gist || '', why: it.detail || it.why || '', phrase: it.phrase || '', items: it.items || [] }
    };
    keyLines(c, { gist, phrase, asked, answerKind, heard: it.trigger === 'heard' });
    const ed = this.edits[id];
    if (ed) { if (ed.removed) return null; if (ed.say != null) { c.say = ed.say; if (c.sayIsKey) c.key = ed.say; else c.line = ed.say; } c.edited = true; }
    const loc = this.local[id];
    if (loc) { if (loc.state) c.state = loc.state; if (loc.pinned != null) c.pinned = loc.pinned; if (loc.rating) c.rating = loc.rating; }   // 0.9.4: a rating set in the window survives the rebuild
    return c;
  };

  Feed.prototype.put = function (c) {
    let old = this.byId[c.id];
    if (!old && c.raw.kind === 'tip' && !c.partial && c.level !== 'red' && c.topic) {
      old = this.cards.find((x) => x.raw.kind === 'tip' && !x.partial && !x.pinned && !x.edited && x.state === 'active'
        && x.level !== 'red' && x.topic === c.topic && x.trigger === c.trigger && c.at - x.at >= 0 && c.at - x.at < 90000);
      if (old) delete this.byId[old.id];
    }
    if (old && old.kind === 'hold') {
      // PB-176: the answer takes the holding line's place; nothing done to the line (hidden, pinned, rated) carries over
      if (c.kind !== 'hold' && this.local[c.id]) { delete this.local[c.id]; c.state = 'active'; c.pinned = false; delete c.rating; }
      this.cards[this.cards.indexOf(old)] = c;
    } else if (old) {
      // An update (the full tip after its gist, an edit) keeps the place, the pin and the state.
      c.at = Math.min(old.at, c.at);
      c.pinned = old.pinned; if (old.state !== 'active') c.state = old.state;
      if (c.updated && !old.updated) {
        // PB-119 r10: a rating was given to the answer card, not to the answer that took its place
        delete c.rating; if (this.local[c.id]) delete this.local[c.id].rating;
      } else if (old.rating && !c.rating) c.rating = old.rating;
      this.cards[this.cards.indexOf(old)] = c;
    } else {
      const take = this.takes[c.id];     // PB-316: the card whose retract named this one (replaced_by) left its place for it
      delete this.takes[c.id];
      if (take) {
        c.at = Math.min(take.at, c.at); c.pinned = take.pinned || c.pinned; if (take.state !== 'active') c.state = take.state;
        const prev = take.after ? this.cards.findIndex((x) => x.id === take.after) : -1;
        if (prev < 0 && take.after) this.cards.push(c); else this.cards.splice(prev + 1, 0, c);
      } else this.cards.push(c);
      if (this.cards.length > 60) { const gone = this.cards.shift(); delete this.byId[gone.id]; }
    }
    this.byId[c.id] = c;
    if (c.raw.kind === 'tip' && !c.partial && c.level !== 'red' && c.topic) {
      this.cards = this.cards.filter((x) => {
        const duplicate = x !== c && x.raw.kind === 'tip' && !x.partial && !x.pinned && !x.edited && x.state === 'active'
          && x.level !== 'red' && x.topic === c.topic && x.trigger === c.trigger && c.at - x.at >= 0 && c.at - x.at < 90000;
        if (duplicate) delete this.byId[x.id];
        return !duplicate;
      });
    }
  };

  Feed.prototype.cardPasses = function (it) {
    const key = String(it.card || it.id || it.gist || '').toLowerCase().slice(0, 80), now = this.now();
    if (this.cardSeen[key] && now - this.cardSeen[key] < 10 * 60 * 1000) return false;   // the same card twice in 10 min
    if (this.sit && this.sit.mine === false && it.level !== 'red') return false;          // someone else's topic: quiet
    this.cardSeen[key] = now;
    return true;
  };

  /** PB-250 (rules/meeting.yaml > call_modes > recorder): a card the recorder wrote itself (no `engine` stamp) in a
   * listener or quiet call. HELP NOW the PM asked for (sos) stays; listener keeps the PM's turn in a presentation. */
  Feed.prototype.recorderHeld = function (it) {
    const mode = this.callMode ? this.callMode.mode : 'full';
    if ((mode !== 'listener' && mode !== 'quiet') || it.engine) return false;
    if (it.sos || /^\s*\u{1F198}/u.test(String(it.gist || ''))) return false;
    if (mode === 'listener' && /^handoff-/.test(String(it.card || ''))) return false;
    return true;
  };

  // ---------- the item stream ----------

  Feed.prototype.addItems = function (items) {
    let changed = false;
    for (const it of items || []) {
      if (!it || typeof it !== 'object') continue;
      changed = this.addItem(it) !== false || changed;
    }
    if (changed) this.emit();
  };

  Feed.prototype.addItem = function (it) {
    const k = it.kind || 'tip';
    if (k === 'tip' && it.late && it.level !== 'red') {      // a late red warning stays (marked late), the rest go
      if (it.uid) this.addItem({ kind: 'retract', uid: it.uid });
      return true;
    }
    if (k === 'speech' && it.standup) this.standup = true;   // 0.10.0 (Meeting Sheet, phase 7): a stand-up sheet
    // PB-250: the call type and its mode (the engine's call_mode row). The engine holds its own cards a mode does not
    // show; the recorder's cards (prepared cards, Meeting Sheet, slide Q&A) reach this file directly, so the window holds
    // them in recorderHeld (the recorder's "❓" rows are never shown here, see case 'question')
    if (k === 'call_mode') { this.callMode = { kind: String(it.call_kind || ''), mode: String(it.tips_mode || 'full'), source: String(it.source || '') }; return true; }
    switch (k) {
      case 'retract': {
        const id = 'u:' + it.uid, c = this.byId[id];
        if (!c) return true;
        const at = this.cards.indexOf(c), rid = it.replaced_by ? 'u:' + it.replaced_by : '';
        // PB-316: the retract says which card replaces this one (replaced_by): the new card takes this card's place,
        // it is not a new card at the bottom. The new card may be on screen already (its streamed gist) or arrive next.
        const next = rid && rid !== id ? this.byId[rid] : null;
        if (next) {
          const ni = this.cards.indexOf(next);
          if (ni < at) this.cards.splice(at, 1);                 // already above: it stays, only the old card goes
          else { this.cards[at] = next; this.cards.splice(ni, 1); }
          next.at = Math.min(c.at, next.at); next.pinned = c.pinned || next.pinned;
          if (c.state !== 'active') next.state = c.state;
        } else {
          this.cards.splice(at, 1);
          if (rid && rid !== id) {
            const keys = Object.keys(this.takes);
            if (keys.length >= 20) delete this.takes[keys[0]];
            this.takes[rid] = { after: at > 0 ? this.cards[at - 1].id : '', at: c.at, pinned: c.pinned, state: c.state };
          }
        }
        delete this.byId[id];
        return true;
      }
      case 'context_reset':
        // only automatic tips go; answers, the speech card and the brief stay until the new prep replaces them
        this.cards.forEach((c) => { if (!c.pinned && c.raw.kind === 'tip') c.state = 'hidden'; });
        this.cardSeen = {};
        this.agendaEngine = []; this.agendaCanUndo = false; this.prep = 'running';
        return true;
      case 'hold': {
        // PB-176 (rules/diet.yaml > help_now_hold): HELP NOW's holding line while the answer comes. A sentence that only
        // buys time, never an answer: its own kind and label, no actions. The answer written later under the same uid
        // takes its place (put by id); a late repeat of the line never goes back over an answer already there.
        const id = this.idOf(it), say = clean(it.phrase);
        if (!it.uid || !say || this.byId[id]) return false;
        this.put({
          id, kind: 'hold', who: '', question: '', say, key: say, line: '', qline: '', sayIsKey: true, why: '', detail: '',
          source: '', meta: '', unverified: false, items: [], fulls: [], at: hmsToMs(it.at || it.t, this.now()), state: 'active',
          pinned: false, partial: false, late: false, updated: false, card: '', t: it.t || '', trigger: '', topic: '', level: '',
          raw: { kind: 'hold', gist: '', why: '', phrase: it.phrase || '', items: [] }
        });
        return true;
      }
      case 'thread_ref': {
        // ask threads (spec 07.12): the answer to a typed question lives in the Questions tab; the feed gets one thin,
        // quiet row that opens it (never the hero, never an answer card)
        const q = clean(it.q || '');
        if (!it.thread || !q) return false;
        const id = 'thr:' + it.thread;
        if (this.byId[id]) return false;
        this.put({
          id, kind: 'threadref', thread: String(it.thread), who: '', question: q, say: '', key: q, line: '', qline: '', sayIsKey: false,
          why: '', detail: '', source: '', meta: '', unverified: false, items: [], fulls: [], at: hmsToMs(it.at || it.t, this.now()),
          state: 'active', pinned: false, partial: false, late: false, updated: false, card: '', t: it.t || '', trigger: '', topic: '',
          level: '', quiet: true, raw: { kind: 'thread_ref', gist: '', why: '', phrase: '', items: [] }
        });
        return true;
      }
      case 'question': return false;                      // heard-question lines are not shown (2026-10-26 review)
      case 'ask': return false;                           // echoes of what the PM typed: the field already shows it
      case 'consent': return false;                       // 0.13.0: the consent record of the call, for the call page only
      case 'ack': this.ack = { key: it.key, value: it.value, n: (this.ack ? this.ack.n : 0) + 1 };   // PB-49: the window reads which setting was applied
        (this.acks = this.acks || {})[it.key] = { value: it.value, n: this.ack.n };   // kept per key: a later ack of another setting in the same batch must not hide this one
        this.toast ={ text: this.tr('applied'), kind: 'ok', at: this.now() }; return true;
      case 'notice': this.prep = 'ready'; this.toast = { text: this.tr('prepReady'), kind: 'ok', at: this.now() }; return true;
      case 'deal':
        // 0.8.7 (H4): the qualification tracker; criteria with state unknown | partial | known, a short what and a quote
        this.deal = {
          method: clean(it.method || ''), name: clean(it.method_name || it.name || it.method || ''), chip: !!it.chip,
          known: +it.known || 0, total: +it.total || (it.criteria || []).length,
          criteria: (it.criteria || []).map((c) => ({ key: clean(c.key), name: clean(c.name || c.key), state: ['known', 'partial'].includes(c.state) ? c.state : 'unknown',
            what: clean(c.what || ''), quote: clean(c.quote || ''), t: clean(c.t || ''), skip: !!c.skip })),   // PB-114: skipped on purpose
          objections: (it.objections || []).map((o) => clean(typeof o === 'string' ? o : (o.what || ''))).filter(Boolean),
          nextStep: clean(typeof it.next_step === 'string' ? it.next_step : ((it.next_step || {}).what || '')),
          signals: (it.signals || []).map((o) => clean(typeof o === 'string' ? o : (o.what || ''))).filter(Boolean),
          // S1: the deal blocks beyond qualification (rules/sales.yaml > call_picture) and the CRM stage
          stage: clean(it.stage_name || ''), stageCrm: clean(it.stage_crm || ''),
          stakeholders: (it.stakeholders || []).filter((p) => p && p.name).map((p) => ({ name: clean(p.name),
            role: ['decider', 'champion', 'blocker', 'influencer', 'user'].includes(p.role) ? p.role : 'unknown',
            stance: ['for', 'neutral', 'against'].includes(p.stance) ? p.stance : 'unknown', quote: clean(p.quote || '') })),
          plan: (it.mutual_plan || []).filter((m) => m && m.step).map((m) => ({ step: clean(m.step), owner: clean(m.owner || ''), due: clean(m.due || '') })),
          competitors: (it.competitors || []).filter((c) => c && c.name).map((c) => ({ name: clean(c.name), what: clean(c.what || '') })),
          prices: (it.price_talk || []).filter((p) => p && p.what).map((p) => ({ who: p.who === 'us' ? 'us' : 'them', what: clean(p.what) })),
          breaches: (it.limit_breach || []).filter((b) => b && b.what).map((b) => ({ what: clean(b.what), limit: clean(b.limit || '') }))
        };
        return true;
      case 'agenda':
        this.agendaCanUndo = !!it.can_undo;
        this.agendaEngine = (it.items || []).map((x, i) => {
          const text = clean(itemText(x)).replace(/^\u2713\s*/, '');
          const done = typeof x === 'string' ? /^\s*\u2713/.test(x) : !!(x && x.done);
          const full = typeof x === 'object' && x && x.full ? clean(String(x.full)) : text;   // 2026-11-02: the whole item on a click
          const skip = typeof x === 'object' && x && x.state === 'skip';
          const raised = typeof x === 'object' && x && x.state === 'raised';   // 0.9.7: discussed, not decided
          const id = (x && x.id) || 'a' + i;
          // PB-253-D: a list item carries its points [{id, text, covered}]; a plain item has none
          const points = (typeof x === 'object' && x && Array.isArray(x.points) ? x.points : []).filter((p) => p && clean(p.text))
            .map((p, k) => ({ id: String(p.id || id + '.' + (k + 1)), text: clean(p.text), covered: !!p.covered }));
          return { id, title: text, full, done, skip, raised, points, cur: typeof x === 'object' && x && !!x.cur };
        });
        return true;
      case 'commitment_done': {
        // Pacenote 0.8 (rules/commitments.yaml > closing): an open commitment was said to be done. A quiet card
        // (never the hero); only the PM's Mark done closes it in the register.
        if (!it.id) return false;
        const id = 'k:' + it.id;
        if (this.byId[id]) return false;
        const mine = !it.owner || it.owner === 'me';
        this.put({
          id, kind: 'onme', quiet: true, who: mine ? '' : clean(it.owner), question: '', say: clean(it.text),
          source: '', meta: '', unverified: false, items: [], at: hmsToMs(it.at || it.t, this.now()), state: 'active', pinned: false,
          partial: false, late: false, card: '', t: it.t || '', commit: { id: String(it.id), text: clean(it.text), mine },
          raw: { kind: 'commitment_done', gist: it.gist || '', phrase: '', items: [] }
        });
        return true;
      }
      case 'risk': {
        // Pacenote 0.8 (rules/risks.yaml): a risk heard on the call is a quiet card in Earlier, never the main one.
        const id = 'r:' + clean(it.gist).toLowerCase().slice(0, 60);
        if (this.byId[id]) return false;
        this.put({
          id, kind: 'risk', quiet: true, who: clean(it.who), question: '', say: clean(String(it.gist || '').replace(/^\s*\S*\s*(risk|ризик)\s*:\s*/i, '')),
          source: '', meta: '', unverified: false, items: [], at: hmsToMs(it.at || it.t, this.now()), state: 'active', pinned: false,
          partial: false, late: false, card: '', t: it.t || '', raw: { kind: 'risk', gist: it.gist || '', phrase: '', items: [] }
        });
        return true;
      }
      case 'decision_conflict': {
        // 0.8.8 (rules/decisions.yaml > during_call): someone contradicts an active decision of the project. A quiet
        // card like a risk: "<DD.MM> decided: X (who)" and one sentence to remind them; each decision once.
        const id = 'd:' + clean(it.gist).toLowerCase().slice(0, 60);
        if (this.byId[id]) return false;
        this.put({
          id, kind: 'decision_conflict', quiet: true, who: clean(it.who), question: '', say: clean(it.gist),
          source: '', meta: '', unverified: false, items: (it.items || []).map(clean).filter(Boolean).slice(0, 1),
          at: hmsToMs(it.at || it.t, this.now()), state: 'active', pinned: false,
          partial: false, late: false, card: '', t: it.t || '', raw: { kind: 'decision_conflict', gist: it.gist || '', phrase: '', items: it.items || [] }
        });
        return true;
      }
      case 'agreement_mismatch': {
        // PB-149 (rules/commitments.yaml > agreement_check): the other side holds us to an agreement the register keeps
        // otherwise. A quiet card like a decision conflict: the gist, the ready reply to say, the agreed wording, the
        // condition and its state, the sources; each register item once.
        const id = 'm:' + (it.commitment || clean(it.topic || it.gist).toLowerCase().slice(0, 60));
        if (this.byId[id]) return false;
        const items = (it.items || []).map(clean).filter(Boolean).slice(0, 4);
        this.put({
          id, kind: 'agreement_mismatch', quiet: true, who: clean(it.who), question: clean(it.gist), say: clean(it.phrase || ''),
          source: '', meta: '', unverified: false, items,
          at: hmsToMs(it.at || it.t, this.now()), state: 'active', pinned: false,
          partial: false, late: false, card: '', t: it.t || '',
          raw: { kind: 'agreement_mismatch', gist: it.gist || '', phrase: it.phrase || '', items: it.items || [] }
        });
        return true;
      }
      case 'checklist':
        if (!this.agendaEngine) this.agendaBrief = (it.items || []).map((x, i) => ({ id: 'b' + i, title: clean(itemText(x)), done: false, cur: false }));
        return true;
      case 'facts': this.facts = it.facts || []; return false;
      case 'questions':
        // 0.10.0 (Meeting Sheet, phase 7): the sheet's "Questions for the call" as a checklist; "asked" when the PM asked
        this.sheetQs = (it.items || []).map((x, i) => ({ id: String((x && x.id) || 'q' + i), text: clean(itemText(x)), asked: !!(x && x.state === 'asked') })).filter((x) => x.text);
        return true;
      case 'verbatim':
        // PB-102: the sheet's Verbatim blocks replace the earlier list; the text is kept exactly (never clean())
        this.verbatim = (it.items || []).filter((x) => x && typeof x === 'object').map((x, i) => {
          const ok = !!x.ok && typeof x.text === 'string' && x.text.trim() !== '';     // a failed copy shows no text
          // PB-101: custom = a custom block the AI wrote (nothing found is not "not copied")
          return { id: String(x.id || 'v' + i), title: clean(x.title || '') || 'Verbatim', ok, text: ok ? x.text : '', error: clean(x.error || ''), custom: !!x.custom };
        });
        return true;
      case 'outline': this.outline = it.sections || []; return true;
      case 'outline_pos':
        this.outlinePos = it.cur;
        // The recorder moved (a new slide): an open "Move to slide N?" is over, as in the recorder (_move clears it).
        if (it.slide != null && +it.slide !== this.slideN) { this.slideN = +it.slide; this.slideRx = this.now(); this.moveAsk = null; }
        this.follow = it.follow || null;
        if (this.moveAsk && it.slide != null && +it.slide === this.moveAsk.n) this.moveAsk = null;
        return true;
      case 'timeline':
        // Shown under Now, one line updated in place; the advice text comes ready from the recorder (both windows show it verbatim).
        this.timeline = { plan: +it.plan || 0, elapsed: +it.elapsed || 0, behind: it.behind == null ? null : +it.behind, slide: it.slide == null ? null : +it.slide,
                          slideEl: it.slide_el == null ? null : +it.slide_el, slideSec: it.slide_sec == null ? null : +it.slide_sec,
                          advice: it.advice && it.advice.text ? { text: clean(it.advice.text), kind: it.advice.kind || '', slides: it.advice.slides || [] } : null,
                          text: clean(it.text), at: it.at || '', rx: this.now() };
        if (this.timeline.slide != null && this.timeline.slide !== this.slideN) { this.slideN = this.timeline.slide; this.slideRx = this.now(); }
        if (this.timeline.slideEl != null) this.slideRx = this.now() - this.timeline.slideEl * 1000;
        return true;
      case 'move_ask':
        if (it.n == null) return false;
        this.moveAsk = { n: +it.n, topic: clean(it.topic), section: it.section || '' };
        return true;
      case 'slides': this.slides = it; return true;
      case 'situation': this.situation(it); return true;
      case 'speaker_ask': {
        const sid = it.sid; if (!sid) return false;
        if (!this.speakers[sid]) this.speakers[sid] = { name: '', side: '', label: this.tr('speakerN', { n: String(sid).replace(/^S/i, '') }) };
        // 0.8.5 fix: the recorder's suggestions from the voice library (best first) are offered as one-click names again.
        const sug = pickSug(it.suggestions);
        this.speakers[sid] = Object.assign({}, this.speakers[sid], { suggestions: sug, quote: clean(it.quote || '') });
        if (Array.isArray(it.known)) this.known = it.known.map(clean).filter((x) => x && !/^[a-z]+\.[a-z]+$/.test(x)).slice(0, 40);
        // 2026-11-05: why each name is offered (invited, call, project, library), for the who-is-speaking sheet
        if (it.known_src && typeof it.known_src === 'object') { this.knownSrc = {}; for (const [k, v] of Object.entries(it.known_src)) this.knownSrc[clean(k)] = String(v); }
        return true;
      }
      case 'speaker_auto': if (it.sid) { this.speakers[it.sid] = Object.assign({}, this.speakers[it.sid], { name: clean(it.name) }); } return true;
      case 'speakers_cleared': for (const s of Object.keys(this.speakers)) this.speakers[s].name = ''; return true;
      case 'wrapup':
        if (it.uid === 'call-picture') {   // the call summary is not a card any more: it feeds the finish card
          const items = (it.items || []).map((x) => clean(itemText(x)));
          this.recap = items.filter((x) => !/^(not said|не сказано|не прозвучало)/i.test(x)).join('; ');
          return true;
        }
        break;
      case 'card': if (this.recorderHeld(it) || !this.cardPasses(it)) return false; break;   // the mode first: a held card is not "seen"
      case 'fact': if (!it.q) return false; break;
      default: break;
    }
    const c = this.toCard(it);
    if (!c) return false;
    if (k === 'speech') c.id = 'u:speech';
    this.put(c);
    return true;
  };

  Feed.prototype.situation = function (s) {
    const wasTurn = !!(this.sit && (this.sit.asks || []).some((a) => a.type === 'update'));
    this.sit = s;
    // PB-253-D: the engine's real time budget (sheet plan, said time, calendar, config) when the record has it; a guessed
    // budget sends no field, then the calendar end from the status stays. The record is a snapshot: it counts down from `at`.
    // The anchor is the record's own time (a replayed record from earlier must not show a fresh value); a record of 0 while the
    // call is already past its budget keeps the older anchor, so the count goes on below 0 and the finish card goes away.
    if (s.minutes_left != null && isFinite(+s.minutes_left)) {
      const min = Math.max(0, +s.minutes_left);
      const alreadyPast = !!this.engineLeft && this.engineCountdown() <= 0;
      const keepOldAnchor = min === 0 && alreadyPast;
      const from = String(s.budget_from || '');
      if (keepOldAnchor) this.engineLeft.from = from;
      else this.engineLeft = { min, at: Math.min(this.now(), hmsToMs(s.at || s.t, this.now())), from };
    } else this.engineLeft = null;
    const turn = (s.asks || []).some((a) => a.type === 'update');
    if (turn && !wasTurn) {
      // Your turn: the speech card (or a plain turn card) becomes the newest and the hero.
      const sp = this.byId['u:speech'];
      if (sp) { sp.at = this.now(); sp.state = 'active'; sp.kind = 'turn'; }
      else this.put({ id: 'turn:' + this.now(), kind: 'turn', who: '', question: clean(s.topic), say: this.tr('yourTurn'), source: '', meta: '', items: [],
                      at: this.now(), state: 'active', pinned: false, raw: { kind: 'turn' } });
    }
    const parts = [];
    for (const d of s.decisions || []) parts.push(clean(d));
    for (const a of s.actions || []) parts.push((a.from && a.from !== 'PM' ? clean(a.from) + ': ' : '') + clean(a.what) + (a.due ? ' (' + clean(a.due) + ')' : ''));
    if (parts.length) this.recap = parts.join('; ');
  };

  Feed.prototype.onMe = function () {
    const s = this.sit || {}, out = [];
    const norm = (x) => String(x || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
    const asks = (s.asks || []).filter((a) => a.type !== 'update');
    const askN = asks.map((a) => norm(a.what)).filter(Boolean);
    for (const a of asks) {
      const id = 'a:' + norm(a.what);
      out.push({ id, text: clean(a.what), due: clean(a.who), done: !!this.onMeDone[id], ask: true });
    }
    for (const a of s.actions || []) {
      const an = norm(a.what);
      if (an && askN.some((q) => q === an || (an.length > 12 && (q.includes(an) || an.includes(q))))) continue;
      if (a.from && a.from !== 'PM' && a.mine === false) continue;
      const id = 'm:' + an;
      out.push({ id, text: clean(a.what), due: clean(a.due), done: !!this.onMeDone[id], from: String(a.from || '') });
    }
    // 0.8.5 (owner): the PM's corrections win: "not mine" lines go, reworded ones show his words.
    return out.filter((o) => this.onMeFix[o.id] !== '').map((o) => this.onMeFix[o.id] ? Object.assign({}, o, { text: this.onMeFix[o.id], edited: true }) : o);
  };

  Feed.prototype.agenda = function () {
    const src = this.agendaEngine || this.agendaBrief || [];
    let cur = src.findIndex((a) => a.cur);
    if (cur < 0) cur = src.findIndex((a) => !a.done);
    return src.map((a, i) => {
      const manual = this.agendaManual[a.id];
      const points = (a.points || []).map((p) => Object.assign({}, p));
      const k = points.filter((p) => p.covered).length;
      return { id: a.id, title: a.title, full: a.full || a.title, points, k, n: points.length, state: manual || (a.skip ? 'skip' : a.done ? 'done' : i === cur ? 'now' : a.raised ? 'raised' : 'todo') };
    });
  };

  Feed.prototype.questions = function () {
    // a question the agenda already holds (derive.py puts the sheet's questions into the brief's checklist) shows once
    const ag = (this.agendaEngine || this.agendaBrief || []).map((a) => String(a.full || a.title || '').toLowerCase());
    return (this.sheetQs || []).filter((q) => !ag.some((t) => t.includes(q.text.toLowerCase().slice(0, 60)))).map((q) => ({ id: q.id, title: q.text, state: this.sheetQManual[q.id] || (q.asked ? 'asked' : 'todo') }));
  };

  Feed.prototype.toggleQuestion = function (id) {
    const q = this.questions().find((x) => x.id === id);
    if (!q) return;
    this.sheetQManual[id] = q.state === 'asked' ? 'todo' : 'asked';
    this.emit();
  };

  Feed.prototype.presentation = function () {
    if (this.slides && Array.isArray(this.slides.slides) && this.slides.slides.length) {
      return this.slides.slides.map((sl, i) => {
        const body = sl.body || [];
        const who = ['me', 'shared', 'other'].includes(sl.who) ? sl.who : 'me';
        return { n: +sl.n || i + 1, title: clean(sl.title), say: body.filter((b) => (typeof b === 'string') || b.k === 'p').map((b) => clean(typeof b === 'string' ? b : b.t)).filter(Boolean),
                 secs: +sl.sec || 0, canSkip: sl.skip === true || body.some((b) => b.k === 's'), who, speaker: clean(sl.speaker),
                 numbers: (sl.numbers || []).map(clean).filter(Boolean), short: clean(sl.short),
                 qa: (sl.qa || []).filter((x) => x && x.q).map((x) => ({ q: clean(x.q), a: clean(x.a) })),
                 // 0.9.7: the whole talk with its kinds (p said, s can skip, h a note, c a question) for the slide cards
                 body: body.map((b) => typeof b === 'string' ? { k: 'p', t: clean(b) } : { k: ['p', 's', 'h', 'c'].includes(b && b.k) ? b.k : 'p', t: clean(b && b.t) }).filter((b) => b.t) };
      });
    }
    if (this.outline && this.outline.length) {
      return this.outline.map((s, i) => ({ n: i + 1, title: clean(s.title), say: (s.points || []).slice(0, 3).map(clean), secs: +s.sec || 0, canSkip: false,
                                           who: s.who === 'other' ? 'other' : 'me', speaker: '', numbers: (s.numbers || []).map(clean), short: '', qa: [] }));
    }
    return [];
  };

  /** The PM answered "Move to slide N?" (Enter yes, Esc no). */
  Feed.prototype.answerMove = function (yes) { const a = this.moveAsk; this.moveAsk = null; if (yes && a) { this.slideN = a.n; this.slideRx = this.now(); } this.emit(); return a; };
  /** Previous / Next or a shortcut: the window moves at once, the recorder confirms with outline_pos. */
  Feed.prototype.setSlide = function (n) { if (n !== this.slideN) { this.slideN = n; this.slideRx = this.now(); this.moveAsk = null; this.emit(); } };

  // ---------- status, transcript, speakers, brief, Up next ----------

  Feed.prototype.setStatus = function (s) {
    this.status = s || {};
    const st = this.status.state || '';
    if (st === 'recording' && this.status.system_audio === 'ok') this.heard = true;
    if (this.status.system_audio === 'silent') { if (!this.silentSince) this.silentSince = this.now(); } else this.silentSince = null;
    if (st === 'recording') this.starting = 0;
    // PB-354: Auto turned Light on for this call: the status line says so once, for LIGHT_NOTE_MS
    if (st === 'recording' && this.status.load_mode === 'light' && this.status.load_reason && this.status.load_reason !== 'manual'
        && this.lightAt == null) this.lightAt = this.now();
    if (this.status.title && !this.renamed) this.title = clean(this.status.title);
    this.emit();
  };

  /** 0.8.5 (rules/recording.yaml): a recording problem is a system state, not a tip. Clears by itself. */
  Feed.prototype.sysState = function () {
    const s = this.status;
    if (s.state !== 'recording' || this.ending) return null;
    const mic = s.mic_silent_s, call = s.call_silent_s, lvl = { mic: +s.mic_level || 0, call: +s.call_level || 0 };
    const since = (sec) => { const d = new Date(this.now() - sec * 1000); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
    // PB-245: a call that gave only exact zeros while the output device runs (call_audio) was never "heard", so
    // Can't hear stayed quiet for a route that was broken from the start; the owner's 15 s rule still holds.
    const heard = this.heard || s.call_audio === 'zeros';
    if (mic != null && call != null) {
      // 2026-11-02 (owner): while the PM talks nobody interrupts, so a silent call then is normal; the warning waits
      // until the PM has been quiet for 15 s and the call silent for 45 s. Nothing at all for 60 s = not recording.
      if (mic >= 60 && call >= 60) return Object.assign({ kind: 'notRecording', at: since(Math.min(mic, call)) }, lvl);
      if (call >= 45 && mic >= 15 && heard) return Object.assign({ kind: 'cantHear', at: since(call) }, lvl);
      return null;
    }
    // An older recorder without the levels: the system audio silent for 30 s after it was heard.
    if (this.heard && this.silentSince && this.now() - this.silentSince >= 45000) return Object.assign({ kind: 'cantHear', at: '' }, lvl);
    return null;
  };

  Feed.prototype.alert = function () {
    const s = this.status, rec = s.state === 'recording', tr = this.tr;
    if (this.ending || s.state === 'stopping') return { text: tr('ending'), level: 'info' };
    if (s.state === 'stopped') return { text: tr('ended'), level: 'info' };
    // 0.26.0 (C): a standby call on a cold start is Ready while the model loads; Start pressed then is kept.
    if (s.state === 'loading_model' && s.standby === true && !this.starting) return { text: tr('gettingReady'), level: 'info' };
    if (s.state === 'loading_model' || this.starting) return { text: tr('starting'), level: 'info' };
    const streak = +s.mic_stall_streak || 0;
    if (rec && s.mic !== 'muted' && (s.mic === 'stalled' || streak >= 3)) return { text: tr('micStalled'), level: 'warn' };
    if (this.sysState()) return null;      // the system state screen says it (P8), not the status line
    // PB-354: the transcript's lag shows from ASR_LAG_S on (the recorder's median lag of the last lines)
    if (rec && s.asr_lag_s != null && s.asr_lag_s > ASR_LAG_S) return { text: tr('asrBehind', { n: Math.round(s.asr_lag_s) }), level: 'warn' };
    if (rec && s.listener_age_s != null && s.listener_age_s > 75) return { text: tr('engineDeaf'), level: 'warn' };
    // PB-337: no way translates the lines written in another language (last, never hides a warning above)
    if (rec && s.translate_off === true) return { text: tr('translateOff'), level: 'info' };
    if (rec && this.lightAt != null && this.now() - this.lightAt < LIGHT_NOTE_MS) {
      const why = { benchmark: 'lightBenchmark', battery: 'lightBattery', thermal: 'lightThermal', memory: 'lightMemory' }[s.load_reason];
      if (why) return { text: tr('lightOn', { why: tr(why) }), level: 'info' };
    }
    return null;
  };
  const ASR_LAG_S = 10, LIGHT_NOTE_MS = 30000;      // PB-354

  const TR_RX = /^\[(\d\d:\d\d:\d\d)\] (.+?)(?: \[(S\d+)\])? \(([\w+-]+)\): (.*)$/;
  const MARK_RX = /\s\(\u2190 ([a-z]{2,3}|\?)\)$/;      // PB-30: " (← fr)" ends a row whose speech was in another language
  Feed.prototype.addTranscript = function (lines) {
    for (const l of lines || []) {
      let m;
      if ((m = /^- (?:Канали|Channels): (.+?) = .*?, (.+?) = /.exec(l))) { this.channels = { me: m[1], them: m[2] }; continue; }
      if ((m = /^- (?:Канали|Channels): (.+?) = /.exec(l))) { this.channels.me = m[1]; continue; }
      // PB-49: the recorder's own marker for a call-language switch ("--- language: en+uk 10:31:40 ---"): a divider in the pane
      if ((m = /^--- (?:language|мова): ([a-z]{2,3}(?:\+[a-z]{2,3})*) (\d\d:\d\d:\d\d) ---$/.exec(l))) { this.transcript.push({ marker: 'lang', langs: m[1].split('+'), t: m[2] }); continue; }
      m = TR_RX.exec(l); if (!m) continue;
      let text = m[5];
      const mk = MARK_RX.exec(text);
      const from = mk ? (mk[1] === '?' ? 'und' : mk[1]) : undefined;
      if (mk) text = text.slice(0, mk.index);
      const sid = m[3] || (this.channels.me && m[2] === this.channels.me ? 'me' : /^(я|me|pm)$/i.test(m[2]) ? 'me' : 'other');
      if (!m[3] && sid === 'other' && !/^(співрозмовник|other)$/i.test(m[2])) {
        // An older line with a typed name and no cluster: the name is the speaker.
        const key = 'n:' + m[2];
        if (!this.speakers[key]) this.speakers[key] = { name: clean(m[2]), side: '' };
        this.transcript.push({ speakerId: key, text, t: m[1], ch: 'them', translatedFrom: from });
        continue;
      }
      if (m[3] && !this.speakers[m[3]]) this.speakers[m[3]] = { name: '', side: '', label: this.tr('speakerN', { n: m[3].replace(/^S/i, '') }) };
      this.transcript.push({ speakerId: sid, text, t: m[1], ch: sid === 'me' ? 'me' : 'them', translatedFrom: from });
    }
    if (this.transcript.length > 600) this.transcript = this.transcript.slice(-600);
    this.updateTranscript([]);      // a translation that came before its row
    this.emit();
  };

  /** PB-30 (review round 6): the transcript file was replaced (the recorder's end-of-call rewrite with the translations,
   *  the speaker names after the call): the pane shows the new file as it is, row by row, instead of appending it to
   *  the rows already shown. The file has the translated text and the " (← fr)" markers; the speaker names stay. */
  Feed.prototype.setTranscript = function (lines) {
    this.transcript = [];
    this.pendingTranslations = [];
    this.addTranscript(lines);
  };

  const flat = (s) => String(s == null ? '' : s).split(/\s+/).filter(Boolean).join(' ');

  /** PB-30: the "row" events of the recorder's `.timing.jsonl` (the writer publishes one for each row it appends, with
   *  the line's `seq`, time, channel and text) give the transcript rows their seq: the oldest row of the same time,
   *  channel and text without one. The plain timing entries are not used (they also exist for lines the writer dropped
   *  as echo). An event whose transcript row is not read yet waits (at most 50). */
  Feed.prototype.pairSeq = function () {
    const q = this.unpairedTiming || (this.unpairedTiming = []);
    for (let i = 0; i < q.length;) {
      const r = q[i];
      const item = this.transcript.find((x) => x.seq == null && x.t === r.t && x.ch === (r.ch === 'me' ? 'me' : 'them') && flat(x.text) === flat(r.text));
      if (!item) { i++; continue; }
      item.seq = +r.seq;
      q.splice(i, 1);
    }
    if (q.length > 50) q.splice(0, q.length - 50);
  };

  /** PB-30: a background translation (a "translated" event of the recorder) changes the text of a row already shown, in
   *  place: the row with the event's `seq` (the same channel and time are checked too; an event without a seq, from an
   *  older recorder, goes by channel, time and original text). A row not shown yet keeps the event waiting (at most 50).
   *  `events` may also hold the "row" events (they only give rows their seq) and plain timing entries (ignored). */
  Feed.prototype.updateTranscript = function (events) {
    const pending = this.pendingTranslations || (this.pendingTranslations = []);
    const timing = this.unpairedTiming || (this.unpairedTiming = []);
    for (const e of events || []) {
      if (!e) continue;
      if (e.event === 'translated') { if (e.text) pending.push(e); }
      else if (e.event === 'row' && e.seq != null && e.t) timing.push(e);
    }
    this.pairSeq();
    let changed = false;
    for (let i = 0; i < pending.length;) {
      const e = pending[i], ch = e.ch === 'me' ? 'me' : 'them';
      // PB-267: a redo (the line decoded again in a language just allowed) also replaces a translated row, never twice
      const open = (x) => (e.redo ? !x.redone : !x.translated);
      const item = e.seq != null
        ? this.transcript.find((x) => x.seq === +e.seq && x.t === e.t && x.ch === ch && open(x))
        : this.transcript.find((x) => x.t === e.t && x.ch === ch && x.text === e.original && open(x));
      if (!item) { i++; continue; }
      item.text = String(e.text);
      if (e.redo) { item.translatedFrom = undefined; item.translated = true; item.redone = true; }   // written as spoken: no "translated" label
      else item.translatedFrom = String(e.translated_from || item.translatedFrom || 'und');
      item.translated = true;
      pending.splice(i, 1);
      changed = true;
    }
    if (pending.length > 50) pending.splice(0, pending.length - 50);
    if (changed) this.emit();
  };

  /** Voice matches (score 0.5+) or, with none, the people of the series and the event (score null, 0.8.5 owner). */
  function pickSug(list) {
    return (list || []).filter((x) => x && x.name && (x.score == null || (+x.score || 0) >= 0.5)).slice(0, 4)
      .map((x) => ({ name: clean(x.name), score: x.score == null ? null : +x.score || 0 }));
  }
  Feed.prototype.setSpeakers = function (d) {
    if (!d || typeof d !== 'object') return;
    const cl = d.clusters || {};
    for (const sid of Object.keys(cl)) {
      const c = cl[sid] || {};
      this.speakers[sid] = Object.assign({ label: this.tr('speakerN', { n: sid.replace(/^S/i, '') }) }, this.speakers[sid],
                                         { name: c.name ? clean(c.name) : '', side: c.side || (this.speakers[sid] || {}).side || '',
                                           seconds: +c.seconds || 0, first: c.first || '', lastQuote: c.last_quote && c.last_quote.text ? clean(c.last_quote.text) : '' },
                                         // 0.8.5 (owner): the suggestions of every update, not only of the "Who is speaking?" ask
                                         c.name ? { suggestions: [] } : (Array.isArray(c.suggestions) ? { suggestions: pickSug(c.suggestions) } : {}));
    }
    // The roster's sides, so a suggested name keeps its side (team or client) when picked with one click.
    this.rosterSide = {};
    for (const r of d.roster || []) if (r && r.name && r.side) this.rosterSide[clean(r.name)] = r.side;
    // 0.26.0 (owner 19.11): the roster itself, with why each name is there, for "Who said this?" on a line
    this.roster = (d.roster || []).filter((r) => r && r.name).map((r) => ({ name: clean(r.name), src: String(r.src || 'library') })).slice(0, 60);
    for (const a of Object.keys(d.merged || {})) {
      const to = d.merged[a]; if (this.speakers[to]) this.speakers[a] = Object.assign({}, this.speakers[to]);
    }
    this.emit();
  };

  /** The preparation (.brief.md): goal, sections with bullets; its checklist is the agenda until the engine sends one. */
  Feed.prototype.setPrepDoc = function (p) {
    if (!p) return;
    this.briefText = String(p.text || '');
    this.briefAt = p.at || '';
    const b = { goal: '', sections: [] };
    let sec = null, checklist = [];
    // 0.8.5 (owner): the whole brief, not only bullet lines: numbered items, paragraphs, a wrapped line joined to
    // its item and table rows as "a · b · c", so each point keeps its sentences.
    let lastItem = false, base = null;   // PB-253-D: base = the indent of the checklist item above (a deeper line is its point)
    const indentOf = (r) => { const x = r.replace(/	/g, '    '); return x.length - x.trimStart().length; };
    const add = (t) => { if (!sec) { sec = { title: '', items: [], fulls: [] }; b.sections.push(sec); } sec.items.push(clean(t.replace(/\*\*/g, ''))); sec.fulls.push(''); lastItem = true; };
    for (const raw of this.briefText.split('\n')) {
      const line = raw.replace(/<!--\s*agenda:[a-zA-Z0-9_.-]{1,90}\s*-->/g, '').trim();
      let m;
      if (!line) { lastItem = false; continue; }
      if (/^#\s/.test(line)) { lastItem = false; base = null; continue; }      // the document title
      if ((m = /^\*\*(?:goal|мета|ціль)\s*:?\*\*\s*:?\s*(.+)$/i.exec(line))) { b.goal = clean(m[1].replace(/\*\*/g, '')); lastItem = false; continue; }
      if ((m = /^#{2,4}\s+(.+)$/.exec(line))) { sec = { title: clean(m[1].replace(/\*\*/g, '')), items: [], fulls: [] }; b.sections.push(sec); lastItem = false; base = null; continue; }
      if ((m = /^[-*]\s+\[( |x|X)\]\s+(.+)$/.exec(line))) {
        const text = clean(m[2].replace(/\*\*/g, ''));
        const ind = indentOf(raw), last = checklist[checklist.length - 1];
        if (base !== null && last && ind > base) {          // PB-253-D: an indented check line is a point of the item above
          if (text) last.points.push({ id: last.id + '.' + (last.points.length + 1), text, covered: m[1] !== ' ' });
        } else {
          base = ind;
          checklist.push({ id: 'b' + checklist.length, title: text, done: m[1] !== ' ', cur: false, points: [] });
        }
        add(m[2]);
        continue;
      }
      if (/^\|?\s*:?-{3,}/.test(line)) continue;                   // a table's separator row
      if (line.startsWith('|')) { add(line.replace(/^\||\|$/g, '').split('|').map((x) => x.trim()).filter(Boolean).join(' · ')); continue; }
      if ((m = /^(?:[-*•]|\d+[.)])\s+(.+)$/.exec(line))) { add(m[1]); continue; }
      // 0.8.5 (owner): "> " lines under a point are its full text (speech.md); the Brief tab opens them like the card.
      if (lastItem && line.startsWith('>') && sec && sec.items.length) { const k = sec.items.length - 1; sec.fulls[k] = clean((sec.fulls[k] + ' ' + line.replace(/^>\s*/, '')).replace(/\*\*/g, '')); continue; }
      if (lastItem && /^\s{2,}/.test(raw) && sec && sec.items.length) { sec.items[sec.items.length - 1] += ' ' + clean(line.replace(/\*\*/g, '')); continue; }
      add(line.replace(/^>\s*/, ''));
    }
    b.sections = b.sections.filter((s) => s.items.length);
    this.brief = b;
    if (checklist.length) this.agendaBrief = checklist;
    if (this.prep === 'none') this.prep = 'ready';
    this.emit();
  };

  Feed.prototype.setPrep = function (p) {
    // 0.10.0 (Meeting Sheet, round 2): note = why Prepare again failed (the call keeps its previous sheet)
    if (p && p.state) { this.prep = p.state; this.prepInfo = { made: p.made || '', before: !!p.before, progress: +p.progress || 0, note: clean(p.note || ''), kept: !!p.kept }; this.emit(); }
  };

  Feed.prototype.setUpNext = function (list) {
    const u = (list || [])[0];
    this.next = u ? { id: u.id, title: clean(u.title), startsInMin: u.starts_in_min != null ? Math.max(0, Math.round(u.starts_in_min)) : null,
                      prepared: u.prep === 'ready', preparing: u.prep === 'running' } : null;
    this.emit();
  };

  // ---------- what the window did ----------

  Feed.prototype.mark = function (id, patch) {
    this.local[id] = Object.assign({}, this.local[id], patch);
    const c = this.byId[id]; if (c) Object.assign(c, patch);
  };
  Feed.prototype.edit = function (id, say) {
    this.edits[id] = { say };
    const c = this.byId[id]; if (c) { c.say = say; if (c.sayIsKey === false) c.line = say; else if (c.key != null) c.key = say; c.edited = true; }
    this.emit();
  };
  Feed.prototype.toggleOnMe = function (id, done) { this.onMeDone[id] = !!done; this.emit(); };
  /** 0.8.5: Edit ('new words') or Not mine ('') on an On me line. */
  Feed.prototype.fixOnMe = function (id, text) { this.onMeFix[id] = String(text == null ? '' : text).trim(); this.emit(); };
  /** PB-253-D: the engine's budget counted down since its record (may go below 0), or null. */
  Feed.prototype.engineCountdown = function () {
    const e = this.engineLeft;
    return e ? e.min - Math.floor(Math.max(0, this.now() - e.at) / 60000) : null;
  };
  /** PB-253-D: minutes to the end of the call. A sheet plan or a said time from the engine wins; a calendar or config
   * budget from the engine counts from the recording start, so the app's calendar end (wall clock) wins over it, and the
   * engine value is used only when the app has no calendar end. */
  const BETTER_THAN_CALENDAR = { sheet: true, said: true };
  Feed.prototype.minutesLeft = function (s) {
    const e = this.engineLeft, cal = s.minutes_left != null ? +s.minutes_left : null;
    if (e && (BETTER_THAN_CALENDAR[e.from] || cal == null)) return this.engineCountdown();
    return cal;
  };

  Feed.prototype.setAgendaState = function (id, state) { this.agendaManual[id] = state; this.emit(); };
  /** The PM pressed Mark done on a commitment card. */
  Feed.prototype.commitDone = function (cardId) { const c = this.byId[cardId]; if (c) { c.state = 'done'; this.local[cardId] = Object.assign({}, this.local[cardId], { state: 'done' }); this.emit(); } };

  /** Prepared facts that match a typed question (shown at once, before Claude answers). */
  Feed.prototype.searchFacts = function (q) {
    const toks = (s) => (String(s || '').toLowerCase().match(/[\p{L}\p{N}'’]{3,}/gu) || []);
    const want = toks(q); if (!want.length) return [];
    return this.facts.map((f) => {
      const text = typeof f === 'string' ? f : [f.title, f.text, f.fact].filter(Boolean).join(': ');
      const have = toks(text);
      const score = want.filter((w) => have.some((h) => h.startsWith(w) || w.startsWith(h))).length / want.length;
      return { text: clean(text), source: clean(f.source || f.src || ''), score };
    }).filter((x) => x.score >= 0.5).sort((a, b) => b.score - a.score).slice(0, 2);
  };

  // ---------- state ----------

  /** PB-267: the recorder's open offer (status lang_offer {id, lang, add, switch}) while the call records, else null.
   *  `add` is null when the call already has five languages. Only language codes pass. */
  const LANG_SET_RX = /^[a-z]{2,3}(\+[a-z]{2,3}){0,4}$/;
  function langOffer(s) {
    const o = s.lang_offer;
    if (!o || typeof o !== 'object' || s.state !== 'recording' || !/^[a-z]{2,3}$/.test(String(o.lang || ''))) return null;
    const sw = String(o.switch || o.lang);
    return { id: +o.id || 0, lang: String(o.lang), add: LANG_SET_RX.test(String(o.add || '')) ? String(o.add) : null,
             switch: LANG_SET_RX.test(sw) ? sw : String(o.lang) };
  }

  Feed.prototype.state = function () {
    const s = this.status, st = s.state || '';
    const ready = (st === 'standby' || st === 'loading_model' && s.standby === true) && !this.starting;
    const steps = this.presentation();
    const presType = String(s.call_type || '') === 'presentation';
    const presenting = presType && steps.length > 0;
    const briefLine = this.prep === 'ready' ? this.tr('briefReady', { at: this.briefAt })
      : this.prep === 'running' ? this.tr('briefPreparing') : this.prep === 'failed' ? ((this.prepInfo && this.prepInfo.note) || this.tr('briefFailed')) : this.tr('noBrief');
    return {
      call: {
        title: this.title || clean(s.title), state: ready ? 'ready' : st === 'stopped' ? 'ended' : 'live',
        meSpeaking: ready && (+s.standby_me_s || 0) >= 30,     // PB-268: the PM spoke 30 s in standby: ask to start
        langOffer: langOffer(s),                                // PB-267: "Sounds like Ukrainian": add or switch
        ending: st !== 'stopped' && (this.ending || st === 'stopping'),   // 0.27.2: End call confirmed, the recorder is finishing
        // PB-130: a continued call's timer counts from part 2 (resumed_at); started_at stays the call's original start
        startedAt: (s.resumed_at || s.started_at) ? Date.parse(s.resumed_at || s.started_at) : null, startsAt: '',
        paused: s.tips_paused === true || s.tips_paused === 'on' || s.tips_paused === 'true',
        tipsOff: s.tips === 'off' || s.call_type === 'transcript' && s.tips !== 'on',   // rules/meeting.yaml > tips
        proactive: s.proactive == null ? null : (s.proactive === true || s.proactive === 'on' || s.proactive === 'true' || s.proactive === '1'),
        standup: !!this.standup, callMode: this.callMode ? Object.assign({}, this.callMode) : null,
        micOff: s.mic === 'muted', minutesLeft: this.minutesLeft(s),
        recap: this.recap, briefLine, prep: this.prep, prepInfo: this.prepInfo || { made: '', before: false, progress: 0 }, alert: this.alert(), presentable: steps.length > 0 || presType, presenting, presType
      },
      sys: this.sysState(),
      pres: { slide: this.slideN, slideRx: this.slideRx, timeline: this.timeline, moveAsk: this.moveAsk, follow: this.follow },
      agenda: this.agenda(), agendaCanUndo: !!this.agendaCanUndo, questions: this.questions(),
      deal: this.deal,
      cards: this.cards.map((c) => Object.assign({}, c)),
      onMe: this.onMe(),
      next: this.next,
      speakers: Object.assign({ me: { name: this.tr('me'), side: 'team' }, other: { name: this.tr('them'), side: '' } }, this.speakers),
      rosterSide: this.rosterSide || {}, roster: this.roster || [], knownNames: this.known || [], knownSrc: this.knownSrc || {},
      // PB-378: the recorder holds the voices (a busy computer): the Speakers bar stays and says why
      speakersWait: s.speakers_after_call === true && st !== 'stopped' && st !== 'stopping',
      transcript: this.transcript.slice(-400),
      brief: this.brief, briefText: this.briefText,
      verbatim: (this.verbatim || []).map((v) => Object.assign({}, v)),
      steps,
      deckMeta: { talkMin: this.slides && +this.slides.talk_min || 0, qaMin: this.slides && +this.slides.qa_min || 0 },
      toast: this.toast || null,
      threads: this.threadList(), threadsOpen: this.threadList().filter((th) => THREAD_WORK.includes(th.status)).length
    };
  };

  // ---------- ask threads (spec 07.12): the engine's <call>.app.threads.jsonl events, one thread per typed question ----------
  const THREAD_WORK = ['searching', 'clarify'];
  Feed.prototype.addThreadEvents = function (events) {
    this.threadMap = this.threadMap || {};
    this.threadSeq = this.threadSeq || 0;
    for (const ev of events || []) {
      if (!ev || ev.kind !== 'thread' || !ev.thread) continue;
      const tid = String(ev.thread), sid = String(ev.step || ev.thread);
      let th = this.threadMap[tid];
      if (!th) th = this.threadMap[tid] = { id: tid, q: '', status: 'searching', steps: [], seq: ++this.threadSeq, finalAt: 0 };
      let st = th.steps.find((x) => x.id === sid);
      if (!st) { st = { id: sid, q: '', parent: ev.parent || null, preliminary: null, answer: null, clarify: null, changed: null }; th.steps.push(st); }
      if (ev.q) { st.q = String(ev.q); if (!th.q) th.q = st.q; }
      if (ev.event === 'status' && ev.status) th.status = String(ev.status);
      else if (ev.event === 'preliminary') {
        if (st.answer && st.answer.answered) continue;          // a late quick answer never goes back over the final one
        st.preliminary = { gist: String(ev.gist || ''), phrase: String(ev.phrase || ''), items: Array.isArray(ev.items) ? ev.items.map(String) : [], model: ev.model || '' };
      } else if (ev.event === 'final') {
        st.answer = { answered: ev.answered === true, short: String(ev.short || ''), say: String(ev.say || ''), details: String(ev.details || ''),
          facts: Array.isArray(ev.facts) ? ev.facts.map((f) => (f && typeof f === 'object') ? { text: String(f.text || ''), date: String(f.date || ''), owner: String(f.owner || '') } : { text: String(f), date: '', owner: '' }) : [],
          sources: Array.isArray(ev.sources) ? ev.sources.filter((x) => x && x.ref).map((x) => ({ ref: String(x.ref), quote: String(x.quote || '') })) : [],
          route: ev.route || '', model: ev.model || '', modelFixed: ev.model_fixed === true, error: ev.error || '' };
        if (st.answer.answered) st.preliminary = null;
        st.changed = ev.changed && ev.changed.was ? { was: String(ev.changed.was), now: String(ev.changed.now || '') } : null;
        st.clarify = null;
        th.finalAt = this.now();
      } else if (ev.event === 'clarify') {
        st.clarify = Array.isArray(ev.options) ? ev.options.map(String).filter(Boolean) : [];
        th.finalAt = this.now();
      }
    }
    this.emit();
  };
  Feed.prototype.threadList = function () {
    return Object.values(this.threadMap || {}).sort((a, b) => b.seq - a.seq)
      .map((th) => Object.assign({}, th, { steps: th.steps.map((x) => Object.assign({}, x)) }));
  };

  Feed.prototype.emit = function () { if (this.setState) this.setState(this.state()); };

  /** Theme pass stage 4 (2026-11-19): the compact card shows one tip at a time.
   *  list: the visible cards, newest first (tips.js visibleCards). view: {pin, seen}: pin is the tip the PM paged back to
   *  (null follows the newest), seen is the newest tip when the PM paged back, so a tip that arrives later does not take
   *  the card over, it only shows "new" and "Latest tip". PB-120: the same hold for the card on screen (view.shown, shown at
   *  view.shownAt) while the pointer is over it (view.hover) or it was put there less than 6 s ago (HOLD_MS): a newer tip waits.
   *  The "N min left" card and quiet "Done?" cards are not paged.
   *  Returns {card, index (1 = the oldest), total, latest, fresh, prevId, latestId}. */
  const HOLD_MS = 6000;
  function cardPage(list, view, now) {
    // 0.25 (owner, 19.11): a risk and "Decided earlier" reach the card too; "Done?" stays in the full window
    const tips = (list || []).filter((c) => c && c.kind !== 'finish' && (!c.quiet || c.pinned || c.kind === 'risk' || c.kind === 'decision_conflict' || c.kind === 'agreement_mismatch'));
    const total = tips.length;
    if (!total) return { card: null, index: 0, total: 0, latest: true, fresh: false, prevId: null, latestId: null };
    const v = view || {}, t = now == null ? Date.now() : now;
    let i = v.pin ? tips.findIndex((c) => c.id === v.pin) : 0;   // tips[0] is the newest
    if (i < 0) i = 0;
    let held = false;
    if (!v.pin && v.shown && (v.hover || t - (v.shownAt || 0) < HOLD_MS)) {
      const j = tips.findIndex((c) => c.id === v.shown);
      if (j > 0) { i = j; held = true; }
    }
    const newest = tips[0], latest = i === 0;
    const fresh = held ? true : latest ? t - newest.at < 60000 : newest.id !== v.seen;
    // wakeIn: ms until the 6 s hold ends (one timer); null once only the pointer holds the card (mouseleave releases it)
    const left = held ? (v.shownAt || 0) + HOLD_MS - t : 0;
    const wakeIn = left > 0 ? left : null;
    return { card: tips[i], index: total - i, total, latest, fresh, held, wakeIn, prevId: i + 1 < total ? tips[i + 1].id : null, latestId: newest.id };
  }

  /** PB-120: the card's "Previous tip" / "Latest tip" buttons. page: the last cardPage result; ui: {pin, seen, shown}.
   *  Returns the new {pin, seen, shown}. "Latest tip" opens the newest tip at once, past any hold, and starts its 6 s.
   *  "Previous tip" during a hold keeps the waiting tip marked "new" (the PM has not seen it). */
  function cardNav(act, page, ui, now) {
    const p = page || {}, u = ui || {}, t = now == null ? Date.now() : now;
    if (act === 'latest') return { pin: null, seen: null, shown: p.latestId ? { id: p.latestId, at: t } : u.shown };
    if (act === 'prev' && p.prevId) {
      const seen = u.pin ? u.seen : p.held && p.card ? p.card.id : p.latestId;
      return { pin: p.prevId, seen, shown: u.shown };
    }
    return { pin: u.pin, seen: u.seen, shown: u.shown };
  }

  /** PB-102: a Verbatim block's Markdown as HTML for the tips window: headings, lists, quotes, code, bold, italic,
   *  strike and inline code. Every word stays as written (a link shows its text); everything is escaped first, so the
   *  file can never add HTML of its own. */
  function verbatimHtml(md) {
    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const inline = (s) => {
      const codes = [];
      let h = esc(s).replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return '\u0000' + (codes.length - 1) + '\u0000'; });
      h = h.replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
        .replace(/(\*\*|__)(?=\S)([\s\S]*?\S)\1/g, '<strong>$2</strong>')
        .replace(/(^|[^*\w])\*(?=\S)([^*]*?\S)\*(?!\*)/g, '$1<em>$2</em>')
        .replace(/(^|[^_\w])_(?=\S)([^_]*?\S)_(?![_\w])/g, '$1<em>$2</em>')
        .replace(/~~(?=\S)([\s\S]*?\S)~~/g, '<del>$1</del>');
      return h.replace(/\u0000(\d+)\u0000/g, (_, i) => '<code>' + codes[+i] + '</code>');
    };
    const out = [];
    let para = [], list = null, fence = null, code = [];
    const flushPara = () => { if (para.length) out.push('<p>' + para.map(inline).join('<br>') + '</p>'); para = []; };
    const flushList = () => { if (list) out.push('<' + list.tag + '>' + list.items.join('') + '</' + list.tag + '>'); list = null; };
    const lines = String(md == null ? '' : md).replace(/\r\n?/g, '\n').split('\n');
    for (const line of lines) {
      const f = /^ {0,3}(```|~~~)/.exec(line);
      if (fence) {
        if (f && f[1] === fence) { out.push('<pre><code>' + esc(code.join('\n')) + '</code></pre>'); fence = null; code = []; } else code.push(line);
        continue;
      }
      if (f) { flushPara(); flushList(); fence = f[1]; continue; }
      let m;
      if (!line.trim()) { flushPara(); flushList(); continue; }
      if ((m = /^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$/.exec(line))) {
        flushPara(); flushList();
        const n = Math.min(6, m[1].length + 2);
        out.push('<h' + n + ' class="vb-h">' + inline(m[2]) + '</h' + n + '>');
        continue;
      }
      if ((m = /^ {0,3}([-*_])( *\1){2,} *$/.exec(line))) { flushPara(); flushList(); out.push('<hr>'); continue; }
      if ((m = /^( *)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/.exec(line))) {
        flushPara();
        const tag = /\d/.test(m[2]) ? 'ol' : 'ul';
        if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
        const depth = Math.min(4, Math.floor(m[1].length / 2));
        const task = /^\[([ xX])\][ \t]+(.*)$/.exec(m[3]);
        const body = task ? (task[1] === ' ' ? '☐ ' : '☑ ') + inline(task[2]) : inline(m[3]);
        list.items.push('<li' + (depth ? ' class="vb-d' + depth + '"' : '') + '>' + body + '</li>');
        continue;
      }
      if ((m = /^ {0,3}>[ \t]?(.*)$/.exec(line))) { flushPara(); flushList(); out.push('<blockquote>' + inline(m[1]) + '</blockquote>'); continue; }
      if (list && /^\s+\S/.test(line)) { list.items[list.items.length - 1] = list.items[list.items.length - 1].replace(/<\/li>$/, '<br>' + inline(line.trim()) + '</li>'); continue; }
      flushList();
      para.push(line);
    }
    if (fence) out.push('<pre><code>' + esc(code.join('\n')) + '</code></pre>');
    flushPara(); flushList();
    return out.join('');
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { Feed, clean, hmsToMs, cardPage, cardNav, HOLD_MS, verbatimHtml };
  else { root.PacenoteFeed = Feed; root.PacenoteCardPage = cardPage; root.PacenoteCardNav = cardNav; root.PacenoteVerbatimHtml = verbatimHtml; }
})(this);
