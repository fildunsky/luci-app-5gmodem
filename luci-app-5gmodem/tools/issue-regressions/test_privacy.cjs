'use strict';
// Run the shared LuCI module against real CSS, storage and MutationObserver
// semantics. Only synthetic HTML is loaded in a disposable browser profile.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {spawnSync} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const root = path.resolve(__dirname, '../..');
const views = path.join(root, 'htdocs/luci-static/resources/view/modem5g');
const source = name => fs.readFileSync(path.join(views, name + '.js'), 'utf8');
const menu = path.join(root, 'root/usr/share/luci/menu.d');
const pages = fs.readdirSync(menu).flatMap(name => Object.values(JSON.parse(fs.readFileSync(path.join(menu, name)))));
const routes = pages.filter(item => item.action?.path?.startsWith('modem5g/'));
assert.ok(routes.length >= 12);
for (const page of routes)
    assert.match(source(page.action.path.split('/')[1]), /require view\.modem5g\.modemtabs /);
assert.match(source('modemtabs'), /require view\.modem5g\.privacy /);
// Exercise the actual cell renderer including the plain (no map URL) branch.
const detail = source('5gdetail');
assert.match(detail, /<span class="tginfo-freq tginfo-dist">/);
const cells = detail.slice(detail.indexOf('var CELL_ROWS ='), detail.indexOf('function setRowVisible('));
const render = new Function('document', 'mutil', 'sameRender', 'setRowVisible', 'dom', 'E', cells + '\nreturn renderCellRows;');
const values = {cid: {}, pband: {}};
const update = render({getElementById: id => values[id]}, {
    fourcellsServingCell: () => ({}), cellVal: v => v, decHexPair: v => v
}, () => false, () => {}, {
    content(node, items) {
        node.textContent = items.map(i => i.text || i).join('');
        node.mask = items[1];
    }
}, (tag, attrs, text) => ({cls:attrs.class,text}));
update({cid_dec:'1234',pband:'B3',pci:'321',earfcn:'1725'});
assert.equal(values.cid.textContent, '1234');
assert.equal(values.pband.textContent, 'B3 | 321 1725');
assert.deepEqual(values.pband.mask, {cls:'tg-private-field',text:'321'});
update({pband:'B1',psc:'321',uarfcn:'123',radio_metrics:true});
assert.equal(values.pband.textContent, 'B1 | PSC 321 | UARFCN 123');
assert.deepEqual(values.pband.mask, {cls:'tg-private-field',text:'321'});
assert.match(source('5gstats'), /tg-privacy-change/);
assert.match(source('sms'), /tginfo-reg tg-sms-inbox/);
const chrome = ['google-chrome', 'chromium', 'chromium-browser'].find(name =>
    spawnSync('which', [name]).status === 0);
if (!chrome) {
    console.log('No Chromium available, only checked shared privacy imports');
    process.exit(0);
}

async function test() {
    const doc = document, key = '5gmodem.privacy.v1';
    const get = selector => doc.querySelector(selector);
    const check = (v, msg) => { if (!v) throw Error(msg); };
    const masked = el => getComputedStyle(el).visibility === 'hidden' || getComputedStyle(el).display === 'none';
    const pause = () => new Promise(resolve => setTimeout(resolve, 0));
    const view = get('#view');
    if (!sessionStorage.testReload) localStorage.setItem(key, '1');
    window.install();
    check(doc.documentElement.classList.contains('tg-private'), 'mode must precede render');
    view.innerHTML = `
      <div class="tg-simple-toggle"></div>
      <div class="alert-message warning proton-alert-floating">Test notice</div>
      <span id="phone">0000000000</span><span id="modemip">192.0.2.1</span>
      <div class="tginfo-right"><div id="apnline" style="text-align:right;font-size:85%"><div><strong>APN: </strong><span style="font-family:monospace">internet.example.test</span> | IPv4</div></div></div>
      <span class="tg-modem-papn">APN: internet.example.test.extended</span>
      <div><span id="modemip6"><span class="tg-country-flag">⚑</span> 2001:db8:1234:5678:1234:5678:1234:5678</span></div>
      <div class="netpribar"><button class="tg-uplink netpri-btn"><span class="netpri-name">Carrier</span><span class="netpri-sub">Fibocom FG360</span>
      <span class="netpri-ip" data-tooltip="192.0.2.2"><span class="netpri-svcdot netpri-health on"></span><span class="netpri-address">192.0.2.3</span></span></button>
      <button class="tg-uplink netpri-btn"><span class="netpri-sub" id="wifi-iface">wwan0</span><span class="netpri-private-name">Private SSID</span></button>
      <button class="netpri-visibility-item"><span class="netpri-sub" id="wan-iface">eth0</span></button>
      <button class="tg-uplink netpri-btn"><span class="netpri-sub tg-private-field" id="alias">Custom</span></button></div>
      <span class="tg-personal-only">Custom label</span><span id="model">Modem</span>
      <span id="cid" title="Cell">1234</span><span id="enbid">4321</span>
      <table id="nb-table"><tr><td>serving</td><td>B1</td><td data-l="PCI">321</td></tr></table>
      <table id="ca-table"><tr><td>PCC</td><td>B3</td><td>10</td><td>321</td></tr></table>
      <div class="tg-gps-coord">0, 0</div><div class="tg-gps-mapsec">Map</div>
      <div class="tg-esim-pinfo">Profile</div><div class="tg-at-term">Response</div>
      <div class="tg-ussd-body">Reply</div><div class="tg-sms-card">Inbox</div>
      <div class="tg-sms-bub">Message</div><input value="private"><textarea>Secret</textarea>
      <div class="tg-sms"><div class="tg-sms-head"><div class="tginfo-reg tg-sms-inbox">Inbox<span class="modem-display-text">Fibocom <span class="tg-private-field">Private label</span></span></div></div>
      <div class="tg-sms-search"><input type="search" placeholder="Search"></div></div>
      <div class="tg-modem-pfoot"><div class="pf"><div id="short-id" title="IMEI 123456789012345">IMEI ••••2345</div><div id="usb-port">USB ccci</div></div></div>
      <div class="tg-stats"><input type="text" id="st-path" class="tg-stats-path" placeholder="/etc/5gmodem/stats"></div>
      <div class="netpri-st"><span class="netpri-ip">192.0.2.4</span></div>
      <span class="tg-hist-tip">PCI 123</span><div class="modemtab-ghost"><span>Alias</span></div>
      <span class="web-private">Host name</span><span id="operator">Carrier</span><span id="rsrp">-95</span>`;
    // These checks run in the render task, before the observer even runs.
    const fields = ['#apnline','.tg-modem-papn','#phone','#modemip','#modemip6','.netpri-private-name','#alias','.netpri-address','.tg-personal-only',
        '#cid','#enbid','#nb-table td:nth-child(3)','#ca-table td:nth-child(4)',
        '.tg-gps-coord','.tg-gps-mapsec','.tg-esim-pinfo','.tg-at-term','.tg-ussd-body',
        '.tg-sms-card','.tg-sms-bub','.modemtab-ghost span','.web-private','.tg-hist-tip','.netpri-st .netpri-ip','input','textarea'];
    for (const selector of fields) check(masked(get(selector)), selector);
    for (const selector of ['.netpri-health','.netpri-sub','#wifi-iface','#wan-iface','#operator','#rsrp','#nb-table td:nth-child(2)','#model'])
        check(!masked(get(selector)), selector);
    const search = get('.tg-sms-search input');
    check(getComputedStyle(get('.proton-alert-floating')).visibility === 'hidden' &&
      getComputedStyle(get('.proton-alert-floating'), '::after').display === 'none', 'no floating privacy bar');
    check(!masked(get('.tg-sms-inbox')) && masked(get('.tg-sms-inbox .tg-private-field')) && !masked(get('.modem-display-text')), 'inbox label');
    check(!masked(search) && search.matches(':placeholder-shown'), 'empty search');
    check(getComputedStyle(search.parentElement,'::after').content === 'none', 'no empty mask');
    search.value = 'private query';
    check(!masked(search) && getComputedStyle(search).color === 'rgba(0, 0, 0, 0)', 'query hidden');
    check(getComputedStyle(search.parentElement,'::after').animationName === 'none', 'static search bar');
    const sizes = () => JSON.stringify(['.tg-uplink','.netpri-ip','#apnline','.tg-modem-papn','#modemip6','#phone','#cid','.tg-personal-only','#ca-table','.tg-sms-bub'].map(sel => {
        const rect = get(sel).getBoundingClientRect();
        return [rect.width,rect.height];
    }));
    for (const selector of ['#phone','.netpri-address','#cid','.tg-personal-only','.tg-sms-bub']) {
        const bar = getComputedStyle(get(selector),'::after');
        check(bar.content === '""' && bar.position === 'absolute' && bar.visibility === 'visible'
            && bar.animationName === 'none' && parseFloat(bar.height) > 0 && parseFloat(bar.width) > 0, 'bar ' + selector);
    }
    await pause();
    const covers = selector => {
        const node = get(selector), style = getComputedStyle(node, '::after');
        const end = parseFloat(style.left) + parseFloat(style.width);
        check(style.visibility === 'visible' && Math.abs(end - node.getBoundingClientRect().width) < 1, 'short bar ' + selector);
    };
    covers('.tg-modem-papn');
    covers('#modemip6');
    check(!masked(get('.tg-country-flag')) && parseFloat(getComputedStyle(get('#modemip6'),'::after').left) > 0, 'flag in address');
    for (const width of [160, 460]) {
        get('.tginfo-right').style.width = width + 'px';
        covers('#apnline');
    }
    for (const width of [92, 190]) {
        get('.tg-uplink').style.width = width + 'px';
        const dot = get('.netpri-health').getBoundingClientRect();
        const address = get('.netpri-address');
        check(!masked(get('.netpri-health')) && dot.width > 0, 'health dot');
        check(getComputedStyle(address,'::after').left === '0px' &&
            address.getBoundingClientRect().left > dot.right, 'address bar overlaps health dot');
        check(getComputedStyle(get('.netpri-ip'),'::after').content === 'none', 'no row mask');
    }
    for (const selector of ['#short-id','#usb-port','#st-path'])
        check(!masked(get(selector)) && !masked(get(selector).parentElement), 'profile and stats ' + selector);
    check(!get('#short-id').title, 'full IMEI tooltip suppressed');
    get('#st-path').focus();
    check(doc.activeElement === get('#st-path'), 'stats field interactive');
    const eye = get('#tabmenu > .tg-privacy');
    check(!get('.tg-simple-toggle .tg-privacy') && !get('.tg-privacy-row'), 'no extra row');
    check(eye.getBoundingClientRect().left >= get('#tabmenu ul').getBoundingClientRect().right, 'eye to the right');
    check(eye && eye.getAttribute('aria-pressed') === 'true','eye');
    check(!get('#cid').title && !get('.netpri-ip').hasAttribute('data-tooltip'), 'tooltip');
    get('#cid').textContent = '2345';
    get('#cid').title = 'New';
    view.insertAdjacentHTML('beforeend','<small>Address 192.0.2.5</small>');
    doc.body.insertAdjacentHTML('beforeend','<div id="modal_overlay"><div class="modal"><p>Private</p></div></div>');
    await pause();
    check(masked(get('#cid')) && masked(get('small')) && !get('#cid').title, 'poll');
    check(masked(get('.modal p')) && get('.tg-privacy-close'), 'dialog');
    check(!masked(get('.tg-privacy-close')), 'modal close');
    get('#modal_overlay').innerHTML = '<div class="modal tg-sim-dialog"><div class="tg-private-field">SIM</div><button>Close</button></div>';
    await pause();
    check(masked(get('.modal .tg-private-field')) && !masked(get('.modal button')) && !get('.tg-privacy-close'), 'SIM close');
    get('#modal_overlay').remove();
    const before = sizes();
    eye.click();
    check(search.value === 'private query' && getComputedStyle(search).color !== 'rgba(0, 0, 0, 0)', 'query restored');
    check(before === sizes(), 'size changed on reveal ' + before + sizes());
    check(localStorage.getItem(key) === '0' && get('#cid').title === 'New', 'restore');
    check(get('input').value === 'private' && get('#cid').textContent === '2345', 'unchanged');
    for (const selector of fields) check(!masked(get(selector)), 'off ' + selector);
    eye.click();
    check(before === sizes(), 'size changed on hide');
    if (!sessionStorage.testReload) {
        sessionStorage.testReload = '1';
        location.reload();
        return;
    }
    view.innerHTML = '<div class="tg-ussd-body">Other view</div>';
    check(masked(view.firstChild), 'switch');
    await pause();
    check(get('#tabmenu > .tg-privacy') === eye, 'stable placement');
    const tabs = get('#tabmenu');
    tabs.appendChild(get('#tabmenu ul'));
    await pause();
    check(tabs.lastElementChild === eye && eye.getBoundingClientRect().left >= get('#tabmenu ul').getBoundingClientRect().right, 'late LuCI menu');
    const list = tabs.querySelector('ul');
    tabs.replaceWith(list);
    await pause();
    list.insertAdjacentHTML('beforeend', '<li>SMS</li>');
    await pause();
    check(list.lastElementChild.contains(eye), 'late tab in bare list');
    list.remove();
    doc.body.insertAdjacentHTML('afterbegin','<div id="top"><div class="web-bar"><nav id="sections"></nav><button id="menu-style"></button></div></div>');
    await pause();
    check(get('#sections + .tg-privacy') === eye, 'Linux Web toolbar');
    await window.testMap(check, pause, eye);
    localStorage.setItem(key,'0');
    window.dispatchEvent(new StorageEvent('storage',{key}));
    check(!masked(view.firstChild),'synchronize');
    window.dispatchEvent(new PageTransitionEvent('pagehide'));
    localStorage.setItem(key,'1');
    check(getComputedStyle(doc.body).opacity === '0','cached page covered');
    window.dispatchEvent(new PageTransitionEvent('pageshow'));
    check(masked(view.firstChild) && getComputedStyle(doc.body).opacity === '1','restore cache');
    Object.defineProperty(window, 'localStorage', { get() { throw Error('unavailable'); } });
    get('.tg-privacy').click();
    check(!masked(view.firstChild), 'temporary reveal');
    window.dispatchEvent(new PageTransitionEvent('pageshow'));
    check(masked(view.firstChild), 'storage unavailable');
    doc.title = 'PASS';
}

const temp = fs.mkdtempSync(path.join(os.tmpdir(), '5gm-private-'));
try {
    const fixture = path.join(temp, 'test.html');
    const css = ['modem.css','page-sms.css'].map(name => fs.readFileSync(path.join(views,name),'utf8')).join('\n').replace(/url\([^)]*\)/g,'none');
    const gps = source('gps');
    const logic = gps.slice(gps.indexOf('function openDemo()'), gps.indexOf('function openMap()'));
    const demo = gps.match(/var demoPoint = \[.*?\];/)[0];
    fs.copyFileSync(path.resolve(views, '../../5gmodem/leaflet.js'),path.join(temp,'leaflet.js'));
    fs.writeFileSync(fixture, `<!doctype html><title>unstarted</title><style>${css}</style><main id="maincontent"><div id="tabmenu"><ul class="cbi-tabmenu"><li>GPS</li></ul></div><div id="view"></div></main>
<script src="leaflet.js"></script><script>
window.testMap=async(check,pause,eye)=>{
    const node=tag=>document.createElement(tag);
    const st={last:{lat:1,lon:2,fix:3},mapWanted:false,track:[[1,2]]};
    const mp={demoLoad:node('button'),demo:node('div'),demoMsg:node('div'),demoBox:node('div'),open:node('div'),links:{osm:node('a')}};
    mp.demoBox.className='tg-map-demo';
    mp.demoBox.append(mp.demo);
    const real=node('div');
    real.className='tg-map-live';
    document.body.append(real,mp.demoBox);
    const workbench={mapLinks:(lat,lon)=>({osm:'#point='+lat+','+lon})};
    let loads=0;
    const loadLeaflet=()=>{ loads++; return Promise.resolve(window.L); };
    const externalLayers=null, OSM_ATT='', OSM_TILES='data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs=';
    ${demo}
    ${logic}
    window.addEventListener('tg-privacy-change',privacyChanged);
    privacyChanged();
    check(!loads && getComputedStyle(real).display==='none','manual map stays offline');
    check(mp.links.osm.hash==='#point='+demoPoint.join(','),'demo links');
    mp.demoLoad.click();
    await pause();
    const center=st.demoMap.getCenter();
    check(Math.abs(center.lat-demoPoint[0])<0.001 && Math.abs(center.lng-demoPoint[1])<0.001,'demo center');
    check(Object.values(st.demoMap._layers).some(layer=>layer.getLatLng && layer.getLatLng().equals(demoPoint)), 'demo marker');
    eye.click();
    check(mp.links.osm.hash==='#point=1,2' && getComputedStyle(mp.demoBox).display==='none','restore real map');
    eye.click();
    check(getComputedStyle(real).display==='none' && mp.links.osm.hash==='#point='+demoPoint.join(','),'immediate switch');
    window.removeEventListener('tg-privacy-change',privacyChanged);
    if(st.demoResize) st.demoResize.disconnect();
    st.demoMap.remove(); real.remove();mp.demoBox.remove();
};
window.install=()=>{const baseclass={extend:x=>x}, _=x=>x,ui={};${source('privacy')}};
(${test.toString()})().catch(err=>document.title='FAIL '+err.message);</script>`);
    const result = spawnSync(chrome, ['--headless','--disable-gpu','--disable-background-networking',
        '--no-first-run','--no-default-browser-check','--user-data-dir='+temp,'--virtual-time-budget=2000',
        '--dump-dom',pathToFileURL(fixture).href], {encoding:'utf8',timeout:20000});
    assert.equal(result.status, 0, (result.stderr || String(result.error)).slice(-500));
    assert.equal(result.stdout.match(/<title>(.*?)<\/title>/)?.[1], 'PASS');
} finally { fs.rmSync(temp,{recursive:true,force:true}); }
