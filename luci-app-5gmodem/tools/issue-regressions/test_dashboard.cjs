// Load the production renderer on a synthetic Network page. No modem or RPC.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const views = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const src = file => fs.readFileSync(path.join(views, file), 'utf8');
const board = src('dashboard.js');
assert.deepEqual(board.match(/fs\.exec.*$/gm).sort(), [
    "fs.exec(settingsBin, ['widgets'].concat(args || [])).then(function(r) {",
    "fs.exec(settingsBin, args).then(function(r) {",
    "fs.exec_direct('/usr/share/5gmodem/stats.sh', ['traffic']).then(function(out) {"
]);
assert.match(board, /settingsBin = '\/usr\/share\/5gmodem\/setopt\.sh'/);
assert.doesNotMatch(board, /\b(localStorage\.setItem|poll\.add|setInterval|fetch\(|rpc\.|innerHTML)/);
assert.match(src('5gsettings.js'), /view\/modem5g\/dashboard\.js/);
assert.match(src('modemtabs.js'), /page-design\.css/);
// Also run the geometry checks on builders without a browser.
const graphTrace = new Function(board.slice(board.indexOf('function graphTrace('),
    board.indexOf('function graph(mini)')) + '\nreturn graphTrace;')();
const rates = [0,0,500,0,0], times = [0,40,41,42,100];
assert.equal(graphTrace([], [], true, false), '');
assert.equal(graphTrace([12], [0], true, false), '');
const burst = graphTrace(rates, times, true, true);
assert.match(burst, /^M0\.00,24\.00.*Q41\.00,4\.00.*L100\.00,24\.00$/);
assert.equal((burst.match(/Q/g)||[]).length, 2);
assert.equal((graphTrace(rates, times, false, false).match(/Q/g)||[]).length, 4);
assert.doesNotMatch(graphTrace([0,0,0], null, true, true), /NaN|Infinity/);
assert.deepEqual(rates, [0,0,500,0,0]);
assert.deepEqual(times, [0,40,41,42,100]);
const denseReadings=Array.from({length:200}, (_,i)=> -90+i%5);
const groups=size=>(graphTrace(denseReadings,null,size,false).match(/Q/g)||[]).length;
assert.ok(groups(0.5)<groups(1) && groups(1)<groups(2) && groups(2)<groups(4));
const { antennaCache }=new Function('baseclass', src('networkcard.js'))({extend:o=>o});
const rxSample={modem:'Fixture',path:'1-1',backend:'fg360',simslot:1,registration:1,
    pci:0,earfcn:3000,pband:'B7',s1band:'B7',s1pci:4,s1earfcn:3100,conn_time_sec:100};
const full={...rxSample,antports:'1:-85:-8:-67 2:-94:',s1antports:'1:-100:',
    iccid:'synthetic-sim-a',cid_dec:'12345',pband:'B7 @ 20 MHz',rxdiv:'2rx'};
const receive=antennaCache();
const fresh=receive(full);
const empty=receive({...rxSample,antports:'- 1::: bogus'});
assert.deepEqual(empty[0],{...fresh[0],cached:true});
receive({error:'busy'});
const repeated=receive(rxSample);
assert.deepEqual(repeated[0],{...fresh[0],cached:true});
assert.deepEqual(repeated[1],{...fresh[1],cached:true});
assert.equal(rxSample.antports,undefined, 'no invented live measurement');
assert.equal(repeated[2],undefined);
for (const change of [{modem:'Other'},{path:'2-1'},{iccid:'synthetic-sim-b'},{simslot:2},
    {cid_dec:'12346'},{pci:5},{earfcn:3400},{pband:'B3'},{mode:'NR5G SA'},{antenna_mode:'switching'},
    {sim_state:'absent'},{registration:2},{age:30},{error:'no_modem'},{gps_radio_limit:'1'},{conn_time_sec:1}]) {
    const read=antennaCache();
    read(full);read(rxSample);
    const next=read({...rxSample,...change});
    assert.ok(!next[0] && !next[1], 'discard cached chains '+JSON.stringify(change));
    assert.ok(!read(rxSample)[0], 'do not resurrect old data after a reset');
}
for (const change of [{s1band:'B3'},{s1state:'deactivated'},{s1pci:0},{s1earfcn:3000}]) {
    const read=antennaCache();
    read(full);
    const next=read({...rxSample,...change});
    assert.ok(next[0].cached && !next[1], 'SCC changes do not clear PCC');
}
const renewed=receive({...rxSample,antports:'2:-92:'});
assert.equal(renewed[0].ports,'2:-92:');
assert.ok(!renewed[0].cached && renewed[1].cached);
const chrome = ['google-chrome', 'chromium', 'chromium-browser'].find(n => spawnSync('which',[n]).status === 0);
if (!chrome) { console.log('Static dashboard checks passed, Chromium unavailable'); process.exit(0); }

async function test(expectedRadius) {
    const get = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)];
    const check = (v, label) => { if (!v) throw new Error(label); };
    const visible = s => get(s).getClientRects().length > 0;
    const openTools=widget=>{
        const trigger=widget.querySelector('.tg-db-handle');
        if(trigger.getAttribute('aria-expanded')!=='true')trigger.click();
        const tools=get('.tg-db-tools');
        check(tools && all('.tg-db-tools').length===1 && trigger.getAttribute('aria-expanded')==='true','one active widget editor');
        const rect=tools.getBoundingClientRect();
        check(rect.width && rect.left>=0 && rect.right<=innerWidth+1 && rect.top>=0 && rect.bottom<=innerHeight+1 &&
            tools.scrollWidth<=tools.clientWidth+1,'editor fits '+widget.dataset.widget);
        return tools;
    };
    const action = label => {
        const btn = all('.tg-db-switch button,.tg-board button').find(b => b.textContent === label);
        check(btn && !btn.disabled, 'missing ' + label);
        btn.click();
    };
    const host = get('.tg-arr-host');
    const sample = {modem:'Fixture',path:'1-1',age:1,mode:'LTE-A | B7 + B7 + B3',pband:'B7 @ 20 MHz',
        s1band:'B7 @ 10 MHz',s1rsrp:-99,s1antports:'1:-104:',s2band:'B3 @ 15 MHz',s2rsrp:-102,s3band:'B3',s3state:'deactivated',
        pci:12,earfcn:3000,rsrp:-89,rsrq:-12,sinr:14,rssi:-72,antports:'1:-80: 2:-84:',mtemp:'41 °C'};
    const tick = changes => dashboard.tick({...sample,...changes});
    const controlBlock=(key,name,content)=>E('div',{class:'cbi-section tginfo tg-arr-sec','data-blk':key},[
        E('h3',{},name),E('div',{class:'tg-collapse open'},E('div',{class:'tg-collapse-inner'},content))
    ]);
    const ttlGroup=n=>E('span',{style:'display:inline-flex;align-items:center;gap:.35em'},[
        E('span',{},n===4?'TTL IPv4 (вход / выход)':'Hop Limit IPv6 (вход / выход)'),
        E('input',{id:'ttl'+n+'in',value:'64',style:'width:3.5em'}),' / ',
        E('input',{id:'ttl'+n+'out',value:'64',style:'width:3.5em'})
    ]);
    const ttl=controlBlock('ttl','Фиксация TTL',E('div',{style:'display:flex;flex-wrap:wrap;gap:.35em .9em'},[
        ttlGroup(4),ttlGroup(6),E('button',{class:'btn cbi-button'},'Применить')
    ]));
    const reboot=controlBlock('reboot','Перезагрузка модема',E('table',{class:'table'},E('tr',{class:'tr',id:'rebootn'},[
        E('td',{class:'td left tg-rb-pad',width:'33%'}),
        E('td',{class:'td left tginfo-modesw'},['Перезапуск радио','Полная перезагрузка','Перезапуск питания'].map(t=>
            E('button',{class:'btn cbi-button cbi-button-remove'},t)))
    ])));
    reboot.id='modem-reboot-block';
    host.append(ttl,reboot,get('[data-blk=cell]'));
    const info=get('#modem-info-block');
    info.replaceChildren(networkcard.summary(E,{
        sim:E('span',{id:'simv'},E('span',{id:'simicon'},'SIM')),
        status:[E('div',{id:'sim'},'Online'),E('div',{id:'operator'},'Fixture Wireless'),
            E('div',{id:'phone',class:'tginfo-phone'},'+000000000000'),E('div',{id:'location',style:'display:none'},'Test')],
        connection:[networkcard.radioBlock(E,E('span',{id:'mode',class:'tginfo-tech'})),...['','6'].map(v=>E('div',{id:'modemip'+v+'n',class:'tginfo-ip'},[
            E('span',{class:'tginfo-iplabel'},'IPv'+(v||'4')+':'),E('span',{id:'modemip'+v,class:'has-ext'},[
                E('span',{class:'tginfo-locip'},v?'2001:db8:0:1:2345:6789:abcd:ef12':'192.0.2.1'),
                E('span',{class:'tginfo-extsep'},'|'),
                E('span',{class:'tginfo-extip'},E('span',{},[E('span',{class:'tg-country-flag'},'⚑'),
                    v?'2001:db8:abcd:ef01:2345:6789:abcd:ef12':'198.51.100.1']))
            ])
        ])),E('div',{id:'connst',class:'tginfo-conn'})],
        actions:E('div',{class:'tginfo-right'},[
            E('div',{class:'tginfo-simslot-row'},[
                E('a',{id:'smsenv',class:'tg-smsenv',href:'#inbox',style:'display:none'},E('span',{},'✉')),
                E('div',{id:'simslotn',class:'tginfo-simslot'},
                    ['SIM 1','SIM 2','eSIM'].map(t=>E('button',{class:'cbi-button'},t)))
            ]),
            E('div',{class:'tginfo-envrow'},E('div',{id:'tempn',class:'tginfo-temp'},'41 °C')),
            E('div',{id:'apnline'},'APN: example.invalid')
        ])
    }));
    networkcard.paintSignal(E, get('#signal'), 100);
    const line=networkcard.carrierLine(_,mutil.formatModeDisplay(sample.mode,sample),['n78']);
    get('#mode').innerHTML=line+' <span class="tginfo-freq tginfo-dist">~700 m</span> <span class="tginfo-ca">3CA</span>';
    networkcard.paintConnection(E,get('#connst'),98230,'105.8 MiB','3.7 GiB',false,_);
    // LuCI E() appends tr directly to table. Plain HTML inserts a tbody.
    if (get('#brand')) {
        const tbody = get('[data-blk=freq] table tbody');
        tbody.replaceWith(...tbody.children);
    }
    const legacy = E('div',{id:'antports-block'},'Receive chains');
    host.querySelector('[data-blk=cell]').appendChild(legacy);
    const ca = E('div',{id:'ca-comp'},[
        E('table',{id:'ca-table',class:'table ca-has-action'},E('tr',{class:'tr ca-row','data-cc':'SCC1'},
            ['SCC1','B7','10','40','3100','-99','-12','-72','9','2','64QAM','active','Lock'].map((v,i)=>
                E('td',{class:'td'+(i===12?' ca-action':'')},v)))),
        E('p',{id:'ca-neighbor-note',hidden:''},'Inferred')
    ]);
    const nb = E('div',{id:'nb-comp',style:'display:none'},[
        E('h4',{},'Neighbour cells'),E('table',{id:'nb-table',class:'table'},E('tr',{class:'tr table-titles nb-head'},
            ['Cell','Band','PCI','EARFCN','RSRP','RSRQ','RSSI','Lock'].map(v=>E('th',{class:'th'},v))))
    ]);
    ca.tgPaintLock = paintCaLock;
    legacy.before(ca, nb);
    const layoutHost={pro:'0:auto',simple:'0:auto'};
    fs.exec=async (cmd,[verb,mode,rev,code])=>{
        check(verb==='widgets' && cmd.endsWith('/setopt.sh'),'host preferences only');
        if(mode)layoutHost[mode]=(+rev+1)+':'+code;
        return {code:0,stdout:JSON.stringify(layoutHost)};
    };
    const pause=()=>new Promise(resolve=>setTimeout(resolve,1));
    const hostRows=()=>layoutHost.pro.split(':')[1].split(',').map(s=>s.split('=')).filter(p=>+p[1]).map(([k,n])=>[k,+n/4]);
    mobileview.prepare(host,()=>false);
    await pause();
    tick();
    check(visible('.tg-board') && document.documentElement.classList.contains('tg-modern'), 'default style');
    const checkDividers=()=>{
        // LuCI themes add rules on different edges of headings and rows.
        const skin=E('style',{},'.fixture-skin :is(h3,.cbi-value,td,th){border-bottom:1px solid}'+
            '.fixture-skin :is(.tr,.td,.th,.cbi-page-actions,li){border-top:1px solid}'+
            '.fixture-skin.modal > h4:first-child{border-bottom:1px solid}');
        const heading=E('h3',{},'Settings'), field=E('div',{class:'cbi-value'},'Option');
        const preview=E('div',{class:'cbi-value','data-name':'widget_sample'},'Preview');
        const row=E('tr',{class:'tr'},[E('th',{class:'th'},'Band'),E('td',{class:'td'},'B3')]);
        const section=E('div',{class:'cbi-section tg-set-sec fixture-skin','data-tgset':'look'},[
            heading,E('div',{class:'cbi-section-node'},[field,preview]),E('table',{class:'table'},row)
        ]);
        const actions=E('div',{class:'cbi-page-actions'});
        const option=E('li',{},'Apply');
        section.append(actions,E('div',{class:'cbi-dropdown',open:''},E('ul',{class:'dropdown'},option)));
        const panel=E('div',{class:'tg-set'},section);
        const title=E('h4',{},'Details');
        const modal=E('div',{class:'modal fixture-skin'},title);
        document.head.append(skin);
        document.body.append(panel,modal);
        check(getComputedStyle(heading).borderBottomWidth==='1px','theme outside modem view stays intact');
        get('#view').append(panel);
        for(const node of [heading,field,row,...row.children,actions,option,title]){
            const style=getComputedStyle(node);
            check(style.borderTopWidth==='0px' && style.borderBottomWidth==='0px','no section rule '+node.className);
        }
        check(getComputedStyle(preview).borderTopWidth==='1px' && getComputedStyle(preview).borderBottomWidth==='1px',
            'keep widget preview frame');
        panel.remove();modal.remove();skin.remove();
    };
    checkDividers();
    check(all('.tg-db-head .tg-db-switch svg').length===1 && visible('.tg-db-head'), 'customize icon');
    const radius = selector => getComputedStyle(get(selector)).borderTopLeftRadius;
    const web = !!get('#brand');
    const ink = selector => getComputedStyle(get(selector)).color;
    const checkSignalInk = () => check(ink('#signal medium')===ink('#modem-info-block'),
        'signal percentage uses the card text colour');
    checkSignalInk();
    const highSignal = ink('#signal .tg-sig');
    networkcard.paintSignal(E, get('#signal'), 5);
    checkSignalInk();
    check(ink('#signal .tg-sig')!==highSignal, 'signal bars still follow reception quality');
    networkcard.paintSignal(E, get('#signal'), 100);
    for (const selector of ['.tg-db-card', '.netpri-btn', '#modem-info-block']) {
        check(radius(selector) === expectedRadius, selector+' radius '+radius(selector)+' expected '+expectedRadius);
    }
    check(!get('.ifacebox'), 'native probe removed');
    if (web) {
        check(radius('.web-bar')===expectedRadius && radius('.web-settings section')===expectedRadius, 'Web header and settings');
        check(radius('.tg-design')==='11px' && radius('.tg-design button')==='7px', 'Web segmented control');
        check(radius('.tg-db-switch button')==='8px' && radius('.tg-at input')==='8px' && radius('.web-settings input')==='8px', 'Web controls');
        check(radius('#bands-lte button')==='10px' && radius('#mode .tginfo-band')==='6px', 'Web band tiles and badges');
        const icon=get('#brand img'), style=getComputedStyle(icon);
        check(icon.clientWidth===32 && icon.clientHeight===32 && style.visibility==='visible', 'Web header icon size');
        if (document.documentElement.dataset.darkmode==='true') {
            check(style.outlineStyle==='solid' && style.outlineWidth==='1px' && style.outlineOffset==='-2px' &&
                style.outlineColor!==getComputedStyle(get('.web-bar')).backgroundColor, 'visible dark icon outline');
        } else check(style.outlineStyle==='none', 'no outline in light mode');
    } else {
        check(radius('.tg-design')===expectedRadius, 'native layout switch');
        check(radius('.tg-db-switch button') === '4px' && radius('.tg-at input') === '3px', 'button and field follow separate controls');
        document.documentElement.style.setProperty('--proton-radius', '0px');
        document.documentElement.style.setProperty('--proton-radius-sm', '0px');
        check(radius('.tg-db-card') === '0px' && radius('.tg-at input') === '0px', 'square theme override');
        document.documentElement.style.setProperty('--proton-radius', '9px');
        document.documentElement.style.setProperty('--proton-radius-sm', '2px');
        check(radius('.tg-db-card') === '9px' && radius('.tg-db-switch button') === '2px', 'live theme radii');
    }
    check(!get('.tg-db-more') && visible('#phone'), 'one permanent modem summary');
    for (const id of ['#tg-design-css', '#tg-modem-css']) {
        check(get(id).href.endsWith('?v=test42-'+modemtabs.API), 'style follows LuCI and package versions '+id);
    }
    const rect=s=>get(s).getBoundingClientRect();
    const mobile=matchMedia('(max-width: 700px)').matches;
    const inbox = get('#smsenv');
    const checkInboxHover = layout => {
        const before = rect('#smsenv');
        inbox.setAttribute('data-hover','');
        const after = rect('#smsenv');
        check(getComputedStyle(inbox).transform==='none' && before.top===after.top && before.left===after.left,
            'unread SMS link stays put on hover '+layout);
        inbox.removeAttribute('data-hover');
    };
    const checkInbox = width => {
        paintSmsEnvelope('2\n');
        check(inbox===get('.tg-db-provider #smsenv') && visible('#smsenv') && inbox.dataset.unread==='2', 'live unread link '+width);
        check(rect('#smsenv').left>=rect('#operator').right &&
            rect('#smsenv').top<rect('#operator').bottom && rect('#smsenv').bottom>rect('#operator').top,
            'inbox next to operator '+width);
        check(rect('#smsenv').right<=rect('.tg-db-provider').right+1, 'inbox stays in operator column '+width);
    };
    checkInbox(340);
    checkInboxHover('modern');
    paintSmsEnvelope('128');
    check(inbox.dataset.unread==='99+' && inbox.getAttribute('aria-label').includes('128'), 'large unread count with accessible total');
    for (const bad of [0,null,'failure 2','-2','']) {
        paintSmsEnvelope(bad);
        check(!visible('#smsenv') && !inbox.hasAttribute('data-unread'), 'no unread badge on empty or invalid reply');
    }
    // Bootstrap supplies no card insets and uses negative margins on the tab bar.
    const forms = document.createElement('div');
    forms.innerHTML = `
      <div class="tg-modem">
        <div class="cbi-section tg5g" id="profiles"><h3 class="tg-modem-coll open">Profiles</h3><div>Profile</div></div>
        <div class="tg-modem-form"><div class="cbi-map"><section class="cbi-section" id="connection">
          <h3>Connection</h3><ul class="cbi-tabmenu"><li class="cbi-tab"><a>Ports and interface</a></li>
          <li><a>APN</a></li><li><a>Network</a></li><li><a>For experts</a></li></ul>
          <div class="cbi-section-node">Ports</div><div class="tg-modem-formact"><button>Apply</button></div>
        </section></div></div>
        <div class="tg-modem-pair"><div id="antenna-slot"></div></div>
        <div class="cbi-section tg5g" id="diagnostics"><h3 class="tg-modem-coll">Diagnostics</h3></div>
      </div>
      <div class="tg-set"><div class="cbi-map"><div class="cbi-section tg-pg-head tg-set-head" id="upd-card">
        <div class="tginfo-general">Updates</div>
        <div id="upd-notes" class="tg-set-notes" style="display:none"></div>
        <div class="tg-set-foot">Download through</div>
      </div></div><ul class="cbi-tabmenu tg-set-tabs"><li><a>Internet connection monitoring</a></li></ul>
        <div class="tg-modem-form tg-set-form"><div class="cbi-map"><section class="cbi-section tg-set-sec">
          <div class="cbi-section-descr">General</div><div class="cbi-value" data-widget="CBI.ContainerValue">
            <section class="cbi-section" id="nested">Embedded options</section>
          </div></section></div></div>
      </div>`;
    get('#view').append(forms);
    {
        const status = '#upd-card .tginfo-general', foot = '#upd-card .tg-set-foot', notes = get('#upd-notes');
        const top = rect(foot).top;
        check(top === rect(status).bottom, 'no gap before the update check');
        renderNotes(btoa('- Update details\n- ' + 'long'.repeat(60)), '1.2.3');
        const bounds = rect('#upd-notes'), panel = getComputedStyle(get(status)), middle = getComputedStyle(notes);
        check(bounds.top === top && bounds.bottom === rect(foot).top, 'release notes join status and controls');
        check(bounds.left === rect(status).left && bounds.right === rect(status).right &&
            ['borderLeft','borderRight','paddingLeft','paddingRight','backgroundColor'].every(k => middle[k] === panel[k]),
            'continuous update card frame and insets');
        check(notes.scrollWidth <= notes.clientWidth && notes.querySelectorAll('.upd-notes > div').length === 2, 'release notes wrap inside card');
        renderNotes('');
        check(!notes.offsetHeight && rect(foot).top === top, 'empty notes restore the original card height');
    }
    const gap = mobile ? 10 : 14;
    for (const selector of ['#profiles','#connection','#diagnostics','.tg-set-sec']) {
        const card = get(selector), style = getComputedStyle(card);
        check(style.paddingLeft===(mobile?'12px':'19px') && style.paddingBottom===(mobile?'12px':'17px'), 'card inset '+selector);
        check(card.scrollWidth<=card.clientWidth+1, 'card fits '+selector);
    }
    check(rect('#connection').top-rect('#profiles').bottom===gap,'space between modem cards');
    check(rect('#diagnostics').top-rect('#connection').bottom===gap,'empty antenna row adds no gap');
    check(rect('#profiles div').top-rect('#profiles h3').bottom>=gap-1, 'expanded title spacing');
    check(getComputedStyle(get('#diagnostics h3')).marginBottom==='0px', 'collapsed title spacing');
    check(rect('#connection ul').left===rect('#connection h3').left && rect('#connection ul').top-rect('#connection h3').bottom>=gap-1, 'modem tabs aligned');
    check(getComputedStyle(get('#nested')).padding==='0px' && getComputedStyle(get('#nested')).borderLeftWidth==='0px', 'no double frame');
    if (mobile) check(rect('.tg-set-sec').top-rect('.tg-set-tabs').bottom>=gap-1, 'settings tabs spacing');
    for (const link of forms.querySelectorAll('.cbi-tabmenu a')) {
        check(link.clientHeight >= 34 && link.scrollHeight <= link.clientHeight + 1, 'no clipped tab '+link.textContent);
        check(link.scrollWidth <= link.clientWidth + 1, 'tab text fits '+link.textContent);
    }
    if (mobile) check(rect('#connection li').width > rect('#connection ul').width * .44, 'full tab column');
    forms.insertAdjacentHTML('beforeend', [
        '<div class="tg-sms" data-screen="list" data-view="dlg">',
        '<div class="tg-sms-summary">' + '<div class="tg-sms-kpi"><span>Inbox</span><strong>14</strong></div>'.repeat(4) + '</div>',
        '<button class="tg-sms-newbtn"></button><button class="tg-sms-fab"></button>',
        '<div class="cbi-section tg-sms-pane tg-sms-newsec"><div class="tg-sms-to">To</div>',
        '<div class="tg-sms-body"><div class="tg-sms-alert">Hint</div></div>',
        '<div class="tg-sms-comp"><textarea></textarea></div></div></div>',
        '<div class="tg-stats"><div class="cbi-section tg-pg-head tg-stats-head">',
        '<h3 class="tg-pg-title"><span>Статистика</span></h3>',
        '<div class="tginfo-general"><div class="tginfo-status">Network</div></div></div>',
        '<div class="tg-stats-tiles">' + '<div class="tg-hist-card">Signal</div>'.repeat(4) + '</div></div>'
    ].join(''));
    const smsHead = smsHeading();
    get('.tg-sms').prepend(smsHead);
    const compose = get('.tg-sms-compose');
    compose.setAttribute('data-hover','');
    check(visible('.tg-sms-compose') && !visible('.tg-sms-fab') && !visible('.tg-sms-newbtn'), 'one compose action');
    check(getComputedStyle(compose).transform==='none' && rect('.tg-sms-compose').height>=36, 'steady compose button');
    const actions = get('.tg-sms-actions');
    const storage = actions.querySelector('.tg-sms-seg:not(.tg-sms-viewseg)');
    const smsLine = [...actions.querySelectorAll('.tg-sms-viewseg button,.cbi-button')];
    check(smsLine.length===5 && !visible('.tg-sms-headm'), 'one set of SMS actions');
    for (const size of [252,288,340,359,360,390,490,540,541,700,780,1100]) {
        smsHead.style.width = size+'px';
        for (const showStorage of [false,true]) {
            storage.style.display = showStorage?'':'none';
            const bounds = smsHead.getBoundingClientRect();
            const boxes = smsLine.map(node => node.getBoundingClientRect());
            const middle = box => box.y + box.height/2;
            check(boxes.every((box,k) => box.width>0 && box.left>=bounds.left-1 && box.right<=bounds.right+1 &&
                (!k || box.left>=boxes[k-1].right-1) && Math.abs(middle(box)-middle(boxes[0]))<2),
                'SMS controls aligned '+size+' '+showStorage+' '+JSON.stringify(boxes.map(b=>[b.x,b.y,b.width,b.height])));
            check(smsHead.scrollWidth<=smsHead.clientWidth+1, 'SMS header fits '+size);
            check(visible('.tg-sms-compose .lbl')===(bounds.width>=360), 'compact compose label '+size);
            if (size===1100) check(Math.abs(middle(rect('.tg-sms-title'))-middle(boxes[0]))<2, 'one desktop SMS header row');
        }
    }
    smsHead.style.width='';
    check(compose.getAttribute('aria-label')==='Новое SMS', 'accessible compact composer');
    if (!web) {
        const root = document.documentElement;
        const palette = document.createElement('div');
        palette.innerHTML = '<div class="modembar"><div class="modemtabs-bar"><button class="modemtab active">Modem</button></div></div>' +
            '<div class="tg-sms"><div class="tg-sms-bub out">Text</div>' +
            '<div class="tg-sms-item sel"><span class="tg-sms-av">A</span></div></div><div class="tg-ussd-req">Code</div>' +
            '<div class="tg-stats"><div class="tg-stats-seg"><button class="on">Period</button></div></div>';
        forms.append(palette);
        const tab = getComputedStyle(palette.querySelector('.modemtab'));
        const original = tab.color;
        let tint = tab.backgroundColor, edge = tab.borderTopColor;
        for (const [theme, accent, hover] of [
            ['light','rgb(97, 39, 177)','rgb(68, 23, 140)'],
            ['light','rgb(157, 21, 56)','rgb(139, 16, 43)'],
            ['dark','rgb(255, 195, 55)','rgb(255, 221, 130)']
        ]) {
            root.dataset.theme = theme;
            root.style.setProperty('--proton-accent', accent);
            root.style.setProperty('--proton-accent-hover', hover);
            check(tab.color===accent && ink('#smsenv')===accent, 'modem and inbox follow Proton '+theme);
            check(tab.backgroundColor!==tint && tab.borderTopColor!==edge, 'tinted selection follows accent '+theme);
            tint = tab.backgroundColor;
            edge = tab.borderTopColor;
            check(getComputedStyle(compose).backgroundColor===hover, 'Proton hover '+theme);
            compose.removeAttribute('data-hover');
            for (const node of [compose, ...palette.querySelectorAll('.tg-sms-bub,.tg-sms-av,.tg-ussd-req,button.on')]) {
                const style = getComputedStyle(node);
                check(style.backgroundColor===accent, 'accent fill '+node.className);
                if (CSS.supports('color','contrast-color(red)'))
                    check(style.color===(theme==='light'?'rgb(255, 255, 255)':'rgb(0, 0, 0)'), 'accent contrast '+node.className);
            }
            compose.setAttribute('data-hover','');
            checkSignalInk();
            check(ink('#signal .tg-sig')===highSignal, 'theme preserves reception colours');
        }
        delete root.dataset.theme;
        root.style.removeProperty('--proton-accent');
        root.style.removeProperty('--proton-accent-hover');
        check(tab.color===original, 'fallback without Proton');
        palette.remove();
    }
    compose.hidden=true;
    check(!visible('.tg-sms-compose'), 'read-only inbox');
    compose.hidden=false;
    get('.tg-sms').dataset.screen='thread';
    check(visible('.tg-sms-compose')!==mobile, 'compact mobile thread header');
    get('.tg-sms').dataset.screen='new';
    check(rect('.tg-sms-comp').top-rect('.tg-sms-to').bottom<2, 'draft immediately after recipient');
    check(rect('.tg-sms-alert').top>=rect('.tg-sms-comp').bottom, 'format hint below draft');
    get('.tg-sms-alert').remove();
    check(!visible('.tg-sms-newsec .tg-sms-body'), 'no empty message gap after dismissing hint');
    get('.tg-sms').dataset.screen='list';
    check(rect('.tg-stats-title, .tg-stats-head h3').bottom+gap-1<=rect('.tg-stats-head .tginfo-general').top, 'separate status strip');
    const tiles = '.tg-stats-tiles > .tg-hist-card';
    check(visible(tiles)===!web && Math.abs(rect(tiles+':last-child').right-rect('.tg-stats-tiles').right)<1, 'statistics fills row');
    if (mobile && web) check(rect(tiles+':last-child').width>rect(tiles+':nth-child(2)').width, 'Web mobile last statistic');
    for (const tile of all(tiles).slice(2)) tile.style.display='none';
    check(Math.abs(rect(tiles+':nth-child(2)').right-rect('.tg-stats-tiles').right)<1, 'statistics fills row without RSRP and temperature');
    // Exercise the real responsive view rules without starting a GNSS receiver.
    forms.insertAdjacentHTML('beforeend', [
        '<div class="tg-gps"><div class="cbi-section tg-pg-head tg-gps-head">',
        '<h3 class="tg-pg-title"><span>GPS</span></h3><div class="tginfo-general">',
        '<div class="tginfo-status">GNSS</div><div class="tginfo-right"><button>Receiver</button></div></div>',
        '<div class="tg-gps-headm"><button class="cbi-button tg-gps-pw">Receiver</button></div></div>',
        '<div class="tg-gps-grid"><div class="cbi-section tg-gps-mapsec">Map</div>',
        '<div class="tg-gps-side"><div class="cbi-section tg-gps-read"><h3>Readings</h3>',
        '<div class="tg-gps-tilegrid">' + '<div class="tg-hist-card tg-gps-tile">HDOP</div>'.repeat(6) + '</div></div>',
        '<div class="cbi-section" id="receiver">Receiver options</div></div></div></div>'
    ].join(''));
    check(visible('.tg-gps-headm button')===mobile && visible('.tg-gps-head .tginfo-right button')!==mobile, 'one GNSS control');
    check(rect('.tg-gps-tilegrid').bottom<=rect('.tg-gps-mapsec').top, 'GNSS readings above map');
    check((rect('#receiver').top>=rect('.tg-gps-mapsec').bottom)===mobile, 'GNSS options position');
    check(Math.abs(rect('.tg-gps-tile:last-child').right-rect('.tg-gps-grid').right)<1, 'GNSS readings fill available width');
    document.documentElement.classList.remove('tg-modern');
    check(!visible('.tg-sms-compose') && visible(mobile?'.tg-sms-fab':'.tg-sms-newbtn'), 'classic compose action');
    document.documentElement.classList.add('tg-modern');
    forms.remove();
    const slot=get('#simslotn');
    const firstSim=slot.firstElementChild;
    check(slot.children.length===3 && visible('#simslotn') && slot.closest('#modem-info-block')===info &&
        !visible('.tg-mv-simcard'), 'New keeps native SIM controls inside the summary');
    if(mobile){
        check(rect('#phone').bottom<=rect('#simslotn').top && rect('#simslotn').bottom<=rect('#mode').top,
            'phone SIM buttons between number and radio');
        check([...slot.children].every(b=>b.offsetHeight>=40),'phone SIM touch targets');
    }
    check(all('#mode .tg-air-carrier').length===4 && all('#mode .tginfo-band-idle').length===1, 'repeated and idle carriers');
    check(!networkcard.carrierLine(_, '4G | B1 <img>',[]).includes('<img>'), 'carrier line escapes input');
    const radio=document.createElement('span');
    radio.innerHTML=networkcard.carrierLine(_, '5G | 4G | B1 (2100 MHz) + n78 (3500 MHz)',[]);
    check(radio.querySelector('.tginfo-band-nr').nextElementSibling.textContent==='(3500 MHz)', 'NR frequency');
    check(radio.querySelector('.tginfo-band-nr').previousElementSibling.textContent==='+', 'operator and NR badge wrap together');
    const wideSummary = () => rect('#modem-info-block .tginfo-general').width > 880;
    const checkCarriers = width => {
        const badges = all('#mode .tginfo-band').map(n=>n.getBoundingClientRect());
        const center = r => (r.top+r.bottom)/2;
        for (const row of all('#mode .tg-air-carrier')) {
            const band = row.querySelector('.tginfo-band').getBoundingClientRect();
            const freq = row.querySelector('.tginfo-freq');
            const plus = row.querySelector('.tg-air-sep');
            if (plus) check(Math.abs(center(band)-center(plus.getBoundingClientRect()))<1, 'aligned plus '+width);
            if (freq) check(!freq.getClientRects().length, 'omit carrier MHz '+width);
            for (const other of badges) {
                if (Math.abs(band.top-other.top)<band.height)
                    check(Math.abs(band.top-other.top)<1, 'level badges in the same row '+width);
            }
        }
        check(badges.length>=3, 'multiple carriers to compare');
        check(Math.abs(badges[0].top-badges[1].top)<1, 'first two carriers fit together '+width);
    };
    for (const width of [284,340,555,640,810,910,980,1100]) {
        host.style.width=width+'px';
        checkInbox(width);
        check(Math.abs(rect('#phone').left-rect('#operator').left)<1,'phone under operator '+width);
        check(rect('#phone').top>=rect('#sim').bottom-1, 'phone never overlaps registration');
        if (width>=640) check(Math.abs(rect('#signal').left-rect('#operator').left)<1,'signal under operator '+width);
        check(rect('.tginfo-dist').bottom<=rect('.tg-air-line').top, 'distance above carriers');
        checkCarriers(width);
        check(getComputedStyle(get('#phone')).fontSize==='11px' && getComputedStyle(get('#phone')).fontWeight==='400', 'secondary phone label');
        const stack=get('.tg-ip-stack'), initialHeight=info.offsetHeight;
        check(!visible('#modemip6n') && visible('#modemipn') && visible('#apnline'), 'only IPv4 and APN inline '+width);
        stack.dispatchEvent(new PointerEvent('pointerenter',{pointerType:'mouse'}));
        const popup=rect('.tg-ip-stack > .tg-tpop');
        check(visible('#modemip6n') && popup.top>=rect('#modemipn').bottom && initialHeight===info.offsetHeight, 'floating IPv6 '+width);
        check(popup.left>=rect('#modem-info-block').left-1 && popup.right<=rect('#modem-info-block').right+1 &&
            get('.tg-ip-stack > .tg-tpop').scrollWidth<=popup.width+1, 'long IPv6 fits '+width);
        check(!visible('#modemip6 .tginfo-extsep') && visible('#modemip6 .tginfo-locip') &&
            rect('#modemip6 .tginfo-extip').bottom<=rect('#modemip6 .tginfo-locip').top+1,'distinct IPv6 values '+width);
        stack.dispatchEvent(new PointerEvent('pointerleave',{pointerType:'mouse'}));
        check(!visible('#modemip6n'),'close IPv6 on mouse leave');
        check(info.scrollWidth<=info.clientWidth+1, 'summary fits '+width+' actual '+info.scrollWidth);
    }
    const trigger=get('.tg-ip-stack summary'), originalV6=get('#modemip6n');
    trigger.click();
    check(visible('#modemip6n'),'tap to read IPv6');
    trigger.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    check(!visible('#modemip6n'),'Escape closes IP popup');
    get('#modemipn').style.display='none';
    networkcard.summaryAddresses(info,true);
    check(trigger.innerText.trim()==='IPv6','IPv6 only has a visible trigger');
    trigger.click();
    check(visible('#modemip6n'),'IPv6 without IPv4');
    originalV6.style.display='none';
    networkcard.summaryAddresses(info,true);
    check(!get('.tg-ip-stack') && !visible('#modemip6n'),'lost address closes popup');
    get('#modemipn').style.display='';
    networkcard.summaryAddresses(info,true);
    check(!get('.tg-ip-stack') && visible('#modemipn'),'no popup for IPv4 only');
    originalV6.style.display='';
    networkcard.summaryAddresses(info,true);
    check(get('.tg-ip-stack #modemip6n')===originalV6,'reuse live address after reconnect');
    host.style.width='284px';
    get('#operator').textContent='Wireless';
    checkInbox(284);
    check(rect('#operator').height<25 && rect('#signal').top>=rect('#smsenv').bottom-1, 'narrow provider row leaves room for badge');
    info.insertAdjacentHTML('afterbegin','<h3 id="modemname"><span id="modemtitle"><span id="modemname-text">Fixture LTE</span></span>' +
        '<span id="modemmeta"><span id="stale-mark" hidden></span><span id="modemchips">' +
        '<span class="tginfo-vidpid">0000:0000</span><span class="tginfo-proto">ModemManager</span></span></span>' +
        '<span id="sc-line" style="position:relative;top:.35em;margin-left:.8em"><span class="netpri-svcdot on" id="sc-lamp"></span>' +
        '<span id="sc-text">Internet is working</span></span></h3>');
    const shown = s => visible(s) && getComputedStyle(get(s)).visibility !== 'hidden';
    const positions = () => {
        const card=info.getBoundingClientRect();
        return [card.height,...['#modemtitle','#operator','#signal','#phone','#mode','.tg-air-line','#connst','#tempn','#modemipn'].flatMap(s=>{
            const r=rect(s);
            return [r.left-card.left,r.top-card.top,r.width,r.height];
        })];
    };
    for (const status of ['Internet is working','Registered on the network, connecting…']) {
        get('#sc-text').textContent=status;
        get('#stale-mark').hidden=status.length<=20;
        get('#stale-mark').textContent='…';
        get('#modemname-text').textContent=status.length>20?'Long modem name with multiple words and 5G support':'Fixture LTE';
        for (const width of [284,340,555,640,810,910,980,1100]) {
            host.style.width=width+'px';
            checkInbox(width);
            document.body.classList.remove('sc-simple');
            const block=get('.tg-radio-block'), rank=get('.tg-radio-rank');
            const pro=positions();
            if(wideSummary()){
                check(rect('#simslotn').left>=rect('#tempn').right-1 &&
                    rect('#simslotn').bottom<=rect('#apnline').top+1 &&
                    Math.abs(rect('#simslotn').right-rect('#apnline').right)<1, 'desktop SIM above APN '+width);
            }
            const checkStable=(before,phase)=>{
                const after=positions();
                check(after.every((v,n)=>Math.abs(v-before[n])<.5),'radio update moved summary '+phase+' '+width+' '+JSON.stringify([before,after]));
            };
            for(const [sample,label] of [[{pmimo:'4'},'MIMO 4×4'],[{rxdiv:'2rx'},'RX 2'],
                [{antports:'1:-93 2:-141'},'RX 1/2'],[{},'']]){
                networkcard.paintRank(block,_,sample);
                check(rank.textContent===label && Boolean(rank.title)===Boolean(label),'rank value and hint '+label);
                checkStable(pro,label);
                if(label){
                    const a=rect('.tg-radio-rank'), t=rect('#tempn');
                    check(a.top>=t.bottom-1||a.left>=t.right,'radio rank clears thermometer '+width);
                    check(a.right<=info.getBoundingClientRect().right && a.width>0 && a.height>0 && rank.scrollWidth<=rank.clientWidth+1,'visible transmission rank '+label+' at '+width+' '+JSON.stringify(a));
                }
            }
            const air=get('#mode'), contents=air.innerHTML;
            air.innerHTML=networkcard.carrierLine(_,'4G | B1',[]);
            checkStable(pro,'single carrier');
            for(const [radio,active,idle] of [
                ['LTE-A',['B7','B7','B3','B3','B1'],[]],
                ['5G NSA',['B20','B7','B7','B3','B1','n78','n78'],[]],
                ['5G NSA',['B20','B28','B38','B40','B41','n78'],[]],
                ['5G | 4G',['B20','B7','B7','B3','B1','n78'],['n78']],
                ['5G NSA',['B103','B106','B66','n257','n258','n260'],[]]
            ]){
                const header=mutil.formatModeDisplay(radio+' | '+active.join(' + '),{});
                air.innerHTML=networkcard.carrierLine(_,header,idle);
                const row=air.querySelector('.tg-air-line'), area=row.getBoundingClientRect();
                const chips=[...row.querySelectorAll('.tginfo-band')];
                check(chips.map(c=>c.textContent).join()===active.concat(idle).join(),'preserve repeated and idle bands');
                if(chips.length===7){
                    const tops=chips.map(c=>c.getBoundingClientRect().top);
                    check(Math.abs(tops[5]-tops[6])<1,'adjacent NR pair wraps together '+width);
                    check(row.querySelectorAll('.tginfo-band-idle').length===idle.length,'standby state in NR pair');
                }
                check(row.scrollWidth<=row.clientWidth+1&&row.scrollHeight<=row.clientHeight+1,
                    'all bands visible without scrolling '+width+' '+header);
                for(const chip of chips){
                    const b=chip.getBoundingClientRect();
                    check(b.width>0 && b.height>0 && b.left>=area.left-1 && b.right<=area.right+1 &&
                        b.top>=area.top-1 && b.bottom<=area.bottom+1 && chip.scrollWidth<=chip.clientWidth+1,
                        'uncut band '+width+' '+chip.textContent);
                }
                checkStable(pro,header);
            }
            air.innerHTML=contents;
            networkcard.paintRank(block,_,{pmimo:'2'});
            check(!shown('#sc-line') && shown('#modemchips') && shown('#apnline'), 'Pro details '+width);
            document.body.classList.add('sc-simple');
            const simple=positions();
            check(!shown('.tg-radio-rank'),'no visible rank in simple view');
            networkcard.paintRank(block,_,{});
            checkStable(simple,'hidden rank');
            check(simple.every((v,n)=>Math.abs(v-pro[n])<0.5),'layout on Pro toggle '+width+' '+JSON.stringify([pro,simple]));
            check(shown('#sc-line') && !shown('#modemchips'), 'only simple status shown '+width);
            check(!visible('.tg-board') && !get('.tg-db-more') && visible('#modemname') && visible('#sc-line'), 'simple header');
            check(getComputedStyle(get('#modem-info-block .tginfo-general')).display==='grid', 'modern summary grid '+width);
            check(visible('#phone') && visible('#modemipn') && !visible('#modemip6n') && visible('#tempn'), 'simple fields '+width);
            check(!shown('#apnline') && !visible('.tg-air-carrier .tginfo-freq') && visible('.tginfo-dist'), 'simple details');
            check(!shown('#modemip .tginfo-locip') && visible('#modemip .tginfo-extip'), 'external address only');
            check(rect('#phone').top>=rect('#sim').bottom-1 && Math.abs(rect('#phone').left-rect('#operator').left)<1, 'phone position '+width);
            if (!wideSummary()) check(rect('#modemipn').top>=rect('#connst').bottom, 'mobile address row '+width);
            get('.tg-ip-stack summary').click();
            check(visible('#modemip6n') && !visible('#modemip6 .tginfo-locip'),'external IPv6 popover in simple view');
            get('.tg-ip-stack summary').click();
            check(rect('#sc-line').bottom<=rect('.tginfo-general').top, 'status above details '+width);
            check(info.scrollWidth<=info.clientWidth+1, 'simple card fits '+width+' actual '+info.scrollWidth);
            check(visible('#simslotn') && visible('.netpri-btn'), 'SIM controls and priorities');
            checkSignalInk();
            checkCarriers(width);
        }
        document.body.classList.remove('sc-simple');
        check(visible('#phone') && !get('.tg-db-more'), 'same Pro card after switching modes');
    }
    get('#modemname').remove();
    host.style.width='340px';
    document.body.classList.remove('tg-mv');
    check(!visible('#modemip6n') && visible('.tginfo-dist') && !visible('.tg-air-carrier .tginfo-freq'), 'compact carrier metadata');
    checkCarriers(340);
    check(visible('#bands-lte') && visible('#bands-3g') && visible('#bands-nr-sa'), 'all supported masks are visible by default');
    const familyButton=id=>get(id).closest('tr').querySelector('.tg-db-family button');
    check(rect('#bands-lte button').height<=50 && rect('#bands-lte').width<=rect('[data-blk=freq] table').width+1,
        'compact rows keep band tiles in the grid');
    const b3draft=get('#bands-lte button[data-band="3"]'), b7draft=get('#bands-lte button[data-band="7"]');
    const originalApply=get('#bandsactn button.cbi-button-action'), reset=get('#bands-reset');
    const bandTab=id=>get('.tg-db-bandnav [aria-controls="'+id+'"]');
    const showAll=get('.tg-db-bandnav button:first-child'), activeFilter=()=>get('.tg-db-bandnav button[aria-pressed=true]');
    const tabs=()=>all('.tg-db-bandnav button').filter(n=>n.offsetWidth);
    const order=()=>tabs().map(n=>n.querySelector('span')?.textContent||n.textContent).join();
    const untouched=()=>!nativeWrites;
    let nativeWrites=0;
    for(const n of [reset,originalApply])n.addEventListener('click',()=>nativeWrites++);
    check(order()==='All,3G,4G,5G NSA,5G SA' && activeFilter()===showAll &&
        showAll.parentNode.getAttribute('role')==='group','All starts a single ordered filter');
    check(reset.textContent==='Reset restrictions' && familyButton('#bands-lte').textContent==='Select all' &&
        familyButton('#bands-nr').title.includes('5G NSA'),'distinct global, generation and filter labels');
    check(tabs().every(b=>b.offsetHeight>=34 && b.getBoundingClientRect().right<=rect('.tg-db-bandnav').right+1),
        'generation filters fit a phone');
    const gsm=get('#bands-2g'), gsmRow=gsm.closest('tr');
    gsmRow.style.display='';
    gsm.innerHTML='<button data-band="8">GSM 900</button>';
    await Promise.resolve();
    check(order()==='All,2G,3G,4G,5G NSA,5G SA','late 2G precedes all higher generations');
    gsmRow.style.display='none';gsm.replaceChildren();await Promise.resolve();
    b3draft.click();
    check(visible('.tg-db-cancel-bands') && !familyButton('#bands-lte').disabled &&
        get('#bands-lte').closest('tr').querySelector('.tg-db-family b').textContent==='4G · 1/2','per-row pending count');
    familyButton('#bands-nr').click();
    check(!b3draft.classList.contains('cbi-button-action') && get('#bands-nr button').classList.contains('cbi-button-action') &&
        !get('#bands-nr-sa button').classList.contains('cbi-button-action'), 'selection targets NSA only');
    get('.tg-db-cancel-bands').click();
    check(!visible('.tg-db-cancel-bands') && b3draft.classList.contains('cbi-button-action') &&
        !get('#bands-nr button').classList.contains('cbi-button-action') && b7draft===get('#bands-lte button[data-band="7"]') &&
        originalApply===get('#bandsactn button.cbi-button-action'),'cancel restores the current native draft with no replacement');
    get('#bands-nr button').disabled=true;
    familyButton('#bands-nr').click();
    check(!get('#bands-nr button').classList.contains('cbi-button-action') && familyButton('#bands-nr').hidden,
        'read-only band controls cannot be changed');
    get('#bands-nr button').disabled=false;
    bandTab('bands-lte').click();
    check(visible('#bands-lte') && !visible('#bands-3g'), 'explicit LTE filter');
    const lteLabel=get('#bands-lte').previousElementSibling;
    check(lteLabel.getClientRects().length && familyButton('#bands-lte').offsetWidth &&
        getComputedStyle(get('#bands-lte')).display==='grid','selected family keeps its action above a full-width grid');
    b3draft.click();
    showAll.click();
    check(!b3draft.classList.contains('cbi-button-action') && activeFilter()===showAll && untouched(),
        'All shows every group without selecting or applying bands');
    bandTab('bands-lte').click();
    familyButton('#bands-lte').click();
    check(b3draft.classList.contains('cbi-button-action') && !get('#bands-3g button').classList.contains('cbi-button-action') &&
        !get('#bands-nr button').classList.contains('cbi-button-action') && untouched(),
        'filtered select all changes only the current generation draft');
    check(Math.abs(rect('[data-band="3"]').top - rect('[data-band="7"]').top)<1,
        'mobile band buttons share a row in LuCI tables');
    // Proton animates all properties. A default 3px outline can briefly
    // stick out past the clipping edge even when the final offset is correct.
    for(const band of all('#bands-lte button[data-band]')){
        const before=band.getBoundingClientRect(), style=getComputedStyle(band);
        function ringFits(kind,minWidth) {
            const animations=band.getAnimations().filter(a=>a.transitionProperty?.startsWith('outline-'));
            for(const progress of [0,.1,.5,1]){
                for(const a of animations){
                    a.pause();
                    a.currentTime=progress*a.effect.getTiming().duration;
                }
                check(style.outlineStyle==='solid' && parseFloat(style.outlineWidth)>=minWidth &&
                    parseFloat(style.outlineOffset)+parseFloat(style.outlineWidth)<=0,
                    kind+' ring stays inside band at '+progress+' ('+style.outlineWidth+' '+style.outlineOffset+')');
            }
            animations.forEach(a=>a.finish());
        }
        band.style.transitionDuration='250ms';
        band.style.transitionTimingFunction='cubic-bezier(.4,0,.2,1)';
        band.offsetWidth;
        band.setAttribute('data-hover','');
        ringFits('hover',1);
        band.removeAttribute('data-hover');
        ringFits('pointer leave',1);
        band.focus({preventScroll:true});
        check(band.matches(':focus-visible'),'keyboard focus');
        ringFits('keyboard',2);
        band.blur();
        ringFits('blur',1);
        band.style.removeProperty('transition-duration');
        band.style.removeProperty('transition-timing-function');
        const after=band.getBoundingClientRect();
        check(before.x===after.x && before.y===after.y && before.width===after.width && before.height===after.height,
            'band hit area stays put');
    }
    const lteTab=bandTab('bands-lte'), nrTab=bandTab('bands-nr'), saTab=bandTab('bands-nr-sa');
    check(visible('#celllockn') && !visible('#mode5gn') && !visible('#celllock5gn') && !visible('#caenn'),
        'LTE hides NR and respects capability flags');
    check(rect('#modeswn').bottom<=rect('.tg-db-bandnav').top && rect('#bandsactn').bottom<=rect('#celllockn').top,
        'global mode then band selector and actions then locks');
    showAll.click();
    check(visible('#bands-3g') && lteLabel.getClientRects().length && getComputedStyle(get('#bands-lte')).display==='grid' &&
        visible('#celllockn') && visible('#mode5gn') && visible('#celllock5gn') && !visible('#caenn'),
        'All retains each band row label and the tile layout');
    lteTab.click();
    check(!all('.tg-db-bandnav button').some(b=>b.hidden && b.getClientRects().length), 'unsupported tabs hidden');
    bandTab('bands-3g').click();
    check(visible('#bands-3g') && !visible('#bands-lte') && !visible('#celllockn') &&
        !visible('#mode5gn') && !visible('#celllock5gn') && visible('#modeswn'), '3G hides both LTE and 5G controls');
    nrTab.click();
    check(visible('#bands-nr') && !visible('#bands-nr-sa') && visible('#mode5gn') &&
        visible('#celllock5gn') && !visible('#celllockn'), '5G NSA control group');
    saTab.click();
    check(visible('#bands-nr-sa') && !visible('#bands-nr') && visible('#mode5gn') &&
        visible('#celllock5gn') && get('#mode5g-cell button:last-child').disabled, '5G SA respects disabled controls');
    const groupNr=get('#bands-nr').closest('tr'), groupSa=get('#bands-nr-sa').closest('tr');
    groupNr.style.display=groupSa.style.display='none';
    nrTab.click();
    check(visible('#mode5gn') && visible('#celllock5gn') && !visible('#bandsactn') && !visible('#bands-nr'),
        '5G settings accessible without a writable band list');
    lteTab.click();
    const draft=get('#bands-lte button[data-band="7"]');
    draft.click();
    nrTab.click();
    check(visible('#bandsactn') && visible('.tg-db-diff') && !visible('#bands-lte'),
        'pending LTE edits remain actionable from the 5G controls');
    lteTab.click();
    draft.click();
    groupNr.style.display=groupSa.style.display='';
    const lateRows = ['qam256n','ulcan'].map(id => {
        const row=E('tr',{id},[E('td',{},'LTE'), E('td',{},'On')]);
        get('#caenn').after(row);
        return row;
    });
    nrTab.click();
    check(lateRows.every(r=>!r.getClientRects().length),'5G excludes late LTE controls');
    lteTab.click();
    check(lateRows.every(r=>r.getClientRects().length),'LTE includes late LTE controls');
    lateRows.forEach(row=>row.remove());
    for (const selector of ['#modeswn td','#bands-lte','#bandsactn td:last-child','#celllockn td']) {
        const node=get(selector);
        check(node.scrollWidth<=node.clientWidth+1 && rect(selector).width>=rect('[data-blk=freq] table').width*.95,
            'stacked frequency controls fit '+selector);
    }
    const checkMeter = (track, height = 4) => {
        check(track.offsetHeight === height && track.offsetWidth > 0, 'track '+track.closest('table').id+' '+track.className+' '+track.offsetWidth+'x'+track.offsetHeight);
        check(track.firstElementChild.offsetHeight === height, 'fill matches track');
        check(track.offsetWidth <= track.parentNode.clientWidth, 'no bar overflow');
    };
    const meter = get('#rsrp');
    networkcard.paintMetric(E,_,meter,{values:{rsrp:-92,rsrq:-12},rat:'lte'},'rsrp');
    meter.removeAttribute('title');
    check(getComputedStyle(meter,'::after').content.includes('-92 dBm'), 'measurement independent of title');
    checkMeter(meter,24);
    const plain = networkcard.metricBarEl(E,'rssi',false);
    meter.closest('tr').insertAdjacentHTML('afterend','<tr><td>RSSI</td><td></td></tr>');
    meter.closest('tr').nextElementSibling.lastChild.appendChild(plain);
    networkcard.paintMetric(E,_,plain,{values:{rssi:-78,rsrq:-12},rat:'lte'},'rssi');
    const strip = plain.querySelector('.tg-mbar-t');
    checkMeter(strip);
    check(strip.getBoundingClientRect().top > plain.lastChild.getBoundingClientRect().bottom, 'reading above track');
    check(plain.textContent.includes('-78 dBm'), 'plain reading');
    networkcard.paintMetric(E,_,meter,{values:{},rat:'lte'},'rsrp');
    check(!getComputedStyle(meter,'::after').content.includes('-92'), 'old measurement cleared');
    check(!get('.tg-db-jump,.tg-db-detail,.tg-db-history') && all('.tg-db-head button').length===1 &&
        get('.tg-db-head button').textContent==='Customize', 'only customize in Network header');
    check(all('.tg-mv-tabs button').some(b=>b.textContent.includes('Bands')), 'mobile bands navigation retained');
    check(all('.tg-db-value').length === 4 && all('.tg-db-carrier').length === 3,'carrier count');
    const grid=get('.tg-db-grid');
    const cards=all('.tg-db-card');
    const bounds=()=>cards[3].getBoundingClientRect();
    check(Math.abs(bounds().right-grid.getBoundingClientRect().right)<2, 'metrics reach right edge');
    if (innerWidth > 980) {
        host.style.width='1100px';
        check(Math.abs(bounds().right-grid.getBoundingClientRect().right)<2 && bounds().top===cards[0].getBoundingClientRect().top, 'no gap above full-width carriers');
        host.style.width='340px';
    }
    // Match the real block hierarchy. The old history toggle disabled the wide
    // two-column grid and moved the priorities above the modem.
    const wide = matchMedia('(min-width:1150px)').matches;
    if (wide) host.style.width='1100px';
    host.classList.add('tg-db-default-order');
    const priority = get('.netpri-btn'), freq = get('[data-blk=freq]');
    check(get('[data-widget=ant]').dataset.span==='2', 'antennas default to half');
    if (wide) {
        const antBox=rect('[data-widget=ant]'), rbBox=rect('[data-blk=reboot]'), ttlBox=rect('[data-blk=ttl]');
        for (const card of [ttl,reboot]) {
            if (!card.offsetWidth) continue;
            const inner=card.querySelector('.tg-collapse-inner');
            check(inner.scrollWidth<=inner.clientWidth+1, 'control card fits '+card.dataset.blk);
        }
        check(Math.abs(antBox.top-rect('[data-widget=carriers]').bottom-14)<2,'antenna panel follows carriers');
        check(Math.abs(antBox.width*2+14-host.clientWidth)<2 && Math.abs(antBox.width-rbBox.width)<1 &&
            antBox.right<rbBox.left && rbBox.top>=antBox.top, 'equal halves for receive chains and restart '+[antBox.width,antBox.top,rbBox.width,rbBox.left,rbBox.top]);
        if (get('#app')) {
            check(!visible('[data-blk=ttl]') && Math.abs(rbBox.top-antBox.top)<1, 'Linux keeps TTL hidden and moves restart up');
        } else {
            check(Math.abs(antBox.top-ttlBox.top)<1 && Math.abs(antBox.width-ttlBox.width)<1 &&
                ttlBox.left===rbBox.left && rbBox.top>ttlBox.bottom && rbBox.bottom<=antBox.bottom+1,
                'TTL and restart stacked next to antennas '+[antBox.top,antBox.bottom,ttlBox.left,ttlBox.top,ttlBox.bottom,rbBox.left,rbBox.top,rbBox.bottom]);
        }
    }
    const geometry = () => JSON.stringify(['.tg-db-head','.tg-db-value','.netpri-mount','[data-blk=freq]']
        .map(s=>{const r=rect(s); return [r.left,r.top,r.width,r.height];}));
    const paired = () => rect('.netpri-mount').left >= rect('#modem-info-block').right &&
        Math.abs(rect('.netpri-mount').top-rect('#modem-info-block').top)<1;
    if (wide) {
        check(paired() && rect('[data-blk=freq]').top>=rect('.tg-db-grid').bottom, 'priorities beside modem, bands below');
        const panel = freq.querySelector('.tg-collapse');
        panel.classList.remove('open');
        check(paired(), 'closing bands keeps priorities in place');
        panel.classList.add('open');
        const badge=E('img',{class:'netpri-rank netpri-rank-ic',alt:'',src:'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"/>'});
        priority.prepend(badge);
        const ping=get('.netpri-status');
        ping.classList.add('netpri-btn');
        const background=E('span',{class:'netpri-rank netpri-rank-bg'},E('span',{},'X'));
        ping.prepend(background);
        check(visible('.netpri-rank-ic') && visible('.netpri-rank-bg'), 'configured service and interface icons visible');
        badge.replaceWith(E('span',{class:'netpri-rank'},'1'));
        check(visible('.netpri-rank') && paired(), 'priority number visible');
        priority.querySelector('.netpri-rank').remove();
        background.remove();
        ping.classList.remove('netpri-btn');
        check(!get('.netpri-rank') && paired(), 'plain background remains available');
        const carriers=all('.tg-db-carrier').map(el=>el.getBoundingClientRect());
        check(carriers[0].bottom<=carriers[1].top && carriers.at(-1).right<=rect('.tg-db-rows').right+1 &&
            visible('.tg-db-cc-head') && all('.tg-db-cc-head > span').length===9, 'one row per carrier');
        const labels=all('.tg-db-cc-head > span');
        for(const row of all('.tg-db-carrier')) {
            [...row.children].forEach((col,i)=>check(Math.abs(col.getBoundingClientRect().left-labels[i].getBoundingClientRect().left)<1,
                'carrier column alignment '+i));
        }
    }
    {
        const uplink=E('button',{class:'netpri-btn tg-uplink','data-iface':'wan'},'WAN');
        const offline=E('button',{class:'netpri-btn tg-uplink netpri-slot','data-iface':'usb0'},'USB');
        const ping=E('button',{class:'netpri-btn netpri-status','data-wkey':'ping'},'Ping');
        const speed=E('button',{class:'netpri-btn netpri-st','data-wkey':'speed'},'Speed');
        const row=E('div',{class:'netpri-row'},[uplink,offline,ping,speed]);
        get('.netpribar').append(row);
        const first=E('button',{class:'netpri-btn tg-uplink active','data-iface':'wlan0'},'Wi-Fi');
        row.prepend(first);
        const checkInactive=()=>{
            const model=getComputedStyle(ping);
            for (const card of [uplink,offline]) {
                const s=getComputedStyle(card);
                for (const edge of ['Top','Right','Bottom','Left']) {
                    check(s['border'+edge+'Style']==='solid' && parseFloat(s['border'+edge+'Width'])>0 &&
                        s['border'+edge+'Color']===model.borderTopColor, 'inactive priority outline '+edge);
                }
                for (const corner of ['TopLeft','TopRight','BottomRight','BottomLeft']) {
                    check(s['border'+corner+'Radius']===model.borderTopLeftRadius,'inactive priority corners '+corner);
                }
            }
        };
        checkInactive();
        row.insertBefore(offline,uplink);
        checkInactive();
        row.insertBefore(uplink,offline);
        first.remove();
        checkInactive();
        _npEnableReorder(row,null,'data-iface');
        _npEnableReorder(row,null,'data-wkey');
        const checkDrag = card => {
            const before=card.getBoundingClientRect();
            const fire=(type,y)=>card.dispatchEvent(new PointerEvent(type,{
                bubbles:true,cancelable:true,pointerId:7,button:0,clientX:before.left+5,clientY:y
            }));
            fire('pointerdown',before.top+5);
            fire('pointermove',before.top+21);
            const slot=row.querySelector('.netpri-slot:not(.tg-uplink)');
            const box=slot.getBoundingClientRect(), plus=slot.querySelector('svg').getBoundingClientRect();
            check(Math.abs(before.width-box.width)<1 && Math.abs(before.height-box.height)<1,
                'drag placeholder matches '+card.textContent+' '+before.width+' vs '+box.width);
            check(Math.abs(plus.left+plus.width/2-box.left-box.width/2)<1 &&
                Math.abs(plus.top+plus.height/2-box.top-box.height/2)<1,'drop hint centered');
            if (wide) check((box.width>row.clientWidth*.9)===card.hasAttribute('data-iface'),'only uplinks span both columns');
            fire('pointermove',row.getBoundingClientRect().bottom+10);
            check(Math.abs(slot.getBoundingClientRect().width-before.width)<1,'moved slot retains its width');
            fire('pointercancel',before.top+5);
            checkInactive();
            check(!slot.isConnected && row.children[0]===uplink && row.children[1]===offline &&
                row.children[2]===ping && row.children[3]===speed, 'cancel restores priority order');
        };
        [uplink,offline,ping,speed].forEach(checkDrag);
        if (mobile) {
            document.body.classList.add('tg-mv');
            [uplink,ping,speed].forEach(checkDrag);
            document.body.classList.remove('tg-mv');
        }
        if (wide) {
            const priorityBox=()=>[row,uplink,ping].map(el=>{
                const r=el.getBoundingClientRect();
                return [r.left,r.top,r.width,r.height];
            });
            const start=priorityBox();
            // The automatic and editable grids round fractional tracks independently.
            const stable=()=>priorityBox().every((box,i)=>box.every((v,j)=>Math.abs(v-start[i][j])<0.1));
            action('Customize');
            check(paired() && stable(),'priority panel keeps its layout while editing');
            check(visible('.tg-db-toolbar select') && rect('.tg-db-toolbar').top>=rect('#modem-info-block').bottom &&
                rect('.tg-db-toolbar').bottom<=rect('.tg-db-card').top,'editor toolbar remains above cards');
            checkDrag(uplink);
            action('Cancel');
            check(stable(),'priority panel stable on cancel');
        }
        row.remove();
    }
    Object.assign(sample, {s1earfcn:3100,s2earfcn:1400,s1pci:40,s1sinr:9,s1rsrq:-12});
    mobileview.tick(sample);
    if (wide) {
        check(rect('#modeswn td').bottom<=rect('#modesw-btns').top,'mode label above controls');
        const group=get('#bands-lte');
        const extra=Array.from({length:6}, (_, i)=>E('button',{class:'cbi-button','data-band':30+i},'B'+(30+i)));
        const more=E('button',{class:'cbi-button tg-bandmore'},'+8');
        group.append(...extra,more);
        check(Math.abs(extra.at(-1).getBoundingClientRect().top-rect('#bands-lte button').top)<1 &&
            rect('.tg-bandmore').top>=extra.at(-1).getBoundingClientRect().bottom,'eight visible bands on one row, extras below');
        extra.forEach(b=>b.remove());more.remove();
        const tools=rect('.tg-view-tools'), customize=rect('.tg-db-head button');
        check(customize.left>=tools.left && customize.right<=rect('.tg-design').left &&
            tools.bottom<=rect('#modem-info-block').top,'widget editor in the shared toolbar');
        const op=get('#operator');
        op.textContent='Test';
        paintSmsEnvelope(0);
        const initial=rect('#modem-info-block').height;
        checkInbox(1100);
        check(rect('#modem-info-block').height<=initial+1, 'unread count adds no row');
    }
    {
        const fixture = {...sample,s1pci:40,s1earfcn:3100,s1mimo:'2',s1mod:'64QAM',s1ulmod:'16QAM',
            ulcc:'B7+B3',s3rsrp:-112,neighbors:[
                {band:'B7',pci:40,earfcn:3100,age:1,rsrp:-95,rsrq:-12,rssi:-75},
                {band:'n78',rat:'nr',pci:101,earfcn:640000,rsrp:-110,rsrq:-18,rssi:-89}]};
        const radio = data => { tick({...data,_ca:caComponents(data),_caLabel:caLabel(data)}); renderNeighbors(data); };
        radio(fixture);
        const info=get('.tg-db-carriers').textContent;
        check(!visible('#ca-comp') && info.includes('64QAM') && info.includes('16QAM') && info.includes('MIMO') &&
            info.includes('3CA · 45 MHz · UL B7+B3') && info.includes('deactivated') && info.includes('112'), 'complete aggregation widget');
        check(visible('.tg-db-cc-note') && info.includes('75*') && !info.includes('12*') && !get('button.tg-db-passive'), 'marked neighbour readings, passive SCC');
        check(visible('.tg-db-cc-lock button') && all('.tg-db-cc-lock button').length===1, 'only confirmed LTE lock');
        check(all('#nb-table').length===1 && visible('[data-widget=neighbors] .nb-row') &&
            all('#nb-table .nb-lock button').length===1, 'one neighbour widget, NR cannot be locked');
        check([...nb.querySelectorAll('.nb-row,.nb-lock button')].every(n=>n.scrollWidth<=n.clientWidth+1), 'neighbour rows fit');
        action('Customize');
        const panel = '[data-widget=neighbors]';
        openTools(get(panel)).querySelector('button[title="Width x8"]').click();
        check(get(panel).dataset.span==='2' && get(panel+' #nb-comp')===nb, 'live neighbour table retained on resize');
        action('Cancel');
        radio({...fixture,s1pci:null,backend:'fg360',neighbors:[]});
        check(!get('.tg-db-cc-lock button') && !get(panel) && nb.parentNode===ca.parentNode, 'missing components drop lock and restore neighbour table');
        radio(fixture);
        dashboard.reset();
        check(nb.previousElementSibling===ca && visible('#ca-comp') && visible('#nb-comp'), 'Classic restores original tables');
        nb.removeAttribute('data-hadata');
        nb.style.display='none';
        tick({rsrp:-88}); tick();
    }
    const before = geometry(), metric = get('.tg-db-value'), priorScroll = scrollY;
    const unmoved = () => check(priority===get('.netpri-btn') && freq===get('[data-blk=freq]') &&
        get('.tg-db-value')===metric && geometry()===before && scrollY===priorScroll, 'network blocks and controls stay put '+before+' vs '+geometry());
    check(!get('button.tg-db-value,.tg-db-carriers .tg-db-action'), 'no orphan history controls');
    check(all('.tg-db-ant').length===1 && visible('.tg-db-ant') && !visible('#antports-block'), 'modern chains by default');
    check(get('.tg-db-carriers b').textContent.includes('45 MHz') && all('.tg-db-cc-band')[0].textContent.includes('2600 MHz')
        && all('.tg-db-cc-band')[1].textContent.includes('2600 MHz') && all('.tg-db-cc-band')[2].textContent.includes('1800 MHz'),
        'radio table preserves repeated bands and channel width');
    check(all('.tg-db-carrier .tg-private-field').length===6 && get('.tg-db-carrier .tg-private-field').textContent==='3000',
        'mask both channel and PCI in each row');
    check(all('.tg-db-meter').length===12 && all('.tg-db-meter > i').length===8 && rect('.tg-db-meter').height===4 &&
        get('.tg-db-meter i').style.width===mutil.qualPct('rsrp',-89,'lte',-12)+'%', 'measured signal bars only');
    const protonSkin=document.createElement('link');
    protonSkin.href='#proton2025';
    document.head.appendChild(protonSkin);
    check(rect('.tg-db-meter').height===20 && getComputedStyle(get('.tg-db-meter'),'::after').content.includes('89') &&
        get('.tg-db-rows').scrollWidth<=get('.tg-db-rows').clientWidth+1, 'Proton shows carrier values inside tall bars');
    protonSkin.remove();
    check(get('.tg-db-rows').scrollWidth<=get('.tg-db-rows').clientWidth+1, 'narrow carrier table fits');
    if (!wide) check(!visible('.tg-db-cc-head') && visible('.tg-db-field-label'), 'inline mobile field names');
    check(visible('#ca-table .td:nth-child(6)'), 'inactive carriers still have detailed measurements');
    tick({s3band:'-',backend:'fg360',antports:'1:-80:-12:-74 2:-84:-11:-73 3:-88:-12:-75 4:-89:-10:-71'});
    const branches=all('.tg-db-ant > div');
    check(branches.length===4 && branches.every(n=>n.getBoundingClientRect().top===branches[0].getBoundingClientRect().top &&
        n.scrollWidth<=n.clientWidth+1), 'four detailed chains share a row on narrow screens');
    tick({s3band:'-',backend:'fg360',pci:23,antports:'-'});
    check(get('.tg-db-chains b').textContent.includes('SCC 1') && get('.tg-db-ant').textContent.includes('104'),
        'only SCC has readings, select it without attributing them to PCC');
    tick({s3band:'-'});
    all('.tg-db-carrier')[1].click();
    check(get('.tg-db-ant').textContent.includes('104') && !visible('#antports-block'), 'row selection switches default antennas');
    get('.tg-db-value').click();
    get('.tg-db-carrier').click();
    tick({rsrp:-87});
    const curve = selector => get(selector + ' .tg-db-curve').getAttribute('d') || '';
    // Each quadratic control and the final L carry the input coordinates.
    const coords = path => Array.from(path.matchAll(/[QL]([\d.]+,[\d.]+)/g), match => match[1]);
    check(!get('dialog') && curve('.tg-db-value'), 'sparklines without dialog');
    {
        const path = () => curve('[data-widget=rsrp]');
        const feed = (values,x) => dashboard.setHistory({0:{rsrp:{values,x}}});
        feed([-90,-89,-90],[0,30,100]);
        const y = coords(path()).map(pair=>Number(pair.split(',')[1]));
        check(path().includes('Q30.00,') && path().includes(' 65.00,') &&
            Math.max(...y)-Math.min(...y) < 4, 'midpoint curves keep small variations in proportion');
        check(get('[data-widget=rsrp] .tg-db-area').getAttribute('d')===path()+'L100,28L0,28Z',
            'shade uses the exact same curve');
        const dense=Array.from({length:200},(_,i)=>-80-i%2);
        feed(dense, dense.map((_,i)=>100*i/(dense.length-1)));
        check(coords(path()).length<=22 && path().startsWith('M0.00,') && path().includes('L100.00,'),
            'dense live samples share pixels, endpoints preserved');
        feed([-90,-90,-90],[0,50,100]);
        check(coords(path()).every(v=>v.endsWith(',14.00')), 'constant signal stays centered');
        feed([-90],[0]);
        check(!path() && !get('[data-widget=rsrp] .tg-db-area').getAttribute('d'), 'clear curve and fill together');
    }
    unmoved();
    {
        const section = E('div', {'data-blk':'hist'}, E('div', {class:'tg-collapse'}, E('div',{class:'tg-collapse-inner'},histBuild())));
        host.appendChild(section);
        const panel = section.firstChild;
        const slot = i => get('.tg-hist-carriers [data-slot="'+i+'"]');
        const card = field => get('.tg-hist-card[data-k="'+field+'"]');
        const reading = () => card('rsrp').querySelector('.tg-hist-now').textContent.trim();
        const trace = () => card('rsrp').querySelector('.tg-hist-line').getAttribute('d');
        const clock = Date.now;
        let stamp = clock();
        Date.now = () => stamp;
        L.env.desktop = web;
        const record = (changes={}) => {
            stamp+=5000;
            _lastJson = {...sample, backend:web?'router':'direct', s1earfcn:3100, s2earfcn:1400,
                s1pci:40, s1sinr:9, s1rsrq:-12, ...changes};
            pageModemPath = _lastJson.path;
            mobileview.tick(_lastJson, histUpdate(_lastJson));
        };
        const firstCard = '.tg-db-value';
        const spark = selector => selector===firstCard ? coords(curve(selector))
            : (get(selector)?.getAttribute('points')||'').trim().split(/\s+/).filter(Boolean);
        const mobilePcc = '.tg-mv-tiles:not(.tg-mv-tiles3) .tg-mv-spark polyline';
        const mobileNr = '.tg-mv-tiles3 .tg-mv-spark polyline';
        const background = [
            [595,-120,-15,2,-100,9,1300,'B3'],
            [480,-96,-13,10,-84,12,3000,'B7 @ 20 MHz'],
            [120,-93,-12,12,-78,12,3000,'B7']
        ];
        record();
        check(histCalls===1 && histTarget.join(',')==='hist,for=1-1', 'one targeted history read before expanding');
        histReply(JSON.stringify(background));
        check(!slot(0) && spark(firstCard).length===3 && spark(mobilePcc).length===3,
            'closed history backfills cards in New and Classic on first reading');
        check(spark(firstCard).at(-1).startsWith('100.00,') &&
            all('.tg-db-value .tg-db-curve').every(el=>el.parentNode.childElementCount===2 &&
                getComputedStyle(el).strokeLinecap==='butt' && getComputedStyle(el).vectorEffect==='non-scaling-stroke'),
            'mini charts end at the last reading without an enlarged marker');
        check(spark(firstCard)[1].startsWith('75.00,'), 'real timing and no old PCC across a handover');
        check(all('.tg-db-value .tg-db-curve').every(el=>coords(el.getAttribute('d')).length===3),
            'all four metrics start populated');
        mobileview.redraw(_lastJson);
        check(spark(firstCard).length===3, 'redraw does not duplicate live measurements');
        record({s1rsrp:-95});
        check(histCalls===1 && spark(firstCard).length===4, 'live samples continue without repeated requests');
        check(!slot(0), 'collapsed history accumulates samples without rendering');
        panel.classList.add('open');
        onBlockExpand.hist();
        check(histCalls===1, 'opening history shares the first request');
        check(slot(0).textContent==='PCC · B7' && slot(1).textContent==='SCC1 · B7' && slot(2).textContent==='SCC2 · B3' &&
            !slot(3) && reading().startsWith('-89'), 'live carriers only, including same band');
        slot(1).click();
        check(reading().startsWith('-95') && trace().includes('L') && slot(1).getAttribute('aria-pressed')==='true',
            'secondary has its own history even before opening');
        check(!card('rssi').getClientRects().length && card('rsrp').querySelector('.tg-hist-s').textContent.includes('-97'), 'secondary stats and missing RSSI');
        const original = slot(1);
        record({s1rsrp:-100,s1sinr:0});
        check(slot(1)===original && reading().startsWith('-100') && card('sinr').querySelector('.tg-hist-now').textContent==='-', 'selection survives polls without fake SINR');
        slot(2).click();
        check(reading().startsWith('-102') && !card('rsrq').getClientRects().length, 'no primary fallback');
        slot(0).click();
        check(reading().startsWith('-89') && card('rssi').getClientRects().length, 'primary restored');
        unmoved();
        slot(1).click();
        record({s1rsrp:-80,s1earfcn:3150});
        check(slot(0).getAttribute('aria-pressed')==='true', 'reused SCC resets selection');
        slot(1).click();
        check(!trace().includes('L') && reading().startsWith('-80'), 'do not join measurements from different channels');
        record({s1rsrp:-82,s1earfcn:3150,s1pci:41});
        slot(1).click();
        check(!trace().includes('L') && reading().startsWith('-82'), 'new PCI has no old samples');
        record({path:'2-1', rsrp:-70, s1band:'n78', s1rsrp:-88, s3state:'activated', s3rsrp:'-', s4band:'B28', s4rsrp:-112});
        check(slot(0).getAttribute('aria-pressed')==='true' && reading().startsWith('-70') && slot(1).textContent==='SCC1 · n78' && !slot(3) && slot(4), 'new modem and sparse slots');
        slot(4).click();
        check(reading().startsWith('-112') && !trace().includes('L'), 'fourth carrier');
        record({s1state:'deactivated', s2band:'-', s2earfcn:'-'});
        check(!visible('.tg-hist-carriers') && reading().startsWith('-89'), 'one carrier hides switch');
        record({age:40,s1rsrp:-42});
        check(!slot(1), 'ignore stale secondary data');
        record({backend:'router',rsrp:null,rssi:null,rsrq:null,sinr:null,s1state:'inactive',s2state:'deactivated'});
        check(section.style.display==='none', 'no history on plain Ethernet');
        record();
        check(section.style.display==='' && slot(1), 'history returns with radio data');
        const beforeDisable = sessionStorage.getItem('5gm-hist');
        _histOn=false; record({s1rsrp:-45}); _histOn=true;
        check(sessionStorage.getItem('5gm-hist')===beforeDisable, 'disabled history stays off');
        _hist=null;
        histDraw(_lastJson);
        slot(1).click();
        check(reading().startsWith('-99'), 'reload restores the selected modem samples');
        stamp+=601000;
        record({s1rsrp:-97});
        check(!trace().includes('L'), 'ten minute window');
        check(histCalls>0, 'Web and LuCI request the background history');
        const bg = (age, value, pci=40) => [age, '-89', '-12', '14', '-72', '12', '3000', 'B7',
            [[1, value, '-11','12','-70', pci,'3100','B7'], [2,'-111','-','-','-', '-', '1400','B3']]];
        const seed = [bg(601,-135),bg(560,-121),bg(540,-113,41),bg(420,-105),bg(14,-104),bg(9,-103),bg(5,-101),
            bg(-2,-30),[300,'-94','-11','0','-','1','1100','B3 @ 20 MHz']];
        histMergeSeed(seed,_lastJson,stamp/1000);
        histMergeSeed(seed,_lastJson,stamp/1000);
        histDraw(_lastJson);
        slot(1).click();
        check(_histUi.pts.map(p=>p[1]).join(',')==='-105,-104,-103,-101,-97', 'backfill deduplication, identity and expiry');
        check(card('rsrp').querySelector('.tg-hist-samples').getAttribute('d').includes('h0.01'),
            'isolated background reading is a visible dot');
        check(trace().includes('L') && reading().startsWith('-97') && card('rssi').getClientRects().length, 'background graph and latest reading');
        slot(2).click();
        check(_histUi.pts[0][1]===-111 && _histUi.pts.length===7, 'independent same-slot timeline');
        slot(0).click();
        check(_histUi.pts.some(p=>p[1]===-94 && p[5]), 'PCC-only snapshot and handover marker');
        record({path:'3-1', rsrp:-76});
        check(_histUi.pts.length===1 && reading().startsWith('-76'), 'no history from a different device');
        check(!spark(firstCard).length, 'new modem never borrows a sparkline');
        panel.classList.remove('open');
        stamp+=40000;
        const nr={path:'4-1',s1band:'-',s1state:'inactive',s2band:'n78',s2rsrp:-94,s2earfcn:640000,s2pci:6};
        record(nr);
        const delayed = histReply;
        metricsEpoch++;
        delayed(JSON.stringify(background));
        check(!spark(firstCard).length, 'late response from previous selection ignored');
        _histSeedAt=0;
        record(nr);
        histReply(JSON.stringify(background.slice(1).map(r=>[...r, [[2,-100,-10,11,-83,6,640000,'n78']]])));
        check(spark(mobileNr).length===4, 'classic NR card follows the actual secondary slot');
        record({...nr,s2pci:9});
        check(!spark(mobileNr).length, 'NR sparkline resets on changed PCI');
        record({...nr,pci:20});
        check(!spark(firstCard).length && !spark(mobilePcc).length, 'PCC card starts fresh on handover');
        Date.now = clock;
        section.remove();
        tick();
    }
    host.classList.remove('tg-db-default-order');
    host.style.width='340px';
    const band7=get('[data-band="7"]'), band3=get('[data-band="3"]');
    const airStyle=b=>getComputedStyle(b,'::before');
    const marker=b=>{
        const s=airStyle(b);
        check(s.backgroundImage.includes('radial-gradient') && s.backgroundSize==='8px 8px', 'fixed dot size');
        check(s.position==='absolute' && s.backgroundPosition==='100% 50%' && s.textAlign==='left' &&
            s.left==='5px' && s.right==='5px' && s.top==='3px' && Math.abs(parseFloat(s.width)+10-b.clientWidth)<=1,
            'count at top left and dot at top right');
        return [s.top,s.right,s.height,b.offsetWidth,b.offsetHeight].join('/');
    };
    // Rebuilding and scrolling widgets must leave the late band loader connected.
    const extraBand=band7.cloneNode(true);
    extraBand.removeAttribute('data-air');
    band7.parentNode.append(extraBand);
    await Promise.resolve();
    check(extraBand.dataset.air==='2','decorate late band controls after dashboard rebuilds');
    extraBand.remove();
    check(band7.dataset.air==='2' && airStyle(band7).content.includes('×2'), 'two carriers of one band');
    check(band3.dataset.air==='1' && !airStyle(band3).content.includes('×'), 'inactive carrier ignored');
    const anchor=marker(band7);
    tick({s1state:'deactivated'});
    check(band7.dataset.air==='1' && !airStyle(band7).content.includes('×') && marker(band7)===anchor, 'single carrier dot stays put');
    tick({s2band:'B7'});
    check(airStyle(band7).content.includes('×3') && marker(band7)===anchor && !band3.hasAttribute('data-air'), 'three carriers and no stale indicator');
    tick();
    check(band7.textContent==='B7' && band7.dataset.mhz==='2600' && band7.getAttribute('aria-pressed')==='true','band label, frequency and selection unchanged');
    get('[data-band="7"]').click();
    check(get('.tg-db-diff').classList.contains('tg-db-warn'), 'loss warning');
    get('[data-band="3"]').click();
    check(!visible('.tg-db-diff'), 'empty row keeps existing bands');
    get('[data-band="3"]').click();
    get('.tg-design button:last-child').click();
    check(!visible('.tg-board') && !visible('.tg-db-head') && !visible('.tg-db-diff'), 'classic');
    check(slot.closest(mobile?'.tg-mv-simcard':'.tginfo-simslot-row') && visible('#simslotn'),
        'Classic immediately restores original SIM position');
    checkDividers();
    check(get('.tginfo-simslot-row #smsenv')===inbox && !get('.tg-db-provider'), 'classic restores original unread link');
    checkInboxHover('classic');
    paintSmsEnvelope('3');
    document.body.classList.add('sc-simple');
    tick();
    const caTag = get('#mode .tginfo-ca');
    check(get('.tginfo-simslot-row #smsenv')===inbox && visible('#smsenv') && !get('.tg-db-provider'),
        'Classic simple keeps the live inbox beside SIM controls after polling');
    check(!info.classList.contains('tg-db-ready') && !info.querySelector('.tg-summary-mark') &&
        getComputedStyle(get('#mode'),'::before').content==='none', 'no New card in Classic simple');
    for (const rat of ['gsm','umts','lte','nsa','sa','']) {
        setCardStyle(info,rat);
        const white='rgb(255, 255, 255)', clear='rgba(0, 0, 0, 0)';
        check(getComputedStyle(inbox).color===white && getComputedStyle(inbox).backgroundColor===clear,
            'Classic SMS link contrast '+rat);
        const badge=getComputedStyle(caTag);
        check(badge.color===white && badge.backgroundColor===clear && badge.borderTopWidth==='1px',
            'Classic 3CA contrast '+rat+' '+badge.color);
        check(['#mode','#connst','#tempn'].every(sel=>getComputedStyle(get(sel),'::before').content==='none'),
            'Classic omits New labels '+rat);
    }
    checkInboxHover('classic simple');
    info.removeAttribute('data-rat');
    document.body.classList.remove('sc-simple');
    tick();
    check(strip.offsetHeight === 10 && getComputedStyle(strip).flexBasis === '120px', 'classic horizontal geometry');
    check(lteLabel.getClientRects().length && !familyButton('#bands-lte').offsetWidth, 'classic restores band labels');
    check(reset===get('#bands-reset') && reset.textContent==='All bands' && untouched(),'same native action, Classic label and no writes');
    reset.click();
    check(nativeWrites===1,'reset still uses its original handler once');
    check(visible('#phone') && visible('#bands-3g') && !visible('.tg-db-bandnav') && !visible('.tg-db-navrow') &&
        visible('#mode5gn') && visible('#celllockn') && visible('#celllock5gn'), 'classic fields');
    const bandStyle=getComputedStyle(band7);
    check(document.documentElement.classList.contains('tg-design-changing') &&
        (bandStyle.transitionDuration==='0s' || bandStyle.transitionProperty.split(', ').every(k=>
            /^(?:color|background-color|border-color|border-radius|box-shadow)$/.test(k))),'no per-control layout tween');
    check(!get('[data-band="7"]').classList.contains('cbi-button-action'), 'no reset');
    check(layoutHost.pro==='0:auto' && !localStorage.getItem('5gmodem.widgets.v1'), 'no unsolicited saves');
    get('.tg-design button:first-child').click();
    check(info.querySelector('#simslotn > button')===firstSim && !visible('.tg-mv-simcard'),
        'New reuses the same live SIM buttons before another poll');
    tick();
    const fades=()=>get('#view').getAnimations().filter(a=>a.effect.getKeyframes().some(k=>k.opacity));
    check(fades().length===(matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 1),
        'rapid switches never stack fades');
    const originalMatch=window.matchMedia;
    window.matchMedia=q=>q.includes('prefers-reduced-motion') ? {matches:true} : originalMatch.call(window,q);
    get('.tg-design button:last-child').click();
    get('.tg-design button:first-child').click();tick();
    window.matchMedia=originalMatch;
    check(!fades().length && !document.documentElement.classList.contains('tg-design-morph') &&
        !band7.classList.contains('cbi-button-action'), 'reduced motion, same band draft');
    check(get('.tg-db-provider #smsenv')===inbox && all('#smsenv').length===1 && inbox.getAttribute('href')==='#inbox','same inbox link after layout switch');
    check(visible('.tg-db-diff') && visible('.netpri-btn') && visible('.netpri-status'),'priorities');
    check(!get('dialog,.tg-db-chart') && visible('.tg-db-value'), 'history shown only in its block by default');
    tick({path:'2-1',pband:'-',earfcn:'-',s1band:'-',s2band:'-',rsrp:-95,antports:''});
    action('Customize');
    openTools(get('[data-widget=rsrp]')).querySelector('[title="Width x8"]').click();
    get('.tg-db-tools [title="Move later"]').click();
    openTools(get('[data-widget=sinr]')).querySelector('[title="Remove widget"]').click();
    const picker = get('.tg-db-toolbar select');
    picker.value='sinr'; picker.dispatchEvent(new Event('change'));
    action('Save');await pause();
    const saved=hostRows();
    check(saved[0][1]===2 && saved.at(-1)[0]==='sinr', 'size, move, remove and add');
    tick();
    check(!visible('#antports-block') && visible('.tg-db-inline .tg-db-ant') && visible('.tg-db-inline .tg-db-rows') &&
        all('.tg-db-ant').length===1 && !get('[data-widget=ant]') && !get('[data-widget=carriers]') &&
        JSON.stringify(hostRows())===JSON.stringify(saved), 'modern replacements in saved layout without repinning');
    {
        const data = {...sample, neighbors:[{age:1,band:'B7',pci:40,earfcn:3100,rsrp:-102}]};
        tick({...data,_ca:caComponents(data),_caLabel:caLabel(data)});
        renderNeighbors(data);
        check(!visible('#ca-comp') && visible('.tg-db-inline .tg-db-rows') && visible('.tg-db-inline #nb-comp') &&
            all('#nb-comp').length===1 && !get('[data-widget=neighbors]'), 'saved layout keeps a single accessible table for each radio widget');
        nb.removeAttribute('data-hadata');
        renderNeighbors({...data,neighbors:[]});
    }
    tick({s1band:'n78 @ 80 MHz',s1earfcn:640000});
    check(all('.tg-db-cc-band')[1].textContent.includes('3500 MHz') &&
        all('.tg-db-carrier')[1].textContent.includes('NR-ARFCN'), 'separate NR channel and nominal frequency');
    tick({path:'2-1',pband:'-',earfcn:'-',s1band:'-',s2band:'-',rsrp:-95,antports:''});
    check(!visible('.tg-db-inline .tg-db-ant') && !visible('.tg-db-inline .tg-db-rows'), 'no stale radio widgets after modem switch');
    action('Customize');
    for (const key of ['ant','chart','carriers']) {
        const add=get('.tg-db-toolbar select');
        add.value=key; add.dispatchEvent(new Event('change'));
    }
    action('Save');await pause();
    check(!get('.tg-db-inline:not([hidden])') && visible('#antports-block'), 'empty widget cannot hide old readings');
    const pinned = all('.tg-board > .tg-db-grid .tg-db-card');
    if (wide) {
        host.style.width='1100px';
        host.classList.add('tg-db-default-order');
        priority.style.minHeight='220px';
        const first=pinned[0].getBoundingClientRect();
        check(paired() && first.top>=rect('#modem-info-block').bottom && first.right<=rect('.netpri-mount').left &&
            first.top<rect('.netpri-mount').bottom, 'saved widgets fit under modem next to priorities');
        priority.style.minHeight='';
        host.classList.remove('tg-db-default-order');
        host.style.width='340px';
    }
    get('.tg-db-value').click();
    check(!get('dialog') && visible('.tg-db-chart'), 'explicitly pinned graph responds in place');
    tick();
    check(all('.tg-db-ant > div > div > span').length===2 && get('.tg-db-delta').textContent.includes('4 dB'),'pinned receive chains');
    check(!visible('#antports-block'), 'one receive chain panel in pinned view');
    const chainHeader=()=>get('[data-widget=ant] .tg-db-line > b').textContent;
    tick({antports:'-'});
    check(chainHeader().includes('Last reading') && all('.tg-db-ant > div > div > span').length===2 &&
        !visible('#antports-block'), 'empty antenna poll keeps the last set, marked with its time');
    const when=chainHeader();
    tick({antports:'1:::'});
    check(chainHeader()===when && all('.tg-db-ant > div > div > span').length===2,'no new timestamp on invalid sample');
    tick({antports:'1:-101:'});
    check(!chainHeader().includes('Last reading') && all('.tg-db-ant > div > div > span').length===1 &&
        get('.tg-db-ant').textContent.includes('101'), 'successful poll replaces all branches');
    tick({pci:11,antports:'-'});
    check(get('.tg-db-ant').textContent==='No data' && !visible('#antports-block'), 'no duplicate antenna table when only SCC reports chains');
    tick({thermal_family:'fg360',antports:'1:-80:-8:-60 2::-12:'});
    check(/RX0/.test(get('.tg-db-ant').textContent) && get('.tg-db-ant').textContent.includes('RSRQ −12 dB')
        && get('.tg-db-ant').textContent.includes('RSSI −60 dBm'), 'FG360 receiver labels and extra levels');
    tick();
    all('.tg-db-carrier')[1].click();tick({s1rsrp:-100});
    check(get('.tg-db-chart strong').textContent.includes('100') && curve('.tg-db-chart'), 'pinned SCC graph');
    check(get('.tg-db-ant').textContent.includes('104') && all('.tg-db-ant > div > div > span').length===1, 'SCC receive chains');
    tick({s1antports:''});
    check(chainHeader().includes('Last reading') && get('.tg-db-ant').textContent.includes('104'), 'independent SCC readings');
    all('.tg-db-carrier')[2].click();
    check(get('.tg-db-ant').textContent==='No data', 'no PCC antenna data on SCC without readings');
    all('.tg-db-carrier')[1].click();
    tick({s1band:'B8',s1rsrp:-101});
    check(!curve('.tg-db-chart'), 'different carrier');
    check(pinned.every(n=>n.isConnected) && all('.tg-db-chart').length===1, 'keep pinned cards mounted');
    action('Customize');action('Reset');action('Cancel');
    check(get('.tg-db-card').dataset.span==='2', 'cancel reset');
    check(host.scrollWidth<=host.clientWidth+1, 'responsive layout '+host.clientWidth+' vs '+host.scrollWidth);
    dashboard.reset();
    check(visible('#antports-block'), 'classic table restored when widget is hidden');
    legacy.remove();
    ca.remove();
    check(!visible('.tg-board') && !get('[data-band="7"]').dataset.air,'reset');
    tick({age:50}); check(!visible('.tg-board'), 'stale');
    tick({error:'no_modem'}); check(!visible('.tg-board'), 'unplug');
    tick({pband:'B8',s1band:'-',s2band:'-'});
    check(!get('[data-band="7"]').dataset.air && all('.tg-db-carrier').length===1 &&
        !get('button.tg-db-carrier'), 'single carrier without inactive controls');
    document.body.classList.add('sc-simple'); check(!visible('.tg-board') && !get('.tg-db-more') && visible('#phone'),'simple');
    checkSignalInk();
    document.body.classList.remove('sc-simple'); document.body.classList.add('sc-netonly');
    check(!visible('.tg-board') && visible('.netpri-btn'), 'network only');
    document.body.classList.remove('sc-netonly');
    {
        const clock=Date.now;
        let stamp=clock();
        Date.now=()=>stamp;
        dashboard.reset();
        const sampleDevice = changes => {
            stamp+=5000;
            tick({mtemp:'43.5 &deg;C', rx:'10.0 MiB', tx:'2.0 MiB', rx_bytes:'10485760', tx_bytes:'2097152', conn_time_sec:300,...changes});
        };
        sampleDevice();
        action('Customize');
        for (const key of ['temp','traffic']) {
            const add=get('.tg-db-toolbar select');
            add.value=key; add.dispatchEvent(new Event('change'));
        }
        action('Save');await pause();
        const temp='[data-widget=temp] svg', rx='[data-widget=traffic] svg:first-of-type', tx='[data-widget=traffic] svg:last-of-type';
        check(!curve(temp) && !curve(rx) && !curve(tx), 'no invented graph on first sample');
        dashboard.setHistory({device:[
            [85,-98,-10,5,-78,9,1300,'B3',[],['39.0','10485740B','2097132B','216']],
            [45,-95,-10,4,-78,9,1300,'B3',[],['41.0','10485748B','2097148B','256']],
            [45,-95,-10,4,-78,9,1300,'B3',[],['41.0','10485748B','2097148B','256']],
            [50,-95,-10,4,-78,9,1300,'B3'],[601,0,0,0,0,0,0,'-',[],[0,'0B','0B',0]]
        ]});
        for (const chart of [temp,rx,tx]) {
            check(coords(curve(chart)).length===3 && curve(chart).includes('Q') && !/NaN|Infinity/.test(curve(chart)), 'background device graph '+chart+' '+curve(chart));
            check(get(chart+' .tg-db-area').getAttribute('d')===curve(chart)+'L100,28L0,28Z' &&
                /L100\.00,[\d.]+$/.test(curve(chart)), 'device fill reaches last reading '+chart);
            check(get(chart).childElementCount===2 && getComputedStyle(get(chart+' .tg-db-curve')).strokeLinecap==='butt' &&
                rect(chart).width>=30 && rect(chart).height>0, 'visible device trend without end marker '+chart);
        }
        check(curve(rx)!==curve(tx), 'raw counter changes below the displayed MiB precision');
        const root=document.documentElement;
        const stats=E('div',{class:'tg-stats'},[
            E('div',{class:'tg-stats-split'},[E('span',{class:'rx'}),E('span',{class:'tx'})]),
            E('div',{class:'tg-hist-f'},[E('span',{},'↓'),E('span',{},'↑')])
        ]);
        get('#view').append(stats);
        const trafficColors=()=>{
            const down=ink('.tg-conn-rx'), up=ink('.tg-conn-tx');
            check(down!==up && down===ink('[data-widget=traffic] strong') && up===ink('[data-widget=traffic] .tg-db-read small'),
                'direction colours match the modem totals');
            for (const [chart,dir,shade,side] of [[rx,'rx',down,'first'],[tx,'tx',up,'last']]) {
                const channels=shade.match(/\d+/g).map(Number);
                check(channels[dir==='rx'?1:2]===Math.max(...channels), 'green download and blue upload');
                check(getComputedStyle(get('.tg-conn-'+dir+' path')).fill===shade &&
                    getComputedStyle(get(chart+' .tg-db-curve')).stroke===shade &&
                    getComputedStyle(get(chart+' .tg-db-area')).fill===shade, 'arrows and trends share '+dir+' colour');
                check(getComputedStyle(stats.querySelector('.'+dir)).backgroundColor===shade &&
                    getComputedStyle(stats.querySelector('.tg-hist-f > :'+side+'-child')).color===shade, 'monthly traffic '+dir);
            }
            return [down,up].join('/');
        };
        for (const theme of ['light','dark']) {
            root.dataset.theme=theme;
            const base=trafficColors();
            root.style.setProperty('--proton-accent', 'rgb(37, 98, 187)');
            check(trafficColors()===base, 'traffic colours independent of theme accent in '+theme);
            root.style.removeProperty('--proton-accent');
        }
        delete root.dataset.theme;
        stats.remove();
        check(get('[data-widget=traffic]').textContent.includes('10.0 MiB'), 'totals retained');
        sampleDevice({pci:21,rx_bytes:'10485860',tx_bytes:'2097182'});
        check(coords(curve(temp)).length===4 && coords(curve(rx)).length===4,'cell change preserves device graphs');
        sampleDevice({conn_time_sec:1,rx_bytes:'27',tx_bytes:'13'});
        check(curve(temp) && !curve(rx) && !curve(tx), 'no false traffic at session restart');
        sampleDevice({mtemp:'-',conn_time_sec:5,rx_bytes:'29',tx_bytes:'13'});
        check(!curve(temp) && curve(rx) && curve(tx), 'missing temperature, valid zero transfer');
        sampleDevice({rx_bytes:'1'});
        check(!curve(rx) && !curve(tx), 'counter reset');
        sampleDevice({path:'2-1'});
        check(!curve(temp) && !curve(rx) && !curve(tx), 'separate modems');
        Date.now=clock;
    }
    {
        if(wide) {
            host.style.width='1100px';
            host.classList.add('tg-db-default-order');
        }
        action('Customize');
        const size=(key,width)=>openTools(get('[data-widget='+key+']')).querySelector('button[title="Width '+width+'"]').click();
        check(openTools(get('[data-widget=ant]')).querySelector('button[title="Width x2"]'), 'compact width for receive chains');
        size('rsrp','x16');
        const compact=['sinr','rsrq','rssi','temp','traffic'];
        const preview=key=>get('[data-widget='+key+']');
        const quarter=rect('[data-widget=sinr]');
        for(const k of compact) {
            size(k,'x2');
            const card=preview(k);
            check(!card.querySelector('.tg-db-read svg') && card.querySelector('.tg-db-read').textContent.trim() &&
                card.querySelector('.tg-db-handle').textContent==='x2', 'compact preview without plots '+k);
            const track=card.querySelector('.tg-db-column');
            check(k==='traffic' ? !track : track && track.offsetHeight>track.offsetWidth &&
                parseFloat(track.firstChild.style.height)>0, 'compact vertical reading '+k);
            check(card.scrollWidth<=card.clientWidth+1, 'compact preview fits '+k);
        }
        const edited=rect('[data-widget=sinr]');
        check(edited.height<=quarter.height+32 && (wide ? edited.width<quarter.width*.55 :
            edited.width<rect('.tg-db-grid').width*.55), 'compact before saving '+edited.height+' vs '+quarter.height);
        const openMini=key=>{
            const card=preview(key);
            const tools=openTools(card);
            check(card.scrollWidth<=card.clientWidth+1 && [...tools.querySelectorAll('button')].every(b=>b.offsetWidth>0 &&
                b.getBoundingClientRect().right<=tools.getBoundingClientRect().right+1),
                'compact controls fit '+key);
        };
        openMini('traffic');
        size('traffic','x8');
        check(preview('traffic').querySelectorAll('.tg-db-read svg').length===2,'both traffic graphs restored in editor');
        size('traffic','x2');
        openMini('sinr');
        size('sinr','x4');
        check(preview('sinr').querySelector('.tg-db-read svg') && !preview('sinr').querySelector('summary'),
            'larger editor preview restores trend and normal controls');
        size('sinr','x2');
        tick();
        check(!preview('sinr').querySelector('.tg-db-read svg') && !preview('traffic').querySelector('.tg-db-read svg'),
            'poll keeps compact preview graph-free');
        action('Save');await pause();
        tick();
        const layout=hostRows();
        check(layout.filter(row=>row[1]===0.5).length===5,'compact sizes saved');
        const long=rect('[data-widget=rsrp]'), plot=rect('[data-widget=rsrp] svg');
        const small=rect('[data-widget=sinr]');
        check(plot.width>long.width*(wide ? .78 : .5) && long.width>small.width*1.9, 'whole row graph and compact readings');
        if(wide) check(paired() && small.top<long.top && small.right<=rect('.netpri-mount').left &&
            small.width<rect('#modem-info-block').width/3, 'small readings fill available space before a full row');
        check(Math.abs(small.width-edited.width)<=1 && Math.abs(small.height-edited.height)<=1,
            'saved size matches live preview');
        for(const el of all('.tg-db-card[data-span="0.5"]')) {
            check(el.scrollWidth<=el.clientWidth+1 && !el.querySelector('svg,details') &&
                el.querySelector('.tg-db-read').textContent.trim(), 'compact value without chart '+el.dataset.widget);
        }
        check(getComputedStyle(get('.tg-db-traffic strong')).color!==getComputedStyle(get('.tg-db-traffic .tg-db-read small')).color,
            'compact upload and download stay distinct');
        const panelBefore=rect('.netpri-mount');
        action('Customize');
        check(openTools(get('[data-widget=sinr]')).querySelector('button[title="Width x2"]').getAttribute('aria-pressed')==='true','compact control active');
        openMini('sinr');
        size('sinr','x8');
        action('Cancel');
        check(!preview('sinr').querySelector('.tg-db-read svg') && preview('sinr').dataset.span==='0.5',
            'cancel restores saved compact reading');
        action('Customize');
        if (wide) check(paired() && rect('.netpri-mount').width===panelBefore.width, 'saved layout keeps priorities in editor');
        action('Save');await pause();
        if (wide) check(paired() && rect('.netpri-mount').width===panelBefore.width, 'saved layout keeps priorities after save');
        const detailed={thermal_family:'fg360',antports:'1:-80:-12:-74 2:-84:-11:-73 3:-98:-12:-75 4:-109:-10:-71'};
        tick(detailed);
        action('Customize');
        size('ant','x4');
        const antenna=()=>preview('ant');
        const fits=()=>[antenna(),...antenna().querySelectorAll('.tg-db-tools,.tg-db-ant,.tg-db-ant > div')].every(n=>n.scrollWidth<=n.clientWidth+1);
        check(antenna().dataset.span==='1' && all('.tg-db-ant > div > div').length===4 && fits(), 'quarter antennas in editor');
        action('Save');await pause();tick(detailed);
        check(antenna().dataset.span==='1' && all('.tg-db-ant > div > div').length===4 &&
            hostRows().find(v=>v[0]==='ant')[1]===1, 'save quarter antennas');
        action('Customize');
        size('ant','x2');
        check(antenna().dataset.span==='0.5' && all('.tg-db-ant .tg-db-column > span').length===4 && all('.tg-db-ant > div > b').length===4 &&
            get('.tg-db-ant').textContent.includes('109') && all('.tg-db-rxstat').length===8 && fits(), 'compact RX list with details');
        openMini('ant');
        action('Save');await pause();
        tick({...detailed,antports:'-'});
        check(antenna().dataset.span==='0.5' && all('.tg-db-ant .tg-db-column > span').length===4 && get('.tg-db-has-chains') &&
            antenna().textContent.includes('Last reading') && fits(), 'compact antenna cache after save');
        action('Customize');
        openMini('ant');
        size('ant','x16');
        check(all('.tg-db-ant > div > div').length===4 && antenna().dataset.span==='4', 'restored full-width antenna charts');
        action('Reset');
        check(antenna().dataset.span==='2', 'reset to half-width antennas');
        action('Cancel');
        check(antenna().dataset.span==='0.5', 'cancel preserves compact size');
        if (wide) {
            action('Customize');action('Reset');action('Save');await pause();
            tick({path:'test-2',antports:'-',s1antports:'-'});
            check(!get('.tg-db-ant') && rect('[data-blk=reboot]').top>=rect('[data-widget=carriers]').bottom,'no RX measurements');
            if (!get('#app')) {
                check(rect('[data-blk=ttl]').top===rect('[data-blk=reboot]').top &&
                    rect('[data-blk=ttl]').right<rect('[data-blk=reboot]').left, 'no antennas puts TTL beside restart');
            }
            tick();
            check(visible('.tg-db-ant') && rect('[data-widget=ant]').top===rect(get('#app')?'[data-blk=reboot]':'[data-blk=ttl]').top, 'antennas return');
            get('.netpri-mount').classList.add('tg-arr-off');
            check(rect('[data-widget=ant]').right<rect('[data-blk=reboot]').left &&
                rect('[data-widget=ant]').top>=rect('[data-widget=carriers]').bottom, 'layout without priorities');
            get('.netpri-mount').classList.remove('tg-arr-off');
        }
        if(wide) {
            action('Customize');
            openTools(preview('carriers')).querySelector('[title="Remove widget"]').click();
            size('ant','x8');
            action('Save');await pause();
            tick(detailed);
            const clearOfRX=()=>{
                const radio=rect('[data-widget=ant]');
                for (const node of [ttl,reboot]) {
                    if(!node.offsetWidth) continue;
                    const r=node.getBoundingClientRect();
                    check(r.bottom<=radio.top || r.top>=radio.bottom || r.left>=radio.right || r.right<=radio.left,
                        'control overlaps saved antennas '+[node.dataset.blk,radio.left,radio.right,r.left,r.right]);
                }
            };
            const original=priority.parentElement.closest('.netpri-mount');
            for (const width of [884,1100,1380]) {
                host.style.width=width+'px';
                for(const card of [ttl,reboot]) {
                    card.querySelector('.tg-collapse').classList.remove('open');
                    clearOfRX();
                    card.querySelector('.tg-collapse').classList.add('open');
                }
                clearOfRX();
                original.classList.add('tg-arr-off');clearOfRX();original.classList.remove('tg-arr-off');
            }
            host.style.width='1100px';
            action('Customize');clearOfRX();size('ant','x4');clearOfRX();action('Cancel');
        }
        host.classList.remove('tg-db-default-order');
        host.style.width='340px';
    }
    const holder=document.createElement('div');
    holder.innerHTML='<div class="tg-at-side"><div class="tg-at-list"><div class="tg-at-group">'+
        '<button></button><div class="tg-collapse" inert><div class="tg-at-row">Status AT+CSQ</div>'+
        '<div class="tg-at-row">Mode AT+MODE?</div></div></div></div></div>';
    get('#view').append(holder);
    const list=get('.tg-at-list'), search=modemtabs.templateSearch(list);
    list.before(search);
    const filter=v=>{search.firstChild.value=v;search.firstChild.dispatchEvent(new Event('input'))};
    filter('csQ');
    check(get('.tg-collapse.open:not([inert])') && all('.tg-at-row:not([hidden])').length===1, 'filter closed AT group');
    check(!get('.tg-at-group .tg-collapse').inert,'original command remains keyboard accessible');
    filter('none');
    check(get('.tg-at-group').hidden && !search.lastChild.hidden,'empty match');
    get('.tg-design button:last-child').click();
    check(!visible('.tg-template-search')&&!get('.tg-at-group').hidden&&get('.tg-at-group .tg-collapse').inert,'restore classic groups');
    get('.tg-design button:first-child').click();tick();
    list.innerHTML='<span class="tg-ussd-code">Balance *000#</span><span class="tg-ussd-code">Test *001#</span>';
    filter('balance');
    check(all('.tg-ussd-code:not([hidden])').length===1, 'filter USSD templates');
    const table=document.createElement('table');
    table.id='ca-table'; table.className='table';
    table.innerHTML='<tbody><tr class="tr ca-row">'+['SCC1','B7','↓ 20 MHz\n↑ 20 MHz','0','3000','-100','-12','-70','14','↓ 4\n↑ 1','↓ 256QAM\n↑ 64QAM','active']
        .map(s=>'<td class="td">'+s+'</td>').join('')+'<td class="td ca-action"></td></tr></tbody>';
    const section = document.createElement('div');
    section.dataset.blk = 'cell';
    section.className = 'cbi-section tginfo';
    get('#view').append(section);
    section.append(table);
    const otherTables = ['nb','antports'].map((name,i)=>{
        const t=document.createElement('table');
        t.className='table'; t.id=name+'-table';
        t.innerHTML='<tbody><tr class="tr '+(i?'ant':'nb')+'-row"><td class="td '+(i?'ant-port':'')+'">RX</td><td class="td" data-l="RSSI"></td></tr></tbody>';
        section.append(t);
        return t.querySelector('[data-l]');
    });
    for (const proton of [false,true]) {
        const col=table.querySelector('.td:nth-child(8)');
        col.dataset.l='RSSI';
        for (const cell of [col,...otherTables]) {
            cell.replaceChildren();
            const render=v=>networkcard.paintMetricCell(E,cell,'rssi',v,null,'lte',-18,proton);
            if(cell===col) networkcard.paintCarrierMetric(E,_,cell,'rssi',{rssi:-55,rsrq:-18},'lte',proton);
            else render(-55);
            const track=cell.querySelector(proton?'.cbi-progressbar':'.metric-bar');
            checkMeter(track,proton ? 20 : 4);
            check(parseFloat(track.firstChild.style.width) <= 25, 'RSSI uses this row’s RSRQ');
            render(null);
            check(!cell.querySelector('.metric-bar,.cbi-progressbar'), 'cleared table reading');
        }
    }
    check(!visible('.ca-action'),'inactive lock remains hidden');
    for (const col of [3,11]) {
        const cell=get('#ca-table .td:nth-child('+col+')');
        check(cell.scrollWidth<=cell.clientWidth+1&&getComputedStyle(cell).whiteSpace==='pre-line', 'full duplex field '+col);
    }
    check(table.offsetWidth <= get('#view').clientWidth+1,'table fits viewport');
}
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'modem-ui-'));
try {
    const fixture = path.join(folder, 'test.html');
    const webDir = path.resolve(__dirname, '../../../desktop/linux');
    const shell = fs.readFileSync(path.join(webDir, 'web.html'), 'utf8');
    const header = shell.slice(shell.indexOf('<div id="top"'), shell.indexOf('<main id="maincontent"'));
    assert.match(header, /<img src="\/5gmodem\.svg"/);
    const icon = fs.readFileSync(path.join(webDir, '5gmodem.svg')).toString('base64');
    const webHeader = header.replace('/5gmodem.svg','data:image/svg+xml;base64,'+icon).replace('@NAV@','')+
        '<div class="web-settings"><section><input type="text"></section></div>';
    const webCSS = fs.readFileSync(path.join(webDir, 'web.css'), 'utf8');
    const data = ['networkcard','workbench','mutil','modemtabs','dashboard','mobileview'].map(n =>
        'const '+n+' = (function(){\n'+src(n+'.js')+'\n})();').join('\n');
    const sms = src('sms.js');
    const smsHeader = `function smsHeading() {
        const S={view:'dlg'}, self={}, smsReadOnly=false, smsStoragePending=false;
        const smsViaMM=()=>false, sms_storage=()=>'SM', serial_modems=()=>[], sms_transport=()=>'FG360 · MIPC';
        const _=key=>({'New SMS':'Новое SMS',Conversations:'Диалоги',Feed:'Лента','SIM card':'SIM-карта','Modem memory':'Память модема'})[key]||key;
        ${sms.slice(sms.indexOf('var ICONS ='),sms.indexOf('// The header card paints'))}
        ${sms.slice(sms.indexOf('var serialModems = serial_modems();',sms.indexOf('/* ---------- header card')),sms.indexOf('// the cloned phone pager'))}
        return head;
    }`;
    const detail = src('5gdetail.js');
    const settings = src('5gsettings.js');
    const notesCode = 'const byId=id=>document.getElementById(id);' +
        settings.slice(settings.indexOf('function updNotesText('),settings.indexOf('function updNotesLang('));
    const netpri = src('netpri.js');
    const dragCode = 'let _npDrag;\n' + netpri.slice(netpri.indexOf('function _npCards('), netpri.indexOf('function visibilityCards('));
    const historyCode = 'let _lastJson, pageModemPath, metricsEpoch=1, histCalls=0, histReply, histTarget; const onBlockExpand={};'+
        'const fs={exec_direct(cmd,args){histCalls++;histTarget=args;return {then(fn){histReply=fn}}}}; L.resolveDefault=v=>v;'+
        'String.prototype.format=function(v){return this.replace("%s",v)};'+
        detail.slice(detail.indexOf('function setCardStyle('),detail.indexOf('function applyMetrics('))+
        detail.slice(detail.indexOf('function paintSmsEnvelope('),detail.indexOf('function updateSmsEnvelope('))+
        detail.slice(detail.indexOf('var _qualRat ='),detail.indexOf("window.addEventListener('tg-design-change'"))+
        detail.slice(detail.indexOf('function sinrUnmeasured('),detail.indexOf('function metricBarEl('))+
        'const dom={content(n,k){n.replaceChildren(...[].concat(k))}}, IS_PROTON=false;'+
        'const bandsui={cellLockWritable:()=>true,earfcnOnly:()=>false};'+
        detail.slice(detail.indexOf('function paintMetricCell('),detail.indexOf('function caLockTarget('))+
        detail.slice(detail.indexOf('function caLockTarget('),detail.indexOf('function renderCaTable('))+
        detail.slice(detail.indexOf('function caLabel('),detail.indexOf('function detectBoxedHeading('))+
        detail.slice(detail.indexOf('var HIST_SPAN ='),detail.indexOf('function renderDebugBtn('));
    const html = '<!doctype html><meta charset="utf-8"><title>Pending</title><style>'+
        '/* skin */body.sc-simple #sc-line{display:inline-flex}html:not(.tg-modern) body.sc-simple #apnline,html:not(.tg-modern) body.sc-simple #mode .tginfo-freq:not(.tginfo-dist){display:none!important}.cbi-tabmenu{margin:0 -5px 18px}.cbi-tabmenu>li{display:flex;align-items:center;height:25px;max-width:48%}'+
        '.cbi-tabmenu>li>a{overflow:hidden;white-space:nowrap;line-height:25px}.ifacebox,.cbi-button{border-radius:4px}input{border-radius:3px}'+
        src('modem.css')+src('page-modem.css')+src('page-settings.css')+
        ['sms','stats','buttons','ussd','at','align','esim'].map(n=>src('page-'+n+'.css')).join('')+
        'button[data-hover],a[data-hover]{transform:translateY(-1px)}'+src('page-design.css').replaceAll(':hover','[data-hover]')+'.cbi-progressbar{min-width:200px}button[hidden]{display:flex}</style><div id="view"><div class="tg-at"><input class="cbi-input-text"></div><div class="tg-arr-host" style="width:340px">'+
        '<div class="netpri-mount"><div class="netpribar"><button class="netpri-btn">WAN</button><button class="netpri-status">Ping</button></div></div>'+
        '<div class="cbi-section tginfo" id="modem-info-block"></div>'+
        '<div data-blk="cell"><div class="tg-collapse-inner"><table><tr><td>RSRP</td><td><div class="cbi-progressbar" id="rsrp"><div></div></div></td></tr></table></div></div>'+
        '<div class="tginfo" data-blk="freq"><div class="tg-collapse open"><div class="tg-collapse-inner"><table class="table">'+
        '<tr class="tr" id="modeswn"><td class="td left" width="33%">Network mode</td><td class="td left tginfo-modesw" id="modesw-btns">'+
        ['Auto','2G','3G','4G','4G + 5G','5G'].map((m,i)=>'<button class="btn cbi-button'+(i?'':' tg-current')+'">'+m+'</button>').join('')+
        '</td></tr>'+
        '<tr class="tr"><td class="td left" width="33%">4G</td><td id="bands-lte" class="td left tginfo-modesw">'+
        [3,7].map(n=>'<button class="btn cbi-button cbi-button-action" data-on0="1" data-band="'+n+
            '" onclick="this.classList.toggle(&quot;cbi-button-action&quot;)">B'+n+'</button>').join('')+
        '</td></tr><tr class="tr"><td>3G</td><td class="td tginfo-modesw" id="bands-3g"><button class="cbi-button" data-band="1">B1</button></td></tr>'+
        '<tr class="tr"><td>5G NSA</td><td class="td tginfo-modesw" id="bands-nr"><button class="cbi-button" data-band="78">n78</button></td></tr>'+
        '<tr class="tr"><td>5G SA</td><td class="td tginfo-modesw" id="bands-nr-sa"><button class="cbi-button" data-band="28">n28</button></td></tr>'+
        '<tr class="tr" style="display:none"><td>2G</td><td class="td tginfo-modesw" id="bands-2g"></td></tr>'+
        '<tr class="tr" id="caenn" style="display:none"><td>Carrier aggregation</td><td class="tginfo-modesw"></td></tr>'+
        '<tr class="tr" id="mode5gn"><td>5G in modem</td><td class="td tginfo-modesw" id="mode5g-cell">'+
        ['SA','NSA','SA + NSA'].map((v,i)=>'<button class="btn cbi-button" aria-pressed="'+(i===2)+'"'+(i===2?' disabled':'')+'>'+v+'</button>').join('')+
        '</td></tr><tr class="tr" id="celllockn"><td>Cell lock</td><td class="td tginfo-modesw" id="celllock-cell">'+
        '<button class="btn cbi-button cbi-button-action">Lock to current cell</button><div style="opacity:.65">Tap the lock icon in Neighbour cells. Locking may disable carrier aggregation and reduce speed.</div></td></tr>'+
        '<tr id="celllock5gn"><td>5G cell lock</td><td class="td tginfo-modesw"><button class="btn cbi-button">Lock to current 5G cell</button></td></tr>'+
        '<tr class="tr" id="bandsactn"><td class="td left" width="33%"></td><td class="td left tginfo-modesw">'+
        '<button class="btn cbi-button cbi-button-action">Apply</button> <button id="bands-reset" class="btn cbi-button">All bands</button></td></tr></table></div></div></div></div></div>'+
        '<script>window.onerror=msg=>document.title=String(msg);</script><script>'+
        'localStorage.setItem("5gmodem.design.v1","new");const uci={get:()=>undefined,load:async()=>{}},L={resolveDefault:v=>v,env:{resource_version:"test42"},resource:()=> "data:text/css,"}, baseclass={extend:o=>o}, _=v=>v;'+
        'function E(tag,props,value){const n=document.createElement(tag);for(const [k,v] of Object.entries(props||{}))'+
        'if(k==="click")n.onclick=v;else n.setAttribute(k,v);if(Array.isArray(value))n.append(...value);else if(value)n.append(value);return n}'+
        (data+'\n'+smsHeader+'\n'+dragCode+'\n'+historyCode+'\n'+notesCode).replace(/<\/script/gi,'<\\/script')+'\n('+test.toString()+')("RADIUS").then(()=>document.title="PASS",e=>document.title=e.message+" "+e.stack);</script>';
    // Bootstrap uses a plain wrapper and a rounded network card. A framed
    // theme may deliberately use a different (or zero) section radius.
    for (const [width,skin,expected,webTheme,height=840] of [
        [390, '', '4px'], [1280, '', '4px'], [1280, '', '4px', null, 720],
        [1280, '.cbi-section{border:1px solid;border-radius:0}', '0px'],
        [390, '.cbi-section{border-radius:7px}', '7px'],
        [1280, '', '15px', 'dark'], [390, '', '13px', 'light']
    ]) {
        // Web loads its shell CSS before the shared modem styles.
        const page = webTheme ? html.replace('<!doctype html>', '<!doctype html><html data-mode="linux" data-darkmode="'+(webTheme==='dark')+'">')
            .replace('/* skin */',()=>webCSS).replace('<div id="view">',() => '<div id="app">'+webHeader+'<div id="view">') : html;
        fs.writeFileSync(fixture,page.replace('/* skin */',skin).replace('"RADIUS"',JSON.stringify(expected)));
        const result = spawnSync(chrome,['--headless','--window-size='+width+','+height,'--disable-gpu','--disable-background-networking',
            '--no-first-run','--no-default-browser-check','--user-data-dir='+path.join(folder, 'profile-'+width+'-'+height+'-'+expected),'--virtual-time-budget=1200',
            '--dump-dom',pathToFileURL(fixture).href],{encoding:'utf8',timeout:20000,maxBuffer:4*1024*1024});
        assert.equal(result.status,0,(result.stderr || String(result.error)).slice(-300));
        const status = result.stdout.match(/<title>([^<]*)<\/title>/)?.[1];
        assert.equal(status, 'PASS', width+'x'+height+' '+expected+' skin – '+status);
    }
    console.log('PASS: shared UI, live Proton accent, LuCI and Web radii, dark icon, signal tracks, PCC/SCC history, stable priorities, data isolation, active bands and layout controls');
} finally { fs.rmSync(folder,{recursive:true,force:true}); }
