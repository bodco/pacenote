# qa/

Quality records that are not tests themselves.

| File | What it is |
|---|---|
| [regression-inventory.md](regression-inventory.md) | Every bug of the last ~3 months: ID, symptom, cause, what catches it now or why nothing can. Add a row with every fix. |
| [smoke-first-run.md](smoke-first-run.md) | The living manual checklist of the first run and the main scenarios. Run before every release candidate. |
| [test-plan.md](test-plan.md) | The regression plan for the four apps: suites, what to run for which change, what stops a release, who does what. |
| [cases/](cases/) | The test cases with their IDs: [app](cases/app.md) (Mac and Windows), [pwa](cases/pwa.md), [console](cases/console.md). `check_cases.py` checks the lists. |
| [ui/](ui/README.md) | Scripts that click through the console and the phone against a local server with made-up data. |
| [runs/](runs/) | One short summary per UI run. Screenshots and logs stay out of git. |
| [prove_old_code.py](prove_old_code.py) | Proves that a regression test fails on the old code (see below). |

## Gate rule: a fix needs a regression test

**A fix without a regression test that fails on the old code is not merged, or it carries `not testable: <reason>`.**

1. **Bug fix = test.** Every task of Type Bug, and every fix found in review, QA or by a tester, comes with a test that
   reproduces the bug. The test fails on the code before the fix and passes after it.
2. **Where the test goes.** Python and tools: `tools/tests/test_regress_<topic>.py` (or the nearest existing test file
   of the module, `spikes/m0/tests`, `recorder` tests). Swift: a CoreCheck in `app/Sources/CoreChecks`, registered in
   `main.swift`. Web: `app/WebTests`. Prefer testing behavior; a check that only reads a source file as text is allowed
   when nothing else can reach the code, and the inventory says "weak".
3. **Proof.** The Dev note names the fix commit and shows the test failing on its parent. For a Python test that reads its
   code through `PN_REGRESS_ROOT` (the `test_regress_*.py` files do):
   `python qa/prove_old_code.py <test file> <fix commit> <path changed by the fix>`. It builds a scratch tree with the old
   file, runs the test on it (must fail) and on the current tree (must pass), and does not touch the working tree. For
   Swift, revert only the fix hunk on a scratch copy, run CoreChecks through `mac_build.py`, and say so; if the Mac is off
   write "fail on old code: not verified (Mac off)", never claim it.
4. **`not testable`.** Allowed only with a reason that is true and specific, written in the Dev note and in the inventory
   row: visual layout (covered by appshots), a real macOS API or permission, a real network or Sparkle feed, repo hygiene,
   a flaky-test fix where the fix is the test. "No time" and "hard to test" are not reasons. A `not testable` fix puts the
   manual step into [smoke-first-run.md](smoke-first-run.md).
5. **Inventory.** The same change adds a row to [regression-inventory.md](regression-inventory.md): ID, symptom, cause,
   the test (file and name) or the reason.
6. **Who checks.** The Reviewer rejects a Bug task without a test or a `not testable` line; QA runs the test on the old
   code if the Dev note has no proof. A fix that comes back as a regression gets a second row and its test is the first
   thing to look at.

This rule matches the Hard rules and "How a change is made" in `CLAUDE.md` (a bug fix comes with a test that fails before
the fix). The owner session copies it into the team process.
