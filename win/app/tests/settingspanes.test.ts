// PB-404: the table of Settings pages (the Mac's groups and order) and the list of settings: nothing changes its default or
// disappears. Example people: Mike, Emily.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { translator } from "../src/i18n";
import { DEFAULT_PANE, EMPTY_PANES, ENTRIES, GROUPS, PANES, SCHEMA_WITHOUT_CONTROL, parseTarget, paneTitleKey, searchEntries, shownPanes } from "../src/settingspanes";

const schema = JSON.parse(readFileSync(new URL("../../../rules/settings.schema.json", import.meta.url), "utf8")) as { properties: Record<string, { default?: unknown }> };
const t = translator("en");
const tUk = translator("uk");

/** The defaults of settings.schema.json as they were when PB-404 started: a move of a control never changes one. */
const DEFAULTS: Record<string, unknown> = {
  uiLanguage: "en", appearance: "system", appearanceStyle: "broadsheet", appearanceStyleVolyaPass: true, appearanceStyleDaybookPass: true,
  tipFrequency: "normal", agreementCheck: true, hedgeEnabled: true, answerAny: true, speakersEnabled: true, stealthDefault: true,
  tipsWindowMode: "window", floatingCallControls: true, threadWeb: true, nameAliases: [], budget: {}, providerBudgets: {}, callAgent: {},
  localAI: {}, consentSay: false,
  consentTextEN: "Hi all, a note-taking assistant on my computer transcribes this call for my notes. Tell me if you would rather I turn it off.",
  consentTextUK: "Привіт усім, помічник на моєму комп'ютері транскрибує цей дзвінок для моїх нотаток. Скажіть, якщо краще його вимкнути.",
  usageLog: true, shareUsage: true, shareQuality: true, analysisAuto: null, qualityEveryCall: false, hotkeys: {}, startAtLogin: false,
};

describe("the menu of groups", () => {
  it("has the Mac's groups and the Mac's order", () => {
    expect(GROUPS.map((g) => g.key)).toEqual(["settings.group.you", "settings.group.calls", "settings.group.connect", "settings.group.more"]);
    expect(GROUPS.map((g) => g.ids)).toEqual([
      ["account", "team", "general"],
      ["projects", "storage", "sheet", "recording", "transcription"],
      ["integrations", "ai"],
      ["modules", "components", "usage", "help", "about"],
    ]);
    expect(DEFAULT_PANE).toBe("general");
  });

  it("names every page and group in both languages, with the Mac's words", () => {
    for (const g of GROUPS) { expect(t(g.key)).not.toBe(g.key); expect(tUk(g.key)).not.toBe(g.key); }
    for (const id of PANES) { expect(t(paneTitleKey(id)), id).not.toBe(paneTitleKey(id)); expect(tUk(paneTitleKey(id)), id).not.toBe(paneTitleKey(id)); }
    expect(t("settings.group.connect")).toBe("Connections");
    expect(t(paneTitleKey("storage"))).toBe(t("storage.pane.title"));
    expect(t(paneTitleKey("recording"))).toBe("Call recording");
  });

  it("hides Team from everyone but a team lead, and the pages with nothing of the Windows app in them", () => {
    const all = (team: boolean) => GROUPS.flatMap((g) => shownPanes(g.ids, { team }));
    expect(all(false)).not.toContain("team");
    expect(all(true)).toContain("team");
    for (const id of EMPTY_PANES) expect(all(true)).not.toContain(id);
    expect(all(true).indexOf("account")).toBeLessThan(all(true).indexOf("general"));
  });
});

describe("the list of settings", () => {
  it("gives every entry a page of the table, a selector and words in both languages, once", () => {
    const ids = new Set<string>();
    for (const e of ENTRIES) {
      expect(ids.has(e.id), e.id).toBe(false);
      expect(PANES as string[], e.id).not.toContain(e.id);   // a link names a page or a setting, never both
      ids.add(e.id);
      expect(PANES, e.id).toContain(e.pane);
      expect(EMPTY_PANES, e.id).not.toContain(e.pane);
      expect(e.find, e.id).toMatch(/^(#|\[)/);
      expect(t(e.label), e.id).not.toBe(e.label);
      expect(tUk(e.label), e.id).not.toBe(e.label);
    }
  });

  it("holds every key of settings.schema.json, none twice, and keeps its defaults", () => {
    const held = ENTRIES.flatMap((e) => e.schema ?? []);
    expect(new Set(held).size).toBe(held.length);
    const keys = Object.keys(schema.properties);
    for (const k of keys) expect(held.includes(k) || SCHEMA_WITHOUT_CONTROL.includes(k), k).toBe(true);
    for (const k of held) expect(keys, k).toContain(k);
    for (const k of SCHEMA_WITHOUT_CONTROL) { expect(keys, k).toContain(k); expect(held, k).not.toContain(k); }
    const now = Object.fromEntries(keys.map((k) => [k, schema.properties[k]!.default]));
    expect(now).toEqual(DEFAULTS);
  });

  it("puts everything about AI on one page: what is connected on top, models, order and limits under Advanced", () => {
    const ai = ENTRIES.filter((e) => e.pane === "ai");
    expect(ai.map((e) => e.id).slice(0, 2)).toEqual(["ai.connected", "ai.key"]);
    for (const id of ["ai.jobs", "ai.agent", "ai.spend", "ai.local"]) expect(ai.find((e) => e.id === id)?.advanced, id).toBe(true);
    expect(ai.filter((e) => !e.advanced).map((e) => e.id)).toEqual(["ai.connected", "ai.key"]);
    for (const e of ENTRIES.filter((x) => x.pane !== "ai")) expect(["w15.agent.title", "w15.spend.title", "localai.title", "winai.title"]).not.toContain(e.label);
  });
});

describe("links and the search", () => {
  it("opens the page a link names, a setting of it, or the default page", () => {
    expect(parseTarget("ai")).toEqual({ pane: "ai", entry: undefined });
    expect(parseTarget("account")).toEqual({ pane: "account", entry: undefined });
    expect(parseTarget("ai#ai.spend")).toEqual({ pane: "ai", entry: "ai.spend" });
    expect(parseTarget("#integrations.hubspot")).toEqual({ pane: "integrations", entry: "integrations.hubspot" });
    expect(parseTarget(undefined)).toEqual({ pane: "general", entry: undefined });
    expect(parseTarget("nowhere")).toEqual({ pane: "general", entry: undefined });
    expect(parseTarget("modules")).toEqual({ pane: "general", entry: undefined });
  });

  it("finds a setting by the words of it or of its page, for a lead only what a lead sees", () => {
    expect(searchEntries(t, "spending", { team: false }).map((e) => e.id)).toContain("ai.spend");
    expect(searchEntries(t, "notion", { team: false }).map((e) => e.id)).toContain("integrations.notion");
    expect(searchEntries(t, "transcription dictionary", { team: false }).map((e) => e.id)).toContain("transcription.dictionary");
    expect(searchEntries(t, "team", { team: false }).map((e) => e.id)).not.toContain("team.analysis");
    expect(searchEntries(t, "team", { team: true }).map((e) => e.id)).toContain("team.analysis");
    expect(searchEntries(t, "zebra quantum", { team: true })).toEqual([]);
    expect(searchEntries(t, "  ", { team: true })).toEqual([]);
  });
});
