  // Classic, the one definition (PB-160, decision 1): the values of the app's Classic (the look before the redesign).
  // scripts/gen-theme.py reads this file (the lock covers it): PNTheme.classicLight and classicDark in
  // PNTheme+Tokens.swift, and the shared-role variables (--bg, --surface, --surface-2, --text, --text-2, --text-3,
  // --accent, --rec, --k-answer, --k-docs) in the GENERATED CLASSIC block of app/Resources/tips/tokens.css.
  // Published keys (the JSON of a later task): the 30 colours, fD fT fM, caps, rButton rCard rChip rField.
  // App-only keys, not published: turn onMe danger pending pendingFill (legacy roles), rGlass rSegment rTile rCheckbox
  // rWindow, ruleHeavy border hairline, bSize bigBtn tabSize secSize titleSize bigNum.
  // Keep one value per key and no comment inside a literal: the generator reads these literals as flat objects.
  const CLASSIC_L = {
    bg: '#F5F5F7', surface: '#FFFFFF', surface2: '#EEEEF1', frame: '#C7C7CC',
    ink: '#1D1D1F', ink2: '#3A3A3C', ink3: '#6E6E73',
    rule: '#E5E5EA', ruleStrong: '#C7C7CC', field: '#86868B', focus: '#FFFFFF',
    accent: '#0A6CFF', onAccent: '#FFFFFF', actEdge: '#0A6CFF', link: '#0A6CFF',
    hlBg: 'transparent', hlFg: '#1D1D1F',
    markBg: 'transparent', markFg: '#1D1D1F', markDot: '#0A6CFF',
    ready: '#15803D', readyText: '#15803D',
    notready: '#E8590C', notreadyText: '#1D1D1F', nrBg: '#E8590C',
    rec: '#FF3B30', recText: '#D70015',
    answer: '#0058B0', docs: '#7D3C9E', edge: '#FFFFFF',
    fD: 'system-ui', fT: 'system-ui', fM: 'ui-monospace', caps: 'none',
    rButton: 7, rCard: 14, rChip: 10, rField: 6,
    turn: '#1A7431', onMe: '#9A4600', danger: '#C4000F', pending: '#E8590C', pendingFill: '#FF8A00',
    rGlass: 14, rSegment: 6, rTile: 6, rCheckbox: 4, rWindow: 10, ruleHeavy: 1, border: 1, hairline: 1,
    bSize: 14, bigBtn: 16, tabSize: 15, secSize: 13, titleSize: 26, bigNum: 72,
  };
  const CLASSIC_D = {
    bg: '#1E1E20', surface: '#2C2C2E', surface2: '#3A3A3C', frame: '#48484A',
    ink: '#F5F5F7', ink2: '#C7C7CC', ink3: '#98989D',
    rule: '#3A3A3C', ruleStrong: '#636366', field: '#636366', focus: '#2C2C2E',
    accent: '#0A6CFF', onAccent: '#FFFFFF', actEdge: '#0A6CFF', link: '#4D9DFF',
    hlBg: 'transparent', hlFg: '#F5F5F7',
    markBg: 'transparent', markFg: '#F5F5F7', markDot: '#4D9DFF',
    ready: '#4CD964', readyText: '#4CD964',
    notready: '#FFB340', notreadyText: '#FFB340', nrBg: 'transparent',
    rec: '#FF453A', recText: '#FF6961',
    answer: '#64B5FF', docs: '#D29BF5', edge: '#1E1E20',
    fD: 'system-ui', fT: 'system-ui', fM: 'ui-monospace', caps: 'none',
    rButton: 7, rCard: 14, rChip: 10, rField: 6,
    turn: '#4CD964', onMe: '#FFB340', danger: '#FF6961', pending: '#FFA940', pendingFill: '#FFA826',
    rGlass: 14, rSegment: 6, rTile: 6, rCheckbox: 4, rWindow: 10, ruleHeavy: 1, border: 1, hairline: 1,
    bSize: 14, bigBtn: 16, tabSize: 15, secSize: 13, titleSize: 26, bigNum: 72,
  };
