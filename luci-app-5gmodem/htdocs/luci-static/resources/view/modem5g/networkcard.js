'use strict';
'require baseclass';

// Shared Network card layout and signal presentation. Data access belongs to the host.

// Keep only the last successful set of receive chains for each active carrier.
// These display-only readings never become live measurements or history samples.
function antennaCache() {
	var previous, hints, last;
	function value(v) { return v == null || v === '-' ? '' : String(v).trim(); }
	function band(v) { return value(v).split(/\s*(?:@|\()/)[0]; }
	function connected(j) {
		return !/^(?:0|2|3|4|SIM not inserted|SIM is locked)$/.test(j.registration) &&
			!/^(?:absent|locked)$/.test(j.sim_state) && j.antenna_mode !== 'switching' &&
			String(j.gps_radio_limit) !== '1';
	}
	return function(j) {
		if (j.error === 'busy') { return []; }
		if (j.error || Number(j.age) >= 30) {
			previous = hints = last = null;
			return [];
		}
		function same(k) { return value(j[k]) === value(previous[k]); }
		var reuse = previous && (j.modem || j.path) && connected(j) && connected(previous) &&
			qualRat(previous.mode) === qualRat(j.mode) && band(j.pband) === band(previous.pband) &&
			['path','modem','backend','thermal_family','simslot','sim_state','pci','earfcn'].every(same) &&
			!(Number(j.conn_time_sec) < Number(previous.conn_time_sec)) &&
			((/^\d+$/.test(value(j.pci)) && /^\d+$/.test(value(j.earfcn))) ||
			 ['cid','cid_dec','cid_hex'].some(function(k) { return value(j[k]) && same(k); }));

		// Supplementary queries (e.g. FG360 MIPC) can omit identifiers and
		// bandwidth together with the readings. Compare with the last known
		// values so a later conflicting answer still invalidates the cache.
		var known = {};
		['imei','imsi','iccid','cid','cid_hex','cid_dec','operator_code','operator_mcc','operator_mnc',
		 'antenna_mode','rxdiv'].forEach(function(k) {
			var v = value(j[k]);
			if (!v) { return; }
			known[k] = v;
			if (reuse && hints[k] && hints[k] !== v) { reuse = false; }
		});
		hints = reuse ? Object.assign(hints, known) : known;

		var readings = [], at = Date.now() - 1000 * Math.max(0, Number(j.age) || 0);
		for (var i = 0; i <= 4; i++) {
			var p = i ? 's' + i : '';
			if (i && (!band(j[p + 'band']) || /deactiv|inactiv/i.test(j[p + 'state'] || ''))) { continue; }
			var raw = value(j[p + 'antports']);
			var ports = raw && raw.split(/\s+/).filter(function(port) {
				return /^\d+:(-?\d+(\.\d+)?)?:(-?\d+(\.\d+)?)?(:(-?\d+(\.\d+)?)?)?$/.test(port) && /:-?\d/.test(port);
			});
			if (ports.length) {
				readings[i] = { ports: ports.join(' '), at: at };
			} else if (reuse && last[i] && (!i || (band(j[p + 'band']) === band(previous[p + 'band']) &&
					same(p + 'pci') && same(p + 'earfcn')))) {
				readings[i] = { ports: last[i].ports, at: last[i].at, cached: true };
			}
		}
		previous = j;
		last = readings;
		return readings;
	};
}
function readingTime(reading, _) {
	return reading && reading.cached ? _('Last reading') + ' · ' + new Date(reading.at).toLocaleTimeString() : '';
}

// waiting_sim is a dialler flag. It can outlive a SIM insertion or a PIN prompt.
function withSimStatus(sample) {
	var reg = String(sample.registration == null ? '' : sample.registration).trim();
	var state = sample.sim_state;
	var ip = [sample.ipaddr, sample.ipaddr6].some(function(addr) {
		return addr && addr !== '-' && addr !== '0.0.0.0' && addr !== '::';
	});
	if (!ip && /^(?:-|[0234])?$/.test(reg)) {
		if (state === 'absent') { reg = 'SIM not inserted'; }
		else if (state === 'locked') { reg = 'SIM is locked'; }
	}
	if (reg === 'SIM not inserted') {
		// A cached operator can still be present until the next complete poll.
		return Object.assign({}, sample, { registration: reg, conn_time: '-', conn_time_sec: null,
			operator_name: '-', home_operator: '', sim_operator_code: '',
			operator_mcc: '', operator_mnc: '', home_mcc: '', home_mnc: '', roaming: '0' });
	}
	return reg === 'SIM is locked' ? Object.assign({}, sample, { registration: reg }) : sample;
}

var QUAL_T = {
	lte:  { rsrp: [ -110, -100, -90 ], rsrq: [ -17, -13, -10 ], sinr: [ 0, 10, 20 ], rssi: [ -85, -75, -65 ] },
	nr:   { rsrp: [ -115, -105, -95 ], rsrq: [ -15, -13, -10 ], sinr: [ 0, 10, 20 ], rssi: [ -85, -75, -65 ] },
	umts: { rscp: [ -105, -95, -85 ], ecio: [ -15, -10, -6 ], rssi: [ -103, -97, -89 ] },
	gsm:  { rssi: [ -103, -97, -89 ] }
};
var QUAL_WIN = {
	rsrp: [ -120, -70 ], rsrq: [ -20, -3 ], sinr: [ -5, 30 ], rssi: [ -100, -50 ],
	csq: [ 0, 31 ], rscp: [ -120, -75 ], ecio: [ -24, 0 ]
};
// Keep this literal JSON so the Linux tray can use the card without a browser.
var SIGNAL_STYLE = {
	"colors": [ "#d95c5c", "#d97a3c", "#7fae3a", "#2fb885" ],
	"steps": [ 1, 20, 40, 60, 80 ],
	"ink": [ 0, 0, 0, 1, 2, 3 ],
	"bars": [ [ 3.1, 24.4 ], [ 11.5, 18.8 ], [ 19.9, 13.6 ], [ 28, 8.1 ], [ 36.4, 2.4 ] ],
	"width": 6.9, "bottom": 29.8
};
var QUAL_COLOR = SIGNAL_STYLE.colors;
var QUAL_GRAD = [
	'linear-gradient(90deg, #d95c5c, #f87171)',
	'linear-gradient(90deg, #d97a3c, #fb923c)',
	'linear-gradient(90deg, #7fae3a, #a3cf4f)',
	'linear-gradient(90deg, #2fb885, #34d399)'
];
function ratFill(mode) {
	var m = String(mode == null ? '' : mode).trim().toLowerCase();
	if (!m || m === '-') { return 'none'; }
	if (/nsa|5g\s*\|\s*4g/.test(m)) { return 'nsa'; }
	if (/5g|\bnr/.test(m)) { return 'sa'; }
	if (/lte|4g/.test(m)) { return 'lte'; }
	if (/umts|hs[dpu]?pa|wcdma|td-scdma|3g|\bh\+?\b/.test(m)) { return 'umts'; }
	if (/gsm|edge|gprs|2g/.test(m)) { return 'gsm'; }
	return 'none';
}
function qualRat(mode) {
	var m = String(mode == null ? '' : mode).toLowerCase();
	if (/nsa/.test(m)) { return 'lte'; }
	if (/5g|nr/.test(m)) { return 'nr'; }
	if (/lte|4g/.test(m)) { return 'lte'; }
	if (/umts|hspa|wcdma|3g/.test(m)) { return 'umts'; }
	if (/gsm|edge|gprs|2g/.test(m)) { return 'gsm'; }
	return 'lte';
}
function qualThresholds(key, rat) {
	var tab = QUAL_T[rat] || QUAL_T.lte;
	if (key === 'csq') {
		var r = tab.rssi || QUAL_T.lte.rssi;
		return r.map(function(x) { return (x + 113) / 2; });
	}
	return tab[key] || QUAL_T.lte[key] || QUAL_T.umts[key] || null;
}
var _rssiCapRsrq = null;
function qualRssiCap(rsrq) {
	var n = parseFloat(rsrq);
	_rssiCapRsrq = isNaN(n) ? null : n;
}
function qualLevel(key, v, rat, rsrq) {
	var t = qualThresholds(key, rat), n = parseFloat(v);
	if (!t || isNaN(n)) { return null; }
	var l = 0;
	for (var i = 0; i < t.length; i++) { if (n >= t[i]) { l = i + 1; } }
	var rr = QUAL_T[rat] ? rat : 'lte';
	if (key === 'rssi' && (rr === 'lte' || rr === 'nr')) {
		var q = (rsrq != null && rsrq !== '' && rsrq !== '-') ? rsrq : _rssiCapRsrq;
		var lq = (q == null) ? null : qualLevel('rsrq', q, rr);
		if (lq != null && lq < l) { l = lq; }
	}
	return l;
}
function qualPct(key, v, rat, rsrq) {
	var w = QUAL_WIN[key], n = parseFloat(v);
	if (!w || isNaN(n)) { return null; }
	var t = qualThresholds(key, rat);
	var pc;
	if (!t || t.length !== 3) {
		pc = 100 * (n - w[0]) / (w[1] - w[0]);
	} else {
		var pts = [ Math.min(w[0], t[0] - (t[1] - t[0])), t[0], t[1], t[2], Math.max(w[1], t[2] + (t[2] - t[1])) ];
		if (n <= pts[0]) { pc = 0; }
		else if (n >= pts[4]) { pc = 100; }
		else {
			for (var i = 0; i < 4; i++) {
				if (n < pts[i + 1]) { pc = 25 * i + 25 * (n - pts[i]) / (pts[i + 1] - pts[i]); break; }
			}
		}
		var lvl = qualLevel(key, n, rat, rsrq);
		if (lvl != null) { pc = Math.max(lvl * 25 + 1, Math.min(lvl * 25 + 25, pc)); }
	}
	pc = Math.round(pc);
	return pc < 0 ? 0 : (pc > 100 ? 100 : pc);
}

function signalStep(p) {
	p = parseInt(p, 10);
	var step = 0;
	while (step < SIGNAL_STYLE.steps.length && p >= SIGNAL_STYLE.steps[step]) { step++; }
	return step;
}
function signalColor(step) {
	return QUAL_COLOR[SIGNAL_STYLE.ink[step]];
}
function signalSet(svg, p) {
	var st = signalStep(p);
	svg.setAttribute('data-step', String(st));
	svg.style.color = signalColor(st);
	var r = svg.querySelectorAll('rect');
	for (var i = 0; i < r.length; i++) { r[i].setAttribute('fill-opacity', i < st ? '1' : '0.35'); }
	return svg;
}
function signalBars() {
	return SIGNAL_STYLE.bars.map(function(b) {
		return { x: b[0], y: b[1], width: SIGNAL_STYLE.width, height: Math.round((SIGNAL_STYLE.bottom - b[1]) * 10) / 10, rx: 1.9 };
	});
}
function signalSvg(p) {
	var ns = 'http://www.w3.org/2000/svg';
	var svg = document.createElementNS(ns, 'svg');
	svg.setAttribute('class', 'tg-sig');
	svg.setAttribute('viewBox', '0 0 48 32');
	svg.setAttribute('width', '48');
	svg.setAttribute('height', '32');
	svg.setAttribute('aria-hidden', 'true');
	signalBars().forEach(function(b) {
		var r = document.createElementNS(ns, 'rect');
		Object.keys(b).forEach(function(name) { r.setAttribute(name, String(b[name])); });
		r.setAttribute('fill', 'currentColor');
		svg.appendChild(r);
	});
	return signalSet(svg, p);
}

function qualLabel(lvl, _) {
	return [ _('Poor'), _('Fair'), _('Good'), _('Excellent') ][lvl];
}
function metricBarEl(E, id, proton) {
	if (proton) {
		return E('div', { 'id': id, 'class': 'cbi-progressbar', 'title': '-' }, E('div'));
	}
	return E('div', { 'id': id, 'class': 'tg-mbar', 'title': '-' }, [
		E('div', { 'class': 'tg-mbar-t' }, E('div', { 'class': 'tg-mbar-fill' })),
		E('div', { 'class': 'tg-mbar-v' }, '-')
	]);
}
var METRICS = [
	[ 'csq', 'CSQ', '' ], [ 'rssi', 'RSSI', 'dBm' ], [ 'rsrp', 'RSRP', 'dBm' ],
	[ 'rsrq', 'RSRQ', 'dB' ], [ 'sinr', 'SINR', 'dB' ],
	[ 'rscp', 'RSCP', 'dBm' ], [ 'ecio', 'Ec/No', 'dB' ]
];
var UNITS = Object.fromEntries(METRICS.map(function(row) { return [ row[0], row[2] ]; }));

function paintMetric(E, _, pg, metrics, key) {
	var rawVal = metrics.values[key], unit = UNITS[key];
	var rat = key === 'rscp' || key === 'ecio' ? 'umts' : metrics.rat;
	var rsrq = metrics.values.rsrq;
	if (!pg || !pg.firstElementChild) { return; }
	var pf = pg.querySelector('.tg-mbar-fill') || pg.firstElementChild;
	var tv = pg.querySelector('.tg-mbar-v');
	var td = pg.closest && pg.closest('td');
	if (!tv) { pg.style.width = '100%'; }

	var vn = parseFloat(rawVal);
	if (rawVal == null || rawVal === '' || rawVal === '-' || isNaN(vn)) {
		pf.style.width = '0%';
		pf.style.background = 'rgba(128,128,128,.35)';
		pg.setAttribute('data-tg-reading', '—');
		pg.setAttribute('title', '—');
		if (tv) { tv.textContent = '—'; }
		if (td) { cellScale(td, null); }
		return;
	}

	var lvl = qualLevel(key, vn, rat, rsrq), pc = qualPct(key, vn, rat, rsrq);
	if (pc == null) { pc = 0; }
	pf.style.width = Math.max(4, pc) + '%';
	pf.style.background = (lvl == null) ? 'rgba(128,128,128,.45)' : QUAL_GRAD[lvl];
	if (td) { cellScale(td, pc, QUAL_COLOR[lvl], 20); }
	var vt = vn + (unit ? (' ' + unit) : '');
	// Privacy mode removes tooltips. The signal reading is public and must
	// remain legible even when the theme uses the title as a bar label.
	pg.setAttribute('data-tg-reading', vt);
	pg.setAttribute('title', (lvl == null) ? vt : (vt + ' | ' + qualLabel(lvl, _)));
	if (tv) {
		tv.textContent = '';
		tv.appendChild(pg.ownerDocument.createTextNode(vt));
		if (lvl != null) {
			tv.appendChild(E('small', { 'style': 'color:' + QUAL_COLOR[lvl] }, qualLabel(lvl, _)));
		}
	}
}

// A cell is either lit or empty, even when the track resizes between samples.
function fillSegments(track, pct, count) {
	var lit = Math.round(Math.max(0, Math.min(100, pct || 0)) * count / 100);
	if (!track.firstChild) {
		for (var i = 0; i < count; i++) { track.appendChild(track.ownerDocument.createElement('i')); }
	}
	for (var j = 0; j < count; j++) { track.children[j].classList.toggle('tg-db-lit', j < lit); }
}
// Live tables move between Classic and widgets. Retain the native reading
// and reuse its thresholds when a different style is selected in the editor.
function refreshCellScale(td) {
	if (!td._tgScale) { return; }
	var current = td.querySelector('.tg-cell-scale');
	var panel = td.closest('.tg-db-card, .tg-db-inline');
	// A live table can be painted before its card has resolved Auto. An
	// explicit smooth choice is distinct from an absent data-style.
	var style = (panel && panel.dataset.style) || td.ownerDocument.documentElement.dataset.tgMeter;
	if (!['bars','ring','value'].includes(style)) {
		if (current) { current.remove(); }
		return;
	}
	if (!current) {
		current = td.ownerDocument.createElement('span');
		current.setAttribute('aria-hidden', 'true');
		td.appendChild(current);
	}
	if (current.dataset.meter !== style) {
		current.dataset.meter = style;
		current.className = 'tg-cell-scale' + (style === 'bars' ? ' tg-db-segments' : style === 'ring' ? ' tg-db-orbit' : '');
		current.replaceChildren();
	}
	current.style.setProperty('--db-signal', td._tgScale.color || 'var(--db-active)');
	if (style === 'bars') { fillSegments(current, td._tgScale.pct, td._tgScale.count); }
	if (style === 'ring') { current.style.setProperty('--reading', Math.max(0,Math.min(100,td._tgScale.pct)) + '%'); }
}
function cellScale(td, pct, color, count) {
	if (pct == null) {
		if (td._tgScale) {
			var scale = td.querySelector('.tg-cell-scale');
			if (scale) { scale.remove(); }
			td._tgScale = null;
		}
		return;
	}
	td._tgScale = { pct: pct, color: color, count: count || 10 };
	refreshCellScale(td);
}
// Secondary pages can paint before the server's appearance record arrives.
// Retain the reading, not the minimum width of the smooth CSS fill.
function readingScale(host, pct, color) {
	host.classList.add('tg-reading-meter');
	cellScale(host, pct, color, 20);
}
function tileMeter(tile, pct, level, minimum) {
	var present = pct != null && isFinite(pct);
	tile.bar.style.visibility = present ? '' : 'hidden';
	if (present) {
		tile.fill.style.width = Math.max(minimum || 3, Math.min(100, pct)) + '%';
		tile.fill.style.background = QUAL_GRAD[level] || QUAL_COLOR[level] || '';
	}
	readingScale(tile.bar, present ? pct : null, QUAL_COLOR[level]);
}
function trialScale(td, key, value) {
	var level = qualLevel(key, value, 'lte');
	if (level == null) { return; }
	var pct = qualPct(key, value, 'lte');
	td._tgScale = { pct: pct, color: QUAL_COLOR[level], count: 10 };
	var track = td.ownerDocument.createElement('span');
	track.className = 'tg-trial-meter';
	track.style.setProperty('--db-signal', QUAL_COLOR[level]);
	track.style.setProperty('--tg-trial-pct', pct + '%');
	track.setAttribute('aria-hidden', 'true');
	td.appendChild(track);
}
function paintMetricCell(E, td, key, v, text, rat, cap, proton) {
	var has = (v != null && v !== '' && v !== '-');
	var txt = has ? String(text != null ? text : v) : '-';
	var level = has ? qualLevel(key, v, rat, cap) : null;
	var color = level == null ? null : QUAL_COLOR[level];
	var width = level == null ? null : qualPct(key, v, rat, cap);
	var pc = width == null ? null : Math.max(4, width);
	var neighbor = td.closest && td.hasAttribute('data-m');

	if (proton) {
		if (pc != null) {
			var pb = td.querySelector('.cbi-progressbar');
			if (!pb) {
				td.textContent = '';
				pb = E('div', { 'class': 'cbi-progressbar' }, [ E('div', { 'style': 'box-shadow:none' }) ]);
				td.appendChild(pb);
			}
			pb.setAttribute('data-tg-reading', txt);
			pb.setAttribute('title', txt);
			var pf = pb.firstElementChild;
			pf.style.width = pc + '%';
			pf.style.background = QUAL_GRAD[level] || color;
			if (neighbor) { cellScale(td, width, color); }
			return;
		}
		td.textContent = txt;
		if (neighbor) { td._tgScale = null; }
		return;
	}

	var tn = td.firstChild;
	if (!tn || tn.nodeType !== 3) { td.textContent = ''; tn = td.ownerDocument.createTextNode(''); td.appendChild(tn); }
	tn.nodeValue = txt;
	td.style.color = color || '';
	td.style.fontWeight = color ? '600' : '';

	var bar = td.querySelector('.metric-bar');
	if (pc != null) {
		if (!bar) { bar = E('div', { 'class': 'metric-bar' }, [ E('div', {}) ]); td.appendChild(bar); }
		var bf = bar.firstElementChild;
		bf.style.width = pc + '%';
		bf.style.background = QUAL_GRAD[level] || color;
	} else if (bar) {
		bar.parentNode.removeChild(bar);
	}
	if (neighbor) { cellScale(td, width, color); }
}

var CARRIER_METRICS = [ 'rsrp', 'rsrq', 'rssi', 'sinr' ];

function numericField(value) {
	if (!/^-?\d+(?:\.\d+)?$/.test(String(value).trim())) { return null; }
	return Number(value);
}

function lteBand(value) {
	var match = String(value || '').match(/^B?(\d+)$/i);
	return match ? 'B' + match[1] : null;
}

function freshNeighbors(neighbors, snapshotAge) {
	var age = snapshotAge == null || snapshotAge === '' ? 0 : numericField(snapshotAge);
	if (age == null || age < 0 || age > 30 || !Array.isArray(neighbors)) { return []; }
	return neighbors.filter(function(cell) {
		var measuredAge = numericField(cell.age);
		return measuredAge != null && measuredAge >= 0 && measuredAge + age <= 30;
	});
}

// Both views receive raw serving-carrier data and dated LTE cell measurements.
function carrierFromNeighbor(carrier, primary, neighbors, snapshotAge, inferChannel) {
	var pci = numericField(carrier.pci);
	if (carrier.rat !== 'lte' || pci == null) { return carrier; }
	var channel = numericField(carrier.channel);
	var band = lteBand(carrier.band);
	var matches = freshNeighbors(neighbors, snapshotAge).filter(function(cell) {
		var measuredBand = lteBand(cell.band);
		var measuredChannel = numericField(cell.earfcn);
		return (cell.serving !== true && String(cell.serving) !== '1' && cell.rat !== 'nr' &&
			!/^n\d/i.test(cell.band || '') && numericField(cell.pci) === pci &&
			measuredChannel != null && (channel == null || measuredChannel === channel) &&
			(!band || !measuredBand || band === measuredBand));
	});
	if (matches.length !== 1) { return carrier; }
	var neighbor = matches[0];
	var measuredChannel = numericField(neighbor.earfcn);
	var primaryPci = numericField(primary.pci);
	if ((channel == null && (!inferChannel || pci === primaryPci)) ||
		(pci === primaryPci && measuredChannel === numericField(primary.channel))) { return carrier; }
	var result = Object.assign({}, carrier);
	if (channel == null) {
		result.channel = measuredChannel;
		result.inferred = true;
	}
	if (!result.band || result.band === '-') {
		result.band = lteBand(neighbor.band);
		result.inferred = !!result.band || result.inferred;
	}
	var marked = CARRIER_METRICS.filter(function(key) {
		var value = numericField(neighbor[key]);
		if (isFinite(parseFloat(result[key])) || value == null) { return false; }
		result[key] = value;
		return true;
	});
	if (marked.length) { result.neighbor_metrics = marked; }
	return result;
}

function carrierMetricSource(_) {
	return _('Neighbour cell measurement with matching PCI and EARFCN');
}

function paintCarrierMetric(E, _, td, key, carrier, rat, proton) {
	var marked = (carrier.neighbor_metrics || []).indexOf(key) !== -1;
	if (marked) { td.title = carrierMetricSource(_); }
	else { td.removeAttribute('title'); }
	td.classList.toggle('tg-ca-neighbor-mark', marked && proton);
	paintMetricCell(E, td, key, carrier[key], marked ? carrier[key] + '*' : null,
		rat, key === 'rssi' ? carrier.rsrq : undefined, proton);
}

// Keep each extra carrier with its plus sign and its own frequency. Work
// on escaped modem text before adding markup or translated tooltips.
function carrierLine(_, mode, idle) {
	var sep = '<span class="tg-air-sep" style="font-weight:normal;opacity:.65">';
	var text = mode.replace(/[&<>]/g, function(c) {
		return { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c];
	});
	var activeEnd = text.length, paired = false;
	idle.forEach(function(band) {
		if (/^[Bn]\d+$/.test(band)) { text += ' + ' + band; }
	});
	var line = text.replace(/(\+\s*)?\b([Bn]\d+)\b(?:\s*(\([^)]*\)))?|\([^)]*\)|\|/g, function(token, plus, band, freq, offset) {
		if (token === '|') { return sep + '|</span>'; }
		if (!band) { return '<span class="tginfo-freq">' + token + '</span>'; }
		var standby = offset >= activeEnd, nr = band[0] === 'n';
		var style = standby ? 'tginfo-band tginfo-band-idle' :
			'cbi-button-action important tginfo-band' + (nr ? ' tginfo-band-nr' : '');
		var tip = standby ?
			_('Standby carrier: the network has assembled this band into the aggregation but it is idle now - it activates when traffic grows') :
			_('Active carrier: this band is carrying your data right now');
		var chip = '<span class="tg-air-carrier">' + (plus ? sep + '+</span> ' : '') +
			'<span class="btn cbi-button ' + style + '" title="' + tip + '">' + band + '</span>' +
			(freq ? ' <span class="tginfo-freq">' + freq + '</span>' : '') + '</span>';
		// In the wrapping summary, keep two consecutive NR carriers on the
		// same band together. Each retains its own plus sign and state.
		if (paired) { paired = false; return chip + '</span>'; }
		var next = nr && /^\s*\+\s*(n\d+)\b/.exec(text.slice(offset + token.length));
		paired = next && next[1] === band;
		return (paired ? '<span class="tg-air-pair">' : '') + chip;
	});
	return '<span class="tg-air-line">' + line + '</span>';
}

// A separate slot keeps intermittent radio readings out of the band list.
// Classic renders both spans inline. New positions them independently.
function radioBlock(E, mode) {
	return E('div', { 'class': 'tg-radio-block' }, [ mode, E('span', { 'class': 'tg-radio-rank tginfo-freq' }) ]);
}

function paintRank(block, _, json) {
	var rank = block.querySelector('.tg-radio-rank');
	if (!rank) { return; }
	var text = '', tip = '';
	var pm = parseInt(json.pmimo, 10);
	if (pm >= 1 && pm <= 4) {
		text = 'MIMO ' + pm + '×' + pm;
		tip = _('Transmission rank: the network is sending %d parallel data streams right now').format(pm);
	} else if (json.rxdiv === 'noant') {
		text = 'RX 1';
		tip = _('Receive diversity: on, but the second antenna is not connected');
	} else if (json.rxdiv === '4rx' || json.rxdiv === '2rx' || json.rxdiv === 'off') {
		text = (json.rxdiv === '4rx') ? 'RX 4' : (json.rxdiv === '2rx') ? 'RX 2' : 'RX 1';
		tip = (json.rxdiv === '4rx') ? _('Receive diversity: on, 4 receivers (4RX)')
		         : (json.rxdiv === '2rx') ? _('Receive diversity: on (2RX)')
		         : _('Receive diversity: off - the second antenna is not used');
	} else {
		var ports = String(json.antports || '').trim().split(/\s+/).filter(function(l) { return (/:-?\d/).test(l); });
		if (ports.length) {
			var count = ports.filter(function(l) {
				var m = l.match(/^\d+:(-?\d+)/);
				return m && parseInt(m[1], 10) > -130;
			}).length;
			text = 'RX ' + count + '/' + ports.length;
			tip = _('Receive chains: %d of %d antenna ports hear the network (details in the Antenna ports table)').format(count, ports.length);
		}
	}
	if (rank.textContent !== text) { rank.textContent = text; }
	if (rank.title !== tip) { rank.title = tip; }
}

// Use only exact byte counters. Differencing rounded MiB values would
// turn continuous traffic into bursts. Drop the baseline on a reconnect.
function summarySample(j, now) {
	function raw(key) {
		var value = j[key + '_bytes'];
		if (/^\d+$/.test(value)) { return Number(value); }
		var match = /^(\d+) B$/.exec(j[key]);
		return match ? Number(match[1]) : NaN;
	}
	var rx = raw('rx'), tx = raw('tx'), duration = parseInt(j.conn_time_sec, 10);
	if (!Number.isSafeInteger(rx) || !Number.isSafeInteger(tx) || !(duration >= 0)) { return null; }
	return { device: [j.path,j.usb_generation,j.modem,j.iface,j.simslot,j.imsi,j.iccid,j.sim_state].join('|'),
		time: now - Math.max(0, Number(j.age) || 0), duration: duration, rx: rx, tx: tx };
}
// Resolve only catalog icons. In roaming the decoration belongs to the home SIM.
function summaryBrand(j) {
	if (/^(?:SIM |eSIM |Network personalization PIN)/.test(j.registration) ||
			/^(?:absent|locked)$/.test(j.sim_state)) { return null; }
	var home = j.home_operator && j.home_operator !== '-' && (+j.roaming === 1 || +j.registration === 5 || +j.registration === 7);
	var plmn = home ? String(j.home_mcc || '') + (j.home_mnc || '') :
		String(j.operator_mcc || '') + (j.operator_mnc || '');
	var name = home || !j.operator_name || j.operator_name === '-' ? j.home_operator : j.operator_name;
	return operatorIcon(name, j.sim_operator_code || plmn);
}

// Reuse the live IP rows, including their privacy masks and country flags.
// Leaving New or losing IPv6 puts IPv4 back in the ordinary connection grid.
function summaryAddresses(box, active) {
	var pop = box.querySelector('.tg-ip-stack');
	var v6 = box.querySelector('#modemip6n,.tg-sum-modemip6n');
	var v4 = box.querySelector('#modemipn,.tg-sum-modemipn');
	if (!active || !v6 || v6.style.display === 'none') {
		if (pop) {
			if (v4) { pop.before(v4); }
			if (v6) { pop.before(v6); }
			pop.remove();
		}
		return;
	}
	if (!pop) {
		pop = document.createElement('details');
		pop.className = 'tg-ip-stack';
		var trigger = document.createElement('summary');
		var fallback = document.createElement('span');
		fallback.textContent = 'IPv6';
		var panel = document.createElement('div');
		panel.className = 'tg-tpop';
		(v4 || v6).before(pop);
		if (v4) { trigger.appendChild(v4); }
		trigger.appendChild(fallback);
		panel.appendChild(v6);
		pop.append(trigger, panel);
		pop.onpointerenter = function(e) {
			if (e.pointerType === 'mouse') { pop.open = true; }
		};
		pop.onpointerleave = function(e) {
			if (e.pointerType === 'mouse') { pop.open = false; }
		};
		// Native summary activation handles touch, Enter and Space.
		trigger.onclick = function() { trigger.focus({ preventScroll: true }); };
		trigger.onblur = function() { pop.open = false; };
		pop.onkeydown = function(e) {
			if (e.key === 'Escape') { pop.open = false; }
		};
	}
	pop.firstElementChild.lastElementChild.hidden = !!v4 && v4.style.display !== 'none';
}

function paintSummaryDetails(box, j, brand, icon, _) {
	summaryAddresses(box, !!j);
	// Clip only the illustration. The SIM and temperature popovers must
	// remain free to extend outside the modem card.
	var mark = box.querySelector('.tg-summary-mark');
	if (mark && mark.dataset.brand !== brand) { mark.remove(); mark = null; }
	if (!mark && brand) {
		mark = document.createElement('span');
		mark.className = 'tg-summary-mark';
		mark.dataset.brand = brand;
		mark.setAttribute('aria-hidden', 'true');
		var img = document.createElement('img');
		img.alt = '';
		img.draggable = false;
		img.src = icon('icons/5gmodem/' + brand + '.svg');
		mark.appendChild(img);
		box.appendChild(mark);
	}
	var previous = box._tgSample;
	var current = j && !/^(?:SIM |eSIM )/.test(j.registration) ? summarySample(j, Date.now() / 1000) : null;
	var dt = current && previous ? current.time - previous.time : 0;
	var continuous = current && previous && current.device === previous.device &&
		current.duration >= previous.duration && current.rx >= previous.rx && current.tx >= previous.tx;
	// A redraw or a short polling interval must not keep moving the
	// baseline forward before the first rate can be calculated.
	if (!continuous || dt < 0 || dt >= 3) {
		box._tgSample = current;
		function speed(k) {
			if (!continuous || dt < 3 || dt > 30) { return '0'; }
			var value = ((current[k] - previous[k]) * 8 / (dt * 1000000)).toFixed(1);
			return value === '0.0' ? '0' : value;
		}
		box._tgRate = [speed('rx'), speed('tx')];
	}
	var rate = box.querySelector('.tg-conn-speed');
	if (rate && box._tgRate) {
		rate.children[0].textContent = '↓ ' + box._tgRate[0];
		rate.children[1].textContent = '↑ ' + box._tgRate[1];
	}
}

function simProblem(reg, _) {
	switch (reg) {
	case 'SIM not inserted': return _('SIM not inserted');
	case 'SIM is locked': return _('SIM is locked');
	case 'SIM PIN required': return _('SIM PIN required');
	case 'SIM PUK required': return _('SIM PUK required');
	case 'SIM failure': return _('SIM failure');
	case 'SIM busy': return _('SIM busy');
	case 'SIM wrong': return _('SIM wrong');
	case 'eSIM has no profile': return _('The active eSIM has no profile: switch to the physical SIM or download a profile');
	case 'Network personalization PIN required': return _('Network personalization PIN required');
	default: return '';
	}
}

function hasSessionAddress(json) {
	// A tether can keep its local address while the mobile session is down.
	if (json.data_connected === false) { return false; }
	return [json.ipaddr, json.ipaddr6].some(function(addr) {
		var ip = String(addr || '').trim().split('/')[0];
		if (ip.indexOf(':') >= 0) { return !/^(?:::$|::1$|fe[89ab][0-9a-f]:|ff[0-9a-f]{2}:)/i.test(ip); }
		return /^\d{1,3}(?:\.\d{1,3}){3}$/.test(ip) && !/^(?:0\.|127\.|169\.254\.)/.test(ip);
	});
}

function noAtStatusText(json, _) {
	if (json.at_unavailable === '1')
		return _('No AT port in the current USB mode.');
	return _('Metrics are not polled: background AT polling is off');
}

function tetherText(json, _) {
	if (json.tether === 'router') {
		if (json.tether_state === 'ready') {
			var router = json.tether_name === 'AI OpenStick'
				? _('%s shares internet over USB.').format(json.tether_name)
				: _('A router shares internet over USB.');
			return router + (json.ipaddr ? ' ' + _('This router got the address %s from it.').format(json.ipaddr) : '')
				+ ' ' + (json.openstick
					? _('The modem asks for its web password - enter it on the Modem page')
					: _('Signal, operator and SMS are managed on that router.'));
		}
		return _('A router is connected over USB but has not given an address yet.');
	}
	if (json.tether !== 'iphone') {
		var nm = (json.tether_name && json.tether_name !== '-') ? json.tether_name : _('Phone');
		if (json.tether_state === 'ready') {
			return _('%s shares internet over USB.').format(nm) + (json.ipaddr ? ' ' + _('Address: %s.').format(json.ipaddr) : '')
				+ ' ' + (json.tether === 'android'
					? _('To read cellular metrics, enable USB debugging and authorize this router on the phone.')
					: _('Signal, operator and SMS are not available from a phone.'));
		}
		return _('%s is connected but does not share internet. Turn on USB tethering on the phone.').format(nm);
	}
	switch (json.tether_state) {
	case 'ready':
		return _('iPhone shares internet over USB.') + (json.ipaddr ? ' ' + _('Address: %s.').format(json.ipaddr) : '')
			+ ' ' + _('Signal, operator and SMS are not available from an iPhone.');
	case 'no_hotspot':
		return _('iPhone is connected but does not share internet. Turn on Personal Hotspot on the iPhone.');
	case 'no_usbmuxd':
	case 'no_driver':
		return _('iPhone is connected. To use it as a USB modem, install the usbmuxd and kmod-usb-net-ipheth packages.');
	default:
		return _('iPhone is connected. Unlock it, tap Trust on the iPhone and turn on Personal Hotspot.');
	}
}

// A route may be on Wi-Fi while a modem still has a valid session.
// Only a probe for this exact interface can confirm Internet access.
function linkStatus(link, _) {
	if (!link) { return null; }
	if (link.health === 'gone') { return { state: 'off', text: _('Device is gone') }; }
	// Manual-only uplinks can still be selected and carry traffic.
	if (link.manual && !link.live && (!link.health || link.health === 'down' || link.health === 'unknown')) {
		return { state: 'unknown', text: _('Manually disabled') };
	}
	if (link.health === 'down') {
		var localOnly = link.has_route === false;
		var reason = localOnly ? _('Local network only') : _('No internet on this link');
		var step = [null, _('Reconnecting'), _('Rebooting'), _('USB power cycle')][Number(link.healstep)];
		var status = { state: 'off', text: step ? reason + ' · ' + step : reason };
		if (localOnly) { status.tip = _('This computer does not use this interface to access the Internet.'); }
		return status;
	}
	if (link.health === 'unknown') { return { state: 'unknown', text: _('Checking…') }; }
	if (link.health === 'limited' || (link.health === 'up' && link.limited)) {
		return { state: 'limited', text: _('Access limited'), tip: _('An allowlist may be active') };
	}
	if (link.health === 'up' || link.health === 'full') {
		return { state: 'on', text: _('Internet is working') };
	}
	return null;
}

function simpleStatus(json, _, links) {
	var reg = String(json.registration || '');
	var regOk = (reg === '1' || reg === '5');
	var hasIp = hasSessionAddress(json);
	var st, txt;
	if (simProblem(reg, _))  { st = 'off';     txt = simProblem(reg, _); }
	else if (regOk && (hasIp || json.data_connected === true)) { st = 'on'; txt = _('Online'); }
	else if (regOk)       { st = 'unknown'; txt = _('Registered on the network, connecting…'); }
	else if (reg === '7') { st = 'unknown'; txt = _('SMS only — no data connection'); }
	else if (json.tether) { st = (json.tether_state === 'ready') ? 'on' : 'unknown'; txt = tetherText(json, _); }
	else if (!json.modem || json.modem === '-') { st = 'off'; txt = _('No modem found') + ' — ' + _('Plug the modem into USB — setup is automatic'); }
	else { st = 'off'; txt = _('No network') + ' — ' + _('Check the SIM card and the antennas'); }
	if (json.no_at == '1' && (reg === '' || reg === '-') && json.modem && json.modem !== '-') {
		if (hasIp) { st = 'on'; txt = _('Online'); }
		else { st = 'unknown'; txt = noAtStatusText(json, _); }
	}
	if (json.error === 'busy' && !regOk && !hasIp && !simProblem(reg, _)) {
		st = 'unknown'; txt = _('Collecting data from the modem…');
	}
	// A stale positive sample must not mask a missing SIM or a new connection attempt.
	if (!json.error && json.iface && json.iface !== '-' && Array.isArray(links) &&
		!simProblem(reg, _) && reg !== '7' && reg !== '6' && (json.modem && json.modem !== '-' || json.tether)) {
		var row = links.find(function(o) { return o && o.iface === json.iface; });
		var verdict = linkStatus(row, _);
		if (verdict && (st === 'on' || verdict.state === 'off' || (row.manual && verdict.state === 'unknown'))) {
			verdict.registered = regOk;
			return verdict;
		}
	}
	return { state: st, text: txt, registered: regOk };
}

function simpleLine(E, _, status, live) {
	function field(name) {
		return live ? { id: 'sc-' + name } : { 'class': 'tg-sum-' + name };
	}
	var lamp = field('lamp');
	lamp['class'] = (lamp['class'] || '') + ' netpri-svcdot ' + (status ? status.state : 'unknown');
	var line = field('line');
	if (status && status.tip) { line.title = status.tip; }
	if (status && status.text.length > 35) { line['class'] = (line['class'] || '') + ' tg-long-state'; }
	return E('span', line, [
		E('span', lamp), E('span', field('text'), status ? status.text : _('Checking the modem…'))
	]);
}

function summary(E, content) {
	var children = [ content.signal || E('div', { 'class': 'tginfo-signal', 'id': 'signal' }, [ '-' ]) ];
	if (content.sim) { children.push(content.sim); }
	children.push(
		E('div', { 'class': 'tginfo-status' }, content.status),
		E('div', { 'class': 'tginfo-info' }, content.connection)
	);
	if (content.actions) { children.push(content.actions); }
	return E('div', { 'class': 'tginfo-general' }, children);
}

function paintSignal(E, container, percent) {
	if (!container) { return; }
	if (percent == null) {
		container.textContent = '—';
		return;
	}
	var svg = container.querySelector('svg.tg-sig');
	if (!svg) {
		container.textContent = '';
		container.appendChild(signalSvg(percent));
		container.appendChild(E('br'));
		container.appendChild(E('medium', {}, percent + '%'));
	} else {
		signalSet(svg, percent);
		var label = container.querySelector('medium');
		if (label) { label.textContent = percent + '%'; }
	}
}

// Generated by tools/gen-icons.py from operator-brands.list.
var simBrands = {"names":{"verizon":"verizon","verizonwireless":"verizon","vzw":"verizon","verizonusa":"verizon","usverizon":"verizon","att":"att","attus":"att","attwireless":"att","attmobility":"att","attusa":"att","usaatt":"att","cingular":"att","attmx":"att","attmexico":"att","attiusacell":"att","tmobile":"tmobile","tmobileus":"tmobile","tmobileusa":"tmobile","tmobileusainc":"tmobile","usatmobile":"tmobile","tmous":"tmobile","telekomde":"tmobile","telekomdeutschland":"tmobile","tmobiled":"tmobile","tmobilede":"tmobile","tmobilepl":"tmobile","tmobilepolska":"tmobile","magentad":"tmobile","boostmobile":"boost","boost":"boost","boostinfinite":"boost","dishwireless":"boost","boostmobileau":"boost","uscellular":"uscellular","uscc":"uscellular","unitedstatescellular":"uscellular","metrobytmobile":"metro","metropcs":"metro","metro":"metro","tmobilemetro":"metro","visible":"visible","visiblebyverizon":"visible","tracfone":"tracfone","tracfonewireless":"tracfone","straighttalk":"straighttalk","straighttalkwireless":"straighttalk","totalwireless":"totalwireless","totalbyverizon":"totalwireless","cricketwireless":"cricket","cricket":"cricket","mintmobile":"mint","mint":"mint","mintsim":"mint","usmobile":"usmobile","usmobilewarp":"usmobile","usmobilelightspeed":"usmobile","usmobiledarkstar":"usmobile","googlefi":"googlefi","googlefiwireless":"googlefi","projectfi":"googlefi","tello":"tello","tellomobile":"tello","consumercellular":"consumer","xfinitymobile":"xfinity","xfinity":"xfinity","comcastmobile":"xfinity","spectrummobile":"spectrum","spectrum":"spectrum","ultramobile":"ultra","ultra":"ultra","simplemobile":"simple","rogers":"rogers","rogerswireless":"rogers","carogers":"rogers","fido":"fido","fidosolutions":"fido","chatr":"chatr","chatrmobile":"chatr","bell":"bell","bellmobility":"bell","bellcanada":"bell","virginplus":"virginplus","virginmobilecanada":"virginplus","virginmobileca":"virginplus","luckymobile":"lucky","telus":"telus","telusmobility":"telus","koodo":"koodo","koodomobile":"koodo","publicmobile":"publicmobile","freedommobile":"freedom","freedom":"freedom","windmobile":"freedom","videotron":"videotron","videotronmobile":"videotron","fizz":"fizz","fizzmobile":"fizz","sasktel":"sasktel","sasktelmobility":"sasktel","eastlink":"eastlink","eastlinkwireless":"eastlink","telstra":"telstra","telstramobile":"telstra","telstraau":"telstra","telstrawholesale":"telstra","telstraaustralia":"telstra","optus":"optus","yesoptus":"optus","optusau":"optus","optusaustralia":"optus","singteloptus":"optus","vodafone":"vodafone","vodafoneau":"vodafone","vodafoneaustralia":"vodafone","vodaau":"vodafone","vodafoneuk":"vodafone","vodafonees":"vodafone","vodafonede":"vodafone","vodafoned":"vodafone","vodafonetr":"vodafone","trvodafone":"vodafone","vodafoneeg":"vodafone","vodafoneegypt":"vodafone","amaysim":"amaysim","amaysimau":"amaysim","amaysimaustralia":"amaysim","aldimobile":"aldi","aldimobileau":"aldi","belong":"belong","belongmobile":"belong","tpg":"tpg","tpgmobile":"tpg","felixmobile":"felix","felix":"felix","everydaymobile":"everyday","woolworthsmobile":"everyday","everydaymobilefromwoolworths":"everyday","iinet":"iinet","iinetmobile":"iinet","jio":"jio","reliancejio":"jio","jioindia":"jio","jiotrue":"jio","jio4gvo":"jio","indjio":"jio","airtel":"airtel","bhartiairtel":"airtel","airtelindia":"airtel","indairtel":"airtel","airtelin":"airtel","airtel5gplus":"airtel","airtelng":"airtel","airtelke":"airtel","airteluganda":"airtel","airteltz":"airtel","airtelnigeria":"airtel","airtelkenya":"airtel","airtelug":"airtel","vi":"vi","vodafoneidea":"vi","idea":"vi","ideacellular":"vi","viindia":"vi","vodafonein":"vi","vodafoneindia":"vi","indvi":"vi","viindiapartner":"vi","viin":"vi","vilteindia":"vi","bsnl":"bsnl","bsnlmobile":"bsnl","bsnlcellone":"bsnl","cellone":"bsnl","indbsnl":"bsnl","bharatsancharnigamlimited":"bsnl","mtnl":"mtnl","mtnldolphin":"mtnl","dolphin":"mtnl","mtn":"mtn","mtnng":"mtn","mtnnigeria":"mtn","mtnghana":"mtn","mtnsa":"mtn","mtnuganda":"mtn","mtnza":"mtn","mtngh":"mtn","mtnug":"mtn","glo":"glo","globacom":"glo","glomobile":"glo","glong":"glo","t2nigeria":"t2ng","t2ng":"t2ng","t2mobileng":"t2ng","9mobile":"t2ng","etisalatng":"t2ng","safaricom":"safaricom","safaricomke":"safaricom","safaricomethiopia":"safaricom","safaricomet":"safaricom","telkomkenya":"telkomke","telkomke":"telkomke","orangekenya":"telkomke","vodacom":"vodacom","vodacomsa":"vodacom","vodacomza":"vodacom","vodacomtanzania":"vodacom","vodacomtz":"vodacom","telkom":"telkomza","telkomsa":"telkomza","telkommobile":"telkomza","telkomza":"telkomza","8ta":"telkomza","cellc":"cellc","cellcza":"cellc","rain":"rain","rainza":"rain","telecel":"telecel","telecelghana":"telecel","telecelgh":"telecel","vodafonegh":"telecel","vodafoneghana":"telecel","yas":"yas","yastanzania":"yas","yastz":"yas","tigotanzania":"yas","tigotz":"yas","tigomic":"yas","halotel":"halotel","haloteltz":"halotel","halotelviettel":"halotel","we":"we","weeg":"we","telecomegypt":"we","egwe":"we","eegypt":"eand","etisalategypt":"eand","etisalatmisr":"eand","etisalateg":"eand","eandegypt":"eand","orange":"orange","orangef":"orange","orangefr":"orange","orangefrance":"orange","orangepl":"orange","orangepolska":"orange","orangeespagne":"orange","orangees":"orange","orangespain":"orange","orangeeg":"orange","orangeegypt":"orange","orangema":"orange","orangemaroc":"orange","orangeuk":"orange","maroctelecom":"maroc","iam":"maroc","itissalatalmaghrib":"maroc","inwi":"inwi","wana":"inwi","inwima":"inwi","mobilis":"mobilis","atmmobilis":"mobilis","dzmobilis":"mobilis","djezzy":"djezzy","dzdjezzy":"djezzy","ooredoo":"ooredoo","ooredoodz":"ooredoo","nedjma":"ooredoo","ethiotelecom":"ethio","ethiomobile":"ethio","etethmtn":"ethio","ethiotel":"ethio","play":"play","playpl":"play","p4pl":"play","plus":"plus","pluspl":"plus","plplus":"plus","polkomtel":"plus","plusgsm":"plus","ee":"ee","eeuk":"ee","everythingeverywhere":"ee","eeeverythingeverywhere":"ee","threeuk":"three","3uk":"three","uk3":"three","threecouk":"three","hutchison3guk":"three","sfr":"sfr","fsfr":"sfr","sfrfr":"sfr","sfrfrance":"sfr","free":"freefr","freemobile":"freefr","freefr":"freefr","freefrance":"freefr","bouygues":"bouygues","bouyguestelecom":"bouygues","fbouyguestelecom":"bouygues","bouyguestelecomfr":"bouygues","movistar":"movistar","movistares":"movistar","movistarmx":"movistar","movistarspain":"movistar","movistarmexico":"movistar","telefonicamovistar":"movistar","yoigo":"yoigo","yoigoes":"yoigo","xfera":"yoigo","turkcell":"turkcell","trturkcell":"turkcell","turktelekom":"turktelekom","trturktelekom":"turktelekom","avea":"turktelekom","travea":"turktelekom","smart":"smartph","smartph":"smartph","smartcommunications":"smartph","phsmart":"smartph","globe":"globe","globetelecom":"globe","globeph":"globe","phglobe":"globe","dito":"dito","ditoph":"dito","ditotelecommunity":"dito","jazz":"jazz","mobilink":"jazz","pkjazz":"jazz","jazzpk":"jazz","zong":"zong","zongpk":"zong","cmpak":"zong","ufone":"ufone","ufonepk":"ufone","pkufone":"ufone","telenor":"telenor","telenorpk":"telenor","telenorpakistan":"telenor","claro":"claro","clarobr":"claro","clarobrasil":"claro","vivo":"vivo","vivobr":"vivo","vivobrasil":"vivo","tim":"tim","timbr":"tim","timbrasil":"tim","telcel":"telcel","telcelmx":"telcel","mxtelcel":"telcel","radiomovildipsa":"telcel"},"codes":{"311480":"verizon","310012":"verizon","310004":"verizon","310410":"att","310380":"att","334050":"att","33450":"att","310260":"tmobile","310240":"tmobile","310160":"tmobile","310200":"tmobile","310210":"tmobile","310220":"tmobile","310230":"tmobile","310250":"tmobile","310270":"tmobile","310310":"tmobile","310490":"tmobile","310660":"tmobile","310800":"tmobile","26201":"tmobile","26206":"tmobile","26213":"tmobile","26002":"tmobile","313340":"boost","313350":"boost","311580":"uscellular","311220":"uscellular","302720":"rogers","302370":"fido","302610":"bell","302220":"telus","302490":"freedom","302500":"videotron","302780":"sasktel","302270":"eastlink","50501":"telstra","50502":"optus","50503":"vodafone","23415":"vodafone","26202":"vodafone","26204":"vodafone","21401":"vodafone","28602":"vodafone","60202":"vodafone","405840":"jio","405854":"jio","405855":"jio","405856":"jio","405857":"jio","405858":"jio","405859":"jio","405860":"jio","405861":"jio","405862":"jio","405863":"jio","405864":"jio","405865":"jio","405866":"jio","405867":"jio","405868":"jio","405869":"jio","405870":"jio","405871":"jio","405872":"jio","405873":"jio","405874":"jio","40402":"airtel","40403":"airtel","40406":"airtel","40410":"airtel","40416":"airtel","40428":"airtel","40431":"airtel","40437":"airtel","40440":"airtel","40441":"airtel","40442":"airtel","40445":"airtel","40449":"airtel","40470":"airtel","40490":"airtel","40492":"airtel","40493":"airtel","40494":"airtel","40495":"airtel","40496":"airtel","40497":"airtel","40498":"airtel","40551":"airtel","40552":"airtel","40553":"airtel","40554":"airtel","40555":"airtel","40556":"airtel","62120":"airtel","63903":"airtel","63905":"airtel","64101":"airtel","64122":"airtel","64005":"airtel","40401":"vi","40404":"vi","40405":"vi","40407":"vi","40411":"vi","40412":"vi","40413":"vi","40414":"vi","40415":"vi","40419":"vi","40420":"vi","40422":"vi","40424":"vi","40427":"vi","40430":"vi","40443":"vi","40444":"vi","40446":"vi","40456":"vi","40460":"vi","40478":"vi","40482":"vi","40484":"vi","40486":"vi","40487":"vi","40488":"vi","40489":"vi","40566":"vi","40567":"vi","40570":"vi","405750":"vi","405751":"vi","405752":"vi","405753":"vi","405754":"vi","405755":"vi","405756":"vi","405799":"vi","405845":"vi","405846":"vi","405847":"vi","405848":"vi","405849":"vi","405850":"vi","405851":"vi","405852":"vi","405853":"vi","405908":"vi","405909":"vi","405910":"vi","405911":"vi","40434":"bsnl","40438":"bsnl","40451":"bsnl","40453":"bsnl","40454":"bsnl","40455":"bsnl","40457":"bsnl","40458":"bsnl","40459":"bsnl","40462":"bsnl","40464":"bsnl","40466":"bsnl","40471":"bsnl","40472":"bsnl","40473":"bsnl","40474":"bsnl","40475":"bsnl","40476":"bsnl","40477":"bsnl","40479":"bsnl","40480":"bsnl","40481":"bsnl","40468":"mtnl","40469":"mtnl","62130":"mtn","62001":"mtn","64110":"mtn","65510":"mtn","65512":"mtn","62150":"glo","62160":"t2ng","63902":"safaricom","63901":"safaricom","63602":"safaricom","63907":"telkomke","65501":"vodacom","64004":"vodacom","65502":"telkomza","65505":"telkomza","65507":"cellc","65519":"rain","65538":"rain","65573":"rain","65574":"rain","62002":"telecel","64002":"yas","64009":"halotel","60204":"we","60203":"eand","60201":"orange","60400":"orange","26003":"orange","20801":"orange","20802":"orange","21403":"orange","21409":"orange","60401":"maroc","60402":"inwi","60405":"inwi","60301":"mobilis","60302":"djezzy","60303":"ooredoo","63601":"ethio","26006":"play","26001":"plus","23430":"ee","23431":"ee","23432":"ee","23433":"ee","23420":"three","20810":"sfr","20811":"sfr","20813":"sfr","20815":"freefr","20816":"freefr","20820":"bouygues","20821":"bouygues","21407":"movistar","334030":"movistar","33403":"movistar","33430":"movistar","21404":"yoigo","28601":"turkcell","28603":"turktelekom","28604":"turktelekom","51503":"smartph","51501":"globe","51502":"globe","51566":"dito","41001":"jazz","41007":"jazz","41004":"zong","41003":"ufone","41006":"telenor","72405":"claro","72438":"claro","72406":"vivo","72410":"vivo","72411":"vivo","72423":"vivo","72402":"tim","72403":"tim","72404":"tim","334020":"telcel","33402":"telcel","33420":"telcel"},"regional":{"250tmobile":"tbank","404vodafone":"vi","405vodafone":"vi","302virginmobile":"virginplus","621t2":"t2ng","621etisalat":"t2ng","639telkom":"telkomke","620vodafone":"telecel","640tigo":"yas","602etisalat":"eand","602e":"eand","2343":"three","234three":"three","262o2":"o2-de","234o2":"o2-de","234o2uk":"o2-de","262telekom":"tmobile"}};

function simBrand(label, plmn) {
	var key = label.replace(/é/g, 'e').replace(/ü/g, 'u').replace(/[^a-z0-9]/g, '').replace(/(?:lte|[345]g)$/, '');
	var code = String(plmn || '').replace(/[ -]/g, '');
	var region = simBrands.regional[code.slice(0, 3) + key];
	if (typeof region === 'string') return region;
	if (typeof simBrands.names[key] === 'string') return simBrands.names[key];
	// Shared PLMNs cannot identify an unknown MVNO.
	if (/^[0-9]{5,6}$/.test(key)) return simBrands.codes[key];
	if (/^[-—\s]*$/.test(label) || key === 'unknown') return simBrands.codes[code];
	return null;
}

function operatorIcon(name, plmn) {
	var n = String(name || '').toLowerCase();
	var compact = n.replace(/[\s_-]+/g, '');
	var brand = simBrand(n, plmn);
	if (typeof brand === 'string') return 'op-' + brand;
	var kzCode = /^4010?(01|02|07|77)$/.exec(compact) || /^4010?(01|02|07|77)$/.exec(plmn);
	var kzName = compact.replace(/\./g, '').replace(/^(?:kz|kazakhstan|казахстан)|(?:kz|kazakhstan|казахстан)$/g, '');
	if (/^(?:activ|актив)(?:4g|5g)?$/.test(kzName)) { return 'op-activ'; }
	if (/^(?:izi|изи)(?:4g|5g)?$/.test(kzName)) { return 'op-izi'; }
	if (/^(?:kcell|кселл|кейселл)(?:4g|5g)?$/.test(kzName)) { return 'op-kcell'; }
	if (/^(?:altel|алтел)(?:4g|5g)?$/.test(kzName)) { return 'op-altel'; }
	if (/^(?:kartel|картел)$/.test(kzName)) { return 'op-beeline'; }
	if (/^(?:tele2|теле2)(?:4g|5g)?$/.test(kzName)) { return 'op-t2'; }
	if (kzCode && (!compact || /^4010?(01|02|07|77)$/.test(compact))) {
		return { '01': 'op-beeline', '02': 'op-kcell', '07': 'op-altel', '77': 'op-t2' }[kzCode[1]];
	}
	if (compact.indexOf('chinabroadnet') >= 0 || compact.indexOf('chinabroadcastingnetwork') >= 0 || compact.indexOf('chinabroadcastnetwork') >= 0 || compact == 'cbn' || compact == 'chncbn' || compact == 'cbn5g' || /中国广电|中國廣電/.test(n)) { return 'op-china-broadnet'; }
	if (compact.indexOf('chinatelecom') >= 0 || compact == 'chnct' || compact == 'ctcc' || /中国电信|中國電信/.test(n)) { return 'op-china-telecom'; }
	if (compact.indexOf('chinaunicom') >= 0 || compact == 'chnunicom' || compact == 'cucc' || /中国联通|中國聯通/.test(n)) { return 'op-china-unicom'; }
	if (compact.indexOf('chinamobile') >= 0 || compact == 'cmcc' || compact == 'chncmcc' || /中国移动|中國移動/.test(n)) { return 'op-china-mobile'; }
	if (/telkomsel|simpati|kartu\s*(?:as|halo)/.test(n) || /^(?:idn)?tsel(?:4g|5g)?$/.test(compact)) { return 'op-telkomsel'; }
	if (/indosat|im3/.test(n) || /^(?:mentari|matrix)$/.test(compact)) { return 'op-im3'; }
	if (/^(?:3|tri|three|3id|idn3|idntri|3indonesia|triindonesia|hutchison3indonesia)$/.test(compact)) { return 'op-tri'; }
	if (/^(?:xl|xlaxiata|xlsmart|xlprioritas|idnxl)(?:4g|5g)?$/.test(compact) || n.indexOf('excelcom') >= 0) { return 'op-xl'; }
	if (/^(?:axis|idnaxis)(?:4g|5g)?$/.test(compact)) { return 'op-axis'; }
	if (compact.indexOf('smartfren') >= 0) { return 'op-smartfren'; }
	if (/sktelecom|sk텔레콤|에스케이텔레콤/.test(compact) || /^(?:skt|kskt|kor05)(?:4g|5g)?$/.test(compact)) { return 'op-sk-telecom'; }
	if (/lguplus|lgu\+|lg유플러스|엘지유플러스/.test(compact) || /^(?:lgu|lgt|u\+)(?:4g|5g)?$/.test(compact)) { return 'op-lg-uplus'; }
	if (compact.indexOf('viettel') >= 0) { return 'op-viettel'; }
	if (compact.indexOf('vinaphone') >= 0 || compact == 'vnp' || compact == 'vnvinaphone') { return 'op-vinaphone'; }
	if (compact.indexOf('mobifone') >= 0 || compact == 'vms' || compact == 'vnmobi') { return 'op-mobifone'; }
	if (/(^|[^0-9a-zа-яё])(tinkoff|t-bank|т-мобайл|т-банк|тинькофф)/.test(n)) { return 'op-tbank'; }
	if (n.indexOf('ekomobile') >= 0 || n.indexOf('eko mobile') >= 0 || n.indexOf('экомобайл') >= 0 || n.indexOf('эко мобайл') >= 0) { return 'op-ekomobile'; }
	if (n.indexOf('dobrosim') >= 0 || n.indexOf('dobro sim') >= 0 || n.indexOf('dobrosvyaz') >= 0 || n.indexOf('добросим') >= 0 || n.indexOf('добросвязь') >= 0) { return 'op-dobrosim'; }
	if (n.indexOf('beeline') >= 0 || n.indexOf('билайн') >= 0 || n.indexOf('vimpel') >= 0) { return 'op-beeline'; }
	if (n.indexOf('mts') >= 0 || n.indexOf('мтс') >= 0) { return 'op-mts'; }
	if (n.indexOf('megafon') >= 0 || n.indexOf('мегафон') >= 0) { return 'op-megafon'; }
	if (n.indexOf('tele2') >= 0 || n.indexOf('теле2') >= 0 || n.trim() == 't2' || n.indexOf('t2 ') == 0 || n.indexOf(' t2') >= 0) { return 'op-t2'; }
	if (n.indexOf('just esim') >= 0 || n.indexOf('justesim') >= 0 || n.indexOf('just-esim') >= 0) { return 'op-justesim'; }
	if (n.indexOf('yota') >= 0) { return 'op-yota'; }
	if (n.indexOf('gigsky') >= 0) { return 'op-gigsky'; }
	if (n.indexOf('eskimo') >= 0) { return 'op-eskimo'; }
	if (n.indexOf('motiv') >= 0 || n.indexOf('мотив') >= 0 || n.indexOf('ekaterinburg') >= 0 || n.indexOf('екатеринбург') >= 0) { return 'op-motiv'; }
	if (n.indexOf('sbermobile') >= 0 || n.indexOf('sber mobile') >= 0 || n.indexOf('sber') >= 0 || n.indexOf('сбер') >= 0) { return 'op-sbermobile'; }
	if (n.indexOf('tattelecom') >= 0 || n.indexOf('таттелеком') >= 0 || n.indexOf('letai') >= 0 || n.indexOf('летай') >= 0) { return 'op-tattelecom'; }
	if (n.indexOf('vainah') >= 0 || n.indexOf('vainakh') >= 0 || n.indexOf('вайнах') >= 0) { return 'op-vainah'; }
	if (n.indexOf('rostelecom') >= 0 || n.indexOf('ростелеком') >= 0 ||
	    n.indexOf('rt-mobile') >= 0 || n.indexOf('rtmobile') >= 0 || n.indexOf('рт-мобайл') >= 0 ||
	    n.trim() == 'rtk' || n.trim() == 'ртк' || n.indexOf('rtk ') == 0 || n.indexOf(' rtk') >= 0) { return 'op-rostelecom'; }
	if (compact == 'kt' || compact == 'korkt' || /케이티|한국통신/.test(n) || n.indexOf('olleh') >= 0 || n.indexOf('kt ') == 0 || n.indexOf(' kt') >= 0 || n.indexOf('ktf') >= 0 || n.indexOf('korea telecom') >= 0) { return 'op-kt'; }
	if (n.indexOf('o2 - de') >= 0) {
		return 'op-o2-de';
	}
	return null;
}

function formatPhone(raw, sim) {
	var s = String(raw || '').trim();
	if (!/^\+?[\d\s()-]+$/.test(s)) { return s; }
	var d = s.replace(/\D/g, '');
	if (d.length !== 11) { return s; }
	// A leading 8 may be a trunk prefix or part of a country code.
	// Only the SIM's home network can disambiguate a national MSISDN in roaming.
	if (d[0] === '8' && s[0] !== '+' && sim) {
		var mcc = String(sim.home_mcc || '');
		if (!/^\d{3}$/.test(mcc)) { mcc = String(sim.imsi || '').slice(0, 3); }
		if (mcc === '250' || mcc === '401') { d = '7' + d.slice(1); }
	}
	if (d[0] !== '7') { return s; }
	return '+7 (' + d.slice(1, 4) + ') ' + d.slice(4, 7) + '-' + d.slice(7, 9) + '-' + d.slice(9, 11);
}

function formatDuration(sec) {
    if (sec === '-' || sec === '') { return '-'; }
    sec = parseInt(sec, 10);
    if (isNaN(sec)) { return '-'; }
    var d = Math.floor(sec / 86400),
        h = Math.floor(sec / 3600) % 24,
        m = Math.floor(sec / 60) % 60,
        s = sec % 60;
    var pad = function(n) { return (n < 10 ? '0' : '') + n; };
    var out = (h > 0 || d > 0) ? (h + ':' + pad(m) + ':' + pad(s)) : (m + ':' + pad(s));
    if (d > 0) { out = d + 'd ' + out; }
    return out;
}

function paintBattery(box, json, _) {
	if (!box) { return; }
	var b = parseInt(json.battery, 10);
	if (isNaN(b) || b < 0 || b > 100) { box.style.display = 'none'; return; }
	var chg = json.battery_charging === '1';
	var key = b + ':' + (chg ? 1 : 0);
	var tip = chg ? _('Modem battery, charging') : _('Modem battery');
	if (json.backend === 'android') {
		var extra = [];
		var mv = parseInt(json.battery_voltage, 10);
		if (mv > 0) { extra.push(_('Voltage') + ': ' + (mv / 1000).toFixed(2) + ' V'); }
		var health = ({ '2': _('good'), '3': _('overheated'), '4': _('dead'), '5': _('over-voltage'), '6': _('failure'), '7': _('too cold') })[String(json.battery_health)];
		if (health) { extra.push(_('Health') + ': ' + health); }
		var thermal = parseInt(json.thermal_status, 10);
		if (thermal > 0) { extra.push(_('Thermal throttling') + ': ' + thermal + '/6'); }
		if (extra.length) { tip += ' · ' + extra.join(' · '); }
	}
	box.title = tip;
	box.style.display = '';
	if (box.getAttribute('data-k') === key) { return; }
	box.setAttribute('data-k', key);
	var w = Math.max(1, Math.round(15 * b / 100));
	var col = chg ? '#2fb344' : (b <= 15 ? '#d9534f' : 'currentColor');
	var svg = '<svg class="tg-batt-ico" viewBox="0 0 24 14" width="24" height="14" fill="none">'
		+ '<rect x="1" y="1" width="19" height="12" rx="2.5" stroke="currentColor" stroke-width="1.6"></rect>'
		+ '<rect x="21.2" y="4.5" width="1.8" height="5" rx=".8" fill="currentColor"></rect>'
		+ '<rect x="3" y="3" width="' + w + '" height="8" rx="1.2" fill="' + col + '"></rect>'
		+ (chg ? '<path d="M11.6 2.2 8 7.6h2.9L9.9 11.8l3.9-5.6h-2.9z" fill="#fff" stroke="#1d7a2f" stroke-width=".5" stroke-linejoin="round"></path>' : '')
		+ '</svg>';
	box.innerHTML = '<span class="tg-batt-wrap">' + svg + '</span><span id="batt">' + b + '%</span>';
}

var TEMP_SENSOR_ICONS = {
	modem: '<rect x="4" y="9" width="16" height="11" rx="2"/><path d="M8 9V4M8 13h8M8 16.5h5"/>',
	pa: '<path d="M12 11v10M8.5 21h7"/><circle cx="12" cy="9" r="1.6"/><path d="M8.6 5.6a4.8 4.8 0 0 0 0 6.8M15.4 5.6a4.8 4.8 0 0 1 0 6.8M5.8 2.8a8.8 8.8 0 0 0 0 12.4M18.2 2.8a8.8 8.8 0 0 1 0 12.4"/>',
	cpu: '<rect x="6" y="6" width="12" height="12" rx="1.5"/><rect x="9.5" y="9.5" width="5" height="5" rx=".6"/><path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
	board: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 8h4v4M17 8v4h-4M7 16h10"/><circle cx="7" cy="8" r=".8"/><circle cx="17" cy="8" r=".8"/><circle cx="7" cy="16" r=".8"/>',
	pmic: '<path d="M13 2 5 13.5h6L10 22l8-11.5h-6z"/>',
	rf: '<path d="M2 12h4l3-7 6 14 3-7h4"/>',
	crystal: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
	gnss: '<path d="M13 7 9 3 5 7l4 4"/><path d="m17 11 4 4-4 4-4-4"/><path d="m8 12 4 4 6-6-4-4Z"/><path d="m16 8 3-3"/><path d="M9 21a6 6 0 0 0-6-6"/>'
};

var FG360_TEMP_SENSORS = [
	[ 'md_3g', '3G', TEMP_SENSOR_ICONS.modem ],
	[ 'md_4g', 'LTE', TEMP_SENSOR_ICONS.modem ],
	[ 'md_5g', '5G', TEMP_SENSOR_ICONS.modem ],
	[ 'md_rf', 'RF', TEMP_SENSOR_ICONS.rf ],
	[ 'ltepa_ntc', 'LTE PA', TEMP_SENSOR_ICONS.pa ],
	[ 'nrpa_ntc', 'NR PA', TEMP_SENSOR_ICONS.pa ],
	[ 'rf_ntc', 'RF NTC', TEMP_SENSOR_ICONS.rf ],
	[ 'soc_max', 'SoC', TEMP_SENSOR_ICONS.cpu ],
	[ 'dramc', 'DRAM', TEMP_SENSOR_ICONS.board ],
	[ 'soc_dram_ntc', 'DRAM NTC', TEMP_SENSOR_ICONS.board ],
	[ 'pmic', 'PMIC', TEMP_SENSOR_ICONS.pmic ],
	[ 'pmic_vcore', 'PMIC VCORE', TEMP_SENSOR_ICONS.pmic ],
	[ 'pmic_vproc', 'PMIC VPROC', TEMP_SENSOR_ICONS.pmic ],
	[ 'pmic_vgpu', 'PMIC VGPU', TEMP_SENSOR_ICONS.pmic ],
	[ 'crystal', 'XO', TEMP_SENSOR_ICONS.crystal ],
	[ 'conn_gps', 'GNSS', TEMP_SENSOR_ICONS.gnss ]
];

function tempSensors(_) {
	return [
		[ 'modem', _('Modem'), TEMP_SENSOR_ICONS.modem ],
		[ 'pa', _('Radio amplifier'), TEMP_SENSOR_ICONS.pa ],
		[ 'gpu', 'GPU', '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="12" cy="12" r="4"/>' ],
		[ 'cpu', _('Processor'), TEMP_SENSOR_ICONS.cpu ],
		[ 'cpu0_1', 'CPU 0–1', TEMP_SENSOR_ICONS.cpu ],
		[ 'cpu2_3', 'CPU 2–3', TEMP_SENSOR_ICONS.cpu ],
		[ 'camera', 'CAM', '<path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4"/>' ],
		[ 'wifi', _('Wi-Fi'), '<path d="M2.5 9a14 14 0 0 1 19 0M5.8 12.4a9.2 9.2 0 0 1 12.4 0M9.1 15.8a4.4 4.4 0 0 1 5.8 0"/><circle cx="12" cy="19" r="1.2"/>' ],
		[ 'pmic', _('Power controller'), TEMP_SENSOR_ICONS.pmic ],
		[ 'skin', _('Surface temperature'), '<rect x="5" y="2" width="14" height="20" rx="3"/><path d="M10 18h4"/>' ],
		[ 'bat', _('Battery'), '<rect x="7" y="4" width="10" height="17" rx="2"/><path d="M10 2h4M10 9h4M10 13h4M10 17h4"/>' ],
		[ 'charger', _('Charger'), '<path d="M9 2v5M15 2v5M6.5 7h11v4a5.5 5.5 0 0 1-11 0zM12 16.5V22"/>' ],
		[ 'board', _('Board'), TEMP_SENSOR_ICONS.board ]
	];
}

function paintTemperatures(E, _, box, main, raw, fg360) {
	if (!box) { return; }
	if (main && !fg360 && main._closeSensors) { main._closeSensors(); }
	raw = String(raw || '').trim();
	var v = {};
	raw.split(/\s+/).forEach(function(p) { var kv = p.split('='); if (kv.length === 2) { v[kv[0]] = kv[1]; } });
	var sensors = (fg360 ? FG360_TEMP_SENSORS : tempSensors(_)).filter(function(s) { return v[s[0]] != null; });
	if (!fg360) {
		var numbered = Object.keys(v).filter(function(k) { return /^sensor\d{1,2}$/.test(k); });
		numbered.sort(function(a, b) { return Number(a.slice(6)) - Number(b.slice(6)); });
		numbered.slice(0, Math.max(0, 12 - sensors.length)).forEach(function(k) {
			sensors.push([k, _('Modem temperature') + ' #' + k.slice(6), TEMP_SENSOR_ICONS.modem]);
		});
	}
	if (!sensors.length) {
		box.style.display = 'none';
		if (main && main._closeSensors) { main._closeSensors(); }
		if (main) { main.classList.remove('tg-texp'); main.classList.remove('tg-sensors-open'); main.title = _('Modem temperature'); var op = main.querySelector('.tg-tpop'); if (op) { op.remove(); } }
		box.removeAttribute('data-k');
		return;
	}
	box.style.display = fg360 ? 'none' : '';
	if (main) { main.classList.add('tg-texp'); main.removeAttribute('title'); }
	var key = fg360 ? 'fg360:' + sensors.map(function(s) { return s[0] + '=' + v[s[0]]; }).join(' ') : raw;
	if (box.getAttribute('data-k') === key) { return; }
	box.setAttribute('data-k', key);
	box.innerHTML = '';
	var pop = E('div', { 'class': fg360 ? 'tg-tpop tg-tpop-fg360' : 'tg-tpop' });
	sensors.forEach(function(s) {
		var t = parseFloat(v[s[0]]);
		var ico = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + s[2] + '</svg>';
		if (!fg360) {
			var chip = E('span', { 'class': 'tg-tchip', 'title': s[1] + ': ' + v[s[0]] + ' °C' });
			chip.innerHTML = ico;
			chip.appendChild(E('span', { 'class': 'tg-tval' }, Math.round(t) + '°'));
			box.appendChild(chip);
		}
		var row = E('div', { 'class': 'tg-tpop-row' });
		row.innerHTML = ico;
		row.appendChild(E('span', { 'class': 'tg-tpop-name' }, s[1]));
		row.appendChild(E('span', { 'class': 'tg-tval' }, (isNaN(t) ? v[s[0]] : t.toFixed(1)) + ' °C'));
		pop.appendChild(row);
	});
	if (main) {
		var old = main.querySelector('.tg-tpop');
		if (old) { old.remove(); }
		if (pop.childNodes.length) { main.appendChild(pop); }
	}
}

var CONNECTION_ICONS = {
	clock: '<svg width="12" height="12" viewBox="0 0 128 128" aria-hidden="true"><path fill="#B0BEC5" d="M64,0C28.656,0,0,28.656,0,64s28.656,64,64,64s64-28.656,64-64S99.344,0,64,0z M64,120C33.125,120,8,94.875,8,64S33.125,8,64,8s56,25.125,56,56S94.875,120,64,120z"/><path fill="#03A9F4" d="M92.281,80.969L72,60.688V40c0-4.422-3.578-8-8-8s-8,3.578-8,8v27.313l24.969,24.969c3.125,3.133,8.188,3.133,11.313,0C95.414,89.156,95.414,84.092,92.281,80.969z"/></svg>',
	rx: '<svg width="11" height="11" viewBox="0 0 52 52" aria-hidden="true"><path fill="#009955" d="M8.3,14h35.4c1,0,1.7,1.3,0.9,2.2L27.3,37.4c-0.6,0.8-1.9,0.8-2.5,0L7.3,16.2C6.6,15.3,7.2,14,8.3,14z"/></svg>',
	tx: '<svg width="11" height="11" viewBox="0 0 52 52" aria-hidden="true"><path fill="#0099ff" d="M43.7,38H8.3c-1,0-1.7-1.3-0.9-2.2l17.3-21.2c0.6-0.8,1.9-0.8,2.5,0l17.5,21.2C45.4,36.7,44.8,38,43.7,38z"/></svg>'
};

function paintConnection(E, box, seconds, rx, tx, readOnly, _) {
	var parts = box._connectionParts;
	if (!parts || parts.clock.parentNode.parentNode !== box) {
		parts = {};
		var rows = [ 'clock', 'rx', 'tx' ].map(function(key) {
			var group = E('span', { 'class': 'tg-conn-stat tg-conn-' + key });
			group.innerHTML = CONNECTION_ICONS[key];
			parts[key] = E('span', key === 'clock' && !readOnly ? { 'id': 'conndur' } : {});
			group.appendChild(parts[key]);
			return group;
		});
		var label = function(text) { return E('span', { 'class': 'tg-conn-label' }, text); };
		box.replaceChildren(label(_('Connection time')), rows[0], label(_('Traffic')),
			E('span', { 'class': 'tg-conn-flow' }, rows.slice(1)), label(_('Speed')),
			E('span', { 'class': 'tg-conn-speed' }, [
				E('span', {}, '↓ 0'), E('span', {}, '↑ 0'), _('Mbps')
			]));
		box._connectionParts = parts;
	}
	parts.clock.textContent = formatDuration(seconds);
	parts.rx.textContent = rx || '—';
	parts.tx.textContent = tx || '—';
}

function updateIndicator(E, _, id) {
	var time = E('b');
	var bar = E('i');
	var box = E('span', { 'id': id, 'class': 'tg-updbar', 'hidden': true,
		'title': _('Time of the latest modem data; the bar runs until the next update') }, [
		E('span', {}, _('Updated')), time, E('span', { 'class': 'tg-upd-cd' }, bar)
	]);
	return { box: box, time: time, bar: bar };
}

function paintUpdate(indicator, at, seconds) {
	var d = new Date(at);
	var p2 = function(n) { return (n < 10 ? '0' : '') + n; };
	indicator.time.textContent = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
	indicator.box.hidden = false;
	var bar = indicator.bar;
	bar.style.transition = 'none';
	bar.style.width = '100%';
	void bar.offsetWidth;
	bar.style.transition = 'width ' + seconds.toFixed(1) + 's linear';
	bar.style.width = '0%';
}

function mobileLevelClass(lvl) {
	return [ 'tg-mv-bad', 'tg-mv-warn', 'tg-mv-ok', 'tg-mv-good' ][lvl] || '';
}

function mobileSpark(a, x) {
	if (a.length < 2) { return '<svg class="tg-mv-spark" aria-hidden="true"></svg>'; }
	var mn = Math.min.apply(null, a), mx = Math.max.apply(null, a);
	if (mx - mn < 1) { mx = mn + 1; }
	var pts = a.map(function(value, i) {
		return (x ? x[i] : i * 100 / (a.length - 1)).toFixed(1) + ',' + (16 - 14 * (value - mn) / (mx - mn)).toFixed(1);
	}).join(' ');
	return '<svg class="tg-mv-spark" viewBox="0 0 100 18" preserveAspectRatio="none" aria-hidden="true"><polyline points="' + pts + '"/></svg>';
}

function mobileSignalTile(_, key, label, unit, v, rat, history, rsrq, x) {
	var lvl = qualLevel(key, v, rat, rsrq);
	var pct = qualPct(key, v, rat, rsrq);
	var word = (lvl == null) ? '' : qualLabel(lvl, _);
	var cls = (lvl == null) ? '' : mobileLevelClass(lvl);
	return '<div class="tg-mv-tile ' + cls + '">' +
		'<div class="tg-mv-k"><span>' + label + '</span><span class="tg-mv-w">' + word + '</span></div>' +
		'<div class="tg-mv-v">' + (Math.round(v * 10) / 10) + ' <small>' + unit + '</small></div>' +
		'<div class="tg-mv-meter"><i style="width:' + (pct == null ? 0 : pct) + '%"></i></div>' +
		mobileSpark(history, x) + '</div>';
}

function mobileTechnology(mode, count) {
	var m = String(mode || '').trim();
	var k = ratFill(m);
	var big = { sa: '5G', nsa: '5G', lte: '4G', umts: '3G', gsm: '2G' }[k] || '—';
	var sub = '';
	if (k === 'sa') { sub = 'SA'; }
	else if (k === 'nsa') { sub = 'NSA'; }
	else if (k === 'lte') { sub = /lte-a|4g\+/i.test(m) || count > 1 ? 'LTE-A' : 'LTE'; }
	else if (k === 'umts') { sub = (/hspa\+?|hsdpa|hsupa/i.exec(m) || [ 'WCDMA' ])[0].toUpperCase(); }
	else if (k === 'gsm') { sub = /edge/i.test(m) ? 'EDGE' : 'GSM'; }
	if ((k === 'nsa' || k === 'lte' || k === 'sa') && count > 1) { sub += '\n' + count + 'CA'; }
	return { generation: big, detail: sub };
}

return baseclass.extend({
	operatorIcon: operatorIcon,
	formatPhone: formatPhone,
	formatDuration: formatDuration,
	paintBattery: paintBattery,
	withSimStatus: withSimStatus,
	antennaCache: antennaCache,
	readingTime: readingTime,
	paintConnection: paintConnection,
	updateIndicator: updateIndicator,
	paintUpdate: paintUpdate,
	paintTemperatures: paintTemperatures,
	signalSvg: signalSvg,
	signalStep: signalStep,
	signalColor: signalColor,
	signalBars: signalBars,
	signalSet: signalSet,
	QUAL_T: QUAL_T,
	QUAL_COLOR: QUAL_COLOR,
	QUAL_GRAD: QUAL_GRAD,
	ratFill: ratFill,
	qualRat: qualRat,
	qualThresholds: qualThresholds,
	qualLevel: qualLevel,
	qualRssiCap: qualRssiCap,
	qualPct: qualPct,
	fillSegments: fillSegments,
	refreshCellScale: refreshCellScale,
	trialScale: trialScale,
	readingScale: readingScale,
	tileMeter: tileMeter,
	qualLabel: qualLabel,
	mobileTechnology: mobileTechnology,
	mobileLevelClass: mobileLevelClass,
	mobileSignalTile: mobileSignalTile,
	metricBarEl: metricBarEl,
	METRICS: METRICS,
	paintMetric: paintMetric,
	paintMetricCell: paintMetricCell,
	CARRIER_METRICS: CARRIER_METRICS,
	freshNeighbors: freshNeighbors,
	carrierFromNeighbor: carrierFromNeighbor,
	carrierMetricSource: carrierMetricSource,
	paintCarrierMetric: paintCarrierMetric,
	carrierLine: carrierLine,
	radioBlock: radioBlock,
	paintRank: paintRank,
	summaryBrand: summaryBrand,
	paintSummaryDetails: paintSummaryDetails,
	summaryAddresses: summaryAddresses,
	simpleStatus: simpleStatus,
	simpleLine: simpleLine,
	simProblem: simProblem,
	hasSessionAddress: hasSessionAddress,
	tetherText: tetherText,
	noAtStatusText: noAtStatusText,
	summary: summary,
	paintSignal: paintSignal
});
