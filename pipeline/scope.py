"""Count what is out there before downloading anything or paying for a skip trace.

Counts only: no parcels are saved, nothing is written, nothing costs money. Use it to decide
which zips and which zoning codes are worth pulling, then set them in config.py.

  python -m pipeline.scope              every vacant lot in config.ZIPS, by zip and zoning
  python -m pipeline.scope --city       the whole city, so you can see which zips are worth adding
  python -m pipeline.scope --zips 19102 19103 19147
  python -m pipeline.scope --zones      one line per zoning code across the selected zips

A lot under 360 sq ft cannot hold a unit under any residential code, so it is counted separately.
"""
import argparse, collections, re
import config
from pipeline.fetch import carto

# Mirrors zoneRule() in web/score.js. Keep the two in step: a code the scorer can size must
# report as modeled here, whatever config.ZONING happens to be set to.
MODELED_EXACT = {"RM1", "RM2", "CMX2", "CMX2.5", "CMX3", "CMX4", "CMX5"}
def modeled(z):
    return z in MODELED_EXACT or bool(re.match(r"^(RSA|RSD|RTA)\d+$", z or ""))

CATS = "CAST(category_code AS text) IN ('6','12','13')"

def where(zips):
    if not zips: return CATS
    return f"{CATS} AND (" + " OR ".join(f"zip_code LIKE '{z}%'" for z in zips) + ")"

def grid(zips):
    return carto(f"""SELECT substr(zip_code,1,5) AS zip, replace(zoning,'-','') AS zone,
        count(*) AS n, sum(CASE WHEN total_area >= 360 THEN 1 ELSE 0 END) AS sized
        FROM opa_properties_public WHERE {where(zips)} GROUP BY 1,2""")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--city", action="store_true", help="every zip in the city, not just the configured ones")
    ap.add_argument("--zips", nargs="*", help="override the zip list for this run")
    ap.add_argument("--zones", action="store_true", help="summarize by zoning code instead of by zip")
    ap.add_argument("--min", type=int, default=1, help="hide rows below this count")
    a = ap.parse_args()
    zips = None if a.city else (a.zips or config.ZIPS)
    print(f"Counting vacant land in {'the whole city' if zips is None else str(len(zips)) + ' zips'} ...")
    rows = grid(zips)

    if a.zones:
        byz = collections.Counter()
        for r in rows: byz[r["zone"] or "(blank)"] += int(r["sized"])
        print(f"\n{'zone':10} {'lots >=360sf':>12}   units by right?")
        for z, n in byz.most_common():
            if n < a.min: continue
            print(f"{z:10} {n:>12}   {'yes' if modeled(z) else 'NO RULE YET'}")
        ok = sum(n for z, n in byz.items() if modeled(z))
        tot = sum(byz.values())
        print(f"\n{tot} lots total. {ok} ({100*ok//max(tot,1)}%) are in a zone the scorer can size and bid on.")
        print(f"{tot-ok} have no unit rule: they load and display, but get no unit count and no bid.")
        return

    byzip = collections.defaultdict(lambda: collections.Counter())
    for r in rows: byzip[r["zip"]][r["zone"] or "(blank)"] += int(r["sized"])
    cfg = set(config.ZIPS)
    print(f"\n{'zip':7} {'lots':>6} {'biddable':>9}   top zoning codes")
    tot = mod = 0
    for z in sorted(byzip):
        c = byzip[z]; n = sum(c.values()); mm = sum(v for k, v in c.items() if modeled(k))
        if n < a.min: continue
        tot += n; mod += mm
        top = ", ".join(f"{k} {v}" for k, v in c.most_common(4))
        print(f"{z:7} {n:>6} {mm:>9}{' *' if z in cfg else '  '} {top}")
    print(f"\n{tot} lots of 360 sq ft or more. {mod} sit in a zoning code the scorer can size and bid on.")
    print(f"{tot - mod} are in codes with no unit rule yet: they load and display, but get no unit count and no bid.")
    print("* = already in config.ZIPS")
    print(f"\nA full pull of these would skip trace roughly {int(tot * 0.74)} private owners, about ${tot * 0.74 * 0.007:.2f}.")

if __name__ == "__main__":
    main()
