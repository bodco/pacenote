"""Phone (PWA) run on a phone-size page: every screen, search, tasks, decisions, notes, language, offline, sign-out. Ids: qa/cases/pwa.md."""
import re
from playwright.sync_api import sync_playwright
from common import again, chrome, API, Run, flat, seed

S, R = seed(), Run("phone")
SCREENS = "next notes tasks search projects orgs registers decisions risks regprojects account account/devices account/views account/apps account/integrations ask mic".split()
SEEDED = re.compile("Send the|Names of|Export goes|If the|slips|Orbit|weekly|review|pilot|Release|very long|Sales intro|Sprint demo|Wednesday|Mike")


def main():
    with sync_playwright() as pw:
        c = chrome(pw).new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        p = c.new_page(); R.watch(p)

        def h(x): p.evaluate("u=>{location.hash='#/'+u}", x); p.wait_for_timeout(700)
        def tap(x): p.get_by_role("button", name=x).first.click(); p.wait_for_timeout(700)
        def text(): return flat(p.inner_text("body"))

        def sign(password):
            p.goto(API + "/m/"); p.wait_for_selector("#signin"); again(lambda: (p.fill("#email", S["mike"]["email"]), p.fill("#password", password), p.locator("#signin button").first.click()), p, 1200)

        @R.case("PWA-AUTH-01", "the sign-in page is clean")
        def _(): p.goto(API + "/m/"); p.wait_for_selector("#signin"); f = R.look(); assert not f, f

        @R.case("PWA-AUTH-02", "wrong password says so; the right one opens Next")
        def _(): sign("Wrong-pass-123"); assert "Wrong email or password" in text(); sign(S["mike"]["password"]); assert "Sprint demo" in text(), "no calendar"

        @R.case("PWA-VIEW-01", "every screen opens clean")
        def _():
            bad = []
            for x in SCREENS + ["nonsense"]:
                h(x); bad += [f"{x}: {f}" for f in R.look()]
            assert not bad, "; ".join(bad)[:300]

        @R.case("PWA-CALL-01", "call page: notes, decisions, risks, tasks; HTML shown as text, no raw marks")
        def _():
            h("notes"); p.locator("a.cardmain").first.click(); p.wait_for_timeout(800); t = text()
            for x in ("Pilot starts Monday", "DECISIONS", "RISKS", "TASKS", "<script>alert(1)</script>"): assert x.lower() in t.lower(), "missing: " + x
            assert "**" not in t, "raw ** in the notes"

        @R.case("PWA-NOTE-01", "a note after a call stays after a reload")
        def _():
            p.fill("#pnote-text", "Call Mike back on Monday"); tap("Add a note"); p.reload(); p.wait_for_timeout(1800); assert "Call Mike back on Monday" in text()

        @R.case("PWA-TASK-01", "Mark done stays after a reload, Reopen brings it back")
        def _():
            def state(x):       # Filters opens the sheet with Open, Done and All
                if not p.get_by_role("button", name=x, exact=True).count() or not p.get_by_role("button", name=x, exact=True).first.is_visible(): tap("Filters")
                p.get_by_role("button", name=x, exact=True).first.click(); p.wait_for_timeout(900)
            seen = lambda: text().count("Send the test account list")  # noqa: E731
            h("registers"); was = seen(); tap("Mark done"); p.reload(); p.wait_for_timeout(1200); h("registers")
            assert seen() == was - 1; state("Done"); tap("Reopen"); state("Open"); assert seen() == was, "not reopened"

        @R.case("PWA-REG-01", "an edited decision is saved")
        def _():
            h("decisions"); tap("Edit"); p.locator("main textarea").first.fill("Export goes live on Wednesday"); tap("Save"); p.reload(); p.wait_for_timeout(1500)
            assert "Export goes live on Wednesday" in text()

        @R.case("PWA-SRCH-01", "search finds a word of the notes; no match says so")
        def _():
            for q, want in (("pilot", "Orbit weekly with the client"), ("zzzqqq", "Nothing found")):
                h("search"); i = p.locator("main input").first; i.fill(q); i.press("Enter"); p.wait_for_timeout(900); assert want in text(), f"{q}: no '{want}'"

        @R.case("PWA-PREP-01", "Prepare my call with no Mac online says what to do")
        def _():
            h("next"); p.locator("a.cardmain").nth(1).click(); p.wait_for_timeout(800); ask = p.get_by_role("button", name=re.compile("Prepare my call|Try again"))
            if ask.count():     # a request of an earlier run may still be waiting for the computer
                ask.first.click()
            for _i in range(45):
                p.wait_for_timeout(1000)
                if "Asking your computer" not in text(): break
            assert re.search("Open Pacenote on your computer|not answer|not connected|offline", text()), text()[:300]

        @R.case("PWA-OFF-01", "offline says so, and the app comes back")
        def _(): c.set_offline(True); h("notes"); t = text(); c.set_offline(False); assert "You are offline" in t; h("tasks"); assert "Send the test account list" in text()

        @R.case("PWA-LANG-01", "Ukrainian: no English words left on any screen")
        def _():
            h("account"); tap("Українська"); bad = []
            for x in SCREENS:
                h(x); bad += [f"{x}: {w}" for w in re.findall(r"\b[A-Za-z][a-z]{3,}(?: [a-z]{2,})+", p.inner_text("body")) if not SEEDED.search(w)]
            h("account"); tap("English"); assert not bad, bad[:6]

        @R.case("PWA-DEV-01", "removing a device asks first, then it is gone")
        def _():
            h("account/devices"); was = p.get_by_role("button", name="Remove").count(); tap("Remove"); assert "signed out at once" in text(); tap("Yes, remove")
            h("account"); h("account/devices"); assert p.get_by_role("button", name="Remove").count() == was - 1

        @R.case("PWA-AUTH-03", "after sign-out nothing of the calls can be opened")
        def _(): h("account"); tap("Sign out"); h("notes"); assert "Orbit" not in text()
    R.finish()


main()
