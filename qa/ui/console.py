"""Console run: every page as the owner and platform staff, the main actions, the member's limits. Case ids: qa/cases/console.md."""
import re, time
from playwright.sync_api import sync_playwright
from common import again, chrome, CONSOLE as B, Run, flat, mails, save_seed, seed, totp

S, R, n = seed(), Run("console"), str(int(time.time()))[-5:]
T = S["ids"]["team"]
ORG = "members invites teams projects playbook policy plan usage audit export apps".split()
PLATFORM = "people orgs plans quotas staff catalog analytics analytics/features telemetry health storage mail style apps extensions inactive audit".split()
KNOWN_TEXT = ("com.example.app:/callback",)


def main():
    with sync_playwright() as pw:
        br = chrome(pw)
        p = br.new_context(viewport={"width": 1280, "height": 860}).new_page()
        R.watch(p)

        def go(path):
            return p.goto(B + (path if path.startswith("/") else f"/org/{T}" + ("/" + path if path else "")))

        def login(who, password=None):
            p.goto(B + "/login")
            def press():
                if not p.locator("input[type=password]").count():
                    p.goto(B + "/login")
                p.fill("input[type=email]", S[who]["email"]); p.fill("input[type=password]", password or S[who]["password"])
                p.locator("form:has(input[type=password]) button").last.click(); p.wait_for_load_state()
            again(press, p)

        def send(form, **v):
            f = p.locator(form).first
            for k, x in v.items():
                e = f.locator(f"[name={k}]").first
                kind = e.evaluate("e=>e.type")
                e.set_checked(x) if kind in ("checkbox", "radio") else e.select_option(index=x) if kind.startswith("select") else e.fill(x)
            f.locator("button").last.click(); p.wait_for_load_state(); p.wait_for_timeout(250)

        def has(x):
            assert x in p.inner_text("body"), f"no '{x}' on {p.url.replace(T, 'ORG')}"

        def pages(paths):
            bad = []
            for x in paths:
                r = go(x)
                bad += [f"{x}: {f}" for f in ([f"HTTP {r.status}"] if r.status >= 400 else []) + (["asks for a code"] if p.locator("form[action='/login/2fa']").count() else []) + R.look()]
            assert not bad, "; ".join(bad)[:300]

        @R.case("CON-AUTH-01", "wrong password is refused, the right one opens the organization")
        def _():
            login("mike", "Wrong-password-1"); has("do not match"); login("mike"); assert "/org/" in p.url, p.url

        @R.case("CON-AUTH-02", "Forgot password gives the same answer for a known and an unknown address")
        def _():
            c, out = br.new_context(), []
            q = c.new_page()
            # the server sends 5 codes a day to one address: take the person with the fewest mails so far
            sent = [m["to"] for m in mails()]
            known = min((S[w]["email"] for w in ("mike", "emily", "grace")), key=sent.count)
            for e in (f"nobody-{n}@example.com", known):
                q.goto(B + "/login/forgot"); q.fill("input[type=email]", e); q.locator("form:has(input[type=email]) button").last.click(); q.wait_for_timeout(400)
                out.append(q.inner_text("body").replace(e, "X"))
            c.close(); assert "Too many codes" not in out[1], "not a bug: today's codes of every test person are used, take a new PN_QA_DIR"
            assert out[0] == out[1], "the answers differ"

        @R.case("CON-VIEW-01", "every page of an organization opens clean")
        def _(): pages([""] + ORG + ["/me", "/me/apps", "/me/security", "/plans"])

        @R.case("CON-TEAM-01", "create a team with a lead")
        def _():
            go("teams"); lead = p.locator("form[action$='/teams'] select option").all_inner_texts().index("Emily Clark"); send("form[action$='/teams']", name="Sales " + n, lead_user_id=lead)
            assert "Emily" in p.locator("select[name=lead_user_id]").first.evaluate("e=>e.selectedOptions[0].text"), "the lead is lost"

        @R.case("CON-PROJ-01", "create a project with a member")
        def _():
            go("projects"); p.locator("form[action$='/projects'] [name=member_ids]").last.check(); send("form[action$='/projects']", name="Pilot " + n); has("Pilot " + n)

        @R.case("CON-INV-01", "invite a person: listed, e-mail sent; revoke closes it")
        def _():
            to = f"sam{n}@example.com"
            go("invites"); send("form[action$='/invites']", email=to); has(to); assert mails()[-1]["to"] == to, "no e-mail"
            p.locator(f"tr:has-text('{to}') form[action$='/revoke'] button").click(); p.wait_for_timeout(400); go("invites"); assert to not in p.inner_text("body"), "still open"

        @R.case("CON-INV-02", "inviting a member again says so")
        def _(): go("invites"); send("form[action$='/invites']", email="emily@example.com"); assert "already" in p.inner_text("body").lower()

        @R.case("CON-ROLE-01", "owner needs the confirm tick; the last owner cannot step down")
        def _():
            def role(who, value=None, confirm=False):
                go("members"); p.locator(f"tr:has-text('{who}@example.com') a:has-text('Manage')").click(); p.wait_for_load_state()
                f = p.locator("form[action$='/role']")
                if value:
                    f.locator("select").select_option(value); f.locator("[name=confirm]").set_checked(confirm); f.locator("button").click(); p.wait_for_timeout(300)
                    return role(who)
                return f.locator("select").input_value()
            assert role("emily", "owner") == "member", "owner given without the tick"
            assert role("mike", "member", True) == "owner", "the last owner stepped down"

        @R.case("CON-POL-01", "a policy change survives a reload")
        def _():
            go("policy"); was = p.locator("[name=share_recordings]").is_checked()
            for x in (not was, was):
                send("form:has([name=share_recordings])", share_recordings=x); go("policy"); assert p.locator("[name=share_recordings]").is_checked() == x

        @R.case("CON-PB-01", "playbook: a web link is added, a javascript: link is refused")
        def _():
            go("playbook"); send("form[action$='/playbook/link']", name="Pricing " + n, url="https://example.com/pricing"); has("Pricing " + n)
            p.locator("form[action$='/playbook/link']").evaluate("f=>f.noValidate=true"); send("form[action$='/playbook/link']", name="Bad " + n, url="javascript:alert(1)")
            go("playbook"); assert "Bad " + n not in p.inner_text("body"), "accepted"

        @R.case("CON-SET-01", "HTML in the organization's name is shown as text; renamed back")
        def _():
            go(""); send("form[action$='/settings']", name="Northwind <b>Studio</b>"); has("Northwind <b>Studio</b>".upper() if "NORTHWIND <B>" in p.inner_text("body") else "Northwind <b>Studio</b>")
            send("form[action$='/settings']", name="Northwind Studio")

        @R.case("CON-DEL-01", "deleting an organization needs its exact name")
        def _(): go(""); send("form[action$='/delete']", name="wrong name", confirm=True); assert go("").status == 200, "the organization is gone"

        @R.case("CON-USE-01", "odd usage periods do not break the page")
        def _():
            for x in ("usage?p=7d", "usage?p=custom&from=2026-12-25&to=2026-12-01", "usage?from=zzz"):
                assert go(x).status < 500, x

        @R.case("CON-2FA-01", "Platform needs two steps: set up, a wrong code is refused, the right one opens it")
        def _():
            if "totp" not in S:
                go("/me/security"); p.locator("form[action='/me/security/setup'] button").click(); p.wait_for_load_state()
                S["totp"] = re.search(r"\b(?:[A-Z2-7]{4} ?){6,}[A-Z2-7]*", p.inner_text("body"))[0].replace(" ", "").strip(); save_seed(S)
                p.locator("input[name=code]").first.fill(totp(S["totp"])); p.keyboard.press("Enter"); p.wait_for_timeout(500)
                time.sleep(31 - time.time() % 30)  # one code works once
            go("/platform/people")
            if p.locator("form input:visible").count() and "Code from the app" in p.inner_text("body"):
                for code in ("000000", totp(S["totp"])):
                    assert "Code from the app" in p.inner_text("body"), "opened with a wrong code"
                    p.locator("form input:visible").first.fill(code); p.keyboard.press("Enter"); p.wait_for_timeout(500)
            assert "Code from the app" not in p.inner_text("body"), "the right code did not open Platform"

        @R.case("CON-PLAT-01", "every Platform page opens clean")
        def _(): pages(["/platform"] + ["/platform/" + x for x in PLATFORM] + [f"/platform/orgs/{T}", "/platform/plans/solo"])

        @R.case("CON-VIEW-02", "nothing is cut off at 768 and 375 px")
        def _():
            bad = []
            for w in (768, 375):
                p.set_viewport_size({"width": w, "height": 800})
                for x in ("", "members", "/me"):
                    go(x); bad += [f"{w} px {x or 'overview'}: {f}" for f in R.look() if "sideways" in f]
            p.set_viewport_size({"width": 1280, "height": 860}); assert not bad, "; ".join(bad)

        @R.case("CON-NAV-01", "an unknown page and someone else's organization")
        def _(): assert go("/nope").status == 404; assert go("/org/00000000-0000-4000-8000-000000000000").status in (403, 404)

        @R.case("CON-AUTH-03", "after sign-out the address of a page asks for a sign-in")
        def _(): go(""); p.locator("details:has(form[action='/logout']) summary").click(); p.get_by_role("button", name="Sign out").click(); p.wait_for_timeout(400); go("members"); assert "/login" in p.url, p.url

        @R.case("CON-ROLE-02", "a member sees only teams, projects, playbook and policy")
        def _():
            login("grace"); got = {x: go(x).status for x in ORG + ["export.json", "/platform", "/platform/people"]}
            wrong = {k: v for k, v in got.items() if v != (200 if k in ("teams", "projects", "playbook", "policy") else 403)}
            assert not wrong, wrong; go("members"); assert flat(p.inner_text("body")), "an empty page"
    R.finish()


main()
