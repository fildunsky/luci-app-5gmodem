const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/gps.js'), 'utf8');
const build = new Function('L', 'document', 'window', 'run', 'act', 'show',
    src.slice(src.indexOf('function gpsAutoStart'), src.indexOf('function args(')) +
    'const st = {}, powerSeen = Object.create(null), root = {}, POLL_MS = 5000, externalLayers = null; let pageModemPath = "1-1";' +
    src.slice(src.indexOf('var pollId = 0'), src.indexOf('window.__5gmInPlaceSwitch =')) +
    'return {tick, select(path) {pageModemPath = path; tick();}}');
const off = { supported: 1, source: 'nmea', family: 'fg360', state: 'off', reboot: 0 };
const flush = () => new Promise(resolve => setImmediate(resolve));

async function test() {
    const doc = {hidden:false, body:{contains:()=>true}};
    const timers = new Set(), calls = [];
    const win = {setTimeout(fn) {timers.add(fn); return fn;}, clearTimeout(fn) {timers.delete(fn);}};
    let reply = off;
    function open(desktop = false) {
        timers.clear();
        const page = build({env:{desktop}}, doc, win, () => Promise.resolve(reply), args => {
            calls.push(args);
            page.tick(); // immediate status refresh, even on a refused start
        }, () => {});
        return page;
    }
    for (const change of [{state:'on'}, {state:'locked'}, {source:'ugps'}, {source:'usbgps'},
            {reboot:1}, {reboot:'1'}, {reboot:undefined}, {fix:3}, {supported:0}, {error:'failed'}]) {
        reply = {...off, ...change};
        const page = open();
        page.tick(); await flush();
        if (change.state === 'on') { reply = off; page.tick(); await flush(); }
        assert.equal(calls.length, 0);
    }
    const page = open();
    reply = {busy:1}; page.tick(); await flush();
    reply = off; page.tick(); doc.hidden = true; await flush();
    assert.equal(calls.length, 0);
    doc.hidden = false; page.tick(); await flush();
    assert.deepEqual(calls, [['on']]);
    page.tick(); await flush();
    assert.equal(calls.length, 1, 'no repeat after manual off or failed start');
    let answer;
    reply = new Promise(resolve => {answer = resolve;});
    page.select('1-2');
    reply = off; page.select('1-1'); answer(off); await flush();
    assert.equal(calls.length, 1, 'old modem response ignored');
    page.select('1-2'); await flush();
    assert.equal(calls.length, 2);
    reply = {supported:1, state:'off', source:'mm'};
    open(true).tick(); await flush();
    assert.equal(calls.length, 3, 'Web and desktop use the shared control');
}
test().catch(error => {console.error(error); process.exitCode = 1;});
