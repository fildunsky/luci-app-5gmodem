const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const src = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/5gdebug.js'), 'utf8');
const parts = src.split('if (!activeIsHilink && (!nativeTelstra || telstraProfile)) {');
assert.equal(parts.length, 3);
const load = new Function('uci','s','nativeTelstra','nativeMipc','uiProfile', `
 const activeIsHilink=false, mIfExists=true, mIfName='wan', form={}, ListDropdown={}, _=x=>x;
 let o;
 ${src.match(/var telstraProfile = [^;]+;/)[0]}
 if (!nativeTelstra || telstraProfile) {
 ${parts[1].split('if (!nativeTelstra && activeKind')[0]}
 if (!nativeTelstra || telstraProfile) {
 ${parts[2].split('if (!activeIsHilink)')[0]}
`);
function profile(proto, flag) {
 const opts={}, conf={proto};
 const uci={get:(_,i,k)=>conf[k], set:(_,i,k,v)=>{conf[k]=v}, unset:(_,i,k)=>{delete conf[k]}};
 const s={taboption:(_,t,k)=>opts[k]={values:[],value(v){this.values.push(v)}, depends(){}}};
 load(uci,s,proto==='telstra',proto==='mipc',flag);
 return {opts,conf};
}
assert.deepEqual(profile('telstra','').opts,{});
const {opts,conf}=profile('telstra','telstra_profile=1\n');
assert.equal(opts._pdptype.load(), 'ipv4v6');
opts._pdptype.write('', 'ipv4v6');
assert.deepEqual(conf,{proto:'telstra'});
for (const family of ['ipv6','ipv4','ipv4v6']) {
 assert.ok(opts._pdptype.values.includes(family));
 opts._pdptype.write('',family);
 assert.equal(opts._pdptype.load(),family);
 assert.equal(conf.pdptype,family);
}
for (const auth of ['pap','chap','none']) {
 opts._pdpauth.write('',auth);
 assert.equal(opts._pdpauth.load(),auth);
}
for (const field of [opts._pdpuser,opts._pdppass]) {
 assert.equal(field.validate('', 'a'.repeat(63)),true);
 for (const bad of ['', 'a'.repeat(64), 'x\ny']) assert.notEqual(field.validate('',bad),true);
 field.write('', ' example ');
 assert.equal(field.load(), ' example ');
}
const stock=profile('mipc','');
stock.opts._pdptype.write('','ipv6');
assert.equal(stock.conf.iptype,'2');
assert.equal(stock.conf.iaiptype,'2');
const mm=profile('modemmanager','');
assert.equal(mm.opts._pdptype.load(),'ipv4');
assert.ok(!mm.opts._pdptype.values.includes('ipv6'));
console.log('Telstra, MIPC and ModemManager profile tests passed');
