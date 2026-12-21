// W15 (parity D16): the app's notices and its questions in the main window, never a system alert (NoticeCenter.swift,
// AskCenter.swift). The shell keeps them (notices.rs) and says where each shows; this is the banner and the bar.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";
import { optional } from "./optional";
import "./w15.css";

export type Notice = { id: number; level: "info" | "warning" | "error"; text: string; actLabel: string | null; dismissed: boolean };
export type AskButton = { id: string; label: string; role: "primary" | "danger" | "cancel" };
export type Ask = { id: number; kind: string; place: string; text: string; info: string; buttons: AskButton[] };
export type NoticeView = { notices: Notice[]; ask: Ask | null };

export function useNotices(): NoticeView {
  const [v, setV] = useState<NoticeView>({ notices: [], ask: null });
  useEffect(() => {
    optional<NoticeView>("pn_notices").then((r) => r.available && r.value && setV(r.value), () => {});
    const sub = listen<NoticeView>("pn://notices", (e) => setV(e.payload));
    // a notice's Copy diagnostics (notices.rs Act::CopyDiagnostics): the redacted text from the core to the clipboard
    const copy = listen("pn://copy-diagnostics", () => {
      optional<{ text: string }>("pn_diagnostics", { op: "text" }).then((r) => { if (r.available) void navigator.clipboard.writeText(r.value.text); }, () => {});
    });
    return () => {
      sub.then((f) => f());
      copy.then((f) => f());
    };
  }, []);
  return v;
}

/** The newest open notice with its action and Close, "+n more" when there are others; the open question above it. */
export function NoticeBar({ t, view }: { t: T; view: NoticeView }) {
  const [all, setAll] = useState(false);
  const act = (n: Notice, item: "act" | "close") => invoke("pn_notice", { id: String(n.id), item }).catch(() => {});
  const shown = all ? view.notices : view.notices.slice(0, 1);
  return (
    <>
      {view.ask && (
        <div className="banner ask" role="alertdialog" aria-label={view.ask.text} data-testid="ask-bar">
          <div>
            <strong>{view.ask.text}</strong>
            {view.ask.info && <div className="muted">{view.ask.info}</div>}
          </div>
          <div className="row">
            {view.ask.buttons.map((b) => (
              <button key={b.id} className={b.role === "danger" ? "danger" : b.role === "cancel" ? "ghost" : undefined}
                onClick={() => invoke("pn_ask_answer", { id: String(view.ask!.id), b: b.id }).catch(() => {})}>
                {b.label}
              </button>
            ))}
          </div>
        </div>
      )}
      {shown.map((n) => (
        <div key={n.id} className={`banner notice lv-${n.level}`} role={n.level === "error" ? "alert" : "status"} data-testid="notice">
          <span className="sr-only">{t(`notice.level.${n.level}`)}</span>
          <span>{n.text}</span>
          <div className="row">
            {n.actLabel && <button onClick={() => act(n, "act")}>{n.actLabel}</button>}
            <button className="ghost" aria-label={t("w15.common.close")} onClick={() => act(n, "close")}>{t("w15.common.close")}</button>
          </div>
        </div>
      ))}
      {!all && view.notices.length > 1 && (
        <button className="link" onClick={() => setAll(true)}>{t("notice.more", { n: view.notices.length - 1 })}</button>
      )}
    </>
  );
}
