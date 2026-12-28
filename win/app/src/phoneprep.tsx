// H22 (PB-453, the Mac's ServerPrepNotice.swift): "A preparation from the phone exists" with Open, on the Up next rows
// and on the call's page. The shell keeps the server's list from its poll (phoneprep.rs) and the core decides which item
// shows it (livetips_m0.phone_prep notices: the event's key or the call's server id, hidden once this PC prepared the
// call later). Open shows the phone app's page in the browser; nothing is imported into this PC's sheet.
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";
import { optional } from "./optional";

/** One place a notice may show: an Up next row (its calendar uid and start) or a call page (its server id). */
export type NoticeItem = { id: string; uid?: string; start?: string; title?: string; call_id?: string };

/** The Open address of each item that shows the line (by item id); empty while the server made nothing. */
export function usePhonePreps(items: NoticeItem[]): Record<string, string> {
  const [shown, setShown] = useState<Record<string, string>>({});
  const [told, setTold] = useState(0);
  const sig = JSON.stringify(items);
  useEffect(() => {
    // the shell says when the server's list changed (a poll every 10 s at most, only with Show my calls on the phone on)
    const off = listen("pn://phone-preps", () => setTold((n) => n + 1)).catch(() => null);
    return () => { off.then((f) => f?.(), () => {}); };
  }, []);
  useEffect(() => {
    if (!items.length) { setShown({}); return; }
    let live = true;
    optional<Record<string, string>>("pn_phone_prep_notices", { items }).then((r) => {
      if (live) setShown(r.available && r.value && typeof r.value === "object" ? r.value : {});
    }, () => {});
    return () => { live = false; };
  }, [sig, told]); // eslint-disable-line react-hooks/exhaustive-deps
  return shown;
}

export function PhonePrepLine({ t, url, report }: { t: T; url: string; report: (what: string, e: unknown) => void }) {
  return (
    <p className="muted" data-testid="phoneprep-line">
      {t("phoneprep.serverExists")}{" "}
      <button type="button" className="link" title={t("phoneprep.open.help")}
        onClick={() => { optional("pn_phone_prep_open", { url }).catch((e) => report("problem.upnext", e)); }}>
        {t("phoneprep.open")}
      </button>
    </p>
  );
}

/** The call page's line: matched by the call's id on the server. */
export function CallPhonePrep({ t, serverId, title, start, report }: { t: T; serverId: string; title: string; start?: string; report: (what: string, e: unknown) => void }) {
  const shown = usePhonePreps([{ id: "page", call_id: serverId, title, ...(start ? { start } : {}) }]);
  return shown.page ? <PhonePrepLine t={t} url={shown.page} report={report} /> : null;
}
