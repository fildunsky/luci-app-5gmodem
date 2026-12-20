const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
function extract(file, name) {
 const text = fs.readFileSync(path.join(root, file), 'utf8');
 const start = text.indexOf('function '+name+'(');
 return text.slice(start, text.indexOf('\n}', start)+2);
}
function load(file, deps = {}) {
 const source = fs.readFileSync(path.join(root, file), 'utf8');
 return new Function('baseclass', ...Object.keys(deps), source)({extend: value => value}, ...Object.values(deps));
}
const networkcard = load('networkcard.js');
const icon = load('mutil.js', { networkcard, icons: {}, workbench: {} }).operatorIcon;
const tabBadge = vm.runInNewContext('('+extract('modemtabs.js','tabBadge')+')',{mutil:{operatorIcon:icon}});
const cases = [
 ['CBN','op-china-broadnet'],['China Broadnet','op-china-broadnet'],['China Broadcasting Network','op-china-broadnet'],['中国广电','op-china-broadnet'],['中國廣電','op-china-broadnet'],['CHN-CBN','op-china-broadnet'],
 ['CHINA TELECOM','op-china-telecom'],['中国电信','op-china-telecom'],['中國電信','op-china-telecom'],['CHN-CT','op-china-telecom'],
 ['China Mobile','op-china-mobile'],['中国移动','op-china-mobile'],['中國移動','op-china-mobile'],['CMCC','op-china-mobile'],
 ['CHINA UNICOM','op-china-unicom'],['中国联通','op-china-unicom'],['中國聯通','op-china-unicom'],['CUCC','op-china-unicom'],
 ["TELKOMSEL", "op-telkomsel"],["TSEL", "op-telkomsel"],["IDN-TSEL", "op-telkomsel"],["Simpati", "op-telkomsel"],["Kartu Halo", "op-telkomsel"],
 ["INDOSAT", "op-im3"],["IM3", "op-im3"],["Indosat Ooredoo Hutchison", "op-im3"],
 ["3", "op-tri"],["3 ID", "op-tri"],["Tri Indonesia", "op-tri"],["THREE", "op-tri"],
 ["XL", "op-xl"],["XL Axiata", "op-xl"],["XLSMART", "op-xl"],["XL Prioritas", "op-xl"],
 ["AXIS", "op-axis"],["IDN AXIS", "op-axis"],
 ["Smartfren", "op-smartfren"],["SMARTFREN 4G", "op-smartfren"],
 ["SK Telecom", "op-sk-telecom"],["SKT", "op-sk-telecom"],["SK텔레콤", "op-sk-telecom"],["에스케이텔레콤", "op-sk-telecom"],
 ["LG U+", "op-lg-uplus"],["LG Uplus", "op-lg-uplus"],["LGT", "op-lg-uplus"],["LG유플러스", "op-lg-uplus"],["엘지유플러스", "op-lg-uplus"],
 ["KOR KT", "op-kt"],["케이티", "op-kt"],["한국통신", "op-kt"],
 ["VIETTEL", "op-viettel"],["VN VIETTEL", "op-viettel"],
 ["VinaPhone", "op-vinaphone"],["VN VINAPHONE", "op-vinaphone"],["VNP", "op-vinaphone"],
 ["MobiFone", "op-mobifone"],["VN MOBIFONE", "op-mobifone"],["VMS", "op-mobifone"],
 ['Austria',null],['Axis Bank',null],['Three Sweden',null],['XL Energy',null],
 ['N-Vu5O',null],['RT-Mobile','op-rostelecom'],['KT','op-kt'],['Yota','op-yota'],
 ['Kcell','op-kcell'],['KCell 5G','op-kcell'],['Кселл','op-kcell'],['activ','op-activ'],
 ['Актив 5G','op-activ'],['izi','op-izi'],['IZI KZ','op-izi'],['ALTEL','op-altel'],['Алтел 5G','op-altel'],
 ['Beeline KZ','op-beeline'],['Билайн Казахстан','op-beeline'],['KaR-Tel','op-beeline'],['Tele2.kz','op-t2'],
 ['Теле2 Казахстан','op-t2'],['40101','op-beeline'],['401 02','op-kcell'],
 ['40107','op-altel'],['401-77','op-t2'],
 ['Tele2','op-t2'],['T2 RUS','op-t2'],['Beeline','op-beeline'],['Beeline RU','op-beeline'],['IZI Networks',null]
];
for (const [name, expected] of cases) {
 assert.equal(icon(name),expected,name);
 if (expected) assert.ok(fs.existsSync(path.resolve(root, '../../icons/5gmodem', expected+'.svg')), expected+' asset');
 assert.equal(tabBadge({operator:name}),expected,name+' tab');
}
for (const [operator, operator_plmn, expected] of [
 ['Tele2','40177','op-t2'],['Tele2','25020','op-t2'],['Beeline','40101','op-beeline'],
 ['Beeline','25099','op-beeline'],['','401002','op-kcell'],['-','40107','op-altel'],
 ['activ','40102','op-activ'],['izi','40101','op-izi'],['Unrelated brand','40102',null]
]) {
 assert.equal(icon(operator, operator_plmn),expected,operator+' '+operator_plmn);
 assert.equal(tabBadge({operator, operator_plmn}),expected,operator+' tab '+operator_plmn);
}
assert.equal(tabBadge({sim_icon:true,operator:'China Mobile'}),'op-china-mobile');
assert.equal(tabBadge({sim_icon:true,operator:'Unknown operator'}),'op-sim');
assert.equal(tabBadge({tether:true}),'op-sim');
console.log('Operator icons: '+cases.length+' names match on cards and tabs');

const catalog = fs.readFileSync(path.resolve(__dirname, '../../root/usr/share/5gmodem/operator-brands.list'), 'utf8');
const embedded = load('icons.js');
const svg = key => fs.readFileSync(path.resolve(__dirname, '../operator-icons/op-'+key+'.svg'), 'utf8');
const shape = fs.readFileSync(path.resolve(root, '../../icons/5gmodem/op-kcell.svg'), 'utf8').match(/<path d="([^"]+)"/)[1];
for (const row of catalog.split('\n').filter(line => line && !line.startsWith('#'))) {
 const [slug, names, codes] = row.split('|');
 const expected = 'op-'+slug;
 assert.ok(svg(slug).includes('d="'+shape+'"'), slug+' SIM outline');
 assert.ok(svg(slug).includes('stroke="#A9A9A9" stroke-width="6"'), slug+' SIM border');
 const uri = embedded.url('icons/5gmodem/'+expected+'.svg');
 assert.ok(uri.startsWith('data:image/svg+xml,'), slug);
 assert.equal(decodeURIComponent(uri.slice(uri.indexOf(',')+1)), svg(slug), slug+' embedded SVG');
 for (const name of names.split(',')) {
  assert.equal(icon(name), expected, name);
  assert.equal(tabBadge({operator:name}), expected, name);
 }
 for (const plmn of codes.split(' ').filter(Boolean)) {
  assert.equal(icon('-', plmn), expected, plmn);
  assert.equal(icon(plmn), expected, plmn);
 }
}
for (const [operator, operator_plmn, expected] of [
 ['T2','62160','op-t2ng'],['T2','25020','op-t2'],['Telkom','63907','op-telkomke'],
 ['Telkom','65502','op-telkomza'],['Vodafone','62002','op-telecel'],['3','23420','op-three'],
 ['3','51089','op-tri'],['O2','26207','op-o2-de'],['Turk Telekom','28603','op-turktelekom'],
 ['T-Mobile','25020','op-tbank'],['T-Mobile','25062','op-tbank'],['Т-Мобайл','310260','op-tbank'],
 ['T-Mobile LTE','310260','op-tmobile'],['T-Mobile USA','310240','op-tmobile'],
 ['Metro by T-Mobile','310260','op-metro'],['Mint Mobile','310240','op-mint'],
 ['Visible','311480','op-visible'],['Public Mobile','302220','op-publicmobile'],
 ['Boost Mobile','50501','op-boost'],['Vodafone','40401','op-vi'],['Vodafone','50503','op-vodafone'],
 ['Virgin Mobile','302610','op-virginplus'],['Unknown MVNO','310410',null],['constructor','310410',null]
]) {
 assert.equal(icon(operator, operator_plmn),expected,operator+' '+operator_plmn);
 assert.equal(tabBadge({operator, operator_plmn}),expected,operator+' tab '+operator_plmn);
}
const pathsSig = vm.runInNewContext('('+extract('modemtabs.js', 'pathsSig')+')');
const signature = operator_plmn => pathsSig([{path:'test',operator:'T-Mobile',operator_plmn}]);
assert.notEqual(signature('25020'), signature('310260'));
