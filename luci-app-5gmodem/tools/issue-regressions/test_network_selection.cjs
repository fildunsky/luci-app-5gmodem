const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/5gdetail.js'), 'utf8');
function part(first, next) {
    const start = source.indexOf(first);
    const end = source.indexOf(next, start);
    assert.ok(start >= 0 && end > start, first);
    return source.slice(start, end);
}
const settle = () => new Promise(resolve => setImmediate(resolve));
function page() {
    const log = { style: {}, appendChild() {} }, power = { style: {} };
    const calls = [], timers = [], reads = [], scopes = [];
    let now = 0;
    const c = {
        calls, reads, scopes, power, _docRun: false, _lastJson: null, pageModemPath: '1-1',
        _: v => v, E: () => ({}), Date: { now: () => now },
        document: { getElementById: key => ({ 'doctor-log': log, 'btn-power-reboot': power })[key] },
        window: { setTimeout: fn => timers.push(fn), setInterval: fn => timers.push(fn), clearInterval() {},
            sessionStorage: { setItem() {} } },
        L: { env: {}, resolveDefault: promise => promise },
        fs: { exec: async (script, args) => { calls.push(args.join(' ')); return {stdout:'{}'}; },
            exec_direct: (script, args) => {
                if (args[0] === 'peek') return new Promise(() => {});
                return new Promise(resolve => reads.push({resolve, args:args.join(' ')}));
            } },
        modemtabs: {}, bandsui: {}, mobileview: {}, loadMmIdx() {}, resetStickyForModem() {}, histDraw() {},
        updateIpRows: row => scopes.push(row.iface || ''), clearModemBusy() {},
        step: async () => { now += 121000; timers.shift()(); await settle(); }
    };
    vm.createContext(c);
    vm.runInContext(part('function forArgs(', 'function resetStickyForModem(')
        + part('function switchModemInPlace(', 'function loadMmIdx(')
        + part('var _powerRebootMode', 'function applyTTL(')
        + part('function hasSessionAddress(', 'function dataSessionUp(')
        + part('function doctorOk(', 'function applyMetrics('), c);
    return c;
}
async function main() {
    for (const stage of [0,1,2,3]) {
        const c = page(), btn = {};
        c.runDoctor(btn);
        for (let i=0; i<stage; i++) await c.step();
        const before = c.calls.slice();
        c.switchModemInPlace('2-1');
        if (stage === 3) c.reads[0].resolve('{"method":"rebind"}');
        else await c.step();
        await settle();
        assert.deepEqual(c.calls, before, 'stale repair stage ' + stage);
        assert.equal(btn.disabled, false);
        assert.deepEqual(c.scopes, ['']);
    }
    const c = page();
    c.runDoctor({});
    await c.step(); await c.step(); await c.step();
    c.reads[0].resolve('{"method":"rebind"}');
    await settle();
    assert.deepEqual(c.calls, ['reconnect for=1-1', 'soft for=1-1', 'usbpower for=1-1']);
    const p = page();
    p.initPowerBtn();
    p.switchModemInPlace('2-1');
    p.switchModemInPlace('1-1');
    assert.deepEqual(p.reads.map(r => r.args), ['haspower for=1-1','haspower for=2-1','haspower for=1-1']);
    p.reads[0].resolve('{"gpio":"old"}');
    p.reads[1].resolve('{}');
    await settle();
    assert.equal(p.power.style.display, 'none');
    assert.equal(p.reads.length, 3);
    p.reads[2].resolve('{}');
    await settle();
    assert.equal(p.reads[3].args, 'hasusbpower for=1-1');
    p.reads[3].resolve('{"method":"rebind"}');
    await settle();
    assert.equal(p.power.style.display, '');
    assert.equal(p._powerRebootMode, 'usbpower');
    p._lastJson = { registration:'1', ipaddr:'0.0.0.0' };
    assert.equal(p.doctorOk(), false);
    p._lastJson = { registration:'1', ipaddr6:'2001:db8::1' };
    assert.equal(p.doctorOk(), true);
    console.log('PASS: repair, power method and IP rows stay with the selected modem');
}
main().catch(e => { console.error(e); process.exitCode = 1; });
