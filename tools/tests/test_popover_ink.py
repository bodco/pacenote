"""A popover inherits the text colour of the view it opens from. On the coloured head of a call that is white, so the
language list was white on white (24.12). Every popover that opens from the head sets its own colours."""
import re
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "app" / "Sources" / "LiveTips").is_dir())
APP = ROOT / "app" / "Sources" / "LiveTips"


def read(name):
    return (APP / name).read_text(encoding="utf-8")


def test_the_modifier_sets_ink_and_ground():
    body = re.search(r"func popoverInk\(\)[^{]*\{(.*?)\}", read("Daybook/DayStage.swift"), re.S).group(1)
    assert "foregroundStyle(PN.C.text)" in body and "background(PN.C.bg)" in body


def test_the_language_list_has_its_own_colours():
    picker = read("Languages.swift").split("struct LanguagePicker: View")[1].split("\nstruct ")[0]
    body = picker.split("var body: some View")[1].split("private var search")[0]
    assert ".popoverInk()" in body


def test_popovers_of_the_call_head_have_their_own_colours():
    page = read("Daybook/DayCallPage.swift")
    for view in ("ReassignPickerView(", "SeriesPickerView("):
        line = next(x for x in page.splitlines() if view in x)
        assert ".popoverInk()" in line, view
