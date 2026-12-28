// W13 (parity D12, PB-208, PB-196): projects on Windows. The core keeps them in projects.json with the Mac's rules
// (livetips_m0.projects); this is the picker in Start call, the New project wizard and the list in Settings.
import { useEffect, useState } from "react";
import { ProjectOrgSection } from "./orgs";
import { ProjectStorage } from "./storage";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { ProjectLangFields, ProjectLanguages } from "./calllangview";
import { projectsCall, useProjects, type Projects } from "./sheet";
import { reconcileNow } from "./storageprefs";
import { ProjectColourRow, useProjectColours } from "./projectcolour";
import { StepChips } from "./daybook";

const STEPS = ["name", "folder", "card", "sources"] as const;

type Draft = {
  name: string; folderMode: "new" | "existing"; existing: string; about: string; client: string; goal: string;
  language: string; clientLanguage: string; glossary: string; links: string;
};

export function ProjectWizard({ c, onDone, onCancel }: { c: Ctx; onDone: (slug: string) => void; onCancel: () => void }) {
  const { t } = c;
  const [step, setStep] = useState(0);
  const [d, setD] = useState<Draft>({ name: "", folderMode: "new", existing: "", about: "", client: "", goal: "",
    language: "uk+en", clientLanguage: "", glossary: "", links: "" });
  const [parent, setParent] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof Draft, v: string) => setD({ ...d, [k]: v });

  // PB-208: the projects folder is made by itself (~\work when it exists, else ~\Pacenote Projects)
  useEffect(() => {
    projectsCall("default").then((r) => setParent((r as unknown as { root?: string }).root ?? ""), () => setParent(""));
  }, []);

  const name = d.name.replace(/[/:\\]/g, " ").replace(/\s+/g, " ").trim().replace(/^\.+/, "").trim();
  const canNext = step === 0 ? name.length > 0 : step === 1 ? d.folderMode === "new" || d.existing.trim().length > 0 : true;
  const finish = () => {
    setBusy(true);
    setErr(null);
    projectsCall("create", { ...d, name }).then((r) => {
      setBusy(false);
      if (r.error) setErr(t(r.error, r.values ?? {}));
      else {
        void reconcileNow();
        onDone(r.created ?? r.current);
      }
    }, (e) => { setBusy(false); setErr(String(e)); });
  };
  const id = STEPS[step];
  // PB-452: the new project window stands in the Daybook's parts: the step as a card, the steps beside it
  const card = (
    <section className="card wizard" role="dialog" aria-labelledby="h-wiz" data-testid="project-wizard">
      <h2 id="h-wiz">{t("projects.wiz.title")}</h2>
      <p className="muted">{t("projects.wiz.step", { n: step + 1, total: STEPS.length })}: {t(`projects.wiz.${id}`)}</p>
      <StepChips title={t("projects.wiz.steps")} names={STEPS.map((s) => t(`projects.wiz.${s}`))} at={step} />
      {id === "name" && (
        <label>{t("projects.wiz.nameLabel")}
          <input autoFocus value={d.name} placeholder={t("projects.wiz.namePlaceholder")} onChange={(e) => set("name", e.target.value)} />
        </label>
      )}
      {id === "folder" && (
        <div>
          {/* QA live (0.36.1): one choice per line, as Settings' storage choices */}
          <label className="option"><input type="radio" checked={d.folderMode === "new"} onChange={() => set("folderMode", "new")} />
            {t("projects.wiz.folderNew", { path: parent ? `${parent}\\My workspace\\${name}` : name })}</label>
          <label className="option"><input type="radio" checked={d.folderMode === "existing"} onChange={() => set("folderMode", "existing")} />
            {t("projects.wiz.folderExisting")}</label>
          {d.folderMode === "existing" && (
            <input aria-label={t("projects.wiz.folderPath")} placeholder={"C:\\Users\\Mike\\Documents\\Acme"} value={d.existing} onChange={(e) => set("existing", e.target.value)} />
          )}
        </div>
      )}
      {id === "card" && (
        <div className="stack">
          <label>{t("projects.wiz.about")}<textarea rows={2} value={d.about} onChange={(e) => set("about", e.target.value)} /></label>
          <label>{t("projects.wiz.client")}<input value={d.client} onChange={(e) => set("client", e.target.value)} /></label>
          <label>{t("projects.wiz.goal")}<input value={d.goal} onChange={(e) => set("goal", e.target.value)} /></label>
          <ProjectLangFields t={t} ui={c.lang} language={d.language} client={d.clientLanguage} set={set} />
          <label>{t("projects.wiz.glossary")}<input value={d.glossary} placeholder="SLA, kickoff" onChange={(e) => set("glossary", e.target.value)} /></label>
        </div>
      )}
      {id === "sources" && (
        <label>{t("projects.wiz.links")}<textarea rows={3} value={d.links} placeholder="https://acme.com" onChange={(e) => set("links", e.target.value)} /></label>
      )}
      {err && <p className="warn" role="alert" data-testid="wizard-error">{err}</p>}
      <div className="row">
        <button type="button" onClick={onCancel} disabled={busy}>{t("common.cancel")}</button>
        {step > 0 && <button type="button" onClick={() => setStep(step - 1)} disabled={busy}>{t("app.back")}</button>}
        {step < STEPS.length - 1
          ? <button type="button" className="primary" disabled={!canNext} onClick={() => setStep(step + 1)}>{t("app.next")}</button>
          : <button type="button" className="primary" disabled={busy || !canNext} onClick={finish}>{busy ? t("projects.wiz.making") : t("projects.wiz.finish")}</button>}
      </div>
    </section>
  );
  return card;
}

/** Start call's project: the current one, a picker, and New project. */
export function ProjectBar({ c }: { c: Ctx }) {
  const { t } = c;
  const p = useProjects();
  const [wizard, setWizard] = useState(false);
  useEffect(() => {
    if (!p) projectsCall("list").catch(() => {});
  }, [p]);
  const use = (slug: string) => projectsCall("use", { slug }).then(() => c.projectChanged(), (e) => c.report("problem.projects", e));
  if (wizard) return <ProjectWizard c={c} onCancel={() => setWizard(false)} onDone={() => { setWizard(false); c.projectChanged(); }} />;
  return (
    <div className="row" data-testid="project-bar">
      {p && p.projects.length > 0 ? (
        <select aria-label={t("projects.pick")} value={p.current} disabled={c.inCall} onChange={(e) => use(e.target.value)}>
          {p.projects.map((x) => <option key={x.slug} value={x.slug}>{x.name}{x.missing ? ` (${t("projects.missing")})` : ""}</option>)}
        </select>
      ) : (
        <span className="muted">{t("projects.none")}</span>
      )}
      <button type="button" disabled={c.inCall} onClick={() => setWizard(true)}>{t("projects.new")}</button>
    </div>
  );
}

/** Settings > Projects: the list and Remove from Pacenote (the folder stays; PB-196: looked up by slug). */
export function ProjectsSettings({ c }: { c: Ctx }) {
  const { t } = c;
  const p = useProjects();
  const [confirm, setConfirm] = useState<string | null>(null);
  const [org, setOrg] = useState<string | null>(null);
  const [kept, setKept] = useState<string | null>(null);
  // PB-449: one read of the colours for the list, again when a project comes or goes (a new one gets its colour)
  const colours = useProjectColours(c.report, p?.projects.map((x) => x.slug).join("\n") ?? "");
  useEffect(() => {
    if (!p) projectsCall("list").catch(() => {});
  }, [p]);
  const remove = (slug: string) => projectsCall("remove", { slug }).then((r: Projects) => {
    setConfirm(null);
    if (r.error) c.report("problem.projects", t(r.error));
    c.projectChanged();
  }, (e) => c.report("problem.projects", e));
  return (
    <section className="card" aria-labelledby="h-projects" data-testid="projects-settings">
      <h2 id="h-projects">{t("projects.title")}</h2>
      {!p || p.projects.length === 0 ? <p className="muted">{t("projects.none")}</p> : (
        <ul className="plain">
          {p.projects.map((x) => (
            <li key={x.slug} className="row">
              <span><b>{x.name}</b> <span className="muted">{x.root}{x.missing ? `, ${t("projects.missing")}` : ""}</span></span>
              <label title={t("w15.sync.hint")}>
                <input type="checkbox" checked={x.serverSync === true} data-testid={`sync-${x.slug}`}
                  onChange={(e) => invoke("pn_project_sync", { slug: x.slug, on: e.target.checked }).then(() => projectsCall("list"), (err) => c.report("problem.sync", err))} />
                {" "}{t("set.syncToServer")}
              </label>
              {confirm === x.slug ? (
                <>
                  <span className="note">{t("projects.removeAsk", { name: x.name })}</span>
                  <button type="button" onClick={() => remove(x.slug)}>{t("projects.removeYes")}</button>
                  <button type="button" onClick={() => setConfirm(null)}>{t("common.cancel")}</button>
                </>
              ) : (
                <button type="button" className="link" disabled={c.inCall} onClick={() => setConfirm(x.slug)}>{t("projects.remove")}</button>
              )}
              <ProjectLanguages c={c} project={x} />
              {colours.colours && <ProjectColourRow t={t} slug={x.slug} name={x.name} colours={colours.colours} set={colours.set} />}
              <button type="button" className="link" aria-expanded={org === x.slug} onClick={() => setOrg(org === x.slug ? null : x.slug)}>
                {t("proj.org.head")}
              </button>
              {org === x.slug && <ProjectOrgSection t={t} slug={x.slug} projectName={x.name} lang={c.lang} />}
              <button type="button" className="link" aria-expanded={kept === x.slug} onClick={() => setKept(kept === x.slug ? null : x.slug)}>
                {t("storage.title")}
              </button>
              {kept === x.slug && <ProjectStorage t={t} slug={x.slug} mode={x.storage_mode ?? "local"} inCall={c.inCall}
                onChanged={() => { projectsCall("list").catch(() => {}); }} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
