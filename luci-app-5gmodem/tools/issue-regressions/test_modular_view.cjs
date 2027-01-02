// Real network controller, common header and dashboard with synthetic RPC replies.
'use strict';
const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
const os = require('node:os');
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const root = path.resolve(__dirname, '../../htdocs/luci-static/resources/view/modem5g');
const src = f => fs.readFileSync(path.join(root,f),'utf8');
// Exercise placement even on CI builders without a browser.
const boardSource=src('dashboard.js');
const bands=src('bandsui.js');
const trialSource=bands.slice(bands.indexOf('var trialPage ='),bands.indexOf('function hwTick('));
const columns=new Function(boardSource.slice(boardSource.indexOf('function shortTile('),
    boardSource.indexOf('function stripSpans('))+'\nreturn tileColumns;')();
const short=(k)=>[k,.5,'half'];
const checks=[short('ping-a'),short('services-b'),short('ping-c'),['speed',.5],short('services-d')];
assert.deepEqual(columns(checks,3),checks.map(row=>[row]));
assert.deepEqual(columns(checks),[[checks[0],checks[1]],[checks[2]],[checks[3]],[checks[4]]]);
const valid=new Function('catalog',boardSource.slice(boardSource.indexOf('function tileKind('),
    boardSource.indexOf('function el('))+'\nreturn valid;')({speed:[],rsrp:[],route:[]});
assert.ok(valid(JSON.parse(JSON.stringify(checks))));
assert.ok(!valid([short('speed')])&&!valid([short('rsrp')])&&!valid([['ping-a',1,'half']]));
const codec=new Function('catalog',boardSource.slice(boardSource.indexOf('function tileKind('),boardSource.indexOf('function el('))+
    boardSource.slice(boardSource.indexOf('var backgroundModes ='),boardSource.indexOf('function requestLayouts('))+
    'return {encodeLayout, decodeLayout}')({group1:[],group4:[],modems:[],second:[],watchdog:[],quality:[],handover:[],gps:[],timeline:[],checks:[],ttl:['',2],hist:['',4],cell:['',4],neighbors:['',4],freq:['',4],reboot:['',2],trial:['',4],speed:['',1],route:['',1],rsrp:['',1],time:['',1],rates:['',1],quota:['',1],temp:['',1],chart:['',2],carriers:['',2],ant:['',2],stack:['',2],compare:['',2]});
const chooseSize=new Function(boardSource.slice(boardSource.indexOf('function tileKind('),boardSource.indexOf('function el('))+
    boardSource.slice(boardSource.indexOf('function chooseSize('),boardSource.indexOf('function contentHeight('))+'return chooseSize;')();
for(const key of ['route','speed','ping-a','services-b']){
    const row=codec.decodeLayout('1:'+key+'=4-h3-b2').rows[0];
    chooseSize(row,{span:key==='route'?1:.5,half:true});
    assert.equal(row[3],0);
    assert.ok(valid([row]));
    assert.ok(!valid([[...row.slice(0,3),3]]));
    assert.equal(codec.encodeLayout([row],[]),key+'=1-b2');
    assert.throws(()=>codec.decodeLayout('1:'+key+'=1-h3'));
}
const wire='second=16,quality=4,handover=8,gps=2,modems=8-ring,watchdog=4,group1=8-fabcd-h2,checks=4-delay,group4=4-rhi,ant=8-range-fit,timeline=16,stack=4-smart';
assert.equal(codec.encodeLayout(codec.decodeLayout('1:'+wire).rows,[]),wire);
for(const pick of ['ring','value','bars','smooth']){
    const layout='cell=8-'+pick+'-m000040,neighbors=16-'+pick+',trial=4-'+pick+',ant=8-'+pick+'-fit,carriers=2-'+pick;
    assert.equal(codec.encodeLayout(codec.decodeLayout('1:'+layout).rows,[]),layout);
}
for(const bad of ['group1=8','group1=8-faaa','group1=8-gabcc','group1=2-rab','group4=4-rzl',
    'rsrp=4-fabcd','ant=8-smart','quality=2','gps=1','handover=0','modems=2','second=8','watchdog=0','modems=1','watchdog=4-bars','timeline=4','checks=2','checks=4-signal','stack=4-answers']){
    assert.throws(()=>codec.decodeLayout('1:'+bad));
}
{
    const {qualityStats,changeEvents}=new Function(boardSource.slice(boardSource.indexOf('function qualityStats('),
        boardSource.indexOf('function miniMap('))+'return {qualityStats,changeEvents}')();
    const points=[[1,90,1,'a'],[701,10,2,'a'],[710,14,3,'a'],[720,-1,4,'a'],[721,500,5,'b'],
        [722,40,6,'a',1],[755,20,7,'a',2],[760,26,8,'a',2]];
    const stats=qualityStats(points,800,'a');
    assert.equal(stats.failed,1); assert.equal(stats.count,6); assert.equal(stats.jitter,5);
    assert.equal(stats.loaded,23); assert.equal(qualityStats(points,800,'c').loss,null);
    const cell=(at,id)=>[at,-90,-10,12,-60,null,id];
    const events=changeEvents([cell(10,'3/12/B7'),cell(670,'1/30/B3'),cell(680,'2/40/B7'),
        cell(685,'/n78'),cell(690,'2/40/B7'),cell(780,'3/50/n78')],
        [[170,'up'],[120,'down'],[110,'gone'],[80,'up'],[40,'manual'],[30,'down']],800,0);
    assert.equal(events.length,2);
    assert.equal(events.find(e=>e.from).to.band,'B7');
}
{
    const children=[], map={dataset:{},style:{setProperty(){}},appendChild(c){children.push(c);},replaceChildren(){children.length=0;}};
    const draw=new Function('el', boardSource.slice(boardSource.indexOf('function miniMap('),
        boardSource.indexOf('function gpsWidget('))+'return miniMap;')(tag=>({tag,style:{}}));
    draw(map,{lat:0,lon:0},{k:'osm',u:'/{z}/{x}/{y}.png',a:'© OpenStreetMap'});
    assert.equal(children.filter(c=>c.tag==='img').length,4);
    const first=children[0];
    draw(map,{lat:0,lon:0},{k:'osm',u:'/{z}/{x}/{y}.png',a:'© OpenStreetMap'});
    assert.equal(children[0],first,'stationary fix does not reload the tiles');
    assert.equal(first.src,'/13/4095/4095.png');
    draw(map,{lat:60,lon:0},{k:'yandex',crs:3395,u:'/{z}/{x}/{y}.png',a:'&copy; Yandex'});
    assert.equal(children[0].src,'/13/4095/2386.png','ellipsoidal Mercator on Yandex');
    assert.equal(children.at(-1).textContent,'© Yandex');
    draw(map,{lat:60,lon:0},{k:'custom',u:'/{z}/{x}/{y}.png',n:'tiles.example.invalid',a:'<b>ignored</b>'});
    assert.equal(children.at(-1).textContent,'tiles.example.invalid');
    draw(map,{lat:null,lon:0});
    assert.equal(children.length,0);
    assert.ok(map.hidden);
}
const bins=new Function(boardSource.slice(boardSource.indexOf('function checkBins('),boardSource.indexOf('function checkWidget('))+'return checkBins;')();
{
    const state={radio:{path:'1-1',iface:'wwan0',usb_generation:'2-1'},board:{isConnected:true},cards:[]};
    const run=[], painted=[];
    const rpc={exec:(cmd,args)=>{
        assert.deepEqual(args,['overview']);
        // Resolve replies explicitly, including one for the previous USB generation.
        return {then:decode=>({then:publish=>run.push(rows=>publish(decode({code:0,stdout:JSON.stringify({modems:rows})})))})};
    }};
    const overview=new Function('st','document','fs','settingsBin','paintWidget',
        boardSource.slice(boardSource.indexOf('function readOverview('),boardSource.indexOf('function checkWidget('))+
        'return {readOverview, overviewData, linkRecoveries};')(state,{},rpc,'setopt.sh',w=>painted.push(w.key));
    const recover=overview.linkRecoveries;
    assert.equal(recover([[87000,'down'],[86410,'up']],0,'up').count,'0');
    assert.equal(recover([[87000,'down'],[86000,'full'],[20,'limited']],0).count,'1');
    assert.equal(recover([[90,'down'],[30,'manual'],[10,'up']],0).count,'0');
    assert.equal(recover([[90,'down'],[30,''],[10,'up']],0).count,'—');
    assert.equal(recover([[90,'gone'],[30,'limited'],[10,'up']],0).count,'1');
    assert.equal(recover([],0).count,'—');
    state.cards=[{key:'modems',away:true},{key:'watchdog',away:true}];
    overview.readOverview();
    assert.equal(run.length,0);
    state.cards.forEach(w=>w.away=false);
    overview.readOverview();overview.readOverview();
    assert.equal(run.length,1);
    const old={...state.radio,watch:{health:'down'}};
    state.radio.usb_generation='3-2'; state.overview=null;
    overview.readOverview();
    run[1]([{...state.radio,watch:{health:'limited'}}]);run[0]([old]);
    assert.equal(overview.overviewData().watch.health,'limited');
    assert.deepEqual(painted,['modems','watchdog']);
    state.radio.iface='wwan1';
    assert.deepEqual(overview.overviewData().watch,{});
    state.overview.rows[0].gps={fix:3,sats:7};
    assert.equal(overview.overviewData().gps.sats,7,'a GPS fix does not require the data interface');
    state.radio.iface='wwan0';state.radio.usb_generation='3-3';
    assert.equal(overview.overviewData().gps,undefined,'never mix cached positions across devices');
    assert.deepEqual(overview.overviewData().watch,{});
}
const checksLog=bins([[0,99],[565,34],[591,-1],[598,12]],600);
assert.deepEqual([checksLog.total,checksLog.ok,...checksLog.bins.slice(-3)],[3,2,null,34,-1]);
const routes={rows:[{band:'B3'}],routeLog:[]};
const observeLink=new Function('st','linkCaption',boardSource.slice(boardSource.indexOf('function rememberLink('),
    boardSource.indexOf('function checkBins('))+'return rememberLink;')(routes,r=>r.health);
for(const id of ['a','b','a','c','c'])observeLink({id,health:'up'});
observeLink({id:'c',health:'limited'});
assert.deepEqual(routes.routeLog.map(r=>r.index),[1,2,1,3,3]);
let health='up', listener;
const liveBoard={radio:{},board:{isConnected:true},net:{tgModules:{
    linkState:()=>({health}),watchChecks:cb=>{listener=cb;}
}}};
const selectStack=new Function('st',boardSource.slice(boardSource.indexOf('function smartPage('),
    boardSource.indexOf('function smartStack('))+'return smartPage;')(liveBoard);
assert.equal(selectStack(),'signal');
liveBoard.quotaAlert=true;
assert.equal(selectStack(),'quota');
for (health of ['down','gone','limited']) assert.equal(selectStack(),'link');
liveBoard.radio.thermal_status=3;
assert.equal(selectStack(),'temps');
liveBoard.radio={}; liveBoard.quotaAlert=false; health='up';
assert.equal(selectStack(),'signal');
const {subscribe,prior}=new Function('st',boardSource.slice(boardSource.indexOf('function watchChecks('),
    boardSource.indexOf('function pingTargets('))+'return {subscribe:watchChecks,prior:previousLinks};')(liveBoard);
subscribe(true);
const previousListener=listener;
previousListener(0,23);subscribe(true);listener(0,-1);
assert.deepEqual(liveBoard.checks[0].map(p=>p[1]),[23,-1]);
listener(0,7,100,10);listener(0,7,100,12);listener(0,-1,50,600);
assert.deepEqual(liveBoard.checks[0].map(p=>p[1]),[7,23,-1],'cache hit and expired probe ignored');
assert.deepEqual(prior({now:900,links:{until:880,events:[
    [120,1,'a:full:active b:unknown:idle'],[450,1,'a:gone:idle b:limited:backup'],
    [490,0,''],[725,1,'a:unknown:idle'],[860,1,'a:up:selected']
]}},1000).map(p=>[p.id,p.at,p.until,p.health]),[['a',400,550,'up'],['b',550,590,'limited'],['a',960,980,'up']]);
subscribe(false);assert.equal(listener,null);
subscribe(true);previousListener(1,33);
assert.deepEqual(liveBoard.checks,[],'do not leak samples across modems');
liveBoard.board.isConnected=false;
listener(1,11);
assert.deepEqual(liveBoard.checks,[],'ignore samples after leaving Network');
for(const wire of ['route=4-wide-b2,carriers=2-fit,ttl=4,hist=2,chart=4-line,stack=2-cycle,compare=4-ratesfixed','route=4-wide-h3,carriers=4-bars,ttl=2,hist=4,chart=2,stack=4,compare=2','cell=2-bars-m000040,neighbors=4-smooth,freq=2,reboot=4,trial=2-bars','route=1-b2,ping-a=2-histogram-h1-b1,services-b=1-b0,speed=1-b2','quota=16-pace,services-abc=16,speed=12','cell=16-mabcdef','cell=8-smooth-h2-m000001','quota=4-pace,rates=8-plotfixed,rsrp=4-delta,ping-abc=2-histogram-h1','stack=16-cycle,ant=2-h1-fit,rsrp=4-ring-h3,compare=8-cellsfixed-h2,carriers=8-fit','stack=8,compare=16-latency,ant=8-bars-fit','route=1,ping-a=1,services-b=1,speed=1','rsrp=4,ping-a=1,temp=2', 'rsrp=2-ring,ant=8-bars,carriers=8-value,chart=16-line,time=4-value']){
    const saved=codec.decodeLayout('7:'+wire);
    assert.equal(codec.encodeLayout(saved.rows,saved.known),wire);
}
for(const bad of ['speed=1-b4','speed=1-b2-b2','speed=0-b2,cell=8','rsrp=4-b2','route=1-h3-b0','cell=16-mffffff','cell=8-mfffffff','cell=8-m00000','cell=0-m000001,time=4','rsrp=4-m000123','cell=8-m000001-h3','quota=8-delta','temp=2-delta','services-a=2-histogram','ping-a=1-histogram','rates=4-pace','route=1-h3','ant=4-fit-h3','ant=0-fit,temp=4','temp=4-fit','stack=1-cycle','route=8-wide','chart=4-wide','compare=8-bars','compare=8-latency-h4','rsrp=0-ring,time=4','time=2-ring','chart=8-bars','temp=1-ring','rsrp=4-half',
    'rsrp=2-ring,rsrp=4-bars','ping-a=1-line','rsrp=4-invalid','carriers=16-delta']){
    assert.throws(()=>codec.decodeLayout('7:'+bad));
}
const fitted=new Function(boardSource.slice(boardSource.indexOf('function fittedSpans('),
    boardSource.indexOf('function netRows()'))+'\nreturn fittedSpans;')();
const stacked=new Function(boardSource.slice(boardSource.indexOf('function stackPlan('),
    boardSource.indexOf('function balanceForms('))+'\nreturn stackPlan;')();
assert.deepEqual(stacked([155,280,125,840,430,410]),[1,2,1,2,1,1]);
assert.deepEqual(stacked([420,140,130,150]),[3,1,1,1]);
assert.deepEqual(stacked([100,100,100,100]),[1,1,1,1]);
assert.deepEqual(stacked([190,450]),[0,0]);
assert.deepEqual(stacked([865,465,408,440]),[2,1,1,0]);
const split=[['route',1],['ping',1],['speed',1],['carriers',2],['chart',4]];
const originalWidths=JSON.stringify(split);
assert.deepEqual(fitted(split,8,false),[4,2,2,8,8]);
assert.deepEqual(fitted(split,4,false),[4,2,2,4,4]);
assert.equal(JSON.stringify(split),originalWidths);
assert.deepEqual(fitted([['route',1],['ping',2],['speed',2]],8,false),[4,4,8]);
assert.deepEqual(fitted([['route',1],['chart',4]],8,false),[8,8]);
assert.deepEqual(fitted([['rsrp',.5],['rsrq',.5],['temp',1]],8,false),[1,1,6]);
assert.deepEqual(fitted([['rsrp',.5],['rsrq',.5],['temp',1]],4,true),[2,2,4]);
assert.deepEqual(fitted([['ttl',2],['freq',4],['reboot',2]],8,false),[8,8,8]);
assert.deepEqual(fitted([['temp',1],['route',1],['traffic',1]],4,true),[4,4,4]);
const anchorRows=[['freq',2],['rsrp',1],['sinr',1],['temp',1],['traffic',1],['hist',4]];
const tall=new Set();
assert.deepEqual(fitted(anchorRows,8,false,tall),[4,2,2,2,2,8]);
assert.deepEqual([...tall],[0]);
assert.deepEqual(fitted([['cell',2],['trial',.5],['reboot',.5],['freq',1],['neighbors',1],['rsrp',1]],8,false,new Set()),[4,1,1,2,2,2]);
assert.deepEqual(fitted([['cell',1],['freq',2],['reboot',1]],8,false,new Set()),[4,4,4]);
assert.deepEqual(fitted([['cell',1],['freq',1],['reboot',1],['trial',1],['neighbors',1]],8,false,new Set()),[3,3,2,4,4]);
assert.deepEqual(fitted(anchorRows.slice(0,4),8,false,new Set()),[4,2,2,4]);
assert.deepEqual(fitted(anchorRows,4,true),[4,2,2,2,2,4]);
assert.deepEqual(anchorRows[3],['temp',1]);
const strip=new Function(boardSource.slice(boardSource.indexOf('function stripSpans('),
    boardSource.indexOf('function netRows()'))+'\nreturn stripSpans;')();
const actions=[['route',1],['ping-a',.5],['ping-b',.5],['services-c',.5],['speed',1]];
assert.deepEqual(strip(actions,8,false),[2,1,1,1,2]);
assert.deepEqual(strip(actions,4,true),[4,2,2,2,2]);
const busy=actions.slice(0,-1).concat([['services-d',.5],['speed',1]]);
assert.deepEqual(strip(busy,8,false),[2,1,1,1,1,2]);
assert.deepEqual(strip([['route',4],['ping-a',.5],['speed',1]],8,false),[8,1,2]);
assert.deepEqual(strip([],8,false),[]);
assert.deepEqual(actions[0],['route',1]);
// Compare plots share clocks and counters without implicit polling.
{
    const measured=Date.now()-4000;
    const rows=[{id:0,band:'B1',data:{rsrp:-87},ports:'0:-86: 1:-89:',reading:{at:measured},series:{}},
                {id:1,band:'B3',data:{rsrp:-97},series:{},traces:{rsrp:{times:[1,9],values:[-99,-97]}}}];
    const st={rows,edit:[],radio:{age:0},host:{querySelector:()=>null},samples:[[1,0,0,0,8],[6,0,1250000,625000,13]]};
    const panels=new Function('st','document','_', 'num','active','hasChains','name',
        boardSource.slice(boardSource.indexOf('function deviceSeries('),boardSource.indexOf('function deviceGraph('))+
        boardSource.slice(boardSource.indexOf('function collectPanels('),boardSource.indexOf('function stackReadings('))+
        boardSource.slice(boardSource.indexOf('function compareLines('),boardSource.indexOf('function comparison('))+
        'return {collectPanels,compareLines}')(st,{getElementById:()=>null},s=>s,Number,()=>rows[0],c=>!!c.ports,c=>c.band);
    panels.collectPanels();
    rows[0].reading.cached=true;
    panels.collectPanels();
    const antennas=panels.compareLines('aerials');
    assert.deepEqual(antennas.map(a=>a.values),[[-86],[-89]],'no extra points for cached readings');
    assert.deepEqual(antennas[0].times,[measured/1000]);
    assert.deepEqual(panels.compareLines('cells')[1].times,[1,9]);
    assert.deepEqual(panels.compareLines('rates').map(l=>l.values),[[2,2],[1,1]]);
    st.samples.push([8,0,3,7,0]);
    assert.deepEqual(panels.compareLines('rates').map(l=>l.values),[[],[]]);
    assert.deepEqual(panels.compareLines('latency'),[]);
    st.net={tgModules:{pingSamples:()=>[{times:[2,4],values:[7,8]}]}};
    assert.deepEqual(panels.compareLines('latency')[0].values,[7,8]);
}

const chrome = ['google-chrome','chromium','chromium-browser'].find(n => spawnSync('which',[n]).status===0);
if (!chrome) { console.log('Modular view needs Chrome for browser checks'); process.exit(0); }
const js = ['mapstyles','networkcard','workbench','mutil','privacy','modemtabs','netpri','netarrange','dashboard','mobileview']
    .map(n=>'const '+n+'=(function(){\n'+src(n+'.js').replace('var _stRun = 0;',
        'var _stRun = 0; window.loadWidgetFlags=loadWidgetFlags; window.drawSpeed = function(state,previous){ Object.assign(_st,state); if(previous!=null)_liveDisplay=previous; refreshStCard(); };')+'\n})();').join('\n');
const detail = src('5gdetail.js');
const guard=detail.match(/fresh\.check\((\d+), \[ ([^\]]+) \]/);
for(const moduleName of ['netpri','dashboard','modemtabs']){
    checkResourceVersion(moduleName);
}
function checkResourceVersion(name){
    assert.ok(guard[2].split(', ').includes(name),name+' missing from cache guard');
    assert.ok(src(name+'.js').includes('API: '+guard[1]),name+' cached under a different API version');
}
const esim = src('5gesim.js');
const esimRender = esim.slice(esim.indexOf('render: function(res)'), esim.indexOf('_slotButton: function('));
const sections = detail.slice(detail.indexOf('var onBlockExpand ='),detail.indexOf('var HIST_SPAN =')) +
    detail.slice(detail.indexOf('function buildNoModemBlock('),detail.indexOf('function noModemRemember('));
const simpleUI = detail.slice(detail.indexOf('function buildSimpleUI('),detail.indexOf('var _upd = null;'));
const settings = src('5gsettings.js');
const appearance = settings.slice(settings.indexOf('function appearanceActions('),settings.indexOf('if (L.env && L.env.standalone && typeof L.env.renderWebSettings'));
const flags = fs.readFileSync(path.join(root,'TwemojiCountryFlags.woff2')).toString('base64');
const css = ['modem','page-sms','page-design'].map(n=>src(n+'.css')).join('\n')
    .replace("url('./TwemojiCountryFlags.woff2')", "url('data:font/woff2;base64,"+flags+"')");
assert.doesNotMatch(css,/cursor\s*:\s*help\b/i,'no help cursor on readings and popovers');
function setup(desktop) {
    // Control the order of the two CSS requests, including a failed one.
    // The test document already embeds the real rules.
    const append = document.head.appendChild;
    document.head.appendChild = function(node) {
        if (node.id === 'tg-modem-css' || node.id === 'tg-design-css') node.removeAttribute('href');
        if (node.id === 'tg-design-css') document.head.appendChild = append;
        return append.call(this, node);
    };
    const sample={path:'1-1',age:2,modem:'Fixture',operator_name:'Beeline',mode:'LTE-A | B7',
        signal:'81',registration:'1',iface_apn:'example.test',iface_pdptype:'ipv4v6',ipaddr6:'2001:db8:0:1:2345:6789:abcd:ef12',phone:'+84000000000',pband:'B7 @ 20 MHz',s1band:'B3 @ 15 MHz',mtemp:'41',conn_time_sec:420,
        rsrp:-87,sinr:21,rssi:-65,rsrq:-9,s1rsrp:-92,s1rsrq:-11,s1sinr:17,s1rssi:-73,
        antports:'0:-86: 1:-87: 2:-90: 3:-92:',ipaddr:'192.0.2.3',rx:'120 MB',tx:'5 MB'};
    const links=['Mobile','Wi-Fi','WAN'].map((label,i)=>({label,iface:'net'+i,type:['modem','wifi','wan'][i],
        metric:100+i,sub:['Fibocom FG360','STA','Ethernet'][i],ip:'192.0.2.'+(i+1),has_route:true,
        route_editable:!desktop||i!==2,health:i===2?'down':'up',live:!i}));
    const calls=[],ticks=[],writes=[];
    window.overviewReads=0;
    const combos={320:[1,3],390:[2,1],480:[3,3],780:[3,2],1000:[1,2],1050:[3,1],
        1100:[2,3],1160:[3,3],1210:[2,1],1280:[1,1],1360:[3,1],1440:[2,0]};
    const [np,ns]=combos[innerWidth]||[2,1];
    if(innerWidth===1360 || innerWidth===780) links.pop();
    if(innerWidth===1050 || innerWidth===1280) delete sample.rssi;
    if(innerWidth===1280) delete sample.rsrq;
    const hostLayouts=window.hostLayouts={pro:'0:auto',simple:'0:auto',phonepro:'0:auto',phonesimple:'0:auto'};
    window.layoutRPC=[];
    window.draftSlots={};
    const netEnv={
        L:{env:{desktop,standalone:desktop},url:(...args)=>'/'+args.join('/'),resolveDefault:(p,d)=>Promise.resolve(p).catch(()=>d),resource:()=> 'data:text/css,'},
        baseclass:{extend:o=>o},icons:{url:name=>'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"/>'},
        _:s=>({'Local network only':'Только локальная сеть',
            'This computer does not use this interface to access the Internet.':'Компьютер не использует этот интерфейс для выхода в интернет.'}[s]||s),
        extip:{init:async()=>({}),flags:()=>({inNetpri:true}),
            state:k=>({ip:k==='net2'?'2001:db8:abcd:aaaa:bbbb:cccc:dddd:ffff':
                k==='net0'?'192.168.100.254':'198.51.100.123'}),
            withFlag:s=>E('span',{},[E('span',{class:'tg-country-flag'},'🇨🇦'),' '+s])},
        poll:{add(fn){ticks.push(fn)},remove(){}},
        uci:{load:async()=>{},get:(a,b,k)=>k==='netpri_rank'?(window.iconBackdrops===false?'0':window.iconBackdrops?'icon':'1'):k==='widget_services'&&!ns?'0':undefined,
             sections:(a,k)=>k==='pingwidget'?[{host:'github.com'},{host:'example.org'},{host:'google.com'}].slice(0,np):
                 ['ssclash','zapret','sample'].slice(0,ns).map(service=>({service}))},
        fs:{exec_direct:async(f,args)=>{
            calls.push([f,...args]);
            if (args[0]==='connections') return JSON.stringify({now:900,links:{until:895,events:[[420,1,'net1:up:active']]},
                pings:[['github.com',720,25],['github.com',720,25],['github.com',820,-1],['stale.invalid',840,1]]});
            return JSON.stringify({peek:sample,list:links,verdict:links.filter(r=>r.iface===args[1]),status:{ok:1,down_mbps:62,up_mbps:8,pub_ip:'192.0.2.1',service:'Internetometer'},ping:{ok:true,ms:35}}[args[0]]||{});
        },exec:async(f,args)=>{
            if(f.endsWith('/setopt.sh') && args[0]==='overview'){
                overviewReads++;
                return {code:0,stdout:JSON.stringify({modems:[
                    {path:sample.path,iface:'net0',watch:{health:'down',reason:'lost',retry:15,action:'redial',ago:20,
                        events:[[500,'gone'],[400,'up'],[300,'full'],[200,'down'],[190,''],[100,'up'],[90,'down']]}},
                    {path:'2-1',age:12,operator_name:'Other',modem:'Fixture B',mode:'5G NSA',rsrp:-103,sinr:14,
                        samples:[[22,'100B','10B',80],[12,'10000100B','5000010B',90]],watch:{health:'limited'}},
                    {path:'3-1',modem:'Fixture C'}
                ]})};
            }
            if(f.endsWith('/setopt.sh') && args[0]==='widgets'){
                layoutRPC.push(args);
                const [,mode,rev,code]=args;
                if(mode==='sets'){
                    if(args.length===6)draftSlots[code]=(+args[4]+1)+':'+args[5];
                    return {code:0,stdout:JSON.stringify({sets:draftSlots})};
                }
                if(mode){
                    if(window.failLayout)return {code:1};
                    if(!(hostLayouts[mode]||'0:soft-auto').startsWith(rev+':'))return {code:0,stdout:'{"conflict":true}'};
                    if(args.length===6){
                        if(!(hostLayouts.look||'0:soft-auto').startsWith(args[4]+':'))return {code:0,stdout:'{"conflict":true}'};
                        hostLayouts.look=(+args[4]+1)+':'+args[5];
                    }
                    hostLayouts[mode]=(+rev+1)+':'+code;
                }
                return {code:0,stdout:JSON.stringify(hostLayouts)};
            }
            writes.push(args);return {code:0};
        }}
    };
    String.prototype.format=function(...args){return this.replace(/%[sd]/g,()=>args.shift())};
    Object.assign(window,netEnv,{sample,links,calls,ticks,writes,np,ns});
    if (desktop) document.documentElement.dataset.mode='linux';
    if (innerWidth<=700) document.body.classList.add('tg-mv');
}
function E(tag,props,value){
    const n=document.createElement(tag);
    for(const [k,v] of Object.entries(props||{})){
        if(typeof v==='function') n.addEventListener(k,v);
        else if(v!=null)n.setAttribute(k,v);
    }
    const add=v=>{if(Array.isArray(v))v.forEach(add);else if(v!=null)n.append(v)};
    add(value);return n;
}
async function run(){
    const get=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
    const check=(v,msg)=>{if(!v)throw Error(msg)};
    const flush=()=>new Promise(r=>setTimeout(r,20));
    {
        const theme=E('style',{},'button { transition: all .25s }');
        document.head.append(theme);
        const button=get('.tg-design button'), pro=get('.tg-view-simple');
        const sheets=[get('#tg-modem-css'),get('#tg-design-css')];
        if (L.env.desktop) sheets.reverse();
        check(!button.offsetWidth && pro.style.visibility==='hidden','no unstyled toolbar or speculative Pro state');
        sheets[0].dispatchEvent(new Event('load'));
        await flush();
        check(!button.offsetWidth,'wait for both toolbar stylesheets');
        sheets[1].dispatchEvent(new Event(innerWidth===320?'error':'load'));
        await flush();
        check(button.offsetWidth && pro.offsetWidth && getComputedStyle(pro).visibility==='visible','controls available after CSS settles');
        for (const control of [button,pro]) {
            check(!/all|width|height|padding|radius|font|gap/.test(getComputedStyle(control).transitionProperty),'no theme size transitions in toolbar');
        }
        theme.remove();
    }
    {
        const none=buildNoModemBlock();
        document.body.append(none);
        const hints=none.querySelector('.tg-driver-hints'), fallback=none.querySelector('#modem-none-text > span');
        const command='apk update && apk add kmod-usb-acm kmod-usb-net-cdc-ncm';
        const devices=[{bus:'USB',path:'1-1',id:'8087:095a',missing:'cdc_acm cdc_ncm',command},
            {bus:'USB',path:'1-2',id:'8087:095a',unbound:'cdc_ncm'}];
        let probes=0, finish;
        const rpc={exec_direct:(bin,args)=>{
            check(bin.endsWith('/collect.sh') && args.join(' ')==='drivers','passive driver check');
            probes++;
            return Promise.resolve(JSON.stringify(devices));
        }};
        await mutil.driverHints(rpc,hints,'1-1',fallback);
        if(L.env.desktop){
            check(!probes&&!hints.firstChild&&!fallback.hidden,'no OpenWrt driver checks in Web');
        }else{
            check(fallback.hidden&&hints.children.length===1&&hints.querySelector('code').textContent===command,'selected device only');
            hints.querySelector('details').open=true;
            await mutil.driverHints(rpc,hints,'1-1',fallback);
            check(probes===1&&hints.querySelector('details').open,'keep expanded across updates');
            const terminal=hints.querySelector('.tg-code.tg-modem-out');
            const header=terminal.querySelector('.tg-code-lang'), body=terminal.querySelector('pre.tg-code-body');
            check(header.querySelector('.tg-modem-outact button[type=button]')&&body.querySelector('code').textContent===command,
                'copy action in the terminal header, plain text in the body');
            check([none,terminal,header,body].every(el=>el.scrollWidth<=el.clientWidth+1),'driver command fits on mobile');
            const copyLabel=header.querySelector('button [aria-live]');
            check(copyLabel.textContent==='Copy command' && !!header.querySelector('button svg').getBoundingClientRect().width &&
                (innerWidth<=700 ? copyLabel.offsetWidth<=1 && header.querySelector('button').offsetWidth<=40 : copyLabel.offsetWidth>1),
                'icon only on phones, accessible label retained');
            let copied='';
            const oldCopy=document.execCommand;
            document.execCommand=action=>{ if(action==='copy')copied=String(getSelection());return true; };
            const clipboard=Object.getOwnPropertyDescriptor(navigator,'clipboard');
            Object.defineProperty(navigator,'clipboard',{value:null,configurable:true});
            hints.querySelector('button').click();
            if(clipboard)Object.defineProperty(navigator,'clipboard',clipboard);else delete navigator.clipboard;
            document.execCommand=oldCopy;
            check(copied===command,'copy complete SSH command on plain HTTP');
            check(header.querySelector('button').hasAttribute('data-copied')&&body.textContent===command,
                'copy feedback does not alter the command or include the prompt');
            const late=mutil.driverHints({exec_direct:()=>new Promise(r=>finish=r)},hints,'',fallback);
            await mutil.driverHints(rpc,hints,'1-2',fallback);
            finish(JSON.stringify(devices));
            await late;
            check(!hints.querySelector('button')&&hints.textContent.includes('dmesg'),'late response cannot target another modem');
            await mutil.driverHints(rpc,hints,'',fallback);
            check(hints.children.length===2,'diagnostics lists both devices');
            mutil.driverHints(rpc,hints,null,fallback);
            check(!hints.firstChild&&!fallback.hidden,'hints disappear on recovery');
            await mutil.driverHints({exec_direct:()=>Promise.reject(Error('unavailable'))},hints,'',fallback);
            check(!hints.firstChild&&!fallback.hidden,'original message on old firmware');
        }
        none.remove();
    }
    const toolbar=()=>{
        const view=get('.tg-view-tools'), simple=get('.tg-view-simple'), eye=get('button.tg-privacy');
        check(all('.tg-view-tools').length===1 && all('button.tg-privacy').length===1,'one toolbar and eye');
        check(view.firstElementChild===get('.tg-view-context')&&get('.tg-design').nextElementSibling===simple&&simple.nextElementSibling===eye,'stable toolbar order');
        const r=view.getBoundingClientRect();
        check(r.left>=-1&&r.right<=innerWidth+1 && view.scrollWidth<=view.clientWidth+1,'toolbar fits');
        for(const n of view.children){
            const box=n.getBoundingClientRect();
            check(Math.abs(box.top+box.height/2-r.top-r.height/2)<1,'toolbar in one line');
        }
        return r;
    };
    check(!document.documentElement.classList.contains('tg-modern'),'fresh page defaults to Classic');
    const classicReads=layoutRPC.length;
    check(!await dashboard.preloadLayout() && layoutRPC.length===classicReads,'Classic does not request widget settings');
    const root=document.documentElement;
    check(!root.matches('.tg-design-morph,.tg-design-changing'),'no switch effect on initial load');
    const liveField=E('input',{value:'draft'});
    const panel=E('section',{class:'cbi-section',style:'width:180px;height:68px'},liveField);
    const tile=E('button',{class:'netpri-btn','data-wkey':'speed',style:'background-color:rgb(20, 40, 60)'},'Test');
    const rebuilt=E('button',{class:'netpri-btn','data-wkey':'speed'},'Test');
    const extra=E('section',{class:'tg-hist-card',style:'height:42px'});
    const below=E('section',{class:'tg-hist-card',style:'position:absolute;top:200vh;height:44px'});
    get('#view').prepend(panel,tile);
    const nextFrame=window.requestAnimationFrame;
    let paintSwitch;
    window.requestAnimationFrame=fn=>{paintSwitch=fn;};
    get('.tg-design button:first-child').click();
    window.requestAnimationFrame=nextFrame;
    check(localStorage.getItem('5gmodem.design.v1')==='new','remember explicit New layout');
    panel.style.width='236px';
    tile.replaceWith(rebuilt);
    panel.after(extra,below);
    paintSwitch();
    const movers=n=>n.getAnimations().filter(a=>a.effect.getKeyframes().some(k=>k.transform && k.transform!=='none'));
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches){
        check(movers(panel).length===1 && movers(extra).length===1,'existing and incoming panels morph');
        check(rebuilt.getAnimations().some(a=>a.effect.getKeyframes().some(k=>k.backgroundColor==='rgb(20, 40, 60)')),
            'rebuilt network tile starts with the previous colour');
        check(!movers(below).length && !movers(liveField).length,'no offscreen or nested motion');
        check(panel.clientWidth===236 && panel.firstChild===liveField && liveField.value==='draft','final layout and draft stay live');
        get('.tg-design button:last-child').click();
        check(!movers(panel).length&&!movers(extra).length,'quick reversal cancels previous motion');
        get('.tg-design button:first-child').click();
    }
    panel.remove();extra.remove();below.remove();rebuilt.remove();
    await flush();
    check(get('.tg-view-simple').getAttribute('aria-checked')==='true','Pro defaults on');
    const indicator=networkcard.updateIndicator(E,_,'tg-updbar');
    get('.tg-view-context').append(indicator.box);
    networkcard.paintUpdate(indicator,Date.now(),5);
    let received;
    const host=get('.tg-arr-host'), mount=netpri.mount((rows,at)=>{received=rows;check(!!at,'timestamped link states');});
    host.prepend(mount);
    const modem=get('#modem-info-block');
    modem.className='cbi-section tginfo';
    const mode=E('span',{id:'mode',class:'tginfo-tech'});
    mode.innerHTML=networkcard.carrierLine(_,mutil.formatModeDisplay(sample.mode,sample),[]);
    const conn=E('div',{id:'connst',class:'tginfo-conn'});
    networkcard.paintConnection(E,conn,sample.conn_time_sec,sample.rx,sample.tx,false,_);
    const name=E('span',{id:'modemtitle'},E('span',{id:'modemname-text'},sample.modem));
    modem.append(E('h3',{id:'modemname',style:'font-family:ui-monospace,monospace'},name),networkcard.summary(E,{
        sim:E('span',{id:'simv'},E('span',{id:'simicon'},'SIM')),
        status:[E('div',{id:'operator'},sample.operator_name),E('div',{id:'sim'},'Registered'),E('div',{id:'phone'},sample.phone)],
        connection:[networkcard.radioBlock(E,mode),conn,...['','6'].map(v=>E('div',{id:'modemip'+v+'n',class:'tginfo-ip'},[
            E('span',{class:'tginfo-iplabel'},'IPv'+(v||'4')+':'),E('span',{id:'modemip'+v},sample['ipaddr'+v])
        ]))],
        actions:E('div',{class:'tginfo-right'},[E('div',{class:'tginfo-envrow'},E('div',{id:'tempn',class:'tginfo-temp'},'41 °C')),
            E('div',{id:'apnline'},'APN: example.test')])
    }));
    networkcard.paintSignal(E,get('#signal'),81);
    const tick=()=>mobileview.tick(sample);
    const edit=()=>get('.tg-db-switch button').click();
    const card=k=>get('[data-widget="'+k+'"]');
    const tool=name=>all('.tg-db-toolbar button').find(b=>b.textContent===name).click();
    const openTools=widget=>{
        const trigger=widget.querySelector('.tg-db-handle');
        const text=document.createRange();
        text.selectNodeContents(trigger.firstChild);
        check(text.getClientRects().length<=1,'size stays on one line in the widget handle');
        if(trigger.getAttribute('aria-expanded')!=='true')trigger.click();
        const tools=get('.tg-db-tools');
        check(tools && all('.tg-db-tools').length===1 && trigger.getAttribute('aria-expanded')==='true','one active widget editor');
        const rect=tools.getBoundingClientRect();
        check(rect.width && rect.left>=0 && rect.right<=innerWidth+1 && rect.top>=0 && rect.bottom<=innerHeight+1 &&
            tools.scrollWidth<=tools.clientWidth+1,'editor fits '+widget.dataset.widget);
        return tools;
    };
    const widths=widget=>[...openTools(widget).querySelectorAll('.tg-db-widths button')];
    const size=(k,s)=>widths(card(k)).find(b=>b.textContent===s).click();
    const setStyle=(key,style)=>{
        const choice=[...openTools(card(key)).querySelectorAll('.tg-db-style button')].find(o=>o.value===style);
        check(choice && choice.textContent && choice.querySelector('svg'),'available style '+key+' '+style);
        choice.click();
        check(choice.getAttribute('aria-pressed')==='true' && choice.offsetWidth && (card(key).dataset.style||'')===style,
            'style preview '+key+' '+style);
    };
    // Hold available space constant. Even in a stretched last row each
    // advertised size must change the layout of the content, not the badge.
    const distinctSizes=(widget,span,layouts)=>{
        if(![390,1100].includes(innerWidth))return;
        const saved=widget.style.cssText, content=widget.querySelector('.tg-db-mini')||widget.firstElementChild;
        widget.style.cssText+=';grid-column:1/-1!important;width:100%!important;max-width:none!important;flex:0 0 100%!important;align-self:start!important;';
        const t=widget.getBoundingClientRect();
        const shape=[content,...content.querySelectorAll('*')].filter(o=>o.offsetWidth||o.tagName==='svg').map(e=>{
            const r=e.getBoundingClientRect();
            return [r.left-t.left,r.top-t.top,r.width,r.height,parseFloat(getComputedStyle(e).fontSize)].map(Math.round).join('/');
        }).join(';');
        widget.style.cssText=saved;
        check(!layouts.has(shape),'duplicate sizes '+widget.dataset.widget+' '+layouts.get(shape)+' and '+span);
        layouts.set(shape,span);
    };
    const geometry=()=>{
        for(const grid of all('.tg-db-modular .tg-db-grid, .tg-db-modular .tg-db-strip')){
            const rect=grid.getBoundingClientRect(), gap=parseFloat(getComputedStyle(grid).columnGap);
            const cells=[...grid.children].map(c=>c.getBoundingClientRect());
            for(const top of new Set(cells.map(r=>r.top))){
                const row=cells.filter(r=>r.top<=top && r.bottom>top).sort((a,b)=>a.left-b.left);
                if(grid.classList.contains('tg-db-strip') && getComputedStyle(grid).display==='flex'){
                    check(row[0].left>=rect.left-1 && row.at(-1).right<=rect.right+1,'strip stays within grid');
                    for(let z=1;z<row.length;z++)check(row[z].left-row[z-1].right>=gap-1,'gap between controls');
                    continue;
                }
                check(Math.abs(row[0].left-rect.left)<1 && Math.abs(row.at(-1).right-rect.right)<1,
                    'row spans full grid at '+top+' '+row.at(-1).right+' vs '+rect.right);
                for(let z=1;z<row.length;z++)check(Math.abs(row[z].left-row[z-1].right-gap)<1,'no empty grid track');
            }
        }
        const tiles=all('.tg-board .tg-db-card,.tg-arr-host > [data-blk],#modem-info-block')
            .filter(n=>n.getClientRects().length);
        for (const n of tiles) {
            const name=n.dataset.widget||n.dataset.blk;
            const r=n.getBoundingClientRect();
            check(r.left>=-1 && r.right<=innerWidth+1 && r.width>0,'bounds '+name);
            for (const m of tiles) {
                if(n===m)continue;
                const z=m.getBoundingClientRect();
                check(r.left>=z.right||r.right<=z.left||r.top>=z.bottom||r.bottom<=z.top,'overlap '+name+' '+m.dataset.widget);
            }
            for(const box of n.querySelectorAll('.tg-db-net,.netpri-row,.tg-db-tools,.tg-db-port,.netpri-st,.tg-db-value,.tg-db-instrument,.tg-db-plan-info,.tg-db-rate,.tg-db-reboot,.tg-db-ttl,.tg-db-trial,.tg-collapse-inner,.cell-trial-form')){
                check(box.scrollWidth<=box.clientWidth+2,name+' overflow '+box.className+' '+box.scrollWidth+'/'+box.clientWidth);
            }
        }
    };
    if(innerWidth>=1100)location.hash='widgets';
    const oldLayout=JSON.stringify([['route',2],['ping',1],['speed',1],['services',1],['rsrp',1],['ant',2]]);
    if(innerWidth===1210)localStorage.setItem('5gmodem.widgets.v2',oldLayout);
    if(innerWidth===1000)localStorage.setItem('5gmodem.widgets.v3',JSON.stringify({
        rows:[['route',1],['speed',3],['rsrp',4],['ant',2]],known:['freq','cell','hist']}));
    const savedRows=()=>hostLayouts.pro.split(':')[1].split(',').map(s=>s.split('=')).filter(p=>+p[1])
        .map(([k,n])=>n==='1'?[k,.5,'half']:[k,+n/4]);
    const nb=E('div',{id:'nb-comp',style:'display:none'},E('h4',{},'Neighbour cells'));
    localStorage.setItem('5gm-blk-freq','0');
    localStorage.setItem('5gm-blk-hist','0');
    let bandLoads=0,historyOpens=0;
    window.bandsui={loadBands:()=>bandLoads++};
    onBlockExpand.hist=()=>historyOpens++;
    const controlBlock=collapsibleSection;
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
        E('td',{class:'td left tginfo-modesw'},['Перезапуск радио','Полная перезагрузка','Перезагрузка по питанию'].map((t,i)=>
            E('button',{id:['rb-radio-btn','rb-full-btn','btn-power-reboot'][i],
                class:'btn cbi-button '+(i===2?'cbi-button-negative':'cbi-button-remove')},t)))
    ])));
    reboot.id='modem-reboot-block';
    // The theme uses a horizontal flex group and offsets adjacent buttons.
    if(!L.env.desktop)document.head.append(E('style',{},
        '#rebootn .btn{display:inline-flex;align-items:center;justify-content:center;gap:8px}#rebootn .btn+.btn{margin-left:8px}'));
    // Some mobile themes turn every table into a flex column.
    if(innerWidth===780)document.head.append(E('style',{},'#modem-reboot-block table{flex-direction:column}'));
    const comparison=E('div',{id:'cell-trial'});
    const diversity=E('div',{id:'rxdiv-line'},'Receive diversity: on (2RX) · External antennas');
    const cell=controlBlock('cell','Cell / Signal Information',[
        E('table',{class:'table'},[
            E('tr',{class:'tr',id:'cidn'},[E('td',{},'Cell ID'),E('td',{id:'cid'},'000001')]),
            E('tr',{class:'tr'},[E('td',{},'MCC MNC'),E('td',{id:'mccmnc'},'001 01')]),
            ...['csqn','rssin','rsrpn','sinrn','rsrqn','rscpn','ection'].map(id=>
                E('tr',{class:'tr',id},[E('td',{},id),E('td',{},'—')])),
            E('tr',{class:'tr'},[E('td',{},'Primary'),E('td',{id:'pband'},'B7')])
        ]),nb,comparison,diversity]);
    const cellBody=cell.querySelector('.tg-collapse-inner');
    const freq=controlBlock('freq','Frequency management',E('table',{class:'table'},
        E('tr',{class:'tr'},[E('td',{},'4G'),E('td',{id:'bands-lte',class:'tginfo-modesw'},[1,3,7,8,20,28].map(n=>
            E('button',{class:'cbi-button','data-band':n},'B'+n)))])));
    const history=controlBlock('hist','History',E('div',{class:'tg-hist-grid'},
        E('div',{class:'tg-hist-card'},[E('b',{},'RSRP'),E('div',{class:'tg-hist-plot'})])));
    freq.querySelector('table').appendChild(E('tr',{id:'bandsactn'},E('td',{class:'tginfo-modesw'})));
    host.append(freq,ttl,reboot,cell,history);
    // Mount the real simple-mode controls.
    window.applySimpleVis=window.buildUpdBar=()=>{};
    buildSimpleUI();
    check(!get('#doctorn,#doctor-log'),'no repair action in Pro');
    if(L.env.desktop)ttl.style.display='none';

    netarrange.prepare(host);
    localStorage.setItem('5gm-mvtab','freq');
    const neutral=innerWidth===390 || innerWidth===780;
    if(neutral) hostLayouts.look='1:none-auto-auto-001';
    const beforeLayout=layoutRPC.length;
    const initialLayout=await dashboard.preloadLayout();
    mobileview.prepare(host,()=>false,initialLayout);
    check(modem.classList.contains('tg-db-ready'),'New modem card before first metrics tick');
    if(neutral){
        modem.dataset.modernRat='lte';
        check(!get('#phone').offsetHeight && getComputedStyle(modem).backgroundImage==='none' &&
            document.documentElement.dataset.tgTint==='none','first frame respects hidden fields and disabled tint');
        delete modem.dataset.modernRat;
    }
    netarrange.attach();
    const absent=L.env.desktop?{error:'no_modem'}:{error:'Device not found',onbus:'0'};
    const unplug=()=>mobileview.tick(absent);
    const checkOffline=()=>{
        check(get('.tg-db-switch button').offsetWidth && card('route') && card('ping') && card('speed'),
            'network editor without a modem');
        check(!card('rsrp') && !card('cell') && !card('freq') && !card('reboot') && !card('ttl') &&
            !get('.tg-db-modem-open'),'no stale readings or modem actions');
        check(all('.netpri-st').length===1 && all('[data-host]').length===np,'exactly one set of network controls');
    };
    // Both arrival orders: a missing modem can be reported before netpri is ready.
    const startWithoutModem=innerWidth<=1100;
    if(startWithoutModem){
        if(innerWidth>=1000)await flush();
        unplug();await flush();checkOffline();
        if(location.hash==='#widgets')check(get('.tg-db-edit'),'open from settings without a modem');
        else edit();
        const offlineToolbar=get('.tg-db-toolbar select');
        check(!offlineToolbar.querySelector('[value=rsrp]') && !get('.tg-db-create,.tg-db-templates'),
            'no radio-only options without a modem');
        tool('Gallery');
        check(get('[data-add=checks]') && get('[data-add=timeline]'),'network history is independent of the modem');
        get('[data-add=timeline]').click();
        unplug();mobileview.tick({error:'busy'});unplug();
        check(get('.tg-db-edit') && card('timeline') && card('timeline').querySelector('output').textContent,
            'repeated absent and busy responses keep the live editor');
        tool('Cancel');checkOffline();
    }
    // A previous Classic phone tab must not suppress the unified board.
    tick();await flush();tick();
    check(layoutRPC.slice(beforeLayout).filter(args=>args.length===1).length===1,'reuse the initial layout read');
    if(neutral){
        delete hostLayouts.look;
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    }
    check(localStorage.getItem('5gm-mvtab')==='freq' && !get('.tg-mv-tabs').offsetHeight &&
        get('.tg-db-grid').offsetHeight,'saved phone tab does not hide the grid');
    if(location.hash==='#widgets' && !startWithoutModem){
        check(get('.tg-db-edit'),'customize from appearance when the heading uses display contents');
        tool('Cancel');
    }
    check(card('route')&&card('ping')&&card('speed')&&!!card('services')===!!ns,'router widget switches');
    const checkDefaultStrip=()=>{
        const strip=get('.tg-db-strip');
        check(strip.classList.contains('tg-db-thin')&&!strip.querySelector('.tg-db-stack'),'compact network row by default');
        const handles=all('.tg-db-strip .tg-db-handle');
        check(handles.length===np+ns+2 && handles.every(b=>b.textContent==='x1'),'all initial network sizes are x1');
    };
    const checkOpen=()=>{
        for(const section of [freq,cell,history,reboot,ttl]){
            section.querySelector('h3').click();
            check(section.querySelector('.tg-collapse.open') && !section.querySelector('.tg-block-chevron').offsetWidth,
                'fixed widget heading '+section.dataset.blk);
        }
        check(blockExpanded('freq') && localStorage.getItem('5gm-blk-freq')==='0','New loads bands despite Classic choice');
    };
    checkOpen();
    const checkSensors=()=>{
        const temp=get('#tempn'), chips=E('div',{class:'tginfo-temps'});
        temp.parentNode.append(chips);
        networkcard.paintTemperatures(E,_,chips,temp,
            'md_3g=40 md_4g=40 md_5g=40 md_rf=41 ltepa_ntc=43 nrpa_ntc=42 rf_ntc=43 soc_max=40 dramc=37 soc_dram_ntc=39 pmic_vcore=43 pmic_vproc=40',true);
        temp.classList.add('tg-sensors-open');
        const pop=temp.querySelector('.tg-tpop'), bounds=pop.getBoundingClientRect();
        check(bounds.width>0 && bounds.left>=0 && bounds.right<=innerWidth,'sensors fit screen '+bounds.left+'..'+bounds.right);
        const bottom=Math.min(innerHeight,bounds.bottom);
        let covered=0;
        for(let y=bounds.top+8;y<bottom-5;y+=12)for(let x=bounds.left+8;x<bounds.right-8;x+=16){
            const stack=document.elementsFromPoint(x,y);
            if(stack.some(node=>node.closest('.tg-db-card'))){
                covered++;
                check(pop.contains(stack[0]),'sensor popup behind '+stack[0].className);
            }
        }
        check(covered>0,'sensors overlap the widget grid');
        temp.classList.remove('tg-sensors-open');
        check(!pop.offsetHeight,'closing restores interaction');
        networkcard.paintTemperatures(E,_,chips,temp,'',true);
        chips.remove();
    };
    checkSensors();
    {
        const original={...sample}, cid=get('#cid');
        Object.assign(sample,{pci:0,earfcn:2850,s1pci:417,s1earfcn:1625});
        tick();
        const fact=k=>get('.tg-db-cell [data-fact="'+k+'"]');
        const cc=id=>get('.tg-db-cell-menu [data-carrier="'+id+'"]');
        check(fact('band').textContent.includes('B7') && fact('pci').lastChild.textContent==='0' &&
            fact('channel').lastChild.textContent==='2850' && cid.offsetHeight && !get('#pband').offsetHeight,
            'split serving facts, no duplicate primary row '+[fact('band').textContent,fact('pci').lastChild.textContent,fact('channel').lastChild.textContent,cid.offsetHeight,get('#pband').offsetHeight]);
        cc(1).click();
        check(!cid.offsetHeight && !get('#mccmnc').offsetHeight && !get('#csqn').offsetHeight &&
            fact('band').lastChild.textContent==='B3' && fact('channel').lastChild.textContent==='1625' &&
            fact('rsrp').textContent.includes('92') && fact('bw').textContent.includes('15'),'independent SCC facts');
        check(fact('channel').lastChild.classList.contains('tg-private-field') &&
            fact('pci').lastChild.classList.contains('tg-private-field'),'cell identifiers participate in privacy');
        sample.s1band='n78 @ 80 MHz'; sample.s1earfcn=640000; delete sample.s1pci;
        tick();
        check(fact('channel').firstChild.textContent==='NR-ARFCN' && !fact('pci').offsetHeight,'never borrow PCC PCI for NR');
        sample.s1state='deactivated';tick();
        check(!cc(1) && cid.offsetHeight && fact('band').lastChild.textContent==='B7','return to PCC on deactivation');
        for(const k of Object.keys(sample))if(!(k in original))delete sample[k];
        Object.assign(sample,original);tick();
        get('.tg-db-pick-fields').click();
        const pick=get('.tg-db-fields [data-field="cid"]');
        check(pick && pick.offsetWidth && pick.getAttribute('aria-pressed')==='true','field selector opens directly');
        pick.click();
        check(!cid.offsetHeight && get('#cid')===cid && !get('#pband').offsetHeight,'native field hidden in preview');
        get('.tg-db-undo').click();
        check(cid.offsetHeight,'undo field change');
        tool('Cancel');
        check(cid.offsetHeight && all('[data-fact="band"]').length===1,'one group after editor closes');
    }
    {
        const original=JSON.stringify(hostLayouts), btn=v=>get('.tg-db-modem-picks [value="'+v+'"]');
        modem.dataset.modernRat='lte';
        const status=get('#sim'), originalColor=getComputedStyle(modem).backgroundImage;
        const slots=E('div',{class:'tginfo-simslot',id:'simslotn'},[
            E('button',{class:'cbi-button tg-current'},'SIM 1'),
            E('button',{class:'cbi-button'},'SIM 2'),
            E('button',{class:'cbi-button tg-slot-empty',disabled:true},'eSIM')
        ]);
        const simRow=E('div',{class:'tginfo-simslot-row'},slots);
        get('.tginfo-right').prepend(simRow);
        if(innerWidth<=700) {
            slots.classList.add('tg-slot-pending');
            slots.style.display='none';
            const reserved=modem.offsetHeight;
            check(!slots.offsetHeight && simRow.offsetHeight>=50,'reserve space only, no cached SIM buttons');
            slots.classList.remove('tg-slot-pending');
            slots.style.display='';
            if(innerWidth===390)check(modem.offsetHeight===reserved,'stable phone card when SIM controls arrive');
        }
        const tones=()=>['.tg-conn-rx','.tg-conn-tx','.tg-conn-speed > span:first-child','.tg-conn-speed > span:last-child']
            .map(sel=>getComputedStyle(conn.querySelector(sel)).color);
        const shape=()=>[...slots.children].map(b=>{
            const s=getComputedStyle(b);
            return [s.borderLeftWidth,s.borderLeftStyle,s.borderRadius,s.fontSize,s.fontWeight,s.padding,s.boxShadow,s.color].join('/');
        }).join();
        const softShape=shape();
        const softColors=tones();
        edit();
        const handle=modem.querySelector('.tg-db-modem-open');
        check(handle && slots.closest('[inert]') && !get('.tg-db-modem-options') && handle.getAttribute('aria-haspopup')==='dialog','fixed modem editor badge');
        handle.click();
        const dialog=get('dialog.tg-db-tools');
        check(dialog && dialog.contains(btn('phone')) && dialog.contains(document.activeElement) &&
            dialog.scrollWidth<=dialog.clientWidth+1 && !dialog.querySelector('[title="Remove widget"]') &&
            handle.getAttribute('aria-expanded')==='true','same popover for fixed modem');
        dialog.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
        check(!get('.tg-db-tools') && document.activeElement===handle,'modem editor restores focus');
        handle.click();
        check(btn('phone').offsetWidth && btn('phone').getAttribute('aria-pressed')==='true','modem options in editor');
        btn('full').click();
        const lightness=rgb=>rgb.match(/\d+/g).slice(0,3).reduce((sum,c,i)=>{
            const x=c/255, v=x<=0.04045?x/12.92:((x+.055)/1.055)**2.4;
            return sum+[.2126,.7152,.0722][i]*v;
        },.05);
        for(const color of ['auto','blue','purple','rose','green']){
            btn(color).click();
            const fills=getComputedStyle(modem).backgroundImage.match(/rgb\([^)]+\)/g), colors=tones();
            check(fills.length===3 && colors[0]!==colors[1] && colors[0]===colors[2] && colors[1]===colors[3] &&
                colors.every(c=>fills.every(bg=>lightness(c)/lightness(bg)>=4.5)),'readable traffic and speed on '+color);
        }
        check(softShape===shape(),'solid SIM fills preserve theme button styles');
        check(getComputedStyle(get('.tg-ip-stack > summary')).cursor==='pointer','IPv6 disclosure is clickable');
        const fills=[...slots.children].map(b=>getComputedStyle(b).backgroundColor);
        check(fills[0]!==fills[1] && [...slots.children].every((b,i)=>{
            const fg=lightness(getComputedStyle(b).color),bg=lightness(fills[i]);
            return !fills[i].includes('rgba') && Math.max(fg,bg)/Math.min(fg,bg)>=4.5;
        }) && getComputedStyle(slots.lastChild).borderStyle==='dashed','selected, available and empty slots on vivid background');
        btn('phone').click();btn('ip').click();
        check(!get('#phone').offsetHeight && !get('.tg-ip-stack').offsetHeight && status.offsetHeight &&
            getComputedStyle(modem).getPropertyValue('--tg-radio').trim()==='17, 146, 97' &&
            getComputedStyle(modem).backgroundImage.includes('gradient') && getComputedStyle(modem).backgroundImage!==originalColor,'color and selective visibility preview');
        get('.tg-db-undo').click();
        check(get('.tg-ip-stack').offsetHeight && !get('#phone').offsetHeight,'per-field appearance undo');
        btn('none').click();
        check(!btn('blue').offsetHeight && getComputedStyle(modem).backgroundImage==='none','neutral background');
        tool('Cancel');
        check(!get('.tg-db-modem-open,.tg-db-tools') && tones().join()===softColors.join() &&
            get('#phone').offsetHeight && originalColor===getComputedStyle(modem).backgroundImage &&
            original===JSON.stringify(hostLayouts),'revert unsaved appearance');
        check(!slots.closest('[inert]'),'restore keyboard access to SIM buttons');
        simRow.remove();
        delete modem.dataset.modernRat;
    }
    const sampleMetrics={rat:'lte',values:{csq:19,rsrp:-92,rssi:-72,rsrq:-12,sinr:14,rscp:-89,ecio:-8}};
    const cellRow=k=>get(k==='ecio'?'#ection':'#'+k+'n').lastElementChild;
    const paintReading=(k,proton)=>{
        const pg=networkcard.metricBarEl(E,k,proton);
        cellRow(k).replaceChildren(pg);
        networkcard.paintMetric(E,_,pg,sampleMetrics,k);
        return pg;
    };
    for(const [k] of networkcard.METRICS)paintReading(k,false);
    const checkReadings=()=>{
        check(get('#csqn').offsetHeight,'CSQ stays in the cell details');
        for(const k of ['rsrp','rsrq','rssi','sinr','rscp','ecio']){
            const row=get(k==='ecio'?'#ection':'#'+k+'n');
            check(!!row.offsetHeight===!card(k),'show exactly one serving cell reading for '+k);
        }
    };
    checkReadings();
    check(!cellRow('csq').querySelector('.tg-cell-scale'),'default CSQ is smooth');
    edit();setStyle('cell','bars');
    for(const proton of [true,false]){
        for(const [k] of networkcard.METRICS){
            const pg=paintReading(k,proton), td=cellRow(k), track=td.querySelector('.tg-cell-scale');
            const value=sampleMetrics.values[k], pct=networkcard.qualPct(k,value,['rscp','ecio'].includes(k)?'umts':'lte');
            check(track && track.children.length===20 && track.querySelectorAll('.tg-db-lit').length===Math.round(pct/5),
                'serving cell segments '+k+' '+proton);
            if(k!=='csq')continue;
            pg.removeAttribute('title');
            checkSegments(track,pct,'CSQ '+proton);
            check(!pg.firstElementChild.offsetHeight && (proton?getComputedStyle(pg,'::after').content.includes('19'):
                pg.querySelector('.tg-mbar-v').textContent.includes('19')),'one CSQ meter with its reading');
            for(const csq of [0,31,24,9]){
                networkcard.paintMetric(E,_,pg,{rat:'lte',values:{csq}},k);
                check(track===td.querySelector('.tg-cell-scale'),'reuse the CSQ meter');
                checkSegments(track,networkcard.qualPct(k,csq,'lte'),'CSQ '+csq);
            }
            networkcard.paintMetric(E,_,pg,{values:{}},k);
            check(!td.querySelector('.tg-cell-scale'),'missing CSQ removes the old segments');
            networkcard.paintMetric(E,_,pg,sampleMetrics,k);
        }
    }
    size('cell','x8');geometry();size('cell','x16');geometry();
    setStyle('cell','smooth');
    check(!cellRow('csq').querySelector('.tg-cell-scale') && get('#csq .tg-mbar-t').offsetHeight,'restore smooth CSQ in editor');
    tool('Cancel');
    if(innerWidth===1360 || innerWidth===1160){
        edit();openTools(card('rsrp')).querySelector('[title="Remove widget"]').click();
        checkReadings();tool('Cancel');checkReadings();
        const previous={...sample};
        Object.assign(sample,{path:'1-2',rscp:-83,ecio:-9});
        delete sample.rssi;delete sample.sinr;tick();checkReadings();
        delete sample.rscp;delete sample.ecio;Object.assign(sample,previous);tick();checkReadings();
    }
    const historyLast=()=>card('hist')===get('.tg-db-grid').lastElementChild;
    check(historyLast(),'history ends the initial grid');
    sample.neighbors=[{age:1,pci:12,earfcn:3000}];
    nb.style.display='';
    tick();
    check(card('neighbors') && card('neighbors').contains(nb) && all('#nb-comp').length===1,'new and migrated layouts get one live neighbour table');
    check(historyLast(),'new neighbours go before history');
    edit();size('neighbors','x8');geometry();size('neighbors','x16');geometry();
    for(const proton of [true,false]){
        setStyle('neighbors','bars');
        const td=E('td',{class:'td','data-m':'rsrp','data-l':'RSRP'});
        const table=E('table',{id:'nb-table'},E('tr',{class:'tr nb-row'},[
            ...Array.from({length:4},()=>E('td',{class:'td'})),td]));
        nb.appendChild(table);
        networkcard.paintMetricCell(E,td,'rsrp',-89,null,'lte',null,proton);
        const scale=td.querySelector('.tg-cell-scale');
        check(scale.offsetHeight && scale.children.length===10 && scale.querySelectorAll('.tg-db-lit').length===
            Math.round(networkcard.qualPct('rsrp',-89,'lte')/10),'whole neighbouring cell segments');
        networkcard.paintMetricCell(E,td,'rsrp','-',null,'lte',null,proton);
        check(!td.querySelector('.tg-cell-scale'),'drop stale meter');
        const pg=paintReading('csq',proton);
        for(const [choice,style] of [['ring','ring'],['value','value'],['smooth','smooth'],['','ring'],['','value']]){
            if(choice || style==='ring'){
                setStyle('cell',choice);
                setStyle('neighbors',choice);
            }
            if(!choice && style==='ring'){
                get('.tg-db-tool-head button').click();
            }
            if(!choice)get('.tg-db-meter-default [value='+style+']').click();
            networkcard.paintMetricCell(E,td,'rsrp',-89,null,'lte',null,proton);
            networkcard.paintMetric(E,_,pg,sampleMetrics,'csq');
            tick();
            for(const target of [cellRow('csq'),td]){
                const bar=target.querySelector('.metric-bar,.tg-mbar-t,.cbi-progressbar > div');
                const rings=target.querySelectorAll('.tg-db-orbit');
                check(!!bar.offsetHeight===(style==='smooth'),'native track visibility '+[style,choice,proton,target===td]);
                check(rings.length===(style==='ring'?1:0) && (!rings.length || rings[0].offsetHeight),
                    'CSQ and neighbouring cell follow the selected meter after a poll '+style);
            }
        }
        get('.tg-db-meter-default [value=auto]').click();
        table.remove();
    }
    tool('Cancel');
    sample.neighbors=[];
    nb.style.display='none';
    tick();
    check(!card('neighbors') && host.contains(nb),'restore neighbour table on a modem without measurements');
    {
        const radio=card('ant');
        check(radio.contains(diversity) && all('#rxdiv-line').length===1, 'diversity note stays with antennas');
        check(card('reboot').contains(reboot) && !!card('ttl')===!L.env.desktop,'native controls share the grid');
        const rb=card('reboot').getBoundingClientRect();
        if(innerWidth>=981 && !L.env.desktop && innerWidth!==1210){
            const tb=card('ttl').getBoundingClientRect();
            check(Math.abs(rb.top-tb.top)<1 && Math.abs(rb.bottom-tb.bottom)<1 && Math.abs(rb.width-tb.width)<1,'TTL and restart match');
        }
        if(L.env.desktop && innerWidth<=980)check(Math.abs(rb.width-host.clientWidth)<2,'lone restart fills available width');
        if(L.env.desktop && innerWidth>980){
            const peers=['ant','carriers','reboot'].map(k=>card(k));
            check(peers.every(c=>c.classList.contains('tg-db-flow')) &&
                peers.filter(c=>c.style.getPropertyValue('--form-depth')==='2').length===1,
                'longer radio widget shares its side with two shorter peers');
            geometry();
        }
        const requests=[];
        class Check {
            render(){return E('input',{type:'checkbox',class:'cbi-checkbox'});}
            isChecked(){return false;}
        }
        class Mode {
            render(){return E('select',{class:'cbi-dropdown'},E('option',{},'Prefer with fallback'));}
            getValue(){return 'scan';}
        }
        const trial=new Function('mutil','ui','ctx','execW','L','E','_',
            'var _supportsBoth=true,_earfcnOnly=false,_trialMask=true,_trialWritable=true;'+trialSource+';return trialTick;')(
            mutil,{Checkbox:Check,Dropdown:Mode},{pagePath:()=>sample.path},async (bin,args)=>{
                requests.push(args.join(' '));return {code:0,stdout:'done\n1900 0 yes 1900 0 -87 14 42 21 9 1700000000'};
            },L,E,t=>t);
        check(!card('trial'),'no tile for unsupported comparison');
        edit();size('reboot','x16');
        trial({...sample,earfcn:1900,pci:0});await flush();
        check(card('trial') && card('reboot').dataset.span==='4','late trial respects ongoing size edits');
        check(historyLast(),'late comparison stays above history while editing');
        setStyle('trial','bars');
        const reading=E('td',{},'14');
        card('trial').appendChild(reading);
        mutil.trialScale(reading,'sinr',14);
        mutil.refreshCellScale(reading);
        check(reading.querySelectorAll('.tg-cell-scale > i').length===10 && reading.textContent==='14','whole comparison segments');
        reading.remove();
        setStyle('trial','');
        openTools(card('trial')).querySelector('[title="Remove widget"]').click();
        tick();
        check(!card('trial'),'a removed comparison stays removed during editing');
        tool('Cancel');
        check([freq,cell,history].every(n=>card(n.dataset.blk)?.contains(n)), 'large controls are part of the default grid');
        check(historyLast(),'comparison goes before history in the default grid');
        const choice=comparison.querySelector('.trial-buttons button');
        const options=comparison.querySelector('.trial-options'), extra=comparison.querySelector('.trial-extra');
        const report=comparison.querySelector('.trial-report'), flag=comparison.querySelector('.trial-flag');
        check(choice.dataset.trialInfo==='B7 · -87 dBm' && !extra.offsetHeight && !flag.offsetHeight &&
            options.offsetWidth && comparison.querySelector('.trial-method').offsetHeight,'tile info and compact method');
        check(report.querySelector('td[data-column="SINR"]') && report.scrollWidth<=report.clientWidth+1,
            'trial values fit in responsive result cards');
        options.click();
        check(extra.offsetHeight && flag.offsetHeight,'advanced trial controls including rollback');
        flag.querySelector('input').checked=true;options.click();
        check(!extra.offsetHeight && flag.offsetHeight,'enabled trial options never concealed');
        flag.querySelector('input').checked=false;
        if(!L.env.desktop)get('#ttl4in').value='67';
        const rebootAction=get('#rebootn button');
        choice.click();
        check(card('trial').contains(choice) && choice.getAttribute('aria-pressed')==='true','native trial choice');
        edit();
        for(const node of [cell,freq,history]){
            const k=node.dataset.blk;
            check(!get('.tg-db-toolbar select option[value="'+k+'"]'),'already on board '+k);
            openTools(card(k)).querySelector('[title="Remove widget"]').click();
            check(!card(k) && !node.offsetHeight,'hidden section has no second copy '+k);
            const picker=get('.tg-db-toolbar select');
            picker.value=k;picker.dispatchEvent(new Event('change'));
            check(card(k).contains(node) && card('trial').contains(choice) && card('ant').contains(diversity),'move live section '+k);
            const layouts=new Map();
            for(const span of ['x8','x16']){
                size(k,span);geometry();distinctSizes(card(k),span,layouts);
                check(!openTools(card(k)).querySelector('.tg-db-heights'),'form controls height '+k);
            }
        }
        size('trial','x8');geometry();size('trial','x16');geometry();
        const restartLayout=label=>{
            size('reboot',label);geometry();
            const panel=card('reboot'), group=panel.querySelector('#rebootn .tginfo-modesw');
            const note=get('.tg-db-width-note');
            const bars=all('.tg-db-widths button').map(b=>getComputedStyle(b,'::after').backgroundImage);
            check(bars[0].includes('12.5%') && bars[1].includes('25%') && bars[2].includes('50%') && bars[3].includes('100%'),'show requested half and full widths');
            const filled=panel.offsetWidth>=panel.parentNode.clientWidth-1;
            check(!!note.offsetHeight===(label==='x8' && filled),'width feedback for restart '+label);
            const buttons=[...group.querySelectorAll('button')];
            for(const count of [3,2,1]){
                buttons.forEach((b,i)=>b.style.display=i<count?'':'none');
                const visible=buttons.filter(b=>b.offsetWidth);
                const row=getComputedStyle(group).gridAutoFlow==='row';
                const compact=label==='x8';
                const rect=visible[0].getBoundingClientRect();
                check(visible.length===count && group.scrollWidth<=group.clientWidth+1,'respect modem capabilities');
                for(const b of visible){
                    const r=b.getBoundingClientRect(), range=document.createRange(), icon=getComputedStyle(b,'::before');
                    range.selectNodeContents(b);
                    const caption=range.getBoundingClientRect();
                    const powerRow=compact && row && b===buttons[2];
                    check(powerRow ? r.top>=rect.bottom && Math.abs(r.width-group.clientWidth)<1 :
                        Math.abs(r.width-rect.width)<1 && (row&&!compact?r.left===rect.left:r.top===rect.top),
                        'equal action tracks '+label);
                    check(r.height>=44 && b.scrollWidth<=b.clientWidth+1 && b.scrollHeight<=b.clientHeight+1,'action tap target '+label);
                    check(icon.width==='21px' && icon.margin==='0px' && getComputedStyle(b).display==='grid','fixed icon size without theme offsets');
                    if(compact && !powerRow)check(caption.top>r.top+28 && Math.abs(caption.left+caption.right-r.left-r.right)<3,
                        'center caption under icon '+b.id);
                    else check(caption.left>r.left+26 && Math.abs(caption.top+caption.bottom-r.top-r.bottom)<4,
                        'caption next to icon '+b.id);
                }
            }
            buttons.forEach(b=>b.style.display='');
        };
        restartLayout('x16');restartLayout('x8');
        if(!L.env.desktop){size('ttl','x16');geometry();size('ttl','x8');}
        tool('Cancel');
        check([freq,cell,history].every(n=>card(n.dataset.blk)?.contains(n)),'cancel restores unified grid');
        check(choice.isConnected && choice.getAttribute('aria-pressed')==='true' && card('trial').contains(choice) &&
            all('#cell-trial').length===1 && requests.join()==='celltrial status','resizing preserves trial without side effects');
        check(rebootAction===get('#rebootn button') && (L.env.desktop || get('#ttl4in').value==='67'),
            'preserve restart buttons and unsaved TTL when moving widgets');
        // Use the real forms and a mixed row. Preview and opening controls
        // must never press a modem button or save the temporary expansion.
        const oldPro=hostLayouts.pro, beforeRpc=writes.length;
        sample.neighbors=[{serving:true,band:'B7',rsrp:-87},{band:'B3',rsrp:-92},{band:'B7',rsrp:-99}];
        nb.style.display='';tick();
        const keys=['cell','neighbors','freq','trial','reboot','carriers','hist'].concat(L.env.desktop?[]:['ttl']);
        edit();
        for(const k of keys){
            check(widths(card(k)).map(n=>n.textContent).join()==='x2,x4,x8,x16','control sizes '+k);
            for(const w of ['x2','x4']){
                size(k,w);
                const open=card(k).querySelector('.tg-db-mini');
                check(open && open.inert && open.offsetHeight>=44 && !card(k).querySelector('.tg-db-mini-close').offsetWidth,
                    'readonly compact control preview '+k+' '+w);
                if(innerWidth<=700){
                    const tile=card(k), handle=tile.querySelector('.tg-db-handle').getBoundingClientRect();
                    check(getComputedStyle(tile).marginTop==='0px' && handle.top>=tile.getBoundingClientRect().top &&
                        handle.bottom<=open.getBoundingClientRect().top+1,'size control fits in its own card '+k);
                }
                check(open.scrollWidth<=open.clientWidth+1,'compact summary fits '+k+' '+w);
            }
        }
        tool('Cancel');
        const compact='22:cell=4,neighbors=2,trial=4,freq=4,reboot=2,carriers=4,ttl=2,hist=4,chart=2,stack=4-cycle,compare=4-cells,rsrp=4,sinr=4,time=4,temp=4';
        keys.push('chart','stack','compare');
        hostLayouts.pro=compact;
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        geometry();
        check(card('stack').querySelector('.tg-db-mini > .tg-db-pages .current') &&
            card('compare').querySelector('.tg-db-mini > svg'),'compact stack and comparison keep indicators');
        const ttlInput=get('#ttl4in');
        if(!L.env.desktop){
            check(card('ttl').querySelector('.tg-db-mini-value').textContent.includes('67'),'existing TTL draft');
        }else check(!card('ttl'),'Web keeps TTL hidden');
        check(card('hist').querySelector('.tg-db-mini-plot') && !card('chart').querySelector('.tg-db-mini-plot'),
            'history x4 and chart x2 have different summaries');
        check(card('carriers').querySelector('.tg-db-mini-tags').textContent.includes('B'),'band in carriers preview');
        const bandButton=freq.querySelector('[data-band]'), bandState=bandButton.getAttribute('aria-pressed');
        check(card('freq').querySelector('.tg-db-mini-value').textContent.endsWith('/6'),'actual LTE mask count in preview');
        const near=card('neighbors').querySelector('.tg-db-mini');
        check(near.querySelector('.tg-db-mini-value').textContent==='2' && near.textContent.includes('92 dBm'),
            'exclude serving cell from neighbour preview');
        check(card('trial').querySelector('.tg-db-mini-value').textContent==='1/1','pending cell selection in preview');
        const neighbors=sample.neighbors;
        const kept=E('table',{},[E('tr',{class:'nb-row'},[E('td'),E('td',{},'B3'),
            E('td',{'data-m':'rsrp'},E('div',{'data-tg-reading':'-96'}))])]);
        nb.appendChild(kept);nb.dataset.hadata='1';sample.neighbors=[];tick();
        check(near.querySelector('.tg-db-mini-value').textContent==='1' && near.textContent.includes('96 dBm'),
            'retain the same measurements as the native table on a missed poll');
        kept.querySelector('.nb-row').classList.add('nb-serving');tick();
        check(near.querySelector('.tg-db-mini-value').textContent==='0' && !near.textContent.includes('96 dBm'),
            'retained serving cell alone counts as zero neighbours');
        kept.remove();delete nb.dataset.hadata;sample.neighbors=neighbors;tick();
        for(const k of keys){
            const tile=card(k), open=tile.querySelector('.tg-db-mini'), close=tile.querySelector('.tg-db-mini-close');
            const original=tile.dataset.span;
            check(!open.inert && open.offsetWidth && !close.offsetWidth,'live summary '+k);
            open.click();geometry();
            check(!open.offsetWidth && close.offsetWidth && Math.abs(tile.offsetWidth-tile.parentNode.clientWidth)<2 &&
                tile.querySelector('.tg-db-brief-body').offsetHeight,'details open on own row '+k);
            check(document.activeElement===close && close.nextElementSibling.id===open.getAttribute('aria-controls'),
                'keyboard focus precedes the form '+k);
            if(k==='compare') check(tile.querySelector('.tg-db-compare > svg'),'comparison chart restored in details');
            if(k==='stack') check(tile.querySelector('.tg-db-deck > .tg-db-pages .current'),'stack page preserved in details');
            close.click();
            check(document.activeElement===open,'restore focus to summary '+k);
            check(tile.dataset.span===original && open.offsetWidth && !close.offsetWidth,'restore size '+k);
        }
        if(!L.env.desktop) check(ttlInput===get('#ttl4in') && ttlInput.value==='67','TTL override draft preserved');
        check(rebootAction===get('#rebootn button') && choice.getAttribute('aria-pressed')==='true' &&
            bandButton===freq.querySelector('[data-band]') && bandState===bandButton.getAttribute('aria-pressed') &&
            writes.length===beforeRpc && hostLayouts.pro===compact && requests.join()==='celltrial status',
            'native state unchanged after peeking at compact controls');
        const stopTrial=comparison.querySelector('.trial-actions .cbi-button-reset');
        stopTrial.style.display='';await flush();
        check(card('trial').querySelector('.tg-db-mini-stop').offsetHeight,'running trial keeps restore accessible');
        stopTrial.style.display='none';await flush();
        check(!card('trial').querySelector('.tg-db-mini-stop').offsetHeight,'hide inactive trial stop');
        sample.neighbors=[];nb.style.display='none';
        hostLayouts.pro=oldPro;
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        comparison.replaceChildren();await flush();
        check(!card('trial') && host.contains(comparison),'remove unavailable comparison');
        reboot.style.display='none';await flush();
        check(!card('reboot') && host.contains(reboot),'no blank restart widget on unsupported modems');
        reboot.style.display='';await flush();
        check(card('reboot').contains(reboot),'native restart returns');
    }
    const toolsRect=toolbar();
    check(get('.tg-view-context #tg-updbar')&&get('.tg-view-context .tg-arr-open')&&
        get('.tg-view-context .tg-db-switch button'),'grouped Network actions');
    check(!get('.tg-simple-toggle'),'no duplicate control row in Network');
    check(!get('.tg-arr-open').offsetHeight && get('.tg-db-head').offsetHeight,'one visible editor in New');
    edit();
    if(innerWidth>=981&&!L.env.desktop&&innerWidth!==1210){
        openTools(card('freq')).querySelector('[title="Move earlier"]').click();
        check(card('freq').getBoundingClientRect().bottom<=card('reboot').getBoundingClientRect().top,
            'wide widget stays ahead of narrower card after move');
        openTools(card('freq')).querySelector('[title="Move later"]').click();
    }
    if(innerWidth<=700){
        const actions=all('.tg-db-toolbar > button');
        check(actions.length===4 && actions.every(b=>b.offsetTop===actions[0].offsetTop && b.offsetHeight>=36),
            'mobile editor actions share one row');
        check(get('.tg-db-toolbar select').offsetWidth<=host.clientWidth,'picker fits mobile');
    }
    const previous=card('hist').previousElementSibling;
    openTools(card('hist')).querySelector('[title="Move earlier"]').click();
    check(card('hist').nextElementSibling?.dataset.widget===previous.dataset.widget,'move history');
    openTools(card('route')).querySelector('[title="Move later"]').click();
    check(!card('route').classList.contains('tg-db-pinned') && card('route').previousElementSibling,'explicit priority move');
    geometry();
    tool('Cancel');
    if (innerWidth===1050 || innerWidth===1280) {
        const signal=all('[data-widget=rsrp],[data-widget=rsrq],[data-widget=sinr]');
        check(signal.reduce((width,n)=>width+Number(n.dataset.span),0)===4,'partial signal row spans grid');
    }
    if(innerWidth===1000) {
        edit();
        check(card('route').querySelector('.tg-db-handle').textContent==='x2' &&
            card('speed').querySelector('.tg-db-handle').textContent==='x12' &&
            all('.tg-db-strip [data-tile] .tg-db-handle').every(b=>b.textContent==='x1'),
            'preserve imported sizes and add new destinations at x1');
        tool('Cancel');
    } else if(innerWidth!==1210) {
        edit();
        checkDefaultStrip();
        openTools(card('speed')).querySelector('[title="Remove widget"]').click();
        const picker=get('.tg-db-toolbar select');
        picker.value='speed';picker.dispatchEvent(new Event('change'));
        check(card('speed').querySelector('.tg-db-handle').textContent==='x1','re-added speed test starts compact');
        tool('Cancel');
    }
    if(innerWidth!==1210) {
        // Exercise the previous full-height layout as an explicit user choice.
        edit();
        size('route','x2');
        size('speed','x2');
        for(const key of all('.tg-db-strip [data-tile]').map(n=>n.dataset.tile)){
            widths(get('[data-tile="'+key+'"]')).find(b=>b.textContent==='x2').click();
        }
        tool('Save');await flush();tick();
        check(!get('.tg-db-thin')&&hostLayouts.pro.includes('route=4,')&&hostLayouts.pro.includes('speed=2'),
            'full-height choices survive saving in the shared format');
    }
    check(all('.netpri-st').length===1 && all('[data-host]').length===np && all('[data-svc],.netpri-ssclash').length===ns && all('.tg-uplink').length===links.length,'exactly one copy of actions');
    for (const tile of all('[data-svc],[data-host],.netpri-ssclash')) {
        const style=getComputedStyle(tile);
        check(style.borderTopWidth==='1px'&&style.borderRightWidth==='1px'&&style.borderBottomWidth==='1px'&&style.borderLeftWidth==='1px','individual borders');
        check(tile.offsetHeight<=(innerWidth>=981 ? 165 : 110),'compact tiles '+tile.offsetHeight+' '+tile.className);
        check(Math.abs(tile.offsetHeight-tile.closest('.tg-db-card').offsetHeight)<2,'button fills its widget');
    }
    check(get('.netpri-st .netpri-sub').offsetHeight>0,'visible speed service name');
    const pinned=()=>{
        const route=card('route').getBoundingClientRect(), modem=get('#modem-info-block').getBoundingClientRect();
        const header=get('.tg-db-head').getBoundingClientRect(), first=card('ping').getBoundingClientRect();
        const gridRect=get('.tg-db-grid').getBoundingClientRect();
        check(Math.abs(gridRect.left-modem.left)<1 && Math.abs(gridRect.width-modem.width)<1,'full width modem');
        const bar=get('.tg-db-strip').getBoundingClientRect(), title=get('.tg-db-strip-title').getBoundingClientRect();
        check(header.bottom<=bar.top+1 && bar.bottom<=modem.top+1 && modem.bottom<=gridRect.top+1,
            'network actions above modem and readings below');
        check(Math.abs(route.left-gridRect.left)<1 && route.top>=title.bottom-1 && first.top>=route.top-1,
            'priorities start the strip below its heading');
        if(innerWidth>=981) {
            const grid=get('.tg-db-grid'),gap=parseFloat(getComputedStyle(grid).columnGap);
            const column=(grid.getBoundingClientRect().width+gap)/8;
            if(first.top<route.bottom-1)check(first.left-route.right>=26,'separate uplink and check groups');
            for(const tile of all('.tg-db-grid > .tg-db-card')){
                const r=tile.getBoundingClientRect();
                const tracks=(r.width+gap)/column;
                check(Math.abs(tracks-Math.round(tracks))<0.02 && tracks>=Number(tile.dataset.span)*2-.02,
                    'size follows grid and respects requested minimum '+tile.dataset.widget);
                const x=(r.left-modem.left)/column;
                check(Math.abs(x-Math.round(x))<0.02,'aligned start '+tile.dataset.widget);
            }
        } else check(Math.abs(route.width-modem.width)<1 && first.top>=route.bottom-1,'stack on narrow screens');
    };
    pinned();
    const checkArrows=()=>{
        const cards=all('.tg-uplink').map(n=>n.getBoundingClientRect());
        const arrows=all('.tg-route-arrow');
        check(arrows.length===cards.length-1,'one arrow per gap');
        arrows.forEach((arrow,i)=>{
            const a=arrow.getBoundingClientRect(), left=cards[i], right=cards[i+1];
            check(arrow.getAttribute('aria-hidden')==='true' && getComputedStyle(arrow).pointerEvents==='none',
                'arrows have no actions');
            const space=right.top>=left.bottom ? [a.top-left.bottom,right.top-a.bottom] :
                [a.left-left.right,right.left-a.right];
            check(a.width>=14 && getComputedStyle(arrow).visibility==='visible' &&
                Math.min(...space)>=1 && Math.abs(space[0]-space[1])<=2,
                'arrow sits in the gap '+innerWidth+' '+arrow.outerHTML+' '+JSON.stringify([left,a,right]));
        });
    };
    check(!!received && received.some(row=>row.iface==='net0'),'modem receives current priority snapshot');
    await flush();checkArrows();
    if(innerWidth>=981 && innerWidth!==1210) {
        const uplinks=all('.tg-uplink').map(e=>e.getBoundingClientRect());
        check(uplinks.every(r=>Math.abs(r.top-uplinks[0].top)<1),'horizontal priorities');
        check(card('ping').offsetHeight<100 && card('route').offsetHeight<100,'compact like Classic');
        for (const tile of all('.tg-db-strip > [data-tile]')) {
            check(tile.offsetWidth <= (tile.dataset.widget==='ping'?118:134),'short desktop checks');
            const caption=tile.querySelector('.netpri-sub');
            if(tile.dataset.widget==='ping')check(caption.offsetHeight && caption.textContent==='Status',
                'same status caption as Classic');
        }
        if(innerWidth===1360){
            // Two uplinks, two hosts, two services and the speed test in one row.
            // The file fixture has no hostname for the SSClash profile line.
            const profile=get('.tg-db-strip [data-sscprofile]');
            if(profile && !profile.textContent)profile.textContent='example.yaml';
            const rows=btn=>['.netpri-sub, .tg-speed-top','.netpri-name','.netpri-ip'].map(sel=>{
                const box=btn.querySelector(sel).getBoundingClientRect();
                return box.top+box.height/2;
            });
            const baseline=rows(get('.tg-uplink'));
            for(const btn of all('.tg-db-strip .netpri-btn')){
                const centers=rows(btn);
                check(centers.every((y,k)=>Math.abs(y-baseline[k])<1.5),
                    'compact rows match Classic '+btn.className+' '+centers+' vs '+baseline);
                const sub=btn.querySelector('.netpri-sub'), reading=btn.querySelector('.netpri-ip');
                check(getComputedStyle(sub).fontSize===getComputedStyle(reading).fontSize &&
                    getComputedStyle(sub).fontWeight===getComputedStyle(reading).fontWeight,
                    'matching caption and reading '+btn.className);
            }
        }
        if(innerWidth===1360 || innerWidth===1440 || innerWidth===1280){
            const r=card('route').getBoundingClientRect(), end=card('speed').getBoundingClientRect();
            check(Math.abs(end.top-r.top)<1 && Math.abs(end.right-modem.getBoundingClientRect().right)<1,
                'compact actions finish at the opposite edge');
        }
    }
    for(const btn of all('.tg-db-strip > .tg-db-card .netpri-btn')){
        const css=getComputedStyle(btn);
        check(parseFloat(css.paddingTop)>=8 && parseFloat(css.paddingBottom)>=8 &&
            parseFloat(css.paddingLeft)>=7 && parseFloat(css.paddingRight)>=7,
            'room inside compact cards '+innerWidth+' '+btn.className+' '+css.padding);
    }
    // A wide theme font plus the bundled flag used to wrap the final octet.
    await document.fonts.ready;
    for (const addr of all('.tg-uplink .netpri-address')) {
        const ip=addr.parentElement;
        check(addr.scrollWidth<=addr.clientWidth+1&&ip.scrollWidth<=ip.clientWidth+1,'full priority address');
        if(!addr.textContent.includes(':')) {
            check(addr.querySelector('.tg-country-flag')?.offsetWidth,'country flag displayed');
            const address=document.createRange();
            address.selectNodeContents(addr.firstChild.lastChild);
            check(address.getClientRects().length===1 &&
                address.getBoundingClientRect().right<=ip.closest('.tg-uplink').getBoundingClientRect().right-1,
                'all IPv4 digits inside the card at '+innerWidth);
            const line=parseFloat(getComputedStyle(ip).lineHeight);
            check(addr.offsetHeight<line*1.6,'IPv4 and flag on one line '+addr.offsetHeight+'/'+line);
        }
    }
    // Shadows extend outside the six-pixel dots. Clipping the label at
    // the dot's left edge cuts the light in half on small screens.
    const checkGlow=dot=>{
        const box=dot.getBoundingClientRect(), button=dot.closest('.netpri-btn');
        for(let node=dot.parentElement;node!==button;node=node.parentElement){
            const r=node.getBoundingClientRect();
            check(getComputedStyle(node).overflowX==='visible'||box.left-r.left>=7,
                'status glow clipped by '+node.className);
        }
        check(box.left-button.getBoundingClientRect().left>=8,'room for status glow at card edge');
    };
    const dots=all('.tg-db-strip .netpri-svcdot');
    check(dots.length===np+ns+links.length,'uplink, ping and service indicators');
    dots.forEach(checkGlow);
    const gear=get('.tg-db-strip-title .netpri-gear');
    check(gear && gear.offsetWidth && all('.netpri-gear').length===1,'one visible settings control');
    if(innerWidth===1160){
        const original=links.slice(), checkPanel=card('ping');
        const adjust=async count=>{
            links.splice(0,links.length,...original.slice(0,count));
            await window.desktopRefreshRoutes();
            check(card('ping')===checkPanel && all('.tg-uplink').length===count,'update route count in place');
            check(card('ping').offsetWidth===checkWidth,'uplink changes keep checks compact');
            geometry();pinned();
            return card('route').offsetWidth;
        };
        const checkWidth=card('ping').offsetWidth;
        const before=card('route').offsetWidth;
        check(await adjust(1)<before && await adjust(3)===before,'reclaim and restore space for uplinks');
    }
    if(L.env.desktop){
        const original=links[2], width=card('route').offsetWidth;
        links[2]={...original,type:'modem',ip:'',has_route:false,sub:'Operator',label:'Example Ultra LAN'};
        await window.desktopRefreshRoutes();await flush();
        const status=get('.netpri-no-route'), offline=status.closest('.tg-uplink');
        check(offline.getAttribute('aria-disabled')==='true' && !offline.querySelector('.netpri-address,.empty'),
            'show a read-only route status instead of a faded address');
        check(status.textContent==='Только локальная сеть','full localized local-only label');
        check(status.closest('[data-tooltip]')?.dataset.tooltip==='Компьютер не использует этот интерфейс для выхода в интернет.'
            && !offline.querySelector('.netpri-health[title]'),'one explanation for the card and dot');
        for(const text of [offline.querySelector('.netpri-name > span:last-child'),status]){
            const range=document.createRange(), box=offline.getBoundingClientRect();
            range.selectNodeContents(text);
            const r=range.getBoundingClientRect();
            check(range.getClientRects().length===1 && r.left>=box.left && r.right<=box.right && r.bottom<=box.bottom,
                'paired name and status each fit on one line '+innerWidth+' '+text.textContent);
        }
        // At a narrow desktop width the local-only card gets extra space.
        // Its neighbour still needs to fit the flag and a 15-character IPv4 address.
        if(innerWidth>=981){
            const other=links.splice(1,1)[0];
            card('route').style.flexBasis='330px';
            await window.desktopRefreshRoutes();await flush();
            check(get('.tg-uplink').offsetWidth<120,'exercise a narrow IP card beside a wider local-only card');
            links.splice(1,0,other);
        }
        for(const addr of all('.tg-uplink .netpri-address')){
            check(addr.offsetHeight<1.6*parseFloat(getComputedStyle(addr).lineHeight) &&
                addr.scrollWidth<=addr.clientWidth+1,'IP beside local-only router stays on one line');
        }
        checkArrows();geometry();
        card('route').style.removeProperty('flex-basis');
        links[2]=original;
        await window.desktopRefreshRoutes();await flush();
        check(!get('.netpri-no-route') && card('route').offsetWidth===width,'reclaim space when route returns');
    }
    if(innerWidth===1280 || innerWidth===390) {
        const first=get('.tg-uplink[data-iface]'), rect=first.getBoundingClientRect();
        const point=(target,type,x)=>target.dispatchEvent(new PointerEvent(type,{
            bubbles:true,pointerId:10,isPrimary:true,clientX:x,clientY:rect.top+rect.height/2,button:0
        }));
        point(first,'pointerdown',rect.left+10);
        point(document,'pointermove',rect.left+32);
        check(all('.tg-route-arrow').every(n=>getComputedStyle(n).visibility==='hidden'),'hide arrows during drag');
        const slot=get('.tg-db-strip .netpri-slot:not(.tg-uplink)')?.getBoundingClientRect();
        check(slot && Math.abs(slot.width-rect.width)<1 && Math.abs(slot.height-rect.height)<1,'drag preserves uplink space');
        const lifted=first.getBoundingClientRect();
        check(Math.abs(lifted.left+lifted.width/2-rect.left-rect.width/2-22)<1,'uplink follows the pointer');
        point(document,'pointercancel',rect.left+32);
        check(!get('.netpri-lift') && !get('.netpri-slot:not(.tg-uplink)'),'cancel priority drag');
    }
    const preferred=innerWidth===1210?'2':'1';
    check(card('route').dataset.span===preferred,'preserved priority group width');
    const watermark=()=>{
        const mark=get('.tg-summary-mark');
        check(all('.tg-summary-mark').length===1 && mark.dataset.brand==='op-beeline' && mark.getAttribute('aria-hidden')==='true','same operator watermark');
        check(getComputedStyle(mark).pointerEvents==='none'&&getComputedStyle(mark.firstElementChild).filter.includes('blur'),'decoration does not intercept actions');
        const logo=mark.firstElementChild.getBoundingClientRect();
        check(logo.right-mark.getBoundingClientRect().right>logo.width*.3,'SIM bevel clipped');
        return logo.width;
    };
    watermark();
    sample.operator_name='Unknown network';tick();
    check(!get('.tg-summary-mark'),'no generic or stale logo for unknown network');
    sample.operator_name='Beeline';tick();const smallLogo=watermark();
    const headingFont=selector=>{
        const style=getComputedStyle(get(selector));
        return [style.fontFamily,style.fontSize,style.fontWeight,style.lineHeight,style.letterSpacing].join('|');
    };
    function initialSpeed(box) {
        const rate=box.querySelector('.tg-conn-speed');
        check(rate.offsetHeight && rate.children[0].textContent==='↓ 0' &&
            rate.children[1].textContent==='↑ 0' && rate.lastChild.textContent==='Mbps',
            'speed starts with both arrows, zeroes and units');
        check(getComputedStyle(rate.children[0]).color!==getComputedStyle(rate.children[1]).color,
            'distinct download and upload colors');
    }
    function sessionRows(box) {
        initialSpeed(box);
        const labels=[...box.querySelectorAll('.tg-conn-label')];
        check(labels.map(x=>x.textContent).join('|')==='Connection time|Traffic|Speed','three labeled session rows');
        const rects=labels.map(x=>x.getBoundingClientRect());
        const values=labels.map(x=>x.nextElementSibling.getBoundingClientRect());
        rects.forEach((rect,k)=>{
            check(rect.height && rect.left===rects[0].left && (!k || rect.top>=rects[k-1].bottom-1),
                'session labels aligned '+k);
            check(values[k].left===values[0].left && values[k].left>=rect.right-1 &&
                values[k].right<=box.getBoundingClientRect().right+1,'aligned session values '+k);
        });
    }
    const proFont=headingFont('#modemname-text');
    sessionRows(conn);
    check(getComputedStyle(get('#phone')).fontSize==='11px' && getComputedStyle(get('#tempn'),'::before').content==='none',
        'compact phone and unlabeled temperature');
    check(getComputedStyle(get('#modemname-text')).fontFamily===getComputedStyle(modem).fontFamily,'use the theme heading font');
    check(!get('.tg-db-more') && get('#phone').offsetHeight && !get('#modemip6n').offsetHeight,
        'Network keeps the phone inline and IPv6 in a popup');
    check(!get('.tg-air-carrier .tginfo-freq')?.offsetWidth,'Network hides MHz after the band');
    pinned();
    check(modem.scrollWidth<=modem.clientWidth+1,'Network summary fits '+innerWidth);
    const speedSize=card('speed').dataset.span,otherPing=all('[data-widget=ping]')[1]?.dataset.span;
    if(innerWidth>=981)check(card('speed').offsetHeight<165,'compact speed '+card('speed').offsetHeight);
    check(all('[data-tile]').length===np+ns&&!get('[data-tile] .tg-db-line'),'one standalone tile per destination without group headers');
    check(all('[data-tile]').every(n=>n.querySelectorAll('.netpri-btn').length===1),'no stacked destinations');
    if(innerWidth===1210){
        check(!card('sinr')&&card('rsrp')&&card('ant')&&all('[data-tile]').length===3,'expand saved groups in place');
        check(!localStorage.getItem('5gmodem.widgets.v3')&&localStorage.getItem('5gmodem.widgets.v2')===oldLayout,'read-only migration');
    }
    check(!get('.tg-speed-verb') && !get('.netpri-st').textContent.includes('Start') && get('.tg-speed-icon svg') && get('.netpri-st').textContent.includes('62'),'initial speed');
    check(!L.env.desktop || !get('[aria-disabled=true].tg-uplink').hasAttribute('data-iface'),'read-only uplink');
    geometry();
    const count=ticks.length;
    get('[data-host]').click();await flush();
    check(calls.filter(r=>r[1]==='ping').length===1 && get('[data-host] .netpri-ip').textContent.includes('35'),'ping once');
    const original=all('[data-tile]').map(n=>n.dataset.tile);
    edit();
    const drag=new DataTransfer(),before=all('[data-tile]');
    for (const [type,target] of [['dragstart',before[0]],['dragover',before[1]],['drop',before[1]]])
        target.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:drag}));
    check(all('[data-tile]')[1].dataset.tile===original[0],'move single destination');
    tool('Cancel');
    check(all('[data-tile]').every((n,i)=>n.dataset.tile===original[i]),'cancel individual order');
    // Exercise every supported span using the live editor and realistic long values.
    const backup={...sample};
    Object.assign(sample,{rsrp:-112.5,sinr:-12.5,rssi:-104,rsrq:-18.5,rscp:-101,ecio:-10.5,
        earfcn:66000,pci:312,s1earfcn:1625,s1pci:417,s1band:'B3 @ 20 MHz',conn_time_sec:194577,
        antports:'0:-108:-10:-86 1:-116:-12:-89 2:-110:-11:-84 3:-106:-10:-79',rx:'123.45 GiB',tx:'10.3 GiB'});
    tick(); edit();
    const mini=['x2','x4','x8','x16'];
    const labels=k=>widths(card(k)).map(b=>b.textContent).join();
    check(labels('ping')==='x1,x2,x4,x8,x16'&&(!ns||labels('services')==='x1,x2,x4,x8'),'small checks first');
    check(labels('speed')==='x1,x2,x4,x8,x12,x16'&&labels('rsrp')===mini.join(),'same size scale for all cards');
    const metrics=['rsrp','sinr','rsrq','rssi','rscp','ecio','time','temp','traffic','ant'];
    check(labels('route')==='x1,x2,x4,x8,x16','priority sizes use the width per connection');
    const matrix={route:mini,ping:mini,chart:mini,carriers:mini};
    if(ns)matrix.services=mini.slice(0,3);
    for (const k of metrics)matrix[k]=mini;
    for (const key of Object.keys(matrix)) {
        if(card(key))continue;
        const picker=get('.tg-db-toolbar select');
        picker.value=key; picker.dispatchEvent(new Event('change'));
        check(card(key),'added '+key);
    }
    const record={0:{rsrp:{values:[-116,-110,-112.5]}},device:[
        [15,0,0,0,0,0,0,0,0,[34,'122 GiB','9 GiB',194562]],
        [10,0,0,0,0,0,0,0,0,[38,'123 GiB','10 GiB',194567]]]};
    dashboard.setHistory(record);
    for(const [key,spans] of Object.entries(matrix)){
        const layouts=new Map();
        for(const span of spans){
            size(key,span);
            distinctSizes(card(key),span,layouts);
            const widget=card(key),box=widget.getBoundingClientRect();
            const label=key+' '+span+' at '+innerWidth+'px';
            if(key==='services' && widget.querySelector('.netpri-ssclash')) {
                check(widget.querySelector('.tg-svc-state').offsetHeight,'service status on mobile '+label);
            }
            check(widget.dataset.span===({'x2':key==='route'?'1':'0.5','x4':'1','x8':'2','x16':'4'})[span],'preview width '+label);
            check(widget.firstElementChild.inert,'live actions inert '+label);
            if(span==='x2'){
                check(![...widget.querySelectorAll('.tg-db-curve')].some(path=>path.parentNode.getClientRects().length),
                    'no visible mini graphs '+label);
                for (const track of widget.querySelectorAll('.tg-db-column')) {
                    check(track.offsetHeight > track.offsetWidth && track.firstChild.offsetHeight <= track.offsetHeight,
                        'vertical bar fits '+label);
                }
                const bar=widget.querySelector('.tg-db-value > .tg-db-column');
                if(bar) {
                    const initial=bar.offsetHeight;
                    widget.style.minHeight=(widget.offsetHeight+92)+'px';
                    check(bar.offsetHeight>=initial+90 && bar.getBoundingClientRect().top-
                        widget.querySelector('.tg-db-read').getBoundingClientRect().bottom<=10,'meter fills spare height '+key);
                    widget.style.minHeight='';
                }
                check(widget.querySelector('.tg-db-handle').textContent==='x2','compact handle '+label);
                if(key==='ant'){
                    check(widget.querySelectorAll('.tg-db-column').length===4, 'four compact antenna bars '+label);
                    const details=widget.querySelector('.tg-db-rx-details');
                    check(!details.open && !details.hidden && details.querySelectorAll('.tg-db-rxstat').length===8,'optional RX detail '+label);
                    details.open=true;
                }
            }
            for(const item of [widget,...widget.querySelectorAll('.tg-db-line,.tg-db-read,.tg-db-value,.tg-db-options,.tg-db-duration,.tg-db-stats,.tg-db-tools,.tg-db-ant,.tg-db-ant>div,.tg-db-carrier,.tg-db-field,.tg-db-rx-details,.netpri-btn,.netpri-ip,.netpri-name,.netpri-address')]){
                if(!item.offsetWidth)continue;
                const r=item.getBoundingClientRect();
                check(r.left>=box.left-1&&r.right<=box.right+1&&item.scrollWidth<=item.clientWidth+2,
                    'field overflows '+label+' '+item.className+' '+item.scrollWidth+'/'+item.clientWidth);
            }
            if(key==='time' && span==='x16' && innerWidth>=480) {
                check([...widget.querySelectorAll('.tg-db-duration b')].map(n=>n.textContent).join()==='2,6,2,57','duration units '+label);
            }
            if(key==='temp'&&span==='x16')check(widget.querySelectorAll('.tg-db-stats b').length===3,'temperature history');
            if(key==='chart' && (span==='x8'||span==='x16'))check(widget.querySelectorAll('.tg-db-stats b').length===4,'chart sample count '+label);
            if(key==='rsrp'&&span==='x16')check([...widget.querySelectorAll('.tg-db-stats b')].map(n=>n.textContent).join()==='−116,−112.8,−110','real extrema '+label);
            if(key==='route'&&span==='x16'&&innerWidth>=980){
                const r=all('.tg-uplink').map(n=>n.getBoundingClientRect());
                check(r.every(a=>a.top===r[0].top),'wide priorities side by side '+label);
            }
        }
    }
    // Cover each renderer at every width, including a long negative decimal.
    const beforeStyle=hostLayouts.pro;
    const undo=()=>get('.tg-db-undo').click();
    const previousShape=all('.tg-db-handle').map(n=>n.getAttribute('aria-label')).join('|');
    const unchanged=card('rsrp').offsetHeight;
    card('rsrp').click();
    check(card('rsrp').offsetHeight===unchanged && get('.tg-db-tools').contains(document.activeElement),'tap card without resizing');
    setStyle('rsrp','ring');
    get('.tg-db-tools [title="Remove widget"]').click();
    check(!card('rsrp') && !get('.tg-db-tools'),'hide closes controls');
    undo();
    check(card('rsrp').dataset.style==='ring' && all('.tg-db-handle').map(n=>n.getAttribute('aria-label')).join('|')===previousShape,
        'undo restores style, order and all sizes');
    tool('Reset');undo();
    check(card('rsrp').dataset.style==='ring','undo reset');
    openTools(card('rsrp')).dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    check(!get('.tg-db-tools') && document.activeElement===card('rsrp').querySelector('.tg-db-handle'),'Escape returns to the card');
    undo();
    check(!card('rsrp').dataset.style,'undo the style independently');
    function checkSegments(track,pct,label) {
        const vertical=track.matches('.tg-db-column'), count=vertical?10:20;
        const cells=[...track.children], lit=Math.round(pct*count/100);
        const box=track.getBoundingClientRect(), axis=vertical?'height':'width', cross=vertical?'width':'height';
        check(cells.length===count && getComputedStyle(track).maskImage==='none','separate cells '+label);
        const first=cells[0].getBoundingClientRect(), last=cells.at(-1).getBoundingClientRect();
        check(Math.abs((vertical?first.bottom: first.left)-(vertical?box.bottom:box.left))<1 &&
            Math.abs((vertical?last.top:last.right)-(vertical?box.top:box.right))<1,'track endpoints '+label);
        for(const [i,cell] of cells.entries()){
            const r=cell.getBoundingClientRect(), css=getComputedStyle(cell);
            check(r[axis]>=1 && Math.abs(r[axis]-first[axis])<1 && Math.abs(r[cross]-box[cross])<1 &&
                css.backgroundImage==='none','whole cell '+i+' '+label);
            check(cell.classList.contains('tg-db-lit')===(i<lit),'fill order '+i+' '+label);
        }
        if(lit>0 && lit<count)check(getComputedStyle(cells[lit-1]).backgroundColor!==getComputedStyle(cells[lit]).backgroundColor,
            'different active and empty colours '+label);
    }
    for (const key of ['rsrp','temp','ant','carriers','traffic','time','chart']) {
        // Activate Proton's reading-inside-the-meter rules without loading an external theme.
        const proton=document.createElement('link');
        if(key==='carriers'){
            proton.href='proton2025';
            document.head.append(proton);
            const meter=card(key).querySelector('.tg-db-meter');
            check(meter.offsetWidth && !meter.previousElementSibling.offsetWidth &&
                !['none','normal'].includes(getComputedStyle(meter,'::after').content),
                'Proton shows carrier value inside default bar');
        }
        const presets=[...openTools(card(key)).querySelectorAll('.tg-db-style button')].map(o=>o.value).filter(Boolean);
        for(const style of presets){
            setStyle(key,style);
            for(const span of matrix[key]){
                size(key,span);
                const widget=card(key), label=[key,style,span,innerWidth].join(' ');
                if(span==='x2')check(widget.querySelector('.tg-db-handle').textContent==='x2','compact handle '+label);
                check(widget.dataset.style===style && widget.firstElementChild.inert,'resize preserves style '+label);
                const tools=openTools(widget), actions=[...tools.querySelectorAll('.tg-db-tool-actions button')];
                check(actions.length===3 && actions.every(b=>b.offsetTop===actions[0].offsetTop),'actions on one row '+label);
                for(const node of [widget,tools,...widget.querySelectorAll('.tg-db-value,.tg-db-read,.tg-db-dial'),
                    ...tools.querySelectorAll('.tg-db-style,.tg-db-options,button')]){
                    check(node.scrollWidth<=node.clientWidth+2,'styled overflow '+label+' '+node.className+' '+node.scrollWidth+'/'+node.clientWidth);
                }
                check([...tools.querySelectorAll('button')].every(b=>b.offsetWidth>=36 && b.offsetHeight>=36),'editor targets '+label);
                if(style==='ring' && (key==='ant' || key==='carriers')){
                    const dial=widget.querySelector(key==='ant'?'.tg-db-rx-dial':'.tg-db-orbit');
                    check(dial && dial.style.getPropertyValue('--reading') && !widget.querySelector('.tg-db-column'),
                        'radio ring '+label);
                }else if(style==='ring'){
                    const dial=widget.querySelector('.tg-db-dial'), reading=dial.querySelector('strong');
                    check(Math.abs(dial.offsetHeight-dial.offsetWidth)<2 && reading.offsetWidth<=dial.offsetWidth*.88 &&
                        dial.style.getPropertyValue('--reading') && !widget.querySelector('.tg-db-column'),'legible ring '+label);
                }
                if(style==='bars'){
                    const track=widget.querySelector('.tg-db-column,.tg-db-segments,.tg-db-meter');
                    check(track,'segmented meter '+label);
                    const pct=key==='temp'?Number(sample.mtemp):key==='ant'?100*(140-108)/90:
                        mutil.qualPct('rsrp',sample.rsrp,'lte',sample.rsrq);
                    checkSegments(track,pct,label);
                }
                if(key==='carriers'){
                    const meter=widget.querySelector('.tg-db-meter,.tg-db-orbit'), value=meter.previousElementSibling;
                    check(value.offsetWidth && value.textContent===meter.dataset.tgReading,'visible carrier value '+label);
                }
                if(style==='value')check(!widget.querySelector('.tg-db-read svg,.tg-db-duration') &&
                    !widget.querySelector('.tg-db-meter,.tg-db-column')?.offsetWidth,'numbers without gauges '+label);
                if(style==='line')check(!widget.querySelector('.tg-db-area').getBoundingClientRect().width,'unfilled history '+label);
            }
        }
        proton.remove();
        setStyle(key,'');
    }
    setStyle('temp','bars');
    for(const span of ['x2','x4']){
        size('temp',span);
        for(const value of [0,42.4,42.5,45,103,null]){
            sample.mtemp=value;tick();
            const widget=card('temp');
            checkSegments(widget.querySelector('.tg-db-column,.tg-db-segments'),Math.min(value,100),'temperature '+value);
            check(widget.querySelector('strong').textContent===(value==null?'—':String(value)),'unrounded temperature '+value);
        }
    }
    sample.mtemp=backup.mtemp;tick();
    for(const key of ['rsrp','rsrq','rssi','sinr','rscp','ecio','temp']){
        size(key,'x2');setStyle(key,'value');
        const select=openTools(card(key)).querySelector('.tg-db-heights');
        select.value='2';select.dispatchEvent(new Event('change'));
        const tile=card(key), val=tile.querySelector('.tg-db-read strong'), unit=val.nextElementSibling;
        const box=val.getBoundingClientRect(), u=unit.getBoundingClientRect();
        check(getComputedStyle(tile).alignSelf==='stretch' && tile.dataset.height==='2','standard height fills row '+key);
        check(parseFloat(getComputedStyle(val).fontSize)>23 || tile.clientWidth<112,'large number '+key);
        check(val.scrollWidth<=val.clientWidth+1 && (!unit.offsetWidth || u.top>=box.bottom &&
              Math.abs(u.left+u.width/2-box.left-box.width/2)<1),'unit below value '+key);
    }
    for(const k of ['rsrp','rsrq','rssi','sinr','rscp','ecio'])setStyle(k,'ring');
    tick();geometry();
    const dial=k=>card(k).querySelector('.tg-db-dial');
    check(dial('rsrp').querySelector('strong').textContent==='−112.5','decimal preserved inside ring');
    sample.rsrp=null;tick();
    check(dial('rsrp').textContent.startsWith('—') && dial('rsrp').querySelector('small').hidden &&
        dial('rsrp').style.getPropertyValue('--reading')==='0%', 'missing reading clears gauge');
    sample.rsrp=-83;tick();
    check(dial('rsrp').style.getPropertyValue('--reading')===mutil.qualPct('rsrp',-83,'lte')+'%','use shared quality scale');
    tool('Cancel');
    check(hostLayouts.pro===beforeStyle && !card('rsrp').dataset.style,'cancel discards every style preview');
    Object.keys(sample).forEach(k=>{if(!(k in backup))delete sample[k]});
    Object.assign(sample,backup);tick();
    check(writes.length===0 && calls.filter(r=>r[1]==='ping').length===1,'sizing is local only');
    window.iconBackdrops=false;await window.loadWidgetFlags();
    edit();
    const checkSpeedCrop=label=>{
        const btn=card('speed').querySelector('.netpri-st');
        const bounds=btn.getBoundingClientRect();
        const logo=btn.querySelector('.tg-speed-gauge').getBoundingClientRect();
        const crop=(bounds.left-logo.left)/logo.width;
        check(crop>.28 && crop<.38 && logo.right>bounds.left+12 && logo.right<=bounds.left+bounds.width*.62 &&
            ['hidden','clip'].includes(getComputedStyle(btn).overflowX),'left crop of speed gauge '+label);
    };
    const checkStopIcon=(speed,label)=>{
        const icon=speed.querySelector('.tg-speed-icon.running');
        const service=speed.querySelector('.netpri-sub.tg-speed-current');
        check(icon?.offsetWidth && icon.querySelector('rect') && getComputedStyle(icon).visibility==='visible',
            'stop icon visible '+label);
        check(service?.offsetHeight && getComputedStyle(service).visibility==='visible' && !speed.textContent.includes('Stop'),
            'service name stays visible instead of a stop caption '+label);
        check(speed.dataset.tooltip==='Stop' && speed.getAttribute('aria-label')===service.textContent+' · Stop',
            'stop action remains discoverable '+label);
    };
    const speedMotion=(running, label)=>{
        const animate=running && matchMedia('(prefers-reduced-motion: no-preference)').matches;
        const needle=card('speed').querySelector('.tg-speed-gauge .tg-speed-needle');
        const positive=running && +card('speed').querySelector('.netpri-st-live').textContent>0;
        check(needle && getComputedStyle(needle).animationName.includes('tg-speed-redline')===(animate && positive),
            'only move the background needle for a visible nonzero rate '+label);
        if(running){
            checkStopIcon(card('speed').querySelector('.netpri-st'),label);
            const meter=card('speed').querySelector('.tg-speed-meter');
            check(getComputedStyle(needle).stroke===getComputedStyle(meter,'::after').backgroundColor,
                'speed dial matches the current transfer direction '+label);
        }else{
            const speed=card('speed').querySelector('.netpri-st');
            check(!speed.hasAttribute('aria-label') && speed.dataset.tooltip!=='Stop','clear stop action '+label);
        }
        check(!card('speed').querySelector('.tg-speed-icon .tg-speed-needle')?.getAnimations().length,
            'foreground speed button stays still');
        const marks=all('.tg-uplink > .netpri-rank-ic');
        check(marks.length>=2 && marks.some(m=>m.parentNode.classList.contains('active')),'active and standby icons');
        for(const m of marks){
            check((getComputedStyle(m).animationName==='tg-speed-uplink')===(animate && m.parentNode.classList.contains('active')),
                'pulse only the active uplink '+label);
        }
    };
    const backdrop=(key,mode)=>{
        const btn=openTools(card(key)).querySelector('.tg-db-backdrops [value="'+mode+'"]');
        check(btn && btn.offsetHeight>=36,'background selector '+key);
        btn.click();
        check(btn.getAttribute('aria-pressed')==='true','background preview '+key);
    };
    for(const key of ['route','ping',...(ns?['services']:[]),'speed']){
        const mark=()=>card(key).querySelector('.netpri-rank');
        backdrop(key,'none');check(!mark(),'disabled background '+key);
        backdrop(key,'num');
        check(mark() && +mark().textContent>0 && mark().offsetWidth &&
            getComputedStyle(mark()).position==='absolute','numeric background '+key);
        backdrop(key,'icon');
        check(mark() && mark().getAttribute('aria-hidden')==='true','icon background '+key);
        if(key==='speed'){
            const symbol=mark().innerHTML;
            for(const service of ['', 'https://speed.cloudflare.com/__down?bytes=1000', 'Selectel',
                    'speed.hetzner.de', 'Tele2', 'Яндекс · зеркало', 'invalid.example', 'Internetometer']){
                window.drawSpeed({service},0);
                const gauge=mark(), css=getComputedStyle(gauge);
                check(gauge.innerHTML===symbol && gauge.querySelector('svg path') && !gauge.querySelector('img') &&
                    !gauge.dataset.brand && css.filter.includes('blur(') && +css.opacity>=.2 &&
                    css.pointerEvents==='none','same speed gauge regardless of provider '+service);
                checkSpeedCrop(service);
            }
        }
        backdrop(key,'');
        check(!mark(),'Auto uses disabled global backgrounds '+key);
    }
    window.iconBackdrops=true;await window.loadWidgetFlags();
    backdrop('ping','none');backdrop('route','num');
    check(!card('ping').querySelector('.netpri-rank') && card('route').querySelector('.netpri-rank').textContent==='1' &&
        card('speed').querySelector('.tg-speed-gauge'),'independent overrides with global icons');
    backdrop('route','');backdrop('ping','');
    const halfChecks=()=>{
        for(const key of all('[data-tile]').map(n=>n.dataset.tile)){
            const tile=get('[data-tile="'+key+'"]');
            widths(tile)[0].click();
        }
    };
    const checkTile=(tile,label)=>{
        checkGlow(tile.querySelector('.netpri-svcdot'));
        const btn=tile.querySelector('.netpri-btn').getBoundingClientRect();
        const mark=tile.querySelector('.netpri-rank-bg').getBoundingClientRect();
        check(mark.left<btn.left && mark.right>btn.left+12 && mark.right<=btn.left+btn.width*.62 &&
            mark.height>=Math.min(btn.width,btn.height)-3,'partly cropped background '+label+' '+mark.width+'/'+btn.width);
        const title=tile.querySelector('.netpri-name > span:last-child').getBoundingClientRect();
        for(const n of tile.querySelectorAll('.netpri-ip,.netpri-sub')){
            if(!n.offsetHeight)continue;
            const r=n.getBoundingClientRect();
            const edge=label==='x2' && innerWidth>=981?'right':'left';
            check(Math.abs(r[edge]-title[edge])<1 && r.left>=btn.left-1 && r.right<=btn.right+1 && n.scrollWidth<=n.clientWidth+1,
                'status under name '+label+' '+n.className+' '+r[edge]+' vs '+title[edge]);
        }
        check(tile.querySelector('.tg-db-handle').textContent===label,'compact size in preview');
    };
    for(const key of ns?['ping','services']:['ping']){
        size(key,'x2');
        checkTile(card(key),'x2');
    }
    // Compare both heights in the same tall row, including a lone check.
    size('ping','x1');
    const single=card('ping').parentElement;
    single.style.height='224px';
    check(single.children.length===1 && Math.abs(card('ping').offsetHeight*2+parseFloat(getComputedStyle(single).rowGap)-224)<=1,'lone check uses half a row');
    single.style.height='';
    halfChecks();geometry();pinned();
    check(widths(card('speed'))[0].textContent==='x1','short speed test first');
    const order=all('[data-tile]').map(n=>n.dataset.tile);
    check(get('.tg-db-stack') && all('.tg-db-stack > [data-tile]').length===np+ns,'all compact checks present');
    for(const stack of all('.tg-db-stack')){
        check(stack.children.length<=2,'at most two checks');
        for(const child of stack.children){
            check(widths(child)[0].getAttribute('aria-pressed')==='true','half height selected');
            checkTile(child,'x1');
            check(child.querySelector('.netpri-name').offsetHeight && child.querySelector('.netpri-svcdot').offsetWidth,'label and state remain visible');
        }
        if(stack.children.length===2){
            const [a,b]=[...stack.children].map(c=>c.getBoundingClientRect());
            check(a.left===b.left && a.right===b.right && a.bottom<b.top && Math.abs(a.height-b.height)<1,'two equal checks stacked');
        }
    }
    const firstCheck=get('.tg-db-stack .tg-db-card');
    const arrows=openTools(firstCheck).querySelectorAll('.tg-db-tool-actions button');
    geometry();
    if(!arrows[1].disabled){
        arrows[1].click();geometry();
        const moved=all('[data-tile]').map(n=>n.dataset.tile);
        check(moved[1]===order[0]&&moved[0]===order[1],'move one check within a stack');
        check(arrows[0].isConnected,'same controls follow the moved widget');
        arrows[0].click();geometry();
    }
    size('ping','x2');geometry();
    check(!card('ping').closest('.tg-db-stack') && order.join()===all('[data-tile]').map(n=>n.dataset.tile).join(),'restore single height in order');
    tool('Cancel');check(!get('.tg-db-stack'),'cancel restores full height');
    edit();
    for(const sizeKey of ['x8','x16','x2','x4']){size('ping',sizeKey);pinned();geometry();}
    for (const w of ['x2','x4','x8','x12','x16']) {
        size('speed',w);pinned();geometry();
        const speed=get('.netpri-st');
        checkSpeedCrop(w);
        // A live rate grows by several digits. IP resolution and the first
        // samples can land on different polls, independent of phase changes.
        const boxes=()=>[speed,...speed.querySelectorAll('.tg-speed-top,.netpri-st-pair,.netpri-st-arrow,.netpri-st-num,.netpri-ip')].map(n=>{
            const {left,top,width,height}=n.getBoundingClientRect();
            return [left,top,width,height];
        });
        const initial=boxes();
        const step=(phase,state)=>{
            // Advance the readout's actual animation without waiting for a network poll.
            const raf=window.requestAnimationFrame;
            let frame;
            window.requestAnimationFrame=fn=>{frame=fn;return 0;};
            try{
                window.drawSpeed(state);
                if(frame){
                    frame(0);
                    speedMotion(true,w+' '+phase+' first frame');
                    frame(1000);
                }
            }finally{window.requestAnimationFrame=raf;}
            speedMotion(speed.classList.contains('st-dl')||speed.classList.contains('st-ul'),w+' '+phase);
            const live=speed.querySelector('.netpri-st-live');
            const value=live?.textContent;
            if(phase==='upload')check(live.textContent==='0.0','no download in first upload frame '+w);
            if(live)live.textContent='1234.5';
            for(const n of speed.querySelectorAll('.netpri-st-num,.netpri-ip,.netpri-st-pair')){
                check(n.scrollWidth<=n.clientWidth+1,'speed overflow '+w+' '+phase+' '+n.className+' '+n.scrollWidth+'/'+n.clientWidth);
            }
            const current=boxes();
            check(initial.length===current.length,'same speed fields '+w+' '+phase);
            current.forEach((rect,k)=>check(rect.every((n,j)=>Math.abs(n-initial[k][j])<0.1),
                'speed jump '+w+' '+phase+' field '+k+' '+initial[k]+' to '+rect));
            if(live)live.textContent=value;
        };
        step('idle',{phase:'idle',ip:'',down:null,up:null,dlTrace:[],ulTrace:[]});
        step('start',{phase:'running',hasData:false,live:0,liveUp:0});
        const needle=()=>speed.querySelector('.tg-speed-gauge .tg-speed-needle');
        const motion=name=>needle().getAnimations().find(a=>a.animationName===name);
        const angle=()=>needle().closest('.tg-speed-gauge').style.getPropertyValue('--tg-speed-angle');
        check(!motion('tg-speed-sweep'),'waiting for data');
        step('tiny sample',{hasData:true,live:0.03});
        check(!motion('tg-speed-sweep'),'a displayed 0.0 must not move the dial');
        step('first reading',{live:100});
        check(angle()==='5deg','download peak at half past one');
        const sweep=motion('tg-speed-sweep');
        if(sweep && w==='x2'){
            const cruise=motion('tg-speed-redline');
            const ramp=sweep.effect.getTiming(), steady=cruise.effect.getTiming();
            check(Math.abs(ramp.duration+ramp.delay-steady.delay)<1 && ramp.duration>=1900 && steady.duration<1300,
                'gentle ramp followed by quick fluctuations');
            const rotation=ms=>{
                for(const a of [sweep,cruise]){a.pause();a.currentTime=ms;}
                const matrix=new DOMMatrix(getComputedStyle(needle()).transform);
                return Math.atan2(matrix.b,matrix.a)*180/Math.PI;
            };
            check(rotation(ramp.delay)<-140 && rotation(ramp.delay+ramp.duration*.5)<-10 && Math.abs(rotation(steady.delay)-5)<1,
                'sweep from low speed to half past one');
            const samples=Array.from({length:41},(_,i)=>rotation(steady.delay+steady.duration*i/40));
            check(Math.min(...samples)>1 && Math.max(...samples)<9 && Math.max(...samples)-Math.min(...samples)>3,
                'small fluctuations at high speed');
        }
        // Simulate a late address without waiting for a real speed test.
        step('download',{ip:'198.51.100.123',hasData:true,gaugeStart:performance.now()-3000});
        const downloadColor=getComputedStyle(needle()).stroke;
        if(sweep)check(motion('tg-speed-redline').effect.getTiming().delay<0,'IP update keeps needle at speed');
        if(w==='x2'){
            const a=get('.tg-uplink.active'), b=get('.tg-uplink:not(.active)');
            a.classList.remove('active');b.classList.add('active');
            speedMotion(true,'handover');
            b.classList.remove('active');a.classList.add('active');
        }
        step('first trace',{live:50,dlTrace:[100,50]});
        check(parseFloat(angle())<0,'dial backs off below the download peak');
        check(!!speed.querySelector('.tg-trace-down')===!['x2','x4'].includes(w),'speed trace at '+w);
        step('upload',{upPhase:true,down:1234.5,hasData:false});
        check(getComputedStyle(needle()).stroke!==downloadColor,'upload changes the dial color');
        check(!motion('tg-speed-sweep'),'no download motion while upload is zero');
        step('second trace',{liveUp:4,hasData:true,ulTrace:[4]});
        check(angle()==='5deg','upload peak is independent of download');
        step('stalled',{liveUp:0});
        check(!motion('tg-speed-sweep'),'zero after a live reading stops motion');
        step('result',{phase:'done',upPhase:false,up:101.2});
        step('error',{phase:'fail',ip:''});
        check(getComputedStyle(speed.querySelector('.tg-speed-error')).visibility==='visible','error shown '+w);
        step('cancel',{phase:'idle',down:null,up:null});
        step('reset',{phase:'done',ip:'192.0.2.1',down:62,up:8,dlTrace:[],ulTrace:[]});
        check(!speed.textContent.includes('Start')&&speed.querySelectorAll('.netpri-st-pair').length===2,'one speed target with both directions');
        check(speed.querySelector('.tg-speed-icon') && speed.scrollWidth<=speed.clientWidth+1,'speed fits '+w);
        if(w==='x2'||w==='x4'){
            speed.style.minHeight='214px';
            const area=speed.getBoundingClientRect(), title=speed.querySelector('.tg-speed-top').getBoundingClientRect();
            const footer=speed.querySelector('.netpri-ip').getBoundingClientRect();
            check(title.top-area.top<=20 && area.bottom-footer.bottom<=20 &&
                speed.querySelector('.netpri-st-speed').offsetHeight>=115,'compact speed uses row height '+w);
            speed.style.minHeight='';
        }
        for(const n of speed.querySelectorAll('.netpri-st-pair,.netpri-ip,.netpri-sub')){
            const r=n.getBoundingClientRect(), parent=speed.getBoundingClientRect();
            check(r.left>=parent.left-1&&r.right<=parent.right+1&&n.scrollWidth<=n.clientWidth+1,'speed field '+n.className+' '+w);
        }
    }
    size('route','x2');size('ping','x2');size('speed','x8');size('rsrp','x8');
    check(get('.tg-db-net').inert && card('ping').dataset.span==='0.5','inert size preview');
    geometry();pinned();tool('Cancel');
    check(card('route').dataset.span===preferred&&card('speed').dataset.span===speedSize,'cancel');
    edit();size('route','x16');geometry();pinned();size('route','x8');size('speed','x2');size('ping','x8');size('ant','x2');
    geometry();tool('Save');await flush();tick();geometry();pinned();
    check(!card('ping').querySelector('.tg-net-trace'),'no invented ping samples');
    get('[data-host]').click();await flush();
    const pingTrace=card('ping').querySelector('.tg-net-trace');
    check(pingTrace.querySelector('.tg-db-curve')?.getAttribute('d'),'wide ping uses real samples');
    check(pingTrace.childElementCount===2 && getComputedStyle(pingTrace.firstChild).strokeLinecap==='butt',
        'ping keeps a uniform line width through the last sample');
    check(card('ping').querySelectorAll('.tg-db-stats b').length===3 &&
        calls.filter(r=>r[1]==='ping').length===2,'latency statistics reuse completed checks');
    check(!card('speed').querySelector('svg.tg-net-trace'),'mini speed has no chart');
    geometry();
    const saved={rows:savedRows()};
    check(saved.rows.some(r=>r[0]==='speed'&&r[1]===0.5),'saved width');
    check(!JSON.stringify(saved).includes('example.org'),'private host not in layout');
    if(np>1)check(all('[data-widget=ping]')[1].dataset.span===otherPing,'resizing first ping preserves second');
    check(!card('ant').querySelector('.tg-db-bar') && !card('speed').querySelector('button').inert,'mini action');
    check(!writes.length && count===ticks.length,'layout never changes networking or doubles polling');
    const pro=hostLayouts.pro;
    // Exercise both host key formats, the real editors and late reads after a SIM swap.
    {
        const original={...sample}, read=fs.exec_direct, getOption=uci.get;
        // Distinct all-zero fixtures cover short and long SIM identifiers.
        const [simA,simB,unconfigured]=[15,19,20].map(length=>'0'.repeat(length));
        const keyA='sim-'+(L.env.desktop?'abcdef1234567890abcd':simA);
        const keyB='sim-'+(L.env.desktop?'bcdef1234567890abcde':simB);
        const plans=[keyA,keyB].map(k=>mutil.quotaOption(k));
        const draws=[];
        const day=new Date();
        const month=day.getFullYear()+'-'+String(day.getMonth()+1).padStart(2,'0');
        const result=(key,gb)=>JSON.stringify({[key+'|'+month]:{rx:gb*1e9,tx:0}});
        uci.get=(a,b,k)=>plans.includes(k)?'100 1 80':getOption(a,b,k);
        fs.exec_direct=(file,args)=>{
            if(!file.endsWith('/stats.sh'))return read(file,args);
            check(args.join()==='traffic','read-only usage');
            return new Promise(done=>draws.push(done));
        };
        const sim=(id,key)=>{sample.iccid=id;if(L.env.desktop)sample.traffic_key=key;tick();};
        sim(simA,keyA);
        check(!draws.length,'no statistics read without a quota widget');
        const checks=all('[data-tile]').map(n=>n.dataset.tile);
        hostLayouts.pro='46:route=1,'+checks.map(k=>k+'=1').join(',')+',speed=1,rsrp=4,traffic=4,quota=4,rates=4';
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        check(draws.length===1 && card('quota').querySelector('.tg-db-budget').hidden,'pending plan');
        sample.rx_bytes='2000000';sample.tx_bytes='1000000';sample.age=1;
        sim(simB,keyB);
        check(draws.length===2,'second SIM uses a new quota snapshot');
        draws[1](result(keyB,63));await flush();
        draws[0](result(keyA,82));await flush();tick();
        check(card('quota').textContent.includes('63%')&&!card('quota').textContent.includes('82%'),'reject late old SIM usage');
        edit();
        setStyle('ping','histogram');
        check(card('ping').querySelector('.tg-db-handle').textContent==='x1' && get('.tg-db-thin'),'histogram keeps thin row');
        const hist=card('ping').querySelector('.tg-db-histogram');
        check(hist && hist.querySelector('.tg-db-columns').getAttribute('d').split('M').length===3 &&
            hist.querySelector('.tg-db-guide').getAttribute('d'),'two real ping measurements and mean');
        check(hist.getBoundingClientRect().bottom<=card('ping').getBoundingClientRect().bottom+1,'compact histogram fits');
        if(np>1)check(!all('[data-widget=ping]')[1].querySelector('.tg-db-histogram'),'independent ping style');
        size('ping','x8');geometry();size('ping','x1');
        setStyle('quota','pace');setStyle('rsrp','delta');
        const rateTools=openTools(card('rates'));
        rateTools.querySelector('.tg-db-toggle input').click();
        check(labels('quota')==='x2,x4,x8','quota has no redundant full row');
        for(const width of ['x2','x4','x8','x16','x4']){
            if(width!=='x16')size('quota',width);
            size('rates',width);geometry();
        }
        tool('Save');await flush();tick();
        check(hostLayouts.pro.includes('quota=4-pace') && hostLayouts.pro.includes('rates=4-scalesfixed') &&
            hostLayouts.pro.includes('rsrp=4-delta') && hostLayouts.pro.includes('=2-histogram-h1') &&
            !hostLayouts.pro.includes(sample.iccid) && !hostLayouts.pro.includes(keyB),'no identifiers in stored styles');
        check(draws.length===2 && card('quota').querySelector('.tg-db-pace').style.getPropertyValue('--used')==='63%',
            'quota refresh does not follow editor updates');
        const reading=card('rsrp');
        reading.querySelector('button').click();
        sample.rsrp+=6;tick();
        check(reading.querySelector('.tg-db-difference').textContent==='+6 dB','delta against marked reading');
        sample.pci=401;tick();
        check(!card('rsrp').querySelector('.tg-db-difference').textContent,'reference reset on handover');
        dashboard.setHistory({device:[[21,0,0,0,0,0,0,0,0,[30,'0 B','0 B',1]],
            [11,0,0,0,0,0,0,0,0,[30,'1000000 B','500000 B',11]]]});
        tick();
        const bars=card('rates').querySelectorAll('.tg-db-baseline i');
        check(bars.length===2 && parseFloat(bars[0].style.width)>0 &&
            Math.abs(parseFloat(bars[0].style.width)/parseFloat(bars[1].style.width)-2)<.01,'both rates use one scale '+[...bars].map(b=>b.style.width));
        edit();
        const mode=openTools(card('rates')).querySelector('.tg-db-mode');
        mode.value='plot';mode.dispatchEvent(new Event('change'));
        check(card('rates').querySelectorAll('svg .tg-db-curve[d]:not([d=""])').length===2,'two rate series');
        geometry();tool('Cancel');
        sim(unconfigured,'sim-'+unconfigured);
        check(draws.length===2 && card('quota').querySelector('.tg-db-budget').hidden &&
            !card('quota').textContent.includes('63%') && card('quota').querySelector('.tg-db-quota-setup').offsetWidth &&
            !card('rates').querySelector('.tg-db-baseline i').offsetWidth,'missing plan and swapped counters');
        Object.keys(sample).forEach(k=>{if(!(k in original))delete sample[k];});
        Object.assign(sample,original);fs.exec_direct=read;uci.get=getOption;
        tick();
    }
    if(innerWidth===320 || innerWidth===1160){
        hostLayouts.pro='45:cell=16,rsrp=4';
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        get('.tg-db-pick-fields').click();
        get('.tg-db-fields [data-field="cid"]').click();
        get('.tg-db-tools [title="Close"]').click();
        get('.tg-db-modem-open').click();
        get('.tg-db-modem-fields [value=phone]').click();
        get('.tg-db-palette [value=purple]').click();
        tool('Save');await flush();tick();
        check(hostLayouts.pro.includes('cell=16-m000040') && hostLayouts.look.endsWith('purple-001') &&
            !get('#cid').offsetHeight && !get('#phone').offsetHeight, 'atomic save keeps both choices');
        const savedOrder=hostLayouts.pro;
        edit();get('.tg-db-modem-open').click();get('.tg-db-palette [value=blue]').click();
        tool('Save');await flush();
        check(savedOrder===hostLayouts.pro && hostLayouts.look.endsWith('blue-001'),'card-only save keeps grid revision');
        hostLayouts.look='0:soft-auto';
    }
    hostLayouts.pro='48:hist=16,cell=16';
    document.dispatchEvent(new Event('visibilitychange'));await flush();
    check(card('hist').nextElementSibling===card('cell'),'saved history position wins');
    edit();tool('Reset');
    check(historyLast(),'reset puts history last');
    tool('Cancel');
    check(card('hist').nextElementSibling===card('cell'),'cancel restores saved history position');
    hostLayouts.pro='49:freq=8,rsrp=4,sinr=4,time=4,temp=4,traffic=4,cell=16'+
        all('[data-tile]').map(n=>','+n.dataset.tile+'=0').join('');
    document.dispatchEvent(new Event('visibilitychange'));await flush();geometry();
    const box=k=>card(k).getBoundingClientRect();
    if(innerWidth>=981){
        check(card('freq').classList.contains('tg-db-tall') &&
            Math.abs(box('freq').top-box('rsrp').top)<1 && Math.abs(box('freq').bottom-box('temp').bottom)<1 &&
            box('rsrp').bottom<box('time').top && box('traffic').top>box('freq').bottom,'adjacent readings stack beside wide table');
    }else{
        check(box('rsrp').top>=box('freq').bottom,'narrow view unfolds stack under table');
    }
    hostLayouts.pro=pro;
    document.dispatchEvent(new Event('visibilitychange'));await flush();
    check(!pro.includes('example.org') && !pro.includes(sample.modem) && !pro.includes(sample.phone),'server saves only widget keys');
    hostLayouts.look='1:soft-bars';
    document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    check(card('rsrp').dataset.style==='bars' && card('ant').dataset.style==='bars','inherited segments');
    check(card('cell').dataset.style==='bars','cell block inherits segments');
    checkSegments(cellRow('csq').querySelector('.tg-cell-scale'),networkcard.qualPct('csq',19,'lte'),'inherited CSQ');
    {
        const original=hostLayouts.pro, changeDefault=style=>{
            const pick=get('.tg-db-meter-default [value="'+style+'"]');
            check(pick && pick.offsetHeight>=36 && pick.querySelector('svg path'),'visible meter choice '+style);
            pick.click();
            check(get('.tg-db-meter-default [value="'+style+'"]').getAttribute('aria-pressed')==='true',
                'preview common meter '+style);
        };
        edit();
        check(all('.tg-db-meter-default button').length===4&&
            get('.tg-db-meter-default').scrollWidth<=get('.tg-db-meter-default').clientWidth+1,'meter bar fits');
        changeDefault('ring');
        check(card('rsrp').querySelector('.tg-db-dial') && card('ant').querySelector('.tg-db-rx-dial') &&
            cellRow('csq').querySelector('.tg-db-orbit') && card('carriers').querySelector('.tg-db-orbit'),
            'rings on metrics, CSQ, antennas and carriers');
        changeDefault('value');
        check(card('rsrp').dataset.style==='value' && card('ant').dataset.style==='value' &&
            card('cell').dataset.style==='value' && !cellRow('csq').querySelector('.tg-cell-scale').offsetHeight,
            'all radio widgets inherit numbers');
        get('.tg-db-undo').click();
        check(card('rsrp').dataset.style==='ring','undo global style');
        tool('Cancel');
        check(hostLayouts.look==='1:soft-bars'&&card('rsrp').dataset.style==='bars','cancel meter preview');
        edit();changeDefault('ring');tool('Save');await flush();tick();
        check(hostLayouts.look==='2:soft-ring'&&hostLayouts.pro===original,'meter-only save keeps grid revision');
        edit();setStyle('rsrp','smooth');changeDefault('value');
        check(card('rsrp').dataset.style==='smooth' && card('ant').dataset.style==='value','manual style wins');
        changeDefault('auto');
        check(!card('ant').dataset.style && card('rsrp').dataset.style==='smooth','restore continuous meters');
        tool('Cancel');
        hostLayouts.look='3:soft-bars';document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    }
    edit();size('route','x1');setStyle('rsrp','smooth');setStyle('cell','smooth');
    check(!cellRow('csq').querySelector('.tg-cell-scale'),'override global meter on cell card');
    check(card('route').dataset.style==='compact' && card('rsrp').dataset.style==='smooth','preview independent overrides');
    tool('Save');await flush();tick();
    check(hostLayouts.pro.includes('route=1,') && /rsrp=(?:2|4|8|16)-smooth/.test(hostLayouts.pro),'persist compact priority and smooth override '+hostLayouts.pro);
    check(hostLayouts.pro.includes('cell=') && /cell=(?:8|16)-smooth/.test(hostLayouts.pro),'cell override saved');
    const beforeTap=writes.length;
    const compactButtons=card('route').querySelectorAll('button.tg-uplink');
    check(compactButtons.length>=2,'multiple compact links');
    for(const [i,b] of [...compactButtons].entries()){
        check(b.offsetHeight>=40 && b.offsetHeight<=48 && b.dataset.priority===String(i+1) &&
            b.querySelector('.netpri-name').offsetHeight && b.querySelector('.netpri-health').offsetHeight,
            'compact priority controls '+b.offsetHeight+' '+b.dataset.priority);
        const ip=b.querySelector('.netpri-address') || b.querySelector('.netpri-no-route');
        check(!ip.offsetHeight,'x1 hides address');
        b.querySelector('.netpri-health').click();
        check(ip.offsetHeight && ip.getBoundingClientRect().right<=b.getBoundingClientRect().right+1 && ip.scrollWidth<=ip.clientWidth+1,'tap status for address '+[ip.offsetHeight,ip.scrollWidth,ip.clientWidth,b.clientWidth]);
        b.querySelector('.netpri-health').click();
        check(!ip.offsetHeight && writes.length===beforeTap,'no reordering on status taps');
    }
    geometry();
    // Replay a saved strip. Compact priorities and x1 checks should leave
    // the rest of the line to a wide speed test, also in the editor.
    const shortKeys=all('.tg-db-strip [data-tile]').map(n=>n.dataset.tile);
    hostLayouts.pro='13:route=1,'+shortKeys.map(k=>k+'=1').join(',')+',speed=12,cell=16';
    document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    const compactStrip=()=>{
        geometry();
        const strip=get('.tg-db-strip'), route=card('route'), speed=card('speed');
        check(strip.classList.contains('tg-db-compact-row') && speed.dataset.span==='3','compact row restored');
        check(all('.tg-db-strip [data-tile]').map(n=>n.dataset.tile).join()===shortKeys.join(),'check order unchanged');
        const r=route.getBoundingClientRect(), end=speed.getBoundingClientRect();
        if(innerWidth>=701 && links.length===2){
            const [a,b]=all('.tg-uplink').map(e=>e.getBoundingClientRect());
            const first=get('.tg-db-stack').children;
            const [p,q]=[...first].map(e=>e.getBoundingClientRect());
            check(a.bottom<b.top && Math.abs(a.top-p.top)<1 && Math.abs(b.top-q.top)<1 &&
                Math.abs(b.bottom-q.bottom)<1,'compact links follow the check rows');
            check(Math.abs(end.top-r.top)<1 && Math.abs(end.bottom-r.bottom)<1 &&
                Math.abs(end.right-strip.getBoundingClientRect().right)<1,'x12 fills the remaining space');
        }
        if(innerWidth<=700) check(end.top>=r.bottom,'phone keeps the checks readable');
    };
    compactStrip();edit();compactStrip();
    const thinStrip=()=>{
        geometry();
        const strip=get('.tg-db-strip');
        check(strip.classList.contains('tg-db-thin')&&!strip.querySelector('.tg-db-stack'),'independent checks in a thin strip');
        const buttons=all('.tg-db-strip .netpri-row > .netpri-btn');
        check(buttons.length===links.length+shortKeys.length+1,'all thin controls kept');
        const boxes=buttons.map(n=>n.getBoundingClientRect());
        for(const [i,rect] of boxes.entries()){
            check(rect.height>=42 && rect.height<=44 && rect.width>=80,'short button '+i+' '+rect.width+'x'+rect.height);
            if(innerWidth>=1000 && i){
                check(Math.abs(rect.top-boxes[0].top)<=1 && rect.left>boxes[i-1].right,'one horizontal line at '+innerWidth+' '+JSON.stringify(boxes));
            }
        }
        check(all('.tg-db-strip [data-tile]').map(n=>n.dataset.tile).join()===shortKeys.join(),'thin order unchanged');
        const speed=get('.netpri-st');
        check(speed.querySelector('.tg-speed-current').offsetHeight && speed.querySelectorAll('.netpri-st-pair').length===2,'thin speed and title slot');
        for(const el of speed.querySelectorAll('.netpri-st-speed,.netpri-st-unit,.netpri-st-num')){
            check(el.offsetHeight && el.scrollWidth<=el.clientWidth+1,'short rate fits '+el.className+' '+el.scrollWidth+'/'+el.clientWidth);
        }
    };
    size('speed','x2');thinStrip();
    size('speed','x1');thinStrip();
    tool('Save');await flush();tick();
    check(hostLayouts.pro.includes('speed=1,') && card('speed').dataset.style==='compact','short speed persists');
    // Re-read from the shared layout with global backgrounds off. A preview
    // alone would miss lost overrides on save, reload or speed updates.
    window.iconBackdrops=false;await window.loadWidgetFlags();
    edit();backdrop('route','num');backdrop('ping','icon');backdrop('speed','icon');
    if(ns)backdrop('services','num');
    tool('Save');await flush();tick();
    check(hostLayouts.pro.includes('route=1-b1,') && hostLayouts.pro.includes('speed=1-b2,'),
        'stored compact card overrides '+hostLayouts.pro);
    hostLayouts.pro=hostLayouts.pro.replace(/^[0-9]+:/,'21:');
    document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    check(card('route').querySelector('.netpri-rank')?.textContent==='1' &&
        card('ping').querySelector('.netpri-rank-bg') &&
        (!ns || +card('services').querySelector('.netpri-rank')?.textContent>0) &&
        card('speed').querySelector('.tg-speed-gauge'),'saved overrides after refresh with global off');
    if(np>1)check(!all('[data-widget=ping]')[1].querySelector('.netpri-rank'),'second ping still follows Auto');
    thinStrip();
    window.drawSpeed({phase:'running',upPhase:false,up:1234.5,down:null},1234.5);
    thinStrip();
    check(card('speed').querySelector('.tg-speed-gauge'),'keep custom speed icon while running');
    checkSpeedCrop('x1 running');
    check(!card('route').querySelector('.netpri-rank').getAnimations().length,'numbers stay still');
    check(card('speed').querySelector('.tg-speed-gauge path') && card('speed').querySelector('.tg-speed-icon.running rect'),
        'gauge background stays independent of the stop button');
    checkStopIcon(get('.netpri-st'),'x1');
    window.drawSpeed({phase:'done',up:1234.5,down:1234.5},0);thinStrip();
    edit();size('speed','x16');
    check(card('speed').getBoundingClientRect().top>=card('route').getBoundingClientRect().bottom,'x16 keeps its own line');
    tool('Cancel');
    {
        const original=hostLayouts.pro;
        const pick=(selector,value)=>{
            const control=get(selector);
            control.value=value;
            check(control.value===value,'editor choice available '+value);
            control.dispatchEvent(new Event('change'));
        };
        edit();
        pick('.tg-db-target','phone');
        check(get('.tg-db-phone-preview') && card('route').dataset.style==='compact','phone inherits desktop');
        check(labels('route')==='x1,x2,x4,x8'&&labels('speed')==='x1,x2,x4,x8','phone shows only distinct network sizes');
        check(get('.tg-db-grid').getBoundingClientRect().width<=391 || innerWidth<=700,'phone-sized preview');
        for(const preset of ['compact','monitor','antenna','radio','multi']){
            pick('.tg-db-templates',preset);
            check(get('.tg-db-card') && view.scrollWidth<=view.clientWidth+1,'preset fits '+preset);
            if(preset==='monitor')check(card('stack') && card('compare'),'monitoring both panels');
            if(preset==='antenna')check(card('compare').dataset.style==='aerials','antenna plot');
        }
        pick('.tg-db-templates','radio');
        const plots=card('compare');
        check(plots.querySelectorAll('.tg-db-compare path').length>=1 &&
            !plots.innerHTML.includes('NaN'),'comparison paths');
        const grip=card('stack').querySelector('.tg-db-grip');
        check(grip,'grip in draft');
        grip.setPointerCapture=()=>{};
        const point={isPrimary:true,button:0,pointerId:10,clientX:10,clientY:20,preventDefault(){},stopPropagation(){}};
        grip.onpointerdown(point);
        grip.onpointermove({...point,clientX:55,clientY:100});
        check(get('.tg-db-resize-label') && card('stack').dataset.span==='2','grip previews before release');
        grip.onpointerup({type:'pointerup'});
        check(card('stack').dataset.span==='4' && card('stack').dataset.height==='3','two-axis resize');
        get('.tg-db-undo').click();
        check(card('stack').dataset.span==='2' && !card('stack').dataset.height,'single undo for resize');
        const order=()=>all('.tg-db-grid [data-widget]').map(n=>n.dataset.widget);
        const initial=order(), swapped=initial.slice();
        [swapped[0],swapped[2]]=[initial[2],initial[0]];
        const drag={dataTransfer:new DataTransfer(),preventDefault(){}};
        card(initial[0]).ondragstart(drag);card(initial[2]).ondrop(drag);
        check(order().join()===swapped.join(),'swap leaves intermediate widgets in place');
        get('.tg-db-undo').click();
        openTools(card('compare'));
        pick('.tg-db-tools .tg-db-mode','rates');
        get('.tg-db-tools input[type=checkbox]').click();
        pick('.tg-db-heights','3');
        check(card('compare').dataset.height==='3' && card('compare').dataset.style==='ratesfixed','height independent of mode');
        openTools(card('ant')).querySelector('input[type=checkbox]').click();
        tool('Save');await flush();tick();
        check(hostLayouts.pro===original && hostLayouts.phonepro.includes('compare=8-ratesfixed-h3') &&
            hostLayouts.phonepro.includes('ant=8-fit'),'separate phone storage '+hostLayouts.phonepro);
        check((innerWidth<=700)===!!card('compare'),'phone breakpoint');
        if(card('stack')){
            const deck=card('stack'),before=deck.textContent;
            deck.querySelectorAll('button')[1].click();
            check(deck.textContent!==before,'stack navigation');
        }
        edit();
        if(innerWidth>700)pick('.tg-db-target','phone');
        tool('Use main layout');tool('Save');await flush();tick();
        check(hostLayouts.phonepro==='2:auto' && hostLayouts.pro===original && !card('compare'),'resume inheritance');
        edit();
        const oldURL=URL.createObjectURL,oldClick=HTMLAnchorElement.prototype.click;
        let exported;
        URL.createObjectURL=blob=>{exported=blob;return 'blob:test';};
        HTMLAnchorElement.prototype.click=()=>{};
        tool('Export');URL.createObjectURL=oldURL;HTMLAnchorElement.prototype.click=oldClick;
        const portable=JSON.parse(await exported.text());
        check(portable.schema==='5gmodem-layout/1' && portable.layout.includes('ping-0=1') &&
            !shortKeys.some(k=>portable.layout.includes(k+'=')),'export uses portable indices');
        const upload=async content=>{
            const file=get('.tg-db-library input[type=file]');
            const bag=new DataTransfer();
            bag.items.add(new File([content],'layout.json'));
            file.files=bag.files;
            // Await the real File read. A virtual timer can expire before
            // Chrome's file thread has returned even a tiny layout.
            await file.onchange();
            check(!file.isConnected,'import finished updating the editor');
        };
        await upload('{"schema":"5gmodem-layout/1","layout":"route=2"}');
        check(get('.tg-db-notice') && card('route'),'invalid file leaves preview unchanged');
        await upload('{"schema":"5gmodem-layout/1","layout":"stack=8-signal,ping-0=1,compare=8-cells"}');
        check(card('ping') && card('compare') && card('stack') && hostLayouts.pro===original,'portable import previews only '+[!!card('ping'),!!card('stack'),!!card('compare'),hostLayouts.pro,get('.tg-db-notice')?.textContent]);
        get('.tg-db-undo').click();
        check(!card('compare') && card('route'),'undo import');
        tool('Cancel');
    }
    {
        const before={...sample};
        sample.iface='net0';
        tick();edit();tool('Gallery');
        check(overviewReads===0,'no device reads from gallery or default layout');
        check(['second','modems','watchdog','gps','quality','handover'].every(key=>!card(key)),'optional widgets start hidden');
        get('[data-add=modems]').click();
        tool('Gallery');get('[data-add=watchdog]').click();
        await flush();tick();
        const devices=all('.tg-db-device');
        check(overviewReads===1 && devices.length===3,'two optional cards share one cache read '+overviewReads+' '+devices.length);
        if (innerWidth>=1050) check(devices[0].offsetTop===devices[1].offsetTop,'two modems side by side at x8');
        check(devices[0].ariaCurrent==='true' && !devices[0].textContent.includes('Fixture B'),'selection follows the modem tab');
        check(devices[1].textContent.includes('5G NSA') && devices[1].textContent.includes('Access limited') &&
            [...devices[1].querySelectorAll('strong')].map(e=>e.textContent).join()==='−103,14,8,4','second device readings');
        check(devices[2].textContent.includes('No data')&&!devices[2].querySelector('strong'),'no fallbacks for empty snapshots');
        check(card('watchdog').textContent.includes('Data session lost') &&
            get('.tg-db-watch-fields > div:last-child b').textContent==='≥1','only observed recoveries count');
        check(!card('second') && !card('gps') && !card('quality') && !card('handover'),'new widgets only by request');
        for (const key of ['second','quality','handover','gps']) {
            tool('Gallery'); get('[data-add='+key+']').click();tick();
        }
        check(card('second').querySelector('.tg-glance .tginfo-general') &&
            card('second').textContent.includes('Fixture B') && !card('second').querySelector('[id]'),
            'read-only second card has the shared summary with no live form IDs');
        check(!card('gps').querySelector('img'),'no tile requests in the editor');
        for (const style of ['smooth','bars','ring','value']) {
            setStyle('modems',style);tick();
            const row=card('modems').querySelectorAll('.tg-db-device')[1];
            const meters=[...row.querySelectorAll('.tg-db-meter')], orbits=row.querySelectorAll('.tg-db-orbit');
            const count=style==='smooth'?1:12;
            check(style==='ring'?orbits.length===4:!orbits.length,'device rings '+style);
            check(['value','ring'].includes(style)?!meters.length:meters.length===4 &&
                meters.every(m=>m.children.length===count && m.firstChild.offsetWidth>0),'device scale '+style);
            check(row.scrollWidth<=row.clientWidth+2,'device fits '+innerWidth+' '+style);
        }
        for (const key of ['modems','watchdog','quality','handover','gps']) {
            const buttons=[...widths(card(key))];
            check(buttons.map(b=>b.textContent).join()===(key==='gps'?'x2,x4,x8,x16':'x4,x8,x16'),'overview sizes '+key);
            for(const b of buttons){
                b.click();tick();
                const current=card(key);
                check(current.scrollWidth<=current.clientWidth+2,'overview overflow '+key+' '+innerWidth);
            }
        }
        get('.tg-db-tool-head button').click();
        tool('Cancel');
        draftSlots[1]='1:4142:second=16,modems=8-bars,watchdog=8,route=1,ping-0=1,ping-1=1,ping-2=1,services-0=1,services-1=1,speed=1,quality=8,handover=8,gps=8,checks=8,rsrp=4,sinr=4,rsrq=4,rssi=4,carriers=8,ant=8,hist=16';
        edit();tool('My sets');await flush();get('.tg-db-sets button').click();
        await flush();tick();
        check(['second','modems','watchdog','quality','handover','gps'].every(key=>card(key)) &&
            card('modems').dataset.style==='bars','restore optional cards as a set');
        check(view.scrollWidth<=view.clientWidth+1,'two-modem set fits '+innerWidth);
        tool('Cancel');delete draftSlots[1];
        if(!before.iface) delete sample.iface;
        Object.assign(sample,before);tick();
    }
    {
        const original=hostLayouts.pro, before=writes.length;
        const saved=JSON.stringify(hostLayouts), tmp={...sample};
        edit();tool('Gallery');
        check(get('[data-add=group1]') && get('.tg-db-gallery').scrollWidth<=get('.tg-db-gallery').clientWidth+1,'gallery fits');
        get('[data-add=group1]').click();
        const input=get('.tg-db-slots select');
        input.value='b';input.dispatchEvent(new Event('change'));
        check(card('group1').dataset.style==='fbacd','swap duplicate fields');
        get('.tg-db-tool-head button').click();
        get('.tg-db-meter-default [value=ring]').click();
        const validMetrics=['sinr','rsrp','rsrq','rssi'].filter(key=>sample[key]!=null);
        check(card('group1').querySelectorAll('.tg-db-orbit').length===4 &&
            card('group1').querySelectorAll('.tg-db-orbit:not([hidden])').length===validMetrics.length &&
            !card('group1').querySelector('.tg-db-meter'),'group follows ring choice');
        check(card('group1').scrollWidth<=card('group1').clientWidth+2,'group rings fit');
        get('.tg-db-meter-default [value=value]').click();
        check(!card('group1').querySelector('.tg-db-meter,.tg-db-orbit'),'group follows numbers choice');
        get('.tg-db-meter-default [value=bars]').click();
        tool('Gallery');get('[data-add=timeline]').click();
        tool('Gallery');get('[data-add=checks]').click();
        tool('Gallery');get('[data-add=stack]').click();
        check(card('stack').dataset.style==='smart','new stack opts into status');
        for(const key of ['group1','checks','timeline']){
            const widget=card(key);
            for(const b of [...widths(widget)]){
                b.click();tick();
                const current=card(key);
                check(current.scrollWidth<=current.clientWidth+2,'new width '+innerWidth+' '+key+' '+current.scrollWidth+'/'+current.clientWidth);
                for (const track of current.querySelectorAll('.tg-db-choice .tg-db-meter')){
                    check(track.offsetHeight<=14 && track.getBoundingClientRect().bottom<=track.parentNode.getBoundingClientRect().bottom+1,'group meters stay inside their cells');
                }
            }
        }
        get('.tg-db-tool-head button').click();
        tool('My sets');await flush();
        get('.tg-db-sets input').value='Сигнал';
        get('.tg-db-sets button').click();await flush();
        check(draftSlots[1].includes('group1=16-fbacd')&&!draftSlots[1].includes('github'),'safe named draft');
        get('.tg-db-tool-head button').click();tool('Cancel');
        check(JSON.stringify(hostLayouts)===saved && !card('group1'),'preset never saves active layout');
        edit();tool('My sets');await flush();get('.tg-db-sets button').click();
        check(card('group1')&&card('checks')&&hostLayouts.pro===original,'preset preview');
        tool('Save');await flush();tick();
        check(card('group1').dataset.style==='fbacd' && card('timeline'),'restore new cards');
        get('.tg-db-combo-fields button:nth-child(2)').click();
        check(get('.tg-db-combo-fields button:nth-child(2)').getAttribute('aria-pressed')==='true','select shared history');
        const range=get('.tg-db-rails input');
        check(get('.tg-db-rails').querySelectorAll('svg').length===3 && get('.tg-db-rails').textContent.includes('RSRP'),'signal, throughput and latency tracks');
        range.value='5';range.dispatchEvent(new Event('input'));
        check(get('.tg-db-span-label').textContent==='No sample','no invented earlier route');
        check(get('.tg-db-beats [data-beat=empty]'),'unobserved checks stay empty');
        card('timeline').scrollIntoView({block:'center',behavior:'instant'});await flush();tick();
        range.value='360';range.dispatchEvent(new Event('input'));
        check(get('.tg-db-span-label').textContent.includes('Connected'),'restore earlier active link');
        card('checks').scrollIntoView({block:'center',behavior:'instant'});await flush();tick();
        check(get('.tg-db-beats [data-beat=ok]') && get('.tg-db-beats [data-beat=lost]') &&
            card('checks').textContent.includes('1/2'),'historical probes, no repeated cached result');
        card('stack').scrollIntoView({block:'center',behavior:'instant'});await flush();
        sample.mtherm='2';tick();await flush();
        check(card('stack').textContent.includes('Hot'),'reported thermal alert '+card('stack').dataset.style+' '+card('stack').textContent);
        Object.keys(sample).forEach(k=>delete sample[k]);Object.assign(sample,tmp);
        hostLayouts.pro=original;
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        check(!card('group1') && writes.length===before && count===ticks.length,'return to existing layout without extra polling');
    }
    if(innerWidth===390 || innerWidth===1160 || innerWidth===1000){
        const native=window.IntersectionObserver, old=sample.rsrp;
        let observe;
        window.IntersectionObserver=class {
            constructor(cb){this.cb=cb;}
            observe(node){if(node.classList.contains('tg-db-value')) observe=visible=>this.cb([{target:node,isIntersecting:visible}]);}
            disconnect(){}
        };
        hostLayouts.pro='97:rsrp=8-smooth,stack=8-signal';
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        const signal=card('rsrp'), current=()=>signal.querySelector('strong').textContent;
        const before=current();
        observe(false);
        sample.rsrp=-123;tick();
        check(current()===before,'defer offscreen readout');
        observe(true);
        check(current().includes('123'),'paint current sample on return');
        sample.rsrp=old;tick();
        check(current()===before,'resume live updates');
        window.IntersectionObserver=native;
    }
    hostLayouts.pro=pro;hostLayouts.look='2:soft-auto';
    document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    const requestsBeforeTick=layoutRPC.length;
    tick();tick();check(layoutRPC.length===requestsBeforeTick,'no extra reads on poll');
    edit();size('speed','x4');window.failLayout=true;tool('Save');await flush();
    check(get('.tg-db-edit') && get('.tg-db-notice') && hostLayouts.pro===pro,'write failure keeps preview');
    window.failLayout=false;tool('Cancel');
    edit();size('speed','x4');hostLayouts.pro='50:traffic=8';
    tool('Save');await flush();
    check(get('.tg-db-edit') && get('.tg-db-notice') && hostLayouts.pro==='50:traffic=8','other session wins');
    tool('Cancel');await flush();
    check(card('traffic') && !card('speed'),'cancel reloads latest layout');
    hostLayouts.pro=pro;
    document.dispatchEvent(new Event('visibilitychange'));await flush();
    edit();openTools(card('freq')).querySelector('[title="Remove widget"]').click();
    openTools(card('reboot')).querySelector('[title="Remove widget"]').click();
    openTools(card('route')).querySelector('[title="Move later"]').click();
    tool('Save');await flush();tick();
    check(!card('freq') && !freq.offsetHeight && !card('reboot') && !reboot.offsetHeight,'hidden widgets stay hidden');
    document.body.classList.add('sc-simple');await flush();tick();
    document.body.classList.remove('sc-simple');await flush();tick();
    check(!card('freq') && !card('reboot') && !card('route').classList.contains('tg-db-pinned'),'unified order and visibility survive reload');
    hostLayouts.pro=pro;
    document.dispatchEvent(new Event('visibilitychange'));await flush();
    // The independently saved widget rows above the card may have different heights.
    const cardLayout=()=>{
        const {height,width,left,top}=modem.getBoundingClientRect();
        return [height,width,left,top-get('.tg-db-strip').getBoundingClientRect().bottom];
    };
    const proCard=cardLayout();
    document.body.classList.add('sc-simple');await flush();tick();
    const simpleCard=cardLayout();
    check(proCard.every((v,n)=>Math.abs(v-simpleCard[n])<0.5),
        'stable Network card '+innerWidth+' '+JSON.stringify([proCard,simpleCard]));
    check(get('.tg-db-head').offsetHeight && card('speed') && card('route') && !card('reboot') &&
        !get('.tg-db-grid').offsetHeight && !get('.tg-arr-open').offsetHeight,'simple has the same editor');
    check(!card('ttl')&&!card('freq')&&!card('hist')&&!card('trial')&&!card('rsrp')&&!card('cell')&&!card('ant'),
        'simple keeps only everyday controls');
    const noRestart=()=>check(!card('reboot') && !reboot.offsetHeight && !get('#doctorn,#doctor-log'),
        'no restarts or automatic repair in simple mode');
    noRestart();
    hostLayouts.simple='1:route=4,reboot=8,speed=4,temp=8';
    document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    noRestart();
    check(card('route') && card('speed') && card('temp'),'ignore only the obsolete simple restart widget');
    checkSensors();
    edit();tool('Reset');noRestart();checkDefaultStrip();
    for(const k of ['traffic','temp','time','ant','chart']){
        const picker=get('.tg-db-toolbar select');
        check(!picker.querySelector('[value="freq"],[value="ttl"],[value="trial"],[value="reboot"]'),'no advanced settings');
        picker.value=k;picker.dispatchEvent(new Event('change'));
        check(card(k),'optional simple widget '+k);
    }
    size('speed','x16');size('traffic','x8');setStyle('temp','ring');geometry();tool('Save');await flush();
    const basic=hostLayouts.simple;
    check(basic.includes('temp=4-ring') && dial('temp'),'simple style stored on the host');
    check(basic!=='0:auto' && hostLayouts.pro===pro && !localStorage.getItem('5gmodem.widgets.simple.v1'),'separate saved layouts');
    document.body.classList.remove('sc-simple');await flush();tick();
    check(card('speed').dataset.span==='0.5' && card('cell')?.contains(cell) && card('freq')?.contains(freq),'restore Pro');
    edit();size('speed','x4');
    document.body.classList.add('sc-simple');tick();await flush();
    check(!get('.tg-db-edit') && card('speed').dataset.span==='4' && card('traffic').dataset.span==='2','simple reload discards Pro preview');
    check(dial('temp') && card('temp').dataset.style==='ring', 'ring restored after switching modes');
    edit();tool('Reset');noRestart();checkDefaultStrip();check(!card('traffic') && !card('cell'),'reset only simple');tool('Cancel');
    document.body.classList.remove('sc-simple');tick();await flush();
    check(card('speed').dataset.span==='0.5' && all('.netpri-st').length===1 && !writes.length && count===ticks.length,
        'switching layouts preserves actions without polling');
    get('.tg-design button:last-child').click();
    check(!get('.tg-route-arrow'),'no arrows in Classic');
    const classicDots=all('.tg-uplink .netpri-health');
    check(classicDots.length===links.length,'Classic has one status marker per uplink');
    for(const dot of classicDots){
        checkGlow(dot);
        check(getComputedStyle(dot.parentElement).overflowY==='visible','Classic glow above and below the IP');
        const d=dot.getBoundingClientRect(), a=dot.nextElementSibling.getBoundingClientRect();
        check(Math.abs((d.top+d.bottom-a.top-a.bottom)/2)<=1,'Classic marker centered beside address');
    }
    check(!blockExpanded('freq') && !freq.querySelector('.open') && !history.querySelector('.open'),
        'restored collapsed Classic sections');
    check(getComputedStyle(get('#rsrpn')).display!=='none','Classic keeps signal rows');
    reboot.querySelector('h3').click();
    check(!reboot.querySelector('.tg-collapse.open') && localStorage.getItem('5gm-blk-reboot')==='0',
        'Classic title still collapses a section');
    check(Math.abs(toolbar().right-toolsRect.right)<1,'eye stays in place in Classic');
    check(mount.querySelector('.netpri-st')&&!get('.tg-speed-verb'),'classic');
    if(innerWidth<=700) check(get('.tg-mv-tabs').offsetHeight && freq.offsetHeight &&
        document.body.dataset.mvtab==='freq','restore selected Classic mobile tab');
    check(!get('.tg-db-head').offsetHeight && !!get('.tg-arr-open').offsetHeight===(innerWidth>700),'Classic keeps desktop block editor');
    if(innerWidth>700){
        get('.tg-arr-open').click();
        check(host.classList.contains('tg-arr-edit') && get('.tg-arr-done').offsetHeight,'Classic arrangement');
        get('.tg-design button:first-child').click();tick();await flush();
        check(!host.classList.contains('tg-arr-edit') && get('.tg-db-head').offsetHeight && card('freq'),'leaving Classic closes its editor');
        get('.tg-design button:last-child').click();
    }
    document.body.classList.add('sc-simple');tick();
    check(!modem.classList.contains('tg-db-ready') && !get('.tg-summary-mark,.tg-ip-stack') && get('#modemip6n').offsetHeight && get('#phone').offsetHeight &&
        !get('.tg-db-more') && !get('.tg-board').offsetHeight,'Classic simple keeps its own Network card');
    noRestart();
    check(!conn.querySelector('.tg-conn-label').offsetHeight && !conn.querySelector('.tg-conn-speed').offsetHeight,
        'keep Classic session layout');
    get('.tg-design button:first-child').click();tick();await flush();
    noRestart();
    check(modem.classList.contains('tg-db-ready') && card('route'),'New simple restores the summary and widgets');
    check(headingFont('#modemname-text')===proFont,'same modem title in simple and Pro on Network');
    get('.tg-design button:last-child').click();tick();await flush();
    check(!modem.classList.contains('tg-db-ready') && !get('.tg-summary-mark') && !get('.tg-board').offsetHeight,
        'switching in simple mode restores Classic');
    document.body.classList.remove('sc-simple');tick();
    check(!modem.classList.contains('tg-db-ready') && reboot.offsetHeight,'classic Pro restores original card and restart');
    get('.tg-design button:first-child').click();tick();
    checkOpen();
    check(bandLoads===historyOpens && bandLoads>0,'band and history loaders notified on opening');
    check(card('speed').dataset.span==='0.5','width survives classic');
    edit();
    check(!root.classList.contains('tg-design-morph')&&!movers(modem).length,'editor sees final card bounds on immediate click');
    halfChecks();tool('Save');await flush();tick();pinned();geometry();
    const storedChecks=savedRows().filter(r=>r[2]==='half');
    check(storedChecks.length===np+ns&&storedChecks.every(r=>r[1]===.5),'saved half heights');
    check(writes.length===0 && count===ticks.length && all('[data-host]').length===np,'independent actions with no extra polling');
    for (const tile of all('.tg-db-stack > [data-tile]')){
        const checkBtn=tile.querySelector('.netpri-btn');
        check(Math.abs(checkBtn.offsetHeight-tile.offsetHeight)<2 && checkBtn.offsetHeight>=44,'full hit target on half check');
    }
    get('.netpri-st').click();
    check(writes.length===1 && writes[0][0]==='start','one click starts one test');
    checkStopIcon(get('.netpri-st'),'after start');
    const meter=get('.tg-speed-meter');
    check(getComputedStyle(get('.netpri-st'),'::before').content==='none','no full-button progress');
    check(meter.offsetHeight===4 && meter.getBoundingClientRect().top>=get('.tg-speed-icon').getBoundingClientRect().bottom,'meter below control');
    edit();
    for (const w of ['x2','x4','x8','x12','x16']) {
        size('speed',w);
        const speed=get('.netpri-st');
        checkStopIcon(speed,'preview '+w);
        check(speed.closest('.tg-db-net').inert,'preview preserves running state '+w);
        speed.querySelector('.netpri-sub').textContent='Интернетометр';
        speed.querySelector('.netpri-st-unit').textContent='Мбит/с';
        for(const pair of speed.querySelectorAll('.netpri-st-pair')) pair.dataset.unit='Мбит/с';
        for(const n of speed.querySelectorAll('.netpri-st-num')) n.textContent='1234.5';
        geometry();
        const bounds=speed.getBoundingClientRect(), fields=[];
        for(const n of speed.querySelectorAll('.netpri-sub,.tg-speed-icon,.netpri-st-pair,.netpri-st-unit')){
            if(!n.offsetHeight||getComputedStyle(n).visibility==='hidden')continue;
            const r=n.getBoundingClientRect();
            check(r.left>=bounds.left-1 && r.right<=bounds.right+1 && n.scrollWidth<=n.clientWidth+1,
                'active speed fits '+w+' '+n.className+' '+n.scrollWidth+'/'+n.clientWidth);
            for(const other of fields) check(r.left>=other.right || r.right<=other.left ||
                r.top>=other.bottom || r.bottom<=other.top,'active speed overlap '+w+' '+n.className);
            fields.push(r);
        }
    }
    tool('Cancel');tick();
    check(writes.length===1 && card('speed').dataset.span==='0.5','preview never restarts the speed test');
    get('.netpri-st').click();
    check(writes.length===2 && writes[1][0]==='stop','one click stops');
    get('[data-iface=net1]').click();await flush();
    check(writes[2].join(' ')===(L.env.desktop||links.length===2?'order --select net1 net0':'order --select net1 net0 net2'),'real order action');
    sample.registration='SIM not inserted';tick();
    check(!get('.tg-summary-mark'),'no stale watermark after SIM removal');
    sample.registration='1';tick();watermark();
    {
        const previous=JSON.stringify(hostLayouts), before=writes.length;
        // A USB removal can reset the summary before the first absent poll.
        // Interleave speed with readings so its visible index changes offline.
        hostLayouts.pro='101:route=1,rsrp=8-ring,speed=1,cell=16,freq=8,hist=0';
        hostLayouts.phonepro='101:auto';
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        edit();size('rsrp','x4');size('speed','x2');
        mobileview.reset();unplug();await flush();checkOffline();
        check(get('.tg-db-edit') && card('speed').dataset.style!=='compact','keep draft through USB reset');
        size('speed','x4');unplug();mobileview.tick({error:'busy'});
        check(card('speed').dataset.span==='1','offline resize affects the right widget');
        get('.tg-db-undo').click();
        check(card('speed').dataset.span==='0.5' && card('speed').dataset.style!=='compact','offline undo');
        const order=()=>all('.tg-db-card[data-widget]').map(n=>n.dataset.widget).join(',');
        const initialOrder=order();
        openTools(card('speed')).querySelector('[title="Move earlier"]').click();
        check(order()!==initialOrder,'offline move skips hidden readings');
        openTools(card('speed')).querySelector('[title="Remove widget"]').click();
        check(!card('speed'),'offline removal acts on visible rows');
        get('.tg-db-undo').click();get('.tg-db-undo').click();
        check(order()===initialOrder,'undo restores offline order');
        tick();await flush();
        check(get('.tg-db-edit') && card('rsrp').dataset.span==='1' && card('speed').dataset.style!=='compact',
            'reconnect restores unsaved radio and speed changes');
        openTools(card('freq')).querySelector('[title="Remove widget"]').click();
        unplug();await flush();checkOffline();
        check(get('.tg-db-edit') && !get('.tg-db-undo').disabled,'keep undo stack on first absent poll');
        tool('Save');await flush();checkOffline();
        check(hostLayouts.pro.includes('rsrp=4-ring,speed=2') && hostLayouts.pro.includes('hist=0'),
            'save complete live draft while offline '+hostLayouts.pro);
        tick();check(card('rsrp').dataset.span==='1' && !card('freq') && !get('.tg-db-edit'),'saved edits survive reconnect');
        hostLayouts.pro='105:route=1,speed=1,rsrp=8-ring,cell=16,freq=8,hist=0';
        hostLayouts.phonepro='105:auto';
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
        check(card('rsrp')?.dataset.style==='ring','restore modem-specific test layout');
        unplug();checkOffline();
        edit();size('speed','x2');unplug();tool('Save');await flush();checkOffline();
        check(hostLayouts.pro.includes('speed=2') && hostLayouts.pro.includes('rsrp=8-ring,cell=16,freq=8') &&
            hostLayouts.pro.includes('hist=0'),'network edit retains unavailable widgets and explicit removals');
        edit();tool('Reset');tool('Save');await flush();
        check(hostLayouts.pro.includes('rsrp=8-ring') && hostLayouts.pro.includes('hist=0'),
            'network defaults do not reset radio layout');
        tick();
        check(card('rsrp')?.dataset.style==='ring' && card('freq') && !card('hist'),'restore radio controls on reconnect');
        hostLayouts.pro='110:auto';
        unplug();document.dispatchEvent(new Event('visibilitychange'));await flush();
        edit();size('speed','x2');tick();tool('Save');await flush();
        check(card('rsrp') && card('freq') && card('speed')?.dataset.span==='0.5' &&
            hostLayouts.pro.includes('speed=2') && card('speed').dataset.style!=='compact',
            'first offline save keeps automatic radio discovery '+hostLayouts.pro);
        unplug();
        document.body.classList.add('sc-simple');await flush();checkOffline();
        edit();tool('Cancel');
        document.body.classList.remove('sc-simple');await flush();
        get('.tg-design button:last-child').click();await flush();
        check(!get('.tg-db-switch button').offsetWidth && mount.querySelector('.netpri-st'),'Classic retains its controls');
        get('.tg-design button:first-child').click();mobileview.redraw(absent);await flush();checkOffline();
        check(writes.length===before,'offline customization never changes network or speed test state');
        Object.assign(hostLayouts,JSON.parse(previous));
        document.dispatchEvent(new Event('visibilitychange'));await flush();tick();
    }
    // The main editor still works if all network modules are turned off.
    const extraWrites=writes.length;
    mount.tgModules.keys.length=0;
    mount.dispatchEvent(new Event('tg-net-ready'));
    check(!card('route') && !card('speed') && card('freq') && card('reboot'),'grid without network modules');
    edit();size('freq','x8');tool('Cancel');
    check(extraWrites===writes.length,'control-only grid does not change networking');
    dashboard.reset();
    check(modem.classList.contains('tg-db-ready') && !get('.tg-summary-mark'),'reset clears the readings but keeps the New card');
    check([ttl,reboot,freq,cell,history].every(n=>n.parentNode===host) &&
        [diversity,nb,comparison].every(n=>n.parentNode===cellBody),'restore original controls and notes');
    check(mount.querySelector('.netpri-st')&&all('.netpri-st').length===1,'missing modem does not hide routes');
    host.remove();
    document.documentElement.classList.add('tg-private');
    sample.iface='net0';
    links[0].limited=true;links[0].live=false;links[1].live=true;
    const loading=E('div'), head=E('div');
    let probeDone, probes=0, filled=false;
    const esimView=new Function('modemtabs','desktopPath','esimExec','HD','setHead','E','_','return ({'+esimRender+'})')(
        {attach:opts=>modemtabs.attachGlance(opts.path,opts.reserve),afterGlance:modemtabs.afterGlance},'1-1',
        args=>new Promise(resolve=>{if(args[0]==='status-probe')probes++;probeDone=resolve;}),
        {main:head},o=>head.textContent=o.main,E,_);
    esimView._shell=body=>{loading.append(head,body);return loading;};
    esimView._fillBody=()=>{filled=true;};
    const originalFrame=window.requestAnimationFrame;
    let firstFrame;
    window.requestAnimationFrame=fn=>{firstFrame=fn;};
    get('#view').appendChild(esimView.render([{},{}]));
    window.requestAnimationFrame=originalFrame;
    let provideLook;
    const readSettings=fs.exec;
    fs.exec=(file,args)=>args[0]==='widgets'?new Promise(resolve=>{provideLook=()=>resolve(readSettings(file,args));}):readSettings(file,args);
    firstFrame();
    fs.exec=readSettings;
    check(get('#view').firstChild.querySelector('.tg-glance-loading'),'summary placeholder above eSIM');
    check(loading.textContent==='Checking eSIM support…' && !probes,'only one pending eSIM label before the probe');
    const pollHeader=ticks.at(-1);
    await flush();
    check(!get('.tg-glance .tg-sum-modemname'),'no secondary card with default look while saved appearance is pending');
    provideLook();
    await flush();
    check(probes===1 && !filled && get('.tg-glance .tg-sum-modemname') &&
        get('#view').firstChild.classList.contains('tg-glance'),'cached header before eSIM finishes');
    sample.age=57;await pollHeader();
    check(get('.tg-glance-loading') && !get('.tg-sum-phone'),'stale data cannot fill the reserved summary during probe');
    sample.age=2;
    probeDone({available:1});await flush();
    check(filled&&!head.classList.contains('spinning'),'one eSIM result and clean loading state');
    loading.remove();
    const glance=get('.tg-glance');
    check(get('.tg-sum-lamp.limited') && get('.tg-sum-text').textContent==='Access limited' &&
        get('.tg-sum-line').title==='An allowlist may be active',
        'secondary card follows selected modem even with active Wi-Fi');
    sessionRows(get('.tg-sum-connst'));
    if(innerWidth<=580) check(get('.tg-sum-line').getBoundingClientRect().top<
        get('.tg-sum-modemname > span').getBoundingClientRect().bottom,'compact verdict next to title on mobile');
    check(watermark()===smallLogo,'same compact companion artwork');
    check(Math.abs(toolbar().right-toolsRect.right)<1,'same toolbar on companion pages');
    check(!/RSRP|RSRQ|SINR|RSSI/.test(glance.textContent),'no duplicate radio metrics on secondary pages');
    check(!glance.querySelector('.tg-db-more') && all('.tg-glance .tg-air-carrier').length===2,'shared compact carriers');
    check(!glance.querySelector('.tg-air-carrier .tginfo-freq')?.offsetWidth,'companion hides frequencies');
    check(!glance.querySelector('[id]')&&getComputedStyle(glance.querySelector('.tginfo-general')).display==='grid','shared card, no form ID collisions');
    check(all('.tg-glance .tg-private-field').length===4&&get('.tg-sum-modemip').textContent===sample.ipaddr,'private IPv4, IPv6, APN and phone');
    for (const field of all('.tg-glance .tg-private-field')) {
        check(getComputedStyle(field).visibility==='hidden' && getComputedStyle(field,'::after').visibility==='visible','masked on first draw');
    }
    check(getComputedStyle(get('.tg-sum-operator')).visibility==='visible','public operator remains visible');
    const ipTrigger=glance.querySelector('.tg-ip-stack summary');
    ipTrigger.click();
    check(!get('.tg-sum-modemip6').offsetHeight,'private mode never displays IPv6 popup');
    ipTrigger.click();
    document.documentElement.classList.remove('tg-private');
    check(!get('.tg-sum-modemip6').offsetHeight&&get('.tg-sum-phone').offsetHeight&&get('.tg-sum-apnline').offsetHeight,'secondary summary fields');
    check(get('.tg-sum-phone').textContent===sample.phone,'secondary summary preserves international MSISDN');
    ipTrigger.click();
    check(get('.tg-sum-modemip6').offsetHeight && get('.tg-sum-modemip6').textContent===sample.ipaddr6,'IPv6 popup on secondary pages');
    ipTrigger.blur();
    check(!get('.tg-sum-modemip6').offsetHeight,'focus loss closes popup');
    check(glance.scrollWidth<=glance.clientWidth+1,'summary card fits '+innerWidth+' '+glance.scrollWidth+'/'+glance.clientWidth);
    const full=glance.offsetHeight;
    const bandTop=()=>glance.querySelector('.tg-air-line').getBoundingClientRect().top-glance.getBoundingClientRect().top;
    const radioTop=bandTop();
    const badge=glance.querySelector('.tginfo-ca');
    check(badge && badge.offsetWidth && badge.textContent==='2CA' && getComputedStyle(badge).gridColumnStart==='2' &&
        !glance.querySelector('.tginfo-dist'),'2CA is adjacent to on-air label without a distance');
    const radio=badge.parentElement, label=document.createElement('span');
    const radioTitle=getComputedStyle(radio,'::before');
    Object.assign(label.style,{position:'absolute',whiteSpace:'nowrap',font:radioTitle.font});
    label.textContent=radioTitle.content.replace(/^"|"$/g,'');
    document.body.appendChild(label);
    const caOffset=badge.getBoundingClientRect().left-radio.getBoundingClientRect().left;
    check(caOffset<=label.offsetWidth+14,'no reserved space before CA '+caOffset+'/'+label.offsetWidth);
    label.remove();
    const initialMode=sample.mode;
    sample.mode='5G NSA | B7 + B3 + B3 + B20 + n78 + n78';
    await pollHeader();
    const bands=glance.querySelector('.tg-air-line');
    const nr=[...bands.querySelectorAll('.tginfo-band-nr')];
    check(nr.length===2 && Math.abs(nr[0].getBoundingClientRect().top-nr[1].getBoundingClientRect().top)<1,
        'both NR carriers stay on the same line in the companion card '+innerWidth);
    check(bands.querySelectorAll('.tginfo-band').length===6 && bands.scrollWidth<=bands.clientWidth+1 &&
        bands.scrollHeight<=bands.clientHeight+1 && glance.offsetHeight===full && Math.abs(bandTop()-radioTop)<.5,
        'all NSA carriers fit the same companion card '+innerWidth);
    sample.mode=initialMode;
    for(const streams of [2,4,null]){
        sample.pmimo=streams;sample.bs_distance=streams?1170:null;
        await pollHeader();
        const rank=glance.querySelector('.tg-radio-rank');
        check(streams?rank.textContent==='MIMO '+streams+'×'+streams:!rank.textContent.includes('MIMO'),
            'companion refreshes the receive mode');
        check(glance.offsetHeight===full && Math.abs(bandTop()-radioTop)<.5,'no jump on companion radio updates '+innerWidth);
    }
    const section=E('section',{},E('div',{class:'cbi-section-node'}));
    get('#view').append(section);
    appearanceActions(section);await flush();
    const [tint,meterSelect]=section.querySelectorAll('.tg-look-options select');
    check(tint.value==='soft' && meterSelect.value==='auto' && !meterSelect.disabled,'load appearance');
    const background=()=>getComputedStyle(glance).backgroundImage;
    check(glance.dataset.modernRat==='lte' && background().includes('gradient'),'soft LTE background');
    const light=background(), savedPro=hostLayouts.pro;
    tint.value='full';tint.dispatchEvent(new Event('change'));await flush();
    check(background()!==light && background().includes('gradient'),'vivid background');
    tint.value='none';tint.dispatchEvent(new Event('change'));await flush();
    check(!background().includes('gradient'),'plain background');
    const tileFill=E('div',{class:'tg-mbar-fill'});
    const testTile={fill:tileFill,bar:E('div',{class:'tg-mbar'},E('div',{class:'tg-mbar-t'},tileFill))};
    const smsMeter=E('div',{class:'tg-sms-kpi memory'},E('progress',{value:33,max:100}));
    const pending=E('div',{class:'tg-mbar tg-modem-progress'},E('div',{class:'tg-mbar-t'}));
    section.append(testTile.bar,smsMeter,pending);
    mutil.tileMeter(testTile,67,2);
    mutil.readingScale(smsMeter,33,'#00aa44');
    check(tileFill.offsetHeight && !testTile.bar.querySelector('i'),'readings can precede appearance');
    check([...meterSelect.options].map(n=>n.value).join()==='auto,bars,ring,value','same meter choices in settings');
    for (const style of ['ring','value']) {
        meterSelect.value=style;meterSelect.dispatchEvent(new Event('change'));await flush();
        check(hostLayouts.look.endsWith(':none-'+style) && hostLayouts.pro===savedPro,'save shared style '+style);
        for(const target of [testTile.bar,smsMeter]){
            const extra=target.querySelector('.tg-cell-scale');
            check(extra && extra.dataset.meter===style && !!extra.offsetWidth===(style==='ring'),
                'secondary page inherits '+style);
        }
    }
    meterSelect.value='bars';meterSelect.dispatchEvent(new Event('change'));await flush();
    checkSegments(testTile.bar.querySelector('.tg-cell-scale'),67,'statistics, alignment and GPS');
    checkSegments(smsMeter.querySelector('.tg-cell-scale'),33,'SMS storage');
    check(!tileFill.offsetHeight && pending.firstChild.offsetHeight && !pending.querySelector('i'),'action progress stays smooth');
    mutil.tileMeter(testTile,0,0,4);
    checkSegments(testTile.bar.querySelector('.tg-cell-scale'),0,'minimum smooth width is not a segment');
    mutil.tileMeter(testTile,null,null);
    mutil.readingScale(smsMeter,null);
    check(!section.querySelector('.tg-cell-scale'),'unknown capacity and unavailable readings clear their tracks');
    testTile.bar.remove();smsMeter.remove();pending.remove();
    check(hostLayouts.look.endsWith(':none-bars') && hostLayouts.pro===savedPro,'appearance does not overwrite layouts');
    window.failLayout=true;tint.value='soft';tint.dispatchEvent(new Event('change'));await flush();
    check(tint.value==='none' && section.querySelector('[role=status]').textContent,'failed save keeps original look');
    window.failLayout=false;
    check(!get('.tg-look-details') && get('.tg-look-privacy'), 'no obsolete summary switch in settings');
    sample.rx_bytes='1000000';sample.tx_bytes='2000000';sample.age=12;
    await pollHeader();
    for(const age of [10,8]) {
        sample.age=age;sample.conn_time_sec+=2;
        sample.rx_bytes=String(Number(sample.rx_bytes)+2000000);
        await pollHeader();
    }
    const speedRow=()=>glance.querySelector('.tg-conn-speed');
    check(parseFloat(speedRow().children[0].textContent.slice(2))>0 && speedRow().children[1].textContent==='↑ 0',
        'fast updates can accumulate enough time for a rate');
    sample.rx_bytes='11000000';sample.tx_bytes='7000000';sample.age=2;sample.conn_time_sec+=6;
    await pollHeader();
    if(innerWidth>=1100) check(glance.offsetHeight===full,'traffic updates keep summary height');
    check([...speedRow().children].every(n=>parseFloat(n.textContent.slice(2))>0) &&
        speedRow().textContent.includes('Mbps'),'measured speed replaces zeroes');
    sample.age=0;sample.conn_time_sec=1;
    await pollHeader();
    initialSpeed(glance);
    check(get('.tg-sum-connst').textContent.includes('120'),'no rate across sessions, totals preserved');
    sample.registration='SIM not inserted';await pollHeader();
    check(!get('.tg-summary-mark,.tg-glance .tg-private-field,.tg-glance .tg-conn-speed'),'secondary page drops SIM details immediately');
    sample.registration='1';await pollHeader();watermark();
    check(get('.tg-appearance-actions a').hash==='#widgets','editor link');
    const pane = kind => E('div',{class:'cbi-section tg-sms-pane tg-sms-'+kind},kind);
    const list=pane('listsec'),thread=pane('thsec'),compose=pane('newsec');
    const back=E('button',{class:'tg-sms-back'},'Back');
    const actions=E('div',{class:'tg-sms-thact'},['To e-mail','Delete'].map(title=>
        E('button',{class:'cbi-button',title},['↗',E('span',{class:'lbl'},title)])));
    thread.replaceChildren(E('div',{class:'tg-sms-th'},[back,E('div',{class:'tg-sms-who'},'Sender'),actions]),
        E('div',{class:'tg-sms-body'},E('div',{class:'tg-sms-bub'},'Test message')),
        E('div',{class:'tg-sms-comp'},E('textarea')));
    const kpi=(kind,title,value)=>E('div',{class:'tg-sms-kpi '+kind},[E('span',{},title),E('strong',{},value)]);
    const memory=kpi('memory','Архив роутера','150 / 1000');
    memory.append(E('small',{},'Свободно 850'),E('progress',{value:15,max:100}));
    const summary=E('div',{class:'tg-sms-summary'},[
        kpi('unread','Непрочитанные','3'),kpi('dialogs','Диалоги','6'),kpi('loaded','Загружено сообщений','150'),memory
    ]);
    const inbox=E('div',{class:'tg-sms','data-screen':'list','data-view':'dlg'},
        E('div',{class:'tg-sms-grid'},[list,summary,thread,compose]));
    get('#view').append(inbox);
    const visible=n=>!!n.getClientRects().length;
    const twoPanes=innerWidth>700;
    check(visible(summary)&&visible(list)&&visible(thread)===twoPanes&&!visible(compose),'initial conversation layout');
    const beforeClick=list.getBoundingClientRect(), glanceHeight=glance.offsetHeight;
    const simple=get('.tg-view-simple'), start=writes.length;
    const pageView=get('#view'), slides=[], originalAnimate=pageView.animate;
    const motionAllowed=!matchMedia('(prefers-reduced-motion: reduce)').matches;
    pageView.animate=function(frames,timing) {
        if(frames[0].transform) slides.push(parseFloat(frames[0].transform.split('(')[1]));
        return originalAnimate.call(this,frames,timing);
    };
    let changes=0, motionChanges=0;
    window.addEventListener('tg-simple-change',()=>{
        changes++;
        if(root.classList.contains('tg-design-morph'))motionChanges++;
    });
    for (const value of ['1','0']) {
        simple.click(); await flush();
        check(modemtabs.simpleView()===(value==='1') && simple.getAttribute('aria-checked')===String(value==='0')&&document.body.classList.contains('sc-simple')===(value==='1'),'toggle from another page');
        check(glance.offsetHeight===glanceHeight,'stable secondary card height '+value+' '+glanceHeight+' vs '+glance.offsetHeight);
        check(headingFont('.tg-sum-modemname > span')===proFont,'same modem title on secondary pages '+value);
        if (value==='1') {
            const line=glance.querySelector('.tg-sum-line');
            check(line.offsetHeight && !glance.querySelector('.tg-db-more') &&
                getComputedStyle(glance.querySelector('.tg-sum-apnline')).visibility==='hidden','simple modem card with connection status');
        }
        // A peek started in New must not bring the card back in Classic.
        const pendingHeader=pollHeader();
        let closingPaint;
        window.requestAnimationFrame=fn=>{if(!closingPaint)closingPaint=fn;else return nextFrame(fn);};
        get('.tg-design button:last-child').click();
        window.requestAnimationFrame=nextFrame;
        closingPaint();
        if(motionAllowed)check(slides.at(-1)>=glanceHeight-1,'Classic closes the space from the actual card height');
        await pendingHeader;await flush();
        check(!visible(summary)&&visible(list)&&visible(thread)===twoPanes,'Classic inbox unchanged');
        const peeks=()=>calls.filter(call=>call[1]==='peek').length;
        const beforePoll=peeks();
        document.dispatchEvent(new Event('visibilitychange'));
        await pollHeader();await flush();
        check(!get('.tg-glance') && peeks()===beforePoll,'no secondary card or poll in Classic '+value);
        get('.tg-design button:first-child').click();await flush();
        check(all('.tg-glance').length===1 && visible(glance),'one secondary card restored in New '+value);
        if(motionAllowed)check(slides.at(-1)<=1-glanceHeight,'incoming card moves the inbox down after the peek');
        if(L.env.standalone) check(localStorage.getItem('5gmodem.simple.v1')===value && writes.length===start,'Web preference without modem RPC');
        else check(writes.at(-1).join(' ')==='simpleview '+value,'router preference');
    }
    check(changes===2,'simple view notified once per switch');
    check(motionChanges===(motionAllowed?2:0) && slides.length===(motionAllowed?4:0),'only layout changes slide the whole page');
    delete pageView.animate;
    list.click();
    check(!movers(pageView).length && !root.classList.contains('tg-design-morph'),'inbox interaction ends any pending slide');
    const originalMatch=window.matchMedia;
    window.matchMedia=q=>q.includes('prefers-reduced-motion')?{matches:true}:originalMatch(q);
    simple.syncFromForm(true);
    check(!root.classList.contains('tg-design-morph') && !pageView.getAnimations().length,'reduced motion applies to Pro');
    simple.syncFromForm(false);
    window.matchMedia=originalMatch;
    if (!L.env.standalone) {
        let form;
        simple.saveInForm=value=>form=value;
        simple.click();await flush();
        check(form==='1'&&writes.length===start+2,'settings queue owns form edits');
        simple.syncFromForm(false);
        check(simple.getAttribute('aria-checked')==='true','settings change updates toolbar');
    }
    const mem=summary.getBoundingClientRect(), left=list.getBoundingClientRect();
    check(mem.bottom<=left.top && visible(memory.querySelector('progress')),'storage above inbox');
    check(memory.offsetWidth<=mem.width/(twoPanes?4:2)+1 && memory.offsetHeight<=104,'compact archive '+memory.offsetHeight);
    for(const n of [summary,...summary.children])check(n.scrollWidth<=n.clientWidth+1,'counter fits '+n.className);
    if(twoPanes){
        const right=thread.getBoundingClientRect();
        check(right.left>left.right && right.top===left.top && right.bottom===left.bottom,'inbox and reply side by side');
        check(visible(thread.querySelector('textarea'))&&!visible(back),'desktop reply immediately available');
    }
    for (const screen of ['new','thread']){
        inbox.dataset.screen=screen;
        check(visible(thread)===(screen==='thread') && visible(compose)===(screen==='new'),'right SMS pane');
        check(visible(list)===twoPanes && visible(summary)===twoPanes,'mobile hides inbox and memory');
        if(twoPanes)check(list.offsetWidth===Math.round(beforeClick.width)&&list.getBoundingClientRect().top===beforeClick.top,'stable conversation list');
        if(screen==='thread'){
            check(visible(back)===!twoPanes,'back only on phone');
            check(visible(actions.firstChild)&&visible(actions.querySelector('.lbl'))===(twoPanes&&thread.clientWidth>470),'compact thread actions');
        }
    }
    inbox.dataset.screen='list';inbox.dataset.view='feed';
    check(visible(list)&&visible(summary)&&!visible(thread)&&!visible(compose),'feed has no thread pane');
    check(list.offsetWidth===summary.offsetWidth,'full width feed');
    inbox.dataset.view='dlg';thread.classList.add('none');
    check(!visible(thread.querySelector('textarea'))&&visible(list),'empty inbox has no reply field');
    sample.path='1-2';await pollHeader();
    check(!get('.tg-glance'),'never show a different device');
    sample.path='1-1';sample.age=45;await pollHeader();
    check(!get('.tg-glance'),'discard stale cache');
    check(calls.filter(x=>x[0].endsWith('5gmodem.sh')).every(x=>x[1]==='peek'&&x[2]==='1-1'),'cache only');
}
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'modular-'));
try{
    for (const width of [320,390,480,780,1000,1050,1100,1160,1210,1280,1360,1440]) {
        const fixture=path.join(dir,'sample.html');
        const web=width===390||width===1160;
        const script=['const esimRender='+JSON.stringify(esimRender)+';', 'const trialSource='+JSON.stringify(trialSource)+';',E.toString(),'if(innerWidth!=='+width+')throw Error("unexpected viewport "+innerWidth);','('+setup+')('+web+');',js,appearance,sections,simpleUI,'('+run+')().then(()=>document.title="PASS",e=>document.title=e.message+" "+e.stack);'].join('\n');
        const content='<!doctype html><meta charset="utf-8"><title>Pending</title><style>body{font:14px Arial;margin:8px}.tg-uplink .netpri-ip{font-family:system-ui,sans-serif}#modem-info-block{min-height:120px}'+css+
            '</style><div id="view"><div class="tg-arr-host tg-db-default-order"><div id="modem-info-block"></div>'+
            '</div></div>'+
            '<script>window.onerror=m=>document.title=m</script><script>'+script.replace(/<\/script/gi,'<\\/script')+'</script>';
        // Some headless browsers clamp the window to 500 px. Use a frame
        // for smaller phones so matchMedia and container queries use the requested width.
        const mobile=width<500;
        const frame=()=>'<title>Pending</title><iframe width="'+width+'" height="1100" srcdoc="'+
            content.replaceAll('document.title=', 'parent.document.title=').replaceAll('&','&amp;').replaceAll('"','&quot;')+'"></iframe>';
        fs.writeFileSync(fixture,mobile?frame():content);
        const result=spawnSync(chrome,['--headless','--disable-background-networking','--disable-gpu','--no-first-run',
            '--no-default-browser-check','--hide-scrollbars','--user-data-dir='+path.join(dir,'p'+width),
            '--window-size='+width+',1100','--virtual-time-budget=3000','--dump-dom',pathToFileURL(fixture).href],
            {encoding:'utf8',timeout:60000,maxBuffer:4*1024*1024});
        assert.ifError(result.error);
        assert.equal(result.status,0,result.stderr.slice(-300));
        assert.equal(result.stdout.match(/<title>([^<]*)<\/title>/)?.[1], 'PASS','width '+width);
    }
    console.log('PASS: native priority, ping and speed widgets, mobile sizes, cache isolation, Classic and Web');
}finally{fs.rmSync(dir,{recursive:true,force:true});}
