'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const views = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const read = name => fs.readFileSync(path.join(views, name + '.js'), 'utf8');
const page = read('5gdetail');
const card = new Function('baseclass', read('networkcard'))({ extend: obj => obj });
const line = { classList: { toggle(key, value) { line[key] = value; } } };
const el = { 'sc-lamp': {}, 'sc-text': {parentElement:line}, connst: {}, conndur: {} };
const doc = { getElementById: id => el[id] };
const code = (start, end) => {
    const from = page.indexOf(start), to = page.indexOf(end, from);
    assert.ok(from >= 0 && to > from);
    return page.slice(from, to);
};
const paint = new Function('document', '_', 'mutil', 'networkcard', 'Date', 'String',
    code('function simProblem(', 'function noAtStatusText(') +
    code('var _simpleLinks =', '// The legacy RAT gradients') +
    code('var _connBase = null;', 'window.setInterval(connTick') +
    'function simpleOn(){return true;} var E, _lastJson, wicon = "";\n' +
    'return function(json,links){_lastJson=json;simpleLinks(links,Date.now());\n' +
    code("if (document.getElementById('connst')) {", 'updateUsbFlapWarn(json);') +
    'return { ok: dataSessionUp(json), tick: connTick }; }'
)(doc, s => s, { localizeBytes: s => s, formatDuration: card.formatDuration },
  { ...card, paintConnection: (_, view, seconds, rx, tx) => { view.stats = [seconds, rx, tx]; } },
  { now: () => now }, Object.assign(value => String(value), { format: s => s }));
let now = 1000;
const session = { registration:'1', data_connected:true, conn_status:'Connected', signal:'60',
    modem:'Yota', rx:'10 MiB', tx:'2 MiB' };
const reading = paint({ ...session, ipaddr:'192.0.2.9', conn_time_sec:'629', age:'2' });
assert.equal(reading.ok, true);
assert.equal(el['sc-text'].textContent, 'Online');
assert.deepEqual(el.connst.stats, [631, '10 MiB', '2 MiB']);
now += 1000;
reading.tick();
assert.equal(el.conndur.textContent, '10:32');
assert.equal(paint({ ...session, registration:'5', conn_time:'-' }).ok, true);
assert.deepEqual(el.connst.stats, ['-', '10 MiB', '2 MiB']);
const lost = paint({ ...session, registration:'2', data_connected:false, conn_status:'Connecting', conn_time:'-' });
assert.equal(lost.ok, false);
assert.notEqual(el['sc-text'].textContent, 'Online');
now += 2000;
lost.tick();
assert.equal(el.conndur.textContent, '10:32');
paint({ registration:'1', modem:'Other', signal:'50' });
assert.equal(el['sc-text'].textContent, 'Registered on the network, connecting…');

// ZTE can confirm a session via CGACT while its web panel omits all counters.
const zte = { backend:'hilink', modem:'ZTE', registration:'1', ipaddr:'192.0.2.2',
    conn_status:'ppp_connected', data_connected:true };
paint(zte);
assert.equal(el.connst.textContent, 'Online');
assert.equal(el['sc-text'].textContent, 'Online');
paint({...zte, data_connected:undefined, ipaddr:'-', ipaddr6:'2001:db8::1'});
assert.equal(el.connst.textContent, 'Online');
assert.equal(el['sc-lamp'].className, 'netpri-svcdot on');
for (const [ipaddr, ipaddr6] of [['0.0.0.0','::'], ['169.254.1.2','fe80::1'], ['-', '::1']]) {
    assert.equal(paint({...zte, data_connected:undefined, ipaddr, ipaddr6}).ok, false);
    assert.equal(el['sc-lamp'].className, 'netpri-svcdot unknown');
}
paint({...zte, data_connected:undefined, ipaddr:'0.0.0.0'});
assert.match(el.connst.innerHTML, /Obtaining IP/);
assert.equal(paint({...zte, data_connected:false, conn_status:'ppp_disconnected'}).ok, false);
assert.equal(el['sc-lamp'].className, 'netpri-svcdot unknown');
assert.doesNotMatch(el.connst.innerHTML, /Obtaining IP/);
assert.match(el.connst.innerHTML, /Establishing connection/);
paint({...zte, registration:'SIM PIN required'});
assert.match(el.connst.innerHTML, /SIM PIN required/);
paint({...zte, conn_time_sec:'120', rx:'10 MiB', tx:'2 MiB'});
assert.deepEqual(el.connst.stats, [120, '10 MiB', '2 MiB']);

const popup = new Function('ui', 'E', '_', 'mutil',
    code('function SIMdata(', 'var _GLOSS') + 'return SIMdata;')(
    {itemlist: (_, rows) => rows}, () => ({}), s => s, card);
const sim = {imei: '123456789012345', imsi: '000000000000001', iccid: '00000000000000000001', phone: '+00000000000'};
assert.deepEqual(popup(sim), ['SIM IMSI', sim.imsi, 'SIM ICCID', sim.iccid, 'Modem IMEI', sim.imei, 'MSISDN', sim.phone]);
assert.deepEqual(popup('{"phone":"-"}'), ['SIM IMSI', '-', 'SIM ICCID', '-', 'Modem IMEI', '-']);

// Refresh the actual tooltip without rebuilding the card, including a late MSISDN.
el.operator = {};
el.simtip = {
    getAttribute(k) { return this[k]; }, setAttribute(k, v) { this[k] = v; },
    appendChild(rows) { this.rows = rows; }
};
const refresh = new Function('document', 'SIMdata', 'updateSimIcon', '_', 'networkcard', 'json',
    code('function sameRender(', 'var mmIdx') +
    code('function simProblem(', 'function noAtStatusText(') +
    code("if (document.getElementById('operator'))", 'var _hasPhone ='))
    .bind(null, doc, popup, () => {}, s => s, card);
refresh({...sim, phone: '', registration: '1'});
assert.equal(el.simtip.rows.length, 6);
refresh({...sim, registration: '1'});
assert.equal(el.simtip.rows.at(-1), sim.phone);
const national = {...sim, phone:'80000000000', registration:'1'};
refresh(national);
assert.equal(el.simtip.rows.at(-1), national.phone);
refresh({...national, home_mcc:'250'});
assert.equal(el.simtip.rows.at(-1), '+7 (000) 000-00-00');
refresh({...national, home_mcc:'452'});
assert.equal(el.simtip.rows.at(-1), national.phone);
refresh({imei: sim.imei, registration: 'SIM not inserted'});
assert.deepEqual(el.simtip.rows, ['SIM IMSI', '-', 'SIM ICCID', '-', 'Modem IMEI', sim.imei]);

// A fresh watchdog snapshot updates the heading without waiting for another AT query.
const live = {...session, iface:'cell', ipaddr:'192.0.2.9', conn_time_sec:30};
paint(live, [{iface:'other', health:'up'}, {iface:'cell', health:'up', limited:true}]);
assert.match(el['sc-lamp'].className, /limited/);
assert.equal(el['sc-text'].textContent, 'Access limited');
assert.equal(line.title, 'An allowlist may be active');
assert.equal(line['tg-long-state'], false);
paint(live, [{iface:'other', health:'down'}, {iface:'cell', health:'up'}]);
assert.equal(el['sc-text'].textContent, 'Internet is working');
assert.equal(line.title, '');
assert.equal(line['tg-long-state'], false);
