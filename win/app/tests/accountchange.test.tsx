// @vitest-environment jsdom
// The cards on the same page as the Pacenote account follow a sign-in and a sign-out made there, without reopening
// Settings (found in the owner's sign-in session on 23 December 2026: Notion kept saying "sign in first").
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const me = { email: "mike@example.com", name: "Mike", orgs: [] };
const rights = { basis: "live", stale_days: 0, org: "o", plan: "Team", trial_days_left: null, levels: {}, locked: [], quotas_exhausted: [],
  all_plans_free: true, analytics_orgs: ["Northwind"] };
let signed = false;
const server = (module: string, op: string): unknown => {
  if (!signed) return { ok: false, signed_in: false };
  if (module.endsWith("company_sync")) return { ok: true, in_call: false, orgs: [] };
  if (module.endsWith("calendar_share")) return { ok: true, team: { on: false, ticked: [] }, phone: { on: false, ticked: [] }, calendars: [] };
  if (op === "views") return { ok: true, views: [{ call_id: "c1", title: "Pricing", viewer: "Emily", at: null, reason_key: null }] };
  if (op === "section") return { ok: true, has_orgs: true, orgs: [], linkable: [], target: null, link: null, private: false };
  return { ok: true };
};
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, a?: Record<string, unknown>) => {
    if (cmd === "pn_account") {
      const op = (a!.req as { op: string }).op;
      if (op === "login") signed = true;
      if (op === "logout") { signed = false; return { ok: true, signed_in: false, ended: true }; }
      return signed ? { ok: true, signed_in: true, account: me, rights } : { ok: true, signed_in: false };
    }
    if (cmd === "pn_notion_status") return { server: true, signed_in: signed, source: "none", choice: { workspace: "", meetings_db: "", meetings_name: "", after_call: true } };
    if (cmd === "pn_analytics") return { ok: true, on: true, batches: 0 };
    if (cmd === "pn_server") return server(a!.module as string, a!.op as string);
    throw `Command ${cmd} not found`;
  },
}));

import { AccountCard } from "../src/accountview";
import { NotionCard } from "../src/Notion";
import { PlaybookCard } from "../src/orgctx";
import { ProjectOrgSection } from "../src/orgs";
import { TeamCalendarSettings } from "../src/teamcal";
import { ViewsCard } from "../src/team";
import { PrivacyCard } from "../src/w15settings";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const c = { t, lang: "en", report: vi.fn() } as unknown as Ctx;
const signIn = async () => {
  fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "mike@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse battery" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await screen.findByText("Signed in as Mike (mike@example.com).");
};
const signOut = async () => {
  fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
  await screen.findByLabelText("Email");
};
const connect = () => screen.getByRole("button", { name: "Connect with Notion" }) as HTMLButtonElement;

beforeEach(() => { signed = false; });
afterEach(cleanup);

describe("a sign-in on the Settings page", () => {
  it("opens Connect with Notion at once, and a sign-out closes it again", async () => {
    render(<><AccountCard t={t} lang="en" /><NotionCard c={c} /></>);
    await waitFor(() => expect(connect().disabled).toBe(true));
    await signIn();
    await waitFor(() => expect(connect().disabled).toBe(false));
    expect(screen.queryByText(/Sign in with your Pacenote account first/)).toBeNull();
    await signOut();
    await waitFor(() => expect(connect().disabled).toBe(true));
  });

  it("shows the Company playbook, and a sign-out hides it", async () => {
    render(<><AccountCard t={t} lang="en" /><PlaybookCard t={t} lang="en" /></>);
    await signIn();
    expect(await screen.findByTestId("playbook")).toBeTruthy();
    await signOut();
    await waitFor(() => expect(screen.queryByTestId("playbook")).toBeNull());
  });

  it("shows the Team and Phone calendars, and a sign-out hides them", async () => {
    render(<><AccountCard t={t} lang="en" /><TeamCalendarSettings t={t} accounts={[]} /></>);
    await signIn();
    expect(await screen.findByTestId("teamcal-settings")).toBeTruthy();
    expect(screen.getByTestId("phonecal-settings")).toBeTruthy();
    await signOut();
    await waitFor(() => expect(screen.queryByTestId("teamcal-settings")).toBeNull());
  });

  it("names the organization whose policy shares usage", async () => {
    render(<><AccountCard t={t} lang="en" /><PrivacyCard t={t} /></>);
    await signIn();
    expect((await screen.findByTestId("telemetry-org")).textContent).toContain("Northwind");
    await signOut();
    await waitFor(() => expect(screen.queryByTestId("telemetry-org")).toBeNull());
  });

  it("brings back Who viewed my calls, and a sign-out clears the names", async () => {
    render(<><AccountCard t={t} lang="en" /><ViewsCard t={t} lang="en" /></>);
    const show = t("views.show");
    fireEvent.click(await screen.findByRole("button", { name: show }));
    await waitFor(() => expect(screen.queryByText(t("views.head"))).toBeNull());
    await signIn();
    fireEvent.click(await screen.findByRole("button", { name: show }));
    expect(await screen.findByText(/Emily/)).toBeTruthy();
    await signOut();
    await waitFor(() => expect(screen.queryByText(/Emily/)).toBeNull());
  });

  it("loads a project's organization part that was open while signed out", async () => {
    render(<><AccountCard t={t} lang="en" /><ProjectOrgSection t={t} slug="nw" projectName="Northwind" /></>);
    await signIn();
    expect(await screen.findByTestId("org-nw")).toBeTruthy();
  });
});
