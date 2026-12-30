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
    document: { querySelector() { return null; }, getElementById(id) {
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

// A browser without native country emoji must get a local flag font. Keep
// both the IP and unknown-country fallback independent of font loading.
const view = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const utils = fs.readFileSync(path.join(view, 'mutil.js'), 'utf8');
const flagEmoji = vm.runInNewContext(utils.slice(utils.indexOf('function flagEmoji('),
    utils.indexOf('return baseclass.extend')) + '\nflagEmoji;');
const extipModule = fs.readFileSync(path.join(view, 'extip.js'), 'utf8');
const api = vm.runInNewContext('(function(){' + extipModule + '})()', {
    baseclass: { extend: x => x }, mutil: {flagEmoji}, E: ctx.E
});
const ip = '2001:db8::1';
const flag = api.withFlag(ip, 'kz').value;
assert.equal(flag[0].attrs.class, 'tg-country-flag');
assert.equal(flag[0].value, String.fromCodePoint(0x1F1F0, 0x1F1FF));
assert.equal(flag[1], ' ' + ip);
assert.equal(api.withFlag(ip, ''), ip);
assert.equal(api.withFlag('', 'KZ'), '');
const css = fs.readFileSync(path.join(view, 'modem.css'), 'utf8');
const font = css.match(/url\('\.\/([a-zA-Z]+\.woff2)'\)/)[1];
assert.equal(fs.readFileSync(path.join(view, font)).toString('ascii', 0, 4), 'wOF2');

// Linux can reuse the same interface name immediately after a USB swap.
// The request sent before the swap must not populate the replacement's row.
(async () => {
    const calls = [];
    const api = vm.runInNewContext('(function(){' + extipModule + '})()', {
        baseclass: { extend: x => x }, document: { hidden: false },
        L: { resolveDefault: promise => promise },
        uci: { load: async () => {}, get: () => '1' },
        poll: { add() {} },
        fs: { exec_direct: (_, args) => new Promise(resolve => calls.push({ args, resolve })) }
    });
    const flush = () => new Promise(resolve => setImmediate(resolve));
    await api.init();
    api.observeLinks(1);
    api.watch('usb0');
    api.observeLinks(1);
    assert.equal(calls.length, 1);
    api.observeLinks(2);
    assert.equal(calls.length, 2);
    calls[1].resolve(JSON.stringify({ ip: '203.0.113.1', cc: 'AA' }));
    await flush();
    calls[0].resolve(JSON.stringify({ ip: '198.51.100.1', ip6: '2001:db8::1', cc: 'BB' }));
    await flush();
    assert.equal(api.state('usb0').ip, '203.0.113.1');
    assert.equal(api.state('usb0').cc, 'AA');
    assert.equal(api.state('usb0').ip6, '');
    api.watch('');
    api.observeLinks(3);
    assert.equal(api.state('usb0').ip, '');
    assert.equal(api.state('usb0').cc, '');
    calls.find(c => c.args.length === 1).resolve(JSON.stringify({ ip: '198.51.100.2' }));
    await flush();
    assert.equal(api.state('').ip, '');
})().catch(err => { console.error(err); process.exitCode = 1; });
