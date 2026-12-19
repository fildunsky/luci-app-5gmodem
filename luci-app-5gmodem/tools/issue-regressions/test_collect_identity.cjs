const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { Blob } = require('node:buffer');
const js = fs.readFileSync(path.join(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/5gdebug.js'), 'utf8');
const start = js.indexOf('var runCollect = function()');
const source = js.slice(start, js.indexOf('/* ---------- header card', start));
const id = 'a'.repeat(32);
const other = 'b'.repeat(32);
const body = 'synthetic\n===== end of report =====\n';

async function attempt(scenario, mode = 'anon', desktop = false) {
    const calls = [], saved = [], messages = [];
    const anonBox = { checked: mode === 'anon' };
    let blob, polls = 0;
    const context = {
        anonBox, Blob, L: { env: { desktop } }, _: s => s, collectStepText: s => s,
        ui: { showModal() {}, hideModal() {}, addNotification(_, msg, type) { messages.push(type); } },
        E: (_, attrs) => ({ style: {}, click() { saved.push(attrs.download); } }),
        document: { body: { appendChild() {}, removeChild() {} } },
        window: { setTimeout: fn => fn(), URL: { createObjectURL(b) { blob = b; }, revokeObjectURL() {} } },
        fs: {
            async exec(_, args) {
                calls.push(args.join(' '));
                anonBox.checked = !anonBox.checked;
                const first = args[0] === 'start';
                let st = { id, mode, state: first || !polls++ ? 'running' : 'done' };
                if (first && scenario === 'busy') st = {state: 'busy'};
                if (first && scenario === 'legacy') st = {state: 'running'};
                if (first && scenario === 'start-mode') st.mode = 'full';
                if (!first && scenario === 'status-id') st.id = other;
                if (!first && scenario === 'status-mode') st.mode = 'full';
                return { code: 0, stdout: JSON.stringify(st) };
            },
            async exec_direct(_, args) {
                calls.push(args.join(' '));
                if (desktop || scenario === 'no-header') return body;
                const key = scenario === 'download-id' ? other : id;
                const actual = scenario === 'download-mode' ? 'full' : mode;
                return '5gmodem-report ' + key + ' ' + actual + '\n' +
                    (scenario === 'partial' ? 'truncated' : body);
            }
        }
    };
    await vm.runInNewContext(source + '\nrunCollect()', context);
    if (scenario !== 'ok') {
        assert.deepEqual(saved, [], scenario);
        assert.equal(blob, undefined);
        assert.deepEqual(messages, ['error']);
        if (/^(busy|legacy|start|status)/.test(scenario))
            assert.ok(!calls.some(c => c.startsWith('download')));
        return;
    }
    assert.deepEqual(calls, desktop ? ['linux report ' + mode] : [
        'start ' + mode, 'status ' + id + ' ' + mode, 'status ' + id + ' ' + mode,
        'download ' + id + ' ' + mode]);
    assert.equal(saved.length, 1);
    assert.equal(saved[0].endsWith('-anon.txt'), mode === 'anon');
    assert.equal(await blob.text(), body);
}

(async () => {
    for (const scenario of ['busy', 'legacy', 'start-mode', 'status-id', 'status-mode',
        'download-id', 'download-mode', 'no-header', 'partial']) await attempt(scenario);
    for (const mode of ['full', 'anon']) {
        await attempt('ok', mode);
        await attempt('ok', mode, true);
    }
    console.log('PASS report identity, mode and download checks');
})().catch(err => { console.error(err); process.exitCode = 1; });
