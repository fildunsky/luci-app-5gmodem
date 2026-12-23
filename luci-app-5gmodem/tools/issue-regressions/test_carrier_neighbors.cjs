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
  style: {}, attrs: {}, querySelector: () => null,
  getAttribute(key) { return key === 'data-cc' ? 'SCC1' : this.attrs[key]; },
  setAttribute(key, value) { this.attrs[key] = value; },
  querySelectorAll(selector) { assert.equal(selector, 'td'); return cells; },
};
let hasAction;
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
      if (id === 'ca-table') return { querySelectorAll: () => [row], classList: { toggle(k,v) { hasAction = v; } } };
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

const action = {
  attrs: {}, getAttribute(k) { return this.attrs[k]; },
  setAttribute(k,v) { this.attrs[k]=v; }, removeAttribute(k) { delete this.attrs[k]; }
};
row.querySelector = selector => selector === '.ca-lock' ? action : null;
let writable = true, frequency = false, locked = null;
const requests = [];
context.bandsui = {
  earfcnOnly: () => frequency, cellLockWritable: () => writable, lockedCell: () => locked,
  lockCell: (...args) => requests.push(args), unlockCell: () => requests.push('unlock')
};
context.dom = {content(td, value) { td.button = value; }};
context.E = (_, attrs) => ({...attrs, appendChild() {}, setAttribute(k,v) { this[k] = v; }});
vm.runInContext('String.prototype.format = function() { return String(this); };' +
  detail.slice(detail.indexOf('function _nbSame('), detail.indexOf('// One place for the lock')) +
  detail.slice(detail.indexOf('function nbLockCell('), detail.indexOf('function caSummary(')) +
  detail.slice(detail.indexOf('function caLockTarget('), detail.indexOf('function renderCaTable(')), context);
const scc = {...fixture, s1earfcn: 1275, s1pci: 0, s1band: 'B3 (1800 MHz)'};
const event = { preventDefault() {} };
context.renderCaTable(scc);
assert.equal(hasAction, true);
const previous = action.button;
assert.ok(previous['aria-label']);
assert.match(detail, /'class': 'td ca-action'.*'class': 'ca-lock'/);
assert.doesNotMatch(detail, /ca-cc.*ca-lock/);
assert.match(detail, /ims_registration === '0' \? _\('No'\)/);
previous.click(event);
for (const partial of [fixture, {...scc, age: 30}, {...scc, s1band: 'n3'},
                       {...scc, s1pci: 504}, {...scc, s1earfcn: '-'}]) {
  context.renderCaTable(partial);
  assert.ok(!action.button);
  assert.equal(hasAction, false);
}
previous.click(event);
assert.deepEqual(requests, [['1275','0']]);
frequency = true;
context.renderCaTable({...scc, s1pci: '-'});
action.button.click(event);
locked = {ear:1275};
context.renderCaTable(scc);
action.button.click(event);
writable = false;
context.renderCaTable(scc);
assert.ok(!action.button);
assert.deepEqual(requests, [['1275','0'],['1275',''],'unlock']);
console.log('PASS: SCC locks only use current explicit LTE identifiers');
