// Parity E4 part 2: the rest of the Mac's task settings and flows on Windows. Settings > Notion > Tasks (who "On me"
// means, Show only when, the tick, the due date, the project values, the automatic add after a call:
// NotionTasksSettings.swift, NotionTargets.swift), Settings > HubSpot > Tasks (queue, type, priority, due days, the
// automatic add and where new tasks go: HubSpotTasksSettings.swift), the after-call toast with Undo (NotionTasks and
// CRMTaskFlow afterCall) and Add to Notion or HubSpot tasks. Both automatic adds are off until the PM turns them on.
import { useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import type { T } from "./i18n";
import { optional } from "./optional";
import type { Condition, TasksView } from "./taskrows";

type NChoices = { ok: boolean; properties: { name: string; type: string }[]; options: Record<string, string[]>;
  complete: Record<string, string[]>; related: Record<string, { value: string; name: string }[]>; users: { id: string; name: string }[];
  projects: { key: string; name: string; workspace?: boolean }[]; error?: string };
type HChoices = { ok: boolean; queues: { value: string; label: string }[]; types: { value: string; label: string }[];
  priorities: { value: string; label: string }[]; error?: string };
export type NSettings = { personProperty: string; personId: string; personName: string; conditions: Condition[]; tickProperty: string;
  tickType: string; tickValue: string; dueProperty: string; projectProperty: string; projectType: string; projectMap: Record<string, string[]>;
  autoAdd: boolean };
export type HSettings = { queueId: string; queueName: string; type: string; priority: string; dueDays: number; autoAdd: boolean;
  destination: string };

const TYPES = ["TODO", "CALL", "EMAIL"];
const PRIOS = ["NONE", "LOW", "MEDIUM", "HIGH"];
const DUE_DAYS = [0, 1, 3, 7];

function PropPicker({ t, label, value, props, types, set }: { t: T; label: string; value: string;
  props: NChoices["properties"]; types: string[]; set: (name: string, type: string) => void }) {
  return (
    <label>
      {label}{" "}
      <select value={value} aria-label={label} onChange={(e) => set(e.target.value, props.find((p) => p.name === e.target.value)?.type ?? "")}>
        <option value="">{t("ntset.pickProperty")}</option>
        {props.filter((p) => types.includes(p.type)).map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
      </select>
    </label>
  );
}

/** The values a property offers: option names, or the related pages (id and title). */
function valueChoices(ch: NChoices, prop: string): { value: string; name: string }[] {
  return ch.related[prop] ?? (ch.options[prop] ?? []).map((o) => ({ value: o, name: o }));
}

/** Settings > Notion > Tasks, the Mac's pickers: the person, Show only when, the tick, the due date, the projects. */
export function NotionTasksMore({ c, s, setup }: { c: Ctx; s: NSettings; setup: (patch: Record<string, unknown>) => void }) {
  const { t } = c;
  const [ch, setCh] = useState<NChoices | null>(null);
  useEffect(() => {
    optional<NChoices>("pn_task_choices", { source: "notion" }).then((r) => { if (r.available && r.value.ok) setCh(r.value); },
      (e) => c.report("problem.tasks", e));
  }, []);
  if (!ch) return null;
  const conds = s.conditions;
  const setCond = (i: number, p: Partial<Condition> | null) => {
    const n = conds.map((x) => ({ ...x }));
    if (p === null) n.splice(i, 1); else n[i] = { ...n[i]!, ...p };
    setup({ conditions: n });
  };
  const map = s.projectMap;
  const toggleValue = (key: string, value: string, on: boolean) => {
    const cur = new Set(map[key] ?? []);
    if (on) cur.add(value); else cur.delete(value);
    const n: Record<string, string[]> = { ...map, [key]: [...cur] };
    if (!cur.size) delete n[key];
    setup({ projectMap: n });
  };
  const pvals = valueChoices(ch, s.projectProperty);
  return (
    <div data-testid="notion-tasks-more">
      <fieldset>
        <legend title={t("ntset.onMeMeans.i")}>{t("ntset.onMeMeans")}</legend>
        <PropPicker t={t} label={t("ntset.projectProp")} value={s.personProperty} props={ch.properties} types={["people"]}
          set={(n) => setup({ personProperty: n })} />{" "}
        <select aria-label={t("ntset.onMeMeans")} value={s.personId}
          onChange={(e) => setup({ personId: e.target.value, personName: ch.users.find((u) => u.id === e.target.value)?.name ?? "" })}>
          <option value="">{t("ntset.anyone")}</option>
          {ch.users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
      </fieldset>
      <fieldset data-testid="tasks-conditions">
        <legend title={t("ntset.showOnlyWhen.i")}>{t("ntset.showOnlyWhen")}</legend>
        {conds.map((cd, i) => (
          <div key={i} className="row">
            {i > 0 && <span>{t("ntset.and")} </span>}
            <PropPicker t={t} label={t("ntset.showOnlyWhen")} value={cd.property} props={ch.properties} types={["status", "select", "multi_select", "checkbox"]}
              set={(n, ty) => setCond(i, { property: n, type: ty, values: [] })} />{" "}
            {(ch.options[cd.property] ?? []).map((o) => (
              <label key={o} className="check">
                <input type="checkbox" checked={cd.values.includes(o)}
                  onChange={(e) => setCond(i, { values: e.target.checked ? [...cd.values, o] : cd.values.filter((x) => x !== o) })} />{o}
              </label>
            ))}
            <button type="button" className="link" aria-label={t("ntset.removeCondition")} onClick={() => setCond(i, null)}>×</button>
          </div>
        ))}
        <button type="button" className="link" onClick={() => setup({ conditions: [...conds, { property: "", type: "", values: [] }] })}>{t("ntset.addCondition")}</button>
      </fieldset>
      <fieldset>
        <legend title={t("ntset.tickSets.i")}>{t("ntset.tickSets")}</legend>
        <PropPicker t={t} label={t("ntset.tickSets")} value={s.tickProperty} props={ch.properties} types={["status", "select", "checkbox"]}
          set={(n, ty) => setup({ tickProperty: n, tickType: ty, tickValue: ty === "checkbox" ? "true" : (ch.complete[n] ?? [])[0] ?? "" })} />{" "}
        {s.tickType !== "checkbox" && (
          <select aria-label={t("ntset.tickSets")} value={s.tickValue} onChange={(e) => setup({ tickValue: e.target.value })}>
            {(ch.options[s.tickProperty] ?? []).map((o) => <option key={o} value={o}>{o}</option>)}
          </select>
        )}
      </fieldset>
      <PropPicker t={t} label={t("ntset.due")} value={s.dueProperty} props={ch.properties} types={["date"]} set={(n) => setup({ dueProperty: n })} />
      <fieldset data-testid="tasks-projects">
        <legend title={t("ntset.projectBy.i")}>{t("ntset.projectsHeader")}</legend>
        <PropPicker t={t} label={t("ntset.projectBy")} value={s.projectProperty} props={ch.properties} types={["relation", "select", "multi_select"]}
          set={(n, ty) => setup({ projectProperty: n, projectType: ty })} />
        {s.projectProperty && ch.projects.map((p) => (
          <details key={p.key}>
            <summary>{p.name}{p.workspace ? ` ${t("ntset.workspaceMark")}` : ""}: {(map[p.key] ?? []).length
              ? (map[p.key] ?? []).map((v) => pvals.find((x) => x.value === v)?.name ?? v).join(", ") : t("ntset.notMapped")}</summary>
            {pvals.map((o) => (
              <label key={o.value} className="check">
                <input type="checkbox" checked={(map[p.key] ?? []).includes(o.value)} onChange={(e) => toggleValue(p.key, o.value, e.target.checked)} />{o.name}
              </label>
            ))}
          </details>
        ))}
        <p className="muted">{t("ntset.projectsFooter")}</p>
      </fieldset>
      <label className="check" title={t("ntset.autoAddRow.tasks.i")}>
        <input type="checkbox" checked={s.autoAdd} onChange={(e) => setup({ autoAdd: e.target.checked })} data-testid="notion-auto-add" />
        {t("ntset.autoAddRow")}
      </label>
    </div>
  );
}

/** Settings > HubSpot > Tasks, the Mac's pickers: queue, type, priority, due days, the automatic add, the destination. */
export function HubSpotTasksMore({ c, s, notionReady, setup }: { c: Ctx; s: HSettings; notionReady: boolean;
  setup: (patch: Record<string, unknown>) => void }) {
  const { t } = c;
  const [ch, setCh] = useState<HChoices | null>(null);
  useEffect(() => {
    optional<HChoices>("pn_task_choices", { source: "hubspot" }).then((r) => { if (r.available && r.value.ok) setCh(r.value); },
      (e) => c.report("problem.tasks", e));
  }, []);
  const types = ch?.types.length ? ch.types : TYPES.map((v) => ({ value: v, label: t(`htask.type.${v}`) }));
  const prios = ch?.priorities.length ? ch.priorities : PRIOS.map((v) => ({ value: v, label: t(`htask.prio.${v}`) }));
  const queues = [...(ch?.queues ?? [])];
  if (s.queueId && !queues.some((q) => q.value === s.queueId)) queues.push({ value: s.queueId, label: s.queueName || s.queueId });
  return (
    <div data-testid="hubspot-tasks-more">
      <label title={t("htask.queueHelp")}>
        {t("htask.queue")}{" "}
        <select value={s.queueId} onChange={(e) => setup({ queueId: e.target.value, queueName: queues.find((q) => q.value === e.target.value)?.label ?? "" })}>
          <option value="">{t("htask.queue.any")}</option>
          {queues.map((q) => <option key={q.value} value={q.value}>{q.label}</option>)}
        </select>
      </label>{" "}
      <label>{t("htask.type")}{" "}
        <select value={s.type} onChange={(e) => setup({ type: e.target.value })}>{types.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
      </label>{" "}
      <label>{t("htask.priority")}{" "}
        <select value={s.priority} onChange={(e) => setup({ priority: e.target.value })}>{prios.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select>
      </label>{" "}
      <label>{t("htask.due")}{" "}
        <select value={String(s.dueDays)} onChange={(e) => setup({ dueDays: Number(e.target.value) })}>
          {DUE_DAYS.map((d) => <option key={d} value={d}>{t(`htask.due.${d}`)}</option>)}
        </select>
      </label>
      <label className="check" title={t("htask.autoAddHelp")}>
        <input type="checkbox" checked={s.autoAdd} onChange={(e) => setup({ autoAdd: e.target.checked })} data-testid="hubspot-auto-add" />
        {t("htask.autoAdd")}
      </label>
      {notionReady && (
        <label title={t("htask.destinationHelp")}>
          {t("htask.destination")}{" "}
          <select value={s.destination} onChange={(e) => setup({ destination: e.target.value })} data-testid="tasks-destination">
            <option value="notion">{t("htask.dest.notion")}</option>
            <option value="hubspot">{t("htask.dest.hubspot")}</option>
          </select>
        </label>
      )}
    </div>
  );
}

type Added = { file: string; result: { notion: string[]; hubspot: string[]; relink: boolean; mapNotice: string; portal?: string } };

/** The toast after a call's automatic add: "N commitments added to Notion" (or HubSpot tasks) with Undo, the relink
 * line once, the map line once. */
export function TasksAddedToast({ t, report }: { t: T; report: (what: string, e: unknown) => void }) {
  const [a, setA] = useState<Added | null>(null);
  const timer = useRef<number | null>(null);
  useEffect(() => {
    const off = listen<Added>("pn://tasks-added", (e) => {
      setA(e.payload);
      if (timer.current) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setA(null), 8000);
    });
    return () => { void off.then((f) => f()); if (timer.current) window.clearTimeout(timer.current); };
  }, []);
  if (!a) return null;
  const r = a.result;
  const source = r.hubspot.length ? "hubspot" : "notion";
  const ids = r.hubspot.length ? r.hubspot : r.notion;
  const undo = () => {
    setA(null);
    optional("pn_task_undo_adds", { source, file: a.file, ids, portal: r.portal ?? null }).catch((e) => report("problem.tasks", e));
  };
  return (
    <div className="note" role="status" aria-live="polite" data-testid="tasks-added">
      {ids.length > 0 && <p>{t(source === "hubspot" ? "htask.added" : "ntask.added", { n: ids.length })}{" "}
        <button type="button" onClick={undo}>{t("ntask.undo")}</button></p>}
      {r.relink && <p>{t("htask.relinkCall")}</p>}
      {r.mapNotice && <p>{t("ntask.mapNotice", { project: r.mapNotice })}</p>}
    </div>
  );
}

export type AddAnswer = { ok: boolean; id?: string; created?: boolean; error?: string; project?: string; reason?: string };

/** Add to Notion tasks or Add to HubSpot tasks on one register item; the answer as a line. */
export function addTo(t: T, source: "notion" | "hubspot", id: string): Promise<string> {
  return optional<AddAnswer>("pn_task_add", { source, id }).then((r) => {
    if (!r.available) return "";
    const a = r.value;
    if (a.ok) return t(source === "notion" ? "ntask.added" : "htask.added", { n: 1 });
    if (a.error === "not_mapped") return t("ntask.mapNotice", { project: a.project ?? "" });
    if (a.error === "relink_call") return t("htask.relinkCall");
    if (a.error === "offline") return t("tasks.error.offline");
    return t(source === "notion" ? "ntask.refused" : "htask.refused", { reason: a.reason || a.error || "" });
  });
}

/** What On you can do with a register item, from the tasks view: Add to Notion, Add to HubSpot. */
export function canAdd(v: TasksView | null, it: { owner: string; notion_page?: string; crm_task?: string }) {
  const free = it.owner === "me" && !it.notion_page && !it.crm_task;
  return { notion: free && !!v?.notion.ready, hubspot: free && !!v?.hubspot.enabled };
}
