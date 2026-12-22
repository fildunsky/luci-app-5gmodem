const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const dir = path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/');
const detail = fs.readFileSync(path.join(dir, '5gdetail.js'), 'utf8');
const bands = fs.readFileSync(path.join(dir, 'bandsui.js'), 'utf8');
const sharedCard = fs.readFileSync(path.join(dir, 'networkcard.js'), 'utf8');

// The frequency block and its polling are no longer switched off for Android phones.
assert.match(detail, /_freq\.style\.display = showFrequencyBlock\(json\) \? '' : 'none'/);
assert.doesNotMatch(detail, /if \(json\.backend !== 'android'\) \{ bandsui\.pollTick\(\); \}/);
const freq = { staticNote: false };
freq.bandsui = { isStaticNote: () => freq.staticNote };
vm.runInNewContext(detail.slice(detail.indexOf('function hilinkHasDebug'), detail.indexOf('function renderWebPassHint')), freq);
// Shell integration tests check how USB profiles produce these fields.
const ready = { vidpid: '19d2:0581', web_debug: 'ready' };
const enabled = { vidpid: '19d2:0558', web_debug: 'enable' };
assert.equal(freq.hilinkHasDebug(ready), false);
assert.equal(freq.showFrequencyBlock({ ...ready, backend: 'hilink', hl_modes: '1' }), true);
assert.equal(freq.hilinkHasDebug(enabled), true);
assert.equal(freq.hilinkHasDebug({ ...enabled, can_debug: false }), false);
assert.equal(freq.hilinkHasDebug({ vidpid: '0000:0003' }), false);
const groups = {};
const state = { bandsReadOnly: true, document: { getElementById(id) {
  const b = groups[id] = { style: {} };
  return { style: {}, querySelectorAll: () => [b] };
} } };
vm.runInNewContext(bands.slice(bands.indexOf('function applyBandsReadOnly('), bands.indexOf('var _applyBusy')), state);
state.applyBandsReadOnly(true);
assert.equal(groups['modesw-btns'].disabled, false);
assert.equal(groups['bands-lte'].disabled, true);
state.applyBandsReadOnly();
assert.equal(groups['modesw-btns'].disabled, true);

// Linux may discover the USB modem after the first empty page poll.
let calls = 0;
const cold = {ctx:{pagePath:()=> 'web_1-1'}, _bandsPollN:0, loadBands(){ calls++; }};
vm.runInNewContext(bands.slice(bands.indexOf('function _bandsFor('), bands.indexOf('var _bandsWarmed')), cold);
vm.runInNewContext(bands.slice(bands.indexOf('var _bandsPollBusy'), bands.indexOf('function hwTick(')), cold);
assert.deepEqual([...cold._bandsFor()], ['for=web_1-1']);
cold.pollTick(false);
assert.equal(calls, 0);
cold.pollTick(true);
assert.equal(calls, 1);
cold.pollTick(true);
assert.equal(calls, 1);
const stick = { backend: 'router', openstick: true, hl_modes: '1' };
// A busy bridge must not show an unsupported warning or discard an edit.
{
  const rows = new Map(['bandnote', 'bands-3g', 'bands-lte', 'modesw-btns'].map(id => [id, {
    style: { display: 'none' }, children: [], appendChild(button) { this.children.push(button); }
  }]));
  const view = {
    document: { getElementById: id => rows.get(id) }, ctx: { sameRender: () => false },
    mutil: { sortNetModes: modes => modes, bandTitle: () => '' }, _: s => s,
    E: (tag, attrs, label) => ({ attrs, label }), bandsStaticNote: false
  };
  for (const fn of ['renderFg360Power', 'render5gMode', 'renderCaEnabled', 'applyCellPolicy',
    'renderCellLock5g', 'render256qam', 'renderUlca', 'renderSplitNr', 'applyBandsReadOnly',
    'bandFilterAll', '_bandsRemember']) view[fn] = () => {};
  vm.runInNewContext(bands.slice(bands.indexOf('function buildBandButtonsNum('), bands.indexOf('function renderCaEnabled('))
    + bands.slice(bands.indexOf('function applyVendorJson(j)'), bands.indexOf('function switchToModemManager(')), view);
  view.applyVendorJson({ pending: 1 });
  assert.equal(rows.get('bandnote').style.display, 'none');
  view.applyVendorJson({ modes: [{ id: '1', label: 'Auto' }], currentmode: '1',
    supported: [{ band: 3 }], enabled: [3], supported3g: [{ band: 8 }], enabled3g: [8] });
  assert.equal(rows.get('bands-lte').children[0].label, 'B3');
  assert.equal(rows.get('bands-3g').children[0].label, 'B8');
  assert.match(rows.get('modesw-btns').children[0].attrs.class, /tg-current/);
  const chosen = rows.get('bands-lte').children[0];
  chosen.attrs.class = 'btn';
  view.applyVendorJson({ pending: 1 });
  assert.equal(rows.get('bands-lte').children[0], chosen);
  assert.equal(chosen.attrs.class, 'btn');
  assert.equal(rows.get('bandnote').style.display, 'none');
}
const hilink = { backend: 'hilink', vidpid: '0000:0000' };
assert.equal(freq.showFrequencyBlock(hilink), false);
assert.equal(freq.showFrequencyBlock({ ...hilink, hl_modes: '1' }), true);
assert.equal(freq.showFrequencyBlock({ backend: 'hilink', vidpid: '12d1:0000', web_debug: 'enable' }), true);
for (const staticNote of [false, true, true]) {
  // Loading modes without bands sets a static note before the next network poll.
  freq.staticNote = staticNote;
  assert.equal(freq.showFrequencyBlock(stick), true);
  assert.equal(freq.showFrequencyBlock({ ...stick, hl_modes: '0' }), false);
  assert.equal(freq.showFrequencyBlock({ backend: 'router', hl_modes: '1' }), false);
  assert.equal(freq.showFrequencyBlock({ backend: 'android' }), true);
  assert.equal(freq.showFrequencyBlock({ backend: 'qmi' }), true);
}
// The phone has no modem restart: that block stays hidden.
const restart = (modem, desktop) => ({...freq.modemRestarts(modem, desktop)});
const none = {radio:false, full:false};
for (const desktop of [false,true]) {
  assert.deepEqual(restart({backend:'android'}, desktop), none);
  assert.deepEqual(restart(stick, desktop), none);
  assert.deepEqual(restart({backend:'modemmanager'}, desktop), {radio:true,full:true});
}
assert.deepEqual(restart({...stick,radio_restart:true},false),none);
assert.deepEqual(restart({...stick,radio_restart:true},true),{radio:true,full:false});
assert.deepEqual(restart(hilink,false),{radio:false,full:true});
assert.deepEqual(restart(hilink,true),none);
assert.deepEqual(restart({...hilink,can_restart:true},true),{radio:false,full:true});

const nodes = new Map();
const element = (tag, attributes, children) => {
  const node = { tag, attributes: attributes || {}, style: {}, children: [], title: '', innerHTML: '',
    setAttribute(key, value) { this.attributes[key] = value; }, getAttribute(key) { return this.attributes[key]; } };
  if (Array.isArray(children)) node.children = children; else if (children != null) node.text = children;
  return node;
};
['battn'].forEach(id => nodes.set(id, element('div', { id })));
const context = { document: { getElementById: id => nodes.get(id) }, E: element, _: value => value,
  mutil: { caSplitBand(value) { const p = String(value || '').split(' @'); return { band: p[0].trim(), bw: (p[1] || '').trim() }; },
    cellVal(value) { return value == null || value === '' || value === '-' ? '' : String(value); } } };
vm.createContext(context);
context.baseclass = { extend: value => value };
context.networkcard = vm.runInContext('(function () {\n' + sharedCard + '\n})()', context);
vm.runInContext(detail.slice(detail.indexOf('function renderBattery(json)'), detail.indexOf('function chipBox(')), context);
vm.runInContext(detail.slice(detail.indexOf('function caSummary(json)'), detail.indexOf('function caTip(')), context);
const start = detail.indexOf("{ id: 'volte',");
const volte = vm.runInContext('(' + detail.slice(start, detail.indexOf('\t{ id: \'pband\'', start)).trim().replace(/,$/, '') + ')', context);

// Battery details come from Android only and never break the plain tooltip.
const battery = nodes.get('battn');
context.renderBattery({ backend: 'android', battery: '57', battery_charging: '1', battery_voltage: '4105', battery_health: '2', thermal_status: '3' });
assert.equal(battery.title, 'Modem battery, charging · Voltage: 4.11 V · Health: good · Thermal throttling: 3/6');
context.renderBattery({ backend: 'android', battery: '57', battery_charging: '0', battery_health: '1', thermal_status: '0' });
assert.equal(battery.title, 'Modem battery');
context.renderBattery({ backend: 'qmi', battery: '57', battery_voltage: '4105', battery_health: '2' });
assert.equal(battery.title, 'Modem battery');

// Carrier aggregation reported by the phone without per-carrier bands.
assert.deepEqual(JSON.parse(JSON.stringify(context.caSummary({ backend: 'android', pband: 'B3 @10MHz', android_ca_carriers: '3', android_ca_bandwidth: '50' }))), { n: 3, bw: 50 });
assert.deepEqual(JSON.parse(JSON.stringify(context.caSummary({ backend: 'android', pband: 'B3 @10MHz', s1band: 'B7 @20MHz', s2band: 'B1 @15MHz', android_ca_carriers: '2', android_ca_bandwidth: '30' }))), { n: 3, bw: 45 });
assert.deepEqual(JSON.parse(JSON.stringify(context.caSummary({ backend: 'qmi', pband: 'B3 @10MHz', android_ca_carriers: '3', android_ca_bandwidth: '50' }))), { n: 1, bw: 10 });

// VoLTE: Android reports a flag, other modems keep their own text.
assert.equal(volte.text({ backend: 'android', volte: '1' }), 'Yes');
assert.equal(volte.text({ backend: 'android', volte: '0' }), 'No');
assert.equal(volte.text({ backend: 'android' }), '');
assert.equal(volte.text({ backend: 'qmi', volte: 'on' }), 'on');

// Choosing LTE only on a SIM without VoLTE asks first; every other change goes straight through.
const modals = [];
const executed = [];
const seen = () => JSON.parse(JSON.stringify(executed));
const bandsContext = { _: value => value, E: element, window: { setTimeout() {} },
  ui: { showModal(title, body) { modals.push({ title, body }); }, hideModal() { modals.push('hide'); }, addNotification() {}, addTimeLimitedNotification() {} },
  fs: { exec(command, args) { executed.push(args); return Promise.resolve({ code: 0, stdout: 'ok' }); } },
  loadBandsModemband() {}, _lastPoll: null, ctx: null };
vm.createContext(bandsContext);
// execW: write actions wait for a running tab switch (none here)
vm.runInContext(bands.slice(bands.indexOf('function execW('), bands.indexOf('var ctx = null;')), bandsContext);
vm.runInContext(bands.slice(bands.indexOf('var _lastPoll = null;'), bands.indexOf('function setBands3gAT(')), bandsContext);
const apply = async (poll, id) => { bandsContext._lastPoll = poll; modals.length = 0; executed.length = 0; await bandsContext.setNetModeAT(id, 'label'); };
(async () => {
  await apply({ backend: 'android', volte: '0' }, '4');
  assert.equal(modals.length, 1);
  assert.equal(executed.length, 0);
  assert.match(String(modals[0].body[0].text), /no VoLTE/);
  const confirm = modals[0].body[1].children[2];
  await confirm.attributes.click();
  assert.deepEqual(seen(), [['setmode', '4']]);
  for (const [poll, id] of [[{ backend: 'android', volte: '1' }, '4'], [{ backend: 'android', volte: '0' }, '1'],
    [{ backend: 'android', volte: '0' }, '8'], [{ backend: 'qmi', volte: '0' }, '4'], [null, '4']]) {
    await apply(poll, id);
    assert.deepEqual(seen(), [['setmode', id]], JSON.stringify([poll, id]));
    assert.ok(modals.every(modal => modal === 'hide' || !modal.title), 'no confirmation expected');
  }
  // With a page modem the write names it, so it cannot land on another modem.
  bandsContext.ctx = { pagePath: () => '2-1' };
  await apply({ backend: 'qmi', volte: '0' }, '4');
  assert.deepEqual(seen(), [['setmode', '4', 'for=2-1']]);
  console.log('PASS: Android band and mode controls, battery details, carrier aggregation and VoLTE rows');
})().catch(error => { console.error(error); process.exit(1); });

const fg360 = {backend:'fg360', protocol:'telstra'};
assert.deepEqual(restart(fg360,false), {radio:true,full:false});
assert.deepEqual(restart({...fg360,can_restart:true},false), {radio:true,full:true});
assert.deepEqual(restart({...fg360,protocol:'stock',can_restart:true},false), {radio:true,full:false});
