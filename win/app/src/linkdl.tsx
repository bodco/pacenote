// W15 (parity A17): the optional Link downloader (yt-dlp, the Mac's component `link_downloader`): one row with its
// state and Install, Update or Remove. The shell downloads the version this build pins and refuses any other checksum
// (`pn_linkdl`, `pn_linkdl_change`); "old" is a version an earlier build installed, replaced by Update.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Ctx } from "./ctx";
import { optional } from "./optional";

export type LinkDl = { state: "missing" | "installed" | "old"; version: string; sizeMb: number };

/** The row; `on` hears the state, null on a build without the downloader. */
export function LinkDownloader({ c, on }: { c: Ctx; on: (s: LinkDl | null) => void }) {
  const { t } = c;
  const [info, setInfo] = useState<LinkDl | null>(null);
  const [busy, setBusy] = useState(false);
  const [line, setLine] = useState("");
  const show = (s: LinkDl | null) => { setInfo(s); on(s); };
  useEffect(() => {
    optional<LinkDl>("pn_linkdl").then((r) => show(r.available ? r.value : null), () => show(null));
    const un = listen<{ text: string }>("pn://linkdl-line", (e) => {
      const m = /^PROGRESS (\d+) (\d+)/.exec(e.payload.text);
      if (m) setLine(t("localai.install.progress", { pct: Math.floor((100 * Number(m[1])) / Math.max(1, Number(m[2]))) }));
    });
    return () => { un.then((f) => f()).catch(() => {}); };
  }, []);
  if (!info) return null;
  const change = (remove: boolean) => {
    setBusy(true);
    setLine(remove ? "" : t("localai.install.starting"));
    invoke<LinkDl["state"]>("pn_linkdl_change", { remove })
      .then((state) => { setLine(""); show({ ...info, state }); }, (e) => setLine(t("w15.linkdl.failed", { why: String(e) })))
      .finally(() => setBusy(false));
  };
  return (
    <div className="row" data-testid="linkdl">
      <span className="muted">
        {t("comp.name.link")}: {t(info.state === "installed" ? "comp.installedV" : `w15.linkdl.${info.state}`, { v: info.version, mb: info.sizeMb })}
      </span>
      {info.state !== "installed" && (
        <button type="button" disabled={busy || !!c.call} onClick={() => change(false)}>{t(info.state === "old" ? "w15.linkdl.update" : "comp.install")}</button>
      )}
      {info.state !== "missing" && <button type="button" disabled={busy || !!c.call} onClick={() => change(true)}>{t("w15.linkdl.remove")}</button>}
      <span className="muted" aria-live="polite">{line}</span>
    </div>
  );
}
