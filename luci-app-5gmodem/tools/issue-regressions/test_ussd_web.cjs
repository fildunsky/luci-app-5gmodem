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
