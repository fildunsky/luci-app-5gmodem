'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const {pathToFileURL} = require('node:url');

const src = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/netpri.js'), 'utf8');
const part = (from, to) => {
    const start = src.indexOf(from), end = src.indexOf(to, start);
    assert.ok(start >= 0 && end > start);
    return src.slice(start, end);
};
const widget = part('var SPEEDBIN =', '/* Names (_ssc') + part('function stInit()', 'var _hfo =');
const gestures = part('var _npDrag =', 'function visibilityCards(');
const settle = () => new Promise(resolve => setImmediate(resolve));

async function startup() {
    let progress;
    const meter = new Function('document', widget + 'return {setStProgress,state:_st};')({
        querySelectorAll:()=>[{style:{setProperty:(name,val)=>{progress=val;}}}]
    });
    Object.assign(meter.state, {phase:'running',secs:12,elapsed:0.2,elapsedAt:Date.now(),hasData:true,bytePercent:75});
    meter.setStProgress();
    assert.equal(progress,'75.0%','byte-limited Web phase');
    Object.assign(meter.state, {elapsed:6,elapsedAt:Date.now(),bytePercent:0});
    meter.setStProgress();
    assert.equal(progress,'50.0%','time-limited LuCI phase');
    // The first GET can beat both the page's initial status and the start RPC.
    for (const previous of [{running:0,ok:0}, {running:0,ok:1,down_mbps:42}, {running:0,cancelled:1}]) {
        const timers = [], reads = [], calls = [];
        let started;
        const widgetApi = new Function('document', 'window', 'L', 'fs', widget +
            'return {stInit,runSpeedtest,state:_st};')(
            {querySelectorAll:()=>[]},
            {setTimeout:cb=>timers.push(cb),setInterval:()=>1,clearInterval(){}},
            {resolveDefault:p=>p},
            {exec(_, [verb]) {
                calls.push(verb);
                if (verb === 'start') return new Promise(resolve=>{started=resolve;});
                return Promise.resolve();
            }, exec_direct:()=>new Promise(resolve=>reads.push(row=>resolve(JSON.stringify(row))))});
        widgetApi.stInit();
        widgetApi.runSpeedtest();
        assert.deepEqual(calls, ['start']);
        assert.equal(reads.length, 2, 'live polling must not wait for a slow start RPC');
        started({code:0});
        reads[1](previous);
        await settle();
        assert.equal(widgetApi.state.phase,'running','old cache finished the new speed test');
        timers.shift()();
        reads[2]({running:1,live_down:12});
        await settle();
        timers.shift()();
        reads[3]({running:0,ok:1,down_mbps:92});
        await settle();
        reads[0]({running:1,live_down:5});
        await settle();
        assert.equal(widgetApi.state.phase,'done','late initialization reopened a completed test');
        assert.equal(widgetApi.state.down,92);
        assert.equal(timers.length,0);
    }
}

function browserTest() {
    const errors = [];
    window.addEventListener('error', event => errors.push(event.message));
    function check(cond, name) { if (!cond) errors.push(name); }
    const E = (tag, attrs, children) => {
        const el = document.createElement(tag);
        for (const [k,v] of Object.entries(attrs)) {
            if (typeof v === 'function') el.addEventListener(k,v);
            else if (v !== null) el.setAttribute(k,v);
        }
        if (children != null) el.append(...[].concat(children));
        return el;
    };
    const _ = s=>s, mutil = {icon:()=>null}, uci = {unload(){}}, BIN = 'netpri';
    const L = {resolveDefault:p=>p};
    let _widgetOrder = [];
    const calls = [];
    const fs = {exec:async (_,args)=>calls.push(args.join(' ')),exec_direct:()=>new Promise(()=>{})};
    const row = E('div', {style:'display:flex;width:500px;'});
    const speed = stCard(), other = E('button', {class:'netpri-btn','data-wkey':'other'}, 'Other');
    document.head.append(E('style', {}, '.netpri-btn{width:180px;height:80px;overflow:hidden}'));
    row.append(speed, other);
    document.body.append(row);
    _npEnableReorder(row,null,'data-wkey');
    function event(el, type, x, id=1, pointerType='mouse') {
        el.dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,button:0,
            pointerId:id, pointerType, detail:1,clientX:x,clientY:30}));
    }
    const press = () => event(speed,'pointerdown',60);
    function tap() { press(); event(speed,'pointerup',60); event(speed,'click',60); }
    function reset() { calls.length=0; _st.phase='idle'; _st.stopping=false; }
    for (const end of ['pointercancel','lostpointercapture','pointerup']) {
        const edge = row.getBoundingClientRect().right;
        press(); event(speed,'pointermove',edge); event(speed,end,edge);
        check(!calls.includes('start'),end+' started the test');
        if (end === 'pointerup') check(calls.includes('worder other speed'),'drag did not save order ' + calls.join());
        else check(!calls.length && row.firstChild === speed, end+' reordered widgets');
        reset(); tap();
        check(calls.join() === 'start',end+' swallowed next tap');
        reset();
    }
    press(); event(speed,'pointermove',65); event(speed,'pointerup',65); event(speed,'click',65);
    check(calls.join() === 'start','small movement became a drag');
    reset();
    event(other,'pointerdown',60,3,'touch');
    event(other,'pointermove',160,3,'touch');
    event(other,'pointercancel',160,3,'touch');
    event(speed,'pointerdown',60,4,'touch');
    event(speed,'pointermove',70,4,'touch');
    event(speed,'pointerup',70,4,'touch');
    event(speed,'click',70,4,'touch');
    check(calls.join() === 'start','touch scroll over another widget swallowed tap');
    reset();
    press(); event(speed,'pointermove',15); event(speed,'pointerup',15); event(speed,'click',15);
    check(calls.join() === 'worder speed other','drop must only reorder widgets');
    reset();
    press(); event(speed,'pointermove',310); event(speed,'pointerup',310);
    reset(); speed.click();
    check(calls.join() === 'start','keyboard activation swallowed');
    reset();
    press(); event(speed,'pointermove',330,2); event(speed,'pointerup',330,2);
    event(speed,'pointerup',60); event(speed,'click',60);
    check(calls.join() === 'start','another pointer stole tap');
    tap();
    check(calls.join() === 'start,stop','second tap must stop');
    document.title = errors.join('; ') || 'PASS';
}

function gesturesInChrome() {
    const chrome = ['google-chrome', 'chromium', 'chromium-browser'].find(name =>
        spawnSync('which',[name]).status === 0);
    if (!chrome) { console.log('Chromium unavailable, skipping speed card gestures'); return; }
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(),'speed-card-'));
    try {
        const file = path.join(tmp,'test.html');
        const code = browserTest.toString().replace('const errors = [];', () => widget + gestures + 'const errors = [];');
        fs.writeFileSync(file, '<title>FAIL</title><body><script>(' + code + ')()</script>');
        const result = spawnSync(chrome, ['--headless','--disable-gpu','--disable-background-networking',
            '--no-first-run','--no-default-browser-check','--user-data-dir='+tmp,
            '--dump-dom',pathToFileURL(file).href], {encoding:'utf8',timeout:20000});
        assert.equal(result.status, 0, (result.stderr || String(result.error)).slice(-500));
        assert.equal(result.stdout.match(/<title>(.*?)<\/title>/)?.[1], 'PASS');
    } finally { fs.rmSync(tmp,{recursive:true,force:true}); }
}
startup().then(gesturesInChrome).catch(e=>{ console.error(e); process.exitCode=1; });
