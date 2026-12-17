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
async function reopen() {
    const calls = [], buttons = [];
    function E(tag, attrs, content) {
        const node = { children: [], style: {}, dataset: {},
            contains(item) { return this.children.includes(item); },
            appendChild(item) { this.children.push(item); },
            querySelectorAll() { return []; }
        };
        if (tag === 'button') buttons.push(node);
        return node;
    }
    const box = E('div');
    const tick = new Function('document', 'ctx', 'execW', 'L', 'E', '_',
        'var _supportsBoth=false,_earfcnOnly=false,_trialMask=false,_trialWritable=false;\n' +
        src.slice(src.indexOf('var trialPage ='), src.indexOf('function hwTick(')) + 'return trialTick;')(
            {getElementById: () => box}, {pagePath: () => '1-1'},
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
    assert.equal(buttons[0].disabled, true);
    assert.equal(buttons[1].style.display, '');
    buttons[1].onclick();
    await Promise.resolve();
    assert.deepEqual(calls, ['celltrial info','celltrial status','celltrial stop','celltrial status']);
}
reopen().catch(error => { console.error(error); process.exitCode = 1; });
