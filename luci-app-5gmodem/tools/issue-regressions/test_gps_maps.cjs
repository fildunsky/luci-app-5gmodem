const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/gps.js'), 'utf8');
const styles = fs.readFileSync(path.join(__dirname,'../../htdocs/luci-static/resources/view/modem5g/mapstyles.js'),'utf8');
const maps = styles.slice(styles.indexOf('var OSM_TILES ='),styles.indexOf('function preference('));
const options = new Function('baseclass','window',styles)({extend:x=>x},{localStorage:{getItem:()=> 'yandex'}});
assert.equal(options.preference('osm').key,'yandex');
assert.equal(options.preference('osm').styleOf('yandex').crs,3395);
const start = source.indexOf('function setMapStyle(k, remember) {');
const change = source.slice(start, source.indexOf('\n\t\tsetMapStyle(mapKey, false);', start));
const build = new Function('st', 'mp', 'mapSec', 'window', 'loadMapLibre', 'isDarkUI', 'ui', 'E', '_',
 maps + 'var mapKey="osm"; function styleOf(k){return mapByKey(k)||MAPS[0];}\n' + change +
 '\nreturn {set:setMapStyle,key:()=>mapKey,maps:MAPS};');
function deferred() { let resolve, reject; const promise = new Promise((yes,no)=>{resolve=yes;reject=no;}); return {promise,resolve,reject}; }
function fixture(loader) {
 const layers = new Set(), disposed = [], messages = [], stored = new Map();
 const overlays = [{kind:'marker'}, {kind:'track'}, {kind:'accuracy'}];
 overlays.forEach(x=>layers.add(x));
 const lf = {CRS:{EPSG3857:{code:3857},EPSG3395:{code:3395}}};
 const map = {options:{crs:lf.CRS.EPSG3857}, center:{lat:0,lng:0},zoom:16,
  getCenter(){return this.center;},getZoom(){return this.zoom;},
  setMaxZoom(v){this.options.maxZoom=v;},setMinZoom(v){this.options.minZoom=v;},
  setMaxBounds(v){this.options.maxBounds=v;},_resetView(c,z){this.center=c;this.zoom=z;},
  removeLayer(layer){if(layer.onRemove)layer.onRemove(this);if(layers.delete(layer))disposed.push(layer);}};
 const layer = (kind,url,options)=>({kind,url,options,addTo(){layers.add(this);},bringToBack(){}});
 lf.tileLayer=(url,options)=>layer('raster',url,options);
 const adapter={maplibreGL:options=>layer('vector',options.style,options)};
 let loads=0;
 const st={lf,map,tiles:null},mp={style:{}},dark=[];
 const view=build(st,mp,{classList:{toggle:(_name,on)=>dark.push(on)}},
  {localStorage:{setItem:(k,v)=>stored.set(k,v)}},()=>{loads++;return loader?loader(adapter):Promise.resolve(adapter);},
  ()=>true,{addNotification:()=>messages.push('warning')},()=>({}),s=>s);
 return {view,st,mp,map,lf,layers,overlays,disposed,messages,stored,dark,loads:()=>loads};
}
async function main() {
 let f=fixture();
 await f.view.set('osm',false);
 assert.equal(f.loads(),0,'raster maps must not load the vector engine');
 for(const key of ['ofm-liberty','ofm-positron','ofm-bright','ofm-dark']) {
  await f.view.set(key,true);
  assert.equal(f.st.tiles.kind,'vector');
  assert.equal(f.mp.style.value,key);
  assert.equal(f.stored.get('5gmodem.gps.map'),key);
  assert.equal(f.map.options.crs,f.lf.CRS.EPSG3857);
  assert.equal(f.dark.at(-1),false,'vector styles must not be colour-inverted');
  assert.ok(f.st.tiles.options.attributionControl.customAttribution.includes('OpenStreetMap'));
 }
 const vector=f.st.tiles;
 await f.view.set('yandex',false);
 assert.equal(f.st.tiles.kind,'raster');
 assert.ok(f.disposed.includes(vector),'switching must release the WebGL layer');
 assert.equal(f.map.options.crs,f.lf.CRS.EPSG3395);
 await f.view.set('ofm-dark',false);
 assert.equal(f.map.options.crs,f.lf.CRS.EPSG3857);
 await f.view.set('osm',false);
 assert.equal(f.map.options.minZoom,0);
 assert.equal(f.map.options.maxBounds,null);
 assert.ok(f.overlays.every(x=>f.layers.has(x)),'GPS overlays survive every switch');
 assert.deepEqual(f.map.center,{lat:0,lng:0});

 const pending=deferred(); f=fixture(()=>pending.promise);
 await f.view.set('osm',false); const original=f.st.tiles;
 const obsolete=f.view.set('ofm-liberty',true);
 assert.equal(f.st.tiles,original,'keep current map during loading');
 await f.view.set('yandex',true);
 pending.resolve({maplibreGL:()=>{throw Error('obsolete selection applied');}});
 await obsolete;
 assert.equal(f.view.key(),'yandex'); assert.equal(f.messages.length,0);

 f=fixture(()=>Promise.reject(Error('WebGL or network unavailable')));
 await f.view.set('ofm-liberty',true);
 assert.equal(f.view.key(),'osm'); assert.equal(f.st.tiles.kind,'raster');
 assert.equal(f.messages.length,1); assert.ok(f.overlays.every(x=>f.layers.has(x)));

 let removedPartial=false;
 f=fixture(()=>Promise.resolve({maplibreGL:()=>({
  _container:{remove(){removedPartial=true;}},getMaplibreMap(){return null;},
  onRemove(){throw Error('missing GL map');},
  addTo(){f.layers.add(this);throw Error('WebGL constructor failed');}
 })}));
 await f.view.set('ofm-liberty',false);
 assert.equal(f.view.key(),'osm'); assert.equal(f.layers.size,4);
 assert.ok(removedPartial,'failed WebGL initialization must not leak its container');

 const afterLeave=deferred(); f=fixture(()=>afterLeave.promise);
 const late=f.view.set('ofm-liberty',false); f.st.map=null;
 afterLeave.resolve({maplibreGL:()=>{throw Error('map created after leaving');}}); await late;
 assert.equal(f.messages.length,0);

 const loaderSource=source.slice(source.indexOf('var MAPLIBRE_ASSETS ='),source.indexOf('function num(v, digits)'));
 let requests=[],css=[],fail=true;
 const luci={name:'luci'},win={L:luci,setTimeout,clearTimeout,fetch:async(url,options)=>{
  requests.push({url,options}); assert.match(options.integrity,/^sha384-/);
  assert.equal(options.credentials,'omit');
  if(url.includes('/dist/maplibre-gl.js')) {
   if(fail)throw Error('temporary download failure');
   return {ok:true,text:async()=> 'module.exports={Map:function(){}};'};
  }
  return {ok:true,text:async()=> 'exports.maplibreGL=function(){return require("leaflet");};'};
 }};
 const doc={head:{appendChild:el=>{css.push(el);queueMicrotask(()=>el.onload());}}};
 const load=new Function('window','document','E','AbortController',loaderSource+'return loadMapLibre;')
  (win,doc,(_tag,attrs)=>({...attrs,remove(){}}),AbortController);
 const leaflet={name:'leaflet'};
 await assert.rejects(load(leaflet)); fail=false;
 const [a,b]=await Promise.all([load(leaflet),load(leaflet)]);
 assert.equal(a,b); assert.equal(a.maplibreGL(),leaflet);
 assert.equal(requests.length,4,'one failed load and one shared retry');
 assert.equal(css.length,1,'reuse loaded stylesheet');
 assert.match(css[0].integrity,/^sha384-/); assert.equal(css[0].crossorigin,'anonymous');
 assert.equal(win.L,luci,'never overwrite the LuCI global');
 const drawStart=source.indexOf('function drawMap()');
 const drawBody=source.slice(drawStart,source.indexOf('var lf = st.lf, ll',drawStart));
 const showStart=source.indexOf('function show(j)');
 const showBody=source.slice(showStart,source.indexOf('paintUpdate(j);',showStart));
 const removed=[], receiverPositions=[], head={style:{}}, hd={reg:{}};
 const state={last:{supported:1,fix:3,lat:1,lon:2},lastPollAt:1000,map:{removeLayer:x=>removed.push(x)},marker:'marker',ring:'ring'};
 let clock=2000;
 const link={href:'previous',removeAttribute(k){delete this[k];},setAttribute(k,v){this[k]=v;}};
 const ui=()=>new Proxy({}, {get(o,k){return o[k]||(o[k]={style:{},classList:{add(){}}});}});
 const header=Object.assign(ui(),hd);
 state.map.setView=()=>{};
 const saved=deferred(),selected=[],gpsWin={__5gmSwitchP:saved.promise};
 const change=source.slice(source.indexOf('window.__5gmInPlaceSwitch ='),source.indexOf('/* ---------- settings'));
 const gps=new Function('window','selected','mp','rx','tl','st','performance','hd','head','unsup','updateRow','main','gpsSet','gpsClock','_','externalLayers','L',
  'let receiverEpoch=0,updateAt,updatePeriod;const updateBox={},arrow={style:{}},rxPassive={style:{}},rxManaged={style:{}},mutil={tileMeter(){}},paintClock=()=>{},setTile=()=>{},setBusy=()=>{};'+
  source.slice(source.indexOf('function mapLinks()'),source.indexOf('\n\t\t}',source.indexOf('function mapLinks()')))+'}'+
  source.slice(source.indexOf('function resetReceiver()'),showStart)+
  drawBody+'}'+showBody+'} let pollId=0,pageModemPath;function tick(){selected.push(pageModemPath);}'+
  change+'return {show,drawMap};')(gpsWin,selected,
  {links:{map:link},open:{classList:{toggle(){}}}},ui(),ui(),
  state,{now:()=>clock},header,head,{style:{}},{style:{}},{style:{}},{style:{}},{sample(){}},s=>s,{modemChanged(){},setReceiverPosition:pos=>receiverPositions.push(pos)},{env:{}});
 for(const reply of [null, {}, {supported:0,busy:1}])gps.show(reply);
 assert.equal(head.style.display,undefined,'failed reads leave the current GPS view visible');
 assert.equal(state.last.fix,3);
 assert.equal(removed.length,0,'brief contention keeps the current position');
 assert.equal(receiverPositions.length,0,'brief contention keeps the serving tower line');
 clock=12000;gps.show({supported:0,busy:1});
 assert.deepEqual(removed,['marker','ring'],'a stale position and its accuracy ring disappear during prolonged contention');
 assert.deepEqual(receiverPositions,[null],'a stale fix clears the serving tower line');
 assert.equal(link.href,undefined);
 assert.equal(state.last,null);
 state.last={supported:1,fix:3,lat:1,lon:2};link.href='another';header.coordTxt.textContent='old';
 gpsWin.__5gmInPlaceSwitch('1-2');
 assert.equal(link.href,undefined);
 gpsWin.__5gmInPlaceSwitch('1-3');
 assert.deepEqual(selected,[]);
 saved.resolve();await saved.promise;
 assert.deepEqual(selected,['1-3']);
 gps.show({busy:1});
 assert.equal(header.coordTxt.textContent,'No coordinates');
 assert.equal(header.power.style.display,'none');
 assert.equal(link.href,undefined);
 gps.show({supported:1,fix:0});state.marker='old-marker';gps.drawMap();
 assert.equal(removed.at(-1),'old-marker','a genuine fix loss immediately removes the previous marker');
 gps.show({supported:0});assert.equal(head.style.display,'none','a genuine unsupported result still hides the view');
 console.log('PASS: optional GPS basemaps, races, fallback, overlays and isolated loader');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
