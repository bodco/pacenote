// Parity E4: the PM's Notion and HubSpot tasks in Home's On you and their Settings rows, as on the Mac (NotionTasks,
// HubSpotTasks, OnYouView). A tick writes at once with Undo for 8 s; Remove moves a Notion page to the trash at once
// (Undo takes it out again) and deletes a HubSpot task only after the 8 s Undo. A task Pacenote did not make asks
// once before Remove. Every read and write is the core's (`pn_tasks`, `pn_task_act`, livetips_m0.task_sources).
import { useEffect, useRef, useState } from "react";
import type { Ctx } from "./ctx";
import type { T } from "./i18n";
import { optional } from "./optional";
import { usePageTimer } from "./pagetimer";
import { allow, rights } from "./gate";
import { ago, errorLine, late, note, rows, second, writeAllowed, type ActAnswer, type Note, type Row, type Source,
  type TasksView } from "./taskrows";
import { HubSpotTasksMore, NotionTasksMore } from "./taskflow";
import { hiddenIds, hideHere } from "./trackerrows";

const UNDO_MS = 8000;
const SYNC_MS = 5 * 60 * 1000;
const today = () => new Date().toISOString().slice(0, 10);

type Toast = Note & { undo?: () => void };

/** The tasks of On you: read from the caches at once, then from Notion and HubSpot, every 5 minutes while Home is open. */
export function useTasks(report: (what: string, e: unknown) => void) {
  const [v, setV] = useState<TasksView | null>(null);
  const take = (r: { available: boolean; value?: TasksView }) => { if (r.available && r.value?.ok) setV(r.value); };
  const load = (op: "view" | "sync", source = "both") =>
    optional<TasksView>("pn_tasks", { op, source }).then(take, (e) => report("problem.tasks", e));
  useEffect(() => { load("view").then(() => load("sync")); }, []);
  usePageTimer(() => { load("sync"); }, SYNC_MS);
  return { v, setV, load };
}

function TaskRow({ t, r, busy, tick, remove, open, hide }: { t: T; r: Row; busy: boolean; tick: (r: Row) => void;
  remove: (r: Row) => void; open: (url: string) => void; hide: (r: Row) => void }) {
  const [ask, setAsk] = useState(false);
  const badge = r.source === "notion" ? t("ntask.badgeNotion") : t("htask.badge");
  return (
    <li className="reg task" data-testid={`task-${r.source}-${r.id}`}>
      <label className="check">
        <input type="checkbox" checked={false} disabled={busy} aria-label={t("reg.markDoneA11y", { text: r.title })}
          onChange={() => tick(r)} />{" "}
        <span className="badge">{badge}</span> {r.title}
      </label>{" "}
      <span className="muted">{second(t, r).join(" · ")}</span>{" "}
      {r.due && <span className={late(r.due, today()) ? "late" : "muted"}>{t("reg.due", { due: r.due })}</span>}{" "}
      {r.url && <button type="button" className="link" onClick={() => open(r.url)}>
        {r.source === "notion" ? t("ntask.openNotion") : t("htask.open")}</button>}{" "}
      {ask ? (
        <span role="alertdialog" aria-label={t("ntask.remove")}>
          {r.source === "notion" ? t("ntask.trashQ", { title: r.title }) : t("htask.deleteQ", { title: r.title })}{" "}
          <button type="button" onClick={() => { setAsk(false); remove(r); }}>
            {r.source === "notion" ? t("ntask.moveToTrash") : t("htask.delete")}</button>
          <button type="button" onClick={() => setAsk(false)}>{t("common.cancel")}</button>
        </span>
      ) : (
        <button type="button" className="link" title={r.source === "notion" ? t("ntask.removeHelp") : undefined}
          onClick={() => (r.linked ? remove(r) : setAsk(true))}>{t("ntask.remove")}</button>
      )}{" "}
      <button type="button" className="link" onClick={() => hide(r)}>{t("ntask.hideHere")}</button>
    </li>
  );
}

/** On you's task rows; `hide` gets the register items shown as tasks. */
export function TaskRows({ t, report, onShown, onView }: { t: T; report: (what: string, e: unknown) => void;
  onShown?: (ids: Set<string>) => void; onView?: (v: TasksView | null) => void }) {
  const { v, load } = useTasks(report);
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const [gone, setGone] = useState<Set<string>>(new Set());
  const [hidden, setHidden] = useState<Set<string>>(hiddenIds);   // Hide here: the Mac's onYouHidden holds task ids too
  const timer = useRef<number | null>(null);
  const del = useRef<Map<string, number>>(new Map());
  const kept = rows(v).filter((r) => !gone.has(`${r.source}:${r.id}`));
  const list = kept.filter((r) => !hidden.has(r.id));
  // a linked commitment stays out while its task is in the list, hidden here or not (OnYouView.onYouRows)
  useEffect(() => { onShown?.(new Set(kept.filter((r) => r.linked).map((r) => r.linked!.id))); }, [v, gone]);
  useEffect(() => { onView?.(v); }, [v]);
  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current); }, []);

  const show = (n: Toast | null) => {
    if (timer.current) window.clearTimeout(timer.current);
    setToast(n);
    if (n) timer.current = window.setTimeout(() => setToast(null), UNDO_MS);
  };
  const act = (r: Row, op: string, value?: string, portal?: string) =>
    optional<ActAnswer>("pn_task_act", { source: r.source, op, id: r.id, value: value ?? null, portal: portal ?? null })
      .then((x) => (x.available ? x.value : null));
  const hide = (r: Row, on: boolean) => setGone((g) => { const n = new Set(g); const k = `${r.source}:${r.id}`; if (on) n.add(k); else n.delete(k); return n; });

  // G3: a plan without writing to Notion shows why and writes nothing (allow draws the closed-feature panel)
  const tick = (r: Row) => {
    rights().then((g) => {
      if (writeAllowed(r.source, "tick", g)) tickNow(r);
      else allow("notion", "write").catch(() => {});
    }, () => tickNow(r));
  };
  const tickNow = (r: Row) => {
    setBusy(r.id);
    hide(r, true);
    act(r, "tick").then((a) => {
      setBusy(null);
      if (!a) return;
      if (!a.ok) hide(r, false);
      const n = note(t, r.source, "tick", r.title, a);
      const u = a.undo;
      show(n && { ...n, undo: a.ok && u ? () => { show(null); act(r, "untick", u.value, u.portal).then(() => { hide(r, false); load("view"); }); } : undefined });
      load("view");
    }, (e) => { setBusy(null); hide(r, false); report("problem.tasks", e); });
  };

  const remove = (r: Row) => {
    hide(r, true);
    if (r.source === "notion") {
      act(r, "remove").then((a) => {
        if (!a) return;
        const n = note(t, "notion", "remove", r.title, a);
        show(n && { ...n, undo: a.ok ? () => { show(null); act(r, "restore").then(() => { hide(r, false); load("view"); }); } : undefined });
        load("view");
      }, (e) => { hide(r, false); report("problem.tasks", e); });
      return;
    }
    // HubSpot: deleted after the 8 s Undo, so Undo writes nothing to HubSpot
    const id = window.setTimeout(() => {
      del.current.delete(r.id);
      act(r, "remove").then((a) => {
        if (a && !a.ok) { hide(r, false); show(note(t, "hubspot", "remove", r.title, a)); }
        load("view");
      }, (e) => { hide(r, false); report("problem.tasks", e); });
    }, UNDO_MS);
    del.current.set(r.id, id);
    show({ text: t("htask.removed"), undo: () => { window.clearTimeout(id); del.current.delete(r.id); hide(r, false); show(null); } });
  };

  const open = (url: string) => { optional("pn_task_open", { url }).catch((e) => report("problem.tasks", e)); };
  const errs = v ? [errorLine(t, "notion", v.notion.ready ? v.notion.error : ""), errorLine(t, "hubspot", v.hubspot.enabled ? v.hubspot.error : "")] : [];

  if (!v || (!v.notion.ready && !v.hubspot.enabled)) return null;
  return (
    <div data-testid="task-rows">
      {list.length > 0 && <ul className="plain">{list.map((r) => <TaskRow key={`${r.source}:${r.id}`} t={t} r={r} busy={busy === r.id}
        tick={tick} remove={remove} open={open} hide={(x) => setHidden(hideHere(x.id))} />)}</ul>}
      {errs.filter(Boolean).map((e) => <p key={e!} className="muted">{e}</p>)}
      {v.hubspot.note === "account_changed" && <p className="muted">{t("htask.accountChanged")}</p>}
      {v.hubspot.refused.length > 0 && <p className="muted">{t("htask.replayRefused", { n: v.hubspot.refused.length, reason: v.hubspot.refused[0]!.reason })}</p>}
      {toast && (
        <p className={toast.error ? "note error" : "note"} role="status" aria-live="polite">
          {toast.text}{" "}
          {toast.undo && <button type="button" onClick={toast.undo}>{t("ntask.undo")}</button>}
          {toast.open && <button type="button" onClick={() => open(toast.open!)}>{t("ntask.open")}</button>}
        </p>
      )}
    </div>
  );
}

function Status({ t, n, synced, refresh }: { t: T; n: number; synced: number; refresh: () => void }) {
  return (
    <p className="muted" data-testid="tasks-status">
      {t("htask.status", { n, ago: ago(t, synced, Date.now()) })}{" "}
      <button type="button" className="link" onClick={refresh}>{t("ntset.refresh")}</button>
    </p>
  );
}

const PERIODS = ["all", "1", "7", "14", "30"];

/** Settings > Notion > My tasks in On you: on, the tasks database (the Mac's defaults are taken from its properties), the period. */
export function NotionTasksRow({ c, connected }: { c: Ctx; connected: boolean }) {
  const { t } = c;
  const { v, setV, load } = useTasks(c.report);
  const [dbs, setDbs] = useState<{ id: string; title: string }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [period, setPeriod] = useState("all");
  const setup = (patch: Record<string, unknown>) => {
    setBusy(true);
    return optional<TasksView & { error?: string }>("pn_tasks_setup", { source: "notion", patch }).then((r) => {
      setBusy(false);
      if (r.available && r.value.ok) { setV(r.value); load("sync", "notion"); }
      else if (r.available) c.report("problem.tasks", r.value.error);
    }, (e) => { setBusy(false); c.report("problem.tasks", e); });
  };
  if (!connected) return null;
  const n = v?.notion;
  const pick = () => optional<{ id: string; title: string }[]>("pn_notion_databases").then((r) => r.available && setDbs(r.value), (e) => c.report("problem.notion", e));
  const cond = n?.conditions[0];
  return (
    <div className="sub" data-testid="notion-tasks">
      <h3>{t("ntset.header")}</h3>
      <label className="check">
        <input type="checkbox" checked={!!n?.enabled} disabled={busy} onChange={(e) => setup({ enabled: e.target.checked })} />
        {t("ntset.enable")}
      </label>
      {n?.enabled && (
        <>
          <p>
            {t("ntset.database")}: <strong>{n.database || t("ntset.none")}</strong>{" "}
            <button type="button" onClick={pick} disabled={busy}>{t("ntset.choose")}</button>
          </p>
          {dbs && (
            <select aria-label={t("ntset.database")} defaultValue="" data-testid="tasks-dbs"
              onChange={(e) => { const d = dbs.find((x) => x.id === e.target.value); if (d) { setDbs(null); setup({ database: d.id, databaseName: d.title }); } }}>
              <option value="">-</option>
              {dbs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
            </select>
          )}
          {n.ready && (
            <ul className="plain muted" data-testid="tasks-summary">
              {cond && <li>{t("ntset.showOnlyWhen")}: {cond.property} = {cond.values.join(", ")}</li>}
              {n.tickProperty && <li>{t("ntset.tickSets")}: {n.tickProperty} = {n.tickValue}</li>}
              {n.dueProperty && <li>{t("ntset.due")}: {n.dueProperty}</li>}
              <li>{t("ntset.projectBy")}: {n.projectProperty || t("ntset.notMapped")}{n.projectProperty ? ` (${t("tasks.mapped", { n: n.mapped })})` : ""}</li>
            </ul>
          )}
          {n.ready && (
            <label>
              {t("ntset.period")}{" "}
              <select value={period} onChange={(e) => { setPeriod(e.target.value); setup({ periodDays: e.target.value }); }}>
                {PERIODS.map((p) => <option key={p} value={p}>{t(`ntset.period.${p}`)}</option>)}
              </select>
            </label>
          )}
          {n.ready && <Status t={t} n={n.tasks.length} synced={n.synced} refresh={() => load("sync", "notion")} />}
          {n.ready && errorLine(t, "notion", n.error) && <p className="muted">{errorLine(t, "notion", n.error)}</p>}
          {n.settings && <NotionTasksMore c={c} s={n.settings} setup={(p) => { void setup(p); }} />}
          {!n.ready && <p className="muted">{t("ntset.missing", { what: t("ntset.missing.database") })}</p>}
          <p className="muted">{t("tasks.macOnly")}</p>
        </>
      )}
    </div>
  );
}

/** Settings > HubSpot > Tasks: on, whose tasks (mine or anyone's), and the Mac's queue, type, priority, due days, the
 * automatic add and the destination (HubSpotTasksMore). */
export function HubSpotTasksRow({ c, connected }: { c: Ctx; connected: boolean }) {
  const { t } = c;
  const { v, setV, load } = useTasks(c.report);
  const [busy, setBusy] = useState(false);
  const setup = (patch: Record<string, unknown>) => {
    setBusy(true);
    optional<TasksView>("pn_tasks_setup", { source: "hubspot", patch }).then((r) => {
      setBusy(false);
      if (r.available && r.value.ok) { setV(r.value); load("sync", "hubspot"); }
    }, (e) => { setBusy(false); c.report("problem.tasks", e); });
  };
  if (!connected) return null;
  const h = v?.hubspot;
  return (
    <div className="sub" data-testid="hubspot-tasks">
      <h3>{t("htask.title")}</h3>
      <label className="check">
        <input type="checkbox" checked={!!h?.enabled} disabled={busy} onChange={(e) => setup({ enabled: e.target.checked })} />
        {t("tasks.hubspot.enable")}
      </label>
      {h?.enabled && (
        <>
          <label>
            {t("htask.whose")}{" "}
            <select value={h.whose === "anyone" ? "anyone" : "me"} disabled={busy} onChange={(e) => setup({ whose: e.target.value })}>
              <option value="me">{t("tasks.whose.me")}</option>
              <option value="anyone">{t("htask.whose.anyone")}</option>
            </select>
          </label>
          {h.settings && <HubSpotTasksMore c={c} s={h.settings} notionReady={!!v?.notion.ready} setup={setup} />}
          <Status t={t} n={h.tasks.length} synced={h.synced} refresh={() => load("sync", "hubspot")} />
          {errorLine(t, "hubspot", h.error) && <p className="muted">{errorLine(t, "hubspot", h.error)}</p>}
          <p className="muted">{t("htask.footer")}</p>
        </>
      )}
    </div>
  );
}

export type { Source };
