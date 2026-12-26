#!/usr/bin/env python3
"""PB-213: smoke test of a Pacenote DMG on clean macOS VMs, with the free tool Tart (https://tart.run).

    python3 tools/release/vm_smoke/vm_smoke.py --dmg <Pacenote.dmg> [--dry-run] [--only 14.4|latest] [--app-name Pacenote.app]
        [--state-dir DIR] [--report FILE]
    python3 tools/release/vm_smoke/vm_smoke.py --cleanup        (delete the VMs this tool made and a crash left)

Two targets, one at a time, in this order: macOS 14.4 (the oldest we support), then the latest macOS. For each:
check the disk, clone a VM from a base image, install the DMG in it, open the app, walk onboarding to its Done step,
write a line per step to the report, delete the VM it made. Python 3.9, stdlib only. See README.md.

Rules (PB-213):
- The free disk space is checked first, on the volume of the Tart home (TART_HOME or ~/.tart). Short: exit 3, with the
  number it needs.
- It deletes only a VM it made itself: the name is written to state.json (in --state-dir) BEFORE the clone, and a delete
  runs only for a name that is both in that file and carries the prefix. A VM it did not make is never touched, there is
  no prune and no wildcard, and a name that already exists makes the run stop.
- --dry-run prints the plan and calls nothing: no VM, no download, no state file.
- No secret is read or printed. Only the DMG's file name is written to the report, never a path.
Exit codes: 0 all steps passed (or a dry run), 1 a step failed, 2 bad arguments or no Tart, 3 not enough disk.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PREFIX = "pnsmoke-"
APP_NAME = "Pacenote.app"
ONBOARD_SECONDS = 600  # Install downloads Python and the models during onboarding
# Tart images are not pinned to a macOS point release, so macOS 14.4 comes from a base the owner prepares and names
# here (an OCI image or a local VM); the latest macOS is named the same way (no default from memory, it goes stale).
SOURCE_VAR_14_4 = "PACENOTE_VM_SOURCE_14_4"
SOURCE_VAR_LATEST = "PACENOTE_VM_SOURCE_LATEST"
# One VM at a time: the compressed image while it downloads (about 25 GB), the VM's disk (50 GB) and headroom.
NEED_GB = 85
TARGETS = ["14.4", "latest"]
STEP_TIMEOUT = 1800  # longer than the onboarding walk
CLONE_TIMEOUT = 6 * 3600  # the first clone pulls a base of about 25 GB: a slow line must not read as a FAIL

# The walk's words, copied from app/Resources/i18n/en.json (a test compares them key by key), so the guest runs in
# English. Clicked: only the onboarding's primary buttons (Onboarding.swift primaryLabel, ComponentsChecklistAction.cta).
# "Get ready" is not the end: it is a Home button of an upcoming call (home.getReady) and a clean VM has no calendar.
WALK_KEYS = ["onb.welcome.cta", "common.continue", "onboarding.claude.continueNoKey", "onb.tools.skip",
             "download.installSelected", "download.continue", "cl.cta.none"]
WALK_LABELS = ["Set up Pacenote", "Continue", "Continue without Claude for now", "Skip",
               "Install selected", "Continue", "Continue without extras"]
# The end: the Done step's two buttons in one window. Never clicked (the default one starts a practice call).
DONE_KEYS = ["onb.done.practiceCta", "onb.done.home"]
DONE_TEXTS = ["Try a practice call", "Open Home"]
WINDOW_KEY, WINDOW_TITLE = "onboarding.window.title", "Pacenote setup"  # the onboarding window, the only one read


def _as_list(texts):
    return "{%s}" % ", ".join('"%s"' % s.replace("\\", "\\\\").replace('"', '\\"') for s in texts)


def guest_scripts(app, onboard_seconds=ONBOARD_SECONDS):
    """The guest scripts for one app bundle name (Pacenote.app by default); nothing else is opened or clicked."""
    name = app[:-4] if app.endswith(".app") else app
    install = ('set -e; hdiutil attach /tmp/pnsmoke.dmg -nobrowse -readonly -mountpoint /tmp/pnsmoke-vol >/dev/null; '
               'rm -rf "/Applications/%s"; cp -R "/tmp/pnsmoke-vol/%s" /Applications/; '
               'hdiutil detach /tmp/pnsmoke-vol >/dev/null; test -d "/Applications/%s"' % (app, app, app))
    launch = 'open "/Applications/%s"; sleep 8; pgrep -f "/Applications/%s/Contents/MacOS" >/dev/null' % (app, app)
    # NOT VERIFIED on a real VM. Onboarding (qa/smoke-first-run.md, section 2) is Welcome, Permissions, Folder, AI,
    # Install, Calls, Tools, Done. The macOS prompts of Permissions (microphone, screen recording with a restart) cannot
    # be answered from a script, so the walk is expected to stop there until a follow-up decides how.
    # The process is found by the bundle id of the installed app (the executable is LiveTips, not the app's name).
    # Only the onboarding window is read (its title, onboarding.window.title): the same labels (Continue, Skip, Open
    # Home) live in sign-in, storage and wizard windows. Each pass reads every button of it (SwiftUI nests them, so
    # entire contents); both Done buttons end the walk before anything is clicked; otherwise it clicks the last button
    # whose label is a walk label (the footer comes last). The deadline is a clock, not a count of passes.
    onboard = """bid=$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "/Applications/%s/Contents/Info.plist") || exit 1
osascript - "$bid" <<'OSA'
on run argv
  set bid to item 1 of argv
  set clickable to %s
  set doneTexts to %s
  set winTitle to "%s"
  set deadline to (current date) + %d
  repeat while (current date) < deadline
    tell application "System Events"
      set ps to (every process whose bundle identifier is bid)
      if ps is not {} then
        tell (item 1 of ps)
          repeat with w in (every window whose name is winTitle)
            set seenLabels to {}
            set pick to missing value
            try
              set els to entire contents of w
            on error
              set els to {}
            end try
            repeat with e in els
              try
                if role of e is "AXButton" then
                  set n to missing value
                  try
                    set n to name of e
                  end try
                  if n is missing value or n is "" then
                    try
                      set n to description of e
                    end try
                  end if
                  if n is not missing value then
                    set end of seenLabels to (n as text)
                    if clickable contains (n as text) then set pick to contents of e
                  end if
                end if
              end try
            end repeat
            set allDone to true
            repeat with d in doneTexts
              if seenLabels does not contain (contents of d) then set allDone to false
            end repeat
            if allDone then return "reached the Done step"
            if pick is not missing value then
              try
                click pick
              end try
            end if
          end repeat
        end tell
      end if
    end tell
    delay 2
  end repeat
  error "the Done step was not reached"
end run
OSA""" % (app, _as_list(sorted(set(WALK_LABELS))), _as_list(DONE_TEXTS), WINDOW_TITLE, onboard_seconds)
    return [("install the DMG", install), ("open the app", launch), ("onboarding to the Done step", onboard)]


def run(argv, stdin_file=None, timeout=STEP_TIMEOUT, background=False):
    """The real runner: (return code, last output). A missing tool or a timeout is a failure, never a traceback."""
    try:
        if background:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 0, "started"
        f = open(stdin_file, "rb") if stdin_file else None
        try:
            p = subprocess.run(argv, stdin=f, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        finally:
            if f:
                f.close()
        return p.returncode, p.stdout.decode("utf-8", "replace")[-400:]
    except FileNotFoundError:
        return 127, "%s not found" % argv[0]
    except subprocess.TimeoutExpired:
        return 124, "timeout after %d s" % timeout


def _write(path, text):
    with open(str(path), "w", encoding="utf-8", newline="\n") as f:  # Python 3.9: write_text has no newline=
        f.write(text)


class StateError(Exception):
    pass


class State:
    """The VMs this tool made. The only thing that lets it delete."""

    def __init__(self, directory):
        self.path = Path(directory) / "state.json"

    def names(self):
        """No file: nothing made. A file that does not parse is an error, never 'nothing made' (it would forget VMs)."""
        if not self.path.exists():
            return []
        try:
            made = json.loads(self.path.read_text(encoding="utf-8")).get("made", [])
            if not isinstance(made, list) or not all(isinstance(n, str) for n in made):
                raise ValueError("made is not a list of names")
            return list(made)
        except (OSError, ValueError, AttributeError) as e:
            raise StateError("cannot read %s (%s): fix or move it by hand; nothing was deleted" % (self.path.name, e))

    def add(self, name):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"made": self.names() + [name]}
        _write(self.path, json.dumps(data))

    def remove(self, name):
        data = {"made": [n for n in self.names() if n != name]}
        _write(self.path, json.dumps(data))


def delete_owned(name, state, runner):
    """Delete a VM only when this tool made it. Returns whether a delete ran and succeeded."""
    if not name.startswith(PREFIX) or len(name) <= len(PREFIX) or name not in state.names():
        return False
    rc, _ = runner(["tart", "delete", name])
    if rc == 0:
        state.remove(name)
    return rc == 0


def remove_made(name, state, runner):
    """Delete one VM this run made. A name that never became a VM (the clone failed) is only dropped from state.json."""
    rc, out = runner(["tart", "list", "--quiet"])
    if rc == 0 and name not in out.split():
        state.remove(name)
        return True, "no VM was left"
    done = delete_owned(name, state, runner)
    return done, "deleted" if done else "NOT deleted: %s (python3 vm_smoke.py --cleanup)" % name


def cleanup(state, runner):
    """--cleanup: delete the VMs recorded in state.json that still exist (left by a crash). Nothing else."""
    rc, out = runner(["tart", "list", "--quiet"])
    if rc != 0:
        print("vm_smoke: cannot list VMs: %s" % out.strip(), file=sys.stderr)
        return 1
    try:
        names = state.names()
    except StateError as e:
        print("vm_smoke: %s" % e, file=sys.stderr)
        return 1
    bad = 0
    for name in names:
        done, how = remove_made(name, state, runner)
        print("%s %s: %s" % ("PASS" if done else "FAIL", name, how))
        bad += 0 if done else 1
    return 1 if bad else 0


def tart_home():
    return Path(os.environ.get("TART_HOME") or (Path.home() / ".tart"))


def nearest_existing(p):
    p = Path(p)
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def free_bytes(path):
    return shutil.disk_usage(str(nearest_existing(path))).free


def var_for(target):
    return SOURCE_VAR_14_4 if target == "14.4" else SOURCE_VAR_LATEST


def source_for(target):
    if target == "14.4":
        return os.environ.get(SOURCE_VAR_14_4, "")
    return os.environ.get(SOURCE_VAR_LATEST, "")


def vm_name(target):
    return "%s%s-%d" % (PREFIX, target, int(time.time()))


def step_labels(app=APP_NAME):
    """The steps of one target, in order: the dry run prints them and a live run reports them (a test compares both)."""
    return (["name is free", "disk before the clone", "clone the base image", "guest agent answers", "copy the DMG in",
             "macOS version is the target"] + [label for label, _ in guest_scripts(app)]
            + ["delete the VM this run made"])


def plan_lines(dmg, only, need_gb, free_gb, app=APP_NAME):
    out = ["DRY RUN: nothing is created, downloaded or deleted.",
           "disk: needs %d GB free on the Tart home volume, has %d GB" % (need_gb, free_gb),
           "image: %s" % Path(dmg).name]
    for t in only:
        out.append("target macOS %s (one VM at a time; base: %s):" % (t, source_for(t) or "(not set: %s)" % var_for(t)))
        out += ["  %d. %s" % (i + 1, label) for i, label in enumerate(step_labels(app))]
    out.append("the name is recorded in state.json before the clone; only a VM recorded there is ever deleted.")
    out.append("report: one PASS or FAIL line per step; the live run is NOT VERIFIED until it runs on the Mac.")
    return out


def write_report(path, results, live, dmg_name="", started=""):
    lines = ["# Pacenote clean VM smoke test", ""]
    if not live:
        lines += ["NOT VERIFIED: no VM was run for this report.", ""]
    else:
        lines += ["Image: %s" % dmg_name, "Started: %s" % started, "",
                  "The onboarding walk drives the app with System Events and was written without a real VM run: "
                  "treat a first FAIL there as a script fault until a person has seen it pass.", ""]
    for target, steps in results:
        lines.append("## macOS %s" % target)
        for label, ok, detail in steps:
            lines.append("- %s %s: %s" % ("PASS" if ok else "FAIL", label, detail.strip().replace("\n", " ")[:200]))
        lines.append("")
    _write(path, "\n".join(lines) + "\n")


def smoke_one(target, dmg, state, runner, app=APP_NAME, free=None, onboard_seconds=ONBOARD_SECONDS):
    """One VM, start to delete. The delete runs even when a step fails. Returns the step results."""
    steps = []
    src = source_for(target)
    name = vm_name(target)
    rc, out = runner(["tart", "list", "--quiet"])
    if rc != 0:
        return [("list VMs", False, out)]
    if name in out.split():
        return [("name is free", False, "%s already exists; not touched" % name)]
    steps.append(("name is free", True, "ok"))
    state.add(name)  # before the clone, so a crash leaves a VM this tool can still delete
    try:
        have = free(tart_home()) if free is not None else None  # a cached base from target 1 stays on disk
        short = have is not None and have < NEED_GB * 10 ** 9
        steps.append(("disk before the clone", not short, "needs %d GB free" % NEED_GB if short else "ok"))
        if short:
            return steps
        rc, out = runner(["tart", "clone", src, name], timeout=CLONE_TIMEOUT)
        steps.append(("clone the base image", rc == 0, out if rc else "ok"))
        if rc != 0:
            return steps
        runner(["tart", "run", "--no-graphics", name], background=True)
        try:
            rc, out = wait_agent(name, runner)
            steps.append(("guest agent answers", rc == 0, out if rc else "ok"))
            if rc != 0:
                return steps
            rc, out = runner(["tart", "exec", "-i", name, "sh", "-c", "cat > /tmp/pnsmoke.dmg"], stdin_file=str(dmg))
            steps.append(("copy the DMG in", rc == 0, out if rc else "ok"))
            if rc != 0:
                return steps
            rc, out = runner(["tart", "exec", name, "sw_vers", "-productVersion"])
            ver = out.strip()
            ok = rc == 0 and (target != "14.4" or ver.startswith("14.4"))
            steps.append(("macOS version is the target", ok, "macOS %s" % ver if ok else "wanted 14.4, got %r" % ver))
            if not ok:
                return steps
            for label, script in guest_scripts(app, onboard_seconds):
                rc, out = runner(["tart", "exec", name, "sh", "-c", script], timeout=onboard_seconds + 300)
                steps.append((label, rc == 0, out if rc else "ok"))
                if rc != 0:
                    break
        finally:
            runner(["tart", "stop", name])
    finally:
        done, how = remove_made(name, state, runner)
        steps.append(("delete the VM this run made", done, how))
    return steps


def wait_agent(name, runner, seconds=300, pause=5):
    end = time.time() + seconds
    rc, out = 1, "no answer"
    while True:
        rc, out = runner(["tart", "exec", name, "true"], timeout=30)
        if rc == 0 or time.time() >= end:
            return rc, out
        time.sleep(pause)


def main(argv=None, runner=run, free_bytes=free_bytes):
    ap = argparse.ArgumentParser(description="Smoke test a Pacenote DMG on clean macOS VMs (Tart).")
    ap.add_argument("--dmg")
    ap.add_argument("--cleanup", action="store_true", help="delete the VMs this tool made and left behind")
    ap.add_argument("--app-name", default=APP_NAME)
    ap.add_argument("--onboard-seconds", type=int, default=ONBOARD_SECONDS)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", choices=TARGETS)
    ap.add_argument("--state-dir", default=str(Path.home() / ".pacenote-vm-smoke"))
    ap.add_argument("--report", default="")
    a = ap.parse_args(argv)
    if a.cleanup:
        return cleanup(State(a.state_dir), runner)
    dmg = Path(a.dmg or "")
    if not a.dmg or not dmg.is_file():
        print("vm_smoke: the DMG does not exist: %s" % dmg.name, file=sys.stderr)
        return 2
    only = [a.only] if a.only else TARGETS
    free = free_bytes(tart_home())
    free_gb = free // 10 ** 9
    if a.dry_run:
        print("\n".join(plan_lines(dmg, only, NEED_GB, free_gb, a.app_name)))
        return 0
    if free < NEED_GB * 10 ** 9:
        print("vm_smoke: not enough disk: needs %d GB free, has %d GB (on the Tart home volume). Nothing was created."
              % (NEED_GB, free_gb), file=sys.stderr)
        return 3
    if runner is run and shutil.which("tart") is None:
        print("vm_smoke: Tart is not installed (brew install cirruslabs/cli/tart). Nothing was created.", file=sys.stderr)
        return 2
    for t in only:
        if not source_for(t):
            print("vm_smoke: set %s to the base image for macOS %s." % (var_for(t), t), file=sys.stderr)
            return 2
    state = State(a.state_dir)
    try:
        state.names()
    except StateError as e:
        print("vm_smoke: %s" % e, file=sys.stderr)
        return 2
    results = []
    started = time.strftime("%Y-%m-%d %H:%M")
    for t in only:
        results.append((t, smoke_one(t, dmg, state, runner, a.app_name, free_bytes, a.onboard_seconds)))
    report = a.report or str(Path(a.state_dir) / ("report-%s.md" % time.strftime("%Y%m%d-%H%M")))
    Path(report).parent.mkdir(parents=True, exist_ok=True)
    write_report(report, results, True, dmg.name, started)
    for t, steps in results:
        for label, ok, _ in steps:
            print("%s macOS %s: %s" % ("PASS" if ok else "FAIL", t, label))
    print("report: %s" % report)
    return 0 if all(ok for _, steps in results for _, ok, _ in steps) else 1


if __name__ == "__main__":
    sys.exit(main())
