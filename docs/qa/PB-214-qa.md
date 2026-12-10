# PB-214: the app and its helpers after a real download

Question: after a real download (DMG with the quarantine attribute, copied to Applications, first open), do the audio
helper and the other helpers start? The PB-202 gate saw a quarantined helper hang 20 s (rc 124).

## Setup

- Mac: macOS 27.2.1, arm64, `spctl` assessments enabled, SIP on. Build: `app/buildtools/bundle.sh` with
  `PACENOTE_SPARKLE_OFF=1`, ad-hoc signature (`flags=0x2(adhoc)`), `MIN_OS` 14.4, from this branch.
- All work in a temp folder under the team's folder on the Mac; DMG mounted with `-nobrowse -readonly` on a temp
  mountpoint; nothing installed into `/Applications`, no installed app touched, no GUI program started.
- The build did not go through the mac_build queue (one `bundle.sh` run by hand over SSH).
- Built from commit 5028204f (this branch's base) as a `git archive` copied to a temp folder on the Mac, with the PB-214
  files added later. Value format checked read-only against real downloads in `~/Downloads`: Chrome writes
  `0081;<hex time>;Chrome;<uuid>`, other apps `0003`/`0002`; a Safari download was not among them, so `0083;...;Safari;...`
  is the shape of the documented Safari value, not an observed one. The DMG was tagged with a fresh value of that shape.
- Cleanup: the temp folder (build, DMG, copies, a throwaway venv with pytest), the mount and the `/tmp/audiocap_*.sample.txt`
  files `sample` wrote (removed by that glob) are gone; nothing was installed into `/Applications`.

## Results (each helper run is `--help` with a 20 s limit)

| Case | State of the helpers | Result |
|---|---|---|
| A control | clean copy, no quarantine | both helpers rc 0 in 0.02 to 0.8 s, usage printed |
| B real path | DMG tagged, mounted, `ditto` to a temp Applications folder | the copy carries `0083;...` on the app and on both helpers; both helpers hang 20 s |
| C from the mount | helpers run straight from the mounted tagged DMG (no file carries the attribute, the volume does) | both helpers hang 20 s |
| D the gate's old way | `xattr -wr` of a made-up `0083` value (fresh time and uuid, not the gate's literal constant) on a copy | both helpers hang 20 s (same as B, so a made-up value behaves like the tagged DMG) |
| E the app's own flow | `setup.sh install core` from the quarantined bundle, then `check core` and the installed helper | rc 0, `OK`, the installed `bin/audiocap` carries no quarantine and answers in 0.21 s |
| F after Open Anyway (simulated) | flag `00c3` (approved) written on the app folder only, the helpers keep `0083` | both helpers rc 0 in 0.02 to 1.3 s |
| G approved everywhere (simulated) | flag `00c3` on every file | both helpers rc 0 |

`spctl -a -t exec -vv` was run in A to D and said `rejected` (ad-hoc, not notarized) each time.

## Cause (from the unified log, `log show` for the hung launches)

A hung helper is parked in `_dyld_start` (`sample`: one thread, all samples, no library loaded yet) with state `S`.
For the hung launch at 00:39:30 the log shows, in order: `amfid: ... is adhoc signed`; `syspolicyd: GK process
assessment`; `allowUI is YES, creating codeEval object`; `App skips first launch prompt because responsibility`;
`GK evaluateScanResult: 1`; `GK eval - was allowed: 0, show prompt: 1`; `present prompt: ... type=NotDeveloperID`;
`CoreServicesUIAgent: present code-evaluation prompt`. What only the hung launches have is `evaluateScanResult: 1` and
the two `present ... prompt` lines (the control A logs `show prompt: 1` too, at its `spctl` assessment with
`evaluateScanResult: 2`, but no prompt is presented and its helper ran in 0.8 s). The prompt lines are at 00:39:31
(B), 00:40:13 (C) and 00:42:00 (D): three prompts for six hung launches, one per first helper of each case. Why the
second helper of a case got none was not determined. So the helper waits for the user's answer to Gatekeeper's "not from
an identified developer" prompt, which is what Open Anyway answers. An SSH session cannot click it, so the process
waits until the 20 s limit.
It is not a defect of the helpers: with no quarantine (A) or with the approved flag (F, G) they start at once.
**The Mac may hold leftover prompts or Privacy & Security entries named `audiocap`/`LiveTips` from this run: check the
screen of that Mac.** Whether the prompts were dismissed when the helpers were killed was not observed.

## What the app does (criterion 3: one real gap, fixed)

- The app itself cannot start before the user approves it, so nothing runs from an unapproved bundle.
- The recorder, the probe `ensureAudioHelper` and the input list run `APPROOT/bin/audiocap`. `setup.sh install core`
  strips the quarantine from that copy (E; a plain `cp` keeps it, a control in the Mac test shows it).
- The only code that starts `Contents/Helpers/audiocap` from the bundle is the developer command `--capture-test`.
- **Gap found and fixed:** `CallEngine.verifyCore()` puts a changed core file back with `FileManager.copyItem` and
  `replaceItemAt`. A Mac check (a quarantined ad-hoc binary, same two calls) showed the copy keeps `com.apple.quarantine`.
  A restored `bin/audiocap` would then carry it and wait for Gatekeeper, and `ensureAudioHelper`'s 4 s probe counts a
  still-running helper as fine, so a call would record nothing without an error. Fix: `removexattr(tmp,
  "com.apple.quarantine", 0)` between the copy and the replace. Checked on the Mac with the same two Foundation calls
  plus the `removexattr` line (a swiftc command line tool, nothing quarantined was executed): the replaced file has no
  quarantine both when the old file was clean and when it carried one. Not run: the hang of such a restored file
  itself (it would raise another prompt on the owner's Mac); it follows from B only by inference. The 4 s probe is left as is
  (follow-up: a probe that treats a still-running helper as a failure needs a design decision).
- Regression checks: `tools/tests/test_pb214_quarantine_first_open.py`. The Mac-only test fails on `setup.sh` without
  the `xattr -dr com.apple.quarantine` line (run on the Mac with the line removed: 2 failed, 4 passed) and passes with
  it. The `verifyCore` test is static (order of copy, strip, replace in the source) and fails on the old source with a
  ValueError. `mac_build.py app . --steps swift,core`: swift 0, core 0 (32667 checks passed).

## Gate (criterion 4)

PB-202 already never writes the quarantine attribute on a build that is not notarized, so the gate no longer reports
the 20 s hang as a failure. PB-214 adds the proven reason to the gate line. Run on the build above:
`PASS helpers-quarantine: 2 helpers answer --help; quarantine part skipped, build not notarized (...); PB-214: an
unapproved quarantined helper of a not notarized build waits for the user's Open Anyway, not a defect of the helper`,
and `artifact gate: PASS (7 checks, 0 failed)`.

## Not verified

- The click itself (Gatekeeper dialog, Open Anyway) cannot be done over SSH. F and G write the approved flag by hand;
  the real approval also stores a decision in `syspolicyd`, which may differ. After a real first open from
  `/Applications` run, in a normal Terminal, `"/Applications/Pacenote.app/Contents/Helpers/audiocap" --help` and
  `"/Applications/Pacenote.app/Contents/Resources/core/bin/audiocap" --help`: both must print usage within a second.
- True translocation (App Translocation of a quarantined app launched from a Downloads folder or a DMG through
  LaunchServices) needs a GUI launch, which the team never does. C proves only that helpers cannot run from a quarantined
  mount before approval, and E that the app does not need them there.
- Sparkle's helper executables (Autoupdate, Updater, the XPC services) were not run: the build had updates off
  (`PACENOTE_SPARKLE_OFF=1`), and the app does not start them before its first approved open.
- Only macOS 27.2.1 was available; a Mac on macOS 14.4 was not tested.
- The notarized path of the gate (quarantined copy of a notarized build) is still not run on a real notarized build.
