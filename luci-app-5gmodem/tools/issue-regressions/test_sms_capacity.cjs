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
console.log('PASS: SMS storage labels and unknown capacity');
