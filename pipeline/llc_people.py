"""Find the people behind the companies that own lots, and get their phone numbers.

315 of your lots are owned by an LLC. A skip trace on a company name returns nothing useful,
so this resolves each company to its officers first, then traces those people.

Three sources, cheapest first:
  1. builders.json   companies you already profiled as buyers. Free, local, often already has phones.
  2. data.pa.gov     Pennsylvania's free open-data registry: entity number and registered address.
  3. PA DOS portal   officers and principals, through an Apify actor. About $0.002 a company. Needs --officers.

  python -m pipeline.llc_people --dry-run          what would be looked up, and what each source covers
  python -m pipeline.llc_people                    the two free sources
  python -m pipeline.llc_people --officers         also pull officers from the state portal (costs)
  python -m pipeline.llc_people --officers --trace do it all, then skip trace the officers for phones
  python -m pipeline.llc_people --merge-only       re-apply the cache after replacing parcels.json

Buyers, not sellers: 343 of the builders in web/data/builders.json have no named officer, so there is
nobody for pipeline.skiptrace_buyers to look up. This fills those in from the state registry.
  python -m pipeline.llc_people --builders --dry-run
  python -m pipeline.llc_people --builders --officers
Then: python -m pipeline.skiptrace_buyers --all --people 4

Everything caches in data/llc_people.json, so reruns only pay for companies you haven't done.
Results are written onto each lot as `llc` in web/data/parcels.json, and the app shows them
under the owner with dial buttons.
"""
import argparse, json, pathlib, re, time
import requests
from pipeline import fetch
from pipeline.skiptrace import token, trace_batch, COST_PER_RESULT

ROOT = pathlib.Path(__file__).resolve().parent.parent
PARCELS = ROOT / "web" / "data" / "parcels.json"
BUILDERS = ROOT / "web" / "data" / "builders.json"
CACHE = ROOT / "data" / "llc_people.json"
SOCRATA = "https://data.pa.gov/resource/3urc-uaba.json"
ACTOR = "rt-solutions~pennsylvania-business-entity-search"
API = "https://api.apify.com/v2"
SUFFIX = re.compile(r"\b(LLC|L L C|INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LP|L P|LLP|LTD|THE)\b")
S = requests.Session(); S.headers["User-Agent"] = "jake-effective-land/0.1 (personal research tool)"

def tc(s): return " ".join(w.capitalize() for w in str(s or "").split())
def clean(s): return re.sub(r"[^A-Z0-9 &]", " ", str(s or "").upper()).strip()
def key(s): return re.sub(r"\s+", " ", SUFFIX.sub(" ", clean(s))).strip()

def has_contact(p):
    c = p.get("contacts") or {}
    return bool(c.get("phones") or c.get("emails")) and c.get("match") == "matched"

def needs(p): return p.get("ent") and not p.get("pub") and not has_contact(p)

# ---------- 1. companies you already profiled as buyers
def from_builders(names, cache, log=print):
    try: B = json.loads(BUILDERS.read_text(encoding="utf-8"))["builders"]
    except Exception as e: return log(f"  builders.json unreadable: {str(e)[:120]}")
    idx = {}
    for b in B:
        for n in (b.get("llc_names") or []) + [b.get("name")]:
            if key(n): idx.setdefault(key(n), b)
    hit = 0
    for n in names:
        b = idx.get(key(n))
        if not b: continue
        ph = [h for h in (b.get("phones") or []) if isinstance(h, dict) and h.get("number")]
        people = [{"name": tc(x["name"]), "role": x.get("role", ""),
                   "phones": [h for h in ph if h.get("person", "").upper() == str(x["name"]).upper()], "emails": []}
                  for x in (b.get("people") or []) if x.get("name")]
        loose = [h for h in ph if not any(h in x["phones"] for x in people)]
        if loose and people: people[0]["phones"] += loose
        elif loose: people = [{"name": "(unnamed officer)", "role": "", "phones": loose, "emails": []}]
        if not people: continue
        c = cache.setdefault(key(n), {"name": n})
        c.update({"officers": people, "address": b.get("registered_address") or c.get("address"),
                  "source": "builders", "checked": time.strftime("%Y-%m-%d")})
        hit += 1
    log(f"  builders.json     {hit}/{len(names)} companies matched a buyer you already profiled")

# ---------- 2. the state's free open-data registry
def socrata_cols(log=print):
    r = S.get(SOCRATA, params={"$limit": 1}, timeout=60); r.raise_for_status()
    row = (r.json() or [{}])[0]
    pick = lambda *w: next((c for c in row if all(x in c.lower() for x in w)), None)
    cols = {"name": pick("name"), "num": pick("file") or pick("number") or pick("id"),
            "addr": pick("address") or pick("street"), "city": pick("city"), "zip": pick("zip"), "county": pick("county")}
    log(f"  open data columns: {json.dumps({k: v for k, v in cols.items() if v})}")
    if not cols["name"]: raise RuntimeError(f"no name column in {list(row)}")
    return cols

def from_opendata(names, cache, log=print, sleep=0.25):
    cols = socrata_cols(log); hit = 0
    todo = [n for n in names if not cache.get(key(n), {}).get("number")]
    for i, n in enumerate(todo):
        try:
            r = S.get(SOCRATA, params={"$q": clean(n), "$limit": 10}, timeout=60)
            if r.status_code == 429: time.sleep(5); r = S.get(SOCRATA, params={"$q": clean(n), "$limit": 10}, timeout=60)
            r.raise_for_status(); rows = r.json()
        except Exception as e:
            log(f"  open data stopped at {i}/{len(todo)}: {str(e)[:140]}"); break
        m = next((x for x in rows if key(x.get(cols["name"])) == key(n)), None) or (rows[0] if len(rows) == 1 else None)
        if m:
            c = cache.setdefault(key(n), {"name": n})
            c["legal_name"] = m.get(cols["name"]); c["number"] = m.get(cols["num"]) if cols["num"] else None
            a = " ".join(str(m.get(cols[k]) or "") for k in ("addr", "city", "zip") if cols.get(k)).strip()
            if a and not c.get("address"): c["address"] = a
            if cols.get("county"): c["county"] = m.get(cols["county"])
            c.setdefault("source", "opendata"); c["checked"] = time.strftime("%Y-%m-%d")
            hit += 1
        if (i + 1) % 50 == 0: log(f"    {i+1}/{len(todo)}"); CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        time.sleep(sleep)
    log(f"  data.pa.gov       {hit}/{len(todo)} companies matched (entity number and registered address)")

# ---------- 3. officers, through the state portal
def dig_people(obj, out=None, depth=0):
    """The actor's field names are not published, so pull anything that looks like a person out of the record."""
    out = [] if out is None else out
    if depth > 4: return out
    if isinstance(obj, dict):
        nm = next((obj[k] for k in obj if "name" in k.lower() and isinstance(obj[k], str) and obj[k].strip()), None)
        role = next((obj[k] for k in obj if any(w in k.lower() for w in ("role", "title", "position", "type")) and isinstance(obj[k], str)), "")
        if nm and any(w in " ".join(obj).lower() for w in ("role", "title", "officer", "principal", "position")):
            out.append({"name": tc(nm), "role": tc(role), "phones": [], "emails": []})
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and any(w in k.lower() for w in ("officer", "principal", "governor", "people", "person", "agent", "management")):
                dig_people(v, out, depth + 1)
            elif isinstance(v, list) and v and isinstance(v[0], dict): dig_people(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj: dig_people(v, out, depth + 1)
    seen, uniq = set(), []
    for p in out:
        if p["name"].upper() in seen or len(p["name"].split()) < 2: continue
        seen.add(p["name"].upper()); uniq.append(p)
    return uniq

def from_registry(names, cache, tok, log=print, batch=40):
    todo = [n for n in names if not cache.get(key(n), {}).get("officers")]
    log(f"  state portal      {len(todo)} companies to look up, about ${len(todo) * 0.0021:.2f}")
    h = {"Authorization": f"Bearer {tok}"}; hit = 0; raw = []
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        payload = {"mode": "lookup", "companyNames": [clean(n) for n in chunk], "matchType": "exact", "maxResultsPerSearch": 3}
        try:
            r = S.post(f"{API}/acts/{ACTOR}/runs", headers=h, json=payload, timeout=60)
            if r.status_code >= 400: raise RuntimeError(f"{r.status_code}: {r.text[:200]}")
            run = r.json()["data"]
            while run["status"] in ("READY", "RUNNING"):
                time.sleep(6); run = S.get(f"{API}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
            log(f"    batch {i//batch+1}: run {run['id']} {run['status']}")
            if run["status"] != "SUCCEEDED": raise RuntimeError(f"run ended {run['status']}")
            items = S.get(f"{API}/datasets/{run['defaultDatasetId']}/items", headers=h,
                          params={"format": "json", "clean": "true"}, timeout=120).json()
        except Exception as e:
            log(f"    FAILED: {str(e)[:220]}"); break
        raw += items[:2]
        miss = [n for n, it in zip(chunk, items) if isinstance(it, dict) and it.get("type") == "no-match"]
        if miss and len(miss) >= len(chunk) * 0.8:     # exact matching found almost nothing: retry on the bare name
            try:
                p2 = {"mode": "lookup", "companyNames": [key(n) for n in chunk], "matchType": "contains", "maxResultsPerSearch": 3}
                r = S.post(f"{API}/acts/{ACTOR}/runs", headers=h, json=p2, timeout=60); run = r.json()["data"]
                while run["status"] in ("READY", "RUNNING"):
                    time.sleep(6); run = S.get(f"{API}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
                items = S.get(f"{API}/datasets/{run['defaultDatasetId']}/items", headers=h,
                              params={"format": "json", "clean": "true"}, timeout=120).json()
                log(f"    batch {i//batch+1}: exact names matched nothing, retried on the bare name: "
                    f"{sum(1 for it in items if isinstance(it, dict) and it.get('type') != 'no-match')} hits")
                raw += items[:2]
            except Exception as e: log(f"    loose retry failed: {str(e)[:160]}")
        by = {}
        for it in items:
            nm = next((it[k] for k in it if "name" in k.lower() and isinstance(it[k], str)), "")
            by.setdefault(key(nm), it)
        for n in chunk:
            it = by.get(key(n))
            if not it: continue
            c = cache.setdefault(key(n), {"name": n})
            people = dig_people(it)
            if people: c["officers"] = people; hit += 1
            num = next((it[k] for k in it if any(w in k.lower() for w in ("entitynumber", "entity_number", "filenumber", "file_number")) and it[k]), None)
            if num and not c.get("number"): c["number"] = str(num)
            c["source"] = "registry"; c["checked"] = time.strftime("%Y-%m-%d")
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    if raw: (ROOT / "data" / "llc_registry_sample.json").write_text(json.dumps(raw[:4], indent=1), encoding="utf-8")
    log(f"  state portal      {hit}/{len(todo)} companies returned officers"
        + ("  (a sample record is in data/llc_registry_sample.json if the names look wrong)" if raw else ""))

# ---------- 4. phones for those officers
def do_trace(cache, tok, log=print, batch=25, limit=None):
    jobs = []
    for k, c in cache.items():
        for o in c.get("officers") or []:
            if o.get("phones") or o.get("emails") or o.get("traced"): continue
            if o["name"].startswith("("): continue
            jobs.append((k, o))
    if limit: jobs = jobs[:limit]
    log(f"  skip trace        {len(jobs)} officers, about ${len(jobs) * COST_PER_RESULT:.2f}")
    for i in range(0, len(jobs), batch):
        chunk = jobs[i:i + batch]
        q, owners, res = {}, {}, {}
        for j, (k, o) in enumerate(chunk):
            kid = f"{k}#{j}"; owners[kid] = o["name"]
            a = str(cache[k].get("address") or "")
            parts = [x.strip() for x in a.split(",") if x.strip()]
            if len(parts) >= 3 and re.match(r"^\d", parts[0]):
                q[kid] = ("street_citystatezip", f"{parts[0]}; {', '.join(parts[1:])} | {o['name']}")
            else:
                q[kid] = ("name", f"{o['name']}; Philadelphia, PA")
        try: hit = trace_batch(tok, q, owners, res, [])
        except Exception as e: log(f"    FAILED: {str(e)[:200]}"); break
        for kid, c in res.items():
            j = int(kid.split("#")[1]); o = chunk[j][1]
            o["phones"] = [{"number": h["number"], "type": h.get("type", ""), "last_seen": h.get("last_seen", ""),
                            "person": o["name"], "via": "officer", "match": c.get("match", "")} for h in c.get("phones", [])]
            o["emails"] = c.get("emails", [])
        for k, o in chunk: o["traced"] = time.strftime("%Y-%m-%d")
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        log(f"    batch {i//batch+1}: {len(hit)}/{len(chunk)} found")
    got = sum(1 for k, c in cache.items() for o in c.get("officers") or [] if o.get("phones"))
    log(f"  skip trace        {got} officers now have a phone")

def builders_mode(cache, officers, dry, log=print):
    """Give the phoneless builders an officer to look up, so the buyer skip trace has a name."""
    doc = json.loads(BUILDERS.read_text(encoding="utf-8")); B = doc["builders"]
    need = [b for b in B if not (b.get("people") or [])]
    have = [b for b in B if b.get("phones")]
    log(f"{len(B)} builders: {len(have)} have a phone, {len(need)} have no named officer at all.")
    act = [b for b in need if (b.get("acq_12m") or 0) > 0]
    log(f"{len(act)} of those bought land in the last 12 months, so they are the ones worth resolving.")
    names, seen = [], set()
    for b in need:
        if key(b["name"]) in seen: continue
        seen.add(key(b["name"])); names.append(b["name"])
    if dry:
        for n in names[:12]: log("    " + n)
        if len(names) > 12: log(f"    ... and {len(names)-12} more")
        log(f"\nThe registry step costs about ${len(names)*0.0021:.2f}. Tracing the officers it finds is"
            f" about $0.007 each on top, through pipeline.skiptrace_buyers.")
        return
    try: from_opendata(names, cache, log)
    except Exception as e: log(f"  data.pa.gov       SKIPPED: {str(e)[:160]}")
    if officers: from_registry(names, cache, token(), log)
    CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    got = 0
    for b in need:
        c = cache.get(key(b["name"]))
        if not c: continue
        off = c.get("officers") or []
        if off:
            b["people"] = [{"name": o["name"], "role": o.get("role", "")} for o in off if o.get("name")]
            got += 1
        if c.get("number") and not b.get("entity_number"): b["entity_number"] = c["number"]
        if c.get("address") and not b.get("registered_address"): b["registered_address"] = c["address"]
    BUILDERS.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    log(f"\n{got} builders now have a named officer. Next: python -m pipeline.skiptrace_buyers --all --people 4")

def merge(parcels, cache):
    n = 0
    for p in parcels:
        if not p.get("ent") or p.get("pub"): p.pop("llc", None); continue
        c = cache.get(key(p["owner"]))
        if not c: p.pop("llc", None); continue
        off = [o for o in (c.get("officers") or [])]
        p["llc"] = {k: v for k, v in (("number", c.get("number")), ("legal_name", c.get("legal_name")),
                                      ("address", c.get("address")), ("county", c.get("county")),
                                      ("source", c.get("source")), ("officers", off)) if v}
        if off and any(o.get("phones") for o in off): n += 1
    return n

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--officers", action="store_true"); ap.add_argument("--trace", action="store_true")
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--merge-only", action="store_true")
    ap.add_argument("--limit", type=int); ap.add_argument("--sleep", type=float, default=0.25)
    ap.add_argument("--builders", action="store_true", help="resolve officers for builders.json instead of the seller lots")
    a = ap.parse_args()
    if a.builders:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
        CACHE.parent.mkdir(exist_ok=True)
        builders_mode(cache, a.officers, a.dry_run)
        return
    parcels = json.loads(PARCELS.read_text(encoding="utf-8"))
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    CACHE.parent.mkdir(exist_ok=True)
    def save():
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        n = merge(parcels, cache)
        PARCELS.write_text(json.dumps(parcels, separators=(",", ":")), encoding="utf-8")
        return n
    if a.merge_only:
        print(f"{save()} company-owned lots now carry a reachable officer."); return
    lots = [p for p in parcels if needs(p)]
    names, first = [], {}
    for p in lots:
        if key(p["owner"]) not in first: first[key(p["owner"])] = p["owner"]; names.append(p["owner"])
    if a.limit: names = names[: a.limit]
    print(f"{len(lots)} company-owned lots with no reachable owner, {len(names)} distinct companies "
          f"({sum(1 for n in names if cache.get(key(n), {}).get('officers'))} already resolved).")
    if a.dry_run:
        for n in names[:15]: print("   ", n)
        if len(names) > 15: print(f"    ... and {len(names)-15} more")
        print(f"\nFree sources run first. --officers adds the state portal, about ${len(names)*0.0021:.2f}.")
        return
    from_builders(names, cache, print)
    try: from_opendata(names, cache, print, a.sleep)
    except Exception as e: print(f"  data.pa.gov       SKIPPED: {str(e)[:200]}")
    if a.officers: from_registry(names, cache, token(), print)
    if a.trace: do_trace(cache, token(), print)
    n = save()
    withph = sum(1 for c in cache.values() for o in c.get("officers") or [] if o.get("phones"))
    print(f"\nDone. {len(cache)} companies in the cache, {withph} officers with a phone, "
          f"{n} lots now carry a reachable officer. Refresh the app to see them under the owner.")

if __name__ == "__main__":
    main()
