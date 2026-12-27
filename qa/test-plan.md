# Regression test plan

One plan for the four Pacenote apps: Mac, Windows, phone (PWA) and the web console. It says what is tested, when, by whom,
and what stops a release. The cases are in [cases/](cases/), the results of each run in [runs/](runs/), the scripts in
[ui/](ui/).

It adds to what is already here and does not repeat it: the gate rule "a fix needs a test" is in [README.md](README.md),
past bugs and their guards are in [regression-inventory.md](regression-inventory.md), the first-run checklist for a person
is [smoke-first-run.md](smoke-first-run.md).

## 1. What a case looks like

Every case has an ID that never changes and is never reused: `<app>-<area>-<number>`. `APP` cases hold for the Mac and
Windows apps (the Where column says which: M, W or both), `PWA` for the phone, `CON` for the console.

| Level | Meaning |
|---|---|
| auto | A step of the gate checks it on every change. The case names the test. Nobody clicks it. |
| run | A UI run: an agent or a script clicks the real app on made-up data and compares with Expected. |
| hand | Only a person can do it: a macOS or Windows permission, a real microphone, a real call, a password field, a paid AI answer. |

Move a case down this table whenever you can: a `hand` case that became scriptable turns into `run`, a `run` case that a
unit test can hold turns into `auto`.

## 2. Suites

| Suite | Cases | When | Who | Time, a goal |
|---|---|---|---|---|
| Smoke (S) | marked S | before a build goes to a tester, and after any merge that touches the shell, sign-in or start of a call | QA agent | 15 minutes per app |
| Area (R) | all cases of the touched area, by the table in section 3 | every change with a visible effect, before Merged | QA agent on the task | 10 to 30 minutes |
| Full regression (R) | every S and R case of the app | weekly on main, and at the freeze of a release | QA agent | half a day for the four apps |
| Release (L) | full regression, plus the cases marked L and [smoke-first-run.md](smoke-first-run.md) | every release candidate | QA agent, the hand cases by a person | one day |

The nightly gate runs all `auto` cases already. The UI runs of the console and the phone take about a minute each, so they
run on every server change as well.

## 3. Which area to run for a change

| Changed | Run |
|---|---|
| `SignInWindow`, `PacenoteAccount`, server `emailauth`, `tokens`, `oidc` | APP-AUTH, PWA-AUTH, CON-AUTH, CON-2FA |
| `Onboarding*`, `Setup*`, `setup.sh`, `Components*`, installers | APP-ONB, APP-CMP, smoke-first-run sections 1 to 3 |
| `Home*`, `Daybook`, `UpNext`, `CalendarService` | APP-HOME, APP-CAL |
| `CallSetup`, `MeetingSheet*`, `Prep*`, `Sheet*`, `livetips_m0/sheet` | APP-PREP |
| `CallEngine*`, `transcriber.py`, `audiocap`, `Prompter`, `Resources/tips`, `engine.py` | APP-CALL, APP-TIPS |
| `CallPage*`, `AfterCall`, `callnotes.py`, `CallDelete*`, `CallExport` | APP-PAGE, APP-DEL |
| `Tracker`, `Register`, `Stats*`, search | APP-TRK, APP-SRCH |
| `Notion*`, `HubSpot*`, `CRM*`, `Google*`, `Drive*` | APP-INT |
| `Org*`, `Team*`, `Storage*`, `SX3*`, server `orgs`, `team`, `calls` | APP-TEAM, APP-STO, CON-*, PWA-CALL |
| `phone/*`, `pwa*.py` | PWA-* |
| `console/*` | CON-* |
| Theme, `i18n`, design tokens | APP-LOOK, PWA-LANG, CON-VIEW and one screenshot of every main screen in each style |
| `UpdateService`, `bundle.sh`, variants, signing | APP-UPD, S suite on the built release |

Two areas touched means both are run. A change to a shared part (`rules/`, `recorder/`, `livetips_m0`) is run on the Mac and
on Windows.

## 4. Gate: what stops a release

- A failed S case, or an open bug of severity Critical or Major found in this release, stops it.
- A failed R or L case with a Minor or Trivial bug does not stop it. The bug has a card and is named in the run's summary.
- A case that was not run is written as `not run` with the reason. It never counts as passed. An S case that was not run
  stops the release as well, unless the owner accepts it by name.
- A flaky case is a bug of the test: a card of type Tech debt, no rerun until green.

| Severity | Example |
|---|---|
| Critical | a call, notes or a project is lost; data of one person shown to another; the app does not start |
| Major | a main scenario does not work and there is no simple way around it |
| Minor | wrong text or layout, a secondary function with a way around it |
| Trivial | cosmetic, seen only when looked for |

## 5. Test environment

Never a real account, a real client's data, Dev or Prod. People in test data are Mike, Emily and Grace.

- **Server**: `ui/server.py` starts pacenote-server on this computer with its own database, all phone switches on and mail
  written to a file. `ui/seed.py` fills it with made-up people, an organization, calls and events.
- **Mac**: a build with its own variant id (own data folder, own settings, no updates, no `pacenote://` links), so it lives
  beside an installed Pacenote. [ui/README.md](ui/README.md) has the steps.
- **Windows**: the Windows QA session on its own computer, with `win/qa/live-call/live-call.ps1` for a whole call.
- **Console and phone**: `ui/console.py` and `ui/phone.py` in Chrome, against the local server only.

The UI run must not disturb the owner: no run while they are on a call or recording, and none on the Mac that builds a
release from the freeze until the release is out.

## 6. A run, step by step

1. Write down the commit, the build, the OS and the suites.
2. Run `auto` first (the gate). A red gate ends the run.
3. Run the cases. For each one: `pass`, `fail`, `blocked` (cannot be reached, say why) or `not run`.
4. A failure: repeat it once, then look for a card in the Product Backlog. No card: make one of type Bug with the steps,
   the commit, expected and actual, the case ID and the severity. A bug in a release candidate goes to the release owner at once.
5. Write `runs/<date>-<version>-<app>.md` from [runs/TEMPLATE.md](runs/TEMPLATE.md). Screenshots and raw logs stay out of git.
6. A bug that no case would have found gets a new case in the same change. The fix gets a test and an inventory row
   ([README.md](README.md)).

## 7. Who does what

| Role | Part |
|---|---|
| QA agent of a task | before code: names the cases that cover the task and adds the missing ones; after code: runs the area, writes the result into `docs/qa/<id>-qa.md` |
| QA agent of a release | full regression and the release suite, the summary in `runs/` |
| Windows QA session | the W cases, in the live Windows session |
| Developer | a fix with a test, never a change to Expected to make a case pass |
| A person | the `hand` cases, once per release |

QA does not fix product code. Expected changes only together with a decision, and the change says which.

## 8. Upkeep

`python qa/check_cases.py` fails on a repeated ID, an unknown level or suite, a missing column, or an `auto` case whose test
file does not exist. Once per release, look at the list: cases that never failed and are covered by a test become `auto`,
cases of removed features are marked `retired` and keep their ID.
