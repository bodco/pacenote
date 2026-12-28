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
import { choices, groups, isMine, kindOf, list, loadFilters, orgRow, saveFilters, sorted, type Filters, type OrgItem,
  type TRow } from "./trackerrows";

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
  const head = f.tab === "decisions" ? ["tracker.h.decision", "tracker.h.date", "tracker.h.status"]
    : f.tab === "risks" ? ["tracker.h.risk", "tracker.h.impact", "tracker.h.status"] : ["tracker.h.task", "tracker.h.owner", "tracker.h.due"];
  const foot = !v?.notionOn ? "tracker.foot.local" : f.tab === "decisions" ? "tracker.foot.dec" : f.tab === "risks" ? "tracker.foot.risk" : "tracker.foot.tasks";

  const facts = (r: TRow) => {
    const third = r.kind === "task" ? (isMine(r.owner, aliases) ? t("series.me") : r.owner) : r.kind === "decision" ? (r.date ?? "").slice(0, 10) : r.impact ?? "";
    const fourth = r.kind === "task" ? (r.due || t("page.tasks.noDate")) : r.org ? t(`orgreg.st.${r.kind}.${r.status}`) : r.status;
    const note = r.org ? r.callTitle : r.crmTask ? t("htask.inHubSpot") : r.local ? t("tracker.kept") : "";
    return { third, fourth, note };
  };

  return (
    <section className="screen tracker" data-testid="tracker">
      <p><button type="button" className="link" onClick={back}>{t("nav.home")}</button></p>
      <header className="row">
        <div>
          <p className="muted" data-testid="tracker-sub">{sub}</p>
          <h1>{t("home.nav.tracker")}</h1>
        </div>
        <button type="button" onClick={() => { askPull(true); void load().then(() => org.reload()); }}>{t("tracker.refresh")}</button>
        {f.tab === "tasks" && <button type="button" className="primary" onClick={() => setNewOpen((x) => !x)}>{t("tracker.newTask")}</button>}
      </header>
      {v && !v.notionOn && <p className="note" data-testid="tracker-local">{t("tracker.localBannerWin")}</p>}
      {/* PB-403: On you moved here from Home (tasks are in Tasks) */}
      <OnYouCard t={t} report={c.report} open={(call) => { if (c.recent.some((r) => r.id === call)) open(call); }} />
      <div role="tablist" className="tabs">
        {(["tasks", "decisions", "risks"] as const).map((k) => (
          <button key={k} role="tab" type="button" aria-selected={f.tab === k} onClick={() => set({ tab: k })}>
            {t(`page.tab.${k}`)} <span className="count">{counts[k]}</span>
          </button>
        ))}
      </div>
      <div className="filters" data-testid="tracker-filters">
        {ch.workspaces.length > 0 && <Select label={t("tracker.f.workspace")} value={f.ws} set={(x) => set({ ws: x })} all={t("tracker.all")}
          options={ch.workspaces.map((w) => [w, w])} />}
        <Select label={t("call.project")} value={f.project} set={(x) => set({ project: x })} all={t("tracker.all")} options={ch.projects.map((p) => [p, p])} />
        <Select label={t("tracker.f.call")} value={f.call} set={(x) => set({ call: x })} all={t("tracker.all")} options={ch.calls.map((x) => [x, x.slice(0, 28)])} />
        {f.tab === "tasks" && <Select label={t("tracker.f.owner")} value={f.owner} set={(x) => set({ owner: x as Filters["owner"] })}
          options={[["me", t("series.me")], ["anyone", t("tracker.anyone")], ["others", t("tracker.others")]]} />}
        <Select label={t("tracker.f.status")} value={f.status} set={(x) => set({ status: x as Filters["status"] })}
          options={[["open", t("tracker.open")], ["done", t("page.tasks.done")], ["all", t("tracker.all")]]} />
        <input type="search" placeholder={t("tracker.find")} aria-label={t("tracker.find")} value={f.find} onChange={(e) => setF({ ...f, find: e.target.value })} />
      </div>
      {newOpen && f.tab === "tasks" && (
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
      {(org.note || line) && <p className="muted">{line || org.note}</p>}
      <table className="tracker-table">
        <thead><tr><th /><th>{t(head[0]!)}</th><th>{t("call.project")}</th><th>{t("tracker.f.call")}</th><th>{t(head[1]!)}</th><th>{t(head[2]!)}</th><th /></tr></thead>
        {gs.filter((g) => g.rows.length > 0).map((g) => (
          <tbody key={g.key} data-testid={`group-${g.key}`}>
            <tr className={`group ${g.kind}`}><th colSpan={7}>{t(g.key)} <span className="count">{g.rows.length}</span></th></tr>
            {sorted(g.rows).map((r) => {
              const x = facts(r);
              return (
                <tr key={r.id} data-testid={`row-${r.id}`} className={r.done ? "done" : ""}>
                  <td>{r.kind === "task" ? <input type="checkbox" checked={r.done} disabled={!!r.org && !r.org.can_edit}
                    aria-label={t("reg.markDoneA11y", { text: r.title })} onChange={(e) => tick(r, e.target.checked)} /> : null}</td>
                  <td>{r.title}{x.note && <div className="muted">{x.note}</div>}</td>
                  <td>{r.project}</td>
                  <td>{r.callFile ? <button type="button" className="link" onClick={() => open(callId(r.callFile))}>{r.callTitle || t("tracker.call")}</button>
                    : r.org ? "" : r.callTitle}</td>
                  <td>{x.third}</td>
                  <td className={g.kind === "danger" && r.kind === "task" ? "late" : ""}>{x.fourth}</td>
                  <td>
                    {r.url && <button type="button" className="link" onClick={() => void optional("pn_task_open", { url: r.url })}>
                      {t(r.crmTask ? "htask.open" : "ntask.openNotion")}</button>}{" "}
                    <button type="button" className="link" onClick={() => copy(r.title)}>{t("reg.copy")}</button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        ))}
      </table>
      {list(all, f, kindOf(f.tab), aliases).length === 0 && <p className="muted">{t("page.tasks.none")}</p>}
      <p className="muted">{t(foot)}</p>
    </section>
  );
}
