const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/bandsui.js'), 'utf8');
const [targets, rows, allowed, flags] = new Function(src.slice(src.indexOf('function trialTargets('), src.indexOf('function trialTick(')) +
    'return [trialTargets, trialRows, trialAllowed, trialFlags]')();
const sample = { earfcn: 1900, pci: 0, neighbors: [
    { earfcn: '1900', pci: '0' }, { earfcn: 1900, pci: 503 }, { earfcn: 3400, pci: 504 },
    { earfcn: 3401, pci: 1, rat: 'nr' }, { earfcn: '12:3', pci: 1 }
] };
assert.deepEqual(targets(sample, false), ['1900:0', '1900:503']);
assert.deepEqual(targets(sample, true), ['1900:-', '3400:-']);
const source = {earfcn:1900,pci:0,pband:'B3 @ 20 MHz',rsrp:-87,
    neighbors:[{earfcn:1900,pci:1,band:'B3',rsrp:-101},{earfcn:6300,pci:2,band:'B20',rsrp:'-'}]};
const byCell={}, byFrequency={}, late={};
assert.deepEqual(targets(source, false, byCell), ['1900:0','1900:1','6300:2']);
assert.deepEqual(byCell, {'1900:0':'B3 · -87 dBm','1900:1':'B3 · -101 dBm','6300:2':'B20'});
targets(source,true,byFrequency);
assert.deepEqual(byFrequency,{'1900:-':'B3','6300:-':'B20'});
targets({...source,age:40},false,late);
assert.equal(late['1900:0'],'B3');
assert.equal(rows(['1900 0 yes 1900 0 -89 2.4 50 - - 100', 'bad', '<b> 0 yes 1900 0 -89 2.4 50 - - 100']).length, 1);

assert.ok(allowed({celllock: 'off', readonly: 1}));
assert.ok(!allowed({celllock: 'off', cell_writeonly: 1}));
for (const celllock of [undefined, 'Unsupported', 'off unlockable', 'cell 1 0 remembered', 'off readonly']) {
    assert.ok(!allowed({celllock}));
}

assert.deepEqual(flags('both mask\n'), {both:true, frequency:false, mask:true});
assert.ok(flags('active').active);
assert.ok(flags('arfcn').frequency);
assert.equal(flags('unsupported'), null);
assert.deepEqual(targets({neighbors:[{band:'n78', pci:1, earfcn:1900}]}, false), []);

// Reopening a paired device during a hold must expose Stop without
// waiting for the local modem or a new list of neighbours.
function widgets() {
    const fields = {};
    class Field {
        constructor(value, opts) { this.value = value; fields[opts.id] = this; }
        render() { return this; }
        getValue() { return this.value; }
        isChecked() { return this.value === '1'; }
    }
    return { fields, Checkbox:Field, Dropdown:class extends Field {
        constructor(value, choices, opts) { super(value,opts); }
    }};
}
async function reopen() {
    const calls = [], buttons = [], tags = [];
    function E(tag, attrs, content) {
        tags.push(tag);
        const node = { attrs, classList: {toggle() {}}, setAttribute(k,v) {attrs[k]=v;}, getAttribute(k) {return attrs[k];}, children: [], style: {}, dataset: {},
            contains(item) { return this.children.includes(item); },
            appendChild(item) { this.children.push(item); },
            querySelectorAll() { return []; }
        };
        if (tag === 'button') buttons.push(node);
        return node;
    }
    const box = E('div');
    const tick = new Function('ui','document', 'ctx', 'execW', 'L', 'E', '_',
        'var _supportsBoth=false,_earfcnOnly=false,_trialMask=false,_trialWritable=false;\n' +
        src.slice(src.indexOf('var trialPage ='), src.indexOf('function hwTick(')) + 'return trialTick;')(
            widgets(), {getElementById: () => box}, {pagePath: () => '1-1'},
            async (_, args) => {
                calls.push(args.join(' '));
                return {code:0, stdout:args[1] === 'info' ? 'active' : 'hard'};
            }, {resolveDefault:p=>p}, E, t=>t);
    const row = {openstick:true};
    tick(row);
    assert.deepEqual(calls, []);
    row.cell_trials = true;
    tick(row);
    await Promise.resolve();
    tick(row);
    await Promise.resolve();
    assert.ok(tags.includes('h4') && !tags.includes('fieldset'));
    assert.ok(tags.includes('table') && !tags.includes('select'));

    assert.match(buttons[0].attrs.class, /cbi-button-apply/);
    assert.doesNotMatch(src, /imsquery-cell|nrpower-cell/);
    assert.equal(buttons[0].disabled, true);
    assert.equal(buttons[1].style.display, '');
    buttons[1].onclick();
    await Promise.resolve();
    assert.deepEqual(calls, ['celltrial info','celltrial status','celltrial stop','celltrial status']);
}
reopen().catch(error => { console.error(error); process.exitCode = 1; });

// Exercise the same button state and command arguments without a live modem.
async function actions() {
    const buttons = {}, calls = [], ui = widgets();
    function E(tag, attrs = {}, text) {
        const node = {
            children: [], style: {}, dataset: {}, classList: { toggle() {} },
            setAttribute(k,v) {attrs[k]=v;}, getAttribute(k) {return attrs[k];},
            appendChild(n) { this.children.push(n); },
            contains(n) { return this.children.includes(n); },
            querySelectorAll(selector) {
                assert.equal(selector, 'button[aria-pressed="true"]');
                return this.children.filter(n => n.getAttribute('aria-pressed') === 'true');
            }
        };
        if (tag === 'button') buttons[text] = node;
        return node;
    }
    const box = E('div');
    const tick = new Function('ui','document','ctx','execW','L','E','_','window',
        'var _supportsBoth=true,_earfcnOnly=false,_trialMask=true,_trialWritable=true;\n' +
        src.slice(src.indexOf('var trialPage ='), src.indexOf('function hwTick(')) + 'return trialTick;')(
            ui, {getElementById: () => box}, {pagePath: () => '1-1'},
            async (_,args) => { calls.push(args.join(' ')); return {code:0, stdout:'idle'}; },
            {resolveDefault:p=>p}, E, t=>t, {confirm:()=>true});
    tick({earfcn:1900,pci:0,neighbors:[{earfcn:1900,pci:3}]});
    await Promise.resolve();
    assert.equal(buttons.Start.disabled,true);
    buttons['1900 / 0'].onclick();
    assert.equal(buttons.Start.disabled,false);
    buttons['1900 / 3'].onclick();
    ui.fields['trial-mode'].value = 'soft';
    buttons.Start.onclick();
    assert.deepEqual(calls,['celltrial status']);
    ui.fields['trial-frequency'].value = '1';
    ui.fields['trial-speed'].value = '1';
    ui.fields['trial-band'].value = '1';
    buttons.Start.onclick();
    assert.equal(calls[1],'celltrial soft speed band 1900:-');
}
actions().catch(error => { console.error(error); process.exitCode = 1; });
