import sys
from pathlib import Path
sys.path.insert(0, "tools")
import gen_skill_section as G

p = Path("skill/SKILL.md")
md = p.read_text(encoding="utf-8")
lines = md.split("\n")
start = next(i for i, l in enumerate(lines) if l.startswith(G.REG_HEAD))
end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
body = G.render_register().strip("\n").split("\n")
new = lines[:start + 1] + [""] + body + [""] + lines[end:]
p.write_text("\n".join(new), encoding="utf-8")
