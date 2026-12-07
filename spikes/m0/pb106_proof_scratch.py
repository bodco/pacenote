import importlib.util
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(HERE))
import livetips_m0  # noqa: E402

for name in ("prompt", "codriver", "engine"):
    src = subprocess.run(["git", "-C", str(HERE), "show", "HEAD:spikes/m0/livetips_m0/%s.py" % name],
                         capture_output=True, text=True, check=True).stdout
    spec = importlib.util.spec_from_loader("livetips_m0." + name, loader=None, origin=str(HERE / "livetips_m0" / (name + ".py")))
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(HERE / "livetips_m0" / (name + ".py"))
    mod.__package__ = "livetips_m0"
    sys.modules["livetips_m0." + name] = mod
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    setattr(livetips_m0, name, mod)

import pytest  # noqa: E402
sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", str(HERE / "tests" / "test_say_lang_pb106.py")] + sys.argv[1:]))
