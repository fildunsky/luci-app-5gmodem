const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const card = new Function('baseclass', fs.readFileSync(path.join(dir, 'networkcard.js'), 'utf8'))({ extend: value => value });
const primary = { pci: '23', channel: 525 };
const source = { pci: 15, earfcn: '1275', band: '3', age: 5, rsrp: -82, rsrq: -9, rssi: -61 };
const direct = { rat: 'lte', pci: '15', channel: 1275, band: 'B3', rsrp: -94, rsrq: '-' };
const logs = [
  source, { ...source, earfcn: 3350, band: '7', sinr: 10 },
];
assert.deepEqual(card.carrierFromNeighbor(direct, primary, logs, 0, false), {
  ...direct, rsrq: -9, rssi: -61, neighbor_metrics: ['rsrq', 'rssi'],
});
const unknown = { rat: 'lte', pci: 15, channel: '-' };
assert.deepEqual(card.carrierFromNeighbor(unknown, primary, [source], 0, true), {
  rat: 'lte', pci: 15, channel: 1275, band: 'B3', inferred: true,
  rsrp: -82, rsrq: -9, rssi: -61, neighbor_metrics: ['rsrp', 'rsrq', 'rssi'],
});
assert.equal(card.carrierFromNeighbor(unknown, primary, logs, 0, true), unknown);
assert.equal(card.carrierFromNeighbor(unknown, primary, [source], 0, false), unknown);
assert.equal(card.carrierFromNeighbor(direct, primary, [source, { ...source }], 0, false), direct);
assert.equal(card.carrierFromNeighbor(direct, primary, [source], 26, false), direct);
assert.equal(card.carrierFromNeighbor(direct, primary, [{ ...source, age: '' }], 0, false), direct);
assert.equal(card.carrierFromNeighbor(direct, primary, [{ ...source, serving: '1' }], 0, false), direct);
assert.equal(card.carrierFromNeighbor(direct, { pci: 15, channel: 1275 }, [source], 0, false), direct);
const nr = { ...direct, rat: 'nr' };
assert.equal(card.carrierFromNeighbor(nr, primary, [source], 0, false), nr);

const detail = fs.readFileSync(path.join(dir, '5gdetail.js'), 'utf8');
const cells = Array.from({ length: 12 }, () => ({ style: {} }));
const row = {
  style: {}, attrs: {},
  getAttribute(key) { return key === 'data-cc' ? 'SCC1' : this.attrs[key]; },
  setAttribute(key, value) { this.attrs[key] = value; },
  querySelectorAll(selector) { assert.equal(selector, 'td'); return cells; },
};
const note = { hidden: true };
const context = {
  _: value => value, E: () => {}, IS_PROTON: false, qualBandRat: () => 'lte', sinrUnmeasured: () => false,
  mutil: { cellVal: v => v == null || v === '-' ? '' : v, caSplitBand: v => ({ band: v, bw: '' }) },
  networkcard: { ...card, paintCarrierMetric(_E, _translate, cell, key, component) {
    cell.value = component[key];
    cell.marked = (component.neighbor_metrics || []).includes(key);
  }},
  document: {
    getElementById(id) {
      if (id === 'ca-table') return { querySelectorAll: () => [row] };
      return id === 'ca-neighbor-note' ? note : null;
    },
  },
};
vm.createContext(context);
vm.runInContext(detail.slice(detail.indexOf('function renderCaTable('), detail.indexOf('function detectBoxedHeading(')), context);
const fixture = { backend: 'android', pband: 'B1', pci: '23', earfcn: '525',
  s1state: 'activated', s1pci: '15', neighbors: [source] };
context.renderCaTable(fixture);
assert.equal(cells[1].textContent, 'B3');
assert.equal(cells[4].textContent, '1275');
assert.equal(cells[5].value, -82);
assert.equal(cells[5].marked, true);
assert.equal(note.hidden, false);
context.renderCaTable({ ...fixture, age: '26' });
assert.equal(cells[5].marked, false);
assert.equal(note.hidden, true);
console.log('PASS: Shared secondary-carrier matching and LuCI adapter');
