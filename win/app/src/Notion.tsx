// Settings > Notion (parity F2) and the after-call line (C8): Connect with Notion through the Pacenote server (the
// Mac's way; the consent happens in the default browser, the token pair stays in Credential Manager), or a pasted
// integration key under Advanced; the Meetings database the call's page goes to; write after the call on or off.
import { NotionMirrorRow } from "./NotionMirror";
import { NotionTasksRow } from "./tasksources";
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { useAccountChanges } from "./account";
import type { Ctx } from "./ctx";
import { optional } from "./optional";

export type NotionChoice = { workspace: string; meetings_db: string; meetings_name: string; after_call: boolean };
export type NotionStatus = { server: boolean; signed_in: boolean; source: "oauth" | "manual" | "none"; choice: NotionChoice };
export type NotionDb = { id: string; title: string };
export type NotionDone = { ok: boolean; url: string | null; error: string | null };

const KNOWN = ["sign_in", "server_off", "server", "denied", "exchange", "timeout", "offline", "reconnect", "bad_key",
  "bad_format", "notion_error", "not_connected", "no_server"];

/// The page's words for a failed Notion step (`notion_<why>` from the shell), or null for an unexpected error.
export function notionError(e: unknown): string | null {
  const s = String((e as { message?: unknown })?.message ?? e);
  const m = /notion_([a-z_]+)/.exec(s);
  return m?.[1] && KNOWN.includes(m[1]) ? `notion.error.${m[1]}` : null;
}

export function NotionCard({ c }: { c: Ctx }) {
  const { t } = c;
  const [st, setSt] = useState<NotionStatus | null>(null);
  const [off, setOff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [dbs, setDbs] = useState<NotionDb[] | null>(null);
  const [key, setKey] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const account = useAccountChanges();

  const load = () => {
    optional<NotionStatus>("pn_notion_status").then((r) => (r.available ? setSt(r.value) : setOff(true)), (e) => c.report("problem.notion", e));
  };
  useEffect(load, [account]);
  if (off || !st) return null;

  const fail = (e: unknown) => {
    setBusy(false);
    const k = notionError(e);
    if (k) setMsg(t(k)); else c.report("problem.notion", e);
  };
  const connect = () => {
    setMsg(null);
    setBusy(true);
    optional<{ workspace?: string; setup_error?: string }>("pn_notion_connect").then((r) => {
      setBusy(false);
      if (r.available) setMsg(r.value.setup_error ? t("notion.setupFailed") : t("notion.connected", { ws: r.value.workspace || "Notion" }));
      load();
    }, fail);
  };
  const saveKey = () => {
    setMsg(null);
    setBusy(true);
    optional<{ workspace?: string }>("pn_notion_key", { key }).then((r) => {
      setBusy(false);
      setKey("");
      if (r.available) setMsg(t("notion.keySaved", { ws: r.value.workspace || "Notion" }));
      load();
    }, fail);
  };
  const pick = () => {
    setMsg(null);
    optional<NotionDb[]>("pn_notion_databases").then((r) => r.available && setDbs(r.value), fail);
  };
  const choose = (id: string) => {
    const db = dbs?.find((d) => d.id === id);
    optional("pn_notion_set", { meetingsDb: id, meetingsName: db?.title ?? "" }).then(load, (e) => c.report("problem.notion", e));
  };
  const afterCall = (on: boolean) => {
    setSt({ ...st, choice: { ...st.choice, after_call: on } });
    optional("pn_notion_set", { afterCall: on }).catch((e) => { c.report("problem.notion", e); load(); });
  };
  const disconnect = () => {
    setConfirm(false);
    setDbs(null);
    optional("pn_notion_disconnect").then(() => { setMsg(t("notion.disconnected")); load(); }, (e) => c.report("problem.notion", e));
  };
  const connected = st.source !== "none";

  return (
    <section className="card" aria-labelledby="h-notion">
      <h2 id="h-notion">{t("notion.title")}</h2>
      <p className="muted">{t("notion.about")}</p>
      {connected ? (
        <>
          <p data-testid="notion-connected">
            <strong>{st.choice.workspace || "Notion"}</strong>{" "}
            <span className="muted">{st.source === "oauth" ? t("notion.viaOAuth") : t("notion.viaKey")}</span>
          </p>
          <p>
            {st.choice.meetings_db
              ? t("notion.meetings", { name: st.choice.meetings_name || st.choice.meetings_db })
              : t("notion.noMeetings")}{" "}
            <button onClick={pick}>{t("notion.choose")}</button>
          </p>
          {dbs && (
            <label>
              {t("notion.meetingsDb")}{" "}
              <select value={st.choice.meetings_db} onChange={(e) => choose(e.target.value)} data-testid="notion-dbs">
                <option value="">-</option>
                {dbs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
              </select>
            </label>
          )}
          <label className="check">
            <input type="checkbox" checked={st.choice.after_call} onChange={(e) => afterCall(e.target.checked)} />
            {t("notion.afterCall")}
          </label>
          <p>
            {st.source === "oauth" && <button onClick={connect} disabled={busy}>{t("notion.reconnect")}</button>}{" "}
            {confirm ? (
              <span role="alertdialog" aria-label={t("notion.disconnect")}>
                {t("notion.confirm")} <button onClick={disconnect}>{t("notion.disconnect")}</button>
                <button onClick={() => setConfirm(false)}>{t("common.cancel")}</button>
              </span>
            ) : (
              <button onClick={() => setConfirm(true)}>{t("notion.disconnect")}</button>
            )}
          </p>
        </>
      ) : (
        <>
          {st.server && (
            <p>
              <button className="primary" disabled={busy || !st.signed_in} onClick={connect}>{t("notion.connect")}</button>
              {!st.signed_in && <span className="muted"> {t("notion.signInFirst")}</span>}
            </p>
          )}
          <p>
            <button className="link" onClick={() => setAdvanced(!advanced)} aria-expanded={advanced}>{t("notion.advanced")}</button>
          </p>
          {advanced && (
            <form onSubmit={(e) => { e.preventDefault(); if (key.trim()) saveKey(); }}>
              <label>
                {t("notion.key")}{" "}
                <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} data-testid="notion-key" />
              </label>{" "}
              <button type="submit" disabled={busy || !key.trim()}>{t("notion.keySave")}</button>
              <p className="muted">{t("notion.keyHelp")}</p>
            </form>
          )}
        </>
      )}
      {busy && <p aria-live="polite">{t("notion.waiting")}</p>}
      {msg && <p aria-live="polite">{msg}</p>}
      <NotionTasksRow c={c} connected={connected} />
      <NotionMirrorRow c={c} connected={connected} />
    </section>
  );
}

/// Under the notes after a call: the call's page in Notion, or why it was not written.
export function NotionAfterCall({ c }: { c: Ctx }) {
  const { t } = c;
  const [done, setDone] = useState<NotionDone | null>(null);
  useEffect(() => {
    const un = listen<NotionDone>("pn://call-notion", (e) => setDone(e.payload));
    return () => { un.then((f) => f(), () => {}); };
  }, []);
  if (!done) return null;
  if (!done.ok) {
    const k = done.error ? notionError(done.error) : null;
    return <p className="note" data-testid="notion-after">{t("notion.after.failed")} {k ? t(k) : done.error ?? ""}</p>;
  }
  return (
    <p data-testid="notion-after">
      {t("notion.after.done")}{" "}
      {done.url && <button onClick={() => optional("pn_notion_open", { url: done.url }).catch((e) => c.report("problem.notion", e))}>{t("notion.open")}</button>}
    </p>
  );
}
