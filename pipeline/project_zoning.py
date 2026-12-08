"""Add each builder project's zoning code to web/data/projects.geojson (the purple dots on the Buyers map).

  python -m pipeline.project_zoning            look up zoning for projects that don't have it yet
  python -m pipeline.project_zoning --refresh  look every project up again

How: 1. match the project's address to the city's property records (OPA), which carry a zoning code
     2. for the ones that don't match, take the zoning of the nearest property record to the dot
Step 2 can be off by one parcel at a zoning boundary, so those are saved with zoning_source "nearest".
Rerun after you replace projects.geojson with a new export.
"""
import argparse, json, pathlib, re
from pipeline import fetch

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILE = ROOT / "web" / "data" / "projects.geojson"
norm = lambda s: re.sub(r"\s+", " ", str(s or "")).strip().upper()

def by_address(todo, log=print):
    found = {}
    addrs = sorted({norm(f["properties"].get("address")) for f in todo} - {""})
    for c in fetch.chunks(addrs, 300):
        vals = ",".join("'" + a.replace("'", "''") + "'" for a in c)
        for row in fetch.carto(f"SELECT location, zoning FROM opa_properties_public WHERE location IN ({vals}) AND zoning IS NOT NULL"):
            if str(row["zoning"]).strip(): found[norm(row["location"])] = str(row["zoning"]).strip()
    log(f"  {len(found)}/{len(addrs)} addresses matched a property record")
    return found

def by_nearest(todo, log=print):
    found = {}
    pts = [(i, f["geometry"]["coordinates"]) for i, f in enumerate(todo) if f.get("geometry")]
    for c in fetch.chunks(pts, 150):
        vals = ",".join(f"({i},{xy[0]},{xy[1]})" for i, xy in c)
        sql = (f"SELECT v.i, o.zoning FROM (VALUES {vals}) AS v(i, lng, lat) CROSS JOIN LATERAL ("
               f"SELECT zoning FROM opa_properties_public WHERE zoning IS NOT NULL AND zoning <> '' "
               f"ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint(v.lng, v.lat), 4326) LIMIT 1) o")
        for row in fetch.carto(sql): found[int(row["i"])] = str(row["zoning"]).strip()
    log(f"  {len(found)}/{len(pts)} filled from the nearest property record")
    return found

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--refresh", action="store_true"); a = ap.parse_args()
    doc = json.loads(FILE.read_text(encoding="utf-8")); feats = doc["features"]
    todo = [f for f in feats if a.refresh or not f["properties"].get("zoning")]
    print(f"{len(feats)} projects, {len(todo)} to look up")
    if todo:
        try:
            hit = by_address(todo)
            for f in todo:
                z = hit.get(norm(f["properties"].get("address")))
                if z: f["properties"]["zoning"] = z; f["properties"]["zoning_source"] = "address"
        except Exception as e: print(f"  address match SKIPPED: {str(e)[:200]}")
        rest = [f for f in todo if not f["properties"].get("zoning") or (a.refresh and f["properties"].get("zoning_source") != "address")]
        if rest:
            try:
                for i, z in by_nearest(rest).items():
                    rest[i]["properties"]["zoning"] = z; rest[i]["properties"]["zoning_source"] = "nearest"
            except Exception as e: print(f"  nearest-record lookup SKIPPED: {str(e)[:200]}")
        FILE.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    have = [f["properties"]["zoning"] for f in feats if f["properties"].get("zoning")]
    top = {}
    for z in have: top[z] = top.get(z, 0) + 1
    print(f"Done. {len(have)}/{len(feats)} projects have a zoning code. Most common: " + ", ".join(f"{k} {v}" for k, v in sorted(top.items(), key=lambda x: -x[1])[:8]))

if __name__ == "__main__":
    main()
