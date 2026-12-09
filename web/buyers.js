// Market and buyers. Everything here is built from one source: what builders actually paid for land, and where.
// Used by the app and by scripts/score_cli.js.
//
// Two questions it answers for a lot:
//   marketFor(lot)  -> what would a builder pay for it, and how many builders are buying around it?
//   rankBuyers(lot) -> which builders should we call first?
//
// Buyer match, 0-100, four plain parts:
//   nearby   45  Buys near this lot. Their land purchases within RADIUS_MI, newer and closer count more.
//   active   35  Buying now. Purchases in the last 12 months, how recent the last one was, and whether they are speeding up.
//   size     10  Builds this size. Their typical unit count against what this lot allows.
//   finishes 10  Finishes projects. They build and sell what they buy, so they come back for more land.
const RADIUS_MI = 0.75, TOP_N = 8;
const BLOCKS_MI = 0.25;          // about four blocks: the area that decides how fast one lot sells
const CAUTIOUS = 0.35;           // price from the lower end of nearby sales, since some of them included a building to tear down
const BUYER_WEIGHTS = { nearby: 45, active: 35, size: 10, finishes: 10 };
const BUYER_LABELS = { nearby: 'Buys near this lot', active: 'Buying now', size: 'Builds this size', finishes: 'Finishes projects' };
const HALF_LIFE_MO = 18;          // a purchase 18 months old counts half as much as one made today
const PRICE_MIN = 15000, PRICE_MAX = 750000, PRICE_MAX_UNITS = 6, PRICE_MONTHS = 48, TYPICAL_LOT_SF = 1500;

function milesBetween(lat1, lng1, lat2, lng2) {
  const R = 3958.8, k = Math.PI / 180;
  const dLat = (lat2 - lat1) * k, dLng = (lng2 - lng1) * k;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * k) * Math.cos(lat2 * k) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}
const monthsAgo = (iso, now) => iso ? Math.max(0, (now - Date.parse(iso)) / 2629800000) : null;
const fresh = mo => mo == null ? 0 : Math.pow(0.5, mo / HALF_LIFE_MO);
const sat = (x, k) => 1 - Math.exp(-x / k);            // rises fast, then levels off: the 10th purchase adds less than the 1st

// GeoJSON project points -> { builder_id: [{lat, lng, date, ...properties}] }. date = land purchase, else first permit.
function indexProjects(geojson) {
  const idx = {};
  for (const f of (geojson && geojson.features) || []) {
    if (!f.geometry || f.geometry.type !== 'Point') continue;
    const [lng, lat] = f.geometry.coordinates, id = f.properties.builder_id;
    (idx[id] = idx[id] || []).push(Object.assign({ lat, lng, date: f.properties.land_bought || f.properties.first_permit || null }, f.properties));
  }
  return idx;
}
const allProjects = idx => [].concat(...Object.values(idx));

function weightedQuantile(pairs, q) {                  // [[value, weight]], q = 0.5 is the median
  pairs.sort((a, b) => a[0] - b[0]);
  const half = pairs.reduce((s, p) => s + p[1], 0) * q;
  let acc = 0;
  for (const [v, w] of pairs) { acc += w; if (acc >= half) return v; }
  return pairs.length ? pairs[pairs.length - 1][0] : null;
}

// What the land market around a lot looks like.
//   resale    what a builder would likely pay for this lot: the typical nearby land purchase, adjusted for lot size
//   sales     how many nearby purchases that estimate rests on (under 3 = no estimate)
//   builders  different builders who bought within BLOCKS_MI (about four blocks) in the last 24 months
//   buys12    land purchases within BLOCKS_MI in the last 12 months
function marketFor(lot, projects, now) {
  now = now || Date.now();
  const out = { resale: null, sales: 0, typical: null, builders: 0, buys12: 0 };
  if (!lot || lot.lat == null) return out;
  const who = new Set(), prices = [];
  for (const pr of projects) {
    if (Math.abs(pr.lat - lot.lat) > 0.012) continue;                       // quick reject, about 0.8 mi
    const mi = milesBetween(lot.lat, lot.lng, pr.lat, pr.lng);
    if (mi > RADIUS_MI) continue;
    const mo = monthsAgo(pr.land_bought, now);
    if (mo == null) continue;
    if (mi <= BLOCKS_MI && mo <= 24) who.add(pr.builder_id);
    if (mi <= BLOCKS_MI && mo <= 12) out.buys12++;
    if (mo <= PRICE_MONTHS && pr.land_price >= PRICE_MIN && pr.land_price <= PRICE_MAX && !(pr.units > PRICE_MAX_UNITS))
      prices.push([pr.land_price, fresh(mo) * (1 - 0.5 * mi / RADIUS_MI)]);
  }
  out.builders = who.size; out.sales = prices.length;
  if (prices.length >= 3) {
    out.typical = weightedQuantile(prices, CAUTIOUS);
    const size = lot.area ? Math.max(0.6, Math.min(1.6, Math.sqrt(lot.area / TYPICAL_LOT_SF))) : 1;   // bigger lots fetch more, less than in proportion
    out.resale = Math.round(out.typical * size / 500) * 500;
  }
  return out;
}

function buyerParts(b, mine, lot, lotUnits, now) {
  const nearby = [];
  let pull = 0;
  for (const pr of mine || []) {
    const mi = milesBetween(lot.lat, lot.lng, pr.lat, pr.lng);
    if (mi > RADIUS_MI) continue;
    const mo = monthsAgo(pr.date, now);
    nearby.push(Object.assign({ miles: mi, months: mo }, pr));
    pull += fresh(mo == null ? 60 : mo) * (1 - 0.5 * mi / RADIUS_MI);
  }
  nearby.sort((x, y) => x.miles - y.miles);
  const last = monthsAgo(b.last_activity, now);
  const parts = {
    nearby: 100 * sat(pull, 1.5),
    active: 50 * sat(b.acq_12m || 0, 3) + 30 * Math.pow(0.5, (last == null ? 36 : last) / 9) + 0.2 * (b.s_trend || 0),
    size: b.median_units && lotUnits ? 100 * Math.exp(-Math.abs(Math.log(b.median_units / lotUnits))) : 50,
    finishes: ((b.s_sell_through == null ? 50 : b.s_sell_through) + (b.s_speed == null ? 50 : b.s_speed)) / 2,
  };
  return { parts, nearby, last };
}

function buyerReason(b, nearby, last, lot) {
  const out = [], recent = nearby.filter(x => x.months != null && x.months <= 24).length;
  if (recent) out.push(recent + ' buy' + (recent > 1 ? 's' : '') + ' within ' + RADIUS_MI + ' mi in 2 yrs');
  else if (nearby.length) out.push(nearby.length + ' older project' + (nearby.length > 1 ? 's' : '') + ' nearby');
  else out.push('Nothing nearby yet');
  if (b.acq_12m) out.push(b.acq_12m + ' lot' + (b.acq_12m > 1 ? 's' : '') + ' bought citywide this year');
  if (last != null) out.push(last < 1.5 ? 'active this month' : 'last active ' + Math.round(last) + ' mo ago');
  return out.join(' · ');
}

// lot: {lat, lng, area}. lotUnits: units the lot allows. Returns the best buyers first.
function rankBuyers(lot, builders, projectIndex, opts) {
  opts = opts || {};
  const now = opts.now || Date.now(), top = opts.top || TOP_N;
  if (!lot || lot.lat == null) return [];
  const out = [];
  for (const b of builders) {
    const { parts, nearby, last } = buyerParts(b, projectIndex[b.builder_id], lot, opts.units, now);
    let match = 0;
    for (const k in BUYER_WEIGHTS) match += parts[k] * BUYER_WEIGHTS[k] / 100;
    out.push({ builder: b, nearby, parts, match: Math.round(match), reason: buyerReason(b, nearby, last, lot) });
  }
  out.sort((x, y) => y.match - x.match || y.nearby.length - x.nearby.length);
  const list = out.slice(0, top);
  if (opts.must) {
    const at = out.findIndex(x => x.builder.builder_id === opts.must);
    if (at >= top) { out[at].rank = at + 1; out[at].of = out.length; list.push(out[at]); }
  }
  return list;
}

if (typeof module !== 'undefined') module.exports = { RADIUS_MI, BLOCKS_MI, TOP_N, BUYER_WEIGHTS, BUYER_LABELS, milesBetween, indexProjects, allProjects, marketFor, rankBuyers };
