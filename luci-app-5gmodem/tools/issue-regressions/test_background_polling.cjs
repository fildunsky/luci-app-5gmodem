const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const read = name => fs.readFileSync(path.join(root, name), 'utf8');

async function checkToggle(make) {
    const document = { hidden: true };
    let calls = 0;
    const hit = () => { calls++; return Promise.resolve('{}'); };
    const tick = make(document, hit);
    await tick();
    assert.equal(calls, 0);
    document.hidden = false;
    await tick();
    assert.equal(calls, 1);
}

function networkPoll(document, hit, desktop = false, initial = '1-1') {
    const source = read('5gdetail.js');
    const start = source.indexOf('pollTickFn = function() {') + 'pollTickFn = '.length;
    const end = source.indexOf('\n\t\t\t\t};', start) + '\n\t\t\t\t}'.length;
    const create = new Function('document', 'L', 'fs', 'ifaceProtoIsMM', 'pageModemPath',
        'applyMetrics', 'var metricsEpoch=0, pendingMetrics=null; return { tick: ' + source.slice(start, end) +
        ', switchModemInPlace, path: () => pageModemPath }; function switchModemInPlace(p) { pageModemPath = p; }');
    const samples = [];
    return { ...create(document, { env: { desktop }, resolveDefault: p => Promise.resolve(p) },
        { exec_direct: hit }, false, initial, row => samples.push(row)), samples };
}

async function main() {
    await checkToggle((document, hit) => networkPoll(document, hit).tick);
    let resolveMetrics, metricCalls = 0;
    const modem = networkPoll({}, () => {
        metricCalls++;
        return new Promise(resolve => { resolveMetrics = resolve; });
    });
    const first = modem.tick();
    const second = modem.tick();
    assert.equal(metricCalls, 1);
    modem.switchModemInPlace('other');
    resolveMetrics('{"signal":99}');
    await Promise.all([first, second]);
    assert.deepEqual(modem.samples, []);
    const changed = JSON.stringify({ error: 'not_active', replacement_path: 'direct_new' });
    const native = networkPoll({}, () => changed, true);
    await native.tick();
    assert.equal(native.path(), 'direct_new');
    assert.deepEqual(native.samples, []);
    const browser = networkPoll({}, () => changed);
    await browser.tick();
    assert.equal(browser.path(), '1-1');
    assert.equal(browser.samples[0].error, 'not_active');
    const startup = networkPoll({}, () => '{"path":"first"}', true, '');
    await startup.tick();
    assert.equal(startup.path(), 'first');
    let finish;
    const slow = networkPoll({}, () => new Promise(resolve => { finish = resolve; }), true);
    const pending = slow.tick();
    slow.switchModemInPlace('user_selected');
    finish(changed);
    await pending;
    assert.equal(slow.path(), 'user_selected');
    assert.deepEqual(slow.samples, []);

    await checkToggle((document, hit) => {
        const match = read('sms.js').match(/poll\.add\((function\(\) \{ return .*?doRefresh\(false\); \}), 15\);/);
        assert.ok(match);
        // S.deleting: no list refresh while a deletion runs
        return new Function('document', 'doRefresh', 'S', 'return ' + match[1])(document, hit, { deleting: false });
    });

    await checkToggle((document, hit) => {
        const match = read('5gstats.js').match(/poll\.add\((function\(\) \{\n[\s\S]*?\n\t\t\}), 10\);/);
        assert.ok(match);
        // the refresh is one "stats.sh bundle tick" exec, so refresh itself is the backend call
        return new Function('document', 'callStats', 'refresh', 'return ' + match[1])(document, hit, hit);
    });

    await checkToggle((document, hit) => {
        const match = read('netpri.js').match(/function _npPollAdd\(fn, n\) \{\n[\s\S]*?\n\}/);
        assert.ok(match);
        let tick;
        const tracked = [];
        new Function('document', '_npPolls', 'poll', match[0] + '\n_npPollAdd(arguments[3], 5);')(
            document, tracked, { add: fn => { tick = fn; } }, hit);
        assert.equal(tracked[0], tick);
        return tick;
    });

    const document = { hidden: true };
    let calls = 0, tick;
    const api = new Function('baseclass', 'fs', 'uci', 'poll', 'mutil', 'L', 'document', read('extip.js'))(
        { extend: x => x }, { exec_direct: () => { calls++; return Promise.resolve('{}'); } },
        { load: () => Promise.resolve(), get: () => '1' }, { add: fn => { tick = fn; } }, {},
        { resolveDefault: p => Promise.resolve(p) }, document);
    await api.init();
    api.watch('wan');
    await tick();
    assert.equal(calls, 0);
    document.hidden = false;
    await tick();
    assert.equal(calls, 1);
    console.log('PASS: hidden tabs skip metrics, SMS, statistics, widgets and external-IP polling; visible tabs resume');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
