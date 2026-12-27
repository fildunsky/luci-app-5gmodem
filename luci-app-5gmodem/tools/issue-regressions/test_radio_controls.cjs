const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/');
const bands = fs.readFileSync(path.join(dir, 'bandsui.js'), 'utf8');
const detail = fs.readFileSync(path.join(dir, '5gdetail.js'), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

function page() {
  const timers = [], writes = [], reads = [], notices = [];
  const c = vm.createContext({
    timers, writes, reads, notices, tab: '1-1', reply: '', groups: {},
    _: text => text, E: (tag, text) => text, uci: { get: () => 'cell 1300 0' },
    L: { resolveDefault: (p, fallback) => p.catch(() => fallback) },
    document: {
      getElementById: () => null,
      querySelectorAll: selector => c.groups[selector.match(/data-btype="([^"]+)"/)[1]] || []
    },
    window: { confirm: () => true, setTimeout: fn => timers.push(fn) },
    ui: { showModal() {}, hideModal() {}, addNotification: (_, text, level) => notices.push([text, level]) },
    fs: {
      exec: async (_, args) => { writes.push(Array.from(args)); return { code: 0 }; },
      exec_direct: async (_, args) => { reads.push(Array.from(args)); return c.reply; }
    }
  });
  vm.runInContext("String.prototype.format = function (...values) { return this.replace(/%s/g, () => values.shift()); };", c);
  vm.runInContext(bands.slice(0, bands.indexOf('return baseclass.extend({')), c);
  vm.runInContext(detail.slice(detail.indexOf('function _nbSame('), detail.indexOf('function nbLockNote(')), c);
  c.ctx = { pagePath: () => c.tab, blockExpanded: () => false, setModemBusy() {}, clearModemBusy() {} };
  c.tick = async () => { timers.shift()(); await flush(); };
  return c;
}

const button = (n, initial, now) => ({
  classList: {
    contains: name => name === 'cbi-button-action' && now,
    toggle(name, on) { if (name === 'cbi-button-action') now = on; }
  },
  getAttribute: name => ({ 'data-band': String(n), 'data-on0': initial ? '1' : '0' })[name]
});

(async () => {
  const m = page();
  await m.applyNetModeAT(1, '3G');
  assert.deepEqual(m.notices, []);
  m.reply = '2';
  await m.tick();
  assert.deepEqual(m.notices, []);
  m.reply = '1\n';
  await m.tick();
  assert.deepEqual(m.notices, [['Network mode set: 3G', 'info']]);
  // Reads and writes address the same tab, even while the default is switching.
  assert.deepEqual(m.reads, [['getmode', 'for=1-1'], ['getmode', 'for=1-1']]);

  const rapid = page();
  await rapid.applyNetModeAT(1, '3G');
  let finish;
  rapid.reply = new Promise(resolve => { finish = resolve; });
  await rapid.tick();
  await rapid.applyNetModeAT(2, '4G');
  finish('1');
  await flush();
  assert.deepEqual(rapid.notices, []);
  rapid.reply = '2';
  await rapid.tick();
  assert.deepEqual(rapid.notices, [['Network mode set: 4G', 'info']]);
  await rapid.applyNetModeAT(1, '3G');
  rapid.tab = '1-2';
  await rapid.tick();
  assert.equal(rapid.reads.length, 2);

  const failed = page();
  await failed.applyNetModeAT(1, '3G');
  failed.reply = '2';
  while (failed.timers.length) await failed.tick();
  assert.deepEqual(failed.notices, [['The modem did not confirm the network mode change.', 'warning']]);

  const l = page();
  assert.equal(l.lockedCell().saved, true);
  l.renderCellLock('off');
  assert.equal(l.lockCell(1500, 0), true);
  await flush();
  assert.equal(l.lockedCell(), null);
  assert.deepEqual(l.writes, [['setcelllock', 'cell', '1500', '0', 'for=1-1']]);
  l.reply = 'cell 1500 0';
  await l.tick();
  assert.equal(l.lockedCell().saved, false);
  assert.equal(l._nbSame(l.lockedCell(), 1300, 0), false);
  assert.equal(l._nbSame(l.lockedCell(), 1500, 0), true);
  l._bandsAfterBusy = false;
  l.unlockCell();
  await flush();
  assert.equal(l.lockedCell().ear, '1500');
  l.reply = 'off';
  await l.tick();
  assert.equal(l.lockedCell(), null);

  const pair = page();
  pair.renderCellLock('off', false);
  pair.window.confirm = () => false;
  assert.equal(pair.lockCell(1900, 0), false);
  assert.equal(pair.writes.length, 0);

  const dell = page();
  dell.renderCellLock('off', true);
  dell.window.confirm = () => false;
  assert.equal(dell.lockCell(3152, 0), false);
  assert.equal(dell.writes.length, 0);
  dell.window.confirm = message => message.includes('3152');
  assert.equal(dell.lockCell(3152, 0), true);
  await flush();
  assert.deepEqual(dell.writes, [['setcelllock', 'arfcn', '3152', 'for=1-1']]);
  dell.reply = 'arfcn 3152';
  await dell.tick();
  assert.equal(dell.lockedCell().pci, null);
  assert.equal(dell._nbSame(dell.lockedCell(), 3152, 499), true);
  dell._bandsAfterBusy = false;
  assert.equal(dell.unlockCell(), false);
  dell.window.confirm = () => true;
  dell.unlockCell();
  await flush();
  assert.deepEqual(dell.writes[1], ['setcelllock', 'off', 'for=1-1']);
  dell.renderCellLock(null);
  assert.equal(dell._earfcnOnly, false);

  const mismatch = page();
  mismatch.renderCellLock('off');
  mismatch.lockCell(1500, 123);
  await flush();
  mismatch.reply = 'off';
  while (mismatch.timers.length) await mismatch.tick();
  assert.equal(mismatch.lockedCell(), null);
  assert.deepEqual(mismatch.notices, [['The modem did not confirm the cell lock change.', 'warning']]);

  const b = page();
  const invalidated = [];
  b.document.getElementById = id => ({ removeAttribute: name => invalidated.push([id, name]) });
  b._applyReport({ failed: [{ what: '3g', why: 'rejected' }] });
  assert.deepEqual(invalidated, [['bands-3g', 'data-sig']]);
  b.groups = { '3g': [button(1, true, true), button(8, true, false)],
    lte: [button(3, true, true)], nsa: [button(78, true, true)], sa: [button(1, false, false)] };
  assert.deepEqual(Array.from(b._bandChanges(false)), ['setall', '3g=1']);
  assert.deepEqual(Array.from(b._bandChanges(true)), ['setall', 'lte=default', 'nsa=default', 'sa=default', '3g=default']);
  b.groups['3g'] = [button(1, true, false)];
  assert.deepEqual(Array.from(b._bandChanges(false)), ['setall']);
  assert.ok(b.groups['3g'][0].classList.contains('cbi-button-action'));
  const warm = page();
  warm.window.localStorage = {getItem: () => JSON.stringify({m:'cell 1300 0', t:'vendor', j:{celllock:'off'}})};
  warm.applyVendorJson = data => { warm.cached = data; };
  warm.warmRenderBands();
  assert.equal(warm.cached.celllock, undefined);
  const existing = page();
  existing.bandSource = 'modemband';
  existing.groups = { '3g': [button(5, true, false)], lte: [button(3, false, false), button(20, true, true)] };
  existing.ctx.blockExpanded = () => true;
  existing.ctx.forPage = fn => fn;
  existing.reply = '{"pending":true}';
  await existing.applyBands();
  assert.deepEqual(existing.writes, []);
  assert.deepEqual(existing.reads, [['jsonrefresh','for=1-1']]);
  assert.equal(existing.notices[0][1], 'info');
  assert.ok(existing.groups['3g'][0].classList.contains('cbi-button-action'));
  assert.ok(existing.groups.lte[1].classList.contains('cbi-button-action'));
  const ec = page();
  ec.bandSource = 'modemband';
  ec.groups = { '3g': [1, 5, 8].map(n => button(n, true, false)),
    lte: [button(3, true, false), button(20, true, true)] };
  ec.fs.exec = async (_, args) => {
    ec.writes.push(Array.from(args));
    return { stdout: JSON.stringify({ id: '1', state: 'done' }) };
  };
  await ec.applyBands();
  assert.deepEqual(ec.notices, []);
  assert.deepEqual(ec.writes, [['setall', 'lte=20', 'for=1-1']]);
  assert.ok(ec.groups['3g'].every(btn => btn.classList.contains('cbi-button-action')));
  ec.groups = { lte: [button(20, true, false)], '3g': [button(8, false, true)],
    nsa: [button(78, true, false)], '2g': [button(900, true, false)] };
  assert.deepEqual(Array.from(ec._bandChanges(false)), ['setall', '3g=8']);
  ec.groups = { lte: [button(20, true, false)], '3g': [button(8, true, false)] };
  await ec.applyBands();
  assert.equal(ec.writes.length, 1);
  assert.deepEqual(ec.notices, [['Select at least one band', 'error']]);
  console.log('PASS: live radio readback, rapid mode changes, cell lock, tab switching and independent band sets');
})().catch(err => { console.error(err); process.exitCode = 1; });
