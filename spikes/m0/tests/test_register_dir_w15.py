"""W15 (B14): the engine's commitments register is the project's live folder (<project>/live/commitments.jsonl, the
file Home's On you, the Mac's Register and the tips window's Mark done read), also when the transcript sits in its
call folder (live/<date-slug>/<stem>.app.md)."""
from pathlib import Path

from livetips_m0 import live


def test_the_register_of_a_call_in_its_call_folder_is_the_live_folder(tmp_path):
    md = tmp_path / "live" / "2026-12-21-weekly" / "2026-12-21-1000-weekly.app.md"
    assert Path(live.register_dir_of(md)) == tmp_path / "live"
    flat = tmp_path / "live" / "2026-12-21-1000-weekly.app.md"
    assert Path(live.register_dir_of(flat)) == tmp_path / "live", "an older call next to the other transcripts"
