const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g/5gstats.js'), 'utf8');
const periods = new Function(src.slice(src.indexOf('function linkPeriods('), src.indexOf('function paintLinks(')) + '\nreturn linkPeriods;')();
const rows = periods({until: 170, events: [
    [10, 1000, 'wifi:up:active a:up:idle b:unknown:idle'],
    [15, 1005, 'wifi:up:active a:up:idle b:limited:idle'],
    [40, 35, 'wifi:down:idle a:limited:backup b:limited:idle'],
    [100, 95, 'wifi:full:preferred a:limited:idle b:limited:idle'],
    [130, 125, 'wifi:manual:idle a:full:selected b:limited:idle'],
    [145, 0, ''],
    [160, 155, 'wifi:manual:idle a:full:selected b:limited:idle']
]});
assert.equal(rows.find(r => r.name === 'wifi' && r.start === 10).duration, 30);
assert.equal(rows.find(r => r.name === 'a' && r.start === 40).duration, 60);
assert.equal(rows.find(r => r.role === 'backup').reason, 'down');
assert.equal(rows.find(r => r.role === 'preferred').reason, 'preferred');
assert.equal(rows.find(r => r.name === 'b' && r.start === 15).duration, 130);
assert.equal(rows.find(r => r.role === 'selected').reason, 'selected');
assert.equal(rows.find(r => r.name === 'b' && r.start === 160).duration, 10);
assert.deepEqual(periods(null), []);

// Render the same bundle as LuCI and the Web adapter, including a label
// supplied by a user, an expanded list, and clearing all history.
const node = { parentNode: { style: {} }, replaceChildren(tree) { this.tree = tree; this.more = null; }, appendChild(child) { this.more = child; } };
const state = { list: { labels: { 'ping.test': 'example' } }, links: { until: 125,
    events: Array.from({length: 10}, (_, i) => [i * 10, 1000 + i * 10,
        i % 2 ? 'test:limited:backup' : 'test:up:active']) } };
const paint = new Function('_state', '_ui', 'document', 'E', '_',
    src.slice(src.indexOf('function statsLocale('), src.indexOf('function fmtMonth(')) +
    src.slice(src.indexOf('function linkPeriods('), src.indexOf('function redraw()')) +
    '\nreturn paintLinks;')(state, {}, { getElementById: () => node, documentElement: {getAttribute: () => 'ru'} },
        (tag, attrs, children) => ({tag, attrs, children}), label => label);
paint();
assert.equal(node.tree.children.length, 8);
assert.equal(node.more.tag, 'button');
const first = JSON.stringify(node.tree.children[0]);
assert.match(first, /tg-private-field/);
assert.ok(first.includes(new Date(1090 * 1000).toLocaleString('ru')));
assert.match(first, /Current · 00:00:35/);
assert.match(first, /Backup in use · Limited access/);
node.more.attrs.click();
assert.equal(node.more, null);
assert.equal(node.tree.children.length, 10);
state.links = null;
paint();
assert.equal(node.parentNode.style.display, 'none');
assert.deepEqual(node.tree.children, []);
