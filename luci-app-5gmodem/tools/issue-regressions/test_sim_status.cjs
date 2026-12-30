'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const views = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const js = name => fs.readFileSync(path.join(views, name + '.js'), 'utf8');
const card = new Function('baseclass', js('networkcard'))({ extend: obj => obj });
const { withSimStatus } = card;
const page = js('5gdetail');
const stage = new Function('_', 'networkcard', page.slice(page.indexOf('function simProblem('), page.indexOf('function noAtStatusText(')) +
    '\nreturn connStageText;')(s => s, card);
for (const registration of ['', '-', 0, '0', 2, '2', '3', '4', undefined]) {
    const raw = { sim_state: 'absent', registration, operator_name: 'stale', signal: 42, ipaddr: '-',
        conn_time: '1m', conn_time_sec: 60 };
    const view = withSimStatus(raw);
    assert.equal(view.registration, 'SIM not inserted');
    assert.equal(view.operator_name, '-');
    assert.equal(view.conn_time, '-');
    assert.equal(view.conn_time_sec, null);
    assert.equal(stage(view), 'SIM not inserted');
    assert.equal(raw.operator_name, 'stale');
    assert.equal(withSimStatus({ ...raw, sim_state: 'locked' }).registration, 'SIM is locked');
}
for (const registration of ['1', '5', '6', '7', 'SIM PIN required', 'SIM PUK required', 'eSIM has no profile', 'SIM failure']) {
    assert.equal(withSimStatus({ sim_state: 'absent', registration }).registration, registration);
}
for (const extra of [{ sim_state: 'unknown' }, { sim_state: 'ready' },
        { ipaddr: '192.0.2.1' }, { ipaddr6: '2001:db8::1' }]) {
    const raw = { registration: '2', sim_state: 'absent', waiting_sim: true, signal: 42, ...extra };
    assert.equal(stage(withSimStatus(raw)), 'Searching for network…');
}
assert.equal(stage(withSimStatus({ registration: 'SIM PIN required', sim_state: 'locked' })), 'SIM PIN required');
assert.equal(stage(withSimStatus({ registration: '2', waiting_sim: true, signal: 42 })), 'Searching for network…');
