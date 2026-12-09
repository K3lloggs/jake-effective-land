// Jake Effective Land: the lot score and the bid ladder. One file, used by the app and by scripts/score_cli.js.
//
// Jake's rule (his numbers): pay up to $20,000 per unit the lot can legally hold, $12,000 with a tax lien. 4 units is the sweet spot.
//
// The score answers: "Can we buy this fast, at Jake's price, and sell it fast for a profit?"  0-100, four parts:
//   fit     25  Right size.   4 units by right scores full. Wide, rectangular lots score higher.
//   profit  30  Room to sell. What builders pay nearby (see buyers.js marketFor) minus our target bid.
//   demand  25  Sells fast.   How many builders bought land around this lot recently.
//   seller  20  Buys fast.    Signs the owner will sell, and whether we can reach them today.
// The city's assessed value (OPA) is NOT used. It is not what land trades at.
const DEFAULTS = { ppu: 20000, lienPpu: 12000, openPct: 70, minMargin: 20, rule: 'base', sender: '', phone: '', email: '' };
const WEIGHTS = { fit: 25, profit: 30, demand: 25, seller: 20 };
const LABELS = { fit: 'Right size', profit: 'Room to sell', demand: 'Sells fast', seller: 'Buys fast' };
const BK = 4, YK = 3;                                         // demand levels off around these counts
const TIERS = { A: 65, B: 52, C: 40 };                     // Prime, Strong, Maybe. Below Maybe is Pass.

// How many units a lot holds by right, by zoning code. Only codes whose rule has actually been
// checked are listed. An unlisted code returns 0, which caps the score and keeps the lot out of the
// call queue, rather than inventing a bid from RM-1 math that does not apply to it.
//   rm1  the RM-1 density formula below
//   one  single-family: RSA is attached, RSD is detached
//   two  two-family attached
const ZONE_RULES = {
  RM1: 'rm1',
  RM2: 'rm1'             // denser than RM-1 in reality, so this unit count is a floor, not the cap
};
const zoneKey = z => String(z || '').replace(/-/g, '').toUpperCase();
// RSA and RSD are single-family by right whatever the number, RTA is two-family, so match the
// family rather than listing every variant: the city's data carries RSA-1 through RSA-6 already.
function zoneRule(zone) {
  const z = zoneKey(zone);
  if (ZONE_RULES[z]) return ZONE_RULES[z];
  if (/^(RSA|RSD)\d+$/.test(z)) return 'one';
  if (/^RTA\d+$/.test(z)) return 'two';
  return null;
}
const zoneModeled = z => !!zoneRule(z);
// Zones where housing is not a by-right use at all: heavy industrial, parks and open space,
// institutional, auto-oriented commercial. OPA calls these vacant land, but they are not
// development sites, so they are listed and never ranked. ICMX and IRMX are deliberately absent:
// both allow residential, so they are scored on what we can measure instead.
const NON_RESIDENTIAL = /^(I[123]|IP|SP[A-Z]*|CA[12])$/;

function unitsFor(a, rule, zone) {
  if (!a || a < 360) return 0;
  // zone undefined means an older caller that predates zoning codes: keep the RM-1 behavior.
  const kind = zone === undefined ? 'rm1' : zoneRule(zone);
  if (!kind) return 0;
  if (kind === 'one') return 1;
  if (kind === 'two') return a >= 720 ? 2 : 1;
  if (rule === 'overlay') { if (a < 1440) return Math.min(2, Math.floor(a / 360)); if (a < 1920) return 3; return 3 + Math.floor((a - 1919) / 480); }
  return Math.floor(Math.min(a, 1440) / 360) + Math.floor(Math.max(a - 1440, 0) / 480);
}
const r500 = x => Math.round(x / 500) * 500;
const clamp01 = x => Math.max(0, Math.min(1, x));
const kd = n => '$' + Math.round(n / 1000) + 'k';

// p: parcel. st: manual overrides ({lien}). S: settings. M: market around the lot from marketFor(), or null if not loaded.
function scoreParcel(p, st, S, M) {
  const lien = (st && st.lien != null) ? !!st.lien : !!p.lien;
  const units = unitsFor(p.area, S.rule, p.zone || ''), ppu = lien ? S.lienPpu : S.ppu;
  const nonres = NON_RESIDENTIAL.test(zoneKey(p.zone));
  const unzoned = !nonres && units === 0 && p.area >= 360;   // big enough, but its zoning code has no rule yet
  // Size and profit both reduce to units, so neither can be judged without a unit rule. Demand and
  // the seller do not depend on zoning at all, so they are scored normally and the lot is ranked on
  // them, against the smaller total those two parts are worth.
  const partial = unzoned || nonres;
  const jakeMax = units * ppu;                                              // Jake's rule
  const resale = M && M.resale ? M.resale : null;
  const marginMax = resale ? r500(resale * (1 - S.minMargin / 100)) : null;  // highest bid that still leaves the minimum profit
  const ceiling = marginMax != null ? Math.min(jakeMax, marginMax) : jakeMax;
  const capped = marginMax != null && marginMax < jakeMax;
  const target = r500(ceiling * 0.9), open = Math.min(target, r500(ceiling * S.openPct / 100));
  const spread = resale ? resale - target : null;                            // what is left for us at the target bid
  const why = [], add = (k, frac, t, skip) => why.push({ id: k, k: LABELS[k], t, skip: !!skip,
    pts: skip ? 0 : Math.round(WEIGHTS[k] * clamp01(frac)), max: skip ? 0 : WEIGHTS[k] });

  // 1. Right size
  const U = { 0: 0, 1: 0.1, 2: 0.35, 3: 0.75, 4: 1, 5: 0.8, 6: 0.7 };
  const uf = units in U ? U[units] : (units <= 8 ? 0.55 : 0.4);
  let shape = 0; const sh = [];
  if (p.fr >= 16) { shape += 0.6; sh.push(p.fr + ' ft wide'); } else if (p.fr >= 14) { shape += 0.35; sh.push(p.fr + ' ft wide, tight'); } else if (p.fr) sh.push('narrow, ' + p.fr + ' ft'); else { shape += 0.15; sh.push('width unknown'); }
  if (p.shape === 'E') { shape += 0.4; sh.push('rectangular'); } else if (p.shape === 'A') { shape += 0.2; sh.push('irregular'); } else sh.push('odd shape');
  add('fit', 0.75 * uf + 0.25 * shape, (units === 4 ? '4 units by right, the sweet spot'
    : nonres ? (p.zone || 'This zoning') + ' is not zoned for housing by right'
    : unzoned ? 'Zoning ' + (p.zone || 'unknown') + ' has no unit rule yet, so units are unknown'
    : units === 0 ? 'Too small for a unit' : units + ' unit' + (units > 1 ? 's' : '') + ' by right') + ' · ' + sh.join(', '), partial);

  // 2. Room to sell
  if (partial) add('profit', 0, resale ? 'Builders pay about ' + kd(resale) + ' nearby (' + M.sales + ' sales), but there is no bid to compare until the zoning is checked'
                                      : 'No bid until the zoning is checked', true);
  else if (!M) add('profit', 0.4, 'Builder sales data not loaded');
  else if (!resale) add('profit', 0.25, 'Too few nearby land sales to price it (' + M.sales + ')');
  else if (!units) add('profit', 0, 'No bid on this lot');
  else {
    // Profit only counts if the owner might say yes: the further our bid sits under what builders pay, the less likely a yes.
    const share = target / resale, realistic = clamp01((share - 0.2) / 0.5);   // 0 at a fifth of the going price, full at 70%
    add('profit', realistic * (0.5 * clamp01(spread / resale / 0.4) + 0.5 * clamp01(spread / 80000)),
      'Builders pay about ' + kd(resale) + ' nearby (' + M.sales + ' sales). Our ' + kd(target) + ' target leaves ' + kd(spread)
      + (share < 0.35 ? ', but that bid is only ' + Math.round(share * 100) + '% of the going price, so the owner is unlikely to take it' : '')
      + (capped ? '. Bid capped to keep ' + S.minMargin + '% profit' : ''));
  }

  // 3. Sells fast
  if (!M) add('demand', 0.4, 'Builder sales data not loaded');
  else add('demand', 0.6 * (1 - Math.exp(-M.builders / BK)) + 0.4 * (1 - Math.exp(-M.buys12 / YK)),
    M.builders ? M.builders + ' builder' + (M.builders > 1 ? 's' : '') + ' bought within about four blocks in 2 yrs, ' + M.buys12 + ' purchase' + (M.buys12 === 1 ? '' : 's') + ' this year' : 'No builder has bought nearby in 2 yrs');

  // 4. Buys fast
  let s = 0; const sr = [];
  if (p.hold == null) { s += 4; sr.push('no sale on record'); }
  else if (p.hold >= 20) { s += 6; sr.push('held ' + Math.round(p.hold) + ' yrs'); }
  else if (p.hold >= 10) { s += 5; sr.push('held ' + Math.round(p.hold) + ' yrs'); }
  else if (p.hold >= 5) { s += 3; sr.push('held ' + Math.round(p.hold) + ' yrs'); }
  else if (p.hold >= 2) { s += 1; sr.push('held ' + Math.round(p.hold) + ' yrs'); }
  else sr.push('bought within 2 yrs');
  if (lien) { s += 5; sr.push('tax lien'); }
  if (!p.ent) { s += 3; sr.push('individual owner'); }
  if (p.oos) { s += 3; sr.push('out-of-state owner'); } else if (p.ooc) { s += 2; sr.push('owner outside Philadelphia'); }
  if (p.sp != null && p.sp <= 1000 && p.hold >= 3) { s += 1; sr.push('nominal last transfer'); }
  const reach = p.contacts && p.contacts.match === 'matched' && ((p.contacts.phones || []).length || (p.contacts.emails || []).length);
  if (reach) { s += 4; sr.push('phone or email on file'); }
  let overpaid = false;
  if (p.sp > ceiling && p.hold != null && p.hold < 6 && ceiling > 0) { s -= 8; overpaid = true; sr.push('paid ' + kd(p.sp) + ' in ' + p.sd.slice(0, 4) + ', above our ceiling'); }
  add('seller', s / 20, sr.join(', '));

  let total = why.reduce((a, w) => a + w.pts, 0);
  let maxScore = why.reduce((a, w) => a + w.max, 0);
  const same = p.adj.some(a => a.same), any = p.adj.length > 0;
  if (same) { total += 3; maxScore += 3; why.push({ id: 'assemblage', k: 'Next-door bonus', pts: 3, max: 3, t: 'Next-door lot has the same owner' }); }
  else if (any) { total += 1; maxScore += 3; why.push({ id: 'assemblage', k: 'Next-door bonus', pts: 1, max: 3, t: 'Next-door lot is also on this list' }); }
  const tags = [];
  if (p.pub) tags.push('Public owner'); else if (p.exempt) { tags.push('Tax-exempt owner'); total -= 10; }
  if (lien) tags.push('Tax lien');
  if (overpaid) tags.push('Recent buyer');
  if (same) tags.push('Assemblage');
  if (unzoned) tags.push('Zoning not modeled');
  if (nonres) tags.push('Not zoned for housing');
  if (p.pub) total = Math.min(total, 20);
  if (units === 0 && !partial) total = Math.min(total, 15);   // genuinely too small to hold a unit
  total = Math.max(0, Math.min(maxScore, Math.round(total)));
  // Z and X are not grades on the A-D scale. Their score is out of maxScore, not out of 100, so they
  // are ranked against each other rather than mixed in with lots we can price.
  const tier = nonres ? 'X' : p.pub ? 'P' : unzoned ? 'Z'
    : total >= TIERS.A ? 'A' : total >= TIERS.B ? 'B' : total >= TIERS.C ? 'C' : 'D';
  return { units, ppu, jakeMax, ceiling, capped, open, target, walk: ceiling, resale, spread, market: M || null,
    score: total, maxScore, partial, tier, why, tags, lien, unzoned, nonres };
}
if (typeof module !== 'undefined') module.exports = { DEFAULTS, WEIGHTS, LABELS, TIERS, ZONE_RULES, zoneRule, zoneModeled, unitsFor, scoreParcel };
