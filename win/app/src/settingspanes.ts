// PB-404: Settings as the Mac has it (SettingsView.groups): a menu of groups on the left, one page on the right.
// One table for the menu, the search, every link into Settings and the tests over the list of settings. Pure: no React.
import { matches } from "./settingssearch";

export type PaneId =
  | "account" | "team" | "general"
  | "projects" | "storage" | "sheet" | "recording" | "transcription"
  | "integrations" | "ai"
  | "modules" | "components" | "usage" | "help" | "about";

/** The Mac's groups and their order (SettingsView.groups); the group names are `settings.group.*`. The Mac's menu draws no group
 *  headings in Daybook, only a gap between the groups: so does this one. */
export const GROUPS: { key: string; ids: PaneId[] }[] = [
  { key: "settings.group.you", ids: ["account", "team", "general"] },
  { key: "settings.group.calls", ids: ["projects", "storage", "sheet", "recording", "transcription"] },
  { key: "settings.group.connect", ids: ["integrations", "ai"] },
  { key: "settings.group.more", ids: ["modules", "components", "usage", "help", "about"] },
];

export const PANES: PaneId[] = GROUPS.flatMap((g) => g.ids);
/** The Mac opens General first (SettingsModel.tab). */
export const DEFAULT_PANE: PaneId = "general";

export function isPane(x: unknown): x is PaneId {
  return typeof x === "string" && (PANES as string[]).includes(x);
}

export function paneTitleKey(id: PaneId): string {
  return id === "storage" ? "storage.pane.title" : `settings.tab.${id}`;
}

/** Panes with nothing of the Windows app in them yet (the Mac's Meeting Sheet and Modules pages): not in the menu. */
export const EMPTY_PANES: PaneId[] = ["sheet", "modules"];

export type Who = { team: boolean };

/** The panes the menu shows, per group, in the Mac's order; Team only for a team lead or C-level (as on the Mac). */
export function shownPanes(ids: PaneId[], who: Who): PaneId[] {
  return ids.filter((id) => !EMPTY_PANES.includes(id) && (id !== "team" || who.team));
}

/** One setting, or one card of settings, as the search and the links know it. */
export type Entry = {
  id: string;
  pane: PaneId;
  /** CSS selector of the card's section (or of the row) inside the page. */
  find: string;
  /** The words of the setting (an i18n key). */
  label: string;
  /** Shown under Advanced of its page (the page opens it for a search hit). */
  advanced?: boolean;
  /** The keys of rules/settings.schema.json this entry holds. */
  schema?: string[];
};

export const ENTRIES: Entry[] = [
  { id: "account.card", pane: "account", find: "#h-account", label: "account.title" },
  // PB-454: the apps with a token (the Mac keeps them on Account: acc.apps)
  { id: "account.apps", pane: "account", find: "#h-apps", label: "apps.head" },
  { id: "team.analysis", pane: "team", find: "#h-team-settings", label: "team.title" },
  // General: how the app behaves
  { id: "general.look", pane: "general", find: "#h-general", label: "w15.general.title", schema: ["appearance", "appearanceStyle", "startAtLogin"] },
  { id: "general.tips", pane: "general", find: "#h-tips", label: "w15.tips.title",
    schema: ["tipFrequency", "tipsWindowMode", "agreementCheck", "hedgeEnabled", "answerAny", "threadWeb", "stealthDefault", "speakersEnabled"] },
  { id: "general.cards", pane: "general", find: "#h-cards", label: "m.cards.title" },
  { id: "general.meeting", pane: "general", find: "#h-meet", label: "settings.meeting.title" },
  { id: "general.language", pane: "general", find: "#h-lang", label: "callSettings.uiLang", schema: ["uiLanguage"] },
  { id: "general.keys", pane: "general", find: "#h-keys", label: "settings.keys.title", schema: ["hotkeys"] },
  { id: "general.views", pane: "general", find: "#h-views", label: "views.head" },
  { id: "general.folder", pane: "general", find: "#h-datafolder", label: "w15.data.title" },
  { id: "general.privacy", pane: "general", find: "#h-privacy", label: "usage.privacy", schema: ["shareUsage", "shareQuality"] },
  // Calls
  { id: "projects.list", pane: "projects", find: "#h-projects", label: "projects.title" },
  { id: "projects.playbook", pane: "projects", find: "[data-testid=playbook]", label: "pb.title" },
  { id: "projects.memory", pane: "projects", find: "#h-mem", label: "mem.title" },
  { id: "storage.where", pane: "storage", find: "#h-storage-defaults", label: "storage.pane.title" },
  { id: "recording.record", pane: "recording", find: "#h-rec", label: "m.set.title" },
  { id: "transcription.dictionary", pane: "transcription", find: "#h-dict", label: "dict.head" },
  { id: "transcription.names", pane: "transcription", find: "#h-names", label: "w15.names.title", schema: ["nameAliases"] },
  { id: "transcription.model", pane: "transcription", find: "#h-model", label: "settings.model.title" },
  { id: "transcription.load", pane: "transcription", find: "#h-load", label: "w15.load.title" },
  // Connections
  { id: "integrations.google", pane: "integrations", find: "#h-gcal", label: "google.title" },
  { id: "integrations.outlook", pane: "integrations", find: "#h-outlook", label: "outlook.title" },
  { id: "integrations.notion", pane: "integrations", find: "#h-notion", label: "notion.title" },
  { id: "integrations.hubspot", pane: "integrations", find: "#h-hubspot", label: "hubspot.title" },
  { id: "integrations.drive", pane: "integrations", find: "#h-drive", label: "drive.title" },
  { id: "ai.connected", pane: "ai", find: "#h-ai", label: "winai.title" },
  { id: "ai.key", pane: "ai", find: "#h-key", label: "settings.key.title" },
  { id: "ai.jobs", pane: "ai", find: "#h-ai-advanced", label: "winai.jobs", advanced: true },
  { id: "ai.agent", pane: "ai", find: "#h-agent", label: "w15.agent.title", advanced: true, schema: ["callAgent"] },
  { id: "ai.spend", pane: "ai", find: "#h-spend", label: "w15.spend.title", advanced: true, schema: ["budget", "providerBudgets"] },
  { id: "ai.local", pane: "ai", find: "#h-localai", label: "localai.title", advanced: true, schema: ["localAI"] },
  // More
  { id: "components.engine", pane: "components", find: "#h-engine", label: "settings.engine.title" },
  { id: "usage.insights", pane: "usage", find: "#h-usage", label: "settings.tab.usage" },
  { id: "help.help", pane: "help", find: "#h-help", label: "w15.help.title" },
  { id: "about.updates", pane: "about", find: "#h-upd", label: "settings.updates.title" },
  { id: "about.about", pane: "about", find: "#h-about", label: "settings.about.title" },
];

/** Keys of settings.schema.json that have no control in the Windows window today (the Mac has them): a follow-up each. */
export const SCHEMA_WITHOUT_CONTROL = [
  "appearanceStyleVolyaPass", "appearanceStyleDaybookPass", "floatingCallControls", "consentSay", "consentTextEN",
  "consentTextUK", "usageLog", "analysisAuto", "qualityEveryCall",
];

/** Where an entry's page is, or where a card of a page is (by the selector used in the table). */
export function entryOf(id: string): Entry | undefined {
  return ENTRIES.find((e) => e.id === id);
}

/** A link into Settings: "ai" (a page), "ai.spend" (a setting: its page opens and it is marked) or "ai#ai.spend". Unknown
 *  words open the default page. */
export function parseTarget(target: string | null | undefined): { pane: PaneId; entry?: string } {
  const [p, e] = (target ?? "").split("#");
  const entry = e && entryOf(e) ? e : p && entryOf(p) ? p : undefined;
  const pane = isPane(p) && !EMPTY_PANES.includes(p) ? p : entry ? entryOf(entry)!.pane : DEFAULT_PANE;
  return { pane, entry };
}

/** The search over the table: every word of the query is in the entry's words or its page's name. */
export function searchEntries(t: (key: string) => string, query: string, who: Who, text?: (e: Entry) => string): Entry[] {
  if (!query.trim()) return [];
  return ENTRIES.filter((e) => shownPanes([e.pane], who).length > 0
    && matches(`${t(e.label)} ${t(paneTitleKey(e.pane))} ${text?.(e) ?? ""}`, query));
}
