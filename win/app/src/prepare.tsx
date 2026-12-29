// W8 + W13 (parity D5, D3, D6, D12): "Prepare" is the Meeting Sheet, as on the Mac (PB-400, PB-402: on the call's own
// page, opened from Home's call form). Quick: what you
// know and the sources, then Prepare brief. Expert: the preset and its blocks, the sources' access, the size against
// one pass, research a site. The core builds the sheet on the Claude API key or Claude Code; the brief, cards and
// facts are derived from it and join the call started with this title.
import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { action } from "./screenview";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { fromResult, prepBaseFor, setPrepared, usePrepared } from "./prep";
import { patchPrepDraft, usePrepDraft, type PrepMode } from "./prepdraft";
import { ProjectWizard } from "./projects";
import { BrowserSources } from "./browser";
import {
  parseSources, progressText, type Preset, type PrepResult, type SitePlan, type SizeReport, type Source, type SourceCheck,
} from "./sheet";
import { SheetView } from "./sheetview";
import { allow } from "./gate";
import { EvidenceRow, evidenceRequest, type EvChoices } from "./evidencewiz";

type Problem = { key: string; detail: string | null };

export function prepareArgs(c: Ctx, o: { context: string; sources: Source[]; mode: string; preset?: string; blocks?: string[] | null; plan?: string }) {
  const args: Record<string, unknown> = { title: c.title, languages: c.langs, context: o.context, mode: o.mode, sources: o.sources };
  if (o.preset) args.preset = o.preset;
  if (o.blocks) args.blocks = o.blocks.map((type, i) => ({ type, visible: true, order: i }));
  if (o.plan) args.plan = o.plan;
  return args;
}

/** PB-400: Home's entry to the call's own page, where the Meeting Sheet is prepared and opened (MeetingPage). It says
 * when a sheet is ready for this title. PB-402: it stands in every Home call form (Start a call now, Plan a call and a
 * Prepare on a calendar row), under the call's fields; only the main button differs (`kind` plan: this one). */
export function PrepareEntry({ c, open, kind }: { c: Ctx; open: () => void; kind: "call" | "plan" }) {
  const { t } = c;
  const prepared = usePrepared();
  const ready = !!prepBaseFor(c.title, prepared);
  return (
    <section className="card" aria-labelledby="h-prep" data-testid="prepare-entry">
      <h2 id="h-prep">{t("prep.title")}</h2>
      <p className="muted">{ready && prepared ? t("prepWin.ready", { title: prepared.title }) : t("prepWin.body")}</p>
      <div className="row">
        <button type="button" className={kind === "plan" ? "primary" : ""} disabled={!c.title.trim()} onClick={open}>{t("prepWin.open")}</button>
        {!c.title.trim() && <span className="muted">{t("prepWin.needsTitle")}</span>}
      </div>
    </section>
  );
}

/** PB-402 (parity M05): the one preparation form, on the call's own page (PB-400's MeetingPage). It opens as Quick;
 *  Expert (`mode` in the draft store, prepdraft.ts) is the same form with its fields kept, on the whole window. What is
 *  typed lives in the draft store, so Back to Home and the page again keep it. Prepare is one button twice: in the head
 *  and at the very bottom, after every field and the last Meeting Sheet, with the messages by the bottom one. */
export function PrepareForm({ c }: { c: Ctx }) {
  const { t } = c;
  const prepared = usePrepared();
  const d = usePrepDraft();
  const { mode, context, sourcesText, pages, preset, blocks, plan, ev } = d;
  const setMode = (m: PrepMode) => patchPrepDraft({ mode: m });
  const setContext = (v: string) => patchPrepDraft({ context: v });
  const setSourcesText = (v: string) => patchPrepDraft({ sourcesText: v });
  const setPages = (f: Source[] | ((old: Source[]) => Source[])) => patchPrepDraft((x) => ({ pages: typeof f === "function" ? f(x.pages) : f }));
  const setPreset = (v: string) => patchPrepDraft({ preset: v });
  const setBlocks = (v: string[] | null) => patchPrepDraft({ blocks: v });
  const setPlan = (v: "passes" | "compress") => patchPrepDraft({ plan: v });
  const setEv = (v: EvChoices | null) => patchPrepDraft({ ev: v });
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<{ stage?: string; progress?: number } | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [noProject, setNoProject] = useState(false);
  const [wizard, setWizard] = useState(false);
  const [presets, setPresets] = useState<Preset[]>([]);
  const [blockTitles, setBlockTitles] = useState<Record<string, { title?: string }>>({});
  const [checks, setChecks] = useState<SourceCheck[] | null>(null);
  const [size, setSize] = useState<SizeReport | null>(null);
  // another call's form opens in this one: its problem, its checks and its size plan do not carry over (a run in flight does)
  useEffect(() => { setProblem(null); setNoProject(false); setChecks(null); setSize(null); }, [d.serial]);
  const notesRef = useRef<HTMLDivElement>(null);
  const hasMessage = !!problem || noProject;
  // a message comes into view at the bottom, next to the button that was pressed
  useEffect(() => { if (hasMessage) notesRef.current?.scrollIntoView?.({ block: "nearest" }); }, [hasMessage, problem, noProject]);

  useEffect(() => {
    const sub = listen<{ stage?: string; progress?: number }>("pn://prep-line", (e) => setStep(e.payload));
    return () => { sub.then((f) => f()); };
  }, []);

  // D6: a sheet already made today for this title is shown again (with its freshness), not prepared twice
  useEffect(() => {
    const title = c.title.trim();
    if (!title || busy || (prepared && prepBaseFor(title, prepared))) return;
    const h = setTimeout(() => {
      invoke<{ found: boolean; base?: string; sheet_path?: string; brief?: string | null; readiness?: unknown }>("pn_sheet", { cmd: "find", req: { title } })
        .then((f) => {
          if (f.found && f.base) setPrepared(fromResult({ prepared: true, base: f.base, sheet: f.sheet_path, briefText: f.brief ?? "", readiness: f.readiness as never }, title));
        }, () => {});
    }, 400);
    return () => clearTimeout(h);
  }, [c.title, c.projectKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (mode !== "expert" || presets.length) return;
    invoke<{ presets: Preset[]; blocks: Record<string, { title?: string }>; default: string }>("pn_sheet", { cmd: "presets", req: {} })
      .then((r) => { setPresets(r.presets); setBlockTitles(r.blocks); }, (e) => c.report("problem.sheet", e));
  }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const sources = [...parseSources(sourcesText), ...pages];
  const presetBlocks = presets.find((p) => p.id === preset)?.blocks ?? [];
  const chosenBlocks = blocks ?? presetBlocks;
  const canPrepare = !busy && !c.inCall && c.title.trim().length > 0 && c.aiReady;
  const args = (o?: Partial<{ refresh: boolean; base: string }>) => ({
    ...prepareArgs(c, { context, sources, mode, preset: mode === "expert" ? preset : undefined,
      blocks: mode === "expert" && blocks ? blocks : null, plan: size?.state === "too_much" ? plan : undefined }),
    ...(ev ? { evidence: evidenceRequest(ev, sources) } : {}), // B16: the core drops it with project memory off
    ...o,
  });

  // G3 (ModuleGate): Expert needs the plan's expert Meeting Sheet, Quick any level above off
  const run = (o?: Partial<{ refresh: boolean; base: string }>) => {
    allow("meeting_sheet", mode === "expert" ? "expert" : undefined).then((ok) => ok && runNow(o), () => runNow(o));
  };
  const runNow = (o?: Partial<{ refresh: boolean; base: string }>) => {
    setBusy(true);
    setStep(null);
    setProblem(null);
    setNoProject(false);
    action(o?.refresh ? "prepare_again" : "prepare", o?.refresh ? "home" : "get_ready"); // G7, as the Mac's Get ready
    invoke<PrepResult>("pn_prepare", { args: args(o) }).then((r) => {
      setBusy(false);
      if (r.prepared) setPrepared(fromResult(r, c.title));
      else if (r.cause === "no_project") setNoProject(true);
      else setProblem({ key: r.key || "prep.err.other", detail: r.error && r.error !== r.key ? r.error : null });
    }, (e) => { setBusy(false); setProblem({ key: "problem.prepare", detail: String(e) }); });
  };

  const draft = (what: "sources" | "size") =>
    invoke<{ sources?: SourceCheck[] } & SizeReport>("pn_sheet", { cmd: "draft", req: { ...args(), what } }).then((r) => {
      if (what === "sources") setChecks(r.sources ?? []);
      else setSize(r);
    }, (e) => c.report("problem.sheet", e));

  if (wizard) {
    return <ProjectWizard c={c} onCancel={() => setWizard(false)} onDone={() => { setWizard(false); c.projectChanged(); run(); }} />;
  }

  // one button, two places: the same action and the same rule (PB-402, as the Mac's DayRunButton)
  const runButton = (where: "head" | "bottom") => (
    <button type="button" className="primary" data-testid={`prep-run-${where}`} disabled={!canPrepare} onClick={() => run()}>
      {prepared ? t("prep.again") : t("sheet.prepare")}
    </button>
  );

  return (
    <section className={"card prep-form" + (mode === "expert" ? " prep-expert" : "")} aria-labelledby="h-prep" data-testid="prepare">
      <div className="row prep-head">
        <h2 id="h-prep">{t("prep.title")}</h2>
        <div className="row" role="radiogroup" aria-label={t("sheet.mode")}>
          <label className="check"><input type="radio" checked={mode === "quick"} disabled={busy} onChange={() => setMode("quick")} />{t("sheet.mode.quick")}</label>
          <label className="check"><input type="radio" checked={mode === "expert"} disabled={busy} onChange={() => setMode("expert")} />{t("sheet.mode.expert")}</label>
        </div>
        {runButton("head")}
      </div>
      <textarea aria-label={t("prep.context")} placeholder={t("prep.contextPlaceholder")} rows={3} value={context}
        disabled={busy} onChange={(e) => setContext(e.target.value)} />
      <textarea aria-label={t("sheet.sources")} placeholder={t("sheet.sourcesPlaceholder")} rows={2} value={sourcesText}
        disabled={busy} onChange={(e) => { setSourcesText(e.target.value); setChecks(null); setSize(null); }} />
      <BrowserSources c={c} links={parseSources(sourcesText).filter((s) => s.uri).map((s) => s.uri as string)}
        onPage={(p) => setPages((old) => [...old.filter((x) => x.uri !== p.uri), p])} />
      {pages.length > 0 && <p className="muted" data-testid="site-pages">{t("site.added", { n: pages.length })} <button type="button" className="link" onClick={() => setPages([])}>{t("app.remove")}</button></p>}
      {mode === "expert" && (
        <div className="expert" data-testid="expert">
          <label>{t("sheet.preset")}
            <select value={preset} onChange={(e) => { setPreset(e.target.value); setBlocks(null); }}>
              {presets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <fieldset>
            <legend>{t("sheet.blocks")}</legend>
            {presetBlocks.map((b) => (
              <label key={b} className="check">
                <input type="checkbox" checked={chosenBlocks.includes(b)}
                  onChange={(e) => setBlocks(e.target.checked ? [...chosenBlocks, b] : chosenBlocks.filter((x) => x !== b))} />
                {blockTitles[b]?.title ?? b}
              </label>
            ))}
          </fieldset>
          <div className="row">
            <button type="button" disabled={busy} onClick={() => draft("sources")}>{t("sheet.checkSources")}</button>
            <button type="button" disabled={busy} onClick={() => draft("size")}>{t("sheet.checkSize")}</button>
          </div>
          {checks && (
            <ul className="plain" data-testid="source-checks">
              {checks.length === 0 && <li className="muted">{t("sheet.noSources")}</li>}
              {checks.map((s) => (
                <li key={s.id}>
                  <b>{s.title || s.id}</b> <span className={s.access === "ok" ? "muted" : "warn"}>{t(`sheet.access.${s.access ?? "pending"}`)}</span>
                  {s.size_tokens ? <span className="muted"> {t("sheet.tokens", { n: s.size_tokens })}</span> : null}
                  {s.access !== "ok" && (s.access_reason || s.reason) ? <span className="muted"> {s.access_reason || s.reason}</span> : null}
                </li>
              ))}
            </ul>
          )}
          {size && (
            <div data-testid="size">
              <p className={size.state === "too_much" ? "warn" : "muted"}>{t(`sheet.size.${size.state ?? "fits"}`, { n: size.total_tokens ?? 0, window: size.window ?? 0 })}</p>
              {size.state === "too_much" && (
                <div className="row">
                  <label className="check"><input type="radio" checked={plan === "passes"} onChange={() => setPlan("passes")} />{t("sheet.plan.passes")}</label>
                  <label className="check"><input type="radio" checked={plan === "compress"} onChange={() => setPlan("compress")} />{t("sheet.plan.compress")}</label>
                </div>
              )}
            </div>
          )}
          <SiteResearch c={c} links={parseSources(sourcesText).filter((s) => s.uri).map((s) => s.uri as string)}
            onPages={(p) => setPages((old) => [...old.filter((x) => !p.some((y) => y.uri === x.uri)), ...p])} />
        </div>
      )}
      <EvidenceRow t={t} lang={c.lang} title={c.title} request={() => args()} sources={sources} choices={ev} setChoices={setEv} />
      {prepared && <SheetView c={c} prepared={prepared} joins={!!prepBaseFor(c.title, prepared)} refresh={(o) => run({ refresh: true, base: prepared.base, ...o })} busy={busy} />}
      <div className="prep-notes" ref={notesRef}>
        {busy && <p className="muted" aria-live="polite" data-testid="prep-step">{progressText(t, step)}</p>}
        {!c.aiReady && <p className="muted">{t("sheet.needsAi")}</p>}
        {noProject && (
          <p className="note" data-testid="no-project">{t("sheet.noProject.offer")} <button type="button" className="link" onClick={() => setWizard(true)}>{t("sheet.noProject.create")}</button></p>
        )}
        {problem && <p className="warn" role="alert" data-testid="prep-problem">{t(problem.key)}{problem.detail ? <span className="muted"> {problem.detail}</span> : null}</p>}
      </div>
      <div className="row prep-foot">{runButton("bottom")}</div>
    </section>
  );
}

/** Research a site (SheetSiteResearch): the core plans the site's pages, the PM ticks them, the core reads them. */
function SiteResearch({ c, links, onPages }: { c: Ctx; links: string[]; onPages: (p: Source[]) => void }) {
  const { t } = c;
  const [url, setUrl] = useState<string | null>(null);
  const [plan, setPlan] = useState<SitePlan | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [line, setLine] = useState<string | null>(null);
  useEffect(() => {
    const sub = listen<{ progress?: { stage?: string; url?: string } }>("pn://sheet-line", (e) => setLine(e.payload.progress?.url ?? null));
    return () => { sub.then((f) => f()); };
  }, []);
  if (links.length === 0) return null;
  const start = (u: string) => {
    setUrl(u);
    setBusy(true);
    setPlan(null);
    invoke<SitePlan>("pn_sheet", { cmd: "site", req: { what: "plan", url: u, title: c.title } }).then((p) => {
      setBusy(false);
      setPlan(p);
      setTicked((p.pages ?? []).filter((x) => x.planned).slice(0, 15).map((x) => x.url));
    }, (e) => { setBusy(false); c.report("problem.site", e); });
  };
  const read = () => {
    if (!plan) return;
    setBusy(true);
    invoke<{ sources?: (Source & { empty?: boolean })[]; summary?: { read?: number } }>("pn_sheet", { cmd: "site", req: { what: "fetch", plan, ticked, title: c.title } })
      .then((r) => {
        setBusy(false);
        setLine(null);
        onPages((r.sources ?? []).filter((s) => !s.empty).map((s) => ({ ...s, type: "web_page", parent_uri: url ?? undefined })));
        setPlan(null);
      }, (e) => { setBusy(false); c.report("problem.site", e); });
  };
  return (
    <div className="site" data-testid="site">
      <div className="row">
        {links.map((u) => <button key={u} type="button" disabled={busy || c.inCall} onClick={() => start(u)}>{t("site.research", { url: u })}</button>)}
      </div>
      {busy && <p className="muted" aria-live="polite">{line ? t("site.reading", { url: line }) : t("site.planning")}</p>}
      {plan?.error && <p className="warn">{plan.error}</p>}
      {plan?.pages && (
        <div>
          <p className="muted">{t("site.pick", { n: ticked.length, total: plan.pages.length })}</p>
          <ul className="plain pages">
            {plan.pages.slice(0, 30).map((p) => (
              <li key={p.url}><label className="check">
                <input type="checkbox" checked={ticked.includes(p.url)} onChange={(e) => setTicked(e.target.checked ? [...ticked, p.url].slice(0, 30) : ticked.filter((x) => x !== p.url))} />
                {p.path || p.url}{p.est_tokens ? <span className="muted"> {t("sheet.tokens", { n: p.est_tokens })}</span> : null}
              </label></li>
            ))}
          </ul>
          <div className="row">
            <button type="button" className="primary" disabled={busy || ticked.length === 0} onClick={read}>{t("site.read", { n: ticked.length })}</button>
            <button type="button" onClick={() => setPlan(null)}>{t("common.cancel")}</button>
          </div>
        </div>
      )}
    </div>
  );
}
