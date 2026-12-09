"""Land sales near your lots, so a lot can be priced where builders rarely buy.

"What builders pay" normally comes from builder land purchases (web/data/projects.geojson). Some
zips have almost none, or only $1M+ teardowns: Chestnut Hill has 4 priced builder purchases. For
those lots the app falls back to these: every recorded sale of vacant land in your zips since
2021, whatever its zoning or owner, priced per square foot.

  python -m pipeline.comps        writes web/data/comps.json (pipeline.run also does this)

One deed that covers several lots records the full price on each of them, so those are merged
into a single sale over their combined area before a price per square foot is taken.
"""
import json, pathlib, collections
import config
from pipeline import fetch

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "data" / "comps.json"
SINCE = "2021-01-01"

def _f(v):
    try: return float(v)
    except (TypeError, ValueError): return None

def build(log=print):
    zips = " OR ".join(f"zip_code LIKE '{z}%'" for z in config.ZIPS)
    cats = ",".join(f"'{c}'" for c in config.LAND_CATEGORY_CODES)
    rows = fetch.carto(
        "SELECT parcel_number, location, zip_code, zoning, total_area, sale_price, sale_date, "
        "ST_Y(the_geom) AS lat, ST_X(the_geom) AS lng FROM opa_properties_public "
        f"WHERE CAST(category_code AS text) IN ({cats}) AND ({zips}) "
        f"AND sale_date >= '{SINCE}' AND sale_price >= 15000")
    deeds = collections.defaultdict(list)
    for r in rows:
        a, pr = _f(r.get("total_area")), _f(r.get("sale_price"))
        if not a or a < 360 or not pr or r.get("lat") is None: continue
        deeds[(str(r.get("sale_date"))[:10], pr)].append(r)
    out = []
    for (date, price), g in deeds.items():
        area = sum(_f(x["total_area"]) for x in g)
        out.append({"lat": round(sum(x["lat"] for x in g) / len(g), 6), "lng": round(sum(x["lng"] for x in g) / len(g), 6),
                    "date": date, "price": price, "area": round(area), "ppsf": round(price / area, 2),
                    "lots": len(g), "zip": str(g[0].get("zip_code"))[:5],
                    "zone": str(g[0].get("zoning") or "").replace("-", ""), "addr": str(g[0].get("location") or "").title()})
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    byz = collections.Counter(c["zip"] for c in out)
    log(f"  land sales  {len(out)} sales since {SINCE[:4]} from {len(rows)} lot records. By zip: "
        + ", ".join(f"{z} {n}" for z, n in sorted(byz.items())))
    return out

if __name__ == "__main__":
    build(); print(f"Wrote {OUT.relative_to(ROOT)}. Refresh the app.")
