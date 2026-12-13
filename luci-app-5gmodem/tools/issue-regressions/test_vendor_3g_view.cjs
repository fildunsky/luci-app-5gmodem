const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/');
const bands = fs.readFileSync(path.join(dir, 'bandsui.js'), 'utf8');

// Use the same vendor path for partial snapshots as for full 4G/5G responses.
const nodes = {};
for (const id of ['bands3gn', 'bands-3g', 'bandsn', 'bands-lte']) {
  nodes[id] = { style: { display: 'none' }, children: [], appendChild(el) { this.children.push(el); } };
}
const ctx = {
  document: { getElementById: id => nodes[id] }, ctx: { sameRender: () => false, isMM: () => false },
  buildBandButtonsNum: (supported, enabled, type) => supported.map(band => ({ type, band, active: enabled.includes(band) }))
};
for (const name of ['renderFg360Power', 'render5gMode', 'renderCaEnabled', 'renderCellLock',
                    'renderCellLock5g', 'render256qam', 'renderUlca', 'renderSplitNr',
                    'renderNetModes', 'applyBandsReadOnly', 'bandFilterAll', '_bandsRemember']) {
  ctx[name] = () => {};
}
vm.runInNewContext(bands.slice(bands.indexOf('function applyVendorJson('), bands.indexOf('function renderNetModes(')), ctx);
const snapshot = { supported3g: [{band: 1}, {band: 5}, {band: 8}], enabled3g: [1, 8] };
ctx.applyVendorJson(snapshot);
assert.equal(nodes.bands3gn.style.display, '');
assert.equal(nodes.bandsn.style.display, 'none');
assert.deepEqual(nodes['bands-3g'].children.filter(b => b.active).map(b => b.band), [1, 8]);
ctx.applyVendorJson({ ...snapshot, supported: [{band: 40}], enabled: [40] });
assert.equal(nodes.bandsn.style.display, '');
assert.equal(nodes['bands-lte'].children[0].active, true);
