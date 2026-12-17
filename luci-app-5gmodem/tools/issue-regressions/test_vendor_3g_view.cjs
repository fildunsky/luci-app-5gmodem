const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/');
const bands = fs.readFileSync(path.join(dir, 'bandsui.js'), 'utf8');

// Use the same vendor path for partial snapshots as for full 4G/5G responses.
const nodes = {};
for (const id of ['bands3gn', 'bands-3g', 'bandsn', 'bands-lte']) {
  nodes[id] = {
    style: { display: 'none' }, children: [],
    set innerHTML(value) { assert.equal(value, ''); this.children.length = 0; },
    appendChild(el) { this.children.push(el); }
  };
}
const ctx = {
  document: { getElementById: id => nodes[id] },
  ctx: {
    sameRender(el, signature) {
      if (el.signature === signature) return true;
      el.signature = signature;
      return false;
    },
    isMM: () => false
  },
  mutil: { bandTitle: () => '' },
  E: (tag, attrs, label) => ({ label, band: Number(attrs['data-band']), active: attrs.class.split(' ').includes('cbi-button-action') })
};
for (const name of ['renderFg360Power', 'render5gMode', 'renderCaEnabled', 'applyCellPolicy',
                    'renderCellLock5g', 'render256qam', 'renderUlca', 'renderSplitNr',
                    'renderNetModes', 'applyBandsReadOnly', 'bandFilterAll', '_bandsRemember']) {
  ctx[name] = () => {};
}
vm.runInNewContext(bands.slice(bands.indexOf('function buildBandButtonsNum('), bands.indexOf('function renderCaEnabled(')), ctx);
vm.runInNewContext(bands.slice(bands.indexOf('function applyVendorJson('), bands.indexOf('function renderNetModes(')), ctx);
const snapshot = { supported3g: [{band: 1}, {band: 5}, {band: 8}], enabled3g: [1, 8] };
ctx.applyVendorJson(snapshot);
assert.equal(nodes.bands3gn.style.display, '');
assert.equal(nodes.bandsn.style.display, 'none');
assert.deepEqual(nodes['bands-3g'].children.filter(b => b.active).map(b => b.band), [1, 8]);
ctx.applyVendorJson({ ...snapshot, supported: [{band: 40}], enabled: [40] });
assert.equal(nodes.bandsn.style.display, '');
assert.equal(nodes['bands-lte'].children[0].active, true);

// Reapplying a snapshot after a write must update the highlight and keep all choices.
const all = [1, 2, 3, 4, 5, 6, 8, 19];
for (const enabled3g of [all, [1], [1], [3, 8, 19], all]) {
  ctx.applyVendorJson({ supported3g: all.map(band => ({ band })), enabled3g });
  const buttons = nodes['bands-3g'].children;
  assert.equal(nodes.bands3gn.style.display, '');
  assert.deepEqual(buttons.map(b => b.label), all.map(n => 'B' + n));
  assert.deepEqual(buttons.filter(b => b.active).map(b => b.band), enabled3g);
}
