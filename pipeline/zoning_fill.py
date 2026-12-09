"""Give every lot a zoning code, including the ones the property record leaves blank.

About 3% of vacant lots have no zoning on their OPA record even though the city's zoning map
covers them. Two lookups, each only for lots still blank:
  1. the city's zoning map (zoning_basedistricts): the district that contains the lot's map point
  2. the zoning of the nearest property record that has one (can be off by a parcel at a boundary)
A filled code is saved with zone_src "map" or "nearest" so the app can say where it came from.

  python -m pipeline.zoning_fill      fill blanks in the existing web/data/parcels.json
pipeline.run calls fill() itself, before it narrows to config.ZONING.
"""
import json, pathlib, re
from pipeline import fetch

ROOT = pathlib.Path(__file__).resolve().parent.parent
PARCELS = ROOT / "web" / "data" / "parcels.json"
key = lambda z: re.sub(r"[^A-Z0-9.]", "", str(z or "").upper())

def from_map(todo, log=print):
    cols = list((fetch.carto("SELECT * FROM zoning_basedistricts LIMIT 1") or [{}])[0])
    col = next((c for c in ("long_code", "code", "zoning", "zone") if c in cols), None)
    if not col: raise RuntimeError(f"no zoning code column in {cols}")
    hit = {}
    for c in fetch.chunks(todo, 150):
        vals = ",".join(f"('{r['id']}',{r['lng']},{r['lat']})" for r in c)
        sql = (f"SELECT v.id AS k, z.{col} AS z FROM (VALUES {vals}) AS v(id, lng, lat) JOIN zoning_basedistricts z "
               f"ON ST_Contains(z.the_geom, ST_SetSRID(ST_MakePoint(v.lng, v.lat), 4326))")
        for row in fetch.carto(sql):
            if key(row.get("z")): hit[row["k"]] = key(row["z"])
    log(f"  zoning      {len(hit)}/{len(todo)} blanks filled from the zoning map (column {col})")
    return hit

def from_nearest(todo, log=print):
    hit = {}
    for c in fetch.chunks(todo, 150):
        vals = ",".join(f"('{r['id']}',{r['lng']},{r['lat']})" for r in c)
        sql = (f"SELECT v.id AS k, o.zoning AS z FROM (VALUES {vals}) AS v(id, lng, lat) CROSS JOIN LATERAL ("
               f"SELECT zoning FROM opa_properties_public WHERE zoning IS NOT NULL AND zoning <> '' "
               f"ORDER BY the_geom <-> ST_SetSRID(ST_MakePoint(v.lng, v.lat), 4326) LIMIT 1) o")
        for row in fetch.carto(sql):
            if key(row.get("z")): hit[row["k"]] = key(row["z"])
    log(f"  zoning      {len(hit)}/{len(todo)} blanks filled from the nearest property record")
    return hit

def fill(recs, log=print):
    for src, fn in (("map", from_map), ("nearest", from_nearest)):
        todo = [r for r in recs if not r.get("zone") and r.get("lat") and r.get("lng")]
        if not todo: break
        try:
            for k, z in fn(todo, log).items():
                r = next(x for x in todo if x["id"] == k); r["zone"] = z; r["zone_src"] = src
        except Exception as e:
            log(f"  zoning      {src} lookup SKIPPED: {str(e)[:180]}")
    left = sum(1 for r in recs if not r.get("zone"))
    if left: log(f"  zoning      {left} lots still have no zoning code")
    return recs

if __name__ == "__main__":
    recs = json.loads(PARCELS.read_text(encoding="utf-8"))
    print(f"{sum(1 for r in recs if not r.get('zone'))} of {len(recs)} lots have no zoning code")
    fill(recs)
    PARCELS.write_text(json.dumps(recs, separators=(",", ":")), encoding="utf-8")
    print("Wrote web/data/parcels.json. Refresh the app.")
