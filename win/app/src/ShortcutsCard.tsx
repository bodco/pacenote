// B9: the Settings card with the call's shortcuts. Kept apart from screens.tsx so the screens stay small.
import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Ctx } from "./ctx";
import { optional } from "./optional";
import { accelOf, asRefusal, modifierOf, refusalText, type Mod, type ShortcutRow } from "./shortcuts";

export function ShortcutsCard({ c }: { c: Ctx }) {
  const { t } = c;
  const [rows, setRows] = useState<ShortcutRow[] | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ text: string; bad: boolean } | null>(null);
  const held = useRef(new Set<Mod>());

  useEffect(() => {
    optional<ShortcutRow[]>("pn_shortcuts").then((r) => setRows(r.available ? r.value : null), () => setRows(null));
  }, []);

  const save = (name: string, accel: string) => {
    setEditing(null);
    invoke<ShortcutRow[]>("pn_shortcut_set", { name, accel }).then(
      (r) => {
        setRows(r);
        setMsg({ text: t("settings.keys.saved", { key: accel }), bad: false });
      },
      (e) => setMsg({ text: refusalText(t, asRefusal(e), accel), bad: true }),
    );
  };

  useEffect(() => {
    if (!editing) return;
    held.current.clear();
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      const mod = modifierOf(e.code);
      if (mod) {
        held.current.add(mod);
        return;
      }
      if (e.code === "Escape" && held.current.size === 0 && !e.ctrlKey && !e.altKey && !e.metaKey) {
        setEditing(null);
        return;
      }
      const accel = accelOf(e, held.current);
      if (accel) save(editing, accel);
    };
    const onUp = (e: KeyboardEvent) => {
      const mod = modifierOf(e.code);
      if (mod) held.current.delete(mod);
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("keyup", onUp, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("keyup", onUp, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing]);

  if (!rows) return null;
  return (
    <section className="card" aria-labelledby="h-keys" data-testid="shortcuts">
      <h2 id="h-keys">{t("settings.keys.title")}</h2>
      <p className="muted">{t("settings.keys.note")}</p>
      {rows.map((r) => (
        <div className="row" key={r.name}>
          <span style={{ flex: "1 1 180px" }}>{t(`settings.keys.${r.name}`)}</span>
          {editing === r.name ? (
            <strong aria-live="polite">{t("settings.keys.press")}</strong>
          ) : (
            <kbd aria-label={`${t(`settings.keys.${r.name}`)}: ${r.accel}`}>{r.accel}</kbd>
          )}
          <button onClick={() => { setMsg(null); setEditing(editing === r.name ? null : r.name); }}>{t("settings.keys.change")}</button>
          {r.accel !== r.default && <button onClick={() => save(r.name, r.default)}>{t("settings.keys.default")}</button>}
        </div>
      ))}
      <div aria-live="polite">{msg && <p className={msg.bad ? "bad" : "muted"}>{msg.text}</p>}</div>
    </section>
  );
}
