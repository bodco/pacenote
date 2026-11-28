  // Web themes (the website and the web console): Classic, Roadbook, Broadsheet. Include after _themes.js.
  const SYS = '-apple-system, system-ui, Helvetica Neue, Arial, sans-serif';
  const CLB = { fD: SYS, fT: SYS, fM: 'ui-monospace, SF Mono, Menlo, monospace', caps: 'none', tW: 700, dLS: '-0.01em', iLS: '-0.01em', bLS: '0', bSize: 14, bigBtn: 16, tabSize: 15, secSize: 13, secLS: '0', lblCase: 'none', lblLS: '0', lblW: 500, stR: '50%', markSize: 19, markW: 800, markDot: '', heroW: 700, numSize: 88, numLS: '0', bigNum: 72, hlPad: 0, titleSize: 32, nrBg: 'transparent', nrPad: '0' };
  const clL = Object.assign({}, CLB, { bg: '#FFFFFF', surface: '#FFFFFF', surface2: '#F5F5F7', frame: '#C7C7CC', ink: '#1D1D1F', ink2: '#48484A', ink3: '#6E6E73', rule: '#E5E5EA', ruleStrong: '#C7C7CC', field: '#86868B', accent: '#0A6CFF', onAccent: '#FFFFFF', link: '#0A6CFF', markBg: 'transparent', markFg: '#1D1D1F', markDot: '#0A6CFF', hlBg: 'transparent', hlFg: '#1D1D1F', ready: '#15803D', readyText: '#15803D', notready: '#E8590C', notreadyText: '#1D1D1F', nrBg: '#E8590C', nrPad: '0 4px', rec: '#D70015', recText: '#D70015', answer: '#0A6CFF', docs: '#6B3FD1', edge: '#FFFFFF', p1: '#0A6CFF', p2: '#1D1D1F', p3: '#C7C7CC' });
  const clD = Object.assign({}, clL, { bg: '#1E1E20', surface: '#1E1E20', surface2: '#2C2C2E', frame: '#48484A', ink: '#F5F5F7', ink2: '#C7C7CC', ink3: '#98989D', rule: '#3A3A3C', ruleStrong: '#636366', field: '#636366', hlFg: '#F5F5F7', markFg: '#F5F5F7', markDot: '#4D9DFF', link: '#4D9DFF', answer: '#4D9DFF', readyText: '#4CD964', notready: '#FFB340', notreadyText: '#FFB340', nrBg: 'transparent', nrPad: '0', rec: '#FF453A', recText: '#FF6961', edge: '#1E1E20' });
  // web-only tokens: corner radius (r card, rb button, rf field), hero type, the highlighted words, the answer card, the motion curves
  const WX = {
    cl: { id: 'cl', r: '12px', rb: '8px', rf: '6px', bw: '1px', heroSize: 64, heroLS: '-0.025em', heroCase: 'none', heroLH: '1.04', h2Size: 40, h2LS: '-0.02em',
      hiBg: 'transparent', hiPad: '0', cardBg: 'surface2', cardBd: 'transparent', cardTop: '0', cardBar: '0', phBg: 'transparent', phPad: '0', nameSize: 20, nameW: 650, nameLS: '-0.01em', nameCase: 'none',
      mo: { ring: 'cubic-bezier(.3,0,.2,1)', draw: 'cubic-bezier(.45,0,.2,1)', bar: 'ease-in-out', br: '99px' } },
    rb: { id: 'rb', r: '0', rb: '0', rf: '0', bw: '1.5px', heroSize: 116, heroLS: '0', heroCase: 'uppercase', heroLH: '0.92', h2Size: 56, h2LS: '0',
      hiBg: '#FFD60A', hiPad: '0 10px', cardBg: 'surface', cardBd: 'ruleStrong', cardTop: '0', cardBar: '0', phBg: '#FFD60A', phPad: '2px 6px', nameSize: 27, nameW: 800, nameLS: '0.02em', nameCase: 'uppercase',
      mo: { ring: 'steps(4, end)', draw: 'steps(6, end)', bar: 'steps(3, end)', br: '0' } },
    bs: { id: 'bs', r: '0', rb: '0', rf: '0', bw: '1.5px', heroSize: 108, heroLS: '-0.055em', heroCase: 'none', heroLH: '0.92', h2Size: 52, h2LS: '-0.04em',
      hiBg: 'transparent', hiPad: '0', cardBg: 'bg', cardBd: 'transparent', cardTop: '4px', cardBar: '4px', phBg: 'transparent', phPad: '0', nameSize: 24, nameW: 900, nameLS: '-0.04em', nameCase: 'none',
      mo: { ring: 'cubic-bezier(.3,0,.2,1)', draw: 'cubic-bezier(.45,0,.2,1)', bar: 'ease-in-out', br: '99px' } } };
  const wt = (base, id) => { const x = WX[id]; const t = Object.assign({}, base, x);
    t.cardBg = base[x.cardBg]; t.cardBd = x.cardBd === 'transparent' ? 'transparent' : base[x.cardBd];
    t.hiFg = id === 'rb' ? '#0D0D0B' : base.accent === '#0B0B0C' ? base.ink : (id === 'bs' ? base.link : base.link);
    t.phFg = id === 'rb' ? '#0D0D0B' : base.ink;
    t.footBd = id === 'cl' ? '1px solid ' + base.rule : '3px solid ' + base.ruleStrong;
    t.secBd = id === 'cl' ? '0' : '3px solid ' + base.ruleStrong;
    t.btnBg = base.accent; t.btnFg = base.onAccent;
    return t; };
  // the site and the console take the style and mode set in the console (Platform › Style); default Roadbook Dark
  const WEB = [['Roadbook · Dark (default)', wt(rbD, 'rb'), 'rb'], ['Classic · Light', wt(clL, 'cl'), 'cl'], ['Broadsheet · Light', wt(bsL, 'bs'), 'bs']];
  const WEB2 = [['Roadbook · Light', wt(rbL, 'rb'), 'rb'], ['Classic · Dark', wt(clD, 'cl'), 'cl'], ['Broadsheet · Dark', wt(bsD, 'bs'), 'bs']];
  // motion data, the same as MO-Motion (r15); Classic moves like Broadsheet
  const SP = (t, px, o) => { o = o || {}; return { px, line: o.line || t.ink, dot: o.dot || t.markDot, track: o.track || t.rule, off: o.off == null ? 1 : o.off, op: o.op == null ? 1 : o.op, anim: o.still ? 'none' : 'pn-draw 1.6s ' + t.mo.draw + ' infinite' }; };
  const PG = (t, px, o) => { o = o || {}; return { px, bg: o.bg == null ? t.markBg : o.bg, line: t.markFg, dot: o.dot || t.rec, rs: o.rs == null ? 1 : o.rs, ro: o.ro == null ? 0 : o.ro, anim: o.still ? 'none' : 'pn-ping 1.6s ' + t.mo.ring + ' infinite' }; };
  const DUR = [0.9, 1.1, 1.3, 1.0, 1.2];
  const BR = (t, H, w, gap, o) => { o = o || {}; return { H, w, gap, c: o.c || t.rec, r: t.mo.br, bars: [0.5, 0.9, 0.35, 0.75, 0.55].map((s, i) => ({ s, anim: o.still ? 'none' : 'pn-bar ' + DUR[i] + 's ' + t.mo.bar + ' -' + (i * 0.17).toFixed(2) + 's infinite' })) }; };
  // segmented control item
  const sg = (t, list, on) => list.map((l, i) => { const o = l === on; return { l, on: String(o), bg: o ? (t.id === 'rb' ? t.hiBg : t.id === 'bs' ? t.ink : t.accent) : 'transparent', fg: o ? (t.id === 'rb' ? '#0D0D0B' : t.id === 'bs' ? t.bg : t.onAccent) : t.ink2, bl: i ? t.bw + ' solid ' + t.rule : '0', fw: o ? 700 : 500 }; });
