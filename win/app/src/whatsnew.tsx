// W15 (parity E6): What's new on Windows. Home shows the items since the last version this person saw, with Got it;
// Settings > Help lists every item by version. The rules and the list are the core's (livetips_m0.whats_new).
import { useEffect, useState } from "react";
import type { Lang, T } from "./i18n";
import { optional } from "./optional";

export type NewItem = { id: string; version: string; title: string; body: string };
export type WhatsNewView = { pending: NewItem[]; history: { version: string; items: NewItem[] }[]; last_seen: string };

function useWhatsNew(lang: Lang) {
  const [v, setV] = useState<WhatsNewView | null>(null);
  useEffect(() => {
    optional<WhatsNewView>("pn_whats_new", { op: "view", lang }).then((r) => r.available && setV(r.value), () => {});
  }, [lang]);
  return [v, setV] as const;
}

/** Home, after an update: what changed since the last version seen; Got it saves this version. */
export function WhatsNewCard({ t, lang }: { t: T; lang: Lang }) {
  const [v, setV] = useWhatsNew(lang);
  if (!v || !v.pending.length) return null;
  const done = () => optional("pn_whats_new", { op: "seen", lang }).then(() => setV({ ...v, pending: [] }), () => setV({ ...v, pending: [] }));
  return (
    <section className="card" aria-labelledby="h-whatsnew" data-testid="whatsnew">
      <h2 id="h-whatsnew">{t("w15.whatsnew.title")}</h2>
      <ul>
        {v.pending.map((i) => <li key={i.id}><strong>{i.title}</strong> {i.body}</li>)}
      </ul>
      <button onClick={done}>{t("w15.whatsnew.ok")}</button>
    </section>
  );
}

/** Settings > Help > What's new: every item, newest version first. */
export function WhatsNewList({ t, lang }: { t: T; lang: Lang }) {
  const [v] = useWhatsNew(lang);
  if (!v || !v.history.length) return null;
  return (
    <details data-testid="whatsnew-list">
      <summary>{t("w15.whatsnew.title")}</summary>
      {v.history.map((h) => (
        <div key={h.version}>
          <h4>{t("w15.whatsnew.version", { v: h.version })}</h4>
          <ul>{h.items.map((i) => <li key={i.id}><strong>{i.title}</strong> {i.body}</li>)}</ul>
        </div>
      ))}
    </details>
  );
}
