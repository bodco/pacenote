// A small local markdown renderer for the call notes (PB-295). The notes are untrusted text (they carry what people
// said on a call), so nothing here makes HTML: blocks and inline parts become React elements, React escapes the
// text, and a link is shown as its label and address in plain text (a click would navigate the main webview).
import type { ReactNode } from "react";

export type Inline = { k: "text" | "b" | "i" | "code"; text: string } | { k: "link"; text: string; href: string };
export type Block =
  | { k: "h"; level: 1 | 2 | 3; inline: Inline[] }
  | { k: "p"; inline: Inline[] }
  | { k: "ul" | "ol"; items: { inline: Inline[]; checked: boolean | null }[] }
  | { k: "hr" };

const INLINE = /(\*\*([^*]+)\*\*|__([^_]+)__|`([^`]+)`|\[([^\]]*)\]\(([^)\s]*)\)|\*([^*\s][^*]*)\*|_([^_\s][^_]*)_)/g;

export function parseInline(s: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  for (const m of s.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push({ k: "text", text: s.slice(last, at) });
    if (m[2] !== undefined || m[3] !== undefined) out.push({ k: "b", text: (m[2] ?? m[3]) as string });
    else if (m[4] !== undefined) out.push({ k: "code", text: m[4] });
    else if (m[6] !== undefined) out.push({ k: "link", text: m[5] ?? "", href: m[6] });
    else out.push({ k: "i", text: (m[7] ?? m[8]) as string });
    last = at + m[0].length;
  }
  if (last < s.length) out.push({ k: "text", text: s.slice(last) });
  return out;
}

export function parseMarkdown(src: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  const flush = () => {
    if (para.length) blocks.push({ k: "p", inline: parseInline(para.join(" ")) });
    para = [];
  };
  for (const raw of src.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    const li = /^\s*(?:([-*+])|(\d+)[.)])\s+(.*)$/.exec(line);
    if (!line.trim()) flush();
    else if (h) {
      flush();
      blocks.push({ k: "h", level: Math.min(3, (h[1] as string).length) as 1 | 2 | 3, inline: parseInline(h[2] as string) });
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      flush();
      blocks.push({ k: "hr" });
    } else if (li) {
      flush();
      const kind = li[1] ? "ul" : "ol";
      const task = /^\[([ xX])\]\s+(.*)$/.exec(li[3] as string);
      const item = { inline: parseInline(task ? (task[2] as string) : (li[3] as string)), checked: task ? task[1] !== " " : null };
      const prev = blocks[blocks.length - 1];
      if (prev && (prev.k === "ul" || prev.k === "ol") && prev.k === kind) prev.items.push(item);
      else blocks.push({ k: kind, items: [item] });
    } else para.push(line.trim());
  }
  flush();
  return blocks;
}

function inline(parts: Inline[]): ReactNode[] {
  return parts.map((p, i) => {
    switch (p.k) {
      case "b":
        return <strong key={i}>{p.text}</strong>;
      case "i":
        return <em key={i}>{p.text}</em>;
      case "code":
        return <code key={i}>{p.text}</code>;
      case "link":
        return <span key={i}>{p.href ? `${p.text} (${p.href})` : p.text}</span>;
      default:
        return <span key={i}>{p.text}</span>;
    }
  });
}

export function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      {parseMarkdown(text).map((b, i) => {
        switch (b.k) {
          case "h": {
            const H = (`h${b.level + 2}`) as "h3" | "h4" | "h5";
            return <H key={i}>{inline(b.inline)}</H>;
          }
          case "hr":
            return <hr key={i} />;
          case "ul":
          case "ol": {
            const L = b.k;
            return (
              <L key={i}>
                {b.items.map((it, j) => (
                  <li key={j}>
                    {it.checked === null ? null : <span aria-hidden="true">{it.checked ? "☑ " : "☐ "}</span>}
                    {inline(it.inline)}
                  </li>
                ))}
              </L>
            );
          }
          default:
            return <p key={i}>{inline(b.inline)}</p>;
        }
      })}
    </div>
  );
}
