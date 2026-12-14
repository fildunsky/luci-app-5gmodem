// Exercise the shared Modem view with a simulated Linux service. No network commands.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/5gdebug.js'), 'utf8');
const start = source.indexOf('desktopConnection: function()');
const body = source.slice(start, source.indexOf('\n\trender: function(', start));

async function setup(state) {
    const calls = [], timers = [], ids = {};
    function E(tag, attrs, children) {
        const el = {tag, ...attrs, children, isConnected: true, reportValidity() { return !this.required || this.value; },
            querySelectorAll: () => Object.values(ids)};
        if (tag === 'input' && el.value != null) el.value = String(el.value);
        if (el.id) ids[el.id] = el;
        return el;
    }
    const mock = {async exec(file, args) {
        if (file.endsWith('/modemswitch.sh')) return {stdout: 'direct_test'};
        if (args[0] === 'status') return {stdout: JSON.stringify(state)};
        calls.push(args);
        return {stdout: '{"pending":true}'};
    }};
    const view = new Function('E', 'dom', 'fs', 'window', 'collapsible', '_', 'L', 'mutil',
        'return ({' + body + '})')(E, {content: (node, children) => node.children = children}, mock,
        {setTimeout: f => timers.push(f)}, (_, title, node) => ({node}), s => s,
        {env: {dialer: {}}}, {protoLabel: id => id});
    assert.ok(await view.desktopConnection());
    return {calls, timers, el: name => ids['desktop-' + name]};
}

(async () => {
    const base = {metric: 900, enabled: false, apn: '', suggested: 'example'};
    const current = {...base, ip_types: ['ipv4', 'ipv4v6'], ip_type: 'ipv4', use_dns: false, allow_roaming: false};
    const legacy = await setup(base);
    assert.equal(legacy.el('ip-type'), undefined);
    legacy.el('connect').onclick();
    assert.deepEqual(legacy.calls, [['connect', 'for=direct_test', '', '900']]);

    const direct = await setup(current);
    assert.ok(direct.el('apn').disabled);
    direct.el('ip-type').value = 'ipv4v6';
    direct.el('connect').onclick();
    assert.deepEqual(direct.calls, [['connect', 'for=direct_test', '', '900', 'ipv4v6', '0', '0']]);

    const single = await setup({...current, ip_types: ['ipv4']});
    assert.ok(single.el('ip-type').disabled);
    single.el('apn-mode').value = 'manual';
    single.el('apn-mode').onchange();
    single.el('connect').onclick();
    assert.equal(single.calls.length, 0);
    single.el('apn').value = 'example';
    single.el('use-dns').checked = true;
    single.el('connect').onclick();
    assert.deepEqual(single.calls, [['connect', 'for=direct_test', 'example', '900', 'ipv4', '1', '0']]);

    const active = {...current, enabled: true, driver: 'mbim', drivers: ['mbim', 'modemmanager'],
        ip_type: 'ipv4v6', active_ips: ['IPv4'], notice: 'waiting'};
    const live = await setup(active);
    assert.ok(live.el('ip-type').disabled);
    assert.doesNotMatch(live.el('link-state').children, /IPv6/);
    active.active_ips.push('IPv6');
    delete active.notice;
    live.timers.shift()();
    await new Promise(resolve => setImmediate(resolve));
    assert.match(live.el('link-state').children, /IPv4 \+ IPv6/);
    assert.deepEqual(live.calls, []);
    live.el('connect').onclick();
    assert.deepEqual(live.calls, [['disconnect', 'for=direct_test']]);
})().catch(err => { console.error(err); process.exitCode = 1; });
