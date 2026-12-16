// W4 skeleton: which line this is, where its data lives, and the speech model of the Python core (first-run test).
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { describeChoice, lagsBehind, type Choice } from "./choice";
import { describeTodo, parseProgress, progressLabel, type Progress, type Status } from "./setup";

type Line = { line: string; productName: string; identifier: string; api: string };
type Core = { python: string; root: string; source: string };
type Overview = { line: Line; dataDir: string; core: Core | null; coreError: string | null; setup: Status | null };

const box: React.CSSProperties = { border: "1px solid #E6E8ED", borderRadius: 8, padding: "12px 16px", marginBottom: 12 };

export function App() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);

  const refresh = () =>
    invoke<Choice>("pn_speech_model").then(setChoice, (e) => setErr(String(e)));

  const load = () =>
    invoke<Overview>("pn_overview").then(
      (o) => {
        setOv(o);
        if (o.core && o.setup?.ready !== false) refresh();
      },
      (e) => setErr(String(e)),
    );

  useEffect(() => {
    load();
    const un3 = listen<{ text: string }>("pn://setup-line", (e) => {
      const p = parseProgress(e.payload.text);
      if (p) setProgress(p);
      else {
        setStep(e.payload.text);
        setProgress(null); // a new step: the last step's bar does not hang on
      }
    });
    const un4 = listen<{ ok: boolean; error: string | null }>("pn://setup-done", (e) => {
      setInstalling(false);
      setProgress(null);
      if (!e.payload.ok) setErr(e.payload.error || "The install stopped");
      load();
    });
    const un1 = listen<{ text: string }>("pn://bench-line", (e) => setLines((l) => [...l, e.payload.text]));
    const un2 = listen<{ ok: boolean; error: string | null }>("pn://bench-done", (e) => {
      setBusy(false);
      if (!e.payload.ok) setErr(e.payload.error || "The speed test stopped");
      refresh();
    });
    const install = () => {
    setErr(null);
    setStep(null);
    setInstalling(true);
    invoke("pn_setup").catch((e) => {
      setInstalling(false);
      setErr(String(e));
    });
  };

  const needsSetup = ov?.setup != null && !ov.setup.ready;

  return () => {
      un1.then((f) => f());
      un2.then((f) => f());
      un3.then((f) => f());
      un4.then((f) => f());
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

  const install = () => {
    setErr(null);
    setStep(null);
    setInstalling(true);
    invoke("pn_setup").catch((e) => {
      setInstalling(false);
      setErr(String(e));
    });
  };

  const needsSetup = ov?.setup != null && !ov.setup.ready;

  return (
    <main style={{ font: "14px/1.45 system-ui, sans-serif", color: "#1C1D21", padding: 20 }}>
      <h1 style={{ fontSize: 20, margin: "0 0 12px" }}>{ov?.line.productName ?? "Pacenote"}</h1>
      {ov && (
        <section style={box}>
          <div>Data folder: {ov.dataDir}</div>
          <div>Server: {ov.line.api || "off"}</div>
        </section>
      )}
      {ov?.setup && (needsSetup || installing) && (
        <section style={box}>
          <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>Speech engine</h2>
          <p>{describeTodo(ov.setup)}</p>
          <button disabled={installing} onClick={install}>
            {installing ? "Installing..." : ov.core ? "Update the speech engine" : "Install the speech engine"}
          </button>
          {installing && step && <p data-testid="setup-step">{step}</p>}
          {installing && progress && <p>{progressLabel(progress)}</p>}
        </section>
      )}
      <section style={box}>
        <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>Speech model</h2>
        {ov && !ov.core && !needsSetup && <p>{ov.coreError}</p>}
        {choice && <p data-testid="choice">{describeChoice(choice)}</p>}
        {lagsBehind(lines) && <p>This computer is slower than live speech: the transcript will lag behind during calls.</p>}
        <button disabled={!ov?.core || busy || installing || needsSetup} onClick={measure}>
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
