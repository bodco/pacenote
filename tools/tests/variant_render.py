"""PB-278: renders the Info.plist heredoc of app/buildtools/bundle.sh for a variant without a Mac, so a test can compare
a variant's whole Info.plist. Only the shell variables the heredoc uses are filled in; sparkle_keys.sh runs as it is."""
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "app/buildtools/bundle.sh"
TOOL = ROOT / "app/buildtools/variant.py"
SPARKLE = ROOT / "app/buildtools/sparkle_keys.sh"
TEST_KEY = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="   # base64 of bytes 0..31, a placeholder, not a real key


def run(*args, env=None):
    return subprocess.run(list(args), capture_output=True, text=True, env=env, check=True).stdout


def render(vid, key=TEST_KEY, ver="1.2.3", build="45"):
    pairs = [shlex.split(line)[0].split("=", 1) for line in run(sys.executable, "-I", str(TOOL), "env", vid).splitlines()]
    var = dict(pairs)
    e = dict(os.environ)
    e["PACENOTE_SPARKLE_PUBLIC_KEY"] = key
    e["PACENOTE_SPARKLE_FEED"] = var["VARIANT_APPCAST"]
    sparkle = run("bash", str(SPARKLE), env=e).rstrip("\n")
    src = BUNDLE.read_text(encoding="utf-8")
    body = re.search(r'cat > "\$APP/Contents/Info.plist" <<PLIST\n(.*?)\nPLIST\n', src, re.S).group(1)
    plist = run(sys.executable, "-I", str(TOOL), "plist", vid).rstrip("\n")
    body = body.replace('$(python3 -I "$HERE/buildtools/variant.py" plist "$VARIANT_ID")', plist).replace("$SPARKLE_KEYS", sparkle)
    fill = {"BUNDLE_ID": var["VARIANT_BUNDLE_ID"], "APP_NAME": var["VARIANT_NAME"], "VER": ver, "BUILD": build,
            "MIN_OS": "14.4", "DEFAULT_STYLE": var["VARIANT_STYLE"]}
    for k, val in fill.items():
        body = body.replace("$" + k, val)
    assert "$" not in body, "an unfilled shell variable in the Info.plist heredoc"
    return body + "\n"


if __name__ == "__main__":
    sys.stdout.write(render(sys.argv[1]))
