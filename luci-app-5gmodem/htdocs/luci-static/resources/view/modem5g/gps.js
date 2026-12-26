'use strict';
'require view';
'require ui';
'require fs';
'require uci';
'require rpc';
'require view.modem5g.modemtabs as modemtabs';
'require view.modem5g.mutil as mutil';
'require view.modem5g.fresh as fresh';
'require view.modem5g.workbench as workbench';
'require view.modem5g.maplayers as maplayers';
'require view.modem5g.terrainlayers as terrainlayers';
'require view.modem5g.vectorlayers as vectorlayers';
'require view.modem5g.measurementlayers as measurementlayers';

// GNSS receiver of the modem, see docs/subsystems/gps.md
var BIN = '/usr/share/5gmodem/gps.sh';
// settings on this tab are saved like the Settings page does: uci save + commit of 5gmodem
var uciCommit = rpc.declare({
	object: 'uci',
	method: 'commit',
	params: [ 'config' ],
	expect: { '': {} }
});

var OSM_TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
var OSM_ATT = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
// Ready map styles. u: tile address; z: deepest zoom; nz: deepest zoom the server has tiles for
// (deeper ones are the last level stretched: OpenTopoMap draws 16+ on demand and often times out); inv: a light map, darkened by a CSS filter
// in a dark interface; crs 3395: Yandex tiles are cut in the elliptical Mercator projection, on
// the usual one the position would sit hundreds of metres off.
var MAPS = [
	{ k: 'osm', n: 'OpenStreetMap', u: OSM_TILES, z: 19, inv: 1, a: OSM_ATT },
	{ k: 'osm-hot', n: 'OpenStreetMap HOT', u: 'https://a.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png', z: 19, inv: 1, a: OSM_ATT + ', HOT' },
	{ k: 'topo', n: 'OpenTopoMap', u: 'https://a.tile.opentopomap.org/{z}/{x}/{y}.png', z: 19, nz: 15, inv: 1, a: OSM_ATT + ', SRTM | &copy; OpenTopoMap (CC-BY-SA)' },
	{ k: 'esri-street', n: 'Esri Streets', u: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', z: 19, inv: 1, a: 'Tiles &copy; Esri' },
	{ k: 'esri-sat', n: 'Esri Satellite', u: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', z: 19, a: 'Tiles &copy; Esri, Maxar, Earthstar Geographics' },
	{ k: 'yandex', n: 'Yandex', u: 'https://core-renderer-tiles.maps.yandex.net/tiles?l=map&x={x}&y={y}&z={z}&scale=1&lang=ru_RU', z: 19, inv: 1, crs: 3395, a: '&copy; Yandex' },
	{ k: 'yandex-dark', n: 'Yandex Dark', u: 'https://core-renderer-tiles.maps.yandex.net/tiles?l=map&theme=dark&x={x}&y={y}&z={z}&scale=1&lang=ru_RU', z: 19, crs: 3395, a: '&copy; Yandex' },
	{ k: 'yandex-sat', n: 'Yandex Satellite', u: 'https://core-sat.maps.yandex.net/tiles?l=sat&x={x}&y={y}&z={z}&scale=1&lang=ru_RU', z: 19, crs: 3395, a: '&copy; Yandex' }
];
function mapByKey(k) {
	for (var i = 0; i < MAPS.length; i++) { if (MAPS[i].k === k) { return MAPS[i]; } }
	return null;
}
var OPENFREEMAP_ATT = '<a href="https://openfreemap.org/" target="_blank" rel="noopener">OpenFreeMap</a> &copy; <a href="https://openmaptiles.org/" target="_blank" rel="noopener">OpenMapTiles</a> ' + OSM_ATT;
[ 'liberty', 'positron', 'bright', 'dark' ].forEach(function(style) {
	MAPS.push({ k: 'ofm-' + style, n: 'OpenFreeMap ' + style.charAt(0).toUpperCase() + style.slice(1),
		u: 'https://tiles.openfreemap.org/styles/' + style, vector: true, z: 20, a: OPENFREEMAP_ATT });
});
var POLL_MS = 5000;
var TRACK_MAX = 2000;
var PHONE_MQ = '(max-width: 700px)';

var pageModemPath = '';

// Only a visible GPS page may start the receiver. Consume the first known
// state even if already on, so manual shutdown sticks until the next visit.
function gpsAutoStart(seen, path, j) {
	if (seen[path] || !j || j.busy || j.error || j.supported !== 1 || !j.state) { return false; }
	seen[path] = true;
	return j.state === 'off' && !+j.fix && !!j.source && j.source !== 'ugps' && j.source !== 'usbgps' &&
		(j.reboot === 0 || j.reboot === '0' || (j.reboot == null && L.env.desktop && j.family !== 'foxconn'));
}

function args(a) {
	a = a.slice();
	if (pageModemPath) { a.push('for=' + pageModemPath); }
	return a;
}

function run(a) {
	return L.resolveDefault(fs.exec_direct(BIN, args(a)), '').then(function(out) {
		try { return JSON.parse(out || 'null') || {}; } catch (e) { return {}; }
	});
}

// Leaflet assigns window.L, which is LuCI itself: evaluate it synchronously and hand LuCI's L
// back with noConflict() before any other code can run.
var _leaflet = null;
function loadLeaflet() {
	if (_leaflet) { return _leaflet; }
	if (!document.getElementById('gps-leaflet-css')) {
		document.head.appendChild(E('link', { 'id': 'gps-leaflet-css', 'rel': 'stylesheet',
			'href': L.resource('5gmodem/leaflet.css') }));
	}
	_leaflet = window.fetch(L.resource('5gmodem/leaflet.js')).then(function(r) {
		if (!r.ok) { throw new Error('HTTP ' + r.status); }
		return r.text();
	}).then(function(src) {
		var luci = window.L, exp = {};
		try {
			(new Function('exports', 'module', src + '\n//# sourceURL=leaflet.js'))(exp, { exports: exp });
		} finally {
			if (typeof exp.noConflict === 'function') { exp.noConflict(); }
			window.L = luci;
		}
		if (typeof exp.map !== 'function') { throw new Error('leaflet'); }
		return exp;
	}).catch(function(e) { _leaflet = null; throw e; });
	return _leaflet;
}

// Keep the optional vector engine out of router flash and out of the raster-map path.
// Fetch integrity is checked before evaluating pinned CommonJS builds with private exports.
var MAPLIBRE_ASSETS = {
	js: [ 'https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.1/dist/maplibre-gl.js', 'sha384-nXMl9YiLoSG5KBPTFgvxVuIqQQcqIvo0bFrvoEaGJC6r7IibIzF1S36Zbf/sKBtL' ],
	css: [ 'https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.1/dist/maplibre-gl.css', 'sha384-uTttxo/aOKbdE5RlD/SPzSDoDmNvGlUYPjONi2MN/b7c9HPSvW07OIuyP7uL6jxK' ],
	adapter: [ 'https://cdn.jsdelivr.net/npm/@maplibre/maplibre-gl-leaflet@0.1.4/leaflet-maplibre-gl.js', 'sha384-tXYNKOHx4T02jMP7YYCtBxPIv1B5gaA5mcVPBzqMp6d7VzWzxJgI2aWF/nJLrQdS' ]
};
var _maplibre = null, _maplibreCss = null;
function fetchMapCode(asset) {
	var abort = new AbortController();
	var timer = window.setTimeout(function() { abort.abort(); }, 20000);
	return window.fetch(asset[0], { integrity: asset[1], mode: 'cors', credentials: 'omit', signal: abort.signal }).then(function(r) {
		if (!r.ok) { throw new Error('HTTP ' + r.status); }
		return r.text();
	}).finally(function() { window.clearTimeout(timer); });
}
function loadMapLibreCss() {
	if (_maplibreCss) { return _maplibreCss; }
	_maplibreCss = new Promise(function(resolve, reject) {
		var link = E('link', { rel: 'stylesheet', href: MAPLIBRE_ASSETS.css[0],
			integrity: MAPLIBRE_ASSETS.css[1], crossorigin: 'anonymous' });
		var timer = window.setTimeout(function() { link.remove(); reject(new Error('map CSS timeout')); }, 20000);
		link.onload = function() { window.clearTimeout(timer); resolve(); };
		link.onerror = function() { window.clearTimeout(timer); link.remove(); reject(new Error('map CSS')); };
		document.head.appendChild(link);
	}).catch(function(e) { _maplibreCss = null; throw e; });
	return _maplibreCss;
}
function loadMapLibre(lf) {
	if (_maplibre) { return _maplibre; }
	_maplibre = Promise.all([ fetchMapCode(MAPLIBRE_ASSETS.js), fetchMapCode(MAPLIBRE_ASSETS.adapter), loadMapLibreCss() ]).then(function(parts) {
		var glModule = { exports: {} }, adapterModule = { exports: {} };
		(new Function('exports', 'module', parts[0]))(glModule.exports, glModule);
		var gl = glModule.exports;
		if (typeof gl.Map !== 'function' || (typeof gl.supported === 'function' && !gl.supported())) { throw new Error('WebGL unavailable'); }
		(new Function('exports', 'module', 'require', parts[1]))(adapterModule.exports, adapterModule, function(name) {
			if (name === 'leaflet') { return lf; }
			if (name === 'maplibre-gl') { return gl; }
			throw new Error('Unknown map dependency');
		});
		var adapter = adapterModule.exports;
		if (typeof adapter.maplibreGL !== 'function') { throw new Error('map adapter'); }
		return adapter;
	}).catch(function(e) { _maplibre = null; throw e; });
	return _maplibre;
}

function num(v, digits) {
	if (v === null || v === undefined || v === '' || isNaN(+v)) { return null; }
	return (+v).toFixed(digits);
}

// Unit part of a translated "%s m" / "%s km/h", so the tiles reuse the existing strings.
function unitOf(fmt) { return fmt.format('').trim(); }

var ICONS = {
	layers: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 10 5-10 5L2 8Z"/><path d="m2 12 10 5 10-5M2 16l10 5 10-5"/></g>',
	pin: '<g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21.5s-6.5-6-6.5-11.5a6.5 6.5 0 0 1 13 0c0 5.5-6.5 11.5-6.5 11.5Z"/><circle cx="12" cy="10" r="2.4"/></g>',
	sat: '<g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M13 7 9 3 5 7l4 4"/><path d="m17 11 4 4-4 4-4-4"/><path d="m8 12 4 4 6-6-4-4Z"/><path d="m16 8 3-3"/><path d="M9 21a6 6 0 0 0-6-6"/></g>',
	copy: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></g>',
	center: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></g>',
	erase: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 18c3-6 6-1 9-6s5-4 7-3"/><path d="m15 19 5-5M15 14l5 5"/></g>',
	eye: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></g>',
	arrow: '<path d="M12 2 19 21 12 17 5 21Z" fill="currentColor"/>',
	chev: '<path d="M7 10l5 5 5-5z" fill="currentColor"/>'
};
function svg(name, size) {
	return '<svg viewBox="0 0 24 24" width="' + size + '" height="' + size + '" aria-hidden="true">' + ICONS[name] + '</svg>';
}
function icon(name, size, cls) {
	var s = E('span', { 'class': cls || 'tg-gps-i' });
	s.innerHTML = svg(name, size);
	return s;
}

// Same idea as isDarkUI in netpri.js: light text on the page means a dark theme, whatever the
// theme calls its dark mode.
function isDarkUI(el) {
	var c = getComputedStyle(el || document.body).color;
	var m = String(c).match(/(\d+)[,\s]+(\d+)[,\s]+(\d+)/);
	if (!m) { return false; }
	return (0.2126 * (+m[1]) + 0.7152 * (+m[2]) + 0.0722 * (+m[3])) > 128;
}

// collapsibleSection() of 5gdetail.js with the same classes and storage key scheme; the default
// state can differ (the receiver block starts collapsed on phones).
function collapsibleSection(key, titleText, content, defOpen) {
	var expanded = defOpen;
	try { var v = localStorage.getItem('5gm-blk-' + key); if (v === '0' || v === '1') { expanded = v === '1'; } } catch (e) {}
	var chev = E('span', { 'style': 'display:inline-flex;transition:transform .15s ease;transform:rotate(' + (expanded ? '180' : '0') + 'deg)' });
	chev.innerHTML = svg('chev', 16);
	var body = E('div', { 'class': 'tg-collapse' + (expanded ? ' open' : '') }, [ E('div', { 'class': 'tg-collapse-inner' }, content) ]);
	var toggle = function() {
		var exp = !body.classList.contains('open');
		body.classList.toggle('open', exp);
		title.style.marginBottom = exp ? '.5em' : '0';
		title.setAttribute('aria-expanded', String(exp));
		chev.style.transform = 'rotate(' + (exp ? '180' : '0') + 'deg)';
		try { localStorage.setItem('5gm-blk-' + key, exp ? '1' : '0'); } catch (e) {}
	};
	var title = E('h3', {
		'role': 'button', 'tabindex': '0', 'aria-expanded': String(expanded),
		'style': 'display:flex;align-items:center;gap:.35em;cursor:pointer;user-select:none;margin-bottom:' + (expanded ? '.5em' : '0'),
		'click': toggle,
		'keydown': function(ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggle(); } }
	}, [ chev, E('span', {}, titleText) ]);
	return E('div', { 'class': 'cbi-section tginfo', 'data-blk': key }, [ title, body ]);
}

function compass(deg) {
	var n = [ _('N'), _('NE'), _('E'), _('SE'), _('S'), _('SW'), _('W'), _('NW') ];
	return n[Math.round(((+deg % 360) + 360) % 360 / 45) % 8];
}

function hdopLevel(h) { return h <= 2 ? 3 : h <= 5 ? 2 : h <= 10 ? 1 : 0; }

var SRC_CHIP = { at: 'AT', nmea: 'NMEA', qmi: 'QMI', ugps: 'ugps', mm: 'MM', usbgps: 'USB', android: 'Android' };

function createGPSClock(now) {
	var epoch=null, at=0, raw='', zone=null, formatter=null;
	now=now||function(){return window.performance ? window.performance.now() : Date.now();};
	function localParts(ms,fmt){
		var p={};fmt.formatToParts(new Date(ms)).forEach(function(v){p[v.type]=v.value;});
		return {time:p.hour+':'+p.minute+':'+p.second,date:p.year+'-'+p.month+'-'+p.day,
			offset:Math.round((Date.UTC(+p.year,+p.month-1,+p.day,+p.hour,+p.minute,+p.second)-Math.floor(ms/1000)*1000)/1000)};
	}
	return {
		sample:function(utc){
			utc=String(utc||'');
			if(!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z?$/.test(utc)){epoch=null;raw='';return;}
			var stamp=Date.parse(/Z$/.test(utc)?utc:utc+'Z');
			if(!Number.isFinite(stamp)){epoch=null;raw='';return;}
			// A repeated cached sample must not reset the estimate every poll.
			if(utc!==raw || epoch===null){epoch=stamp;at=now();raw=utc;}
		},
		setZone:function(config){
			if(!config || config.offset==null || !Number.isFinite(+config.offset) || Math.abs(+config.offset)>86400){return false;}
			zone={offset:+config.offset};formatter=null;
			try{
				if(config.zone && +config.now>0){
					var candidate=new Intl.DateTimeFormat('en-GB-u-nu-latn',{timeZone:config.zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
					// Runtime offset wins over a saved but unapplied timezone setting.
					if(localParts(+config.now*1000,candidate).offset===zone.offset){formatter=candidate;}
				}
			}catch(e){}
			return true;
		},
		read:function(){
			if(epoch===null || !zone){return null;}
			var ms=epoch+Math.max(0,now()-at), p;
			if(formatter){p=localParts(ms,formatter);}
			else {var iso=new Date(ms+zone.offset*1000).toISOString();p={date:iso.slice(0,10),time:iso.slice(11,19),offset:zone.offset};}
			var minutes=Math.round(Math.abs(p.offset)/60), label='UTC'+(p.offset<0?'-':'+')+('0'+Math.floor(minutes/60)).slice(-2)+':'+('0'+minutes%60).slice(-2);
			return {time:p.time,date:p.date,zone:p.offset===0?'UTC':label};
		}
	};
}

return view.extend({
	load: function() {
		return fresh.check(40234, [ modemtabs, mutil ]).then(function() {
			return L.resolveDefault(uci.load('5gmodem'));
		});
	},

	render: function() {
		try { pageModemPath = window.sessionStorage.getItem('5gm-tab') || ''; } catch (e) { pageModemPath = ''; }
		var sid = (uci.sections('5gmodem', '5gmodem')[0] || {})['.name'];
		var cfg = function(k, d) { var v = sid ? uci.get('5gmodem', sid, k) : null; return (v === null || v === undefined || v === '') ? d : String(v); };
		// gps_tiles: a style key from MAPS, or an https address template of your own (the older form)
		var tilesCfg = cfg('gps_tiles', 'osm');
		var customMap = null;
		if (!mapByKey(tilesCfg)) {
			if (/^https:\/\/[^\s"'<>]+\{z\}[^\s"'<>]*$/.test(tilesCfg) && tilesCfg !== OSM_TILES) {
				customMap = { k: 'custom', n: (tilesCfg.match(/^https:\/\/([^\/:]+)/) || [ '', tilesCfg ])[1], u: tilesCfg, z: 19, inv: 1, a: '' };
			}
			tilesCfg = customMap ? 'custom' : 'osm';
		}
		var styleOf = function(k) { return (k === 'custom' && customMap) ? customMap : (mapByKey(k) || MAPS[0]); };
		// the style picked on the map is remembered in this browser and wins over the setting
		var mapKey = tilesCfg;
		try { var _mk = window.localStorage.getItem('5gmodem.gps.map'); if (_mk && (mapByKey(_mk) || (_mk === 'custom' && customMap))) { mapKey = _mk; } } catch (e) {}
		var mapAuto = L.env.desktopMap || cfg('gps_map_auto', '1') !== '0';
		var isPhone = !!(window.matchMedia && window.matchMedia(PHONE_MQ).matches);

		var st = { last: null, track: [], timer: null, clockTimer: null, busy: false,
			map: null, marker: null, ring: null, line: null, lf: null, follow: true, followBtn: null,
			mapWanted: mapAuto, mapState: '', mode: '' };
		// An isolated map never inherits the receiver's track, tiles or custom layers.
		var demoPoint = [48.85837, 2.29448];
		st.privateMap = document.documentElement.classList.contains('tg-private');
		var gpsClock=createGPSClock(), clockNext=0, clockBusy=false;

		/* ---------- header card ---------- */
		var hd = {};
		hd.chip = E('span', { 'class': 'tg-proto-badge', 'title': _('Source'), 'style': 'display:none' }, '');
		hd.pillM = E('span', { 'class': 'tg-gps-pill tg-gps-pillm off', 'style': 'visibility:hidden' }, [ E('i'), E('span', {}, '') ]);
		hd.ico = E('div', { 'class': 'tginfo-signal tg-gps-ico off' });
		hd.ico.innerHTML = svg('pin', 36);
		hd.badge = E('medium', {}, '-');
		hd.ico.appendChild(hd.badge);
		hd.reg = E('div', { 'class': 'tginfo-reg' }, '');
		hd.coordTxt = E('span', { 'class': 'tg-map-live' }, '');
		hd.copy = E('button', { 'class': 'cbi-button tg-gps-copy tg-map-live', 'title': _('Copy coordinates'),
			'aria-label': _('Copy coordinates'), 'style': 'display:none' });
		hd.copy.innerHTML = svg('copy', 14);
		hd.coord = E('div', { 'class': 'tginfo-op tg-gps-coord tg-map-switch none' }, [
			hd.coordTxt, hd.copy, E('span', { 'class': 'tg-map-demo' }, 'DEMO · ' + demoPoint.join(', '))
		]);
		hd.loc = E('div', { 'class': 'tginfo-loc' }, '');
		hd.pill = E('span', { 'class': 'tg-gps-pill off', 'style': 'visibility:hidden' }, [ E('i'), E('span', {}, '') ]);
		hd.power = E('button', { 'class': 'cbi-button cbi-button-action tg-gps-pw', 'style': 'display:none' }, _('Turn GNSS on'));
		hd.powerM = E('button', { 'class': 'cbi-button cbi-button-action tg-gps-pw' }, _('Turn GNSS on'));
		hd.powerMRow = E('div', { 'class': 'tg-gps-headm', 'style': 'display:none' }, [ hd.powerM ]);
		var head = E('div', { 'class': 'cbi-section tg-pg-head tg-gps-head' }, [
			E('h3', { 'class': 'tg-pg-title tg-gps-title' }, [ E('span', {}, _('GPS')), hd.chip, hd.pillM ]),
			E('div', { 'class': 'tginfo-general' }, [
				hd.ico,
				E('div', { 'class': 'tginfo-status' }, [ hd.reg, hd.coord, hd.loc ]),
				E('div', { 'class': 'tginfo-right' }, [ hd.pill, hd.power ])
			]),
			hd.powerMRow
		]);
		var updateTime = E('b', {}, '');
		var updateBar = E('i');
		var updateBox = E('span', { 'class': 'tg-updbar', 'hidden': true,
			'title': _('Time of the latest modem data; the bar runs until the next update') }, [
			E('span', {}, _('Updated')), updateTime,
			E('span', { 'class': 'tg-upd-cd' }, updateBar)
		]);
		var updateRow = E('div', { 'class': 'tg-gps-update', 'style': 'display:none' }, [ updateBox ]);
		var updateAt = 0, updatePeriod = 0;

		/* ---------- map ---------- */
		var mp = {};
		mp.lf = E('div', { 'class': 'tg-gps-lf', 'style': 'display:none' });
		mp.msgIco = E('span', { 'class': 'tg-gps-i' });
		mp.msgB = E('b', {}, '');
		mp.msgT = E('span', {}, '');
		mp.load = E('button', { 'class': 'cbi-button cbi-button-action', 'style': 'display:none' }, _('Load the map'));
		mp.msg = E('div', { 'class': 'tg-gps-mapmsg' }, E('div', {}, [ mp.msgIco, mp.msgB, mp.msgT, mp.load ]));
		mp.box = E('div', { 'class': 'tg-gps-map empty' }, [ mp.lf, mp.msg ]);
		mp.links = {};
		var linkEl = function(k, label, title) {
			mp.links[k] = E('a', { 'target': '_blank', 'rel': 'noopener noreferrer', 'role': 'link',
				'title': title || label, 'aria-disabled': 'true' }, label);
			return mp.links[k];
		};
		mp.open = E('div', { 'class': 'tg-gps-open dim' }, [
			E('span', {}, _('Open in')),
			linkEl('ya', 'Yandex', _('Yandex Maps')), linkEl('g', 'Google', _('Google Maps')),
			linkEl('2gis', _('2GIS')), linkEl('osm', 'OSM', _('OpenStreetMap'))
		]);
		mp.style = E('select', { 'class': 'cbi-input-select', 'aria-label': _('Map style'), 'change': function() { setMapStyle(mp.style.value, true); } },
			(customMap ? [ customMap ] : []).concat(MAPS).map(function(m) { return E('option', { 'value': m.k }, [ m.n ]); }));
		mp.style.value = mapKey;
		mp.styleBox = E('label', { 'class': 'tg-gps-style' }, [ E('span', {}, _('Map')), mp.style ]);
		var overlayChoices = [ { key: 'line', label: _('Track') }, { key: 'ring', label: _('Position accuracy') } ];
		var overlaysOn = {};
		function syncOverlay(key) {
			if (!st.map || !st[key]) { return; }
			if (overlaysOn[key]) { if (!st.map.hasLayer(st[key])) { st[key].addTo(st.map); } }
			else if (st.map.hasLayer(st[key])) { st.map.removeLayer(st[key]); }
		}
		var externalLayers = null;
		if (mutil.externalMapLayersEnabled) {
			st.measurements = measurementlayers.build({ fetch: maplayers.tile, report: function(code, retryAfter) { externalLayers.measurementStatus(code, retryAfter); } });
			externalLayers = maplayers.build({ measurements: st.measurements, onExplore: function() { setFollow(false); }, getServingCell: function() {
				return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', args(['cached', '10'])), '{}').then(function(out) {
					return mutil.fourcellsServingCell(JSON.parse(out || '{}'));
				});
			} });
		}
		st.terrain = terrainlayers.build();
		st.vector = vectorlayers.build();
		st.externalLayers = externalLayers;
		mp.layers = E('div', { 'class': 'tg-gps-layers', 'id': '5gm-gps-layers', 'role': 'region', 'aria-label': _('Layers'), 'style': 'display:none' }, [
			E('div', { 'class': 'tg-gps-layerhead' }, [ E('b', {}, _('Layers')),
				E('button', { 'type': 'button', 'class': 'tg-gps-layerclose', 'aria-label': _('Close'), 'click': function() { setLayersOpen(false); mp.layersButton.focus(); } }, '×') ]),
			mp.styleBox,
			E('div', { 'class': 'tg-gps-layergroup' }, [ E('b', {}, _('GPS')) ].concat(overlayChoices.map(function(o) {
				var stored = null;
				try { stored = window.localStorage.getItem('5gmodem.gps.layer.' + o.key); } catch (e) {}
				overlaysOn[o.key] = stored !== '0';
				var input = E('input', { 'type': 'checkbox', 'change': function() {
					overlaysOn[o.key] = input.checked;
					try { window.localStorage.setItem('5gmodem.gps.layer.' + o.key, input.checked ? '1' : '0'); } catch (e) {}
					syncOverlay(o.key);
				} });
				input.checked = overlaysOn[o.key];
				return E('label', {}, [ input, ' ', o.label ]);
			}))), st.vector.node, st.terrain.node
		]);
		if (externalLayers) { mp.layers.appendChild(externalLayers.node); }
		mp.layersButton = E('button', { 'type': 'button', 'class': 'tg-gps-layerbutton', 'title': _('Layers'), 'aria-label': _('Layers'), 'aria-expanded': 'false', 'aria-controls': '5gm-gps-layers',
			'click': function() { setLayersOpen(mp.layersButton.getAttribute('aria-expanded') !== 'true'); } }, [
			icon('layers', 18) ]);
		function layerOutside(ev) {
			if (!mp.layers.contains(ev.target) && !mp.layersButton.contains(ev.target)) { setLayersOpen(false); }
		}
		function layerKey(ev) {
			if (ev.key === 'Escape') { setLayersOpen(false); mp.layersButton.focus(); }
		}
		function setLayersOpen(open) {
			mp.layers.style.display = open ? '' : 'none';
			mp.layersButton.setAttribute('aria-expanded', open ? 'true' : 'false');
			document.removeEventListener('click', layerOutside);
			document.removeEventListener('keydown', layerKey);
			if (open) { document.addEventListener('click', layerOutside); document.addEventListener('keydown', layerKey); }
		}
		mp.box.appendChild(mp.layers);
		mp.box.classList.add('tg-map-live');
		mp.demo = E('div', { 'class': 'tg-gps-lf' });
		mp.demoLoad = E('button', { 'type': 'button', 'class': 'cbi-button cbi-button-action' }, _('Load the map'));
		mp.demoMsg = E('div', { 'class': 'tg-gps-mapmsg' }, [ mp.demoLoad ]);
		mp.demoBox = E('div', { 'class': 'tg-gps-map tg-map-demo' }, [
			mp.demo, mp.demoMsg, E('span', { 'class': 'tg-gps-demo-badge' }, 'DEMO')
		]);
		var mapSec = E('div', { 'class': 'cbi-section tg-gps-mapsec tg-map-switch' }, [
			mp.box, mp.demoBox, E('div', { 'class': 'tg-gps-mapfoot' }, [ mp.open ])
		]);

		// Paints the chosen style: tile layer, projection, the dark-interface filter.
		function setMapStyle(k, remember) {
			var m = styleOf(k), serial = (st.styleSerial || 0) + 1;
			st.styleSerial = serial;
			mapKey = m.k;
			mp.style.value = mapKey;
			if (st.vector) { st.vector.select(!!m.vector); }
			if (remember) { try { window.localStorage.setItem('5gmodem.gps.map', m.k); } catch (e) {} }
			if (!st.map || !st.lf) { return Promise.resolve(); }
			function apply(adapter) {
				if (serial !== st.styleSerial || !st.map) { return; }
				var lf = st.lf, map = st.map, old = st.tiles, c = map.getCenter(), z = Math.min(map.getZoom(), m.z);
				var crs = m.crs === 3395 ? lf.CRS.EPSG3395 : lf.CRS.EPSG3857;
				var crsChanged = map.options.crs !== crs;
				map.options.crs = crs;
				map.setMaxZoom(m.z);
				map.setMinZoom(m.vector ? 1 : 0);
				map.setMaxBounds(m.vector ? [[-85.05112878, -180], [85.05112878, 180]] : null);
				if (crsChanged) { if (map._resetView) { map._resetView(c, z); } else { map.setView(c, z, { animate: false }); } }
				var next = m.vector ? adapter.maplibreGL({ style: m.u, interactive: false,
					attributionControl: { customAttribution: m.a } }) :
					lf.tileLayer(m.u, { maxZoom: m.z, maxNativeZoom: m.nz || m.z, attribution: m.a || '' });
				try { next.addTo(map); } catch (e) {
					// A failed WebGL constructor leaves a registered Leaflet layer
					// without a GL map. Remove that partial container and its events.
					if (m.vector && next.getMaplibreMap && !next.getMaplibreMap()) {
						if (next._container) { next._container.remove(); }
						next.onRemove = function() {};
					}
					try { map.removeLayer(next); } catch (ignored) {}
					throw e;
				}
				if (old) { map.removeLayer(old); }
				st.tiles = next;
				if (m.vector && st.vector) { st.vector.attach(next.getMaplibreMap()); }
				if (next.bringToBack) { next.bringToBack(); }
				mapSec.classList.toggle('tg-gps-dark', !!m.inv && isDarkUI(mapSec));
				if (st.terrain) { st.terrain.styleChanged(); }
				if (st.measurements) { st.measurements.styleChanged(); }
				if (st.externalLayers && st.externalLayers.styleChanged) { st.externalLayers.styleChanged(); }
			}
			function failed() {
				if (serial !== st.styleSerial || !st.map) { return; }
				ui.addNotification(null, E('p', {}, _('Could not load the map component.')), 'warning');
				return setMapStyle('osm', remember);
			}
			if (m.vector) { return loadMapLibre(st.lf).then(apply).catch(failed); }
			apply();
			return Promise.resolve();
		}
		setMapStyle(mapKey, false);

		/* ---------- readings ---------- */
		var tl = {};
		var tile = function(key, name, foot, bar) {
			var t = { now: E('span', {}, '-'), unit: E('small', {}, '') };
			t.val = E('div', { 'class': 'tg-hist-now dash' }, [ t.now, ' ', t.unit ]);
			var kids = [ E('div', { 'class': 'tg-hist-h' }, E('span', { 'class': 'tg-hist-name' }, E('b', {}, name))), t.val ];
			if (bar) {
				t.fill = E('div', { 'class': 'tg-mbar-fill' });
				t.bar = E('div', { 'class': 'tg-mbar', 'style': 'visibility:hidden' }, E('div', { 'class': 'tg-mbar-t' }, t.fill));
				kids.push(t.bar);
			}
			t.foot = E('span', {}, foot || '');
			t.footRow = E('div', { 'class': 'tg-hist-f', 'style': foot ? '' : 'display:none' }, t.foot);
			kids.push(t.footRow);
			tl[key] = t;
			return E('div', { 'class': 'tg-hist-card tg-gps-tile' }, kids);
		};
		var arrow = E('span', { 'class': 'tg-gps-arrow', 'style': 'display:none' });
		arrow.innerHTML = svg('arrow', 14);
		var readings = E('div', { 'class': 'cbi-section tg-gps-read' }, [
			E('h3', {}, _('Readings')),
			E('div', { 'class': 'tg-gps-tilegrid' }, [
				tile('alt', _('Altitude'), _('above sea level')),
				tile('speed', _('Speed'), ''),
				tile('course', _('Course'), ''),
				tile('sats', _('Satellites'), _('used / in view'), true),
				tile('hdop', 'HDOP', _('lower is more accurate'), true),
				tile('utc', _('GPS time'), '')
			])
		]);
		tl.course.val.insertBefore(arrow, tl.course.now);

		var setTile = function(t, v, unit, foot) {
			t.now.textContent = (v === null || v === undefined) ? '-' : v;
			t.unit.textContent = (v === null || v === undefined) ? '' : (unit || '');
			t.val.classList.toggle('dash', v === null || v === undefined);
			if (foot !== undefined) {
				t.foot.textContent = foot;
				t.footRow.style.display = foot ? '' : 'none';
			}
		};
		var setBar = function(t, pct, fill) {
			if (pct === null) { t.bar.style.visibility = 'hidden'; return; }
			t.bar.style.visibility = '';
			t.fill.style.width = Math.max(3, Math.min(100, pct)) + '%';
			t.fill.style.background = fill;
		};

		/* ---------- receiver ---------- */
		var rx = {};
		rx.src = E('span', {}, '-');
		rx.seg = {};
		var segBtn = function(m, label) {
			rx.seg[m] = E('button', { 'class': 'cbi-button', 'data-m': m, 'click': function() { st.mode = m; paintSeg(); } }, label);
			return rx.seg[m];
		};
		rx.modes = E('div', { 'style': 'display:none' }, [
			E('span', { 'class': 'lbl' }, _('Start mode')),
			E('div', { 'class': 'tg-gps-seg' }, [ segBtn('hot', _('Hot')), segBtn('warm', _('Warm')), segBtn('cold', _('Cold')) ]),
			E('div', { 'class': 'tg-gps-rxnote', 'style': 'margin-top:6px' }, _('A cold start takes several minutes under open sky.'))
		]);
		rx.restart = E('button', { 'class': 'cbi-button', 'style': 'display:none' }, _('Restart the search'));
		rx.radioNote = E('div', { 'class': 'tg-gps-rxnote', 'style': 'display:none' },
			_('Some Compal firmware versions stop reporting transmit power and per-antenna signal levels while GPS is on.'));
		rx.rebootNote = E('div', { 'class': 'tg-gps-rxnote', 'style': 'display:none' },
			_('On this modem the GNSS setting is stored in the modem and applied by its restart: the connection drops for about a minute.'));
		// Telit: the connector the receiver listens on (gps.sh antport); hidden for other modems
		var ANT_LABEL = {
			'2': _('GNSS connector, passive antenna'),
			'3': _('GNSS connector, active antenna (power on the connector)'),
			'4': _('GNSS connector, active antenna, high gain'),
			'1': _('AUX (diversity) connector, passive antenna')
		};
		rx.antSel = E('select', { 'class': 'cbi-input-select', 'change': function() {
			var v = rx.antSel.value;
			act([ 'antport', v ], _('GNSS antenna connector changed. The search starts over.')).then(loadAnt);
		} });
		rx.ant = E('div', { 'style': 'display:none' }, [
			E('span', { 'class': 'lbl' }, _('GNSS antenna')),
			rx.antSel,
			E('div', { 'class': 'tg-gps-rxnote', 'style': 'margin-top:6px' },
				_('The connector the receiver listens on, stored in the modem. No satellites at all usually means the antenna sits on the other connector.'))
		]);
		function loadAnt() {
			var forPath = pageModemPath;
			return run([ 'antport' ]).then(function(a) {
				if (forPath !== pageModemPath) { return; }
				if (!a || +a.supported !== 1) { rx.ant.style.display = 'none'; return; }
				while (rx.antSel.firstChild) { rx.antSel.removeChild(rx.antSel.firstChild); }
				[ '2', '3', '4', '1' ].forEach(function(k) {
					if (+k > +(a.max || 3)) { return; }
					rx.antSel.appendChild(E('option', { 'value': k }, [ ANT_LABEL[k] ]));
				});
				if (String(a.value) === '0') { rx.antSel.insertBefore(E('option', { 'value': '0', 'disabled': '' }, [ _('off') ]), rx.antSel.firstChild); }
				rx.antSel.value = String(a.value);
				rx.ant.style.display = '';
			});
		}
		var rxManaged = collapsibleSection('gpsrx', _('Receiver'), [
			E('div', { 'class': 'tg-gps-rx' }, [
				E('div', {}, [ E('span', { 'class': 'lbl' }, _('Source')), rx.src ]),
				rx.modes,
				rx.ant,
				E('div', { 'class': 'tg-gps-rxact' }, [ rx.restart ]),
				rx.rebootNote,
				rx.radioNote
			])
		], !isPhone);
		rx.note = E('div', { 'class': 'tg-gps-rxnote' }, '');
		var rxPassive = E('div', { 'class': 'cbi-section', 'style': 'display:none' }, [ E('h3', {}, _('Receiver')), rx.note ]);

		function paintSeg() {
			Object.keys(rx.seg).forEach(function(m) { rx.seg[m].classList.toggle('tg-current', m === st.mode); });
		}

		var side = E('div', { 'class': 'tg-gps-side' }, [ readings, rxManaged, rxPassive ]);
		// drawn at once with dashes and placeholders (as the Network page); hidden only when the
		// first answer says the modem has no receiver
		var main = E('div', {}, [ E('div', { 'class': 'tg-gps-grid' }, [ mapSec, side ]) ]);

		/* ---------- unsupported ---------- */
		var unsIco = E('div', { 'class': 'tginfo-signal tg-gps-ico off' });
		unsIco.innerHTML = svg('pin', 36);
		unsIco.appendChild(E('medium', {}, _('no')));
		var unsup = E('div', { 'class': 'cbi-section', 'style': 'display:none' }, [
			E('h3', { 'class': 'tg-pg-title tg-gps-title' }, _('GPS')),
			E('div', { 'class': 'tginfo-general' }, [ unsIco, E('div', { 'style': 'min-width:0;flex:1 1 0' }, [
				E('b', {}, _('This modem has no GNSS receiver that the app can read')),
				E('div', { 'class': 'cbi-section-descr', 'style': 'margin-top:4px' },
					_('No GNSS receiver was found on this modem. Supported: Qualcomm modems with the QMI location service (also in MBIM mode), Quectel, SIMCom, Telit, MeiG, Fibocom (FM350 and Qualcomm-based), Foxconn/Dell (T77W968, T99W175, T99W373) and Sierra modems with a GNSS port. A receiver handled by ugps is shown too.'))
			]) ])
		]);

		/* ---------- actions ---------- */
		var powerBtns = [ hd.power, hd.powerM ];
		var powerSeen = Object.create(null);
		function setBusy(on) {
			st.busy = on;
			powerBtns.concat([ rx.restart, rx.antSel ]).forEach(function(b) { b.disabled = on; });
		}

		function act(a, okMsg) {
			setBusy(true);
			return run(a).then(function(r) {
				if (r && r.ok) {
					if (okMsg) { ui.addNotification(null, E('p', okMsg), 'info'); }
				} else {
					ui.addNotification(null, E('p', _('The modem did not accept the command.') + (r && r.msg ? ' (' + r.msg + ')' : '')), 'warning');
				}
			}).finally(function() { setBusy(false); tick(); });
		}

		function confirmReboot(on) {
			return new Promise(function(resolve) {
				ui.showModal(on ? _('Turn GNSS on') : _('Turn GNSS off'), [
					E('p', {}, _('On this modem the GNSS setting is stored in the modem and applied by its restart: the connection drops for about a minute.')),
					on ? '' : E('p', {}, _('Field reports: on some firmware the modem kept restarting in a loop after GNSS was turned off while it sat in a router. Turn it off only if you can reach the modem from a computer.')),
					E('div', { 'class': 'right' }, [
						E('button', { 'class': 'cbi-button', 'click': function() { ui.hideModal(); resolve(false); } }, _('Cancel')),
						' ',
						E('button', { 'class': 'cbi-button cbi-button-negative', 'click': function() { ui.hideModal(); resolve(true); } }, _('Restart the modem'))
					])
				]);
			});
		}

		powerBtns.forEach(function(b) {
			b.addEventListener('click', function() {
				powerSeen[pageModemPath] = true;
				var j = st.last || {};
				var on = j.state !== 'on';
				var go = (+j.reboot === 1) ? confirmReboot(on) : Promise.resolve(true);
				go.then(function(yes) {
					if (!yes) { return; }
					act([ on ? 'on' : 'off' ], (+j.reboot === 1) ? _('The modem restarts to apply the setting.') : null);
				});
			});
		});
		rx.restart.addEventListener('click', function() {
			if (!st.mode) { return; }
			act([ 'start', st.mode ], _('The receiver is searching for satellites again. A cold start can take several minutes under open sky.'));
		});
		hd.copy.addEventListener('click', function() {
			if (document.documentElement.classList.contains('tg-private')) return;
			var j = st.last || {};
			if (j.lat === null || j.lat === undefined) { return; }
			var t = (+j.lat).toFixed(6) + ', ' + (+j.lon).toFixed(6);
			if (navigator.clipboard && navigator.clipboard.writeText) {
				navigator.clipboard.writeText(t).then(function() {
					ui.addNotification(null, E('p', _('Copied: %s').format(t)), 'info');
				}, function() { if (!document.documentElement.classList.contains('tg-private')) window.prompt('', t); });
			} else { if (!document.documentElement.classList.contains('tg-private')) window.prompt('', t); }
		});
		mp.load.addEventListener('click', function() { st.mapWanted = true; openMap(); });

		/* ---------- map logic ---------- */
		function mapMsg(kind) {
			if (st.mapState === kind) { return; }
			st.mapState = kind;
			var m = {
				ask: [ 'sat', _('Asking the modem…'), '' ],
				wait: [ 'sat', _('Waiting for the first fix'), _('The map opens at the modem position as soon as coordinates appear.') ],
				off: [ 'sat', _('Receiver is off'), _('The map appears after the receiver is turned on and gets a fix.') ],
				manual: [ 'eye', _('The map is not loaded'), _('The map service learns the area where the router is.') ],
				loading: [ 'sat', _('Loading the map…'), '' ],
				fail: [ 'eye', _('Could not load the map component.'), '' ]
			}[kind];
			mp.msg.style.display = m ? '' : 'none';
			mp.box.classList.toggle('empty', !!m);
			mp.load.style.display = (kind === 'manual' || kind === 'fail') ? '' : 'none';
			if (!m) { return; }
			mp.msgIco.innerHTML = svg(m[0], 28);
			mp.msgB.textContent = m[1];
			mp.msgT.textContent = m[2];
			mp.msgT.style.display = m[2] ? '' : 'none';
		}

		function ctlButton(lf, parent, name, title, fn) {
			var a = lf.DomUtil.create('a', '', parent);
			a.href = '#';
			a.title = title;
			a.setAttribute('role', 'button');
			a.setAttribute('aria-label', title);
			a.innerHTML = svg(name, 18);
			lf.DomEvent.on(a, 'click', function(ev) { lf.DomEvent.preventDefault(ev); fn(); });
			return a;
		}

		function setFollow(on) {
			st.follow = on;
			if (st.followBtn) {
				st.followBtn.classList.toggle('on', on);
				st.followBtn.setAttribute('aria-pressed', String(on));
			}
			if (on) { drawMap(); }
		}

		function openDemo() {
			if (!st.privateMap || st.demoBusy || st.disposed) return;
			if (st.demoMap) { st.demoMap.invalidateSize(); return; }
			st.demoBusy = true;
			mp.demoLoad.disabled = true;
			loadLeaflet().then(function(lf) {
				if (!st.privateMap || st.disposed) return;
				st.demoMap = lf.map(mp.demo).setView(demoPoint, 15);
				if (st.demoMap.attributionControl) st.demoMap.attributionControl.setPrefix(false);
				lf.tileLayer(OSM_TILES, { maxZoom: 19, attribution: OSM_ATT }).addTo(st.demoMap);
				lf.circleMarker(demoPoint, { radius: 8, color: '#fff', weight: 2, fillColor: '#e53935', fillOpacity: 1 }).addTo(st.demoMap);
				mp.demoMsg.style.display = 'none';
				if (window.ResizeObserver) {
					st.demoResize = new ResizeObserver(function() {
						if (st.privateMap && st.demoMap) st.demoMap.invalidateSize();
					});
					st.demoResize.observe(mp.demoBox);
				}
			}).catch(function() {
				if (st.demoMap) { st.demoMap.remove(); st.demoMap = null; }
				mp.demoMsg.style.display = '';
			}).finally(function() { mp.demoLoad.disabled = false; st.demoBusy = false; });
		}

		function mapLinks() {
			var pos = st.last;
			var point = st.privateMap ? demoPoint : (!st.positionUnavailable && pos && +pos.fix > 0 &&
				pos.lat != null && pos.lat !== '' && pos.lon != null && pos.lon !== '' ? [pos.lat, pos.lon] : null);
			var links = point && workbench.mapLinks(point[0], point[1]);
			Object.keys(mp.links).forEach(function(k) {
				var a = mp.links[k];
				if (links) { a.href = links[k]; a.removeAttribute('aria-disabled'); }
				else { a.removeAttribute('href'); a.setAttribute('aria-disabled', 'true'); }
			});
			mp.open.classList.toggle('dim', !point);
		}

		function privacyChanged() {
			st.privateMap = document.documentElement.classList.contains('tg-private');
			mapLinks();
			if (st.privateMap) {
				if (st.map) st.map.stop();
				if (externalLayers) externalLayers.setReceiverPosition(null);
				if (st.mapWanted || st.demoMap) openDemo();
			} else if (st.map) {
				st.map.invalidateSize();
				drawMap();
			} else if (st.mapWanted && st.mapState !== 'fail') openMap();
		}
		mp.demoLoad.addEventListener('click', openDemo);

		function openMap() {
			if (st.privateMap || st.disposed) return;
			if (st.map || st.mapState === 'loading') { return; }
			mapMsg('loading');
			return loadLeaflet().then(function(lf) {
				if (st.disposed) return;
				if (st.privateMap) { mapMsg(''); return; }
				st.lf = lf;
				mp.lf.style.display = '';
				var j = st.last || {};
				var has = j.lat !== null && j.lat !== undefined && j.lat !== '';
				st.map = lf.map(mp.lf, { 'zoomControl': true, 'crs': styleOf(mapKey).crs === 3395 ? lf.CRS.EPSG3395 : lf.CRS.EPSG3857 })
					.setView(has ? [ +j.lat, +j.lon ] : [ 20, 0 ], has ? 16 : 2);
				st.centered = has;
				// no "Leaflet" link and flag in the corner; the tile provider credit stays
				if (st.map.attributionControl) { st.map.attributionControl.setPrefix(false); }
				setMapStyle(mapKey, false);
				st.line = lf.polyline(st.track, { 'color': '#1e88e5', 'weight': 3 }).addTo(st.map);
				syncOverlay('line');
				if (externalLayers) {
					externalLayers.attach(st.map, lf);
					st.measurements.attach(st.map, lf);
				}
				st.terrain.attach(st.map, lf);
				var Ctl = lf.Control.extend({
					options: { position: 'topright' },
					onAdd: function() {
						var div = lf.DomUtil.create('div', 'leaflet-bar tg-gps-ctl');
						st.followBtn = ctlButton(lf, div, 'center', _('Keep the position in the center'), function() { setFollow(!st.follow); });
						ctlButton(lf, div, 'erase', _('Clear track'), function() {
							var last = st.track.length ? st.track[st.track.length - 1] : null;
							st.track = last ? [ last ] : [];
							if (st.line) { st.line.setLatLngs(st.track); }
						});
						div.appendChild(mp.layersButton);
						lf.DomEvent.disableClickPropagation(div);
						return div;
					}
				});
				st.map.addControl(new Ctl());
				setFollow(st.follow);
				st.map.on('dragstart', function() { setFollow(false); });
				if (window.ResizeObserver) {
					st.resizeObserver = new ResizeObserver(function() { if (st.map && !st.privateMap) { st.map.invalidateSize(); } });
					st.resizeObserver.observe(mp.box);
				}
				mapMsg('');
				drawMap();
			}).catch(function() {
				st.map = null;
				mp.lf.style.display = 'none';
				mapMsg('fail');
			});
		}

		function drawMap() {
			if (st.privateMap) return;
			var j = st.positionUnavailable ? {} : (st.last || {});
			if (!st.map) { return; }
			if (j.lat == null || j.lon == null || !Number.isFinite(+j.lat) || !Number.isFinite(+j.lon) || !(+j.fix > 0)) {
				if (externalLayers) { externalLayers.setReceiverPosition(null); }
				if (st.marker) { st.map.removeLayer(st.marker); st.marker = null; }
				if (st.ring) { st.map.removeLayer(st.ring); st.ring = null; }
				return;
			}
			var lf = st.lf, ll = [ +j.lat, +j.lon ];
			if (externalLayers) { externalLayers.setReceiverPosition(ll); }
			var h = num(j.hdop, 1);
			if (h !== null && +h > 0) {
				if (!st.ring) {
					st.ring = lf.circle(ll, { 'radius': +h * 5, 'color': '#1e88e5', 'weight': 1, 'opacity': 0.35,
						'fillColor': '#1e88e5', 'fillOpacity': 0.13, 'interactive': false }).addTo(st.map);
				} else { st.ring.setLatLng(ll); st.ring.setRadius(+h * 5); }
				syncOverlay('ring');
			} else if (st.ring) { st.map.removeLayer(st.ring); st.ring = null; }
			if (st.line) { st.line.setLatLngs(st.track); }
			if (!st.marker) {
				st.marker = lf.circleMarker(ll, { 'radius': 8, 'color': '#fff', 'weight': 2, 'fillColor': '#e53935', 'fillOpacity': 1 }).addTo(st.map);
			} else { st.marker.setLatLng(ll); st.marker.bringToFront(); }
			// opened before the fix at the world view: the first fix zooms in once
			if (!st.centered) { st.centered = true; st.map.setView(ll, 16); }
			else if (st.follow) { st.map.panTo(ll); }
		}

		/* ---------- rendering ---------- */
		function setPill(el, cls, text) {
			el.className = el.className.replace(/\b(ok|search|off)\b/g, '').trim() + ' ' + cls;
			el.lastChild.textContent = text;
			el.style.visibility = '';
		}

		function paintUpdate(j) {
			var now = Date.now() / 1000, age = now - (+j.ts || 0);
			// Router and browser clocks can differ: fall back to the time the answer arrived.
			if (!(+j.ts > 0) || age < -5 || age > 86400) { age = 0; }
			age = Math.max(0, age);
			var at = Date.now() - age * 1000;
			if (updateAt && Math.abs(at - updateAt) < 2500) { return; }
			if (updateAt) {
				var gap = (at - updateAt) / 1000;
				if (gap > 1 && gap < 60) { updatePeriod = updatePeriod ? updatePeriod * 0.6 + gap * 0.4 : gap; }
			}
			updateAt = at;
			var d = new Date(at), p2 = function(n) { return (n < 10 ? '0' : '') + n; };
			updateTime.textContent = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
			updateBox.hidden = false;
			var left = Math.max(0.3, (updatePeriod || POLL_MS / 1000) - age);
			updateBar.style.transition = 'none'; updateBar.style.width = '100%';
			void updateBar.offsetWidth;
			updateBar.style.transition = 'width ' + left.toFixed(1) + 's linear';
			updateBar.style.width = '0%';
		}
		function paintClock(){
			var c=gpsClock.read();
			setTile(tl.utc,c?c.time:null,'',c?c.date:'');
		}
		function loadClockZone(){
			if(clockBusy || Date.now()<clockNext){return;}
			clockBusy=true;
			run(['clock']).then(function(j){clockNext=Date.now()+(gpsClock.setZone(j)?60000:5000);paintClock();})
				.catch(function(){clockNext=Date.now()+5000;})
				.finally(function(){clockBusy=false;});
		}

		function show(j) {
			if (!j || j.busy || j.error || (j.supported !== 0 && j.supported !== 1 &&
				j.source !== 'ugps' && j.source !== 'usbgps')) {
				// Leave the page open during a transient failure.
				if (st.last && performance.now() - st.lastPollAt > 10000) {
					st.positionUnavailable = true;
					gpsClock.sample(null);
					drawMap();
				}
				if (j && j.busy && j.family === 'fg360' && j.supported === 0) {
					hd.power.style.display = hd.powerMRow.style.display = 'none';
					hd.reg.textContent = _('The FG360 GPS drivers are not ready. Waiting for the firmware to load them.');
				} else {
					hd.reg.textContent = _('Could not read GPS data.');
				}
				return;
			}
			st.last = j;
			st.lastPollAt = performance.now();
			var src = j.source || '';
			var sup = +j.supported === 1 || src === 'ugps' || src === 'usbgps';
			st.positionUnavailable = !sup;
			unsup.style.display = sup ? 'none' : '';
			head.style.display = sup ? '' : 'none';
			updateRow.style.display = sup ? '' : 'none';
			main.style.display = sup || L.env.desktopMap ? '' : 'none';
			gpsSet.style.display = sup && !L.env.desktop ? '' : 'none';
			if (!sup) { gpsClock.sample(null); drawMap(); return; }
			paintUpdate(j);

			mapSec.classList.toggle('tg-gps-dark', !!styleOf(mapKey).inv && isDarkUI(mapSec));
			var passive = src === 'ugps' || src === 'usbgps';
			var managed = !passive && +j.supported === 1;
			// asked once per modem, and only where the command exists
			var antKey = (managed && j.family === 'telit') ? ('t:' + pageModemPath) : '';
			if (antKey !== st.antKey) { st.antKey = antKey; if (antKey) { loadAnt(); } else { rx.ant.style.display = 'none'; } }
			var fixed = +j.fix > 0 && j.lat !== null && j.lat !== undefined && j.lat !== '';
			var off = !passive && (j.state === 'off' || j.state === 'locked');
			var su = num(j.sats, 0), iv = num(j.inview, 0);

			/* header */
			hd.chip.textContent = SRC_CHIP[src] || src;
			hd.chip.style.display = SRC_CHIP[src] || src ? '' : 'none';
			var stCls = fixed ? 'ok' : off ? 'off' : 'search';
			hd.ico.className = 'tginfo-signal tg-gps-ico ' + (fixed ? '' : stCls);
			var pillTxt = fixed ? _('Fix %s').format((+j.fix >= 3) ? _('3D') : _('2D')) : off ? _('Receiver is off') : _('Searching for satellites');
			setPill(hd.pill, stCls, pillTxt);
			setPill(hd.pillM, stCls, pillTxt);
			if (fixed) {
				hd.loc.style.display = 'none';
				hd.badge.textContent = (+j.fix >= 3) ? _('3D') : _('2D');
				hd.reg.textContent = _('Latitude, longitude');
				hd.coordTxt.textContent = num(j.lat, 6) + ', ' + num(j.lon, 6);
				hd.coord.classList.remove('none');
				hd.copy.style.display = '';
			} else {
				hd.loc.style.display = '';
				hd.copy.style.display = 'none';
				hd.coord.classList.add('none');
				if (off) {
					hd.badge.textContent = _('off');
					hd.reg.textContent = _('GNSS receiver');
					hd.coordTxt.textContent = _('No coordinates');
					hd.loc.textContent = j.state === 'locked' ? _('blocked in the modem (GTGPSSWITCH=0)') : _('Turn the receiver on to get coordinates.');
				} else {
					hd.badge.textContent = (su !== null && iv !== null) ? (su + '/' + iv) : '-';
					hd.reg.textContent = (su !== null && iv !== null) ? _('Satellites in view: %s, used: %s').format(iv, su) : _('GNSS receiver');
					hd.coordTxt.textContent = _('Coordinates are not determined yet');
					hd.loc.textContent = _('Under open sky the first fix takes from 30 s to several minutes.');
				}
			}
			var running = j.state === 'on';
			powerBtns.forEach(function(button) {
				button.textContent = running ? _('Turn GNSS off') : _('Turn GNSS on');
				button.classList.toggle('cbi-button-negative', running);
				button.classList.toggle('cbi-button-action', !running);
			});
			hd.power.style.display = managed ? '' : 'none';
			hd.powerMRow.style.display = managed ? '' : 'none';

			/* map */
			mapLinks();
			if (fixed && !st.privateMap) {
				var p = [ +j.lat, +j.lon ], prev = st.track[st.track.length - 1];
				if (!prev || prev[0] !== p[0] || prev[1] !== p[1]) {
					st.track.push(p);
					if (st.track.length > TRACK_MAX) { st.track.splice(0, st.track.length - TRACK_MAX); }
				}
			}
			// "Load the map automatically" opens it with the page (the world view tells the tile
			// server nothing); otherwise no tile requests until the button. After a failed load
			// only the button retries.
			if (!st.privateMap && !st.map && st.mapState !== 'loading' && st.mapState !== 'fail') {
				if (st.mapWanted) { openMap(); }
				else { mapMsg(fixed ? 'manual' : off ? 'off' : 'wait'); }
			}
			drawMap();

			/* readings */
			setTile(tl.alt, fixed ? num(j.alt, 0) : null, unitOf(_('%s m')));
			setTile(tl.speed, fixed ? num(j.speed, 1) : null, unitOf(_('%s km/h')));
			var crs = fixed ? num(j.course, 0) : null;
			setTile(tl.course, crs !== null ? crs + '°' : null, crs !== null ? compass(crs) : '');
			arrow.style.display = crs !== null ? '' : 'none';
			if (crs !== null) { arrow.style.transform = 'rotate(' + crs + 'deg)'; }
			setTile(tl.sats, (off || su === null) ? null : su, iv !== null ? '/ ' + iv : '');
			setBar(tl.sats, (off || su === null || !(+iv > 0)) ? null : 100 * su / iv, mutil.QUAL_GRAD[fixed ? 3 : 1] || '');
			var h = fixed ? num(j.hdop, 1) : null, lvl = h !== null ? hdopLevel(+h) : null;
			setTile(tl.hdop, h, lvl !== null ? [ _('Poor'), _('Fair'), _('Good'), _('Excellent') ][lvl] : '');
			setBar(tl.hdop, h === null ? null : 100 * (1 - Math.log(Math.max(+h, 1)) / Math.log(20)), mutil.QUAL_GRAD[lvl] || '');
			gpsClock.sample(off?null:j.utc);
			paintClock();

			/* receiver */
			rxManaged.style.display = passive ? 'none' : '';
			rxPassive.style.display = passive ? '' : 'none';
			if (passive) {
				rx.note.textContent = src === 'ugps'
					? _('The receiver is managed by the ugps service; this page only shows its data.')
					: _('The external USB receiver on %s needs no control; this page only shows its data.').format(j.port || '-');
				return;
			}
			rx.src.textContent = src === 'nmea' ? _('NMEA port %s').format(j.port || '') : src === 'at' ? _('AT commands')
				: src === 'qmi' ? _('QMI location service') : src === 'mm' ? 'ModemManager' : src === 'android' ? _('Phone location service (Android)') : (src || '-');
			var modes = String(j.modes || '').split(' ').filter(Boolean);
			Object.keys(rx.seg).forEach(function(m) { rx.seg[m].style.display = modes.indexOf(m) < 0 ? 'none' : ''; });
			if (modes.indexOf(st.mode) < 0) { st.mode = modes.indexOf('hot') >= 0 ? 'hot' : (modes[0] || ''); }
			paintSeg();
			var showModes = managed && modes.length > 0 && j.state === 'on';
			rx.modes.style.display = showModes ? '' : 'none';
			rx.restart.style.display = showModes ? '' : 'none';
			rx.rebootNote.style.display = (managed && +j.reboot === 1) ? '' : 'none';
			rx.radioNote.style.display = (src === 'at' && j.family === 'compal' && running) ? '' : 'none';
		}

		var pollId = 0;
		function tick() {
			var id = ++pollId;
			if (st.timer) { window.clearTimeout(st.timer); st.timer = null; }
			if (!document.body.contains(root)) {
				st.disposed = true;
				window.removeEventListener('tg-privacy-change', privacyChanged);
				if (st.demoResize) st.demoResize.disconnect();
				if (st.demoMap) { st.demoMap.remove(); st.demoMap = null; }
				setLayersOpen(false);
				if (st.clockTimer) { window.clearInterval(st.clockTimer); st.clockTimer = null; }
				st.styleSerial = (st.styleSerial || 0) + 1;
				if (st.resizeObserver) { st.resizeObserver.disconnect(); st.resizeObserver = null; }
				if (externalLayers) {
					externalLayers.destroy();
					st.measurements.destroy();
				}
				st.terrain.destroy();
				st.vector.destroy();
				if (st.map) { st.map.remove(); st.map = null; }
				return;
			}
			var next = function() { st.timer = window.setTimeout(tick, POLL_MS); };
			if (document.hidden || st.busy) { next(); return; }
			// an answer for the modem shown before an in-place switch must not paint over the new one
			var forPath = pageModemPath;
			if (externalLayers) { externalLayers.updateServingCell(); }
			run([ 'status' ]).then(function(j) {
				if (id !== pollId || forPath !== pageModemPath || document.hidden || !document.body.contains(root) || st.busy) { return; }
				show(j);
				if (gpsAutoStart(powerSeen, forPath, j)) { return act([ 'on' ]); }
			}).finally(function() {
				// act() already schedules an immediate refresh after the command.
				if (id === pollId) { next(); }
			});
		}

		window.__5gmInPlaceSwitch = function(path) {
			pageModemPath = String(path || '');
			if (externalLayers) { externalLayers.modemChanged(); }
			st.track = []; st.last = null; st.centered = false;
			updateAt = 0; updatePeriod = 0; updateBox.hidden = true;
			gpsClock.sample(null);paintClock();
			if (st.map) {
				if (st.marker) { st.map.removeLayer(st.marker); st.marker = null; }
				if (st.ring) { st.map.removeLayer(st.ring); st.ring = null; }
			}
			if (st.line) { st.line.setLatLngs([]); }
			tick();
		};

		/* ---------- settings (moved here from the Settings page) ---------- */
		var gs = {};
		var gsVal = function(k) { return cfg(k, ''); };
		gs.time = E('input', { 'type': 'checkbox', 'id': 'gps-set-time' });
		gs.time.checked = gsVal('gps_time') === '1';
		var gsText = function(k, ph) {
			return E('input', { 'type': 'text', 'class': 'cbi-input-text', 'value': gsVal(k), 'placeholder': ph || '' });
		};
		gs.url = gsText('gps_traccar_url', 'http://192.168.1.10:5055');
		gs.id = gsText('gps_traccar_id', '');
		gs.iv = gsText('gps_traccar_interval', '60');
		gs.port = gsText('gps_nmea_port', '10110');
		var gsRow = function(title, widget, descr) {
			return E('div', { 'class': 'cbi-value' }, [
				E('label', { 'class': 'cbi-value-title' }, [ title ]),
				E('div', { 'class': 'cbi-value-field' }, [ widget, E('div', { 'class': 'cbi-value-description' }, [ descr ]) ])
			]);
		};
		gs.rowId = gsRow(_('Traccar device ID'), gs.id, _('The identifier of this device on the Traccar server.'));
		gs.rowIv = gsRow(_('Traccar interval'), gs.iv, _('Seconds between positions. The shortest is 30.'));
		var gsDeps = function() {
			var on = gs.url.value.trim() !== '';
			gs.rowId.style.display = on ? '' : 'none';
			gs.rowIv.style.display = on ? '' : 'none';
		};
		gs.url.addEventListener('input', gsDeps);
		gsDeps();
		// one Save for the whole block, at the bottom right
		var gsSave = function() {
			var url = gs.url.value.trim(), id = gs.id.value.trim(), iv = gs.iv.value.trim(), port = gs.port.value.trim();
			var bad = null;
			if (url && !/^https?:\/\/([A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?(\/[A-Za-z0-9._~\/-]*)?$/.test(url)) {
				bad = _('Traccar server') + ': ' + _('An http:// or https:// address without a query');
			} else if (url && id && !/^[A-Za-z0-9._-]{1,64}$/.test(id)) {
				bad = _('Traccar device ID') + ': ' + _('Letters, digits, dot, dash and underscore, up to 64');
			} else if (url && iv && !(/^[0-9]+$/.test(iv) && +iv >= 30 && +iv <= 86400)) {
				bad = _('Traccar interval') + ': ' + _('Seconds between positions. The shortest is 30.');
			} else if (port && !(/^[0-9]+$/.test(port) && +port >= 1 && +port <= 65535)) {
				bad = _('NMEA over the network') + ': 1-65535';
			}
			if (bad) { ui.addNotification(null, E('p', {}, [ bad ]), 'warning'); return Promise.resolve(); }
			if (!sid) { return Promise.resolve(); }
			var put = function(k, v) { if (v === '') { uci.unset('5gmodem', sid, k); } else { uci.set('5gmodem', sid, k, v); } };
			uci.set('5gmodem', sid, 'gps_time', gs.time.checked ? '1' : '0');
			put('gps_traccar_url', url);
			// switched off: the ID and the interval go with it
			put('gps_traccar_id', url ? id : '');
			put('gps_traccar_interval', url ? iv : '');
			put('gps_nmea_port', port);
			return uci.save().then(function() { return uciCommit('5gmodem'); }).then(function() {
				ui.addNotification(null, E('p', {}, [ _('Saved and applied.') ]), 'info');
			}).catch(function() {
				ui.addNotification(null, E('p', {}, [ _('Could not save the settings.') ]), 'error');
			});
		};
		var gpsSet = collapsibleSection('gpsset', _('Settings'), [
			E('div', { 'class': 'tg-gps-set' }, [
				gsRow(_('Clock from GNSS'), gs.time, _('Set the router clock from the GNSS receiver when there is no NTP sync, for example with no internet after a boot. Never changes a clock that NTP has synced.')),
				gsRow(_('Traccar server'), gs.url, _('Send the position to a Traccar server over the OsmAnd protocol, for example http://192.168.1.10:5055. Empty - off. The position leaves the router: everyone with access to that server sees where the router is. Nothing is sent without a fix.')),
				gs.rowId, gs.rowIv,
				gsRow(_('NMEA over the network'), gs.port, _('TCP port that streams the position as NMEA (GGA and RMC once a second) to gpsd, navigation apps or a car head unit, for example 10110. Empty - off. It listens on the LAN address only, without a password. Needs the socat or ncat package.')),
				E('div', { 'class': 'tg-gps-setact' }, [
					E('button', { 'class': 'btn cbi-button cbi-button-save', 'click': ui.createHandlerFn(this, gsSave) }, [ _('Save') ])
				])
			])
		], false);
		gpsSet.classList.add('tg-gps-setsec');

		var root = E('div', { 'class': 'tg-gps' }, [ head, updateRow, main, unsup, gpsSet ]);
		hd.reg.textContent = _('Asking the modem…');
		hd.coordTxt.textContent = '-';

		st.clockTimer = window.setInterval(function() {
			if (!document.hidden && document.body.contains(root)) { paintClock(); loadClockZone(); }
		}, 1000);
		loadClockZone();
		modemtabs.attach();
		window.addEventListener('tg-privacy-change', privacyChanged);
		if (!st.mapWanted) mapMsg('ask');
		window.setTimeout(privacyChanged, 0);
		window.setTimeout(tick, 0);
		if (L.env.desktopMap && window.webkit && window.webkit.messageHandlers.desktopGpsPreferences) {
			mp.layers.addEventListener('change', function() {
				try {
					var saved = {};
					Object.keys(window.localStorage).forEach(function(key) {
						if (/^5gmodem\.gps\.(map$|(?:layer|terrain|vector|external)\.)/.test(key)) {
							saved[key] = window.localStorage.getItem(key);
						}
					});
					window.webkit.messageHandlers.desktopGpsPreferences.postMessage(JSON.stringify(saved));
				} catch (e) {}
			});
		}
		return root;
	},

	handleSaveApply: null, handleSave: null, handleReset: null
});
