"""D10 (Windows parity, from PB-269 on the Mac): hanging up in the meeting ends the call.

The rule is the Mac's `LiveTipsCore/MeetingEndPolicy.swift`, as a pure stepper the recorder drives every 2 s:
- another app (Zoom, Teams, a browser with Meet) held the microphone for 10 s: there is a meeting;
- it let go for 4 s AND the system sound has been quiet for 60 s (status.json `call_silent_s`; a webinar holds no
  microphone): the tips window asks "The meeting has ended? Stopping the call in 5 s";
- 5 s later the call stops, unless the microphone comes back, the sound plays again or the person keeps recording.
Unknown counts as "held" or "playing": a call is never stopped on a guess.

The holders come from the shell (`state/mic-holders.json`, every 2 s: `{"t": <epoch s>, "holders": ["Zoom.exe"]}`,
`holders` null when Windows cannot say). The Mac app does not write that file, so this watcher never acts there: the
Mac keeps its own MeetingEndWatch. The tips page's answer comes back as `control/meetend` ("keep" or "stop").
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

STEP = 2.0
MEETING_SEEN = 10.0     # another app held the microphone this long: there is a meeting
RELEASED_FOR = 4.0      # it let go for this long (and the system was quiet): ask
GRACE = 5.0             # then stop, unless the microphone comes back or the person keeps recording
SYSTEM_QUIET = 20.0     # the system channel had no sound for this long (18.12: was 60 s, every hang-up looked broken)
HOLDERS_MAX_AGE = 6.0   # an older holders file is unknown (the shell's poller stopped)

# Processes that are never the meeting. Mac: the speech service (corespeechd) and the screen capture service (replayd).
# Windows: the speech and voice access hosts and the audio engine itself, which can hold a capture session for
# Windows' own listeners. Compared by file name, case-insensitive, so a meeting app is never matched by accident.
SYSTEM_LISTENERS = {
    "corespeechd", "replayd",
    "voiceaccess.exe", "speechruntime.exe", "speechmodeldownload.exe", "speechux.exe", "audiodg.exe",
    "searchhost.exe", "searchapp.exe", "cortana.exe", "livecaptions.exe", "textinputhost.exe",
}

# D9: the meeting apps by exe name. A browser only counts with a calendar call whose link it opens (the Mac's
# AutoStart.meetingActive); Windows has no calendar yet (D7), so a browser never suggests on its own.
MEETING_APPS = {"zoom.exe": "Zoom", "ms-teams.exe": "Microsoft Teams", "teams.exe": "Microsoft Teams"}
BROWSERS = {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe"}


def is_system_listener(path_or_name: str) -> bool:
    name = str(path_or_name).replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name in SYSTEM_LISTENERS


def meeting_app(name: str) -> str | None:
    """The display name of a meeting app holding the microphone, or None (a browser, a recorder, anything else)."""
    return MEETING_APPS.get(str(name).replace("\\", "/").rsplit("/", 1)[-1].lower())


def system_is_quiet(call_silent_s) -> bool:
    """True only when status says the system channel was silent for SYSTEM_QUIET seconds or more."""
    if call_silent_s is None or isinstance(call_silent_s, bool):
        return False
    try:
        return float(call_silent_s) >= SYSTEM_QUIET
    except (TypeError, ValueError):
        return False


@dataclass
class Output:
    action: str = "none"          # "none", "ask", "stop"
    left: int = 0                 # seconds left, with "ask"
    hide_ask: bool = False
    notes: list = field(default_factory=list)   # "meeting_holds", "mic_back", "released", "system_playing"


class MeetingEndPolicy:
    """One watcher tick every STEP seconds; the same decisions and the same check cases as the Swift policy."""

    def __init__(self) -> None:
        self.seen = 0.0
        self.released_since: float | None = None
        self.asking = False
        self.done = False
        self._logged_seen = False
        self._logged_release = False
        self._logged_playing = False

    def reset(self) -> None:
        self.__init__()

    @property
    def waiting_on_system(self) -> bool:
        """The microphone is released but the system sound plays (or is unknown): waiting for quiet."""
        return self._logged_playing

    def tick(self, holders, call_silent_s, now: float) -> Output:
        """`holders` None = Windows (or CoreAudio) cannot say. `call_silent_s` None = unknown."""
        out = Output()
        if self.done:
            return out
        held = holders is None or len(holders) > 0
        if held:
            self.seen += STEP
            if self.released_since is not None and self._logged_release:
                out.notes.append("mic_back")
            self.released_since = None
            self._logged_release = False
            self._logged_playing = False
            if self.seen >= MEETING_SEEN and not self._logged_seen:
                self._logged_seen = True
                out.notes.append("meeting_holds")
            if self.asking:
                self.asking = False
                out.hide_ask = True
            return out
        if self.seen < MEETING_SEEN:
            return out
        if not system_is_quiet(call_silent_s):
            # released, but the system sound plays (or is unknown): not a hang-up, the clock starts over
            self.released_since = None
            self._logged_release = False
            if not self._logged_playing:
                self._logged_playing = True
                out.notes.append("system_playing")
            if self.asking:
                self.asking = False
                out.hide_ask = True
            return out
        self._logged_playing = False
        if self.released_since is None:
            self.released_since = now
            if not self._logged_release:
                self._logged_release = True
                out.notes.append("released")
            return out
        quiet = now - self.released_since
        if quiet >= RELEASED_FOR + GRACE:
            self.asking = False
            self.done = True
            out.action = "stop"
            return out
        if quiet >= RELEASED_FOR:
            self.asking = True
            out.action = "ask"
            out.left = max(0, int(-(-(RELEASED_FOR + GRACE - quiet) // 1)))   # rounded up
        return out


def read_holders(path: Path, now: float | None = None, max_age: float = HOLDERS_MAX_AGE):
    """(present, holders). present False: no holders file (the Mac, or the setting is off): the watcher stays out.
    holders None: the file is stale, broken or says null (unknown, counts as held). Otherwise the list of exe names,
    the system listeners left out."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return False, None
    except OSError:
        return True, None
    try:
        d = json.loads(raw)
        t = float(d.get("t"))
    except Exception:  # noqa: BLE001
        return True, None
    now = time.time() if now is None else now
    if abs(now - t) > max_age:
        return True, None
    h = d.get("holders")
    if not isinstance(h, list):
        return True, None
    return True, [str(x) for x in h if isinstance(x, str) and x and not is_system_listener(x)]


def names(holders) -> str:
    """The short names of a holders list, for recorder.log (never sent anywhere)."""
    if holders is None:
        return "unknown"
    return ", ".join(sorted(set(holders))) if holders else "none"


NOTE_LOG = {
    "meeting_holds": "meeting end: a meeting holds the microphone ({names})",
    "mic_back": "meeting end: the microphone is back ({names})",
    "released": "meeting end: the microphone was released",
    "system_playing": "meeting end: microphone released but system audio is playing, not stopping",
}


class Watch:
    """The recorder's side: reads the holders and the person's answer, steps the policy and says what to do.
    `tick` returns (action, meeting_end) where action is None, "stop" or "keep" (logged), and meeting_end is the
    status.json field for the tips page: {"left": n} while asking, else None."""

    def __init__(self, state_dir: Path, control_dir: Path, log=print) -> None:
        self.holders_file = Path(state_dir) / "mic-holders.json"
        self.answer_file = Path(control_dir) / "meetend"
        self.policy = MeetingEndPolicy()
        self.log = log
        self.active = False       # a holders file was seen in this call
        self.asked = False        # the ask is on the tips page now
        self.unknown = False      # the holders list was unknown at the last tick (logged once per episode)

    def _answer(self) -> str:
        try:
            a = self.answer_file.read_text(encoding="utf-8").strip().lower()
        except OSError:
            return ""
        try:
            self.answer_file.unlink()
        except OSError:
            pass
        return a

    def clear(self) -> None:
        """At the start of a call: an answer left from the last call means nothing now."""
        try:
            self.answer_file.unlink()
        except OSError:
            pass

    def tick(self, call_silent_s, now: float, wall: float | None = None):
        answer = self._answer()
        if answer == "keep" and not self.policy.done:
            self.policy.done = True
            self.log("meeting end: keep recording")
            return "keep", None
        if answer == "stop":
            self.policy.done = True
            self.log("meeting end: Stop now in the tips window, stopping the call")
            return "stop", None
        present, holders = read_holders(self.holders_file, wall)
        if not present:
            if self.active and self.policy.asking:
                self.policy.asking = False
            return None, None
        self.active = True
        if holders is None and not self.unknown:
            self.log("meeting end: the holders list is unknown or stale, counted as held")
        self.unknown = holders is None
        o = self.policy.tick(holders, call_silent_s, now)
        for n in o.notes:
            self.log(NOTE_LOG[n].format(names=names(holders)))
        if o.action == "stop":
            self.log("meeting end: stopping the call")
            return "stop", None
        if o.action == "ask":
            if not self.asked:
                self.asked = True
                self.log(f"meeting end: asking, stops in {o.left} s")
            return None, {"left": o.left}
        self.asked = False
        return None, None

    def manual_end_note(self) -> str:
        """What the watcher knew when the call ended by hand (recorder.log), like the Mac's noteManualEnd."""
        p = self.policy
        if not self.active:
            return "meeting end: End call by hand, the watcher was off (no holders list)"
        if p.done:
            state = "kept recording"
        elif p.seen < MEETING_SEEN:
            state = f"no meeting app held the microphone ({int(p.seen)} s)"
        elif p.waiting_on_system:
            state = "the microphone was released but system audio is playing, not stopping"
        elif p.released_since is not None:
            state = "the microphone was released"
        else:
            state = "a meeting still holds the microphone"
        return "meeting end: End call by hand, " + state
