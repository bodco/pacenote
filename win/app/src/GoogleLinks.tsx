// Settings > Google (parity F1): per account, whether a preparation may read the call's Google Docs, Sheets and
// Slides links (documents, spreadsheets and presentations readonly, a second consent), as the Mac's Google card.
import { useState } from "react";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { signinError } from "./calendar";

export function GoogleLinksRow({ c, email, on, done }: { c: Ctx; email: string; on: boolean; done: () => void }) {
  const { t } = c;
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const allow = () => {
    setBusy(true);
    setMsg(null);
    optional<{ email: string; links?: boolean }>("pn_google_allow_links", { email }).then((r) => {
      setBusy(false);
      if (r.available) setMsg(t(r.value.links ? "google.links.allowed" : "google.links.notAllowed", { email: r.value.email }));
      done();
    }, (e) => {
      setBusy(false);
      const k = signinError(e);
      if (k) setMsg(t(k)); else c.report("problem.google", e);
    });
  };
  return (
    <div data-testid="google-links">
      {on ? <p className="muted">{t("google.links.on")}</p> : (
        <p className="row"><span className="muted">{t("google.links.off")}</span>{" "}
          <button disabled={busy} onClick={allow}>{t("google.links.allow")}</button></p>
      )}
      {msg && <p aria-live="polite">{msg}</p>}
    </div>
  );
}
