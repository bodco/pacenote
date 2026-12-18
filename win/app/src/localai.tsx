// W12 (parity B16, F5): Settings > Local AI. What runs on this computer, picked by its hardware in the core
// (livetips_m0.local_ai): the built-in embedding engine (bge-m3 on ONNX Runtime) and Ollama. Nothing starts here.
import { useEffect, useState } from "react";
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
      <button onClick={load}>{t("localai.check")}</button>
    </section>
  );
}
