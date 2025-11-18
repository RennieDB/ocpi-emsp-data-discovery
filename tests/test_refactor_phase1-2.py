import json, pathlib
old = json.loads(pathlib.Path("data\output\GB-EON\GB-EON_sites_20251117T145541Z_enriched.geojson").read_text(encoding="utf-8"))
new = json.loads(pathlib.Path("data\output\GB-EON\GB-EON_sites_20251117T171100Z_enriched.geojson").read_text(encoding="utf-8"))
old_keys = set(old["features"][0]["properties"].keys())
new_keys = set(new["features"][0]["properties"].keys())
print("Missing:", old_keys - new_keys)
print("Unexpected:", new_keys - old_keys)