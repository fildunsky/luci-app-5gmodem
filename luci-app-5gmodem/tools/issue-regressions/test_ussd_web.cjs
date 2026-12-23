const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/sendussd.js'), 'utf8');
const head = source.slice(source.indexOf('renderHead: function'), source.indexOf('renderModemPager: function'));
const render = new Function('L', 'uci', 'E', '_', 'svg', 'pill', 'return ({' + head + '}).renderHead;');
function element(tag, attrs, children = []) {
    return { tag, attrs, children, appendChild(child) { this.children.push(child); } };
}
const env = { standalone: true, ussdUnavailable: 'Transport unavailable', ussdUnknown: 'Check failed' };
const renderHead = render({ env }, { get: () => '0' }, element, text => text, () => '', () => '');

for (const supported of [1, '1']) {
    const enabled = renderHead({ supported }, { mm: true });
    assert.equal(enabled.unavailable, false);
    assert.match(JSON.stringify(enabled.head), /Ready to send/);
}
for (const supported of [0, '0', undefined]) {
    const disabled = renderHead({ supported }, {});
    assert.equal(disabled.unavailable, true);
    assert.ok(JSON.stringify(disabled.head).includes(supported == null ? env.ussdUnknown : env.ussdUnavailable));
    assert.equal(disabled.alert, '');
    assert.doesNotMatch(JSON.stringify(disabled.head), /sms_tool|Ready to send/);
}

env.standalone = false;
const router = renderHead({ supported: 0, reason: 'no_at_port' }, {});
assert.equal(router.unavailable, false);
assert.match(JSON.stringify(router.head), /Modem AT port not found/);

// ZTE Web has no serial port. Follow the real send/reply path, including
// the server's continuation flag, without a modem or real USSD traffic.
async function checkZteDialogue() {
    let active = '1-1';
    const uci = { get: (_, section, key) => key === 'active_modem' ? active : '' };
    const sent = [];
    const api = { exec: async (script, [action]) => {
        if (action === 'status') {
            return { stdout: JSON.stringify({ status: 'done', native: 'zte',
                continue: sent.length === 1, out: 'Example', err: '' }) };
        }
        sent.push(action);
        return { stdout: '{"status":"running"}' };
    } };
    const block = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
    const page = new Function('L', 'uci', 'fs', 'mutil', '_', 'E', 'decB64',
        'return ({' + block('ussdTransport: function', 'handleGo: function') +
        block('handleUssdScript: function', 'handleFileChange: function') +
        block('renderMain: function', '/* ---------- chat') + '}});')(
        { env, resolveDefault: p => p }, uci, api, { isOpenStick: () => false }, x => x, element, x => x);
    const st = { supported: 1, native: 'zte' };
    page.renderHead = () => ({ unavailable: true });
    page.renderMain([,,,,, JSON.stringify(st)]);
    assert.equal(page.ussdTransport().native, true);
    assert.match(JSON.stringify(renderHead(st, page.ussdTransport()).head), /ZTE Web/);
    page.setBusy = () => {};
    page.setSession = on => { page.ussdSessionActive = on; };
    page.formatReply = (transport, reply) => {
        assert.equal(transport, '');
        return reply.stdout;
    };
    const ex = { stage() {}, waiting() {}, answer: text => assert.equal(text, 'Example') };
    for (const code of ['*000#', '1']) {
        await page.handleUssdScript(code, ex, page.ussdTransport().native);
    }
    assert.deepEqual(sent, ['send', 'reply']);
    assert.equal(page.ussdSessionActive, false);
    active = '1-2';
    assert.ok(!page.ussdTransport().native);
}
checkZteDialogue().catch(err => { console.error(err); process.exitCode = 1; });

async function checkLinux3gOption() {
    const body = source.slice(source.indexOf('renderMain: function'), source.indexOf('this.chatEmpty();', source.indexOf('renderMain: function')));
    const options = element('div', {});
    const make = (...args) => ({ ...element(...args), querySelector: () => options });
    const script = '/usr/share/5gmodem/modemswitch.sh';
    const calls = [];
    const api = { exec: async (...args) => {
        calls.push(args);
        return { stdout: calls.length === 1 ? 'ok' : '' };
    } };
    let active = 'selected', errors = 0;
    const context = { env: { standalone: true } };
    const page = new Function('L', 'uci', 'fs', 'ui', 'E', '_', 'pill', 'iconButton',
        'return ({' + body + '}});')(context, { get: () => active }, api,
        { addNotification: () => errors++ }, make, text => text, make, make);
    page.renderHead = () => ({ unavailable: false });
    page.ussdTransport = () => ({ mm: true });
    const render = data => page.renderMain([,,,,, JSON.stringify(data)]);
    render({ via_3g: false });
    const input = options.children[0].children[0];
    assert.equal(input.checked, false);
    active = 'other';
    input.checked = true;
    await input.attrs.change();
    assert.equal(input.checked, true);
    assert.deepEqual(calls[0], [script, ['smsopt', 'ussd_3g=1', 'for=selected']]);
    input.checked = false;
    await input.attrs.change();
    assert.equal(input.checked, true);
    assert.equal(input.disabled, false);
    assert.equal(errors, 1);
    render({});
    context.env.standalone = false;
    render({ via_3g: true });
    assert.equal(options.children.length, 1);
}
checkLinux3gOption().catch(err => { console.error(err); process.exitCode = 1; });

const fgHead = renderHead({ supported: 1, native: 'fg360', rat: 'LTE | B1' }, { native: true });
assert.match(JSON.stringify(fgHead.head), /Ready to send/);
assert.doesNotMatch(JSON.stringify(fgHead.head), /USSD works/);

const readReply = new Function('ussdDecodeHex',
    source.slice(source.indexOf('function ussdReadReply'), source.indexOf('// Page layout:')) +
    '\nreturn ussdReadReply;')((body, dcs) => dcs === 72 ? 'decoded' : null);
assert.equal(readReply('+CUSD: 2, "message\nline"'), 'message\nline');
assert.equal(readReply('+CUSD: 0,"0041",72'), 'decoded');
assert.equal(readReply('OK'), null);
