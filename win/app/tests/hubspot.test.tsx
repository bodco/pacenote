// @vitest-environment jsdom
// F4: Settings > HubSpot and the call page's Update HubSpot, with the shell faked.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const calls: { cmd: string; args: { op?: string; extra?: Record<string, unknown>; key?: string } }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: { op?: string }) => {
    calls.push({ cmd, args: args ?? {} });
    const a = answers[args?.op ? `${cmd}:${args.op}` : cmd];
    if (a instanceof Error) throw a.message;
    return a;
  },
}));

import { CallHubSpot, HubSpotCard, hubspotError, type HubSpotView } from "../src/HubSpot";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
const on = { connected: true, portal: "HubSpot 4242 (eu1)", portal_id: "4242", user: "Mike Brown" };
const linked: HubSpotView = { ok: true, linked: true, can_undo: false, log: [],
  link: { portalId: "4242", companyName: "Northwind", dealName: "Orbit renewal", contacts: [{ id: "P1", name: "Emily Clark", email: "emily@northwind.example" }] } };
afterEach(() => { cleanup(); calls.length = 0; });

describe("HubSpot settings", () => {
  it("connects with a pasted key and names a missing scope", async () => {
    answers = { pn_hubspot_status: { connected: false, portal: "", portal_id: "", user: "" },
      pn_hubspot_connect: { ok: false, error: "hubspot", scope: "crm.objects.deals.read" } };
    render(<HubSpotCard c={ctx()} />);
    fireEvent.change(await screen.findByTestId("hubspot-key"), { target: { value: "pat-test" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText(/needs the scope crm.objects.deals.read/)).toBeTruthy();
    expect(calls.find((x) => x.cmd === "pn_hubspot_connect")?.args.key).toBe("pat-test");
  });

  it("shows the portal and asks before Disconnect", async () => {
    answers = { pn_hubspot_status: on, pn_hubspot_disconnect: null };
    render(<HubSpotCard c={ctx()} />);
    expect((await screen.findByTestId("hubspot-connected")).textContent).toContain("HubSpot 4242 (eu1)");
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(calls.some((x) => x.cmd === "pn_hubspot_disconnect")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Disconnect" })[0]!);
    expect(await screen.findByText("HubSpot is disconnected.")).toBeTruthy();
  });

  it("maps errors to plain lines", () => {
    expect(hubspotError({ ok: false, error: "other_portal" }).key).toBe("hubspot.error.other_portal");
    expect(hubspotError(null, "hubspot_bad_date").key).toBe("hubspot.error.bad_date");
    expect(hubspotError(null, "weird").key).toBe("hubspot.error.hubspot");
  });
});

describe("Update HubSpot on the call page", () => {
  it("is hidden while HubSpot is not connected", async () => {
    answers = { pn_hubspot_status: { ...on, connected: false }, "pn_hubspot_call:view": linked };
    const { container } = render(<CallHubSpot c={ctx()} id="c1" />);
    await new Promise((r) => setTimeout(r, 10));
    expect(container.textContent).toBe("");
  });

  it("reviews the rows and sends only the ticked ones, the transcript only when ticked", async () => {
    answers = { pn_hubspot_status: on, "pn_hubspot_call:view": linked,
      "pn_hubspot_call:plan": { ok: true, has_notes: true, rows: [{ id: "note", on: true, detail: "Orbit renewal" },
        { id: "call", on: true, detail: "Orbit renewal" }, { id: "task", on: false, detail: "Mike: send the offer" },
        { id: "transcript", on: false, detail: "" }] },
      "pn_hubspot_call:apply": { ok: true, done: ["note"] } };
    render(<CallHubSpot c={ctx()} id="c1" />);
    expect((await screen.findByTestId("hubspot-link")).textContent).toContain("Orbit renewal · Northwind");
    fireEvent.click(screen.getByRole("button", { name: "Update HubSpot" }));
    const call = await screen.findByLabelText(/The Call/);
    fireEvent.click(call);
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    expect(await screen.findByText("HubSpot is updated (1 items).")).toBeTruthy();
    const a = calls.find((x) => x.args.op === "apply")!;
    expect(a.args.extra).toEqual({ rows: ["note"], transcript: false });
  });

  it("finds a contact when nothing matched and links the call to it", async () => {
    answers = { pn_hubspot_status: on, "pn_hubspot_call:view": { ...linked, linked: false, link: null },
      "pn_hubspot_call:search": { ok: true, contacts: [{ id: "P1", name: "Emily Clark", email: "emily@northwind.example", company: "Northwind" }] },
      "pn_hubspot_call:link": { ok: true } };
    render(<CallHubSpot c={ctx()} id="c1" />);
    fireEvent.change(await screen.findByTestId("hubspot-q"), { target: { value: "Emily" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect((await screen.findByTestId("hubspot-found")).textContent).toContain("Emily Clark, Northwind");
    fireEvent.click(screen.getByRole("button", { name: "Use" }));
    await screen.findByRole("button", { name: "Link to HubSpot" });
    expect(calls.find((x) => x.args.op === "link")?.args.extra).toEqual({ contact: "P1" });
  });
});
