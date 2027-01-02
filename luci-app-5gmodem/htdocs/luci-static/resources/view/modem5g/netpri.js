'use strict';
'require baseclass';
'require view.modem5g.mutil as mutil';
'require view.modem5g.extip as extip';
'require view.modem5g.healthform as healthform';
'require view.modem5g.workbench as workbench';
'require fs';
'require ui';
'require uci';
'require poll';

var BIN = '/usr/share/5gmodem/netpri.sh';

var _widgets = { netpri: true, status: true, services: true, speedtest: true };
var _netpriRank = '';
var _widgetOrder = [];
var _pingWidgets = [];
var _svcWidgets = [];
function loadWidgetFlags() {
	return L.resolveDefault(uci.load('5gmodem')).then(function() {
		function on(k) { return uci.get('5gmodem', '@5gmodem[0]', k) !== '0'; }
		_widgets.netpri    = on('widget_netpri');
		_widgets.status    = on('widget_status');
		_widgets.services  = on('widget_services');
		_widgets.speedtest = on('widget_speedtest');
		_st.quick = uci.get('5gmodem', '@5gmodem[0]', 'speedtest_mode') === 'quick';
		var _nrv = uci.get('5gmodem', '@5gmodem[0]', 'netpri_rank');
		_netpriRank = (_nrv === '1') ? 'num' : (_nrv === 'icon') ? 'icon' : '';
		_widgetOrder = String(uci.get('5gmodem', '@5gmodem[0]', 'widget_order') || '').split(/\s+/).filter(Boolean);
		_pingWidgets = (uci.sections('5gmodem', 'pingwidget') || []).map(function(s) {
			return { host: String(s.host || '').trim(), mode: s.mode || 'click' };
		}).filter(function(w) { return !!w.host; });
		_svcWidgets = (uci.sections('5gmodem', 'svcwidget') || []).map(function(s) {
			return String(s.service || '').trim();
		}).filter(function(v) { return !!v; });
	});
}
function effectiveSvcs() { return _svcWidgets; }

// Keep custom host names out of layout preferences and drag payloads.
// The key only identifies a tile. Actual actions always use the controller's data.
function widgetTiles() {
	var tiles = [], used = new Set();
	function add(kind, i, name, order, label) {
		var h = 0;
		for (var j = 0; j < name.length; j++) { h = (Math.imul(h, 31) + name.charCodeAt(j)) >>> 0; }
		var key = kind + '-' + h.toString(36);
		while (used.has(key)) { key += 'x'; }
		used.add(key);
		tiles.push({ key: key, kind: kind, index: i, label: label, order: _widgetOrder.indexOf(order) });
	}
	_pingWidgets.forEach(function(w, i) {
		var info = workbench.pingInfo(w.host);
		add('ping', i, w.host, 'p:' + w.host, _('Ping') + ' · ' + (info.custom ? i + 1 : info.name));
	});
	effectiveSvcs().forEach(function(v, i) {
		var k = sscKindForSvc(v), brand = k && PANEL_BRAND[k];
		add('services', i, v, 's:' + (brand ? brand.wkey : v),
			_('Services') + ' · ' + (brand ? brand.name : SVC_KNOWN[v] ? svcName(v) : i + 1));
	});
	return tiles.sort(function(a,b) { return (a.order < 0 ? Infinity : a.order) - (b.order < 0 ? Infinity : b.order); });
}

var _pingState = {}, _pingUplink, _pingGeneration = 0;
var _svcState = {};

var SPEEDBIN = '/usr/share/5gmodem/speedtest.sh';
var _stRun = 0;

var _st = { phase: 'idle', service: '', down: null, up: null, ip: '', cc: '', live: 0, liveUp: 0, secs: 15, gaugeStart: null, gaugePeak: 0, hasData: false, elapsed: null, elapsedAt: 0 };

var _stProgTimer = null;
function setStProgress() {
	var cards = document.querySelectorAll('.netpri-st');
	if (!cards.length) { return; }
	if (_st.phase !== 'running' || !_st.secs || !_st.hasData || _st.elapsed == null) {
		cards.forEach(function(c) { c.style.removeProperty('--st-p'); }); return;
	}
	var ms = _st.elapsed * 1000 + (Date.now() - _st.elapsedAt);
	// Quick stops at the byte or time limit. Full only reports time.
	var pct = Math.max(_st.bytePercent || 0, ms / (_st.secs * 1000) * 100);
	if (pct < 0) { pct = 0; } if (pct > 100) { pct = 100; }
	cards.forEach(function(c) { c.style.setProperty('--st-p', pct.toFixed(1) + '%'); });
}
function stProgStart() { if (!_stProgTimer) { _stProgTimer = window.setInterval(setStProgress, 200); } }
function stProgStop() { if (_stProgTimer) { window.clearInterval(_stProgTimer); _stProgTimer = null; } setStProgress(); }

function stArrow(name) {
	var dir = (name === 'cdown') ? ' st-arrow-dl' : (name === 'cup') ? ' st-arrow-ul' : '';
	return E('img', { 'class': 'netpri-st-arrow' + dir, 'src': mutil.icon('icons/5gmodem/' + name + '.svg'), 'width': 11, 'height': 11, 'alt': '' });
}

function stSpeedContent(modular) {
	var sep = function() { return E('span', { 'style': 'opacity:.4; margin:0 .35em;' }, '|'); };
	var unit = function() { return E('span', { 'class': 'netpri-st-unit' }, _('Mbps')); };
	var num = function(v, dim, live) {
		var cls = 'netpri-st-num' + (dim ? ' dim' : '') + (live ? ' netpri-st-live' : '');
		var txt = live ? (typeof _liveDisplay === 'number' ? _liveDisplay : 0).toFixed(1)
		               : (v != null ? String(v) : '0.0');
		return E('span', { 'class': cls }, txt);
	};
	var pair = function(node, arrow) {
		return E('span', { 'class': 'netpri-st-pair' }, [ node, stArrow(arrow) ]);
	};

	if (_st.phase === 'fail' && !modular) { return [ E('span', {}, _('Test failed')) ]; }

	var running = (_st.phase === 'running');
	var dlDim, dlNode, ulDim, ulNode;
	if (_st.phase === 'fail') {
		dlNode = num('—', true, false);
		ulNode = num('—', true, false);
	} else if (running && !_st.upPhase) {
		dlNode = num(null, false, true);
		ulNode = num(_st.up, true, false);
	} else if (running && _st.upPhase) {
		dlNode = num(_st.down, _st.down == null, false);
		ulNode = num(null, false, true);
	} else if (_st.phase === 'done') {
		dlNode = num(_st.down, _st.down == null, false);
		ulNode = num(_st.up, _st.up == null, false);
		if (_st.down == null) { dlNode.textContent = '—'; }
		if (_st.up == null && _st.upErr) {
			ulNode.textContent = '\u2014';
			ulNode.setAttribute('data-tooltip', /^http-/.test(_st.upErr)
				? _('Upload was not measured: the endpoint refused the data (HTTP %s). Pick another upload endpoint in the settings.').format(_st.upErr.substring(5))
				: _('Upload was not measured: the endpoint did not answer. Pick another upload endpoint in the settings.'));
		}
	} else {
		dlNode = num(null, true, false);
		ulNode = num(null, true, false);
	}
	return [ pair(dlNode, 'cdown'), sep(), pair(ulNode, 'cup'), unit() ];
}

function stServiceLabel(s) {
	if (s == 'Internetometer' || s == 'Интернетометр')
		return _('Internetometer');
	return s || _('Speed test');
}

function speedGlyph(running) {
	return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">' +
		(running ? '<circle cx="12" cy="12" r="9"/><rect x="9" y="9" width="6" height="6" rx="1" fill="currentColor"/>' :
			'<path d="M4.6 19a10 10 0 1 1 14.8 0M6 13H5m14 0h-1M12 6V5"/>' +
			'<path class="tg-speed-needle" d="M12 14l5-6"/><circle cx="12" cy="14" r="1"/>') + '</svg>';
}
// Use the same rounded Mbps as the readout. Each direction has its own peak.
function paintSpeedGauge(gauge, rate) {
	if (!(rate > 0)) {
		_st.gaugeStart = null;
		gauge.classList.remove('tg-speed-live');
		return;
	}
	if (!gauge.classList.contains('tg-speed-live')) {
		// Redrawing the card for a new address or service must not restart the sweep.
		var now = performance.now();
		if (_st.gaugeStart == null) { _st.gaugeStart = now; }
		gauge.style.setProperty('--tg-speed-delay', (_st.gaugeStart - now) + 'ms');
		gauge.classList.add('tg-speed-live');
	}
	_st.gaugePeak = Math.max(_st.gaugePeak, rate);
	// The SVG points 40 degrees clockwise from noon. Sweep from 8 to 1:30.
	var angle = Math.round(-160 + 165 * rate / _st.gaugePeak) + 'deg';
	if (gauge.style.getPropertyValue('--tg-speed-angle') !== angle) {
		gauge.style.setProperty('--tg-speed-angle', angle);
	}
}
function speedMark(port) {
	if (port.tgBackdrop === 'num') { return rankEl(port.tgIndex, null, 'num'); }
	if ((port.tgBackdrop || _netpriRank) !== 'icon') { return null; }
	var gauge = E('span', { 'class': 'netpri-rank netpri-rank-bg tg-speed-gauge', 'aria-hidden': 'true' });
	if (_st.phase === 'running') { paintSpeedGauge(gauge, +_liveDisplay.toFixed(1)); }
	gauge.innerHTML = speedGlyph(false);
	return gauge;
}

function stCardInner(modular, port) {
	var content = [
		E('span', { 'class': 'netpri-sub' }, [ stServiceLabel(_st.service) ]),
		E('span', { 'class': 'netpri-name netpri-st-speed' }, stSpeedContent(modular)),
		_st.ip ? E('span', {
			'class': 'netpri-ip',
			'style': _st.ipLocal ? 'opacity:.55;font-style:italic' : null,
			'data-tooltip': _st.ipLocal ? _('Modem address, not external') : null
		}, [ _st.ipLocal ? _st.ip : extip.withFlag(_st.ip, _st.cc) ])
		       : E('span', { 'class': 'netpri-ip empty' }, '***.***.***.***')
	];
	if (modular) {
		// One hit target. The gauge becomes a stop indicator during a run.
		var running = _st.phase === 'running';
		var badge = E('span', { 'class': 'tg-speed-icon' + (running ? ' running' : ''),
			'aria-hidden': 'true' });
		badge.innerHTML = speedGlyph(running);
		// All phases share one title slot, including on narrow, translated cards.
		var error = E('span', { 'class': 'tg-speed-error' }, _('Test failed'));
		var title = E('span', { 'class': 'tg-speed-title' }, [ content[0], error ]);
		var label = _st.phase === 'fail' ? error : content[0];
		label.classList.add('tg-speed-current');
		content[0] = E('span', { 'class': 'tg-speed-top' }, [ badge, title ]);
		content[1].querySelectorAll('.netpri-st-pair').forEach(function(pair, index) {
			pair.dataset.rate = index ? _('Upload speed') : _('Download speed');
			pair.dataset.unit = _('Mbps');
		});
		content.push(E('span', { 'class': 'tg-speed-meter', 'aria-hidden': 'true' }));
		var mark = port && speedMark(port);
		if (mark) { content.push(mark); }
	}
	return content;
}

function setSpeedHint(card, modular) {
	var running = _st.phase === 'running';
	card.setAttribute('data-tooltip', running ? _('Stop') :
		_('Speed test') + ' · ' + (_st.quick ? _('Quick') : _('Full')));
	if (modular) {
		if (running) { card.setAttribute('aria-label', stServiceLabel(_st.service) + ' · ' + _('Stop')); }
		else { card.removeAttribute('aria-label'); }
	}
}

function stCard(modular, port) {
	var card = E('button', {
		'type': 'button',
		'class': 'btn cbi-button netpri-btn netpri-st',
		'data-wkey': 'speed',
		'click': runSpeedtest
	}, stCardInner(modular, port));
	setSpeedHint(card, modular);
	return card;
}

function patchStCard() {
	document.querySelectorAll('.netpri-st').forEach(function(card) {
		var port = card.closest && card.closest('.tg-db-port');
		setSpeedHint(card, !!port);
		while (card.firstChild) { card.removeChild(card.firstChild); }
		stCardInner(!!port, port).forEach(function(n) { card.appendChild(n); });
	});
}

var _liveDisplay = 0;
var _liveRaf = null;
function animateLive(target) {
	var els = document.querySelectorAll('.netpri-st .netpri-st-live');
	if (!els.length) { _liveDisplay = target; return; }
	var gauges = document.querySelectorAll('.netpri-st .tg-speed-gauge');
	var from = _liveDisplay, to = (target != null ? target : 0), t0 = null, dur = 900;
	if (_liveRaf) { window.cancelAnimationFrame(_liveRaf); }
	var step = function(ts) {
		if (t0 === null) { t0 = ts; }
		var p = Math.min((ts - t0) / dur, 1);
		var v = from + (to - from) * p;
		var shown = v.toFixed(1);
		els.forEach(function(el) { el.textContent = shown; });
		gauges.forEach(function(gauge) { paintSpeedGauge(gauge, +shown); });
		_liveDisplay = v;
		if (p < 1) { _liveRaf = window.requestAnimationFrame(step); }
		else { _liveDisplay = to; _liveRaf = null; }
	};
	_liveRaf = window.requestAnimationFrame(step);
}

var _renderedKey = '';
var _renderedPhase = '';
function stTrace(card) {
	var panel = card.closest && card.closest('.tg-db-port');
	if (panel && panel.tgTrace && (_st.phase === 'running' || _st.phase === 'done')) {
		panel.tgTrace(card, _st.dlTrace, false);
		panel.tgTrace(card, _st.ulTrace, true);
	}
}
function refreshStCard() {
	var key = _st.phase + (_st.upPhase ? ':up' : '');
	var full = key + '|' + (_st.ip || '') + '|' + (_st.service || '');
	if (full !== _renderedKey) {
		if (key !== _renderedPhase) {
			if (_liveRaf) { window.cancelAnimationFrame(_liveRaf); _liveRaf = null; }
			if (_st.phase === 'running') { _liveDisplay = 0; }
			_st.gaugeStart = null;
			_st.gaugePeak = 0;
			_renderedPhase = key;
		}
		patchStCard();
		_renderedKey = full;
	}
	document.querySelectorAll('.netpri-st').forEach(function(card) {
		card.classList.toggle('st-dl', _st.phase === 'running' && !_st.upPhase);
		card.classList.toggle('st-ul', _st.phase === 'running' && !!_st.upPhase);
		card.classList.toggle('st-wait', _st.phase === 'running' && !_st.hasData);
		stTrace(card);
	});
	if (_st.phase === 'running') { animateLive(_st.hasData ? +(_st.upPhase ? _st.liveUp : _st.live) || 0 : 0); }
	setStProgress();
}

function runSpeedtest() {
	if (_st.phase === 'running') {
		_st.stopping = true;
		fs.exec(SPEEDBIN, [ 'stop' ]).catch(function() {});
		return;
	}
	_stRun++;
	_st.started = Date.now()/1000;
	_st.dlTrace = []; _st.ulTrace = [];
	_st.phase = 'running'; _st.live = 0; _st.liveUp = 0; _st.upPhase = false;
	_st.down = null; _st.up = null; _st.ip = ''; _st.ipLocal = false;
	_st.hasData = false; _st.elapsed = null; _st.bytePercent = 0;
	_renderedKey = ''; _liveDisplay = 0;
	refreshStCard();
	stProgStart();
	_st.staleFinal = _st.lastStatusRaw || '';
	var start = { pending: true };
	function settled() { start.pending = false; }
	fs.exec(SPEEDBIN, [ 'start' ]).then(settled, settled);
	stPoll(start);
}

function stPoll(start) {
	var tries = 0, misses = 0, sawRunning = !start;
	var poll = function() {
		// Read status immediately even with slow rpcd. Until start has replied,
		// a status request can still read the previous run's final result.
		var beforeStart = start && start.pending;
		return L.resolveDefault(fs.exec_direct(SPEEDBIN, [ 'status' ]), '').then(function(out) {
			if (_st.stopping) {
				_st.stopping = false;
				_st.phase = 'idle';
				_st.down = null; _st.up = null;
				_st.live = 0; _st.liveUp = 0; _st.upPhase = false;
				_renderedKey = ''; stProgStop(); refreshStCard();
				return;
			}
			if (out) { _st.lastStatusRaw = out; }
			var j = null; try { j = JSON.parse(out || ''); } catch (e) { j = null; }
			if (!sawRunning && j && !j.running && (beforeStart || out === _st.staleFinal)) {
				if (tries++ < 30) {
					return new Promise(function(r) { window.setTimeout(function() { poll().then(r); }, 1000); });
				}
				_st.phase = 'fail';
				_renderedKey = ''; stProgStop(); refreshStCard();
				return;
			}
			if (!j || (j.running == null && j.ok == null && !j.cancelled && !j.error)) {
				if (++misses <= 4 && tries++ < 70) {
					return new Promise(function(r) { window.setTimeout(function() { poll().then(r); }, 1000); });
				}
				_st.phase = 'fail';
				_renderedKey = ''; stProgStop(); refreshStCard();
				return;
			}
			misses = 0;
			if (j.service) { _st.service = j.service; }
			if (j.running) {
				sawRunning = true;
				_st.phase = 'running';
				var wasUp = _st.upPhase;
				_st.upPhase = (j.phase === 'up');
				_st.bytePercent = Number(j.byte_percent) || 0;
				if (wasUp !== _st.upPhase) { _st.hasData = false; _st.elapsed = null; }
				if (j.live_down != null) { _st.live = j.live_down; }
				if (j.live_up != null) { _st.liveUp = j.live_up; }
				// Reuse the current test's bounded status loop. Never start a test for a chart.
				var sample = _st.upPhase ? j.live_up : j.live_down;
				if (sample != null && isFinite(sample) && +sample >= 0) {
					var series = _st.upPhase ? 'ulTrace' : 'dlTrace';
					if (!_st[series]) { _st[series] = []; }
					_st[series].push(+sample);
				}
					if (j.secs != null) { _st.secs = j.secs; }
				if (j.elapsed != null) { _st.elapsed = +j.elapsed; _st.elapsedAt = Date.now(); }
				if (+(_st.upPhase ? _st.liveUp : _st.live) > 0) { _st.hasData = true; }
				if (j.down_mbps != null) { _st.down = j.down_mbps; }
				if (j.pub_ip) { _st.ip = j.pub_ip; }
					if (j.ip_local != null) { _st.ipLocal = (j.ip_local == 1); }
				if (j.cc) { _st.cc = j.cc; }
				refreshStCard();
				if (tries++ < 70) {
					return new Promise(function(r) { window.setTimeout(function() { poll().then(r); }, 1000); });
				}
			}
			if (_st.stopping || j.cancelled) {
				_st.stopping = false;
				_st.phase = 'idle';
				_st.down = null; _st.up = null;
				_st.live = 0; _st.liveUp = 0; _st.upPhase = false;
				_renderedKey = ''; stProgStop(); refreshStCard();
				return;
			}
			if (j.ok) { _st.phase = 'done'; _st.down = j.down_mbps; _st.up = (j.up_mbps != null ? j.up_mbps : null); _st.upErr = j.up_error || ''; _st.ip = j.pub_ip || ''; _st.cc = j.cc || ''; _st.ipLocal = (j.ip_local == 1); }
			else if (j.error === 'no-curl') {
				_st.phase = 'idle';
				ui.addNotification(null, E('p', _('Speed test needs the curl package: install it with "apk add curl" (or "opkg install curl"). It is not bundled - libcurl is noticeable on routers with 8 MB of flash.')), 'warning');
			}
			else { _st.phase = 'fail'; if (j.pub_ip) { _st.ip = j.pub_ip; _st.cc = j.cc || ''; } }
			_renderedKey = ''; stProgStop(); refreshStCard();
		});
	};
	return poll();
}

/* Names (_ssc, ssClashBtn, wkey) are historical and persisted, see docs/subsystems/internet-priority.md#web-panel-cards */
var _sscDefault = {
	go:     { present: false, port: 9091, scheme: 'http', version: '', path: '/'   },
	legacy: { present: false, port: 9090, scheme: 'http', version: '', path: '/ui/' },
	nikki:  { present: false, port: 9090, scheme: 'http', version: '', path: '/ui/' }
};
var _ssc = {};
Object.keys(_sscDefault).forEach(function(k) { _ssc[k] = Object.assign({}, _sscDefault[k]); });
Object.keys(_sscDefault).forEach(function(k) {
	try {
		var s = JSON.parse(window.localStorage.getItem('netpri-ssclash-' + k) || 'null');
		if (s && s.present) { _ssc[k] = s; }
	} catch (e) {}
});
var _svcToKind = { ssclash: 'go', clash: 'legacy', nikki: 'nikki' };
function sscKindForSvc(svc) { return L.env.desktop ? null : (_svcToKind[svc] || null); }

var SSCLASH_ICON = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">' +
	'<path d="M6 7.5c0 3 2.5 4.5 6 4.5s6 1.5 6 4.5M18 16.5c0-3-2.5-4.5-6-4.5S6 10.5 6 7.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>' +
	'<circle cx="6" cy="7.5" r="1.85" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/>' +
	'<circle cx="18" cy="7.5" r="1.85" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/>' +
	'<circle cx="6" cy="16.5" r="1.85" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/>' +
	'<circle cx="18" cy="16.5" r="1.85" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/></svg>';
var NIKKI_ICON = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">' +
	'<path d="M8.6 10.7 15.5 6.9M8.6 13.3l6.9 3.8" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>' +
	'<circle cx="6" cy="12" r="2.4" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/>' +
	'<circle cx="18" cy="6" r="2.1" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/>' +
	'<circle cx="18" cy="18" r="2.1" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.75"/></svg>';

var PANEL_BRAND = {
	go:     { name: 'SSClash', icon: SSCLASH_ICON, wkey: 'ssclash-go', bin: '/usr/share/5gmodem/ssclash.sh' },
	legacy: { name: 'SSClash', icon: SSCLASH_ICON, wkey: 'ssclash',    bin: '/usr/share/5gmodem/ssclash.sh' },
	nikki:  { name: 'Nikki',   icon: NIKKI_ICON,   wkey: 'nikki',      bin: '/usr/share/5gmodem/nikki.sh' }
};

function sscCache(kind) {
	try { window.localStorage.setItem('netpri-ssclash-' + kind,
		JSON.stringify(Object.assign({}, _ssc[kind], { secret: '' }))); } catch (e) {}
}

var _sscProbed = {};
function ssclashInit(kind, redraw) {
	var st = _ssc[kind];
	if (!st || !PANEL_BRAND[kind]) { return; }
	if (st.present) { ssclashStatusInit(kind); }
	if (_sscProbed[kind]) { return; }
	_sscProbed[kind] = true;
	if (kind !== 'nikki') { sscLoadProfiles(kind).catch(function() {}); }
	L.resolveDefault(fs.exec_direct(PANEL_BRAND[kind].bin, [ 'detect', kind ]), '').then(function(out) {
		var j = {}; try { j = JSON.parse(out || '{}'); } catch (e) {}
		if (j && j.present) {
			_ssc[kind] = { present: true, port: (j.port || _sscDefault[kind].port),
				scheme: (j.scheme || 'http'), version: (j.version || ''),
				path: (j.path || _sscDefault[kind].path), kind: kind, running: st.running, switching: st.switching,
				secret: (j.secret || '') };
			sscCache(kind);
			ssclashStatusInit(kind);
			if (typeof redraw === 'function') { loadList().then(function(l) { redraw(l); }); }
		} else {
			var _had = st.present;
			_ssc[kind] = Object.assign({}, _sscDefault[kind]);
			try { window.localStorage.removeItem('netpri-ssclash-' + kind); } catch (e) {}
			if (_had && typeof redraw === 'function') { loadList().then(function(l) { redraw(l); }); }
		}
	});
}

var _sscProfiles = {};
function sscHasProfiles(kind) {
	var data = _sscProfiles[kind] || {};
	var profiles = data.profiles || [];
	if (profiles.filter(function(name) { return name !== 'config.yaml'; }).length > 1) { return true; }
	return profiles.indexOf('config.yaml') >= 0 && !!data.active && data.active !== 'config.yaml';
}
function sscProfileLabel(el, kind) {
	var data = _sscProfiles[kind] || {};
	var multiple = sscHasProfiles(kind);
	var switching = !!(_ssc[kind] || {}).switching;
	el.textContent = switching ? _('Restarting…') : (multiple ? (data.active || 'config.yaml') : window.location.hostname);
	el.title = switching ? '' : (multiple ? _('Select configuration') + ': ' + el.textContent : '');
	el.style.cursor = multiple ? 'pointer' : '';
	el.setAttribute('tabindex', multiple ? '0' : '-1');
	if (multiple) { el.setAttribute('role', 'button'); }
	else { el.removeAttribute('role'); }
}
function sscRefreshLabels(kind) {
	document.querySelectorAll('[data-sscprofile="' + kind + '"]').forEach(function(el) {
		sscProfileLabel(el, kind);
	});
}
function sscProfileLine(kind) {
	function selectable() { return sscHasProfiles(kind); }
	var line = E('span', { 'class': 'netpri-ip', 'data-sscprofile': kind,
		'pointerdown': function(ev) { if (selectable()) { ev.stopPropagation(); } },
		'click': function(ev) {
			if (!selectable()) { return; }
			ev.preventDefault(); ev.stopPropagation();
			sscChooseProfile(kind);
		},
		'keydown': function(ev) {
			if (selectable() && (ev.key === 'Enter' || ev.key === ' ')) {
				ev.preventDefault(); ev.stopPropagation(); sscChooseProfile(kind);
			}
		}
	});
	sscProfileLabel(line, kind);
	return line;
}
function sscLoadProfiles(kind) {
	return fs.exec_direct(PANEL_BRAND[kind].bin, [ 'profiles', kind ]).then(function(out) {
		var data = JSON.parse(out);
		_sscProfiles[kind] = data;
		sscRefreshLabels(kind);
		return data;
	});
}
function sscProfileError(code) {
	var messages = {
		not_installed: _('SSClash is not installed'),
		invalid_profile: _('Invalid profile'),
		missing_profile: _('Profile does not exist'),
		busy: _('A profile switch is already running'),
		validation_failed: _('Clash rejected the profile; current configuration was kept'),
		restart_failed: _('Service restart failed; previous configuration restored'),
		save_failed: _('Profile applied, but its name could not be saved'),
		backup_failed: _('Could not back up the current configuration; switching cancelled')
	};
	return messages[code] || _('Configuration switch failed');
}
function sscChooseProfile(kind) {
	if (_ssc[kind].switching) { return; }
	sscLoadProfiles(kind).then(function(data) {
		var select = E('select', { 'class': 'cbi-input-select',
			'style': 'width:100%;min-width:0;max-width:100%;box-sizing:border-box' });
		select.appendChild(E('option', { 'value': '' }, _('Select configuration')));
		(data.profiles || []).forEach(function(name) {
			select.appendChild(E('option', { 'value': name, 'selected': name === data.active ? '' : null }, [ name ]));
		});
		var apply = E('button', { 'class': 'btn cbi-button cbi-button-action', 'click': function() {
			if (!select.value) { return; }
			var target = select.value;
			_ssc[kind].switching = true;
			_ssc[kind].dispatching = true;
			_ssc[kind].switchStarted = Date.now();
			updateSscDot(kind);
			ui.hideModal();
			apply.disabled = true; select.disabled = true; cancel.disabled = true;
			apply.classList.add('spinning');
			fs.exec(PANEL_BRAND[kind].bin, [ 'apply-profile', kind, target ]).then(function(reply) {
				var result;
				try { result = JSON.parse(reply.stdout || '{}'); } catch (e) { throw new Error(_('Configuration switch failed')); }
				_ssc[kind].dispatching = false;
				if (!result.ok) { throw new Error(sscProfileError(result.error)); }
				return _svcAggTick();
			}, function(err) {
				_ssc[kind].dispatching = false;
				return _svcAggTick().then(function() {
					if (_ssc[kind].switching) { return; }
					return sscLoadProfiles(kind).then(function(data) {
						if (data.active !== target) { throw err; }
					});
				});
			}).catch(function(err) {
				_ssc[kind].dispatching = false;
				_ssc[kind].switching = false;
				updateSscDot(kind);
				sscRefreshLabels(kind);
				ui.addNotification(null, E('p', [ String(err.message || err) ]), 'error');
			}).finally(function() {
				apply.disabled = false; select.disabled = false; cancel.disabled = false;
				apply.classList.remove('spinning');
			});
		} }, _('Apply and restart'));
		var cancel = E('button', { 'class': 'btn cbi-button', 'click': ui.hideModal }, _('Cancel'));
		[ cancel, apply ].forEach(function(button) {
			button.style.cssText = 'margin:0;max-width:100%;white-space:normal;overflow-wrap:anywhere';
		});
		ui.showModal(_('SSClash configuration'), [
			E('p', _('Active configuration') + ': ' + (data.active || 'config.yaml')),
			kind === 'legacy' ? E('p', _('The latest config.yaml is saved in config.yaml-backup and can be restored by selecting config.yaml.')) : '',
			E('div', { 'style': 'display:flex;flex-direction:column;gap:1em;width:100%;min-width:0' }, [
				E('div', { 'style': 'width:100%;min-width:0' }, [
					(data.profiles || []).length ? select : E('p', _('No YAML profiles found in /opt/clash/'))
				]),
				E('div', { 'style': 'display:flex;flex-wrap:wrap;justify-content:flex-end;gap:.5em;width:100%' }, [ cancel, apply ])
			])
		]);
		apply.disabled = !(data.profiles || []).length;
	}).catch(function(err) { ui.addNotification(null, E('p', [ String(err.message || err) ]), 'error'); });
}

function panelUrl(kind, st) {
	var defaults = _sscDefault[kind];
	var host = window.location.hostname;
	var port = Number(st.port);
	if (!(port > 0 && port <= 65535 && port % 1 === 0)) { port = defaults.port; }
	var scheme = st.scheme === 'https' ? 'https' : 'http';
	return scheme + '://' + host + ':' + port + (st.path || defaults.path);
}
function ssClashBtn(kind, modular, port) {
	var st = _ssc[kind];
	var br = PANEL_BRAND[kind] || PANEL_BRAND.go;
	var host = window.location.hostname;
	var url = panelUrl(kind, st);
	if (kind === 'nikki') {
		url += '?host=' + encodeURIComponent(host) +
			'&hostname=' + encodeURIComponent(host) +
			'&port=' + encodeURIComponent(st.port) +
			'&secret=' + encodeURIComponent(st.secret || '');
	}
	var ic = E('span', { 'class': 'netpri-ssclash-ic' });
	ic.innerHTML = br.icon;
	var dot = E('span', { 'class': 'netpri-svcdot' });
	sscPaintDot(dot, st, br.name);
	return E('button', {
		'class': 'btn cbi-button netpri-btn netpri-ssclash',
		'data-ssckind': kind,
		'data-wkey': 's:' + br.wkey,
		'data-tooltip': _('Open the %s admin panel in a new tab').format(br.name),
		'click': function() { window.open(url, '_blank', 'noopener'); }
	}, [
		svcRankEl(ic, port),
		E('span', { 'class': 'netpri-sub' }, modular ? [
			E('span', { 'class': 'tg-svc-state' }, sscState(st)), st.version ? ' · ' + st.version : ''
		] : String(st.version || br.name)),
		E('span', { 'class': 'netpri-name' }, [ dot, ic, E('span', {}, br.name) ]),
		kind === 'nikki' ? E('span', { 'class': 'netpri-ip' }, [ host ]) :
		sscProfileLine(kind)
	]);
}

function pingBadge(info) {
	if (info.svg) {
		var ic = E('span', { 'class': 'netpri-pingico' });
		ic.innerHTML = info.svg;
		return ic;
	}
	if (info.img) {
		if (info.plain) {
			return E('span', { 'class': 'netpri-pingico' }, [
				E('img', { 'src': mutil.icon('icons/5gmodem/' + info.img), 'width': 16, 'height': 16,
					'alt': '', 'style': 'display:block;border-radius:4px' })
			]);
		}
		return E('span', { 'class': 'netpri-pingbadge', 'style': 'background:#1b1f23' }, [
			E('img', { 'src': mutil.icon('icons/5gmodem/' + info.img), 'width': 12, 'height': 12,
				'alt': '', 'style': 'display:block' })
		]);
	}
	if (info.custom) { return E('span', { 'class': 'netpri-pingbadge custom' }, info.glyph); }
	return E('span', { 'class': 'netpri-pingbadge', 'style': 'background:' + info.color }, info.glyph);
}
function _pDot(st) { return (st && st.done) ? (st.ok ? 'on' : 'off') : 'unknown'; }
function _pMs(st) {
	if (!(st && st.done)) { return '\u00a0'; }
	return (st.ok && st.ms != null) ? (st.ms + ' ' + _('ms')) : _('no reply');
}
function _pTip(st, info) {
	if (st && st.done && !st.ok && st.why === 'dns') {
		return _('DNS returns a foreign address for %s (%s) - the resolver substitutes it').format(info.name, st.ip || '?');
	}
	return !(st && st.done) ? _('Click to ping %s').format(info.name)
		: (st.ok ? _('%s is reachable').format(info.name) : _('No connection to %s').format(info.name));
}
function pingCard(w, port) {
	var host = String(w.host || 'youtube.com').trim();
	var info = workbench.pingInfo(host);
	var st = _pingState[host];
	var dot = E('span', { 'class': 'netpri-svcdot ' + _pDot(st), 'title': _pTip(st, info) });
	var pic = pingBadge(info);
	return E('button', {
		'class': 'btn cbi-button netpri-btn netpri-status' + (_pingBusy[host] ? ' ping-busy' : ''), 'data-host': host,
		'data-wkey': 'p:' + host,
		'data-tooltip': _('Click to measure ping to %s over the active uplink').format(info.name),
		'click': function(ev) { ev.preventDefault(); pingOnce(host); }
	}, [
		svcRankEl(pic, port),
		E('span', { 'class': 'netpri-sub' }, _('Status')),
		E('span', { 'class': 'netpri-name' }, [ dot, pic, E('span', { 'class': info.custom ? 'tg-private-field' : '' }, [ info.name ]) ]),
		E('span', { 'class': 'netpri-ip' }, _pMs(st))
	]);
}
function updatePingCard(host) {
	var st = _pingState[host], info = workbench.pingInfo(host);
	var sel = '.netpri-status[data-host="' + _npCssEsc(host) + '"]';
	document.querySelectorAll(sel + ' .netpri-svcdot').forEach(function(d) {
		d.classList.remove('on', 'off', 'unknown'); d.classList.add(_pDot(st)); d.title = _pTip(st, info);
	});
	document.querySelectorAll(sel + ' .netpri-ip').forEach(function(el) { el.textContent = _pMs(st); });
	document.querySelectorAll(sel).forEach(function(card) {
		var panel = card.closest && card.closest('.tg-db-port');
		if (panel && panel.tgTrace) { panel.tgTrace(card, st && st.trace); }
	});
	npFitRow();
}
var _pingAnim = {};
function animatePingMs(host, from, to) {
	var sel = '.netpri-status[data-host="' + _npCssEsc(host) + '"] .netpri-ip';
	if (!document.querySelector(sel)) { return; }
	if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) { return; }
	if (_pingAnim[host]) { window.cancelAnimationFrame(_pingAnim[host]); _pingAnim[host] = null; }
	var t0 = null, dur = 600;
	var step = function(ts) {
		if (t0 === null) { t0 = ts; }
		var p = Math.min((ts - t0) / dur, 1);
		var e = 1 - (1 - p) * (1 - p);
		var v = Math.round(from + (to - from) * e);
		document.querySelectorAll(sel).forEach(function(el) { el.textContent = v + ' ' + _('ms'); });
		if (p < 1) { _pingAnim[host] = window.requestAnimationFrame(step); }
		else { _pingAnim[host] = null; }
	};
	_pingAnim[host] = window.requestAnimationFrame(step);
}
function _npCssEsc(v) {
	v = String(v == null ? '' : v);
	return (window.CSS && CSS.escape) ? CSS.escape(v) : v.replace(/["\\]/g, '\\$&');
}
var _pingBusy = {};
// netpri.sh ping answers at once from the router's cache and probes in the background
// ("busy" while a probe runs, "pending" before the first result): re-ask shortly until it is done.
var _pingRetry = {};
var _pingTimer = {};   // one re-ask timer per host, however many callers asked
function pingExec(host) {
	return L.resolveDefault(fs.exec_direct(BIN, [ 'ping', host ]), '');
}
// While a probe runs the value shows three bouncing dots instead of the cached number, so the
// number no longer flips between the old value and '…' on every re-ask.
function pingDots(host, on) {
	document.querySelectorAll('.netpri-status[data-host="' + _npCssEsc(host) + '"] .netpri-ip').forEach(function(el) {
		var has = !!el.querySelector('.netpri-dots');
		if (on && !has) {
			if (_pingAnim[host]) { window.cancelAnimationFrame(_pingAnim[host]); _pingAnim[host] = null; }
			el.textContent = '';
			el.appendChild(E('span', { 'class': 'netpri-dots', 'aria-label': _('Checking…') }, [ E('i'), E('i'), E('i') ]));
		} else if (!on && has) {
			el.textContent = _pMs(_pingState[host]);
		}
	});
}
function pingOnce(host) {
	host = String(host).trim();
	if (document.hidden || _pingBusy[host]) { return Promise.resolve(); }
	var generation = _pingGeneration, tap = _pingTap;
	var loaded = _st.phase === 'running' && _st.hasData && !_st.stopping && _stRun;
	_pingBusy[host] = true;
	var sel = '.netpri-status[data-host="' + _npCssEsc(host) + '"]';
	return pingExec(host).then(function(out) {
		if (generation !== _pingGeneration) { return; }
		var j = {}; try { j = JSON.parse(out || '{}'); } catch (e) {}
		_pingBusy[host] = false;
		if (j.busy || j.pending) {
			if (_pingTimer[host]) { window.clearTimeout(_pingTimer[host]); _pingTimer[host] = null; }
			// stop when the card is gone (page left, widget removed) or after 40 tries
			if (!document.hidden && document.querySelector(sel) && (_pingRetry[host] = (_pingRetry[host] || 0) + 1) <= 40) {
				_pingTimer[host] = window.setTimeout(function() { _pingTimer[host] = null; pingOnce(host); }, 1000);
			} else {
				_pingRetry[host] = 0;
				document.querySelectorAll(sel).forEach(function(c) { c.classList.remove('ping-busy'); });
				pingDots(host, false);
				return;
			}
			document.querySelectorAll(sel).forEach(function(c) { c.classList.add('ping-busy'); });
			pingDots(host, true);
			npFitRow();
			return;
		}
		_pingRetry[host] = 0;
		if (_pingTimer[host]) { window.clearTimeout(_pingTimer[host]); _pingTimer[host] = null; }
		var prev = (_pingState[host] && _pingState[host].ok && _pingState[host].ms != null)
			? _pingState[host].ms : 0;
		var trace = (_pingState[host] && _pingState[host].trace) || [];
		var stamps = (_pingState[host] && _pingState[host].stamps) || [];
		if (j.ok && j.ms != null && isFinite(j.ms) && +j.ms >= 0) {
			trace.push(+j.ms);
			stamps.push(Date.now() / 1000);
			if (trace.length > 30) { trace.shift(); stamps.shift(); }
		}
		_pingState[host] = { done: true, ok: !!j.ok, ms: (j.ms != null ? j.ms : null), trace: trace, stamps: stamps,
		                     why: j.why || null, ip: j.ip || null };
		document.querySelectorAll(sel).forEach(function(c) { c.classList.remove('ping-busy'); });
		updatePingCard(host);
		// Record only finished checks, never RPC errors, busy or stale replies.
		// Leave the successful-sample trace and its reset on failover intact.
		if (tap && tap === _pingTap && (j.ok === 0 || j.ok === false ||
		    (j.ok && j.ms != null && isFinite(j.ms) && +j.ms >= 0))) {
			// Cached results predating the running test do not measure load.
			var run = loaded && loaded === _stRun && _st.phase === 'running' && !_st.stopping &&
				Date.now()/1000 - (+j.age || 0) - 1 >= _st.started ? loaded : 0;
			tap(host, j.ok ? +j.ms : -1, j.sample, j.age, _pingUplink, run);
		}
		document.querySelectorAll(sel + ' .netpri-svcdot').forEach(function(d) {
			d.classList.remove('ping-flash');
			void d.offsetWidth;
			d.classList.add('ping-flash');
			window.setTimeout(function() { d.classList.remove('ping-flash'); }, 800);
		});
		if (j.ok && j.ms != null && prev) { animatePingMs(host, prev, j.ms); }
	});
}
var _pingTap;
var _npExtipSub = null;
var _npPolls = [];
function _npPollAdd(fn, n) {
	var tick = function() { return document.hidden ? Promise.resolve() : fn(); };
	_npPolls.push(tick); poll.add(tick, n);
}
function resetPings() {
	_pingGeneration++;
	Object.keys(_pingTimer).forEach(function(host) { window.clearTimeout(_pingTimer[host]); });
	Object.keys(_pingAnim).forEach(function(host) {
		if (_pingAnim[host]) { window.cancelAnimationFrame(_pingAnim[host]); }
	});
	_pingTimer = {}; _pingRetry = {}; _pingBusy = {}; _pingState = {}; _pingAnim = {};
}
function pingUplink(active) {
	if (_pingUplink === active) { return; }
	var initial = _pingUplink === undefined;
	_pingUplink = active;
	if (initial) { return; }
	resetPings();
	if (active) { Object.keys(_pingPolls).forEach(pingOnce); }
}
function _npPollsStop() {
	_pingTap = null;
	_npPolls.forEach(function(fn) { poll.remove(fn); });
	_npPolls = [];
	resetPings();
	_pingUplink = undefined;
	_svcAgg.started = false;
	_pingPolls = {};
}
var _pingPolls = {};
function pingInit() {
	_pingWidgets.forEach(function(w) {
		var n = parseInt(w.mode, 10);
		if (isNaN(n) || n <= 0 || _pingPolls[w.host]) { return; }
		_pingPolls[w.host] = true;
		pingOnce(w.host);
		(function(h) { _npPollAdd(function() { return pingOnce(h); }, n); })(w.host);
	});
}

var SVC_KNOWN = {
	zapret: { name: 'Zapret', glyph: '☢️', port: 7681 },
	zerotier: { name: 'ZeroTier', img: 'zt.png' }
};
if (L.env.desktop) {
	SVC_KNOWN.ssclash = { name: 'SSClash-Go', icon: SSCLASH_ICON };
	SVC_KNOWN.clash = { name: 'SSClash', icon: SSCLASH_ICON };
	SVC_KNOWN.nikki = { name: 'Nikki', icon: NIKKI_ICON };
}
function isDarkUI(el) {
	var c = getComputedStyle(el || document.body).color;
	var m = String(c).match(/(\d+)[,\s]+(\d+)[,\s]+(\d+)/);
	if (!m) { return false; }
	return (0.2126 * (+m[1]) + 0.7152 * (+m[2]) + 0.0722 * (+m[3])) > 128;
}

function svcRankEl(icon, port) {
	var mode = port && port.tgBackdrop;
	if (mode === 'num') { return rankEl(port.tgIndex, null, 'num'); }
	if ((mode || _netpriRank) !== 'icon') { return ''; }
	if (!icon || typeof icon.cloneNode !== 'function') { return ''; }
	return E('span', { 'class': 'netpri-rank netpri-rank-bg', 'aria-hidden': 'true' },
		[ icon.cloneNode(true) ]);
}

function svcName(service) { return (SVC_KNOWN[service] && SVC_KNOWN[service].name) || service; }
function svcIcon(service) {
	var k = SVC_KNOWN[service];
	if (k && k.icon) {
		var icon = E('span', { 'class': 'netpri-ssclash-ic' });
		icon.innerHTML = k.icon;
		return icon;
	}
	if (k && k.img) {
		return E('img', { 'class': 'netpri-ic', 'src': mutil.icon('icons/5gmodem/' + k.img),
			'width': 16, 'height': 16, 'alt': '' });
	}
	if (k && k.glyph) {
		return E('span', { 'class': 'netpri-pingbadge' + (k.color ? '' : ' custom'),
			'style': k.color ? ('background:' + k.color) : null }, k.glyph);
	}
	return E('span', { 'class': 'netpri-pingbadge custom' }, '🔧');
}
function _sDot(r) { return (r === undefined) ? 'unknown' : (r.running ? 'on' : 'off'); }
function _sTop(r) { return (r && r.version) ? ('v' + r.version) : _('Service'); }
function _sBottom(r) {
	if (r === undefined) { return '—'; }
	if (r.ip) { return r.ip; }
	return r.running ? _('running') : _('stopped');
}
function svcCard(service, port) {
	var r = _svcState[service];
	var k = SVC_KNOWN[service];
	var panel = L.env.desktop && _svcToKind[service];
	var dot = E('span', { 'class': 'netpri-svcdot ' + _sDot(r),
		'title': (r === undefined) ? service : (r.running ? _('%s is running').format(service) : _('%s is stopped').format(service)) });
	var attrs = {
		'class': 'btn cbi-button netpri-btn netpri-status', 'data-svc': service,
		'data-wkey': 's:' + service,
		'data-tooltip': (r && r.ip) ? _('%s address of this router: %s').format(svcName(service), r.ip)
			: ((panel || (k && k.port)) ? _('Open %s').format(svcName(service)) : service)
	};
	if (panel || (k && k.port)) {
		attrs['click'] = function(ev) {
			ev.preventDefault();
			var url = panel ? panelUrl(panel, _svcState[service] || {}) :
				'//' + window.location.hostname + ':' + k.port + '/';
			window.open(url, '_blank', 'noopener');
		};
	} else {
		attrs['click'] = function(ev) { ev.preventDefault(); };
	}
	var sic = svcIcon(service);
	return E('button', attrs, [
		svcRankEl(sic, port),
		E('span', { 'class': 'netpri-sub' + (r && r.version ? '' : ' tg-svc-duplicate') }, [ String(_sTop(r)) ]),
		E('span', { 'class': 'netpri-name' }, [ dot, sic, E('span', {}, [ svcName(service) ]) ]),
		E('span', { 'class': 'netpri-ip' }, [ String(_sBottom(r)) ])
	]);
}
function updateSvcCard(service) {
	var r = _svcState[service], sel = '.netpri-status[data-svc="' + _npCssEsc(service) + '"]';
	document.querySelectorAll(sel + ' .netpri-svcdot').forEach(function(d) {
		d.classList.remove('on', 'off', 'unknown'); d.classList.add(_sDot(r));
	});
	document.querySelectorAll(sel + ' .netpri-sub').forEach(function(el) {
		el.textContent = _sTop(r);
		el.classList.toggle('tg-svc-duplicate', !(r && r.version));
	});
	document.querySelectorAll(sel + ' .netpri-ip').forEach(function(el) { el.textContent = _sBottom(r); });
	npFitRow();
}
var _svcAgg = { services: [], kinds: [], started: false };
function _svcAggTick() {
	var requestedAt = Date.now();
	if (!_svcAgg.services.length && !_svcAgg.kinds.length) { return Promise.resolve(); }
	/* '-' = empty list, see docs/subsystems/internet-priority.md#svcall-empty-list */
	return L.resolveDefault(fs.exec_direct(BIN, [ 'svcall', _svcAgg.services.join(',') || '-', _svcAgg.kinds.join(',') || '-' ]), '').then(function(out) {
		var j; try { j = JSON.parse(out || '{}'); } catch (e) { return; }
		_svcAgg.services.forEach(function(svc) {
			var r = (j.svc || {})[svc] || {};
			_svcState[svc] = { running: !!r.running, version: r.version || '', ip: r.ip || '',
				port: r.port, scheme: r.scheme };
			updateSvcCard(svc);
		});
		_svcAgg.kinds.forEach(function(kind) {
			var r = (j.ssc || {})[kind];
			if (!r || typeof r.running !== 'number' || _ssc[kind].dispatching ||
				(_ssc[kind].switchStarted || 0) > requestedAt) { return; }
			var finished = _ssc[kind].switching && !r.switching;
			_ssc[kind].switching = !!r.switching;
			_ssc[kind].running = !!r.running;
			if (finished) {
				sscLoadProfiles(kind).catch(function() { sscRefreshLabels(kind); });
				if (r.result && r.result.error) {
					ui.addNotification(null, E('p', sscProfileError(r.result.error)), 'error');
				}
			}
			sscCache(kind);
			updateSscDot(kind);
		});
	});
}
// several init paths register at once: run one svcall for all of them
var _svcAggKickT = null;
function _svcAggKick() {
	if (_svcAggKickT) { return; }
	_svcAggKickT = window.setTimeout(function() { _svcAggKickT = null; _svcAggTick(); }, 0);
}
function _svcAggStart() {
	if (_svcAgg.started) { return; }
	_svcAgg.started = true;
	_npPollAdd(_svcAggTick, 5);
}
function svcStatusInit(services) {
	services = (services || []).filter(function(s) {
		return s && !sscKindForSvc(s) && _svcAgg.services.indexOf(s) < 0;
	});
	if (!services.length) { return; }
	_svcAgg.services = _svcAgg.services.concat(services);
	_svcAggKick();
	_svcAggStart();
}

function sscState(st) {
	if (st.switching) { return _('Restarting…'); }
	return st.running == null ? '—' : (st.running ? _('running') : _('stopped'));
}
function sscPaintDot(dot, st, name) {
	dot.classList.remove('on', 'off', 'unknown');
	dot.classList.add(st.running == null ? 'unknown' : (st.running ? 'on' : 'off'));
	dot.title = st.switching ? _('Service is restarting…') :
		st.running == null ? _('No data') : (st.running ? _('%s is running') : _('%s is stopped')).format(name);
	dot.style.background = st.switching ? '#d29922' : '';
	dot.style.boxShadow = st.switching ? '0 0 5px 1px rgba(210,153,34,.85)' : '';
	dot.style.animation = st.switching ? 'dot-breathe 1.1s ease-in-out infinite' : '';
}
function updateSscDot(kind) {
	var st = _ssc[kind];
	var nm = (PANEL_BRAND[kind] || PANEL_BRAND.go).name;
	document.querySelectorAll('.netpri-ssclash[data-ssckind="' + kind + '"] .netpri-svcdot').forEach(function(d) {
		sscPaintDot(d, st, nm);
	});
	document.querySelectorAll('.netpri-ssclash[data-ssckind="' + kind + '"] .tg-svc-state').forEach(function(el) {
		el.textContent = sscState(st);
	});
	if (st.switching) { sscRefreshLabels(kind); }
}
function ssclashStatusInit(kind) {
	if (_svcAgg.kinds.indexOf(kind) >= 0) { return; }
	_svcAgg.kinds.push(kind);
	_svcAggKick();
	_svcAggStart();
}

function stInit() {
	var run = _stRun;
	L.resolveDefault(fs.exec_direct(SPEEDBIN, [ 'status' ]), '').then(function(out) {
		if (run !== _stRun) { return; }
		if (out) { _st.lastStatusRaw = out; }
		var j = {}; try { j = JSON.parse(out || '{}'); } catch (e) {}
		if (j.service) { _st.service = j.service; }
		if (j.running && _st.phase !== 'running') {
			_stRun++;
			_st.started = Date.now()/1000;
			_st.phase = 'running'; _st.hasData = false; _st.elapsed = null; _st.bytePercent = 0;
			_st.upPhase = (j.phase === 'up');
			_renderedKey = ''; _liveDisplay = 0;
			refreshStCard(); stProgStart();
			stPoll();
			return;
		}
		if (j.ok && _st.phase === 'idle') { _st.phase = 'done'; _st.down = j.down_mbps; _st.up = (j.up_mbps != null ? j.up_mbps : null); _st.upErr = j.up_error || ''; _st.ip = j.pub_ip || ''; _st.cc = j.cc || ''; }
		patchStCard();
	});
}

var _hfo = null;

var _npEmptyStreak = 0;
var _npLast = [];
var _npRequest = 0, _npReply = 0;
var _npRecheck = null;

function loadList() {
	var request = ++_npRequest;
	return L.resolveDefault(fs.exec_direct(BIN, [ 'list' ]), '').then(function(out) {
		if (request < _npReply) { return _npLast; }
		_npReply = request;
		var arr = [], ok = false;
		try { arr = JSON.parse(out || ''); ok = Array.isArray(arr); } catch (e) {}
		arr = Array.isArray(arr) ? arr : [];
		var visibility = arr.find(function(o) { return o && o.visibility === true; });
		arr = arr.filter(function(o) {
			if (o && o.visibility === true) { return false; }
			if (o && o.event != null) { _hfo = (String(o.failover) === '1'); return false; }
			return true;
		});
		arr._hiddenActive = visibility ? visibility.hidden_active : '';
		arr._ok = ok;
		arr._readAt = Date.now();
		if (arr.length || visibility) {
			_npEmptyStreak = 0;
			_npLast = arr;
		} else if (ok) {
			_npEmptyStreak++;
			if (_npEmptyStreak >= 2) { _npLast = arr; }
			else if (_npRecheck) { window.setTimeout(_npRecheck, 3000); }
		}
		arr._visibility = !!visibility;
		return arr;
	});
}

function lastList() { return _npLast; }

// Linux probes run asynchronously. Read the cached result before the next
// regular 15 s poll. Bound the retries when probing is unavailable.
function desktopHealthCheck(refresh) {
	var timer = null, attempt = 0, delays = [800, 2000, 4000];
	return function(list) {
		if (!list || !list.some(function(row) { return row.has_route && row.health === 'unknown'; })) {
			if (timer !== null) { window.clearTimeout(timer); }
			timer = null;
			attempt = 0;
		} else if (timer === null && attempt < delays.length) {
			timer = window.setTimeout(function() {
				timer = null;
				refresh();
			}, delays[attempt++]);
		}
	};
}

function activeIface(list) {
	var lv = null;
	list.forEach(function(o) { if (o.live) { lv = o.iface; } });
	if (lv) { return lv; }
	var best = null, bm = Infinity, bip = false;
	list.forEach(function(o) {
		if (o.manual || o.nozone || o.health === 'gone' || (!o.ip && !o.has_route)) { return; }
		var m = parseInt(o.metric, 10); if (isNaN(m)) { m = 0; }
		var hip = !!o.ip;
		if (m < bm || (m === bm && hip && !bip)) { bm = m; best = o.iface; bip = hip; }
	});
	return best;
}

function typeIcon(o) {
	if (o.type === 'modem') {
		var oi = mutil.operatorIcon(o.label, o.operator_plmn);
		return E('img', {
			'class': 'netpri-ic', 'src': mutil.icon('icons/5gmodem/' + (oi ? oi : 'op-sim') + '.svg'),
			'width': 16, 'height': 16, 'alt': ''
		});
	}
	var f = (o.type === 'wifi') ? 'cwifi.svg'
	      : (o.type === 'wan')  ? 'cwan.svg'
	      : null;
	if (!f) { return null; }
	return E('img', {
		'class': 'netpri-ic', 'src': mutil.icon('icons/5gmodem/' + f),
		'width': 16, 'height': 16, 'alt': ''
	});
}

function chevron() {
	var s = E('span', { 'class': 'netpri-chevron' });
	s.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor">' +
		'<path d="M7 10l5 5 5-5z"/></svg>';
	return s;
}

function rankEl(idx, o, rank) {
	if (rank == null) { rank = _netpriRank; }
	if (rank === 'icon') {
		var src = null;
		if (o && o.type === 'modem') {
			var oi = mutil.operatorIcon(o.label, o.operator_plmn);
			src = mutil.icon('icons/5gmodem/' + (oi ? oi : 'op-sim') + '.svg');
		} else if (o && o.type === 'wifi') {
			src = mutil.icon('icons/5gmodem/cwifi.svg');
		} else if (o && o.type === 'wan') {
			src = mutil.icon('icons/5gmodem/cwan.svg');
		}
		if (!src) { return ''; }
		return E('img', { 'class': 'netpri-rank netpri-rank-ic', 'src': src,
			'alt': '', 'aria-hidden': 'true' });
	}
	if (rank !== 'num') { return ''; }
	var sp = E('span', { 'class': 'netpri-rank', 'aria-hidden': 'true' }, String(idx + 1));
	_rankFit(sp);
	return sp;
}

function _rankFit(sp) {
	var gaps = function(card) {
		var cs = getComputedStyle(sp);
		var ctx = _rankFit._cv || (_rankFit._cv = document.createElement('canvas').getContext('2d'));
		ctx.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
		var m = ctx.measureText(sp.textContent);
		if (!m || !m.actualBoundingBoxAscent) { return null; }
		var rr = sp.getBoundingClientRect(), cr = card.getBoundingClientRect();
		var baseline = (rr.height - (m.fontBoundingBoxAscent + m.fontBoundingBoxDescent)) / 2
			+ m.fontBoundingBoxAscent;
		return {
			fs: parseFloat(cs.fontSize),
			glyph: m.actualBoundingBoxAscent + m.actualBoundingBoxDescent,
			top: (rr.top - cr.top) + baseline - m.actualBoundingBoxAscent,
			bot: cr.height - ((rr.top - cr.top) + baseline + m.actualBoundingBoxDescent)
		};
	};
	var step2 = function() {
		if (!sp.isConnected) { return; }
		var card = sp.closest('.netpri-btn');
		var g = card && gaps(card);
		if (!g) { return; }
		var want = (g.top + g.bot) / 2;
		sp.style.top = ((parseFloat(getComputedStyle(sp).top) || 0) - (g.top - want)) + 'px';
	};
	var step1 = function() {
		if (!sp.isConnected) { return; }
		var card = sp.closest('.netpri-btn');
		var g = card && gaps(card);
		if (!g) { return; }
		sp.style.lineHeight = '1';
		sp.style.fontSize = (g.fs * card.clientHeight / g.glyph) + 'px';
		window.requestAnimationFrame(step2);
	};
	window.requestAnimationFrame(step1);
	if (document.fonts && document.fonts.ready) { document.fonts.ready.then(function() { window.requestAnimationFrame(step1); }); }
}

function nameEl(o) {
	var txt = o.label || o.iface;
	var ic = typeIcon(o);
	if (o.type === 'wifi' && txt !== o.iface && txt !== 'Wi-Fi') {
		return E('span', { 'class': 'netpri-name' }, [ ic, E('span', { 'class': 'netpri-private-name' }, [ txt ]) ]);
	}
	if (ic) { return E('span', { 'class': 'netpri-name' }, [ ic, E('span', {}, [ txt ]) ]); }
	return E('span', { 'class': 'netpri-name' }, [ txt ]);
}

var _npDrag = null;
var _npApplying = false;

// Browsers may or may not emit a click after a drop. Only suppress that
// gesture in this row. A new press or a keyboard click always works.
function _npGuardDrop(row, pid) {
	function clear() {
		row.removeEventListener('pointerdown', clear, true);
		row.removeEventListener('click', suppress, true);
		window.clearTimeout(timer);
	}
	function suppress(ev) {
		if (!ev.detail || (ev.pointerId > 0 && ev.pointerId !== pid)) { return; }
		clear();
		ev.preventDefault();
		ev.stopPropagation();
	}
	var timer = window.setTimeout(clear, 600);
	row.addEventListener('pointerdown', clear, true);
	row.addEventListener('click', suppress, true);
}

function _npCards(row, attr) {
	return Array.prototype.slice.call(row.children).filter(function(c) {
		return c.nodeType === 1 && c.classList.contains('netpri-btn') && c.hasAttribute(attr);
	});
}

function _npIfaceCards(row) { return _npCards(row, 'data-iface'); }
function _npWidgetCards(row) { return _npCards(row, 'data-wkey'); }

function _npDragAttr() { return (_npDrag && _npDrag.attr) ? _npDrag.attr : 'data-iface'; }
function _npDragCards(row) { return _npCards(row, _npDragAttr()); }

function _npMakeSlot(w, h) {
	var s = E('div', { 'class': 'netpri-btn netpri-slot' });
	s.style.width = w + 'px'; s.style.height = h + 'px';
	s.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" ' +
		'stroke="currentColor" stroke-width="2" stroke-linecap="round">' +
		'<path d="M12 5v14M5 12h14"/></svg>';
	return s;
}

function _npLayoutPos(c) {
	var r = c.getBoundingClientRect(), tx = 0, ty = 0;
	var tr = getComputedStyle(c).transform;
	if (tr && tr !== 'none') {
		var m = tr.match(/matrix\(([^)]+)\)/);
		if (m) { var q = m[1].split(','); tx = parseFloat(q[4]) || 0; ty = parseFloat(q[5]) || 0; }
		else { var m3 = tr.match(/matrix3d\(([^)]+)\)/); if (m3) { var w = m3[1].split(','); tx = parseFloat(w[12]) || 0; ty = parseFloat(w[13]) || 0; } }
	}
	return { left: r.left - tx, top: r.top - ty };
}

function _npFlip(cards, before) {
	cards.forEach(function(c) {
		var b = before.get(c); if (!b) { return; }
		var now = _npLayoutPos(c);
		var dx = b.left - now.left, dy = b.top - now.top;
		if (Math.abs(dx) < 1 && Math.abs(dy) < 1) { return; }
		c.style.transition = 'none';
		c.style.transform = 'translate(' + dx + 'px,' + dy + 'px)';
		requestAnimationFrame(function() {
			c.style.transition = 'transform .18s ease';
			c.style.transform = '';
		});
	});
}

function _npFixRightStart(row) {
	Array.prototype.slice.call(row.querySelectorAll('.netpri-rightstart'))
		.forEach(function(c) { c.classList.remove('netpri-rightstart'); });
	var slot = (_npDrag && _npDrag.attr === 'data-wkey') ? _npDrag.slot : null;
	var lifted = (_npDrag && _npDrag.active) ? _npDrag.card : null;
	var w = Array.prototype.slice.call(row.children).filter(function(c) {
		if (c.nodeType !== 1 || c === lifted) { return false; }
		return c === slot || (c.classList.contains('netpri-btn') && c.hasAttribute('data-wkey'));
	});
	if (w.length) { w[0].classList.add('netpri-rightstart'); }
}

function _npReposition(clientX, clientY) {
	var d = _npDrag; if (!d || !d.slot) { return; }
	var row = d.row, slot = d.slot;
	var cards = _npDragCards(row).filter(function(c) { return c !== d.card; });
	var idx = cards.length;
	for (var i = 0; i < cards.length; i++) {
		var p = _npLayoutPos(cards[i]), ow = cards[i].offsetWidth, oh = cards[i].offsetHeight;
		if (clientY < p.top) { idx = i; break; }
		if (clientY < p.top + oh && clientX < p.left + ow / 2) { idx = i; break; }
	}
	if (idx === d.lastIndex) { return; }
	d.lastIndex = idx;
	var before = new Map(); cards.forEach(function(c) { before.set(c, _npLayoutPos(c)); });
	var refBefore = cards[idx] || null;
	if (refBefore) { row.insertBefore(slot, refBefore); }
	else if (cards.length) { row.insertBefore(slot, cards[cards.length - 1].nextSibling); }
	else { row.appendChild(slot); }
	_npFlip(cards, before);
	_npFixRightStart(row);
}

function _npBeginDrag() {
	var d = _npDrag, card = d.card;
	var r = card.getBoundingClientRect();
	d.slot = _npMakeSlot(r.width, r.height);
	card.parentNode.insertBefore(d.slot, card);
	card.style.position = 'fixed';
	card.style.left = r.left + 'px'; card.style.top = r.top + 'px';
	card.style.width = r.width + 'px'; card.style.height = r.height + 'px';
	card.style.margin = '0'; card.style.zIndex = '1000'; card.style.pointerEvents = 'none';
	card.classList.add('netpri-lift');
	document.body.style.userSelect = 'none';
	d.active = true;
	_npFixRightStart(d.row);
}

function _npMove(ev) {
	var d = _npDrag; if (!d || d.pid !== ev.pointerId) { return; }
	var dx = ev.clientX - d.startX, dy = ev.clientY - d.startY;
	if (!d.active) {
		var threshold = d.attr === 'data-wkey' ? (ev.pointerType === 'touch' ? 12 : 10) : 5;
		if (Math.abs(dx) < threshold && Math.abs(dy) < threshold) { return; }
		_npBeginDrag();
	}
	ev.preventDefault();
	d.card.style.transform = 'translate(' + dx + 'px,' + dy + 'px) scale(1.03)';
	_npReposition(ev.clientX, ev.clientY);
}

function _npTeardown() {
	var d = _npDrag; if (!d) { return null; }
	_npDrag = null;
	document.removeEventListener('pointermove', _npMove, true);
	document.removeEventListener('pointerup', _npEnd, true);
	document.removeEventListener('pointercancel', _npEnd, true);
	try { d.card.releasePointerCapture(d.pid); } catch (e) {}
	document.body.style.userSelect = '';
	if (d.active) {
		var card = d.card;
		card.classList.remove('netpri-lift');
		[ 'position','left','top','width','height','margin','zIndex','pointerEvents','transform' ]
			.forEach(function(k) { card.style[k] = ''; });
		if (d.slot && d.slot.parentNode) { d.slot.parentNode.insertBefore(card, d.slot); d.slot.parentNode.removeChild(d.slot); }
		_npCards(d.row, d.attr).forEach(function(c) { c.style.transition = ''; c.style.transform = ''; });
		_npFixRightStart(d.row);
		if (d.row.classList.contains('tg-route-flow')) { npArrows(d.row); }
	}
	return d;
}

function reportPriorityResult(res) {
	var reply = {};
	try { reply = JSON.parse(res.stdout || '{}') || {}; } catch (e) {}
	if (res.code === 0 && !reply.error && reply.switched !== false) { return; }
	var msg = reply.saved && reply.switched === false
		? _('Priority saved, but the switch could not be confirmed.')
		: L.env.desktop && res.stderr ? res.stderr : _('Could not switch to the selected interface.');
	ui.addNotification(null, E('p', [ msg ]), 'error');
}

function _npEnd(ev) {
	var d = _npDrag; if (!d || (ev && d.pid !== ev.pointerId)) { return; }
	var active = d.active, row = d.row, commit = d.commit, attr = d.attr || 'data-iface';
	_npTeardown();
	if (!active) { return; }
	if (ev && (ev.type === 'pointercancel' || ev.type === 'lostpointercapture')) {
		if (d.card.parentNode === row) {
			row.insertBefore(d.card, d.next && d.next.parentNode === row ? d.next : null);
			_npFixRightStart(row);
		}
		return;
	}
	_npGuardDrop(row, d.pid);
	if (attr === 'data-wkey') {
		var wkeys = _npWidgetCards(row).map(function(c) { return c.getAttribute('data-wkey'); });
		_widgetOrder = wkeys.slice();
		try { uci.unload('5gmodem'); } catch (e) {}
		_npApplying = true;
		var _wDone = function() { _npApplying = false; };
		setTimeout(_wDone, 4000);
		L.resolveDefault(fs.exec(BIN, [ 'worder' ].concat(wkeys)), {}).then(_wDone, _wDone);
		return;
	}
	var _cards = _npIfaceCards(row);
	var order = _cards.map(function(c) { return c.getAttribute('data-iface'); });
	_npApplying = true;
	var _npDone = function() { _npApplying = false; };
	setTimeout(_npDone, 4000);
	L.resolveDefault(fs.exec(BIN, [ 'order' ].concat(order)), {}).then(function(res) {
		reportPriorityResult(res);
		loadList().then(function(l2) { if (commit) { commit(l2); } _npDone(); });
	}, _npDone);
}

function _npEnableReorder(row, commit, attr) {
	var _attr = attr || 'data-iface';
	_npCards(row, _attr).forEach(function(card) {
		card.addEventListener('dragstart', function(ev) { ev.preventDefault(); });
		card.addEventListener('pointerdown', function(ev) {
			if (ev.button !== 0) { return; }
			if (card.hasAttribute('data-priority') && ev.target.closest('.netpri-ip')) { return; }
			if (_npDrag && !ev.isPrimary && _npDrag.pid !== ev.pointerId) { return; }
			if (_npDrag) { _npTeardown(); }
			_npDrag = { card: card, row: row, startX: ev.clientX, startY: ev.clientY, next: card.nextSibling,
			            active: false, commit: commit, pid: ev.pointerId, lastIndex: -1,
			            attr: _attr };
			try { card.setPointerCapture(ev.pointerId); } catch (e) {}
			document.addEventListener('pointermove', _npMove, true);
			document.addEventListener('pointerup', _npEnd, true);
			document.addEventListener('pointercancel', _npEnd, true);
		});
		card.addEventListener('lostpointercapture', function(ev) {
			if (_npDrag && _npDrag.card === card) { _npEnd(ev); }
		});
	});
}

function localOnlyHint() {
	return _('This computer does not use this interface to access the Internet.');
}

function visibilityCards(choices, uplinks, rank) {
	var knownProto = { wireguard: 'WireGuard', amneziawg: 'AmneziaWG', qmi: 'QMI', mbim: 'MBIM',
		modemmanager: 'ModemManager', dhcp: 'DHCP', pppoe: 'PPPoE', ncm: 'NCM', ccmni: 'CCMNI' };
	var cards = choices.map(function(o, idx) {
		var live = L.env.desktop ? o : uplinks.find(function(link) { return link.iface === o.iface; });
		var type = live ? live.type : /^(qmi|mbim|ncm|modemmanager|ccmni|3g)$/.test(o.proto) ? 'modem'
			: /^wwan/.test(o.iface) ? 'wifi' : /^wan/.test(o.iface) ? 'wan' : 'other';
		var input = E('input', { 'type': 'checkbox', 'class': 'netpri-visibility-check',
			'aria-label': o.iface });
		input.checked = o.visible;
		var proto = knownProto[o.proto] || o.proto;
		var card = { iface: o.iface, type: type, operator_plmn: live && live.operator_plmn,
			label: live && live.label && live.label !== o.iface ? live.label : (proto || o.iface) };
		return { iface: o.iface, input: input, row: E('label', {
			'class': 'btn cbi-button netpri-btn netpri-visibility-item' + (live && live.live ? ' active' : '')
		}, [
			rankEl(idx, card, rank),
			E('span', { 'class': 'netpri-visibility-preview' }, [
				E('span', { 'class': 'netpri-sub' }, [ o.iface ]),
				nameEl(card)
			].concat(L.env.desktop && !o.has_route
				? [ E('span', { 'class': 'netpri-sub', 'data-tooltip': localOnlyHint() }, _('Local network only')) ] : [])),
			E('span', { 'class': 'netpri-visibility-control' }, [ input ])
		]) };
	});
	return cards;
}

function visibilityField(cards) {
	return cards.length ? E('fieldset', { 'class': 'netpribar netpri-visibility' + (isDarkUI(document.body) ? ' netpri-dark' : '') }, [
		E('legend', {}, [ _('Interface cards') ]),
		E('div', { 'class': 'netpri-visibility-list' }, cards.map(function(o) { return o.row; }))
	]) : '';
}

function healthModal(redraw) {
	var desktop = L.env.desktop && window.webkit && window.webkit.messageHandlers.desktopRouteSettings;
	if (desktop) { desktop.postMessage('open'); return; }
	Promise.all([ healthform.load(), fs.exec_direct(BIN, [ 'visibility' ]) ]).then(function(res) {
		var d = res[0], choices = JSON.parse(res[1]);
		var hf = L.env.desktop ? { node: E('div') } : healthform.build(d.conf, d.uplinks);
		var watchdogDirty = false;
		[ 'change', 'widget-change', 'cbi-dynlist-change' ].forEach(function(event) {
			hf.node.addEventListener(event, function() { watchdogDirty = true; });
		});
		var cards = visibilityCards(choices, d.uplinks);
		ui.showModal(_('Internet priority'), [
			visibilityField(cards),
			hf.node,
			E('div', { 'class': 'right' }, [
				E('button', { 'class': 'btn cbi-button cbi-button-neutral', 'click': ui.hideModal }, _('Cancel')),
				' ',
				E('button', { 'class': 'btn cbi-button cbi-button-action important', 'click': function(ev) {
					var button = ev.currentTarget;
					button.disabled = true;
					var hidden = cards.filter(function(o) { return !o.input.checked; }).map(function(o) { return o.iface; });
					(watchdogDirty ? hf.save() : Promise.resolve()).then(function() {
						return fs.exec(BIN, [ 'setvisibility' ].concat(hidden));
					}).then(function(reply) {
						if (!reply || reply.code) { throw new Error(_('Could not save the settings.')); }
						_npLast = [];
						_npReply = ++_npRequest;
						return loadList();
					}).then(function(list) {
						redraw(list);
						ui.hideModal();
					}).catch(function(e) {
						ui.addNotification(null, E('p', [ String(e.message || e) ]), 'error');
						button.disabled = false;
					});
				} }, _('Save'))
			])
		], 'hw-modal');
		var _hwSec = document.querySelector('.tg-db-modular .tg-db-strip:not(:empty)') ||
			document.querySelector('.tg-db-modular .tg-db-grid') ||
			document.querySelector('.netpribar') || document.querySelector('.cbi-section');
		var _hwMd = document.querySelector('#modal_overlay .modal') || document.querySelector('.modal');
		if (_hwSec && _hwMd) {
			var _hwW = Math.round(_hwSec.getBoundingClientRect().width) + 'px';
			_hwMd.style.setProperty('max-width', _hwW, 'important');
			_hwMd.style.setProperty('width', _hwW, 'important');
		}
	}).catch(function() {
		ui.addNotification(null, E('p', [ _('Could not load the settings.') ]), 'error');
	});
}

function priorityAddress(o, active) {
	var ex = extip.state(o.iface);
	if (!ex.ip && o.iface === active) { ex = extip.state(''); }
	if (!extip.flags().inNetpri || !ex.ip) { return { text: o.ip }; }
	return { text: extip.withFlag(ex.ip, ex.cc), tip: _('External address via %s. Interface address: %s')
		.format(ex.src || '?', o.ip || '-') };
}

var _routeObserver;
function buildBar(list, redraw, targets) {
	if (_routeObserver) { _routeObserver.disconnect(); }
	var active = list._hiddenActive ? null : activeIface(L.env.desktop ? list.filter(function(o) {
		return o.has_route;
	}) : list);
	if (list._ok) { pingUplink(list._hiddenActive || active || null); }
	var _sorted = (_widgets.netpri ? list.slice() : []).sort(function(a, b) {
		if (L.env.desktop && a.has_route !== b.has_route) { return a.has_route ? -1 : 1; }
		var da = (a.health === 'down' || a.health === 'gone') ? 1 : 0;
		var db = (b.health === 'down' || b.health === 'gone') ? 1 : 0;
		if (da !== db) { return da - db; }
		var ma = parseInt(a.metric, 10); if (isNaN(ma)) { ma = 999; }
		var mb = parseInt(b.metric, 10); if (isNaN(mb)) { mb = 999; }
		if (ma !== mb) { return ma - mb; }
		return (b.ip ? 1 : 0) - (a.ip ? 1 : 0);
	});
	var noRoutes = 0;
	var compact = targets && targets.route && targets.route.tgCompact;
	var rankMode = targets && targets.route && targets.route.tgBackdrop;
	var btns = _sorted.map(function(o, _rank) {
		var isA = (o.iface === active);
		var isGone = (o.health === 'gone');
		var isOrphan = !!o.nozone;
		var readOnly = L.env.desktop && !o.route_editable;
		var noRoute = L.env.desktop && !o.has_route;
		return E('button', {
			'class': 'btn cbi-button netpri-btn tg-uplink' + (isGone ? ' netpri-slot netpri-gone' : (isOrphan ? ' netpri-slot' : (isA ? ' active' : ''))),
			'data-priority': compact ? String(_rank + 1) : null,
			'data-iface': readOnly ? null : o.iface,
			'aria-disabled': readOnly ? 'true' : null,
			'data-tooltip': noRoute ? localOnlyHint() : isOrphan
				? _('This Wi-Fi uplink is not in the wan firewall zone - click to add it and make it usable')
				: (o.iface + (o.metric != null ? (' · metric ' + o.metric) : '')),
			'click': function(ev) {
				// On touch the dot reveals the existing, privacy-aware address.
				// Only the interface name or card body can change priority.
				if (compact && ev.target.closest('.netpri-ip')) {
					ev.stopPropagation();
					ev.currentTarget.classList.toggle('tg-show-address');
					return;
				}
				if (readOnly) { return; }
				var ifc = ev.currentTarget.getAttribute('data-iface');
				if (isOrphan) {
					_npApplying = true;
					var _azDone = function() { _npApplying = false; };
					setTimeout(_azDone, 4000);
					L.resolveDefault(fs.exec(BIN, [ 'adoptzone', ifc ]), {}).then(function() {
						loadList().then(function(l2) { redraw(l2); _azDone(); }, _azDone);
					}, _azDone);
					return;
				}
				if (ifc === active) { return; }
				if (o.manual && !window.confirm(_('Use only manually') + ': ' + ifc + '?')) { return; }
				var order = [ ifc ].concat(_sorted.filter(function(o) { return o.iface !== ifc && (!L.env.desktop || o.route_editable); }).map(function(o) { return o.iface; }));
				_npApplying = true;
				var _done = function() { _npApplying = false; };
				setTimeout(_done, 4000);
				L.resolveDefault(fs.exec(BIN, [ 'order', '--select' ].concat(order)), {}).then(function(res) {
					reportPriorityResult(res);
					loadList().then(function(l2) { redraw(l2); _done(); });
				}, _done);
			}
		}, (function() {
			if (isGone) {
				return [
					rankEl(_rank, o, rankMode),
					E('span', { 'class': 'netpri-sub' + (o.sub_alias ? ' tg-private-field' : '') }, [ o.sub || o.iface ]),
					E('span', { 'class': 'netpri-name' }, [ o.iface ]),
					E('span', { 'class': 'netpri-ip empty' }, '***.***.***.***'),
					E('span', { 'class': 'netpri-skelov' }, [
						E('span', { 'class': 'tgm-skel-bar', 'style': 'width:55%' }),
						E('span', { 'class': 'tgm-skel-bar', 'style': 'width:85%' }),
						E('span', { 'class': 'tgm-skel-bar', 'style': 'width:65%' })
					])
				];
			}
			if (o.health === 'down' && o.healstep) {
				var ladders = {
					wifi: [
						[ _('Reconnecting'),        'ifdown/ifup' ],
						[ _('Reassociating'),       'REASSOCIATE' ],
						[ _('Restarting the radio'), 'wireless down/up' ],
						[ _('Rebuilding the network'), 'network reload' ]
					],
					hilink: [
						[ _('Reconnecting'),  'ifdown/ifup' ],
						[ _('Rebooting'),     _('modem web API') ],
						[ _('USB power cycle'), 'USB power' ]
					],
					modem: [
						[ _('Reconnecting'),  'ifdown/ifup' ],
						[ _('Rebooting'),     'AT+CFUN=1,1' ],
						[ _('USB power cycle'), 'USB power' ]
					]
				};
				var ladder = ladders[o.healkind] || ladders.modem;
				var step = ladder[o.healstep - 1] || ladder[ladder.length - 1];
				var stepName = step[0], stepCmd = step[1];
				var forTxt = null;
				if (o.healfor != null) {
					forTxt = (o.healfor < 90) ? _('%ds').format(o.healfor)
					                          : _('%dm').format(Math.round(o.healfor / 60));
				}
				return [
					E('span', { 'class': 'netpri-sub' }, [ stepName + (o.healn ? ' (' + o.healn + '/' + o.healmax + ')' : '') ]),
					E('span', { 'class': 'netpri-name' }, [ o.iface ]),
					E('span', { 'class': 'netpri-ip' }, [
						E('span', { 'class': 'netpri-svcdot netpri-health off', 'title': _('No internet on this link') }),
						E('span', {}, (forTxt ? forTxt + ' | ' : '') + stepCmd)
					])
				];
			}
			return [
			rankEl(_rank, o, rankMode),
			E('span', { 'class': 'netpri-sub' + (o.sub_alias && !isOrphan ? ' tg-private-field' : '') },
				[ isOrphan ? _('not in wan zone — click to fix') : (o.sub || o.iface) ]),
			nameEl(o),
			(function() {
				if (noRoute) { noRoutes++; }
				var address = noRoute ? { text: _('Local network only') } : priorityAddress(o, active);
				return E('span', {
					'class': 'netpri-ip' + (address.text ? '' : ' empty'),
					'data-tooltip': address.tip || null
				}, [
					o.health ? E('span', {
						'class': 'netpri-svcdot netpri-health ' +
							(o.health === 'up' ? (o.limited ? 'limited' : 'on') : (o.health === 'down' || o.health === 'gone' ? 'off' : 'unknown')),
						'title': noRoute ? null : (o.health === 'up' && o.limited) ? _('An allowlist may be active')
						       : (o.health === 'up') ? _('Internet is working (%s ms)').format(o.hms)
						       : (o.health === 'down') ? _('No internet on this link')
						       : (o.health === 'gone') ? _('Device is gone')
						       : _('Checking…')
					}) : '',
					E('span', { 'class': noRoute ? 'netpri-no-route' : 'netpri-address' }, [ address.text || '***.***.***.***' ])
				]);
			})()
			];
		})());
	});
	var right = [];
	// Number visible checks in dashboard order. Uplinks always keep their
	// own priority order regardless of where a check is placed.
	var ports = { ping: [], services: [] }, nextIndex = 0;
	if (targets) {
		Object.keys(targets).forEach(function(k) {
			var port = targets[k], tile = port.tgTile;
			if (k !== 'route') { port.tgIndex = nextIndex++; }
			if (tile) { ports[tile.kind][tile.index] = port; }
		});
	}
	if (_widgets.status) { _pingWidgets.forEach(function(w, i) { right.push(pingCard(w, ports.ping[i])); }); }
	if (_widgets.services) {
		effectiveSvcs().forEach(function(svc, i) {
			var _sk = sscKindForSvc(svc);
			if (_sk) { right.push(ssClashBtn(_sk, !!targets, ports.services[i])); }
			else { right.push(svcCard(svc, ports.services[i])); }
		});
	}
	if (_widgets.speedtest) { right.push(stCard(!!targets, targets && targets.speed)); }
	if (!targets && _widgetOrder.length) {
		right.sort(function(a, b) {
			var ia = _widgetOrder.indexOf(a.getAttribute('data-wkey'));
			var ib = _widgetOrder.indexOf(b.getAttribute('data-wkey'));
			if (ia < 0) { ia = 1e6; }
			if (ib < 0) { ib = 1e6; }
			return ia - ib;
		});
	}
	if (!targets) {
		if (right.length) { right[0].classList.add('netpri-rightstart'); }
		btns = btns.concat(right);
	}
	var kids = [];
	if (_widgets.netpri) {
		kids.push(E('div', { 'class': 'netpribar-title' }, [
			E('span', {
				'class': 'netpri-gear',
				'title': _('Internet watchdog settings'),
				'click': function(ev) { ev.stopPropagation(); healthModal(redraw); }
			}, '⚙'),
			_('Internet priority')
		]));
		if (list._hiddenActive) {
			kids.push(E('div', { 'class': 'netpri-hidden-active' }, [
				_('Active interface is hidden: %s').format(list._hiddenActive),
				' ',
				E('a', { 'href': '#', 'click': function(ev) {
					ev.preventDefault();
					healthModal(redraw);
				} }, [ _('Interface cards') ])
			]));
		}
		var carrier = null;
		list.forEach(function(o) { if (o.iface === active) { carrier = o; } });
		if (_hfo === false && carrier && (carrier.health === 'down' || carrier.health === 'gone')) {
			kids.push(E('div', { 'class': 'netpri-warn' }, [
				E('span', { 'class': 'netpri-warn-ic' }, '⚠'),
				_('Traffic goes through %s, and there is no internet on it. Automatic switching to another link is off.').format(carrier.sub || carrier.iface),
				' ',
				E('a', {
					'href': '#',
					'click': function(ev) { ev.preventDefault(); ev.stopPropagation(); healthModal(redraw); }
				}, _('Turn switching on'))
			]));
		}
	}
	function makeBar(items, header, kind) {
		var row = E('div', { 'class': 'netpri-row' + (!targets && _npTwoCol ? ' netpri-2col' : '') }, items);
		if (kind === 'route' && items.length > 1) {
			row.classList.add('tg-route-flow');
			for (var i = 1; i < items.length; i++) {
				row.appendChild(E('span', { 'class': 'tg-route-arrow', 'aria-hidden': 'true' }));
			}
			if (typeof ResizeObserver !== 'undefined') {
				if (!_routeObserver) {
					_routeObserver = new ResizeObserver(function(entries) {
						entries.forEach(function(entry) { npArrows(entry.target); });
					});
				}
				_routeObserver.observe(row);
			}
		}
		if (_widgets.netpri && (!kind || kind === 'route')) { _npEnableReorder(row, redraw); }
		if (!kind) { _npEnableReorder(row, null, 'data-wkey'); }
		return E('div', { 'class': 'netpribar' }, header.concat([row]));
	}
	var _bar;
	if (targets) {
		var groups = { route: btns, ping: [], services: [], speed: [] };
		right.forEach(function(c) {
			var key = c.getAttribute('data-wkey') || '';
			groups[key === 'speed' ? 'speed' : c.hasAttribute('data-host') ? 'ping' : 'services'].push(c);
		});
		Object.keys(targets).forEach(function(k) {
			var port = targets[k], tile = port.tgTile;
			var group = tile ? [groups[tile.kind][tile.index]] : groups[k];
			if (port.tgHeading) { port.tgHeading(kids, group.length, noRoutes); }
			port.replaceChildren(makeBar(group, k === 'route' && !port.tgHeading ? kids : [], k));
			if (tile && tile.kind === 'ping' && port.tgTrace) {
				var state = _pingState[group[0].getAttribute('data-host')];
				port.tgTrace(group[0], state && state.trace);
			}
		});
	} else { _bar = makeBar(btns, kids); }
	window.setTimeout(npSyncTheme, 0);
	npWatchTheme();
	npWatchFit();
	return _bar;
}

// Position only in the gaps. Arrows are outside the buttons so the
// operator watermarks can stay clipped and drag targets keep their size.
function npArrows(row) {
	if (!row.isConnected || !row.offsetWidth || row.querySelector('.netpri-lift')) { return; }
	var cards = row.querySelectorAll('.tg-uplink');
	var gaps = Array.from(cards).slice(1).map(function(next, i) {
		var prev = cards[i], left = prev.offsetLeft, top = prev.offsetTop;
		var right = left + prev.offsetWidth, bottom = top + prev.offsetHeight;
		if (next.offsetTop >= bottom) {
			return [(Math.max(left, next.offsetLeft) + Math.min(right, next.offsetLeft + next.offsetWidth)) / 2,
				(bottom + next.offsetTop) / 2, 90];
		}
		var rtl = left > next.offsetLeft;
		return [(rtl ? left + next.offsetLeft + next.offsetWidth : right + next.offsetLeft) / 2,
			(top + bottom) / 2, rtl ? 180 : 0];
	});
	row.querySelectorAll('.tg-route-arrow').forEach(function(arrow, i) {
		var gap = gaps[i];
		if (!gap) { return; }
		arrow.style.left = gap[0] + 'px';
		arrow.style.top = gap[1] + 'px';
		arrow.style.transform = 'translate(-50%, -50%) rotate(' + gap[2] + 'deg)';
	});
}

var _npTwoCol = false;
var _npFitHooked = false;
function npFitRow() {
	document.querySelectorAll('.netpribar .netpri-row').forEach(function(row) {
		if (row.classList.contains('tg-route-flow')) { npArrows(row); return; }
		if (!row.isConnected || row.closest('.tg-db-net')) { return; }
		row.classList.remove('netpri-2col');
		var two = false;
		if (window.getComputedStyle(row).display === 'grid') {
			row.querySelectorAll('.netpri-btn:not(.netpri-st) .netpri-name, .netpri-btn:not(.netpri-st) .netpri-name > span:last-child, .netpri-btn:not(.netpri-st) .netpri-ip, .tg-uplink .netpri-ip > span:last-child').forEach(function(el) {
				if (el.scrollWidth > el.clientWidth + 1) { two = true; }
			});
		}
		row.classList.toggle('netpri-2col', two);
		_npTwoCol = two;
	});
}
function npWatchFit() {
	window.requestAnimationFrame(npFitRow);
	window.setTimeout(npFitRow, 0);
	if (_npFitHooked) { return; }
	_npFitHooked = true;
	var pend = false;
	window.addEventListener('resize', function() {
		if (pend) { return; }
		pend = true;
		window.requestAnimationFrame(function() { pend = false; npFitRow(); });
	});
	try { document.fonts.ready.then(npFitRow); } catch (e) {}
}

function npSyncTheme() {
	document.querySelectorAll('.netpribar').forEach(function(bar) {
		bar.classList.toggle('netpri-dark', isDarkUI(bar));
	});
}
var _npThemeWatched = false;
function npWatchTheme() {
	if (_npThemeWatched) { return; }
	_npThemeWatched = true;
	try {
		var obs = new MutationObserver(function() { window.setTimeout(npSyncTheme, 0); });
		obs.observe(document.documentElement, { attributes: true,
			attributeFilter: [ 'class', 'style', 'data-theme', 'data-darkmode' ] });
		if (document.body) {
			obs.observe(document.body, { attributes: true, attributeFilter: [ 'class', 'style' ] });
		}
		obs.observe(document.head, { childList: true });
	} catch (e) {}
	try {
		var mq = window.matchMedia('(prefers-color-scheme: dark)');
		if (mq.addEventListener) { mq.addEventListener('change', npSyncTheme); }
		else if (mq.addListener) { mq.addListener(npSyncTheme); }
	} catch (e) {}
}

return baseclass.extend({
	API: 40304,
	setCardVisible: function(iface, visible) {
		return fs.exec(BIN, [ 'setvisible', iface, visible ? '1' : '0' ]);
	},
	visibilityCards: function(rank) {
		return fs.exec_direct(BIN, [ 'visibility' ]).then(function(text) {
			var choices = JSON.parse(text);
			var cards = visibilityCards(choices, choices, rank);
			return { field: visibilityField(cards), cards: cards, setRank: function(value) {
				cards.forEach(function(item, index) {
					var old = item.row.querySelector('.netpri-rank');
					if (old) { old.remove(); }
					var icon = rankEl(index, choices[index], value);
					if (icon) { item.row.insertBefore(icon, item.row.firstChild); }
				});
			} };
		});
	},
	mount: function(onLinks) {
		var wrap = E('div', { 'class': 'netpri-mount' });
		var targets = null;
		try { window.localStorage.removeItem('netpri-last'); } catch (e) {}
		var redraw = function(l2) {
			if (onLinks && l2._ok) { onLinks(l2, l2._readAt); }
			var fresh = buildBar(l2, redraw, targets);
			if (fresh) { wrap.replaceChildren(fresh); }
			refreshStCard();
		};
		// Keep one polling and action owner. Reattach the same model on a
		// layout change, without restarting probes or writing route metrics.
		wrap.tgModules = {
			keys: [], tiles: [],
			// New layout only. The caller owns a bounded buffer for the selected
			// modem. Changing the owner also invalidates its outstanding checks.
			watchChecks: function(append) {
				_pingTap = append && function(host, ms, stamp, age, link, run) {
					_pingWidgets.forEach(function(w,i) { if (w.host === host) { append(i,ms,stamp,age,link,run); } });
				};
			},
			// A single read for both widgets. Match by target even if the user
			// rearranged the cards since the last background measurement.
			connectionHistory: function() {
				return fs.exec_direct('/usr/share/5gmodem/stats.sh', ['connections']).then(function(out) {
					var data = JSON.parse(out), checks = [];
					if (!Number.isFinite(data.now) || !Array.isArray(data.pings)) { return null; }
					if (_widgets.status) {
						data.pings.forEach(function(p) {
							_pingWidgets.forEach(function(w,i) {
								if (w.host === p[0]) { checks.push([i,p[2],p[1],data.now-p[1]]); }
							});
						});
					}
					return {now:data.now,links:data.links,checks:checks};
				});
			},
			linkType: function(id) {
				var link = _npLast.find(function(row) { return row.iface === id; });
				return link && link.type;
			},
			linkState: function() {
				if (!_npLast || !_npLast._ok || _pingUplink === undefined ||
				    Date.now() - _npLast._readAt > 30000) { return null; }
				var link = _npLast.find(function(o) { return o.iface === _pingUplink; });
				return { id:_pingUplink, type:link && link.type, health:link ?
					(link.health === 'up' && link.limited ? 'limited' : link.health) : (_pingUplink ? '' : 'down') };
			},
			pingSamples: function() {
				return this.tiles.filter(function(tile) { return tile.kind === 'ping'; }).map(function(tile) {
					var entry = _pingWidgets[tile.index], state = entry && _pingState[entry.host];
					return { label: tile.label, times: state && state.stamps || [], values: state && state.trace || [],
						current: state && state.ok && state.ms != null ? +state.ms : null };
				});
			},
			show: function(next) {
				if (targets === next) { return; }
				if (_npDrag) { _npEnd({ type: 'pointercancel', pointerId: _npDrag.pid }); }
				targets = next;
				wrap.classList.toggle('tg-net-docked', !!next);
				if (next) { wrap.replaceChildren(); }
				redraw(lastList());
			}
		};
		var quickCheck = L.env.desktop && desktopHealthCheck(function() {
			if (document.hidden || !document.body.contains(wrap) || _npDrag || _npApplying) { return; }
			loadList().then(apply);
		});
		var apply = function(list) {
			if (_npDrag || _npApplying) { return; }
			if (quickCheck) { quickCheck(list); }
			if (list && (list.length || list._visibility || (list._ok && _npEmptyStreak >= 2))) { redraw(list); }
		};
		if (L.env.desktop) {
			window.desktopRefreshRoutes = function() { return loadList().then(apply); };
		}
		extip.init().then(function(fl) {
			if (!fl.inNetpri) { return; }
			extip.watch('');
			_npExtipSub = function() { if (_npDrag || _npApplying) { return; } redraw(lastList()); };
			extip.subscribe(_npExtipSub);
		});
		loadWidgetFlags().then(function() {
			var enabled = wrap.tgModules.keys;
			wrap.tgModules.tiles = widgetTiles();
			if (_widgets.netpri) { enabled.push('route'); }
			if (_widgets.status && _pingWidgets.length) { enabled.push('ping'); }
			if (_widgets.speedtest) { enabled.push('speed'); }
			if (_widgets.services && effectiveSvcs().length) { enabled.push('services'); }
			wrap.tgModules.ready = true;
			wrap.dispatchEvent(new Event('tg-net-ready'));
			if (!targets) { redraw(lastList()); }
			_npRecheck = function() { L.resolveDefault(loadList()).then(apply); };
			_npRecheck();
			if (_widgets.speedtest) { stInit(); }
			if (_widgets.status) { pingInit(); }
			if (_widgets.services) {
				var _svcs = effectiveSvcs();
				_svcs.forEach(function(s) {
					var k = sscKindForSvc(s);
					if (k) { ssclashInit(k, redraw); ssclashStatusInit(k); }
				});
				svcStatusInit(_svcs);
			}
		});
		var seen = false;
		var pollFn = function() {
			if (document.body.contains(wrap)) { seen = true; }
			else if (seen) {
				if (quickCheck) { quickCheck(null); }
				window._npListPoll = false;
				poll.remove(pollFn);
				_npPollsStop();
				if (_npExtipSub) { extip.unsubscribe(_npExtipSub); _npExtipSub = null; }
				return Promise.resolve();
			}
			if (document.hidden) { return Promise.resolve(); }
			return loadList().then(apply);
		};
		if (!window._npListPoll) { window._npListPoll = true; poll.add(pollFn, 15); }
		return wrap;
	}
});
