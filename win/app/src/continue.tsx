// W15 (parity A16, PB-130): Continue call. The last ended call can be continued with live tips for 60 minutes while no
// other call started; the core (livetips_m0.resumable_call, `pn_continue_offer`) decides, this only shows the button.
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { usePageTimer } from "./pagetimer";

export type ContinueOffer = { file: string; title: string; until: string; parts: number };

/** The transcript's file name of a path (the call page's id). */
export const baseName = (p: string) => p.split(/[\\/]/).pop() ?? p;

/** "11:00" of the offer's ISO time. */
export const hhmm = (iso: string) => iso.slice(11, 16);

/** The button on Home (no `id`) or on the call page of the call `id` (only that call's page shows it). */
export function ContinueButton({ c, id }: { c: Ctx; id?: string }) {
  const { t } = c;
  const [o, setO] = useState<ContinueOffer | null>(null);
  useEffect(() => {
    let on = true;
    const read = () => optional<ContinueOffer | null>("pn_continue_offer").then((r) => { if (on) setO(r.available ? r.value : null); }, () => {});
    const un = listen("pn://continue-offer", read);
    return () => { on = false; un.then((f) => f()).catch(() => {}); };
  }, []);
  // W15 (H14a): the 60 s look is a page timer (slower on battery, paused while hidden)
  usePageTimer(() => { optional<ContinueOffer | null>("pn_continue_offer").then((r) => setO(r.available ? r.value : null), () => {}); }, 60000);
  if (!o || c.call || (id !== undefined && baseName(o.file) !== id)) return null;
  const tip = t("continue.tooltip", { title: o.title, time: hhmm(o.until) });
  return (
    <p className="row" data-testid="continue">
      <button type="button" title={tip} onClick={() => c.continueCall(o.title)}>{t("continue.button")}</button>
      <span className="muted">{tip}</span>
    </p>
  );
}
