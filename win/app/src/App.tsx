// W4 skeleton: which line this is, where its data lives, and the speech model of the Python core (first-run test).
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { describeChoice, lagsBehind, type Choice } from "./choice";
import { audioWarning, elapsed, lagLine, qualityLine, stateLabel, type CallView, type Quality } from "./call";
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
  const [title, setTitle] = useState("");
  const [meLang, setMeLang] = useState("en");
  const [call, setCall] = useState<CallView | null>(null);
  const [inCall, setInCall] = useState(false);
  const [ending, setEnding] = useState(false);
  const [lastFile, setLastFile] = useState<string | null>(null);
  const [quality, setQuality] = useState<Quality | null>(null);
  const [notes, setNotes] = useState<{ ok: boolean; path: string | null; error: string | null } | null>(null);
  const [now, setNow] = useState(Date.now());
  const [hasKey, setHasKey] = useState<boolean | null>(null);
  const [keyDraft, setKeyDraft] = useState("");
  const [upd, setUpd] = useState<{ enabled: boolean; current: string; available: string | null } | null>(null);
  const [updBusy, setUpdBusy] = useState(false);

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
    invoke<boolean>("pn_key_status").then(setHasKey, () => setHasKey(false));
    invoke<CallView | null>("pn_call_state").then((v) => {
      if (v) {
        setInCall(true);
        setCall(v);
      }
    });
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const un5 = listen<CallView>("pn://call-status", (e) => {
      setInCall(true);
      setCall(e.payload);
    });
    const un6 = listen<{ ok: boolean; file: string; error: string | null }>("pn://call-done", (e) => {
      setInCall(false);
      setEnding(false);
      setCall(null);
      setLastFile(e.payload.file || null);
      if (!e.payload.ok) setErr(e.payload.error || "The recorder stopped");
    });
    const un7 = listen<{ ok: boolean; path: string | null; error: string | null }>("pn://call-notes", (e) => setNotes(e.payload));
    const un8 = listen<Quality>("pn://call-quality", (e) => setQuality(e.payload));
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
    return () => {
      un1.then((f) => f());
      un2.then((f) => f());
      un3.then((f) => f());
      un4.then((f) => f());
      un5.then((f) => f());
      un6.then((f) => f());
      un7.then((f) => f());
      un8.then((f) => f());
      clearInterval(tick);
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

  const startCall = () => {
    setErr(null);
    setLastFile(null);
    setNotes(null);
    setQuality(null);
    setInCall(true);
    invoke("pn_call_start", { args: { title, meLang, uiLang: "en" } }).catch((e) => {
      setInCall(false);
      setErr(String(e));
    });
  };

  const openCall = (what: "notes" | "folder") => {
    invoke("pn_open_call", { what }).catch((e) => setErr(String(e)));
  };

  const endCall = () => {
    setEnding(true);
    invoke("pn_call_stop").catch((e) => {
      setEnding(false);
      setErr(String(e));
    });
  };

  const saveKey = () => {
    setErr(null);
    invoke("pn_key_set", { key: keyDraft }).then(
      () => {
        setKeyDraft("");
        setHasKey(true);
      },
      (e) => setErr(String(e)),
    );
  };

  const clearKey = () => invoke("pn_key_clear").then(() => setHasKey(false), (e) => setErr(String(e)));

  const checkUpdate = () => {
    setErr(null);
    setUpdBusy(true);
    invoke<{ enabled: boolean; current: string; available: string | null }>("pn_update_check").then(
      (u) => { setUpd(u); setUpdBusy(false); },
      (e) => { setErr(String(e)); setUpdBusy(false); },
    );
  };

  const installUpdate = () => {
    setUpdBusy(true);
    invoke("pn_update_install").catch((e) => { setErr(String(e)); setUpdBusy(false); });
  };

  const canStart = !!ov?.core && !needsSetup && !installing && !busy && !inCall && title.trim().length > 0;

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
        <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>Call</h2>
        {!inCall && (
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <input aria-label="Call title" placeholder="Call title, e.g. Weekly sync with Mike" value={title}
              onChange={(e) => setTitle(e.target.value)} style={{ flex: "1 1 240px", padding: 6 }} />
            <select aria-label="Your language" value={meLang} onChange={(e) => setMeLang(e.target.value)}>
              <option value="en">I speak English</option>
              <option value="uk">I speak Ukrainian</option>
            </select>
            <button disabled={!canStart} onClick={startCall}>Start call</button>
          </div>
        )}
        {inCall && (
          <div data-testid="call">
            <p>
              <b>{call ? stateLabel(call) : "Starting"}</b>
              {call?.startedAt && call.state === "recording" ? ` ${elapsed(call.startedAt, now)}` : ""}
              {call ? `, ${call.lines} lines` : ""}
            </p>
            {call && lagLine(call) && <p>{lagLine(call)}</p>}
            {call && audioWarning(call) && <p style={{ color: "#B54708" }}>{audioWarning(call)}</p>}
            {call?.errors.map((e) => <p key={e} style={{ color: "#B42318" }}>{e}</p>)}
            <button disabled={ending} onClick={endCall}>{ending ? "Ending..." : "End call"}</button>
          </div>
        )}
        {quality && !inCall && <p data-testid="quality"><b>{qualityLine(quality)}</b></p>}
        {lastFile && <p data-testid="last-file">Transcript: {lastFile}</p>}
        {lastFile && !inCall && (
          <p>
            <button disabled={!notes?.ok} onClick={() => openCall("notes")}>Open notes</button>{" "}
            <button onClick={() => openCall("folder")}>Open folder</button>
          </p>
        )}
        {notes && !notes.ok && !notes.error && <p>Writing the notes of the call...</p>}
        {notes?.ok && notes.path && <p data-testid="notes">Notes: {notes.path}</p>}
        {notes?.error && <p style={{ color: "#B42318" }}>{notes.error}</p>}
        {hasKey === false && !inCall && <p>Tips need your Claude API key (below). Without it the call is transcribed only.</p>}
      </section>
      <section style={box}>
        <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>Claude API key</h2>
        {hasKey ? (
          <p>
            Saved in Windows Credential Manager for this computer. <button onClick={clearKey}>Remove</button>
          </p>
        ) : (
          <div style={{ display: "flex", gap: 8 }}>
            <input type="password" aria-label="Claude API key" placeholder="sk-ant-..." value={keyDraft} autoComplete="off"
              onChange={(e) => setKeyDraft(e.target.value)} style={{ flex: 1, padding: 6 }} />
            <button disabled={!keyDraft.trim()} onClick={saveKey}>Save</button>
          </div>
        )}
      </section>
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
      <section style={box}>
        <h2 style={{ fontSize: 15, margin: "0 0 8px" }}>Updates</h2>
        {upd && !upd.enabled && <p>This build does not update itself (version {upd.current}).</p>}
        {upd?.enabled && !upd.available && <p>Version {upd.current} is the latest.</p>}
        {upd?.available && (
          <p>
            Version {upd.available} is ready.{" "}
            <button disabled={updBusy || inCall} onClick={installUpdate}>{updBusy ? "Installing..." : "Install and restart"}</button>
          </p>
        )}
        {!upd?.available && <button disabled={updBusy} onClick={checkUpdate}>{updBusy ? "Checking..." : "Check for updates"}</button>}
      </section>
      {err && <p style={{ color: "#B42318" }}>{err}</p>}
    </main>
  );
}
