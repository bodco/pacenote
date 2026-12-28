// PB-448: docs/parity.md holds one true row for every Mac change of CHANGELOG 0.35.0 to Unreleased, the gaps are listed
// with a card and a size, no Done row lacks a file that does it, and docs/en/windows.md and docs/uk/windows.md say the
// same as the table. Docs only: these checks read the repository's text files.
import { describe, expect, it } from "vitest";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { REPO } from "../scripts/line-config.mjs";

const read = (...p: string[]) => readFileSync(join(REPO, ...p), "utf8");
const PARITY = read("docs", "parity.md");
const CHANGELOG = read("CHANGELOG.md");
const VERSIONS = ["Unreleased", "0.36.3", "0.36.2", "0.36.1", "0.36.0", "0.35.1", "0.35.0"];
const STATES = ["Done", "Same core", "Done in part", "Not applicable", "Missing"];

/** The lines of a `## heading` section, up to the next heading of the same or a higher level. */
function section(text: string, heading: RegExp): string[] {
  const lines = text.split("\n");
  const at = lines.findIndex((l) => /^#{1,2} /.test(l) && heading.test(l));
  if (at < 0) return [];
  const out: string[] = [];
  for (const l of lines.slice(at + 1)) {
    if (/^#{1,2} /.test(l)) break;
    out.push(l);
  }
  return out;
}

function cells(row: string): string[] {
  return row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function tableRows(lines: string[]): string[][] {
  return lines
    .filter((l) => l.startsWith("|") && !/^\|\s*-/.test(l))
    .map(cells)
    .slice(1); // the header
}

/** The changelog entries that concern the Mac or both: every bullet that does not start with Windows. */
function macEntries(): { version: string; key: string }[] {
  const out: { version: string; key: string }[] = [];
  let cur = "";
  for (const line of CHANGELOG.split("\n")) {
    const h = /^## (\S+)/.exec(line);
    if (h) {
      cur = h[1]!;
      continue;
    }
    if (!line.startsWith("- ") || !VERSIONS.includes(cur)) continue;
    if (/^- \**(Fixed on )?Windows/.test(line)) continue;
    out.push({ version: cur, key: line.slice(2).replace(/\*\*/g, "").slice(0, 40).trim() });
  }
  return out;
}

/** The gap ids of an audit row: "M01, M02" or "-". */
const gapsOf = (r: string[]): string[] => (r[5] ?? "").split(",").map((x) => x.trim()).filter((x) => /^M\d\d$/.test(x));

// The section also has a small legend table of two columns; the audit rows are the ones with all seven.
const audit = tableRows(section(PARITY, /^## Audit of the Mac changes/)).filter((r) => r.length >= 7 && r[0] !== "Version");
const gaps = tableRows(section(PARITY, /^## Missing for 0\.36\.3/));

describe("PB-448 audit table", () => {
  it("exists, with an audit date and the commit it was made on", () => {
    expect(audit.length).toBeGreaterThan(100);
    expect(PARITY).toMatch(/Audit of 28 December 2026 on main [0-9a-f]{8}/);
  });

  // Released versions are read live: a released heading never gains an entry. Unreleased is frozen to the five entries
  // the audit read on 28 December, so the next line another card adds to Unreleased does not turn this test red (the
  // owner of that line adds its row, as CLAUDE.md asks for every new Mac feature).
  const FROZEN_UNRELEASED = [
    "Fixed: your quick reply no longer carrie",
    "Mac: Help > Demo call and Demo presentat",
    "A move to the server no longer stops as",
    "Tips that stop in a call come back. When",
    "The last minutes of a call are no longer",
  ];

  it("has a row for every Mac or both entry of 0.35.0 to 0.36.3, and for the five Unreleased ones the audit read", () => {
    const entries = macEntries().filter((e) => e.version !== "Unreleased");
    expect(entries.length).toBeGreaterThan(100);
    const have = new Set(audit.map((r) => `${r[0]}|${r[1]}`));
    const missing = entries.filter((e) => !have.has(`${e.version}|${e.key}`)).map((e) => `${e.version}: ${e.key}`);
    expect(missing).toEqual([]);
    for (const k of FROZEN_UNRELEASED) expect(have.has(`Unreleased|${k}`), k).toBe(true);
  });

  it("counts the entries of the audited versions, so a row cannot be dropped", () => {
    const n = macEntries().filter((e) => e.version !== "Unreleased").length;
    const rows = audit.filter((r) => r[0] !== "Unreleased" && !r[1]!.startsWith("Windows")).length;
    expect(rows).toBe(n);
  });

  it("gives every row one of the five states", () => {
    for (const r of audit) expect(STATES, r.join(" | ")).toContain(r[3]);
  });

  it("names for every Done, Same core and Done in part row a file that exists", () => {
    for (const r of audit) {
      if (!["Done", "Same core", "Done in part"].includes(r[3]!)) continue;
      const files = [...(r[4] ?? "").matchAll(/`([^`]+)`/g)].map((m) => m[1]!);
      expect(files.length, `no file: ${r.join(" | ")}`).toBeGreaterThan(0);
      for (const f of files) expect(existsSync(join(REPO, f)), `${f} in ${r[0]} ${r[1]}`).toBe(true);
    }
  });

  it("gives every Not applicable row its reason", () => {
    for (const r of audit) if (r[3] === "Not applicable") expect((r[6] ?? "").length, r.join(" | ")).toBeGreaterThan(20);
  });

  it("points every Missing and Done in part row at a gap of the Missing section", () => {
    const ids = new Set(gaps.map((g) => g[0]));
    for (const r of audit) {
      if (r[3] !== "Missing" && r[3] !== "Done in part") continue;
      const used = gapsOf(r);
      expect(used.length, `no gap on ${r[0]} ${r[1]}`).toBeGreaterThan(0);
      for (const id of used) expect(ids.has(id), `gap ${id} of ${r[0]} ${r[1]}`).toBe(true);
    }
  });
});

describe("Missing for 0.36.3", () => {
  it("lists each gap once, with a card or no card yet, and a size S, M or L", () => {
    expect(gaps.length).toBeGreaterThan(15);
    const ids = gaps.map((g) => g[0]);
    expect(new Set(ids).size).toBe(ids.length);
    for (const g of gaps) {
      expect(g[0]).toMatch(/^M\d\d$/);
      expect(g[3], g.join(" | ")).toMatch(/^(PB-\d+(, PB-\d+)*|no card yet|card: .{10,})/);
      expect(g[4], g.join(" | ")).toMatch(/^[SML]$/);
    }
  });

  it("has every gap used by at least one audit row", () => {
    const used = new Set(audit.flatMap(gapsOf));
    for (const g of gaps) expect(used.has(g[0]!), `gap ${g[0]} has no audit row`).toBe(true);
  });
});

describe("the Windows pages say the same as the table", () => {
  const en = read("docs", "en", "windows.md");
  const uk = read("docs", "uk", "windows.md");
  const lineOf = (doc: string, id: string) => doc.split("\n").find((l) => l.includes(`**${id}**`)) ?? "";

  it("list every gap with its card and size, in both languages", () => {
    for (const g of gaps) {
      const e = lineOf(en, g[0]!);
      const u = lineOf(uk, g[0]!);
      expect(e, `EN ${g[0]}`).not.toBe("");
      expect(u, `UK ${g[0]}`).not.toBe("");
      expect(e, `EN size ${g[0]}`).toContain(`, ${g[4]})`);
      expect(u, `UK size ${g[0]}`).toContain(`, ${g[4]})`);
      const prs = g[3]!.match(/PB-\d+/g) ?? [];
      for (const p of prs) {
        expect(e).toContain(p);
        expect(u).toContain(p);
      }
      if (g[3] === "no card yet") {
        expect(e).toContain("no card yet");
        expect(u).toContain("картки ще немає");
      }
      if (g[3]!.startsWith("card: ")) {
        const name = g[3]!.slice(6, 26);
        expect(e).toContain(name);
        expect(u).toContain(name);
      }
    }
  });

  it("no longer claim what the table found done (company playbook, moving a project to another organization)", () => {
    const tail = en.slice(en.indexOf("## Not on Windows yet"));
    expect(tail).not.toMatch(/company playbook and moving a project/);
    expect(uk.slice(uk.indexOf("## Чого на Windows ще немає"))).not.toMatch(/корпоративного плейбука і перенесення/);
  });
});

/** Rows of the checklist (A1 to H24) by id. */
const checklist = (() => {
  const out = new Map<string, string>();
  const lines = PARITY.split("\n");
  const end = lines.findIndex((l) => l.startsWith("## Audit of the Mac changes"));
  for (const l of lines.slice(0, end)) {
    const m = /^\| ([A-H]\d+[a-z]?) \|/.exec(l);
    if (m) out.set(m[1]!, l);
  }
  return out;
})();
const headOf = (row: string) => /\*\*Windows[^*]*\*\*/.exec(row)?.[0] ?? "";

/** Every file and directory name below the folders that hold Windows or shared code, by base name. */
function nameIndex(): Set<string> {
  const names = new Set<string>();
  const skip = new Set(["node_modules", "target", ".git", "dist", "__pycache__"]);
  const walk = (dir: string) => {
    for (const e of readdirSync(dir, { withFileTypes: true })) {
      if (skip.has(e.name)) continue;
      names.add(e.name);
      if (e.isDirectory()) walk(join(dir, e.name));
    }
  };
  for (const top of ["win", "spikes/m0", "recorder", "tools", "rules", "app/Resources"]) walk(join(REPO, top));
  return names;
}

describe("the whole checklist against the audit", () => {
  const names = nameIndex();
  const resolves = (tok: string) => {
    const base = tok.trim().split("/").pop()!;
    if (existsSync(join(REPO, tok.trim())) || names.has(base)) return true;
    const stem = base.split(/[.:\s]/)[0]!;
    return [".py", ".rs", ".tsx", ".ts"].some((x) => names.has(stem + x));
  };

  // "Same core works as is" rests on a test or a run (named in the row), not on one file, so only Done needs a file.
  it("has a file that exists in the head of every Windows: Done row (criterion 3)", () => {
    const bad: string[] = [];
    for (const [id, row] of checklist) {
      const head = headOf(row);
      if (!/^\*\*Windows: Done/.test(head)) continue;
      const toks = [...head.matchAll(/`([^`]+)`/g)].map((m) => m[1]!);
      if (!toks.some(resolves)) bad.push(`${id}: ${head.slice(0, 100)}`);
    }
    expect(bad).toEqual([]);
  });

  it("never opens with Done on a row that a gap of the audit is held against, and names the gap", () => {
    const bad: string[] = [];
    for (const r of audit) {
      if (r[3] !== "Missing" && r[3] !== "Done in part") continue;
      const row = checklist.get(r[2]!);
      if (!row) continue;
      const head = headOf(row);
      if (/^\*\*Windows: (Done \(|Done\.|Same core)/.test(head)) bad.push(`${r[2]} opens with Done but has ${r[5]}`);
      for (const id of gapsOf(r)) if (!row.includes(id)) bad.push(`${r[2]} does not name ${id}`);
    }
    expect(bad).toEqual([]);
  });
});

describe("rows the audit corrected", () => {
  const rowOf = (id: string) => PARITY.split("\n").filter((l) => l.startsWith(`| ${id} |`));

  it("keeps one row per id in the checklist", () => {
    const ids = PARITY.split("\n")
      .map((l) => /^\| ([A-H]\d+[a-z]?) \|/.exec(l)?.[1])
      .filter((x): x is string => !!x);
    const dup = ids.filter((x, i) => ids.indexOf(x) !== i);
    expect(dup).toEqual([]);
  });

  // PB-453 did the phone preparation rows: H22 is Done, H21 is done on the client and keeps gap M16 for the server,
  // which takes a claim and a complete from a Mac only.
  it("says what PB-453 did for the phone preparation rows H21 and H22", () => {
    for (const id of ["H21", "H22"]) {
      expect(rowOf(id)).toHaveLength(1);
      expect(rowOf(id)[0]).not.toContain("**Windows: Missing");
      expect(rowOf(id)[0]).toContain("PB-453");
    }
    expect(rowOf("H21")[0]).toContain("M16");
    expect(rowOf("H22")[0]).toContain("**Windows: Done (");
  });

  it("says the phone calendar window is the Mac's PB-384 one, done by PB-453 (H20)", () => {
    expect(rowOf("H20")[0]).toContain("PB-384");
    expect(rowOf("H20")[0]).toContain("7 days ahead");
    expect(rowOf("H20")[0]).toContain("**Windows: Done (");
  });

  it("drops the old list 'Checked against 0.35.0 and 0.35.1' that the audit replaces", () => {
    expect(PARITY).not.toContain("**Checked against 0.35.0 and 0.35.1**");
  });

  it("holds no em dash in the three documents", () => {
    for (const f of [PARITY, read("docs", "en", "windows.md"), read("docs", "uk", "windows.md"), CHANGELOG]) {
      expect(f.includes("\u2014")).toBe(false);
    }
  });
});
