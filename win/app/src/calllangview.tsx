// The language picker of a call (the rules and the list are in calllang.ts): a button that names the languages, and a
// panel with a search over the whole Whisper list, several at once. Start call, Transcribe a recording, the New project
// wizard and Settings > Projects use the same one.
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import type { Ctx } from "./ctx";
import type { Lang, T } from "./i18n";
import { DEFAULT_LANGS, MAX_LANGS, codesOf, found, langLabel, langName, makeMain, toggle } from "./calllang";
import { projectsCall, type Project } from "./sheet";

type Props = {
  t: T; ui: Lang; codes: string[]; on: (codes: string[]) => void;
  /** What the choice is about, read out with the languages ("Call language"). */
  label: string;
  /** Said when nothing is chosen; only then may the last language be unticked. */
  none?: string;
  /** Shows the label before the languages too. */
  named?: boolean;
  disabled?: boolean; testId?: string;
};

export function LanguagePicker({ t, ui, codes, on, label, none, named, disabled, testId = "call-lang" }: Props) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const box = useRef<HTMLSpanElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const close = () => { setOpen(false); setQ(""); };
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) close(); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("focusin", away); };
  }, [open]);
  // in a narrow window the panel moves back inside it
  useLayoutEffect(() => {
    const el = panel.current;
    if (!open || !el) return;
    const r = el.getBoundingClientRect();
    const dx = r.left < 8 ? 8 - r.left : Math.min(0, window.innerWidth - 8 - r.right);
    if (dx) el.style.transform = `translateX(${dx}px)`;
  }, [open]);
  const rows = found(q, ui);
  const full = codes.length >= MAX_LANGS;
  const flip = (c: string) => on(toggle(codes, c, none !== undefined));
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); button.current?.focus(); }
    // Enter in the search ticks the only language found; it never sends the Start call form
    if (e.key === "Enter" && (e.target as HTMLElement).tagName === "INPUT") {
      e.preventDefault();
      if (q.trim() && rows.length === 1) { flip(rows[0]!); setQ(""); }
    }
  };
  const says = codes.length ? langLabel(codes, t, ui) : none ?? "";
  return (
    <span className="cl" ref={box}>
      <button type="button" ref={button} className="cl-btn" data-testid={testId} disabled={disabled} aria-haspopup="dialog" aria-expanded={open}
        aria-label={`${label}: ${codes.length ? codes.map((c) => langName(c, ui)).join(", ") : says}`} title={label}
        onClick={() => (open ? close() : setOpen(true))}>
        {named && <span className="muted">{label}</span>} <span>{says}</span> <span aria-hidden="true" className="cl-chev">▾</span>
      </button>
      {open && (
        <div className="cl-pop" ref={panel} role="dialog" aria-label={label} onKeyDown={keys} data-testid={`${testId}-panel`}>
          <input autoFocus type="search" aria-label={t("lang.findALanguage")} placeholder={t("lang.findALanguage")} value={q} onChange={(e) => setQ(e.target.value)} />
          {codes.length > 0 && (
            <ul className="cl-picked" aria-label={t("calllang.picked")}>
              {codes.map((c, i) => (
                <li key={c}>
                  <span>{langName(c, ui)}</span>
                  {i === 0
                    ? codes.length > 1 && <span className="tag">{t("lang.main")}</span>
                    : <button type="button" className="link" aria-label={t("calllang.makeMainOf", { name: langName(c, ui) })} onClick={() => on(makeMain(codes, c))}>{t("calllang.makeMain")}</button>}
                </li>
              ))}
            </ul>
          )}
          <div className="cl-list" role="group" aria-label={label}>
            {rows.map((c) => (
              <label key={c} className="cl-row" htmlFor={`${id}-${c}`}>
                <input id={`${id}-${c}`} type="checkbox" checked={codes.includes(c)} disabled={full && !codes.includes(c)} onChange={() => flip(c)} />
                <span>{langName(c, ui)}</span>
              </label>
            ))}
            {rows.length === 0 && <p className="muted">{t("calllang.noneFound")}</p>}
          </div>
          <p className="muted cl-note" aria-live="polite">
            {codes.length === 0 ? none : codes.length === 1 ? t("lang.one", { name: langName(codes[0]!, ui) }) : t("lang.several")}
            {full && ` ${t("calllang.max", { n: MAX_LANGS })}`}
          </p>
        </div>
      )}
    </span>
  );
}

/** The wizard's two choices: the language of the calls and the client's (none: the same). */
export function ProjectLangFields({ t, ui, language, client, set }: { t: T; ui: Lang; language: string; client: string; set: (k: "language" | "clientLanguage", v: string) => void }) {
  return (
    <>
      <div className="cl-field"><span>{t("projects.wiz.language")}</span>
        <LanguagePicker t={t} ui={ui} label={t("projects.wiz.language")} testId="proj-lang" codes={codesOf(language)} on={(v) => set("language", v.join("+"))} />
      </div>
      <div className="cl-field"><span>{t("projects.wiz.clientLanguage")}</span>
        <LanguagePicker t={t} ui={ui} label={t("projects.wiz.clientLanguage")} testId="proj-client-lang" none={t("wiz.card.same")} codes={codesOf(client)} on={(v) => set("clientLanguage", v.join("+"))} />
      </div>
    </>
  );
}

/** Settings > Projects: the languages of one project. A change here is the newest choice, so the shell forgets the last
 *  pick made in Start call for this project. */
export function ProjectLanguages({ c, project }: { c: Ctx; project: Project }) {
  const [open, setOpen] = useState(false);
  const language = codesOf(project.callLanguages).join("+") || DEFAULT_LANGS.join("+");
  const client = project.clientLanguage ?? "";
  const set = (k: "language" | "clientLanguage", v: string) =>
    projectsCall("language", { slug: project.slug, language, clientLanguage: client, [k]: v }).then(
      (r) => { if (r.error) c.report("problem.projects", c.t(r.error)); }, (e) => c.report("problem.projects", e));
  return (
    <>
      <button type="button" className="link" aria-expanded={open} data-testid={`langs-${project.slug}`} onClick={() => setOpen(!open)}>{c.t("calllang.project")}</button>
      {open && <div className="cl-project"><ProjectLangFields t={c.t} ui={c.lang} language={language} client={client} set={set} /></div>}
    </>
  );
}
