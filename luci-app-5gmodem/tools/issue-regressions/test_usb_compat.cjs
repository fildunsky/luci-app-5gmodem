const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const debug = fs.readFileSync(path.join(root, '5gdebug.js'), 'utf8');
const detail = fs.readFileSync(path.join(root, '5gdetail.js'), 'utf8');
const flags = {}, calls = [];
let reset, code = 0;
const rpc = {
    exec: async (script, args) => { calls.push([script, args]); return {code}; }
};
const register = new Function('s','form','uiProfile','activePath','activeVp','mSec','uci','fs','ui','E','_',
    debug.slice(debug.indexOf('function usbOption('), debug.indexOf("if (!activeIsHilink) {", debug.indexOf('function usbOption('))));
function profile(lines) {
    register({taboption(tab, type, key) {
        assert.equal(tab, 'expert');
        return flags[key] = {getUIElement: () => ({setValue: value => { reset = value; }})};
    }}, {}, lines, '1-1', '1234:0001', 'm_1_1', {get: () => '1234:0002'},
        rpc, {addNotification() {}}, () => {}, t => t);
}
(async () => {
    profile('');
    assert.deepEqual(flags, {});
    profile('usb_awake=1\nhnat_guard=1\n');
    assert.deepEqual(Object.keys(flags), ['_usb_awake', '_hnat_guard']);
    assert.equal(flags._usb_awake.load(), '0');
    await flags._usb_awake.write('section', '1');
    assert.deepEqual(calls, [['/usr/share/5gmodem/setopt.sh', ['usbcompat','1-1','1234:0001','usb_awake','1']]]);
    code = 1;
    await assert.rejects(flags._hnat_guard.write('section','1'));
    assert.equal(reset, '0');

    const init = new Function('document','fs','L','forArgs',
        "var _powerRebootMode, pageModemPath = '1-1', metricsEpoch = 0; " +
        detail.slice(detail.indexOf('function forPage('), detail.indexOf('function loadMmIdx(')) +
        detail.slice(detail.indexOf('function initPowerBtn()'), detail.indexOf('function applyTTL(')) +
        'initPowerBtn(); return () => _powerRebootMode;');
    for (const [method, mode] of [['usb-enable','usbvbus'], ['xhci-mtk','usbvbus'], ['authorized','usbpower']]) {
        const getMode = init({getElementById: () => ({style:{}})},
            {exec_direct: async (_, args) => args[0] === 'haspower' ? '{}' : JSON.stringify({method})},
            {resolveDefault: p => p}, a => a);
        await new Promise(resolve => setImmediate(resolve));
        assert.equal(getMode(), mode);
    }
})().catch(err => { console.error(err); process.exitCode = 1; });
