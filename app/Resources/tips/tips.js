/* Pacenote 0.8 (F2): the tips window, Concept A "Focus". Built on design/pacenote-0.8/tips-window.
 *
 * Native -> web:  the item stream and the recorder status through feed.js (addItems, setStatus, addTranscript,
 *                 setSpeakers, setPrepDoc, setPrep, setUpNext), plus window.LiveTips.setState(partial) for
 *                 window state, LiveTips.setLang('en'|'uk'), setTheme('auto'|'light'|'dark'), setOpacity(0.65..1),
 *                 setMode() (kept, always the full window), togglePause(), toggleMute(), rename(title), setKeys({help, pause, mute}),
 *                 setView('card'|'window') (theme pass stage 4: the compact card; the app sends 'window' after Expand).
 * Web -> native:  window.webkit.messageHandlers.liveTips.postMessage({action, ...payload}).
 * No emoji, no colored left stripes, nothing smaller than 12 px.
 */
(function () {
  'use strict';

  // ---------- i18n (Ukrainian is about 30% longer; the layout must survive it) ----------
  const STR = {
    en: {
      listening: 'Listening', soundLevel: 'Sound level', paused: 'Paused', muted: 'Mic off', ended: 'Call ended', ending: 'Ending the call…', starting: 'Starting…', gettingReady: 'Getting ready…',
      rec: { start: 'Record the call', sound: 'Record the sound', screen: 'Record the sound and the screen', rec: 'Rec', paused: 'Paused',
        pause: 'Pause the recording', resume: 'Resume the recording', stop: 'Stop and save the recording', source: 'Record another window or screen',
        settings: 'Recording settings', choosing: 'Choose what to record…', starting: 'Starting the recording…', menu: 'Recording',
        hint: 'Kept with the call, never sent to an AI',
        armTitle: 'Record this call', armOff: 'Off', armSound: 'Sound', armScreen: 'Sound and screen', armChange: 'Change', armChoose: 'Choose what to record',
        armStarts: 'Starts with Start listening. Pacenote\'s own windows are never recorded.', armSoundNote: 'The call\'s sound and your microphone, starts with Start listening.' },
      micStalled: 'The microphone stopped', cantHear: "Can't hear the other side", asrBehind: (o) => `Transcript is ${o.n} s behind`, lightOn: (o) => `Light mode is on: ${o.why}`, lightBenchmark: 'this computer transcribes slower than the bar', lightBattery: 'battery under 20%', lightThermal: 'the computer is running hot', lightMemory: 'memory is running low', translateOff: 'Live translation is unavailable: lines stay in the language heard',
      engineDeaf: 'Tips are not coming: end the call and start again',
      onMe: 'On me', more: 'More', earlier: 'Earlier', allTips: 'Tips', showHero: 'Show the main card',
      agenda: (a, b) => `Agenda ${a} of ${b}`, notRaised: 'Not raised yet:', moreItems: (n) => `+${n} more in the agenda`, allRaised: 'All agenda items raised',
      questionsCap: (a, b) => `Questions: ${a} of ${b} asked`, questionsHead: 'Questions for the call', qState: { todo: 'not asked yet', asked: 'asked' },
      agendaOpen: 'Show the whole agenda', agendaClose: 'Hide the agenda', agendaHint: 'A click moves an item on:', agendaLegend: ['not raised', 'now', 'done', 'skipped, not relevant'],
      agState: { todo: 'not raised', now: 'now', raised: 'raised, not decided', done: 'done', skip: 'skipped' },
      agPoints: (k, n) => `${k} of ${n}`, agPointState: (c) => c ? 'covered' : 'not covered yet',
      kinds: { answer: 'Answer', turn: 'Your turn', onme: 'On me', docs: 'From docs', finish: 'min left', neutral: 'Note', answered: 'Answered', risk: 'Risk', decision_conflict: 'Decided earlier', agreement_mismatch: 'Agreed earlier', hold: 'Say while waiting', threadref: 'Question',
        objection: 'Objection', qualify: 'Qualify', pain: 'Pain', next_step: 'Next step', competitor: 'Competitor', signal: 'Buying signal', price_limit: 'Price limit', stakeholder: 'Stakeholder' },
      firstHint: (k) => `Press ${k.h} when you need help · ${k.l} proactive tips`,
      deal: { tab: 'Deal', unknown: 'Unknown', partial: 'Partly', known: 'Known', objections: 'Objections', next: 'Next step', signals: 'Signals', noNext: 'No next step with a date yet', cycle: 'Click to change the state',
        stage: 'Stage', stakeholders: 'Stakeholders', plan: 'Mutual action plan', competitors: 'Competitors', prices: 'Prices said', us: 'us', them: 'them', overLimit: 'Over the limit',
        role: { decider: 'decides', champion: 'champion', blocker: 'blocker', influencer: 'influencer', user: 'user', unknown: 'role unknown' },
        stance: { for: 'for', neutral: 'neutral', against: 'against', unknown: '' },
        // PB-114 (SX7): the criteria map under the header
        map: 'Criteria', mapState: { unknown: 'open', partial: 'partly', known: 'covered', skip: 'skipped' }, mapOpen: 'Open the Deal tab' },
      afterCall: 'What next', callPage: 'Call page', followup: 'Draft follow-up email',
      asked: (w) => `${w} asked`, now: 'now', ago: (m) => `${m}m`,
      from: 'from', endCall: 'End call', endingBtn: 'Ending…', endCallTip: 'End the call: Pacenote stops listening and writes the notes', saidIt: 'Said it', collapse: 'Collapse', expand: 'Expand', notByVoice: 'On this meeting, not matched by voice', del: 'Delete', delConfirm: 'Click again to delete', delTip: 'Delete this line from the transcript', restore: 'Restore', lineDeleted: 'Line deleted: it leaves the transcript after the call', backAuto: 'Back to latest', shorter: 'Shorter', hide: 'Hide', pin: 'Pin', unpin: 'Unpin', edit: 'Edit', save: 'Save', cancel: 'Cancel', rateUsed: 'Useful', ratePartly: 'Fine, but off the point', rateNot: 'Not useful', rateWhy: 'What was off?', rateComment: 'A comment, if you like (what to keep, what to change)', rateSave: 'Save', rateSkip: 'Skip', rateThanks: 'Rated: Pacenote learns from it after the call', reasons: { wrong_fact: 'Wrong fact', late: 'Too late', too_long: 'Too long', off_topic: 'Not relevant', not_for_client: 'Not for this client' },
      unverified: 'Not verified against documents',
      cardUpdated: 'updated', cardUpdatedTip: 'The answer card was replaced by a fuller answer',
      holdWait: 'Not the answer yet: the answer is coming',
      next: (t, m) => `${t} in ${m} min`, notPrepared: 'not prepared', ready: 'Meeting Sheet ready', preparing: 'preparing', prepare: 'Prepare', open: 'Open',
      ask: 'Ask about this project', help: 'Help',
      // PB-430: no AI is signed in: the shared sentence (i18n ai.none) and the button to Settings > AI
      noAI: { text: 'No AI is connected: sign in to one or add a key in Settings > AI.', open: 'Open Settings > AI' },
      card: { rec: 'Recording', help: 'Help now', expand: 'Expand to the tips window', prev: '‹ Previous tip', latest: 'Latest tip ›', of: (p) => `Tip ${p.i} of ${p.n}`, fresh: 'new', problem: 'Recording problem', open: 'Open the window',
        askPh: 'Ask about the project', askBtn: 'Ask', asked: 'Asked, answer in the Questions tab', askedOpen: 'Open Questions', askedAgain: 'Ask another' },
      tabs: { transcript: 'Transcript', onme: (n) => `On me · ${n}`, brief: 'Meeting Sheet', questions: (n) => n ? `Questions · ${n}` : 'Questions' },
      th: { status: { searching: 'Searching', found: 'Found', not_found: 'Not found', clarify: 'Needs a detail', limit: 'Spend limit', failed: 'Search failed' },
        prelim: 'Preliminary', prelimTip: 'A quick answer from the tips model; the search checks it', searching: 'Searching the project…',
        say: 'Say', details: 'Details', facts: 'Facts', sources: 'Sources', changed: 'Updated',
        changedTip: 'The search changed the quick answer', was: 'was', now: 'now',
        clarify: 'Which one do you mean?', followUp: 'Ask more in this thread', send: 'Ask', limit: 'The spend limit for AI is reached: the search did not run.',
        failed: 'The search did not finish, so this is not a "not found" and the preliminary answer is unchecked. Ask again in a moment.', serverNA: 'The project files on the server are not available yet, so the search did not run and the preliminary answer is unchecked.',
        modelFixed: 'The ChatGPT account searches on its own model: the model chosen for the preparation does not apply.',
        empty: 'Type a question below. The answer comes here, with its sources, and the transcript keeps going.',
        newQ: 'Ask about this project', newChat: 'New question', newHint: 'Ask about this project. The answer comes here, with its sources, and the transcript keeps going.',
        ref: 'Answer in the Questions tab', newMark: 'new answer' },
      vb: { show: 'Show text', hide: 'Hide text', failed: (w) => `Not copied: ${w}`, aria: (t) => `${t}, verbatim text`,   // PB-102
            empty: (w) => `Nothing found: ${w}`, ariaCustom: (t) => `${t}, custom block` },   // PB-101
      newVoice: 'New voice:', name: 'Name', client: 'Client', team: 'Team', speakersH: 'Speakers', spkCount: (o) => o.u ? `${o.n}, ${o.u} to name` : `${o.n}`, spkShow: 'Show the speakers', spkHide: 'Hide the speakers', spkWait: 'Voices are named later so that transcription comes first. You can say who said a line now.',namedOf: (o) => `${o.n} of ${o.m} named`, notNamed: 'not named yet',
      toName: 'to name', mins: (o) => o.m < 1 ? '<1 min' : `${o.m} min`, secsSpoken: (o) => `${o.s} s of speech`, noClip: 'No clip to play: Pacenote never keeps the call audio. The last line helps tell who it is.', soundsLike: (o) => `${o.name} · sounds like ${o.p}%`,
      whoGroups: { voice: 'Sounds like', call: 'On this call', invited: 'Invited to this call', project: 'Project people', library: 'Voice library' }, whoMore: (o) => `${o.n} more from your voice library`, whoWhy: 'Why these names: the voice match, who is on this call, the invitation, then the project and your voice library.',
      whoHint: 'Pick a person and a side: it saves at once.', whoNeedName: 'Pick or type a name first.',
      whoTitle: 'Who is speaking?', whoLine: 'Who said this?', sideH: 'Side', teamSub: 'your side', clientSub: 'the other side', newPerson: 'new', pickSide: 'Choose Team or Client', whoName: 'Name this voice',
      typeName: 'Type a name', more: 'More:', samePerson: 'Same person as…', notNow: 'Not now', lastSaid: 'Last said:',
      mine: 'Mine', mineTip: 'Put this on me', addOnMe: 'Add to On me', fromThisCall: 'From this call', openBefore: 'Open before the call',
      notionGroup: (o) => `Notion · ${o.p}`, removeItem: 'Remove', removeTip: 'Remove from On you and move to the Notion trash', fromACall: 'from a call',
      hubspotGroup: (o) => o.p ? `HubSpot · ${o.p}` : 'HubSpot', removeTipHS: 'Remove from On you and delete the task in HubSpot',
      onThem: (o) => `on ${o.w}`, notionRemoved: 'Notion page was removed', waitingOthers: (n) => `Waiting on others · ${n}`, waitingHint: 'What others promised: tick when it is done, Mine to take it over.', theyDid: 'Done by them', home: 'Home (⌘0)',
      legend: 'Client in purple, team in blue', following: 'Following live', jump: 'Jump to latest',
      ariaMic: 'Mute microphone', ariaPause: 'Pause listening', ariaProactive: 'Proactive tips',
      proactiveOn: 'Proactive tips: on', proactiveOff: 'Proactive tips: off', resumeShort: 'Resume',
      menu: { pause: 'Pause listening', resume: 'Resume listening', mute: 'Turn mic off', unmute: 'Turn mic on',
        present: 'Presentation mode', stopPresent: 'Stop presenting', presentNeedDeck: 'Attach a deck in Start call',
        heroHide: 'Hide the main card', heroShow: 'Show the main card',
        // PB-250: the call type sets the mode; a pick is kept for the meeting series
        callKind: 'Call type', modeReset: 'Reset to the type from the calendar',
        kinds: { client_call: 'Client call', client_standup: 'Client stand-up', internal_daily: 'Internal daily',
          pm_standup: 'PM stand-up', one_on_one: '1:1', rehearsal: 'Rehearsal' },
        modes: { full: 'all tips', listener: 'only when you are asked', quiet: 'notes only' },
        transcript: 'Transcript', brief: 'Meeting Sheet', openSheet: 'Open Meeting Sheet in a window', settings: 'Call settings…', switchCall: 'Switch to next call…', clearSpeakers: 'Forget speaker names' },
      recap: 'Recap:',
      after: { window: 'Call ended', meta: (o) => [o.when, o.dur, o.people].filter(Boolean).join(' · ') + (o.notion ? ' · summary saved to Notion' : ''),
        series: (o) => `Part of a series: ${o.name}, call ${o.n}. Calls in this project with the same title are linked. Open items and agenda points not raised go into the next Meeting Sheet${o.next ? ', ' + o.next : ''}.`,
        showSeries: 'Show series', decisions: (o) => `Decisions · ${o.n}`, onYou: (o) => `On you · ${o.n} · open questions · ${o.k}`,
        draft: 'Follow-up draft', draftTo: (o) => `To ${o.people} · not sent`, write: 'Write draft', writing: 'Writing the draft…', instruct: 'What to change: "drop the pricing line", "shorter"',
        rewrite: 'Rewrite', copy: 'Copy', openMail: 'Open in Mail', edit: 'Edit', neverSends: 'Pacenote never sends it for you', openNotion: 'Open in Notion', openCall: 'Open call page', done: 'Done',
        lessons: (o) => `Uses ${o.n} of your recurring corrections`, copied: 'Copied' },
      meetEnd: { q: (o) => `The meeting has ended? Stopping the call in ${o.n} s`, stop: 'Stop now', keep: 'Keep recording' },
      langOffer: { q: (o) => `Sounds like ${o.name}.`, add: (o) => `Add ${o.name}`, sw: (o) => `Switch to ${o.name}`, later: 'Not now',
        info: 'The lines heard in it since then are transcribed again.' },
      sys: { details: 'Details', hideDetails: 'Hide', notRecording: 'Not recording', noAudio: 'No audio is captured', noAudioWhy: 'No sound from the microphone or the call for a minute. Usually another app took the microphone, or the system revoked access after an update.',
        restart: 'End and restart', noAudioFoot: (o) => `Tips are off until audio comes back. What was said before ${o.t} is saved.`,
        noOther: "Can't hear the other side", noOtherTitle: 'No call audio is coming in', noOtherWhy: 'No call audio for 45 s while you were not speaking. Most often the call plays through another device, or Pacenote lost access to system audio.',
        check: 'Check audio', noOtherFoot: 'Your words are recorded. Tips about the other side are off until their audio comes back.', mic: 'Mic', call: 'Call' },
      // 0.8.5 presentation mode (PRESENTATION-SPEC 2, keys pm.*)
      pm: { slides: 'Slides', slideOf: (o) => `Slide ${o.i} of ${o.n}`, you: 'You', all: 'All', left: 'left on this slide', overSlide: 'over slide time', add30: '+30 s',
        plan: (o) => `Plan ${o.t}`, elapsed: (o) => `Elapsed ${o.t}`, behind: (o) => `Behind ${o.t}`, ahead: (o) => `Ahead ${o.t}`,
        updated: (o) => `updated ${o.t}`, asked: (o) => `${o.name} asked`, hide: 'Hide', now: (o) => `Now · ${o.n}`, next: (o) => `Next · ${o.n} · ${o.owner}`,
        nextColleague: (o) => `After this slide ${o.name} presents ${o.range}. Tips go quiet until slide ${o.n}.`, prev: 'Previous', nextBtn: 'Next',
        syncA: (o) => `Following ${o.app} · slide ${o.n}`, stopFollowing: 'Stop following', askMove: (o) => `Move to slide ${o.n}?`, why: (o) => `You are already talking about ${o.topic}.`,
        go: 'Move', no: 'No', syncB: 'Slides follow your speech · asks before moving', colleague: (o) => `${o.name} is presenting`, takeSlide: 'Take this slide', backupHide: 'Hide their text', backupNote: (o) => `${o.name}'s text, in case you take over`,
        colleagueHint: (o) => `Tips stay quiet while ${o.name} speaks. Questions to you still get an answer card.`, turnIn: (o) => `Your turn in about ${o.t}`,
        turnNext: (o) => `Your turn next · slide ${o.n}`, startWith: (o) => `Start with: "${o.line}"`, mode: 'Presentation mode',
        emptyTitle: 'No presentation attached', emptyText: 'Attach a file and Pacenote shows the slides, the time for each and answers to questions. Until then, tips work as on a regular call.',
        attach: 'Attach presentation', slidesN: (o) => `${o.n} slides`, ofShort: (o) => `${o.i} of ${o.n}` },
      present: { next: 'Next', prev: 'Back', start: 'Start', nextUp: (t, s) => `Next: ${t} (${s})`, canSkip: 'Can skip if short on time' },
      // 0.9.7 presentation controls, as in the 0.7.5 split view
      dk: { start: 'Start', pause: 'Pause', cont: 'Resume', auto: 'Auto', comp: 'Trim', snd: 'Sound', reset: 'Reset',
        mine: 'My slides', all: 'All slides', min: 'min', minTt: 'Talk time in minutes', of: (o) => `${o.a} of ${o.b}`, me: 'yours', shared: 'shared', other: 'speaks',
        onSlide: (o) => `On screen: slide ${o.n}.`, silent: 'You stay quiet.', next: (o) => `Next: ${o.n}. ${o.title} (${o.t})`, last: 'This is the last slide.', skip: 'can skip', canSkip: 'can skip',
        ontrack: 'on schedule', ahead: 'ahead', back: 'back', behind: 'behind', early: 'ahead', wpm: 'wpm',
        slow: 'slow', ok: 'ok', fast: 'fast', squeeze: 'trim', timeout: 'slide time is up',
        done: 'Run finished', total: (o) => `Total ${o.a} with a limit of ${o.b} (${o.d})`, over: 'over', spare: 'spare', close: 'Close',
        slide: 'Slide', title: 'Title', plan: 'Plan', fact: 'Actual', diff: 'Diff',
        autoTt: 'Slides turn by the schedule, with a beep', compTt: 'Hide the "can skip" paragraphs', swap: 'Swap the slides and tips sides',
        expand: 'Expand', collapse: 'One window', expandTt: 'Slides next to the tips: the window gets twice as wide', collapseTt: 'Back to one window: the slide on top, the tips below' },
      doneQ: 'Done?', markDone: 'Mark done', onThemKind: 'On them', closed: 'Closed',
      day: { aria: 'In this call', tips: 'Tips', speech: 'Speech', tasks: 'Tasks', addTask: 'Add a task for me', newTip: 'new', noSpeech: 'No speech or agenda for this call.', home: 'Home', ai: 'AI status', hideSide: 'Hide the side panel', showSide: 'Show the side panel', splitLabel: 'Resize the tips and the side panel', splitTip: 'Drag to resize, or use the arrow keys. Double-click: default width' }, noItems: 'Nothing on you yet', notMine: 'Not mine', trShow: 'Show transcript', trHide: 'Hide transcript', trAria: 'Transcript', trEmptyReady: 'The transcript appears when the call starts listening.', trEmptyLive: 'Nothing said yet.', langMarker: (n) => `Language: ${n}`, cl: { head: 'Call language', tipsIn: 'Tips in', tipsHead: 'Tips language', tipsMore: 'More…', tipsMoreAria: 'Tips in: all languages', tipsFoot: 'Tips only. The call language stays.', back: 'Back', find: 'Find a language', all: 'All languages', main: 'main', makeMain: 'Make main', only: 'Only this', none: 'No such language.', max: (n) => `Up to ${n} languages at once.`, done: 'Done', pickOne: 'Tick at least one language.', pick: 'Language', now: (n) => `This call is in ${n}`, change: 'Change', foot: 'Applies from the next phrase. This call only.', tip: (n) => `Call language: ${n}. Click to change`, tipMixed: (n) => `Call language: ${n}`, aria: (n) => `Call language: ${n}. Change`, resume: 'Applies when you resume.', off: 'Recorder is not running.', ok: (n, tips) => `${tips ? 'Call and tips language' : 'Call language'}: ${n}. Applies from the next phrase.`, fail: 'Could not change the language. Try again.', tipsFail: 'Call language changed, but the tips language did not. Try again.' }, close: 'Close', noBriefYet: 'No Meeting Sheet for this call yet.',
      readyStatus: 'Waiting', readyTitle: 'Waiting for the call', readySub: 'Recording starts when someone speaks', meAsk: 'You are speaking, start recording?', startListening: 'Start listening', openBrief: 'Open Meeting Sheet',
      listeningTitle: 'Listening', tipsOffTitle: 'Transcript only', tipsOffSub: 'Tips are off. The summary and the follow-up come after the call. Turn tips on in Call settings.', listeningSub: (k) => `Tips show up here when they matter. Stuck? Press ${k}.`, onDevice: 'Transcribed on this computer',
      searched: (o) => `You searched: ${o.q}`, heardMeta: (o) => `Heard${o.who ? ' from ' + o.who : ''}, searching the project`, heardAnswer: (o) => `${o.who ? o.who + ' asked' : 'Asked'}: ${o.q}`, shorterMeta: 'Shorter', applied: 'Settings applied', prepReady: 'The Meeting Sheet is ready',
      translatedFrom: (o) => o.lang ? `translated from ${o.lang}` : 'translated', translatedTip: 'Spoken in another language and written in the call language', speakerN: (o) => `Speaker ${o.n}`, yourTurn: 'Your turn: give your update', me: 'Me', them: 'Unknown voice', lineWhoTip: 'The voice was not recognised. Click to say who said this line.', lineWhoSaved: 'Saved: the transcript shows it after the call',
      briefReady: (o) => o.at ? `Meeting Sheet ready · ${o.at}` : 'Meeting Sheet ready', briefPreparing: 'Preparing the Meeting Sheet…', briefFailed: 'The Meeting Sheet could not be prepared', noBrief: 'No Meeting Sheet yet',
      bbReady: (o) => o.made ? `Meeting Sheet · made ${o.made}${o.before ? ', before the call' : ''}` : 'Meeting Sheet', bbReadySub: 'Uses what was said so far, plus the project files',
      bbFailed: 'The Meeting Sheet could not be prepared', bbRetry: 'Try again', bbAgain: 'Prepare again', bbNone: 'No Meeting Sheet · tips use only the call so far', bbNow: 'Prepare now', bbRunning: 'Preparing in the background…',
      bbRunningSub: 'Recording and tips keep going. The new Meeting Sheet takes over when it is ready, about 1 min.', bbCancel: 'Cancel'
    },
    uk: {
      listening: 'Слухаю', soundLevel: 'Рівень звуку', paused: 'Пауза', muted: 'Мікрофон вимкнено', ended: 'Дзвінок завершено', ending: 'Завершую дзвінок…', starting: 'Запускаю…', gettingReady: 'Готуюсь…',
      rec: { start: 'Записати дзвінок', sound: 'Записати звук', screen: 'Записати звук і екран', rec: 'Запис', paused: 'Пауза',
        pause: 'Призупинити запис', resume: 'Продовжити запис', stop: 'Зупинити і зберегти запис', source: 'Записувати інше вікно чи екран',
        settings: 'Налаштування запису', choosing: 'Оберіть, що записувати…', starting: 'Запускаю запис…', menu: 'Запис',
        hint: 'Зберігається з дзвінком, ніколи не йде в AI' ,
        armTitle: 'Записати цей дзвінок', armOff: 'Ні', armSound: 'Звук', armScreen: 'Звук і екран', armChange: 'Змінити', armChoose: 'Обрати, що записувати',
        armStarts: 'Почнеться разом із «Почати слухати». Вікна Pacenote ніколи не записуються.', armSoundNote: 'Звук дзвінка і ваш мікрофон, почнеться разом із «Почати слухати».' },
      micStalled: 'Мікрофон зупинився', cantHear: 'Не чую іншу сторону', asrBehind: (o) => `Транскрипт відстає на ${o.n} с`, lightOn: (o) => `Увімкнено легкий режим: ${o.why}`, lightBenchmark: 'цей компʼютер розпізнає мовлення повільніше за поріг', lightBattery: 'заряд батареї нижче 20%', lightThermal: 'компʼютер перегрівається', lightMemory: 'бракує памʼяті', translateOff: 'Живий переклад недоступний: рядки лишаються мовою, якою їх почули',
      engineDeaf: 'Підказки не надходять: заверши дзвінок і почни знову',
      onMe: 'На мені', more: 'Більше', earlier: 'Раніше', allTips: 'Підказки', showHero: 'Показати основну картку',
      agenda: (a, b) => `Агенда ${a} з ${b}`, notRaised: 'Ще не підняли:', moreItems: (n) => `ще ${n} в агенді`, allRaised: 'Усі пункти агенди підняті',
      questionsCap: (a, b) => `Питання: поставлено ${a} з ${b}`, questionsHead: 'Питання на дзвінок', qState: { todo: 'ще не спитав', asked: 'спитав' },
      agendaOpen: 'Показати всю агенду', agendaClose: 'Сховати агенду', agendaHint: 'Клік по пункту змінює його стан:', agendaLegend: ['не піднято', 'зараз', 'зроблено', 'пропущено, неактуально'],
      agState: { todo: 'не піднято', now: 'зараз', raised: 'піднято, не вирішено', done: 'зроблено', skip: 'пропущено' },
      agPoints: (k, n) => `${k} з ${n}`, agPointState: (c) => c ? 'розглянуто' : 'ще не розглянуто',
      kinds: { answer: 'Відповідь', turn: 'Твоя черга', onme: 'На мені', docs: 'З документів', finish: 'хв лишилось', neutral: 'Нотатка', answered: 'Відповіли', risk: 'Ризик', decision_conflict: 'Вже вирішено', agreement_mismatch: 'Домовлялись раніше', hold: 'Скажи, поки чекаєш', threadref: 'Питання',
        objection: 'Заперечення', qualify: 'Кваліфікація', pain: 'Біль', next_step: 'Наступний крок', competitor: 'Конкурент', signal: 'Сигнал купівлі', price_limit: 'Межа ціни', stakeholder: 'Стейкхолдер' },
      firstHint: (k) => `Натисніть ${k.h}, коли потрібна допомога · ${k.l} проактивні підказки`,
      deal: { tab: 'Угода', unknown: 'Невідомо', partial: 'Частково', known: 'Відомо', objections: 'Заперечення', next: 'Наступний крок', signals: 'Сигнали', noNext: 'Ще немає наступного кроку з датою', cycle: 'Клік змінює стан',
        stage: 'Стадія', stakeholders: 'Стейкхолдери', plan: 'Спільний план дій', competitors: 'Конкуренти', prices: 'Ціни, що прозвучали', us: 'ми', them: 'вони', overLimit: 'Понад межу',
        role: { decider: 'вирішує', champion: 'чемпіон', blocker: 'блокер', influencer: 'впливає', user: 'користувач', unknown: 'роль невідома' },
        stance: { for: 'за', neutral: 'нейтрально', against: 'проти', unknown: '' },
        map: 'Критерії', mapState: { unknown: 'відкрито', partial: 'частково', known: 'покрито', skip: 'пропущено' }, mapOpen: 'Відкрити вкладку Угода' },
      afterCall: 'Що далі', callPage: 'Сторінка дзвінка', followup: 'Чернетка листа-підсумку',
      asked: (w) => `${w} питає`, now: 'щойно', ago: (m) => `${m} хв`,
      from: 'джерело:', endCall: 'Завершити', endingBtn: 'Завершую…', endCallTip: 'Завершити дзвінок: Pacenote перестане слухати і напише нотатки', saidIt: 'Сказав', collapse: 'Згорнути', expand: 'Розгорнути', notByVoice: 'Є на цій зустрічі, не за голосом', del: 'Видалити', delConfirm: 'Клацніть ще раз, щоб видалити', delTip: 'Видалити репліку з транскрипту', restore: 'Повернути', lineDeleted: 'Репліку видалено: її не буде в транскрипті після дзвінка', backAuto: 'До останньої', shorter: 'Коротше', hide: 'Сховати', pin: 'Закріпити', unpin: 'Відкріпити', edit: 'Виправити', save: 'Зберегти', cancel: 'Скасувати', rateUsed: 'Корисно', ratePartly: 'Ніби ок, але не в тему', rateNot: 'Не корисно', rateWhy: 'Що не так?', rateComment: 'Коментар, якщо хочете (що лишити, що змінити)', rateSave: 'Зберегти', rateSkip: 'Пропустити', rateThanks: 'Оцінено: Pacenote врахує це після дзвінка', reasons: { wrong_fact: 'Хибний факт', late: 'Запізно', too_long: 'Задовго', off_topic: 'Не стосується', not_for_client: 'Не для цього клієнта' },
      unverified: 'Не звірено з документами',
      cardUpdated: 'оновлено', cardUpdatedTip: 'Картку відповіді замінила повніша відповідь',
      holdWait: 'Це ще не відповідь: відповідь готується',
      next: (t, m) => `${t} за ${m} хв`, notPrepared: 'не підготовлено', ready: 'Meeting Sheet готовий', preparing: 'готується', prepare: 'Підготувати', open: 'Відкрити',
      ask: 'Запитай про проєкт', help: 'Допоможи',
      noAI: { text: 'Жодного AI не підключено: увійдіть в акаунт або додайте ключ у Налаштування > AI.', open: 'Відкрити Налаштування > AI' },
      card: { rec: 'Запис', help: 'Допоможи', expand: 'Розгорнути у вікно підказок', prev: '‹ Попередня', latest: 'Остання ›', of: (p) => `Підказка ${p.i} з ${p.n}`, fresh: 'нова', problem: 'Проблема із записом', open: 'Відкрити вікно',
        askPh: 'Запитай про проєкт', askBtn: 'Спитати', asked: 'Запитано, відповідь у вкладці «Питання»', askedOpen: 'Відкрити питання', askedAgain: 'Ще одне' },
      tabs: { transcript: 'Транскрипт', onme: (n) => `На мені · ${n}`, brief: 'Meeting Sheet', questions: (n) => n ? `Питання · ${n}` : 'Питання' },
      th: { status: { searching: 'Шукаю', found: 'Знайшов', not_found: 'Не знайшов', clarify: 'Треба уточнити', limit: 'Ліміт витрат', failed: 'Пошук не вдався' },
        prelim: 'Попередньо', prelimTip: 'Швидка відповідь моделі підказок; пошук її перевіряє', searching: 'Шукаю в проєкті…',
        say: 'Що сказати', details: 'Деталі', facts: 'Факти', sources: 'Джерела', changed: 'Уточнено',
        changedTip: 'Пошук змінив швидку відповідь', was: 'було', now: 'стало',
        clarify: 'Що саме маєш на увазі?', followUp: 'Уточни в цьому треді', send: 'Спитати', limit: 'Ліміт витрат на AI вичерпано: пошук не запускався.',
        failed: 'Пошук не завершився, тож це не «не знайшов», а попередня відповідь не перевірена. Спитай ще раз за хвилину.', serverNA: 'Файли проєкту на сервері поки недоступні, тому пошук не запускався, а попередня відповідь не перевірена.',
        modelFixed: 'Акаунт ChatGPT шукає на власній моделі: модель, обрана для підготовки, тут не діє.',
        empty: 'Напиши питання внизу. Відповідь з джерелами прийде сюди, а транскрипт іде далі.',
        newQ: 'Спитай про цей проєкт', newChat: 'Нове питання', newHint: 'Спитай про цей проєкт. Відповідь з джерелами прийде сюди, а транскрипт іде далі.',
        ref: 'Відповідь у вкладці Питання', newMark: 'нова відповідь' },
      vb: { show: 'Показати текст', hide: 'Сховати текст', failed: (w) => `Не скопійовано: ${w}`, aria: (t) => `${t}, дослівний текст`,   // PB-102
            empty: (w) => `Нічого не знайдено: ${w}`, ariaCustom: (t) => `${t}, власний блок` },   // PB-101
      newVoice: 'Новий голос:', name: 'Назвати', client: 'Клієнт', team: 'Команда', speakersH: 'Спікери', spkCount: (o) => o.u ? `${o.n}, ${o.u} без імені` : `${o.n}`, spkShow: 'Показати спікерів', spkHide: 'Сховати спікерів', spkWait: 'Голоси назвуться пізніше, щоб розпізнавання мови йшло першим. Хто сказав рядок, можна вказати вже зараз.',namedOf: (o) => `названо ${o.n} з ${o.m}`, notNamed: 'ще без імені',
      toName: 'назвати', mins: (o) => o.m < 1 ? '<1 хв' : `${o.m} хв`, secsSpoken: (o) => `${o.s} с мовлення`, noClip: 'Кліпу немає: Pacenote не зберігає звук дзвінка. Остання фраза допомагає зрозуміти, хто це.', soundsLike: (o) => `${o.name} · схоже на ${o.p}%`,
      whoGroups: { voice: 'Схожий голос', call: 'Уже на цьому дзвінку', invited: 'Запрошені на дзвінок', project: 'Люди проєкту', library: 'Бібліотека голосів' }, whoMore: (o) => `Ще ${o.n} з бібліотеки голосів`, whoWhy: 'Звідки ці імена: схожість голосу, хто вже на дзвінку, запрошення, потім проєкт і ваша бібліотека голосів.',
      whoHint: 'Оберіть людину і сторону: зберігається одразу.', whoNeedName: 'Спершу оберіть або впишіть імʼя.',
      whoTitle: 'Хто говорить?', whoLine: 'Хто це сказав?', sideH: 'Сторона', teamSub: 'ваша сторона', clientSub: 'інша сторона', newPerson: 'нова', pickSide: 'Оберіть Команда або Клієнт', whoName: 'Назвати голос',
      typeName: 'Введіть імʼя', more: 'Ще:', samePerson: 'Та сама людина, що…', notNow: 'Не зараз', lastSaid: 'Останнє:',
      mine: 'Моє', mineTip: 'Записати на мене', addOnMe: 'Додати в На мені', fromThisCall: 'З цього дзвінка', openBefore: 'Відкриті до дзвінка',
      notionGroup: (o) => `Notion · ${o.p}`, removeItem: 'Прибрати', removeTip: 'Прибрати з На вас і перенести в кошик Notion', fromACall: 'з дзвінка',
      hubspotGroup: (o) => o.p ? `HubSpot · ${o.p}` : 'HubSpot', removeTipHS: 'Прибрати з На вас і видалити задачу в HubSpot',
      onThem: (o) => `на ${o.w}`, notionRemoved: 'Сторінку в Notion видалено', waitingOthers: (n) => `Чекаю від інших · ${n}`, waitingHint: 'Що обіцяли інші: постав галочку, коли зроблено, Моє, щоб узяти на себе.', theyDid: 'Зроблено ними', home: 'Home (⌘0)',
      legend: 'Клієнт фіолетовим, команда синім', following: 'Слідкую наживо', jump: 'До останнього',
      ariaMic: 'Вимкнути мікрофон', ariaPause: 'Пауза прослуховування', ariaProactive: 'Проактивні підказки',
      proactiveOn: 'Проактивні підказки: увімкнено', proactiveOff: 'Проактивні підказки: вимкнено', resumeShort: 'Продовжити',
      menu: { pause: 'Призупинити', resume: 'Продовжити', mute: 'Вимкнути мікрофон', unmute: 'Увімкнути мікрофон',
        present: 'Режим презентації', stopPresent: 'Завершити презентацію', presentNeedDeck: 'Додайте презентацію в Start call',
        heroHide: 'Сховати основну картку', heroShow: 'Показати основну картку',
        callKind: 'Тип дзвінка', modeReset: 'Повернути тип з календаря',
        kinds: { client_call: 'Дзвінок з клієнтом', client_standup: 'Стендап з клієнтом', internal_daily: 'Внутрішній дейлі',
          pm_standup: 'Стендап ПМів', one_on_one: '1:1', rehearsal: 'Репетиція' },
        modes: { full: 'усі підказки', listener: 'лише коли питають вас', quiet: 'тільки нотатки' },
        transcript: 'Транскрипт', brief: 'Meeting Sheet', openSheet: 'Відкрити Meeting Sheet у вікні', settings: 'Налаштування дзвінка…', switchCall: 'Перейти до наступного дзвінка…', clearSpeakers: 'Забути імена спікерів' },
      recap: 'Підсумок:',
      doneQ: 'Зроблено?', markDone: 'Позначити зробленим', onThemKind: 'На них', closed: 'Закрито',
      after: { window: 'Дзвінок завершено', meta: (o) => [o.when, o.dur, o.people].filter(Boolean).join(' · ') + (o.notion ? ' · підсумок збережено в Notion' : ''),
        series: (o) => `Частина серії: ${o.name}, дзвінок ${o.n}. Дзвінки цього проєкту з тією самою назвою звʼязані. Відкриті обіцянки і пункти, до яких не дійшли, переходять у Meeting Sheet наступного${o.next ? ', ' + o.next : ''}.`,
        showSeries: 'Показати серію', decisions: (o) => `Рішення · ${o.n}`, onYou: (o) => `На вас · ${o.n} · відкриті питання · ${o.k}`,
        draft: 'Чернетка листа-підсумку', draftTo: (o) => `Кому: ${o.people} · не надіслано`, write: 'Написати чернетку', writing: 'Пишу чернетку…', instruct: 'Що змінити: «прибери рядок про ціну», «коротше»',
        rewrite: 'Переписати', copy: 'Копіювати', openMail: 'Відкрити в Mail', edit: 'Редагувати', neverSends: 'Pacenote ніколи не надсилає його за вас', openNotion: 'Відкрити в Notion', openCall: 'Сторінка дзвінка', done: 'Готово',
        lessons: (o) => `Враховує ваші повторювані правки: ${o.n}`, copied: 'Скопійовано' },
      meetEnd: { q: (o) => `Мітинг закінчився? Зупиняю дзвінок за ${o.n} с`, stop: 'Зупинити зараз', keep: 'Не зупиняти' },
      langOffer: { q: (o) => `Схоже, звучить мова: ${o.name}.`, add: (o) => `Додати: ${o.name}`, sw: (o) => `Лише ${o.name}`, later: 'Не зараз',
        info: 'Рядки цією мовою відтоді буде розпізнано ще раз.' },
      sys: { details: 'Деталі', hideDetails: 'Сховати', notRecording: 'Запис не йде', noAudio: 'Звук не записується', noAudioWhy: 'Хвилину немає звуку ні з мікрофона, ні з дзвінка. Найчастіше мікрофон зайняв інший застосунок або система забрала доступ після оновлення.',
        restart: 'Завершити і почати знову', noAudioFoot: (o) => `Підказки вимкнені, поки звук не повернеться. Сказане до ${o.t} збережено.`,
        noOther: 'Не чую співрозмовника', noOtherTitle: 'Звук дзвінка не надходить', noOtherWhy: '45 с немає звуку дзвінка, поки ви мовчали. Найчастіше дзвінок іде через інший пристрій або Pacenote втратив доступ до системного звуку.',
        check: 'Перевірити звук', noOtherFoot: 'Ваші слова записуються. Підказки про співрозмовника вимкнені, поки звук не повернеться.', mic: 'Мікр.', call: 'Дзвінок' },
      pm: { slides: 'Слайди', slideOf: (o) => `Слайд ${o.i} з ${o.n}`, you: 'Ви', all: 'Усі', left: 'лишилось на слайді', overSlide: 'понад час слайда', add30: '+30 с',
        plan: (o) => `План ${o.t}`, elapsed: (o) => `Минуло ${o.t}`, behind: (o) => `Відставання ${o.t}`, ahead: (o) => `Випереджаєте на ${o.t}`,
        updated: (o) => `оновлено ${o.t}`, asked: (o) => `${o.name} питає`, hide: 'Сховати', now: (o) => `Зараз · ${o.n}`, next: (o) => `Далі · ${o.n} · ${o.owner}`,
        nextColleague: (o) => `Після цього слайда ${o.name} презентує ${o.range}. Підказки мовчать до слайда ${o.n}.`, prev: 'Назад', nextBtn: 'Далі',
        syncA: (o) => `Слідую за ${o.app} · слайд ${o.n}`, stopFollowing: 'Не слідувати', askMove: (o) => `Перейти до слайда ${o.n}?`, why: (o) => `Ви вже говорите про ${o.topic}.`,
        go: 'Перейти', no: 'Ні', syncB: 'Слайди за вашою мовою · питаю перед переходом', colleague: (o) => `Презентує ${o.name}`, takeSlide: 'Взяти слайд', backupHide: 'Сховати текст', backupNote: (o) => `Текст ${o.name}, якщо підхопите`,
        colleagueHint: (o) => `Поки говорить ${o.name}, підказки мовчать. На питання до вас картка з відповіддю все одно зʼявиться.`, turnIn: (o) => `Ваша черга приблизно через ${o.t}`,
        turnNext: (o) => `Далі ви · слайд ${o.n}`, startWith: (o) => `Почніть з: «${o.line}»`, mode: 'Режим презентації', compactView: 'Компактний вигляд',
        emptyTitle: 'Презентацію не додано', emptyText: 'Додайте файл, і Pacenote покаже слайди, час кожного слайда і відповіді на питання. Поки файлу немає, підказки працюють як на звичайному дзвінку.',
        attach: 'Додати презентацію', slidesN: (o) => `${o.n} слайдів`, ofShort: (o) => `${o.i} з ${o.n}` },
      present: { next: 'Далі', prev: 'Назад', start: 'Почати', nextUp: (t, s) => `Далі: ${t} (${s})`, canSkip: 'Можна пропустити, якщо бракує часу' },
      dk: { start: 'Старт', pause: 'Пауза', cont: 'Продовжити', auto: 'Авто', comp: 'Стиснути', snd: 'Звук', reset: 'Скинути',
        mine: 'Мої слайди', all: 'Усі слайди', min: 'хв', minTt: 'Час виступу, хвилин', of: (o) => `${o.a} з ${o.b}`, me: 'твоє', shared: 'спільне', other: 'говорить',
        onSlide: (o) => `У презентації: слайд ${o.n}.`, silent: 'Ти мовчиш.', next: (o) => `Далі: ${o.n}. ${o.title} (${o.t})`, last: 'Це останній слайд.', skip: 'можна пропустити', canSkip: 'можна пропустити',
        ontrack: 'за графіком', ahead: 'уперед', back: 'назад', behind: 'відстаєш', early: 'випереджаєш', wpm: 'сл/хв',
        slow: 'повільно', ok: 'норм', fast: 'швидко', squeeze: 'стисни', timeout: 'час слайда вийшов',
        done: 'Прогін завершено', total: (o) => `Загалом ${o.a} при ліміті ${o.b} (${o.d})`, over: 'перебір', spare: 'запас', close: 'Закрити',
        slide: 'Слайд', title: 'Назва', plan: 'План', fact: 'Факт', diff: 'Різниця',
        autoTt: 'Слайди гортаються самі за розкладом, з сигналом', compTt: 'Сховати абзаци «можна пропустити»', swap: 'Поміняти місцями слайди і підказки',
        expand: 'Розгорнути', collapse: 'Одне вікно', expandTt: 'Слайди поруч із підказками: вікно стає вдвічі ширшим', collapseTt: 'Назад в одне вікно: слайд зверху, підказки внизу' },
      day: { aria: 'У цьому дзвінку', tips: 'Підказки', speech: 'Виступ', tasks: 'Задачі', addTask: 'Додати задачу мені', newTip: 'нове', noSpeech: 'Для цього дзвінка немає виступу чи агенди.', home: 'Додому', ai: 'Стан ШІ', hideSide: 'Сховати бічну панель', showSide: 'Показати бічну панель', splitLabel: 'Змінити ширину підказок і бічної панелі', splitTip: 'Перетягніть або скористайтеся стрілками. Подвійний клац: ширина за замовчуванням' }, noItems: 'Поки нічого на тобі', notMine: 'Не моє', trShow: 'Показати транскрипт', trHide: 'Сховати транскрипт', trAria: 'Транскрипт', trEmptyReady: 'Транскрипт з’явиться, коли дзвінок почне слухати.', trEmptyLive: 'Поки ніхто нічого не сказав.', langMarker: (n) => `Мова: ${n}`, cl: { head: 'Мова дзвінка', tipsIn: 'Підказки', tipsHead: 'Мова підказок', tipsMore: 'Більше…', tipsMoreAria: 'Підказки: усі мови', tipsFoot: 'Лише підказки. Мова дзвінка не зміниться.', back: 'Назад', find: 'Знайти мову', all: 'Усі мови', main: 'основна', makeMain: 'Зробити основною', only: 'Лише ця', none: 'Такої мови немає.', max: (n) => `До ${n} мов одночасно.`, done: 'Готово', pickOne: 'Позначте хоча б одну мову.', pick: 'Мова', now: (n) => `Мова цього дзвінка: ${n}`, change: 'Змінити', foot: 'Діє з наступної фрази. Лише для цього дзвінка.', tip: (n) => `Мова дзвінка: ${n}. Клацніть, щоб змінити`, tipMixed: (n) => `Мова дзвінка: ${n}`, aria: (n) => `Мова дзвінка: ${n}. Змінити`, resume: 'Діє, коли ви продовжите.', off: 'Запис не йде.', ok: (n, tips) => `${tips ? 'Мова дзвінка і підказок' : 'Мова дзвінка'}: ${n}. Діє з наступної фрази.`, fail: 'Не вдалося змінити мову. Спробуйте ще раз.', tipsFail: 'Мову дзвінка змінено, а мову підказок ні. Спробуйте ще раз.' }, close: 'Закрити', noBriefYet: 'Meeting Sheet для цього дзвінка ще немає.',
      readyStatus: 'Чекаю', readyTitle: 'Чекаю на дзвінок', readySub: 'Запис почнеться, коли хтось заговорить', meAsk: 'Ви говорите, почати запис?', startListening: 'Почати слухати', openBrief: 'Відкрити Meeting Sheet',
      listeningTitle: 'Слухаю', tipsOffTitle: 'Лише транскрипт', tipsOffSub: 'Підказки вимкнено. Підсумок і фоллоу-ап будуть після дзвінка. Увімкнути підказки можна в налаштуваннях дзвінка.', listeningSub: (k) => `Підказки зʼявляться тут, коли будуть потрібні. Застряг? Натисни ${k}.`, onDevice: 'Розпізнається на цьому комп\'ютері',
      searched: (o) => `Ви шукали: ${o.q}`, heardMeta: (o) => `Почув${o.who ? ' від ' + o.who : ''}, шукаю в проєкті`, heardAnswer: (o) => `${o.who ? o.who + ' питав' : 'Питання'}: ${o.q}`, shorterMeta: 'Коротше', applied: 'Налаштування застосовано', prepReady: 'Meeting Sheet готовий',
      translatedFrom: (o) => o.lang ? `перекладено з ${o.lang}` : 'перекладено', translatedTip: 'Сказано іншою мовою і записано мовою дзвінка', speakerN: (o) => `Спікер ${o.n}`, yourTurn: 'Твоя черга: розкажи свій апдейт', me: 'Я', them: 'Невідомий голос', lineWhoTip: 'Голос не розпізнано. Клацніть, щоб вказати, хто сказав цей рядок.', lineWhoSaved: 'Збережено: у транскрипті буде після дзвінка',
      briefReady: (o) => o.at ? `Meeting Sheet готовий · ${o.at}` : 'Meeting Sheet готовий', briefPreparing: 'Готую Meeting Sheet…', briefFailed: 'Meeting Sheet не вдалося підготувати', noBrief: 'Meeting Sheet ще немає',
      bbReady: (o) => o.made ? `Meeting Sheet · зроблено ${o.made}${o.before ? ', до дзвінка' : ''}` : 'Meeting Sheet', bbReadySub: 'Враховує сказане досі і файли проєкту',
      bbFailed: 'Meeting Sheet не вдалося підготувати', bbRetry: 'Спробувати ще раз', bbAgain: 'Підготувати ще раз', bbNone: 'Meeting Sheet немає · підказки лише з того, що сказано', bbNow: 'Підготувати зараз', bbRunning: 'Готую у фоні…',
      bbRunningSub: 'Запис і підказки не зупиняються. Новий Meeting Sheet підхопиться, щойно буде готовий, приблизно за 1 хв.', bbCancel: 'Скасувати'
    }
  };

  // ---------- State ----------
  const PREFS = window.LT_PREFS || {};
  // PB-405: the Windows client (the shell sets LT_PREFS.platform). Everything marked WIN below runs only there; without the
  // prefs (the Mac) the page is as it was. The Windows window names shortcuts by their Windows keys and never shows the
  // Mac's signs (⌘ ⌥ ⌃ ⇧): a key that has no Windows twin is not shown at all.
  const WIN = PREFS.platform === 'windows';
  const MAC_SIGNS = /[⌘⌥⌃⇧]/;
  const mergeKeys = (base, add) => {
    const o = Object.assign({}, base, add);
    if (WIN) for (const k of Object.keys(o)) if (MAC_SIGNS.test(String(o[k] == null ? '' : o[k]))) delete o[k];
    return o;
  };
  // The app's styles (PNStyle). PB-74: Volya, so the tips window takes it at start and when Settings switches to it.
  const STYLES = ['classic', 'roadbook', 'broadsheet', 'volya', 'daybook'];
  const S = {
    lang: PREFS.ui_lang === 'uk' ? 'uk' : 'en', theme: 'auto',
    style: STYLES.includes(PREFS.ui_style) ? PREFS.ui_style : 'roadbook',     // redesign block 1: Settings > General > Appearance
    view: PREFS.view === 'card' ? 'card' : 'window',     // theme pass stage 4: the app puts 'card' in the prefs for the compact card
    call: { title: '', state: 'live', startedAt: null, paused: false, micOff: false, minutesLeft: null, mode: 'normal', recap: '', briefLine: '', alert: null },
    agenda: [], questions: [], cards: [], onMe: [], next: null, deal: null,
    transcript: [], speakers: {}, brief: null, briefText: '', verbatim: [], steps: [], toast: null,
    keys: mergeKeys({}, { help: '⌃⌥H', pause: '⌃⌥P', mute: '⌃⌥M', present: '⌃⌥S', prev: '⌃⌥←', next: '⌃⌥→', add30: '⌃⌥=', transcript: '⌘⇧T' }),
    rec: { state: 'off', kind: 'video', elapsed: 0, source: '', note: '' },
    pres: { slide: null, slideRx: 0, timeline: null, moveAsk: null, follow: null }, thumbs: {}, syncA: null, extra: {}, after: null, sys: null, meetEnd: null, notice: null, ask: null, rosterSide: {}, roster: [], knownNames: [], knownSrc: {}, tipsLang: null, callLangSeed: null,
    openItems: [], notionItems: [], notionProject: '', hubspotItems: [], hubspotProject: '', minePending: [], mineN: 0, spkPrompt: 15,
    ui: { spkOpen: null, spkCard: null, spkSnooze: {}, spkCollapsed: PREFS.spk_collapsed !== '0',   // 0.10.0: collapsed by default, remembered
          lineWho: {}, lineDel: {}, delArm: null, openPts: {}, vbOpen: {}, vbScroll: {}, heroMin: {}, paneTab: 'transcript', sheet: null, menuOpen: false, langMenu: false, langPending: null, pendingTr: false, heroOverride: null, follow: true, editing: null, rateOpen: null, briefEdit: false,
          present: { index: 0, running: false, stepStart: 0 }, presentForced: null }
  };
  // PB-405 (Windows only): the words that differ there. Listening is the tips engine; Screen recording and Sound recording
  // are the call's file recording (own mark in the head); the audio problem says what is wrong, never "Not recording", so
  // "Recording 12:35" never stands next to "Not recording". Merged one level deep over STR.
  const WINSTR = {
    en: {
      sys: { notRecording: 'Audio is not captured', noAudio: 'No audio is coming in' },
      cl: { off: 'The recorder is not running.' },
      card: { rec: 'Listening', problem: 'Audio problem' },
      rec: { screenOn: 'Screen recording', soundOn: 'Sound recording', screenPaused: 'Screen recording paused', soundPaused: 'Sound recording paused' },
      menu: { recordHead: 'Record the call', language: 'Call language' },
      firstHint: (k) => `Press ${k.h} when you need help${k.l ? ` · ${k.l} proactive tips` : ''}`
    },
    uk: {
      sys: { notRecording: 'Звук не захоплюється', noAudio: 'Звук не надходить' },
      cl: { off: 'Рекордер не працює.' },
      card: { rec: 'Слухаю', problem: 'Проблема зі звуком' },
      rec: { screenOn: 'Запис екрана', soundOn: 'Запис звуку', screenPaused: 'Запис екрана на паузі', soundPaused: 'Запис звуку на паузі' },
      menu: { recordHead: 'Записати дзвінок', language: 'Мова дзвінка' },
      firstHint: (k) => `Натисніть ${k.h}, коли потрібна допомога${k.l ? ` · ${k.l} проактивні підказки` : ''}`
    }
  };
  const WINMERGED = {};
  const T = () => {
    const base = STR[S.lang] || STR.en;
    if (!WIN) return base;
    const lang = STR[S.lang] ? S.lang : 'en';
    if (!WINMERGED[lang]) {
      const o = Object.assign({}, base), w = WINSTR[lang];
      for (const k of Object.keys(w)) o[k] = w[k] && typeof w[k] === 'object' ? Object.assign({}, base[k], w[k]) : w[k];
      WINMERGED[lang] = o;
    }
    return WINMERGED[lang];
  };
  const tr = (k, p) => { const v = T()[k]; return typeof v === 'function' ? v(p || {}) : (v == null ? k : v); };
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const inApp = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.liveTips);

  // 0.8.7 (M, rules/usage.yaml): a tip action for the local usage log, the card's kind only, never its text
  function usage(e, p) { post('usage', { e, p }); }
  /** 2026-11-02: one part of the window that throws does not stop the rest; the app logs it once (logs/window.log). */
  const seenErr = new Set();
  function guard(where, fn) {
    try { return fn(); }
    catch (e) {
      const key = where + ':' + (e && e.message);
      if (!seenErr.has(key)) { seenErr.add(key); post('jserror', { where, msg: String(e && e.message || e), stack: String(e && e.stack || '').slice(0, 800) }); }
      return undefined;
    }
  }
  window.addEventListener('error', (ev) => post('jserror', { where: 'window', msg: String(ev.message || ''), stack: String((ev.error && ev.error.stack) || '').slice(0, 800) }));

  function post(action, payload) {
    const msg = Object.assign({ action }, payload || {});
    try { window.webkit.messageHandlers.liveTips.postMessage(msg); }
    catch (e) { console.log('[Pacenote to native]', JSON.stringify(msg)); }
  }

  const feed = window.PacenoteFeed ? new window.PacenoteFeed({ setState: (st) => window.LiveTips.setState(st), tr }) : null;

  // ---------- Derivations ----------
  const ACTION_KINDS = ['answer', 'turn', 'finish'];
  function presenting() {
    // 0.8.5: a Presentation call is always in presentation mode (empty state until a deck is attached).
    if (!S.steps.length && !S.call.presType) return false;
    return S.ui.presentForced != null ? S.ui.presentForced : !!(S.call.presenting || S.call.presType);
  }
  function withSlides() { return presenting() && S.steps.length > 0; }
  // The opened agenda: an item row (a click moves it on) and, for a list item (PB-253-D), "k of n" with its points under it.
  // A point has no button: the call marks it covered, a click does not.
  function agendaRowHtml(a, t) {
    const row = `<li class="${esc(a.state)}"><button type="button" data-act="agenda" data-id="${esc(a.id)}" aria-label="${esc((a.full || a.title) + ', ' + (t.agState[a.state] || a.state))}"><span class="st ${esc(a.state)}"></span><span class="tt">${esc(a.full || a.title)}</span>${a.n ? `<span class="kn">${esc(t.agPoints(a.k || 0, a.n))}</span>` : ''}</button></li>`;
    if (!a.n) return row;
    return row + `<li class="pts"><ul>${a.points.map((p) => `<li class="pt ${p.covered ? 'covered' : 'open'}" aria-label="${esc(p.text + ', ' + t.agPointState(p.covered))}"><span class="pm" aria-hidden="true">${p.covered ? '✓' : ''}</span><span class="tt">${esc(p.text)}</span></li>`).join('')}</ul></li>`;
  }
  function finishCard() {
    const left = S.call.minutesLeft;
    if (left == null || left > 5 || left < 0) return null;
    const missing = S.agenda.filter((a) => a.state === 'todo');
    // 2026-11-10 (owner): 17 cut titles in one comma line could not be read in the last minutes. Now: the count,
    // the first three as a short list (no numbering, no "\$", up to the first colon), "+N more" opens the agenda.
    const short = (m) => {
      let x = String(m.full || m.title || '').replace(/\\\$/g, '$').replace(/^\s*\d+[.)]\s*/, '').replace(/\s*(…|\.\.\.)\s*$/, '');
      const c = x.indexOf(':'); if (c > 12) x = x.slice(0, c);
      return x.length > 70 ? x.slice(0, 68).replace(/\s+\S*$/, '') + '…' : x;
    };
    const top = missing.slice(0, 3).map(short), more = missing.length - top.length;
    return {
      id: '__finish', kind: 'finish', at: Date.now() - 60000, state: 'active',
      label: `${left} ${T().kinds.finish}`,
      question: missing.length ? `${T().notRaised} ${missing.length}` : T().allRaised,
      finishItems: top, finishMore: more > 0 ? T().moreItems(more) : '',
      say: S.call.recap ? `${T().recap} ${String(S.call.recap).replace(/\\\$/g, '$')}` : '', source: ''
    };
  }
  // 2026-11-05 (owner): the main card can be hidden when the feed alone is easier to read; kept per Mac.
  const HERO_KEY = 'pacenote.heroOff';
  function heroOffSaved() { try { return localStorage.getItem(HERO_KEY) === '1'; } catch (e) { return false; } }
  function setHeroOff(on) { S.ui.heroOff = !!on; try { if (on) localStorage.setItem(HERO_KEY, '1'); else localStorage.removeItem(HERO_KEY); } catch (e) {} }
  function heroOffNow() { if (S.ui.heroOff == null) S.ui.heroOff = heroOffSaved(); return S.ui.heroOff; }
  function heroHidden() { return heroOffNow(); }
  function visibleCards() {
    const list = S.cards.filter((c) => c.state !== 'hidden').slice();
    const f = finishCard(); if (f) list.push(f);
    return list.sort((a, b) => b.at - a.at);
  }
  // Hero order (spec 3.2): pinned, a fresh answer or your turn (90 s), N min left, the newest action, the newest active.
  function pickHero(list) {
    if (S.ui.heroOverride) { const o = list.find((c) => c.id === S.ui.heroOverride); if (o) return o; }
    if (heroHidden()) return null;   // a click on a row still opens that card big (heroOverride)
    list = list.filter((c) => !c.quiet || c.pinned);   // quiet cards (a commitment said to be done) stay in Earlier
    const pinned = list.find((c) => c.pinned && c.state === 'active'); if (pinned) return pinned;
    // PB-176: HELP NOW's holding line takes the big place at once, as the answer that replaces it will
    const fresh = list.find((c) => c.state === 'active' && (c.kind === 'answer' || c.kind === 'turn' || c.kind === 'hold') && Date.now() - c.at < 90000); if (fresh) return fresh;
    const fin = list.find((c) => c.kind === 'finish'); if (fin) return fin;
    // 2026-11-02 (owner): an answer from 14 minutes ago stayed big over newer tips. Your speech stays until "Said it";
    // an answer stays 3 min; then the newest card for 5 min; older ones all go to the list below.
    const age = (c) => Date.now() - c.at;
    // 2026-11-02 (owner): "Your speech" stayed big for 85 minutes; a speech or your-turn card leaves the big place after 5 min.
    const action = list.find((c) => c.state === 'active' && ACTION_KINDS.includes(c.kind)
      && (c.kind === 'answer' ? age(c) < 180000 : c.kind === 'turn' ? age(c) < 300000 : true));
    if (action) return action;
    const newest = list.find((c) => c.state === 'active');
    return newest && age(newest) < 300000 ? newest : null;
  }
  function rel(at) { const m = Math.floor((Date.now() - at) / 60000); return m < 1 ? T().now : T().ago(m); }

  // ---------- Icons (inline SVG, 1.3-1.5 px stroke) ----------
  const ICON = {
    doc: '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true"><path d="M3 1.5h5l3 3v8H3z"/><path d="M8 1.5v3h3"/></svg>',
    cal: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true" style="color:var(--text-3)"><rect x="2" y="3" width="12" height="11" rx="2"/><path d="M2 6.5h12M5.5 1.5v3M10.5 1.5v3"/></svg>',
    person: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true" style="color:var(--accent)"><circle cx="8" cy="5.5" r="2.5"/><path d="M3 14c.6-2.8 2.6-4.2 5-4.2s4.4 1.4 5 4.2"/></svg>',
    x: '<svg width="14" height="14" viewBox="0 0 14 14" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M3 3l8 8M11 3l-8 8"/></svg>'
  };
  // Redesign block 3: the mark of the empty Listening state: the dot is the recording color and a ring leaves it (the ring is off under Reduce motion)
  const LMARK = '<svg class="mark lm" viewBox="320 206 460 626" aria-hidden="true"><path d="M400 742V404C400 312 466 262 556 262C664 262 724 330 724 412C724 500 662 560 556 560H500" fill="none" stroke="currentColor" stroke-width="92" stroke-linecap="round" stroke-linejoin="round"/><circle class="lm-ping" cx="400" cy="752" r="70" fill="var(--rec)"/><circle cx="400" cy="752" r="70" fill="var(--rec)"/></svg>';
  const MARK = '<svg class="mark" viewBox="320 206 460 626" aria-hidden="true"><path d="M400 742V404C400 312 466 262 556 262C664 262 724 330 724 412C724 500 662 560 556 560H500" fill="none" stroke="currentColor" stroke-width="92" stroke-linecap="round" stroke-linejoin="round"/><circle cx="400" cy="752" r="70" fill="var(--brand)"/></svg>';

  // ---------- Render ----------
  // 0.9.0 (rules/live_prep.yaml): the brief strip under the header, only while a call runs
  function renderBriefBar(t) {
    const bar = $('briefBar');
    if (!bar) return;
    const live = S.call.state === 'live' && !S.call.tipsOff;
    bar.hidden = !live;
    if (!live) return;
    const p = S.call.prep || 'none', info = S.call.prepInfo || {};
    let html;
    if (p === 'running') {
      const pct = Math.round((info.progress || 0) * 100);
      html = `<div class="bb-main"><span class="bb-t">${esc(t.bbRunning)}</span><span class="bb-s">${esc(t.bbRunningSub)}</span>`
        + `<span class="bb-prog"><span style="width:${pct}%"></span></span></div><button class="ghost" type="button" data-act="liveprep-cancel">${esc(t.bbCancel)}</button>`;
    } else if (p === 'failed') {
      // 2026-11-17 (owner): the preparation for this call failed; why, and Try again (never "No brief, Prepare now")
      // kept: Prepare again during the call failed and the earlier brief still serves the call (only the reason, as before)
      html = info.kept
        ? `<div class="bb-main"><span class="bb-t">${esc(info.note || '')}</span></div><button class="ghost" type="button" data-act="liveprep">${esc(t.bbAgain)}</button>`
        : `<div class="bb-main"><span class="bb-t">${esc(t.bbFailed)}</span><span class="bb-s">${esc(info.note || info.stage || '')}</span></div>`
          + `<button class="btn1" type="button" data-act="liveprep">${esc(t.bbRetry)}</button>`;
    } else if (p === 'ready') {
      html = `<div class="bb-main"><span class="bb-t">${esc(t.bbReady(info))}</span><span class="bb-s">${esc(t.bbReadySub)}</span></div>`
        + `<button class="ghost" type="button" data-act="liveprep">${esc(t.bbAgain)}</button>`;
    } else {
      html = `<div class="bb-main"><span class="bb-t">${esc(t.bbNone)}</span></div><button class="btn1" type="button" data-act="liveprep">${esc(t.bbNow)}</button>`;
    }
    if (p !== 'running') html += `<button class="ghost" type="button" data-act="correct-context">${S.lang === 'uk' ? 'Виправити контекст' : 'Correct context'}</button>`;
    if (bar.dataset.html !== html) { bar.innerHTML = html; bar.dataset.html = html; }
  }

  // 0.10.1 (A3, roadmap п.9): "Project: My calls · Change" for a call without a project; the texts come from the app
  function renderProjBar() {
    const bar = $('projBar');
    if (!bar) return;
    const p = S.proj;
    const show = !!(p && p.show && S.call.state === 'live');
    bar.hidden = !show;
    if (!show) return;
    const html = `<span class="pb-t">${esc(p.label || 'Project')}: <b>${esc(p.name || '')}</b></span>`
      + `<button class="lnk" type="button" data-act="project-change">${esc(p.change || 'Change')}</button>`;
    if (bar.dataset.html !== html) { bar.innerHTML = html; bar.dataset.html = html; }
  }

  // PB-114 (SX7): the criteria map, a quiet row of chips (○ open, ◐ partly, ● covered, a dash for skipped) while a
  // Sales call runs, for every method; a click opens the Deal tab. The engine's "deal" item is the only source.
  function renderCritMap(t) {
    const bar = $('critMap');
    if (!bar) return;
    const d = S.deal;
    const show = !!(d && d.criteria.length && S.call.state === 'live');
    bar.hidden = !show;
    if (!show) return;
    const mark = { unknown: '○', partial: '◐', known: '●' };
    const chips = d.criteria.map((c) => {
      const st = c.skip ? 'skip' : c.state;
      return `<span class="cm-chip ${st}" title="${esc(c.name + ': ' + t.deal.mapState[st])}"><span class="cm-m" aria-hidden="true">${c.skip ? '-' : mark[c.state]}</span>${esc(c.name)}</span>`;
    }).join('');
    const label = t.deal.map + ': ' + d.criteria.map((c) => c.name + ' ' + t.deal.mapState[c.skip ? 'skip' : c.state]).join(', ');
    const html = `<button class="cm-row" type="button" data-act="crit-map" title="${esc(t.deal.mapOpen)}" aria-label="${esc(label)}">${chips}</button>`;
    if (bar.dataset.html !== html) { bar.innerHTML = html; bar.dataset.html = html; }
  }

  // 0.10.0 (AI chain, owner 12.11): the limit status icon. S.ai = {level: ok|warn|out, title, head, rows: [{name, jobs,
  // status, usage, state}], recent: [text]}, pushed by the app (AIStatusModel.windowState); every text is localized there.
  const AI_ICON = {
    out: '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M5.2 1.4h5.6l3.8 3.8v5.6l-3.8 3.8H5.2l-3.8-3.8V5.2z" fill="currentColor"/><path d="M8 4.6v4.3" stroke="#fff" stroke-width="1.7" stroke-linecap="round"/><circle cx="8" cy="11.3" r="1" fill="#fff"/></svg>',
    warn: '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M7.1 2.1a1 1 0 0 1 1.8 0l6 11a1 1 0 0 1-.9 1.5H2a1 1 0 0 1-.9-1.5z" fill="currentColor"/><path d="M8 6.2v3.6" stroke="#fff" stroke-width="1.7" stroke-linecap="round"/><circle cx="8" cy="12.1" r="1" fill="#fff"/></svg>',
    ok: '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" aria-hidden="true"><rect x="4" y="4" width="8" height="8" rx="1.6"/><rect x="6.4" y="6.4" width="3.2" height="3.2" rx=".5"/><path d="M6 1.8V4M10 1.8V4M6 12v2.2M10 12v2.2M1.8 6H4M1.8 10H4M12 6h2.2M12 10h2.2"/></svg>'
  };
  function renderAI() {
    const el = $('aiSt'), a = S.ai;
    if (!el) return;
    if (!a || !a.level) { el.hidden = true; el.innerHTML = ''; el.dataset.html = ''; return; }
    el.hidden = false;
    const lv = AI_ICON[a.level] ? a.level : 'ok';
    el.className = 'aist ' + lv + (S.ui.aiOpen ? ' open' : '');
    const rows = (a.rows || []).map((r) => {
      const cls = ['limit', 'out', 'capped'].includes(r.state) ? ' bad' : r.state === 'near' ? ' near' : '';
      return `<div class="r${cls}"><div class="n"><span>${esc(r.name)}</span><span class="s">${esc(r.status)}</span></div><div class="j">${esc(r.jobs)}</div><div class="u">${esc(r.usage)}</div></div>`;
    }).join('');
    const sw = (a.recent || []).length ? `<div class="sw">${(a.recent || []).map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : '';
    const html = `<button class="aibtn" type="button" data-act="ai-toggle" title="${esc(a.title || '')}" aria-label="${esc(a.title || '')}" aria-expanded="${S.ui.aiOpen ? 'true' : 'false'}">${AI_ICON[lv]}</button>`
      + `<div class="aipop" role="dialog" aria-label="${esc(a.head || a.title || '')}"><div class="h">${esc(a.title || '')}</div>${rows}${sw}</div>`;
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  }

  // 0.9.5: the call recording. Off: one button (a menu: sound, or sound and screen). On: the time, Pause, Stop.
  function mmss(sec) { sec = Math.max(0, sec | 0); const h = (sec / 3600) | 0, m = ((sec % 3600) / 60) | 0, x = sec % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0'); }
  function renderRec(t, hide) {
    const el = $('recCtl'), r = S.rec || {}, tr2 = t.rec || STR.en.rec;
    el.hidden = hide;
    if (hide) { S.ui.recMenu = false; el.innerHTML = ''; el.dataset.html = ''; return; }
    const on = r.state === 'recording' || r.state === 'paused';
    el.classList.toggle('paused', r.state === 'paused');
    let html;
    if (WIN) {
      // PB-405: in the head the recording is only a state (its own mark and words); Start, Pause, Stop, the window or screen
      // and the settings are in the three dots (menuItems), so the head keeps four controls.
      const p = r.state === 'paused', video = r.kind === 'video';
      const label = video ? (p ? tr2.screenPaused : tr2.screenOn) : (p ? tr2.soundPaused : tr2.soundOn);
      const mark = video
        ? '<svg class="recmark" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><rect x="1.8" y="2.8" width="12.4" height="8.4" rx="1.4"/><path d="M5.5 13.6h5"/><circle cx="8" cy="7" r="1.5" fill="currentColor" stroke="none"/></svg>'
        : '<svg class="recmark" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M3 6.5v3M6 4.5v7M9 3v10M12 5.5v5"/></svg>';
      html = on ? `<span class="pill" title="${esc(r.source ? label + ': ' + r.source : label)}">${mark}<span class="lbl">${esc(label)}</span><span>${mmss(r.elapsed)}</span></span>` : '';
      el.hidden = !on;
      if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
      return;
    }
    if (on) {
      const p = r.state === 'paused';
      html = `<button class="pill" type="button" data-act="rec-menu" title="${esc(r.source ? tr2.menu + ': ' + r.source : tr2.menu)}" aria-haspopup="menu"><span class="dot"></span><span class="lbl">${esc(p ? tr2.paused : tr2.rec)}</span><span>${mmss(r.elapsed)}</span></button>`
        + `<button class="icon-btn tool" type="button" data-act="${p ? 'rec-resume' : 'rec-pause'}" title="${esc(p ? tr2.resume : tr2.pause)}" aria-label="${esc(p ? tr2.resume : tr2.pause)}">${p ? PLAY : PAUSE}</button>`
        + `<button class="icon-btn tool" type="button" data-act="rec-stop" title="${esc(tr2.stop)}" aria-label="${esc(tr2.stop)}">${STOP}</button>`;
    } else {
      const busy = r.state === 'choosing' || r.state === 'starting';
      const tip = busy ? (r.state === 'choosing' ? tr2.choosing : tr2.starting) : tr2.start;
      html = `<button class="icon-btn tool recstart" type="button" data-act="rec-menu" title="${esc(tip)}" aria-label="${esc(tip)}" aria-haspopup="menu"${busy ? ' disabled' : ''}><span class="ring"><i></i></span></button>`;
    }
    if (S.ui.recMenu) {
      html += '<div class="recmenu" role="menu">';
      if (on) {
        if (r.kind === 'video') html += `<button type="button" role="menuitem" data-act="rec-source">${esc(tr2.source)}</button>`;
        html += `<button type="button" role="menuitem" data-act="rec-stop">${esc(tr2.stop)}</button>`;
      } else {
        html += `<button type="button" role="menuitem" data-act="rec-start" data-kind="video">${esc(tr2.screen)}</button>`
          + `<button type="button" role="menuitem" data-act="rec-start" data-kind="audio">${esc(tr2.sound)}</button>`;
      }
      html += `<button type="button" role="menuitem" data-act="rec-settings">${esc(tr2.settings)}</button><div class="sub">${esc(tr2.hint)}</div></div>`;
    }
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  }

  // 2026-11-10 (owner): text in the window can be selected and copied (to paste into the ask field and comment).
  // A drag that selects text is not a click on the card, and a new tip waits (up to 20 s) instead of redrawing
  // the window under the selection.
  function selectingText() {
    const s = window.getSelection();
    if (!s || s.isCollapsed || !String(s).trim()) return false;
    const n = s.anchorNode && (s.anchorNode.nodeType === 1 ? s.anchorNode : s.anchorNode.parentNode);
    return !!(n && !n.closest('input,textarea,[contenteditable="true"]'));
  }
  let renderHeldSince = 0, renderTimer = null;
  function render() {
    if (selectingText() && (!renderHeldSince || Date.now() - renderHeldSince < 20000)) {
      if (!renderHeldSince) renderHeldSince = Date.now();
      clearTimeout(renderTimer); renderTimer = setTimeout(render, 800);
      return;
    }
    renderHeldSince = 0; clearTimeout(renderTimer); renderTimer = null;
    renderNow();
  }
  function renderNow() {
    const t = T();
    document.documentElement.lang = S.lang;
    // Redesign block 1: the style (data-style) and the mode (data-theme). Classic is the :root of tokens.css (no attribute);
    // Roadbook and Broadsheet have a block per mode, so the mode must be explicit: 'auto' follows the Mac here.
    const doc = document.documentElement, dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    if (S.style === 'classic') doc.removeAttribute('data-style'); else doc.setAttribute('data-style', S.style);
    if (S.theme === 'auto' && S.style === 'classic') doc.removeAttribute('data-theme');
    else doc.setAttribute('data-theme', S.theme === 'auto' ? (dark ? 'dark' : 'light') : S.theme);
    const app = $('app');
    // Theme pass stage 4 (2026-11-19): the compact card (Settings > Calls > Live tips during a call). The window's parts stay
    // in the page (Expand moves this same page into the window) but are not drawn while the card shows.
    document.body.classList.toggle('card', S.view === 'card');
    if (S.view === 'card') { guard('card', renderCard); return; }
    guard('day', dayLayout);   // Daybook: one view at a time under a coloured head
    // 0.10.0 (Meeting Sheet, phase 7): a stand-up opens in the small window once (my update, today, whom to ask);
    // the PM's own switch back to the full window wins for the rest of the call.
    // 2026-11-12 (owner, live stand-up): no automatic switch to the small window for a stand-up: the compact window
    // hides the transcript and On me. The stand-up card shows in the normal window.
    // 2026-11-12 (owner): compact mode is gone (no use at all); the window is always the full one.

    // header: dot, timer, status (or the one problem that matters), On me, menu
    const isReady = S.call.state === 'ready', ended = S.call.state === 'ended';
    // Redesign block 3: the header states (Pacenote redesign handoff, section 3). Listening: dot with a ring, bars, the word in the
    // recording color. Paused: hollow dot, the word on a plate, no ring, no bars. Mic off: the ring stays, no bars. Presenting: the word
    // in ink2. Not recording, Ready, Call ended: no ring and no bars.
    const idle = isReady || ended, pausedNow = !!S.call.paused && !ended, micOffNow = !!S.call.micOff, live = !idle && !pausedNow;
    $('rec').classList.toggle('paused', pausedNow);
    $('rec').classList.toggle('ready', idle);
    $('rec').classList.toggle('ring', live);
    $('lvl').classList.toggle('on', live && !micOffNow);
    $('lvl').setAttribute('aria-label', t.soundLevel || STR.en.soundLevel);
    $('timer').style.display = isReady || !S.call.startedAt ? 'none' : '';
    const al = S.call.alert;
    const st = $('status');
    st.textContent = al ? al.text : isReady ? t.readyStatus : ended ? t.ended : S.call.paused ? t.paused : (S.call.micOff ? t.muted : t.listening);
    st.classList.toggle('warn', !!(al && al.level === 'warn'));
    const stKind = al || idle ? '' : pausedNow ? 'st-paused' : micOffNow ? 'st-mic' : presenting() ? 'st-pres' : 'st-live';
    ['st-live', 'st-paused', 'st-mic', 'st-pres'].forEach((k) => st.classList.toggle(k, k === stKind));
    st.classList.toggle('st-ending', !!S.call.ending && !ended);   // 0.27.2: the spinner next to "Ending the call…"
    guard('ai', () => renderAI());
    const openOnMe = openOnMeCount();
    $('onmeLbl').textContent = t.onMe; $('onmeN').textContent = openOnMe;
    $('onmeBtn').hidden = openOnMe === 0;
    firstCallHint();
    renderBriefBar(t);
    renderProjBar();
    guard('critmap', () => renderCritMap(t));
    // 0.8.7 (H4): "BANT 2/4" in the header for methods with a chip; a click opens the Deal tab
    const dealChip = S.deal && S.deal.chip ? `${S.deal.name} ${S.deal.known}/${S.deal.total}` : '';
    $('dealBtn').hidden = !dealChip; $('dealBtn').textContent = dealChip;
    $('onmeBtn').setAttribute('aria-label', t.onMe + ': ' + openOnMe);   // below 460 px only the count is visible
    $('moreBtn').setAttribute('aria-label', t.more);
    if (WIN) { const hb = $('homeBtn'); hb.title = t.day.home; hb.setAttribute('aria-label', t.day.home); }   // PB-405: index.html carries the Mac's "(⌘0)"
    // PB-49: the Transcript button is always there (no count or call state hides it); pressed while the transcript is showing
    const trb = $('trBtn'), trOn = transcriptShown();
    if (!trb.firstChild) trb.innerHTML = TR_ICON(16);
    trb.classList.toggle('on', trOn);
    trb.setAttribute('aria-expanded', String(trOn));
    trb.setAttribute('aria-label', t.trAria);
    trb.title = (trOn ? t.trHide : t.trShow) + (S.keys && S.keys.transcript ? ' (' + S.keys.transcript + ')' : '');
    // 0.8 (owner): the microphone switch is back in the top bar (a cafe: the meeting is muted, the transcript too).
    // 0.8 (owner): three tools, each with its shortcut in the tooltip, aria-label and aria-pressed.
    const key = (k) => (S.keys && S.keys[k] ? ' (' + S.keys[k] + ')' : '');
    $('micBtn').parentElement.hidden = isReady || ended;
    const mb = $('micBtn'), off = !!S.call.micOff;
    mb.classList.toggle('off', off);
    mb.setAttribute('aria-pressed', String(off));
    mb.title = (off ? t.menu.unmute : t.menu.mute) + key('mute');
    mb.setAttribute('aria-label', t.ariaMic);   // stable name; the state is aria-pressed
    mb.innerHTML = off ? MIC_OFF : MIC_ON;
    const pb = $('pauseBtn'), paused = !!S.call.paused;
    pb.classList.toggle('resume', paused);
    pb.setAttribute('aria-pressed', String(paused));
    pb.title = (paused ? t.menu.resume : t.menu.pause) + key('pause');
    pb.setAttribute('aria-label', paused ? t.menu.resume : t.ariaPause);   // the name keeps the visible "Resume"
    pb.innerHTML = paused ? PLAY + `<span>${esc(t.resumeShort)}</span>` : PAUSE;
    $('timer').classList.toggle('paused', paused);
    const bb = $('bulbBtn'), pro = proactiveOn();
    bb.classList.toggle('on', pro);
    bb.setAttribute('aria-pressed', String(pro));
    bb.title = (pro ? t.proactiveOn : t.proactiveOff) + key('proactive');
    bb.setAttribute('aria-label', t.ariaProactive);
    bb.innerHTML = BULB;
    guard('rec', () => renderRec(t, isReady || ended));

    // agenda
    const ag = $('agenda');
    // 0.10.0 (Meeting Sheet, phase 7): the sheet's questions are a checklist here too (with or without an agenda)
    const qs = S.questions || [];
    ag.hidden = (!S.agenda.length && !S.agendaCanUndo && !qs.length) || withSlides() || isReady;
    const qHtml = qs.length ? `<li class="hint qhead">${esc(t.questionsHead)}</li>` + qs.map((q) => `<li class="q ${esc(q.state)}"><button type="button" data-act="sheetq" data-id="${esc(q.id)}" aria-label="${esc(q.title + ', ' + (t.qState[q.state] || q.state))}"><span class="st ${q.state === 'asked' ? 'done' : 'todo'}"></span><span class="tt">${esc(q.title)}</span></button></li>`).join('') : '';
    if (!S.agenda.length && !S.agendaCanUndo && qs.length) {
      $('segs').innerHTML = qs.map((q) => `<button type="button" class="seg ${q.state === 'asked' ? 'done' : 'todo'}" data-act="sheetq" data-id="${esc(q.id)}" title="${esc(q.title)}" aria-label="${esc(q.title)}"></button>`).join('');
      const askedN = qs.filter((q) => q.state === 'asked').length;
      $('agendaNow').textContent = t.questionsCap(askedN, qs.length);
      const left = qs.filter((q) => q.state !== 'asked');
      $('agendaMissing').textContent = left.length ? `${left[0].title}${left.length > 1 ? ` +${left.length - 1}` : ''}` : '';
      const cap = $('agendaCap'), list = $('agendaList'), open = !!S.ui.agendaOpen;
      cap.setAttribute('aria-expanded', String(open));
      list.hidden = !open;
      if (open && list.dataset.html !== qHtml) { const top = list.scrollTop; list.innerHTML = qHtml; list.dataset.html = qHtml; list.scrollTop = top; }
    }
    if (S.agenda.length || S.agendaCanUndo) {
      $('segs').innerHTML = S.agenda.map((a) => `<button type="button" class="seg ${a.state}" data-act="agenda" data-id="${esc(a.id)}" title="${esc(a.full || a.title)}" aria-label="${esc(a.full || a.title)}"></button>`).join('');
      const now = S.agenda.find((a) => a.state === 'now');
      const doneN = S.agenda.filter((a) => a.state !== 'todo').length;
      const pos = now ? S.agenda.indexOf(now) + 1 : Math.min(S.agenda.length, Math.max(doneN, 1));
      $('agendaNow').innerHTML = `${esc(t.agenda(pos, S.agenda.length))}${now ? ` · <b>${esc(now.title)}</b>${now.n ? ` (${esc(t.agPoints(now.k || 0, now.n))})` : ''}` : ''}`;
      const missing = S.agenda.filter((a) => a.state === 'todo').map((a) => a.title);
      $('agendaMissing').textContent = missing.length ? `${t.notRaised} ${missing[0]}${missing.length > 1 ? ` +${missing.length - 1}` : ''}` : '';
      // 0.8.6 (owner): the line opens the whole agenda, each item with its state; a click moves it on
      const cap = $('agendaCap'), list = $('agendaList'), open = !!S.ui.agendaOpen;
      cap.setAttribute('aria-expanded', String(open));
      cap.title = open ? t.agendaClose : t.agendaOpen;
      list.hidden = !open;
      if (open) {
        // 2026-11-02 (owner): the opened agenda shows each item in full (13 interview questions were cut to "…")
        const html = S.agenda.map((a) => agendaRowHtml(a, t)).join('')
          + `<li class="hint">${esc(t.agendaHint)} ${['todo', 'now', 'done', 'skip'].map((s, i) => `<span class="lg"><span class="st ${s}"></span>${esc(t.agendaLegend[i])}</span>`).join(' → ')}</li>` + (S.agendaCanUndo ? `<li><button type="button" data-act="agenda-undo">${S.lang === 'uk' ? 'Повернути попередню агенду' : 'Restore previous agenda'}</button></li>` : '') + qHtml;
        // 2026-11-03 (owner): the list was rebuilt every second and jumped back to the top while scrolling
        if (list.dataset.html !== html) { const top = list.scrollTop; list.innerHTML = html; list.dataset.html = html; list.scrollTop = top; }
      }
    }

    // Pacenote 0.8: after the call, the call page and the follow-up email draft (nothing is sent).
    const af = $('after');
    af.hidden = !ended;
    app.classList.toggle('afterview', ended && !!S.after);
    if (ended && S.after) renderAfter(af);
    else if (ended) { af.className = 'after'; af.innerHTML = `<span class="meta">${esc(t.afterCall)}</span>
      <button class="btn1" type="button" data-act="after" data-item="followup">${esc(t.followup)}</button>
      <button class="ghost" type="button" data-act="after" data-item="callpage">${esc(t.callPage)}</button>`; }

    // PB-49: the call-language chip and its menu (the S5 tips-language switch lives in that menu, for a mixed call)
    renderLangSwitch();

    // 0.8.5 (P8): a recording problem replaces the tips area: red strip, the state, the levels, one action.
    const sysOn = !!(S.sys && !ended);
    app.classList.toggle('sysview', sysOn);
    renderSys(sysOn);
    renderMeetEnd(!!(S.meetEnd && !ended));   // 2026-11-10 (owner): the meeting app let go of the microphone
    renderLangOffer(ended ? null : langOfferNow());   // PB-267: another language dominates the speech
    renderNotice();                           // 0.26.0: the app's notices instead of a modal alert
    renderAsk();                              // 0.26.0 (block 2): End the call? and the other questions, inline

    // 2026-11-02 (owner, live call): an error in one part stopped render() before the side pane, so the tabs
    // did not switch and the transcript stayed empty. Each part now fails on its own and is reported to the app.
    const stream = $('stream'), streamTop = stream ? stream.scrollTop : 0;   // 2026-11-02: never jump back to the top
    const list = guard('cards', visibleCards) || [];
    const hero = guard('pickHero', () => pickHero(list));   // 0.9.7: tips below the slide as on any call
    guard('presentation', renderPresentation);
    guard('reportPresenting', reportPresenting);
    const showEmpty = guard('empty', () => renderEmpty(list));
    guard('hero', () => renderHero(showEmpty ? null : hero));
    guard('earlier', () => renderEarlier(showEmpty ? [] : list.filter((c) => !hero || c.id !== hero.id)));
    if (stream && stream.scrollTop !== streamTop) stream.scrollTop = streamTop;

    // next call, only within 10 minutes
    const nx = $('next');
    if (S.next && S.next.startsInMin != null && S.next.startsInMin <= 10) {
      nx.hidden = false;
      const state = S.next.prepared ? esc(t.ready) : S.next.preparing ? esc(t.preparing) : `<span class="warn">${esc(t.notPrepared)}</span>`;
      nx.innerHTML = `${ICON.cal}<span class="t">${esc(t.next(S.next.title, S.next.startsInMin))} · ${state}</span>` +
        (S.next.preparing ? '' : `<button class="link" type="button" data-act="${S.next.prepared ? 'open-next' : 'prepare-next'}">${esc(S.next.prepared ? t.open : t.prepare)}</button>`);
    } else nx.hidden = true;

    $('askLbl').textContent = t.ask; $('askInput').placeholder = t.ask;
    $('helpLbl').textContent = t.help; $('helpKey').textContent = S.keys.help;
    const eb = $('endBtn'), endingNow = !!S.call.ending && !ended;
    eb.hidden = ended; eb.disabled = endingNow; eb.classList.toggle('busy', endingNow);
    if (endingNow) eb.setAttribute('aria-busy', 'true'); else eb.removeAttribute('aria-busy');
    const ebHTML = endingNow ? SPIN + `<span>${esc(t.endingBtn || t.ending)}</span>` : esc(t.endCall);
    if (eb.dataset.html !== ebHTML) { eb.innerHTML = ebHTML; eb.dataset.html = ebHTML; }
    eb.title = endingNow ? t.ending : t.endCallTip;

    $('app').classList.toggle('pane-off', !!S.ui.paneOff && !isDay());
    if (!(isDay() && S.ui.dayTwo && S.ui.dayHide)) guard('pane', () => renderPane($('pane'), S.ui.paneTab, false));   // PB-376: a hidden right side is not drawn
    // A sheet opened in a narrow window becomes the side pane when the window gets wide (no double tabs).
    if (S.ui.sheet && isWide()) { S.ui.paneTab = S.ui.sheet; S.ui.sheet = null; }
    if (S.ui.sheet) { $('sheet').hidden = false; guard('sheet', () => renderPane($('sheet'), S.ui.sheet, true)); } else $('sheet').hidden = true;
    guard('dayTabs', () => dayTabs(hero));
    renderMenu();
    tick();
  }

  // 2026-11-05 (owner): the recording is prepared before listening starts: Off / Sound / Sound and screen, and for the
  // screen what exactly will be recorded (a small picture, the app and the window) with Change.
  function armCard(t) {
    const tr2 = t.rec || STR.en.rec, a = (S.rec && S.rec.arm) || { kind: 'off' }, k = a.kind || 'off';
    const seg = [['off', tr2.armOff], ['audio', tr2.armSound], ['video', tr2.armScreen]]
      .map(([v, l]) => `<button type="button" class="${k === v ? 'on' : ''}" data-act="rec-arm" data-kind="${v}" aria-pressed="${k === v}">${esc(l)}</button>`).join('');
    let src = '';
    if (k === 'video') {
      src = a.app
        ? `<div class="armsrc">${a.thumb ? `<img src="${a.thumb}" alt="">` : '<span class="ph"></span>'}<span class="x"><b>${esc(a.app)}</b><span>${esc([a.title, a.size].filter(Boolean).join(' · '))}</span></span><button type="button" class="lnk" data-act="rec-arm-pick">${esc(tr2.armChange)}</button></div>`
        : `<div class="armsrc"><span class="ph"></span><span class="x"><b>${esc(tr2.armChoose)}</b></span><button type="button" class="lnk" data-act="rec-arm-pick">${esc(tr2.armChange)}</button></div>`;
    }
    const note = k === 'video' ? tr2.armStarts : k === 'audio' ? tr2.armSoundNote : '';
    return `<div class="armcard"><div class="armtop"><span class="rdot${k === 'off' ? ' off' : ''}"><i></i></span>${esc(tr2.armTitle)}</div>
      <div class="armseg" role="group">${seg}</div>${src}${note ? `<div class="armsub">${esc(note)}</div>` : ''}</div>`;
  }

  // Returns true when an empty state is shown instead of cards.
  function renderEmpty(list) {
    const el = $('empty'), t = T();
    const isReady = S.call.state === 'ready';
    const nothing = !presenting() && !list.some((c) => c.state !== 'hidden');
    if (!isReady && !nothing) { el.hidden = true; return false; }
    el.hidden = false;
    if (isReady) {
      // PB-268: what the window waits for; after 30 s of the PM's own speech in standby, the question to start
      el.innerHTML = `${MARK}<div class="t1">${esc(S.call.meSpeaking ? t.meAsk : t.readyTitle)}</div><div class="t2">${esc(t.readySub)}</div>${S.call.briefLine ? `<div class="t2">${esc(S.call.briefLine)}</div>` : ''}
        <div class="ctl"><button class="btn1" type="button" data-act="start">${esc(t.startListening)}</button>${S.brief ? `<button class="btn2" type="button" data-act="open-brief">${esc(t.openBrief)}</button>` : ''}</div>
        ${armCard(t)}
        <div class="foot">${esc(t.onDevice)}</div>`;
    } else {
      const off = S.call.tipsOff && S.call.state !== 'ended';     // 0.8.5: Tips off or a Transcript call
      el.innerHTML = `<div class="lmark">${S.call.state === 'ended' ? `<span class="pl">${MARK}</span>` : `<span class="pl">${LMARK}</span><span class="lvl big pn-lv on" role="img" aria-label="${esc(t.soundLevel)}"><i></i><i></i><i></i><i></i><i></i></span>`}</div><div class="t1">${esc(S.call.state === 'ended' ? t.ended : off ? t.tipsOffTitle : t.listeningTitle)}</div>` +
        (S.call.state === 'ended' ? '' : `<div class="t2">${esc(off ? t.tipsOffSub : t.listeningSub(S.keys.help))}</div>`);
    }
    return true;
  }

  // Theme pass stage 4 (prototype "During the call", Compact, 2026-11-19): the card under the camera. One tip at a time:
  // the question line, the key line, the detail, the source with its kind; a pager when there are more. A tip that arrives
  // while the PM reads an older one does not take the card over: "new" and Latest tip instead (feed.js cardPage).
  // 0.27.2 (owner 23.11): after End call the window says it is working: a spinner in the Pacenote look (a turning square in
  // Roadbook and Broadsheet, a ring otherwise) on the button and next to the status (tips.css .pn-spin, .st-ending)
  const SPIN = '<span class="pn-spin" aria-hidden="true"></span>';
  const EXPAND = '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8.5 1.5h4v4M12.5 1.5 8 6M5.5 12.5h-4v-4M1.5 12.5 6 8"/></svg>';
  const hhmm = (at) => { const d = new Date(at); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  // PB-430: the button that opens Settings > AI (the Settings window on its AI tab).
  function noAIButton(cls) { return `<button class="${cls}" type="button" data-act="menu" data-item="ai-settings">${esc(T().noAI.open)}</button>`; }

  function renderCard() {
    const el = $('tcard'); if (!el) return;
    const t = T(), c2 = t.card || STR.en.card;
    const ended = S.call.state === 'ended', isReady = S.call.state === 'ready', idle = isReady || ended;
    const paused = !!S.call.paused && !ended, micOff = !!S.call.micOff, al = S.call.alert;
    const recCls = idle ? 'idle' : paused ? 'paused' : 'live';
    const recLbl = isReady ? t.readyStatus : ended ? t.ended : paused ? t.paused : micOff ? t.muted : c2.rec;
    const key = (k) => (S.keys && S.keys[k] ? ' (' + S.keys[k] + ')' : '');
    const pager = window.PacenoteCardPage;
    // PB-120: the card under the pointer, or shown less than 6 s ago, stays; a newer tip waits (feed.js cardPage)
    const sh = S.ui.cardShown || {}, nowMs = Date.now();
    const pg = pager ? pager(visibleCards(), { pin: S.ui.cardPin, seen: S.ui.cardSeen, shown: sh.id, shownAt: sh.at, hover: el.matches(':hover') }, nowMs) : { card: null, total: 0 };
    S.ui.cardHeld = !!pg.held;
    if (pg.card && pg.card.id !== sh.id) S.ui.cardShown = { id: pg.card.id, at: nowMs };
    clearTimeout(S.ui.cardHoldTimer);
    if (pg.wakeIn != null) S.ui.cardHoldTimer = setTimeout(render, pg.wakeIn + 20);   // once, at the 6 s mark; after it only mouseleave
    if (S.ui.cardPin && (!pg.card || pg.card.id !== S.ui.cardPin)) { S.ui.cardPin = null; S.ui.cardSeen = null; }   // that tip was hidden
    S.ui.cardPage = pg;
    // 0.26.0 (E): End call is on the card in Ready too (a standby call can be ended before it starts)
    const bar = `<div class="tc-bar">
      <span class="tc-rec ${recCls}"><span class="dot" aria-hidden="true"></span><span>${esc(recLbl)}</span></span>
      <span class="tc-time" id="cTimer"${isReady || !S.call.startedAt ? ' hidden' : ''}></span>
      <span class="spacer"></span>
      ${idle ? '' : `<button class="tc-b${micOff ? ' on' : ''}" type="button" data-act="card-mute" aria-pressed="${micOff}" aria-label="${esc(t.ariaMic)}" title="${esc((micOff ? t.menu.unmute : t.menu.mute) + key('mute'))}">${micOff ? MIC_OFF : MIC_ON}</button>
      <button class="tc-b${paused ? ' on' : ''}" type="button" data-act="card-pause" aria-pressed="${paused}" aria-label="${esc(paused ? t.menu.resume : t.ariaPause)}" title="${esc((paused ? t.menu.resume : t.menu.pause) + key('pause'))}">${paused ? PLAY : PAUSE}</button>
      <button class="tc-b tc-help" type="button" data-act="card-help" title="${esc(c2.help + key('help'))}">${esc(c2.help)}</button>`}
      <button class="tc-b" type="button" data-act="card-transcript" aria-label="${esc(t.trAria)}" title="${esc(t.trShow + key('transcript'))}">${TR_ICON(14)}</button>
      <button class="tc-b" type="button" data-act="card-expand" aria-label="${esc(c2.expand)}" title="${esc(c2.expand)}">${EXPAND}</button>
      ${ended ? '' : S.call.ending ? `<span class="tc-end busy" aria-busy="true">${SPIN}${esc(t.endingBtn || t.ending)}</span>` : `<button class="tc-end" type="button" data-act="end-call" title="${esc(t.endCallTip)}">${esc(t.endCall)}</button>`}
    </div>`;
    let note = '';
    // 0.25 (review): the meeting-ended countdown shows on the card too, or the call would stop with no way to keep it
    const me = T().meetEnd;
    if (S.ask) note = askCard(S.ask);         // 0.26.0 (block 2): the PM's own click comes first
    else if (S.meetEnd && !ended) note = `<div class="tc-alert warn" role="alert"><span>${esc(me.q({ n: S.meetEnd.left }))}</span><button class="tc-link" type="button" data-act="meetend-keep">${esc(me.keep)}</button><button class="tc-link" type="button" data-act="meetend-stop">${esc(me.stop)}</button></div>`;
    else if (!ended && langOfferNow()) note = langOfferCard(langOfferNow());   // PB-267
    else if (S.sys && !ended) note = `<div class="tc-alert warn" role="status"><span>${esc(c2.problem)}</span><button class="tc-link" type="button" data-act="card-expand">${esc(c2.open)}</button></div>`;
    else if (S.notice) note = noticeCard(S.notice);   // 0.26.0: the app's notice (Notion, recording, Drive...), also after the call
    else if (langLineNow(langShown())) note = `<div class="tc-alert tc-lang" role="status"><span class="tc-ntext">${langLineText(langShown().langs)}</span>${langLineBtns('tc-link', 'tc-x')}</div>`;
    else if (al && al.text) note = `<div class="tc-alert${al.level === 'warn' ? ' warn' : ''}" role="status">${esc(al.text)}</div>`;
    const c = pg.card;
    let body;
    if (c) {
      const kl = c.key != null && !c.commit;
      const keyText = kl ? c.key : c.say, qText = c.commit ? t.doneQ : kl ? c.qline : c.question;
      const detail = c.kind === 'hold' ? t.holdWait : c.why && !c.commit ? c.why : kl ? c.line : '';   // PB-176: never reads as the answer
      const qLine = qText || c.meta || (c.who ? t.asked(c.who) : '');
      const len = String(keyText || '').length;
      body = `<div class="tc-tip${len > 150 ? ' xlong' : len > 90 ? ' long' : ''}" aria-live="polite">
        ${qLine ? `<div class="tc-q">${esc(qLine)}</div>` : ''}
        ${keyText ? `<div class="tc-key">${esc(c.noAI ? t.noAI.text : keyText)}</div>` : ''}
        ${c.noAI ? noAIButton('tc-link') : ''}
        ${detail ? `<div class="tc-detail">${esc(detail)}</div>` : ''}
        <div class="tc-src"><span class="tc-chip">${esc(kindLabel(c))}</span>${c.updated ? `<span class="upd" title="${esc(t.cardUpdatedTip)}">${esc(t.cardUpdated)}</span>` : ''}${c.source ? `<span>${esc(t.from)} <b>${esc(c.source)}</b></span>` : ''}</div>
      </div>`;
      if (pg.total > 1) body += `<div class="tc-pager">
        ${pg.prevId ? `<button class="tc-b" type="button" data-act="card-prev">${esc(c2.prev)}</button>` : ''}
        ${pg.latest ? '' : `<button class="tc-b" type="button" data-act="card-latest">${esc(c2.latest)}</button>`}
        <span class="tc-of">${esc(c2.of({ i: pg.index, n: pg.total }))}${pg.fresh ? ` · <b>${esc(c2.fresh)}</b>` : ''}</span>
        <span class="spacer"></span><span class="tc-at">${esc(hhmm(c.at))}</span></div>`;
    } else if (isReady) {
      body = `<div class="tc-empty"><b>${esc(S.call.meSpeaking ? t.meAsk : t.readyTitle)}</b><span>${esc(t.readySub)}</span><button class="tc-b tc-help" type="button" data-act="start">${esc(t.startListening)}</button></div>`;
    } else {
      const off = S.call.tipsOff && !ended;
      body = `<div class="tc-empty"><b>${esc(ended ? t.ended : off ? t.tipsOffTitle : t.listeningTitle)}</b>${ended ? '' : `<span>${esc(off ? t.tipsOffSub : t.listeningSub(S.keys.help))}</span>`}</div>`;
    }
    // ask threads (07.12): a one-line field under the tip makes a thread; the answer is read in the Questions tab
    let askRow = '';
    if (!ended) {
      const asked = S.ui.cardAsked;
      askRow = asked
        ? `<div class="tc-asked" role="status"><span>${esc(c2.asked)}</span><button class="tc-link" type="button" data-act="card-open-thread" data-thread="${esc(asked.id)}">${esc(c2.askedOpen)}</button><button class="tc-link tc-cancel" type="button" data-act="card-ask-again">${esc(c2.askedAgain)}</button></div>`
        : `<form id="cardAsk" class="tc-askform"><input id="cardAskInput" type="text" autocomplete="off" placeholder="${esc(c2.askPh)}" aria-label="${esc(c2.askPh)}"><button class="tc-b" type="submit">${esc(c2.askBtn)}</button></form>`;
    }
    const was = el.dataset.id || '', shown = el.dataset.shown === '1';
    // a redraw must not eat a half-typed question: keep its text, focus and caret
    const oldIn = el.querySelector('#cardAskInput');
    const keep = oldIn ? { v: oldIn.value, focus: document.activeElement === oldIn, s: oldIn.selectionStart, e: oldIn.selectionEnd } : null;
    el.innerHTML = '<div class="tc-grip" aria-hidden="true"></div>' + bar + note + body + askRow;
    const newIn = el.querySelector('#cardAskInput');
    if (keep && newIn) {
      newIn.value = keep.v;
      if (keep.focus) { newIn.focus(); try { newIn.setSelectionRange(keep.s, keep.e); } catch (x) {} }
    }
    el.dataset.id = c ? c.id : ''; el.dataset.shown = '1';
    // the slide-in only for a tip that just arrived (not on the first draw, not when paging back)
    if (c && shown && was !== c.id && c.id === pg.latestId) { const tip = el.querySelector('.tc-tip'); if (tip) tip.classList.add('in'); }
    tick();
  }

  function kindLabel(c) {
    if (c.kind === 'finish') return c.label;
    if (c.commit && !c.commit.mine) return T().onThemKind;   // 2026-11-02: was a second key 'onThem' that replaced the On me function
    if (c.state === 'done' && (c.kind === 'answer' || c.kind === 'turn')) return T().kinds.answered;
    return T().kinds[c.kind] || T().kinds.neutral;
  }

  // 0.8.5 (owner): a speech point with its full text is a toggle; it stays open across renders.
  function itemsHtml(c) {
    const f = c.fulls || [];
    if (!f.some(Boolean)) return `<ul class="items">${c.items.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`;
    return `<ul class="items pts" data-card="${esc(c.id)}">${c.items.map((x, i) => f[i]
      ? `<li><details data-pt="${esc(c.id + ':' + i)}"${S.ui.openPts[c.id + ':' + i] ? ' open' : ''}><summary>${esc(x)}</summary><p>${esc(f[i])}</p></details></li>`
      : /^\d/.test(x) || x.split(/\s+/).length > 3 ? `<li class="pt">${esc(x)}</li>` : `<li class="grp">${esc(x)}</li>`).join('')}</ul>`;
  }
  // 0.9.4 (owner, rules/learning.yaml > tip_rating): a green check (useful), an amber wave (fine but off the point), a red cross (not useful). After 〰️ or ❌
  // reason chips and a short comment; every click is sent (the last one for a tip wins) and logged for learning.
  // Own icons, one stroke width (owner 2026-11-05: the emoji had a thin cross and a thin wave next to a bold check).
  const RATE_ICON = { used: '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.5l3.2 3.2L13 4.8"/></svg>', partly: '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 9c1.4-2.2 2.8-2.2 4.2 0s2.8 2.2 4.2 0 2.1-2.2 2.6-1.2"/></svg>', not_useful: '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>' };
  const RATE = [['used', RATE_ICON.used, 'rateUsed'], ['partly', RATE_ICON.partly, 'ratePartly'], ['not_useful', RATE_ICON.not_useful, 'rateNot']];
  // PB-124 (SX14): one click on a reason chip sends it; the comment stays optional. Telemetry gets the code only, never the text.
  const REASONS = ['wrong_fact', 'late', 'too_long', 'off_topic', 'not_for_client'];
  function rateHtml(c) {
    const t = T(), v = c.rating && c.rating.v;
    return `<span class="rate" role="group" aria-label="${esc(t.rateWhy)}">${RATE.map(([k, ico, lab]) =>
      `<button class="ghost rbtn r-${k}${v === k ? ' on' : ''}" type="button" data-act="rate" data-v="${k}" data-id="${esc(c.id)}" title="${esc(t[lab])}" aria-label="${esc(t[lab])}" aria-pressed="${v === k}">${ico}</button>`).join('')}</span>`;
  }
  function rateBoxHtml(c) {
    const t = T(), r = c.rating;
    if (!r || S.ui.rateOpen !== c.id || r.v === 'used') return '';
    return `<div class="ratebox"><div class="rh">${esc(t.rateWhy)}</div><div class="chips">${REASONS.map((k) =>
      `<button class="chip${(r.reasons || []).includes(k) ? ' on' : ''}" type="button" data-act="rate-reason" data-r="${k}" data-id="${esc(c.id)}">${esc(t.reasons[k])}</button>`).join('')}</div>
      <input type="text" maxlength="300" placeholder="${esc(t.rateComment)}" value="${esc(r.comment || '')}" data-id="${esc(c.id)}">
      <div class="ra"><button class="btn1" type="button" data-act="rate-save" data-id="${esc(c.id)}">${esc(t.rateSave)}</button><button class="ghost" type="button" data-act="rate-skip" data-id="${esc(c.id)}">${esc(t.rateSkip)}</button></div></div>`;
  }
  function sendRate(card) {
    const r = card.rating || {}, raw = card.raw || {};
    post('rate', { id: card.id, key: cardKey(card), verdict: r.v, reasons: r.reasons || [], comment: (r.comment || '').slice(0, 300),
                   kind: String(raw.kind || card.kind || 'tip').slice(0, 40), card: card.card || '', gist: String(raw.gist || card.say || '').slice(0, 300),
                   say: String(card.say || '').slice(0, 300) });
    usage('tip_rated', { kind: String(raw.kind || card.kind || 'tip').slice(0, 40), verdict: r.v, reason: (r.reasons || [])[0] || '' });
  }
  /** PB-405 (Windows): the current tip is never cut off. The card is as tall as its text up to the window; a longer tip scrolls
   *  inside the card (tips.css) and `data-more` draws the fade and the arrow at its foot while there is more below. */
  function heroSign(el) {
    const sync = () => { el.dataset.more = el.scrollHeight - el.clientHeight > 2 && el.scrollTop + el.clientHeight < el.scrollHeight - 2 ? '1' : ''; };
    if (!el.dataset.sign) {
      el.dataset.sign = '1';
      el.addEventListener('scroll', sync, { passive: true });
      if (window.ResizeObserver) new ResizeObserver(sync).observe(el);
    }
    sync();
  }
  function renderHero(c) {
    const el = $('hero'), t = T();
    if (!c) { el.hidden = true; el.dataset.id = ''; return; }
    if (S.ui.editing === c.id && el.dataset.id === c.id && el.querySelector('[data-edit][contenteditable="true"]')) return;   // the PM is typing
    if (S.ui.rateOpen === c.id && el.dataset.id === c.id && el.contains(document.activeElement) && document.activeElement.matches('.ratebox input')) return;   // 0.9.4: typing a rating comment
    if (el.dataset.id !== c.id) { el.style.animation = 'none'; void el.offsetWidth; el.style.animation = ''; if (WIN) el.scrollTop = 0; }
    el.hidden = false; el.dataset.id = c.id;
    el.classList.toggle('finish', c.kind === 'finish');
    el.classList.toggle('hold', c.kind === 'hold');      // PB-176: a muted card that never reads as the answer
    // 2026-11-05 (owner): a long phrase gets a smaller font so the card does not fill the window.
    // Theme pass stage 3 (2026-11-19): key / detail / phrase / source. Cards built here (finish, Done?) keep say.
    const kl = c.key != null && !c.commit && c.kind !== 'finish';
    const keyText = kl ? c.key : c.say, line = kl ? c.line : '', qText = c.commit ? t.doneQ : kl ? c.qline : c.question;
    const editKey = !kl || c.sayIsKey !== false;
    const len = String(keyText || '').length + String(c.why || '').length / 2;
    el.classList.toggle('long', len > 130 && len <= 210);
    el.classList.toggle('xlong', len > 210);
    const meta = [c.meta || (c.who ? t.asked(c.who) : ''), rel(c.at)].filter(Boolean).join(' · ');
    const editing = S.ui.editing === c.id;
    const ptsEl = el.querySelector('.items.pts'), ptsTop = ptsEl && ptsEl.dataset.card === c.id ? ptsEl.scrollTop : 0;
    el.innerHTML = `
      <div class="head"><span class="kind k-${c.kind === 'finish' ? 'onme' : c.kind}">${esc(kindLabel(c))}</span>${c.kind === 'finish' ? '' : `<span class="meta"${c.unverified ? ` title="${esc(t.unverified)}"` : ''}>${esc(meta)}</span>`}${c.updated ? `<span class="upd" title="${esc(t.cardUpdatedTip)}">${esc(t.cardUpdated)}</span>` : ''}${S.ui.heroOverride === c.id ? `<button class="ghost backauto" type="button" data-act="hero-auto" title="Esc">${esc(t.backAuto)}</button>` : ''}</div>
      ${qText ? `<div class="q">${esc(qText)}</div>` : ''}
      ${c.kind === 'finish' && (c.finishItems || []).length ? `<ul class="items fin">${c.finishItems.map((x) => `<li>${esc(x)}</li>`).join('')}${c.finishMore ? `<li class="more"><button class="ghost" type="button" data-act="agenda-toggle">${esc(c.finishMore)}</button></li>` : ''}</ul>` : ''}
      ${keyText ? `<div class="say key"${editKey ? ` data-edit="1"${editing ? ' contenteditable="true" spellcheck="false"' : ''}` : ''}>${esc(c.noAI ? t.noAI.text : keyText)}</div>` : ''}
      ${c.noAI ? `<div class="acts">${noAIButton('btn2')}</div>` : ''}
      ${c.why && !c.commit ? `<div class="why">${esc(c.why)}</div>` : ''}
      ${line ? `<div class="phrase"${!editKey ? ` data-edit="1"${editing ? ' contenteditable="true" spellcheck="false"' : ''}` : ''}>${esc(line)}</div>` : ''}
      ${(c.items || []).length && c.kind !== 'finish' && !S.ui.heroMin[c.id] ? itemsHtml(c) : ''}
      ${c.source ? `<div class="src">${ICON.doc}<span>${esc(t.from)} <b>${esc(c.source)}</b></span></div>` : ''}
      ${c.commit ? `<div class="acts">${c.state === 'done' ? `<span class="meta">${esc(t.closed)}</span>` : `<button class="btn1" type="button" data-act="commit-done" data-id="${esc(c.id)}">${esc(t.markDone)}</button>`}
        <button class="ghost" type="button" data-act="hide" data-id="${esc(c.id)}">${esc(t.hide)}</button></div>` : c.kind === 'finish' ? ''
        : c.kind === 'hold' ? `<div class="hold-wait" role="status">${esc(t.holdWait)}</div>` : editing ? `<div class="acts">
        <button class="btn1" type="button" data-act="edit-save" data-id="${esc(c.id)}">${esc(t.save)}</button>
        <button class="ghost" type="button" data-act="edit-cancel">${esc(t.cancel)}</button></div>` : `<div class="acts">
        <button class="ghost" type="button" data-act="said" data-id="${esc(c.id)}">${esc(t.saidIt)}</button>
        ${(c.items || []).length > 2 ? `<button class="ghost" type="button" data-act="hero-min" data-id="${esc(c.id)}">${esc(S.ui.heroMin[c.id] ? t.expand : t.collapse)}</button>` : ''}
        <button class="ghost" type="button" data-act="shorter" data-id="${esc(c.id)}">${esc(t.shorter)}</button>
        <button class="ghost" type="button" data-act="pin" data-id="${esc(c.id)}">${esc(c.pinned ? t.unpin : t.pin)}</button>
        <button class="ghost" type="button" data-act="edit" data-id="${esc(c.id)}">${esc(t.edit)}</button>
        <button class="ghost" type="button" data-act="hide" data-id="${esc(c.id)}">${esc(t.hide)}</button>
        ${rateHtml(c)}
      </div>${rateBoxHtml(c)}`}`;
    if (ptsTop) { const p = el.querySelector('.items.pts'); if (p) p.scrollTop = ptsTop; }
    if (WIN) heroSign(el);
    if (editing) { const s = el.querySelector('[data-edit]'); if (s) { s.focus(); document.getSelection().selectAllChildren(s); } }
  }

  // ---------- Daybook (23.12, owner): one view at a time ----------
  // The same nodes as in the other styles, regrouped: tabs under the head pick what shows (Tips, Speech, Brief, Transcript,
  // Tasks; Questions and Deal when the call has them), and the side panel's body is that view. Nothing here runs in another
  // style; switching the style away puts every node back.
  // PB-376 (owner 24.12, replaces "one view at a time" for wide windows): when each side keeps at least 380 px, the tips
  // (the current one, the earlier ones, what they need) stay on the left and Speech, Brief, Transcript, Tasks (Questions,
  // Deal) are tabs on the right. The head, the question field and Help stay one row. The columns are CSS only (two
  // wrappers that are `display: contents` in a narrow window), so crossing the breakpoint moves no node and keeps every
  // scroll position and typed text. The place of the divider, the last tab and the hidden side are kept in the prefs
  // (the Mac stores them; the Windows shell ignores 'pref', so they are mirrored in localStorage too).
  const DAY_PANE = ['brief', 'transcript', 'onme', 'questions', 'deal'];
  const DAY_RIGHT = ['speech', 'brief', 'transcript', 'onme', 'questions', 'deal'];
  const DAY2_MIN = 380, DAY2_GAP = 8;   // each side keeps 380 px, so the breakpoint is 2 x 380 + the divider
  function dayStore(k) {
    let v = PREFS[k];
    if (v == null || v === '') { try { v = localStorage.getItem('pacenote.' + k); } catch (e) { v = ''; } }
    return v == null ? '' : String(v);
  }
  function daySave(k, v) {
    v = String(v); PREFS[k] = v; post('pref', { k, v });
    try { if (v) localStorage.setItem('pacenote.' + k, v); else localStorage.removeItem('pacenote.' + k); } catch (e) { /* no storage */ }
  }
  S.ui.dayRight = DAY_RIGHT.includes(dayStore('day_tab')) ? dayStore('day_tab') : '';   // the last tab of the right side
  S.ui.dayHide = dayStore('day_right_off') === '1';                                    // the right side is hidden
  S.ui.dayLeft = parseInt(dayStore('day_split'), 10) || 0;                              // the left side's width in px, 0 = half
  S.ui.dayTwo = false;                                                                 // set by dayLayout()
  function isDay() { return S.style === 'daybook' && S.view !== 'card'; }
  // The window's width comes from the resize observer, so a redraw never forces a layout just to read it.
  let dayW = 0;
  function dayAppW() { return dayW || $('app').clientWidth; }
  /** Two panes: Daybook, the window view, no presentation split, not the page after the call, and room for 2 x 380 px. */
  function dayWantsTwo() {
    return isDay() && !$('app').classList.contains('pm-split') && !(S.call.state === 'ended' && !!S.after) && dayAppW() >= 2 * DAY2_MIN + DAY2_GAP;
  }
  /** The tab of the right side in two panes: the tab picked last (never Tips). */
  function dayRightTab() {
    let v = S.ui.dayTab && S.ui.dayTab !== 'tips' ? S.ui.dayTab : S.ui.dayRight;
    if (v === 'deal' && !S.deal) v = '';
    return DAY_RIGHT.includes(v) ? v : 'transcript';
  }
  function dayTab() {
    if (S.ui.dayTwo) return dayRightTab();
    const v = S.ui.dayTab || 'tips';
    return v === 'deal' && !S.deal ? 'tips' : v;
  }
  function dayPick(v) { if (DAY_RIGHT.includes(v) && S.ui.dayRight !== v) { S.ui.dayRight = v; daySave('day_tab', v); } }
  function daySide(hide) {
    hide = !!hide; if (!!S.ui.dayHide === hide) return;
    if (hide && $('dayR') && $('dayR').contains(document.activeElement) && $('dayRtog')) $('dayRtog').focus();   // focus must not fall to the page
    S.ui.dayHide = hide; daySave('day_right_off', hide ? '1' : '');
  }
  function dayGo(v) {
    if (v === 'tips' && S.ui.dayTwo) { S.ui.heroOverride = null; render(); return; }   // the tips are always in sight: the right tab stays, a brief edit too
    S.ui.briefEdit = false; S.ui.heroOverride = null;
    S.ui.dayTab = v; dayPick(v);
    if (S.ui.dayTwo) daySide(false);                          // asking for a view shows the right side
    if (DAY_PANE.indexOf(v) >= 0) S.ui.paneTab = v;
    if (v === 'speech') S.ui.agendaOpen = true;
    render();
  }
  // The divider: the left side's width. Kept in px, clamped so both sides keep 380 px; no value = half and half.
  function daySplitClamp(w, W) { return Math.round(Math.max(DAY2_MIN, Math.min(w, W - DAY2_MIN - DAY2_GAP))); }
  function daySplitApply(W) {
    const app = $('app'), dv = $('dayDiv'); if (!dv) return;
    if (!S.ui.dayTwo) { app.style.removeProperty('--day-l'); delete dv.dataset.k; return; }
    W = W || dayAppW();
    const lw = S.ui.dayLeft ? daySplitClamp(S.ui.dayLeft, W) : Math.round((W - DAY2_GAP) / 2), key = (S.ui.dayLeft ? 'p' : 'h') + lw + '/' + W;
    if (dv.dataset.k === key) return;
    dv.dataset.k = key;
    if (S.ui.dayLeft) app.style.setProperty('--day-l', lw + 'px'); else app.style.removeProperty('--day-l');
    dv.setAttribute('aria-valuemin', String(DAY2_MIN)); dv.setAttribute('aria-valuemax', String(W - DAY2_MIN - DAY2_GAP)); dv.setAttribute('aria-valuenow', String(lw));
  }
  function daySplitSet(w, save) {
    const W = dayAppW();
    S.ui.dayLeft = w ? daySplitClamp(w, W) : 0; daySplitApply(W);
    if (save) daySave('day_split', S.ui.dayLeft || '');
  }
  function daySplitBind(dv) {
    dv.addEventListener('pointerdown', (ev) => {
      ev.preventDefault(); dv.setPointerCapture(ev.pointerId); const app = $('app'); app.classList.add('resizing');
      const left = app.getBoundingClientRect().left;
      const move = (e) => daySplitSet(e.clientX - left - DAY2_GAP / 2, false);
      const up = () => { app.classList.remove('resizing'); dv.removeEventListener('pointermove', move); dv.removeEventListener('pointerup', up); dv.removeEventListener('pointercancel', up); daySave('day_split', S.ui.dayLeft || ''); };
      dv.addEventListener('pointermove', move); dv.addEventListener('pointerup', up); dv.addEventListener('pointercancel', up);
    });
    dv.addEventListener('dblclick', () => daySplitSet(0, true));
    dv.addEventListener('keydown', (e) => {
      const cur = Math.round($('dayL').getBoundingClientRect().width);
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { daySplitSet(cur + (e.key === 'ArrowLeft' ? -24 : 24), true); e.preventDefault(); }
      else if (e.key === 'Home') { daySplitSet(0, true); e.preventDefault(); }
    });
  }
  /** The head of the two-pane window: the divider's and the hide button's words, in the window's language. */
  function dayChrome() {
    const b = $('dayRtog'), dv = $('dayDiv'), d = T().day, two = !!S.ui.dayTwo; if (!b || !dv) return;
    b.hidden = !two; dv.hidden = !two;
    if (!two) return;
    const label = S.ui.dayHide ? d.showSide : d.hideSide;
    if (b.dataset.l !== label) { b.dataset.l = label; b.setAttribute('aria-label', label); b.title = label; }
    b.setAttribute('aria-expanded', String(!S.ui.dayHide));
    if (dv.dataset.l !== d.splitLabel) { dv.dataset.l = d.splitLabel; dv.setAttribute('aria-label', d.splitLabel); dv.title = d.splitTip; }
  }
  /** Crossing the breakpoint re-creates the boxes of the sides: the browser may drop the scroll offsets, so they are put back. */
  function dayScrollKeep() {
    const els = [$('stream'), $('daySpeech')].concat(Array.from(document.querySelectorAll('#pane .panebody, #pane .vb-text')));
    const tops = els.map((e) => (e ? e.scrollTop : 0));
    return () => els.forEach((e, i) => { if (e && tops[i] && e.scrollTop !== tops[i]) e.scrollTop = tops[i]; });
  }
  /** A resize or the split view may cross the breakpoint: draw again only then. */
  function dayFit() {
    if (!isDay()) return;
    if (dayWantsTwo() !== !!S.ui.dayTwo) render(); else if (S.ui.dayTwo) daySplitApply();
  }
  function dayLayout() {
    const app = $('app'), main = app.querySelector('.main'); let nav = $('dayTabs');
    if (!isDay()) {
      S.ui.dayTwo = false;
      if (!nav) return;
      // every part goes back to where the other styles have it: the main column in its old order, the panel last in the app
      const ask = $('ask');
      ['critMap', 'agenda', 'empty', 'after', 'present', 'stream', 'next'].forEach((id) => {
        const e = $(id); if (e && e.parentNode && (e.parentNode.id === 'dayL' || e.parentNode.id === 'dayR')) main.insertBefore(e, ask);
      });
      nav.remove(); $('daySpeech').remove(); app.appendChild($('pane'));
      ['dayL', 'dayR', 'dayDiv', 'dayRtog'].forEach((id) => { const e = $(id); if (e) e.remove(); });
      app.classList.remove('day', 'two', 'rhide'); delete app.dataset.daytab; app.style.removeProperty('--day-l');
      document.body.classList.remove('dayhead');
      return;
    }
    if (!nav) {
      nav = document.createElement('div'); nav.id = 'dayTabs'; nav.className = 'daytabs'; nav.setAttribute('role', 'tablist');
      const sp = document.createElement('section'); sp.id = 'daySpeech'; sp.className = 'dayspeech';
      // the two sides: the tips on the left; the speech, the agenda and the panel on the right (the tab strip joins them in two panes)
      const L = document.createElement('div'), R = document.createElement('div'), dv = document.createElement('div'), tog = document.createElement('button');
      L.id = 'dayL'; L.className = 'dayL'; R.id = 'dayR'; R.className = 'dayR';
      dv.id = 'dayDiv'; dv.className = 'daydiv'; dv.setAttribute('role', 'separator'); dv.setAttribute('aria-orientation', 'vertical'); dv.tabIndex = 0; dv.hidden = true;
      tog.id = 'dayRtog'; tog.type = 'button'; tog.className = 'icon-btn daytog'; tog.dataset.act = 'day-side'; tog.setAttribute('aria-controls', 'dayR'); tog.hidden = true;
      tog.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" aria-hidden="true"><rect x="1.8" y="2.8" width="12.4" height="10.4" rx="1.8"/><path d="M9.6 2.8v10.4"/></svg>';
      const ask = $('ask'); ask.appendChild(tog);
      main.insertBefore(L, ask); main.insertBefore(dv, ask); main.insertBefore(R, ask);
      ['critMap', 'empty', 'after', 'present', 'stream', 'next'].forEach((id) => { const e = $(id); if (e && e.parentNode === main) L.appendChild(e); });
      R.appendChild(sp); R.appendChild($('agenda')); R.appendChild($('pane'));
      daySplitBind(dv);
      app.parentNode.insertBefore(nav, app);
      app.classList.add('day'); document.body.classList.add('dayhead');
      if (S.ui.paneGrown) { S.ui.paneGrown = false; post('transcript', { on: false }); }
    }
    if (S.ui.sheet) { S.ui.dayTab = S.ui.sheet; dayPick(S.ui.sheet); S.ui.sheet = null; }
    // the breakpoint: the tab strip sits over the right side in two panes, over the whole window otherwise
    const two = dayWantsTwo(), keep = two !== !!S.ui.dayTwo ? dayScrollKeep() : null; S.ui.dayTwo = two;
    const R2 = $('dayR');
    if (two ? nav.parentNode !== R2 : nav.parentNode === R2) {
      const act = document.activeElement;
      if (two) R2.insertBefore(nav, R2.firstChild); else app.parentNode.insertBefore(nav, app);
      if (act && nav.contains(act)) act.focus();
    }
    app.classList.toggle('two', two); app.classList.toggle('rhide', two && !!S.ui.dayHide);
    if (keep) keep();
    daySplitApply(); dayChrome();
    const v = dayTab();
    if (DAY_PANE.indexOf(v) >= 0) S.ui.paneTab = v;
    app.dataset.daytab = v;
    app.dataset.prep = S.call.state === 'live' && S.call.prep === 'failed' && !(S.call.prepInfo || {}).kept ? 'failed' : S.call.prep || 'none';
  }
  function dayTabs(hero) {
    const nav = $('dayTabs'); if (!nav || !isDay()) return;
    const two = !!S.ui.dayTwo;
    if (two && S.ui.dayHide) { if (hero) S.ui.dayTipSeen = hero.id; return; }   // a hidden side costs nothing
    const t = T(), d = t.day, v = dayTab(), open = openOnMeCount();
    if (v === 'tips' || two) S.ui.dayTipSeen = hero ? hero.id : '';   // in two panes the tip is always in sight: no dot after a narrower window
    const fresh = !!hero && v !== 'tips' && hero.id !== S.ui.dayTipSeen;
    const list = [['tips', d.tips, fresh ? '<i class="dot"></i>' : '', fresh ? d.newTip : ''], ['speech', d.speech], ['brief', t.tabs.brief], ['transcript', t.tabs.transcript],
      ['onme', d.tasks, open ? `<sup>${open}</sup>` : '', open ? String(open) : '']];
    if (two) list.shift();   // two panes: no Tips tab, the tips are on the left
    if ((S.threads || []).length || v === 'questions') { const un = v !== 'questions' && threadsUnseen(); list.push(['questions', t.tabs.questions(0), un ? '<i class="dot"></i>' : '', un ? d.newTip : '']); }
    if (S.deal) list.push(['deal', t.deal.tab]);
    nav.setAttribute('aria-label', d.aria);
    const html = list.map(([k, label, mark, say]) => `<button class="tab" type="button" role="tab" aria-selected="${v === k}" data-act="day-tab" data-tab="${k}"${say ? ` aria-label="${esc(label + ', ' + say)}"` : ''}>${esc(label)}${mark || ''}</button>`).join('');
    if (nav.dataset.html !== html) {
      const had = nav.contains(document.activeElement), left = nav.scrollLeft;
      nav.innerHTML = html; nav.dataset.html = html; nav.scrollLeft = left;
      const b = nav.querySelector('[aria-selected="true"]');
      if (had && b) b.focus();
      if (b && S.ui.dayShown !== v) { S.ui.dayShown = v; b.scrollIntoView({ block: 'nearest', inline: 'nearest' }); }
    }
    // Speech: the PM's own speech as prepared, the texts to read word for word, then the agenda (its own node, under this one)
    const sp = $('daySpeech'), c = S.cards.find((x) => x.id === 'u:speech');
    const agenda = !$('agenda').hidden, vb = renderVerbatim();
    const talk = c ? `${c.say ? `<div class="say">${esc(c.say)}</div>` : ''}${(c.items || []).length ? itemsHtml(c) : ''}${c.state === 'active' ? `<div class="ctl"><button class="btn2" type="button" data-act="said" data-id="${esc(c.id)}">${esc(t.saidIt)}</button></div>` : ''}` : '';
    const out = talk + vb || (agenda ? '' : `<p class="meta">${esc(d.noSpeech)}</p>`);
    if (sp.dataset.html !== out) {
      sp.querySelectorAll('.vb-text[data-vb]').forEach((el) => { S.ui.vbScroll[el.dataset.vb] = el.scrollTop; });
      sp.innerHTML = out; sp.dataset.html = out;
      sp.querySelectorAll('.vb-text[data-vb]').forEach((el) => { el.scrollTop = S.ui.vbScroll[el.dataset.vb] || 0; });
    }
  }

  function renderEarlier(list) {
    const t = T(), el = $('earlier');
    // PB-376: the list is drawn only when its text changed (in two panes it is always in sight and may be long)
    const put = (h) => { if (el.dataset.html !== h) { el.innerHTML = h; el.dataset.html = h; } };
    if (!list.length) { put(''); return; }
    const off = heroHidden();
    if (isDay() && !S.ui.dayTwo && !$('hero').hidden && !S.ui.dayEarlier) {   // Daybook: one tip in sight, the earlier ones a click away
      put(`<button class="dayfold" type="button" data-act="day-earlier" aria-expanded="false"><span>${esc(t.earlier)}</span><span>${list.length} ▾</span></button>`);
      return;
    }
    const fold = isDay() && !S.ui.dayTwo && !$('hero').hidden ? `<button class="dayfold" type="button" data-act="day-earlier" aria-expanded="true"><span>${esc(t.earlier)}</span><span>${list.length} ▴</span></button>` : '';
    const headHtml = fold || `<div class="h"><b>${esc(off ? t.allTips : t.earlier)}</b>${off ? `<button class="ghost showhero" type="button" data-act="hero-show">${esc(t.showHero)}</button>` : ''}<span>${list.length}</span></div>`;
    const rowsHtml = list.map((c) => {
      if (c.kind === 'threadref') return `<div class="row threadref" role="button" tabindex="0" data-act="open-thread" data-thread="${esc(c.thread)}"><span class="kind k-threadref">${esc(kindLabel(c))}</span><span class="t"><span class="rq">${esc(c.question)}</span> · ${esc(t.th.ref)}</span><span class="m">${esc(rel(c.at))}</span></div>`;
      const text = c.commit ? `${t.doneQ} ${c.say}` : c.kind === 'decision_conflict' && (c.items || []).length ? `${c.say} · ${c.items[0]}` : c.kind === 'agreement_mismatch' ? [c.question].concat((c.items || []).slice(0, 2)).join(' · ') : c.state === 'done' && c.question ? `${c.question}${c.say ? ' · ' + c.say : ''}` : (c.say || c.question || '');
      return `<div class="row ${c.state === 'done' ? 'done' : ''}" role="button" tabindex="0" data-act="promote" data-id="${esc(c.id)}">
        <span class="kind k-${c.kind === 'finish' ? 'onme' : c.kind}">${esc(kindLabel(c))}</span>${c.updated ? `<span class="upd" title="${esc(t.cardUpdatedTip)}">${esc(t.cardUpdated)}</span>` : ''}
        <span class="t">${off && c.question && !c.commit && c.state !== 'done' ? `<span class="rq">${esc(c.question)}</span>` : ''}${esc(text)}</span>
        <span class="m">${esc(rel(c.at))}</span>
        ${c.commit && c.state !== 'done' ? `<button class="ghost" type="button" data-act="commit-done" data-id="${esc(c.id)}">${esc(t.markDone)}</button>` : ''}
        <span class="hover-acts"><button class="ghost" type="button" data-act="pin" data-id="${esc(c.id)}">${esc(c.pinned ? t.unpin : t.pin)}</button><button class="ghost" type="button" data-act="hide" data-id="${esc(c.id)}">${esc(t.hide)}</button></span>
      </div>`;
    }).join('');
    put(headHtml + rowsHtml);
  }

  function stepElapsed() { const p = S.ui.present; return p.running ? Math.floor((Date.now() - p.stepStart) / 1000) : 0; }
  function fmtSecs(s) { return `${s < 0 ? '+' : ''}${Math.floor(Math.abs(s) / 60)}:${String(Math.abs(s) % 60).padStart(2, '0')}`; }
  function clock(s) { s = Math.max(0, Math.round(Math.abs(s))); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }

  // ---------- 0.9.7 presentation mode (owner, 11.11; rules/presentation.yaml > window) ----------
  // One window by default: the slide on top (number, title, the countdown, the 0.7.5 controls, the time bar, the talk),
  // the tips below. "Expand" makes the window twice as wide (native "split") with the slide cards beside the tips, as
  // the 0.7.5 split view. The window keeps its own clock: Start / Pause, Auto turns the slides by the schedule with a
  // beep, Previous / Next and a click on the bar move at once; Keynote or PowerPoint (sync A) move it too. Every move
  // goes to the recorder (inbox slide = n|manual), so its facts, handoff card and time advice follow the window.
  const DK = S.dk = { running: false, elapsed: 0, last: 0, offset: 0, idx: 0, enter: {}, warned: {}, finished: false, entryLag: 0,
    auto: PREFS.deck_auto !== '0', sound: PREFS.deck_sound !== '0', compress: false, mode: PREFS.deck_mode === 'mine' ? 'mine' : 'all',
    min: 0, minFor: '', split: PREFS.deck_split === '1', swap: PREFS.deck_swap === '1', sig: '', list: [], cs: [], ce: [], total: 0,
    isSplit: false, prog: false, progT: null, scrollT: null, actx: null, open: {} };
  function dkPref(k, v) { PREFS[k] = String(v); post('pref', { k, v: String(v) }); }
  function dkIncl(st) { return DK.mode === 'all' || st.who !== 'other'; }
  function dkDefMin() {
    const m = S.deckMeta || {};
    if (DK.mode === 'all' && m.talkMin > 0) return Math.round(m.talkMin);
    const s = S.steps.filter(dkIncl).reduce((a, x) => a + (x.secs || 60), 0);
    return Math.max(1, Math.round(s / 60));
  }
  function dkBody(st) {
    if (Array.isArray(st.body) && st.body.length) return st.body;
    const say = Array.isArray(st.say) ? st.say : (st.say ? [String(st.say)] : []);
    return say.map((t) => ({ k: 'p', t }));
  }
  function dkWords(st) { return dkBody(st).reduce((n, b) => n + ((b.k === 'p' || b.k === 'c' || (b.k === 's' && !DK.compress)) ? String(b.t).split(/\s+/).filter(Boolean).length : 0), 0); }
  function dkPlan() {
    const base = S.steps.filter(dkIncl);
    const key = DK.mode + '|' + base.map((x) => x.n).join(',');
    if (DK.minFor !== key) { DK.minFor = key; DK.min = dkDefMin(); }
    const sum = base.reduce((a, x) => a + (x.secs || 60), 0) || 1, k = DK.min * 60 / sum;
    let acc = 0; DK.cs = []; DK.ce = [];
    DK.list = base.map((x) => { const b = (x.secs || 60) * k + (S.extra[x.n] || 0); DK.cs.push(acc); acc += b; DK.ce.push(acc); return Object.assign({}, x, { b }); });
    DK.total = acc;
  }
  function curIdx() { const st = DK.list[DK.idx]; const i = st ? S.steps.findIndex((x) => x.n === st.n) : -1; return i >= 0 ? i : 0; }
  function dkCur() { return DK.list[Math.min(DK.idx, DK.list.length - 1)]; }
  function dkSlideAt(v) { for (let i = 0; i < DK.list.length; i++) if (v < DK.ce[i]) return i; return DK.list.length - 1; }
  function dkBeep(kind) {
    if (!DK.sound) return;
    try {
      if (!DK.actx) DK.actx = new (window.AudioContext || window.webkitAudioContext)();
      const a = DK.actx, f = kind === 'warn' ? [520] : [660, 880], t0 = a.currentTime;
      f.forEach((fr, i) => {
        const o = a.createOscillator(), g = a.createGain(); o.frequency.value = fr; o.type = 'sine';
        g.gain.setValueAtTime(0.0001, t0 + i * 0.16); g.gain.exponentialRampToValueAtTime(0.16, t0 + i * 0.16 + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t0 + i * 0.16 + 0.14);
        o.connect(g); g.connect(a.destination); o.start(t0 + i * 0.16); o.stop(t0 + i * 0.16 + 0.16);
      });
    } catch (e) { /* no sound */ }
  }
  /** Numbers in bold: the slide's own numbers and any figure in the text (P5). */
  function bold(text, nums) {
    let h = esc(text);
    const list = (nums || []).filter((x) => x && x.length > 1).sort((x, y) => y.length - x.length);
    for (const x of list) { const e = esc(x); if (h.includes(e)) h = h.split(e).join('\u0000' + e + '\u0001'); }
    // 0.9.7: "1 192" stays one number (a space between thousands), a trailing comma or dot is not part of it
    h = h.replace(/(^|[^\u0000\w])((?:\d{1,3}(?:[   ]\d{3})+(?!\d)|\d(?:[\d.,:]*\d)?)(?:\s?(?:%|k|K|m|M|x|×)(?![\p{L}\d]))?)/gu, (m, p, d) => p + '\u0000' + d + '\u0001');
    return h.replace(/\u0000/g, '<b>').replace(/\u0001/g, '</b>').replace(/<b>([^<]*)<b>/g, '<b>$1').replace(/<\/b>([^<]*)<\/b>/g, '$1</b>');
  }
  function dkWho(st) { const d = T().dk; return st.who === 'other' ? d.other + (st.speaker ? ': ' + st.speaker : '') : st.who === 'shared' ? d.shared : d.me; }
  function dkCard(st, i) {
    const d = T().dk, pm = T().pm, other = st.who === 'other', nx = DK.list[i + 1];
    const folded = other && !DK.isSplit && !DK.open[st.n];
    const nums = (st.numbers || []).length ? `<p class="nums">${(st.numbers || []).map(esc).join('  ·  ')}</p>` : '';
    const body = dkBody(st).map((b) => `<p class="${b.k === 'p' ? '' : b.k}"${b.k === 's' ? ` data-l="${esc(d.skip)}"` : ''}>${bold(b.t, st.numbers)}</p>`).join('');
    const qa = (st.qa || []).slice(0, 2).map((x) => `<div class="dk-qa"><b>${esc(x.q)}</b> ${bold(x.a, st.numbers)}</div>`).join('');
    const take = other && !DK.isSplit && (body || nums) ? `<button class="btn2 dk-take" type="button" data-act="dk-take" data-n="${st.n}">${esc(DK.open[st.n] ? pm.backupHide : pm.takeSlide)}</button>` : '';
    return `<section class="dk-card${i === DK.idx ? ' cur' : ''}${other ? ' other' : ''}" data-i="${i}">
      <div class="dk-head"><span class="dk-num">${st.n}</span><span class="dk-who ${esc(st.who || 'me')}">${esc(dkWho(st))}</span><h2>${esc(st.title)}</h2><span class="dk-bud">${clock(st.b)}</span></div>
      <div class="dk-go">${other ? esc(d.silent) + ' ' : ''}${esc(d.onSlide({ n: st.n }))}${st.canSkip && !other ? ' · ' + esc(d.canSkip) : ''}</div>
      ${take}<div class="dk-txt${folded ? ' folded' : ''}">${nums}${body}${qa ? `<div class="dk-qas">${qa}</div>` : ''}</div>
      <div class="dk-nx">${nx ? esc(d.next({ n: nx.n, title: nx.title, t: clock(nx.b) })) + (nx.who === 'other' && !other ? ' · ' + esc(dkWho(nx)) : '') : esc(d.last)}</div>
    </section>`;
  }
  const ICO = {
    prev: '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M8 2 4 6l4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    next: '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    bell: '<svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true"><path d="M3.5 10V6.5a3.5 3.5 0 0 1 7 0V10l1 1h-9zM5.8 12.3a1.3 1.3 0 0 0 2.4 0" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>',
    reset: '<svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 7a4 4 0 1 0 1.2-2.9M3 2.5v2.2h2.2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    swap: '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M2 4.5h9M8.5 2l2.5 2.5L8.5 7M12 9.5H3M5.5 7 3 9.5 5.5 12" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    expand: '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="1.5" y="2.5" width="11" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M7 2.5v9" stroke="currentColor" stroke-width="1.3"/></svg>',
    collapse: '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="3" y="2.5" width="8" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>'
  };
  function dkBuild() {
    const el = $('present'), d = T().dk;
    const many = DK.list.length > 40;
    const segs = DK.list.map((st, i) => `<button type="button" class="dk-seg${st.who === 'other' ? ' o' : ''}" style="flex:${st.b.toFixed(1)}" data-act="dk-seg" data-i="${i}" title="${esc(st.n + '. ' + st.title + ' (' + clock(st.b) + ')')}" aria-label="${esc(st.n + '. ' + st.title)}"></button>`).join('');
    el.innerHTML = `<div class="dk-top">
      <div class="dk-row r1"><span class="dk-num" id="dkNum"></span><span class="dk-ttl" id="dkTtl"></span><span class="dk-rem" id="dkRem">0:00</span></div>
      <div class="dk-row r2" role="toolbar" aria-label="${esc(T().pm.mode)}">
        <button class="dk-b pri" type="button" id="dkStart" data-act="dk-start"></button>
        <button class="dk-b" type="button" data-act="dk-prev" title="${esc(T().pm.prev + (S.keys.prev ? ' ' + S.keys.prev : ''))}" aria-label="${esc(T().pm.prev)}">${ICO.prev}</button>
        <button class="dk-b" type="button" data-act="dk-next" title="${esc(T().pm.nextBtn + (S.keys.next ? ' ' + S.keys.next : ''))}" aria-label="${esc(T().pm.nextBtn)}">${ICO.next}</button>
        <button class="dk-b" type="button" id="dkAuto" data-act="dk-auto" title="${esc(d.autoTt)}">${esc(d.auto)}</button>
        <button class="dk-b" type="button" id="dkComp" data-act="dk-comp" title="${esc(d.compTt)}">${esc(d.comp)}</button>
        <button class="dk-b" type="button" id="dkSnd" data-act="dk-snd" title="${esc(d.snd)}" aria-label="${esc(d.snd)}">${ICO.bell}</button>
        <button class="dk-b" type="button" data-act="dk-reset" title="${esc(d.reset)}" aria-label="${esc(d.reset)}">${ICO.reset}</button>
        <select id="dkMode" aria-label="${esc(d.mine + ' / ' + d.all)}"><option value="mine"${DK.mode === 'mine' ? ' selected' : ''}>${esc(d.mine)}</option><option value="all"${DK.mode === 'all' ? ' selected' : ''}>${esc(d.all)}</option></select>
        <span class="dk-minw"><input id="dkMin" type="number" min="1" max="180" step="1" value="${DK.min}" aria-label="${esc(d.minTt)}"><span class="dk-lab">${esc(d.min)}</span></span>
        <span class="dk-clock" id="dkClock"></span>
        <button class="dk-b dk-swapb" type="button" id="dkSwap" data-act="dk-swap" title="${esc(d.swap)}" aria-label="${esc(d.swap)}">${ICO.swap}</button>
        <button class="dk-b" type="button" id="dkSplit" data-act="dk-split" title="${esc(DK.isSplit ? d.collapseTt : d.expandTt)}">${DK.isSplit ? ICO.collapse : ICO.expand}<span>${esc(DK.isSplit ? d.collapse : d.expand)}</span></button>
      </div>
      <div class="dk-row dk-pace" id="dkPace"></div>
      <div id="dkAdv"></div>
      <div class="dk-track${many ? ' many' : ''}" id="dkTrack">${segs}<div class="dk-mark" id="dkMark"></div></div>
    </div>
    <div class="dk-cards" id="dkCards">${DK.list.map(dkCard).join('')}</div>
    <div class="dk-wrap" id="dkWrap"></div>`;
    $('dkCards').addEventListener('scroll', dkOnScroll);
    dkMark(); dkUpdate();
  }
  function dkMark() {
    const segs = $('dkTrack') ? $('dkTrack').querySelectorAll('.dk-seg') : [];
    segs.forEach((e, j) => { e.classList.toggle('done', j < DK.idx); e.classList.toggle('cur', j === DK.idx); });
    const cards = $('dkCards') ? $('dkCards').children : [];
    for (let j = 0; j < cards.length; j++) cards[j].classList.toggle('cur', j === DK.idx);
  }
  function dkLabels() {
    const d = T().dk, b = $('dkStart'); if (!b) return;
    b.textContent = DK.running ? d.pause : (DK.elapsed > 0 && !DK.finished ? d.cont : d.start);
    $('dkAuto').setAttribute('aria-pressed', String(DK.auto));
    $('dkComp').setAttribute('aria-pressed', String(DK.compress));
    $('dkSnd').setAttribute('aria-pressed', String(DK.sound));
    $('dkSwap').setAttribute('aria-pressed', String(DK.swap));
    $('dkCards').classList.toggle('comp', DK.compress);
  }
  function dkUpdate() {
    const st = dkCur(); if (!st || !$('dkRem')) return;
    const d = T().dk, v = DK.elapsed + DK.offset, rem = DK.ce[DK.idx] - v;
    $('dkNum').textContent = st.n; $('dkTtl').textContent = st.title; $('dkTtl').title = st.title;
    const r = $('dkRem'); r.textContent = (rem < 0 ? '-' : '') + clock(rem); r.className = 'dk-rem' + (rem < 0 ? ' neg' : rem < 10 ? ' warn' : '');
    $('dkClock').textContent = d.of({ a: clock(DK.elapsed), b: clock(DK.min * 60) });
    $('dkMark').style.left = Math.min(100, Math.max(0, v / (DK.total || 1) * 100)) + '%';
    const chips = [];
    if (DK.running || DK.elapsed > 0) {
      if (Math.abs(DK.offset) > 8) chips.push([DK.offset > 0 ? 'ok' : 'warn', (DK.offset > 0 ? d.ahead : d.back) + ' ' + clock(DK.offset)]);
      else if (!DK.auto && Math.abs(DK.entryLag) > 8) chips.push([DK.entryLag > 0 ? 'bad' : 'ok', (DK.entryLag > 0 ? d.behind : d.early) + ' ' + clock(DK.entryLag)]);
      else chips.push(['ok', d.ontrack]);
      if (st.who !== 'other') {
        const wn = dkWords(st);
        if (rem > 5 && wn > 0) {
          const wpm = Math.round(wn / (rem / 60));
          chips.push([wpm > 150 ? 'bad' : (wpm > 135 || wpm < 95) ? 'warn' : 'ok', wpm + ' ' + d.wpm + ' ' + (wpm > 150 ? d.squeeze : wpm > 135 ? d.fast : wpm < 95 ? d.slow : d.ok)]);
        } else if (rem <= 5 && wn > 0) chips.push(['bad', d.timeout]);
      }
    }
    const sync = S.syncA ? `<span class="dk-sync">${esc(T().pm.syncA({ app: S.syncA.app, n: S.syncA.n }))} <button class="link" type="button" data-act="stop-follow">${esc(T().pm.stopFollowing)}</button></span>` : '';
    const html = chips.map(([c, x]) => `<span class="dk-chip ${c}">${esc(x)}</span>`).join('') + sync;
    const pc = $('dkPace'); if (pc.innerHTML !== html) pc.innerHTML = html;
    dkLabels();
  }
  function dkAdvice() {
    const a = $('dkAdv'); if (!a) return;
    const tl = S.pres && S.pres.timeline, st = dkCur();
    const h = tl && tl.advice && tl.advice.text && st && st.who !== 'other'
      ? `<div class="pm-adv" role="status">${bold(tl.advice.text, [])} <span class="m">${esc(T().pm.updated({ t: clock(tl.elapsed) }))}</span></div>` : '';
    if (a.innerHTML !== h) a.innerHTML = h;
  }
  function dkShowCard(i) {
    const box = $('dkCards'); if (!box || !DK.isSplit || !box.clientHeight) return;
    DK.prog = true; box.scrollTop = i * box.clientHeight;
    clearTimeout(DK.progT); DK.progT = setTimeout(() => { DK.prog = false; }, 250);
  }
  function dkOnScroll() {
    if (DK.prog || !DK.isSplit) return;
    clearTimeout(DK.scrollT);
    DK.scrollT = setTimeout(() => {
      const box = $('dkCards'); if (!box || !box.clientHeight) return;
      const i = Math.round(box.scrollTop / box.clientHeight);
      if (i !== DK.idx && i >= 0 && i < DK.list.length) dkJump(i, true);
    }, 120);
  }
  /** The slide changes: the bar and the cards, a beep on an automatic turn, the recorder is told. */
  function dkSetCur(i, withBeep, fromScroll, source) {
    if (!DK.list.length) return;
    const was = DK.list[DK.idx] && DK.list[DK.idx].n;
    DK.idx = i;
    if (!(i in DK.enter)) DK.enter[i] = DK.elapsed;
    DK.entryLag = DK.elapsed + DK.offset - DK.cs[i];
    if (withBeep) dkBeep('go');
    dkMark();
    if (!fromScroll) dkShowCard(i);
    const n = DK.list[i].n;
    if (n !== was || source) {
      S.ui.present.index = curIdx();
      post('setting', { key: 'slide', value: n + '|' + (source || 'manual') });
    }
    dkAdvice(); dkUpdate();
  }
  function dkJump(i, fromScroll, source) {
    if (!DK.list.length) return;
    i = Math.max(0, Math.min(DK.list.length - 1, i));
    if (DK.auto) DK.offset = DK.cs[i] - DK.elapsed;
    dkSetCur(i, false, fromScroll, source);
  }
  function dkStartStop() {
    if (DK.finished || !DK.list.length) return;
    DK.running = !DK.running; DK.last = performance.now();
    if (DK.running) { dkBeep('go'); if (!(DK.idx in DK.enter)) DK.enter[DK.idx] = DK.elapsed; }
    dkUpdate();
  }
  function dkNext() {
    if (!DK.running && !DK.finished && DK.elapsed === 0 && DK.idx === 0) { dkStartStop(); dkSetCur(0, false, false, 'manual'); return; }
    if (DK.idx >= DK.list.length - 1) { dkFinish(); return; }
    dkJump(DK.idx + 1);
  }
  function dkReset() {
    Object.assign(DK, { running: false, elapsed: 0, offset: 0, enter: {}, warned: {}, finished: false, entryLag: 0 });
    const w = $('dkWrap'); if (w) w.classList.remove('on');
    dkSetCur(0, false, false);
  }
  function dkFinish() {
    DK.running = false; DK.finished = true;
    const d = T().dk, w = $('dkWrap'); if (!w) return;
    const keys = Object.keys(DK.enter).map(Number).sort((a, b) => a - b);
    const rows = keys.map((i, j) => {
      const end = j + 1 < keys.length ? DK.enter[keys[j + 1]] : DK.elapsed, act = end - DK.enter[i], df = act - DK.list[i].b;
      return `<tr><td>${DK.list[i].n}</td><td class="t">${esc(DK.list[i].title)}</td><td class="r">${clock(DK.list[i].b)}</td><td class="r">${clock(act)}</td><td class="r ${df > 8 ? 'bad' : df < -8 ? 'ok' : ''}">${df > 0 ? '+' : df < 0 ? '-' : ''}${clock(df)}</td></tr>`;
    }).join('');
    const dd = DK.elapsed - DK.min * 60;
    w.innerHTML = `<div class="dk-row"><b style="flex:1">${esc(d.done)}</b><button class="dk-b" type="button" data-act="dk-close">${esc(d.close)}</button></div>
      <div class="dk-lab">${esc(d.total({ a: clock(DK.elapsed), b: clock(DK.min * 60), d: (dd > 0 ? d.over : d.spare) + ' ' + clock(dd) }))}</div>
      <table><tr><th>${esc(d.slide)}</th><th>${esc(d.title)}</th><th class="r">${esc(d.plan)}</th><th class="r">${esc(d.fact)}</th><th class="r">${esc(d.diff)}</th></tr>${rows}</table>`;
    w.classList.add('on'); dkUpdate();
  }
  function dkTick() {
    if (!withSlides() || !DK.list.length) return;
    if (DK.running) {
      const n = performance.now(); DK.elapsed += (n - DK.last) / 1000; DK.last = n;
      const v = DK.elapsed + DK.offset;
      if (v >= DK.total && DK.auto) { dkFinish(); return; }
      if (DK.auto) { const ni = dkSlideAt(v); if (ni !== DK.idx) dkSetCur(ni, true, false); }
      const rem = DK.ce[DK.idx] - v;
      if (rem <= 10 && rem > 0 && !DK.warned[DK.idx]) { DK.warned[DK.idx] = 1; dkBeep('warn'); }
    }
    dkUpdate();
  }
  setInterval(() => guard('deckTick', dkTick), 250);
  /** The split view: the window grows twice as wide on the slides side (as in 0.7.5), the slide cards move next to the tips. */
  function dkApplySplit(want) {
    const app = $('app'), el = $('present');
    app.classList.toggle('pm-swap', DK.swap);
    if (want === DK.isSplit) return false;
    DK.isSplit = want;
    app.classList.toggle('pm-split', want);
    setTimeout(dayFit, 0);   // PB-376: the split view has no two panes
    if (want) app.insertBefore(el, app.firstChild); else $('stream').parentNode.insertBefore(el, $('stream'));
    post('split', { on: want, grow: DK.swap ? 'right' : 'left' });
    if (want) setTimeout(() => dkShowCard(DK.idx), 350);
    return true;
  }
  function renderPresentation() {
    const el = $('present'), t = T(), pm = t.pm;
    if (!presenting()) { dkApplySplit(false); el.hidden = true; el.className = 'present'; DK.sig = ''; return; }
    el.hidden = false;
    if (!S.steps.length) {   // P5 states: no deck yet
      dkApplySplit(false); DK.sig = '';
      el.className = 'present pm-empty';
      el.innerHTML = `<div class="step">${esc(pm.emptyTitle)}</div><div class="say">${esc(pm.emptyText)}</div><div class="ctl"><button class="btn2" type="button" data-act="attach-deck">${esc(pm.attach)}</button></div>`;
      return;
    }
    const keep = dkCur() && dkCur().n;
    dkPlan();
    const moved = dkApplySplit(DK.split);
    el.className = 'present pm dk' + (DK.isSplit ? ' sv' : '');
    const sig = [S.lang, DK.mode, DK.min, DK.isSplit, JSON.stringify(DK.open), DK.list.map((x) => [x.n, x.title, x.who, x.speaker, Math.round(x.b), dkBody(x).length, (x.numbers || []).length, (x.qa || []).length].join('~')).join('|')].join('#');
    if (keep != null) { const i = DK.list.findIndex((x) => x.n === keep); DK.idx = i >= 0 ? i : Math.min(DK.idx, DK.list.length - 1); }
    DK.idx = Math.max(0, Math.min(DK.idx, DK.list.length - 1));
    if (sig !== DK.sig || moved || !$('dkCards')) { DK.sig = sig; dkBuild(); if (DK.isSplit) setTimeout(() => dkShowCard(DK.idx), 30); }
    dkMark(); dkAdvice(); dkUpdate();
  }
  // Kept names: the shortcuts, sync A and the menu use them.
  function goSlide(n, source) { const i = DK.list.findIndex((x) => x.n === n); if (i >= 0) dkJump(i, false, source); }
  function stepBy(d) { if (!DK.list.length) return; if (d > 0) dkNext(); else dkJump(DK.idx - 1); }
  function add30(n) { S.extra[n] = (S.extra[n] || 0) + 30; post('setting', { key: 'slide_add30', value: String(n) }); render(); }
  let lastPresenting = null;
  function reportPresenting() { const p = presenting() && S.steps.length > 0; if (p !== lastPresenting) { lastPresenting = p; post('presenting', { on: p }); } }
  window.addEventListener('resize', () => { if (DK.isSplit) dkShowCard(DK.idx); });

  // ---------- PB-49: the call language (what the recorder listens for) ----------
  const TR_ICON = (n) => `<svg width="${n}" height="${n}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M2.5 3.2c0-.7.5-1.2 1.2-1.2h8.6c.7 0 1.2.5 1.2 1.2v6.1c0 .7-.5 1.2-1.2 1.2H7.2L4.4 13.3V10.5h-.7c-.7 0-1.2-.5-1.2-1.2z"/><path d="M5 5h6M5 7.2h6M5 9.2h3.4" stroke-width="1.2"/></svg>`;
  // Every language the speech model knows, with its English name: the same list as Languages.all (Languages.swift; a test
  // compares the two). The names shown come from Intl.DisplayNames in the interface language, these are the fallback.
  const LANG_ALL = ('af Afrikaans|sq Albanian|am Amharic|ar Arabic|hy Armenian|as Assamese|az Azerbaijani|ba Bashkir|eu Basque|be Belarusian|bn Bengali|bs Bosnian|br Breton|bg Bulgarian|my Burmese|yue Cantonese|ca Catalan|zh Chinese|hr Croatian|cs Czech|da Danish|nl Dutch|en English|et Estonian|fo Faroese|fi Finnish|fr French|gl Galician|ka Georgian|de German|el Greek|gu Gujarati|ht Haitian Creole|ha Hausa|haw Hawaiian|he Hebrew|hi Hindi|hu Hungarian|is Icelandic|id Indonesian|it Italian|ja Japanese|jw Javanese|kn Kannada|kk Kazakh|km Khmer|ko Korean|lo Lao|la Latin|lv Latvian|ln Lingala|lt Lithuanian|lb Luxembourgish|mk Macedonian|mg Malagasy|ms Malay|ml Malayalam|mt Maltese|mi Maori|mr Marathi|mn Mongolian|ne Nepali|no Norwegian|nn Norwegian Nynorsk|oc Occitan|ps Pashto|fa Persian|pl Polish|pt Portuguese|pa Punjabi|ro Romanian|ru Russian|sa Sanskrit|sr Serbian|sn Shona|sd Sindhi|si Sinhala|sk Slovak|sl Slovenian|so Somali|es Spanish|su Sundanese|sw Swahili|sv Swedish|tl Tagalog|tg Tajik|ta Tamil|tt Tatar|te Telugu|th Thai|bo Tibetan|tr Turkish|tk Turkmen|uk Ukrainian|ur Urdu|uz Uzbek|vi Vietnamese|cy Welsh|yi Yiddish|yo Yoruba').split('|').map((x) => { const i = x.indexOf(' '); return [x.slice(0, i), x.slice(i + 1)]; });
  const LANG_UK = { uk: 'українська', en: 'англійська' };
  const intlName = (c, inLang) => { try { const n = new Intl.DisplayNames([inLang], { type: 'language' }).of(c); return n && n.toLowerCase() !== c ? n : ''; } catch (e) { return ''; } };
  const langNameCache = {};
  function langName(c) {
    const k = S.lang + ':' + c; if (langNameCache[k]) return langNameCache[k];
    const f = LANG_ALL.find((x) => x[0] === c);
    return (langNameCache[k] = intlName(c, S.lang) || (S.lang === 'uk' && LANG_UK[c]) || (f ? f[1] : String(c).toUpperCase()));
  }
  const capFirst = (x) => x.charAt(0).toLocaleUpperCase(S.lang) + x.slice(1);
  const langNames = (list) => list.map(langName).join(' + ');   // lower case in UK mid-sentence; the menu rows capitalise on their own
  const sameLangs = (a, b) => a.length === b.length && a.every((x) => b.indexOf(x) >= 0);
  /** What the recorder listens for: its status echo (langs, me_lang), else what the app pushed at the start of the call. */
  function callLangNow() {
    const st = (feed && feed.status) || {}, seed = S.callLangSeed || { langs: [], main: '', cands: [] };
    let langs = Array.isArray(st.langs) && st.langs.length ? st.langs.slice() : seed.langs.slice();
    const main = st.me_lang || seed.main || langs[0] || '';
    if (!langs.length && main) langs = [main];
    if (main && langs.indexOf(main) > 0) { langs.splice(langs.indexOf(main), 1); langs.unshift(main); }
    if (seed.langs.length > 1 || !S.startLangs) S.startLangs = seed.langs.length ? seed.langs.slice() : (S.startLangs || []);   // the Start Call set outlives the recorder's echo
    return { langs, main, cands: S.startLangs.concat(seed.cands) };
  }
  /** The chip shows a switch at once; the status echo confirms it, or after 4 s it goes back. */
  const MAX_CALL_LANGS = 5;   // the recorder's call_lang handler takes up to five codes (a Start Call set), the menu lets you tick as many
  const validCallLangs = (l) => l.length >= 1 && l.length <= MAX_CALL_LANGS && l.every((c) => /^[a-z]{2,3}$/.test(c)) && new Set(l).size === l.length;
  /** The sidecar's ack of a setting ({kind: 'ack', key, value}): the tips language it applied is the confirmed one. */
  function consumeAck() {
    const all = (feed && feed.acks) || {}, seen = S.ackSeen || (S.ackSeen = {});
    Object.keys(all).forEach((k) => {
      const a = all[k]; if (seen[k] === a.n) return; seen[k] = a.n;
      if (k !== 'tips_lang') return;
      if (!S.tipsLang) S.tipsLang = { meeting: '', langs: [], current: '' };   // PB-381: Windows sends no setTipsLang, the engine's ack is the truth there too
      S.tipsLang.current = String(a.value);
      if (S.ui.tipsPending && S.ui.tipsPending.l === S.tipsLang.current) S.ui.tipsPending = null;
    });
  }
  /** The tips language the sidecar acknowledged. */
  const tipsConfirmed = () => (S.tipsLang && S.tipsLang.current) || '';
  /** The tips language the app last asked for: an unanswered pick counts, so a quick second switch compares against it. */
  const tipsWanted = () => (S.ui.tipsPending && S.ui.tipsPending.l) || (S.tipsLang && S.tipsLang.current) || '';
  function langShown() {
    consumeAck();
    const cl = callLangNow(), p = S.ui.langPending;
    if (p && !p.demo && sameLangs(p.langs, cl.langs) && p.main === cl.main) {
      S.ui.langPending = null;
      if (p.tips && (tipsWanted() !== p.tips || tipsConfirmed() !== p.tips)) {   // tips follow only once the recorder confirmed; the toast waits for the matching tips ack
        S.ui.comboWait = { names: langNames(p.langs), tips: p.tips, at: Date.now() };
        if (!(S.ui.tipsPending && S.ui.tipsPending.l === p.tips)) tipsLangSet(p.tips);
      }
      else showToast({ text: T().cl.ok(langNames(p.langs), p.tips ? langNames([p.tips]) : ''), kind: 'ok', at: Date.now() });
    }
    else if (p && Date.now() - p.at > 4000) { S.ui.langPending = null; showToast({ text: T().cl.fail, kind: 'warn', at: Date.now() }); }
    const w = S.ui.comboWait;
    // the combined toast waits until no tips request is in flight: an older ack could still overtake it
    if (w && S.tipsLang && S.tipsLang.current === w.tips && !S.ui.tipsPending) { S.ui.comboWait = null; showToast({ text: T().cl.ok(w.names, langNames([w.tips])), kind: 'ok', at: Date.now() }); }
    else if (w && Date.now() - w.at > 4000) { S.ui.comboWait = null; showToast({ text: T().cl.tipsFail, kind: 'warn', at: Date.now() }); }
    const tp = S.ui.tipsPending;
    if (tp && Date.now() - tp.at > 4000) { S.ui.tipsPending = null; if (!w) showToast({ text: T().cl.tipsFail, kind: 'warn', at: Date.now() }); }   // no ack: drop the pick and say so
    const q = S.ui.langPending;
    if (!q && S.ui.langQueued) { const v = S.ui.langQueued; S.ui.langQueued = null; setTimeout(() => guard('langQueued', () => pickLang(v, true)), 0); }   // a pick made while one was unanswered goes out now
    return q ? { langs: q.langs, main: q.main, pending: true, cands: cl.cands } : { langs: cl.langs, main: cl.main, pending: false, cands: cl.cands };
  }
  const lc = (c) => c === 'uk' ? 'UA' : c.toUpperCase();     // UA as in the main window (CallLanguagePick)
  const langCode = (l) => l.langs.length >= 3 ? lc(l.main) + '+' + (l.langs.length - 1) : l.langs.map(lc).join('+');
  const liveNow = () => S.call.state !== 'ready' && S.call.state !== 'ended';
  function renderLangSwitch() {
    const b = $('langBtn'), l = langShown(), t = T().cl, off = !!(S.sys && S.sys.kind === 'notRecording');
    const idle = !liveNow();
    b.hidden = idle;   // 23.12 (owner): always there while a call is live, also before the app or the recorder said which language it is
    if (idle) { S.ui.langMenu = false; renderLangMenu(); renderLangLine(null); return; }
    const names = langNames(l.langs), mixed = l.langs.length >= 2, known = !!l.main;
    b.innerHTML = `<span class="lc">${esc(known ? langCode(l) : t.pick)}</span><span class="car" aria-hidden="true">▾</span>`;
    b.classList.toggle('pending', l.pending);
    b.disabled = off;
    if (l.pending) b.setAttribute('aria-busy', 'true'); else b.removeAttribute('aria-busy');
    if (off) S.ui.langMenu = false;
    b.setAttribute('aria-expanded', String(!!S.ui.langMenu));
    b.title = off ? t.off : !known ? t.head : (mixed ? t.tipMixed(names) : t.tip(names)) + (S.call.paused ? ' ' + t.resume : '');
    b.setAttribute('aria-label', off ? t.off : known ? t.aria(names) : t.head);
    renderLangMenu(l);
    renderLangLine(langLineNow(l));
  }

  // 23.12 (owner): "This call is in English" for the first seconds of a call, with Change and close
  const LANG_LINE_MS = 16000;
  /** The languages to name on the start line, or null: shown once per call, never next to "Sounds like Ukrainian". */
  function langLineNow(l) {
    const at = S.call.startedAt, age = at ? Date.now() - at : Infinity;
    if (!liveNow() || !l.main || age < 0 || age >= LANG_LINE_MS || S.ui.langLineClosed === at || langOfferNow() || (S.sys && S.sys.kind === 'notRecording')) return null;
    if (S.ui.langLineTimer !== at) { S.ui.langLineTimer = at; setTimeout(render, LANG_LINE_MS - age + 50); }
    return l.langs;
  }
  const langLineBtns = (cls, x) => `<button class="${cls}" type="button" data-act="lang-line-change">${esc(T().cl.change)}</button><button class="${cls} ${x}" type="button" data-act="lang-line-close" aria-label="${esc(T().close)}" title="${esc(T().close)}">×</button>`;
  const langLineText = (langs) => esc(T().cl.now('\u0000')).replace('\u0000', `<b>${esc(langNames(langs))}</b>`);
  function renderLangLine(langs) {
    let el = $('langLine');
    if (!el) {
      if (!langs) return;
      const bar = document.querySelector('header.bar'); if (!bar) return;
      el = document.createElement('section'); el.id = 'langLine'; el.className = 'sys langline'; el.setAttribute('role', 'status');
      bar.parentNode.insertBefore(el, bar.nextSibling);
    }
    el.hidden = !langs;
    const html = langs ? `<div class="strip"><span class="st">${langLineText(langs)}</span>${langLineBtns('sbtn', 'x')}</div>` : '';
    if ((el.dataset.html || '') !== html) { el.innerHTML = html; el.dataset.html = html; }
  }

  // 23.12 (owner): the whole list with a search, several ticked at once. The ticks are a draft: Done (or a click outside)
  // sends them as one call_lang through pickLang, Esc drops them, "Only this" switches in one click.
  function openLangMenu() {
    const l = langShown(), draft = l.langs.slice();
    const near = draft.concat(S.startLangs || [], l.cands || [], ['en', 'uk']).filter((c, i, a) => /^[a-z]{2,3}$/.test(c) && a.indexOf(c) === i);
    S.ui.langMenu = true;
    S.ui.langDraft = { langs: draft, was: draft.join('+'), top: near, q: '' };
    $('langMenu').dataset.lang = '';   // a fresh box: empty search, the list at its top
  }
  function showLangMenu() { openLangMenu(); render(); const f = $('langFind'); if (f && S.ui.langMenu) f.focus(); }
  function closeLangMenu(apply) {
    const d = S.ui.langDraft, open = S.ui.langMenu;
    S.ui.langMenu = false; S.ui.langDraft = null;
    if (open && apply && d && d.langs.length && d.langs.join('+') !== d.was) { pickLang(d.langs.join('+')); return; }
    render();
  }
  function langToggle(c) {
    const d = S.ui.langDraft; if (!d) return;
    const i = d.langs.indexOf(c);
    if (i >= 0) d.langs.splice(i, 1); else if (d.langs.length < MAX_CALL_LANGS) d.langs.push(c); else return;
    renderLangMenu();
  }
  function langMakeMain(c) {
    const d = S.ui.langDraft; if (!d || d.langs.indexOf(c) < 0) return;
    d.langs = [c].concat(d.langs.filter((x) => x !== c)); renderLangMenu();
  }
  // PB-381 (owner 24.12): "Tips in" opens the same list and search for the tips language alone, for any call
  /** The tips language shown now: a pick on its way, else the confirmed one, else the call's main language. */
  function tipsShown(l) { const p = S.ui.tipsPending; return (p && Date.now() - p.at < 4000 ? p.l : tipsConfirmed()) || l.main; }
  function langTipsMode(on) {
    const d = S.ui.langDraft; if (!d) return;
    d.tips = on; d.q = ''; $('langFind').value = ''; renderLangMenu(); $('langList').scrollTop = 0;
    const f = on ? $('langFind') : $('langTips').querySelector('[data-act="lang-tips-open"]'); if (f) f.focus();
  }
  function tipsRow(c, cur) {
    const on = c === cur;
    return `<div class="lrow"><button type="button" class="lpick one" role="radio" aria-checked="${on}" data-act="lang-tips-pick" data-c="${c}"><span class="bx" aria-hidden="true">${on ? '✓' : ''}</span><span>${esc(capFirst(langName(c)))}</span></button></div>`;
  }
  let langIndex = null;   // what the search reads: the name in the interface language, in English and in the language itself, the code
  function langFind(q) {
    const key = S.lang;
    if (!langIndex || langIndex.key !== key) langIndex = { key, rows: LANG_ALL.map(([c, en]) => ({ c, name: langName(c), hay: [langName(c), en, intlName(c, c), c].join('\n').toLowerCase() })).sort((a, b) => a.name.localeCompare(b.name, S.lang)) };
    const v = q.trim().toLowerCase();
    if (!v) return langIndex.rows.map((r) => r.c);
    const starts = (r) => r.hay.split('\n').some((x) => x.startsWith(v));
    const hit = langIndex.rows.filter((r) => r.hay.includes(v));
    return hit.filter(starts).concat(hit.filter((r) => !starts(r))).map((r) => r.c);
  }
  function langRow(c, near) {
    const t = T().cl, d = S.ui.langDraft, i = d.langs.indexOf(c), on = i >= 0, full = !on && d.langs.length >= MAX_CALL_LANGS, name = capFirst(langName(c));
    const side = on ? (d.langs.length < 2 ? '' : i === 0 ? `<span class="lmain">${esc(t.main)}</span>` : `<button type="button" class="lside" data-act="lang-main" data-c="${c}" aria-label="${esc(t.makeMain + ': ' + name)}">${esc(t.makeMain)}</button>`)
      : `<button type="button" class="lside${near ? '' : ' far'}" data-act="lang-set" data-v="${c}" aria-label="${esc(t.only + ': ' + name)}">${esc(t.only)}</button>`;
    return `<div class="lrow"><button type="button" class="lpick" role="checkbox" aria-checked="${on}"${full ? ' disabled' : ''} data-act="lang-tog" data-c="${c}"><span class="bx" aria-hidden="true">${on ? '✓' : ''}</span><span>${esc(name)}</span></button>${side}</div>`;
  }
  function renderLangMenu(l) {
    const m = $('langMenu'), t = T().cl;
    m.hidden = !S.ui.langMenu;
    if (!S.ui.langMenu) { m.innerHTML = ''; m.dataset.lang = ''; S.ui.langDraft = null; return; }
    if (!S.ui.langDraft) openLangMenu();
    l = l || langShown();
    const d = S.ui.langDraft;
    if (m.dataset.lang !== S.lang) {   // the frame is drawn once, so the search keeps its text and caret while the call redraws the window
      m.dataset.lang = S.lang; 
      m.innerHTML = `<div class="mh" role="presentation" id="langHead"></div><input id="langFind" type="text" autocomplete="off" spellcheck="false" placeholder="${esc(t.find)}" aria-label="${esc(t.find)}">`
        + '<div class="llist" id="langList"></div><div id="langTips"></div><div class="lfoot"><span class="foot" id="langFoot"></span><button type="button" class="ldone" data-act="lang-done" id="langDone"></button></div>';
      $('langFind').value = d.q;
    }
    const put = (el, html) => { if (el.dataset.html !== html) {
      const had = el.contains(document.activeElement) ? document.activeElement : null, top = el.scrollTop;
      const key = had && [had.dataset.act, had.dataset.c || had.dataset.v || had.dataset.l];
      el.innerHTML = html; el.dataset.html = html; el.scrollTop = top;
      if (key) { const f = el.querySelector(`[data-act="${key[0]}"][data-c="${key[1]}"],[data-act="${key[0]}"][data-l="${key[1]}"]`) || el.querySelector(`[data-c="${key[1]}"]`); if (f) f.focus(); }
    } };
    m.setAttribute('aria-label', d.tips ? t.tipsHead : t.head); $('langHead').textContent = d.tips ? t.tipsHead : t.head;
    const q = d.q.trim(), found = langFind(q), curTips = tipsShown(l);
    const near = l.langs.concat(curTips || [], d.top).filter((c, i, a) => a.indexOf(c) === i);
    const rows = d.tips ? (q ? found.map((c) => tipsRow(c, curTips)).join('') || `<p class="lnone">${esc(t.none)}</p>`
      : near.map((c) => tipsRow(c, curTips)).join('') + `<div class="lhead">${esc(t.all)}</div>` + found.filter((c) => near.indexOf(c) < 0).map((c) => tipsRow(c, curTips)).join(''))
      : q ? found.map((c) => langRow(c, true)).join('') || `<p class="lnone">${esc(t.none)}</p>`
      : d.top.map((c) => langRow(c, true)).join('') + `<div class="lhead">${esc(t.all)}</div>` + found.filter((c) => d.top.indexOf(c) < 0).map((c) => langRow(c, false)).join('');
    put($('langList'), rows);
    let tipsHtml = '';
    if (l.main && !d.tips) {
      // PB-381 (owner 24.12): any call: its languages (up to 3) and the picked one as buttons, More opens the whole list
      const tips = l.langs.slice(0, 3).concat(curTips).filter((c, i, a) => a.indexOf(c) === i);
      tipsHtml = `<div class="tipsin" role="radiogroup" aria-label="${esc(t.tipsIn)}"><span>${esc(t.tipsIn)}</span>` + tips.map((c) => `<button type="button" role="radio" aria-checked="${curTips === c}" data-act="tips-lang-set" data-l="${c}">${c.toUpperCase()}</button>`).join('') + `<button type="button" class="tmore" data-act="lang-tips-open" aria-label="${esc(t.tipsMoreAria)}">${esc(t.tipsMore)}</button></div>`;
    }
    put($('langTips'), tipsHtml);
    $('langList').setAttribute('role', d.tips ? 'radiogroup' : 'group'); $('langList').setAttribute('aria-label', d.tips ? t.tipsHead : t.head);
    $('langFoot').textContent = d.tips ? t.tipsFoot : !d.langs.length ? t.pickOne : d.langs.length >= MAX_CALL_LANGS ? t.max(MAX_CALL_LANGS) : t.foot;
    $('langDone').textContent = d.tips ? t.back : t.done; $('langDone').disabled = !d.tips && !d.langs.length;
    const r = (WIN ? $('moreBtn') : $('langBtn')).getBoundingClientRect(), room = window.innerHeight - Math.round(r.bottom + 6) - 8;
    m.style.top = Math.round(r.bottom + 6) + 'px';
    m.style.maxHeight = Math.max(80, Math.min(room, 440)) + 'px';   // short windows: the list scrolls, the search and Done stay
    m.style.left = Math.max(8, Math.min(Math.round(r.left), window.innerWidth - m.offsetWidth - 8)) + 'px';
  }
  /** A tips language pick shows at once, but the native acknowledgement (setTipsLang) decides; after 4 s an unanswered pick goes back. */
  function tipsLangSet(c, byHand) {
    if (byHand) S.ui.tipsHand = c;
    S.ui.tipsPending = { l: c, at: Date.now() };
    post('setting', { key: 'tips_lang', value: c });
    setTimeout(render, 4100);
  }
  function pickLang(v, fromQueue) {
    const langs = v.split('+'), main = langs[0], cl = callLangNow();
    S.ui.langMenu = false; S.ui.langDraft = null;
    if (!validCallLangs(langs)) { showToast({ text: T().cl.fail, kind: 'warn', at: Date.now() }); render(); return; }
    if (S.ui.langPending && !S.ui.langPending.demo && !fromQueue) {   // the recorder has not answered yet: a second write could be confirmed by the old echo, so it waits its turn
      S.ui.langQueued = v; render(); const b = $(WIN ? 'moreBtn' : 'langBtn'); if (b && !b.hidden) b.focus(); return;
    }
    const same = sameLangs(langs, cl.langs) && main === cl.main && !S.ui.langPending;
    // PB-381: a tips language picked by hand outside the call's languages is the PM's own choice: the call language never resets it
    const own = !!S.ui.tipsHand && S.ui.tipsHand === tipsWanted() && cl.langs.indexOf(S.ui.tipsHand) < 0;
    if (same && !own && langs.length === 1 && main && tipsConfirmed() !== main && !S.ui.tipsPending) {   // reselecting the current language retries a tips switch that failed
      S.ui.comboWait = { names: langNames(langs), tips: main, at: Date.now() };
      tipsLangSet(main);
    }
    if (!same) {
      S.ui.langPending = { value: v, langs, main, at: Date.now() };
      S.ui.comboWait = null;   // a superseded switch must not toast when its late tips ack arrives
      post('setting', { key: 'call_lang', value: v });
      // tips follow the main language of a one-language call; a mixed call keeps its tips language, and so does a hand pick outside the call
      if (!own && langs.length === 1 && main && (tipsWanted() !== main || tipsConfirmed() !== main)) S.ui.langPending.tips = main;
      setTimeout(render, 4100);
    }
    render(); const b = $(WIN ? 'moreBtn' : 'langBtn'); if (b && !b.hidden) b.focus();
  }
  function transcriptShown() { if (isDay()) return dayTab() === 'transcript' && !(S.ui.dayTwo && S.ui.dayHide); return S.ui.sheet === 'transcript' || !!((paneShown() || S.ui.paneGrown) && S.ui.paneTab === 'transcript'); }
  function toggleTranscript() {
    if (S.view === 'card') { cardTranscript(); return; }
    if (S.ui.sheet === 'transcript') { S.ui.sheet = null; render(); return; }
    if (transcriptShown()) { closePane(); return; }   // a second click closes it (Daybook: back to Tips)
    openTab('transcript');
  }
  /** The card's transcript icon: expand to the window and show the Transcript tab there. */
  function cardTranscript() { S.ui.paneTab = 'transcript'; S.ui.paneOff = false; S.ui.pendingTr = true; post('expand'); }

  // ---------- 2026-11-10 (owner): the meeting has ended, the call stops in a few seconds (MeetingEndWatch) ----------
  function renderMeetEnd(on) {
    let el = $('meetend');
    if (!el) { el = document.createElement('section'); el.id = 'meetend'; el.className = 'sys meetend'; el.setAttribute('role', 'alert'); const bar = document.querySelector('header.bar'); bar.parentNode.insertBefore(el, bar.nextSibling); }
    el.hidden = !on;
    if (!on) return;
    const t = T().meetEnd;
    el.innerHTML = `<div class="strip"><span class="st">${esc(t.q({ n: S.meetEnd.left }))}</span>
        <button class="sbtn" type="button" data-act="meetend-keep">${esc(t.keep)}</button>
        <button class="sbtn ghostish" type="button" data-act="meetend-stop">${esc(t.stop)}</button></div>`;
  }

  // ---------- PB-267: "Sounds like Ukrainian": the recorder heard another language dominate (status lang_offer) ----------
  /** The open offer, unless the PM already answered it in this window (the recorder's echo can lag a second). */
  function langOfferNow() {
    const o = S.call && S.call.langOffer;
    if (!o) { S.ui.langOfferDone = null; return null; }      // answered and gone (or a new call): nothing to remember
    return !(S.ui.langOfferDone || {})[o.lang] ? o : null;
  }
  function langOfferBtns(o, cls, ghost) {
    const t = T().langOffer, name = langName(o.lang);
    return (o.add ? `<button class="${cls}" type="button" data-act="lang-offer" data-b="add">${esc(t.add({ name }))}</button>` : '')
      + `<button class="${cls}" type="button" data-act="lang-offer" data-b="switch">${esc(t.sw({ name }))}</button>`
      + `<button class="${cls}${ghost}" type="button" data-act="lang-offer" data-b="not_now">${esc(t.later)}</button>`;
  }
  function langOfferCard(o) {
    const q = T().langOffer.q({ name: capFirst(langName(o.lang)) });
    return `<div class="tc-alert tc-ask" role="alertdialog" aria-label="${esc(q)}"><span class="tc-ntext">${esc(q)}</span>${langOfferBtns(o, 'tc-link', ' tc-cancel')}</div>`;
  }
  function renderLangOffer(o) {
    let el = $('langOffer');
    if (!el) {
      const bar = document.querySelector('header.bar'); if (!bar) return;
      el = document.createElement('section'); el.id = 'langOffer'; el.className = 'sys ask'; el.setAttribute('role', 'alertdialog');
      bar.parentNode.insertBefore(el, bar.nextSibling);
    }
    el.hidden = !o;
    if (!o) { el.innerHTML = ''; el.dataset.html = ''; return; }
    const t = T().langOffer, q = t.q({ name: capFirst(langName(o.lang)) });
    const html = `<div class="strip"><span class="st"><b>${esc(q)}</b><span class="ai">${esc(t.info)}</span></span>${langOfferBtns(o, 'sbtn', ' ghostish')}</div>`;
    el.setAttribute('aria-label', q);
    if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
  }
  /** Add and Switch go out as the usual call_lang (the live switch, remembered for the project's next call, PB-266);
   *  the answer itself tells the recorder which offer it was, so it is asked at most once per language per call. */
  function answerLangOffer(b) {
    const o = langOfferNow(); if (!o) return;
    (S.ui.langOfferDone || (S.ui.langOfferDone = {}))[o.lang] = true;
    if (b === 'add' && o.add) pickLang(o.add);
    else if (b === 'switch') pickLang(o.switch);
    post('setting', { key: 'lang_offer', value: `${b}|${o.lang}` });
    usage('language_offer', { action: b });
    render();
  }

  // ---------- 0.26.0 (block 1): the app's notices (NoticeCenter): {id, level: info|warning|error, text, act?, close} ----------
  function noticeCard(n) {
    const lv = n.level === 'info' ? '' : ' warn';
    return `<div class="tc-alert${lv}" role="${n.level === 'error' ? 'alert' : 'status'}"><span class="tc-ntext">${esc(n.text)}</span>`
      + (n.act ? `<button class="tc-link" type="button" data-act="notice-act">${esc(n.act)}</button>` : '')
      + `<button class="tc-link tc-x" type="button" data-act="notice-close" aria-label="${esc(n.close || 'Close')}" title="${esc(n.close || 'Close')}">×</button></div>`;
  }
  function renderNotice() {
    let el = $('notice');
    if (!el) {
      el = document.createElement('section'); el.id = 'notice'; el.className = 'sys notice';
      const bar = document.querySelector('header.bar'); if (!bar) return;
      bar.parentNode.insertBefore(el, bar.nextSibling);
    }
    const n = S.notice;
    el.hidden = !n;
    if (!n) { el.innerHTML = ''; return; }
    el.className = 'sys notice lv-' + (n.level || 'info');
    el.setAttribute('role', n.level === 'error' ? 'alert' : 'status');
    el.innerHTML = `<div class="strip"><span class="st">${esc(n.text)}</span>`
      + (n.act ? `<button class="sbtn" type="button" data-act="notice-act">${esc(n.act)}</button>` : '')
      + `<button class="sbtn ghostish" type="button" data-act="notice-close" aria-label="${esc(n.close || 'Close')}">${esc(n.close || 'Close')}</button></div>`;
  }

  // ---------- 0.26.0 (block 2): a question to the PM (AskCenter): {id, text, info, buttons: [{id, label, role}]} ----------
  function askBtnsCard(a) {
    return (a.buttons || []).map((b) => `<button class="tc-link${b.role === 'danger' ? ' tc-danger' : b.role === 'cancel' ? ' tc-cancel' : ''}" type="button" data-act="ask-b" data-b="${esc(b.id)}">${esc(b.label)}</button>`).join('');
  }
  function askCard(a) {
    return `<div class="tc-alert tc-ask" role="alertdialog" aria-label="${esc(a.text)}"><span class="tc-ntext">${esc(a.text)}</span>${askBtnsCard(a)}</div>`;
  }
  function renderAsk() {
    // 0.26.2: own id. 'ask' is the question form at the bottom: taking it emptied the form, renderNow then failed
    // on askLbl and the side panel (Transcript, On me, Brief) and the sheet were never drawn.
    let el = $('askStrip');
    if (!el) {
      const bar = document.querySelector('header.bar'); if (!bar) return;
      el = document.createElement('section'); el.id = 'askStrip'; el.className = 'sys ask'; el.setAttribute('role', 'alertdialog');
      bar.parentNode.insertBefore(el, bar.nextSibling);
    }
    const a = S.ask;
    el.hidden = !a;
    if (!a) { el.innerHTML = ''; return; }
    el.setAttribute('aria-label', a.text);
    el.innerHTML = `<div class="strip"><span class="st"><b>${esc(a.text)}</b>${a.info ? `<span class="ai">${esc(a.info)}</span>` : ''}</span>`
      + (a.buttons || []).map((b) => `<button class="sbtn${b.role === 'danger' ? ' danger' : b.role === 'cancel' ? ' ghostish' : ''}" type="button" data-act="ask-b" data-b="${esc(b.id)}">${esc(b.label)}</button>`).join('')
      + '</div>';
  }
  function answerAsk(b) {
    if (!S.ask) return;
    post('ask-answer', { id: S.ask.id, b });   // PB-194: not 'ask' (the typed question), the Swift switch ran that case first
    S.ask = null; render();
  }

  // ---------- 0.8.5 recording problems (P8; rules/recording.yaml) ----------
  function renderSys(on) {
    let el = $('sys');
    if (!el) { el = document.createElement('section'); el.id = 'sys'; el.className = 'sys'; el.setAttribute('role', 'alert'); const bar = document.querySelector('header.bar'); bar.parentNode.insertBefore(el, bar.nextSibling); }
    el.hidden = !on;
    if (!on) { S.ui.sysOpen = null; return; }
    const t = T().sys, s = S.sys, no = s.kind === 'notRecording';
    // 2026-11-02 (owner): the red strip stays, but it no longer hides the brief and the tips: a pause or a long
    // monologue of the PM is not a broken call. Details open on a click (open by default only when nothing records).
    const open = S.ui.sysOpen == null ? no : S.ui.sysOpen;
    const meter = (label, v) => `<div class="lv"><span>${esc(label)}</span><span class="bar"><i style="width:${Math.round(Math.max(0, Math.min(1, v)) * 100)}%"></i></span></div>`;
    el.innerHTML = `<div class="strip"><span class="st">${esc(no ? t.notRecording : t.noOther)}</span>
        <button class="sbtn" type="button" data-act="${no ? 'sys-restart' : 'sys-check'}">${esc(no ? t.restart : t.check)}</button>
        <button class="sbtn ghostish" type="button" data-act="sys-more" aria-expanded="${open}">${esc(open ? t.hideDetails : t.details)}</button></div>
      ${open ? `<div class="body"><div class="step">${esc(no ? t.noAudio : t.noOtherTitle)}</div><div class="say">${esc(no ? t.noAudioWhy : t.noOtherWhy)}</div>
      <div class="levels">${meter(t.mic, s.mic)}${meter(t.call, s.call)}</div>
      <div class="meta">${esc(no ? t.noAudioFoot({ t: s.at || '' }) : t.noOtherFoot)}</div></div>` : ''}`;
  }

  // ---------- 0.8.5 after the call (P7) ----------
  function renderAfter(af) {
    const a = S.after, t = T().after, dr = a.draft || {};
    if (document.activeElement && af.contains(document.activeElement) && /^(TEXTAREA|INPUT)$/.test(document.activeElement.tagName) && !dr.busy && af.dataset.body === (dr.body || '')) return;   // the PM is typing
    af.className = 'after full';
    af.dataset.body = dr.body || '';
    const list = (xs, mark) => xs.map((x) => `<li><span class="mk">${mark}</span>${esc(x)}</li>`).join('');
    const people = a.people || '';
    af.innerHTML = `
      <div class="kind">${esc(t.window)}</div>
      <h2>${esc(a.title || '')}</h2>
      <div class="meta">${esc(t.meta({ when: a.when, dur: a.dur, people, notion: !!a.notion }))}</div>
      ${a.series ? `<div class="series"><span>${esc(t.series(a.series))}</span><button class="link" type="button" data-act="after" data-item="series">${esc(t.showSeries)}</button></div>` : ''}
      ${(a.decisions || []).length ? `<h3>${esc(t.decisions({ n: a.decisions.length }))}</h3><ul>${list(a.decisions, '✓')}</ul>` : ''}
      ${((a.onMe || []).length || (a.open || []).length) ? `<h3>${esc(t.onYou({ n: (a.onMe || []).length, k: (a.open || []).length }))}</h3><ul>${list(a.onMe || [], '•')}${list(a.open || [], '?')}</ul>` : ''}
      <div class="draft">
        <div class="dh"><b>${esc(t.draft)}</b>${people ? `<span class="meta">${esc(t.draftTo({ people }))}</span>` : ''}</div>
        ${dr.busy ? `<div class="meta">${esc(t.writing)}</div>` : ''}
        ${dr.error ? `<div class="meta err">${esc(dr.error)}</div>` : ''}
        ${dr.body ? `<input id="afSubject" type="text" value="${esc(dr.subject || '')}" aria-label="Subject">
          <textarea id="afBody" spellcheck="true" rows="9">${esc(dr.body)}</textarea>
          <form class="instr" id="afInstr"><input id="afInstruction" type="text" placeholder="${esc(t.instruct)}" aria-label="${esc(t.instruct)}"><button class="btn2" type="submit" ${dr.busy ? 'disabled' : ''}>${esc(t.rewrite)}</button></form>
          <div class="ctl"><button class="btn1" type="button" data-act="after" data-item="copy">${esc(t.copy)}</button><button class="btn2" type="button" data-act="after" data-item="mail">${esc(t.openMail)}</button><span class="meta">${esc(t.neverSends)}</span></div>`
        : dr.busy ? '' : `<div class="ctl"><button class="btn1" type="button" data-act="after" data-item="write">${esc(t.write)}</button>${a.lessons ? `<span class="meta">${esc(t.lessons({ n: a.lessons }))}</span>` : ''}</div>`}
      </div>
      <div class="ctl foot">${a.notion ? `<button class="btn3" type="button" data-act="after" data-item="notion">${esc(t.openNotion)}</button>` : ''}<button class="btn3" type="button" data-act="after" data-item="callpage">${esc(t.openCall)}</button><span class="spacer"></span><button class="btn2" type="button" data-act="after" data-item="done">${esc(t.done)}</button></div>`;
    const form = $('afInstr');
    if (form) form.onsubmit = (e) => { e.preventDefault(); const v = $('afInstruction').value.trim(); if (!v) return; post('after', Object.assign({ item: 'revise', instruction: v }, draftNow())); };
    const body = $('afBody');
    if (body) body.onblur = () => post('after', Object.assign({ item: 'edited' }, draftNow()));
  }
  function draftNow() { const s = $('afSubject'), b = $('afBody'); return b ? { subject: s ? s.value : '', body: b.value } : {}; }

  /** PB-102: the sheet's Verbatim blocks on top of the Meeting Sheet tab, each folded; Show text opens it to read and scroll like
   *  a teleprompter. A block that failed its copy check says why and shows no text. */
  function renderVerbatim() {
    const t = T(), list = S.verbatim || [];
    if (!list.length) return '';
    const md = window.PacenoteVerbatimHtml || ((x) => `<p>${esc(x)}</p>`);
    return `<div class="vb-list">${list.map((v) => {
      if (!v.ok) return `<div class="vb failed"><div class="vb-head"><span class="vb-title">${esc(v.title)}</span></div><p class="meta vb-err">${esc(v.custom ? t.vb.empty(v.error || '') : t.vb.failed(v.error || ''))}</p></div>`;
      const open = !!S.ui.vbOpen[v.id];
      return `<div class="vb"><div class="vb-head"><span class="vb-title">${esc(v.title)}</span><button class="link" type="button" data-act="vb-toggle" data-id="${esc(v.id)}" aria-expanded="${open}">${esc(open ? t.vb.hide : t.vb.show)}</button></div>`
        + (open ? `<div class="vb-text" data-vb="${esc(v.id)}" tabindex="0" role="region" aria-label="${esc(v.custom ? t.vb.ariaCustom(v.title) : t.vb.aria(v.title))}">${md(v.text)}</div>` : '') + '</div>';
    }).join('')}</div>`;
  }

  function renderBrief() {
    const t = T(), b = S.brief;
    if (S.ui.briefEdit) {
      return `<textarea class="briefedit" id="briefEdit" spellcheck="false">${esc(S.briefText)}</textarea>
        <div class="ctl"><button class="btn1" type="button" data-act="brief-save">${esc(t.save)}</button><button class="btn2" type="button" data-act="brief-cancel">${esc(t.cancel)}</button></div>`;
    }
    if (!b) return renderVerbatim() || `<p class="meta">${esc(t.noBriefYet)}</p>`;
    const sections = S.ui.briefFull ? b.sections : (b.sections || []).filter((s) => /live essentials|needs confirmation|увага|розбіжність|ключове|checklist|red lines|червон/i.test(s.title));
    const selected = sections.length ? sections : (b.sections || []).slice(0, 2);
    const toggle = `<button class="link" type="button" data-act="brief-full">${S.lang === 'uk' ? (S.ui.briefFull ? 'Короткий Meeting Sheet' : 'Повний Meeting Sheet і джерела') : (S.ui.briefFull ? 'Live essentials' : 'Full Meeting Sheet and sources')}</button>`;
    return renderVerbatim() + toggle + `<div class="brief">${b.goal ? `<p><b>${esc(b.goal)}</b></p>` : ''}${selected.map((s) => `<h3>${esc(s.title)}</h3><ul>${(S.ui.briefFull ? s.items : s.items.slice(0, 5)).map((i, k) => (s.fulls || [])[k]
      ? `<li class="pt"><details data-pt="${esc('brief:' + s.title + ':' + k)}"${S.ui.openPts['brief:' + s.title + ':' + k] ? ' open' : ''}><summary>${esc(i)}</summary><p>${esc(s.fulls[k])}</p></details></li>`
      : `<li>${esc(i)}</li>`).join('')}</ul>`).join('')}</div>
      ${S.briefText ? `<div><button class="link" type="button" data-act="brief-edit">${esc(t.edit)}</button></div>` : ''}`;
  }

  /** 0.8.5 (owner): a line given to a person shows that person's side; nobody known = grey, like Speaker N. */
  function sideOfName(n) {
    const sp = Object.values(S.speakers).find((x) => x && x.name && x.name === n);
    const side = (sp && sp.side) || (S.rosterSide && S.rosterSide[n]) || '';
    return side === 'client' ? 'client' : side === 'team' ? 'team' : 'unknown';
  }
  // 0.8.6 (F): the speakers block lives in speakers.js (shared with the tests).
  const SPK = window.PacenoteSpeakers;
  const speakerList = () => SPK.list(S);
  const cardVoice = (list) => SPK.cardVoice(S, list);
  const speakersBlock = () => SPK.block(S, T(), esc);
  function renderPane(root, tab, isSheet) {
    const t = T();
    const openN = openOnMeCount();
    // ask threads (07.12): Questions next to Transcript, On me and Brief
    const tabs = S.deal ? ['transcript', 'questions', 'onme', 'deal', 'brief'] : ['transcript', 'questions', 'onme', 'brief'];   // 0.8.7 (H4): Deal only in Sales mode
    if (tab === 'deal' && !S.deal) tab = 'transcript';
    if (tab === 'brief' && S.ui.briefEdit && root.querySelector('#briefEdit')) return;   // the PM is typing
    if (tab === 'onme' && S.ui.onmeEdit && root.querySelector('#onmeEditInput')) return;   // 0.8.5: an On me line being reworded
    const typing = document.activeElement && (document.activeElement.id === 'spkCardName' || document.activeElement.id === 'onmeAdd') && root.contains(document.activeElement);
    if (typing) return;                                                                         // 0.8.6: the PM is typing a name or a task
    if (tab === 'questions' && document.activeElement && document.activeElement.id === 'thInput' && root.contains(document.activeElement)
        && document.activeElement.value) return;                                                // a follow-up being typed
    const old = root.querySelector('.panebody');
    S.ui.paneScroll = S.ui.paneScroll || {};
    if (old && root.dataset.tab) S.ui.paneScroll[root.dataset.tab] = old.scrollTop;
    const top = S.ui.paneScroll[tab] || 0;
    root.dataset.tab = tab;
    let body = '';
    if (tab === 'transcript') {
      const unknown = Object.entries(S.speakers).find(([sid, s]) => /^S\d+$/i.test(sid) && !s.name);
      const sugBtns = (sid, sp) => (sp.suggestions || []).map((x) => `<button class="sug" type="button" data-act="name-pick" data-sid="${esc(sid)}" data-name="${esc(x.name)}" title="${x.score == null ? esc(T().notByVoice) : Math.round(x.score * 100) + '%'}">${esc(x.name)}</button>`).join('');
      body = !S.transcript.length ? `<p class="tr-empty">${esc(S.call.state === 'ready' ? t.trEmptyReady : t.trEmptyLive)}</p>` : S.transcript.map((l, i) => {
          if (l.marker) return `<div class="tl-mark" role="separator"><span>${esc(t.langMarker(langNames(l.langs)))}</span></div>`;   // PB-49: the recorder's language-switch line
          const sp = S.speakers[l.speakerId] || {};
          const cls = sp.side === 'client' ? 'client' : sp.side === 'team' ? 'team' : 'unknown';
          const named = /^S\d+$/i.test(l.speakerId);
          const fixed = S.ui.lineWho[lineKey(l)];
          const who = esc(fixed || sp.name || sp.label || l.speakerId);
          // 0.8 (owner): a line whose voice was not recognised can be given to a person (recorder: line_who).
          const btn = named ? `<button class="who ${cls}" type="button" data-act="name" data-sid="${esc(l.speakerId)}">${who}</button>`
            : l.speakerId === 'me' ? `<span class="who ${cls}">${who}</span>`
            : `<button class="who ${fixed ? sideOfName(fixed) : 'unknown'}" type="button" data-act="line-who" data-i="${i}" title="${esc(t.lineWhoTip)}">${who}</button>`;
          // 0.8.5 (owner, back from 0.7): any line can be deleted (two clicks) and restored; applied after the stop.
          const k = lineKey(l), gone = !!S.ui.lineDel[k];
          const del = !l.t ? '' : gone
            ? `<button class="ghost" type="button" data-act="line-undel" data-i="${i}">${esc(t.restore)}</button>`
            : `<button class="ghost${S.ui.delArm === k ? ' armed' : ''}" type="button" data-act="line-del" data-i="${i}" title="${esc(t.delTip)}">${esc(S.ui.delArm === k ? t.delConfirm : t.del)}</button>`;
          const mine = !l.t || l.speakerId === 'me' ? '' : `<button class="ghost" type="button" data-act="line-mine" data-i="${i}" title="${esc(t.mineTip)}">${esc(t.mine)}</button>`;
          // PB-30: a line whose speech was in another language says so (the row's " (← fr)" marker or a live translation)
          const trf = l.translatedFrom ? ` <span class="meta trfrom" title="${esc(t.translatedTip)}">${esc(t.translatedFrom({ lang: l.translatedFrom === 'und' ? '' : l.translatedFrom }))}</span>` : '';
          return `<div class="tl${gone ? ' gone' : ''}">${btn}<span class="tx">${esc(l.text)}${trf}</span><span class="hover-acts">${mine}${del}</span></div>`;
        }).join('');
    } else if (tab === 'onme') {
      const item = (o) => S.ui.onmeEdit === o.id
        ? `<div class="onme-item editing"><input id="onmeEditInput" type="text" value="${esc(o.text)}" aria-label="${esc(t.edit)}"><button class="btn1" type="button" data-act="onme-save" data-id="${esc(o.id)}">${esc(t.save)}</button><button class="ghost" type="button" data-act="onme-cancel">${esc(t.cancel)}</button></div>`
        : `<div class="onme-item"><label><input type="checkbox" data-act="onme-toggle" data-id="${esc(o.id)}" ${o.done ? 'checked' : ''}><span><span class="${o.done ? 'struck' : ''}">${esc(o.text)}</span>${o.due ? `<br><span class="meta">${esc(o.due)}</span>` : ''}</span></label>
          <span class="hover-acts"><button class="ghost" type="button" data-act="onme-edit" data-id="${esc(o.id)}">${esc(t.edit)}</button><button class="ghost" type="button" data-act="onme-notmine" data-id="${esc(o.id)}">${esc(t.notMine)}</button></span></div>`;
      // 0.8.6 (D4): items of the register opened before this call and the PM's Notion tasks of this call's project
      const ext = (o) => {
        // 2026-11-03 (owner): items on others sit in their own group by person (no "on X" line), and can be ticked
        const sub = [(o.badge === 'N' || o.badge === 'HS') && o.fromCall ? t.fromACall : '', o.status || '', o.due || '', o.note === 'removed' ? t.notionRemoved : ''].filter(Boolean).join(' · ');
        const rmTip = o.badge === 'HS' ? t.removeTipHS : t.removeTip;
        return `<div class="onme-item ext${o.mine === false ? ' theirs' : ''}" data-id="${esc(o.id)}"><label${o.mine === false ? ` title="${esc(t.theyDid)}"` : ''}><input type="checkbox" data-act="ext-toggle" data-id="${esc(o.id)}" ${o.done ? 'checked' : ''}><span><span class="badge-src">${esc(o.badge || 'CALL')}</span> <span class="${o.done ? 'struck' : ''}">${esc(o.text)}</span>${sub ? `<br><span class="meta">${esc(sub)}</span>` : ''}</span></label>
          <span class="hover-acts">${o.mine === false ? `<button class="ghost" type="button" data-act="ext-mine" data-id="${esc(o.id)}">${esc(t.mine)}</button>` : ''}<button class="ghost" type="button" data-act="ext-remove" data-id="${esc(o.id)}" title="${esc(rmTip)}" aria-label="${esc(rmTip)}">${TRASH}</button></span></div>`;
      };
      const pend = S.minePending.filter((p) => !S.onMe.some((o) => o.from === p.tag)).map((p) => ({ id: 'p:' + p.tag, text: p.text, due: '', done: false }));
      const here = S.onMe.concat(pend);
      const open = S.openItems || [], theirs = open.filter((o) => o.mine === false);
      const groups = [[t.fromThisCall, here.map(item)], [t.openBefore, open.filter((o) => o.mine !== false).map(ext)]];
      if ((S.notionItems || []).length) groups.push([t.notionGroup({ p: S.notionProject || '' }), S.notionItems.map(ext)]);
      if ((S.hubspotItems || []).length) groups.push([t.hubspotGroup({ p: S.hubspotProject || '' }), S.hubspotItems.map(ext)]);   // PB-17
      body = groups.filter(([, rows]) => rows.length).map(([h, rows]) => `<h4 class="grp">${esc(h)}</h4>${rows.join('')}`).join('');
      // 2026-11-03 (owner): "On me · 11" listed other people's promises among mine. They are a separate, folded group
      // by person: useful at a stand-up, never counted as mine.
      if (theirs.length) {
        const left = theirs.filter((o) => !o.done).length, by = {};
        theirs.forEach((o) => { (by[o.owner || '?'] = by[o.owner || '?'] || []).push(o); });
        const openW = S.ui.theirsOpen != null ? S.ui.theirsOpen : !groups.some(([, rows]) => rows.length);
        body += `<button type="button" class="grp-toggle" data-act="theirs-toggle" aria-expanded="${openW}"><h4 class="grp">${esc(t.waitingOthers(left))}</h4><span class="chev">${openW ? '▾' : '▸'}</span></button>`
          + (openW ? `<p class="meta grp-hint">${esc(t.waitingHint)}</p>` + Object.keys(by).map((w) => `<h5 class="who">${esc(w)}</h5>${by[w].map(ext).join('')}`).join('') : '');
      }
      if (!body) body = `<p class="meta">${esc(t.noItems)}</p>`;
      body += `<div class="onme-add"><input id="onmeAdd" type="text" placeholder="${esc(isDay() ? t.day.addTask : t.addOnMe)}" aria-label="${esc(isDay() ? t.day.addTask : t.addOnMe)}"></div>`;
    } else if (tab === 'questions') {
      body = renderThreads();
    } else if (tab === 'deal') {
      body = renderDeal();
    } else if (tab === 'brief') {
      body = renderBrief();
    }
    const paneHTML = `
      <button class="icon-btn close" type="button" data-act="${isSheet ? 'close-sheet' : 'pane-close'}" aria-label="${esc(t.close)}" title="${esc(t.close)}">${ICON.x}</button>
      ${speakersBlock()}
      <div class="tabs" role="tablist" style="margin-right:48px">${tabs.map((k) => `<button class="tab" role="tab" type="button" aria-selected="${k === tab}" data-act="${isSheet ? 'sheet-tab' : 'pane-tab'}" data-tab="${k}">${esc(k === 'onme' ? t.tabs.onme(openN) : k === 'questions' ? t.tabs.questions(S.threadsOpen || 0) : k === 'deal' ? t.deal.tab : t.tabs[k])}${k === 'questions' && threadsUnseen() && !(tab === 'questions') ? `<span class="newdot" title="${esc(t.th.newMark)}" aria-label="${esc(t.th.newMark)}"></span>` : ''}</button>`).join('')}</div>
      <div class="panebody">${body}</div>
      ${tab === 'transcript' ? `<div class="panefoot" title="${esc(t.legend)}"><span class="lgd">${esc(t.legend)}</span>${S.ui.follow ? `<span>${esc(t.following)}</span>` : `<button class="link" type="button" data-act="follow">${esc(t.jump)}</button>`}</div>` : ''}`;
    if (root.dataset.html !== paneHTML) {
      // PB-102: an open Verbatim text keeps where the PM was reading when the pane is drawn again
      root.querySelectorAll('.vb-text[data-vb]').forEach((el) => { S.ui.vbScroll[el.dataset.vb] = el.scrollTop; });
      const keepX = keepScrollX(root);
      root.innerHTML = paneHTML; root.dataset.html = paneHTML;
      keepX();
      root.querySelectorAll('.vb-text[data-vb]').forEach((el) => { el.scrollTop = S.ui.vbScroll[el.dataset.vb] || 0; });
    }
    const pb = root.querySelector('.panebody');
    if (tab === 'transcript' && S.ui.follow) pb.scrollTop = pb.scrollHeight; else pb.scrollTop = top;
    showPicked(root.querySelector('.tabs'), 'tab:' + tab);
    showPicked(root.querySelector('.thtabs'), 'th:' + (tab === 'questions' ? S.ui.threadSel : ''));
    if (tab === 'questions' && paneVisible(root)) markThreadsSeen();
  }

  // 08.12 (owner): the tab rows scroll sideways (wheel or trackpad, no scrollbar); a redraw keeps where they were, and a
  // newly picked tab or question is brought into view
  function keepScrollX(root) {
    const x = {};
    root.querySelectorAll('.tabs, .thtabs').forEach((el) => { x[el.classList.contains('tabs') ? 'tabs' : 'thtabs'] = el.scrollLeft; });
    return () => root.querySelectorAll('.tabs, .thtabs').forEach((el) => { el.scrollLeft = x[el.classList.contains('tabs') ? 'tabs' : 'thtabs'] || 0; });
  }
  function showPicked(row, key) {
    if (!row) return;
    S.ui.pickedShown = S.ui.pickedShown || {};
    const kind = row.classList.contains('tabs') ? 'tabs' : 'thtabs';
    if (S.ui.pickedShown[kind] === key) return;
    S.ui.pickedShown[kind] = key;
    const t = row.querySelector('[aria-selected="true"]'); if (!t) return;
    const a = row.getBoundingClientRect(), r = t.getBoundingClientRect();
    if (r.left < a.left) row.scrollLeft -= a.left - r.left + 8;
    else if (r.right > a.right) row.scrollLeft += r.right - a.right + 8;
  }

  // ---------- ask threads (spec 07.12): the Questions tab, one sub-tab per typed question ----------
  function threadsUnseen() {
    const seen = S.ui.threadSeen || {};
    return (S.threads || []).some((th) => th.finalAt && th.finalAt > (seen[th.id] || 0));
  }
  function markThreadsSeen() {
    S.ui.threadSeen = S.ui.threadSeen || {};
    let changed = false;
    for (const th of S.threads || []) if (th.finalAt && th.finalAt > (S.ui.threadSeen[th.id] || 0)) { S.ui.threadSeen[th.id] = th.finalAt; changed = true; }
    if (changed) setTimeout(render, 0);           // the tab's mark goes with the next draw
  }
  function paneVisible(root) { return !!root && !root.hidden && !$('app').classList.contains('pane-off') && root.offsetParent !== null; }
  function newThreadId() { return 'q' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }
  function askThread(text, parent) {
    const v = String(text || '').trim(); if (!v) return;
    const id = newThreadId();
    post('thread', parent ? { id, text: v, parent } : { id, text: v });
    if (parent) S.ui.threadSel = parent;
    return id;
  }
  // the small card: ask, then say where the answer will be; the state clears itself after 10 s
  function cardAsk(text) {
    const id = askThread(text); if (!id) return;
    S.ui.cardAsked = { id, at: Date.now() };
    clearTimeout(S.ui.cardAskedTimer);
    S.ui.cardAskedTimer = setTimeout(() => { S.ui.cardAsked = null; render(); }, 10000);
    render();
  }
  function cardOpenThread(id) {
    S.ui.threadSel = id; S.ui.paneTab = 'questions'; S.ui.paneOff = false; S.ui.pendingQ = true; post('expand');
  }
  function paras(x) { return String(x || '').split(/\n\s*\n|\n/).map((p) => p.trim()).filter(Boolean).map((p) => `<p>${esc(p)}</p>`).join(''); }
  function renderThreads() {
    const th = T().th, list = S.threads || [];
    const asc = list.slice().reverse();          // the feed lists the newest first; the chips count from the first question
    const has = (id) => list.some((x) => x.id === id);
    // asked here or on the card, the engine's first event is not here yet
    const pendingSel = !!S.ui.threadSel && !has(S.ui.threadSel)
      && ((S.ui.cardAsked && S.ui.cardAsked.id === S.ui.threadSel) || S.ui.tabAsked === S.ui.threadSel);
    if (!pendingSel && S.ui.threadSel !== 'new' && !has(S.ui.threadSel)) S.ui.threadSel = list.length ? list[0].id : 'new';
    const isNew = S.ui.threadSel === 'new';
    const cur = isNew || pendingSel ? null : list.find((x) => x.id === S.ui.threadSel);
    const seen = S.ui.threadSeen || {};
    // 08.12 (owner): one chip per question, numbered, and "+" for a new one; the question and its state are in the tooltip
    const chip = (x, i) => `<button class="thtab st-${esc(x.status)}" role="tab" type="button" aria-selected="${!!cur && x.id === cur.id}" data-act="thread-open" data-thread="${esc(x.id)}" data-status="${esc(x.status)}" title="${esc(x.q)}" aria-label="${esc((i + 1) + '. ' + x.q + ' · ' + (th.status[x.status] || x.status))}">${i + 1}${x.finalAt && x.finalAt > (seen[x.id] || 0) && !(cur && x.id === cur.id) ? '<span class="newdot"></span>' : ''}</button>`;
    const draft = isNew || pendingSel ? `<button class="thtab draft" role="tab" type="button" aria-selected="true" data-act="thread-draft" aria-label="${esc((list.length + 1) + '. ' + th.newChat)}">${list.length + 1}</button>` : '';
    const subs = `<div class="thtabs" role="tablist">${asc.map(chip).join('')}${draft}<button class="thtab plus" type="button" data-act="thread-new" title="${esc(th.newChat)}" aria-label="${esc(th.newChat)}">+</button></div>`;
    if (pendingSel) return subs + `<div class="th-wait" role="status">${SPIN}<span>${esc(th.searching)}</span></div>`;
    if (isNew) return subs + `<div class="thread" data-thread=""><p class="meta th-empty">${esc(th.newHint)}</p><form id="thForm" class="th-form" data-thread=""><input id="thInput" type="text" autocomplete="off" placeholder="${esc(th.newQ)}" aria-label="${esc(th.newQ)}"><button class="btn2" type="submit">${esc(th.send)}</button></form></div>`;
    const steps = cur.steps.map((st, i) => {
      const a = st.answer, p = st.preliminary;
      let h = `<div class="th-q">${esc(st.q || cur.q)}</div>`;
      if (p && !(a && a.answered)) h += `<div class="prelim" title="${esc(th.prelimTip)}"><span class="badge">${esc(th.prelim)}</span> ${esc(p.gist)}${p.phrase ? `<div class="say">${esc(p.phrase)}</div>` : ''}</div>`;
      if (!a && !st.clarify && (cur.status === 'searching' || i < cur.steps.length - 1)) h += `<div class="th-wait" role="status">${SPIN}<span>${esc(th.searching)}</span></div>`;
      if (cur.status === 'limit' && i === cur.steps.length - 1 && !a) h += `<p class="meta">${esc(th.limit)}</p>`;
      if (st.clarify && st.clarify.length) h += `<div class="th-clarify"><div class="lbl">${esc(th.clarify)}</div>${st.clarify.map((o) => `<button class="btn2" type="button" data-act="thread-clarify" data-thread="${esc(cur.id)}" data-text="${esc(o)}">${esc(o)}</button>`).join('')}</div>`;
      if (a) {
        if (st.changed) h += `<div class="changed" title="${esc(th.changedTip)}"><b>${esc(th.changed)}:</b> ${esc(th.was)} <s>${esc(st.changed.was)}</s>, ${esc(th.now)} ${esc(st.changed.now)}</div>`;
        if (a.short) h += `<div class="short">${esc(a.short)}</div>`;
        if (a.say) h += `<div class="say"><span class="lbl">${esc(th.say)}</span> ${esc(a.say)}</div>`;
        if (a.details) h += `<div class="details"><div class="lbl">${esc(th.details)}</div>${paras(a.details)}</div>`;
        if (a.facts.length) h += `<div class="facts"><div class="lbl">${esc(th.facts)}</div><ul>${a.facts.map((f) => `<li>${esc(f.text)}${f.date || f.owner ? ` <span class="meta">${esc([f.date, f.owner].filter(Boolean).join(' · '))}</span>` : ''}</li>`).join('')}</ul></div>`;
        if (a.sources.length) h += `<div class="sources"><div class="lbl">${esc(th.sources)}</div>${a.sources.map((x) => `<button class="src" type="button" data-act="open-source" data-ref="${esc(x.ref)}"><span class="ref">${esc(x.ref)}</span>${x.quote ? `<span class="quote">${esc(x.quote)}</span>` : ''}</button>`).join('')}</div>`;
        // review PB-179 r3 (B1): a broken search says so, never reads as "not found" (the error itself goes in the tooltip)
        // PB-430: no AI signed in says so with Open Settings > AI (the raw text stays in the engine's log)
        if (!a.answered && a.error === 'no_ai') h += `<p class="meta th-error" role="status">${esc(T().noAI.text)}</p>${noAIButton('btn2')}`;
        else if (!a.answered && a.error) h += `<p class="meta th-error" role="status" title="${esc(a.error)}">${esc(a.error === 'server_sources_unavailable' ? th.serverNA : th.failed)}</p>`;
        if (a.modelFixed) h += `<p class="meta modelfixed">${esc(th.modelFixed)}</p>`;
      }
      return `<div class="th-step">${h}</div>`;
    }).join('');
    const form = `<form id="thForm" class="th-form" data-thread="${esc(cur.id)}"><input id="thInput" type="text" autocomplete="off" placeholder="${esc(th.followUp)}" aria-label="${esc(th.followUp)}"><button class="btn2" type="submit">${esc(th.send)}</button></form>`;
    return subs + `<div class="thread" data-thread="${esc(cur.id)}">${steps}${form}</div>`;
  }

  // 0.8.7 (H4): the Deal tab, a row per criterion like the agenda; a click cycles the state (the PM's fix goes to
  // the engine and to the learning log, rules/learning.yaml > deal_edit)
  function renderDeal() {
    const t = T(), d = S.deal;
    if (!d) return '';
    const rows = d.criteria.map((c) => `<div class="deal-row ${esc(c.state)}"><button class="seg ${c.state === 'known' ? 'done' : c.state === 'partial' ? 'now' : 'todo'}" type="button" data-act="deal-cycle" data-key="${esc(c.key)}" title="${esc(t.deal.cycle)}" aria-label="${esc(c.name + ': ' + t.deal[c.state])}"></button>
      <span><b>${esc(c.name)}</b> <span class="meta">${esc(t.deal[c.state])}</span>${c.what ? `<br>${esc(c.what)}` : ''}${c.quote ? `<br><span class="meta">"${esc(c.quote)}"${c.t ? ' · ' + esc(c.t) : ''}</span>` : ''}</span></div>`).join('');
    const list = (h, xs) => xs.length ? `<h4 class="grp">${esc(h)}</h4>${xs.map((x) => `<div class="onme-item">${esc(x)}</div>`).join('')}` : '';
    // S1: the stage in the head, then stakeholders, the mutual action plan, competitors and prices (empty: left out)
    const stage = d.stage ? `<div class="meta">${esc(t.deal.stage)}: ${esc(d.stage)}${d.stageCrm && d.stageCrm !== d.stage ? ' (' + esc(d.stageCrm) + ')' : ''}</div>` : '';
    const people = (d.stakeholders || []).map((p) => `${p.name} · ${t.deal.role[p.role]}${t.deal.stance[p.stance] ? ', ' + t.deal.stance[p.stance] : ''}${p.quote ? ': "' + p.quote + '"' : ''}`);
    const plan = (d.plan || []).map((m) => m.step + (m.owner ? ' · ' + (m.owner === 'us' ? t.deal.us : m.owner === 'them' ? t.deal.them : m.owner) : '') + (m.due ? ' · ' + m.due : ''));
    const comps = (d.competitors || []).map((c) => c.name + (c.what ? ': ' + c.what : ''));
    const prices = (d.breaches || []).map((b) => t.deal.overLimit + ': ' + b.what + (b.limit ? ' (' + b.limit + ')' : ''))
      .concat((d.prices || []).map((p) => (p.who === 'us' ? t.deal.us : t.deal.them) + ': ' + p.what));
    return `<h4 class="grp">${esc(d.name)}</h4>${stage}${rows}${list(t.deal.stakeholders, people)}${list(t.deal.objections, d.objections)}<h4 class="grp">${esc(t.deal.next)}</h4><div class="onme-item${d.nextStep ? '' : ' meta'}">${esc(d.nextStep || t.deal.noNext)}</div>${list(t.deal.plan, plan)}${list(t.deal.competitors, comps)}${list(t.deal.prices, prices)}${list(t.deal.signals, d.signals)}`;
  }

  function openOnMeCount() {
    const pend = S.minePending.filter((p) => !S.onMe.some((o) => o.from === p.tag)).length;
    return S.onMe.filter((o) => !o.done).length + pend + (S.openItems || []).filter((o) => !o.done && o.mine !== false).length
      + (S.notionItems || []).filter((o) => !o.done).length + (S.hubspotItems || []).filter((o) => !o.done).length;
  }
  const TRASH = '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4"/></svg>';
  function mine(text, fromId, fromText) {
    S.mineN += 1;
    const tag = 'mine' + S.mineN;
    S.minePending.push({ tag, text: String(text || '').slice(0, 160) });
    post('onme-mine', { text: String(text || ''), fromId: fromId || '', fromText: fromText || '' });
    render();
  }

  /** PB-250: "Call type" in the menu: the six types with the mode each gives, a tick on the current one, and the reset
   *  when the type was picked for this series. Nothing until the engine has said which type the call has. */
  const CALL_KINDS = ['client_call', 'client_standup', 'internal_daily', 'pm_standup', 'one_on_one', 'rehearsal'];
  const MODE_OF = { client_call: 'full', rehearsal: 'full', client_standup: 'listener', internal_daily: 'listener', pm_standup: 'listener', one_on_one: 'quiet' };
  function callKindItems(t) {
    const cm = S.call && S.call.callMode;
    if (!cm || !t.kinds) return [];
    const out = [['kind-head', t.callKind + ' · ' + (t.modes[cm.mode] || t.modes.full), '']];
    for (const k of CALL_KINDS) out.push(['kind:' + k, (cm.kind === k ? '✓ ' : '') + t.kinds[k] + ' · ' + t.modes[MODE_OF[k]], '']);
    if (cm.source === 'series') out.push(['kind-reset', t.modeReset, '']);
    out.push('-');
    return out;
  }

  /** PB-405 (Windows only): what the head no longer draws, as the first items of the three dots: the microphone, proactive
   *  tips, the call language and the call recording (Start, Pause, Stop, the window or screen, its settings). The same
   *  actions as the head's buttons had (toggleMute, toggleProactive, showLangMenu, post('rec')); nothing new for the shell. */
  function winMenuItems(t) {
    if (!liveNow()) return [];
    const key = (n) => (S.keys && S.keys[n]) || '', T0 = T(), r = S.rec || {}, w = T0.rec, cl = T0.cl;
    const l = langShown(), recOn = r.state === 'recording' || r.state === 'paused', busy = r.state === 'choosing' || r.state === 'starting';
    const out = [
      ['mute', S.call.micOff ? t.unmute : t.mute, key('mute')],
      ['proactive', proactiveOn() ? T0.proactiveOn : T0.proactiveOff, key('proactive')],
      (S.sys && S.sys.kind === 'notRecording') ? ['lang-menu', t.language, '', cl.off] : ['lang-menu', t.language + ' · ' + (l.main ? langCode(l) : cl.pick), ''],
      ...(S.deal && S.deal.chip ? [['deal', S.deal.name + ' ' + S.deal.known + '/' + S.deal.total, '']] : []),
      '-', ['kind-head', t.recordHead, '']
    ];
    if (recOn) {
      if (r.kind === 'video') out.push(['rec-source', w.source, '']);
      out.push([r.state === 'paused' ? 'rec-resume' : 'rec-pause', r.state === 'paused' ? w.resume : w.pause, ''], ['rec-stop', w.stop, '']);
    } else {
      out.push(['rec-start-video', busy ? (r.state === 'choosing' ? w.choosing : w.starting) : w.screen, ''], ['rec-start-audio', w.sound, '']);   // while busy a click does nothing (the menu handler)
    }
    out.push(['rec-settings', w.settings, ''], '-');
    return out;
  }

  function renderMenu() {
    const m = $('menu'), t = T().menu, k = S.keys;
    m.hidden = !S.ui.menuOpen;
    if (!S.ui.menuOpen) return;
    // 0.8 (spec 3.7): pause and the microphone live in the top bar, not repeated here (PB-405: on Windows only pause stays there).
    const items = [
      ...(WIN ? winMenuItems(t) : []),
      // 0.8.7 (L2): without a deck the item stays, greyed, with the condition; a click attaches a deck
      (S.steps.length || S.call.presType) ? ['present', presenting() ? t.stopPresent : t.present, k.present || ''] : ['present-off', t.present, '', t.presentNeedDeck],
      ['hero', heroOffNow() ? t.heroShow : t.heroHide, ''],
      ['transcript', t.transcript, ''], ['brief', t.brief, ''], ['open-sheet', t.openSheet, ''],
      '-',
      // PB-250: the call type (and its mode) as the engine reported it; a pick is kept for the series
      ...callKindItems(t),
      ['clear-speakers', t.clearSpeakers, ''],
      ['switch-call', t.switchCall, ''], ...(isDay() || WIN ? [['home', T().day.home, WIN ? '' : '⌘0'], ...((isDay() || WIN) && S.ai && S.ai.level ? [['ai-open', T().day.ai, '']] : [])] : []), ['settings', t.settings, WIN ? '' : '⌘,']
    ].filter(Boolean);
    m.innerHTML = items.map((i) => i === '-' ? '<div class="sep"></div>' : i[0] === 'kind-head'
      ? `<div class="sep-label" role="presentation">${esc(i[1])}</div>` : i[3]
      ? `<button type="button" role="menuitem" class="off" aria-disabled="true" title="${esc(i[3])}" data-act="menu" data-item="${i[0]}"><span>${esc(i[1])}<small>${esc(i[3])}</small></span><kbd>${esc(i[2])}</kbd></button>`
      : `<button type="button" role="menuitem" data-act="menu" data-item="${i[0]}"><span>${esc(i[1])}</span><kbd>${esc(i[2])}</kbd></button>`).join('');
  }

  function tick() {
    const start = S.call.startedAt;
    if (start) {
      const s = Math.max(0, Math.floor((Date.now() - start) / 1000));
      const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
      const v = (h ? h + ':' + String(m).padStart(2, '0') : String(m).padStart(2, '0')) + ':' + String(sec).padStart(2, '0');
      $('timer').textContent = v;
      const ct = $('cTimer'); if (ct) ct.textContent = v;   // theme pass stage 4: the card's clock
    }
  }

  let lastToast = 0, toastTimer = null;
  // 0.8.7 (L3): once, on the first real call, the three shortcuts for 20 seconds; a click closes it
  function firstCallHint() {
    if (PREFS.firstCallHintShown === '1' || PREFS.demo === '1' || S.call.state !== 'live' || !S.call.startedAt) return;
    PREFS.firstCallHintShown = '1';
    post('pref', { k: 'firstCallHintShown', v: '1' });
    const k = mergeKeys(S.keys, PREFS.keys || {});
    const el = $('toast');
    el.textContent = T().firstHint({ h: k.help, l: k.proactive || (WIN ? '' : '⌃⌥L') });
    el.className = 'toast show first';
    el.onclick = () => { el.className = 'toast'; el.onclick = null; };
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.className = 'toast'; }, 20000);
  }

  function showToast(tst) {
    if (!tst || tst.at === lastToast) return;
    lastToast = tst.at;
    const el = $('toast'); el.textContent = tst.text; el.className = 'toast show ' + (tst.kind || '');
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.className = 'toast'; }, 2600);
  }

  // ---------- Speaker naming popover ----------
  function lineKey(l) { return (l.t || '') + '|' + String(l.text || '').slice(0, 40); }
  /** A line nobody's voice was matched to: say who said it. Applied to the transcript file after the call. */
  /** 0.8.5 (owner): under the anchor, or above it when the window has no room below (a name near the bottom). */
  function placePop(pop, r) {
    const h = pop.offsetHeight, room = window.innerHeight - 8;
    let top = r.bottom + 6;
    if (top + h > room) top = r.top - h - 6 >= 8 ? r.top - h - 6 : Math.max(8, room - h);
    pop.style.top = top + 'px';
  }
  function openLinePopover(i, anchor) {
    const l = S.transcript[+i];
    if (!l || !l.t) return;
    // 0.26.0 (owner 19.11): a line of an unnamed voice offers that voice's matches too
    openWhoSheet({ line: l, anchor, voice: l.speakerId && S.speakers[l.speakerId] });
  }

  function openNamePopover(sid, anchor) { openWhoSheet({ sid, anchor }); }

  /** 2026-11-05 (owner): one sheet for naming a voice or a line: the name with the people of this meeting as a list
   *  inside the sheet (no system dropdown over the controls), and Team / Client always there, chosen on purpose. */
  function openWhoSheet({ sid, line, anchor, voice }) {
    const t = T(), pop = $('pop'), sp = sid ? (S.speakers[sid] || {}) : {};
    const r = anchor.getBoundingClientRect();
    const sideOf = (n) => { const x = Object.values(S.speakers).find((v) => v && v.name === n); return (x && x.side) || (S.rosterSide && S.rosterSide[n]) || ''; };
    // 2026-11-05 (owner): every name says why it is offered; an invitation of 3 people offers those 3 first, the voice
    // library only on a click (or when typing).
    const people = [];
    const addP = (name, score, why) => { if (!name || name === t.me || name === t.them || people.some((p) => p.name === name)) return; people.push({ name, score, why }); };
    (sp.suggestions || []).forEach((x) => addP(x.name, x.score, x.score == null ? ((S.knownSrc || {})[x.name] || 'invited') : 'voice'));
    Object.entries(S.speakers).forEach(([k, v]) => v && k !== sid && addP(v.name, null, 'call'));
    if (!sid && voice && !voice.name) (voice.suggestions || []).forEach((x) => addP(x.name, x.score, x.score == null ? 'invited' : 'voice'));
    (S.knownNames || []).forEach((n) => addP(n, null, (S.knownSrc || {})[n] || 'project'));
    // 0.26.0 (owner 19.11): the call's roster (invited, project, voice library) even when no "Who is speaking?" came yet
    (S.roster || []).forEach((r) => addP(r.name, null, ['call', 'invited', 'project', 'library'].includes(r.src) ? r.src : 'library'));
    let libOpen = false;
    let name = sid ? (sp.name || '') : (S.ui.lineWho[lineKey(line)] || '');
    let side = sid ? (sp.side === 'team' || sp.side === 'client' ? sp.side : (name ? sideOf(name) : '')) : (name ? sideOf(name) : '');
    const quote = sid ? sp.lastQuote : line.text;
    pop.classList.add('who');
    pop.innerHTML = `<div class="who-h"><b>${esc(sid ? t.whoTitle : t.whoLine)}</b>${sid && (sp.label || sp.seconds) ? `<span class="meta">${esc(sp.label || '')}${sp.seconds ? ' · ' + esc(t.secsSpoken({ s: Math.round(sp.seconds) })) : ''}</span>` : ''}</div>
      ${quote ? `<div class="who-q">“${esc(String(quote).slice(0, 140))}”</div>` : ''}
      <input id="whoName" type="text" autocomplete="off" spellcheck="false" placeholder="${esc(t.typeName)}" aria-label="${esc(t.name)}" value="${esc(name)}">
      <div class="who-list" role="listbox" id="whoList"></div>
      <div class="who-sh meta">${esc(t.sideH)}</div>
      <div class="who-side" role="radiogroup">
        <button type="button" data-side="team" role="radio"><span class="dot team"></span><b>${esc(t.team)}</b><small>${esc(t.teamSub)}</small></button>
        <button type="button" data-side="client" role="radio"><span class="dot client"></span><b>${esc(t.client)}</b><small>${esc(t.clientSub)}</small></button>
      </div>
      <div class="who-f"><span class="who-err meta" id="whoErr">${esc(t.whoHint)}</span></div>`;
    const input = pop.querySelector('#whoName'), list = pop.querySelector('#whoList'), err = pop.querySelector('#whoErr');
    let typed = false;
    const paintSide = () => pop.querySelectorAll('[data-side]').forEach((b) => { b.setAttribute('aria-checked', String(b.dataset.side === side)); b.classList.toggle('on', b.dataset.side === side); });
    const chip = (p) => {
      const sd = sideOf(p.name), on = p.name === input.value.trim();
      return `<button type="button" class="who-chip${on ? ' on' : ''}" data-pick="${esc(p.name)}" title="${esc(t.whoGroups[p.why] || '')}"><span class="dot ${sd || 'unknown'}"></span>${esc(p.name)}${p.score == null ? '' : `<span class="pc">${Math.round(p.score * 100)}%</span>`}</button>`;
    };
    const paintList = () => {
      const q = input.value.trim().toLowerCase();
      const match = (p) => !typed || !q || p.name.toLowerCase().includes(q);
      const exact = people.some((p) => p.name.toLowerCase() === q);
      let html = '';
      for (const g of ['voice', 'call', 'invited', 'project', 'library']) {
        const rows = people.filter((p) => p.why === g && match(p));
        if (!rows.length) continue;
        if (g === 'library' && !libOpen && !(typed && q)) { html += `<button type="button" class="who-more" data-lib="1">${esc(t.whoMore({ n: rows.length }))}</button>`; continue; }
        html += `<div class="who-g"><div class="who-gh">${esc(t.whoGroups[g])}</div><div class="who-chips">${rows.map(chip).join('')}</div></div>`;
      }
      if (typed && q && !exact) html += `<div class="who-g"><div class="who-chips"><span class="who-chip new"><span class="dot unknown"></span>${esc(input.value.trim())}<span class="pc">${esc(t.newPerson)}</span></span></div></div>`;
      list.innerHTML = html; list.hidden = !html;
      list.title = t.whoWhy;
      const more = list.querySelector('[data-lib]'); if (more) more.onclick = () => { libOpen = true; paintList(); };
      list.querySelectorAll('[data-pick]').forEach((b) => b.onclick = () => {
        input.value = b.dataset.pick; const sd = sideOf(b.dataset.pick); if (sd) side = sd;
        paintSide(); paintList();
        save();          // a known side saves now; without one the sheet asks for Team or Client
      });
    };
    // 2026-11-05 (owner): no Save: a person and a side are enough, the sheet saves at once (click again to change)
    pop.querySelectorAll('[data-side]').forEach((b) => b.onclick = () => { side = b.dataset.side; paintSide(); if (input.value.trim()) save(); else { err.textContent = t.whoNeedName; input.focus(); } });
    const close = () => { pop.hidden = true; pop.classList.remove('who'); };
    const save = () => {
      const nm = input.value.replace(/\s+/g, ' ').replace(/\|/g, ' ').trim().slice(0, 60);
      if (!nm) { input.focus(); return; }
      if (side !== 'team' && side !== 'client') { err.textContent = t.pickSide; err.classList.add('ask'); return; }
      S.rosterSide = Object.assign({}, S.rosterSide, { [nm]: side });
      if (sid) {
        S.speakers[sid] = Object.assign({}, sp, { name: nm, side, suggestions: [] });
        if (feed) feed.speakers[sid] = Object.assign({}, feed.speakers[sid], { name: nm, side, suggestions: [] });
        post('name-speaker', { speakerId: sid, name: nm, side });
        if (S.ui.spkCard === sid) S.ui.spkCard = null;
      } else {
        S.ui.lineWho[lineKey(line)] = nm;
        post('setting', { key: 'line_who', value: line.t + '|' + String(line.text || '').slice(0, 40).replace(/\|/g, ' ') + '|' + nm });
        showToast({ text: t.lineWhoSaved, kind: 'ok', at: Date.now() });
      }
      close(); render();
    };
    input.oninput = () => { typed = true; const sd = sideOf(input.value.trim()); if (sd) { side = sd; paintSide(); } paintList(); };
    input.onkeydown = (e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') close(); e.stopPropagation(); };
    paintSide(); paintList();
    pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 316)) + 'px';
    pop.hidden = false; placePop(pop, r);
    input.focus(); input.select();
  }


  // ---------- Actions ----------
  // 2026-11-12 (owner): compact mode removed; an older caller asking for it gets the full window.
  function setMode() { S.call.mode = 'normal'; render(); }
  function togglePause() {
    S.call.paused = !S.call.paused;
    post('setting', { key: 'tips_paused', value: S.call.paused ? 'on' : 'off' });
    render();
  }
  const MIC_ON = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><rect x="5.5" y="1.5" width="5" height="8" rx="2.5"/><path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2"/></svg>';
  const MIC_OFF = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><rect x="5.5" y="1.5" width="5" height="8" rx="2.5"/><path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2M2 2l12 12"/></svg>';
  // 2026-11-05 (owner): one family for pause, play, stop and Home: 16 px, rounded, the same weight
  const PAUSE = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><rect x="4" y="3" width="2.8" height="10" rx="1.2" fill="currentColor"/><rect x="9.2" y="3" width="2.8" height="10" rx="1.2" fill="currentColor"/></svg>';
  const PLAY = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3.9c0-.9 1-1.4 1.7-.9l6 3.9c.7.5.7 1.6 0 2.1l-6 3.9c-.7.5-1.7 0-1.7-.9z" fill="currentColor"/></svg>';
  const STOP = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><rect x="3.5" y="3.5" width="9" height="9" rx="2.2" fill="currentColor"/></svg>';
  const BULB = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><path d="M5.6 11.5c0-1.6-2.1-2.6-2.1-5.1a4.5 4.5 0 0 1 9 0c0 2.5-2.1 3.5-2.1 5.1z"/><path d="M6 13.5h4M6.8 15h2.4"/></svg>';
  /** Proactive tips: the PM's click in this call, else the recorder status, else the remembered choice. */
  function proactiveOn() {
    if (S.ui.proactive != null) return S.ui.proactive;
    if (S.call.proactive != null) return !!S.call.proactive;
    return String((PREFS && PREFS.proactive) || '') === '1';
  }
  function toggleProactive() {
    S.ui.proactive = !proactiveOn();
    post('setting', { key: 'proactive', value: S.ui.proactive ? 'on' : 'off' });
    render();
  }
  function toggleMute() {
    S.call.micOff = !S.call.micOff;
    post('mute', { on: S.call.micOff });
    render();
  }
  /** PB-104: Unmute from the "Your mic is muted in Pacenote" notice: turns the mic on, never off. */
  function unmute() { if (S.call.micOff) toggleMute(); }
  function isWide() { return !$('app').classList.contains('pm-split') && $('app').clientWidth >= 760; }   // 0.9.7: no side pane in the split view
  // A window made wide with a sheet open: the sheet becomes the side pane (render() moves it).
  // 0.8.5: the presentation rail shows from 560 px, so a resize redraws it.
  let resizeT = null;
  window.addEventListener('resize', () => { if (S.ui.sheet && isWide()) { render(); return; } });
  // 0.26.2 (owner, 20.11): the side panel opens next to the tips. A narrow window grows for it (the native side
  // keeps the old width and gives it back on Close); in the presentation split it is a sheet as before. The panel
  // has a Close button: in a wide window it hides the panel, in a grown one the window shrinks back.
  function paneShown() { return isWide() && !S.ui.paneOff; }
  function openTab(tab) {
    if (isDay()) { S.ui.paneOff = false; dayGo(tab); return; }
    S.ui.paneTab = tab; S.ui.paneOff = false; S.ui.briefEdit = false;
    if (!isWide()) {
      if ($('app').classList.contains('pm-split')) { S.ui.sheet = tab; }
      else if (!S.ui.paneGrown) {
        S.ui.paneGrown = true; post('transcript', { on: true });
        // the window may not grow (screen edge): then the transcript is the sheet, as in the split view
        setTimeout(() => { if (S.ui.paneGrown && !isWide()) { S.ui.paneGrown = false; post('transcript', { on: false }); S.ui.sheet = S.ui.paneTab; render(); } }, 700);   // the latest tab asked for
      }
    }
    render();
  }
  function closePane() {
    if (isDay()) { if (S.ui.dayTwo) { daySide(true); render(); } else dayGo('tips'); return; }   // two panes: Close hides the right side
    S.ui.paneOff = true;
    if (S.ui.paneGrown) { S.ui.paneGrown = false; post('transcript', { on: false }); }
    render();
  }
  function cardKey(c) { return (c.card || '') + '|' + (c.t || '') + '|' + String((c.raw && c.raw.gist) || '').slice(0, 60); }

  document.addEventListener('toggle', (e) => {
    const d = e.target; if (!d || !d.dataset || !d.dataset.pt) return;
    if (d.open) S.ui.openPts[d.dataset.pt] = true; else delete S.ui.openPts[d.dataset.pt];
  }, true);
  document.addEventListener('click', (e) => {
    if (selectingText() && !e.target.closest('button,input,textarea,label,a,select')) return;   // 2026-11-10: a text selection, not a click
    if (e.target.closest('button,[data-act]')) { const sel = window.getSelection(); if (sel && !sel.isCollapsed) sel.removeAllRanges(); }   // a real click: the redraw goes ahead
    const b = e.target.closest('[data-act]');
    if (!$('menu').hidden && !e.target.closest('#menu') && !e.target.closest('#moreBtn')) { S.ui.menuOpen = false; renderMenu(); }
    if (S.ui.langMenu && !e.composedPath().includes($('langMenu')) && !e.target.closest('#langBtn') && !(b && /^lang-/.test(b.dataset.act))) closeLangMenu(true);   // composedPath: a row redrawn by its own click is not outside
    // 2026-11-05: composedPath, not closest: a chip re-drawn by its own click is detached and looked like a click outside
    if (!$('pop').hidden && !e.composedPath().includes($('pop')) && !(b && (b.dataset.act === 'name' || b.dataset.act === 'line-who'))) $('pop').hidden = true;
    if (S.ui.delArm && !(b && b.dataset.act === 'line-del')) { S.ui.delArm = null; if (!b) render(); }
    if (S.ui.recMenu && !e.target.closest('#recCtl')) { S.ui.recMenu = false; if (!b) render(); }   // 0.9.5
    if (!b) return;
    const act = b.dataset.act, id = b.dataset.id;
    const card = id && S.cards.find((c) => c.id === id);
    switch (act) {
      case 'correct-context':
        $('askInput').value = '/context ' + $('askInput').value.replace(/^\/context\s*/i, '');
        $('askInput').focus();
        showToast({ text: S.lang === 'uk' ? 'Напиши, з ким дзвінок, його мету та потрібний документ. Enter оновить підготовку.' : 'Enter the participant, goal and source document. Press Enter to update preparation.', kind: 'info', at: Date.now() });
        return;
      case 'brief-full': S.ui.briefFull = !S.ui.briefFull; render(); return;
      case 'vb-toggle': { const id = b.dataset.id; if (S.ui.vbOpen[id]) delete S.ui.vbOpen[id]; else S.ui.vbOpen[id] = true; render(); return; }   // PB-102
      case 'liveprep': post('liveprep', { a: 'open' }); return;   // 0.10.1 (A4): opens the Meeting Sheet in live mode
      case 'liveprep-cancel': post('liveprep', { a: 'cancel' }); return;
      case 'said':
        if (card) { card.state = 'done'; card.rating = { v: 'used', reasons: [], comment: '' }; if (feed) feed.mark(id, { state: 'done', rating: card.rating }); post('said', { id, key: cardKey(card) }); usage('tip_action', { kind: String((card.raw || {}).kind || 'tip').slice(0, 40), action: 'say' }); }
        S.ui.heroOverride = null; break;
      case 'rate': {
        if (!card) return;
        const v = b.dataset.v, prev = card.rating || {};
        card.rating = { v, reasons: v === prev.v ? (prev.reasons || []) : [], comment: v === prev.v ? (prev.comment || '') : '' };
        S.ui.rateOpen = v === 'used' ? null : id;
        if (feed) feed.mark(id, { rating: card.rating });   // 0.9.4 fix: the feed hands out fresh card copies, a rating kept only on the copy vanished on the next update
        sendRate(card); e.stopPropagation(); break;
      }
      case 'rate-reason': {
        if (!card || !card.rating) return;
        const r = b.dataset.r, list = card.rating.reasons || [];
        const box = $('hero').querySelector('.ratebox input'); if (box) card.rating.comment = box.value;
        card.rating.reasons = list.includes(r) ? list.filter((x) => x !== r) : list.concat(r);
        if (feed) feed.mark(id, { rating: card.rating });
        sendRate(card);   // PB-124: one click is enough, Save is only for the comment
        e.stopPropagation(); break;
      }
      case 'rate-save': {
        if (!card || !card.rating) return;
        const box = $('hero').querySelector('.ratebox input'); if (box) card.rating.comment = box.value.trim();
        if (feed) feed.mark(id, { rating: card.rating });
        S.ui.rateOpen = null; sendRate(card); showToast({ text: T().rateThanks, kind: 'info', at: Date.now() });
        e.stopPropagation(); break;
      }
      case 'rate-skip': S.ui.rateOpen = null; e.stopPropagation(); break;
      case 'hide':
        if (card) { card.state = 'hidden'; if (feed) feed.mark(id, { state: 'hidden' }); post('hide', { id, key: cardKey(card) }); usage('tip_action', { kind: String((card.raw || {}).kind || 'tip').slice(0, 40), action: 'hide' }); }
        S.ui.heroOverride = null; e.stopPropagation(); break;
      case 'pin':
        if (card) { card.pinned = !card.pinned; if (feed) feed.mark(id, { pinned: card.pinned }); post('pin', { id, pinned: card.pinned }); usage('tip_action', { kind: String((card.raw || {}).kind || 'tip').slice(0, 40), action: 'pin' }); }
        e.stopPropagation(); break;
      case 'shorter': if (card) post('shorter', { id, say: card.say, question: card.question || '' }); return;
      case 'edit': S.ui.editing = id; break;
      case 'edit-cancel': S.ui.editing = null; break;
      case 'edit-save': {
        const el = $('hero').querySelector('[data-edit]');
        const v = el ? el.textContent.replace(/\s+/g, ' ').trim() : '';
        S.ui.editing = null;
        if (card && v && v !== card.say) {
          const raw = card.raw || {};
          post('edit', { id, card: card.card || '', kind: raw.kind || 'tip', t: card.t || '',
                         before: { gist: raw.gist || '', phrase: raw.phrase || '', items: raw.items || [] },
                         after: { gist: raw.gist || '', phrase: v, items: raw.items || [] } });
          card.say = v; if (card.sayIsKey === false) card.line = v; else if (card.key != null) card.key = v; if (feed) feed.edit(id, v);
        }
        break;
      }
      case 'promote': {
        // 0.8.5 (owner): picking the card the window would show anyway (the newest) returns to the automatic order.
        const keep = S.ui.heroOverride; S.ui.heroOverride = null;
        const auto = pickHero(visibleCards());
        S.ui.heroOverride = auto && auto.id === id ? null : (id || keep);
        break;
      }
      case 'hero-auto': S.ui.heroOverride = null; break;
      case 'hero-show': setHeroOff(false); S.ui.heroOverride = null; break;
      case 'after': post('after', Object.assign({ item: b.dataset.item }, draftNow())); return;
      case 'commit-done': {
        if (!card || !card.commit) return;
        card.state = 'done'; if (feed) feed.commitDone(id);
        post('commitment-done', { id: card.commit.id, text: card.commit.text });
        e.stopPropagation(); break;
      }
      case 'agenda-undo': post('agenda-undo', {}); break;
      case 'day-tab': dayGo(b.dataset.tab); return;
      case 'day-side': daySide(!S.ui.dayHide); break;
      case 'day-earlier': S.ui.dayEarlier = !S.ui.dayEarlier; break;
      case 'agenda-toggle': if (isDay() && dayTab() !== 'speech') { dayGo('speech'); return; } S.ui.agendaOpen = !S.ui.agendaOpen; break;
      case 'sheetq': if (feed && feed.toggleQuestion) feed.toggleQuestion(id); break;   // 0.10.0: the PM ticks a sheet question
      case 'theirs-toggle': S.ui.theirsOpen = !(b.getAttribute('aria-expanded') === 'true'); break;
      case 'home': post('menu', { item: 'home' }); return;
      case 'end-call': if (S.call.ending) return; post('menu', { item: 'end-call' }); return;   // 0.27.2: no second End call while it ends
      // theme pass stage 4: the compact card
      case 'card-mute': toggleMute(); return;
      case 'card-pause': togglePause(); return;
      case 'card-help': post('help'); return;
      case 'card-expand': post('expand'); return;
      case 'card-open-thread': cardOpenThread(b.dataset.thread); return;
      case 'card-ask-again': clearTimeout(S.ui.cardAskedTimer); S.ui.cardAsked = null; render(); return;
      case 'card-prev': case 'card-latest': {   // PB-120: feed.js cardNav; "Latest tip" goes past a hold
        const nav = window.PacenoteCardNav;
        if (nav) { const u = nav(act === 'card-prev' ? 'prev' : 'latest', S.ui.cardPage, { pin: S.ui.cardPin, seen: S.ui.cardSeen, shown: S.ui.cardShown }); S.ui.cardPin = u.pin; S.ui.cardSeen = u.seen; S.ui.cardShown = u.shown; }
        render(); return;
      }
      case 'project-change': post('menu', { item: 'project' }); return;   // 0.10.1 (A3)
      case 'hero-min': S.ui.heroMin[id] = !S.ui.heroMin[id]; break;   // 2026-11-02: the speech card folds to its first line
      case 'agenda': {
        const a = S.agenda.find((x) => x.id === id); if (!a) return;
        const nextState = { todo: 'now', now: 'done', raised: 'done', done: 'skip', skip: 'todo' }[a.state] || 'todo';   // 2026-11-03: skip = not relevant
        a.state = nextState; if (feed) feed.setAgendaState(id, nextState);
        post('agenda', { id, title: a.title, state: nextState });
        break;
      }
      case 'pane-tab': S.ui.paneTab = b.dataset.tab; S.ui.briefEdit = false; break;
      case 'thread-open': S.ui.threadSel = b.dataset.thread; break;
      case 'thread-draft': return;
      case 'thread-new': {           // 08.12 (owner): "+" is a new chat for another question
        S.ui.threadSel = 'new'; render();
        const inp = $('thInput'); if (inp) { inp.value = ''; inp.focus(); }
        return;
      }
      case 'open-thread': S.ui.threadSel = b.dataset.thread; openTab('questions'); return;
      case 'thread-clarify': askThread(b.dataset.text, b.dataset.thread); break;
      case 'open-source': post('open-source', { ref: b.dataset.ref }); return;
      case 'pane-close': closePane(); return;
      case 'crit-map': openTab('deal'); return;     // PB-114: the criteria map opens the Deal tab
      case 'deal-cycle': {
        const c = S.deal && S.deal.criteria.find((x) => x.key === b.dataset.key);
        if (c) {
          c.state = c.state === 'unknown' ? 'partial' : c.state === 'partial' ? 'known' : 'unknown';
          S.deal.known = S.deal.criteria.filter((x) => x.state === 'known').length;
          post('setting', { key: 'deal_fix', value: `${c.key}|${c.state}|${c.what || ''}` });
        }
        break;
      }
      case 'sheet-tab': S.ui.sheet = b.dataset.tab; S.ui.briefEdit = false; break;
      case 'close-sheet': S.ui.sheet = null; S.ui.briefEdit = false; break;
      case 'follow': S.ui.follow = true; break;
      case 'name': openNamePopover(b.dataset.sid, b); return;
      case 'name-pick': {   // 0.8.5 fix: one click on a suggested name from the voice library
        const sid = b.dataset.sid, name = b.dataset.name, sp = S.speakers[sid] || {};
        const side = (S.rosterSide && S.rosterSide[name]) || sp.side || 'team';
        S.speakers[sid] = Object.assign({}, sp, { name, side, suggestions: [] });
        if (feed) feed.speakers[sid] = Object.assign({}, feed.speakers[sid], { name, side, suggestions: [] });
        post('name-speaker', { speakerId: sid, name, side });
        render(); return;
      }
      case 'line-who': openLinePopover(b.dataset.i, b); return;
      case 'spk-toggle': {
        const vis = !!document.querySelector('.spk-card');
        S.ui.spkOpen = !vis;
        if (S.ui.spkOpen && !cardVoice(speakerList())) { const u = speakerList().find(([, sp]) => !sp.name); if (u) { S.ui.spkCard = u[0]; delete S.ui.spkSnooze[u[0]]; } }
        render(); return;
      }
      case 'spk-collapse': {   // 0.10.0 (owner 12.11): the Speakers chevron; the choice is a prompter pref (all calls)
        S.ui.spkCollapsed = !S.ui.spkCollapsed;
        PREFS.spk_collapsed = S.ui.spkCollapsed ? '1' : '0';
        post('pref', { k: 'spk_collapsed', v: PREFS.spk_collapsed });
        render(); return;
      }
      case 'spk-card': S.ui.spkCard = b.dataset.sid; S.ui.spkOpen = true; delete S.ui.spkSnooze[b.dataset.sid]; render(); return;
      case 'spk-who': openWhoSheet({ sid: b.dataset.sid, anchor: b }); return;      // 2026-11-05: the card's Name this voice
      case 'spk-notnow': {   // 0.8.6 (F3): the card of this voice waits for its next 60 s of speech
        const sid = b.dataset.sid; S.ui.spkSnooze[sid] = (S.speakers[sid] || {}).seconds || 0;
        if (S.ui.spkCard === sid) S.ui.spkCard = null;
        render(); return;
      }
      case 'line-mine': { const l = S.transcript[+b.dataset.i]; if (l) mine(l.text, '', ''); return; }
      case 'ext-mine': { const o = (S.openItems || []).find((x) => x.id === b.dataset.id); if (o) mine(o.text, o.id, o.text); return; }
      case 'ext-remove': post('onme-remove', { id: b.dataset.id }); S.openItems = (S.openItems || []).filter((x) => x.id !== b.dataset.id); S.notionItems = (S.notionItems || []).filter((x) => x.id !== b.dataset.id); S.hubspotItems = (S.hubspotItems || []).filter((x) => x.id !== b.dataset.id); render(); return;
      case 'spk-side': {
        const sid = b.dataset.sid, side = b.dataset.side, sp = S.speakers[sid] || {};
        S.speakers[sid] = Object.assign({}, sp, { side });
        if (feed) feed.speakers[sid] = Object.assign({}, feed.speakers[sid], { side });
        post('setting', { key: 'speaker_side', value: sid + '|' + side });
        render(); return;
      }
      case 'line-del': case 'line-undel': {
        const l = S.transcript[+b.dataset.i]; if (!l || !l.t) return;
        const k = lineKey(l), v = l.t + '|' + String(l.text || '').slice(0, 40).replace(/\|/g, ' ');
        if (act === 'line-undel') { delete S.ui.lineDel[k]; post('setting', { key: 'line_undelete', value: v }); }
        else if (S.ui.delArm !== k) { S.ui.delArm = k; render(); return; }
        else { S.ui.lineDel[k] = true; S.ui.delArm = null; post('setting', { key: 'line_delete', value: v }); showToast({ text: T().lineDeleted, kind: 'ok', at: Date.now() }); }
        render(); return;
      }
      case 'onme-edit': S.ui.onmeEdit = id; render(); { const i = $('onmeEditInput'); if (i) { i.focus(); i.select(); i.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); i.parentNode.querySelector('[data-act=onme-save]').click(); } if (e.key === 'Escape') { S.ui.onmeEdit = null; render(); } e.stopPropagation(); }; } } return;
      case 'onme-cancel': S.ui.onmeEdit = null; render(); return;
      case 'onme-save': case 'onme-notmine': {
        const o = S.onMe.find((x) => x.id === id); if (!o) return;
        const v = act === 'onme-notmine' ? '' : (($('onmeEditInput') || {}).value || '').replace(/\s+/g, ' ').trim();
        if (act === 'onme-save' && (!v || v === o.text)) { S.ui.onmeEdit = null; render(); return; }
        S.ui.onmeEdit = null;
        if (feed) feed.fixOnMe(id, v); else S.onMe = S.onMe.filter((x) => x.id !== id);
        post('onme-fix', { id, text: o.text, newText: v });
        render(); return;
      }
      case 'onme-toggle': {
        const o = S.onMe.find((x) => x.id === id);
        if (o) { o.done = b.checked; if (feed) feed.toggleOnMe(id, o.done); post('onme-toggle', { id, done: o.done, text: o.text }); }
        break;
      }
      case 'start': S.call.state = 'live'; post('start'); break;
      case 'rec-menu': S.ui.recMenu = !S.ui.recMenu; break;
      case 'ai-toggle': S.ui.aiOpen = !S.ui.aiOpen; break;     // 0.10.0 (AI chain)
      case 'rec-start': S.ui.recMenu = false; S.rec = Object.assign({}, S.rec, { state: 'starting' }); post('rec', { a: 'start', kind: b.dataset.kind || 'video' }); break;
      case 'rec-pause': S.ui.recMenu = false; post('rec', { a: 'pause' }); return;
      case 'rec-resume': S.ui.recMenu = false; post('rec', { a: 'resume' }); return;
      case 'rec-stop': S.ui.recMenu = false; post('rec', { a: 'stop' }); break;
      case 'rec-source': S.ui.recMenu = false; post('rec', { a: 'source' }); break;
      case 'rec-settings': S.ui.recMenu = false; post('rec', { a: 'settings' }); break;
      case 'rec-arm': S.rec = Object.assign({}, S.rec, { arm: Object.assign({}, (S.rec || {}).arm, { kind: b.dataset.kind }) }); post('rec', { a: 'arm', kind: b.dataset.kind }); break;
      case 'rec-arm-pick': post('rec', { a: 'arm-pick' }); return;
      case 'open-brief': openTab('brief'); return;
      case 'brief-edit': S.ui.briefEdit = true; break;
      case 'brief-cancel': S.ui.briefEdit = false; break;
      case 'brief-save': {
        const v = $('briefEdit') ? $('briefEdit').value : '';
        S.ui.briefEdit = false;
        if (v && v !== S.briefText) { post('prepdoc', { text: v }); if (feed) feed.setPrepDoc({ text: v, at: feed.briefAt }); }
        break;
      }
      case 'prepare-next': post('prepare-next', { id: S.next && S.next.id }); return;
      case 'open-next': post('open-next', { id: S.next && S.next.id }); return;
      case 'present-next': case 'dk-next': dkNext(); return;
      case 'present-prev': case 'dk-prev': dkJump(DK.idx - 1); return;
      case 'slide-go': goSlide(+b.dataset.n, 'manual'); return;
      // 0.9.7: the 0.7.5 controls (rules/presentation.yaml > window)
      case 'dk-start': { const first = DK.elapsed === 0 && !DK.running; dkStartStop(); if (first) dkSetCur(DK.idx, false, false, 'manual'); return; }
      case 'dk-auto': DK.auto = !DK.auto; dkPref('deck_auto', DK.auto ? '1' : '0'); DK.offset = DK.auto ? DK.cs[DK.idx] - DK.elapsed : 0; dkUpdate(); return;
      case 'dk-comp': DK.compress = !DK.compress; dkUpdate(); return;
      case 'dk-snd': DK.sound = !DK.sound; dkPref('deck_sound', DK.sound ? '1' : '0'); dkUpdate(); return;
      case 'dk-reset': dkReset(); return;
      case 'dk-swap': DK.swap = !DK.swap; dkPref('deck_swap', DK.swap ? '1' : '0'); $('app').classList.toggle('pm-swap', DK.swap); dkUpdate(); return;
      case 'dk-split': DK.split = !DK.isSplit; dkPref('deck_split', DK.split ? '1' : '0'); render(); return;
      case 'dk-seg': dkJump(+b.dataset.i); return;
      case 'dk-take': { const n = +b.dataset.n; DK.open[n] = !DK.open[n]; render(); return; }
      case 'dk-close': { const w = $('dkWrap'); if (w) w.classList.remove('on'); return; }
      case 'add30': add30(+b.dataset.n); return;
      case 'stop-follow': S.syncA = null; post('stop-follow'); render(); return;
      case 'attach-deck': post('attach-deck'); return;
      case 'lang-menu': if (b.disabled) return; if (S.ui.langMenu) { closeLangMenu(true); return; } showLangMenu(); return;
      case 'lang-set': pickLang(b.dataset.v); return;
      case 'lang-tog': langToggle(b.dataset.c); return;
      case 'lang-main': langMakeMain(b.dataset.c); return;
      case 'lang-tips-open': langTipsMode(true); return;
      case 'lang-tips-pick': tipsLangSet(b.dataset.c, true); langTipsMode(false); return;
      case 'lang-done': { const d = S.ui.langDraft; if (d && d.tips) { langTipsMode(false); return; } if (d && d.langs.length) pickLang(d.langs.join('+')); return; }
      case 'lang-line-close': S.ui.langLineClosed = S.call.startedAt; render(); return;
      case 'lang-line-change': S.ui.langLineClosed = S.call.startedAt;
        if (S.view === 'card') { S.ui.pendingLang = true; post('expand'); } else showLangMenu();
        return;
      case 'tips-lang-set': tipsLangSet(b.dataset.l, true); render(); return;
      case 'card-transcript': cardTranscript(); return;
      case 'ask-b': answerAsk(b.dataset.b); return;
      case 'lang-offer': answerLangOffer(b.dataset.b); return;   // PB-267
      case 'notice-act': if (S.notice) post('notice', { id: S.notice.id, item: 'act' }); S.notice = null; render(); return;
      case 'notice-close': if (S.notice) post('notice', { id: S.notice.id, item: 'close' }); S.notice = null; render(); return;
      case 'meetend-stop': post('meetend', { item: 'stop' }); S.meetEnd = null; render(); return;
      case 'meetend-keep': post('meetend', { item: 'keep' }); S.meetEnd = null; render(); return;
      case 'sys-restart': post('sys', { item: 'restart' }); return;
      case 'sys-check': post('sys', { item: 'check' }); return;
      case 'sys-more': S.ui.sysOpen = !(S.ui.sysOpen == null ? (S.sys && S.sys.kind === 'notRecording') : S.ui.sysOpen); break;
      case 'menu': {
        const item = b.dataset.item; S.ui.menuOpen = false;
        if (item === 'hero') { setHeroOff(!heroOffNow()); S.ui.heroOverride = null; }
        else if (item === 'present-off') { post('attach-deck'); render(); return; }
        else if (item === 'present') { S.ui.presentForced = !presenting(); post('setting', { key: 'call_type', value: S.ui.presentForced ? 'presentation' : 'auto' }); }
        else if (item === 'transcript' || item === 'brief') { openTab(item); return; }
        else if (item === 'ai-open') S.ui.aiOpen = true;   // Daybook: the AI icon is in the head only when something is wrong
        else if (item === 'pause') { togglePause(); return; }
        else if (item === 'mute') { toggleMute(); return; }
        // PB-405 (Windows menu items of winMenuItems): the head's own actions; none of them goes to the shell as a menu item
        else if (item === 'proactive') { toggleProactive(); return; }
        else if (item === 'lang-menu') { if (!b.classList.contains('off')) { showLangMenu(); return; } }
        else if (item === 'deal') { openTab('deal'); return; }
        else if (item === 'rec-start-video' || item === 'rec-start-audio') {
          if (S.rec && (S.rec.state === 'choosing' || S.rec.state === 'starting')) { render(); return; }
          S.rec = Object.assign({}, S.rec, { state: 'starting' }); post('rec', { a: 'start', kind: item === 'rec-start-audio' ? 'audio' : 'video' });
        }
        else if (/^rec-(pause|resume|stop|source|settings)$/.test(item)) post('rec', { a: item.slice(4) });
        else if (item && item.startsWith('kind:')) post('setting', { key: 'call_kind', value: item.slice(5) });   // PB-250
        else if (item === 'kind-reset') post('setting', { key: 'call_kind', value: 'auto' });
        else post('menu', { item });
        break;
      }
      default: return;
    }
    render();
  });
  // 0.8.6: ticks on register and Notion items, "Same person as", the card's name field and "Add to On me"
  document.addEventListener('change', (e) => {
    if (e.target && e.target.id === 'dkMode') {   // 0.9.7: My slides / All slides
      DK.mode = e.target.value === 'mine' ? 'mine' : 'all'; dkPref('deck_mode', DK.mode);
      if (!DK.running) Object.assign(DK, { elapsed: 0, offset: 0, enter: {}, warned: {}, finished: false, entryLag: 0 });
      render(); return;
    }
    if (e.target && e.target.id === 'dkMin') {    // 0.9.7: the talk time in minutes; the slide budgets scale to it
      let x = parseInt(e.target.value, 10); if (!x || x < 1) x = 1; if (x > 180) x = 180;
      DK.min = x; render(); return;
    }
    const el = e.target;
    if (el.dataset && el.dataset.act === 'ext-toggle') {
      const id = el.dataset.id, done = el.checked;
      for (const k of ['openItems', 'notionItems', 'hubspotItems']) S[k] = (S[k] || []).map((x) => x.id === id ? Object.assign({}, x, { done }) : x);
      post('ext-tick', { id, done }); render();
    } else if (el.classList && el.classList.contains('spk-same') && el.value) {
      post('setting', { key: 'speaker_merge', value: el.dataset.sid + '|' + el.value });
      const to = S.speakers[el.value] || {};
      S.speakers[el.dataset.sid] = Object.assign({}, S.speakers[el.dataset.sid], { name: to.name, side: to.side });
      if (S.ui.spkCard === el.dataset.sid) S.ui.spkCard = null;
      render();
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && S.ask) { e.preventDefault(); answerAsk('cancel'); return; }   // 0.26.0: Esc = Cancel
    if (e.target && e.target.matches && e.target.matches('.ratebox input')) {   // 0.9.4: the rating comment
      if (e.key === 'Enter') { e.preventDefault(); const sb = e.target.closest('.ratebox').querySelector('[data-act=rate-save]'); if (sb) sb.click(); }
      else if (e.key === 'Escape') { S.ui.rateOpen = null; render(); }
      e.stopPropagation(); return;
    }
    if (e.key === 'Enter' && e.target && e.target.id === 'spkCardName') {
      const sid = e.target.dataset.sid, name = e.target.value.replace(/\s+/g, ' ').trim().slice(0, 60);
      if (!name) return;
      e.preventDefault();
      const sp = S.speakers[sid] || {}, side = sp.side || (S.rosterSide && S.rosterSide[name]) || 'client';
      S.speakers[sid] = Object.assign({}, sp, { name, side, suggestions: [] });
      if (feed) feed.speakers[sid] = Object.assign({}, feed.speakers[sid], { name, side, suggestions: [] });
      post('name-speaker', { speakerId: sid, name, side });
      e.target.blur(); if (S.ui.spkCard === sid) S.ui.spkCard = null; render(); return;
    }
    if (e.key === 'Enter' && e.target && e.target.id === 'onmeAdd') {
      const v = e.target.value.replace(/\s+/g, ' ').trim();
      if (!v) return;
      e.preventDefault(); e.target.value = ''; e.target.blur();
      S.mineN += 1; const tag = 'mine' + S.mineN;
      S.minePending.push({ tag, text: v.slice(0, 160) });
      post('onme-mine', { text: v, fromId: '', fromText: '', typed: true });
      render(); return;
    }
    if (e.target.classList && e.target.classList.contains('row') && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); e.target.click(); }
    if (e.metaKey && (e.key === '=' || e.key === '+' || e.key === '-' || e.key === '0')) { e.preventDefault(); post('zoom', { step: e.key === '-' ? -1 : e.key === '0' ? 0 : 1 }); return; }
    if (e.metaKey && e.shiftKey && !e.ctrlKey && !e.altKey && !e.isComposing && (e.key === 't' || e.key === 'T')) { e.preventDefault(); toggleTranscript(); return; }   // PB-49
    if (S.ui.langMenu && e.target && e.target.closest && e.target.closest('#langMenu') && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault(); const it = Array.from($('langMenu').querySelectorAll('#langFind,.lpick:not(:disabled),.tipsin button,.ldone:not(:disabled)'));
      const row = document.activeElement.closest('.lrow'), i = it.indexOf(row ? row.querySelector('.lpick') : document.activeElement);
      it[(i + (e.key === 'ArrowDown' ? 1 : -1) + it.length) % it.length].focus(); return;
    }
    if (e.key === 'Enter' && e.target && e.target.id === 'langFind' && !e.isComposing) {   // Enter ticks the first language found
      e.preventDefault(); const f = e.target.value.trim() && $('langList').querySelector('.lpick:not(:disabled)'); if (f) { if (S.ui.langDraft && S.ui.langDraft.tips) f.click(); else langToggle(f.dataset.c); } return;
    }
    if (e.key === 'Escape' && S.ui.langMenu && S.ui.langDraft && S.ui.langDraft.tips) { e.preventDefault(); langTipsMode(false); return; }   // back to the call languages
    if (e.key === 'Escape' && S.ui.langMenu) { e.preventDefault(); closeLangMenu(false); const lb = $(WIN ? 'moreBtn' : 'langBtn'); if (lb) lb.focus(); return; }
    if (e.metaKey && e.key === ',') { e.preventDefault(); post('menu', { item: 'settings' }); return; }
    const typing = e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA');
    if (e.key === 'Escape') {
      if (S.ui.editing) { S.ui.editing = null; render(); return; }
      S.ui.menuOpen = false; S.ui.recMenu = false; S.ui.sheet = null; S.ui.heroOverride = null; $('pop').hidden = true; render();
    }
  });
  document.addEventListener('input', (e) => {
    if (!e.target || e.target.id !== 'langFind' || !S.ui.langDraft) return;
    const d = S.ui.langDraft; d.q = e.target.value; d.langs.forEach((c) => { if (d.top.indexOf(c) < 0) d.top.push(c); });   // after a search the ticked ones are on top
    renderLangMenu(); $('langList').scrollTop = 0;
  });
  $('moreBtn').addEventListener('click', () => { S.ui.menuOpen = !S.ui.menuOpen; renderMenu(); });
  $('micBtn').addEventListener('click', () => toggleMute());
  $('pauseBtn').addEventListener('click', () => togglePause());
  $('bulbBtn').addEventListener('click', () => toggleProactive());
  $('dealBtn').addEventListener('click', () => openTab('deal'));
  $('trBtn').addEventListener('click', () => toggleTranscript());
  $('onmeBtn').addEventListener('click', () => {
    if (S.ui.sheet === 'onme') { S.ui.sheet = null; render(); return; }
    if ((paneShown() || S.ui.paneGrown) && S.ui.paneTab === 'onme') { closePane(); return; }   // a second click closes it
    openTab('onme');
  });
  $('helpBtn').addEventListener('click', () => { post('help'); if (isDay() && dayTab() !== 'tips') dayGo('tips'); });
  $('ask').addEventListener('submit', (e) => {
    e.preventDefault();
    const v = $('askInput').value.trim(); if (!v) return;
    if (/^\/context\s+/i.test(v)) {
      const text = v.replace(/^\/context\s+/i, '').trim();
      if (text) { post('correct-context', { text }); $('askInput').value = ''; }
      return;
    }
    // ask threads (07.12): the question becomes a thread in the Questions tab; the field is free again at once
    const asked = askThread(v); $('askInput').value = '';
    if (isDay()) { S.ui.threadSel = asked; S.ui.tabAsked = asked; dayGo('questions'); }   // the answer comes there
  });
  document.addEventListener('submit', (e) => {
    if (e.target && e.target.id === 'cardAsk') {
      e.preventDefault();
      const inp = $('cardAskInput'), v = inp ? inp.value.trim() : '';
      if (v) cardAsk(v);
      return;
    }
    if (!e.target || e.target.id !== 'thForm') return;
    e.preventDefault();
    const inp = $('thInput'), v = inp ? inp.value.trim() : '';
    if (!v) return;
    if (e.target.dataset.thread) askThread(v, e.target.dataset.thread);
    else { const id = askThread(v); S.ui.threadSel = id; S.ui.tabAsked = id; }   // a new question from the tab's own field
    inp.value = ''; render();
  });
  document.addEventListener('wheel', (e) => {
    const row = e.target && e.target.closest && e.target.closest('.tabs, .thtabs');
    if (!row || row.scrollWidth <= row.clientWidth || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    row.scrollLeft += e.deltaY; e.preventDefault();
  }, { passive: false });
  document.addEventListener('scroll', (e) => {
    const pb = e.target;
    if (!pb || !pb.classList || !pb.classList.contains('panebody')) return;
    const atEnd = pb.scrollTop + pb.clientHeight >= pb.scrollHeight - 8;
    if (atEnd === S.ui.follow) return;
    S.ui.follow = atEnd;
    const f = pb.parentNode.querySelector('.panefoot');
    if (f) f.lastElementChild.outerHTML = atEnd ? `<span>${esc(T().following)}</span>` : `<button class="link" type="button" data-act="follow">${esc(T().jump)}</button>`;
  }, true);
  setInterval(() => { tick(); }, 1000);
  setInterval(() => { if (!S.ui.editing && !S.ui.briefEdit) render(); }, 30000);   // relative times, the 90 s hero rule

  /** Theme pass stage 4: 'card' | 'window'. The app sends 'window' after Expand moved this page into the tips window. */
  function setView(v) {
    S.view = v === 'card' ? 'card' : 'window';
    if (S.view === 'window' && S.ui.pendingLang) { S.ui.pendingLang = false; render(); showLangMenu(); return; }   // the card's "This call is in ...": Change
    if (S.view === 'window' && S.ui.pendingTr) { S.ui.pendingTr = false; openTab('transcript'); return; }
    if (S.view === 'window' && S.ui.pendingQ) { S.ui.pendingQ = false; openTab('questions'); return; }   // the card's "Open Questions"
    render();
  }
  // The card's height follows its content: the app keeps the top edge under the camera and sets the panel's height.
  let cardH = 0;
  // PB-120: when the pointer leaves a card that held a newer tip back, the newer tip comes at once
  if ($('tcard')) $('tcard').addEventListener('mouseleave', () => { if (S.ui.cardHeld) render(); });
  if (window.ResizeObserver && $('tcard')) new ResizeObserver(() => {
    if (S.view !== 'card') return;
    const h = Math.ceil($('tcard').getBoundingClientRect().height);
    if (h > 0 && h !== cardH) { cardH = h; post('size', { h }); }
  }).observe($('tcard'));

  /** PB-49: below 760 px the exit group (End call, Home, More) is drawn in row 1; move it in the DOM too so Tab follows the picture. */
  function syncBarOrder() {
    const bar = document.querySelector('header.bar'), brk = bar && bar.querySelector('.brk'), app = $('app');
    if (!brk || !app) return;
    const narrow = app.clientWidth < 760, ex = ['endBtn', 'homeBtn', 'moreBtn'].map($).filter(Boolean);
    if (ex.length < 3) return;
    const inRow1 = ex[0].compareDocumentPosition(brk) & Node.DOCUMENT_POSITION_FOLLOWING;
    if (narrow && !inRow1) ex.forEach((x) => bar.insertBefore(x, brk));
    else if (!narrow && inRow1) ex.forEach((x) => bar.appendChild(x));
  }
  if (window.ResizeObserver && $('app')) new ResizeObserver(syncBarOrder).observe($('app'));
  if (window.ResizeObserver && $('app')) new ResizeObserver((en) => { const w = en && en[0] && en[0].contentRect ? Math.round(en[0].contentRect.width) : 0; if (w) dayW = w; dayFit(); }).observe($('app'));   // PB-376: render only when the breakpoint is crossed
  syncBarOrder();

  // PB-467: the endless animations (the ring, the level bars, the blinking dot) draw a frame all the time. They stop (still, at
  // their resting look) in Light mode (the recorder's status), on battery and while the window is covered (the shell, setCalm)
  // and while the page is hidden. <html data-calm="light|battery|covered|hidden"> is the switch, tips.css does the rest.
  const CALM = { light: false, battery: false, covered: false, hidden: !!document.hidden };
  function applyCalm() {
    const why = ['light', 'battery', 'covered', 'hidden'].find((k) => CALM[k]);
    if (why) document.documentElement.setAttribute('data-calm', why); else document.documentElement.removeAttribute('data-calm');
  }
  document.addEventListener('visibilitychange', () => { CALM.hidden = !!document.hidden; applyCalm(); });
  applyCalm();

  // ---------- Public API ----------
  window.LiveTips = {
    /** PB-467: {battery, covered} from the shell (each key optional); the page itself adds Light mode and a hidden page. */
    setCalm(c) {
      c = c || {};
      if (c.battery !== undefined) CALM.battery = !!c.battery;
      if (c.covered !== undefined) CALM.covered = !!c.covered;
      applyCalm();
    },
    setState(partial) {
      for (const k of Object.keys(partial || {})) {
        if (k === 'call') { S.call = Object.assign({}, S.call, partial.call); S.call.mode = 'normal'; }   // a stored compact mode is ignored
        else if (k === 'keys') S.keys = mergeKeys(S.keys, partial.keys);
        else if (k === 'speakers') S[k] = Object.assign({}, S[k], partial[k]);
        else if (k === 'ui') S.ui = Object.assign({}, S.ui, partial.ui);
        else if (k === 'toast') showToast(partial.toast);
        else S[k] = partial[k];
      }
      if (S.ui.heroOverride && !S.cards.some((c) => c.id === S.ui.heroOverride)) S.ui.heroOverride = null;
      render();
    },
    setLang(l) { S.lang = STR[l] ? l : 'en'; if (feed) feed.emit(); render(); post('setting', { key: 'ui_lang', value: S.lang }); },
    setTheme(th) { S.theme = th; render(); },
    setStyle(st) { if (STYLES.includes(st)) { S.style = st; render(); } },     // redesign block 1: the app's style changed
    setOpacity(v) { document.documentElement.style.setProperty('--fade', String(Math.max(0.35, Math.min(1, +v || 1)))); },
    setMode,
    setKeys(k) { S.keys = mergeKeys(S.keys, k); render(); },
    togglePause, toggleMute, unmute, toggleProactive, openTab, setView,
    /** 0.8.5 shortcuts: 'prev' | 'next' | 'add30' | 'mode'. */
    presentKey(k) {
      if (k === 'mode') { S.ui.presentForced = !presenting(); render(); return; }
      if (!presenting() || !S.steps.length) return;
      if (k === 'prev') stepBy(-1); else if (k === 'next') stepBy(1); else if (k === 'add30' && dkCur()) add30(dkCur().n);
    },
    /** Sync A (app only): the slide number read from Keynote or PowerPoint; null when not following. */
    setFollow(f) { S.syncA = f && f.n ? { app: String(f.app || ''), n: +f.n } : null; if (S.syncA && !DK.list.length) renderPresentation(); if (S.syncA) goSlide(S.syncA.n, String(f.app || '').toLowerCase().includes('power') ? 'powerpoint' : 'keynote'); else render(); },
    setThumbs(t) { S.thumbs = t || {}; render(); },
    /** 2026-11-10: {left: seconds} while the call is about to stop because the meeting ended; null hides it. */
    /** 0.26.0: the newest open notice of the app, {id, level, text, act, close}; null hides it. */
    setNotice(n) { S.notice = n && n.text ? n : null; render(); },
    /** 0.26.0 (block 2): the open question asked in the tips, {id, text, info, buttons}; null hides it. */
    setAsk(a) { S.ask = a && a.text ? a : null; render(); },
    setMeetEnd(m) { S.meetEnd = m && m.left != null ? { left: +m.left } : null; render(); },
    /** 0.8.5 (P7): the after-call screen: outcome, series, the follow-up draft. */
    setAfter(a) { S.after = a || null; render(); },
    /** {meeting: 'uk', langs: ['uk','en'], current: 'uk'}: the tips language, the call's languages (the switch shows for two or more). */
    /** 0.8.6 (D4): open register items of this project from earlier calls and the PM's Notion tasks:
     *  [{id, text, due, done, mine, owner, badge: 'CALL'|'N', status, fromCall, note}]; project = the group's name. */
    setOnYou(d) { S.openItems = (d && d.open) || []; S.notionItems = (d && d.notion) || []; S.notionProject = (d && d.project) || '';
      S.hubspotItems = (d && d.hubspot) || []; S.hubspotProject = (d && d.hubspotProject) || ''; render(); },
    /** 0.10.1 (A3): {name, show, label, change}: the call's project line under the header. */
    setProject(p) { S.proj = p || null; render(); },
    setSpeakerPrompt(sec) { S.spkPrompt = +sec || 15; render(); },
    setTipsLang(t) {
      const prev = S.tipsLang;   // the native push comes with the transcript file, it is not an ack: keep what the sidecar confirmed
      S.tipsLang = t && t.meeting ? { meeting: t.meeting, langs: Array.isArray(t.langs) ? t.langs : [], current: t.current || (prev && prev.meeting === t.meeting && prev.current) || t.meeting } : null;
      // PB-49: also what the call listens for ({call: ['uk','en'], cands: [...]}), until the recorder's status echo says it
      S.callLangSeed = t && t.meeting ? { langs: Array.isArray(t.call) ? t.call : [], main: (Array.isArray(t.call) && t.call[0]) || t.meeting, cands: Array.isArray(t.cands) ? t.cands : [] } : null;
      render();
    },
    help() { post('help'); },
    rename(title) { if (feed) feed.rename(title); },
    _state: S, _feed: feed
  };

  // The calls the app has always made (the item format is shared with the skill's window).
  if (feed) {
    window.addItems = (items) => feed.addItems(items);
    window.addThreadEvents = (events) => feed.addThreadEvents(events);     // ask threads (07.12): <call>.app.threads.jsonl
    window.setStatus = (s) => { feed.setStatus(s); CALM.light = !!s && s.load_mode === 'light'; applyCalm(); };   // PB-467
    window.addTranscript = (lines) => feed.addTranscript(lines);
    window.setTranscript = (lines) => feed.setTranscript(lines);      // PB-30: the transcript file was replaced
    window.updateTranscript = (events) => feed.updateTranscript(events);      // PB-30: a translated row, in place
    window.setSpeakers = (d) => feed.setSpeakers(d);
    window.setPrepDoc = (p) => feed.setPrepDoc(p);
    window.setPrep = (p) => feed.setPrep(p);
    window.setUpNext = (l) => feed.setUpNext(l);
    window.setStarting = () => { feed.starting = Date.now(); feed.emit(); };
    window.setEnding = () => { feed.ending = true; feed.emit(); };
    window.toastMsg = (m) => showToast({ text: String(m || ''), kind: 'warn', at: Date.now() });
    window.ackSetting = () => showToast({ text: tr('applied'), kind: 'ok', at: Date.now() });
    window.setUiLang = (l) => window.LiveTips.setLang(l);
    window.setPinned = () => {};
    window.enableGlass = () => {};
  }
  if (PREFS.opacity) window.LiveTips.setOpacity(PREFS.opacity);
  if (PREFS.keys) S.keys = mergeKeys(S.keys, PREFS.keys);
  // PB-294: a shell that cannot do everything the Mac window does (Windows) lists what it lacks in LT_PREFS.unsupported
  // = { acts: [data-act...], menu: [data-item...], hide: [css selector...] }. Those controls are hidden and a click on one
  // does nothing. Without LT_PREFS.unsupported (the Mac) nothing here runs.
  (function platformLimits() {
    const U = PREFS.unsupported;
    if (!U || typeof U !== 'object') return;
    const acts = new Set(U.acts || []), menu = new Set(U.menu || []);
    const q = (s) => String(s).replace(/["\\]/g, '');
    const css = [].concat(
      (U.acts || []).map((a) => `[data-act="${q(a)}"]`),
      (U.menu || []).map((m) => `[data-act="menu"][data-item="${q(m)}"]`),
      (U.hide || []).map((h) => String(h).replace(/[{}<>]/g, ''))
    );
    if (css.length) {
      const st = document.createElement('style');
      st.id = 'platformLimits';
      st.textContent = css.join(',') + '{display:none !important}';
      document.head.appendChild(st);
    }
    document.documentElement.dataset.platform = String(PREFS.platform || '');
    // capture phase: before the page's own click handler, so a hidden control that is reached by a script does nothing
    document.addEventListener('click', (e) => {
      const b = e.target.closest && e.target.closest('[data-act]'); if (!b) return;
      if (acts.has(b.dataset.act) || (b.dataset.act === 'menu' && menu.has(b.dataset.item))) { e.preventDefault(); e.stopImmediatePropagation(); }
    }, true);
  })();
  render();
  if (inApp) { post('setting', { key: 'ui_lang', value: S.lang }); post('ready'); }

  if (window.matchMedia) window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (S.theme === 'auto' && S.style !== 'classic') render(); });

  // ---------- Demo data when opened in a browser (?state=ready|empty, ?lang=uk, ?theme=dark, ?mode=presentation, ?left=4, ?spk=open) ----------
  if (!inApp) {
    const now = Date.now(), min = 60000;
    const q = new URLSearchParams(location.search);
    if (q.get('spk') === 'open') S.ui.spkCollapsed = false;      // 0.10.0: the Speakers block expanded
    // PB-49 (webshots): ?call_lang=en|uk|uk+en, ?lang_menu=open, ?pending=1, ?mode=card, ?pane=off (a wide window with the panel closed), ?since=3 (seconds since the start)
    { const cl = (q.get('call_lang') || 'en').split(/[+\s]/); S.callLangSeed = { langs: cl, main: cl[0], cands: ['uk', 'en'] }; S.tipsLang = { meeting: cl[0], langs: cl.length > 1 ? cl : [], current: cl[0] }; }
    if (q.get('lang_menu') === 'open') openLangMenu();
    if (q.get('pending') === '1') S.ui.langPending = { value: 'uk', langs: ['uk'], main: 'uk', at: Date.now() + 3.6e6, demo: true };
    if (q.get('mode') === 'card') S.view = 'card';
    if (q.get('sheet') === 'transcript') S.ui.sheet = 'transcript';
    if (q.get('pane') === 'off') S.ui.paneOff = true;
    if (q.get('day')) { S.ui.dayTab = q.get('day'); S.ui.agendaOpen = q.get('day') === 'speech'; }   // Daybook: the view that opens
    window.LiveTips.setState({
      lang: q.get('lang') || 'en', theme: q.get('theme') || 'auto',
      call: { title: 'Orbit weekly with the client', state: q.get('state') === 'ready' ? 'ready' : q.get('state') === 'ended' ? 'ended' : 'live', briefLine: 'Meeting Sheet ready · 09:40',
              startedAt: q.get('since') ? now - Number(q.get('since')) * 1000 : q.get('state') === 'empty' ? now - 42000 : now - 32 * min - 14000, minutesLeft: Number(q.get('left') || 13),
              mode: 'normal', recap: 'export on Tuesday, our QA tests week one, names from you by Friday.',
              presenting: q.get('mode') === 'presentation', presType: q.get('mode') === 'presentation' },
      agenda: [
        { id: 'a1', title: 'Export release date', state: 'done' },
        { id: 'a2', title: 'Who tests the pilot', state: 'now' },
        { id: 'a3', title: 'Test accounts', state: 'todo' }
      ],
      cards: q.get('state') ? [] : [
        { id: 'c5', kind: 'answer', who: 'Emily C.', question: 'Who tests the pilot?', say: 'Our QA covers the first week, then your team takes over.', source: 'Kick-off notes, 21 Oct: 5 pilot users, names by Friday', at: now - 10000, state: 'active', raw: {} },
        { id: 'c4', kind: 'turn', say: 'Pilot plan: 5 users, 2 weeks, starts Monday', at: now - 2 * min, state: 'active', raw: {} },
        { id: 'c3', kind: 'onme', say: 'Send the test account list today', at: now - 6 * min, state: 'active', raw: {} },
        { id: 'r:demo', kind: 'risk', quiet: true, who: 'David K.', say: 'If the API release slips, the pilot moves a week', at: now - 8 * min, state: 'active', raw: {} },
        { id: 'k:c-demo', kind: 'onme', quiet: true, say: 'Share the pilot schedule with Emily', commit: { id: 'c-demo', text: 'Share the pilot schedule with Emily', mine: true }, at: now - 7 * min, state: 'active', raw: {} },
        { id: 'c2', kind: 'docs', say: 'Pilot: 5 users, list from the client', meta: 'You searched: pilot users', source: 'kickoff-notes.md', at: now - 8 * min, state: 'active', raw: {} },
        { id: 'c1', kind: 'answer', who: 'Emily C.', question: 'When is the export live?', say: 'Tuesday, after the review', at: now - 12 * min, state: 'done', raw: {} }
      ],
      onMe: [ { id: 'o1', text: 'Send the test account list', due: 'Today' }, { id: 'o2', text: 'Add 2 support users to the pilot', due: 'This week' } ],
      next: { title: 'Team retro', startsInMin: 8, prepared: false },
      speakers: { S1: { name: 'Emily', side: 'client', seconds: 410 }, me: { name: 'Me', side: 'team' }, S3: { name: 'David', side: 'client', seconds: 190 }, S4: { name: '', label: 'Speaker 4', seconds: 42, lastQuote: 'Can we add two people from support to the pilot?' } },
      transcript: [
        { speakerId: 'S1', text: 'When is the export live for our users?' },
        { speakerId: 'me', text: 'It is on dev now, production on Tuesday after the review.' },
        { speakerId: 'S3', text: 'Good. And the test accounts, who sends those?' },
        { speakerId: 'me', text: 'I will send the list today.' },
        { speakerId: 'S4', text: 'Can we add two people from support to the pilot?' },
        { speakerId: 'S1', text: 'And who tests the pilot itself?' }
      ],
      brief: { goal: 'Agree the pilot plan and the export release date.', sections: [
        { title: 'Open from last call', items: ['Test accounts from the client (open)', 'Who tests the pilot (partly answered)'] },
        { title: 'Risks', items: ['Pilot slips if the test accounts are late'] } ] },
      steps: [
        { n: 1, title: 'Why a pilot', who: 'me', secs: 90, numbers: ['5 users', '2 weeks', '1 h a day'], say: [],
          body: [{ k: 'p', t: 'We want to know one thing before the full rollout: does the export save your team an hour a day?' },
                 { k: 'p', t: 'Five users for two weeks give us that answer with real work, not a demo.' },
                 { k: 's', t: 'Last quarter the manual export took about 6 hours a week per person.' }],
          qa: [{ q: 'Why only five users?', a: 'Five covers both teams and keeps support to one person.' }] },
        { n: 2, title: 'What we found in the CRM', who: 'other', speaker: 'Emily', secs: 120, numbers: ['216 calls', '4 meetings'],
          body: [{ k: 'p', t: 'Almost nothing in the CRM is logged by itself: all 216 calls this year were typed in by hand.' },
                 { k: 'c', t: 'Mike, do you know why the call notes stopped in January?' }] },
        { n: 3, title: 'Plan and dates', who: 'me', secs: 120, numbers: ['Monday', 'day 10'],
          body: [{ k: 'p', t: 'We start on Monday and review on day 10, so you get the numbers before the budget meeting.' },
                 { k: 'h', t: 'Pause for questions' }] },
        { n: 4, title: 'What we need from you', who: 'me', secs: 60, canSkip: true,
          body: [{ k: 'p', t: 'Two things from your side: the names by Friday and the test accounts by Thursday.' }] } ],
      deckMeta: { talkMin: 6, qaMin: 2 }
    });
    if (q.get('speech') === '1') { S.cards.push({ id: 'u:speech', kind: 'turn', say: 'Open with the pilot plan', items: ['Export is on dev, production on Tuesday', 'Pilot: 5 users, 2 weeks', 'We need the names by Friday'], fulls: ['The export passed our own checks on Friday. It goes to production on Tuesday after the review.', '', ''], at: now - 30 * min, state: 'active', raw: {} }); render(); }
  }

  // 0.9.1 (owner): drag the border between the tips and the side panel (Transcript, On me, Brief). The width is kept
  // in this window's storage (per Mac); double-click or Home key resets it. Arrows move it by 24 px.
  (function paneSplit() {
    const split = document.getElementById('split'), app = document.querySelector('.app');
    if (!split || !app) return;
    const KEY = 'pacenote.paneWidth', MIN = 260, MAIN_MIN = 360;
    const clamp = w => Math.round(Math.max(MIN, Math.min(w, app.clientWidth - MAIN_MIN)));
    const apply = w => { if (w) app.style.setProperty('--pane-w', clamp(w) + 'px'); else app.style.removeProperty('--pane-w'); };
    const save = w => { try { if (w) localStorage.setItem(KEY, String(w)); else localStorage.removeItem(KEY); } catch (e) {} };
    let saved = 0;
    try { saved = parseInt(localStorage.getItem(KEY) || '0', 10) || 0; } catch (e) {}
    if (saved) apply(saved);
    const current = () => { const p = document.getElementById('pane'); return p ? p.getBoundingClientRect().width : 0; };
    split.addEventListener('pointerdown', ev => {
      ev.preventDefault(); split.setPointerCapture(ev.pointerId); app.classList.add('resizing');
      const right = app.getBoundingClientRect().right;
      const move = e => { saved = clamp(right - e.clientX); apply(saved); };
      const up = () => { app.classList.remove('resizing'); split.removeEventListener('pointermove', move); split.removeEventListener('pointerup', up); split.removeEventListener('pointercancel', up); save(saved); };
      split.addEventListener('pointermove', move); split.addEventListener('pointerup', up); split.addEventListener('pointercancel', up);
    });
    split.addEventListener('dblclick', () => { saved = 0; apply(0); save(0); });
    split.addEventListener('keydown', e => {
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { saved = clamp(current() + (e.key === 'ArrowLeft' ? 24 : -24)); apply(saved); save(saved); e.preventDefault(); }
      else if (e.key === 'Home') { saved = 0; apply(0); save(0); e.preventDefault(); }
    });
    // a narrower window keeps the tips readable: the saved width is clamped again
    window.addEventListener('resize', () => { if (saved) apply(saved); });
  })();

  // 0.9.1 (owner): the open agenda's height. Drag its bottom edge; double-click or Home resets; arrows move by 24 px.
  (function agendaGrip() {
    const grip = document.getElementById('agendaGrip'), list = document.getElementById('agendaList'), app = document.querySelector('.app');
    if (!grip || !list || !app) return;
    const KEY = 'pacenote.agendaHeight', MIN = 60;
    const clamp = h => Math.round(Math.max(MIN, Math.min(h, window.innerHeight - 220)));
    const apply = h => { if (h) app.style.setProperty('--agenda-h', clamp(h) + 'px'); else app.style.removeProperty('--agenda-h'); };
    const save = h => { try { if (h) localStorage.setItem(KEY, String(h)); else localStorage.removeItem(KEY); } catch (e) {} };
    let saved = 0;
    try { saved = parseInt(localStorage.getItem(KEY) || '0', 10) || 0; } catch (e) {}
    if (saved) apply(saved);
    grip.addEventListener('pointerdown', ev => {
      ev.preventDefault(); grip.setPointerCapture(ev.pointerId); app.classList.add('resizing-v');
      const y0 = ev.clientY, h0 = list.getBoundingClientRect().height;
      const move = e => { saved = clamp(h0 + e.clientY - y0); apply(saved); };
      const up = () => { app.classList.remove('resizing-v'); grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', up); grip.removeEventListener('pointercancel', up); save(saved); };
      grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', up); grip.addEventListener('pointercancel', up);
    });
    grip.addEventListener('dblclick', () => { saved = 0; apply(0); save(0); });
    grip.addEventListener('keydown', e => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { saved = clamp(list.getBoundingClientRect().height + (e.key === 'ArrowDown' ? 24 : -24)); apply(saved); save(saved); e.preventDefault(); }
      else if (e.key === 'Home') { saved = 0; apply(0); save(0); e.preventDefault(); }
    });
    window.addEventListener('resize', () => { if (saved) apply(saved); });
  })();
})();
