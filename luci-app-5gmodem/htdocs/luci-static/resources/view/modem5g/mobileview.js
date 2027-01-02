'use strict';
'require baseclass';
'require uci';
'require view.modem5g.mutil as mutil';
'require view.modem5g.networkcard as networkcard';
'require view.modem5g.dashboard as dashboard';

var LS_TAB = '5gm-mvtab';
var TAB_KEYS = [ 'sig', 'freq', 'cell', 'more' ];
var BLK_TAB = { reboot: 'freq', freq: 'freq', cell: 'cell', ttl: 'more', hist: 'more' };
var SPARK_N = 60;

var st = null;

function tabTitles() {
	return { sig: _('Signal'), freq: _('Bands'), cell: _('Cell'), more: _('More') };
}

// the "New mobile view" switch was removed with the 2026-11 redesign: the mobile layout is always on
function enabled() {
	return true;
}

function val(v) {
	var s = String(v == null ? '' : v).trim();
	if (s === '' || s === '-') { return null; }
	var n = parseFloat(s);
	return isNaN(n) ? null : n;
}

function readTab() {
	var t = null;
	try { t = window.localStorage.getItem(LS_TAB); } catch (e) {}
	return TAB_KEYS.indexOf(t) >= 0 ? t : 'sig';
}

function setTab(t) {
	if (!st) { return; }
	st.tab = t;
	document.body.setAttribute('data-mvtab', t);
	TAB_KEYS.forEach(function(k) {
		var b = st.tabBtn[k];
		if (!b) { return; }
		b.classList.toggle('on', k === t);
		b.setAttribute('aria-selected', k === t ? 'true' : 'false');
	});
	try { window.localStorage.setItem(LS_TAB, t); } catch (e) {}
}

function tagChildren() {
	var h = st.host;
	// In the unified grid native sections temporarily leave the host.
	// Their absence must not reset the last selected Classic phone tab.
	if (h.classList.contains('tg-db-modular')) { return; }
	Array.prototype.forEach.call(h.children, function(n) {
		if (n === st.tabs) { return; }
		var t = 'top';
		var blk = n.getAttribute('data-blk');
		if (blk && BLK_TAB[blk]) { t = BLK_TAB[blk]; }
		else if (n === st.sig || n.classList.contains('tg-board') || n.classList.contains('tg-db-head')) { t = 'sig'; }
		if (n.getAttribute('data-mv') !== t) { n.setAttribute('data-mv', t); }
	});
	TAB_KEYS.forEach(function(k) {
		var has = Array.prototype.some.call(h.children, function(n) {
			return n.getAttribute('data-mv') === k && !n.classList.contains('tg-arr-off')
				&& !n.classList.contains('tg-arr-strip') && n.style.display !== 'none';
		});
		if (st.tabBtn[k]) { st.tabBtn[k].hidden = !has; }
	});
	if (st.tabBtn[st.tab] && st.tabBtn[st.tab].hidden) { setTab('sig'); }
}

function tile(key, label, unit, v, rat, slot, redraw) {
	var id = slot + ':' + key, traces = st.traces && st.traces[slot];
	var trace = traces && traces[key];
	var history = trace ? trace.values : (st.hist[id] || (st.hist[id] = []));
	if (!trace && !redraw) {
		history.push(v);
		if (history.length > SPARK_N) { history.shift(); }
	}
	return networkcard.mobileSignalTile(_, key, label, unit, v, rat, history, undefined, trace && trace.x);
}

function freqPart(s) {
	var m = /\(([^)]*)\)/.exec(mutil.caSplitBand(s).band || '');
	return m ? m[1] : '';
}

function bandPart(s) {
	var b = mutil.caSplitBand(s).band || '';
	return String(b).replace(/\s*\(.*$/, '').trim();
}

function carriers(j) {
	var out = [];
	var p = String(j.pband || '').trim();
	if (p && p !== '-') { out.push({ t: 'PCC', b: p, r: j.rsrp, q: j.rsrq, s: j.sinr, bw: j.bandwidth }); }
	for (var i = 1; i <= 4; i++) {
		var s = String(j['s' + i + 'band'] || '').trim();
		if (!s || s === '-') { continue; }
		var stt = String(j['s' + i + 'state'] || '');
		if (/deactiv|inactiv/i.test(stt)) { continue; }
		out.push({ t: /^n\d/.test(bandPart(s)) ? 'NR' : 'SCC' + i, slot: i, b: s, r: j['s' + i + 'rsrp'], q: j['s' + i + 'rsrq'], s: j['s' + i + 'sinr'] });
	}
	return out;
}

function esc(s) {
	return String(s == null ? '' : s).replace(/[&<>"]/g, function(c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
}

function ccHead(c) {
	var sp = mutil.caSplitBand(c.b);
	var bw = sp.bw || c.bw || '';
	var f = freqPart(c.b);
	var tail = [ f, bw ].filter(function(x) { return !!x; }).join(' · ');
	var nr = /^n/.test(bandPart(c.b));
	return '<div class="tg-mv-cch"><span class="tg-mv-t">' + esc(c.t) + '</span>' +
		'<span class="tg-mv-bp' + (nr ? ' tg-mv-bp-nr' : '') + '">' + esc(bandPart(c.b)) + '</span>' +
		(tail ? '<span class="tg-mv-cct">' + esc(tail) + '</span>' : '') + '</div>';
}

function lvlSpan(key, v, rat) {
	var n = val(v);
	if (n == null) { return '<span class="tg-mv-r">—</span>'; }
	var lvl = mutil.qualLevel(key, n, rat);
	var cl = lvl == null ? '' : networkcard.mobileLevelClass(Math.min(3, Math.max(0, lvl)));
	return '<span class="tg-mv-r ' + cl + '">' + (Math.round(n * 10) / 10) + '</span>';
}

function techBadge(j, cs) {
	var tech = networkcard.mobileTechnology(j.mode, cs.length);
	st.badge.firstChild.textContent = tech.generation;
	st.badge.lastChild.textContent = tech.detail;
	st.badge.hidden = false;
}

// Every poll tick re-renders; skip the DOM write when the markup is unchanged.
function setHtml(el, h) {
	if (el._mvHtml === h) { return; }
	el._mvHtml = h;
	el.innerHTML = h;
}

function render(j, redraw) {
	var rat = mutil.qualRat(j.mode);
	mutil.qualRssiCap(j.rsrq);
	var cs = carriers(j);
	techBadge(j, cs);
	var defs = (rat === 'umts')
		? [ [ 'rscp', 'RSCP', 'dBm', j.rscp ], [ 'ecio', 'Ec/Io', 'dB', j.ecio ], [ 'rssi', 'RSSI', 'dBm', j.rssi ] ]
		: [ [ 'rssi', 'RSSI', 'dBm', j.rssi ], [ 'rsrp', 'RSRP', 'dBm', j.rsrp ], [ 'rsrq', 'RSRQ', 'dB', j.rsrq ], [ 'sinr', 'SINR', 'dB', j.sinr ] ];
	var html = '';
	defs.forEach(function(d) {
		var v = val(d[3]);
		if (v != null) { html += tile(d[0], d[1], d[2], v, rat, 0, redraw); }
	});
	var pcc = cs.length && cs[0].t === 'PCC' ? cs[0] : null;
	setHtml(st.pccHead, pcc ? ccHead(pcc) : '');
	setHtml(st.tiles, html);
	st.pcc.hidden = !html;

	var nrc = null;
	cs.forEach(function(c) { if (!nrc && c.t === 'NR') { nrc = c; } });
	var nh = '';
	if (nrc) {
		[ [ 'rsrp', 'RSRP', 'dBm', nrc.r ], [ 'rsrq', 'RSRQ', 'dB', nrc.q ], [ 'sinr', 'SINR', 'dB', nrc.s ] ].forEach(function(d) {
			var v = val(d[3]);
			if (v != null) { nh += tile(d[0], d[1], d[2], v, 'nr', nrc.slot, redraw); }
		});
	}
	setHtml(st.nrHead, nrc ? ccHead(nrc) : '');
	setHtml(st.nrTiles, nh);
	st.nr.hidden = !nrc || !nh;

	var rows = cs.filter(function(c) { return c.t !== 'PCC' && c !== nrc; }).map(function(c) {
		var r = /^n/.test(bandPart(c.b)) ? 'nr' : rat;
		return '<div class="tg-mv-car">' + ccHead(c) +
			'<span class="tg-mv-cv">RSRP ' + lvlSpan('rsrp', c.r, r) + '</span>' +
			'<span class="tg-mv-cv">SINR ' + lvlSpan('sinr', c.s, r) + '</span></div>';
	}).join('');
	setHtml(st.cars, rows);
	st.cars.hidden = !rows;
	st.carsTitle.hidden = !(html || nh || rows);
}

function syncSim() {
	var box = document.getElementById('simslotn');
	if (!st || !st.sim || !box) { return; }
	// Only Classic needs a separate phone panel. Keep the live buttons,
	// including their handlers, inside the New summary at every width.
	var separate = !document.documentElement.classList.contains('tg-modern') &&
		window.matchMedia && window.matchMedia('(max-width: 700px)').matches;
	if (!st.simHome && box.parentNode !== st.simBody) { st.simHome = box.parentNode; }
	var dst = separate ? st.simBody : st.simHome;
	if (dst && box.parentNode !== dst) { dst.appendChild(box); }
	st.sim.hidden = !separate || box.style.display === 'none' || !box.children.length;
}

window.addEventListener('tg-design-change', syncSim);

function markMhz() {
	if (!st || !st.host.isConnected) { return; }
	Array.prototype.forEach.call(st.host.querySelectorAll('#mode .tginfo-freq:not(.tg-mv-mhz)'), function(n) {
		if (/^\s*\(/.test(n.textContent)) { n.classList.add('tg-mv-mhz'); }
	});
}

function clearSig() {
	if (!st) { return; }
	st.hist = {};
	st.traces = null;
	setHtml(st.tiles, '');
	st.pcc.hidden = true;
	setHtml(st.nrTiles, '');
	st.nr.hidden = true;
	setHtml(st.cars, '');
	st.cars.hidden = true;
	st.carsTitle.hidden = true;
	st.badge.hidden = true;
}

return baseclass.extend({
	API: 40304,

	prepare: function(root, unmeasured, initialLayout) {
		st = null;
		document.body.classList.toggle('tg-mv', enabled());
		if (!enabled()) { return; }
		var mib = root.querySelector('#modem-info-block');
		if (!mib || !mib.parentNode) { return; }
		var host = mib.parentNode;
		var titles = tabTitles();
		var tabBtn = {};
		var tabs = E('div', { 'class': 'tg-mv-tabs', 'role': 'tablist' }, TAB_KEYS.map(function(k) {
			var b = E('button', {
				'type': 'button',
				'role': 'tab',
				'class': 'tg-mv-tab',
				'click': function(ev) { ev.preventDefault(); setTab(k); }
			}, titles[k]);
			tabBtn[k] = b;
			return b;
		}));
		var tiles = E('div', { 'class': 'tg-mv-tiles' });
		var pccHead = E('div');
		var pcc = E('div', { 'class': 'tg-mv-cc', 'hidden': true }, [ pccHead, tiles ]);
		var nrTiles = E('div', { 'class': 'tg-mv-tiles tg-mv-tiles3' });
		var nrHead = E('div');
		var nr = E('div', { 'class': 'tg-mv-cc', 'hidden': true }, [ nrHead, nrTiles ]);
		var cars = E('div', { 'class': 'tg-mv-cars', 'hidden': true });
		var carsTitle = E('div', { 'class': 'tg-mv-sect', 'hidden': true }, _('Carriers'));
		var sigBox = E('div', { 'class': 'tg-mv-sig' }, [ carsTitle, pcc, nr, cars ]);
		var badge = E('div', { 'class': 'tg-mv-badge', 'hidden': true }, [ E('b', {}, ''), E('small', {}, '') ]);
		var gen = mib.querySelector('.tginfo-general');
		if (gen) { gen.insertBefore(badge, gen.firstChild); }
		var simBody = E('div', { 'class': 'tg-mv-simbody' });
		var sim = E('div', { 'class': 'tg-mv-simcard', 'hidden': true }, [
			E('div', { 'class': 'tg-mv-sect' }, _('SIM card')), simBody
		]);
		host.insertBefore(tabs, host.firstChild);
		host.insertBefore(sigBox, tabs.nextSibling);
		host.insertBefore(sim, mib.nextSibling);
		st = { host: host, tabs: tabs, sig: sigBox, tiles: tiles, pcc: pcc, pccHead: pccHead, nr: nr, nrHead: nrHead, nrTiles: nrTiles,
			cars: cars, carsTitle: carsTitle, badge: badge, sim: sim, simBody: simBody,
			tabBtn: tabBtn, tab: readTab(), hist: {} };
		syncSim();
		if (window.matchMedia) {
			var mq = window.matchMedia('(max-width: 700px)');
			var onMq = function() { syncSim(); tagChildren(); };
			if (mq.addEventListener) { mq.addEventListener('change', onMq); } else if (mq.addListener) { mq.addListener(onMq); }
		}
		setTab(st.tab);
		try { dashboard.prepare(host, mib, unmeasured, initialLayout); } catch (e) {}
		tagChildren();
	},

	reset: function() {
		dashboard.reset();
		if (st) { st.validUntil = 0; st.json = null; }
		if (st && st.host.isConnected) { clearSig(); tagChildren(); }
	},

	// Switching back from Classic should not wait for a poll or count the
	// same sample twice in the mobile history.
	redraw: function(json) {
		// A confirmed absence also has a New layout for the network widgets.
		if (!st || !st.host.isConnected || !json || json.error === 'busy' || Date.now() >= st.validUntil) { return; }
		try { dashboard.tick(json, st.traces); } catch (e) { dashboard.reset(); }
	},

	// The initial history request may finish after the first live paint.
	// Repaint both layouts without adding a second copy of this reading.
	setHistory: function(json, traces) {
		if (!st || !st.host.isConnected || json !== st.json || Date.now() >= st.validUntil) { return; }
		st.traces = traces;
		dashboard.setHistory(traces);
		render(json, true);
	},

	tick: function(json, traces) {
		if (st) {
			st.json = json;
			st.traces = traces;
			st.validUntil = Date.now() + (30 - Math.max(0, parseInt(json && json.age, 10) || 0)) * 1000;
		}
		try { dashboard.tick(json, traces); } catch (e) { dashboard.reset(); }
		if (st && st.host.isConnected) { markMhz(); window.setTimeout(markMhz, 0); }
		if (!st || !st.host.isConnected || !json || json.error) {
			if (st && st.host.isConnected) {
				if (json && json.error && json.error !== 'busy' && !json.modem) { clearSig(); }
				tagChildren();
			}
			return;
		}
		render(json);
		syncSim();
		tagChildren();
	}
});
