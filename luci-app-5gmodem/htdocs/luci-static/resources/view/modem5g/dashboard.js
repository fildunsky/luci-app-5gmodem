'use strict';
'require baseclass';
'require fs';
'require uci';
'require view.modem5g.mutil as mutil';
'require view.modem5g.networkcard as networkcard';
'require view.modem5g.modemtabs as modemtabs';
'require view.modem5g.mapstyles as mapstyles';

// The host owns both layouts. Old browser keys are only a one-time import
// source for a host that has never saved that mode, including a reset.
var settingsBin = '/usr/share/5gmodem/setopt.sh';
var layoutKey = '5gmodem.widgets.v1';
var moduleKey = '5gmodem.widgets.v2';
var tileKey = '5gmodem.widgets.v3';
var simpleKey = '5gmodem.widgets.simple.v1';
var simpleExtras = ['quota', 'rates', 'traffic', 'time', 'temp', 'ant', 'chart', 'stack', 'compare', 'timeline', 'checks', 'modems', 'second', 'watchdog', 'quality', 'handover', 'gps'];
var netKeys = ['route', 'ping', 'speed', 'services'];
var catalog = {
	route: [_('Internet priority'), 1], ping: [_('Ping'), 1],
	speed: [_('Speed test'), 1], services: [_('Services'), 1],
	rsrp: ['RSRP', 1, 'dBm'], sinr: ['SINR', 1, 'dB'], rsrq: ['RSRQ', 1, 'dB'], rssi: ['RSSI', 1, 'dBm'],
	rscp: ['RSCP', 1, 'dBm'], ecio: ['Ec/Io', 1, 'dB'], temp: [_('Modem temperature'), 1, '°C'],
	quota: [_('SIM traffic limit'), 1], rates: [_('Current speed'), 1],
	traffic: [_('Traffic'), 1], time: [_('Connection time'), 1], chart: [_('Signal history'), 2],
	stack: [_('Smart stack'), 2], compare: [_('Compare readings'), 2],
	second: [_('Second modem'), 4], modems: [_('All modems'), 2], watchdog: [_('Watchdog and dialer'), 2],
	quality: [_('Internet quality'), 2], handover: [_('Cell changes'), 2], gps: [_('GPS'), 2],
	checks: [_('Ping history'), 2], timeline: [_('Connection timeline'), 4],
	ant: [_('Antennas'), 2], carriers: [_('Carriers'), 2], neighbors: [_('Neighbour cells'), 4],
	trial: [_('Compare LTE cells'), 4], ttl: [_('TTL fixing'), 2], reboot: [_('Restart modem'), 2],
	freq: [_('Frequency management'), 4], cell: [_('Cell / Signal Information'), 4], hist: [_('History'), 4]
};
var groupKeys = ['group1','group2','group3','group4'];
groupKeys.forEach(function(k,i) { catalog[k] = [_('Group') + ' ' + (i+1), 2]; });
var blockKeys = ['ttl', 'reboot', 'freq', 'cell', 'hist'];
var liveKeys = blockKeys.concat('neighbors', 'trial');
var autoKeys = ['ant', 'carriers'].concat(liveKeys);
var st;
function read(key, fallback) {
	try {
		var raw = window.localStorage.getItem(key);
		return raw == null ? fallback : JSON.parse(raw);
	} catch (e) { return null; }
}
function copy(rows) { return rows.map(function(row) { return row.slice(); }); }
function tileKind(key) {
	var match = /^(ping|services)-[a-z0-9]{1,48}$/.exec(key);
	return match ? match[1] : '';
}
function widgetLabel(key) { return tileKind(key) ? st.tiles[key].label : catalog[key][0]; }
function isNetwork(key) { return !!tileKind(key) || netKeys.indexOf(key) >= 0; }
// These panels use the router's connection and ping data even without a SIM
// or a modem. Only isNetwork() panels need a native netpri mount point.
function worksWithoutModem(key) { return isNetwork(key) || key === 'checks' || key === 'timeline' || key === 'quality'; }
function networkOnly() { return st.noModem || st.editNetwork; }
function canRender() {
	return st.board.isConnected && (st.rows.length || (st.noModem && docked()));
}
// A single set of capabilities drives the editor, preset preview, file
// import and saved-layout codec on both hosts. Widths are in quarters.
var meterStyles = ['ring','bars','value','smooth'];
var compactWidths = [0.5,1,2,4];
// Stable field positions on both hosts. Two and four fields, no duplicates.
function isGroup(k) { return /^group[1-4]$/.test(k); }
function validGroup(code) {
	return typeof code === 'string' && /^(r[a-k]{2}|[rgf][a-k]{4})$/.test(code) &&
		new Set(code.slice(1)).size === code.length - 1;
}
var rules = {
	route:{ widths:[1,2,4] }, speed:{ widths:[0.5,1,2,3,4] },
	services:{ widths:[1,2,4] },
	reading:{ styles:meterStyles.concat('delta') }, temp:{ styles:meterStyles },
	probe:{ styles:['histogram'] },
	quota:{ styles:['pace'] }, rates:{ modes:['scales','plot'] },
	ant:{ styles:meterStyles.concat('range'), fit:true },
	quality:{ widths:[1,2,4] }, handover:{ widths:[1,2,4] }, gps:{ widths:[0.5,1,2,4] },
	second:{ widths:[4] }, modems:{ widths:[1,2,4], styles:meterStyles }, watchdog:{ widths:[1,2,4] },
	checks:{ widths:[1,2,4], modes:['answers','delay'] }, timeline:{ widths:[2,4] },
	group:{ widths:[1,2,4] },
	carriers:{ styles:meterStyles, fit:true },
	table:{ styles:meterStyles },
	time:{ styles:['value'] },
	traffic:{ styles:['value'] }, chart:{ styles:['line'] },
	stack:{ modes:['signal','bands','temps','session','events','cycle','smart'] },
	compare:{ modes:['cells','aerials','rates','latency'] }
};
function widgetRules(key) {
	if (isGroup(key)) { return rules.group; }
	if (tileKind(key)) { return tileKind(key) === 'ping' ? rules.probe : {}; }
	if (/^(rsrp|sinr|rsrq|rssi|rscp|ecio)$/.test(key)) { return rules.reading; }
	if (/^(cell|neighbors|trial)$/.test(key)) { return rules.table; }
	return rules[key] || {};
}
function panelModes(key) { return widgetRules(key).modes || []; }
function styles(key) {
	var spec = widgetRules(key);
	if (key === 'compare' || key === 'rates') { return spec.modes.concat(spec.modes.map(function(k) { return k + 'fixed'; })); }
	return spec.styles || spec.modes || [];
}
function readoutStyle(key, choice) {
	if (choice) { return choice; }
	var selected = document.documentElement.dataset.tgMeter;
	// Compound widgets use their own saved presets. Resolve the common
	// appearance at render time without baking it into the layout.
	if (/^(ring|value|bars)$/.test(selected) && (key === 'rates' || key === 'quota')) { return selected; }
	return selected && selected !== 'auto' && styles(key).includes(selected) ? selected : '';
}
function sizes(key) {
	return widgetRules(key).widths || compactWidths;
}
function valid(rows) {
	var seen = {};
	return Array.isArray(rows) && rows.length > 0 && rows.every(function(row) {
		if (!Array.isArray(row) || typeof row[0] !== 'string' || seen[row[0]] ||
		    (row.length < 2 || row.length > 7) ||
		    (!Object.prototype.hasOwnProperty.call(catalog, row[0]) && !tileKind(row[0]))) { return false; }
		if (row[3] != null && ![0,1,2,3].includes(row[3])) { return false; }
		if (row[3] && (row[2] === 'half' || row[2] === 'compact')) { return false; }
		if (row[6] != null && (!['none','num','icon'].includes(row[6]) ||
		    !(tileKind(row[0]) || row[0] === 'route' || row[0] === 'speed'))) { return false; }
		// The mask contains only field positions, never modem readings.
		if (row[5] != null && (row[0] !== 'cell' || typeof row[5] !== 'string' ||
		    !/^[0-9a-f]{6}$/.test(row[5]) || row[5] === 'ffffff')) { return false; }
		if (row[4] != null && (row[4] !== true || !widgetRules(row[0]).fit)) { return false; }
		if (isGroup(row[0])) { if (!validGroup(row[2])) { return false; } }
		else if (row[2] && !(row[2] === 'half' ? row[1] === 0.5 && tileKind(row[0]) :
		    row[2] === 'compact' ? (row[0] === 'route' && row[1] === 1 || row[0] === 'speed' && row[1] === 0.5) :
		    row[2] === 'wide' ? row[0] === 'route' && row[1] === 1 : styles(row[0]).includes(row[2]))) { return false; }
		seen[row[0]] = true;
		return sizes(row[0]).indexOf(row[1]) >= 0;
	});
}
function el(tag, cls, text) {
	var n = document.createElement(tag);
	if (cls) { n.className = cls; }
	if (text != null) { n.textContent = text; }
	return n;
}
var marks = {
	gps:'M12 2v4m0 12v4M2 12h4m12 0h4M12 4a8 8 0 1 1 0 16 8 8 0 1 1 0-16M12 10a2 2 0 1 1 0 4 2 2 0 1 1 0-4',
	second:'M6 4h12v16H6zM9 8h6M9 12h6M9 16h1',
	range:'M3 6h18M3 17h18M7 3v6M16 14v6M12 3h7v6h-7zM5 14h6v6H5z',
	carriers: 'M3 19V9m6 10V4m6 15V7m6 12v-6',
	ttl: 'M7 3v18m-4-4 4 4 4-4M17 21V3m-4 4 4-4 4 4',
	hist: 'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2',
	chart: 'M3 3v18h18M6 15l4-6 4 4 7-9',
	stack: 'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
	compare: 'M3 17l5-9 5 5 8-9M3 21l6-5 5 3 7-6',
	close: 'M6 6l12 12M6 18L18 6',
	cell: 'M12 9v12m-4 0h8M8 6a6 6 0 0 0 0 8m8-8a6 6 0 0 1 0 8M5 3a10 10 0 0 0 0 14M19 3a10 10 0 0 1 0 14',
	neighbors: 'M5 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6M19 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6M12 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6M8 5h8M6 8l5 8m2 0 5-8',
	freq: 'M2 7h6m4 0h10M2 17h12m4 0h4M8 4h4v6H8zM14 14h4v6h-4z',
	trial: 'M3 7h17l-4-4m5 14H4l4 4M7 11v2m5-2v2m5-2v2',
	reboot: 'M4 10a8 8 0 1 1 1 6M4 4v6h6',
	details: 'M7 17 17 7M7 7h10v10',
	earlier: 'M20 12H4m7-7-7 7 7 7',
	later: 'M4 12h16m-7-7 7 7-7 7',
	hide: 'M3 3l18 18M6 6q-3 2-4 6 6 10 15 6M10 5Q17 4 22 12l-3 4M9 10a3 3 0 0 0 5 5',
	undo: 'M9 5l-6 6 6 6M3 11h11a6 6 0 0 1 6 6v2',
	auto: 'M2 5h8v6H2zM14 5h8v6h-8zM2 15h20v4H2z',
	histogram: 'M3 20V14M7.5 20V8M12 20V13M16.5 20V4M21 20V11',
	delta: 'M3 13h3m5 0h3m5 0h2M3 18l5-3 4 2 6-11h3',
	pace: 'M3 9h18v6H3zM15 5v14M6 12h5',
	ring: 'M12 3a9 9 0 1 1-9 9M3.55 8.9l.2-.5m1.9-2.8.4-.35m2.8-1.6.5-.15',
	smooth: 'M3 10h18v4H3z',
	bars: 'M3 18v-4h3v4zM10.5 18V9h3v9zM18 18V4h3v14z',
	value: 'M2 9l2-2v10M8 9q0-2 2-2c6 0 1 6-2 10h5M17 7h5l-4 4c6-1 5 8-1 6',
	line: 'M2 17l6-9 6 5 8-10',
	ping: 'M2 12h5l3-9 4 18 3-9h5',
	speed: 'M4 19a10 10 0 1 1 16 0M12 14l5-6M12 13a1 1 0 1 1 0 2 1 1 0 0 1 0-2',
	services: 'M3 5h18v5H3zM3 14h18v5H3zM6 7h1m-1 9h1',
	widgets: 'M3 6h9m5 0h4M3 17h4m5 0h9M12 4h5v4h-5zM7 15h5v4H7z'
};
function icon(key) {
	var ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg');
	svg.setAttribute('class', 'tg-db-icon');
	svg.setAttribute('viewBox', '0 0 24 24');
	svg.setAttribute('aria-hidden', 'true');
	var path = document.createElementNS(ns, 'path');
	path.setAttribute('d', marks[key]);
	svg.appendChild(path);
	return svg;
}
function button(label, fn, title, pressed) {
	var b = el('button', 'tg-db-action', label);
	b.type = 'button';
	b.onclick = function(e) { e.preventDefault(); e.stopPropagation(); fn(); };
	if (title) { b.title = title; b.setAttribute('aria-label', title); }
	if (pressed != null) { b.setAttribute('aria-pressed', String(pressed)); }
	return b;
}
function text(n, str) {
	str = String(str);
	if (n.textContent !== str) { n.textContent = str; }
}
function num(v) {
	var n = parseFloat(v);
	return isFinite(n) ? n : null;
}
function fmt(v) { return v == null ? '—' : String(Math.round(v * 10) / 10).replace(/^-/, '−'); }
function bandOf(raw) {
	var value = mutil.caSplitBand(raw).band;
	return /^(?:[Bn]\d+|GSM \d+)(?:\s|$|\()/i.test(value) ? value.split(' (')[0] : '';
}
function carriers(j, unmeasured) {
	var result = [];
	for (var i = 0; i <= 4; i++) {
		var p = i ? 's' + i : '', raw = j[(p || 'p') + 'band'];
		if (i && !mutil.cellVal(raw)) { continue; }
		if (i && /deactiv|inactiv/i.test(j[p + 'state'] || '')) { continue; }
		var row = { id: i, band: bandOf(raw), pci: num(j[p + 'pci']), channel: num(j[p + 'earfcn']),
			width: num(mutil.caSplitBand(raw).bw || (i ? '' : j.bandwidth)), data: {} };
		['rsrp', 'sinr', 'rsrq', 'rssi', 'rscp', 'ecio'].forEach(function(k) { row.data[k] = num(j[p + k]); });
		if (unmeasured(j[p + 'sinr'], j[p + 'rsrq'])) { row.data.sinr = null; }
		row.rx0 = j.backend === 'fg360' || j.thermal_family === 'fg360';
		row.reading = j._chains && j._chains[i];
		row.ports = row.reading ? row.reading.ports : '';
		row.rat = /^n\d/.test(row.band) ? 'nr' : mutil.qualRat(j.mode);
		if (row.rat === 'nr' && /^B\d/.test(row.band)) { row.rat = 'lte'; }
		result.push(row);
	}
	return result;
}
function name(c) { return (c.id ? 'SCC ' + c.id : 'PCC') + (c.band ? ' · ' + c.band : ''); }
function available(c) {
	return Object.keys(c.data).filter(function(k) { return c.data[k] != null; });
}
function appendPoint(traces, key, v) {
	if (v == null) { delete traces[key]; return; }
	var list = traces[key] || (traces[key] = []);
	list.push(v);
	if (list.length > 60) { list.shift(); }
}
// Keep small changes in proportion, as in History. Traffic starts at zero.
function graphTrace(values, x, mini, rate, bounds) {
	if (!values || values.length < 2) { return ''; }
	var low = rate ? 0 : Math.min.apply(null, values), high = Math.max.apply(null, values);
	if (bounds) { low = bounds[0]; high = bounds[1]; }
	var center = (low + high) / 2;
	var span = rate ? (high || 1) : Math.max(high - low, 6);
	var last = values.length - 1, line = '', prevX, prevY;
	function at(i) { return x ? x[i] : i * 100 / last; }
	function point(px, py) { return px.toFixed(2) + ',' + py.toFixed(2); }
	function add(px, value) {
		var py = rate ? 24 - value * 20 / span : 14 - (value - center) * 20 / span;
		// The same midpoint curves as Statistics, with the original endpoints.
		if (!line) { line = 'M' + point(px, py); }
		else { line += 'Q' + point(prevX, prevY) + ' ' + point((prevX + px) / 2, (prevY + py) / 2); }
		prevX = px;
		prevY = py;
	}
	add(0, values[0]);
	// Live samples can share a few pixels after a sparse background interval.
	// Only group the preview. Keep brief traffic bursts at their actual time.
	for (var i = 1; i < last;) {
		var start = i, peak = i, time = at(i), total = values[i];
		var until = time + 5 / (mini || 1); // Preserve more detail in wider charts.
		i++;
		while (mini && i < last && at(i) < until) {
			if (values[i] > values[peak]) { peak = i; }
			time += at(i);
			total += values[i];
			i++;
		}
		if (rate) { add(at(peak), values[peak]); }
		else { add(time / (i - start), total / (i - start)); }
	}
	add(100, values[last]);
	return line + 'L' + point(prevX, prevY);
}
function graph(mini) {
	var ns = 'http://www.w3.org/2000/svg';
	var svg = document.createElementNS(ns, 'svg');
	svg.setAttribute('viewBox', '0 0 100 28');
	svg.setAttribute('preserveAspectRatio', 'none');
	svg.setAttribute('aria-hidden', 'true');
	var line = document.createElementNS(ns, 'path');
	line.setAttribute('class', 'tg-db-curve');
	line.setAttribute('vector-effect', 'non-scaling-stroke');
	svg.appendChild(line);
	var shade = document.createElementNS(ns, 'path');
	shade.setAttribute('class', 'tg-db-area');
	shade.setAttribute('fill', 'currentColor');
	shade.setAttribute('opacity', '.10');
	shade.setAttribute('stroke', 'none');
	svg.appendChild(shade);
	if (mini) {
		svg.dataset.density = String(mini);
		line.setAttribute('stroke-linecap', 'butt');
	}
	return svg;
}
function paintGraph(svg, list, x, rate, bounds) {
	var line = graphTrace(list, x, Number(svg.dataset.density) || 0, rate, bounds);
	if (svg.firstChild.getAttribute('d') === line) { return; }
	svg.firstChild.setAttribute('d', line);
	svg.children[1].setAttribute('d', line ? line + 'L100,28L0,28Z' : '');
}
function updateColors(n, k, v, c) {
	var level = v == null ? null : mutil.qualLevel(k, v, c.rat, c.data.rsrq);
	n.dataset.level = level == null ? '' : String(level);
	return level == null ? '' : networkcard.qualLabel(level, _);
}
function active() { return st.rows.filter(function(c) { return c.id === st.selected; })[0] || st.rows[0]; }
function pinned(key) {
	return !st.edit && st.widgets.has(key);
}
function choose(key, row) {
	st.measure = key;
	st.selected = row;
	st.userSelection = true;
	paint();
}
// The device charts span cell handovers. A new modem or SIM starts a new
// series. Keep these samples in RAM only, independently of the widget layout.
function bytes(value) {
	var m = /^(\d+(?:[.,]\d+)?)\s*([KMGT]?)(i?)B$/.exec(String(value || '').trim());
	if (!m) { return null; }
	return Number(m[1].replace(',', '.')) * Math.pow(m[3] ? 1024 : 1000, 'KMGT'.indexOf(m[2] || '-') + 1);
}
function counter(j, key) {
	var raw = j[key + '_bytes'];
	return bytes(/^\d+$/.test(raw) ? raw + ' B' : j[key]);
}
function deviceSample(j) {
	var key = [j.path, j.usb_generation, j.modem, j.simslot, j.imsi, j.iccid, j.sim_state].join('|');
	if (st.device !== key) {
		st.cells = null; st.overview = null; st.device = key; st.quota = null; st.samples = []; st.events = []; st.snapshot = null;
		st.routeLog = [];
		watchChecks(false);
	}
	var samples = st.samples, now = Date.now() / 1000;
	var t = now - Math.max(0, num(j.age) || 0);
	var last = samples[samples.length - 1];
	if (last && t - last[0] < 3) { return; }
	samples.push([t, st.temp, counter(j, 'rx'), counter(j, 'tx'), st.time]);
	while (samples.length > 240 || samples[0][0] < now - 600) { samples.shift(); }
}
function deviceSeed(rows) {
	if (!rows || !rows.length || !st.samples.length) { return; }
	// Keep the newer of overlapping live and background samples.
	var combined = st.samples.slice(), now = Date.now() / 1000;
	rows.slice(-260).forEach(function(r) {
		if (!Array.isArray(r) || !Number.isFinite(r[0]) || r[0] < 0 || r[0] > 600) { return; }
		var d = r[9];
		if (!Array.isArray(d) || d.length !== 4) { return; }
		combined.push([now - r[0], num(d[0]), bytes(d[1]), bytes(d[2]), num(d[3])]);
	});
	combined.sort(function(a, b) { return b[0] - a[0]; });
	var recent = [];
	combined.forEach(function(row) {
		if (!recent.length || recent[recent.length - 1][0] - row[0] >= 3) { recent.push(row); }
	});
	st.samples = recent.slice(0, 240).reverse();
}
function deviceSeries(column, samples) {
	samples = samples || st.samples;
	var values = [], x = [];
	var next = null;
	for (var i = samples.length - 1; i >= 0; i--) {
		var row = samples[i];
		if (row[column] == null) { break; }
		if (column === 1) {
			values.push(row[column]);
		} else if (next) {
			// A traffic total is not a speed. Derive a rate for each measured
			// interval, stopping at a counter reset or a new connection.
			var elapsed = next[0] - row[0];
			if (elapsed <= 0 ||
			    (next[3] != null && row[3] != null && next[3] < row[3]) ||
			    (next[2] != null && row[2] != null && next[2] < row[2]) ||
			    (next[4] != null && row[4] != null && next[4] < row[4])) { break; }
			values.push((next[column] - row[column]) / elapsed);
		}
		x.push(row[0]);
		next = row;
	}
	// The first interval has two endpoints but only one measured rate.
	if (column !== 1 && values.length) { values.push(values[values.length - 1]); }
	return { values:values.reverse(), times:x.reverse() };
}
function deviceGraph(svg, column) {
	var line = deviceSeries(column), x = line.times;
	if (x.length > 1) {
		var first = x[0], span = x[x.length - 1] - first;
		x = x.map(function(t) { return (t - first) * 100 / span; });
	}
	paintGraph(svg, line.values, x, column !== 1);
	return line.values;
}
// Reuse the same three readings for charts, signal, temperature and ping.
function readings(node, series) {
	var values = (series || []).filter(function(n) { return n != null && isFinite(n); });
	node.hidden = values.length < 2;
	if (node.hidden) { node.textContent = ''; return; }
	var avg = values.reduce(function(sum, n) { return sum + Number(n); }, 0) / values.length;
	if (!node.childElementCount) {
		[_('Minimum'), _('Average'), _('Maximum')].forEach(function(label) {
			var item = el('small', '', label + ' ');
			item.appendChild(el('b'));
			node.appendChild(item);
		});
	}
	[Math.min.apply(null, values), avg, Math.max.apply(null, values)].forEach(function(value, i) {
		text(node.children[i].lastChild, fmt(value));
	});
}
function durationParts() {
	var parts = el('div', 'tg-db-duration');
	[_('Days'), _('Hours'), _('Minutes'), _('Seconds')].forEach(function(label) {
		var part = el('span');
		part.append(el('b'), el('small', '', label));
		parts.appendChild(part);
	});
	return parts;
}
function columnTrack(style) {
	var track = el('div', 'tg-db-column');
	track.setAttribute('aria-hidden', 'true');
	if (style !== 'bars') { track.appendChild(el('span')); }
	return track;
}
function fillColumn(track, pct, style) {
	if (style === 'bars') { networkcard.fillSegments(track, pct, 10); }
	else { track.firstChild.style.height = (pct == null ? 0 : Math.min(100, Math.max(2, pct))) + '%'; }
}
// Reference samples belong to the current serving cell and this page only.
function referenceWidget(key, size) {
	var node = el('div', 'tg-db-instrument tg-db-reference'), head = el('div','tg-db-line');
	var number = el('strong'), change = el('b','tg-db-difference'), base = el('small');
	var readout = el('div','tg-db-values'), track = el('div','tg-db-baseline'), fill = el('i');
	var plot = size > 0.5 ? graph(size) : null, guide;
	var mark = button('', function() {
		if (st.references[key] != null) { delete st.references[key]; }
		else if (st.rows[0].data[key] != null) { st.references[key] = st.rows[0].data[key]; }
		draw();
	});
	var heading = pinned('chart') ? button(catalog[key][0], function() { choose(key, 0); }, _('Signal history')) :
		el('b','',catalog[key][0]);
	head.append(heading, change);
	readout.append(number, el('small','',catalog[key][2]));
	if (plot) {
		guide = document.createElementNS(plot.namespaceURI, 'path');
		guide.setAttribute('class','tg-db-guide');
		plot.appendChild(guide);
	} else { track.appendChild(fill); }
	node.append(head, readout, plot || track, base, mark);
	function draw() {
		var c = st.rows[0], v = c.data[key], ref = st.references[key], delta = ref == null || v == null ? null : v - ref;
		text(number, fmt(v));
		text(mark, ref == null ? _('Set reference') : _('Reset'));
		mark.disabled = v == null && ref == null;
		text(base, ref == null ? '' : fmt(ref) + ' ' + catalog[key][2]);
		text(change, delta == null ? '' : (delta > 0 ? '+' : '') + fmt(delta) + ' dB');
		change.dataset.sign = delta > 0 ? 'gain' : delta < 0 ? 'loss' : '';
		var trace = c.traces && c.traces[key], series = trace ? trace.values : c.history[key] || [];
		if (plot && series.length >= 2 && v != null) {
			var low = Math.min.apply(null, series), high = Math.max.apply(null, series);
			if (ref != null) { low = Math.min(low, ref); high = Math.max(high, ref); }
			var y = 14 - (ref - (low + high) / 2) * 20 / Math.max(high - low, 6);
			guide.setAttribute('d',ref == null ? '' : 'M0,' + y + 'h100');
			paintGraph(plot, series, trace && trace.x, false, [low,high]);
		} else if (plot) {
			guide.setAttribute('d','');
			paintGraph(plot,[]);
		} else {
			var span = Math.min(50, Math.abs(delta) * 5);
			fill.style.width = span + '%';
			fill.style.left = (delta < 0 ? 50 - span : 50) + '%';
			fill.dataset.sign = change.dataset.sign;
		}
	}
	return {node:node, reference:true, paint:draw};
}

// Use the same counters as Traffic. Both directions share the same scale,
// including after a burst. Counter resets interrupt the series.
function rateWidget(style) {
	var node = el('div','tg-db-instrument tg-db-rates'), scale = el('small');
	var plot = /^plot/.test(style), fixed = /fixed$/.test(style);
	var holder = el('div','tg-db-rate-lines'), previous, latest;
	node.append(el('b','',_('Speed')), holder, scale);
	var meters = [0,1].map(function(i) {
		var line = el('div','tg-db-rate'), value = el('strong');
		var meter = plot ? graph(1) : el('div','tg-db-baseline');
		if (style === 'ring') { meter.className = 'tg-db-orbit'; }
		else if (style === 'bars') { meter.className = 'tg-db-segments'; }
		else if (style === 'value') { meter.hidden = true; }
		else if (!plot) { meter.appendChild(el('i')); }
		line.append(value, meter); holder.appendChild(line);
		value.title = i ? _('Sent') : _('Received');
		return {value:value, meter:meter};
	});
	return {node:node, paint:function() {
		if (previous === st.samples && latest === st.samples[st.samples.length - 1]) { return; }
		previous = st.samples;
		latest = st.samples[st.samples.length - 1];
		var lines = compareLines('rates'), peak = fixed ? 10 : 0;
		lines.forEach(function(line) {
			if (line.values.length) { peak = Math.max(peak, Math.max.apply(null,line.values)); }
		});
		var max = peak ? Math.ceil(peak * 10) / 10 : 1;
		lines.forEach(function(line,i) {
			var values = line.values, last = values[values.length - 1], meter = meters[i];
			text(meter.value, (i ? '↑ ' : '↓ ') + (last > 0 && last < 0.05 ? '<0.1' : fmt(last)));
			if (plot) {
				var start = line.times[0], span = line.times[line.times.length-1] - start;
				paintGraph(meter.meter,values,line.times.map(function(t) { return 100 * (t - start) / span; }),true,[0,max]);
			} else {
				var pct = last == null ? 0 : last * 100 / max;
				if (style === 'ring') { meter.meter.style.setProperty('--reading',pct+'%'); }
				else if (style === 'bars') { networkcard.fillSegments(meter.meter,pct,16); }
				else if (style !== 'value') { meter.meter.firstChild.style.width = pct + '%'; }
			}
		});
		text(scale, (style !== 'value' && lines.some(function(l) { return l.values.length; }) ? '0–' + fmt(max) + ' ' : '') + _('Mbps'));
	}};
}

// Statistics and the Network page use one plan per SIM. Web keys are
// pseudonymous. Never guess which of several SIMs owns a traffic record.
function quotaWidget(style) {
	var node = el('div','tg-db-instrument tg-db-plan'), note = el('small');
	var title = el('a','',_('SIM traffic limit')), dial = el('div','tg-db-budget');
	var usage = el('span'), period = el('span'), percent = el('strong');
	var info = el('div','tg-db-plan-info');
	title.href = L.url('admin/modem/5gmodem/stats') + '#traffic-table';
	info.append(usage, period);
	dial.appendChild(percent);
	var gauge;
	if (style === 'bars') {
		gauge = el('div','tg-db-segments');
		dial.appendChild(gauge);
	}
	if (gauge || style === 'value') { dial.classList.add('tg-db-plain'); }
	if (style === 'pace') { dial.classList.add('tg-db-pace'); }
	var setup = el('a','tg-db-quota-setup',_('Set limit'));
	setup.href = title.href;
	node.append(title, dial, info, note, setup);
	function display(data, plan, days, day) {
		var valid = data && Number.isFinite(data.used) && data.used >= 0;
		dial.hidden = info.hidden = !valid;
		note.hidden = !!valid || !plan;
		setup.hidden = !!plan;
		if (!valid) {
			text(note, data && data.loading ? _('Loading…') : _('No data'));
			text(percent,''); text(usage,''); text(period,'');
			dial.style.removeProperty('--used');
			dial.style.removeProperty('--elapsed');
			dial.classList.remove('tg-db-warning');
			return;
		}
		var used = data.used / 1e9, pct = 100 * used / plan[0];
		text(percent, Math.round(pct) + '%');
		if (gauge) { networkcard.fillSegments(gauge,pct,16); }
		dial.style.setProperty('--used', Math.min(100,pct) + '%');
		dial.style.setProperty('--elapsed', (100 * day / days) + '%');
		dial.classList.toggle('tg-db-warning', pct >= +plan[2]);
		text(usage, +used.toFixed(2) + ' / ' + plan[0] + ' ' + _('GB'));
		text(period, _('Day') + ' ' + day + ' / ' + days);
	}
	return {node:node, paint:function() { readPlan(display); }};
}
function readPlan(display) {
	var j = st.radio, icc = String(j.iccid || '').replace(/[\s-]/g,'');
	var key = j.traffic_key || (/^\d{15,22}$/.test(icc) ? 'sim-' + icc : '');
	if (!/^sim-[a-f0-9]{15,22}$/.test(key) || j.sim_state === 'absent' || +j.waiting_sim ||
	    uci.get('5gmodem','@5gmodem[0]','show_stats') === '0') {
		display(null, true); return;
	}
	var plan = String(uci.get('5gmodem','@5gmodem[0]',mutil.quotaOption(key)) || '').split(' ');
	var first = +plan[1];
	if (!(+plan[0] > 0) || !Number.isInteger(first) || first < 1 || first > 28) { display(null); return; }
	var now = new Date(), start = mutil.cycleStart(now,first);
	var days = new Date(start.getFullYear(), start.getMonth() + 1, 0).getDate();
	var day = now.getDate() - first + 1 + (now.getDate() < first ? days : 0);
	var owner = st, entry = owner.quota;
	if (!entry || entry.key !== key || entry.start !== +start || now - entry.at >= 60000) {
		entry = owner.quota = {key:key,start:+start,at:+now,loading:true};
		fs.exec_direct('/usr/share/5gmodem/stats.sh', ['traffic']).then(function(out) {
			if (owner !== st || owner.quota !== entry) { return; }
			var data = JSON.parse(out);
			if (data && Object.keys(data).some(function(k) { return k.split('|')[0] === key; })) {
				entry.used = mutil.cycleBytes(data,key,now,first);
			}
		}).catch(function() {}).then(function() {
			if (owner !== st || owner.quota !== entry || !owner.rows.length) { return; }
			entry.loading = false;
			owner.cards.forEach(function(w) { if (w.key === 'quota' || w.key === 'stack') { paintWidget(w); } });
		});
	}
	display(entry,plan,days,day);
}
function metric(key, size, style) {
	var group = catalog[key], live = ['time', 'traffic', 'temp'].indexOf(key) < 0;
	var card = live && pinned('chart') ? button('', function() { choose(key, 0); }, group[0] + ' · ' + _('Signal history')) : el('div');
	card.className = 'tg-db-value';
	var head = el('div', 'tg-db-line'), label = el('small'), number = el('strong'), unit = el('small', '', group[2]);
	var bottom = el('div', 'tg-db-read');
	var spark = size === 0.5 || key === 'time' || style === 'value' || (style && size === 1) ? null : graph(size);
	var title = el('b', '', size === 0.5 && key === 'temp' ? _('Temperature') : group[0]);
	if (title.textContent !== group[0]) { title.title = group[0]; }
	head.append(title, label);
	var upload, duration, dial, bar;
	if (style === 'ring') {
		dial = el('div', 'tg-db-dial');
		dial.append(number, unit);
		bottom.appendChild(dial);
	} else { bottom.append(number, unit); }
	if (key === 'time' && size >= 2 && style !== 'value') {
		duration = durationParts();
		bottom.appendChild(duration);
	}
	if (key === 'traffic') {
		number.dataset.caption = _('Received');
		unit.dataset.caption = _('Sent');
		card.classList.add('tg-db-traffic');
		if (spark) {
			upload = graph(size);
			bottom.replaceChildren(number, spark, unit, upload);
		}
	} else if (spark) { bottom.appendChild(spark); }
	var column = size === 0.5 && (live || key === 'temp') && (!style || style === 'bars') ? columnTrack(style) : null;
	card.append(head, bottom);
	if (column) { card.appendChild(column); }
	if (style === 'bars' && !column) {
		bar = el('div', 'tg-db-segments');
		bar.setAttribute('aria-hidden', 'true');
		card.appendChild(bar);
	}
	var hint = { rsrp: _('Reference signal power'), sinr: _('Signal to noise and interference'),
		rsrq: _('Signal quality'), rssi: _('Receive level'), rscp: _('Signal level'), ecio: _('Signal quality') };
	var stats;
	if ((live || key === 'temp') && size >= 2 && spark) {
		stats = el('div', 'tg-db-stats');
		card.appendChild(stats);
	}
	if (hint[key]) { card.appendChild(el('small', 'tg-db-caption', hint[key])); }
	function reading(value) {
		var str = fmt(value);
		if (style === 'value' && number.dataset.length !== String(str.length)) {
			number.dataset.length = str.length;
		}
		text(number, str);
		unit.hidden = value == null;
	}
	return { node: card, paint: function(c) {
		var v = c.data[key];
		if (dial || bar || column) {
			// Share the radio's quality scale. Temperature uses degrees Celsius.
			var pct = live ? mutil.qualPct(key, v, c.rat, c.data.rsrq) : st.temp;
			if (column) { fillColumn(column, pct, style); }
			else if (bar) { networkcard.fillSegments(bar, pct, 20); }
			else { dial.style.setProperty('--reading', (pct == null ? 0 : Math.max(0, Math.min(100, pct))) + '%'); }
		}
		if (live) {
			reading(v);
			text(label, updateColors(card, key, v, c));
			if (spark) {
				var trace = c.traces && c.traces[key];
				var series = trace ? trace.values : c.history[key];
				paintGraph(spark, series, trace && trace.x);
				if (stats) { readings(stats, series); }
			}
			card.disabled = v == null;
		} else if (key === 'temp') {
			reading(st.temp);
			if (spark) {
				var temperatures = deviceGraph(spark, 1);
				if (stats) { readings(stats, temperatures); }
			}
		} else if (key === 'time') {
			text(number, st.time != null ? networkcard.formatDuration(st.time) : '—');
			if (duration) {
				duration.hidden = st.time == null;
				if (!duration.hidden) {
					[86400, 3600, 60, 1].forEach(function(divisor, i) {
						var n = Math.floor(st.time / divisor);
						text(duration.children[i].firstChild, i ? n % (i === 1 ? 24 : 60) : n);
					});
				}
			}
		} else {
			text(number, '↓ ' + st.rx); text(unit, '↑ ' + st.tx);
			if (spark) {
				deviceGraph(spark, 2);
				deviceGraph(upload, 3);
			}
		}
	} };
}
// Field codes are part of the portable format. Keep the existing positions.
var groupFields = ['rsrp','sinr','rsrq','rssi','temp','csq','down','up','ping','rscp','ecio'];
function fieldInfo(key) {
	if (key === 'temp') { return [_('Temperature'),'°C']; }
	if (key === 'down' || key === 'up') { return [key === 'down' ? '↓' : '↑', _('Mbps')]; }
	if (key === 'ping') { return [_('Ping'),_('ms')]; }
	if (key === 'csq') { return ['CSQ','/31']; }
	return [catalog[key][0],catalog[key][2]];
}
function groupReading(key,c) {
	var value, series = [], trace, pct, source;
	if (key === 'temp' || key === 'up' || key === 'down') {
		var d = deviceSeries(key === 'temp' ? 1 : key === 'down' ? 2 : 3);
		series = d.values.map(function(n) { return key === 'temp' ? n : n/125000; });
		value = key === 'temp' ? st.temp : series[series.length-1];
		if (key === 'temp') { pct = value; }
	} else if (key === 'ping') {
		var first = compareLines('latency')[0];
		if (first) { series = first.values; value = first.current; source = first.label; }
	} else if (key === 'csq') {
		value = num(st.radio.csq);
		if (value < 0 || value > 31) { value = null; }
		pct = value == null ? null : value * 100 / 31;
	} else {
		value = c.data[key];
		trace = c.traces && c.traces[key];
		series = trace ? trace.values : c.history[key] || [];
		if (value != null) { pct = mutil.qualPct(key,value,c.rat,c.data.rsrq); }
		source = name(c);
	}
	return { value:value, series:series, x:trace && trace.x, pct:pct, source:source };
}
function groupWidget(row) {
	var node = el('div','tg-db-combo'), head = el('div','tg-db-line'), choices = el('div','tg-db-options');
	var grid = el('div','tg-db-combo-fields'), legend = el('div','tg-db-line'), title = el('b'), bounds = el('small');
	var plot = graph(), empty = el('small'), selected = 0, signature, carrier = 0;
	var keys = Array.from(row[2].slice(1),function(ch) { return groupFields[ch.charCodeAt(0)-97]; });
	var onlySignal = keys.every(function(k) { return k in st.rows[0].data; });
	var hasCarrierFields = keys.some(function(k) { return k in st.rows[0].data; });
	head.append(el('b','',onlySignal ? _('Signal') : widgetLabel(row[0])),choices);
	grid.dataset.format = row[2][0];
	grid.dataset.count = keys.length;
	legend.append(title,bounds);
	node.append(head,grid,legend,plot,empty);
	var meter = document.documentElement.dataset.tgMeter;
	var cells = keys.map(function(k,i) {
		var info = fieldInfo(k), b = button('',function() { selected = i; paint(); });
		var number = el('strong'), track = el('span','tg-db-meter'), value = el('span','tg-db-reading');
		b.classList.add('tg-db-choice');
		if (meter === 'ring') { track.className = 'tg-db-orbit'; }
		else if (meter !== 'bars' && meter !== 'value') { track.appendChild(el('i')); }
		value.append(number,el('small','',info[1]));
		b.append(el('span','',info[0]),value);
		if (meter === 'ring') { value.prepend(track); }
		else if (meter !== 'value') { b.appendChild(track); }
		grid.appendChild(b);
		return { node:b, number:number, track:track };
	});
	function paint() {
		var c = st.rows.find(function(r) { return carrier === r.id; }) || st.rows[0];
		carrier = c.id;
		var next = st.rows.map(name).join(',');
		if (next !== signature) {
			signature = next;
			choices.hidden = !hasCarrierFields || st.rows.length < 2;
			choices.replaceChildren();
			if (!choices.hidden) {
				st.rows.forEach(function(r) {
					var b = button((r.id ? 'SCC' + r.id : 'PCC') + (r.band ? ' ' + r.band : ''),
						function() { carrier = r.id; paint(); });
					b.dataset.slot = r.id;
					choices.appendChild(b);
				});
			}
		}
		Array.from(choices.children).forEach(function(b) { b.setAttribute('aria-pressed',String(+b.dataset.slot === carrier)); });
		cells.forEach(function(cell,i) {
			var key = keys[i], reading = groupReading(key,c), v = reading.value;
			text(cell.number,fmt(v));
			cell.node.setAttribute('aria-pressed',String(selected === i));
			if (key in c.data) { updateColors(cell.node,key,v,c); }
			cell.track.hidden = meter === 'value' || reading.pct == null;
			var fill = Math.max(0,Math.min(100,reading.pct || 0)) + '%';
			if (meter === 'bars') { networkcard.fillSegments(cell.track,reading.pct,10); }
			else if (meter === 'ring') { cell.track.style.setProperty('--reading',fill); }
			else if (meter !== 'value') { cell.track.firstChild.style.width = fill; }
			if (selected !== i) { return; }
			var info = fieldInfo(key), series = reading.series;
			title.classList.toggle('tg-private-field',key === 'ping');
			text(title,info[0] + (reading.source ? ' · ' + reading.source : ''));
			text(bounds,series.length > 1 ? fmt(Math.min.apply(null,series)) + ' … ' + fmt(Math.max.apply(null,series)) + ' ' + info[1] : '');
			plot.style.display = series.length > 1 ? '' : 'none';
			empty.hidden = series.length > 1;
			text(empty, v == null ? _('No data') : fmt(v) + ' ' + info[1]);
			paintGraph(plot,series,reading.x,key === 'up' || key === 'down' || key === 'ping');
		});
	}
	return {node:node,paint:paint};
}

function groupEditor(row,dialog) {
	var options = el('div','tg-db-options'), inputs = el('div','tg-db-slots');
	var modes = ['r2','r','g','f'], labels = [_('Pair'),_('Row'),_('Grid'),_('Focus')];
	var codes = row[2].slice(1).split(''), mode = codes.length === 2 ? 'r2' : row[2][0];
	function change() {
		remember();
		row[2] = mode[0] + codes.slice(0,mode === 'r2' ? 2 : 4).join('');
		Array.from(options.children).forEach(function(b,i) { b.setAttribute('aria-pressed',String(mode === modes[i])); });
		Array.from(inputs.children).forEach(function(s,i) { s.hidden = i > 1 && mode === 'r2'; s.value = codes[i]; });
		build();
	}
	modes.forEach(function(id,i) {
		options.appendChild(button(labels[i],function() { if (mode !== id) { mode = id; change(); } },null,mode === id));
	});
	'abcd'.split('').forEach(function(ch) { if (codes.length < 4 && !codes.includes(ch)) { codes.push(ch); } });
	codes.forEach(function(ch,i) {
		var pick = el('select');
		pick.setAttribute('aria-label',_('Field')+' '+(i+1));
		groupFields.forEach(function(k,index) {
			var label = k === 'down' ? _('Received') : k === 'up' ? _('Sent') : fieldInfo(k)[0];
			pick.add(new Option(label,String.fromCharCode(97+index)));
		});
		pick.value = ch;
		pick.hidden = mode === 'r2' && i >= 2;
		pick.onchange = function() {
			var other = codes.indexOf(pick.value);
			if (other !== -1) { codes[other] = codes[i]; }
			codes[i] = pick.value;
			change();
		};
		inputs.appendChild(pick);
	});
	dialog.group(_('Layout'),options);
	dialog.group(_('Fields'),inputs);
}

function chart() {
	var box = el('div', 'tg-db-chart'), title = el('b'), options = el('div', 'tg-db-options'), plot = graph();
	var value = el('strong'), info = el('div', 'tg-db-stats'), signature = null;
	box.append(title, options, value, plot, info);
	return { node: box, paint: function(c) {
		var keys = available(c);
		var chosen = keys.indexOf(st.measure) >= 0 ? st.measure : keys[0];
		var sig = [c.id, keys, chosen].join('|');
		text(title, (chosen ? catalog[chosen][0] + ', ' + catalog[chosen][2] : _('Signal history')) + ' · ' + name(c));
		if (signature !== sig) {
			signature = sig;
			options.textContent = '';
			keys.forEach(function(k) {
				options.appendChild(button(catalog[k][0], function() { choose(k, c.id); }, null, chosen === k));
			});
		}
		var trace = c.traces && c.traces[chosen];
		var series = trace ? trace.values : c.history[chosen] || [];
		text(value, chosen ? fmt(c.data[chosen]) + ' ' + catalog[chosen][2] : '—');
		readings(info, series);
		if (!info.hidden) {
			var count = info.children[3];
			if (!count) {
				count = el('small', '', _('Samples') + ' ');
				count.appendChild(el('b'));
				info.appendChild(count);
			}
			text(count.lastChild, series.length);
		}
		paintGraph(plot, series, trace && trace.x);
	} };
}
function hasCarrier(c) { return !!c.band || c.channel != null; }
function hasChains(c) { return !!c.ports; }
function hasAntennas() {
	return st.rows.some(hasChains) || !!(st.rxLine && st.rxLine.style.display !== 'none' && st.rxLine.textContent);
}
function channelName(c) {
	return ({ nr: 'NR-ARFCN', umts: 'UARFCN', gsm: 'ARFCN' })[c.rat] || 'EARFCN';
}
function carrierField(label, value, privateValue) {
	var field = el('span', 'tg-db-field');
	field.append(el('small', 'tg-db-field-label', label), el('span', privateValue ? 'tg-private-field' : '', value));
	return field;
}
function carrierMeter(c, key, style) {
	var v = c.data[key], item = carrierField(catalog[key][0] + ', ' + catalog[key][2], fmt(v));
	var track = el('span', 'tg-db-meter');
	track.setAttribute('data-tg-reading', fmt(v));
	updateColors(item, key, v, c);
	var pct = v == null ? null : mutil.qualPct(key, v, c.rat, c.data.rsrq);
	if (style === 'bars') { networkcard.fillSegments(track, pct, 20); }
	else if (style === 'ring') {
		track.className = 'tg-db-orbit';
		track.hidden = pct == null;
		track.style.setProperty('--reading',(pct || 0)+'%');
	}
	else if (pct != null) { track.appendChild(el('i')).style.width = pct + '%'; }
	item.appendChild(track);
	return item;
}
// History, band markers and antenna selection use only reported active carriers.
// The radio widget also displays inactive components and labelled measurements
// from matching neighbours, without turning them into selectable carriers.
function radioRows(activeRows, components) {
	if (!components) { return activeRows; }
	var rows = [];
	for (var i = 0; i <= 4; i++) {
		var cc = components[i ? 'SCC' + i : 'PCC'];
		var live = activeRows.find(function(r) { return r.id === i; });
		if (!cc && !live) { continue; }
		if (!cc) { rows.push(live); continue; }
		var row = Object.assign({}, live || { id: i, rat: cc.rat, passive: true }, {
			band: cc.band || (live && live.band) || '', width: num(cc.bw),
			pci: num(cc.pci), channel: num(cc.earfcn), info: cc,
			data: Object.assign({}, live && live.data)
		});
		['rsrp','rsrq','rssi','sinr'].forEach(function(k) {
			if (!live || (cc.neighbor_metrics || []).includes(k)) { row.data[k] = num(cc[k]); }
		});
		rows.push(row);
	}
	return rows;
}
function radioDetails(c) {
	var info = c.info, line = el('div', 'tg-db-cc-detail');
	function pair(k, label) {
		var down = mutil.cellVal(info[k]), up = mutil.cellVal(info['ul' + k]);
		if (!down && !up) { return; }
		var part = el('span');
		part.append(el('small', '', label + ' '), el('b', '', up ? '↓ ' + (down || '—') + ' ↑ ' + up : down));
		line.appendChild(part);
	}
	if (info.state) { line.appendChild(el('small', '', info.state)); }
	if (mutil.cellVal(info.ulbw)) { line.appendChild(el('span', '', '↑ ' + info.ulbw)); }
	pair('mimo', 'MIMO');
	pair('mod', 'MOD');
	if (c.id) {
		var action = el('span', 'tg-db-cc-lock');
		action.dataset.slot = c.id;
		line.appendChild(action);
	}
	return line;
}
function carrierPanel(style) {
	var box = el('div', 'tg-db-carriers'), title = el('div', 'tg-db-line'), head = el('b');
	var list = el('div', 'tg-db-rows'), note = el('small', 'tg-db-cc-note'), sig;
	title.appendChild(head);
	box.append(title, list, note);
	function updateLocks() {
		if (!st.ca || !st.ca.tgPaintLock) { return; }
		list.querySelectorAll('.tg-db-cc-lock').forEach(function(action) {
			st.ca.tgPaintLock(action, st.radio, action.dataset.slot);
		});
	}
	return { node: box, paint: function(current) {
		var live = st.rows.filter(hasCarrier), rows = radioRows(live, st.radio._ca);
		var interactive = live.length > 1 && !st.edit && (pinned('chart') || live.some(hasChains));
		var label = st.radio._caLabel;
		var width = label && label.text || totalWidth(live);
		var suffix = width ? ' · ' + width : '';
		var next = JSON.stringify([interactive, current.id, suffix, rows.map(function(c) {
			return [c.id, c.rat, c.band, c.width, c.channel, c.pci, c.data, c.info, c.passive];
		})]);
		if (sig === next) { updateLocks(); return; }
		text(head, _('Carriers') + suffix);
		head.title = label ? label.title : '';
		note.hidden = !rows.some(function(c) { return c.info && (c.info.neighbor_metrics || c.info.inferred); });
		if (!note.hidden) { text(note, '* ' + networkcard.carrierMetricSource(_)); }
		var oldFocus = list.contains(document.activeElement) && document.activeElement.dataset.cc;
		list.textContent = rows.length ? '' : '—';
		if (!rows.length) { sig = null; box.classList.remove('tg-db-cc-complete'); return; }
		var keys = ['rsrp', 'sinr', 'rsrq', 'rssi'];
		if (rows[0].rat === 'umts' || rows[0].rat === 'gsm') {
			keys = ['rscp', 'ecio', 'rssi', 'sinr', 'rsrp', 'rsrq'].filter(function(k) {
				return k === 'rssi' || rows.some(function(c) { return c.data[k] != null; });
			});
		}
		var channel = rows.every(function(c) { return c.rat === rows[0].rat; }) ? channelName(rows[0]) : 'ARFCN';
		var labels = el('div', 'tg-db-cc-head');
		['CC', _('Bands'), _('Width'), channel, 'PCI'].forEach(function(label) { labels.appendChild(el('span', '', label)); });
		keys.forEach(function(k) { labels.appendChild(el('span', '', catalog[k][0] + ', ' + catalog[k][2])); });
		list.style.setProperty('--db-measures', keys.length);
		list.appendChild(labels);
		rows.forEach(function(c) {
			var row = interactive && !c.passive ? button('', function() { choose(st.measure, c.id); }, null, c.id === current.id) : el('div');
			row.dataset.cc = String(c.id);
			row.className = c.passive ? 'tg-db-carrier tg-db-passive' : 'tg-db-carrier';
			var desc = el('span', 'tg-db-cc-band');
			desc.appendChild(el('b', '', (c.band || '—') + (c.info && c.info.inferred ? '*' : '')));
			var m = /^([Bn])([0-9]+)$/.exec(c.band);
			var mhz = m && (m[1] === 'n' ? mutil.BAND_MHZ_5G : mutil.BAND_MHZ_4G)[m[2]];
			if (mhz && (c.rat === 'lte' || c.rat === 'nr')) { desc.appendChild(el('small', '', ' · ' + mhz + ' MHz')); }
			row.append(el('span', 'tg-db-code', c.id ? 'SCC ' + c.id : 'PCC'), desc,
				el('span', 'tg-db-bw', c.width > 0 ? fmt(c.width) + ' MHz' : '—'),
				carrierField(channelName(c), fmt(c.channel), true), carrierField('PCI', fmt(c.pci), true));
			keys.forEach(function(k) {
				var meter = carrierMeter(c, k, style);
				if (c.info && (c.info.neighbor_metrics || []).includes(k)) {
					meter.children[1].append('*');
					meter.lastChild.dataset.tgReading += '*';
				}
				row.appendChild(meter);
			});
			list.appendChild(row);
			if (c.info) { list.appendChild(radioDetails(c)); }
			if (row.dataset.cc === oldFocus) { row.focus({ preventScroll: true }); }
		});
		updateLocks();
		box.classList.toggle('tg-db-cc-complete', !!st.radio._ca && !!rows.length);
		sig = next;
	} };
}
function antennaPanel(compact, style) {
	var panel = el('div', 'tg-db-chains'), head = el('div', 'tg-db-line'), title = el('b');
	var choices = el('div', 'tg-db-options'), list = el('div', 'tg-db-ant'), delta = el('small', 'tg-db-delta');
	var sig, options, details;
	head.append(title, choices);
	panel.appendChild(head);
	if (st.rxLine) { moveLive(st.rxLine, panel); }
	panel.append(list, delta);
	var range = style === 'range';
	if (range) {
		panel.classList.add('tg-db-range');
		panel.appendChild(el('small','tg-db-range-key',_('Min–max · 10 min')+'   ● '+_('Now')));
	}
	if (compact) {
		details = el('details', 'tg-db-rx-details');
		details.appendChild(el('summary', '', 'RSRQ · RSSI'));
		panel.appendChild(details);
	}
	return { node: panel, paint: function(c) {
		var when = networkcard.readingTime(c.reading, _);
		var caption = _('Antennas') + ' · ' + name(c) + ' · RSRP, dBm';
		if (compact) {
			title.title = caption;
			caption = _('Antennas') + '\n' + name(c) + '\nRSRP, dBm';
		}
		text(title, caption + (when ? (compact ? '\n' : ' · ') + when : ''));
		// If there is no pinned carrier list, keep every reported chain accessible here.
		var rows = st.rows.filter(function(r) { return !r.id || r.ports || r === c; });
		var keys = rows.map(function(r) { return r.id + (hasCarrier(r) ? '+' : '-'); }).join(',');
		if (keys !== options) {
			options = keys;
			choices.textContent = '';
			choices.hidden = (pinned('carriers') && rows.every(hasCarrier)) || rows.length < 2;
			if (!choices.hidden) {
				rows.forEach(function(r) {
					var b = button(r.id ? 'SCC' + r.id : 'PCC', function() { choose(st.measure, r.id); });
					b.dataset.slot = r.id;
					choices.appendChild(b);
				});
			}
		}
		choices.querySelectorAll('button').forEach(function(b) {
			b.setAttribute('aria-pressed', String(Number(b.dataset.slot) === c.id));
		});
		list.classList.toggle('tg-db-has-chains', st.rows.some(hasChains));
		var next = [c.id, c.rx0, c.rat, c.band, c.channel, c.ports].join('|');
		if (range) {
			next += '|' + Object.keys(c.series).map(function(k) {
				var times = c.series[k].times;
				return times.length && times[0] + ':' + times[times.length-1];
			}).join(',');
		}
		if (sig === next) { return; }
		sig = next;
		list.textContent = '';
		if (details) { details.replaceChildren(details.firstChild); }
		var values = [];
		if (c.ports) { c.ports.split(/\s+/).forEach(function(port) {
			var m = port.split(':'), n = num(m[1]), branch = el('div');
			var state = updateColors(branch, 'rsrp', n, c);
			var portName = el('small', '', c.rx0 ? 'RX' + (+m[0] - 1) : 'RX ' + m[0]);
			if (n != null) { values.push(n); }
			var pct = n == null ? null : (n + 140) * 100 / 90;
			var track;
			if (style === 'ring') {
				track = el('b','tg-db-rx-dial',fmt(n));
				track.style.setProperty('--reading',Math.min(100,Math.max(0,pct || 0))+'%');
				branch.append(track,portName);
			} else {
				track = columnTrack(style);
				fillColumn(track,pct,style);
				branch.append(el('b', '', fmt(n)), track, portName);
			}
			if (range) {
				var log = c.series[portName.textContent.replace(' ','')];
				var points = log ? log.values.filter(function(v,i) { return log.times[i] >= Date.now()/1000-600; }) : [];
				if (n != null && !points.length) { points.push(n); }
				var low = Math.min.apply(null,points), high = Math.max.apply(null,points);
				function position(v) { return Math.min(100,Math.max(0,(v+140)*100/90)); }
				track.className = 'tg-db-rail';
				var span = el('i'), marker = el('i');
				track.replaceChildren(span,marker);
				if (points.length) {
					span.style.left = position(low)+'%';
					span.style.width = (position(high)-position(low))+'%';
					marker.style.left = position(n)+'%';
					track.title = fmt(low)+' … '+fmt(high)+' dBm';
				} else { track.replaceChildren(); }
			}
			var extra;
			if (details && (m[2] || m[3])) {
				extra = el('div');
				extra.appendChild(el('b', '', portName.textContent));
				details.appendChild(extra);
			}
			['RSRQ', 'RSSI'].forEach(function(key, i) {
				if (!m[i + 2]) { return; }
				var item = el('small', 'tg-db-rxstat', key + ' ');
				item.appendChild(el('span', '', fmt(num(m[i + 2])) + (i ? ' dBm' : ' dB')));
				(extra || branch).appendChild(item);
			});
			if (state) {
				var quality = n <= -130 ? _('Signal too low to assess') : state;
				if (compact) { branch.title = quality; }
				else { branch.appendChild(el('small', '', quality)); }
			}
			list.appendChild(branch);
		}); }
		if (details) { details.hidden = !details.children[1]; }
		delta.hidden = values.length < 2;
		if (compact) { delta.title = _('Receive level spread'); }
		text(delta, delta.hidden ? '' : (compact ? 'Δ ' : _('Receive level spread') + ' '));
		if (!delta.hidden) { delta.appendChild(el('b', '', fmt(Math.max.apply(null, values) - Math.min.apply(null, values)) + ' dB')); }
		if (!list.childElementCount) { list.textContent = _('No data'); }
	} };
}

// The preview stays the size of the saved widget. Only the selected widget
// has controls, in the top layer so even two stacked checks can use them.
// Only small, non-identifying state changes are kept, in memory, for this
// modem. The stack and plots never issue commands or schedule their own polls.
// Optional history for New. Use the existing priority and ping controllers;
// the samples stay in RAM and never change which connection is preferred.
function watchChecks(on) {
	var module = st.net && st.net.tgModules;
	if (!!st.checks === on && (!on || st.checkSource === module)) { return; }
	var owner = st, logs = st.checks = on ? [] : null;
	st.checkSource = module && module.ready === false ? null : module;
	st.pastLinks = [];
	st.checkRequest = null;
	if (!module || !module.watchChecks) { return; }
	module.watchChecks(on ? function(i,ms,stamp,age,link,run) {
		if (owner !== st || owner.checks !== logs || !owner.board.isConnected) { return; }
		appendCheck(logs,i,ms,stamp,age,Date.now()/1000,link,run);
	} : null);
	if (on) { loadChecks(); }
}
function appendCheck(logs,i,ms,stamp,age,now,link,run) {
	if (!Number.isFinite(ms) || ms < -1) { return; }
	if (!Number.isFinite(age)) { age = 0; }
	if (age < 0 || age >= 600) { return; }
	var points = logs[i] || (logs[i] = []);
	// Several clients (or retries during a slow probe) can read the same
	// cache entry. Its completion time, not the request time, identifies it.
	if (Number.isFinite(stamp) && points.some(function(p) { return p[2] === stamp; })) { return; }
	var at = now-age;
	points.push([at,ms,stamp,link,run]);
	if (points.length > 1 && points[points.length-2][0] > at) { points.sort(function(a,b) { return a[0]-b[0]; }); }
	while (points.length > 640 || points[0][0] <= now-600) { points.shift(); }
}
function previousLinks(data,now) {
	var history = data.links, result = [];
	if (!history || !Array.isArray(history.events) || !Number.isFinite(history.until)) { return result; }
	var offset = now-data.now, until = Math.min(history.until,data.now);
	history.events.forEach(function(e,i,events) {
		var stop = Math.min(until,i+1 < events.length ? events[i+1][0] : until);
		var start = Math.max(e[0],data.now-600);
		// A gap in observation, or a hidden primary, is not a failed link.
		if (!e[1] || !(stop > start)) { return; }
		var m = /(?:^| )([A-Za-z0-9_.-]+):(up|full|limited|down|gone|unknown):(active|selected|preferred|backup)(?: |$)/.exec(e[2]);
		if (!m) { return; }
		result.push({at:offset+start,until:offset+stop,id:m[1],health:m[2] === 'full' ? 'up' : m[2],bands:''});
	});
	return result;
}
function loadChecks() {
	var owner = st, module = st.checkSource, logs = st.checks;
	if (!logs || !module || !module.ready || !module.connectionHistory || st.checkRequest || document.hidden) { return; }
	var request = st.checkRequest = module.connectionHistory();
	request.then(function(data) {
		if (!data || owner !== st || owner.checks !== logs || !owner.board.isConnected) { return; }
		var now = Date.now()/1000;
		owner.pastLinks = previousLinks(data,now);
		data.checks.forEach(function(p) {
			var at = now-p[3], part = owner.pastLinks.find(function(l) { return at >= l.at && at < l.until; });
			appendCheck(logs,p[0],p[1],p[2],p[3],now,part && part.id);
		});
		owner.cards.forEach(function(w) {
			if (w.key === 'checks' || w.key === 'timeline' || w.key === 'quality') { paintWidget(w); }
		});
	}).catch(function() {}).then(function() {
		if (owner.checkRequest === request) { owner.checkRequest = null; }
	});
}
function pingTargets() {
	return st.net ? st.net.tgModules.tiles.filter(function(t) { return t.kind === 'ping'; }) : [];
}
function linkCaption(link) {
	if (!link.id) { return _('No internet on this link'); }
	var medium = link.type === 'wifi' ? 'Wi-Fi' : link.type === 'modem' ? _('Modem') :
		link.type === 'wan' ? 'WAN' : _('Connection');
	var state = link.health === 'limited' ? _('Limited access') : link.health === 'up' ? _('Connected') :
		link.health === 'down' || link.health === 'gone' ? _('No internet on this link') : '';
	return medium + (state ? ' · ' + state : '');
}
function rememberLink(link) {
	var log = st.routeLog, now = Date.now()/1000, prior = log[log.length-1];
	var bands = st.rows.map(function(c) { return c.band; }).filter(Boolean).join(' + ');
	// Numbers identify the same uplink across failover and return. A third
	// uplink after a return must not reuse the backup's number.
	var known = prior && prior.id === link.id ? prior : log.find(function(r) { return r.id === link.id; });
	var index = known ? known.index : log.reduce(function(n,r) { return Math.max(n,r.index); },0)+1;
	var current = { at:now, id:link.id, index:index, label:linkCaption(link), health:link.health, bands:bands };
	if (prior && now-prior.at < 1 && prior.id === link.id && prior.bands === bands && prior.label === current.label) { return; }
	log.push(current);
	while (log.length > 610 || log[0].at < now-600) { log.shift(); }
}
function checkBins(samples,end) {
	var bins = Array(20).fill(null), ok = 0, total = 0;
	samples.forEach(function(point) {
		var age = end-point[0];
		if (age < 0 || age >= 600) { return; }
		var i = 19-Math.floor(age/30);
		total++;
		if (point[1] >= 0) { ok++; }
		// One missed reply is visible even if the next check succeeded.
		if (bins[i] !== -1) { bins[i] = point[1]; }
	});
	return {bins:bins,ok:ok,total:total};
}
// One passive read for all visible snapshot cards, paced by the existing dashboard ticks.
// Never select another device or poll it for missing metrics.
function readOverview() {
	if (!st.radio || document.hidden || !st.cards.some(function(w) {
		return (w.key === 'modems' || w.key === 'second' || w.key === 'watchdog' || w.key === 'handover' || w.key === 'gps') && !w.away;
	})) { return; }
	var owner = st, state = st.overview || (st.overview = {});
	var now = Date.now();
	if (state.pending || now - state.started < 5000) { return; }
	state.started = now;
	state.pending = true;
	function publish(rows) {
		if (owner !== st || owner.overview !== state || !owner.board.isConnected) { return; }
		state.pending = false;
		state.stamp = Date.now();
		state.rows = Array.isArray(rows) ? rows : [];
		owner.cards.forEach(function(w) {
			if (w.key === 'modems' || w.key === 'second' || w.key === 'watchdog' || w.key === 'handover' || w.key === 'gps') { paintWidget(w); }
		});
	}
	var args = ['overview'], gps = st.cards.find(function(w) { return w.key === 'gps' && !w.away; });
	var second = st.cards.some(function(w) { return w.key === 'second' && !w.away; });
	if ((gps || second) && st.radio.path) {
		args.push(st.radio.path,!gps ? 'none' : gps.mapAllowed() ? 'map' : 'status');
		if (second) { args.push('second'); }
	}
	fs.exec(settingsBin, args).then(function(r) {
		return r.code ? [] : JSON.parse(r.stdout).modems;
	}).then(publish,function() { publish([]); });
}

function overviewData() {
	var j = st.radio || {}, state = st.overview || {};
	var elapsed = Math.max(0, Math.floor((Date.now() - state.stamp) / 1000));
	var rows = elapsed < 15 && state.rows || [];
	var current = rows.find(function(r) {
		return j.path && j.path === r.path && j.iface && j.iface === r.iface &&
			j.usb_generation === r.usb_generation;
	});
	var selected = current || rows.find(function(r) { return j.path && j.path === r.path && j.usb_generation === r.usb_generation; });
	return { gps:selected && selected.gps, watch:current && current.watch || {}, elapsed:elapsed || 0,
		others:rows.filter(function(r) { return r.path && r.path !== j.path; }) };
}
function linkStatus(j,w) {
	var reg = String(j.registration || ''), problem = networkcard.simProblem(reg, _);
	if (problem) { return problem; }
	if (w.health === 'manual') { return _('Manually disabled'); }
	if (reg === '2') { return _('Waiting for registration'); }
	if (reg === '3') { return _('Registration denied'); }
	if (w.dialing || (j.dial_pending === true && !(num(j.age) >= 15))) { return _('Establishing connection…'); }
	if (w.health === 'limited' || w.reason === 'limited') { return _('Access limited'); }
	if (w.health === 'down') { return _('No Internet'); }
	if (w.health === 'gone' || reg === '0' || reg === '4') { return _('Offline'); }
	if (reg === '7') { return _('SMS only — no data connection'); }
	if (w.health === 'up' || w.health === 'full') { return _('Online'); }
	if (j.data_connected === true || networkcard.hasSessionAddress(j)) { return _('Connected'); }
	return j.data_connected === false ? _('Offline') : _('No data');
}
function overviewRates(row, selected) {
	var samples = selected ? st.samples.slice(-2) : (row.samples || []).map(function(s) {
		return [-s[0],null,bytes(s[1]),bytes(s[2]),num(s[3])];
	});
	return [2,3].map(function(col) {
		if (samples.length < 2 || samples[1][0] - samples[0][0] > 90) { return null; }
		var rate = deviceSeries(col,samples).values[0];
		return rate == null ? null : rate * 8 / 1000000;
	});
}
function reportTitle(key, glyph) {
	var title = el('b','tg-db-report-title');
	title.append(icon(glyph),el('span','',catalog[key][0]));
	return title;
}

// Use the same non-interactive header as the SMS and GPS pages. The
// active modem still owns every command and every live form element.
function secondWidget() {
	var node = el('div','tg-db-other'), box = el('section','tg-glance tginfo tg-db-ready');
	var hint = el('small'), last = null;
	node.append(box,hint);
	return {node:node,paint:function() {
		var info = overviewData(), row = info.others[0], age = row && num(row.age);
		var fresh = age != null && age+info.elapsed < 90;
		box.hidden = !fresh;
		if (!fresh) {
			box.replaceChildren(); box._tgSample = last = null;
			text(hint,[row && row.modem || catalog.second[0],_('No data')].join(' · '));
			return;
		}
		text(hint,_('updated %s s ago').replace('%s',age+info.elapsed));
		if (row === last) { return; }
		last = row;
		var w = row.watch || {};
		modemtabs.paintGlance(box,row,[{iface:row.iface,health:w.health,limited:w.health === 'limited'}]);
		var rates = overviewRates(row,false), speed = box.querySelector('.tg-conn-speed');
		if (speed) {
			speed.children[0].textContent = '↓ '+fmt(rates[0]);
			speed.children[1].textContent = '↑ '+fmt(rates[1]);
		}
	}};
}
function smallMeter(item, pct, style) {
	if (style === 'value' || pct == null || !Number.isFinite(pct)) { return; }
	var track = el('span',style === 'ring' ? 'tg-db-orbit' : 'tg-db-meter');
	track.setAttribute('aria-hidden','true');
	if (style === 'ring') { track.style.setProperty('--reading',pct+'%'); }
	else if (style === 'bars') { networkcard.fillSegments(track,pct,12); }
	else { track.appendChild(el('i')).style.width = pct+'%'; }
	item.appendChild(track);
}
function modemsWidget(style) {
	var node = el('div','tg-db-overview'), grid = el('div','tg-db-devices');
	node.append(reportTitle('modems','services'),grid);
	function card(j, selected, watch, age, rates, peak) {
		var box = el('div','tg-db-device'), head = el('div','tg-db-line');
		if (selected) { box.setAttribute('aria-current','true'); }
		head.append(el('b','',j.modem || _('Modem')),el('small','',selected ? _('Selected modem') :
			age == null ? _('No data') : _('updated %s s ago').replace('%s',age)));
		box.appendChild(head);
		if (!selected && age == null) { return box; }
		var rat = { nsa:'5G NSA', sa:'5G', lte:'4G', umts:'3G', gsm:'2G' }[mutil.ratFill(j.mode)];
		var state = el('div','tg-db-line'), data = el('div','tg-db-readings');
		state.append(el('span','',[j.operator_name,rat].filter(function(s) { return s && s !== '-'; }).join(' · ')),
			el('small','',linkStatus(j,watch)));
		var carrier = carriers(j,st.unmeasured)[0];
		['rsrp','sinr','rx','tx'].forEach(function(k,i) {
			var item = el('div'), label = i < 2 ? catalog[k][0] : i === 2 ? '↓' : '↑';
			var value = i < 2 ? carrier.data[k] : rates[i-2];
			item.append(el('small','',label),el('strong','',fmt(value)),el('small','',i < 2 ? catalog[k][2] : _('Mbps')));
			if (i < 2) { updateColors(item,k,value,carrier); }
			if (value != null) {
				smallMeter(item,i < 2 ? mutil.qualPct(k,value,carrier.rat,carrier.data.rsrq) : value*100/peak,style);
			}
			data.appendChild(item);
		});
		box.append(state,data);
		return box;
	}
	return {node:node,paint:function() {
		var info = overviewData();
		var rows = [st.radio].concat(info.others), peak = 0.1;
		var speeds = rows.map(function(j,i) {
			var pair = overviewRates(j,!i);
			pair.forEach(function(n) { if (n > peak) { peak = n; } });
			return pair;
		});
		grid.replaceChildren.apply(grid,rows.map(function(j,i) {
			var age = num(j.age);
			if (age != null) { age += info.elapsed; }
			return card(j,!i,i ? j.watch || {} : info.watch,age >= 90 ? null : age,speeds[i],peak);
		}));
	}};
}

// Only count observed returns to a usable link, never attempts or changes
// of preferred route. A gap or a manual shutdown ends the observation.
function linkRecoveries(events,elapsed,live) {
	var last, total = 0, observed = false, restored;
	var partial = events.length >= 64 && events[0][0] + elapsed < 86400;
	events.forEach(function(e) {
		var age = e[0] + elapsed, state = e[1];
		if (!state && age < 86400) { partial = true; }
		if (age <= 86400 && /^(up|full|limited|down|gone)$/.test(state)) {
			observed = true;
			if (/^(down|gone)$/.test(last) && /^(up|full|limited)$/.test(state)) {
				total++; restored = age;
			}
		}
		last = state;
	});
	if (live && /^(up|full|limited|down|gone)$/.test(last)) { observed = true; }
	return { count:observed && (!partial || total) ? (partial ? '≥' : '') + total : '—', restored:restored };
}
function watchdogWidget() {
	var node = el('div','tg-db-overview'), title = el('div','tg-db-line'), status = el('strong','tg-db-health');
	var retry = el('small'), name = el('small'), fields = el('div','tg-db-watch-fields');
	title.append(reportTitle('watchdog','ping'),name);
	node.append(title,status,retry,fields);
	function field(label,value) {
		var item = el('div');
		item.append(el('small','',label),el('b','',value || '—'));
		fields.appendChild(item);
		return item;
	}
	return {node:node,paint:function() {
		var info = overviewData(), w = info.watch, elapsed = info.elapsed;
		var stats = linkRecoveries(w.events || [],elapsed,w.health);
		var action = {redial:_('Reconnection attempt'),restart:_('Modem restart'),power:_('Power restart'),radio:_('Radio restart')}[w.action];
		var reason = {limited:_('Access limited'),traffic:_('Incoming traffic detected'),silent:_('No incoming traffic'),
			overflow:_('Receive errors'),lost:_('Data session lost'),wait:_('Connection check'),
			backup:_('Backup in use'),exhausted:_('Retry limit reached'),failed:_('Connection failed'),unknown:_('No data')}[w.reason];
		text(name,st.radio.modem || '');
		var message = linkStatus(st.radio,w);
		text(status,(w.health === 'up' || w.health === 'full') && message === _('Online') ? _('Connection stable') : message);
		retry.hidden = !(w.retry > elapsed);
		text(retry,retry.hidden ? '' : _('Next check in %s s').replace('%s',w.retry - elapsed));
		fields.replaceChildren();
		var ago = action ? w.ago + elapsed : stats.restored;
		var last = field(action ? _('Last action') : _('Last recovery'),action || (ago != null ? _('Connection restored') : '—'));
		if (ago != null) { last.appendChild(el('small','',_('%s ago').replace('%s',networkcard.formatDuration(ago)))); }
		if (reason) { field(_('Reason'),reason); }
		field(_('Recoveries in 24 h'),String(stats.count)).title = _('Based on available connection history');
	}};
}

// Keep each target and route separate. A missing RPC is not a lost probe.
function qualityStats(points, now, link) {
	var count = 0, failed = 0, sum = 0, pairs = 0, prev, run, loaded = 0, samples = 0;
	points.forEach(function(p) {
		if (p[0] <= now-600 || p[0] > now || (p[3] || '') !== (link || '')) { prev = null; return; }
		count++;
		if (p[4] && run !== p[4]) { run = p[4]; loaded = samples = 0; }
		if (p[1] < 0) { failed++; prev = null; return; }
		if (prev && p[0]-prev[0] <= 30) { sum += Math.abs(p[1]-prev[1]); pairs++; }
		if (p[4]) { loaded += p[1]; samples++; }
		prev = p;
	});
	return {count:count, failed:failed, loss:count ? 100*failed/count : null,
		jitter:pairs ? sum/pairs : null, loaded:samples ? loaded/samples : null};
}
function qualityWidget() {
	var node = el('div','tg-db-overview'), title = el('div','tg-db-line'), label = el('small');
	var grid = el('div','tg-db-quality'), rows = [];
	title.append(reportTitle('quality','chart'),label);
	node.append(title,grid);
	if (pingTargets().length) {
		[_('Ping'),_('No reply'),_('Jitter'),_('Under load')].forEach(function(t) { grid.appendChild(el('small','',t)); });
	}
	pingTargets().forEach(function(tile) {
		var loss = el('b'), jitter = el('b'), load = el('b');
		grid.append(el('span','tg-private-field',tile.label),loss,jitter,load);
		rows.push({tile:tile,loss:loss,jitter:jitter,load:load});
	});
	if (!rows.length) { node.appendChild(el('small','',_('No data'))); }
	else { node.appendChild(el('small','',_('Under load uses pings during a speed test.'))); }
	return {node:node,paint:function() {
		var source = st.checkSource, link = source && source.linkState && source.linkState();
		var now = Date.now()/1000;
		text(label,link && link.id ? linkCaption(link) : '');
		rows.forEach(function(r) {
			var points = st.checks && st.checks[r.tile.index] || [];
			var q = qualityStats(points,now,link && link.id);
			text(r.loss,q.loss == null ? '—' : fmt(q.loss)+'%');
			r.loss.title = q.failed+' / '+q.count;
			text(r.jitter,q.jitter == null ? '—' : fmt(q.jitter)+' '+_('ms'));
			text(r.load,q.loaded == null ? '—' : fmt(q.loaded)+' '+_('ms'));
		});
	}};
}

// Only PCC observations with both identifiers can establish a change.
// A break in sampling is not evidence that the Internet went down.
function changeEvents(points, links, now, elapsed) {
	var events = [], last, up = false;
	points.forEach(function(p) {
		if (p[0] < now-600 || p[0] > now) { return; }
		var parts = /^(\d+)\/(\d+)\/(B\d+|n\d+|GSM \d+)$/.exec(p[6]);
		if (!parts) { return; }
		var cell = {at:p[0],pci:parts[1],channel:parts[2],band:parts[3],sinr:p[3]};
		if (last && cell.at > last.at && cell.at-last.at <= 60 &&
		    (last.pci !== cell.pci || last.channel !== cell.channel || last.band !== cell.band)) {
			events.push({at:cell.at,from:last,to:cell});
		}
		last = cell;
	});
	links.forEach(function(e) {
		if (up && /^(down|gone)$/.test(e[1]) && e[0]+elapsed <= 600) { events.push({at:now-e[0]-elapsed}); }
		up = /^(up|full|limited)$/.test(e[1]);
	});
	return events.sort(function(a,b) { return b.at-a.at; });
}
function handoverWidget() {
	var node = el('div','tg-db-overview'), list = el('div','tg-db-changes'), key;
	node.append(reportTitle('handover','hist'),list);
	return {node:node,paint:function() {
		var info = overviewData(), now = Date.now()/1000;
		var events = changeEvents(st.cells || [],info.watch.events || [],now,info.elapsed);
		var next = JSON.stringify(events.map(function(e) { return [Math.floor(e.at),e.from,e.to]; }));
		if (next === key) { return; }
		key = next;
		list.replaceChildren();
		if (!events.length) { list.appendChild(el('small','',_('No changes in the last 10 minutes'))); }
		events.forEach(function(e) {
			var line = el('div','tg-db-line'), a = e.from, b = e.to;
			line.appendChild(el('small','',new Date(e.at*1000).toLocaleTimeString([], {hour12:false})));
			line.appendChild(el('b','',a ? a.band+' → '+b.band : _('Data session lost')));
			if (a) {
				line.appendChild(el('span','tg-private-field','PCI '+a.pci+' → '+b.pci));
				if (Number.isFinite(a.sinr) && Number.isFinite(b.sinr)) {
					var delta = b.sinr-a.sinr;
					line.appendChild(el('small','','SINR '+(delta > 0 ? '+' : '')+fmt(delta)+' dB'));
				}
			}
			list.appendChild(line);
		});
	}};
}

// Four raster tiles cover a small, fixed viewport. Never fetch for the editor,
// a hidden tab or a private view. Keep the same images across dashboard ticks.
function miniMap(map,g,style) {
	if (!g || !Number.isFinite(g.lat) || Math.abs(g.lat)>85 || !Number.isFinite(g.lon) || Math.abs(g.lon)>180) {
		map.hidden = true; map.replaceChildren(); delete map.dataset.center; return;
	}
	var z = 13, n = 1 << z, x = (g.lon+180)/360*n, lat = g.lat*Math.PI/180;
	var projected = Math.asinh(Math.tan(lat));
	if (style.crs === 3395) {
		// Use the same WGS 84 flattening as the measurement and terrain layers.
		var f = 1 / 298.257223563, e = Math.sqrt(f * (2 - f));
		projected -= e*Math.atanh(e*Math.sin(lat));
	}
	var y = (1-projected/Math.PI)/2*n;
	var col = Math.round(x), row = Math.round(y), center = style.k+'/'+col+'/'+row;
	map.hidden = false;
	map.style.setProperty('--pos-x',Math.round((col-x)*256)+'px');
	map.style.setProperty('--pos-y',Math.round((row-y)*256)+'px');
	if (map.dataset.center === center) { return; }
	map.dataset.center = center;
	map.replaceChildren();
	for (var i=-1;i<=0;i++) {
		for (var j=-1;j<=0;j++) {
			var img = el('img');
			img.alt = ''; img.referrerPolicy = 'strict-origin';
			img.src = style.u.replace('{z}',z).replace('{x}',(col+i+n)%n).replace('{y}',row+j);
			img.style.left = 'calc(50% + var(--pos-x) + '+(i*256)+'px)';
			img.style.top = 'calc(50% + var(--pos-y) + '+(j*256)+'px)';
			map.appendChild(img);
		}
	}
	// The attribution markup comes only from built-in styles, never from a custom URL.
	var credit = el('span','tg-db-attribution');
	var label = (style.a || '').replace(/&copy;/g, '©');
	if (style.k === 'custom') { credit.textContent = style.n; }
	else if (label.indexOf('<') === -1) { credit.textContent = label; }
	else {
		var attribution = new DOMParser().parseFromString(label, 'text/html');
		while (attribution.body.firstChild) { credit.appendChild(attribution.body.firstChild); }
	}
	map.appendChild(credit);
}
function gpsWidget(width) {
	var node = el('div','tg-db-overview tg-db-gps'), status = el('b'), sats = el('strong'), age = el('small');
	var map = el('div','tg-db-minimap tg-map-live'), wide = width >= 2, opt = false;
	var settings = mapstyles.preference(uci.get('5gmodem','@5gmodem[0]','gps_tiles'));
	var style = settings.styleOf(settings.key);
	// A vector style needs the full GPS page. Only use the raster fallback on request.
	var load = button(style.vector ? _('Load map')+' · OpenStreetMap' : _('Load map'),function() { opt = true; readOverview(); });
	function allowed() {
		return wide && !st.edit && !document.hidden && !document.documentElement.classList.contains('tg-private') &&
			(opt || (!style.vector && uci.get('5gmodem','@5gmodem[0]','gps_map_auto') !== '0'));
	}
	map.hidden = load.hidden = true;
	var detail = el('div','tg-db-fix'), count = el('div','tg-db-sats');
	count.append(el('small','',_('Satellites')),sats);
	detail.append(reportTitle('gps','gps'),count,status,age,load);
	node.append(detail,map);
	return {node:node,mapAllowed:allowed,paint:function() {
		var info = overviewData(), g = info.gps, seconds = g && g.age+info.elapsed;
		if (seconds >= 600) { g = null; }
		var fixed = g && g.fix > 0;
		text(status,!g ? _('No data') : !fixed ? _('No fix') : seconds > 30 ? _('Last fix') : _('Position fix'));
		text(sats,g && g.sats != null ? String(g.sats) : '—');
		node.dataset.fix = fixed && seconds <= 30 ? 'live' : 'idle';
		text(age,g ? _('%s ago').replace('%s',seconds < 60 ? _('%s s').replace('%s',seconds) : networkcard.formatDuration(seconds)) : '');
		load.hidden = !fixed || !wide || allowed() || st.edit || document.documentElement.classList.contains('tg-private');
		miniMap(map,fixed && allowed() ? g : null,style.vector ? mapstyles.maps[0] : style);
	}};
}

function checkWidget(style) {
	var node = el('div','tg-db-checks'), head = el('div','tg-db-line'), tabs = el('div','tg-db-options');
	var labels = panelLabels(), mode = style || 'answers', rows = [], legend = el('div','tg-db-check-legend');
	head.append(el('b','',_('Ping history')),tabs);
	node.appendChild(head);
	['answers','delay'].forEach(function(k) {
		tabs.appendChild(button(labels[k],function() { mode = k; paint(); }));
	});
	pingTargets().forEach(function(tile) {
		var line = el('div','tg-db-line'), count = el('small'), value = el('b'), bars = el('div','tg-db-beats');
		line.append(el('span','tg-private-field',tile.label),count,value);
		node.append(line,bars);
		for (var i=0;i<20;i++) { bars.appendChild(el('i')); }
		rows.push({tile:tile,count:count,value:value,bars:bars});
	});
	if (!rows.length) { node.appendChild(el('small','',_('No data'))); }
	else {
		legend.append(el('span','',_('Replies')),el('span','',_('No reply')),el('span','',_('No sample')));
		node.appendChild(legend);
	}
	function paint() {
		var now = Date.now()/1000, max = 1;
		Array.from(tabs.children).forEach(function(b,i) { b.setAttribute('aria-pressed',String(i === (mode === 'answers' ? 0 : 1))); });
		rows.forEach(function(r) {
			var points = st.checks && st.checks[r.tile.index] || [];
			r.stats = checkBins(points,now);
			var last = r.stats.total ? points[points.length-1][1] : null;
			text(r.count,r.stats.ok+'/'+r.stats.total);
			text(r.value,last == null ? '—' : last < 0 ? _('No reply') : fmt(last)+' '+_('ms'));
			max = Math.max(max,Math.max.apply(null,r.stats.bins));
		});
		rows.forEach(function(r) {
			r.stats.bins.forEach(function(v,i) {
				var b = r.bars.children[i];
				b.dataset.beat = v == null ? 'empty' : v < 0 ? 'lost' : 'ok';
				b.style.height = mode === 'delay' && v != null && v >= 0 ? Math.max(10,100*v/max)+'%' : '';
				b.title = new Date((now-(20-i)*30)*1000).toLocaleTimeString() + ' · ' +
					(v == null ? _('No sample') : v < 0 ? _('No reply') : fmt(v)+' '+_('ms'));
			});
		});
	}
	return {node:node,paint:paint};
}

function timelineWidget() {
	var node = el('div','tg-db-history'), head = el('div','tg-db-line'), targets = el('select','tg-private-field');
	var summary = el('div','tg-db-span-label'), lane = el('div','tg-db-rails'), clock = el('output'), scrub = el('input');
	var current = button(_('Now'),function() { fixed = 0; paint(); }), fixed = 0, end, rows;
	var picks = pingTargets();
	picks.forEach(function(t) { targets.add(new Option(t.label,t.index)); });
	targets.hidden = !picks.length;
	targets.setAttribute('aria-label',_('Ping'));
	targets.onchange = function() { paint(); };
	head.append(el('b','',_('Connection timeline')),targets,current);
	node.append(head,summary,lane);
	function strip(label,plot) {
		var value = el('b'), caption = el('div'), track = plot ? graph() : el('div','tg-db-band-log');
		caption.append(el('small','',label),value);
		lane.append(caption,track);
		return {value:value,track:track};
	}
	var channel = strip(_('Connection')), bands = strip(_('Carriers'));
	var signal = strip('RSRP · dBm',true), speed = strip('↓ '+_('Mbps'),true), ping = strip(_('Ping')+' · '+_('ms'),true);
	var pointer = el('div','tg-db-pointer');
	lane.append(clock,scrub,pointer);
	scrub.type = 'range'; scrub.min = 0; scrub.max = 600; scrub.value = 600;
	scrub.setAttribute('aria-label',_('History'));
	scrub.oninput = function() {
		fixed = +scrub.value === 600 ? 0 : end - 600 + +scrub.value;
		select();
	};
	function select() {
		var at = fixed || end, link = null;
		rows.forEach(function(r) { if (r.at <= at && (r.until ? at <= r.until : at-r.at < 30)) { link = r; } });
		scrub.value = 600+at-end;
		pointer.style.left = 'calc(var(--rail) + (100% - var(--rail) - 1px) * '+(+scrub.value/600)+')';
		text(clock,new Date(at*1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}));
		scrub.setAttribute('aria-valuetext',clock.textContent);
		// The initial priority list can arrive after the history snapshot.
		var source = st.checkSource;
		var label = link && (link.label || linkCaption({id:link.id,health:link.health,
			type:source && source.linkType && source.linkType(link.id)}));
		text(summary,link ? label + (link.bands ? ' · '+link.bands : '') : _('No sample'));
		text(channel.value,link ? (link.id ? '#'+link.index : '—') : '—');
		text(bands.value,link && link.bands ? link.bands.split(' + ').length : '—');
		[signal,speed,ping].forEach(function(s) {
			var point;
			s.points.forEach(function(p) { if (p[0] <= at && at-p[0] < 30) { point = p; } });
			text(s.value,!point ? '—' : s === ping && point[1] < 0 ? '×' : fmt(point[1]));
		});
	}
	function drawStates(view,key) {
		var pieces = [], section;
		rows.forEach(function(r) {
			var val = r[key];
			if (!section || section.val !== val || (section.interval ? r.at > section.to : r.at-section.to >= 30) ||
			    (key === 'id' && section.health !== r.health)) {
				section = {val:val,from:r.at,index:r.index,health:r.health};
				pieces.push(section);
			}
			section.to = r.until || r.at;
			section.interval = !!r.until;
		});
		view.track.replaceChildren();
		pieces.forEach(function(p,i) {
			var right = Math.min(end,p.to+(p.interval ? 0 : 15),pieces[i+1] ? pieces[i+1].from : end);
			var label = key === 'id' ? (p.val ? '#'+p.index : '×') : p.val.includes(' + ') ? p.val.split(' + ').length+'CA' : p.val;
			if (key === 'bands' && !p.val) { return; }
			var segment = el('span');
			segment.appendChild(el('b','',label));
			segment.title = new Date(p.from * 1000).toLocaleTimeString()+' · '+(key === 'id' ? label : p.val);
			segment.style.left = 100*(1-(end-p.from)/600)+'%';
			segment.style.width = 100*(right-p.from)/600+'%';
			segment.dataset.tone = key === 'id' ? (p.health === 'up' ? p.index%3 : 'warn') : p.val.split(' + ').length%3;
			view.track.appendChild(segment);
		});
	}
	function drawLine(view,points) {
		view.points = points;
		var d = '', prev, floor = view === signal ? -140 : 0;
		var peak = view === signal ? -44 : points.reduce(function(high,p) { return Math.max(high,p[1]); },1);
		points.forEach(function(p) {
			var x = (100*(1-(end-p[0])/600)).toFixed(2);
			if (view === ping && p[1] < 0) { d += 'M'+x+',19v6'; prev = null; return; }
			var y = (25-22*Math.max(0,Math.min(1,(p[1]-floor)/(peak-floor)))).toFixed(2);
			d += (prev && p[0]-prev[0] < 30 ? 'L' : 'M')+x+','+y+'h.12';
			prev = p;
		});
		view.track.firstChild.setAttribute('d',d);
	}
	function paint() {
		end = Date.now()/1000;
		if (fixed && end-fixed > 600) { fixed = 0; }
		var start = end-600;
		rows = (st.routeLog || []).filter(function(r) { return r.at >= start; });
		var ids = new Map(), next = 0;
		rows.forEach(function(r) { ids.set(r.id,r.index); next = Math.max(next,r.index); });
		var past = (st.pastLinks || []).filter(function(r) { return r.until > start; }).map(function(r) {
			if (!ids.has(r.id)) { ids.set(r.id,++next); }
			return Object.assign({},r,{at:Math.max(start,r.at),index:ids.get(r.id)});
		});
		rows = past.concat(rows).sort(function(a,b) { return a.at-b.at; });
		drawStates(channel,'id'); drawStates(bands,'bands');
		function series(mode) {
			var trace = compareLines(mode)[0];
			if (!trace) { return []; }
			return trace.values.map(function(n,i) { return [trace.times[i],n]; })
				.filter(function(p) { return p[0]>=start && p[0]<=end && Number.isFinite(p[1]); });
		}
		drawLine(signal,series('cells'));
		drawLine(speed,series('rates'));
		drawLine(ping,(st.checks && st.checks[targets.value] || []).filter(function(p) { return p[0]>=start; }));
		select();
	}
	return {node:node,paint:paint};
}

function collectPanels() {
	if (!st.edit && !(st.layout && st.layout.some(function(r) {
		return panelModes(r[0]).length || r[0] === 'timeline' || r[2] === 'range';
	}))) { return; }
	var inbox = st.radio && document.getElementById('smsenv');
	var dot = st.host.querySelector('.tg-uplink.active .netpri-health');
	var status = dot && (dot.classList.contains('limited') ? _('Limited access') :
		dot.classList.contains('on') ? _('Connected') : dot.classList.contains('off') ? _('No internet on this link') : '');
	var now = Date.now() / 1000 - Math.max(0,num(st.radio && st.radio.age) || 0);
	if (st.net && st.net.tgModules.linkState) {
		var link = st.net.tgModules.linkState();
		if (link) {
			status = linkCaption(link);
			rememberLink(link);
		}
	}
	var snapshot = [status || '', st.rows.map(function(r) { return r.band; }).filter(Boolean).join(' + '),
		inbox && inbox.dataset.unread || ''];
	var labels = [_('Internet priority'),_('Carriers'),_('Unread SMS')];
	if (!st.events) { st.events = []; }
	snapshot.forEach(function(value, i) {
		if (!value || st.snapshot && value === st.snapshot[i]) { return; }
		st.events.unshift([new Date().toLocaleTimeString([], { hour:'2-digit', minute:'2-digit' }), labels[i] + ' · ' + value]);
	});
	st.events.length = Math.min(4, st.events.length);
	st.snapshot = snapshot;
	st.rows.forEach(function(r) {
		var values = { rsrp:r.data.rsrp };
		if (r.ports) {
			r.ports.split(/\s+/).forEach(function(port) {
				var pair = port.split(':');
				if (/^\d{1,2}$/.test(pair[0])) { values['RX' + (+pair[0] - (r.rx0 ? 1 : 0))] = num(pair[1]); }
			});
		}
		Object.keys(r.series).forEach(function(k) { if (values[k] == null) { delete r.series[k]; } });
		Object.keys(values).forEach(function(k) {
			if (values[k] == null) { return; }
			var line = r.series[k] || (r.series[k] = { times:[], values:[] });
			var last = line.times.length - 1;
			var at = k === 'rsrp' || !r.reading ? now : r.reading.at / 1000;
			// A temporary cache hit is still the original antenna sample.
			if (!Number.isFinite(at) || last >= 0 && at < line.times[last]) { return; }
			if (last >= 0 && at - line.times[last] < 2) { line.values[last] = values[k]; return; }
			line.times.push(at); line.values.push(values[k]);
			while (line.times.length > 200 || line.times[0] < now - 600) { line.times.shift(); line.values.shift(); }
		});
	});
}
function stackReadings(id) {
	var c = st.rows[0];
	if (id === 'quota') { return st.quotaRows || []; }
	if (id === 'link') { return st.alertLink ? [[_('Connection'),linkCaption(st.alertLink)]] : []; }
	if (id === 'signal') {
		return available(c).map(function(k) { return [catalog[k][0],fmt(c.data[k]) + ' ' + catalog[k][2]]; });
	}
	if (id === 'bands') {
		return st.rows.map(function(r) { return [name(r), r.data.rsrp == null ? '—' : fmt(r.data.rsrp) + ' dBm']; });
	}
	if (id === 'temps') {
		var items = st.temp != null ? [[_('Modem temperature'),fmt(st.temp) + ' °C']] : [];
		if (+st.radio.mtherm >= 2 || +st.radio.thermal_status >= 3) {
			items.unshift([_('Temperature'),+st.radio.mtherm >= 3 || +st.radio.thermal_status >= 4 ? _('Critical') : _('Hot')]);
		}
		String(st.radio.temps || '').split(/\s+/).forEach(function(item) {
			var m = /^([a-z][a-z0-9_-]{0,15})=(-?\d{1,3}(?:\.\d+)?)$/i.exec(item);
			if (m && items.length < 6) { items.push([m[1],fmt(+m[2]) + ' °C']); }
		});
		return items;
	}
	if (id === 'session') {
		return [[_('Connection time'),st.time != null ? networkcard.formatDuration(st.time) : '—'],
			[_('Received'),st.rx],[_('Sent'),st.tx]];
	}
	return st.events || [];
}
function smartPage() {
	var link = st.net && st.net.tgModules.linkState && st.net.tgModules.linkState();
	st.alertLink = link;
	if (+st.radio.mtherm >= 2 || +st.radio.thermal_status >= 3) { return 'temps'; }
	if (link && ['limited','down','gone'].includes(link.health)) { return 'link'; }
	return st.quotaAlert ? 'quota' : 'signal';
}
function smartStack(style) {
	var node = el('div', 'tg-db-deck'), head = el('div', 'tg-db-line'), title = el('b');
	var list = el('div', 'tg-db-deck-list'), pages = panelModes('stack').filter(function(m) { return m !== 'smart' && m !== 'cycle'; });
	var smart = style === 'smart', pause = 0, device;
	if (smart) { pages.push('link','quota'); node.classList.add('tg-db-smart'); }
	var labels = panelLabels(), index = Math.max(0,pages.indexOf(style)), rotate = style === 'cycle';
	var until = Date.now() + 10000, previous, start;
	function paint() {
		if (smart) {
			if (device !== st.device) { device = st.device; pause = 0; st.quotaRows = []; st.quotaAlert = false; }
			if (!st.edit && !document.hidden) {
				readPlan(function(data,plan) {
					if (data && data.loading) { return; }
					var pct = plan && Number.isFinite(data && data.used) ? 100*data.used/plan[0] / 1e9 : null;
					st.quotaRows = pct == null ? [] : [[_('Traffic'),Math.round(pct)+'%'],[_('Limit'),plan[0]+' '+_('GB')]];
					st.quotaAlert = pct != null && +plan[2] > 0 && pct >= +plan[2];
				});
			}
			var pageId = smartPage();
			if (Date.now() >= pause) { index = pages.indexOf(pageId); }
		}
		if (rotate && Date.now() >= until && !st.edit && !node.matches(':hover,:focus-within') && !document.hidden) {
			index = (index + 1) % pages.length; until = Date.now() + 10000;
		}
		var page = pages[index], rows = stackReadings(page), stamp = page + JSON.stringify(rows);
		if (stamp === previous) { return; }
		previous = stamp;
		text(title, labels[page]);
		list.replaceChildren();
		if (!rows.length) { list.appendChild(el('small','',_('No data'))); }
		rows.forEach(function(pair) {
			var row = el('div');
			row.append(el('small','',pair[0]), el('b','',pair[1]));
			list.appendChild(row);
		});
		Array.from(dots.children).forEach(function(n,i) { n.classList.toggle('current', i === index); });
	}
	function step(delta) {
		index = (index + delta + pages.length) % pages.length;
		if (smart) { pause = Date.now()+30000; }
		until = Date.now() + 10000; paint();
	}
	var dots = el('div','tg-db-pages');
	pages.forEach(function() { dots.appendChild(el('i')); });
	var back = button('', function() { step(-1); }, _('Previous'));
	var next = button('', function() { step(1); }, _('Next'));
	back.appendChild(icon('earlier')); next.appendChild(icon('later'));
	head.append(back,title,next);
	node.append(head,list,dots);
	node.onpointerdown = function(e) { start = e.isPrimary && !e.target.closest('button') ? e : null; };
	node.onpointercancel = function() { start = null; };
	node.onpointerup = function(e) {
		if (start && start.pointerId === e.pointerId && Math.abs(e.clientX - start.clientX) > Math.max(30,Math.abs(e.clientY - start.clientY))) {
			step(e.clientX < start.clientX ? 1 : -1);
		}
		start = null;
	};
	return { node:node, paint:paint, currentPage:function() { return pages[index]; }, dots:dots };
}
function compareLines(mode) {
	if (mode === 'rates') {
		return [2,3].map(function(column) {
			var series = deviceSeries(column);
			return { label:column === 2 ? _('Received') : _('Sent'), times:series.times,
				values:series.values.map(function(n) { return n / 125000; }) };
		});
	}
	if (mode === 'latency') {
		return st.net && st.net.tgModules.pingSamples ? st.net.tgModules.pingSamples() : [];
	}
	if (mode === 'aerials') {
		var c = active();
		if (!hasChains(c)) { c = st.rows.find(hasChains) || c; }
		return Object.keys(c.series).filter(function(k) { return k !== 'rsrp'; }).map(function(k) {
			return { label:k, times:c.series[k].times, values:c.series[k].values };
		});
	}
	return st.rows.map(function(r) {
		var t = r.traces && r.traces.rsrp;
		if (!t || !t.times || !t.times.length) { t = r.series.rsrp; }
		return { label:name(r), times:t ? t.times : [], values:t ? t.values : [], current:r.data.rsrp };
	});
}
function comparison(style) {
	var mode = (style || 'cells').replace(/fixed$/, ''), fixed = /fixed$/.test(style);
	var node = el('div','tg-db-compare'), head = el('div','tg-db-line'), scale = el('small');
	var ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns,'svg'), previous;
	var legend = el('div','tg-db-legend'), unit = mode === 'rates' ? _('Mbps') : mode === 'latency' ? _('ms') : 'dBm';
	head.append(el('b','',panelLabels()[mode]),scale);
	svg.setAttribute('viewBox','0 0 360 90'); svg.setAttribute('preserveAspectRatio','none');
	svg.setAttribute('aria-hidden','true');
	node.append(head,svg,legend);
	return { node:node, graph:svg, paint:function(c, samples) {
		var lines = samples || compareLines(mode), stamp = JSON.stringify(lines);
		if (stamp === previous) { return; }
		previous = stamp;
		var min = Infinity, max = -Infinity, first = Infinity, last = -Infinity;
		lines.forEach(function(line) {
			line.values.forEach(function(n,i) {
				min = Math.min(min,n); max = Math.max(max,n);
				first = Math.min(first,line.times[i]); last = Math.max(last,line.times[i]);
			});
		});
		legend.replaceChildren(); svg.replaceChildren();
		if (!isFinite(min)) { text(scale,_('No data')); return; }
		if (fixed) {
			min = unit === 'dBm' ? -140 : 0;
			max = mode === 'rates' ? 100 : mode === 'latency' ? 200 : -40;
		} else {
			var pad = Math.max((max - min) * .1, mode === 'rates' ? .1 : 1);
			min -= pad; max += pad;
			if (unit !== 'dBm') { min = Math.max(0,min); }
		}
		text(scale, fmt(min) + ' … ' + fmt(max) + ' ' + unit);
		lines.forEach(function(line,idx) {
			var color = ['#169e73','#3986de','#e29a32','#a773d3','#e36276','#359ca9'][idx%6];
			var item = el('span'), n = line.values.length;
			var value = line.current === undefined ? line.values[n-1] : line.current;
			item.style.setProperty('--series',color);
			text(item,line.label + ' ' + fmt(value)); legend.appendChild(item);
			if (!n) { return; }
			var path = document.createElementNS(ns,'path');
			var d = line.values.map(function(v,i) {
				var x = last === first ? 180 : 3 + (line.times[i] - first) * 354 / (last - first);
				var y = 87 - 84 * Math.max(0,Math.min(1,(v-min)/(max-min)));
				return (i ? 'L' : 'M') + x.toFixed(1) + ',' + y.toFixed(1);
			}).join('');
			path.setAttribute('d', d + (n === 1 ? 'h.1' : ''));
			path.setAttribute('stroke',color); path.setAttribute('vector-effect','non-scaling-stroke');
			svg.appendChild(path);
		});
	} };
}
function sizeLabel(row) {
	if (shortTile(row) || row[2] === 'compact') { return 'x1'; }
	// The smallest full-height priority group grows by one x2 tile per
	// interface. Keep its original group span in stored layouts.
	if (row[0] === 'route' && row[1] === 1 && row[2] !== 'wide') { return 'x2'; }
	return 'x' + row[1] * 4;
}
// Keep the storage grammar wider than the picker. In particular, never
// rewrite a saved desktop layout when previewing it on a phone.
function editorSizes(row, phone) {
	var key = row[0], kind = tileKind(key), choices = [];
	function add(n, half) {
		var label = sizeLabel([key, n, half ? 'half' : '']);
		choices.push({ span: n, half: half, label: label });
	}
	if (kind || key === 'speed' || key === 'route') { add(key === 'route' ? 1 : 0.5, true); }
	sizes(key).forEach(function(n) {
		// Status and quota need at most half a desktop row. On the
		// four-track phone grid, checks have only half and full widths.
		if (n !== row[1]) {
			if ((kind === 'services' || key === 'quota') && n === 4) { return; }
			if (phone && isNetwork(key) && n > 2) { return; }
		}
		add(n, false);
		// x2 is the existing per-uplink width. x4 reserves more room
		// for each address without reinterpreting a saved group width.
		if (key === 'route' && n === 1) { choices.push({ span: n, label: 'x4', wide: true }); }
	});
	return choices;
}
function chooseSize(row, option) {
	if (row[0] === 'route' && !option.half) { row[2] = option.wide ? 'wide' : ''; }
	else if (row[2] === 'histogram' && (option.half || shortTile(row))) { row[3] = option.half ? 1 : 0; }
	else if (option.half) { row[3] = 0; row[2] = tileKind(row[0]) ? 'half' : 'compact'; }
	else if (row[2] === 'half' || row[2] === 'compact') { row[2] = ''; }
	row[1] = option.span;
}
function contentHeight(key) {
	return liveKeys.includes(key) || key === 'carriers' || key === 'ant';
}
function remember(appearance) {
	if (st.undo.length === 24) { st.undo.shift(); }
	st.undo.push({ rows: copy(st.edit), seen: new Set(st.editorSeen), inherit: st.inherit, look: st.lookDraft, layoutEdited: st.layoutEdited });
	if (!appearance) { st.inherit = false; st.layoutEdited = true; }
	st.notice = '';
}
// Keep the full draft and undo stack across USB changes. Editor actions use
// the visible indices, even if a hidden radio widget sits between two tiles.
function visibleDraft() {
	return st.noModem ? st.edit.filter(function(row) { return worksWithoutModem(row[0]); }) : st.edit;
}
function move(i, dest, swap) {
	var rows = visibleDraft();
	if (i < 0 || dest < 0 || i === dest || dest >= rows.length || i >= rows.length) { return; }
	remember();
	if (swap) {
		var original = rows[i];
		rows[i] = rows[dest]; rows[dest] = original;
	} else { rows.splice(dest, 0, rows.splice(i, 1)[0]); }
	if (rows !== st.edit) {
		var n = 0;
		st.edit.forEach(function(row, k) { if (worksWithoutModem(row[0])) { st.edit[k] = rows[n++]; } });
	}
	build();
	if (!st.panel) { focusWidget(dest); }
}
function focusWidget(i) {
	var target = st.cards[i] ? st.cards[i].node.parentNode.querySelector('.tg-db-handle') : st.tools.querySelector('select');
	if (target) { target.focus({ preventScroll: true }); target.scrollIntoView({ block: 'nearest' }); }
}
function closeTools() {
	if (st && st.panel) { st.panel.close(); }
}
// The fixed modem summary and movable tiles share positioning, dismissal
// and focus handling. Resolve the opener again after an editor rebuild.
function widgetDialog(row, title) {
	closeTools();
	var cur = st, trigger, box = el('dialog', 'tg-db-tools'), head = el('div', 'tg-db-tool-head');
	function action(id, label, fn, caption) {
		var b = button(caption || '', fn, label);
		b.prepend(icon(id));
		return b;
	}
	function group(label, list) {
		list.setAttribute('role', 'group');
		list.setAttribute('aria-label', label);
		box.append(el('b', 'tg-db-tool-label', label), list);
	}
	function close(restore) {
		if (cur.panel && cur.panel.box === box) { cur.panel = null; }
		if (trigger) { trigger.setAttribute('aria-expanded', 'false'); }
		window.removeEventListener('resize', place);
		cur.board.style.removeProperty('--db-tools-room');
		box.remove();
		if (restore && trigger && trigger.isConnected) { trigger.focus({ preventScroll: true }); }
	}
	function place() {
		if (!trigger || !trigger.isConnected) { close(); return; }
		var w = document.documentElement.clientWidth, h = window.innerHeight;
		var tile = trigger.parentNode, rect = tile.getBoundingClientRect();
		if (row) {
			// x8 is a requested half row. A narrow grid or spare tracks can
			// make it exactly as wide as x16. Report the actual preview.
			var grid = tile.parentNode, note = box.querySelector('.tg-db-width-note');
			var message = '';
			if (row[1] < 4 && grid === cur.grid && rect.width > grid.clientWidth * row[1] / 4 + 2) {
				message = rect.width >= grid.clientWidth - 1 ?
					(w <= 980 || cur.phone ? _('Full row on this screen') : _('Expanded to fill the row')) :
					_('Expanded into free space');
			}
			text(note, message);
		}
		var bw = box.offsetWidth, bh = box.offsetHeight, mobile = w <= 700;
		// Leave room to scroll even the very last card above the phone sheet.
		cur.board.style.setProperty('--db-tools-room', (bh + 20) + 'px');
		var left = rect.right + 12, top = rect.top - 20;
		var beside = !mobile && (left + bw <= w - 10 || rect.left >= bw + 22);
		if (mobile) { left = (w - bw) / 2; top = h - bh - 10; }
		else if (beside) {
			if (left + bw > w - 10) { left = rect.left - bw - 12; }
		} else {
			left = rect.left + (rect.width - bw) / 2;
			top = rect.top > bh + 38 ? rect.top - bh - 34 : rect.bottom + 10;
		}
		top = Math.max(10, Math.min(top, h - bh - 10));
		box.style.left = Math.round(Math.max(10, Math.min(left, w - bw - 10))) + 'px';
		box.style.top = Math.round(top) + 'px';
		// Keep the reading in view when changing size causes a grid reflow.
		var limit = mobile || (!beside && top >= rect.top) ? top - 10 : h - 10;
		var shift = Math.min(rect.bottom, rect.top + 250) - limit;
		if (rect.top < 32 || shift > 0) { window.scrollBy(0, Math.min(rect.top - 32, shift > 0 ? shift : 0)); }
	}
	box.setAttribute('aria-label', title);
	box.setAttribute('popover', 'auto');
	head.append(el('strong', '', title), action('close', _('Close'), function() { close(true); }));
	box.appendChild(head);
	function open(update, initialGroup) {
		function refresh() {
			trigger = update();
			if (!trigger) { close(); return; }
			trigger.setAttribute('aria-expanded', 'true');
			place();
		}
		cur.panel = { box: box, row: row, refresh: refresh, close: close };
		cur.board.appendChild(box);
		box.onkeydown = function(e) {
			if (e.key === 'Escape') { e.preventDefault(); close(true); }
		};
		if (box.showPopover) {
			box.showPopover();
			box.onbeforetoggle = function(e) { if (e.newState === 'closed') { close(); } };
		} else {
			// Older WebViews have native dialogs but no Popover API.
			box.showModal();
			box.oncancel = function() { close(true); };
			box.onclick = function(e) {
				var r = box.getBoundingClientRect();
				if (e.target === box && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) { close(true); }
			};
		}
		refresh();
		if (!box.isConnected) { return; }
		window.addEventListener('resize', place);
		var selected = initialGroup.querySelector('[aria-pressed=true]');
		if (selected) { selected.focus({ preventScroll: true }); }
	}
	return { box: box, action: action, group: group, open: open, place: place, close: close };
}
function showTools(row, fieldsFirst) {
	var cur = st, key = row[0], choices = styles(key);
	var dialog = widgetDialog(row, widgetLabel(key)), box = dialog.box;
	var action = dialog.action, group = dialog.group, close = dialog.close, place = dialog.place;
	var backdrops = el('div', 'tg-db-options tg-db-backdrops');
	var sizesRow = el('div', 'tg-db-options'), styleRow = el('div', 'tg-db-options tg-db-style');
	var actions = el('div', 'tg-db-tool-actions'), position = el('span');
	function refresh() {
		var rows = cur.edit ? visibleDraft() : [], i = rows.indexOf(row);
		if (i < 0 || !cur.cards[i]) { return; }
		var trigger = cur.cards[i].node.parentNode.querySelector('.tg-db-handle');
		position.textContent = (i + 1) + ' / ' + rows.length;
		heights.value = row[3] || 0;
		earlier.disabled = !i;
		later.disabled = i === rows.length - 1;
		Array.from(sizesRow.children).forEach(function(b) {
			b.setAttribute('aria-pressed', String(b.textContent === sizeLabel(row)));
		});
		Array.from(backdrops.children).forEach(function(b) {
			b.setAttribute('aria-pressed', String(b.value === (row[6] || '')));
		});
		Array.from(styleRow.children).forEach(function(b) {
			b.setAttribute('aria-pressed', String(b.value === (row[2] === 'half' ? '' : row[2] || '')));
		});
		return trigger;
	}
	if (key === 'cell') {
		var chooser = el('details', 'tg-db-field-options');
		chooser.open = !!fieldsFirst;
		chooser.append(el('summary', '', _('Fields')), cellChoices(row));
		chooser.ontoggle = place;
		box.appendChild(chooser);
	}
	editorSizes(row, cur.phone).forEach(function(choice) {
		var label = choice.label;
		var option = button(label, function() {
			if (sizeLabel(row) === label) { return; }
			remember();
			chooseSize(row, choice);
			build();
		}, choice.half ? label + ' · ' + _('Half height') : _('Width') + ' ' + label);
		option.style.setProperty('--db-choice', choice.wide ? '37.5%' : choice.span * 25 + '%');
		if (choice.half) { option.classList.add('tg-db-half'); }
		sizesRow.appendChild(option);
	});
	sizesRow.classList.add('tg-db-widths');
	group(_('Width'), sizesRow);
	var note = el('small', 'tg-db-width-note');
	note.setAttribute('role', 'status');
	box.appendChild(note);
	var heights = el('select', 'tg-db-heights');
	heightLabels().forEach(function(label,i) {
		if (!contentHeight(key) || !i || row[3] === i) { heights.add(new Option(label, i)); }
	});
	heights.setAttribute('aria-label', _('Height'));
	heights.onchange = function() {
		remember();
		row[3] = +heights.value;
		if (row[3] && (row[2] === 'half' || row[2] === 'compact')) { row[2] = ''; }
		build();
	};
	// Long forms grow with the number of fields. A minimum height
	// cannot shrink them. Allow clearing an old explicit setting.
	if (heights.length > 1) { group(_('Height'), heights); }
	if (isNetwork(key)) {
		[['', _('Auto')], ['none', _('None')], ['num', _('Numbers')], ['icon', _('Icons')]].forEach(function(item) {
			var choice = button(item[1], function() {
				if ((row[6] || '') === item[0]) { return; }
				remember();
				if (item[0]) { row[6] = item[0]; } else { row.pop(); }
				build();
			});
			choice.value = item[0];
			backdrops.appendChild(choice);
		});
		group(_('Card background'), backdrops);
	}
	if (widgetRules(key).fit) {
		box.appendChild(toggle(_('Hide when unavailable'), !!row[4], function(on) {
			remember();
			if (on) { row[4] = true; } else { row.pop(); }
			build();
		}));
	}
	var modes = panelModes(key);
	if (isGroup(key)) { groupEditor(row,dialog); }
	if (modes.length) {
		var selected = (row[2] || modes[0]).replace(/fixed$/, '');
		group(_('Display'), modePicker(key, selected, function(id) {
			remember(); selected = id; row[2] = id + (/fixed$/.test(row[2]) ? 'fixed' : ''); build();
		}));
		if (key === 'compare' || key === 'rates') {
			box.appendChild(toggle(key === 'rates' ? _('Keep the scale at 10 Mbps or higher') : _('Fixed scale'), /fixed$/.test(row[2]), function(on) {
				remember(); row[2] = selected + (on ? 'fixed' : ''); build();
			}));
		}
	} else if (choices.length) {
		var names = { '': _('Auto'), delta: _('Reference'), range: _('Range'),
			histogram: _('Histogram'), pace: _('Scale'), ring: _('Ring'), bars: _('Segments'), smooth: _('Smooth'), value: _('Numbers'), line: _('Line only') };
		[''].concat(choices).forEach(function(id) {
			var b = button(names[id], function() {
				if (id === (row[2] === 'half' ? '' : row[2] || '')) { return; }
				remember();
				// Compact ping cards use the existing half-height slot. A
				// styled one stores that height separately from its style.
				if (shortTile(row)) {
					row[2] = id || 'half'; heights.value = row[3] = id ? 1 : 0;
				} else { row[2] = id; }
				build();
			});
			b.value = id;
			b.prepend(icon(id || (key === 'quota' ? 'ring' : 'auto')));
			styleRow.appendChild(b);
		});
		group(_('Widget style'), styleRow);
	}
	function shift(delta) {
		var i = visibleDraft().indexOf(row);
		move(i, i + delta);
		if (earlier.disabled || later.disabled) { (earlier.disabled ? later : earlier).focus({ preventScroll: true }); }
	}
	var earlier = action('earlier', _('Move earlier'), function() { shift(-1); });
	var later = action('later', _('Move later'), function() { shift(1); });
	position.setAttribute('aria-live', 'polite');
	actions.append(earlier, position, later, action('hide', _('Remove widget'), function() {
		var i = visibleDraft().indexOf(row);
		close();
		remember();
		cur.edit.splice(cur.edit.indexOf(row), 1);
		build();
		focusWidget(Math.min(i, st.cards.length - 1));
	}, _('Hide')));
	box.appendChild(actions);
	dialog.open(refresh, sizesRow);
}
// A resize changes the draft exactly once on release. The pointer belongs
// to the grip throughout the gesture, including outside the card.
function resizeGrip(card, row) {
	var grip = el('button', 'tg-db-grip'), owner = st;
	grip.type = 'button';
	if (contentHeight(row[0])) { grip.classList.add('tg-db-width-grip'); }
	grip.title = _('Resize widget');
	grip.setAttribute('aria-label', grip.title + ' · ' + widgetLabel(row[0]));
	grip.onclick = function(e) { e.stopPropagation(); if (!e.detail) { showTools(row); } };
	grip.ondragstart = function(e) { e.preventDefault(); e.stopPropagation(); };
	grip.onpointerdown = function(e) {
		if (e.button !== 0 || !e.isPrimary || owner.saving) { return; }
		closeTools();
		e.preventDefault(); e.stopPropagation();
		var rect = card.getBoundingClientRect(), grid = card.closest('.tg-db-grid,.tg-db-strip');
		var options = editorSizes(row, owner.phone), unit = grid.clientWidth / 4;
		var autoHeight = contentHeight(row[0]);
		var next = row.slice(), badge = el('span', 'tg-db-resize-label');
		var preview = el('div', 'tg-db-resize-preview');
		var index = options.findIndex(function(o) { return o.label === sizeLabel(row); }), base = row[3] || (sizeLabel(row) === 'x1' ? 1 : 2);
		preview.appendChild(badge);
		card.appendChild(preview);
		card.draggable = false;
		grip.setPointerCapture(e.pointerId);
		function drag(ev) {
			var dx = (ev.clientX - e.clientX) * (getComputedStyle(card).direction === 'rtl' ? -1 : 1);
			var dy = ev.clientY - e.clientY;
			var pos = index;
			if (Math.abs(dx) >= 16) {
				var sign = dx < 0 ? -1 : 1;
				pos = Math.max(0, Math.min(options.length - 1, index + sign * (1 + Math.floor((Math.abs(dx) - 16) / Math.max(48, unit * 0.65)))));
			}
			next = row.slice();
			if (pos !== index) { chooseSize(next, options[pos]); }
			var height = autoHeight ? base : Math.max(1, Math.min(3, base + Math.round(dy / 55)));
			if (height !== base) {
				if (next[2] === 'half' || next[2] === 'compact') { next[2] = ''; }
				next[3] = height;
			}
			preview.style.width = Math.max(44, Math.min(grid.getBoundingClientRect().right - rect.left, rect.width + unit * (next[1] - row[1]))) + 'px';
			var short = sizeLabel(next) === 'x1';
			preview.style.height = (short ? 44 : Math.max(44, rect.height + (height - base) * 55)) + 'px';
			text(badge, sizeLabel(next) + (autoHeight || short ? '' : ' · ' + heightLabels()[next[3] || 0]));
		}
		function finish(ev) {
			grip.onpointermove = grip.onpointerup = grip.onpointercancel = grip.onlostpointercapture = null;
			preview.remove(); card.draggable = true;
			if (ev.type !== 'pointerup' || st !== owner || !st.edit || !st.edit.includes(row) || !card.isConnected) { return; }
			if (JSON.stringify(row) === JSON.stringify(next)) { showTools(row); return; }
			remember(); row.splice.apply(row, [0, row.length].concat(next)); build();
		}
		grip.onpointermove = drag;
		grip.onpointerup = grip.onpointercancel = grip.onlostpointercapture = finish;
		drag(e);
	};
	card.appendChild(grip);
}
function heightLabels() { return [_('Auto'), _('Compact'), _('Standard'), _('Tall')]; }
function panelLabels() {
	return { answers: _('Replies'), delay: _('Latency'), smart: _('By status'), quota: _('SIM traffic limit'), link: _('Internet priority'),
		signal: _('Signal'), bands: _('Carriers'), temps: _('Temperatures'), session: _('Connection'),
		events: _('Events'), cycle: _('Auto-rotate'), cells: _('RSRP by carrier'), aerials: _('RSRP by antenna'),
		rates: _('Traffic'), latency: _('Ping'), scales: _('Scales'), plot: _('Chart') };
}
function modePicker(key, selected, pick) {
	var names = panelLabels(), select = el('select', 'tg-db-mode');
	select.setAttribute('aria-label', widgetLabel(key));
	panelModes(key).forEach(function(k) { select.add(new Option(names[k], k)); });
	select.value = selected;
	select.onchange = function() { pick(select.value); };
	return select;
}
function toggle(label, checked, action) {
	var box = el('input'), line = el('label', 'tg-db-toggle');
	box.type = 'checkbox'; box.checked = checked;
	box.onchange = function() { action(box.checked); };
	line.append(box, document.createTextNode(label));
	return line;
}
function editTools(card, row, i) {
	var key = row[0], handle = el('button', 'tg-db-action tg-db-handle', sizeLabel(row));
	handle.type = 'button';
	handle.title = _('Customize') + ' · ' + widgetLabel(key);
	handle.setAttribute('aria-label', handle.title + ' · ' + sizeLabel(row));
	handle.setAttribute('aria-haspopup', 'dialog');
	handle.setAttribute('aria-expanded', 'false');
	handle.appendChild(icon('widgets'));
	card.appendChild(handle);
	resizeGrip(card, row);
	var wasOpen;
	card.onpointerdown = function() { wasOpen = st.panel && st.panel.row === row; };
	card.onclick = function(e) {
		if ((e.detail && wasOpen) || (st.panel && st.panel.row === row)) { closeTools(); }
		else { showTools(row); }
	};
	card.draggable = true;
	card.ondragstart = function(e) {
		closeTools();
		st.drag = i;
		e.dataTransfer.effectAllowed = 'move';
		e.dataTransfer.setData('text/plain', key);
	};
	card.ondragover = function(e) { if (st.drag != null) { e.preventDefault(); } };
	card.ondrop = function(e) {
		if (st.drag == null) { return; }
		e.preventDefault(); move(st.drag, i, true); st.drag = null;
	};
	card.ondragend = function() { st.drag = null; };
}
// Keep the actual SIM, address, traffic and temperature elements. Their
// popovers, visibility rules and privacy masks belong to the Network page.
function prepareSummary(anchor) {
	var general = anchor.querySelector('.tginfo-general');
	if (!general) { return; }
	var label = function(selector, str) {
		var n = general.querySelector(selector);
		if (n) { n.dataset.dbLabel = str; }
	};
	label('#mode', _('On air'));
	var operator = general.querySelector('#operator'), inbox = general.querySelector('#smsenv');
	if (operator && inbox) {
		st.provider = { name: operator, inbox: inbox, home: inbox.parentNode, row: el('div', 'tg-db-provider') };
	}
	st.modeInfo = general.querySelector('#mode');
	st.summary = anchor;
	summaryLayout();
}
// The layout belongs to the selected view, even before the first reading
// or while a busy modem has no fresh metrics.
function summaryLayout() {
	if (!st.summary) { return; }
	var modern = document.documentElement.classList.contains('tg-modern');
	st.summary.classList.toggle('tg-db-ready', modern);
	inlineInbox(modern);
}
// Keep a single link, including its current count and click target. The
// native SIM switcher can move to a separate panel on phones.
function inlineInbox(show) {
	var p = st.provider;
	if (!p || show === !!p.row.parentNode) { return; }
	if (show) {
		p.name.before(p.row);
		p.row.append(p.name, p.inbox);
	} else {
		p.home.prepend(p.inbox);
		p.row.replaceWith(p.name);
	}
}
function totalWidth(rows) {
	if (!rows.length || !rows.every(function(c) { return c.width > 0; })) { return ''; }
	return rows.reduce(function(sum, c) { return sum + c.width; }, 0) + ' MHz';
}
function beginEditor() {
	st.notice = '';
	st.previous = st.layout;
	// Keep the scope of this draft stable if a modem appears before Save.
	st.editNetwork = st.noModem;
	st.layoutEdited = false;
	st.undo = [];
	st.edit = copy(rowsForView());
	collectPanels();
	// Collapsed optional cards remain available in the editor.
	(st.layout || []).forEach(function(r, i) {
		if (r[4] && enabled(r[0]) && !st.edit.some(function(v) { return v[0] === r[0]; })) { st.edit.splice(i, 0, r.slice()); }
	});
	st.editStart = new Set(st.edit.map(function(r) { return r[0]; }));
	st.editorSeen = new Set(autoKeys.filter(discovered));
	st.selected = 0;
	build();
}
function heading(anchor) {
	var head = el('div', 'tg-db-head'), group = el('div', 'tg-db-switch');
	var edit = button(_('Customize'), beginEditor);
	edit.prepend(icon('widgets'));
	edit.title = _('Customize');
	edit.setAttribute('aria-label', edit.title);
	group.appendChild(edit);
	head.hidden = true;
	head.appendChild(group);
	var row = document.querySelector('.tg-view-context');
	if (row) {
		var old = row.querySelector('.tg-db-head');
		if (old) { old.remove(); }
		row.appendChild(head);
	} else { anchor.parentNode.insertBefore(head, anchor); }
	return head;
}
function resetEditor() {
	remember();
	if (st.phone) {
		// Inherit even future changes to the main layout after Save.
		var shared = st.shared && st.shared[st.simple ? 'simple' : 'pro'];
		st.edit = copy(shared && shared.rows || automatic()).filter(function(r) { return enabled(r[0]); });
		st.inherit = true;
	} else { st.edit = automatic(); }
	st.editorSeen = new Set(autoKeys.filter(discovered));
	build();
}
function preset(id) {
	var net = netRows(), signal = available(st.rows[0]).map(function(key) { return [key,1]; });
	switch (id) {
	case 'compact': return net.concat([['stack',2,'signal',1],['traffic',1,'value'],['time',1,'value']]);
	case 'monitor': return net.concat([['stack',2,'cycle'],['compare',2,'rates'],['temp',1],['traffic',2],['time',1],['hist',4]]);
	case 'antenna': return [['ant',2],['compare',2,'aerials']].concat(signal,[['carriers',4],['neighbors',4],['hist',4]]);
	case 'radio': return signal.concat([['stack',2,'bands'],['compare',2,'cells'],['ant',2],['carriers',2],
		['freq',4],['cell',4],['neighbors',4],['trial',4],['hist',4]]);
	case 'multi': return net.map(function(r) { return r[0] === 'route' ? ['route',4] : r; })
		.concat([['compare',2,'latency'],['stack',2,'session'],['traffic',2],['time',1],['temp',1],['hist',4]]);
	default: return [];
	}
}
function previewLayout(rows) {
	var usable = rows.filter(function(row) { return enabled(row[0]); });
	if (!valid(usable)) { throw Error(); }
	closeTools(); remember();
	st.edit = usable;
	collectPanels();
	st.editorSeen = new Set(autoKeys);
	build();
}
// Checks are portable by position within each group. Never serialize host
// names, custom labels, readings, or device-specific identifiers.
function portableKey(key, importing) {
	var kind = tileKind(key);
	if (!kind) { return key; }
	var list = Object.keys(st.tiles).filter(function(k) { return tileKind(k) === kind; });
	if (!importing) { return kind + '-' + list.indexOf(key); }
	var index = key.slice(kind.length + 1);
	if (!/^(0|[1-9][0-9]?)$/.test(index)) { throw Error(); }
	return list[+index];
}
function portableDraft() {
	var rows = copy(st.edit);
	rows.forEach(function(r) { r[0] = portableKey(r[0], false); });
	return encodeLayout(rows, []);
}
function previewDraft(layout) {
	var data = decodeLayout('1:' + layout);
	if (!data.rows || data.rows.length !== data.known.length) { throw Error(); }
	data.rows.forEach(function(r) { r[0] = portableKey(r[0], true); });
	previewLayout(data.rows.filter(function(r) { return r[0]; }));
}
function exportLayout() {
	var json = JSON.stringify({ schema: '5gmodem-layout/1', layout: portableDraft() });
	var a = el('a'), url = URL.createObjectURL(new Blob([json], { type: 'application/json' }));
	a.href = url; a.download = '5gmodem-layout.json'; a.click();
	setTimeout(function() { URL.revokeObjectURL(url); }, 1000);
}
function importLayout(file) {
	var owner = st, draft = st.edit;
	if (!file) { return; }
	return Promise.resolve().then(function() {
		if (file.size > 16384) { throw Error(); }
		return file.text();
	}).then(function(raw) {
		if (st !== owner || st.edit !== draft || st.saving) { return; }
		var value = JSON.parse(raw);
		if (value.schema !== '5gmodem-layout/1' || typeof value.layout !== 'string') { throw Error(); }
		previewDraft(value.layout);
	}).catch(function() {
		if (st !== owner || st.edit !== draft || st.saving) { return; }
		st.notice = _('Invalid or incompatible layout'); controls();
	});
}
// The modem summary is shared across tabs. Keep its draft in the same undo
// stack as the grid, but don't fork an inherited phone layout to change it.
function discardLook() {
	if (st && st.lookDraft) {
		mutil.applyLook(st.shared.look);
		st.lookDraft = null;
	}
}
function modemHandle(editing) {
	if (!st || !st.summary) { return; }
	var open = st.summary.querySelector('.tg-db-modem-open');
	if (!editing) {
		if (open) {
			if (st.previewContent) { st.previewContent.removeAttribute('inert'); st.previewContent = null; }
			open.remove();
		}
		return;
	}
	if (open) { return; }
	// The preview also covers keyboard users. Leave any pre-existing
	// inert state alone when closing the editor.
	st.previewContent = st.summary.querySelector('.tginfo-general:not([inert])');
	if (st.previewContent) { st.previewContent.setAttribute('inert', ''); }
	var wasOpen;
	open = button('', function() {
		if (wasOpen || open.getAttribute('aria-expanded') === 'true') { closeTools(); }
		else { modemOptions(); }
		wasOpen = false;
	}, _('Customize') + ' · ' + _('Modem'));
	open.onpointerdown = function() { wasOpen = open.getAttribute('aria-expanded') === 'true'; };
	open.classList.add('tg-db-modem-open');
	open.setAttribute('aria-haspopup', 'dialog');
	open.setAttribute('aria-expanded', 'false');
	var label = el('span', 'tg-db-handle', _('Modem'));
	label.appendChild(icon('widgets'));
	open.appendChild(label);
	st.summary.appendChild(open);
}
function previewLook(look, field, value) {
	if (look[field] === value) { return false; }
	remember(true);
	look[field] = value;
	var extra = look.color === 'auto' && !look.hidden ? '' : '-' + look.color + '-' + look.hidden.toString(16).padStart(3, '0');
	st.lookDraft = look.revision + ':' + look.tint + '-' + look.meter + extra;
	mutil.applyLook(st.lookDraft);
	return true;
}
// The shared preference belongs to appearance, even in a phone-only
// preview. Do not copy it to each row or replace per-widget choices.
function meterDefaults() {
	var group = el('div', 'tg-db-meter-default'), label = _('Meter style for Auto widgets');
	var options = el('div', 'tg-db-options'), look = mutil.applyLook(st.lookDraft || st.shared.look);
	options.setAttribute('role','group');
	options.setAttribute('aria-label', label);
	mutil.meterOptions().forEach(function(pair) {
		var choice = button('', function() {
			if (!previewLook(look, 'meter', pair[0])) { return; }
			closeTools();
			build();
			st.tools.querySelector('.tg-db-meter-default [aria-pressed=true]').focus({ preventScroll: true });
		}, pair[1], look.meter === pair[0]);
		choice.value = pair[0];
		choice.append(icon(pair[0] === 'auto' ? 'smooth' : pair[0]), el('span', '', pair[1]));
		options.appendChild(choice);
	});
	group.append(el('span', '', label), options);
	return group;
}
function modemOptions() {
	var dialog = widgetDialog(null, _('Modem')), look;
	var panel = el('div', 'tg-db-modem-options');
	var tint = el('div', 'tg-db-modem-picks'), palette = el('div', 'tg-db-modem-picks');
	var fields = el('div', 'tg-db-modem-picks');
	function refresh() {
		look = mutil.applyLook(st.lookDraft || st.shared.look);
		function mark(group, check) {
			Array.from(group.children).forEach(function(b) { b.setAttribute('aria-pressed', String(check(b.value))); });
		}
		mark(tint, function(k) { return k === look.tint; });
		mark(palette, function(k) { return k === look.color; });
		mark(fields, function(k) { return !(look.hidden & (1 << mutil.summaryFields.indexOf(k))); });
		palette.hidden = look.tint === 'none';
		return st.summary.querySelector('.tg-db-modem-open');
	}
	function change(field, value) {
		if (!previewLook(look, field, value)) { return; }
		st.tools.querySelector('.tg-db-undo').disabled = false;
		st.panel.refresh();
	}
	function pick(group, key, label, fn) {
		var b = button(label, fn);
		b.value = key;
		group.appendChild(b);
	}
	[['none', _('No color')], ['soft', _('Soft')], ['full', _('Vivid')]].forEach(function(option) {
		pick(tint, option[0], option[1], function() { change('tint', option[0]); });
	});
	[['auto', _('Network type')], ['blue', _('Blue')], ['green', _('Green')],
		['purple', _('Purple')], ['rose', _('Rose')]].forEach(function(option) {
		pick(palette, option[0], option[1], function() { change('color', option[0]); });
	});
	var names = { phone: _('Phone'), apn: 'APN', ip: 'IP', temp: _('Temperature'), distance: _('Distance'),
		rank: 'MIMO', clock: _('Connection time'), traffic: _('Traffic'), speed: _('Speed'), logo: _('Operator logo') };
	mutil.summaryFields.forEach(function(k, i) {
		pick(fields, k, names[k], function() { change('hidden', look.hidden ^ (1 << i)); });
	});
	palette.classList.add('tg-db-palette');
	fields.classList.add('tg-db-modem-fields');
	panel.append(el('b', '', _('Modem card background')), tint, palette, el('b', '', _('Fields')), fields);
	dialog.box.appendChild(panel);
	dialog.open(refresh, tint);
}
function nextGroup() {
	if (networkOnly()) { return; }
	return groupKeys.find(function(key) { return !st.edit.some(function(r) { return r[0] === key; }); });
}
function addable() {
	var free = nextGroup();
	return Object.keys(catalog).concat(Object.keys(st.tiles)).filter(function(k) {
		return (!isGroup(k) || k === free) && enabled(k) && !st.edit.some(function(r) { return r[0] === k; });
	});
}
function addWidget(key) {
	if (!addable().includes(key)) { return; }
	closeTools();
	remember();
	var row = defaultWidget(key);
	if (key === 'route') { st.edit.unshift(row); }
	else { addAutomatic(st.edit,row); }
	build();
	focusWidget(visibleDraft().indexOf(row));
	if (isGroup(key)) { showTools(row); }
}
// The gallery only formats readings already on this page. In particular do
// not mount a live form, run a probe or start fetching SIM statistics here.
function openGallery(trigger) {
	var dialog = widgetDialog(null,_('Gallery')), grid = el('div','tg-db-gallery');
	var c = st.rows[0], free = nextGroup();
	var keys = addable();
	if (free) { keys = [free].concat(keys.filter(function(k) { return k !== free; })); }
	keys.forEach(function(k) {
		var choice = button('',function() { addWidget(k); });
		choice.dataset.add = k;
		var label = el('span',tileKind(k) ? 'tg-private-field' : '',isGroup(k) ? _('Create group') : widgetLabel(k));
		choice.appendChild(label);
		var key = c && (k in c.data || k === 'temp' ? k : k === 'chart' || k === 'stack' ? available(c)[0] : null);
		if (key) {
			var reading = groupReading(key,c), svg = graph(1);
			choice.append(el('b','',fmt(reading.value)+' '+fieldInfo(key)[1]));
			if (reading.series.length > 1) { paintGraph(svg,reading.series,reading.x); choice.appendChild(svg); }
		} else if (isGroup(k)) {
			var preview = el('span','tg-db-gallery-grid');
			['rsrp','sinr','rsrq','rssi'].forEach(function(f) { preview.appendChild(el('small','',fieldInfo(f)[0]+' '+fmt(c.data[f]))); });
			choice.appendChild(preview);
		} else {
			var values = !c ? {} : { time:st.time == null ? '—' : networkcard.formatDuration(st.time),traffic:st.rx,
				ant:(c.ports || '').split(/\s+/).filter(Boolean).map(function(r) { return fmt(num(r.split(':')[1])); }).join(' · '),
				carriers:st.rows.map(function(r) { return r.band; }).filter(Boolean).join(' + '),cell:c.band,
				rates:'↓ '+fmt(groupReading('down',c).value)+' '+_('Mbps') };
			var glyph = {modems:'services',watchdog:'ping',quality:'ping',handover:'hist',gps:'gps',second:'second',timeline:'hist',checks:'ping',quota:'pace',route:'later'};
			choice.appendChild(values[k] ? el('b','',values[k]) : icon(glyph[k] || tileKind(k) || (marks[k] ? k : 'auto')));
		}
		grid.appendChild(choice);
	});
	if (!keys.length) { grid.appendChild(el('small','',_('No data'))); }
	dialog.box.appendChild(grid);
	dialog.open(function() { return trigger; },grid);
}

// Preset names travel as UTF-8 bytes so both shell and JSON backends only
// need the same small ASCII alphabet. Decode into text nodes only.
function setName(raw) {
	if (!/^(?:[a-f0-9]{2}){1,96}$/.test(raw)) { throw Error(); }
	return decodeURIComponent(raw.replace(/../g,'%$&'));
}
function openSets(trigger) {
	var owner = st, edit = st.edit, dialog = widgetDialog(null,_('My sets'));
	var list = el('div','tg-db-sets'), notice = el('small','tg-db-notice',_('Loading…'));
	var mode = st.simple ? 'simple' : 'pro';
	dialog.box.append(list,notice);
	notice.setAttribute('role','status');
	dialog.open(function() { return trigger; },list);
	function live() { return owner === st && edit === st.edit && dialog.box.isConnected; }
	function request(args) {
		list.inert = true;
		requestLayouts(['sets',mode].concat(args || [])).then(function(sets) {
			if (!live()) { return; }
			if (!sets) { text(notice,_('Layout changed on another device. Cancel to load the latest version.')); return; }
			text(notice,'');
			list.replaceChildren();
			['1','2','3','4'].forEach(function(slot) {
				var record = (sets[slot] || '0:none:auto').split(':'), title = record[1] === 'none' ? '' : setName(record[1]);
				var line = el('div'), label = _('Set name')+' '+slot;
				var field = el('input','tg-private-field');
				field.placeholder = label;
				field.maxLength = 24;
				field.setAttribute('aria-label',label);
				field.value = title;
				line.appendChild(field);
				if (title) {
					line.appendChild(button(_('Preview'),function() {
						try { previewDraft(record[2]); }
						catch (e) { text(notice,_('Invalid or incompatible layout')); }
					}));
				}
				line.appendChild(button(_('Save'),function() {
					var input = field.value.trim();
					if (!input) { field.focus(); return; }
					if (title && !window.confirm(_('Replace saved set?'))) { return; }
					var hex = Array.from(new TextEncoder().encode(input),function(n) { return n.toString(16).padStart(2,'0'); }).join('');
					request([slot,record[0],hex+':'+portableDraft()]);
				}));
				if (title) {
					var remove = button('',function() {
						if (window.confirm(_('Delete saved set?'))) { request([slot,record[0],'none:auto']); }
					},_('Delete'));
					remove.appendChild(icon('close'));
					line.appendChild(remove);
				}
				list.appendChild(line);
			});
			list.inert = false;
			dialog.place();
		}).catch(function() {
			if (live()) { text(notice,_('Could not save the block order')); }
		});
	}
	request();
}

function layoutLibrary() {
	var line = el('div', 'tg-db-library'), templates = el('select', 'tg-db-templates');
	var target = el('select', 'tg-db-target');
	target.setAttribute('aria-label', _('Layout'));
	target.add(new Option(_('Main layout'), 'main'));
	target.add(new Option(_('Phone layout'), 'phone'));
	target.value = st.phone ? 'phone' : 'main';
	target.onchange = function() {
		if (st.undo.length && !window.confirm(_('Discard unsaved layout changes?'))) {
			target.value = st.phone ? 'phone' : 'main'; return;
		}
		closeTools(); readTiles(!st.phone); beginEditor();
	};
	templates.setAttribute('aria-label', _('Templates'));
	templates.add(new Option(_('Templates'), ''));
	[['compact',_('Compact')],['monitor',_('Monitoring')],['antenna',_('Antenna alignment')],
		['radio',_('Radio engineering')],['multi',_('Multiple modems')]].forEach(function(pair) {
		if (!st.simple || pair[0] !== 'radio') { templates.add(new Option(pair[1], pair[0])); }
	});
	templates.onchange = function() { if (templates.value) { previewLayout(preset(templates.value)); } };
	var file = el('input');
	file.type = 'file'; file.accept = '.json,application/json'; file.hidden = true;
	file.onchange = function() { return importLayout(file.files[0]); };
	var download = button(_('Export'), exportLayout);
	download.disabled = !st.edit.length;
	line.appendChild(target);
	if (!networkOnly()) { line.appendChild(templates); }
	line.append(button(_('Import'), function() { file.click(); }), download, file);
	var gallery = button(_('Gallery'),function() { openGallery(gallery); });
	var sets = button(_('My sets'),function() { openSets(sets); });
	gallery.classList.add('tg-db-gallery-btn');
	sets.classList.add('tg-db-sets-btn');
	line.append(gallery,sets);
	var free = nextGroup();
	if (free) {
		var create = button(_('Create group'),function() { addWidget(free); });
		create.classList.add('tg-db-create');
		line.appendChild(create);
	}
	if (st.shared) { line.appendChild(meterDefaults()); }
	return line;
}
function controls() {
	modemHandle(st.edit && st.shared && !networkOnly());
	st.tools.textContent = '';
	st.head.querySelectorAll('.tg-db-switch button').forEach(function(b) { b.disabled = !!st.edit; });
	st.board.dataset.view = st.edit ? 'edit' : 'overview';
	st.head.hidden = !st.loaded;
	if (st.edit) {
		var picker = el('select');
		picker.setAttribute('aria-label', _('Add widget'));
		picker.add(new Option('+ ' + _('Add widget'), ''));
		addable().forEach(function(k) { picker.add(new Option(widgetLabel(k), k)); });
		picker.disabled = picker.length <= 1;
		picker.onchange = function() {
			if (!picker.value) { return; }
			addWidget(picker.value);
		};
		var undo = button('', function() {
			var last = st.undo.pop();
			st.edit = last.rows;
			st.editorSeen = last.seen;
			st.inherit = last.inherit;
			st.lookDraft = last.look;
			st.layoutEdited = last.layoutEdited;
			if (st.shared) { mutil.applyLook(st.lookDraft || st.shared.look); }
			build();
			st.tools.querySelector('.tg-db-undo:enabled, .tg-db-primary').focus({ preventScroll: true });
		}, _('Undo'));
		undo.classList.add('tg-db-undo');
		undo.appendChild(icon('undo'));
		undo.disabled = !st.undo.length;
		var save = button(_('Save'), saveLayout);
		save.classList.add('tg-db-primary');
		save.disabled = !st.edit.length;
		st.tools.append(picker, undo, button(st.phone ? _('Use main layout') : _('Reset'), resetEditor),
			button(_('Cancel'), function() {
				readTiles();
				build();
				if (st.refresh) { loadShared(true); }
			}), save);
		st.tools.appendChild(layoutLibrary());
		if (st.notice) {
			var notice = el('small', 'tg-db-notice', st.notice);
			notice.setAttribute('role', 'alert');
			st.tools.appendChild(notice);
		}
	}
}
function enabled(key) {
	if (networkOnly() && !worksWithoutModem(key)) { return false; }
	if (st.simple && !isNetwork(key) && !simpleExtras.includes(key) && !isGroup(key)) { return false; }
	if (key === 'neighbors') { return !!st.hasNeighbors; }
	if (key === 'trial') { return !!(st.live.trial && st.live.trial.firstElementChild); }
	if (blockKeys.includes(key)) {
		var block = st.live[key];
		return !!(block && docked() &&
			!block.hidden && block.style.display !== 'none');
	}
	if (key === 'ping' || key === 'services') { return false; }
	var kind = tileKind(key);
	if (kind && !st.tiles[key]) { return false; }
	return !isNetwork(key) || (docked() && st.net.tgModules.keys.indexOf(kind || key) >= 0);
}
function defaultWidget(key) {
	if (isGroup(key)) { return [key,2,'fabcd']; }
	if (key === 'stack') { return [key,2,'smart']; }
	if (key === 'route') { return [key, 1, 'compact']; }
	if (key === 'speed') { return [key, 0.5, 'compact']; }
	if (tileKind(key)) { return [key, 0.5, 'half']; }
	return [key, catalog[key][1]];
}
// A strip of short controls runs left to right. The previous smallest
// speed test (x2) can share the line too, with more room for the rates.
function shortStripLength(rows) {
	var count = 0, compact = false;
	while (count < rows.length && isNetwork(rows[count][0])) {
		var row = rows[count++];
		if (row[3] > 1) { return 0; }
		if (row[3] === 1 || row[2] === 'compact' || row[2] === 'half') { compact = true; }
		else if (row[0] !== 'speed' || row[1] !== 0.5) { return 0; }
	}
	return compact ? count : 0;
}
// Outside the short strip, adjacent half-height checks can share a column.
function shortTile(row) {
	return row[2] === 'half' || (row[2] === 'histogram' && row[1] === 0.5 && row[3] === 1);
}
function tileColumns(rows, single) {
	var columns = [];
	rows.forEach(function(row, i) {
		var last = columns[columns.length - 1];
		if (i > (single || 0) && shortTile(row) && last.length === 1 && shortTile(last[0])) {
			last.push(row);
		} else { columns.push([row]); }
	});
	return columns;
}
// Desktop leaves breathing room between the two groups, like Classic.
// Keep the requested widths here. Phones still fill each grid row.
function stripSpans(rows, columns, phone) {
	return columns === 8 ? rows.map(function(row) { return row[1] * 2; }) :
		fittedSpans(rows, columns, phone);
}
// Distribute unused tracks within each row. Filling old gaps with later
// cards would undo a user's move past a full-width section on screen.
function fittedSpans(rows, columns, phone, tall) {
	var sizes = [], lines = [], pinned = rows.length && rows[0][0] === 'route';
	var start = pinned ? 1 : 0, line;
	function longForm(index) {
		return rows[index][1] >= 2 && ['cell','freq','hist','carriers','neighbors','trial'].includes(rows[index][0]);
	}
	function short(index) {
		var row = rows[index];
		return row && row[1] <= 2 && !longForm(index) && !['route','ant'].includes(row[0]) && (row[1] < 2 || !['ttl','stack','compare','chart'].includes(row[0]));
	}
	if (pinned) {
		sizes[0] = columns === 8 ? rows[0][1] * 2 : columns;
		line = { left: columns - sizes[0], items: [] };
		lines.push(line);
	}
	for (var i = start; i < rows.length; i++) {
		var width = Math.min(columns, Math.max(phone ? 2 : 1, rows[i][1] * 2));
		if (columns === 4 && rows[i][0] === 'route') { width = columns; }
		sizes[i] = width;
		if (!line || line.left < width) {
			line = { left: columns, items: [] };
			lines.push(line);
		}
		// Pair a half-width form with contiguous short cards, on either
		// side. Each lane owns four tracks. No card may jump past a form.
		if (tall && columns === 8 && width === 4 && longForm(i)) {
			var leading = line.left < columns && !(pinned && line === lines[0]) &&
				line.items.every(short);
			var lanes = [], pos = i + 1;
			if (leading) { lanes.push({ left: line.left - 4, items: line.items }); }
			while (lanes.length < 2 && short(pos)) {
				var lane = { left: 4, items: [] };
				while (short(pos) && rows[pos][1] * 2 <= lane.left) {
					sizes[pos] = rows[pos][1] * 2;
					lane.left -= sizes[pos];
					lane.items.push(pos++);
				}
				lanes.push(lane);
			}
			if (lanes.length === 1 && lanes[0].items.length >= 2 && !leading) {
				// Two small controls can sit one above the other.
				var last = lanes[0].items.pop();
				lanes[0].left += sizes[last];
				lanes.push({ left: 4 - sizes[last], items: [last] });
			}
			if (lanes.length === 2 && (leading || line.left === columns)) {
				tall.add(i);
				lanes[0].side = lanes[1].side = true;
				lines.pop();
				lines.push(lanes[0], lanes[1]);
				line = null;
				i = pos - 1;
				continue;
			}
			if (leading) {
				line = { left: columns, items: [] };
				lines.push(line);
			}
			// A single short control would stretch to the height of the
			// whole table. Give the table the row when no stack fits.
			if (line.left === columns && short(i + 1)) { width = sizes[i] = columns; }
		}
		line.items.push(i);
		line.left -= width;
	}
	// Avoid a single stretched tile after a full row. Move only a
	// contiguous tail, never across a section, a stack or the top strip.
	lines.forEach(function(current, index) {
		var prev = lines[index - 1];
		if (!prev || current.side || prev.side || (pinned && index === 1) ||
		    current.left < columns / 2 || !prev.items.every(short) ||
		    !current.items.every(short) || current.items.length === 0) { return; }
		while (prev.items.length > 1) {
			var k = prev.items[prev.items.length - 1], width = sizes[k];
			if (current.left - prev.left <= width || !short(k) || rows[k][0] === 'speed') { break; }
			prev.left += width;
			current.left -= width;
			current.items.unshift(prev.items.pop());
		}
	});
	lines.forEach(function(line) {
		if (!line.left) { return; }
		if (!line.items.length) { sizes[0] = columns; return; }
		if (pinned && line === lines[0]) {
			var extra = Math.min(line.left, Math.max(0, 5 - sizes[0]));
			sizes[0] += extra;
			line.left -= extra;
		}
		// Prefer wider tiles for spare space. Keep equal neighbours within
		// one track of each other and keep compact controls compact.
		var grow = line.items.filter(function(k) { return rows[k][1] >= 1 && rows[k][0] !== 'speed'; });
		if (!grow.length) { grow = line.items; }
		for (var n = 0; n < line.left; n++) { sizes[grow[n % grow.length]]++; }
	});
	return sizes;
}
// A run of half-width forms occupies two columns. For each consecutive
// group, compare a pair and a taller card beside two or three shorter
// ones. A spanning card may be first or second in reading order.
function stackPlan(heights) {
	var n = heights.length, cost = [], best = [];
	cost[n] = 0;
	// Allow a full last row when packing it beside the previous table
	// would waste more than the height of a regular reading.
	cost[n - 1] = 160;
	for (var i = n - 2; i >= 0; i--) {
		cost[i] = Infinity;
		var sum = heights[i];
		for (var j = i + 1; j < Math.min(n, i + 4); j++) {
			sum += heights[j];
			var anchor = heights[i] >= heights[i + 1] ? i : i + 1;
			var space = Math.abs(sum - 2 * heights[anchor]) + cost[j + 1];
			if (space < cost[i]) {
				cost[i] = space;
				best[i] = { index: anchor, depth: j - i };
			}
		}
	}
	var plan = heights.map(function() { return 1; });
	for (i = 0; i < n - 1; i += best[i].depth + 1) {
		var a = heights[i], b = heights[i + 1];
		// If neither side has another card to stack, two natural rows
		// are preferable to an almost empty half of a very tall row.
		if (best[i].depth === 1 && Math.abs(a - b) > 160 && Math.max(a, b) > Math.min(a, b) * 1.8) {
			plan[i] = plan[i + 1] = 0;
		} else { plan[best[i].index] = best[i].depth; }
	}
	if (i === n - 1) { plan[i] = 0; }
	return plan;
}
// Measure the unstretched contents at half width. Retain the last
// half-width measurement for any promoted pair until the grid changes.
// Otherwise a table becoming shorter at full width could switch back
// and forth between the two layouts on every ResizeObserver callback.
function balanceForms(rows, cells, spans, tall) {
	var groups = [], observer, pending = false, from = 0, offset = spans.length;
	function fit(end) {
		if (end === from) { return; }
		var anchors = new Set(), widths = fittedSpans(rows.slice(from, end), 8, false, anchors);
		anchors.forEach(function(k) { tall.add(k + from); });
		spans.push.apply(spans, widths);
	}
	function half(i) {
		var item = rows[i];
		return item && item[1] === 2 &&
			['ant','carriers','reboot','freq','neighbors','trial','hist','cell'].includes(item[0]) &&
			!(item[0] === 'reboot' && i && rows[i - 1][0] === 'ttl' && rows[i - 1][1] === 2);
	}
	function balance(group) {
		var cards = group.cards, css = getComputedStyle(cards[0]);
		var spacing = parseFloat(css.paddingTop) + parseFloat(css.paddingBottom) +
			(parseFloat(css.marginTop) || 0) + (parseFloat(getComputedStyle(cards[0].parentNode).rowGap) || 0) + 2;
		var plan = stackPlan(cards.map(function(card, k) {
			if (!group.height[k] || card.style.getPropertyValue('--desktop-span') === '4') {
				group.height[k] = card.firstElementChild.offsetHeight;
			}
			return group.height[k] + spacing;
		}));
		cards.forEach(function(card, k) {
			var depth = String(plan[k] || 1), width = plan[k] ? '4' : '8';
			if (card.style.getPropertyValue('--form-depth') !== depth) { card.style.setProperty('--form-depth', depth); }
			if (card.style.getPropertyValue('--desktop-span') !== width) { card.style.setProperty('--desktop-span', width); }
		});
	}
	for (var i = 0; i < rows.length; i++) {
		if (!half(i)) { continue; }
		var start = i;
		while (half(i + 1)) { i++; }
		if (i === start) { continue; }
		fit(start);
		from = i + 1;
		var group = cells.slice(start + offset, i + offset + 1);
		groups.push({ cards: group, height: [] });
		group.forEach(function(card, k) {
			spans[start + offset + k] = 4;
			card.classList.add('tg-db-flow');
		});
	}
	fit(rows.length);
	if (!groups.length) { return; }
	function sync() {
		pending = false;
		if (!st || (observer && st.formObserver !== observer) || !groups[0].cards[0].isConnected) { return; }
		if (window.innerWidth <= 980 || st.host.classList.contains('tg-db-phone-preview') || st.board.hidden) { return; }
		groups.forEach(balance);
	}
	if (window.ResizeObserver) {
		observer = st.formObserver = new ResizeObserver(function() {
			if (!pending) { pending = true; window.requestAnimationFrame(sync); }
		});
		groups.forEach(function(group) {
			group.cards.forEach(function(card) { observer.observe(card.firstElementChild); });
		});
	}
	return sync;
}
function netRows() {
	// Import Classic visibility into the initial grid, but keep all enabled
	// modules available in the picker without writing the router's net_hidden.
	if (!st.simple && st.net && st.net.classList.contains('tg-arr-off')) { return []; }
	return ['route'].concat(Object.keys(st.tiles), 'speed').filter(enabled).map(defaultWidget);
}
// The same compact format is accepted by OpenWrt and Web. A hidden
// discovery is encoded with zero so it cannot reappear on the next poll.
var backgroundModes = ['none', 'num', 'icon'];
function encodeLayout(rows, known) {
	if (!rows) { return 'auto'; }
	var seen = new Set(), items = rows.map(function(row) {
		seen.add(row[0]);
		var width = row[2] === 'half' || row[2] === 'compact' ? 1 : row[1] * 4;
		return row[0] + '=' + width + (width !== 1 && row[2] ? '-' + row[2] : '') +
			(row[3] ? '-h' + row[3] : '') + (row[4] ? '-fit' : '') + (row[5] ? '-m' + row[5] : '') +
			(row[6] ? '-b' + backgroundModes.indexOf(row[6]) : '');
	});
	known.forEach(function(k) {
		if (!seen.has(k) && (tileKind(k) || autoKeys.includes(k))) { items.push(k + '=0'); seen.add(k); }
	});
	return items.join(',');
}
function decodeLayout(value) {
	if (typeof value !== 'string' || value.length > 8210 || !/^(0|[1-9][0-9]{0,8}):/.test(value)) { throw Error(); }
	var parts = value.split(':'), code = parts[1];
	if (code.length > 8192 || code.split(',').length > 128) { throw Error(); }
	if (parts.length !== 2) { throw Error(); }
	var result = { version: parts[0], rows: null, known: [] };
	if (code === 'auto') { return result; }
	result.rows = [];
	code.split(',').forEach(function(item) {
		var bg = /-b([012])$/.exec(item);
		if (bg) { item = item.slice(0, -3); }
		var fields = /-m([0-9a-f]{6})$/.exec(item);
		if (fields) { item = item.slice(0, -8); }
		var m = /^([a-z0-9-]+)=(0|1|2|4|8|12|16)(?:-([a-z]+))?(?:-h([123]))?(-fit)?$/.exec(item);
		if (!m || (bg && m[2] === '0') || (fields && (m[1] !== 'cell' || m[2] === '0')) || result.known.includes(m[1]) || (!tileKind(m[1]) &&
			!Object.prototype.hasOwnProperty.call(catalog, m[1]))) { throw Error(); }
		// A lone -fit is also a syntactically valid style token.
		if (m[3] === 'fit') {
			if (m[4] || m[5]) { throw Error(); }
			m[3] = ''; m[5] = '-fit';
		}
		if (isGroup(m[1]) && !validGroup(m[3])) { throw Error(); }
		if (['timeline','checks','modems','second','watchdog','quality','handover','gps'].includes(m[1]) && m[2] === '0') { throw Error(); }
		if ((m[2] === '0' && (m[3] || m[4] || m[5])) || (!isGroup(m[1]) && m[3] && m[3] !== 'wide' && !styles(m[1]).includes(m[3]))) { throw Error(); }
		result.known.push(m[1]);
		if (m[2] === '0') { return; }
		var row = [m[1], +m[2] / 4];
		if (m[2] === '1') {
			if (m[3] || m[4]) { throw Error(); }
			row = [m[1], m[1] === 'route' ? 1 : 0.5, tileKind(m[1]) ? 'half' : 'compact'];
		}
		if (m[3]) { row.push(m[3]); }
		if (m[4]) { row[3] = +m[4]; }
		if (m[5]) { row[4] = true; }
		if (fields) { row[5] = fields[1]; }
		if (bg) { row[6] = backgroundModes[bg[1]]; }
		result.rows.push(row);
	});
	if (!valid(result.rows)) { throw Error(); }
	return result;
}
function requestLayouts(args) {
	return fs.exec(settingsBin, ['widgets'].concat(args || [])).then(function(r) {
		if (r.code !== 0) { throw Error(); }
		var result = JSON.parse(r.stdout);
		if (result.conflict) { return null; }
		if (args && args[0] === 'sets') { return result.sets; }
		return { pro: decodeLayout(result.pro), simple: decodeLayout(result.simple),
			phonepro: decodeLayout(result.phonepro || '0:auto'), phonesimple: decodeLayout(result.phonesimple || '0:auto'),
			look: result.look || '0:soft-auto' };
	});
}
// Read the card appearance with the initial metrics. Widget discovery is
// needed for migrating old layouts, but not for the first paint of the card.
function preloadLayout() {
	if (!document.documentElement.classList.contains('tg-modern')) { return; }
	return requestLayouts().then(function(shared) {
		if (shared) { mutil.applyLook(shared.look); }
		return shared;
	}).catch(function() { return null; });
}
function legacyLayout(simple, tiles) {
	var saved = read(simple ? simpleKey : tileKey);
	if (saved !== undefined) {
		if (!saved || !valid(saved.rows) || !Array.isArray(saved.known)) { return null; }
		// In the first grid version unpinned native sections remained visible.
		return encodeLayout(saved.rows, saved.known.filter(function(k) {
			return typeof k === 'string' && (saved.unified || !autoKeys.includes(k));
		}));
	}
	if (simple) { return null; }
	var old = read(moduleKey), rows = [];
	if (old === undefined) {
		var first = read(layoutKey);
		if (!valid(first)) { return null; }
		rows = ['route'].concat(tiles.map(function(t) { return t.key; }), 'speed').map(defaultWidget).concat(first);
	} else if (valid(old)) {
		old.forEach(function(row) {
			if (row[0] !== 'ping' && row[0] !== 'services') { rows.push(row); return; }
			tiles.forEach(function(tile) { if (tile.kind === row[0]) { rows.push([tile.key, row[1]]); } });
		});
	}
	return valid(rows) ? encodeLayout(rows, []) : null;
}
function loadShared(force) {
	var cur = st;
	if (cur.loading || cur.edit || cur.saving || (!force && cur.loaded) ||
		(cur.net && !cur.net.tgModules.ready) || !document.documentElement.classList.contains('tg-modern')) { return; }
	cur.loading = true;
	cur.refresh = false;
	var tiles = cur.net ? cur.net.tgModules.tiles : [];
	var task = !cur.loaded && cur.shared ? Promise.resolve(cur.shared) : requestLayouts();
	['pro', 'simple'].forEach(function(mode) {
		task = task.then(function(shared) {
			if (!shared || shared[mode].version !== '0' || st !== cur) { return shared; }
			var legacy = legacyLayout(mode === 'simple', tiles);
			if (!legacy) { return shared; }
			// A second browser may have imported a layout during this request.
			return requestLayouts([mode, '0', legacy]).then(function(updated) {
				return updated || requestLayouts();
			});
		});
	});
	task.then(function(shared) {
		if (st !== cur || !shared || cur.edit || cur.saving) { return false; }
		var mode = cur.simple ? 'simple' : 'pro';
		var changed = !cur.loaded || !cur.shared || cur.shared[mode].version !== shared[mode].version ||
			cur.shared['phone' + mode].version !== shared['phone' + mode].version || cur.shared.look !== shared.look;
		if (cur.shared !== shared) { mutil.applyLook(shared.look); }
		cur.shared = shared;
		return changed;
	}, function() {
		// Keep the dashboard usable on a transient read failure. Saving will
		// require a known revision, never an unconditional overwrite.
		cur.refresh = true;
		return !cur.loaded;
	}).then(function(changed) {
		cur.loading = false;
		cur.loaded = true;
		if (st !== cur || cur.edit || !changed) { return; }
		readTiles();
		if (canRender()) { build(); }
	});
}
function saveLayout() {
	closeTools();
	if (st.saving || !valid(st.edit)) { return; }
	var cur = st, edit = cur.edit, mode = (cur.phone ? 'phone' : '') + (cur.simple ? 'simple' : 'pro');
	// Matching the network defaults says nothing about hidden modem widgets.
	var interrupted = cur.noModem && !cur.editNetwork;
	var reset = cur.phone ? cur.inherit : !interrupted && !(cur.editNetwork && cur.previous) && JSON.stringify(edit) === JSON.stringify(automatic());
	var rows = reset ? null : copy(edit);
	if (rows && cur.net) {
		// Preserve disabled controls while editing on a different modem.
		(cur.previous || ['route','speed'].map(defaultWidget)).forEach(function(row, i) {
			// A radio card removed before unplugging was deliberately hidden.
			if (interrupted && cur.editStart.has(row[0])) { return; }
			if (!enabled(row[0]) && !rows.some(function(r) { return r[0] === row[0]; })) { rows.splice(i, 0, row); }
		});
	}
	var known = Object.keys(cur.tiles).concat(autoKeys).filter(function(k) {
		return (autoKeys.includes(k) ? discovered(k) : enabled(k)) || (cur.known && cur.known.has(k)) ||
			(interrupted && cur.editStart.has(k));
	});
	if (!cur.shared) {
		cur.notice = _('Could not load the layout. Reload the page and try again.');
		controls();
		return;
	}
	cur.saving = true;
	cur.board.setAttribute('inert', '');
	cur.board.setAttribute('aria-busy', 'true');
	var args = [mode, cur.shared[mode].version, encodeLayout(rows, known)];
	if (cur.lookDraft && cur.lookDraft !== cur.shared.look) {
		// Editing only the card must not freeze the automatic widget order.
		if (!cur.layoutEdited) { args = ['look']; }
		args.push.apply(args, cur.lookDraft.split(':'));
	}
	requestLayouts(args).then(function(shared) {
		if (shared) { cur.shared = shared; mutil.applyLook(shared.look); }
		else { cur.refresh = true; cur.notice = _('Layout changed on another device. Cancel to load the latest version.'); }
		return !!shared;
	}, function() {
		cur.notice = _('Could not save the block order');
		return false;
	}).then(function(ok) {
		cur.saving = false;
		cur.board.removeAttribute('inert');
		cur.board.removeAttribute('aria-busy');
		if (st !== cur || (cur.edit && cur.edit !== edit)) { return; }
		if (ok) { readTiles(); }
		if (canRender()) { build(); }
	});
}
function phoneScreen() { return window.innerWidth <= 700; }
function readTiles(phone) {
	discardLook();
	st.simple = !!st.net && document.body.classList.contains('sc-simple');
	st.edit = null;
	st.editStart = null;
	st.editNetwork = false;
	st.known = null;
	st.layout = null;
	st.shape = null;
	st.tiles = Object.create(null);
	var tiles = st.net ? st.net.tgModules.tiles : [];
	tiles.forEach(function(tile) { st.tiles[tile.key] = tile; });
	var mode = st.simple ? 'simple' : 'pro', mobile = st.shared && st.shared['phone' + mode];
	st.phone = phone == null ? !!(phoneScreen() && mobile && mobile.rows) : phone;
	st.inherit = false;
	var saved = st.shared && (st.phone && mobile.rows ? mobile : st.shared[mode]);
	if (!saved || !saved.rows) { return; }
	var seen = st.known = new Set(saved.known);
	st.layout = saved.rows.filter(function(row) { return !tileKind(row[0]) || st.tiles[row[0]]; });
	// Include new destinations without revealing hidden checks.
	tiles.forEach(function(tile) {
		if (seen.has(tile.key)) { return; }
		var at = st.layout.findIndex(function(r) { return !isNetwork(r[0]) || r[0] === 'speed'; });
		st.layout.splice(at < 0 ? st.layout.length : at, 0, defaultWidget(tile.key));
	});
}
// Preserve the relative order of native sections from Classic on import.
// A removed widget must not return as a second, uneditable section.
function autoLive(key) {
	if (st.simple) { return false; }
	var node = blockKeys.includes(key) ? st.live[key] : st.live.cell;
	return !node || !node.classList.contains('tg-arr-off');
}
function discovered(key) {
	if (networkOnly()) { return false; }
	if (key === 'ant') { return !st.simple && hasAntennas(); }
	if (key === 'carriers') { return !st.simple && st.rows.some(hasCarrier); }
	return enabled(key);
}
// Keep History at the bottom, including when a modem reports neighbours
// or comparison controls late. Never reorder the user's existing rows.
function addAutomatic(rows, row) {
	var last = rows.length - 1;
	if (last >= 0 && rows[last][0] === 'hist') { rows.splice(last, 0, row); }
	else { rows.push(row); }
}
function signalRows() {
	var signal = available(st.rows[0]), tail = signal.length % 4;
	return signal.map(function(k, i) {
		if (!st.net || i < signal.length - tail) { return [k, 1]; }
		// Only stretch the final automatic row. Saved widths always win.
		return [k, tail === 1 ? 4 : (tail === 2 || i === signal.length - 1 ? 2 : 1)];
	});
}
function automatic() {
	if (st.simple || networkOnly()) { return netRows(); }
	var values = netRows().concat(signalRows());
	var chains = hasAntennas() && autoLive('ant');
	if (st.net && chains) { values.push(['ant', catalog.ant[1]]); }
	if (autoLive('carriers') && st.rows.some(hasCarrier)) { values.push(['carriers', st.net && chains ? 2 : 4]); }
	if (!st.net && chains) { values.push(['ant', catalog.ant[1]]); }
	st.order.filter(autoLive).filter(enabled).forEach(function(k) { addAutomatic(values, [k, catalog[k][1]]); });
	return values;
}
// When opening #widgets the first poll can finish before the native forms
// are ready. Append new controls once and keep the user's unfinished edits.
function syncEditor() {
	if (!st.edit) { return; }
	var refresh = false;
	autoKeys.forEach(function(key) {
		if (st.editorSeen.has(key) || !discovered(key)) { return; }
		st.editorSeen.add(key);
		if (st.edit.some(function(row) { return row[0] === key; })) { return; }
		var saved = st.layout && st.layout.find(function(row) { return row[0] === key; });
		var add = autoLive(key) && !(st.layout && st.known && st.known.has(key));
		if (saved || add) {
			addAutomatic(st.edit, saved ? saved.slice() : [key, catalog[key][1]]);
		} else { refresh = true; }
	});
	if (refresh) { controls(); }
}
function rowsForView() {
	if (st.edit) { return visibleDraft(); }
	var saved = st.layout && st.layout.filter(function(row) {
		if (row[4] && !(row[0] === 'ant' ? hasAntennas() : st.rows.length > 1)) { return false; }
		return enabled(row[0]);
	});
	if (!saved) { return automatic(); }
	// A layout first saved without hardware has no radio discoveries yet.
	// Learn the actual RAT's readings on connection, including 3G-only ones.
	if (!st.simple && !networkOnly() && st.known && Array.from(st.known).every(worksWithoutModem)) {
		saved = saved.concat(signalRows());
	}
	// Keep saved widths and only add controls that did not exist when the
	// layout was saved. Explicit removals stay hidden across reloads.
	if (st.net) {
		['ant', 'carriers'].concat(st.order).forEach(function(k) {
			if (autoLive(k) && discovered(k) && !(st.known && st.known.has(k)) && !saved.some(function(r) { return r[0] === k; })) {
				addAutomatic(saved, [k, catalog[k][1]]);
			}
		});
	}
	return saved;
}
function docked() {
	return st.net && st.net.tgModules.ready && !st.host.classList.contains('tg-arr-edit') &&
		!document.body.classList.contains('sc-netonly');
}
// The ping owner already retains 30 successful measurements per target.
// Use a fixed set of slots so the first sample never fills the whole card.
function pingHistogram(card, samples) {
	var values = samples || [], svg = card.querySelector('.tg-db-histogram');
	if (!svg) {
		svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
		svg.setAttribute('class','tg-db-histogram');
		svg.setAttribute('viewBox','0 0 120 30');
		svg.setAttribute('preserveAspectRatio','none');
		svg.setAttribute('aria-hidden','true');
		['tg-db-columns','tg-db-peak','tg-db-guide'].forEach(function(cls) {
			var path = document.createElementNS(svg.namespaceURI,'path');
			path.setAttribute('class',cls); svg.appendChild(path);
		});
		card.insertBefore(svg,card.querySelector('.netpri-ip'));
		card.appendChild(el('span','tg-db-stats'));
	}
	var stats = card.querySelector('.tg-db-stats');
	readings(stats,values);
	if (!values.length) {
		Array.from(svg.children).forEach(function(path) { path.removeAttribute('d'); });
		return;
	}
	var peak = Math.max.apply(null, values), scale = 28 / (peak || 1);
	var mean = values.reduce(function(sum,v) { return sum + v; },0) / values.length;
	var bars = '', top = '';
	values.forEach(function(value,i) {
		var d = 'M' + (120 - (values.length - i)*4) + ',30v-' + Math.max(1,value*scale) + 'h3V30Z';
		if (value === peak && peak > mean) { top += d; } else { bars += d; }
	});
	svg.children[0].setAttribute('d',bars);
	svg.children[1].setAttribute('d',top);
	svg.children[2].setAttribute('d',values.length > 1 ? 'M0,' + (30-mean*scale) + 'h120' : '');
}
function networkPanel(key, targets, width, style, backdrop) {
	var node = el('div', 'tg-db-net'), surface = el('div', 'tg-db-port');
	var tile = st.tiles[key];
	surface.tgTile = tile;
	surface.tgBackdrop = backdrop;
	surface.tgCompact = style === 'compact';
	if (style === 'histogram') { surface.tgTrace = pingHistogram; }
	else if (style !== 'compact' && width >= 2 && (key === 'speed' || (tile && tile.kind === 'ping'))) {
		surface.tgTrace = function(card, samples, upload) {
			if (!samples || samples.length < 2) { return; }
			var cls = upload ? 'tg-trace-up' : 'tg-trace-down';
			var svg = card.querySelector('.' + cls);
			if (!svg) {
				svg = graph(width);
				svg.classList.add('tg-net-trace', cls);
				card.insertBefore(svg, card.querySelector('.tg-speed-meter,.netpri-ip'));
			}
			paintGraph(svg, samples, null, key === 'speed');
			if (key !== 'speed') {
				var stats = card.querySelector('.tg-db-stats');
				if (!stats) {
					stats = el('span', 'tg-db-stats');
					card.appendChild(stats);
				}
				readings(stats, samples);
			}
		};
	}
	targets[key] = surface;
	node.appendChild(surface);
	return { node: node, paint: function() {} };
}
// Reparent the existing controls instead of copying them. The comparison
// job, pending selection and original click guards belong to the form.
function moveLive(node, target) {
	var home = document.createComment(node.id || node.dataset.blk);
	node.replaceWith(home);
	st.homes.push([home, node]);
	target.appendChild(node);
}
function restoreLive() {
	if (!st) { return; }
	if (st.trialObserver) { st.trialObserver.disconnect(); st.trialObserver = null; }
	if (st.formObserver) { st.formObserver.disconnect(); st.formObserver = null; }
	if (st.cleanCell) { st.cleanCell(); }
	st.homes.forEach(function(pair) { pair[0].replaceWith(pair[1]); });
	st.homes = [];
}
// Append-only order for the shared layout. TAC and LAC occupy the same
// position on different generations. Zero bits preserve the native defaults.
var cellKeys = ['band','channel','pci','bw','mccmnc','tac','cid','cqi','enbid','pathloss','txpower','ri',
	'uecat','maxrate','ambr','imsreg','volte','csq','rssi','rsrp','sinr','rsrq','rscp','ecio'];
function fieldBit(key) { return 1 << cellKeys.indexOf(key); }
function cellLabels(c) {
	return { band: _('Band'), channel: channelName(c), pci: c.rat === 'umts' ? 'PSC' : 'PCI', bw: _('Bandwidth') };
}
function cellChoices(row) {
	var list = el('div', 'tg-db-fields'), names = cellLabels(st.rows[0]);
	var block = st.live.cell, mask = parseInt(row[5], 16) || 0;
	cellKeys.forEach(function(k) {
		var bit = fieldBit(k), label = names[k];
		if (!label) {
			var tr = block.querySelector(k === 'mccmnc' ? '#mccmnc' : '#' + (k === 'ecio' ? 'ection' : k + 'n'));
			if (k === 'tac' && (!tr || tr.style.display === 'none')) { tr = block.querySelector('#lacn'); }
			if (tr) { tr = tr.closest('tr'); }
			if ((!tr || tr.hidden || tr.style.display === 'none') && !(mask & bit)) { return; }
			label = tr && tr.cells[0].firstChild ? tr.cells[0].firstChild.textContent.trim() : k.toUpperCase();
			if (k === 'tac') { label = 'TAC / LAC'; }
		}
		var b = button(label, function() {
			remember();
			mask ^= bit;
			if (mask) { row[5] = mask.toString(16).padStart(6, '0'); }
			else { row.length = 5; }
			refresh();
			build();
		});
		b.dataset.field = k;
		list.appendChild(b);
	});
	function refresh() {
		var enabled = Array.from(list.children).filter(function(b) { return !(mask & fieldBit(b.dataset.field)); });
		Array.from(list.children).forEach(function(b) {
			b.setAttribute('aria-pressed', String(enabled.includes(b)));
			b.disabled = enabled.length === 1 && enabled[0] === b;
		});
	}
	refresh();
	return list;
}
// Keep the LuCI rows in place. They own the map links, glossary, privacy
// masks, signal scales and hardware-specific availability checks.
function cellPanel(row) {
	var view = livePanel('cell'), block = st.live.cell;
	var table = block.querySelector('.tg-collapse-inner > table'), head = block.querySelector('h3');
	if (!head || !table || !table.rows.length) { return view; }
	var first = table.rows[0], mask = parseInt(row[5], 16) || 0;
	var native = Array.from(table.rows).map(function(tr) {
		var id = tr.cells[1] && tr.cells[1].id || tr.id.replace(/n$/, '');
		return { node: tr, key: id === 'ectio' ? 'ecio' : id === 'lac' ? 'tac' : id };
	});
	var combined = table.querySelector('#pband');
	var menu = el('div', 'tg-db-cell-menu'), tabs = el('div', 'tg-db-options'), signature;
	var fields = button(_('Fields'), function() {
		if (!st.loaded || st.edit) { return; }
		beginEditor();
		var item = st.edit.find(function(r) { return r[0] === 'cell'; });
		if (item) { showTools(item, true); }
	});
	fields.classList.add('tg-db-pick-fields');
	menu.append(tabs, fields);
	head.appendChild(menu);
	var facts = {};
	['band','channel','pci','bw','rsrp','rsrq','rssi','sinr'].forEach(function(k) {
		var tr = el('tr', 'tr'), title = el('td', 'td'), value = el('td', 'td');
		tr.hidden = true;
		tr.dataset.fact = k;
		if (k === 'channel' || k === 'pci') { value.classList.add('tg-private-field'); }
		tr.append(title, value);
		first.before(tr);
		facts[k] = { node: tr, title: title, value: value };
	});
	var empty = el('small', 'tg-db-cell-empty', _('No data'));
	table.after(empty);
	st.cleanCell = function() {
		menu.remove();
		empty.remove();
		Object.keys(facts).forEach(function(k) { facts[k].node.remove(); });
		native.forEach(function(r) { r.node.classList.remove('tg-db-omit'); });
		st.cleanCell = null;
	};
	var base = view.paint;
	view.paint = function() {
		base();
		var c = st.rows.find(function(r) { return r.id === st.cellCC; }) || st.rows[0];
		st.cellCC = c.id;
		var next = st.rows.map(function(r) { return r.id; }).join();
		if (signature !== next) {
			signature = next;
			tabs.replaceChildren();
			tabs.hidden = st.rows.length < 2;
			st.rows.forEach(function(r) {
				var id = r.id;
				var tab = button(id ? 'SCC ' + id : 'PCC', function() { st.cellCC = id; view.paint(); });
				tab.dataset.carrier = id;
				tabs.appendChild(tab);
			});
		}
		Array.from(tabs.children).forEach(function(tab) {
			tab.setAttribute('aria-pressed', String(+tab.dataset.carrier === c.id));
		});
		fields.disabled = !st.loaded || !!st.edit;
		var labels = cellLabels(c), j = st.radio;
		var values = { band: c.band || (!c.id && mutil.cellVal(j.pband)), channel: c.channel,
			pci: c.pci, bw: c.width > 0 ? fmt(c.width) + ' MHz' : null };
		if (!c.id && j.uarfcn && j.radio_metrics) {
			labels.channel = 'UARFCN'; labels.pci = 'PSC';
			values.channel = mutil.cellVal(j.uarfcn); values.pci = mutil.cellVal(j.psc);
		}
		var hasData = false, hideRadio = combined && combined.parentNode.style.display === 'none';
		Object.keys(facts).forEach(function(k) {
			var fact = facts[k], metric = !labels[k];
			var value = metric ? c.data[k] : values[k];
			fact.node.hidden = !!(mask & fieldBit(k)) || (metric ? !c.id : !!hideRadio) ||
				value == null || value === '' || value === false;
			if (fact.node.hidden) { text(fact.value, ''); return; }
			hasData = true;
			text(fact.title, metric ? catalog[k][0] : labels[k]);
			text(fact.value, metric ? fmt(value) + ' ' + catalog[k][2] : value);
		});
		native.forEach(function(r) {
			var omit = !!c.id || r.key === 'pband' || (cellKeys.includes(r.key) && !!(mask & fieldBit(r.key)));
			r.node.classList.toggle('tg-db-omit', omit);
			if (!omit && !r.node.hidden && r.node.style.display !== 'none' && !pinned(r.key)) { hasData = true; }
		});
		empty.hidden = hasData;
	};
	return view;
}
function livePanel(key) {
	var panel = el('div', 'tg-db-' + key + (blockKeys.includes(key) ? ' tg-db-block' : ''));
	moveLive(st.live[key], panel);
	var empty = el('b', 'tg-db-empty', widgetLabel(key) + ' · —');
	panel.appendChild(empty);
	return { node: panel, paint: function() { empty.hidden = enabled(key); } };
}
// Compact controls show a summary of the original form. Opening one
// changes the grid tracks only. Keep the form, its event handlers and
// any pending band/lock choices connected to the same DOM nodes.
function compactControl(row, panel, view, toggle) {
	var key = row[0], small = row[1] === 0.5, native = st.live[key];
	var names = { ttl: 'TTL', cell: _('Cell'), freq: _('Bands'), trial: _('Compare') + ' LTE' };
	var name = (small && names[key]) || widgetLabel(key);
	var open = button('', function() { toggle(key); }, widgetLabel(key) + ' · ' + _('Details'));
	open.classList.add('tg-db-mini');
	var heading = el('span', 'tg-db-mini-title'), value = el('span', 'tg-db-mini-value');
	var tags = el('span', 'tg-db-mini-tags'), arrow = icon('details');
	heading.append(icon(key), el('span', '', name), arrow);
	open.append(heading, value, tags);
	var close = button(_('Close'), function() { toggle(''); });
	close.prepend(icon('close'));
	close.classList.add('tg-db-mini-close');
	view.node.classList.add('tg-db-brief-body');
	view.node.id = 'tg-db-detail-' + key;
	open.setAttribute('aria-controls', view.node.id);
	close.setAttribute('aria-controls', view.node.id);
	panel.classList.add('tg-db-brief');
	panel.insertBefore(close, view.node);
	panel.appendChild(open);
	if (st.edit) { open.setAttribute('inert', ''); close.setAttribute('inert', ''); }
	var plot;
	if (!small && (key === 'hist' || key === 'chart')) {
		plot = graph(1);
		plot.classList.add('tg-db-mini-plot');
		open.appendChild(plot);
	}
	function stopAction() { return native.querySelector('.trial-actions .cbi-button-reset'); }
	function visible(n) { return n && !n.hidden && n.style.display !== 'none'; }
	var stop;
	if (key === 'trial') {
		stop = button(_('Stop and restore'), function() {
			var action = stopAction();
			if (!st.edit && visible(action) && !action.disabled) { action.click(); }
		});
		stop.classList.add('tg-db-mini-stop');
		if (st.edit) { stop.setAttribute('inert', ''); }
		panel.appendChild(stop);
	}
	var previous, paintForm = view.paint, meters;
	// Reuse the native page indicator and plot so compact and expanded
	// views share the same selection, colours, scale and update cadence.
	var shared = key === 'stack' ? view.dots : key === 'compare' && !small ? view.graph : null;
	var next = shared && shared.nextSibling;
	if (key === 'carriers') {
		meters = el('span', 'tg-db-mini-signals');
		open.appendChild(meters);
	}
	function refresh() {
		var main = '', items = [], pending = false, caption = name, signals;
		if (key === 'carriers') {
			var live = st.rows.filter(hasCarrier);
			main = live.length ? live.length : '—';
			var bands = new Map();
			live.forEach(function(r) {
				if (r.band) { bands.set(r.band, (bands.get(r.band) || 0) + 1); }
			});
			bands.forEach(function(count, band) { items.push([band + (count > 1 ? ' ×' + count : '')]); });
			var width = totalWidth(live);
			if (!small && width) { items.push([width]); }
			signals = live.filter(function(r) { return r.data.rsrp != null; }).slice(0, small ? 1 : 2);
			if (small && live.length === 1 && live[0].band) {
				main = live[0].band;
				items = width ? [[width]] : [];
			}
		} else if (key === 'ttl') {
			// A placeholder is the system default, not an enabled override.
			function pair(v) {
				var down = native.querySelector('#ttl' + v + 'in'), up = native.querySelector('#ttl' + v + 'out');
				if (!down || !up || (!down.value && !up.value)) { return ''; }
				return '↓' + (down.value || '—') + ' ↑' + (up.value || '—');
			}
			var v4 = pair(4), v6 = pair(6);
			main = v4 || v6 || _('Disabled');
			if (v4 || v6) {
				var family = v4 ? 'IPv4' : 'IPv6';
				if (small) { items.push([family]); }
				else { caption += ' · ' + family; }
				if (v4 && v6) { items.push(['IPv6 ' + v6]); }
			}
		} else if (key === 'chart' || key === 'hist') {
			// The native history picker is independent of the metric chart.
			var tab = key === 'hist' && native.querySelector('.tg-hist-carriers [aria-pressed=true]');
			var source = key === 'chart' ? active() :
				(tab && st.rows.find(function(r) { return r.id === +tab.dataset.slot; })) || st.rows[0];
			var metrics = available(source);
			var metric = key === 'chart' && metrics.includes(st.measure) ? st.measure : metrics[0];
			var trace = source.traces && source.traces[metric];
			var series = trace ? trace.values : source.history[metric] || [];
			main = metric ? fmt(source.data[metric]) + ' ' + catalog[metric][2] : '—';
			if (metric) { items.push([catalog[metric][0]]); }
			items.push([source.id ? 'SCC ' + source.id : 'PCC']);
			if (!small && source.band) { items.push([source.band]); }
			if (plot) { paintGraph(plot, series, trace && trace.x); plot.hidden = series.length < 2; }
		} else if (key === 'stack') {
			var page = view.currentPage(), pairs = stackReadings(page);
			caption = small ? name : panelLabels()[page];
			main = pairs.length ? pairs[0][1] : '—';
			if (pairs.length) { items.push([pairs[0][0]]); }
			if (!small) {
				pairs.slice(1,3).forEach(function(pair) { items.push([pair[0] + ' ' + pair[1]]); });
			}
		} else if (key === 'compare') {
			var mode = (row[2] || 'cells').replace(/fixed$/, '');
			var unit = mode === 'rates' ? _('Mbps') : mode === 'latency' ? _('ms') : 'dBm';
			caption = panelLabels()[mode];
			var samples = compareLines(mode);
			if (shared) { paintForm(null, samples); }
			var lines = samples.filter(function(line) { return line.values.length; });
			main = '—';
			lines.slice(0,small ? 1 : 3).forEach(function(line, index) {
				var number = line.current == null ? line.values[line.values.length - 1] : line.current;
				var reading = fmt(number) + ' ' + unit;
				if (!index) { main = reading; }
				items.push([line.label + (index ? ' ' + reading : ''), mode === 'latency']);
			});
			if (lines.length > items.length) { items.push(['+' + (lines.length - items.length)]); }
		} else if (key === 'cell') {
			var cc = st.cellCC ? 'SCC ' + st.cellCC : 'PCC';
			function fact(k) {
				var tr = native.querySelector('tr[data-fact="' + k + '"]');
				return visible(tr) ? tr.cells[1].textContent : '';
			}
			main = fact('band') || cc;
			if (main !== cc) { items.push([cc]); }
			if (fact('bw')) { items.push([fact('bw')]); }
			if (!small) {
				['pci','channel'].forEach(function(k) {
					var reading = fact(k);
					if (reading) { items.push([native.querySelector('tr[data-fact="' + k + '"]').cells[0].textContent + ' ' + reading, true]); }
				});
			}
		} else if (key === 'neighbors') {
			var readings = Array.isArray(st.radio.neighbors) ? st.radio.neighbors : [];
			// Some drivers skip a poll. Match the retained table until its
			// owner clears it on a device change. Never copy PCI or channel.
			if (!readings.length && native.dataset.hadata === '1') {
				readings = Array.from(native.querySelectorAll('.nb-row')).filter(visible).map(function(tr) {
					var signal = tr.querySelector('[data-m=rsrp]'), bar = signal && signal.querySelector('[data-tg-reading]');
					return { serving: tr.classList.contains('nb-serving'), band: tr.cells[1].textContent, rsrp: bar ? bar.dataset.tgReading : signal && signal.textContent };
				});
			}
			var list = readings.filter(function(c) {
				return c && c.serving !== true && String(c.serving) !== '1';
			});
			main = readings.length ? list.length : '—';
			var best = list.reduce(function(prev, c) {
				var rsrp = num(c.rsrp);
				return rsrp != null && rsrp < 0 && (prev == null || rsrp > prev) ? rsrp : prev;
			}, null);
			if (best != null) { items.push([fmt(best) + ' dBm']); }
			if (!small) {
				var bands = new Set();
				list.forEach(function(c) {
					if (/^[Bn]?\d+$/.test(c.band)) { bands.add((/^\d+$/.test(c.band) ? (c.rat === 'nr' ? 'n' : 'B') : '') + c.band); }
				});
				Array.from(bands).slice(0,3).forEach(function(b) { items.push([b]); });
			}
		} else if (key === 'freq') {
			var selected = 0, total = 0;
			(st.bandNav ? st.bandNav.groups : []).forEach(function(group) {
				if (!group.hasBands) { return; }
				selected += group.picked;
				total += group.count;
				items.push([group.title.textContent + (small ? '' : ' ' + group.label.textContent)]);
			});
			if (total) { main = selected + '/' + total; }
			else {
				main = st.rows[0].band || '—';
				items.push([main === '—' ? _('Options') : _('On air')]);
			}
			pending = !!(st.cancel && !st.cancel.hidden);
		} else if (key === 'trial') {
			var choices = native.querySelectorAll('.trial-buttons button');
			main = choices.length ? native.querySelectorAll('.trial-buttons [aria-pressed=true]').length + '/' + choices.length : '—';
			var report = native.querySelector('.trial-report'), status = report && report.firstChild;
			var action = stopAction();
			stop.hidden = !visible(action);
			stop.disabled = !action || action.disabled;
			var progress = report && report.querySelector('progress');
			if (progress && !stop.hidden) { main = progress.value + '/' + progress.max; }
			items.push([status && status.nodeType === 3 && status.textContent.trim() || _('Cells')]);
			if (!small && stop.hidden) {
				var info = native.querySelector('.trial-buttons [aria-pressed=true][data-trial-info]') ||
					native.querySelector('.trial-buttons [data-trial-info]');
				if (info && info.dataset.trialInfo) { items.push([info.dataset.trialInfo, true]); }
			}
		} else {
			main = '';
			if (!small) {
				native.querySelectorAll('#rebootn button').forEach(function(b) {
					if (visible(b)) { items.push([b.textContent.trim()]); }
				});
			}
		}
		var stamp = JSON.stringify([caption, main, items, pending,
			signals && signals.map(function(r) { return [r.id, r.rat, r.data.rsrp, r.data.rsrq]; })]);
		if (stamp === previous) { return; }
		previous = stamp;
		if (meters) {
			meters.replaceChildren();
			signals.forEach(function(r) {
				var field = carrierMeter(r, 'rsrp', panel.dataset.style);
				text(field.firstChild, r.id ? 'SCC ' + r.id : 'PCC');
				meters.appendChild(field);
			});
		}
		text(heading.children[1], caption);
		text(value, main);
		open.classList.toggle('tg-db-pending', pending);
		tags.replaceChildren();
		items.forEach(function(part) { tags.appendChild(el('span', part[1] ? 'tg-private-field' : '', part[0])); });
	}
	var opened = false;
	view.paint = function(c) {
		// Avoid rendering a second, invisible table or plot on every sample.
		if (native || opened || key === 'stack') { paintForm(c); }
		if (!opened) { refresh(); }
	};
	view.brief = function(expanded) {
		opened = expanded;
		if (shared) {
			if (expanded) { view.node.insertBefore(shared, next); }
			else { open.appendChild(shared); }
		}
		panel.classList.toggle('tg-db-detail', expanded);
		panel.dataset.span = expanded ? '4' : row[1];
		open.setAttribute('aria-expanded', String(expanded));
		if (expanded) { paintForm(active()); }
		else { refresh(); }
	};
	// A comparison may finish or enter the recovery phase between polls.
	if (stop) {
		var observer = new MutationObserver(refresh);
		observer.observe(native, { subtree: true, childList: true, attributes: true,
			attributeFilter: ['aria-pressed','disabled','style','hidden'] });
		st.trialObserver = observer;
	}
}

function build() {
	if (!st.edit) { discardLook(); closeTools(); st.undo = null; }
	restoreLive();
	st.drag = null;
	controls();
	st.grid.classList.toggle('tg-db-edit', !!st.edit);
	st.grid.classList.toggle('tg-db-auto', !st.layout && !st.edit);
	st.grid.textContent = '';
	st.host.querySelectorAll('.tg-db-below, .tg-db-inline').forEach(function(n) { n.remove(); });
	var rows = rowsForView(), targets = {}, integrated = !!docked();
	var single = integrated ? shortStripLength(rows) : 0;
	var columns = tileColumns(rows, single);
	var slots = columns.map(function(column) { return column[0]; });
	// Only the leading run of network controls goes above the modem. A
	// destination moved among the readings stays there, even after a poll.
	var end = 0;
	while (integrated && end < slots.length && isNetwork(slots[end][0])) { end++; }
	var top = slots.slice(0, end), rest = slots.slice(end), previews = {};
	var owner = st;
	var routeCard;
	st.strip.textContent = '';
	st.strip.classList.toggle('tg-db-edit', !!st.edit);
	// Pair short checks with compact priorities. Mixed-size strips keep
	// their individual widths, including explicitly full-width speed tests.
	st.strip.classList.toggle('tg-db-thin', !!single);
	st.strip.classList.toggle('tg-db-compact-row', !single && !!top.length && top[0][2] === 'compact' &&
		top.some(shortTile) &&
		top.slice(1).every(function(row) { return shortTile(row) || row[0] === 'speed'; }));
	var header;
	if (top.some(function(row) { return row[0] === 'route'; })) {
		header = el('div', 'netpribar tg-db-net tg-db-strip-title');
		if (st.edit) { header.setAttribute('inert', ''); }
		st.strip.appendChild(header);
	}
	function placeCards(detail) {
		var tall = new Set();
		var body = rest.map(function(r) { return r[0] === detail ? [detail, 4] : r; });
		function spans(count, phone, twoRows) {
			return stripSpans(top, count, phone).concat(fittedSpans(body, count, phone, twoRows));
		}
		var desktop = stripSpans(top, 8, false), tablet = spans(4, false), mobile = spans(4, true);
		if (st.formObserver) { st.formObserver.disconnect(); st.formObserver = null; }
		cells.forEach(function(cell) {
			cell.classList.remove('tg-db-flow');
			cell.style.removeProperty('--form-depth');
		});
		var balance = balanceForms(body, cells, desktop, tall);
		cells.forEach(function(cell, slot) {
			cell.classList.toggle('tg-db-tall', tall.has(slot - end));
			cell.style.setProperty('--desktop-span', desktop[slot]);
			cell.style.setProperty('--tablet-span', tablet[slot]);
			cell.style.setProperty('--phone-span', mobile[slot]);
		});
		Object.keys(previews).forEach(function(k) { previews[k].brief(k === detail); });
		st.detail = detail;
		if (balance) { balance(); }
	}
	function toggleDetail(key) {
		if (owner !== st || st.edit || !st.grid.isConnected) { return; }
		var target = previews[key || st.detail];
		if (!target || !target.node.isConnected) { return; }
		placeCards(key);
		var card = target.node.parentNode;
		var trigger = card.querySelector(key ? '.tg-db-mini-close' : '.tg-db-mini');
		trigger.focus({ preventScroll: true });
		trigger.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	}
	var cells = [];
	st.host.classList.toggle('tg-db-modular', integrated);
	st.host.classList.toggle('tg-db-phone-preview', !!st.edit && st.phone);
	st.host.classList.toggle('tg-db-mobile', phoneScreen());
	st.shape = JSON.stringify(rows);
	if (rows.some(function(r) { return panelModes(r[0]).length || r[0] === 'timeline' || r[2] === 'range'; })) { collectPanels(); }
	st.widgets = new Set(rows.map(function(row) { return row[0]; }));
	watchChecks(st.widgets.has('quality') || st.widgets.has('checks') || st.widgets.has('timeline'));
	st.cards = [];
	columns.forEach(function(column, slot) {
		var stack = slot >= single && shortTile(column[0]) ? el('div', 'tg-db-stack') : null;
		var group = slot < end ? st.strip : st.grid;
		if (stack) { group.appendChild(stack); }
		column.forEach(function(row) {
			var key = row[0], panel = el('section', 'tg-db-card');
			panel.dataset.span = row[1];
			panel.dataset.widget = tileKind(key) || key;
			var style = readoutStyle(key, row[2]);
			if (row[3]) { panel.dataset.height = row[3]; }
			if (row[3] === 1 && isNetwork(key) && style !== 'histogram') { style = 'compact'; }
			if (style && style !== 'half') { panel.dataset.style = style; }
			if (key === 'speed' && (style === 'compact' || slot < single)) { panel.classList.add('tg-db-short-speed'); }
			if (style === 'smooth') { style = ''; }
			if (integrated && row === column[0]) {
				var cell = stack || panel;
				if (key === 'route') { routeCard = cell; }
				cells.push(cell);
			}
			if (st.tiles[key]) { panel.dataset.tile = key; }
			var view = isNetwork(key) ? networkPanel(key, targets, row[1], style, row[6]) :
				isGroup(key) ? groupWidget(row) : key === 'checks' ? checkWidget(style) : key === 'timeline' ? timelineWidget() :
				key === 'quality' ? qualityWidget() : key === 'handover' ? handoverWidget() : key === 'gps' ? gpsWidget(row[1]) :
				key === 'second' ? secondWidget() : key === 'modems' ? modemsWidget(style) : key === 'watchdog' ? watchdogWidget() :
				key === 'quota' ? quotaWidget(style) : key === 'rates' ? rateWidget(style) :
				style === 'delta' ? referenceWidget(key, row[1]) :
				key === 'stack' ? smartStack(style) : key === 'compare' ? comparison(style) :
				key === 'chart' ? chart() : key === 'ant' ? antennaPanel(row[1] === 0.5, style) :
				key === 'carriers' ? carrierPanel(style) : key === 'cell' ? cellPanel(row) : st.live[key] ? livePanel(key) : metric(key, row[1], style);
			panel.appendChild(view.node);
			if (integrated && row[1] < 2 && (liveKeys.includes(key) || ['carriers','chart','stack','compare'].includes(key))) {
				compactControl(row, panel, view, toggleDetail);
				previews[key] = view;
			}
			if (key === 'cell' || key === 'neighbors' || key === 'trial') {
				panel.querySelectorAll('td').forEach(networkcard.refreshCellScale);
			}
			if (st.edit) {
				view.node.setAttribute('inert', '');
				editTools(panel, row, st.cards.length);
			}
			if (key === 'route' && !slot) { panel.classList.add('tg-db-pinned'); }
			if ((key === 'carriers' || key === 'ant' || key === 'neighbors' || key === 'trial') && !st.layout && !st.edit && !integrated) {
				panel.classList.add('tg-db-below');
				st.board.appendChild(panel);
			} else { (stack || group).appendChild(panel); }
			view.key = key;
			view.metric = view.node.classList.contains('tg-db-value');
			view.spark = view.metric && !!view.node.querySelector('.tg-db-read svg');
			st.cards.push(view);
		});
	});
	if (integrated) { placeCards(!st.edit && previews[st.detail] ? st.detail : ''); }
	if (header) {
		targets.route.tgHeading = function(nodes, count, noRoutes) {
			header.replaceChildren.apply(header, nodes);
			// A route poll may discover another uplink, but must never
			// resize individual ping and service cards.
			routeCard.style.setProperty('--uplinks', Math.max(1, count));
			routeCard.classList.toggle('tg-db-route-pair', count === 2);
			routeCard.style.setProperty('--no-routes', noRoutes || 0);
		};
	}
	if (st.net) { st.net.tgModules.show(integrated ? targets : null); }
	// Older saved layouts often contain just the four signal tiles. Keep the
	// radio data in its original section when the user has not pinned it.
	if (!integrated && st.layout && !st.edit) {
		[['carriers', '#ca-comp', carrierPanel], ['ant', '#antports-block', antennaPanel],
			['neighbors', '#nb-comp', livePanel], ['trial', '#cell-trial', livePanel]].forEach(function(entry) {
			var anchor = st.host.querySelector(entry[1]);
			if (!anchor || pinned(entry[0])) { return; }
			var wrap = el('div', 'tg-db-surface tg-db-inline');
			anchor.before(wrap);
			var style = readoutStyle(entry[0]);
			if (style) { wrap.dataset.style = style; }
			var view = entry[2] === livePanel ? livePanel(entry[0]) :
				entry[2] === antennaPanel ? antennaPanel(false, style) : carrierPanel(style);
			wrap.appendChild(view.node);
			if (entry[2] === livePanel) { wrap.querySelectorAll('td').forEach(networkcard.refreshCellScale); }
			st.cards.push({ node: view.node, paint: function(c) {
				wrap.hidden = entry[0] === 'ant' ? !hasAntennas() :
					entry[0] === 'carriers' ? !st.rows.some(hasCarrier) : !enabled(entry[0]);
				if (!wrap.hidden) { view.paint(c); }
			} });
		});
	}
	observeCards();
	paint();
	if (st.panel) { st.panel.refresh(); }
}
// Observe display-only cards. Live forms, network controllers and their
// background probes keep their own lifecycle even when scrolled off screen.
function observeCards() {
	if (st.cardObserver) { st.cardObserver.disconnect(); st.cardObserver = null; }
	if (st.edit || !docked() || !window.IntersectionObserver) { return; }
	var owner = st, views = new Map(), observer = new IntersectionObserver(function(entries) {
		if (owner !== st || owner.cardObserver !== observer || !canRender()) { return; }
		entries.forEach(function(entry) {
			var widget = views.get(entry.target);
			if (!widget) { return; }
			var pending = widget.away;
			widget.away = !entry.isIntersecting;
			if (pending && !widget.away) { paintWidget(widget, active()); }
		});
	}, { rootMargin:'120px' });
	st.cardObserver = observer;
	st.cards.forEach(function(w) {
		if (w.metric || ['stack','compare','chart','rates','quota','timeline','checks','modems','second','watchdog','quality','handover','gps'].includes(w.key) || isGroup(w.key) || w.reference) {
			var target = w.brief ? w.node.parentNode : w.node;
			views.set(target,w); observer.observe(target);
		}
	});
}
function paintWidget(widget, c) {
	if (widget.drawn && !st.edit && (widget.away || document.hidden) && st.identity === widget.identity) { return; }
	widget.identity = st.identity;
	var key = widget.key;
	if (widget.metric) {
		c = st.rows[0];
		var value = key === 'time' ? st.time : key === 'traffic' ? st.rx + '|' + st.tx :
			key === 'temp' ? st.temp : [c.rat,c.data[key],c.data.rsrq].join('|');
		var history = widget.spark ?
			(key === 'traffic' || key === 'temp' ? st.samples : (c.traces && c.traces[key] || c.history[key])) : null;
		var stamp = value + '/' + (history ? JSON.stringify(history) : '');
		if (widget.stamp === stamp) { return; }
		widget.stamp = stamp;
	}
	widget.paint(c); widget.drawn = true;
}
function paint() {
	if (!st || !canRender()) { return; }
	st.board.hidden = false;
	syncEditor();
	if (st.shape !== JSON.stringify(rowsForView())) { build(); return; }
	var c = active();
	st.cards.forEach(function(widget) { paintWidget(widget,c); });
	readOverview();
	if (st.openEditor && (!st.net || st.net.tgModules.ready) && st.head.querySelector('.tg-db-switch button').getClientRects().length) {
		st.openEditor = false;
		if (!st.edit) { st.head.querySelector('.tg-db-switch button').click(); }
		st.tools.scrollIntoView({ block: 'nearest' });
	}
}
function clear() {
	if (!st) { return; }
	modemHandle(false);
	if (!st.edit) { discardLook(); st.editNetwork = false; }
	closeTools();
	restoreLive();
	if (st.net) { st.net.tgModules.show(null); }
	st.host.classList.remove('tg-db-modular', 'tg-db-phone-preview', 'tg-db-mobile');
	st.rows = [];
	st.radio = null;
	st.cells = null; st.overview = null;
	st.noModem = false;
	st.readChains = networkcard.antennaCache();
	st.head.hidden = true;
	summaryLayout();
	if (st.summary) {
		networkcard.paintSummaryDetails(st.summary, null);
	}
	st.board.hidden = true;
	st.strip.textContent = '';
	st.selected = 0;
	st.shape = null;
	st.detail = '';
	st.host.querySelectorAll('.tg-db-below, .tg-db-inline').forEach(function(n) { n.remove(); });
	st.grid.textContent = '';
	st.cards = [];
	st.identity = null;
	st.device = null;
	st.quota = null;
	st.references = {};
	st.samples = [];
	st.routeLog = [];
	watchChecks(false);
	st.snapshot = st.events = null;
	if (st.cardObserver) { st.cardObserver.disconnect(); st.cardObserver = null; }
	if (st.bandKey) { st.bandKey = ''; decorateBands(); }
}
function setHistory(traces) {
	if (!st || !st.rows.length || !st.board.isConnected) { return; }
	st.rows.forEach(function(c) { c.traces = traces[c.id]; });
	st.cells = traces.cells;
	deviceSeed(traces.device);
	paint();
}
function tick(j, traces) {
	// Classic owns the modem card with Pro both on and off. The layout
	// change listener restores the original DOM when leaving New.
	if (!st || !st.board.isConnected || !document.documentElement.classList.contains('tg-modern')) { return; }
	var stale = parseInt(j && j.age, 10) >= 30;
	if (st.net && j && !j.modem && String(j.onbus) !== '1' &&
	    (j.error === 'Device not found' || j.error === 'no_modem' || (stale && !j.error))) {
		// Clear radio state just once. Rebuilding on every empty poll would
		// close the editor and remount active speed tests and ping controls.
		if (!st.noModem) {
			clear();
			st.noModem = true;
			if (!st.edit) { readTiles(); }
		}
		if (!st.loaded) { loadShared(); }
		if (docked()) { collectPanels(); paint(); }
		return;
	}
	if (!j || j.error || stale) {
		if (st.noModem && j && j.error === 'busy') { return; }
		if (!j || j.error !== 'busy' || Date.now() - st.last > 30000) { clear(); }
		return;
	}
	if (st.noModem) { st.noModem = false; st.shape = null; }
	if (!st.loaded) { loadShared(); }
	if (st.net && st.net.tgModules.ready && st.simple !== document.body.classList.contains('sc-simple')) { readTiles(); }
	var identity = [j.path, j.modem, j.simslot, j.imsi, j.iccid, j.sim_state, j.cid, j.cid_dec, j.pci, j.earfcn].join('|');
	if (st.identity !== identity) {
		st.rows = [];
		st.selected = 0;
		st.userSelection = false;
		st.cellCC = 0;
		st.identity = identity;
	}
	if (!j._chains) { j = Object.assign({}, j, { _chains: st.readChains(j) }); }
	var rows = carriers(j, st.unmeasured);
	// A radio generation change may reuse the same numeric PCI/channel.
	if (!st.rows.length || st.rows[0].rat !== rows[0].rat || st.rows[0].band !== rows[0].band) {
		st.references = {};
	}
	st.radio = j;
	st.hasNeighbors = !!st.live.neighbors && ((Array.isArray(j.neighbors) && j.neighbors.length > 0) ||
		(j.backend !== 'android' && j.backend !== 'fg360' && st.live.neighbors.dataset.hadata === '1'));
	rows.forEach(function(c) {
		var old = st.rows.filter(function(p) {
			return c.id === p.id && c.band === p.band && c.pci === p.pci &&
				c.channel === p.channel && c.rat === p.rat;
		})[0];
		c.traces = traces && traces[c.id];
		c.history = old ? old.history : {};
		c.series = old ? old.series : {};
		Object.keys(c.data).forEach(function(k) {
			if (!c.traces || !c.traces[k]) { appendPoint(c.history, k, c.data[k]); }
		});
	});
	if (!rows.some(function(c) { return c.id === st.selected; })) { st.userSelection = false; }
	if (!st.userSelection) {
		// Some modems only expose chains for a secondary carrier. Keep an
		// explicitly selected chart on its requested carrier, even without RX.
		var first = !st.layout && !st.edit && rows.find(hasChains);
		st.selected = first ? first.id : 0;
	}
	st.rows = rows;
	if (st.summary) {
		networkcard.paintSummaryDetails(st.summary, j, networkcard.summaryBrand(j), mutil.icon, _);
	}
	if (st.modeInfo) {
		var width = totalWidth(rows);
		var caption = _('On air') + (width ? ' · ' + width : '');
		if (st.modeInfo.dataset.dbLabel !== caption) {
			st.modeInfo.dataset.dbLabel = caption;
			if (width) { st.modeInfo.dataset.dbWidth = width; }
			else { delete st.modeInfo.dataset.dbWidth; }
		}
	}
	st.sa = mutil.ratFill(j.mode) === 'sa' || /^n/.test(rows[0].band);
	var bandKey = st.sa + '|' + rows.map(function(c) { return c.band; }).join('|');
	if (st.bandKey !== bandKey) { st.bandKey = bandKey; decorateBands(); }
	st.last = Date.now();
	st.temp = num(j.mtemp);
	st.time = num(j.conn_time_sec);
	if (st.time < 0) { st.time = null; }
	st.rx = mutil.localizeBytes(j.rx || '-') || '—';
	st.tx = mutil.localizeBytes(j.tx || '-') || '—';
	deviceSample(j);
	if (traces && traces.cells) {
		st.cells = traces.cells;
	} else if (!traces && st.widgets && st.widgets.has('handover')) {
		// With the History block disabled, reuse only the live PCC, in memory.
		var samples = st.cells || (st.cells = []), at = Date.now()/1000 - (+j.age || 0);
		var band = /^([Bn]\d+|GSM \d+)\b/.exec(j.pband || '');
		if (band && /^\d+$/.test(j.pci) && /^\d+$/.test(j.earfcn) && (!samples.length || at > samples[samples.length-1][0])) {
			samples.push([at,null,null,rows[0].data.sinr,null,null,[j.pci,j.earfcn,band[1]].join('/')]);
			while (samples.length > 240 || samples[0][0] < at-600) { samples.shift(); }
		}
	}
	if (st.widgets && (st.widgets.has('quality') || st.widgets.has('checks') || st.widgets.has('timeline'))) { watchChecks(true); }
	collectPanels();
	paint();
}
// Annotate the existing band controls without changing the selection, the
// country filter or the arguments sent by either ModemManager or modemband.
// Edit the same selection classes as a native band toggle. Never dispatch
// clicks to combo presets, the immediate factory reset or the Apply action.
function bandDraft(group, restore) {
	if (!st || !st.bands.includes(group) || !document.documentElement.classList.contains('tg-modern')) { return; }
	group.querySelectorAll('button[data-band]:enabled').forEach(function(b) {
		var on = !restore || (b.getAttribute('data-on0') || b.dataset.initial) === '1';
		b.classList.toggle('cbi-button-action', on);
		b.classList.toggle('important', on);
	});
	if (group.tgRefreshBandFilter) { group.tgRefreshBandFilter(); }
}
function decorateBands() {
	if (!st || !st.bands || !document.documentElement.classList.contains('tg-modern')) { return; }
	var changes = [], warning = false, live = false, dirty = false, picked = 0, total = 0;
	st.split = !!st.host.querySelector('#bands-nr-sa button[data-band]');
	if (st.bandNav && st.bandNav.byId['bands-nr']) {
		text(st.bandNav.byId['bands-nr'].title, st.split ? '5G NSA' : '5G');
	}
	st.bands.forEach(function(group) {
		var n = group.id, lte = n === 'bands-lte', nr = n === 'bands-nr-sa' || n === 'bands-nr';
		var counts = {};
		st.rows.forEach(function(c) {
			var m = /^(B|n)(\d+)\b/.exec(c.band);
			if (!m || (m[1] === 'n' ? !nr : !lte)) { return; }
			if (nr && st.split && (n === 'bands-nr-sa') !== st.sa) { return; }
			counts[m[2]] = (counts[m[2]] || 0) + 1;
		});
		var before = [], after = [], lost = false;
		var buttons = group.querySelectorAll('button[data-band]');
		buttons.forEach(function(b) {
			var sel = b.classList.contains('cbi-button-action');
			var number = String(b.dataset.band).replace(/\D/g, '');
			if (!b.hasAttribute('data-initial')) { b.dataset.initial = sel ? '1' : '0'; }
			var on = (b.getAttribute('data-on0') || b.dataset.initial) === '1';
			var freq = lte ? mutil.BAND_MHZ_4G[number] : nr ? mutil.BAND_MHZ_5G[number] : null;
			if (freq && b.dataset.mhz !== String(freq)) { b.dataset.mhz = String(freq); }
			var count = counts[number] || 0;
			if (count) {
				live = true;
				if (b.dataset.air !== String(count)) { b.dataset.air = String(count); }
			} else { b.removeAttribute('data-air'); }
			if (b.getAttribute('aria-pressed') !== String(sel)) { b.setAttribute('aria-pressed', String(sel)); }
			if (count && !sel && on) { lost = true; }
			var label = b.textContent.trim();
			if (sel) { after.push(label); }
			if (on) { before.push(label); }
		});
		var changed = before.join() !== after.join();
		var shown = group.closest('tr');
		if (shown && !shown.hidden && shown.style.display !== 'none') {
			picked += after.length; total += buttons.length;
			dirty = dirty || changed;
		}
		var entry = st.bandNav && st.bandNav.byId[n];
		if (entry) {
			entry.picked = after.length;
			entry.count = buttons.length;
			entry.combo = !!group.querySelector('button[data-combo3g]');
			var ratio = entry.count ? after.length + '/' + entry.count : '';
			text(entry.label, ratio);
			text(entry.summary, entry.title.textContent + ' · ' + ratio);
			var selectLabel = _('Select all') + ' · ' + entry.title.textContent;
			if (entry.select.title !== selectLabel) {
				entry.select.title = selectLabel;
				entry.select.setAttribute('aria-label', selectLabel);
			}
			entry.button.classList.toggle('tg-db-dirty', !!after.length && changed);
			entry.row.classList.toggle('tg-db-has-mask', !!entry.count);
			// A split NR refresh replaces the original label's textContent.
			if (!entry.family.parentNode) { entry.row.cells[0].appendChild(entry.family); }
			entry.select.hidden = !group.querySelector('button[data-band]:enabled');
			entry.select.disabled = after.length === entry.count;
		}
		if (after.length && changed) {
			var label = entry ? entry.title.textContent : group.parentNode.firstElementChild.textContent.trim();
			changes.push(label + ' · ' + (before.join(', ') || '—') + ' → ' + (after.join(', ') || '—'));
			warning = warning || lost;
		}
	});
	if (st.bandNav) { updateGroups(); }
	if (st.legend) {
		st.legend.hidden = !total;
		st.cancel.hidden = !dirty;
		text(st.legend, _('Selected bands') + ' ' + picked + '/' + total + (live ? '  ·  ● ' + _('On air') : ''));
	}
	if (st.diff) {
		st.diff.hidden = !changes.length;
		st.diff.classList.toggle('tg-db-warn', warning);
		if (warning) { changes.push(_('An active band is being removed. The connection may drop.')); }
		text(st.diff, changes.join('\n'));
	}
}
// A generation tab filters the view only. Keep the original buttons and
// their drafts in the document, including controls added after the first poll.
function updateGroups() {
	var nav = st.bandNav;
	function shown(row) { return row && !row.hidden && row.style.display !== 'none'; }
	var lte = nav.table.querySelectorAll('#celllockn,#caenn,#qam256n,#ulcan');
	var nr = nav.table.querySelectorAll('#mode5gn,#celllock5gn');
	var sa = nav.byId['bands-nr-sa'];
	var hasSa = sa && sa.count && shown(sa.row);
	var eligible = nav.groups.filter(function(item) {
		item.hasBands = !!item.count && shown(item.row);
		return item.hasBands || (item.combo && shown(item.row)) ||
			(item.id === 'bands-lte' && Array.from(lte).some(shown)) ||
			(item.id === 'bands-nr' && !hasSa && Array.from(nr).some(shown));
	});
	if (nav.selected && !eligible.some(function(item) { return item.id === nav.selected; })) {
		nav.selected = (eligible.find(function(item) { return item.id === 'bands-lte'; }) || eligible[0] || {}).id || '*';
	}
	nav.header.hidden = nav.bar.hidden = eligible.length < 2;
	var selected = nav.bar.hidden ? '' : nav.selected;
	nav.table.classList.toggle('tg-db-filtered', !!selected);
	nav.groups.forEach(function(item) {
		var ready = eligible.indexOf(item) !== -1;
		item.button.hidden = !ready;
		item.label.hidden = !item.hasBands;
		item.button.setAttribute('aria-pressed', String(nav.selected === item.id));
		item.row.classList.toggle('tg-db-folded', !!selected && item.id !== selected);
	});
	nav.all.setAttribute('aria-pressed', String(!nav.selected));
	lte.forEach(function(row) { row.classList.toggle('tg-db-folded', !!selected && selected !== 'bands-lte'); });
	nr.forEach(function(row) {
		row.classList.toggle('tg-db-folded', !!selected && selected !== 'bands-nr' && selected !== 'bands-nr-sa');
	});
	// Some modems offer a lock or immediate 3G presets without a band mask.
	// Keep Apply available if a different tab has unapplied changes.
	var mask = eligible.some(function(item) { return item.hasBands && (!selected || item.id === selected); });
	nav.table.classList.toggle('tg-db-no-mask', !mask && !nav.bar.querySelector('.tg-db-dirty'));
}
function prepareGroups(host) {
	var names = { 'bands-2g': '2G', 'bands-3g': '3G', 'bands-lte': '4G', 'bands-nr': '5G', 'bands-nr-sa': '5G SA' };
	var table = host.querySelector('[data-blk="freq"] .tg-collapse-inner > table');
	if (!table) { return; }
	var bar = el('div', 'tg-db-bandnav');
	bar.setAttribute('role', 'group');
	bar.title = _('Filter bands by network generation');
	bar.setAttribute('aria-label', bar.title);
	var header = el('tr', 'tg-db-navrow'), cell = el('td');
	cell.colSpan = 2;
	cell.appendChild(bar);
	header.appendChild(cell);
	var nav = { bar: bar, table: table, header: header, groups: [], byId: {}, selected: '' };
	nav.all = button(_('All'), function() { nav.selected = ''; updateGroups(); });
	st.bands.forEach(function(g) {
		var row = g.closest('tr');
		if (!row) { return; }
		var b = button('', function() { nav.selected = g.id; updateGroups(); });
		b.setAttribute('aria-controls', g.id);
		var title = el('span', '', names[g.id]), label = el('small');
		b.append(title, label);
		var family = el('span', 'tg-db-family'), summary = el('b');
		var select = button(_('Select all'), function() { bandDraft(g, false); decorateBands(); });
		family.append(summary, select);
		var item = { id: g.id, row: row, label: label, count: 0, button: b, title: title,
			summary: summary, family: family, select: select };
		nav.groups.push(item);
		nav.byId[g.id] = item;
	});
	if (!nav.groups.length) { return; }
	// Keep the driver's row order and sort only the display filters.
	bar.appendChild(nav.all);
	Object.keys(names).forEach(function(id) {
		if (nav.byId[id]) { bar.appendChild(nav.byId[id].button); }
	});
	var first = nav.groups[0].row;
	first.parentNode.insertBefore(header, first);
	st.bandNav = nav;
}
function bandResetLabel() {
	if (st.bandReset) {
		text(st.bandReset, document.documentElement.classList.contains('tg-modern') ? _('Reset restrictions') : _('All bands'));
	}
}
function watchBands(host) {
	st.bands = Array.from(host.querySelectorAll('#bands-lte, #bands-nr, #bands-nr-sa, #bands-3g, #bands-2g'));
	var actions = host.querySelector('#bandsactn .tginfo-modesw');
	if (!actions || !st.bands.length) { return; }
	st.bandReset = actions.querySelector('#bands-reset');
	bandResetLabel();
	st.legend = el('div', 'tg-db-legend');
	st.diff = el('div', 'tg-db-diff');
	st.diff.setAttribute('aria-live', 'polite');
	st.cancel = button(_('Cancel'), function() {
		st.bands.forEach(function(g) { bandDraft(g, true); });
		decorateBands();
	});
	st.cancel.classList.add('tg-db-cancel-bands');
	st.cancel.hidden = true;
	actions.prepend(st.legend, st.diff, st.cancel);
	prepareGroups(host);
	// Observe the table body for late driver controls, but only watch direct
	// children of the band cells. Updating counts must not retrigger this.
	var parent = st.bandNav && st.bandNav.header.parentNode;
	function watchRows() {
		parent.querySelectorAll('tr:not(.tg-db-navrow)').forEach(function(row) {
			observer.observe(row, { attributes: true, attributeFilter: ['style','hidden'] });
		});
	}
	var observer = new MutationObserver(function(records) {
		if (parent && records.some(function(r) { return r.target === parent; })) { watchRows(); }
		decorateBands();
	});
	if (parent) { observer.observe(parent, { childList: true }); watchRows(); }
	st.bands.forEach(function(g) {
		observer.observe(g, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
		g.addEventListener('click', decorateBands);
	});
	st.observer = observer;
	decorateBands();
}


function prepare(host, anchor, unmeasured, initialLayout) {
	modemHandle(false);
	discardLook();
	if (st && st.cardObserver) { st.cardObserver.disconnect(); }
	closeTools();
	restoreLive();
	if (st && st.observer) { st.observer.disconnect(); }
	if (st && st.layoutObserver) { st.layoutObserver.disconnect(); }
	if (st && st.liveObserver) { st.liveObserver.disconnect(); }
	var net = host.querySelector('.netpri-mount');
	if (!net || !net.tgModules) { net = null; }
	var board = el('div', 'tg-db-surface tg-board'), tools = el('div', 'tg-db-toolbar'), grid = el('div', 'tg-db-grid');
	board.hidden = true;
	var strip = el('div', 'tg-db-strip');
	board.append(tools, strip, grid);
	host.insertBefore(board, anchor.nextSibling);
	st = { ca: host.querySelector('#ca-comp'), rxLine: host.querySelector('#rxdiv-line'), homes: [],
		shared: initialLayout, loaded: initialLayout === null, refresh: initialLayout === null,
		live: { neighbors: host.querySelector('#nb-comp'), trial: host.querySelector('#cell-trial') },
		board: board, anchor: anchor, head: heading(anchor), host: host, tools: tools, strip: strip, grid: grid, rows: [], selected: 0, net: net,
		openEditor: !!(window.location && window.location.hash === '#widgets'), tiles: Object.create(null),
		readChains: networkcard.antennaCache(), layout: null, measure: 'rsrp', unmeasured: unmeasured };
	blockKeys.forEach(function(key) {
		if (key === 'ttl' && (L.env.desktop || host.closest('#app'))) { return; }
		st.live[key] = host.querySelector('[data-blk="' + key + '"]');
	});
	st.order = liveKeys.slice();
	if (net && !host.classList.contains('tg-db-default-order')) {
		var ordered = Array.from(host.children).map(function(node) { return node.dataset.blk; })
			.filter(function(k) { return blockKeys.includes(k); });
		st.order = ordered.concat(liveKeys.filter(function(k) { return !ordered.includes(k); }));
	}
	// The native controls may become available after the metrics tick.
	// Observe only availability, never the changing comparison results.
	st.liveObserver = new MutationObserver(function() {
		if (st.board !== board || !board.isConnected || !st.rows.length) { return; }
		syncEditor();
		if (st.shape !== JSON.stringify(rowsForView())) { build(); }
	});
	if (st.live.trial) { st.liveObserver.observe(st.live.trial, { childList: true }); }
	blockKeys.map(function(k) { return st.live[k]; }).concat(st.rxLine).forEach(function(node) {
		if (node) { st.liveObserver.observe(node, { attributes: true, attributeFilter: ['class','style','hidden'] }); }
	});
	if (net) {
		function sync() {
			if (st.board !== board || !canRender()) { return; }
			if (net.tgModules.ready && st.simple !== document.body.classList.contains('sc-simple')) { readTiles(); }
			if (st.shape === null || !!docked() !== host.classList.contains('tg-db-modular')) {
				build();
			} else if (st.openEditor) {
				paint();
			}
		}
		if (net.tgModules.ready) { readTiles(); }
		net.addEventListener('tg-net-ready', function() {
			if (st.board !== board) { return; }
			loadShared();
			if (!st.edit) { readTiles(); }
			if (canRender()) { build(); }
		});
		st.layoutObserver = new MutationObserver(sync);
		[document.body, host, net].forEach(function(n) {
			st.layoutObserver.observe(n, { attributes: true, attributeFilter: ['class'] });
		});
	}
	loadShared();
	prepareSummary(anchor);
	watchBands(host);
}
if (window.matchMedia) {
	var phoneQuery = window.matchMedia('(max-width: 700px)');
	if (phoneQuery.addEventListener) { phoneQuery.addEventListener('change', function() {
		if (!st || !st.board.isConnected) { return; }
		if (st.edit) {
			st.host.classList.toggle('tg-db-mobile', phoneScreen());
			return;
		}
		if (canRender() && st.shared) { readTiles(); build(); }
	}); }
}
document.addEventListener('visibilitychange', function() {
	if (!document.hidden && st && st.board.isConnected) { loadShared(true); loadChecks(); paint(); }
});
window.addEventListener('tg-design-change', function() {
	if (!st || !st.board.isConnected) { return; }
	bandResetLabel();
	if (!document.documentElement.classList.contains('tg-modern')) { st.edit = null; clear(); return; }
	summaryLayout();
	// The Network listener usually redraws the bands during this event.
	// Only run the fallback without a fresh snapshot.
	var current = st;
	Promise.resolve().then(function() {
		if (current === st && !st.rows.length && st.board.isConnected) { decorateBands(); }
	});
});
return baseclass.extend({ API: 40304, preloadLayout: preloadLayout, prepare: prepare, tick: tick, setHistory: setHistory, reset: clear });
