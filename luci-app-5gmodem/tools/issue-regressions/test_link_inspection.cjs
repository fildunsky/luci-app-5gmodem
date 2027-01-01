const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
function load(name, start, end, result) {
    const src = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/', name+'.js'), 'utf8');
    return new Function('_', src.slice(src.indexOf('function '+start+'('), src.indexOf('function '+end+'('))+'return '+result)(x => x);
}
const priority = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/netpri.js'), 'utf8');
assert.doesNotMatch(priority, /linkInspection|Link diagnostics|link-inspect/);
assert.match(priority, /healthModal\(redraw\)/);
const util = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/mutil.js'), 'utf8');
const cycle = new Function(util.slice(util.indexOf('function cycleStart('),util.indexOf('return baseclass.extend('))+'return cycleBytes;')();
const rates = load('5gstats','rateSummary','usagePanel','rateSummary');
const data = {'a|2025-12':{rx:500,tx:200,days:{10:200,15:500}},'a|2026-01':{rx:30,tx:10,days:{3:40}},'b|2026-01':{rx:1000,tx:500}};
assert.equal(cycle(data,'a',new Date(2026,0,10),15),540);
assert.equal(cycle(data,'a',new Date(2026,0,15),15),0);
assert.equal(cycle(data,'a',new Date(2026,0,10),1),40);
assert.equal(rates([[0,500000],[3600,250000],[3660,0]],3600),'1.00 / 2.00');
