"""PB-200: every swiftc call that builds a binary for the app or the recorder names a -target.

A bare `xcrun swiftc` builds for the macOS of the Mac that runs it, so a release built on a new macOS gave the audio
helper a minimum OS newer than the user's Mac, and dyld killed it at launch. bundle.sh also checks the finished .app
(minos of every Mach-O); this test catches a new build line before any build runs.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
DIRS = [ROOT / 'app' / 'buildtools', ROOT / 'recorder']
MIN_OS = '14.4'


def _scripts():
    for d in DIRS:
        for p in sorted(d.rglob('*')):
            if p.is_file() and (p.suffix in ('.sh', '.command', '') and p.stat().st_size < 400_000):
                try:
                    text = p.read_text(encoding='utf-8')
                except UnicodeDecodeError:
                    continue
                if p.suffix == '' and not text.startswith('#!'):
                    continue
                yield p, text


def _commands(text):
    """Shell commands with backslash continuations joined; comment lines dropped."""
    joined = re.sub(r'\\\r?\n', ' ', text)
    for line in joined.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        yield s


def _swiftc_calls(text):
    for cmd in _commands(text):
        for m in re.finditer(r'\bswiftc\b(.*)', cmd):
            rest = m.group(1)
            if not re.match(r'\s+-', rest):   # a build passes flags; `xcrun --find swiftc` or the word in a message does not
                continue
            yield cmd


def test_scripts_are_found():
    names = {p.name for p, _ in _scripts()}
    assert {'bundle.sh', 'install.sh', 'rebuild-audiocap.sh'} <= names


def test_every_swiftc_names_a_target():
    missing, calls = [], 0
    for p, text in _scripts():
        for cmd in _swiftc_calls(text):
            calls += 1
            if not re.search(r'-target\s+\S+', cmd):
                missing.append('%s: %s' % (p.relative_to(ROOT), cmd[:160]))
    assert calls >= 4, 'expected the audiocap and prompter build lines, found %d' % calls
    assert not missing, 'swiftc without -target (the binary would need the build Mac\'s macOS):\n' + '\n'.join(missing)


def test_targets_are_the_supported_minimum():
    bad = []
    for p, text in _scripts():
        for cmd in _swiftc_calls(text):
            t = re.search(r'-target\s+"?([^"\s]+)', cmd)
            if not t:
                continue
            v = t.group(1)
            if v.startswith('$'):                                   # bundle.sh: "$SWIFT_TARGET" built from MIN_OS
                assert re.search(r'^MIN_OS="%s"' % re.escape(MIN_OS), text, re.M), p
                assert 'SWIFT_TARGET="arm64-apple-macos$MIN_OS"' in text, p
                continue
            if not v.endswith('macos' + MIN_OS):
                bad.append('%s: %s' % (p.relative_to(ROOT), v))
    assert not bad, bad


def test_bundle_checks_minos_before_signing():
    text = (ROOT / 'app' / 'buildtools' / 'bundle.sh').read_text(encoding='utf-8')
    gate = text.find('otool -arch all -l')
    sign = text.find('Sparkle\'s helpers first')
    assert 0 < gate < sign, 'the minos check must run before the app is signed'
    assert 'LSMinimumSystemVersion</key><string>$MIN_OS<' in text
