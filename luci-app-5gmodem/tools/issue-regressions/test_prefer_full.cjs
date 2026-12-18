const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/healthform.js'), 'utf8');

async function check(initial) {
    const widgets = {};
    let saved;
    class Widget {
        constructor(value, options) {
            this.value = value;
            if (options && options.id) widgets[options.id] = this;
        }
        render() { return this.node = element(); }
        getValue() { return this.value; }
        isChecked() { return this.value === '1'; }
    }
    function element() { return {style: {}, appendChild() {}, addEventListener() {}}; }
    const api = new Function('baseclass', 'ui', 'E', '_', 'fs', 'L', source)(
        {extend: v => v},
        {Checkbox: Widget, Textfield: Widget, Dropdown: Widget, DynamicList: Widget},
        element, v => v,
        {exec: async (_, args) => { if (args[0] === 'setconf') saved = args; }},
        {resolveDefault: v => v}
    );
    const form = api.build({enabled: 1, failover: 1, prefer_full: initial}, []);
    const box = widgets['hw-prefer-full'];
    assert.equal(box.isChecked(), initial !== 0);
    for (const value of ['0', '1']) {
        box.value = value;
        await form.save();
        assert.ok(saved.includes('prefer_full=' + value));
        assert.ok(saved.includes('failover=1'));
    }
}
Promise.all([undefined, 0, 1].map(check)).catch(error => {
    console.error(error);
    process.exitCode = 1;
});

const cards = fs.readFileSync(path.resolve(__dirname,
    '../../htdocs/luci-static/resources/view/modem5g/netpri.js'), 'utf8');
const start = cards.indexOf("o.health ? E('span'");
const end = cards.indexOf('L.env.desktop && !o.has_route', start);
const render = new Function('o', 'E', '_', 'return [' + cards.slice(start, end) + '][0];');
function dot(health, limited) {
    return render({health, limited}, (_, attrs) => attrs, text => Object.assign(new String(text),
        {format: () => text}));
}
assert.match(dot('up', true).class, /health limited$/);
assert.match(String(dot('up', true).title), /allowlist/);
assert.match(dot('up', false).class, /health on$/);
assert.match(dot('down', true).class, /health off$/);
assert.match(dot('gone', true).class, /health off$/);
assert.match(dot('unknown', true).class, /health unknown$/);
