const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/healthform.js'), 'utf8');

async function check(initial) {
    const widgets = {};
    let saved;
    class Widget {
        constructor(value, options) {
            this.value = value;
            if (options && options.id) widgets[options.id] = this;
        }
        render() { return this.node = element(); }
        getValue() { return this.value; }
        isChecked() { return this.value === '1'; }
    }
    function element() { return {style: {}, appendChild() {}, addEventListener() {}}; }
    const api = new Function('baseclass', 'ui', 'E', '_', 'fs', 'L', source)(
        {extend: v => v},
        {Checkbox: Widget, Textfield: Widget, Dropdown: Widget, DynamicList: Widget},
        element, v => v,
        {exec: async (_, args) => { if (args[0] === 'setconf') saved = args; }},
        {resolveDefault: v => v}
    );
    const form = api.build({enabled: 1, failover: 1, prefer_full: initial}, []);
    const box = widgets['hw-prefer-full'];
    assert.equal(box.isChecked(), initial !== 0);
    for (const value of ['0', '1']) {
        box.value = value;
        await form.save();
        assert.ok(saved.includes('prefer_full=' + value));
        assert.ok(saved.includes('failover=1'));
    }
}
Promise.all([undefined, 0, 1].map(check)).catch(error => {
    console.error(error);
    process.exitCode = 1;
});

const cards = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/netpri.js'), 'utf8');
const start = cards.indexOf("o.health ? E('span'");
const end = cards.indexOf("E('span', { 'class': noRoute ?", start);
const render = new Function('o', 'E', '_', 'noRoute', 'return [' + cards.slice(start, end) + '][0];');
function dot(health, limited, noRoute = false) {
    return render({health, limited}, (_, attrs) => attrs, text => Object.assign(new String(text),
        {format: () => text}), noRoute);
}
assert.match(dot('up', true).class, /health limited$/);
assert.match(String(dot('up', true).title), /allowlist/);
assert.match(dot('up', false).class, /health on$/);
assert.match(dot('down', true).class, /health off$/);
assert.match(dot('gone', true).class, /health off$/);
assert.match(dot('unknown', true).class, /health unknown$/);

const card = new Function('baseclass', fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/networkcard.js'), 'utf8'))({extend: x => x});
const connected = {modem:'Fixture', registration:'1', iface:'modem_a', ipaddr:'192.0.2.1'};
function verdict(row, overrides = {}) {
    return card.simpleStatus({...connected, ...overrides}, text => text, [
        {iface:'wifi', live:1, health:'up'}, {iface:'modem_b', health:'up'}, {iface:'modem_a', ...row}
    ]);
}
// The selected modem can be restricted even when the active route is healthy.
const limited = {health:'up', limited:true};
assert.equal(verdict(limited).state, 'limited');
assert.equal(verdict(limited).text, 'Access limited');
assert.equal(verdict(limited).tip, String(dot('up', true).title));
assert.equal(verdict({...limited, manual:1, live:1}).state, 'limited');
assert.equal(verdict(limited, {iface:'modem_b'}).text, 'Internet is working');
assert.equal(verdict(limited, {iface:'missing'}).text, 'Online');
assert.equal(verdict({}).text, 'Online');
assert.equal(verdict({health:'unknown'}).text, 'Checking…');
assert.equal(verdict({health:'down', limited:true, healstep:1}).text, 'No internet on this link · Reconnecting');
const localOnly = verdict({health:'down', has_route:false});
assert.equal(localOnly.text, 'Local network only');
assert.equal(localOnly.tip, 'This computer does not use this interface to access the Internet.');
assert.equal(dot('down', false, true).title, null);
assert.equal(verdict({health:'gone'}).text, 'Device is gone');
assert.equal(verdict({health:'down', manual:1}).text, 'Manually disabled');
assert.equal(verdict(limited, {registration:'SIM not inserted'}).text, 'SIM not inserted');
assert.equal(verdict(limited, {data_connected:false}).state, 'unknown');
assert.equal(verdict({health:'up'}, {data_connected:false}).state, 'unknown');
