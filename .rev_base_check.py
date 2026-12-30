import json, subprocess, yaml
src = subprocess.run(["git", "show", "main:rules/analytics.yaml"], capture_output=True, check=True).stdout.decode("utf-8")
cat = yaml.safe_load(src)
fx = json.load(open("spikes/m0/tests/fixtures/server_call_ended_pb465.json", encoding="utf-8"))
out = {}
for k, t in cat["events"]["call_ended"].items():
    out[k] = dict(cat["types"][t]) if t in cat["types"] else {"kind": "enum", "values": list(cat["enums"][t])}
out.pop("resumed", None)
print("equal on base:", out == fx["call_ended"])
print("only base:", sorted(set(out) - set(fx["call_ended"])), "only server:", sorted(set(fx["call_ended"]) - set(out)))
py = subprocess.run(["git", "show", "main:spikes/m0/livetips_m0/analytics.py"], capture_output=True, check=True).stdout.decode("utf-8")
print("call_load_params on main:", "def call_load_params" in py)
