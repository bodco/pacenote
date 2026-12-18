// The Mac strings the window reuses (vite.config.ts, macI18n): only the keys of shared.json, in en and uk.
declare module "virtual:pn-mac-i18n" {
  const mac: { en: Record<string, string>; uk: Record<string, string> };
  export default mac;
}
