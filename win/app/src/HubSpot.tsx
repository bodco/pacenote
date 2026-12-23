// Settings > HubSpot (parity F4) and the call page's Update HubSpot. The logic is the core's livetips_m0.hubspot; the
// Service key stays in Credential Manager. Nothing is written to HubSpot without a click on Update and a look at the
// rows; Undo takes the last update back within 24 hours.
import { HubSpotTasksRow } from "./tasksources";
import { useEffect, useState } from "react";
import type { Ctx } from "./ctx";
import { optional } from "./optional";

export type HubSpotStatus = { connected: boolean; portal: string; portal_id: string; user: string };
export type HubSpotLink = { portalId: string; companyName: string; dealName: string; contacts: { id: string; name: string; email: string }[] };
export type HubSpotView = { ok: boolean; linked: boolean; link: HubSpotLink | null; can_undo: boolean; log: { object: string; action: string; result: string }[] };
export type HubSpotRow = { id: "note" | "call" | "deal" | "task" | "transcript"; on: boolean; detail: string };
export type HubSpotPlan = { ok: boolean; rows: HubSpotRow[]; has_notes: boolean; error?: string };
export type HubSpotContact = { id: string; name: string; email: string; company: string };
type CoreAnswer = { ok: boolean; error?: string; message?: string; scope?: string };

/// The page's words for a failed step: a missing scope is named, the rest maps to plain lines.
export function hubspotError(r: CoreAnswer | null, e?: unknown): { key: string; vars?: Record<string, string> } {
  if (r?.scope) return { key: "hubspot.error.scope", vars: { scope: r.scope } };
  const s = r?.error ?? String((e as { message?: unknown })?.message ?? e ?? "");
  const m = /(auth|offline|other_portal|too_late|not_linked|not_connected|bad_key|bad_date|no_rows)/.exec(s);
  return { key: `hubspot.error.${m?.[1] ?? "hubspot"}` };
}

export function HubSpotCard({ c }: { c: Ctx }) {
  const { t } = c;
  const [st, setSt] = useState<HubSpotStatus | null>(null);
  const [off, setOff] = useState(false);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const load = () => {
    optional<HubSpotStatus>("pn_hubspot_status").then((r) => (r.available ? setSt(r.value) : setOff(true)), (e) => c.report("problem.hubspot", e));
  };
  useEffect(load, []);
  if (off || !st) return null;
  const answer = (r: CoreAnswer & { portal?: string }) => {
    setBusy(false);
    if (r.ok) setMsg(t("hubspot.connected", { portal: r.portal || "HubSpot" }));
    else { const x = hubspotError(r); setMsg(t(x.key, x.vars)); }
    load();
  };
  const connect = () => {
    setMsg(null);
    setBusy(true);
    optional<CoreAnswer & { portal?: string }>("pn_hubspot_connect", { key }).then((r) => { setKey(""); if (r.available) answer(r.value); }, (e) => {
      setBusy(false);
      const x = hubspotError(null, e);
      setMsg(t(x.key, x.vars));
    });
  };
  const test = () => {
    setMsg(null);
    setBusy(true);
    optional<CoreAnswer & { portal?: string }>("pn_hubspot_test").then((r) => r.available && answer(r.value), (e) => { setBusy(false); c.report("problem.hubspot", e); });
  };
  const disconnect = () => {
    setConfirm(false);
    optional("pn_hubspot_disconnect").then(() => { setMsg(t("hubspot.disconnected")); load(); }, (e) => c.report("problem.hubspot", e));
  };
  return (
    <section className="card" aria-labelledby="h-hubspot">
      <h2 id="h-hubspot">{t("hubspot.title")}</h2>
      <p className="muted">{t("hubspot.about")}</p>
      {st.connected ? (
        <>
          <p data-testid="hubspot-connected"><strong>{st.portal || "HubSpot"}</strong>{st.user ? ` · ${st.user}` : ""}</p>
          <p>
            <button onClick={test} disabled={busy}>{t("hubspot.test")}</button>{" "}
            {confirm ? (
              <span role="alertdialog" aria-label={t("hubspot.disconnect")}>
                {t("hubspot.confirm")} <button onClick={disconnect}>{t("hubspot.disconnect")}</button>
                <button onClick={() => setConfirm(false)}>{t("common.cancel")}</button>
              </span>
            ) : (
              <button onClick={() => setConfirm(true)}>{t("hubspot.disconnect")}</button>
            )}
          </p>
        </>
      ) : (
        <>
          <p className="muted">{t("hubspot.howto")}</p>
          <label>
            {t("hubspot.key")}{" "}
            <input type="password" value={key} autoComplete="off" onChange={(e) => setKey(e.target.value)} data-testid="hubspot-key" />
          </label>{" "}
          <button className="primary" onClick={connect} disabled={busy || !key.trim()}>{t("hubspot.connect")}</button>
        </>
      )}
      {msg && <p className="note" aria-live="polite">{msg}</p>}
      <HubSpotTasksRow c={c} connected={st.connected} />
    </section>
  );
}

/// The call page: link the call (the participants found, or a contact picked by search), then Update HubSpot with the
/// reviewed rows, and Undo of the last update.
export function CallHubSpot({ c, id }: { c: Ctx; id: string }) {
  const { t } = c;
  const [st, setSt] = useState<HubSpotStatus | null>(null);
  const [v, setV] = useState<HubSpotView | null>(null);
  const [plan, setPlan] = useState<HubSpotPlan | null>(null);
  const [rows, setRows] = useState<Record<string, boolean>>({});
  const [q, setQ] = useState("");
  const [found, setFound] = useState<HubSpotContact[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const run = <T,>(op: string, extra?: Record<string, unknown>) => optional<T>("pn_hubspot_call", { id, op, extra: extra ?? {} });
  const load = () => {
    run<HubSpotView>("view").then((r) => setV(r.available ? r.value : null), () => setV(null));
  };
  useEffect(() => {
    optional<HubSpotStatus>("pn_hubspot_status").then((r) => setSt(r.available ? r.value : null), () => setSt(null));
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  if (!st?.connected || !v) return null;
  const fail = (r: CoreAnswer | null, e?: unknown) => {
    setBusy(false);
    const x = hubspotError(r, e);
    setMsg(t(x.key, x.vars));
  };
  const step = <T extends CoreAnswer>(op: string, extra: Record<string, unknown>, then: (x: T) => void) => {
    setBusy(true);
    setMsg(null);
    run<T>(op, extra).then((r) => {
      setBusy(false);
      if (!r.available) return;
      if (r.value.ok) then(r.value); else fail(r.value);
    }, (e) => fail(null, e));
  };
  const review = () => step<HubSpotPlan>("plan", {}, (p) => {
    setPlan(p);
    setRows(Object.fromEntries(p.rows.map((x) => [x.id, x.on])));
  });
  const link = (contact?: string) => step<CoreAnswer>("link", contact ? { contact } : {}, () => { setFound(null); load(); });
  const search = () => step<CoreAnswer & { contacts: HubSpotContact[] }>("search", { q }, (r) => setFound(r.contacts));
  const apply = () => {
    const on = Object.entries(rows).filter(([k, x]) => x && k !== "transcript").map(([k]) => k);
    step<CoreAnswer & { done: string[] }>("apply", { rows: on, transcript: !!rows.transcript }, (r) => {
      setPlan(null);
      setMsg(t("hubspot.updated", { n: String(r.done.length) }));
      load();
    });
  };
  const undo = () => step<CoreAnswer>("undo", {}, () => { setMsg(t("hubspot.undone")); load(); });
  const l = v.link;
  return (
    <div className="sub" data-testid="call-hubspot">
      <h3>{t("hubspot.page.title")}</h3>
      {l ? (
        <p data-testid="hubspot-link">
          {[l.dealName, l.companyName].filter(Boolean).join(" · ") || l.contacts.map((x) => x.name || x.email).join(", ") || t("hubspot.page.nothing")}{" "}
          <button onClick={() => link()} disabled={busy}>{t("hubspot.page.relink")}</button>
        </p>
      ) : (
        <p>{t("hubspot.page.notLinked")} <button className="primary" onClick={() => link()} disabled={busy}>{t("hubspot.page.link")}</button></p>
      )}
      {(!l || l.contacts.length === 0) && (
        <p>
          <label>{t("hubspot.page.pick")} <input value={q} onChange={(e) => setQ(e.target.value)} data-testid="hubspot-q" /></label>{" "}
          <button onClick={search} disabled={busy || q.trim().length < 2}>{t("hubspot.page.search")}</button>
        </p>
      )}
      {found && (found.length === 0 ? <p className="muted">{t("hubspot.page.none")}</p> : (
        <ul data-testid="hubspot-found">
          {found.map((x) => (
            <li key={x.id}>{x.name || x.email}{x.company ? `, ${x.company}` : ""} <button onClick={() => link(x.id)}>{t("hubspot.page.use")}</button></li>
          ))}
        </ul>
      ))}
      {l && !plan && (
        <p>
          <button className="primary" onClick={review} disabled={busy}>{t("hubspot.page.update")}</button>{" "}
          {v.can_undo && <button onClick={undo} disabled={busy}>{t("hubspot.page.undo")}</button>}
        </p>
      )}
      {plan && (
        <fieldset data-testid="hubspot-rows">
          <legend>{t("hubspot.page.review")}</legend>
          {!plan.has_notes && <p className="note">{t("hubspot.page.noNotes")}</p>}
          {plan.rows.map((x) => (
            <label className="check" key={x.id}>
              <input type="checkbox" checked={!!rows[x.id]} onChange={(e) => setRows({ ...rows, [x.id]: e.target.checked })} />
              {t(`hubspot.row.${x.id}`)}{x.detail ? `: ${x.detail}` : ""}
            </label>
          ))}
          <p>
            <button className="primary" onClick={apply} disabled={busy || !Object.entries(rows).some(([k, x]) => x && k !== "transcript")}>{t("hubspot.page.send")}</button>{" "}
            <button onClick={() => setPlan(null)}>{t("common.cancel")}</button>
          </p>
        </fieldset>
      )}
      {busy && <p aria-live="polite" className="muted">{t("hubspot.page.busy")}</p>}
      {msg && <p className="note" aria-live="polite">{msg}</p>}
    </div>
  );
}
