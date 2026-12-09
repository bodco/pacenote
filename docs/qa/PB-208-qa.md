# PB-208 QA report: default projects folder, Prepare brief offer

Judged from the task text and `git diff main...HEAD` only.

## Tests added
- `tools/tests/test_default_projects_folder_pb208.py` (6 tests, run natively with `python -I -m pytest -p no:xdist`: 6 passed). It pins the i18n keys (EN and UK, same placeholders, no em dash, used by code), the resolve order (setting, ~/work, existing Pacenote Projects, create, error returned), the onboarding calls (on show and on Continue), the Prepare brief flag in Quick and Expert, docs EN and UK, CHANGELOG. On `main` these fail (the keys, `DefaultProjectsFolder` and the docs do not exist there).
- `app/Sources/CoreChecks/DefaultProjectsFolderQAChecks.swift` (registered in `main.swift`): resolve twice makes the folder once, ~/work beats an existing Pacenote Projects, a denied folder is an error with an empty setting.
- Swift: not verified (Mac off). The `mac_build.py` run gave no result within 500 s. The developer's CoreChecks and mine are unrun.

## Root cause (criterion 1)
Code read: on `main` the onboarding folder step set `~/work` only if it existed, otherwise `workRoot` stayed empty. `ProjectWizardCore.parent` returns "" for an empty root, so `SampleProjectMaker.make` returned nil and "New project" had no parent. The cause is named in the code comment, the CHANGELOG and the dev check. Onboarding reopened on this step never ran `onChange(of: step)`; the added `.onAppear` covers it.

## Edge-case matrix
| Case | Result | How |
|---|---|---|
| macOS 14.4+, binary built on newer macOS | not affected (no new API; FileManager only) | code read |
| Fresh install, no ~/work | folder made, becomes the setting | CoreChecks (dev + QA, unrun), code read |
| Update over older version, workRoot already set | never replaced | resolve-order test (Python), CoreChecks |
| Update, workRoot empty | filled on show and on Continue | code read |
| Start from DMG, Downloads, translocation | uses `NSHomeDirectory()`, not the bundle path; no sandbox entitlement found | code read, grep |
| Permission denied on folder creation | error returned, shown in the step, logged, setting stays empty | CoreChecks, code read |
| No network | not involved | code read |
| No project, Prepare brief | `needsProject` set, offer shown in Quick and Expert, wizard in place, brief starts after creation | code read, Python text test |
| Empty calendar | not involved | code read |
| Volya build | name "Pacenote Projects" is hard-coded; no variant check | code read (see notes) |
| ShotDemo | default skipped (`!ShotDemo.active`) | code read |
| Criterion 2, one sentence | `onboarding.folder.why`, one sentence in EN and UK | read |
| Criterion 4, docs and CHANGELOG | present, EN and UK | Python test |

## Notes (not blocking)
1. Other Prepare brief entries (`UpNext.prepare`, Talk, Prompter) still return "Choose a project first" as a visible toast or error. It is not silent, but it does not offer a project. The Get ready sheet, the entry the task names, does.
2. If `~/work` or `~/Pacenote Projects` exists as a regular file, `exists` is true and the file is taken as the folder; creating the sample project then fails and the error is not shown. Very unlikely.
3. The Volya white-label build uses the same folder name. Check with the owner if it should differ.

Swift: not verified (Mac off).

Verdict: PASS
