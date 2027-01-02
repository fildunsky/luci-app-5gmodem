// Exercise the shared LuCI/Web view with two synthetic modems.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/5gesim.js'), 'utf8');

function page(desktop) {
    const calls = [], dialogs = [];
    let active = 'usb0';
    const rpc = {
        exec_direct: async (script, args) => {
            calls.push([path.basename(script), ...args]);
            if (args[0] === 'active') return active;
            if (args.includes('netcheck')) return '{"net":1,"sole":0,"smdp":0}';
            if (args.includes('begin')) return '{"lease":"synthetic"}';
            if (args.includes('download-bg')) return '{"started":0,"busy":1}';
            return '{}';
        },
        exec: async (script, args) => { calls.push([path.basename(script), ...args]); }
    };
    const E = (tag, attrs = {}, children) => ({tag, attrs, children});
    const env = {
        E, fs: rpc, _: text => text.includes('%s') ? {format: arg => text.replace('%s', arg)} : text, view: {extend: value => value},
        uci: {load: async () => ({})}, modemtabs: {}, mutil: {icon: name => name},
        window: {setTimeout() {}, addEventListener() {}},
        document: {getElementById: id => id === 'tg-page-esim-css' ? {} :
            id === 'esim-code' ? {value: '1$example.invalid$TEST'} : null},
        L: {env: {desktop}, resolveDefault: (p, fallback) => p.catch(() => fallback)},
        ui: {hideModal() {}, showModal: (name, body) => dialogs.push(body), createHandlerFn() {}}
    };
    const view = new Function(...Object.keys(env),
        src.replace('return view.extend({', 'return view.extend({ proposeApnAfterEnable,'))(...Object.values(env));
    const nodes = [];
    const body = {
        appendChild: node => nodes.push(node),
        get firstChild() { return nodes[0]; },
        removeChild: () => nodes.shift()
    };
    return {view, nodes, body, calls, dialogs, switchAway() { active = 'usb1'; }};
}

(async () => {
    for (const desktop of [false, true]) {
        const {view, nodes, body, calls, dialogs, switchAway} = page(desktop);
        await view._load5g();
        const slots = {active: '1', slots: [{id: '1', label: 'SIM1'}, {id: '2', label: 'eSIM'}]};
        view._fillBody(body, {available: 1, active: 1, takeover: 1, sole: 1}, slots);
        assert.match(JSON.stringify(nodes), /only internet source/);
        const [read, alternate] = nodes[1].children;
        assert.match(read.children, /Read eSIM/);
        assert.match(JSON.stringify(alternate), /Switch to eSIM slot/);
        assert.ok(!calls.some(args => args.includes('begin') || args.includes('dump-cached')));
        switchAway();
        read.attrs.click({preventDefault() {}, currentTarget: {}});
        await new Promise(resolve => setImmediate(resolve));
        assert.deepEqual(calls.at(-1), desktop
            ? ['esim.sh', 'dump-cached', 'for=usb0', 'lease=synthetic']
            : ['esim.sh', 'for=usb0', 'dump-cached']);
        await view.proposeApnAfterEnable();
        assert.ok(!calls.some(args => args.includes('autoapn') || args.includes('apnfor')));
        view.download();
        await new Promise(resolve => setImmediate(resolve));
        assert.match(JSON.stringify(dialogs.at(-1)), /SM-DP\+/);
        assert.ok(!calls.some(args => args.includes('download-bg')));
        view._pollProgress = () => {};
        view._doDownload('1$example.invalid$TEST', null);
        await new Promise(resolve => setImmediate(resolve));
        assert.match(JSON.stringify(dialogs.at(-1)), /busy/);
        assert.ok(!calls.some(args => args.includes('download-status') || args.includes('reboot_modem.sh')));
    }
    console.log('eSIM target, removable slot, consent and busy download OK');
})().catch(err => { console.error(err); process.exitCode = 1; });
