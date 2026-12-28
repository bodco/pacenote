// C10: a change made on the phone or by a colleague came to this computer (`pn://calls-pulled`, pull.rs). The parts of the
// window that show tasks, decisions, risks or notes read them again.
import { useEffect, useRef } from "react";
import { listen } from "@tauri-apps/api/event";
import { optional } from "./optional";

/** `take` runs when calls changed; with `id` only when that call did. */
export function usePulled(take: () => void, id?: string) {
  const f = useRef(take);
  f.current = take;
  useEffect(() => {
    const off = listen<string[]>("pn://calls-pulled", (e) => { if (!id || e.payload.includes(id)) f.current(); });
    return () => { off.then((x) => x(), () => {}); };
  }, [id]);
}

/** Asks for the changes now: `manual` is Refresh, else a window part that opens (never closer than 5 s to the last one). */
export const askPull = (manual = false) => { optional("pn_pull", { manual }).catch(() => {}); };
