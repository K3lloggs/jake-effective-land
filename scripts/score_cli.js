// Score web/data/parcels.json with the same code the app uses and write a CSV.
//   node scripts/score_cli.js > data/scored.csv
const fs = require('fs'), path = require('path');
const J = f => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'web', 'data', f), 'utf8'));
const { DEFAULTS, scoreParcel } = require('../web/score.js');
const { indexProjects, allProjects, marketFor } = require('../web/buyers.js');
const P = J('parcels.json');
let projects = null;
try { projects = allProjects(indexProjects(J('projects.geojson'))); } catch (e) { console.error('No projects.geojson: scoring without market data.'); }
const q = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
const cols = ['score','tier','id','addr','zip','zone','area','fr','units','lien','open','target','walk','resale','spread','builders_nearby','why','owner','name','mail','mcity','mst','mzip','tags'];
console.log(cols.join(','));
P.map(p => { const M = projects ? marketFor(p, projects) : null, r = scoreParcel(p, null, DEFAULTS, M);
    return { ...p, ...r, builders_nearby: M ? M.builders : '', why: r.why.map(w => w.k + ' ' + w.pts + '/' + w.max).join('; ') }; })
  .sort((a, b) => b.score - a.score)
  .forEach(r => console.log(cols.map(c => q(Array.isArray(r[c]) ? r[c].join(', ') : r[c])).join(',')));
