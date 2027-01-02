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
    const power = { style: {} };
    const calls = [], reads = [], scopes = [];
    const c = {
        calls, reads, scopes, power, _lastJson: null, pageModemPath: '1-1',
        _: v => v, E: () => ({}), Date,
        document: { getElementById: key => ({ 'btn-power-reboot': power })[key] },
        window: { setTimeout() {},
            sessionStorage: { setItem() {} } },
        L: { env: {}, resolveDefault: promise => promise },
        fs: { exec: async (script, args) => { calls.push(args.join(' ')); return {stdout:'{}'}; },
            exec_direct: (script, args) => {
                if (args[0] === 'peek') return new Promise(() => {});
                return new Promise(resolve => reads.push({resolve, args:args.join(' ')}));
            } },
        modemtabs: {}, bandsui: {}, mobileview: {}, loadMmIdx() {}, resetStickyForModem() {}, histDraw() {},
        updateIpRows: row => scopes.push(row.iface || ''), clearModemBusy() {}
    };
    vm.createContext(c);
    vm.runInContext(part('function forArgs(', 'function resetStickyForModem(')
        + part('var _smsEnvAt', 'function finishAndroidSwitch(')
        + part('function clearDriverHints(', 'function buildNoModemBlock(')
        + part('function switchModemInPlace(', 'function loadMmIdx(')
        + part('var _powerRebootMode', 'function applyTTL('), c);
    return c;
}
async function main() {
    const sms = page();
    const env = {style:{}, dataset:{}, setAttribute() {}};
    const hint = { path: '1-1' };
    const empty = { querySelector: () => hint };
    sms.mutil = { driverHints: (fs, host, path) => { host.path = path; } };
    const byId = sms.document.getElementById;
    sms.document.getElementById = key => key==='smsenv' ? env : key==='modem-none-text' ? empty : byId(key);
    sms.paintSmsEnvelope('3');
    sms._smsEnvAt = -16000;
    sms.updateSmsEnvelope();
    assert.equal(sms.reads[0].args, 'newcount for=1-1');
    sms.switchModemInPlace('2-1');
    assert.equal(hint.path, null, 'discard driver hints before receiving new metrics');
    assert.equal(env.style.display, 'none');
    sms.reads[0].resolve('12');
    await settle();
    assert.equal(env.dataset.unread, undefined, 'late unread count cannot cross modems');
    const c = page();
    const reboot = '/usr/share/5gmodem/reboot_modem.sh';
    const pending = c.execW(reboot, ['soft']);
    c.switchModemInPlace('2-1');
    c.switchModemInPlace('1-1');
    await pending;
    assert.deepEqual(c.calls, [], 'queued restart cancelled across A to B to A');
    await c.execW(reboot, ['soft']);
    assert.deepEqual(c.calls, ['soft for=1-1'], 'Pro restart still names its modem');
    assert.deepEqual(c.scopes, ['', '']);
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
    console.log('PASS: SMS, manual restart, power method and IP rows stay with the selected modem');
}
main().catch(e => { console.error(e); process.exitCode = 1; });

// Run the actual tab queue and card reset with independent, delayed RPCs.
async function switching() {
    const tabs = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/modemtabs.js'), 'utf8');
    for (const [bOK, cOK] of [[false,true],[true,true],[true,false],[false,false]]) {
        const c = page(), fields = {}, paints = [], writes = [], peeks = [], errors = [];
        const ids = ['signal','operator','connst','modem','fw','cport','protocol','sim','modemname-text','phone','simtip','temp','apnline','rsrp'];
        for (const key of ids) fields[key] = {textContent:'A',style:{},removeAttribute(){}};
        c.document.getElementById = key => fields[key];
        c.fs.exec = (bin,args) => new Promise(resolve => writes.push({path:args[1],resolve}));
        c.fs.exec_direct = (bin,args) => new Promise(resolve => {
            if (args[0] !== 'peek') return;
            for (const key of ids) assert.notEqual(fields[key].textContent,'A',key);
            peeks.push({path:args[1],resolve});
        });
        Object.assign(c, {
            CELL_ROWS:[], networkcard:{METRICS:[['rsrp']], paintMetric(E,_,el){el.textContent='';},
                paintTemperatures(){},antennaCache(){return {};}},
            updateSimIcon(){},renderBattery(){},ui:{addNotification(){errors.push('failure');}},
            applyMetrics(j){paints.push(j.modem);c._lastJson=j;}, setModemBusy(){paints.push('loading');}
        });
        vm.runInContext(part('function resetStickyForModem(', 'function switchModemInPlace(')
            + tabs.slice(tabs.indexOf('function switchFailure('), tabs.indexOf('function tabsBar(')), c);
        c.queueSwitch(null,'1-1','1-2',c.switchModemInPlace);
        await settle();
        c.queueSwitch(null,'1-2','1-3',c.switchModemInPlace);
        assert.equal(c.pageModemPath,'1-3');
        assert.equal(writes.length,1);
        peeks[1].resolve('{}');
        await settle();
        peeks[0].resolve('{"modem":"B","path":"1-2"}');
        writes[0].resolve({code:bOK?0:1});
        await settle();
        assert.equal(c.pageModemPath,'1-3');
        assert.deepEqual(paints,['loading']);
        assert.deepEqual(writes.map(r=>r.path),['1-2','1-3']);
        writes[1].resolve({code:cOK?0:1});
        await c.window.__5gmSwitchP;
        assert.equal(c.pageModemPath,cOK?'1-3':bOK?'1-2':'1-1');
        assert.equal(errors.length,cOK?0:1);
    }
}
switching().catch(e=>{console.error(e);process.exitCode=1;});
