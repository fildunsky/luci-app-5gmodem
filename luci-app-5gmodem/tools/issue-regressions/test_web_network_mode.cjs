const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.resolve(__dirname, '../../../desktop/linux/web.js'), 'utf8');
const card = source.slice(source.indexOf('if (!device && (await access).netmode)'),
                          source.indexOf('const alignmentLink'));
const flush = () => new Promise(resolve => setImmediate(resolve));

async function setup(enabled, actions) {
    const nodes = {}, calls = [], timers = new Map();
    const context = {
        device: false, access: {netmode: enabled}, token: 'test', layout: {}, AbortController,
        add(parent, tag) {
            return nodes[tag] = {isConnected: true, setAttribute() {}};
        },
        setTimeout(fn, delay) { timers.set(fn, delay); return fn; },
        clearTimeout(fn) { timers.delete(fn); },
        async post(url, data) {
            assert.equal(url, '/network-mode');
            calls.push(data.mode || 'status');
            const state = actions.shift();
            if (!state) throw new Error('USB gone');
            return {status: state.status || 200, ok: !state.status, json: async () => state};
        }
    };
    await vm.runInNewContext('(async () => {' + card + '})()', context);
    await flush();
    return {nodes, calls, timers, async tick() {
        assert.equal(timers.size, 1);
        const [fn] = timers.keys();
        timers.delete(fn);
        fn();
        await flush();
    }};
}

(async () => {
    const disabled = await setup(false, []);
    assert.deepEqual(disabled.calls, []);
    assert.equal(disabled.nodes.section, undefined);
    const nat = {state: 'idle', mode: 'nat'};
    const bridge = {state: 'done', mode: 'bridge'};
    const view = await setup(true, [nat, null, null, {state: 'running', target: 'bridge'}, bridge]);
    const {button, select} = view.nodes;
    assert.equal(select.value, 'nat');
    select.value = 'bridge';
    select.onchange();
    assert.equal(button.disabled, false);
    button.onclick();
    await flush();
    assert.equal(button.disabled, true);
    for (let i = 0; i < 3; i++) await view.tick();
    assert.deepEqual(view.calls, ['status', 'bridge', 'status', 'status', 'status']);
    assert.equal(select.value, 'bridge');
    assert.equal(select.disabled, false);
    assert.equal(button.disabled, true);
    assert.equal(view.timers.size, 0);

    const rollback = await setup(true, [nat, {state: 'running'}, {state: 'error', mode: 'nat', error: 'failed'}]);
    rollback.nodes.select.value = 'bridge';
    rollback.nodes.button.onclick();
    await flush();
    await rollback.tick();
    assert.equal(rollback.nodes.select.value, 'nat');
    assert.match(rollback.nodes.small.textContent, /failed/);

    const lost = await setup(true, [nat]);
    lost.nodes.select.value = 'bridge';
    lost.nodes.button.onclick();
    await flush();
    for (let i = 0; i < 12; i++) await lost.tick();
    assert.equal(lost.timers.size, 0);
    assert.equal(lost.nodes.button.disabled, false);
    lost.nodes.button.onclick();
    await flush();
    assert.equal(lost.calls.filter(mode => mode !== 'status').length, 1);
})().catch(err => { console.error(err); process.exitCode = 1; });
