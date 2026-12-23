// Parity G3 (PlansView.swift, SelfServe.swift, ModuleGate.swift LockedModuleView): Compare plans in the window, and
// the panel a closed feature opens. Every plan people can choose with its planned price (beta: struck through, $0
// now), trial, what it includes and its limits. An owner or admin switches an organization here (a downgrade only
// when it fits; what does not fit is named); on the personal space a plan with teams starts a team organization.
// The server decides everything; the confirm step says what is added and what turns off.
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { account, type Account, type Org } from "./account";
import { allow, onLocked, planName, quotaLine, rememberRights, type GateRights, type Locked } from "./gate";
import { optional } from "./optional";
import { overlayView, track } from "./screenview";

type T = (k: string, a?: Record<string, string | number>) => string;
export type Item = { id: string; label: string; level: string };
export type Price = { amount_cents: number; currency: string; per: string; min_seats: number };
export type Plan = {
  id: string; name: string; description: string; price: Price | null; trial_days: number; teams: boolean;
  included: Item[]; missing: Item[]; quotas: { id: string; label: string; limit: number | null; period: string }[];
};
export type PlanAction = "current" | "choose" | "startTeam" | "askOwner" | "custom";

/** Levels the server catalog uses beside on/off, low to high (SelfServe.rank). */
const rank = (l: string) => { const i = ["", "basic", "shared", "full", "index"].indexOf(l); return i < 0 ? 1 : i; };

/** What a move adds and turns off, by module label (SelfServe.changes). */
export function changes(from: Plan | null | undefined, to: Plan): { gained: string[]; lost: string[] } {
  if (!from) return { gained: to.included.map((m) => m.label), lost: [] };
  const a = new Map(from.included.map((m) => [m.id, m])), b = new Map(to.included.map((m) => [m.id, m]));
  const gained = to.included.filter((m) => { const x = a.get(m.id); return !x || (x.level !== m.level && rank(m.level) > rank(x.level)); }).map((m) => m.label);
  const lost = from.included.filter((m) => { const x = b.get(m.id); return !x || (x.level !== m.level && rank(x.level) < rank(m.level)); }).map((m) => m.label);
  return { gained, lost };
}

/** Who may do what on one plan card (SelfServe.action): the personal space takes only plans without teams, and a
 * plan with teams from there starts a new team organization. */
export function planAction(org: Org | undefined, current: string | null, custom: boolean, p: Plan): PlanAction {
  if (!org) return "askOwner";
  if (!custom && current === p.id) return "current";
  if (org.kind === "personal") return p.teams ? "startTeam" : custom ? "custom" : "choose";
  if (!["owner", "admin"].includes(org.role)) return "askOwner";
  return custom ? "custom" : "choose";
}

/** "$12": a planned price in its currency (Entitlements.priceText). */
export function priceText(p: Price): string {
  const v = p.amount_cents / 100, digits = p.amount_cents % 100 === 0 ? 0 : 2;
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency: p.currency, minimumFractionDigits: digits, maximumFractionDigits: digits }).format(v);
  } catch {
    return `${p.currency} ${v}`;
  }
}

const lor = (t: T, key: string, fallback: string) => { const s = t(key); return s === key ? fallback : s; };

type Opened = { org?: string; from: "account" | "lock" | "quota" };
const openers = new Set<(o: Opened) => void>();
/** PlansWindow.show: one plans panel at a time, over whatever is open. */
export function openPlans(o: Opened): void {
  track("plans_opened", { from: o.from });
  openers.forEach((f) => f(o));
}

export function PlansPanel({ t, org: wanted, close }: { t: T; org?: string; close: () => void }) {
  const [me, setMe] = useState<Account | null>(null);
  const [rights, setRights] = useState<GateRights | null>(null);
  const [orgId, setOrgId] = useState(wanted ?? "");
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [beta, setBeta] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [misfit, setMisfit] = useState<string[]>([]);
  const [confirm, setConfirm] = useState<Plan | null>(null);
  const [teamPlan, setTeamPlan] = useState<Plan | null>(null);
  const [teamName, setTeamName] = useState("");
  const [busy, setBusy] = useState(false);

  const status = () => account({ op: "status" }).then((a) => {
    if (a?.ok && a.account) setMe(a.account);
    if (a?.rights) { setRights(a.rights as GateRights); rememberRights(a.rights as GateRights); }
    if (!wanted && a?.account) setOrgId((o) => o || a.rights?.org || a.account!.default_org || a.account!.orgs[0]?.id || "");
  }, () => {});
  useEffect(() => {
    status();
    account({ op: "plans" }).then((a) => {
      if (a?.ok) {
        const v = a as unknown as { beta: boolean; plans: Plan[] };
        setBeta(v.beta); setPlans(v.plans);
      } else {
        setPlans([]);
        setError(t("plans.err", { e: a?.error ? t(a.error.key, a.error.args) : "" }));
      }
    }, (e) => { setPlans([]); setError(t("plans.err", { e: String(e) })); });
  }, []);

  const org = me?.orgs.find((o) => o.id.toLowerCase() === orgId.toLowerCase());
  const recordHere = rights && rights.org && rights.org.toLowerCase() === orgId.toLowerCase();
  const currentId = (recordHere ? rights.plan_id ?? null : null) ?? org?.plan ?? null;
  const custom = (recordHere && (rights.basis === "live" || rights.basis === "stale") && rights.plan_id === null)
    || (!!currentId && !!plans && plans.length > 0 && !plans.some((p) => p.id === currentId));
  const current = plans?.find((p) => p.id === currentId);
  const orgName = org ? (org.kind === "personal" ? t("plans.personal") : org.name) : "";
  const moduleLabel = (label: string) => {
    const id = (plans ?? []).flatMap((p) => [...p.included, ...p.missing]).find((i) => i.label === label)?.id ?? "";
    return id ? lor(t, "module." + id, label) : label;
  };
  const reset = () => { setError(""); setNote(""); setMisfit([]); };

  const choose = (p: Plan) => {
    setConfirm(null); reset(); setBusy(true);
    account({ op: "choose_plan", org: orgId, plan: p.id }).then((a) => {
      if (a?.ok) {
        track("plan_chosen", { plan: p.id, from: currentId ?? "none" });
        setNote(t("plans.done", { org: orgName, plan: p.name }));
        status();
      } else {
        const m = (a as unknown as { misfit?: string[] })?.misfit ?? [];
        setMisfit(m);
        setError(m.length ? t("plans.misfit", { plan: p.name }) : a?.error?.key === "account.err.askOwner" ? t("plans.askOwner") : a?.error ? t(a.error.key, a.error.args) : "");
      }
    }, (e) => setError(String(e))).finally(() => setBusy(false));
  };
  const startTeam = (p: Plan) => {
    if (!teamName.trim()) { setError(t("account.err.teamName")); return; }
    reset(); setBusy(true);
    account({ op: "start_team", name: teamName, plan: p.id }).then((a) => {
      if (a?.ok) {
        track("org_team_started", { plan: p.id });
        setTeamPlan(null); setTeamName(""); setNote(t("plans.team.done"));
        status();
      } else setError(t("plans.team.err", { e: a?.error ? t(a.error.key, a.error.args) : "" }));
    }, (e) => setError(t("plans.team.err", { e: String(e) }))).finally(() => setBusy(false));
  };
  const toConsole = () => {
    close();
    optional("pn_console_open", { next: "/plans?org=" + encodeURIComponent(orgId) }).catch(() => {});
  };

  const confirmText = (p: Plan) => {
    const ch = changes(current, p);
    const parts: string[] = [];
    if (ch.gained.length) parts.push(t("plans.confirm.gained", { list: ch.gained.map(moduleLabel).join(", ") }));
    if (ch.lost.length) parts.push(t("plans.confirm.lost", { list: ch.lost.map(moduleLabel).join(", ") }));
    parts.push(t(beta ? "plans.confirm.now" : "plans.confirm.nowPaid"));
    return parts;
  };

  const price = (p: Plan) => {
    if (!p.price) return <p><strong>{t("plans.free")}</strong></p>;
    const per = p.price.per === "seat_month" ? " " + t("plan.perSeat") : "";
    if (!beta) return <p>{priceText(p.price) + per}</p>;
    const zero = priceText({ ...p.price, amount_cents: 0 });
    return (
      <p aria-label={t("plans.priceBeta", { price: priceText(p.price) + per })}>
        <s className="muted">{priceText(p.price) + per}</s> {t("plan.free", { zero })}
      </p>
    );
  };

  const button = (p: Plan, a: PlanAction) => {
    switch (a) {
      case "current": return <p className="muted">{t("plans.youAreHere")}</p>;
      case "choose": return <button type="button" className="primary" disabled={busy} onClick={() => { reset(); setConfirm(p); }}>{t("plans.switch", { plan: p.name })}</button>;
      case "startTeam": return <button type="button" disabled={busy} onClick={() => { reset(); setTeamPlan(p); }}>{t("plans.startTeam", { plan: p.name })}</button>;
      case "askOwner": return <p className="muted">{t("plans.askOwner")}</p>;
      case "custom": return <button type="button" className="link" onClick={toConsole}>{t("plans.customRequest")}</button>;
    }
  };

  return (
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="h-plans" data-testid="plans">
      <section className="card">
        <h2 id="h-plans">{t("plans.window")}</h2>
        {me && me.orgs.length > 1 && (
          <label>{t("plans.for")}{" "}
            <select value={orgId} onChange={(e) => { setOrgId(e.target.value); reset(); setTeamPlan(null); }}>
              {me.orgs.map((o) => <option key={o.id} value={o.id}>{o.kind === "personal" ? t("plans.personal") : o.name}</option>)}
            </select>
          </label>
        )}
        {beta && <p><strong>{t("plan.beta")}</strong><br /><span className="muted">{t("plan.beta.note", { days: 30 })}</span></p>}
        {custom && <p className="muted" data-testid="plans-custom">{t("plans.custom")}</p>}
        {plans === null ? <p role="status">{t("plans.loading")}</p> : (
          <div className="row plan-cards">
            {plans.map((p) => {
              const a = planAction(org, currentId, custom, p);
              return (
                <article key={p.id} className={`card plan${a === "current" ? " current" : ""}`} data-testid={`plan-${p.id}`}>
                  <h3>{p.name} {a === "current" && <span className="badge">{t("plans.current")}</span>}</h3>
                  {price(p)}
                  {p.trial_days > 0 && <p className="muted">{t("plans.trial", { n: p.trial_days })}</p>}
                  {p.description && <p className="muted">{p.description}</p>}
                  <p className="muted">{t("account.plans.local")}</p>
                  <ul>
                    {p.included.map((i) => <li key={i.id}>{lor(t, "module." + i.id, i.label)}{i.level ? ` (${lor(t, "plans.level." + i.level, i.level)})` : ""}</li>)}
                    {p.missing.map((i) => <li key={i.id} className="muted" aria-label={t("plans.notIncluded") + ": " + lor(t, "module." + i.id, i.label)}>- {lor(t, "module." + i.id, i.label)}</li>)}
                  </ul>
                  {p.quotas.length > 0 && <ul>{p.quotas.map((q) => (
                    <li key={q.id}>{q.limit === null || q.limit < 0 ? t("plans.unlimited", { name: lor(t, "quota." + q.id, q.label) })
                      : t("plans.limit", { name: lor(t, "quota." + q.id, q.label), limit: q.id === "storage_mb" && q.limit >= 1000 ? `${(q.limit / 1000).toFixed(1)} GB` : q.id === "storage_mb" ? `${q.limit} MB` : String(q.limit) })}</li>
                  ))}</ul>}
                  {button(p, a)}
                </article>
              );
            })}
          </div>
        )}
        {confirm && (
          <div role="alertdialog" aria-labelledby="h-confirm" className="card" data-testid="plans-confirm">
            <h3 id="h-confirm">{t("plans.confirm.q", { org: orgName, plan: confirm.name })}</h3>
            {confirmText(confirm).map((x) => <p key={x}>{x}</p>)}
            <button type="button" className="primary" onClick={() => choose(confirm)}>{t("plans.confirm.go")}</button>{" "}
            <button type="button" onClick={() => setConfirm(null)}>{t("common.cancel")}</button>
          </div>
        )}
        {teamPlan && (
          <form className="card" data-testid="plans-team" onSubmit={(e) => { e.preventDefault(); startTeam(teamPlan); }}>
            <h3>{t("plans.startTeam", { plan: teamPlan.name })}</h3>
            <p className="muted">{t("plans.team.sub")}</p>
            <label>{t("plans.team.name")} <input value={teamName} maxLength={100} onChange={(e) => setTeamName(e.target.value)} /></label>{" "}
            <button type="submit" className="primary" disabled={busy || !teamName.trim()}>{t("plans.team.create")}</button>{" "}
            <button type="button" className="link" onClick={() => setTeamPlan(null)}>{t("common.cancel")}</button>
          </form>
        )}
        {note && <p className="note" role="status" data-testid="plans-note">{note}</p>}
        {error && (
          <div className="error" role="alert" data-testid="plans-error">
            <p>{error}</p>
            {misfit.length > 0 && <ul>{misfit.map((m) => <li key={m}>{m}</li>)}</ul>}
          </div>
        )}
        <p className="row">
          <button type="button" className="link" title={t("plans.console.help")} onClick={toConsole}>{t("plans.console")}</button>
          <button type="button" onClick={close}>{t("common.close")}</button>
        </p>
      </section>
    </div>
  );
}

const ICON: Record<string, string> = { plan: "🔒", quota: "⛔", warn: "⚠" };

/** LockedModuleView: why the entry is closed and what to do (sign in, request the plan, compare plans, own key). */
export function LockedPanel({ t, lang, l, signedIn, close, goSettings }: {
  t: T; lang: string; l: Locked; signedIn: boolean; close: () => void; goSettings: (tab?: string) => void;
}) {
  const s = l.state;
  const what = lor(t, `account.module.${l.module}.what`, t(`module.${l.module}.what`));
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="h-locked" data-testid="module-locked">
      <section className="card">
        <h2 id="h-locked"><span aria-hidden="true">{ICON[s.kind]}</span> {t(`module.${l.module}`)}</h2>
        <p className="muted">{what}</p>
        {s.kind === "plan" && (
          <>
            <p><strong>{planName(s.required) ? t("lock.plan", { plan: planName(s.required)! }) : t("lock.planHigher")}</strong></p>
            {!signedIn ? <button type="button" className="primary" onClick={() => { close(); goSettings("account"); }}>{t("lock.signIn")}</button>
              : l.org && s.canRequest ? <button type="button" className="primary" onClick={() => { close(); openPlans({ org: l.org, from: "lock" }); }}>
                {planName(s.required) ? t("lock.request", { plan: planName(s.required)! }) : t("lock.requestAny")}</button>
              : l.org ? <><button type="button" onClick={() => { close(); openPlans({ org: l.org, from: "lock" }); }}>{t("plans.compare")}</button> <span className="muted">{t("lock.askOwner")}</span></>
              : <p className="muted">{t("lock.askOwner")}</p>}
          </>
        )}
        {(s.kind === "quota" || s.kind === "warn") && (
          <>
            <p>{quotaLine(s.id, s.quota, t, lang)}</p>
            {s.id === "tip_minutes" && <button type="button" onClick={() => { close(); goSettings("ai"); }}>{t("lock.ownKey")}</button>}{" "}
            {l.org && <button type="button" className="link" onClick={() => { close(); openPlans({ org: l.org, from: "quota" }); }}>{t("lock.askMore")}</button>}
          </>
        )}
        <p><button type="button" onClick={close}>{t("common.close")}</button></p>
      </section>
    </div>
  );
}

/** Mounted once in the window: shows the locked panel a gate asks for, and the plans panel. */
export function GateHost({ t, lang, goSettings }: { t: T; lang: string; goSettings: (tab?: string) => void }) {
  const [locked, setLocked] = useState<Locked | null>(null);
  const [plans, setPlans] = useState<Opened | null>(null);
  const [signedIn, setSignedIn] = useState(true);
  useEffect(() => {
    const off = onLocked((l) => {
      setLocked(l);
      if (l) account({ op: "rights" }).then((a) => setSignedIn(a?.rights?.basis !== "signedOut"), () => {});
    });
    const f = (o: Opened) => { setLocked(null); setPlans(o); };
    openers.add(f);
    // a tick in the call window the plan keeps closed: the shell asks for the same panel here
    const un = listen<{ module: string; level?: string }>("pn://module-locked", (e) => { allow(e.payload.module, e.payload.level).catch(() => {}); });
    return () => { off(); openers.delete(f); un.then((u) => u(), () => {}); };
  }, []);
  // G7: the Mac's screens module_lock and plans
  const over = plans ? "plans" : locked ? "modulelock" : null;
  useEffect(() => (over ? overlayView(over) : undefined), [over]);
  return (
    <>
      {locked && <LockedPanel t={t} lang={lang} l={locked} signedIn={signedIn} close={() => setLocked(null)} goSettings={goSettings} />}
      {plans && <PlansPanel t={t} org={plans.org} close={() => setPlans(null)} />}
    </>
  );
}
