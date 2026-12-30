import os, shutil, subprocess, sys, tempfile
root = os.path.dirname(os.path.abspath(__file__))
t = tempfile.mkdtemp()
shutil.copytree(os.path.join(root, "spikes", "m0", "livetips_m0"), os.path.join(t, "livetips_m0"))
base = subprocess.run(["git", "show", "main:spikes/m0/livetips_m0/analytics.py"], cwd=root, capture_output=True).stdout
open(os.path.join(t, "livetips_m0", "analytics.py"), "wb").write(base)
env = dict(os.environ, LT_SUPPORT_DIR=tempfile.mkdtemp())
r = subprocess.run([sys.executable, "-m", "livetips_m0.analytics", "clean"], cwd=t, env=env, capture_output=True, text=True)
print("base rc", r.returncode, r.stderr.strip()[-200:])
