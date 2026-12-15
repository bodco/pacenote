// W4 skeleton: which line this is, where its data lives, and the speech model of the Python core (first-run test).
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { describeChoice, lagsBehind, type Choice } from "./choice";

type Line = { line: string; productName: string; identifier: string; api: string };
type Core = { python: string; root: string; source: string };
type Overview = { line: Line; dataDir: string; core: Core | null; coreError: string | null };

const box: React.CSSProperties = { border: "1px solid #E6E8ED", borderRadius: 8, padding: "12px 16px", marginBottom: 12 };

export function App() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const refresh = () =>
    invoke<Choice>("pn_speech_model").then(setChoice, (e) => setErr(String(e)));

  useEffect(() => {
    invoke<Overview>("pn_overview").then(
      (o) => {
        setOv(o);
        if (o.core) refresh();
      },
      (e) => setErr(String(e)),
    );
    const un1 = listen<{ text: string }>("pn://bench-line", (e) => setLines((l) => [...l, e.payload.text]));
    const un2 = listen<{ ok: boolean; error: string | null }>("pn://bench-done", (e) => {
      setBusy(false);
      if (!e.payload.ok) setErr(e.payload.error || "The speed test stopped");
      refresh();
    });
    return () => {
      un1.then((f) => f());
      un2.then((f) => f());
    };
  }, []);

  const measure = () => {
    setErr(null);
    setLines([]);
    setBusy(true);
    invoke("pn_bench").catch((e) => {
      setBusy(false);
      setErr(String(e));
    });
  };

  return (
    <main style={{ font: "14px/1.45 system-ui, sans-serif", color: "#1C1D21", padding: 20 }}>
      <h1 style={{ fontSize: 20, margin: "0 0 12px" }}>{ov?.line.productName ?? "Pacenote"}</h1>
      {ov && (
        <section style={box}>
          <div>Data folder: {ov.dataDir}</div>
          <div>Server: {ov.line.api || "off"}</div>
        </section>
      )}
      <section style={box}>
        <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>Speech model</h2>
        {ov && !ov.core && <p>{ov.coreError}</p>}
        {choice && <p data-testid="choice">{describeChoice(choice)}</p>}
        {lagsBehind(lines) && <p>This computer is slower than live speech: the transcript will lag behind during calls.</p>}
        <button disabled={!ov?.core || busy} onClick={measure}>
          {busy ? "Measuring..." : "Run the speed test"}
        </button>
        {lines.length > 0 && (
          <pre style={{ whiteSpace: "pre-wrap", background: "#F6F7F9", padding: 8, borderRadius: 6 }}>{lines.join("\n")}</pre>
        )}
      </section>
      {err && <p style={{ color: "#B42318" }}>{err}</p>}
    </main>
  );
}
