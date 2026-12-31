'use strict';
'require baseclass';
'require fs';
'require view.modem5g.mutil as mutil';
'require view.modem5g.networkcard as networkcard';

// The host owns both layouts. Old browser keys are only a one-time import
// source for a host that has never saved that mode, including a reset.
var settingsBin = '/usr/share/5gmodem/setopt.sh';
var layoutKey = '5gmodem.widgets.v1';
var moduleKey = '5gmodem.widgets.v2';
var tileKey = '5gmodem.widgets.v3';
var simpleKey = '5gmodem.widgets.simple.v1';
var simpleExtras = ['traffic', 'time', 'temp', 'ant', 'chart'];
var netKeys = ['route', 'ping', 'speed', 'services'];
var catalog = {
	route: [_('Internet priority'), 1], ping: [_('Ping'), 1],
	speed: [_('Speed test'), 1], services: [_('Services'), 1],
	rsrp: ['RSRP', 1, 'dBm'], sinr: ['SINR', 1, 'dB'], rsrq: ['RSRQ', 1, 'dB'], rssi: ['RSSI', 1, 'dBm'],
	rscp: ['RSCP', 1, 'dBm'], ecio: ['Ec/Io', 1, 'dB'], temp: [_('Modem temperature'), 1, '°C'],
	traffic: [_('Traffic'), 1], time: [_('Connection time'), 1], chart: [_('Signal history'), 2],
	ant: [_('Antennas'), 2], carriers: [_('Carriers'), 2], neighbors: [_('Neighbour cells'), 4],
	trial: [_('Compare LTE cells'), 4], ttl: [_('TTL fixing'), 2], reboot: [_('Restart modem'), 2],
	freq: [_('Frequency management'), 4], cell: [_('Cell / Signal Information'), 4], hist: [_('History'), 4]
};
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
// Widths are stored in quarters. A third field is either a display style
// or the existing "half" height marker, exclusive to individual checks.
function styles(key) {
	if (/^(rsrp|sinr|rsrq|rssi|rscp|ecio|temp)$/.test(key)) { return ['ring', 'bars', 'value']; }
	if (key === 'ant' || key === 'carriers') { return ['bars', 'value']; }
	if (key === 'time' || key === 'traffic') { return ['value']; }
	if (key === 'chart') { return ['line']; }
	return [];
}
function sizes(key) {
	if (key === 'speed') { return [0.5, 1, 2, 3, 4]; }
	if (tileKind(key)) { return [0.5, 1, 2, 4]; }
	if (key === 'route' || key === 'services') { return [1, 2, 4]; }
	return key === 'ant' || catalog[key][1] === 1 ? [0.5, 1, 2, 4] : [2, 4];
}
function valid(rows) {
	var seen = {};
	return Array.isArray(rows) && rows.length > 0 && rows.every(function(row) {
		if (!Array.isArray(row) || typeof row[0] !== 'string' || seen[row[0]] ||
		    (row.length !== 2 && row.length !== 3) ||
		    (!Object.prototype.hasOwnProperty.call(catalog, row[0]) && !tileKind(row[0]))) { return false; }
		if (row.length === 3 && !(row[2] === 'half' ? row[1] === 0.5 && tileKind(row[0]) :
		    styles(row[0]).includes(row[2]))) { return false; }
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
	close: 'M6 6l12 12M6 18L18 6',
	earlier: 'M20 12H4m7-7-7 7 7 7',
	later: 'M4 12h16m-7-7 7 7-7 7',
	hide: 'M3 3l18 18M6 6q-3 2-4 6 6 10 15 6M10 5Q17 4 22 12l-3 4M9 10a3 3 0 0 0 5 5',
	undo: 'M9 5l-6 6 6 6M3 11h11a6 6 0 0 1 6 6v2',
	auto: 'M2 5h8v6H2zM14 5h8v6h-8zM2 15h20v4H2z',
	ring: 'M12 3a9 9 0 1 1-9 9M3.55 8.9l.2-.5m1.9-2.8.4-.35m2.8-1.6.5-.15',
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
function graphTrace(values, x, mini, rate) {
	if (!values || values.length < 2) { return ''; }
	var low = rate ? 0 : Math.min.apply(null, values), high = Math.max.apply(null, values);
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
function paintGraph(svg, list, x, rate) {
	var line = graphTrace(list, x, Number(svg.dataset.density) || 0, rate);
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
	var key = [j.path, j.modem, j.simslot, j.imsi, j.iccid, j.sim_state].join('|');
	if (st.device !== key) { st.device = key; st.samples = []; }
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
function deviceGraph(svg, column) {
	var samples = st.samples, values = [], x = [];
	var next = null, last = samples[samples.length - 1];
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
	if (x.length > 1) {
		var first = x[x.length - 1], span = last[0] - first;
		x = x.reverse().map(function(t) { return (t - first) * 100 / span; });
	}
	paintGraph(svg, values.reverse(), x, column !== 1);
	return values;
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
// A cell is either lit or empty, even when the track resizes between samples.
function fillSegments(track, pct, count) {
	var lit = Math.round(Math.max(0, Math.min(100, pct || 0)) * count / 100);
	if (!track.firstChild) {
		for (var i = 0; i < count; i++) { track.appendChild(el('i', i < lit ? 'tg-db-lit' : '')); }
	} else {
		for (var j = 0; j < count; j++) { track.children[j].classList.toggle('tg-db-lit', j < lit); }
	}
}
function columnTrack(style) {
	var track = el('div', 'tg-db-column');
	track.setAttribute('aria-hidden', 'true');
	if (style !== 'bars') { track.appendChild(el('span')); }
	return track;
}
function fillColumn(track, pct, style) {
	if (style === 'bars') { fillSegments(track, pct, 10); }
	else { track.firstChild.style.height = (pct == null ? 0 : Math.min(100, Math.max(2, pct))) + '%'; }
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
	return { node: card, paint: function(c) {
		var v = c.data[key];
		if (dial || bar || column) {
			// Share the radio's quality scale. Temperature uses degrees Celsius.
			var pct = live ? mutil.qualPct(key, v, c.rat, c.data.rsrq) : st.temp;
			if (column) { fillColumn(column, pct, style); }
			else if (bar) { fillSegments(bar, pct, 20); }
			else { dial.style.setProperty('--reading', (pct == null ? 0 : Math.max(0, Math.min(100, pct))) + '%'); }
		}
		if (live) {
			text(number, fmt(v)); unit.hidden = v == null;
			text(label, updateColors(card, key, v, c));
			if (spark) {
				var trace = c.traces && c.traces[key];
				var series = trace ? trace.values : c.history[key];
				paintGraph(spark, series, trace && trace.x);
				if (stats) { readings(stats, series); }
			}
			card.disabled = v == null;
		} else if (key === 'temp') {
			text(number, fmt(st.temp)); unit.hidden = st.temp == null;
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
	if (style === 'bars') { fillSegments(track, pct, 20); }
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
			var track = columnTrack(style);
			fillColumn(track, n == null ? null : (n + 140) * 100 / 90, style);
			branch.append(el('b', '', fmt(n)), track, portName);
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
function sizeLabel(row) { return 'x' + (row[2] === 'half' ? 1 : row[1] * 4); }
function remember() {
	if (st.undo.length === 24) { st.undo.shift(); }
	st.undo.push({ rows: copy(st.edit), seen: new Set(st.editorSeen) });
}
function move(i, dest) {
	if (i < 0 || dest < 0 || i === dest || dest >= st.edit.length || i >= st.edit.length) { return; }
	remember();
	st.edit.splice(dest, 0, st.edit.splice(i, 1)[0]);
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
function showTools(row) {
	closeTools();
	var cur = st, key = row[0], title = widgetLabel(key), choices = styles(key);
	var box = el('dialog', 'tg-db-tools'), head = el('div', 'tg-db-tool-head');
	var sizesRow = el('div', 'tg-db-options'), styleRow = el('div', 'tg-db-options tg-db-style');
	var actions = el('div', 'tg-db-tool-actions'), position = el('span'), trigger;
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
		var bw = box.offsetWidth, bh = box.offsetHeight, mobile = w <= 700;
		// Leave room to scroll even the very last card above the phone sheet.
		cur.board.style.setProperty('--db-tools-room', (bh + 20) + 'px');
		var rect = trigger.parentNode.getBoundingClientRect();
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
	function refresh() {
		var i = cur.edit ? cur.edit.indexOf(row) : -1;
		if (i < 0 || !cur.cards[i]) { close(); return; }
		trigger = cur.cards[i].node.parentNode.querySelector('.tg-db-handle');
		trigger.setAttribute('aria-expanded', 'true');
		position.textContent = (i + 1) + ' / ' + cur.edit.length;
		earlier.disabled = !i;
		later.disabled = i === cur.edit.length - 1;
		Array.from(sizesRow.children).forEach(function(b) {
			b.setAttribute('aria-pressed', String(b.textContent === sizeLabel(row)));
		});
		Array.from(styleRow.children).forEach(function(b) {
			b.setAttribute('aria-pressed', String(b.value === (row[2] || '')));
		});
		place();
	}
	box.setAttribute('aria-label', title);
	box.setAttribute('popover', 'auto');
	head.append(el('strong', '', title), action('close', _('Close'), function() { close(true); }));
	box.appendChild(head);
	function width(n, half) {
		var label = sizeLabel([key, n, half ? 'half' : '']);
		sizesRow.appendChild(button(label, function() {
			if (sizeLabel(row) === label) { return; }
			remember();
			row[1] = n;
			if (half) { row[2] = 'half'; }
			else if (row[2] === 'half') { row.pop(); }
			build();
		}, half ? label + ' · ' + _('Half height') : _('Width') + ' ' + label));
	}
	if (tileKind(key)) { width(0.5, true); }
	sizes(key).forEach(function(n) { width(n, false); });
	group(_('Size'), sizesRow);
	if (choices.length) {
		var names = { '': _('Auto'), ring: _('Ring'), bars: _('Segments'), value: _('Numbers'), line: _('Line only') };
		[''].concat(choices).forEach(function(id) {
			var b = button(names[id], function() {
				if (id === (row[2] || '')) { return; }
				remember();
				if (id) { row[2] = id; } else { row.length = 2; }
				build();
			});
			b.value = id;
			b.prepend(icon(id || 'auto'));
			styleRow.appendChild(b);
		});
		group(_('Widget style'), styleRow);
	}
	function shift(delta) {
		var i = cur.edit.indexOf(row);
		move(i, i + delta);
		if (earlier.disabled || later.disabled) { (earlier.disabled ? later : earlier).focus({ preventScroll: true }); }
	}
	var earlier = action('earlier', _('Move earlier'), function() { shift(-1); });
	var later = action('later', _('Move later'), function() { shift(1); });
	position.setAttribute('aria-live', 'polite');
	actions.append(earlier, position, later, action('hide', _('Remove widget'), function() {
		var i = cur.edit.indexOf(row);
		close();
		remember();
		cur.edit.splice(i, 1);
		build();
		focusWidget(Math.min(i, cur.edit.length - 1));
	}, _('Hide')));
	box.appendChild(actions);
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
	window.addEventListener('resize', place);
	sizesRow.querySelector('[aria-pressed=true]').focus({ preventScroll: true });
}
function editTools(card, key, i) {
	var row = st.edit[i], handle = el('button', 'tg-db-action tg-db-handle', sizeLabel(row));
	handle.type = 'button';
	handle.title = _('Customize') + ' · ' + widgetLabel(key);
	handle.setAttribute('aria-label', handle.title + ' · ' + sizeLabel(row));
	handle.setAttribute('aria-haspopup', 'dialog');
	handle.setAttribute('aria-expanded', 'false');
	handle.appendChild(icon('widgets'));
	card.appendChild(handle);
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
		e.preventDefault(); move(st.drag, i); st.drag = null;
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
function heading(anchor) {
	var head = el('div', 'tg-db-head'), group = el('div', 'tg-db-switch');
	var edit = button(_('Customize'), function() {
		st.notice = '';
		st.previous = st.layout;
		st.undo = [];
		st.edit = copy(rowsForView());
		st.editorSeen = new Set(autoKeys.filter(discovered));
		st.selected = 0;
		build();
	});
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
function controls() {
	st.tools.textContent = '';
	st.head.querySelectorAll('.tg-db-switch button').forEach(function(b) { b.disabled = !!st.edit; });
	st.board.dataset.view = st.edit ? 'edit' : 'overview';
	st.head.hidden = !st.loaded;
	if (st.edit) {
		var picker = el('select');
		picker.setAttribute('aria-label', _('Add widget'));
		picker.add(new Option('+ ' + _('Add widget'), ''));
		Object.keys(catalog).concat(Object.keys(st.tiles)).filter(enabled).forEach(function(k) {
			if (!st.edit.some(function(row) { return row[0] === k; })) { picker.add(new Option(widgetLabel(k), k)); }
		});
		picker.disabled = picker.length <= 1;
		picker.onchange = function() {
			if (!picker.value) { return; }
			remember();
			var first = picker.value === 'route';
			if (first) { st.edit.unshift(['route', catalog.route[1]]); }
			else { st.edit.push([picker.value, tileKind(picker.value) ? 0.5 : catalog[picker.value][1]]); }
			build();
			focusWidget(first ? 0 : st.edit.length - 1);
		};
		var undo = button('', function() {
			var last = st.undo.pop();
			st.edit = last.rows;
			st.editorSeen = last.seen;
			build();
			st.tools.querySelector('.tg-db-undo:enabled, .tg-db-primary').focus({ preventScroll: true });
		}, _('Undo'));
		undo.classList.add('tg-db-undo');
		undo.appendChild(icon('undo'));
		undo.disabled = !st.undo.length;
		var save = button(_('Save'), saveLayout);
		save.classList.add('tg-db-primary');
		save.disabled = !st.edit.length;
		st.tools.append(picker, undo, button(_('Reset'), function() { remember(); st.edit = automatic(); build(); }),
			button(_('Cancel'), function() {
				st.edit = null;
				build();
				if (st.refresh) { loadShared(true); }
			}), save);
		if (st.notice) {
			var notice = el('small', 'tg-db-notice', st.notice);
			notice.setAttribute('role', 'alert');
			st.tools.appendChild(notice);
		}
	}
}
function enabled(key) {
	if (st.simple && !isNetwork(key) && !simpleExtras.includes(key)) { return false; }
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
function networkRows(keys) {
	// Start at Classic's compact density. Only x1 tiles share a column.
	return keys.map(function(k) { return [k, tileKind(k) ? 0.5 : catalog[k][1]]; });
}
// Group adjacent half-height checks in display order. Placement sees one
// column, but each check keeps its own key, action, drag handle and poller.
function tileColumns(rows) {
	var columns = [];
	rows.forEach(function(row) {
		var last = columns[columns.length - 1];
		if (row[2] === 'half' && last && last.length === 1 && last[0][2] === 'half') {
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
		// A half-width table followed by three or four quarter-width
		// readings can use the same two rows without stretching the first
		// two readings to the height of the table. Never jump past a card.
		if (tall && columns === 8 && line.left === columns && width === 4 &&
		    ['cell','freq','hist','carriers','neighbors','trial'].includes(rows[i][0])) {
			var count = 0;
			while (count < 4) {
				var next = rows[i + count + 1];
				if (!next || next[1] !== 1 || next[0] === 'route' || next[0] === 'ant') { break; }
				count++;
			}
			if (count >= 3) {
				tall.add(i);
				line.items.push(i, i + 1, i + 2);
				line.left = 0;
				sizes[i + 1] = sizes[i + 2] = 2;
				// The last row may contain just one wider reading.
				sizes[i + 3] = count === 3 ? 4 : 2;
				if (count === 4) { sizes[i + 4] = 2; }
				i += count;
				line = null;
				continue;
			}
		}
		line.items.push(i);
		line.left -= width;
	}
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
function netRows() {
	// Import Classic visibility into the initial grid, but keep all enabled
	// modules available in the picker without writing the router's net_hidden.
	if (!st.simple && st.net && st.net.classList.contains('tg-arr-off')) { return []; }
	return networkRows(['route'].concat(Object.keys(st.tiles), 'speed').filter(enabled));
}
// The same compact format is accepted by OpenWrt and Web. A hidden
// discovery is encoded with zero so it cannot reappear on the next poll.
function encodeLayout(rows, known) {
	if (!rows) { return 'auto'; }
	var seen = new Set(), items = rows.map(function(row) {
		seen.add(row[0]);
		var width = row[2] === 'half' ? 1 : row[1] * 4;
		return row[0] + '=' + width + (width !== 1 && row[2] ? '-' + row[2] : '');
	});
	known.forEach(function(k) {
		if (!seen.has(k) && (tileKind(k) || autoKeys.includes(k))) { items.push(k + '=0'); seen.add(k); }
	});
	return items.join(',');
}
function decodeLayout(value) {
	if (typeof value !== 'string' || value.length > 8210 || !/^(0|[1-9][0-9]{0,8}):/.test(value)) { throw Error(); }
	var parts = value.split(':'), code = parts[1];
	if (parts.length !== 2) { throw Error(); }
	var result = { version: parts[0], rows: null, known: [] };
	if (code === 'auto') { return result; }
	result.rows = [];
	code.split(',').forEach(function(item) {
		var m = /^([a-z0-9-]+)=(0|1|2|4|8|12|16)(?:-([a-z]+))?$/.exec(item);
		if (!m || result.known.includes(m[1]) || (!tileKind(m[1]) &&
			!Object.prototype.hasOwnProperty.call(catalog, m[1]))) { throw Error(); }
		if (m[3] && (m[2] === '0' || !styles(m[1]).includes(m[3]))) { throw Error(); }
		result.known.push(m[1]);
		if (m[2] === '0') { return; }
		var row = m[2] === '1' ? [m[1], 0.5, 'half'] : [m[1], +m[2] / 4];
		if (m[3]) { row.push(m[3]); }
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
		return { pro: decodeLayout(result.pro), simple: decodeLayout(result.simple) };
	});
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
		rows = networkRows(['route'].concat(tiles.map(function(t) { return t.key; }), 'speed')).concat(first);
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
	var task = requestLayouts();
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
		var changed = !cur.shared || cur.shared[mode].version !== shared[mode].version;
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
		if (cur.rows.length && cur.board.isConnected) { build(); }
	});
}
function saveLayout() {
	closeTools();
	if (st.saving || !valid(st.edit)) { return; }
	var cur = st, edit = cur.edit, mode = cur.simple ? 'simple' : 'pro';
	var rows = JSON.stringify(edit) === JSON.stringify(automatic()) ? null : copy(edit);
	if (rows && cur.net) {
		// Preserve disabled controls while editing on a different modem.
		(cur.previous || networkRows(['route','speed'])).forEach(function(row, i) {
			if (!enabled(row[0]) && !rows.some(function(r) { return r[0] === row[0]; })) { rows.splice(i, 0, row); }
		});
	}
	var known = Object.keys(cur.tiles).concat(autoKeys).filter(function(k) {
		return (autoKeys.includes(k) ? discovered(k) : enabled(k)) || (cur.known && cur.known.has(k));
	});
	if (!cur.shared) {
		cur.notice = _('Could not load the layout. Reload the page and try again.');
		controls();
		return;
	}
	cur.saving = true;
	cur.board.setAttribute('inert', '');
	cur.board.setAttribute('aria-busy', 'true');
	requestLayouts([mode, cur.shared[mode].version, encodeLayout(rows, known)]).then(function(shared) {
		if (shared) { cur.shared = shared; }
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
		if (cur.rows.length && cur.board.isConnected) { build(); }
	});
}
function readTiles() {
	st.simple = !!st.net && document.body.classList.contains('sc-simple');
	st.edit = null;
	st.known = null;
	st.layout = null;
	st.shape = null;
	st.tiles = Object.create(null);
	var tiles = st.net ? st.net.tgModules.tiles : [];
	tiles.forEach(function(tile) { st.tiles[tile.key] = tile; });
	var saved = st.shared && st.shared[st.simple ? 'simple' : 'pro'];
	if (!saved || !saved.rows) { return; }
	var seen = st.known = new Set(saved.known);
	st.layout = saved.rows.filter(function(row) { return !tileKind(row[0]) || st.tiles[row[0]]; });
	// Include new destinations without revealing hidden checks.
	tiles.forEach(function(tile) {
		if (seen.has(tile.key)) { return; }
		var at = st.layout.findIndex(function(r) { return !isNetwork(r[0]) || r[0] === 'speed'; });
		st.layout.splice(at < 0 ? st.layout.length : at, 0, [tile.key, 0.5]);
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
function automatic() {
	if (st.simple) { return netRows(); }
	var signal = available(st.rows[0]), tail = signal.length % 4;
	var values = netRows().concat(signal.map(function(k, i) {
		if (!st.net || i < signal.length - tail) { return [k, 1]; }
		// Only stretch the final automatic row. Saved widths always win.
		return [k, tail === 1 ? 4 : (tail === 2 || i === signal.length - 1 ? 2 : 1)];
	}));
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
	if (st.edit) { return st.edit; }
	var saved = st.layout && st.layout.filter(function(row) { return enabled(row[0]); });
	if (!saved) { return automatic(); }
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
function networkPanel(key, targets, width) {
	var node = el('div', 'tg-db-net'), surface = el('div', 'tg-db-port');
	var tile = st.tiles[key];
	surface.tgTile = tile;
	if (width >= 2 && (key === 'speed' || (tile && tile.kind === 'ping'))) {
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
	st.homes.forEach(function(pair) { pair[0].replaceWith(pair[1]); });
	st.homes = [];
}
function livePanel(key) {
	var panel = el('div', 'tg-db-' + key + (blockKeys.includes(key) ? ' tg-db-block' : ''));
	moveLive(st.live[key], panel);
	var empty = el('b', 'tg-db-empty', widgetLabel(key) + ' · —');
	panel.appendChild(empty);
	return { node: panel, paint: function() { empty.hidden = enabled(key); } };
}
function build() {
	if (!st.edit) { closeTools(); st.undo = null; }
	restoreLive();
	st.drag = null;
	controls();
	st.grid.classList.toggle('tg-db-edit', !!st.edit);
	st.grid.classList.toggle('tg-db-auto', !st.layout && !st.edit);
	st.grid.textContent = '';
	st.host.querySelectorAll('.tg-db-below, .tg-db-inline').forEach(function(n) { n.remove(); });
	var rows = rowsForView(), columns = tileColumns(rows);
	var slots = columns.map(function(column) { return column[0]; });
	var targets = {}, integrated = !!docked();
	// Only the leading run of network controls goes above the modem. A
	// destination moved among the readings stays there, even after a poll.
	var end = 0;
	while (integrated && end < slots.length && isNetwork(slots[end][0])) { end++; }
	var top = slots.slice(0, end), rest = slots.slice(end), tall = new Set();
	var routeCard;
	st.strip.textContent = '';
	st.strip.classList.toggle('tg-db-edit', !!st.edit);
	var header;
	if (top.some(function(row) { return row[0] === 'route'; })) {
		header = el('div', 'netpribar tg-db-net tg-db-strip-title');
		if (st.edit) { header.setAttribute('inert', ''); }
		st.strip.appendChild(header);
	}
	function spans(count, phone, twoRows) {
		return stripSpans(top, count, phone).concat(fittedSpans(rest, count, phone, twoRows));
	}
	var desktop = integrated && spans(8, false, tall);
	var tablet = integrated && spans(4, false);
	var phone = integrated && spans(4, true);
	st.host.classList.toggle('tg-db-modular', integrated);
	st.shape = JSON.stringify(rows);
	st.widgets = new Set(rows.map(function(row) { return row[0]; }));
	st.cards = [];
	columns.forEach(function(column, slot) {
		var stack = column[0][2] === 'half' ? el('div', 'tg-db-stack') : null;
		var group = slot < end ? st.strip : st.grid;
		if (stack) { group.appendChild(stack); }
		column.forEach(function(row) {
			var key = row[0], panel = el('section', 'tg-db-card');
			panel.dataset.span = row[1];
			panel.dataset.widget = tileKind(key) || key;
			if (row[2] && row[2] !== 'half') { panel.dataset.style = row[2]; }
			if (integrated && row === column[0]) {
				var cell = stack || panel;
				if (key === 'route') { routeCard = cell; }
				if (tall.has(slot - end)) { cell.classList.add('tg-db-tall'); }
				cell.style.setProperty('--desktop-span', desktop[slot]);
				cell.style.setProperty('--tablet-span', tablet[slot]);
				cell.style.setProperty('--phone-span', phone[slot]);
			}
			if (st.tiles[key]) { panel.dataset.tile = key; }
			var view = isNetwork(key) ? networkPanel(key, targets, row[1]) :
				key === 'chart' ? chart() : key === 'ant' ? antennaPanel(row[1] === 0.5, row[2]) :
				key === 'carriers' ? carrierPanel(row[2]) : st.live[key] ? livePanel(key) : metric(key, row[1], row[2]);
			panel.appendChild(view.node);
			if (st.edit) {
				view.node.setAttribute('inert', '');
				editTools(panel, key, st.cards.length);
			}
			if (key === 'route' && !slot) { panel.classList.add('tg-db-pinned'); }
			if ((key === 'carriers' || key === 'ant' || key === 'neighbors' || key === 'trial') && !st.layout && !st.edit && !integrated) {
				panel.classList.add('tg-db-below');
				st.board.appendChild(panel);
			} else { (stack || group).appendChild(panel); }
			st.cards.push(view);
		});
	});
	if (header) {
		targets.route.tgHeading = function(nodes, count, noRoutes) {
			header.replaceChildren.apply(header, nodes);
			// A route poll may discover another uplink, but must never
			// resize individual ping and service cards.
			routeCard.style.setProperty('--uplinks', Math.max(1, count));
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
			var view = entry[2] === livePanel ? livePanel(entry[0]) : entry[2]();
			wrap.appendChild(view.node);
			st.cards.push({ node: view.node, paint: function(c) {
				wrap.hidden = entry[0] === 'ant' ? !hasAntennas() :
					entry[0] === 'carriers' ? !st.rows.some(hasCarrier) : !enabled(entry[0]);
				if (!wrap.hidden) { view.paint(c); }
			} });
		});
	}
	paint();
	if (st.panel) { st.panel.refresh(); }
}
function paint() {
	if (!st || !st.rows.length) { return; }
	st.board.hidden = false;
	syncEditor();
	if (st.shape !== JSON.stringify(rowsForView())) { build(); return; }
	var c = active();
	st.cards.forEach(function(widget) { widget.paint(widget.node.classList.contains('tg-db-value') ? st.rows[0] : c); });
	if (st.openEditor && (!st.net || st.net.tgModules.ready) && st.head.querySelector('.tg-db-switch button').getClientRects().length) {
		st.openEditor = false;
		if (!st.edit) { st.head.querySelector('.tg-db-switch button').click(); }
		st.tools.scrollIntoView({ block: 'nearest' });
	}
}
function clear() {
	closeTools();
	if (!st) { return; }
	restoreLive();
	if (st.net) { st.net.tgModules.show(null); }
	st.host.classList.remove('tg-db-modular');
	st.rows = [];
	st.radio = null;
	st.readChains = networkcard.antennaCache();
	st.head.hidden = true;
	inlineInbox(false);
	if (st.summary) {
		networkcard.paintSummaryDetails(st.summary, null);
		st.summary.classList.remove('tg-db-ready');
	}
	st.board.hidden = true;
	st.strip.textContent = '';
	st.selected = 0;
	st.shape = null;
	st.host.querySelectorAll('.tg-db-below, .tg-db-inline').forEach(function(n) { n.remove(); });
	st.grid.textContent = '';
	st.cards = [];
	st.identity = null;
	st.device = null;
	st.samples = [];
	if (st.bandKey) { st.bandKey = ''; decorateBands(); }
}
function setHistory(traces) {
	if (!st || !st.rows.length || !st.board.isConnected) { return; }
	st.rows.forEach(function(c) { c.traces = traces[c.id]; });
	deviceSeed(traces.device);
	paint();
}
function tick(j, traces) {
	// Classic owns the modem card with Pro both on and off. The layout
	// change listener restores the original DOM when leaving New.
	if (!st || !st.board.isConnected || !document.documentElement.classList.contains('tg-modern')) { return; }
	if (!j || j.error || parseInt(j.age, 10) >= 30) {
		if (!j || j.error !== 'busy' || Date.now() - st.last > 30000) { clear(); }
		return;
	}
	if (!st.loaded) { loadShared(); }
	if (st.net && st.net.tgModules.ready && st.simple !== document.body.classList.contains('sc-simple')) { readTiles(); }
	var identity = [j.path, j.modem, j.simslot, j.imsi, j.sim_state, j.cid, j.pci, j.earfcn].join('|');
	if (st.identity !== identity) {
		st.rows = [];
		st.selected = 0;
		st.userSelection = false;
		st.identity = identity;
	}
	if (!j._chains) { j = Object.assign({}, j, { _chains: st.readChains(j) }); }
	var rows = carriers(j, st.unmeasured);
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
	inlineInbox(true);
	if (st.summary) {
		st.summary.classList.add('tg-db-ready');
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
	paint();
}
// Annotate the existing band controls without changing the selection, the
// country filter or the arguments sent by either ModemManager or modemband.
function decorateBands() {
	if (!st || !st.bands || !document.documentElement.classList.contains('tg-modern')) { return; }
	var changes = [], warning = false, live = false, any = false;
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
			any = true;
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
		if (st.bandNav) {
			var entry = st.bandNav.byId[n];
			if (entry) {
				entry.count = buttons.length;
				entry.combo = !!group.querySelector('button[data-combo3g]');
				text(entry.label, entry.count ? after.length + '/' + entry.count : '');
				entry.button.classList.toggle('tg-db-dirty', !!after.length && before.join() !== after.join());
			}
		}
		if (after.length && before.join() !== after.join()) {
			var label = group.parentNode.firstElementChild.textContent.trim();
			changes.push(label + ' · ' + (before.join(', ') || '—') + ' → ' + (after.join(', ') || '—'));
			warning = warning || lost;
		}
	});
	if (st.bandNav) { updateGroups(); }
	if (st.legend) {
		st.legend.hidden = !any;
		text(st.legend, _('Filled tiles show allowed bands') + (live ? '  ·  ● ' + _('On air') : ''));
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
	var names = { 'bands-lte': '4G', 'bands-nr': '5G', 'bands-nr-sa': '5G SA', 'bands-3g': '3G', 'bands-2g': '2G' };
	var table = host.querySelector('[data-blk="freq"] .tg-collapse-inner > table');
	if (!table) { return; }
	var bar = el('div', 'tg-db-bandnav');
	var header = el('tr', 'tg-db-navrow'), cell = el('td');
	cell.colSpan = 2;
	cell.appendChild(bar);
	header.appendChild(cell);
	var nav = { bar: bar, table: table, header: header, groups: [], byId: {}, selected: 'bands-lte' };
	nav.all = button(_('All'), function() { nav.selected = ''; updateGroups(); });
	st.bands.forEach(function(g) {
		var row = g.closest('tr');
		if (!row) { return; }
		var b = button('', function() { nav.selected = g.id; updateGroups(); });
		var title = el('span', '', names[g.id]), label = el('small');
		b.append(title, label);
		var item = { id: g.id, row: row, label: label, count: 0, button: b, title: title };
		nav.groups.push(item);
		nav.byId[g.id] = item;
		bar.appendChild(b);
	});
	bar.appendChild(nav.all);
	if (!nav.groups.length) { return; }
	var first = nav.groups[0].row;
	first.parentNode.insertBefore(header, first);
	st.bandNav = nav;
}
function watchBands(host) {
	st.bands = Array.from(host.querySelectorAll('#bands-lte, #bands-nr, #bands-nr-sa, #bands-3g, #bands-2g'));
	var actions = host.querySelector('#bandsactn .tginfo-modesw');
	if (!actions || !st.bands.length) { return; }
	st.legend = el('div', 'tg-db-legend');
	st.diff = el('div', 'tg-db-diff');
	st.diff.setAttribute('aria-live', 'polite');
	actions.prepend(st.legend, st.diff);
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
		observer.observe(g, { childList: true });
		g.addEventListener('click', decorateBands);
	});
	st.observer = observer;
	decorateBands();
}


function prepare(host, anchor, unmeasured) {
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
			if (st.board !== board || !st.rows.length || !board.isConnected) { return; }
			if (net.tgModules.ready && st.simple !== document.body.classList.contains('sc-simple')) { readTiles(); }
			if (st.shape === null || !!docked() !== host.classList.contains('tg-db-modular')) {
				st.edit = null;
				build();
			} else if (st.openEditor) {
				paint();
			}
		}
		if (net.tgModules.ready) { readTiles(); }
		net.addEventListener('tg-net-ready', function() {
			if (st.board !== board) { return; }
			loadShared();
			readTiles();
			if (st.rows.length && board.isConnected) { st.edit = null; build(); }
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
document.addEventListener('visibilitychange', function() {
	if (!document.hidden && st && st.board.isConnected) { loadShared(true); }
});
window.addEventListener('tg-design-change', function() {
	if (!st || !st.board.isConnected) { return; }
	if (!document.documentElement.classList.contains('tg-modern')) { st.edit = null; clear(); return; }
	// The Network listener usually redraws the bands during this event.
	// Only run the fallback without a fresh snapshot.
	var current = st;
	Promise.resolve().then(function() {
		if (current === st && !st.rows.length && st.board.isConnected) { decorateBands(); }
	});
});
return baseclass.extend({ prepare: prepare, tick: tick, setHistory: setHistory, reset: clear });
