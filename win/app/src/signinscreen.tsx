// PB-445: the sign-in screen, the whole window while the sign-in gate is closed (the Mac's SignInWindow, PB-443).
// It holds the same account card as the account section (sign in, a new account with the emailed code, two-step
// sign-in, the password reset, Continue with Google and the Windows Hello unlock), and nothing with calls, tasks,
// search, projects or settings: no navigation, no notices, no toasts. The first-run guide comes after the sign-in.
import { useEffect, useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { initialLang, translator } from "./i18n";
import { optional } from "./optional";
import { AccountCard } from "./accountview";
import { followSystemMode } from "./w15settings";
import type { Decision } from "./signingate";

type Line = { productName?: string; badge?: string };

export function SignInScreen({ decision }: { decision: Decision | undefined }) {
  const lang = useMemo(initialLang, []);
  const t = useMemo(() => translator(lang), [lang]);
  const [line, setLine] = useState<Line | null>(null);
  useEffect(() => {
    document.documentElement.lang = lang;
    optional("pn_set_lang", { lang }).catch(() => {});
    followSystemMode();
    invoke<{ line: Line }>("pn_overview").then((o) => setLine(o.line), () => {});
  }, [lang]);
  return (
    <div className="shell" data-testid="signin-screen">
      <header className="top">
        <span className="brand">{line?.productName ?? "Pacenote"}</span>
        {line?.badge && <span className="badge" data-testid="variant-badge">{line.badge}</span>}
      </header>
      <section className="card" aria-labelledby="h-signin">
        <h1 id="h-signin">{t("gate.title")}</h1>
        <p className="muted">{t("signin.intro")}</p>
      </section>
      {decision === "signIn" ? <AccountCard t={t} lang={lang} gated /> : <p className="muted" aria-live="polite" data-testid="signin-wait">{t("signin.waiting")}</p>}
    </div>
  );
}
