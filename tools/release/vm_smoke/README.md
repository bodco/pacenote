# Clean VM smoke test (PB-213)

`vm_smoke.py` installs a Pacenote DMG on a clean macOS VM, tries to walk onboarding to its Done step (not verified) and writes a report. It uses
[Tart](https://tart.run), a free tool (`brew install cirruslabs/cli/tart`; it is never installed for you). Two targets,
one VM at a time: macOS 14.4 (the oldest we support), then the latest macOS.

```bash
python3 tools/release/vm_smoke/vm_smoke.py --dmg ~/Pacenote.dmg --dry-run     # prints the plan, touches nothing
python3 tools/release/vm_smoke/vm_smoke.py --dmg ~/Pacenote.dmg               # the live run, on the Mac
python3 tools/release/vm_smoke/vm_smoke.py --dmg ~/Pacenote.dmg --only latest
```

## Before a live run

- `PACENOTE_VM_SOURCE_14_4`: the base for macOS 14.4 (an OCI image or a local VM name). Tart's public images are not
  pinned to a point release, so you name a 14.4 base yourself. The run stops without it.
- `PACENOTE_VM_SOURCE_LATEST`: the base for the latest macOS (no default: a name written from memory goes stale). The run stops without it.
- `--app-name` (default `Pacenote.app`) is the app inside the DMG; only that app is installed, opened and clicked.
- Both bases need a user and Tart's guest agent (the `vanilla` images have them), because the steps run with
  `tart exec`. A VM straight from an IPSW starts at Setup Assistant and cannot be driven.
- The onboarding walk uses System Events, so the guest shell needs Accessibility. Onboarding (`qa/smoke-first-run.md`,
  section 2) is Welcome, Permissions, Folder, AI, Install, Calls, Tools, Done. See Status for what is not verified there.
- The walk reads only the onboarding window (its title, Pacenote setup) and ends on the Done step, when it shows both its buttons, Try a practice call and Open Home (the
  texts of `onb.done.practiceCta` and `onb.done.home` in `app/Resources/i18n/en.json`). It clicks only the onboarding's
  own buttons (Set up Pacenote, Continue, Continue without Claude for now, Install selected, Continue without extras,
  Skip), never Set up later and never the practice call. Get ready is not the end: it is a Home button of an upcoming
  call, and a clean VM has no calendar. The app is found by the bundle id of the installed app, read from its
  `Info.plist`.

## Rules

- **Disk first.** It needs 85 GB free on the volume of the Tart home (`TART_HOME`, else `~/.tart`): about 25 GB for the
  image while it downloads, 50 GB for the VM's disk and 10 GB of headroom, for one VM at a time. Less free: exit 3 and
  the message names the number. A dry run shows the same numbers.
- **It deletes only what it made.** A VM name (`pnsmoke-<target>-<time>`) is written to `state.json` before the clone,
  and a delete runs only for a name that is in that file. A VM of yours, a name that already exists and anything else
  is never touched; there is no prune and no wildcard. Each VM is deleted when its target ends, also after a failed step.
- **A broken `state.json`.** A file that does not parse is never read as empty: `--cleanup` exits 1 and a live run
  exits 2 before any VM, the message names the file, and the file stays as it is. Fix or move it by hand.
- **Left behind.** After a crash, `--cleanup` deletes the VMs in `state.json` that still exist, nothing else. The base
  images Tart pulled stay in its cache on purpose (the second target re-checks the disk before its clone); remove one by
  hand with `tart delete <base>` when you no longer need it. 85 GB is an estimate, not a measured size. The clone (the
  first one pulls the base, about 25 GB) may take up to 6 hours, the guest agent gets 5 minutes to answer, and each step inside the VM gets the walk's time
  plus 5 minutes.
- **Dry run** (`--dry-run`) prints the plan and calls nothing: no VM, no download, no state file.
- No secret is read. The report names the DMG file, never its path, and holds no call data.

Exit codes: 0 passed or dry run, 1 a step failed, 2 bad arguments or no Tart, 3 not enough disk.
The report is `report-<time>.md` in `--state-dir` (default `~/.pacenote-vm-smoke`), or `--report FILE`.

## Status

NOT VERIFIED. This card prepared the script and its tests (`tools/tests/test_vm_smoke_pb213.py`, with a fake Tart); no
VM was made and nothing was downloaded. Not checked on a real Mac or a real Tart:

- the `tart` subcommands and flags (`list --quiet`, `clone`, `run --no-graphics`, `exec -i`) and that the `vanilla`
  images have a user and the guest agent: all from memory;
- the onboarding walk: that System Events reads the labels of SwiftUI buttons as their name or description (the walk
  matches English labels only, so the guest must be in English), that the onboarding window's title is its name in
  System Events, what sign-in and 2FA do before
  onboarding (`DEVELOPMENT.md`, the invite link section says the app waits for sign-in, 2FA setup and onboarding), and
  how the Permissions prompts of macOS are passed. A denied permission still lets onboarding continue
  (`qa/smoke-first-run.md`), but the prompts need a person or a pre-granted profile: a follow-up. No account and no
  secret is used by the script;
- the DMG gets no quarantine attribute, so Gatekeeper's first open is not exercised;
- a base you name is only cloned, never changed or deleted; for 14.4 the owner prepares that base (a follow-up).

The first live run on the Mac will probably need fixes, most likely in the onboarding walk. It was tested on Python 3.12
only (written for 3.9). `--onboard-seconds` (default 600) is how long the walk waits: Install downloads Python and the
models during onboarding.
