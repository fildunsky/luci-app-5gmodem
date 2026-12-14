const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/5gdetail.js'), 'utf8');
const rows = {};
const watched = new Set();
const cache = { '': { ip: '192.0.2.99', ip6: '2001:db8::99' } };
const ctx = {
    extip: {
        watch(key) { watched.add(key); },
        unwatch(key) { watched.delete(key); delete cache[key]; },
        state(key) { return cache[key] || {}; },
        withFlag(ip, country) { return country + ' ' + ip; }
    },
    document: { getElementById(id) {
        return rows[id] ||= { style: {}, classList: { toggle(_, on) { this.dual = on; } } };
    } },
    E: (tag, attrs, value) => ({ attrs, value }),
    _: text => ({ format: src => text.replace('%s', src) }),
    dom: { content(node, kids) { node.text = kids.map(k => k.value).join(''); } },
    sameRender: () => false
};
vm.runInNewContext(source.slice(source.indexOf('var _extScope'), source.indexOf('function SIMdata')), ctx);
for (const [id, key, field, local, external, country] of [
    ['modemip', 'ip', 'ipaddr', '192.0.2.1', '203.0.113.1', 'AA'],
    ['modemip6', 'ip6', 'ipaddr6', '2001:db8::1', '2001:db8::2', 'BB']
]) {
    const shown = () => rows[id + 'n'].style.display === 'none' ? '' : rows[id].text;
    const flagged = country + ' ' + external;
    for (const [addr, remote, expected] of [
        ['-', '', ''], [local, '', local], ['', external, flagged],
        [external, external, flagged], [local, external, local + '|' + flagged]
    ]) {
        cache.modem = { [key]: remote, cc: 'AA', cc6: 'BB' };
        ctx.updateIpRows({ iface: 'modem', [field]: addr });
        assert.equal(shown(), expected);
        if (expected) assert.equal(rows[id].classList.dual, expected.includes('|'));
    }
    ctx.updateIpRows({ iface: 'other' });
    assert.deepEqual([...watched], ['other']);
    assert.equal(shown(), '');
    cache.other = { [key]: external, cc: 'AA', cc6: 'BB' };
    ctx.applyExtIp();
    assert.equal(shown(), flagged);
    ctx.updateIpRows({});
    ctx.applyExtIp();
    assert.equal(watched.size, 0);
    assert.equal(shown(), '');
    ctx.updateIpRows({ iface: '-', [field]: local });
    assert.equal(shown(), local);
    assert.equal(watched.size, 0);
}
