// B16: Settings > Project memory, the Mac's EvidenceSettingsView in the window. Everything comes from the core
// (livetips_m0.evidence.app through pn_memory): the switch, each project's state, Update now, Pause and Delete.
// The words are the Mac's `mem.*` keys (shared.json).
import { useEffect, useState } from "react";
import { optional } from "./optional";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";

export type MemProject = {
  slug: string;
  name: string;
  uid: string;
  last_pass: string | null;
  failed: boolean;
  store?: { last_pass?: string | null; pending_extraction?: number; today?: { usd?: number; pct?: number } };
};
export type MemStatus = { on: boolean; paused: boolean; projects: MemProject[]; orphans: string[]; call_active: boolean };

/** When the project was last brought up to date, as the person reads it (the date only, in their language). */
export function when(iso: string | null | undefined, lang: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function projectLine(t: T, p: MemProject, lang: string): string {
  if (p.failed) return t("mem.err.update");
  const last = p.store?.last_pass ?? p.last_pass;
  if (!last) return t("mem.p.none");
  return t("mem.p.ready", { when: when(last, lang) });
}

export function summary(t: T, s: MemStatus): string {
  if (!s.on) return t("mem.line.off");
  const done = s.projects.filter((p) => !p.failed && (p.store?.last_pass ?? p.last_pass)).length;
  return t("mem.line.on", { done, total: s.projects.length, today: t("mem.today.none") });
}

export function MemoryCard({ t, lang }: { t: T; lang: string }) {
  const [s, setS] = useState<MemStatus | null | undefined>(undefined);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () =>
    optional<MemStatus>("pn_memory", { op: "status" }).then((r) => setS(r.available ? r.value : null), (e) => { setS(null); setErr(String(e)); });
  useEffect(() => { load(); }, []);
  const step = async (op: string, args: Record<string, unknown>, mark: string) => {
    setBusy(mark);
    setErr(null);
    try {
      await invoke("pn_memory", { op, args });
    } catch (e) {
      setErr(String(e));
    }
    setBusy(null);
    load();
  };
  if (s === null && !err) return null; // a build without the command
  return (
    <section className="card" aria-labelledby="h-mem">
      <h2 id="h-mem">{t("mem.title")}</h2>
      <p className="muted">{t("mem.help")}</p>
      {s && (
        <>
          <label className="row">
            <input type="checkbox" checked={s.on} disabled={!!busy} onChange={(e) => step("flag", { on: e.target.checked }, "flag")} />
            <span>{t("mem.switch")}</span>
          </label>
          <p>{summary(t, s)}</p>
          {s.on && s.call_active && <p className="muted">{t("mem.err.call")}</p>}
          {s.on && s.projects.length > 0 && (
            <>
              <h3>{t("mem.projects", { count: s.projects.length })}</h3>
              <ul className="plain">
                {s.projects.map((p) => (
                  <li key={p.slug} className="row">
                    <span className="grow">
                      <strong>{p.name}</strong> <span className="muted">{busy === p.slug ? t("mem.updating", { project: p.name, pct: "" }) : projectLine(t, p, lang)}</span>
                    </span>
                    <button disabled={!!busy} onClick={() => step("tick", { trigger: "index_now", slug: p.slug }, p.slug)}>{t("mem.updateNow")}</button>
                    <button
                      disabled={!!busy}
                      onClick={() => { if (window.confirm(t("mem.delete.confirm", { project: p.name }))) step("delete", { slug: p.slug }, "del:" + p.slug); }}
                    >
                      {t("mem.delete")}
                    </button>
                  </li>
                ))}
              </ul>
              <button disabled={!!busy} onClick={() => step("pause", { on: !s.paused }, "pause")}>{t(s.paused ? "mem.resume" : "mem.pause")}</button>
            </>
          )}
          {s.orphans.length > 0 && <p className="muted">{t("mem.orphans", { count: s.orphans.length })}</p>}
        </>
      )}
      {err && <p className="error">{err}</p>}
    </section>
  );
}
