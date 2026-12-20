// W12 (parity B16, F5): Settings > Local AI. What runs on this computer, picked by its hardware in the core
// (livetips_m0.local_ai): the built-in embedding engine (bge-m3 on ONNX Runtime) and Ollama. W15 (B16): Install
// downloads the bge-m3 model (pn_local_ai_install, each file checked against its SHA-256); the engine starts when a
// call needs it (embed.rs).
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { optional } from "./optional";
import type { T } from "./i18n";

export type LocalRow = {
  id: "embed" | "llm" | "tips";
  state: string;
  backend?: string;
  best?: string;
  threads?: number;
  models?: string[];
};
export type LocalAi = { hardware: { cores: number; ram_gb: number | null; providers: string[] }; rows: LocalRow[] };

const BACKEND: Record<string, string> = { cpu: "CPU", cuda: "NVIDIA CUDA", directml: "DirectML", openvino: "OpenVINO", coreml: "CoreML" };

export function rowText(t: T, r: LocalRow): string {
  if (r.id === "embed") {
    const head = t(`localai.embed.${r.state}`, { backend: BACKEND[r.backend ?? "cpu"] ?? r.backend ?? "CPU", threads: r.threads ?? 1 });
    return r.best && r.best !== r.backend ? `${head} ${t("localai.embed.best", { best: BACKEND[r.best] ?? r.best })}` : head;
  }
  if (r.id === "llm") {
    return r.state === "running"
      ? t("localai.llm.running", { models: r.models?.length ? r.models.join(", ") : t("localai.llm.noModels") })
      : t(`localai.llm.${r.state}`);
  }
  return t("localai.tips");
}

export function LocalAiCard({ t }: { t: T }) {
  const [info, setInfo] = useState<LocalAi | null | undefined>(undefined);
  const [err, setErr] = useState<string | null>(null);
  const load = () => {
    setErr(null);
    optional<LocalAi>("pn_local_ai").then((r) => setInfo(r.available ? r.value : null), (e) => { setInfo(null); setErr(String(e)); });
  };
  useEffect(load, []);
  const [line, setLine] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const offs = [
      listen<{ text: string }>("pn://localai-line", (e) => {
        const m = /^PROGRESS (\d+) (\d+)/.exec(e.payload.text);
        setLine(m ? t("localai.install.progress", { pct: Math.floor((100 * Number(m[1])) / Math.max(1, Number(m[2]))) }) : e.payload.text);
      }),
      listen<{ ok: boolean; error: string | null }>("pn://localai-done", (e) => {
        setBusy(false);
        setLine(e.payload.ok ? "" : t("localai.install.failed", { why: e.payload.error ?? "" }));
        load();
      }),
    ];
    return () => offs.forEach((p) => p.then((off) => off(), () => {}));
  }, []);
  const install = () => {
    setBusy(true);
    setLine(t("localai.install.starting"));
    optional<null>("pn_local_ai_install").then((r) => { if (!r.available) setBusy(false); }, (e) => { setBusy(false); setLine(String(e)); });
  };
  const missing = info?.rows.some((r) => r.id === "embed" && r.state === "model_missing");
  if (info === null && !err) return null;
  return (
    <section className="card" aria-labelledby="h-localai" data-testid="localai-card">
      <h2 id="h-localai">{t("localai.title")}</h2>
      {info === undefined && <p className="muted">{t("account.loading")}</p>}
      {err && <p className="error">{t("localai.error")}</p>}
      {info && (
        <>
          <p className="muted">{t("localai.hardware", { cores: info.hardware.cores, ram: info.hardware.ram_gb ?? "?" })}</p>
          <ul>
            {info.rows.map((r) => <li key={r.id} data-testid={`localai-${r.id}`}>{rowText(t, r)}</li>)}
          </ul>
        </>
      )}
      {(missing || busy) && (
        <p className="row">
          <button type="button" disabled={busy} onClick={install} data-testid="localai-install">{t("localai.install")}</button>
          <span className="muted" aria-live="polite">{line || t("setup.step.localai.why")}</span>
        </p>
      )}
      {!missing && !busy && line && <p className="error">{line}</p>}
      <button onClick={load}>{t("localai.check")}</button>
    </section>
  );
}
