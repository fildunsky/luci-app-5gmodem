'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const src = fs.readFileSync(__dirname + '/../../htdocs/luci-static/resources/view/modem5g/5gdebug.js', 'utf8');
const block = src.slice(src.indexOf("if (nativeTelstra && activePath === 'ccci'"), src.indexOf("if (atDebugHl) {", src.indexOf("'_fg360_ca'")));
const create = new Function('nativeTelstra','activePath','mIfName','E','fs','window', `
 const L={resolveDefault:p=>p}, form={}, _=x=>x, s={taboption:()=>({})};
 let o;
 ${block}
 return o && o.renderWidget();
`);
const calls = [], timers = [];
const api = {exec:async (path, args) => {
    assert.equal(path, '/usr/share/5gmodem/bands.sh');
    assert.equal(args[0], 'fg360ca');
    assert.equal(args[2], 'for=ccci');
    calls.push(args[1]);
    return {code:0, stdout: ['0','pending','1 applied'][calls.length-1]};
}};
let confirmed = false;
const win = {confirm:()=>confirmed, setTimeout:fn=>timers.push(fn)};
const E = (tag,attrs,children)=>({children,addEventListener(key,fn){this[key]=fn;}});
async function test() {
    assert.equal(create(false,'ccci','wan'), undefined);
    assert.equal(create(true,'usb','wan'), undefined);
    const [select,,apply] = create(true,'ccci','wan',E,api,win).children;
    await Promise.resolve();
    assert.equal(select.children[1].children[0],'Extended aggregation (default)');
    assert.equal(select.value,'0');
    assert.ok(apply.disabled);
    select.value='1';
    select.change();
    apply.click();
    assert.deepEqual(calls,['status']);
    confirmed = true;
    apply.click();
    apply.click();
    await Promise.resolve();
    assert.ok(select.disabled);
    timers.shift()();
    await Promise.resolve();
    assert.deepEqual(calls,['status','1','status']);
    assert.equal(select.value,'1');
    assert.equal(select.disabled,false);
    assert.ok(apply.disabled);

    // A modem may still be on the factory profile before automatic restore.
    // Users can opt out without disconnecting the working WAN.
    const writes = [];
    const existing = {exec:async (_, args) => {
        writes.push(args[1]);
        return {code:0, stdout:args[1] === 'status' ? '0 unsaved' : '0'};
    }};
    const [active,,save] = create(true,'ccci','wan',E,existing,
        {confirm:()=>assert.fail('saving only must not prompt for disconnection')}).children;
    await Promise.resolve();
    assert.equal(active.value,'0');
    assert.equal(save.disabled,false);
    save.click();
    await Promise.resolve();
    assert.deepEqual(writes,['status','0']);
    assert.ok(save.disabled);
}
test().catch(err=>{console.error(err);process.exitCode=1;});
