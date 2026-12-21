// The header and saved profiles arrive independently. Never borrow another USB slot's identity.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/5gdebug.js'), 'utf8');
const slot = { path: '1-2', vidpid: '18d1:d001', kind: 'tether', active: 1, present: 1, imei: '' };
const sample = { path: slot.path, vidpid: slot.vidpid, imei: '123456789012345', onbus: '1' };

async function display(profile, row, delayed = false) {
    let finish, calls = 0;
    const snapshot = new Promise(resolve => { finish = () => resolve({ stdout: JSON.stringify(row) }); });
    const files = {
        exec: (file, args) => {
            assert.ok(file.endsWith('/5gmodem.sh'));
            assert.deepEqual(args, ['cached', '20']);
            calls++;
            return snapshot;
        },
        exec_direct: async (_, args) => args?.[0] === 'profiles' ? JSON.stringify([profile]) : '{}'
    };
    const footers = [];
    function E(tag, attrs, children) {
        if (attrs?.class === 'tg-modem-pfoot') footers.push(children[0].children[0]);
        return { children, appendChild() {}, style: {}, classList: {
            contains: () => false, remove() {}, toggle() {}, add() {}
        }};
    }
    const header = new Proxy({}, {get: (_, key) => ['hilink', 'atPort'].includes(key) ? false : E()});
    const document = {addEventListener() {}, getElementById: () => E()};
    const run = new Function('view', 'form', 'rpc', 'document', 'ui', 'L', 'fs', 'mutil', '_', 'E', 'header',
        source.replace('var _hd = null;', 'var _hd = header;'));
    const page = run({extend: obj => obj}, {}, {declare() {}}, document, {createHandlerFn() {}},
        {resolveDefault: p => p, env: {}}, files, {protoLabel() {}, isMMProto() {}}, t => t, E, header);
    if (!delayed) finish();
    await page.loadProfiles();
    if (delayed) finish();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls, 1);
    assert.equal(footers.length, 1);
    return footers[0];
}

(async () => {
    for (const delayed of [true, false]) {
        const label = await display(slot, sample, delayed);
        assert.equal(label.textContent, 'IMEI ••••2345');
        assert.equal(label.title, 'IMEI ' + sample.imei);
    }
    const fg = {...slot, path: 'ccci', vidpid: ''};
    const current = {...sample, path: 'ccci', backend: 'fg360', vidpid: undefined};
    assert.equal((await display(fg,current)).textContent, 'IMEI ••••2345');
    assert.equal((await display(fg,{...current, backend: 'other'})).textContent, 'IMEI unknown');
    const saved = await display({...slot, imei: '000000000000000'}, sample);
    assert.equal(saved.textContent, 'IMEI ••••0000');
    for (const change of [{active: 0}, {present: 0}, {path: '1-3'}, {vidpid: '0000:0001'}]) {
        assert.equal((await display({...slot, ...change}, sample)).textContent, 'IMEI unknown');
    }
    for (const change of [{onbus: '0'}, {age: '21'}, {error: 'busy'}, {imei: '-'}, {imei: 'abc'}]) {
        const label = await display(slot, {...sample, ...change});
        assert.equal(label.textContent, 'IMEI unknown');
        assert.equal(label.title, '');
    }
    console.log('Modem profile IMEI tests passed');
})().catch(err => { console.error(err); process.exitCode = 1; });
