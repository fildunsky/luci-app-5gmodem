const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const detail = fs.readFileSync(path.join(dir, '5gdetail.js'), 'utf8');
const rows = new Function('_', 'mutil',
    detail.slice(detail.indexOf('var CELL_ROWS ='), detail.indexOf('function renderCellRows(')) +
    'return CELL_ROWS;')(text => text, { cellVal: v => v === '-' ? '' : v });
const power = rows.find(row => row.id === 'txpower').text;
assert.equal(power({ txpower: '-' }), '');
assert.equal(power({ txpower: '-', tx_idle: '1' }), 'registered, idle');
assert.equal(power({ txpower: '0 dBm', tx_idle: '1' }), '0 dBm');
assert.equal(power({ txpower: '-', gps_radio_limit: '1' }), 'Unavailable while GPS is on');
assert.equal(power({ txpower: '12 dBm', gps_radio_limit: '1' }), '12 dBm');

const antenna = { style: {}, getAttribute: () => '1' };
const paintAnt = new Function('document', detail.slice(detail.indexOf('function fillAntPorts('),
    detail.indexOf('function active_select(')) + 'return fillAntPorts;')({ getElementById: () => antenna });
// The shared receive-chain cache owns continuity. Never keep a table from a
// previous cell when the current snapshot explicitly has no matching reading.
paintAnt(null, '-', false, '', false);
assert.equal(antenna.style.display, 'none');
antenna.style.display = '';
paintAnt(null, '-', false, '', true);
assert.equal(antenna.style.display, 'none');

const gps = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/gps.js'), 'utf8');
const notice = new Function('src', 'j', 'running',
    'return ' + gps.match(/rx\.radioNote\.style\.display = (.*);/)[1]);
assert.equal(notice('at', { family: 'compal' }, true), '');
assert.equal(notice('at', { family: 'compal' }, false), 'none');
assert.equal(notice('at', { family: 'foxconn' }, true), 'none');
assert.equal(notice('mm', { family: 'compal' }, true), 'none');

const start = detail.indexOf('networkcard.METRICS.forEach(function(metric)', detail.indexOf('function applyMetrics('));
const render = new Function('json', 'document', 'networkcard', 'metrics', 'E', '_',
    detail.slice(start, detail.indexOf('renderCellRows(json);', start)));
const view = { style: {} };
const paint = json => render(json, { getElementById: () => view },
    { METRICS: [['csq']], paintMetric() {} });
for (const csq of [0, '0', 16]) {
    paint({ csq, signal: '0' });
    assert.equal(view.style.visibility, 'visible');
}
paint({ csq: '-', signal: '75' });
assert.equal(view.style.visibility, 'hidden');
