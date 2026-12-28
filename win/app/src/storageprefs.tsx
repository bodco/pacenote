// G8: where projects are kept by default, on Windows (the Mac's StorageFirstRunView, StorageSettingsPane and the
// mode requests of StorageServerSyncService). The first-run card on Home asks once where projects should be kept; the
// Storage card in Settings changes the account default, moves all projects there and shows what another computer
// changed. The core decides (livetips_m0.storage_prefs through pn_server); each move is the same check and move as
// Settings > Projects > Where this project is kept (livetips_m0.sx3_drive through pn_sx3), one project after another.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";
import { pcWords, ProjectStorage, type Mode } from "./storage";

const MOD = "livetips_m0.storage_prefs";
const NAME: Record<Mode, string> = { local: "m1", server: "m2", server_copy: "m3" };
export type Proj = { slug: string; name: string; mode: Mode; m1_allowed: boolean; org_name: string };
export type Status = { ok: boolean; error?: string; signed_in?: boolean; default: Mode | null; due: boolean; audience: string;
  suggested: Mode; offered: Mode[]; projects: Proj[]; org_note: boolean; in_call: boolean; requests: WaitRow[] };
/** PB-331: one row of Waiting for you: a mode the server keeps the project in, or a move that stopped (`failure`: the
 * step code the core kept, never a file or a name). */
export type WaitRow = { slug: string; name: string; mode: Mode; failure?: { step: string; reason: string; kind: string } };
const STEPS = ["upload", "fetch", "verify", "download", "files", "mode", "memory", "offline", "worker", "calls", "folder", "other"];
type Decision = { default: Mode; apply_all: boolean; moves: string[]; skipped: string[]; skipped_orgs: string[] };
type SetAnswer = { ok: boolean; error?: string; default?: Mode; saved?: boolean; decision?: Decision };
type Plan = { files?: number; plan_id?: string; blockers?: string[]; code?: string };
type Sx3 = { ok: boolean; error?: string; kind?: string; refused?: string; plan?: Plan | null; answer?: { reason?: string; code?: string } | null };

function step<R>(op: string, args: Record<string, unknown> = {}): Promise<R> {
  return invoke<R>("pn_server", { module: MOD, op, args });
}

let reconciled = false;
/** Review of 18e09be9 (the Mac's projectCreated): a project the wizard made in a server mode sends its mode now; the
 * core skips it during a call, and offline the next start sends it. */
export function reconcileNow(): Promise<unknown> {
  return step("reconcile").catch(() => undefined);
}
/** Once a run of the app, the server's mode of each known project is read before the status (never during a call). */
async function load(): Promise<Status> {
  if (!reconciled) {
    reconciled = true;
    await step("reconcile").catch(() => undefined);
  }
  return step<Status>("status");
}

export function modeName(t: T, m: Mode): string {
  return pcWords(t)(`storage.${NAME[m]}.name`);
}

/** Move one project to `to`: the check (dry run or switch plan), then the move or the switch. A refusal moves nothing. */
export async function moveOne(slug: string, to: Mode): Promise<{ ok: boolean; why?: string }> {
  const sx3 = <R,>(op: string, args: Record<string, unknown>) => invoke<R>("pn_sx3", { op, slug, args });
  const p = await sx3<Sx3>("plan", { to });
  if (p.refused) return { ok: false, why: p.refused };
  if (!p.ok || !p.plan || !p.kind || (p.plan.blockers ?? []).length > 0) return { ok: false, why: p.plan?.code ?? p.error ?? "refused" };
  const first = p.kind === "m1_to_m2" || p.kind === "m1_to_m3";
  const r = await sx3<Sx3>(first ? "start" : "switch", first ? { to } : { to, plan_id: p.plan.plan_id });
  return r.ok ? { ok: true } : { ok: false, why: r.answer?.reason ?? r.answer?.code ?? r.error ?? "failed" };
}

/** Moves the named projects one after another and says how it went. */
export function Mover({ t, items, to, done }: { t: T; items: { slug: string; name: string }[]; to: Mode; done?: () => void }) {
  const [line, setLine] = useState<string | null>(null);
  const [result, setResult] = useState<{ moved: string[]; failed: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    const moved: string[] = [], failed: string[] = [];
    for (const [i, it] of items.entries()) {
      setLine(t("storagePrefsWin.moving", { name: it.name, i: i + 1, n: items.length }));
      try {
        const r = await moveOne(it.slug, to);
        (r.ok ? moved : failed).push(it.name);
      } catch {
        failed.push(it.name);
      }
    }
    setLine(null);
    setResult({ moved, failed });
    setBusy(false);
    done?.();
  };
  if (result) {
    return (
      <div role="status" data-testid="mover-result">
        {result.moved.length > 0 && <p className="note">{t("storagePrefsWin.moved", { list: result.moved.join(", ") })}</p>}
        {result.failed.length > 0 && <p className="error">{t("storagePrefsWin.notMoved", { list: result.failed.join(", ") })}</p>}
      </div>
    );
  }
  return (
    <p>
      <button className="primary" disabled={busy} onClick={() => { void run(); }}>{t("storagePrefsWin.moveNow")}</button>
      {line && <span role="status"> {line}</span>}
    </p>
  );
}

function Rows({ t, offered, selected, suggested, pick, name }:
  { t: T; offered: Mode[]; selected: Mode; suggested?: Mode; pick: (m: Mode) => void; name: string }) {
  const w = pcWords(t);
  return (
    <>
      {(["local", "server", "server_copy"] as Mode[]).map((m) => (
        <label key={m} className="option" data-testid={`storage-option-${m}`}>
          <input type="radio" name={name} checked={m === selected} disabled={!offered.includes(m)} onChange={() => pick(m)} />
          {" "}<b>{w(`storage.${NAME[m]}.name`)}</b>
          {m === suggested && <span className="note"> {t("storage.firstRun.suggested")}</span>}
          <span className="muted"> {w(`storage.${NAME[m]}.sub`)}</span>
          {!offered.includes(m) && <span className="note"> {t("storageWin.m2Later")}</span>}
        </label>
      ))}
    </>
  );
}

function planLine(t: T, d: Decision, s: Status): string {
  const names = (slugs: string[]) => slugs.map((x) => {
    const p = s.projects.find((q) => q.slug === x);
    return p ? (p.org_name ? `${p.name} (${p.org_name})` : p.name) : x;
  }).join(", ");
  const head = t("storagePrefsWin.allSame.m", { n: d.moves.length, mode: modeName(t, d.default) });
  return d.skipped.length ? `${head} ${t("storagePrefsWin.allSame.skipped", { list: names(d.skipped) })}` : head;
}

/** Home: "Where should your projects be kept?" until the person confirms (Not now brings it back at the next start). */
export function StorageFirstRun({ t }: { t: T }) {
  const [s, setS] = useState<Status | null>(null);
  const [sel, setSel] = useState<Mode | null>(null);
  const [all, setAll] = useState(false);
  const [closed, setClosed] = useState(false);
  const [d, setD] = useState<Decision | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { load().then((a) => { if (a.ok) { setS(a); setSel(a.suggested); } }, () => {}); }, []);
  if (!s || closed || (!s.due && !d) || s.in_call) return null;
  const confirm = () => {
    if (!sel) return;
    setErr(null);
    step<SetAnswer>("confirm", { mode: sel, apply_all: all }).then((a) => {
      if (!a.ok || !a.decision) { setErr(a.error ?? ""); return; }
      if (a.decision.moves.length === 0) setClosed(true);
      else setD(a.decision);
    }, (e) => setErr(String(e)));
  };
  const items = (d?.moves ?? []).map((x) => ({ slug: x, name: s.projects.find((p) => p.slug === x)?.name ?? x }));
  return (
    <section className="card" aria-labelledby="h-storage-first" data-testid="storage-first-run">
      <h2 id="h-storage-first">{t("storage.firstRun.title")}</h2>
      {d ? (
        <>
          <p>{planLine(t, d, s)}</p>
          <Mover t={t} items={items} to={d.default} />
          <p><button onClick={() => setClosed(true)}>{t("common.close")}</button></p>
        </>
      ) : (
        <>
          <p className="muted">{t("storageWin.firstRun.sub")}</p>
          <Rows t={t} offered={s.offered} selected={sel ?? s.suggested} suggested={s.suggested} pick={setSel} name="storage-first" />
          {s.projects.length > 0 && (
            <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> {t("storage.allSame")}</label>
          )}
          {s.org_note && <p className="muted">{t("storageWin.orgNoLocal.firstRun")}</p>}
          <p>
            <button className="primary" onClick={confirm}>{t("common.continue")}</button>{" "}
            <button onClick={() => setClosed(true)}>{t("storagePrefsWin.notNow")}</button>
          </p>
          {err !== null && <p className="error" role="alert">{err}</p>}
        </>
      )}
    </section>
  );
}

/** Settings: the default for new projects, "Use this for all my projects" and what another computer changed. */
export function StorageDefaults({ t }: { t: T }) {
  const [s, setS] = useState<Status | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [d, setD] = useState<Decision | null>(null);
  const [reviewing, setReviewing] = useState<string | null>(null);
  const w = pcWords(t);
  const reload = () => step<Status>("status").then((a) => { if (a.ok) setS(a); }, () => {});
  useEffect(() => { load().then((a) => { if (a.ok) setS(a); }, () => {}); }, []);
  if (!s) return null;
  const choose = (m: Mode, applyAll: boolean) => {
    setNote(null);
    setD(null);
    step<SetAnswer>("set_default", { mode: m, apply_all: applyAll }).then((a) => {
      if (!a.ok) { setNote(a.error ?? ""); return; }
      setNote(a.saved ? t("storagePrefsWin.saved", { mode: modeName(t, m) }) : t("storagePrefsWin.notSaved"));
      if (applyAll && a.decision) {
        if (a.decision.moves.length || a.decision.skipped.length) setD(a.decision);
        else setNote(t("storagePrefsWin.nothing"));
      }
      void reload();
    }, (e) => setNote(String(e)));
  };
  const cur = s.default ?? "local";
  const items = (d?.moves ?? []).map((x) => ({ slug: x, name: s.projects.find((p) => p.slug === x)?.name ?? x }));
  return (
    <section className="card" aria-labelledby="h-storage-defaults" data-testid="storage-defaults">
      <h2 id="h-storage-defaults">{t("storage.pane.title")}</h2>
      <h3>{t("storage.default")}</h3>
      <Rows t={t} offered={s.offered} selected={cur} pick={(m) => choose(m, false)} name="storage-default" />
      <p><button disabled={s.in_call} onClick={() => choose(cur, true)}>{t("storage.allSame")}</button></p>
      {note && <p className="note" role="status">{note}</p>}
      {d && (
        <div className="note">
          <p>{planLine(t, d, s)}</p>
          {items.length > 0 && <Mover t={t} items={items} to={d.default} done={() => { void reload(); }} />}
        </div>
      )}
      {s.requests.length > 0 && <h3>{t("storage.wait.title")}</h3>}
      {s.requests.map((r) => (
        <div key={r.slug} className="note" data-testid={`storage-request-${r.slug}`}>
          <p>{r.failure
            ? `${w("storage.failed.line", { project: r.name, mode: modeName(t, r.mode), step: w(`storage.failed.step.${STEPS.includes(r.failure.step) ? r.failure.step : "other"}`) })} ${w("storage.failed.then")}`
            : w("storage.wait.line", { project: r.name, mode: modeName(t, r.mode) })}</p>
          {reviewing === r.slug ? <ProjectStorage t={t} slug={r.slug} mode={s.projects.find((p) => p.slug === r.slug)?.mode ?? "local"}
                review={r.mode} inCall={s.in_call} onChanged={() => { void reload(); }} />
            : <p><button className="primary" disabled={s.in_call} onClick={() => setReviewing(r.slug)}>{t(r.failure ? "storage.failed.retry" : "storage.wait.review")}</button></p>}
        </div>
      ))}
    </section>
  );
}

/** For tests: a fresh run of the app reads the server's modes again. */
export function resetForTests(): void {
  reconciled = false;
}
