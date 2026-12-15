"""Canvas board generator (redesign boards), PB-144: the theme source is the repo's design/themes/.

Ported from the redesign workspace's build.py; only the paths changed. The board sources (NAME.src.html and the
_x.part.html pieces they include) stay with the boards; the themes come from this repo, the same files
scripts/gen-theme.py builds the app and the web console from: _themes.js is embedded in every board, and an
%%INCLUDE(name)%% of a file that exists in design/themes/ (the web boards include _web.js, and _classic.js comes in
right before it) is read from there, not from --src.

Usage:  python3 design/boards/build.py --src BOARD_SOURCES_DIR [--out OUT_DIR] NAME [NAME ...]
  --src  the folder with NAME.src.html (or $PACENOTE_BOARD_SRC)
  --out  where NAME.dc.html is written (default: BOARD_SOURCES_DIR/out)
"""
import os, re, sys, pathlib


def _arg(flag, default=None):
    if flag in sys.argv:
        i = sys.argv.index(flag)
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return v
    return default


REPO = pathlib.Path(__file__).resolve().parents[2]
THEMES_DIR = REPO / 'design' / 'themes'
THEMES_JS = THEMES_DIR / '_themes.js'
_src = _arg('--src', os.environ.get('PACENOTE_BOARD_SRC'))
if not _src:
    sys.exit('usage: build.py --src BOARD_SOURCES_DIR [--out OUT_DIR] NAME [NAME ...]')
SRC = pathlib.Path(_src)
OUT = pathlib.Path(_arg('--out', str(SRC / 'out')))
OUT.mkdir(parents=True, exist_ok=True)
THEMES = THEMES_JS.read_text()

HEAD = '''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>%s</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&amp;family=Barlow:wght@400;500;600&amp;family=JetBrains+Mono:wght@400;600&amp;family=Inter+Tight:wght@400;500;600;700;800;900&amp;family=IBM+Plex+Mono:wght@400;500&amp;display=swap" rel="stylesheet">
<style>
body{margin:0}
button{cursor:pointer;margin:0}
a{text-underline-offset:3px}
@keyframes pn-draw{0%%{stroke-dashoffset:1;opacity:1}60%%,85%%{stroke-dashoffset:0;opacity:1}100%%{stroke-dashoffset:0;opacity:0}}
@keyframes pn-ping{0%%{transform:scale(1);opacity:.6}70%%,100%%{transform:scale(2.4);opacity:0}}
@keyframes pn-bar{0%%,100%%{transform:scaleY(.25)}50%%{transform:scaleY(1)}}
@media (prefers-reduced-motion:reduce){.pn-m{animation:none!important}}
</style>
</helmet>'''

LBL = 'font-family: {{w.t.fM}}; font-size: 11px; font-weight: {{w.t.lblW}}; letter-spacing: {{w.t.lblLS}}; text-transform: {{w.t.lblCase}}; color: {{w.t.ink3}}'
MONO = 'font-family: {{w.t.fM}}; font-size: 12px; font-weight: 600; text-transform: {{w.t.lblCase}}'
H2 = 'margin: 0; font-family: {{w.t.fD}}; font-size: {{w.t.secSize}}px; font-weight: 800; letter-spacing: {{w.t.secLS}}; text-transform: uppercase; line-height: 1.1'
BTNS = 'height: 32px; padding: 0 12px; background: transparent; color: {{w.t.ink}}; border: 1.5px solid {{w.t.ruleStrong}}; font-family: {{w.t.fD}}; font-size: {{w.t.bSize}}px; font-weight: 800; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}; white-space: nowrap'
BTNP = 'height: 32px; padding: 0 14px; background: {{w.t.accent}}; color: {{w.t.onAccent}}; border: 0; font-family: {{w.t.fD}}; font-size: {{w.t.bSize}}px; font-weight: 800; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}; white-space: nowrap'
BIGP = 'height: 48px; padding: 0 26px; background: {{w.t.accent}}; color: {{w.t.onAccent}}; border: 0; font-family: {{w.t.fD}}; font-size: {{w.t.bigBtn}}px; font-weight: 800; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}; display: flex; align-items: center; gap: 10px; white-space: nowrap'
BIGS = 'height: 48px; padding: 0 20px; background: transparent; color: {{w.t.ink}}; border: 1.5px solid {{w.t.ruleStrong}}; font-family: {{w.t.fD}}; font-size: {{w.t.bigBtn}}px; font-weight: 800; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}; white-space: nowrap'
LINK = 'font-size: 14px; font-weight: 600; color: {{w.t.link}}; white-space: nowrap'
FIELD = 'height: 30px; padding: 0 10px; background: transparent; color: {{w.t.ink}}; border: 1.5px solid {{w.t.field}}; font-family: {{w.t.fM}}; font-size: 12px; font-weight: 600; text-transform: {{w.t.lblCase}}; white-space: nowrap'
SECROW = 'border-top: 3px solid {{w.t.ruleStrong}}; padding: 10px 0 8px; display: flex; align-items: baseline; gap: 12px'
ROW = 'border-top: 1px solid {{w.t.rule}}'
WIN = 'box-sizing: border-box; background: {{w.t.bg}}; color: {{w.t.ink}}; border: 1px solid {{w.t.frame}}; box-shadow: 0 18px 40px rgba(0,0,0,0.3); font-family: {{w.t.fT}}; font-size: 15px; line-height: 1.5; display: flex; flex-direction: column; overflow: hidden'
WNAME = 'font-family: Inter Tight, sans-serif; font-size: 15px; font-weight: 700; color: #FFFFFF'
BOARD = 'box-sizing: border-box; background: #8F8F8A; padding: 32px 40px; display: flex; flex-direction: column; gap: 40px'

def tag(x):
    return ('<span style="' + MONO.replace('12px', '11px') + '; color: {{%s.c}}; display: flex; align-items: center; gap: 6px; white-space: nowrap">'
            '<span style="width: 10px; height: 10px; box-sizing: border-box; background: {{%s.s}}; border: 1.5px solid {{w.t.edge}}; border-radius: {{w.t.stR}}"></span>'
            '<span style="background: {{%s.b}}; padding: {{%s.p}}">{{%s.tag}}</span></span>') % (x, x, x, x, x)

def bigstatus(x):
    return ('<div style="font-family: {{w.t.fD}}; font-size: 20px; font-weight: 800; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}; color: {{%s.c}}; display: flex; align-items: center; gap: 8px">'
            '<span style="width: 12px; height: 12px; box-sizing: border-box; background: {{%s.s}}; border: 1.5px solid {{w.t.edge}}; border-radius: {{w.t.stR}}"></span>'
            '<span style="background: {{%s.b}}; padding: {{%s.p}}">{{%s.tag}}</span>'
            '<span style="font-family: {{w.t.fT}}; font-size: 15px; font-weight: 400; letter-spacing: 0; text-transform: none; color: {{w.t.ink2}}">{{%s.sub}}</span></div>') % ((x,) * 6)

RP_D = 'M400 742V404C400 312 466 262 556 262C664 262 724 330 724 412C724 500 662 560 556 560H500'
def routep(css, line='{{w.t.markFg}}', dot='{{w.t.markDot}}', pcss='', dcss='', pre=''):
    """Route P, the Classic geometry (Brand.swift: markD, markBox, markStroke 92, dot r 70). css sizes the svg."""
    return ('<svg viewBox="320 206 460 626" aria-hidden="true" style="display: block; ' + css + '; aspect-ratio: 460 / 626; overflow: visible">' + pre +
            '<path d="' + RP_D + '" pathLength="1" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: ' + line + '; stroke-width: 92' + pcss + '"/>'
            '<circle cx="400" cy="752" r="70" style="fill: ' + dot + dcss + '"/></svg>')
RP_A = routep('height: 74%; margin: 13% auto 0')   # in a square box that is a block
RP_B = routep('height: 74%')                       # in a box that centres with flex
MARK = '<span role="img" aria-label="Pacenote" style="min-width: 30px; height: 30px; background: {{w.t.markBg}}; color: {{w.t.markFg}}; font-family: {{w.t.fD}}; font-size: {{w.t.markSize}}px; font-weight: {{w.t.markW}}; letter-spacing: {{w.t.dLS}}; line-height: 30px; text-align: center; display: inline-block">' + RP_A + '</span>'

def spin(x):
    """Brand spinner: the route line is drawn from the start dot over a quiet track. Data: px, line, dot, track, off, op, anim."""
    return ('<span role="img" aria-label="Working" style="width: {{%s.px}}px; height: {{%s.px}}px; display: block; flex: none">'
            '<svg viewBox="320 206 460 626" aria-hidden="true" style="display: block; height: 100%%; margin: 0 auto; aspect-ratio: 460 / 626; overflow: visible">'
            '<path d="' + RP_D + '" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: {{%s.track}}; stroke-width: 92"/>'
            '<path class="pn-m" d="' + RP_D + '" pathLength="1" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: {{%s.line}}; stroke-width: 92; stroke-dasharray: 1 1; stroke-dashoffset: {{%s.off}}; opacity: {{%s.op}}; animation: {{%s.anim}}"/>'
            '<circle cx="400" cy="752" r="70" style="fill: {{%s.dot}}"/></svg></span>') % ((x,) * 8)

def ping(x):
    """The mark with a ring leaving the start dot (listening). Data: px, bg, line, dot, rs, ro, anim."""
    return ('<span role="img" aria-label="Pacenote, listening" style="width: {{%s.px}}px; height: {{%s.px}}px; background: {{%s.bg}}; display: block; flex: none">'
            '<svg viewBox="320 206 460 626" aria-hidden="true" style="display: block; height: 74%%; margin: 13%% auto 0; aspect-ratio: 460 / 626; overflow: visible">'
            '<path d="' + RP_D + '" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: {{%s.line}}; stroke-width: 92"/>'
            '<circle class="pn-m" cx="400" cy="752" r="70" style="fill: {{%s.dot}}; transform-box: fill-box; transform-origin: center; transform: scale({{%s.rs}}); opacity: {{%s.ro}}; animation: {{%s.anim}}"/>'
            '<circle cx="400" cy="752" r="70" style="fill: {{%s.dot}}"/></svg></span>') % ((x,) * 9)

def bars(x):
    """Level bars (listening). Data: H, w, gap, c, r, bars[{s, anim}]."""
    return ('<span role="img" aria-label="Sound level" style="display: flex; align-items: flex-end; gap: {{%s.gap}}px; height: {{%s.H}}px; flex: none">'
            '<sc-for list="{{%s.bars}}" as="i" hint-placeholder-count="5"><span class="pn-m" style="width: {{%s.w}}px; height: 100%%; background: {{%s.c}}; border-radius: {{%s.r}}; transform-origin: bottom; transform: scaleY({{i.s}}); animation: {{i.anim}}"></span></sc-for></span>') % ((x,) * 6)

def tspin(px, line='{{w.t.ink}}', dot='{{w.t.spDot}}', track='{{w.t.rule}}'):
    """2026-11-18 (b11c): brand spinner driven by theme tokens (t.mvDraw), for shared parts. Same geometry as spin()."""
    return ('<span role="img" aria-label="Working" style="width: %spx; height: %spx; display: block; flex: none">'
            '<svg viewBox="320 206 460 626" aria-hidden="true" style="display: block; height: 100%%; margin: 0 auto; aspect-ratio: 460 / 626; overflow: visible">'
            '<path d="' + RP_D + '" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: %s; stroke-width: 92"/>'
            '<path class="pn-m" d="' + RP_D + '" pathLength="1" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: %s; stroke-width: 92; stroke-dasharray: 1 1; stroke-dashoffset: 0.4; animation: {{w.t.mvDraw}}"/>'
            '<circle cx="400" cy="752" r="70" style="fill: %s"/></svg></span>') % (px, px, track, line, dot)

def tbars(H, w, gap, c='{{w.t.rec}}'):
    """2026-11-18 (b11c): five level bars (listening) driven by theme tokens t.mvB0..mvB4 and t.mvBarR."""
    return ('<span role="img" aria-label="Sound level" style="display: flex; align-items: flex-end; gap: %spx; height: %spx; flex: none">' % (gap, H)
            + ''.join('<span class="pn-m" style="width: %spx; height: 100%%; background: %s; border-radius: {{w.t.mvBarR}}; transform-origin: bottom; transform: scaleY(%s); animation: {{w.t.mvB%d}}"></span>' % (w, c, s, i)
                      for i, s in enumerate([0.5, 0.9, 0.35, 0.75, 0.55])) + '</span>')

def tping(px):
    """2026-11-18 (b11c): the mark with a ring leaving the start dot, colour of recording, driven by t.mvRing."""
    return ('<span role="img" aria-label="Pacenote, listening" style="width: %spx; height: %spx; background: {{w.t.markBg}}; display: block; flex: none">'
            '<svg viewBox="320 206 460 626" aria-hidden="true" style="display: block; height: 74%%; margin: 13%% auto 0; aspect-ratio: 460 / 626; overflow: visible">'
            '<path d="' + RP_D + '" fill="none" stroke-linecap="round" stroke-linejoin="round" style="stroke: {{w.t.markFg}}; stroke-width: 92"/>'
            '<circle class="pn-m" cx="400" cy="752" r="70" style="fill: {{w.t.rec}}; transform-box: fill-box; transform-origin: center; opacity: 0; animation: {{w.t.mvRing}}"/>'
            '<circle cx="400" cy="752" r="70" style="fill: {{w.t.rec}}"/></svg></span>') % (px, px)

def navlink(label, sel):
    if sel:
        return '<a href="#" aria-current="page" style="display: flex; align-items: center; border-bottom: 3px solid {{w.t.link}}; border-top: 3px solid transparent; color: {{w.t.ink}}; text-decoration: none; font-family: {{w.t.fD}}; font-size: {{w.t.tabSize}}px; font-weight: 800; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}">%s</a>' % label
    return '<a href="#" style="display: flex; align-items: center; border-bottom: 3px solid transparent; border-top: 3px solid transparent; color: {{w.t.ink2}}; text-decoration: none; font-family: {{w.t.fD}}; font-size: {{w.t.tabSize}}px; font-weight: 600; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}">%s</a>' % label

ICON_REFRESH = '<button aria-label="Refresh calendar" style="width: 32px; height: 32px; background: transparent; border: 0; color: {{w.t.ink2}}; display: flex; align-items: center; justify-content: center"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/></svg></button>'
ICON_SETTINGS = '<button aria-label="Settings" style="width: 32px; height: 32px; background: transparent; border: 0; color: {{w.t.ink2}}; display: flex; align-items: center; justify-content: center"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg></button>'
ICON_MORE = '<button aria-label="More actions" style="width: 32px; height: 32px; background: transparent; border: 0; color: {{w.t.ink2}}; display: flex; align-items: center; justify-content: center"><svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg></button>'

def mainhdr(sel, ai='AI ok', aiK='ready', live=''):
    nav = navlink('Home', sel == 'home') + navlink('Tracker', sel == 'tracker') + navlink('Console', sel == 'console')
    right = ''
    if not live:
        right = ('<button style="' + BTNS + '">Plan a call</button>'
                 '<button style="' + BTNS + '; display: flex; align-items: center; gap: 8px">Call now <span style="font-family: {{w.t.fM}}; font-size: 11px; color: {{w.t.ink3}}">⌘N</span></button>')
    return ('<header style="height: 56px; padding: 0 20px 0 32px; display: flex; align-items: center; gap: 12px; border-bottom: 1px solid {{w.t.rule}}">'
            + MARK + '<nav aria-label="Main" style="display: flex; gap: 22px; margin-left: 10px; align-self: stretch">' + nav + '</nav>'
            '<button aria-label="Organization filter: all organizations" style="' + FIELD + '; margin-left: 10px">All organizations ▾</button>'
            '<span style="margin-left: auto; ' + MONO + '; color: {{w.t.ink2}}; display: flex; align-items: center; gap: 6px"><span style="width: 10px; height: 10px; box-sizing: border-box; background: {{w.t.' + aiK + '}}; border: 1.5px solid {{w.t.edge}}; border-radius: {{w.t.stR}}"></span>' + ai + '</span>'
            + ICON_REFRESH + ICON_SETTINGS + right + '</header>')

def backhdr(crumb, right=''):
    return ('<header style="height: 52px; padding: 0 20px 0 32px; display: flex; align-items: center; gap: 10px; border-bottom: 1px solid {{w.t.rule}}">'
            '<a href="#" style="font-size: 14px; font-weight: 600; color: {{w.t.ink}}">‹ Home</a>'
            '<span style="' + MONO + '; font-weight: {{w.t.lblW}}; color: {{w.t.ink3}}; margin-left: 10px">' + crumb + '</span>'
            '<span style="margin-left: auto"></span>' + right + '</header>')

def tabs(var):
    return ('<nav aria-label="Sections" style="padding: 0 32px; display: flex; gap: 28px; border-bottom: 1px solid {{w.t.rule}}">'
            '<sc-for list="{{%s}}" as="tab" hint-placeholder-count="4">'
            '<a href="#" style="padding: 10px 0 9px; border-bottom: 3px solid {{tab.b}}; color: {{tab.c}}; text-decoration: none; font-family: {{w.t.fD}}; font-size: {{w.t.tabSize}}px; font-weight: {{tab.w}}; letter-spacing: {{w.t.bLS}}; text-transform: {{w.t.caps}}; display: flex; align-items: baseline; gap: 6px; white-space: nowrap">{{tab.label}}'
            '<span style="font-family: {{w.t.fM}}; font-size: 11px; font-weight: 600; color: {{tab.nc}}; background: {{tab.nb}}; padding: {{tab.np}}">{{tab.n}}</span></a>'
            '</sc-for></nav>') % var

TABFN = "const tab = (t, label, n, sel, warn) => ({ label, n: n || '', b: sel ? t.link : 'transparent', c: sel ? t.ink : t.ink2, w: sel ? 800 : 600, nc: warn ? t.notreadyText : t.ink3, nb: warn ? t.nrBg : 'transparent', np: warn ? t.nrPad : '0' });"

def grid(cols, w, body):
    """Board of windows: rows of {{row.windows}}; each window w px wide."""
    return ('<sc-for list="{{rows}}" as="row" hint-placeholder-count="2">'
            '<div style="display: flex; flex-direction: column; gap: 12px">'
            '<sc-if value="{{row.hasTitle}}" hint-placeholder-val="{{false}}"><div style="font-family: Inter Tight, sans-serif; font-size: 22px; font-weight: 800; color: #FFFFFF">{{row.title}}</div></sc-if>'
            '<div style="display: flex; gap: 40px; align-items: flex-start">'
            '<sc-for list="{{row.windows}}" as="w" hint-placeholder-count="' + str(cols) + '">'
            '<div style="display: flex; flex-direction: column; gap: 10px">'
            '<div style="' + WNAME + '">{{w.name}}</div>'
            '<div style="width: ' + str(w) + 'px; ' + WIN + '">' + body + '</div>'
            '</div></sc-for></div></div></sc-for>')

def include_path(name):
    """A theme file (a bare name that exists in design/themes/, e.g. _web.js) comes from the repo, so every board
    embeds the same source the app and the web console are built from; any other piece comes from --src."""
    if '/' not in name and (THEMES_DIR / name).is_file():
        return THEMES_DIR / name
    return SRC / name

def include_text(name):
    """The text of an include. _web.js takes Classic's published values from _classic.js (PB-160 task 4), so the repo's
    _classic.js comes in right before it."""
    p = include_path(name)
    text = p.read_text()
    if p == THEMES_DIR / '_web.js':
        text = (THEMES_DIR / '_classic.js').read_text() + text
    return text

def build(name):
    s = (SRC / (name + '.src.html')).read_text()
    m = re.match(r'<!--meta (.*?) (\d+) (\d+)-->\n', s)
    title, W, H = m.group(1), int(m.group(2)), int(m.group(3))
    s = s[m.end():]
    # %%INCLUDE(_x.part.html)%%: a shared piece (one body or script for several boards)
    for _ in range(3):   # 2026-11-17 (s7): an included piece may include another
        s = re.sub(r'%%INCLUDE\(([^)]+)\)%%\n?', lambda mm: include_text(mm.group(1)), s)
    body, script = s.split('<!--script-->\n')
    rep = {'%%LBL%%': LBL, '%%MONO%%': MONO, '%%H2%%': H2, '%%BTNS%%': BTNS, '%%BTNP%%': BTNP, '%%BIGP%%': BIGP, '%%BIGS%%': BIGS,
           '%%LINK%%': LINK, '%%FIELD%%': FIELD, '%%SECROW%%': SECROW, '%%ROW%%': ROW, '%%MARK%%': MARK,
           '%%ICON_MORE%%': ICON_MORE, '%%ICON_REFRESH%%': ICON_REFRESH, '%%ICON_SETTINGS%%': ICON_SETTINGS, '%%TABFN%%': TABFN, '%%RP_A%%': RP_A, '%%RP_B%%': RP_B, '%%RP_D%%': RP_D}
    def macro(mm):
        fn, arg = mm.group(1), mm.group(2)
        args = arg.split('|') if arg else []
        return {'TAG': lambda: tag(*args), 'BIG': lambda: bigstatus(*args), 'MAINHDR': lambda: mainhdr(*args),
                'BACKHDR': lambda: backhdr(*args), 'TABS': lambda: tabs(*args), 'RP': lambda: routep(*args), 'SPIN': lambda: spin(*args), 'TSPIN': lambda: tspin(*args), 'TBARS': lambda: tbars(*args), 'TPING': lambda: tping(*args), 'PING': lambda: ping(*args), 'BARS': lambda: bars(*args)}[fn]()
    for _ in range(3):
        body = re.sub(r'%%(TAG|BIG|MAINHDR|BACKHDR|TABS|RP|SPIN|PING|BARS|TSPIN|TBARS|TPING)\(([^)]*)\)%%', macro, body)
        for k, v in rep.items(): body = body.replace(k, v)
        script = script.replace('%%TABFN%%', TABFN)
    gm = re.search(r'%%GRID\((\d+)\|(\d+)\)%%(.*)%%/GRID%%', body, re.S)
    if gm:
        body = body[:gm.start()] + grid(int(gm.group(1)), int(gm.group(2)), gm.group(3)) + body[gm.end():]
    out = (HEAD % title + '\n<div style="width: %dpx; height: %dpx; %s">\n' % (W, H, BOARD) + body + '\n</div>\n</x-dc>\n'
           '<script type="text/x-dc" data-dc-script data-props=\'{"$preview":{"width":%d,"height":%d}}\'>\nclass Component extends DCLogic {\nrenderVals() {\n' % (W, H)
           + THEMES + script + '\n}\n}\n</script>\n</body>\n</html>\n')
    leftover = re.findall(r'%%\w+', out)
    if leftover: print(name, 'LEFTOVER', leftover)
    holes = set(re.findall(r'\{\{w\.t\.(\w+)\}\}', out))
    keys = set(re.findall(r"(\w+):", THEMES + script)) | set(re.findall(r"t\.(\w+) =", script))
    miss = holes - keys
    if miss: print(name, 'MISSING TOKENS', miss)
    (OUT / (name + '.dc.html')).write_text(out)
    print(name, len(out))

for n in sys.argv[1:]: build(n)
