// @vitest-environment jsdom
// G8: the first-run choice on Home and Settings > Storage (the Mac's StorageFirstRunView and StorageSettingsPane) over
// livetips_m0.storage_prefs; each move is the project's own check and move (pn_sx3 plan, then start or switch).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

type Args = { module?: string; op: string; slug?: string; args: Record<string, unknown> };
let server: (a: Args) => unknown = () => ({ ok: true });
let sx3: (a: Args) => unknown = () => ({ ok: true });
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_server" ? server(a as Args) : cmd === "pn_sx3" ? sx3(a as Args) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { StorageDefaults, StorageFirstRun, moveOne, resetForTests } from "../src/storageprefs";
import { translator } from "../src/i18n";

const t = translator("en");
const ops = (op: string) => invoke.mock.calls.filter((c) => c[0] === "pn_server").map((c) => c[1] as Args).filter((a) => a.op === op);
const projects = [{ slug: "acme", name: "Acme", mode: "local", m1_allowed: true, org_name: "" },
  { slug: "nw", name: "Northwind", mode: "local", m1_allowed: false, org_name: "Northwind" }];
const status = (o: Record<string, unknown> = {}) => ({ ok: true, default: null, due: true, audience: "existing", suggested: "server_copy",
  offered: ["local", "server_copy"], projects, org_note: true, in_call: false, requests: [], ...o });

beforeEach(() => resetForTests());
afterEach(() => { cleanup(); invoke.mockClear(); server = () => ({ ok: true }); sx3 = () => ({ ok: true }); });

describe("where projects are kept by default", () => {
  it("asks once on Home, preselects the suggestion, offers no server-only mode and moves the projects one by one", async () => {
    server = (a) => a.op === "status" ? status()
      : a.op === "confirm" ? { ok: true, default: "server_copy", saved: true, decision: { default: "server_copy", apply_all: true, moves: ["acme", "nw"], skipped: [], skipped_orgs: [] } }
      : { ok: true };
    sx3 = (a) => a.op === "plan" ? { ok: true, kind: "m1_to_m3", plan: { files: 3 } } : a.slug === "nw" ? { ok: false, answer: { reason: "checksum" } } : { ok: true };
    render(<StorageFirstRun t={t} />);
    await screen.findByText("Where should your projects be kept?");
    expect(ops("reconcile")).toHaveLength(1);                         // the server's modes first, once a run
    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    expect(radios.map((r) => [r.checked, r.disabled])).toEqual([[false, false], [false, true], [true, false]]);
    expect(screen.getByText("Suggested for you")).toBeTruthy();
    expect(screen.getByText(/stay as they are if you choose it/)).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText(/2 projects move to Pacenote server and a copy on this PC\. Nothing moves until you click Move now\./)).toBeTruthy();
    expect(ops("confirm")[0]!.args).toEqual({ mode: "server_copy", apply_all: true });
    expect(invoke.mock.calls.some((c) => c[0] === "pn_sx3")).toBe(false);      // nothing moves before Move now
    fireEvent.click(screen.getByRole("button", { name: "Move now" }));
    const done = await screen.findByTestId("mover-result");
    expect(done.textContent).toContain("Moved: Acme.");
    expect(done.textContent).toContain("Not moved: Northwind.");
    const runs = invoke.mock.calls.filter((c) => c[0] === "pn_sx3").map((c) => c[1] as Args);
    expect(runs.map((r) => [r.op, r.slug])).toEqual([["plan", "acme"], ["start", "acme"], ["plan", "nw"], ["start", "nw"]]);
    expect(runs[1]!.args).toEqual({ to: "server_copy" });
  });

  it("closes with Not now, changes nothing and shows nothing once confirmed or during a call", async () => {
    server = () => status();
    render(<StorageFirstRun t={t} />);
    fireEvent.click(await screen.findByRole("button", { name: "Not now" }));
    expect(screen.queryByTestId("storage-first-run")).toBeNull();
    expect(ops("confirm")).toHaveLength(0);
    for (const o of [{ due: false, default: "local" }, { in_call: true }]) {
      cleanup();
      server = () => status(o);
      render(<StorageFirstRun t={t} />);
      await waitFor(() => expect(ops("status").length).toBeGreaterThan(0));
      expect(screen.queryByTestId("storage-first-run")).toBeNull();
    }
  });

  it("a refused check moves nothing and a switch from the copy uses its plan", async () => {
    sx3 = (a) => a.op === "plan" ? { ok: true, refused: "org_no_local" } : { ok: true };
    expect(await moveOne("nw", "local")).toEqual({ ok: false, why: "org_no_local" });
    sx3 = (a) => a.op === "plan" ? { ok: true, kind: "to_m1", plan: { plan_id: "pl-1", blockers: ["open_file"] } } : { ok: true };
    expect((await moveOne("nw", "local")).ok).toBe(false);
    expect(invoke.mock.calls.filter((c) => c[0] === "pn_sx3").map((c) => (c[1] as Args).op)).toEqual(["plan", "plan"]);
    sx3 = (a) => a.op === "plan" ? { ok: true, kind: "to_m1", plan: { plan_id: "pl-2" } } : { ok: true };
    expect(await moveOne("acme", "local")).toEqual({ ok: true });
    expect(invoke).toHaveBeenLastCalledWith("pn_sx3", { op: "switch", slug: "acme", args: { to: "local", plan_id: "pl-2" } });
  });

  it("PB-455: a move that stopped says which step, never a code, and has Try again", async () => {
    server = (a) => a.op === "status" ? status({ due: false, default: "local", requests: [
      { slug: "nw", name: "Northwind", mode: "server_copy", failure: { step: "upload", reason: "incomplete", kind: "m1_to_m3" } },
      { slug: "acme", name: "Acme", mode: "server" }] }) : { ok: true };
    render(<StorageDefaults t={t} />);
    const nw = await screen.findByTestId("storage-request-nw");
    expect(nw.textContent).toContain("Northwind: the move to Pacenote server and a copy on this PC stopped: some files did not upload: check the connection. "
      + "Nothing was removed from this PC. Then press Try again.");
    expect(nw.textContent).not.toContain("incomplete");
    expect(within(nw).getByRole("button", { name: "Try again" })).toBeTruthy();
    expect(within(screen.getByTestId("storage-request-acme")).getByRole("button", { name: "Review the move" })).toBeTruthy();
    fireEvent.click(within(nw).getByRole("button", { name: "Try again" }));       // the same check as a review: nothing starts by itself
    await waitFor(() => expect(invoke.mock.calls.some((c) => c[0] === "pn_sx3" && (c[1] as Args).op === "plan")).toBe(true));
    expect(invoke.mock.calls.some((c) => c[0] === "pn_sx3" && ["start", "switch"].includes((c[1] as Args).op))).toBe(false);
  });

  it("Settings changes the default, says when it waits for the server, and shows another computer's change", async () => {
    server = (a) => a.op === "status" ? status({ due: false, default: "local", requests: [{ slug: "nw", name: "Northwind", mode: "server_copy" }, { slug: "acme", name: "Acme", mode: "server" }] })
      : a.op === "set_default" ? (a.args.apply_all ? { ok: true, default: "local", saved: true, decision: { default: "local", apply_all: true, moves: [], skipped: ["nw"], skipped_orgs: ["Northwind"] } }
        : { ok: true, default: a.args.mode, saved: false })
      : { ok: true };
    render(<StorageDefaults t={t} />);
    const copy = (await screen.findAllByRole("radio"))[2]!;
    fireEvent.click(copy);
    expect(await screen.findByText("Saved on this PC. Pacenote sends it to the Pacenote server at the next start.")).toBeTruthy();
    expect(ops("set_default")[0]!.args).toEqual({ mode: "server_copy", apply_all: false });
    fireEvent.click(screen.getByRole("button", { name: "Use this for all my projects" }));
    expect(await screen.findByText(/Skipped, because their organization keeps projects on the server: Northwind \(Northwind\)\./)).toBeTruthy();
    // PB-331: Waiting for you, one button per project; the review is the project's own check of the move
    expect(screen.getByText("Waiting for you")).toBeTruthy();
    const nw = screen.getByTestId("storage-request-nw");
    expect(nw.textContent).toContain("Northwind: kept in Pacenote server and a copy on this PC on the server. Nothing moves on this PC until you review it.");
    expect(screen.getByTestId("storage-request-acme").textContent).not.toContain(t("storageWin.m2Later"));
    expect(screen.getByTestId("storage-request-acme").querySelectorAll("button")).toHaveLength(1);   // Review the move
    expect(nw.querySelectorAll("button")).toHaveLength(1);
    fireEvent.click(nw.querySelector("button")!);
    await waitFor(() => expect(invoke.mock.calls.some((c) => c[0] === "pn_sx3" && (c[1] as Args).op === "plan"
      && (c[1] as Args).slug === "nw" && (c[1] as Args).args.to === "server_copy")).toBe(true));
    expect(ops("dismiss")).toEqual([]);
  });
});
