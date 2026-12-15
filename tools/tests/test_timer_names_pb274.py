"""PB-274 (acceptance 3): every repeating timer of the app names its tick on the action trail (ActionTrail.span with
UITimerPolicy.tickName, also an os_signpost interval), so a stall line in app.log says which periodic tick ran, not
only the screen. A source scan of app/Sources/LiveTips: it runs on Windows, without Swift."""
import re
from pathlib import Path

SRC = Path(__file__).absolute().parents[2] / "app" / "Sources" / "LiveTips"
# PowerWatch.swift holds TickClock, whose ticks PeriodicTick names (checked below)
SKIP = {"PowerWatch.swift"}
def _named(text: str, at: int) -> bool:
    """The tick opens with its name: on the rest of the opening line, or on the next line when the opening line holds
    only the closure's parameters (`{ [weak self] t in`)."""
    lines = text[at:].split("\n", 2)
    first = lines[0]
    if re.fullmatch(r"\s*(\[[^\]]*\]\s*)?(\w+|_)?\s*(in)?\s*", first) and len(lines) > 1:
        first += lines[1]
    return "tickName(" in first


def unnamed() -> list[str]:
    out = []
    for f in sorted(SRC.rglob("*.swift")):
        if f.name in SKIP:
            continue
        s = f.read_text(encoding="utf-8")
        line = lambda i: f"{f.name}:{s.count(chr(10), 0, i) + 1}"      # noqa: E731
        # closure timers: Timer.scheduledTimer(withTimeInterval: x, repeats: true) { ... } and Timer(timeInterval: ...)
        for m in re.finditer(r"Timer(?:\.scheduledTimer)?\((?:withTimeInterval|timeInterval): [^\n]*?repeats: true\) \{", s):
            if not _named(s, m.end()):
                out.append(line(m.start()))
        # selector timers: the selector's method opens with the name
        for m in re.finditer(r"Timer(?:\.scheduledTimer)?\(timeInterval: [^)]*?#selector\((\w+)\)[^)]*?repeats: true\)", s, re.S):
            fn = re.search(r"func " + m.group(1) + r"\(\) \{", s)
            if not fn or not _named(s, fn.end()):
                out.append(line(m.start()))
        # SwiftUI: .onReceive(Timer.publish(...).autoconnect()) { ... } and a stored Timer.publish read by .onReceive(x)
        for m in re.finditer(r"\.onReceive\(Timer\.publish\([^\n]*?\.autoconnect\(\)\) \{", s):
            if not _named(s, m.end()):
                out.append(line(m.start()))
        for m in re.finditer(r"let (\w+) = Timer\.publish\(", s):
            for r in re.finditer(r"\.onReceive\(" + m.group(1) + r"\) \{", s):
                if not _named(s, r.end()):
                    out.append(line(r.start()))
    return out


def test_every_repeating_timer_names_its_tick():
    assert unnamed() == []


def test_page_ticks_are_named_by_periodic_tick():
    w = (SRC / "PowerWatch.swift").read_text(encoding="utf-8")
    assert "ActionTrail.span(UITimerPolicy.tickName(name))" in w


def test_the_scan_sees_an_unnamed_timer(tmp_path, monkeypatch):
    (tmp_path / "X.swift").write_text(
        "a = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { _ in self.go() }\n"
        "b = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { _ in\n"
        "    let span = ActionTrail.span(UITimerPolicy.tickName(\"b\")); defer { span.end() }\n    go() }\n"
        "t = Timer.scheduledTimer(timeInterval: 0.5, target: self, selector: #selector(tick),\n userInfo: nil, repeats: true)\n"
        "@objc func tick() { go() }\n"
        "let pulse = Timer.publish(every: 1, on: .main, in: .common).autoconnect()\n"
        ".onReceive(pulse) { _ in go() }\n"
        ".onReceive(Timer.publish(every: 2, on: .main, in: .common).autoconnect()) { _ in go() }\n", encoding="utf-8")
    monkeypatch.setitem(globals(), "SRC", tmp_path)
    assert unnamed() == ["X.swift:1", "X.swift:5", "X.swift:10", "X.swift:9"]
