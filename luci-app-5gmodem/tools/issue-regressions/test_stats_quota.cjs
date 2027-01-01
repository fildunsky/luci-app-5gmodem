'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/5gstats.js'), 'utf8');
const values = new Map(), writes = [];
let dialog, commits = 0, refreshes = 0;
const uci = {
    get: (config, sid, key) => values.get(key),
    set(config, sid, key, value) {
        assert.equal(config, '5gmodem');
        assert.equal(sid, 'main');
        assert.match(key, /^quota_[a-f0-9]+_[a-f0-9]+$/);
        values.set(key, value);
        writes.push(key);
    },
    save: () => Promise.resolve()
};
const ui = {
    showModal(title, parts, style) {
        assert.equal(style, 'tg-quota-modal');
        dialog = parts;
    },
    hideModal() { dialog = null; }
};
function E(tag, attrs, children = []) {
    return {
        tag, attrs, children, value: attrs.value,
        appendChild(el) { children.push(el); }, focus() {}, select() {},
        reportValidity() {
            return this.value !== '' && +this.value >= attrs.min && +this.value <= attrs.max;
        }
    };
}
const util = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/mutil.js'), 'utf8');
const plan = new Function(util.slice(util.indexOf('function quotaOption('),util.indexOf('return baseclass.extend('))+
    'return {cycleBytes,quotaOption};')();
const panel = new Function('mutil', '_', 'E', '_state', 'uci', 'mainSid', 'ui', 'uciCommit', 'paintTraffic', 'fmtBytes',
    src.slice(src.indexOf('function rateSummary('), src.indexOf('function trafficTable(')) +
    '\nreturn usagePanel;')(plan, x => x, E, {series: {}}, uci, () => 'main', ui,
        () => { commits++; }, force => { assert.ok(force); refreshes++; }, String);
const simA = 'sim-000000000000000', simB = 'sim-111111111111111';
function open(key, label) {
    const button = panel(key, {}).children[0].children[1];
    assert.deepEqual(button.children, [label]);
    button.attrs.click();
    const [limit, start, warn] = dialog[0].children.map(row => row.children[1].children[0]);
    const [clear, right] = dialog[2].children;
    const [cancel, save] = right.children;
    return {limit, start, warn, clear, cancel: cancel.attrs.click, save: save.attrs.click};
}
async function test() {
    assert.equal(panel('wan', {}), null);
    let form = open(simA, 'Set limit');
    assert.equal(form.clear, null);
    assert.deepEqual(form.start.children.map(item => +item.attrs.value), Array.from({length:28}, (_, i) => i+1));
    assert.deepEqual([form.limit.value, form.start.value, form.warn.value], ['', '1', '80']);
    form.save();
    form.limit.value = '10.25';
    form.start.value = '28';
    form.warn.value = '101';
    form.save();
    assert.equal(writes.length, 0);
    form.warn.value = '95';
    await Promise.all([form.save(), form.save()]);
    assert.equal(writes.length, 1);
    assert.equal(values.get(writes[0]), '10.25 28 95');
    assert.equal(dialog, null);
    form = open(simB, 'Set limit');
    form.limit.value = '7';
    await form.save();
    assert.notEqual(writes[0], writes[1]);
    form = open(simA, 'Edit limit');
    assert.deepEqual([form.limit.value, form.start.value, form.warn.value], ['10.25','28','95']);
    form.cancel();
    assert.equal(writes.length, 2);
    await open(simA, 'Edit limit').clear.attrs.click();
    assert.equal(values.get(writes[0]), '0 28 95');
    assert.equal(values.get(writes[1]), '7 1 80');
    assert.equal(open(simA, 'Set limit').start.value, '28');
    assert.equal(commits, 3);
    assert.equal(refreshes, 3);
}
test().catch(error => { console.error(error); process.exitCode = 1; });
