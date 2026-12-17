const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const source = name => fs.readFileSync(path.join(root, name + '.js'), 'utf8');
const view = {extend: o => o};
const workbench = new Function('baseclass', source('workbench'))(view);
const input = {value: 'AT+CFUN?'};
const win = {_sendatLmPort: '/dev/5gmodem/example'};
let buttons, calls = [];
const ui = {showModal: (_, nodes) => { buttons = nodes[2].children; }, hideModal() {}};
const page = new Function('view','workbench','document','window','L','ui','E','_', source('sendat'))(
    view, workbench, {getElementById: () => input}, win, {env: {atConsole: true}}, ui,
    (tag, attrs, children) => ({tag, attrs, children}), t => t);
page._hist = [];
page.handleCommand = (_, args) => calls.push(args[1]);
page.handleGo();
assert.deepEqual(calls, ['AT+CFUN?']);
for (const cmd of ['AT+CFUN=0','AT+QFASTBOOT','AT+EPOF']) {
    input.value = cmd;
    buttons = null;
    page.handleGo();
    assert.ok(buttons);
    buttons[0].attrs.click();
    assert.equal(calls.length, 1);
}
input.value = 'AT+CFUN=1,1';
buttons[2].attrs.click();
assert.equal(calls.length, 1);
page.handleGo();
buttons[2].attrs.click();
assert.deepEqual(calls, ['AT+CFUN?', 'AT+CFUN=1,1']);

async function unavailableTest() {
    const win = {};
    const selected = '000.remoteproc';
    let row = {path: selected, mm_running: '1'};
    const modem = {path: selected, tty: ['/dev/wwan0at1']};
    const rpc = {
        read_direct: async () => '', list: async () => [],
        exec_direct: async (cmd, args) => {
            if (cmd.endsWith('/listmodems.sh')) return JSON.stringify([modem]);
            assert.equal(cmd, '/usr/share/5gmodem/5gmodem.sh');
            assert.deepEqual(args, ['cached','5','for=' + selected]);
            return JSON.stringify(row);
        }
    };
    const env = {};
    const uci = {load: async () => {}, get: (c, s, option) =>
        ({active_modem: selected, atport: '/dev/ttyUSB9'})[option]};
    const create = (tag, attrs, children) => ({tag, attrs, children});
    const page = new Function('view','document','window','L','E','_','fs','uci','modemtabs',
        source('sendat'))(view, {getElementById: () => true}, win,
        {env, resolveDefault: p => p}, create, t => t, rpc, uci, {attach() {}});
    await page._load5g();
    assert.equal(win._sendatUnavailable, true);
    assert.equal(page.render().children, 'AT unavailable');
    row = {path: 'other', mm_running: '0'};
    await page._load5g();
    assert.equal(win._sendatUnavailable, true);
    env.atConsole = true;
    modem.at_console = 'api-unavailable';
    await page._load5g();
    assert.equal(win._sendatUnavailable, true);
    assert.equal(page.render().children, 'AT unavailable');
    modem.at_console = 'api';
    await page._load5g();
    assert.equal(win._sendatUnavailable, false);
}
unavailableTest().catch(e => { console.error(e); process.exitCode = 1; });
