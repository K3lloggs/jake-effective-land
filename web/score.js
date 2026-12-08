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

function unitsFor(a, rule) {
  if (!a || a < 360) return 0;
  if (rule === 'overlay') { if (a < 1440) return Math.min(2, Math.floor(a / 360)); if (a < 1920) return 3; return 3 + Math.floor((a - 1919) / 480); }
  return Math.floor(Math.min(a, 1440) / 360) + Math.floor(Math.max(a - 1440, 0) / 480);
}
const r500 = x => Math.round(x / 500) * 500;
const clamp01 = x => Math.max(0, Math.min(1, x));
const kd = n => '$' + Math.round(n / 1000) + 'k';

// p: parcel. st: manual overrides ({lien}). S: settings. M: market around the lot from marketFor(), or null if not loaded.
function scoreParcel(p, st, S, M) {
  const lien = (st && st.lien != null) ? !!st.lien : !!p.lien;
  const units = unitsFor(p.area, S.rule), ppu = lien ? S.lienPpu : S.ppu;
  const jakeMax = units * ppu;                                              // Jake's rule
  const resale = M && M.resale ? M.resale : null;
  const marginMax = resale ? r500(resale * (1 - S.minMargin / 100)) : null;  // highest bid that still leaves the minimum profit
  const ceiling = marginMax != null ? Math.min(jakeMax, marginMax) : jakeMax;
  const capped = marginMax != null && marginMax < jakeMax;
  const target = r500(ceiling * 0.9), open = Math.min(target, r500(ceiling * S.openPct / 100));
  const spread = resale ? resale - target : null;                            // what is left for us at the target bid
  const why = [], add = (k, frac, t) => why.push({ id: k, k: LABELS[k], pts: Math.round(WEIGHTS[k] * clamp01(frac)), max: WEIGHTS[k], t });

  // 1. Right size
  const U = { 0: 0, 1: 0.1, 2: 0.35, 3: 0.75, 4: 1, 5: 0.8, 6: 0.7 };
  const uf = units in U ? U[units] : (units <= 8 ? 0.55 : 0.4);
  let shape = 0; const sh = [];
  if (p.fr >= 16) { shape += 0.6; sh.push(p.fr + ' ft wide'); } else if (p.fr >= 14) { shape += 0.35; sh.push(p.fr + ' ft wide, tight'); } else if (p.fr) sh.push('narrow, ' + p.fr + ' ft'); else { shape += 0.15; sh.push('width unknown'); }
  if (p.shape === 'E') { shape += 0.4; sh.push('rectangular'); } else if (p.shape === 'A') { shape += 0.2; sh.push('irregular'); } else sh.push('odd shape');
  add('fit', 0.75 * uf + 0.25 * shape, (units === 4 ? '4 units by right, the sweet spot' : units === 0 ? 'Too small for a unit' : units + ' unit' + (units > 1 ? 's' : '') + ' by right') + ' · ' + sh.join(', '));

  // 2. Room to sell
  if (!M) add('profit', 0.4, 'Builder sales data not loaded');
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
  const same = p.adj.some(a => a.same), any = p.adj.length > 0;
  if (same) { total += 3; why.push({ id: 'assemblage', k: 'Next-door bonus', pts: 3, max: 3, t: 'Next-door lot has the same owner' }); }
  else if (any) { total += 1; why.push({ id: 'assemblage', k: 'Next-door bonus', pts: 1, max: 3, t: 'Next-door lot is also on this list' }); }
  const tags = [];
  if (p.pub) tags.push('Public owner'); else if (p.exempt) { tags.push('Tax-exempt owner'); total -= 10; }
  if (lien) tags.push('Tax lien');
  if (overpaid) tags.push('Recent buyer');
  if (same) tags.push('Assemblage');
  if (p.pub) total = Math.min(total, 20);
  if (units === 0) total = Math.min(total, 15);
  total = Math.max(0, Math.min(100, Math.round(total)));
  const tier = p.pub ? 'P' : total >= TIERS.A ? 'A' : total >= TIERS.B ? 'B' : total >= TIERS.C ? 'C' : 'D';
  return { units, ppu, jakeMax, ceiling, capped, open, target, walk: ceiling, resale, spread, market: M || null, score: total, tier, why, tags, lien };
}
if (typeof module !== 'undefined') module.exports = { DEFAULTS, WEIGHTS, LABELS, TIERS, unitsFor, scoreParcel };
