import importlib.util
import pathlib
import sys
import tempfile

which = sys.argv[1]
src = ".rv442/main" if which == "main" else "recorder/src"
sys.path.insert(0, "recorder/src")
sys.path.insert(0, "spikes/m0/tests")
spec = importlib.util.spec_from_file_location("transcriber", f"{src}/transcriber.py")
T = importlib.util.module_from_spec(spec)
sys.modules["transcriber"] = T
spec.loader.exec_module(T)
import test_echo_glued_pb442 as G

ok = bad = 0
for lang in ("en", "uk"):
    for heard in ("clean", "misheard"):
        for path in ("add", "held"):
            tmp = pathlib.Path(tempfile.mkdtemp())
            try:
                G.test_a_call_with_glued_echoes_keeps_only_the_owners_words(T, tmp, lang, heard, path)
                ok += 1
            except AssertionError:
                bad += 1
print(which, "pass", ok, "fail", bad)
