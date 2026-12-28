// Parity E4 part 2: the Tracker screen, as the Mac's TrackerScreen (Tracker.swift): Tasks, Decisions and Risks with
// counts, the filters (workspace, project, call, owner, status, find), the groups, a row's tick and its menu, New
// task, and my colleagues' items of organization projects (G4, livetips_m0.org_projects through pn_server). The rows
// come from the core (`pn_tracker`); a tick on a HubSpot task goes to HubSpot, on a register item through
// `pn_task_item` (its linked task too, in the list or not), on a colleague's item to the organization, and a row of the
// Notion copy opens in Notion.
import { useEffect, useMemo, useState } from "react";
import { askPull, usePulled } from "./pulled";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { OnYouCard } from "./onyou";
import { colourVars } from "./palette";
import { useProjectColours } from "./projectcolour";
import { choices, filterName, groups, isMine, kindOf, list, loadFilters, orgRow, saveFilters, sorted, type Filters, type Group,
  type OrgItem, type TRow } from "./trackerrows";

type View = { ok: boolean; items: TRow[]; notionOn: boolean; mirrorAt: number; aliases: string[];
  projects: { slug: string; name: string; workspace: string }[]; error?: string };
type Answer = { ok: boolean; error?: string; offline?: boolean };

const todayDay = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
const callId = (file?: string) => (file ? file.split(/[\\/]/).pop() ?? "" : "");

/** G4: my colleagues' items of every organization-linked project (the Mac's OrgRegisterStore.trackerItems). */
function useOrgRows(c: Ctx, projects: View["projects"]) {
  const [rows, setRows] = useState<TRow[]>([]);
  const [note, setNote] = useState("");
  const step = <R,>(op: string, args: Record<string, unknown>) =>
    optional<R & Answer>("pn_server", { module: "livetips_m0.org_projects", op, args });
  const load = async () => {
    const out: TRow[] = [];
    for (const p of projects) {
      try {
        const s = await step<{ link: { known: boolean } | null }>("section", { slug: p.slug });
        if (!s.available || !s.value.ok || !s.value.link) continue;
        const r = await step<{ items: OrgItem[]; me: string }>("registers", { slug: p.slug });
        if (!r.available) continue;
        if (!r.value.ok) { setNote(c.t(r.value.offline ? "team.err.network" : "orgcard.err.other", { e: r.value.error ?? "" })); continue; }
        out.push(...r.value.items.map((i) => orgRow(i, p.slug, p.name, r.value.me,
          (who, day) => c.t("orgreg.from", { who, day }))));
      } catch (e) {
        setNote(String(e));
      }
    }
    setRows(out);
  };
  useEffect(() => { if (projects.length) void load(); }, [projects.map((p) => p.slug).join(",")]);
  const change = (r: TRow, status: string) => {
    if (!r.org) return Promise.resolve();
    return step<{ outcome: string }>("register_change", { slug: r.org.slug, item: r.org.raw, change: { status } })
      .then(() => load(), (e) => c.report("problem.tasks", e));
  };
  return { rows, note, change, reload: load };
}

function Select({ label, value, set, options, all }: { label: string; value: string; set: (v: string) => void;
  options: [string, string][]; all?: string }) {
  return (
    <label className="filter">
      {label}{" "}
      <select value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
        {all !== undefined && <option value="">{all}</option>}
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
}

export function TrackerScreen({ c, back, open }: { c: Ctx; back: () => void; open: (id: string) => void }) {
  const { t } = c;
  const [v, setV] = useState<View | null>(null);
  const [f, setF] = useState<Filters>(loadFilters);
  const [newOpen, setNewOpen] = useState(false);
  const [text, setText] = useState("");
  const [proj, setProj] = useState("");
  const [line, setLine] = useState("");
  const load = () => optional<View>("pn_tracker").then((r) => { if (r.available && r.value.ok) setV(r.value); },
    (e) => c.report("problem.tasks", e));
  useEffect(() => { void load(); askPull(); }, []);
  usePulled(() => { void load(); });
  const org = useOrgRows(c, v?.projects ?? []);
  const { colours } = useProjectColours(c.report, v?.projects.length ?? 0);
  const set = (p: Partial<Filters>) => setF((x) => { const n = { ...x, ...p }; saveFilters(n); return n; });

  const all = useMemo(() => [...(v?.items ?? []), ...org.rows], [v, org.rows]);
  const aliases = v?.aliases ?? [];
  const ch = choices(all);
  const gs = groups(all, f, aliases, todayDay());
  const counts = { tasks: list(all, f, "task", aliases).length, decisions: list(all, f, "decision", aliases).length,
    risks: list(all, f, "risk", aliases).length };

  const tick = (r: TRow, on: boolean) => {
    setLine("");
    let p: Promise<unknown>;
    if (r.org) p = org.change(r, on ? "done" : "open");
    else if (r.crmTask) {
      p = optional<Answer & { note?: string }>("pn_task_act", { source: "hubspot", op: on ? "tick" : "untick", id: r.crmTask,
        value: on ? null : "NOT_STARTED", portal: null }).then((a) => { if (a.available && !a.value.ok) setLine(t("htask.refused", { reason: a.value.error ?? "" })); });
    } else if (r.item) {
      p = optional<Answer & { note?: string }>("pn_task_item", { id: r.item, op: on ? "done" : "reopen" })
        .then((a) => { if (a.available && a.value.note === "account_changed") setLine(t("htask.accountChanged")); });
    } else {
      if (r.url) void optional("pn_task_open", { url: r.url });
      return;
    }
    p.then(() => load(), (e) => c.report("problem.tasks", e));
  };
  const add = () => {
    if (!text.trim() || !proj) return;
    optional<Answer>("pn_tracker_new", { project: proj, text }).then(() => { setText(""); setNewOpen(false); void load(); },
      (e) => c.report("problem.tasks", e));
  };
  const copy = (s: string) => { void navigator.clipboard?.writeText(s); };
  const sub = !v ? "" : !v.notionOn ? t("tracker.kept")
    : t("tracker.synced", { ago: v.mirrorAt ? new Date(v.mirrorAt * 1000).toLocaleString() : "-" });
  const foot = !v?.notionOn ? "tracker.foot.local" : f.tab === "decisions" ? "tracker.foot.dec" : f.tab === "risks" ? "tracker.foot.risk" : "tracker.foot.tasks";

  const facts = (r: TRow) => {
    const third = r.kind === "task" ? (isMine(r.owner, aliases) ? t("series.me") : r.owner) : r.kind === "decision" ? (r.date ?? "").slice(0, 10) : r.impact ?? "";
    const fourth = r.kind === "task" ? (r.due || t("page.tasks.noDate")) : r.org ? t(`orgreg.st.${r.kind}.${r.status}`) : r.status;
    const note = r.org ? r.callTitle : r.crmTask ? t("htask.inHubSpot") : r.local ? t("tracker.kept") : "";
    return { third, fourth, note };
  };

  // the project's colour of a row: the registry's slug of its name, the colour of the Mac's file (PB-373)
  const slugOf = (name: string) => (v?.projects ?? []).find((p) => p.name === name)?.slug;
  const slotOf = (r: TRow): number | null => {
    const slug = r.org ? r.org.slug : slugOf(r.project);
    return slug ? colours?.colours["project:" + slug] ?? null : null;
  };
  const locale = c.lang === "uk" ? "uk-UA" : "en-US";
  const shortDay = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "short" });
  const weekday = (day: string) => {
    const s = new Date(`${day}T12:00:00`).toLocaleDateString(locale, { weekday: "long" });
    return s.charAt(0).toUpperCase() + s.slice(1);
  };
  /** The one fact on the right: the day a task was done, the day it is due (not under Today), the date of a decision,
   * the impact of a risk. */
  const state = (r: TRow, g: Group) => {
    if (r.kind !== "task") return r.kind === "decision" ? facts(r).fourth : facts(r).third;
    if (r.done) return r.doneDay ? shortDay(r.doneDay) : "";
    if (g.key === "day.tasks.g.today" || !r.due) return "";
    if (g.key === "day.tasks.g.week" && r.dueDay) return weekday(r.dueDay);
    return r.dueDay ? shortDay(r.dueDay) : r.due;
  };
  const total = list(all, f, kindOf(f.tab), aliases).length;
  const filtered = !!(f.ws || f.project || f.call);
  const canAdd = f.tab === "tasks";

  return (
    <section className="screen tracker day-sheet" data-testid="tracker">
      <p><button type="button" className="link" onClick={back}>{t("nav.home")}</button></p>
      <header className="row">
        <div>
          <p className="muted" data-testid="tracker-sub">{sub}</p>
          <h1>{t("home.nav.tracker")}</h1>
        </div>
        <button type="button" title={t("tracker.refresh")} onClick={() => { askPull(true); void load().then(() => org.reload()); }}>{t("tracker.refresh")}</button>
        {canAdd && <button type="button" className="primary" onClick={() => setNewOpen((o) => !o)}>{t("tracker.newTask")}</button>}
      </header>
      {v && !v.notionOn && <p className="note" data-testid="tracker-local">{t("tracker.localBannerWin")}</p>}
      {/* PB-403: On you moved here from Home (tasks are in Tasks) */}
      <OnYouCard t={t} report={c.report} open={(call) => { if (c.recent.some((r) => r.id === call)) open(call); }} />
      <div className="day-bar">
        <div role="tablist" className="tabs day-segments">
          {(["tasks", "decisions", "risks"] as const).map((k) => (
            <button key={k} role="tab" type="button" aria-selected={f.tab === k} onClick={() => set({ tab: k })}>
              {t(`page.tab.${k}`)} <span className="count">{counts[k]}</span>
            </button>
          ))}
        </div>
        <input type="search" className="day-find" placeholder={t("tracker.find")} aria-label={t("tracker.find")} value={f.find} onChange={(e) => setF({ ...f, find: e.target.value })} />
        <details className="day-filter" data-testid="tracker-filters">
          <summary title={t("day.tasks.filter")} aria-label={`${t("day.tasks.filter")}: ${filterName(f, t)}`}>{filterName(f, t)}</summary>
          <div className="filters">
            {ch.workspaces.length > 0 && <Select label={t("tracker.f.workspace")} value={f.ws} set={(w) => set({ ws: w })} all={t("tracker.all")}
              options={ch.workspaces.map((w) => [w, w])} />}
            <Select label={t("call.project")} value={f.project} set={(p) => set({ project: p })} all={t("tracker.all")} options={ch.projects.map((p) => [p, p])} />
            <Select label={t("tracker.f.call")} value={f.call} set={(cl) => set({ call: cl })} all={t("tracker.all")} options={ch.calls.map((cl) => [cl, cl.slice(0, 28)])} />
            {f.tab === "tasks" && <Select label={t("tracker.f.owner")} value={f.owner} set={(o) => set({ owner: o as Filters["owner"] })}
              options={[["me", t("day.tasks.mine")], ["anyone", t("day.tasks.all")], ["others", t("day.tasks.others")]]} />}
            <Select label={t("tracker.f.status")} value={f.status} set={(st) => set({ status: st as Filters["status"] })}
              options={[["open", t("tracker.open")], ["done", t("page.tasks.done")], ["all", t("tracker.all")]]} />
          </div>
        </details>
      </div>
      {newOpen && canAdd && (
        <div className="row" data-testid="tracker-new">
          <input value={text} placeholder={t("page.tasks.addPh")} aria-label={t("page.tasks.addPh")} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") add(); }} />
          <select value={proj} onChange={(e) => setProj(e.target.value)} aria-label={t("call.project")}>
            <option value="">{t("call.chooseProject")}</option>
            {(v?.projects ?? []).map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
          </select>
          <button type="button" className="primary" disabled={!text.trim() || !proj} onClick={add}>{t("page.tasks.add")}</button>
        </div>
      )}
      {filtered && <p><button type="button" className="link" onClick={() => set({ ws: "", project: "", call: "" })}>{t("past.clear")}</button></p>}
      {(org.note || line) && <p className="muted">{line || org.note}</p>}
      {gs.filter((g) => g.rows.length > 0).map((g) => (
        <section key={g.key} className={`day-group ${g.kind}`} data-testid={`group-${g.key}`} aria-labelledby={`h-${g.key}`}>
          <h2 id={`h-${g.key}`}>{t(g.key)} <span className="count">{g.rows.length}</span></h2>
          <ul className="day-rows">
            {sorted(g.rows).map((r) => {
              const fx = facts(r);
              const slot = slotOf(r);
              return (
                <li key={r.id} data-testid={`row-${r.id}`} className={"day-task" + (r.done ? " done" : "")}
                  title={[r.title, r.project, r.callTitle, fx.third, fx.fourth].filter(Boolean).join("\n")}>
                  {r.kind === "task" ? <input type="checkbox" checked={r.done} disabled={!!r.org && !r.org.can_edit}
                    aria-label={t("reg.markDoneA11y", { text: r.title })} onChange={(e) => tick(r, e.target.checked)} /> : <span className="day-tickgap" />}
                  <span className="day-sq" data-proj={slot !== null ? "" : undefined} style={colourVars(slot)} title={r.project} aria-hidden="true" />
                  <span className="day-name">{r.title}{fx.note && <span className="muted"> {fx.note}</span>}</span>
                  <span className="day-source">{r.callFile ? <button type="button" className="link" onClick={() => open(callId(r.callFile))}>{r.callTitle || t("tracker.call")}</button>
                    : r.org ? "" : r.callTitle}</span>
                  {r.kind === "task" && f.owner !== "me" && <span className="day-who">{fx.third}</span>}
                  <span className={"day-state" + (g.kind === "danger" && r.kind === "task" ? " late" : "")}>{state(r, g)}</span>
                  <span className="day-acts">
                    {r.url && <button type="button" className="link" onClick={() => void optional("pn_task_open", { url: r.url })}>
                      {t(r.crmTask ? "htask.open" : "ntask.openNotion")}</button>}{" "}
                    <button type="button" className="link" onClick={() => copy(r.title)}>{t("reg.copy")}</button>
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {total === 0 && (
        <p className="muted">{t(!v?.notionOn && f.tab !== "tasks" ? "tracker.foot.local" : f.find ? "day.tasks.noMatch"
          : f.tab !== "tasks" ? "page.tasks.none" : f.status === "done" ? "day.tasks.noneDone" : f.status === "all" ? "day.tasks.noneAll" : "day.tasks.none")}</p>
      )}
      <p className="muted">{t(foot)}</p>
    </section>
  );
}
