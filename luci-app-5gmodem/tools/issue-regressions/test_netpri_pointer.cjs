const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/netpri.js'), 'utf8');

for (const desktop of [false, true]) {
    // Both interfaces can legitimately have the same external IP.
    const addresses = {'': {ip:'192.0.2.1'}, usb0: {ip:'192.0.2.1',src:'example.invalid'}};
    const extip = {state: key => addresses[key] || {}, flags: () => ({inNetpri:true}), withFlag: ip => ip};
    const address = new Function('L', 'extip', '_',
        source.slice(source.indexOf('function priorityAddress('), source.indexOf('function buildBar('))
        + '\nreturn priorityAddress;')({env:{desktop}}, extip, () => ({format: (...args) => args}));
    const usb = {iface:'usb0', ip:'192.0.2.2'};
    assert.equal(address({iface:'wan'}, 'wan').text, '192.0.2.1');
    assert.equal(address(usb, 'wan').text, '192.0.2.1');
    assert.deepEqual(address(usb, 'wan').tip, ['example.invalid', usb.ip]);
    addresses.wan = {ip:'192.0.2.1'};
    assert.equal(address(usb, 'wan').text, '192.0.2.1');
    delete addresses.usb0.ip;
    assert.equal(address(usb, 'wan').text, usb.ip);
    addresses.usb0.ip = '192.0.2.3';
    assert.equal(address(usb, 'wan').text, '192.0.2.3');
    extip.flags = () => ({inNetpri:false});
    assert.equal(address(usb, 'wan').text, usb.ip);
}

// The router gets interface names and live labels in separate calls.
// The desktop inventory already contains both, including offline cards.
for (const desktop of [false, true]) {
    const render = new Function('L', 'E', 'nameEl', 'rankEl', '_',
        source.slice(source.indexOf('function localOnlyHint('), source.indexOf('function visibilityField('))
        + '\nreturn visibilityCards;')({env: {desktop}},
        (tag, attrs, children) => ({tag, attrs, children}), card => card.label, (_, card, rank) => rank, s => s);
    const live = {iface:'sta0', label:'Test Wi-Fi', type:'wifi', live:true, has_route:true};
    const choices = [{iface:'sta0', visible:true, ...(desktop ? live : {})},
                     {iface:'wg0', proto:'wireguard', visible:false}];
    const cards = render(choices, desktop ? [] : [live], 'icon');
    assert.deepEqual(cards.map(c => c.input.checked), [true, false]);
    assert.equal(cards[0].row.children[0], 'icon');
    assert.equal(cards[0].row.children[1].children[1], 'Test Wi-Fi');
    assert.match(cards[0].row.attrs.class, / active$/);
    assert.equal(cards[1].row.children[1].children[1], 'WireGuard');
    // LuCI stringifies null in a child array.
    assert.equal(cards[0].row.children[1].children.length, 2);
    assert.equal(cards[1].row.children[1].children.length, desktop ? 3 : 2);
    const status = cards[1].row.children[1].children[2];
    assert.equal(Boolean(status), desktop);
    if (desktop) {
        assert.equal(status.children, 'Local network only');
        assert.equal(status.attrs['data-tooltip'], 'This computer does not use this interface to access the Internet.');
    }
}
const body = source.slice(source.indexOf('function _npEnd('), source.indexOf('function _npEnableReorder('));

for (const type of ['pointercancel', 'lostpointercapture']) {
    const calls = [];
    const row = { insertBefore: (...args) => calls.push(args) };
    const card = { parentNode: row };
    const next = { parentNode: row };
    const drag = { active: true, row, card, next };
    const end = new Function('_npDrag', '_npTeardown', '_npFixRightStart', 'fs',
        body + '\nreturn _npEnd;')(
        drag, () => {}, () => {}, { exec() { assert.fail('scroll changed the uplink order'); } });
    end({ type });
    assert.deepEqual(calls, [[card, next]]);
}

console.log('Cancelled mobile drags leave uplink order unchanged');

async function checkStaleReply() {
    const pending = [];
    const fsMock = { exec_direct: () => new Promise(resolve => pending.push(resolve)) };
    const loadList = new Function('fs', 'BIN', 'L', 'window',
        source.slice(source.indexOf('var _hfo ='), source.indexOf('function activeIface('))
        + '\nreturn loadList;')(
        fsMock, '/netpri.sh', { resolveDefault: promise => promise }, { setTimeout() {} });
    const oldRequest = loadList();
    const newRequest = loadList();
    pending[1](JSON.stringify([{ iface: 'wan' }, { event: '', visibility: true, hidden_active: 'wg0' }]));
    const current = await newRequest;
    pending[0](JSON.stringify([{ iface: 'wan' }, { iface: 'wg0', ip: '192.0.2.2' }]));
    assert.equal(await oldRequest, current);
    assert.deepEqual(current.map(row => row.iface), ['wan']);
}

checkStaleReply().catch(error => { console.error(error); process.exitCode = 1; });

const timers = new Map();
const healthCheck = new Function('window',
    source.slice(source.indexOf('function desktopHealthCheck('), source.indexOf('function activeIface('))
    + '\nreturn desktopHealthCheck;')({
    setTimeout(cb, delay) { timers.set(delay, cb); return delay; },
    clearTimeout(id) { timers.delete(id); }
});
const first = [{has_route:true, health:'unknown'}];
const retry = healthCheck(() => retry(first));
retry([{has_route:false, health:'unknown'}]);
assert.equal(timers.size, 0);
retry(first);
retry(first);
for (const delay of [800, 2000, 4000]) {
    assert.deepEqual([...timers.keys()], [delay]);
    const fn = timers.get(delay);
    timers.delete(delay);
    fn();
}
assert.equal(timers.size, 0);
retry([{has_route:true, health:'up'}]);
retry(first);
assert.equal(timers.size, 1);
retry(null);
assert.equal(timers.size, 0);

const choose = new Function(source.slice(source.indexOf('function activeIface('),
    source.indexOf('function typeIcon(')) + '\nreturn activeIface;')();
const missing = {iface:'wifi', health:'gone', metric:10};
assert.equal(choose([missing, {iface:'data', ip:'192.0.2.4', metric:20}]), 'data');
assert.equal(choose([missing, {iface:'backup', metric:20}]), null);
assert.equal(choose([missing, {iface:'v6', has_route:true, metric:20}]), 'v6');

// A late reply from the old primary must not replace a fresh result.
(async () => {
    const timers = [], probes = [], updates = [], beats = [];
    const test={phase:'idle'};
    const select = new Function('document', 'window', 'pingExec', 'updatePingCard', '_st', '_stRun',
        'var _pingState={}, _pingTimer={}, _pingAnim={}, _pingBusy={}, _pingRetry={},' +
        ' _pingGeneration=0, _pingUplink, _pingPolls={"test.invalid":true};' +
        'function _npCssEsc(v) { return v; } function animatePingMs() {}' +
        source.slice(source.indexOf('function pingOnce('), source.indexOf('var _npExtipSub')) +
        source.slice(source.indexOf('function resetPings('), source.indexOf('function _npPollsStop(')) +
        'return {pingUplink, pingOnce, watch:cb=>{_pingTap=cb;}, state:()=>_pingState};')(
        {hidden:false, querySelectorAll:()=>[]},
        {clearTimeout:id=>timers.push(id)},
        host=>new Promise(resolve=>probes.push({host,resolve})), host=>updates.push(host),test,7);
    select.pingUplink('wifi');
    select.watch((host,ms)=>beats.push(ms));
    const old = select.pingOnce('manual.invalid');
    select.pingUplink('mobile');
    select.pingUplink('mobile');
    assert.deepEqual(probes.map(p=>p.host), ['manual.invalid','test.invalid']);
    probes[0].resolve('{"ok":1,"ms":100}');
    await old;
    assert.deepEqual(select.state(), {});
    probes[1].resolve('{"ok":1,"ms":32}');
    await Promise.resolve();
    assert.equal(select.state()['test.invalid'].ms, 32);
    select.pingUplink(null);
    assert.deepEqual(select.state(), {});
    assert.equal(probes.length, 2);
    const error=select.pingOnce('test.invalid');
    probes[2].resolve('{"ok":0}');
    await error;
    const malformed=select.pingOnce('test.invalid');
    probes[3].resolve('');
    await malformed;
    const stale=select.pingOnce('test.invalid');
    select.watch(()=>{throw Error('wrong modem')});
    probes[4].resolve('{"ok":1,"ms":8}');
    await stale;
    const captures=[];
    select.watch((host,ms,stamp,age,link,run)=>captures.push([link,run]));
    Object.assign(test,{phase:'running',started:Date.now()/1000-5,hasData:true});
    for(const age of [10,0]){
        const request=select.pingOnce('manual.invalid');
        probes.at(-1).resolve(JSON.stringify({ok:1,ms:25,age}));
        await request;
    }
    assert.deepEqual(captures,[[null,0],[null,7]],'ignore cached pings from before the speed test');
    assert.deepEqual(beats,[32,-1],'separate outages, cancelled RPCs and stale SIM replies');
})().catch(err=>{ console.error(err); process.exitCode = 1; });

{
    const messages = [];
    const check = new Function('L','ui','E','_',source.slice(source.indexOf('function reportPriorityResult('),
        source.indexOf('function _npEnd('))+'return reportPriorityResult;')({env:{}},
        {addNotification(_,msg){messages.push(msg);}},(_,text)=>text[0],x=>x);
    check({code:0,stdout:'{"result":"ok","switched":true}'});
    check({code:1,stdout:'{"saved":true,"switched":false}'});
    check({});
    assert.deepEqual(messages,['Priority saved, but the switch could not be confirmed.',
        'Could not switch to the selected interface.']);
}
