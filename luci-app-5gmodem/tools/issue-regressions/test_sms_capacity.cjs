const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const text = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/sms.js'), 'utf8');
const env = { _: x => x, smsViaMM: () => false, smsWeb: false, smsPaintStore: null, smsSimOnly: false,
  L: {env: {}}, uci: { get: (_, section, key) => key === 'archive' ? '1' : 'SM' } };
vm.createContext(env);
vm.runInContext("String.prototype.format = function(...args) {return this.replace(/%s/g, () => args.shift());};" +
  text.slice(text.indexOf('function sms_storage()'), text.indexOf('function sms_cache_key()')), env);
function label(status) {
  const {u,t} = env.sms_parse_status(status);
  return env.sms_mem_label(u, t);
}
assert.equal(label('Storage type: ME, used: 230, total: 500, web: 1'), 'Modem memory: 230/500');
assert.equal(label('Storage type: ME, used: 230, total: 100, web: 1'), 'Modem memory: 230');
assert.equal(label('Storage type: SM, used: 0, total: 15, web: 1'), 'SIM memory: 0/15');
assert.equal(label('Storage type: SM, used: 2, total: 500, sim-only'), 'Router memory: 2/500');
assert.equal(label('Storage type: ME, used: 7, web: 1'), 'Modem memory: 7');
// The summary and the classic memory bar must describe the same store.
// An absent, inconsistent or zero capacity cannot be used to calculate free space.
env.storageCount = {caption: {}, value: {}, card: {}};
env.mutil = {readingScale(host, pct) { host.pct = pct; }};
env.freeSlots = {};
env.meter = {style: {setProperty() {}}};
vm.runInContext(text.slice(text.indexOf('function storageSummary('), text.indexOf('var head = E(', text.indexOf('function storageSummary('))), env);
function summary(status) {
  const {u, t} = env.sms_parse_status(status);
  env.storageSummary(u, t);
  assert.equal(env.storageCount.card.pct,env.meter.hidden ? null : env.meter.value);
  return [env.storageCount.caption.textContent, env.storageCount.value.textContent, env.freeSlots.textContent, env.meter.hidden];
}
assert.deepEqual(summary('Storage type: SM, used: 2, total: 500, sim-only'), ['Router archive', '2 / 500', 'Free slots 498', false]);
assert.deepEqual(summary('Storage type: SM, used: 15, total: 15, web: 1'), ['SIM card', '15 / 15', 'Free slots 0', false]);
assert.equal(env.meter.value, 100);
assert.deepEqual(summary('Storage type: ME, used: 230, total: 100, web: 1'), ['Modem memory', '230', '', true]);
assert.deepEqual(summary('Storage type: MT, used: 7, web: 1'), ['Message storage', '7', '', true]);
assert.deepEqual(summary('Storage type: ME, used: 0, total: 0, web: 1'), ['Modem memory', '0', '', true]);
assert.deepEqual(summary('Storage type: ME, used: 6, read-only: 1'), ['Phone', '6', '', true]);
assert.deepEqual(summary('Storage type: SM, web: 1'), ['SIM card', '—', '', true]);
console.log('PASS: SMS storage labels, archive and unknown capacity in both layouts');
