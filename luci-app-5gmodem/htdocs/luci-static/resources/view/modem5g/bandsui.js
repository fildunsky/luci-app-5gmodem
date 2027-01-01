'use strict';
'require baseclass';
'require fs';
'require ui';
'require uci';
'require view.modem5g.mutil as mutil';

// Write actions wait for a tab switch still running on the router (modemswitch.sh switch takes
// seconds): the scripts act on uci active_modem, which is the previous modem until it returns.
// Every write also names the page modem (for=<usb path>, read when the action starts), so it
// cannot land on another modem when active_modem is not the one shown. Only for scripts that
// take for=: bands.sh here.
function execW(bin, args) {
	var p = window.__5gmSwitchP || Promise.resolve();
	var path = (ctx && ctx.pagePath && ctx.pagePath()) || '';
	var a = path ? (args || []).concat([ 'for=' + path ]) : args;
	function send() { return fs.exec(bin, a); }
	return p.then(ctx && ctx.forPage ? ctx.forPage(send) : send);
}

var ctx = null;

var _bandsAfterBusy = false;

var _bandsRetry = 0;

var _bandsRetryMax = 3;

var _has3gMM = false;

var _bandsPollN = 0;

var _revealTries = 0;

var _revealTriesMax = 10;

var bandsOther = [];

var bandsStaticNote = false;

var _bandsOpAt = 0;

function _bandsOpActive() {
	return _bandsAfterBusy && (Date.now() - _bandsOpAt) < 120000;
}

var _lockRequest = null;

function _bandsOpStart(args, msg) {
	if (_bandsOpActive()) {
		ui.addNotification(null, E('p', _('The modem is still applying the previous change.')), 'info');
		return false;
	}
	var request = _lockRequest = { path: _applyKeyNow() };
	var lock = args[0] === 'setcelllock' || args[0] === 'setcelllock5g';
	ctx.setModemBusy(msg);
	_bandsAfterBusy = true;
	_bandsOpAt = Date.now();
	L.resolveDefault(execW('/usr/share/5gmodem/bands.sh', args), null).then(function(res) {
		if (_lockRequest !== request || request.path !== _applyKeyNow()) { return; }
		if (res && res.code === 0) {
			if (lock) {
				_verifyRadio(request, args[0] === 'setcelllock' ? 'getcelllock' : 'getcelllock5g', args.slice(1).join(' '));
			}
			return;
		}
		_bandsAfterBusy = false;
		ctx.clearModemBusy(true);
		var why = String(res && (res.stdout || res.stderr) || '').trim();
		var error = lock ? _('The modem did not confirm the cell lock change.') : _('Failed to set network mode');
		ui.addNotification(null, E('p', [ error + (why ? ': ' + why : '') ]), 'error');
	});
	return true;
}

var BAND_KIND = { 'bands-lte': 'lte', 'bands-nr': 'nr', 'bands-nr-sa': 'nr', 'bands-3g': 'umts', 'bands-2g': 'gsm' };
var _bandReg = null;
var _bandAct = null;
var _bandFilterSig = '';

function _bandNum(b) {
	return parseInt(String(b == null ? '' : b).replace(/\D+/g, ''), 10);
}

function _bandActive(j) {
	var out = { lte: {}, nr: {} };
	[ 'mode', 'pband', 's1band', 's2band', 's3band', 's4band' ].forEach(function(k) {
		var v = String((j || {})[k] == null ? '' : j[k]), re = /(?:^|[^A-Za-z0-9])([Bn])(\d+)(?![0-9])/g, m;
		while ((m = re.exec(v))) { (m[1] === 'n' ? out.nr : out.lte)[m[2]] = true; }
	});
	return out;
}

var _bandMoreMem = {};
function _bandMoreOpen(id) {
	if (_bandMoreMem[id] != null) { return _bandMoreMem[id]; }
	try { return window.localStorage.getItem('5gm-bandsmore-' + id) === '1'; } catch (e) { return false; }
}

function bandFilter(id) {
	var cont = document.getElementById(id);
	if (!cont) { return; }
	// Bulk draft edits can include supported bands hidden by the region filter.
	cont.tgRefreshBandFilter = function() { if (cont.isConnected) { bandFilter(id); } };
	var chip = cont.querySelector('.tg-bandmore');
	var btns = Array.prototype.slice.call(cont.querySelectorAll('button[data-band]'));
	btns.forEach(function(b) {
		if (!b.hasAttribute('data-on0')) { b.setAttribute('data-on0', b.classList.contains('cbi-button-action') ? '1' : '0'); }
	});
	var reg = _bandReg || mutil.bandRegion(window._lastJson);
	var rel = reg ? reg.bands[BAND_KIND[id]] : null;
	var extra = [];
	if (rel && rel.length && btns.length) {
		var aa = _bandAct || _bandActive(window._lastJson);
		var act = aa[BAND_KIND[id]] || {};
		var on0 = btns.filter(function(b) { return b.getAttribute('data-on0') === '1'; }).length;
		var wide = on0 >= Math.ceil(btns.length * 0.8);
		extra = btns.filter(function(b) {
			var n = _bandNum(b.getAttribute('data-band'));
			if (isNaN(n) || rel.indexOf(n) >= 0 || act[n]) { return false; }
			return wide || (b.getAttribute('data-on0') !== '1' && !b.classList.contains('cbi-button-action'));
		});
	}
	var open = _bandMoreOpen(id);
	btns.forEach(function(b) { b.classList.toggle('tg-band-hidden', !open && extra.indexOf(b) >= 0); });
	var onHidden = extra.filter(function(b) { return b.classList.contains('cbi-button-action'); }).length;
	var sig = extra.length ? ((open ? 'o' : 'c') + '|' + extra.length + '|' + onHidden) : '';
	if (chip && chip.getAttribute('data-sig') === sig && cont.lastElementChild === chip) { return; }
	if (chip) { chip.parentNode.removeChild(chip); }
	if (!sig) { return; }
	var toggle = function(ev) {
		ev.preventDefault();
		_bandMoreMem[id] = !_bandMoreOpen(id);
		try { window.localStorage.setItem('5gm-bandsmore-' + id, _bandMoreMem[id] ? '1' : '0'); } catch (e) {}
		bandFilter(id);
	};
	cont.appendChild(E('button', {
		'class': 'btn cbi-button tg-bandmore' + (open ? ' open' : ''),
		'type': 'button',
		'data-sig': sig,
		'aria-expanded': open ? 'true' : 'false',
		'title': open ? _('Hide bands not used by operators in this country')
			: _('%d more bands supported by the modem, %d of them enabled').format(extra.length, onHidden),
		'click': toggle
	}, open ? [ _('Show fewer') ]
		: [ '+' + extra.length, onHidden ? E('small', {}, _('(%d enabled)').format(onHidden)) : '' ]));
}

function bandFilterAll() {
	Object.keys(BAND_KIND).forEach(bandFilter);
}

function bandFilterTick(json) {
	if (!json || typeof json !== 'object' || json.error || !json.modem) { return; }
	var hasMcc = [ json.home_mcc, json.operator_mcc ].some(function(v) { return (/^\d{3}$/).test(String(v == null ? '' : v).trim()); })
		|| /^\d{6,}$/.test(String(json.imsi == null ? '' : json.imsi).trim());
	if (hasMcc) { _bandReg = mutil.bandRegion(json); }
	var a = _bandActive(json);
	if (Object.keys(a.lte).length || Object.keys(a.nr).length || !_bandAct) { _bandAct = a; }
	var sig = (_bandReg ? _bandReg.mcc : '') + '|' + Object.keys(_bandAct.lte).sort().join(',') + '|' + Object.keys(_bandAct.nr).sort().join(',');
	if (sig === _bandFilterSig) { return; }
	_bandFilterSig = sig;
	bandFilterAll();
}

function buildBandButtons(supported, current, prefix) {
	var numsort = function(a, b) { return parseInt(a.replace(/\D+/g, ''), 10) - parseInt(b.replace(/\D+/g, ''), 10); };
	return supported.filter(function(b) { return b.indexOf(prefix) == 0; }).sort(numsort).map(function(b) {
		return E('button', {
			'class': 'btn cbi-button' + (current.indexOf(b) >= 0 ? ' cbi-button-action important' : ''),
			'data-band': b,
			'title': (b.indexOf('utran-') == 0) ? ''
				: mutil.bandTitle(b.replace(/\D+/g, ''), b.indexOf('ngran-') == 0),
			'click': function(ev) {
				ev.preventDefault();
				ev.currentTarget.classList.toggle('cbi-button-action');
				ev.currentTarget.classList.toggle('important');
			}
		}, mutil.bandLabel(b));
	});
}

function renderBandToggles(contId, bands, current, prefix) {
	var cont = document.getElementById(contId);
	if (!cont) { return; }
	if (ctx.sameRender(cont, prefix + '|' + bands.join(',') + '|' + current.join(','))) { bandFilter(contId); return; }
	cont.innerHTML = '';
	buildBandButtons(bands, current, prefix).forEach(function(btn) {
		cont.appendChild(btn);
	});
	bandFilter(contId);
}

function clear3gRow() {
	renderBandToggles('bands-3g', [], [], 'utran-');
	var r3 = document.getElementById('bands3gn');
	if (r3) { r3.style.display = 'none'; }
}

function _bandsFor() {
	var p = (ctx.pagePath && ctx.pagePath()) || '';
	return p ? [ 'for=' + p ] : [];
}

var _bandsWarmed = false;
function _bandsKey() {
	var am = '';
	try { am = uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || ''; } catch (e) {}
	return 'bands5g2-' + ((ctx.pagePath && ctx.pagePath()) || '') + (am ? ('-' + am) : '');
}
function warmRenderBands() {
	if (_bandsWarmed) { return; }
	_bandsWarmed = true;
	var c = null;
	try { c = JSON.parse(window.localStorage.getItem(_bandsKey()) || 'null'); } catch (e) {}
	if (!c || !c.j) { return; }
	var mdl = '';
	try {
		var ap = (ctx.pagePath && ctx.pagePath()) || uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '';
		mdl = uci.get('5gmodem', 'm_' + ap.replace(/[^A-Za-z0-9]/g, '_'), 'model') || '';
	} catch (e) {}
	if (!mdl || !c.m || c.m !== mdl) {
		if (mdl && c.m && c.m !== mdl) {
			try { window.localStorage.removeItem(_bandsKey()); } catch (e) {}
		}
		return;
	}
	try {
		// A browser snapshot cannot confirm that a lock survived a reboot.
		if (/^(cell|arfcn) /.test(c.j.celllock || '') && !/ (readonly|remembered)$/.test(c.j.celllock)) {
			c.j.celllock += ' remembered';
		}
		// A cached "off" is not a live unlock confirmation either.
		if (/^off( |$)/.test(c.j.celllock || '')) { delete c.j.celllock; }
		if (c.t === 'mm') { applyMgmtMM(c.j); }
		else if (c.t === 'vendor') { applyVendorJson(c.j); }
	} catch (e) {}
}
function _bandsRemember(t, j) {
	var mdl = '';
	try {
		var ap = (ctx.pagePath && ctx.pagePath()) || uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '';
		mdl = uci.get('5gmodem', 'm_' + ap.replace(/[^A-Za-z0-9]/g, '_'), 'model') || '';
	} catch (e) {}
	try { window.localStorage.setItem(_bandsKey(), JSON.stringify({ t: t, j: j, m: mdl })); } catch (e) {}
	mutil.lsTouch(_bandsKey());
}

function loadBands() {
	if (!ctx.blockExpanded('freq')) { return Promise.resolve(); }
	warmRenderBands();
	// mgmtjson = mgmtinfo with the vendor band data inline, one call per tick
	return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/bands.sh', [ 'mgmtjson' ].concat(_bandsFor())), '{}').then(ctx.forPage(function(out) {
		var j = {}; try { j = JSON.parse(out) || {}; } catch (e) {}
		if (!j.source) { return; }
		if (j.source != 'mmcli') {
			if (j.bands && typeof j.bands === 'object') { applyVendorJson(j.bands); return; }
			return loadBandsModemband();
		}
		if (j.pending) { return; }
		if (!j.nrat) { _nrAt = null; }
		if (j.nrat && _nrAt) { j.nrSup = _nrAt.sup; j.nrEn = _nrAt.en; }
		applyMgmtMM(j);
		_bandsRemember('mm', j);
		if (j.nrat) { return loadNrAt(j); }
	}));
}

var _nrAt = null;

function loadNrAt(j) {
	return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/bands.sh', [ 'nratjson' ].concat(_bandsFor())), '{}').then(ctx.forPage(function(out) {
		var d = {}; try { d = JSON.parse(out) || {}; } catch (e) {}
		if (bandSource != 'mmcli' || !(d.sup || []).length) { return; }
		_nrAt = { sup: d.sup, en: d.en || [] };
		j.nrSup = d.sup; j.nrEn = _nrAt.en;
		renderNrAt(j);
		_bandsRemember('mm', j);
	}));
}

function renderNrAt(j) {
	var nrC = document.getElementById('bands-nr');
	var row = document.getElementById('bands5gn');
	if (!nrC || !(j.nrSup || []).length) { return false; }
	if (!ctx.sameRender(nrC, 'at|' + j.nrSup.join(',') + '|' + (j.nrEn || []).join(','))) {
		nrC.innerHTML = '';
		buildBandButtonsNum(j.nrSup, j.nrEn || [], 'nsa').forEach(function(b) { nrC.appendChild(b); });
	}
	if (row) { row.style.display = ''; }
	bandFilter('bands-nr');
	return true;
}

function ensureMmModeButtons() {
	var c = document.getElementById('modesw-btns');
	if (!c || c.querySelector('button[data-allowed]')) { return; }
	c.innerHTML = '';
	c.removeAttribute('data-sig');
	[
		[ _('Auto'), '2g|3g|4g|5g', '5g' ],
		[ '2G', '2g', '' ],
		[ '3G', '3g', '' ],
		[ '4G', '3g|4g', '4g', '4g' ],
		[ '4G+5G', '3g|4g|5g', '5g' ],
		[ '5G', '3g|5g', '5g', '5g' ]
	].forEach(function(mdef) {
		c.appendChild(E('button', {
			'class': 'btn cbi-button',
			'data-allowed': mdef[1],
			'data-preferred': mdef[2],
			'data-pure': mdef[3] || '',
			'click': ui.createHandlerFn(this, function(ev) {
				var b = ev.currentTarget;
				return setNetMode(b.getAttribute('data-allowed'), b.getAttribute('data-preferred'), mdef[0]);
			})
		}, mdef[0]));
	});
}

function applyPureModes(modes) {
	var pure = {};
	(modes || []).forEach(function(m) {
		var a = String(m).split(':')[0];
		if (a && a.indexOf('|') < 0) { pure[a] = 1; }
	});
	document.querySelectorAll('#modesw-btns .cbi-button[data-pure]').forEach(function(b) {
		var t = b.getAttribute('data-pure');
		if (!t || !pure[t]) { return; }
		b.setAttribute('data-allowed', t);
		b.setAttribute('data-preferred', '');
	});
}

function applyMgmtMM(j) {
		bandSource = 'mmcli';
		renderSplitNr();
		bandsReadOnly = false; bandsTakeover = false;
		bandsStaticNote = false;
		_revealTries = 0;
		var note = document.getElementById('bandnote');
		if (note) { note.style.display = 'none'; }
		var sup3 = j.sup3g || [], sup4 = j.sup4g || [], sup5 = j.sup5g || [];
		var cur = (j.cur3g || []).concat(j.cur4g || [], j.cur5g || []);
		bandsOther = j.other || [];
		_has3gMM = sup3.length > 0;
		renderBandToggles('bands-3g', sup3, cur, 'utran-');
		renderBandToggles('bands-lte', sup4, cur, 'eutran-');
		var nrAt = !sup5.length && !!j.nrat && (j.nrSup || []).length > 0;
		if (!nrAt) { renderBandToggles('bands-nr', sup5, cur, 'ngran-'); }
		var show = function(id, on) { var e = document.getElementById(id); if (e) { e.style.display = on ? '' : 'none'; } };
		show('modeswn', true); show('bands3gn', sup3.length); show('bandsn', sup4.length);
		show('bands5gn', sup5.length); show('bandsactn', true);
		if (nrAt) { renderNrAt(j); }
		render5gMode(null);
		renderCaEnabled(null);
		applyCellPolicy(j);
		renderCellLock5g(null);
		render256qam(null);
		renderUlca(null);
		ensureMmModeButtons();
		applyPureModes(j.modes);
		var has2 = bandsOther.some(function(b) { return /^(egsm|dcs|pcs|g850|g450|g480|g750|g380|g410|g710|g810)$/.test(b); });
		var inModes = function(t) { return (j.modes || []).some(function(m) { return String(m).split(':')[0].split('|').indexOf(t) >= 0; }); };
		var techOk = { '2g': has2, '3g': sup3.length > 0 || inModes('3g'), '4g': sup4.length > 0 || inModes('4g'), '5g': sup5.length > 0 || inModes('5g') };
		document.querySelectorAll('#modesw-btns .cbi-button').forEach(function(b) {
			var al = (b.getAttribute('data-allowed') || '').split('|');
			var isAuto = (al.length == 4 && b.getAttribute('data-preferred') == '5g');
			var main = al.length == 1 ? al : al.slice(1);
			var ok = isAuto || main.every(function(t) { return techOk[t] !== false; });
			b.style.display = ok ? '' : 'none';
		});
		var am = (j.allowedmode || '').split('|').filter(function(x) { return x; }).sort().join('|') || '2g|3g|4g|5g';
		var pm = j.allowedmode ? (j.preferredmode || '') : '5g';
		var curParts = String(j.currentmode || '').split(':');
		var curAllowed = curParts[0] ? curParts[0].split('|').sort() : [];
		if (curAllowed.length && curAllowed.join('|') != (j.allowedmode || '').split('|').sort().join('|')) {
			var curTop = [ '5g', '4g', '3g', '2g' ].filter(function(t) { return curAllowed.indexOf(t) >= 0; })[0];
			var curPref = curParts[1] || 'none';
			var coversAll = (curPref == 'none' || curPref == curTop)
				&& Object.keys(techOk).every(function(t) { return !techOk[t] || curAllowed.indexOf(t) >= 0; });
			am = coversAll ? '2g|3g|4g|5g' : curAllowed.join('|');
			pm = coversAll ? '5g' : curPref;
		}
		document.querySelectorAll('#modesw-btns .cbi-button').forEach(function(b) {
			var a = (b.getAttribute('data-allowed') || '').split('|').sort().join('|');
			var on = (a == am && (pm == 'none' || (b.getAttribute('data-preferred') || '') == pm));
			b.classList.toggle('tg-current', on);
		});
}

var bandSource = 'mmcli';

var bandsReadOnly = false;

var bandsTakeover = false;

function buildBandButtonsNum(supported, enabled, btype) {
	var pfx = (btype == '2g') ? 'GSM ' : ((btype == 'lte' || btype == '3g') ? 'B' : 'n');
	return (supported || []).map(function(n) {
		n = parseInt(n, 10);
		return E('button', {
			'class': 'btn cbi-button' + ((enabled || []).indexOf(n) >= 0 ? ' cbi-button-action important' : ''),
			'data-band': String(n),
			'data-btype': btype,
			'title': (btype == '2g' || btype == '3g') ? '' : mutil.bandTitle(n, btype != 'lte'),
			'click': function(ev) {
				ev.preventDefault();
				ev.currentTarget.classList.toggle('cbi-button-action');
				ev.currentTarget.classList.toggle('important');
			}
		}, pfx + n);
	});
}

function renderCaEnabled(state, canSwitch) {
	var row = document.getElementById('caenn');
	var cell = document.getElementById('caen-cell');
	if (!row || !cell) { return; }
	if (state !== 'off') { row.style.display = 'none'; return; }
	row.style.display = '';
	if (ctx.sameRender(cell, 'ca|' + state + '|' + (canSwitch ? 1 : 0))) { return; }
	cell.innerHTML = '';
	cell.appendChild(E('span', { 'style': 'color:#e58a00; margin-right:.6em' },
		_('Disabled in modem')));
	cell.appendChild(E('span', { 'style': 'opacity:.65; font-size:90%' },
		_('The modem works without carrier aggregation, as if it were cat4')));
	if (canSwitch) {
		cell.appendChild(E('button', {
			'class': 'btn cbi-button cbi-button-apply',
			'style': 'margin-left:.6em',
			'click': ui.createHandlerFn(this, function() {
				_runBands([ 'setcaenabled', '1' ],
					_('Turning carrier aggregation on — the modem is rebooting (1-2 min)…'));
			})
		}, _('Turn on')));
	}
}

function _ensureRow(id, cellId, label, afterId) {
	var row = document.getElementById(id);
	if (row) { return row; }
	var anchor = document.getElementById(afterId);
	if (!anchor || !anchor.parentNode) { return null; }
	row = E('tr', { 'class': 'tr', 'id': id, 'style': 'display:none' }, [
		E('td', { 'class': 'td left', 'width': '33%' }, [ label ]),
		E('td', { 'class': 'td left tginfo-modesw', 'id': cellId }, [ '-' ])
	]);
	anchor.parentNode.insertBefore(row, anchor.nextSibling);
	return row;
}

function render256qam(state) {
	var row = _ensureRow('qam256n', 'qam256-cell', _('256QAM (download)'), 'caenn');
	var cell = document.getElementById('qam256-cell');
	if (!row || !cell) { return; }
	if (state !== 'on' && state !== 'off') { row.style.display = 'none'; return; }
	row.style.display = '';
	if (ctx.sameRender(cell, 'qam|' + state)) { return; }
	cell.innerHTML = '';

	var on = (state === 'on');
	cell.appendChild(E('button', {
		'class': 'btn cbi-button ' + (on ? 'cbi-button-reset' : 'cbi-button-apply'),
		'click': ui.createHandlerFn(this, function() {
			_runBands([ 'set256qam', on ? '0' : '1' ],
				on ? _('Turning 256QAM off — the modem is restarting its radio…')
				   : _('Turning 256QAM on — the modem is restarting its radio…'));
		})
	}, on ? _('Turn off') : _('Turn on')));
	cell.appendChild(E('span', { 'style': 'margin-left:.6em' },
		on ? _('Enabled') : _('Disabled')));
	if (!on) {
		cell.appendChild(E('span', { 'style': 'opacity:.65; font-size:90%; margin-left:.6em' },
			_('Helps only with a strong signal and a base station that supports it')));
	}
}

function renderUlca(state, saved) {
	var row = _ensureRow('ulcan', 'ulca-cell', _('Uplink aggregation'), 'caenn');
	var cell = document.getElementById('ulca-cell');
	if (!row || !cell) { return; }
	if (state !== 'on' && state !== 'off') { row.style.display = 'none'; return; }
	row.style.display = '';
	if (ctx.sameRender(cell, 'ulca|' + state + '|' + (saved ? 1 : 0))) { return; }
	cell.innerHTML = '';

	if (state === 'on') {
		cell.appendChild(E('span', {}, _('Enabled')));
		if (saved) {
			var note = E('span', { 'style': 'opacity:.65; font-size:90%; margin-left:.6em' },
				_('Turned on again after every modem restart'));
			var stop = E('button', {
				'class': 'btn cbi-button',
				'style': 'margin-left:.6em',
				'click': ui.createHandlerFn(this, function() {
					// only the saved choice goes: the modem has no command to turn it off
					return L.resolveDefault(execW('/usr/share/5gmodem/bands.sh', [ 'setulca', 'forget' ]), null).then(function() {
						if (note.parentNode) { note.parentNode.removeChild(note); }
						if (stop.parentNode) { stop.parentNode.removeChild(stop); }
					});
				})
			}, _('Stop turning it on'));
			cell.appendChild(note);
			cell.appendChild(stop);
		}
		return;
	}
	cell.appendChild(E('button', {
		'class': 'btn cbi-button cbi-button-apply',
		'click': ui.createHandlerFn(this, function() {
			_runBands([ 'setulca', 'on' ],
				_('Enabling uplink aggregation — the modem reconnects to the network…'));
		})
	}, _('Enable')));
	cell.appendChild(E('span', { 'style': 'margin-left:.6em; color:#e58a00' },
		_('Disabled in modem')));
	cell.appendChild(E('span', { 'style': 'opacity:.65; font-size:90%; margin-left:.6em' },
		_('Upload often sits at 1-2 Mbit/s until this is on. The choice is kept and applied again after a modem restart; the gain depends on the operator.')));
}

function render5gMode(state, selectable) {
	var row = document.getElementById('mode5gn');
	var cell = document.getElementById('mode5g-cell');
	if (!row || !cell) { return; }
	if (!state) { row.style.display = 'none'; return; }
	row.style.display = '';
	if (ctx.sameRender(cell, '5g|' + state + '|' + !!selectable)) { return; }
	cell.innerHTML = '';

	if (selectable) {
		[ ['sa', 'SA'], ['nsa', 'NSA'], ['sa+nsa', 'SA + NSA'] ].forEach(function(pair) {
			cell.appendChild(E('button', {
				'type': 'button', 'class': 'btn cbi-button' + (state === pair[0] ? ' cbi-button-apply' : ''),
				'disabled': state === pair[0], 'aria-pressed': String(state === pair[0]),
				'click': ui.createHandlerFn(this, function() {
					_bandsOpStart([ 'set5gmode', pair[0] ], _('Applying network mode...'));
				})
			}, pair[1]));
		});
		return;
	}
	var full = (state === 'sa+nsa');
	var txt = ({
		'sa+nsa': _('Enabled (SA + NSA)'),
		'sa':     _('Only SA enabled'),
		'nsa':    _('Only NSA enabled'),
		'off':    _('Disabled in modem')
	})[state] || state;

	cell.appendChild(E('span', {
		'style': full ? 'margin-right:.6em' : 'margin-right:.6em; color:#e58a00'
	}, [ txt ]));
	if (full) { return; }

	cell.appendChild(E('span', {
		'style': 'opacity:.65; font-size:90%; margin-right:.6em'
	}, _('5G bands and cell lock have no effect until this is enabled')));

	cell.appendChild(E('button', {
		'class': 'btn cbi-button cbi-button-apply',
		'click': ui.createHandlerFn(this, function() {
			_bandsOpStart([ 'set5gmode', 'full' ], _('Enabling 5G — the modem is restarting its radio…'));
		})
	}, _('Enable 5G')));
}

var _cellLockWritable = false, _trialWritable = false, _trialMask = false;
var _earfcnOnly = false, _supportsBoth = false;
// Only a modem reply can confirm the lock. UCI is a saved choice for recovery.
var _cellLockState = null;

function _runBands(args, msg) {
	return _bandsOpStart(args, msg);
}

function _parseLock(s) {
	var p = String(s || '').split(' ');
	var saved = p[p.length - 1] === 'remembered';
	if (p[0] === 'cell' && p[1]) { return { ear: p[1], pci: p[2], saved: saved }; }
	if (p[0] === 'arfcn' && p[1]) { return { ear: p[1], pci: null, saved: saved }; }
	return null;
}

function lockedCell() {
	if (_cellLockState !== null) { return _parseLock(_cellLockState); }
	var st = '';
	try {
		var ap = (ctx.pagePath && ctx.pagePath()) || uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '';
		st = ap ? (uci.get('5gmodem', 'm_' + ap.replace(/[^A-Za-z0-9]/g, '_'), 'celllock') || '') : '';
	} catch (e) {}
	return _parseLock(st + ' remembered');
}

function lockCell(ear, pci) {
	if (_earfcnOnly) {
		if (!/^\d{1,5}$/.test(String(ear))) {
			ui.addNotification(null, E('p', _('Serving cell is unknown yet - try again in a few seconds')), 'warning');
			return false;
		}
		if (!window.confirm(_('Prefer LTE EARFCN %s without locking PCI? The setting persists after reboot.').format(ear) + '\n' +
			_('Fully restart the modem (CFUN=1,1)? It will reboot and re-enumerate on USB - this takes longer and the connection will drop for about a minute.'))) { return false; }
		return _runBands([ 'setcelllock', 'arfcn', String(ear) ], _('Lock frequency') + ' · EARFCN ' + ear);
	}
	if (!ear || ear === '-' || pci == null || pci === '' || pci === '-') {
		ui.addNotification(null, E('p', _('Cell EARFCN/PCI unknown yet - try again in a few seconds')), 'warning');
		return;
	}
	if (!window.confirm(_('The modem may restart and interrupt the connection. Continue?'))) { return false; }
	return _runBands([ 'setcelllock', 'cell', String(ear), String(pci) ],
		_('Locking to cell EARFCN %s, PCI %s - the modem re-registers...').format(ear, pci));
}

function unlockCell() {
	if (!_earfcnOnly && !window.confirm(_('The modem may restart and interrupt the connection. Continue?'))) { return false; }
	if (_earfcnOnly && !window.confirm(_('Unlock') + ' · EARFCN\n' +
		_('Fully restart the modem (CFUN=1,1)? It will reboot and re-enumerate on USB - this takes longer and the connection will drop for about a minute.'))) { return false; }
	return _runBands([ 'setcelllock', 'off' ],
		_('Removing the lock - the modem restarts, connection drops for a while...'));
}

function renderCellLock(state, earfcnOnly) {
	_earfcnOnly = !!earfcnOnly;
	var _clp = String(state || '').split(' ');
	_cellLockWritable = !!state && state !== 'Unsupported' && _clp[_clp.length - 1] !== 'readonly';
	_cellLockState = state || null;
	if (!_cellLockWritable) { _trialWritable = false; }
	var row = document.getElementById('celllockn');
	var cell = document.getElementById('celllock-cell');
	if (!row || !cell) { return; }
	if (!state || state === 'Unsupported') { row.style.display = 'none'; return; }
	row.style.display = '';
	if (ctx.sameRender(cell, 'lock|' + state + '|' + _earfcnOnly)) { return; }
	cell.innerHTML = '';

	var parts = String(state).split(' ');
	var locked = (parts[0] === 'cell' || parts[0] === 'arfcn');
	var unlockable = (parts[parts.length - 1] === 'unlockable');
	var txt;
	if (parts[0] === 'multi' && parts[parts.length - 1] === 'readonly') {
		for (var i = 1; i + 1 < parts.length - 1; i += 2) {
			cell.appendChild(E('div', {}, [ _('Locked to cell: EARFCN %s, PCI %s').format(parts[i], parts[i + 1]) ]));
		}
		cell.appendChild(E('small', {}, [ _('Multiple cell locks are read-only to preserve the full list.') ]));
		return;
	}
	if (parts[0] === 'unknown') {
		txt = _('Cell lock status temporarily unavailable');
	} else if (!locked) {
		txt = unlockable ? _('Lock state unknown - this modem does not report it')
		                 : _('Not locked');
	} else if (parts[parts.length - 1] === 'remembered') {
		txt = _('Saved lock (unconfirmed): %s').format('EARFCN ' + parts[1] + (parts[0] === 'cell' ? ', PCI ' + parts[2] : ''));
	} else if (parts[0] === 'cell') {
		txt = _('Locked to cell: EARFCN %s, PCI %s').format(parts[1], parts[2]);
	} else {
		txt = _('Locked to frequency: EARFCN %s').format(parts[1]);
	}

	if (parts[parts.length - 1] === 'readonly') {
		cell.appendChild(E('span', { 'style': 'margin-right:.6em' }, [ txt ]));
		if (locked) {
			cell.appendChild(E('span', {
				'style': 'opacity:.65; font-size:90%'
			}, _('Read-only for this modem: the lock can be removed with an AT command only')));
		}
		return;
	}

	if (locked || unlockable) {
		cell.appendChild(E('button', {
			'class': 'btn cbi-button cbi-button-reset',
			'click': ui.createHandlerFn(this, function() { unlockCell(); })
		}, [ (locked ? _('Unlock') : _('Reset cell lock')) ]));
	}
	if (!locked) {
		cell.appendChild(E('button', {
			'class': 'btn cbi-button cbi-button-action',
			'click': ui.createHandlerFn(this, function() {
				var origin = _applyKeyNow();
				return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', [ 'json' ].concat(_bandsFor())), '')
					.then(function(out) {
						if (origin !== _applyKeyNow()) { return; }
						var m = {}; try { m = JSON.parse(out) || {}; } catch (e) {}
						var ear = m.earfcn, pci = m.pci;
						if (ear == null || ear === '' || ear === '-' || (!_earfcnOnly && (pci == null || pci === '' || pci === '-'))) {
							ui.addNotification(null, E('p',
								_('Serving cell is unknown yet - try again in a few seconds')), 'warning');
							return;
						}
						lockCell(ear, pci);
					});
			})
		}, [ _earfcnOnly ? _('Lock frequency') + ' · EARFCN' : _('Lock to current cell') ]));
	}

	if (locked) {
		cell.appendChild(E('span', { 'style': 'margin-left:.6em' }, [ txt ]));
	} else if (unlockable) {
		cell.appendChild(E('span', {
			'style': 'opacity:.65; font-size:90%; margin-left:.6em'
		}, [ txt ]));
	}

	cell.appendChild(_cellLockCaNote(_earfcnOnly
		? _('The modem prefers this LTE frequency. The network may still select another channel.')
		: _('Tap the lock icon in Neighbour cells.')));
}

function _cellLockCaNote(hint) {
	var warning = _('Locking may disable carrier aggregation and reduce speed.');
	return E('div', {
		'style': 'opacity:.65; font-size:90%; margin-top:.3em'
	}, hint ? hint + ' ' + warning : warning);
}

function renderCellLock5g(state) {
	var row = _ensureRow('celllock5gn', 'celllock5g-cell', _('5G cell lock'), 'celllockn');
	var cell = document.getElementById('celllock5g-cell');
	if (!row || !cell) { return; }
	if (!state || state === 'Unsupported') { row.style.display = 'none'; return; }
	row.style.display = '';
	if (ctx.sameRender(cell, 'lock5g|' + state)) { return; }
	cell.innerHTML = '';

	var parts = String(state).split(' ');
	var locked = (parts[0] === 'cell');

	if (locked) {
		cell.appendChild(E('button', {
			'class': 'btn cbi-button cbi-button-reset',
			'click': ui.createHandlerFn(this, function() {
				return _runBands([ 'setcelllock5g', 'off' ],
					_('Removing the lock - the modem restarts, connection drops for a while...'));
			})
		}, [ _('Unlock') ]));
		cell.appendChild(E('span', { 'style': 'margin-left:.6em' },
			[ _('Locked to cell: ARFCN %s, PCI %s').format(parts[1], parts[2]) ]));
		cell.appendChild(_cellLockCaNote());
		return;
	}

	cell.appendChild(E('button', {
		'class': 'btn cbi-button cbi-button-action',
		'click': ui.createHandlerFn(this, function() {
			return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', [ 'json' ].concat(_bandsFor())), '')
				.then(function(out) {
					var m = {}; try { m = JSON.parse(out) || {}; } catch (e) {}
					var ear = null, pci = null;
					for (var i = 1; i <= 4; i++) {
						if (!/^n[0-9]/.test(String(m['s' + i + 'band'] || ''))) { continue; }
						var e1 = m['s' + i + 'earfcn'], p1 = m['s' + i + 'pci'];
						if (!e1 || e1 === '-' || p1 == null || p1 === '' || p1 === '-') { continue; }
						ear = e1; pci = p1; break;
					}
					if (!ear) {
						ui.addNotification(null, E('p',
							_('No 5G carrier right now - the lock needs its ARFCN and PCI')), 'warning');
						return;
					}
					return _runBands([ 'setcelllock5g', 'cell', String(ear), String(pci) ],
						_('Locking to cell ARFCN %s, PCI %s - the modem re-registers...').format(ear, pci));
				});
		})
	}, [ _('Lock to current 5G cell') ]));
	cell.appendChild(_cellLockCaNote());
}

function nrC_hasEnabled(j) {
	return ((j.enabled5gnsa || []).length > 0) || ((j.enabled5gsa || []).length > 0);
}

function renderSplitNr(j) {
	var split = !!(j && j.split_nr);
	var label = document.getElementById('bands-nr-label');
	var row = document.getElementById('bands5gsa');
	var cell = document.getElementById('bands-nr-sa');
	if (label) { label.textContent = split ? '5G NSA' : _('5G bands'); }
	if (!row || !cell) { return; }
	var supported = split ? (j.supported5gsa || []).map(function(o) { return o.band; }) : [];
	var enabled = split ? (j.enabled5gsa || []) : [];
	row.style.display = supported.length ? '' : 'none';
	if (!ctx.sameRender(cell, supported.join(',') + '|' + enabled.join(','))) {
		cell.replaceChildren.apply(cell, buildBandButtonsNum(supported, enabled, 'sa'));
	}
}

function loadBandsModemband(force) {
	if (!ctx.blockExpanded('freq')) { return Promise.resolve(); }
	return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/bands.sh', [ force ? 'jsonrefresh' : 'json' ].concat(_bandsFor())), '').then(ctx.forPage(function(out) {
		var j = {};
		var note = document.getElementById('bandnote');
		try { j = JSON.parse(out) || {}; } catch (e) { if (note) { note.style.display = ''; } return; }
		applyVendorJson(j);
	}));
}

function mtkPackagePrompt() {
	return E('span', {}, [
		E('span', {}, [ _('Install the %s package to switch bands and see RSRQ, SINR and the cell on this modem.').format('5gmodem-mtk-at') ]),
		' ',
		E('button', { 'class': 'btn cbi-button cbi-button-action', 'click': function(ev) {
			ev.preventDefault();
			var guide = 'https://github.com/fildunsky/luci-app-5gmodem#installation';
			ui.showModal('5gmodem-mtk-at', [
				E('p', {}, [ _('Install the package from the signed 5gmodem feed, then refresh this page.') ]),
				E('pre', {}, [ 'apk add 5gmodem-mtk-at  # OpenWrt 25.12+\nopkg install 5gmodem-mtk-at  # OpenWrt 24.10' ]),
				E('p', {}, [ E('a', { 'href': guide, 'target': '_blank', 'rel': 'noopener' }, [ _('Installation guide') ]) ]),
				E('div', { 'class': 'right' }, [ E('button', { 'class': 'btn', 'click': ui.hideModal }, [ _('Close') ]) ])
			]);
		} }, [ _('Install…') ])
	]);
}

function hideBandSwitches() {
	[ 'bandnote-mm-btn', 'bandnote-xmm-btn', 'bandnote-dbg-btn' ].forEach(function(id) {
		var b = document.getElementById(id); if (b) { b.style.display = 'none'; }
	});
}

function applyVendorJson(j) {
		if (j.pending) { return; }
		var note = document.getElementById('bandnote');
		render5gMode(j.mode5g, j.select5g);
		renderCaEnabled(j.ca_enabled, j.ca_switch);
		applyCellPolicy(j);
		renderCellLock5g(j.celllock5g);
		render256qam(j.qam256);
		renderUlca(j.ulca, j.ulca_saved);
		var hasBands = (j.supported && j.supported.length) ||
		               (j.supported3g && j.supported3g.length) ||
		               (j.combos3g && j.combos3g.length) ||
		               (j.supported2g && j.supported2g.length) ||
		               (j.supported5gnsa && j.supported5gnsa.length) ||
		               (j.supported5gsa && j.supported5gsa.length);
		if (j.error || !hasBands) {
			if (bandSource == 'modemband') { return; }
			renderSplitNr();
			[ 'modeswn', 'bands2gn', 'bands3gn', 'bandsn', 'bands5gn', 'bandsactn', 'bandwarnn' ].forEach(function(id) {
				var e = document.getElementById(id); if (e) { e.style.display = 'none'; }
			});
			if (note) { note.style.display = ctx.isMM() ? 'none' : ''; }
			bandsStaticNote = !!(j.nobandctl || j.needadb);
			if (note && j.needadb) {
				var ntA = document.getElementById('bandnote-text');
				if (ntA) { ntA.textContent = _('To manage bands and network mode, enable USB debugging and authorize this router on the phone.'); }
				hideBandSwitches();
				note.style.display = '';
				return;
			}
			if (note && j.nobandctl) {
				var nt3 = document.getElementById('bandnote-text');
				var modesOnly = !j.error && renderNetModes(j);
				if (nt3) { nt3.textContent = modesOnly ? _('This modem does not let the router change bands. Only the network mode can be switched.') : _('This modem does not let the router change bands or network mode.'); }
				if (nt3 && j.needpkg === '5gmodem-mtk-at') { nt3.textContent = ''; nt3.appendChild(mtkPackagePrompt()); }
				hideBandSwitches();
				note.style.display = '';
				if (modesOnly) { bandsReadOnly = false; applyBandsReadOnly(); }
				return;
			}
			if (ctx.isMM() && _revealTries < _revealTriesMax) {
				_revealTries++;
				window.setTimeout(revealMgmtWhenReady, 1500);
			}
			return;
		}
		_revealTries = 0;
		bandsReadOnly = !!j.readonly;
		bandsTakeover = !!j.takeover;
		bandsStaticNote = !!(j.mm_at_static || j.noat_static || (bandsReadOnly && j.mode_writable));
		if (note) { note.style.display = (bandsReadOnly || bandsTakeover) ? '' : 'none'; }
		if (note && bandsReadOnly && j.mode_writable) {
			document.getElementById('bandnote-text').textContent = _('Band selection is read-only.');
			hideBandSwitches();
		}
		if (note && j.mm_at_static) {
			var nt = document.getElementById('bandnote-text');
			var nb = document.getElementById('bandnote-mm-btn');
			if (nt) { nt.textContent = _('AT polling under ModemManager is off for this firmware (it drops the data session), so the current band selection is not read. Applying bands and mode still works; to see the current selection, enable "AT polling under ModemManager" in the modem settings.'); }
			if (nb) { nb.style.display = 'none'; }
			note.style.display = '';
		}
		if (note && j.noat_static) {
			var nt2 = document.getElementById('bandnote-text');
			var nb2 = document.getElementById('bandnote-mm-btn');
			if (nt2) { nt2.textContent = _('Background AT polling is off for this modem, so the current band selection is not read. Applying bands and mode still works.'); }
			if (nb2) { nb2.style.display = 'none'; }
			note.style.display = '';
		}
		bandSource = 'modemband';
		var row3g = document.getElementById('bands3gn');
		var c3g = document.getElementById('bands-3g');
		if (c3g && j.supported3g && j.supported3g.length) {
			if (row3g) { row3g.style.display = ''; }
			var sup3g = j.supported3g.map(function(o) { return o.band; });
			var en3g = j.enabled3g || [];
			if (!ctx.sameRender(c3g, sup3g.join(',') + '|' + en3g.join(','))) {
				c3g.innerHTML = '';
				if (sup3g.length) { buildBandButtonsNum(sup3g, en3g, '3g').forEach(function(b) { c3g.appendChild(b); }); }
			}
		} else if (c3g && j.combos3g && j.combos3g.length) {
			if (row3g) { row3g.style.display = ''; }
			if (!ctx.sameRender(c3g, String(j.current3g) + '|' + j.combos3g.map(function(o){ return o.id; }).join(','))) {
			c3g.innerHTML = '';
			j.combos3g.forEach(function(o) {
				var on = (String(j.current3g) === String(o.id));
				c3g.appendChild(E('button', {
					'class': 'btn cbi-button combo3g' + (on ? ' cbi-button-action important' : ''),
					'data-combo3g': String(o.id),
					'click': function(ev) { ev.preventDefault(); setBands3gAT(o.id, o.label); }
				}, o.label));
			});
			}
		} else if (row3g && !_has3gMM) {
			row3g.style.display = 'none';
			if (c3g) { c3g.innerHTML = ''; c3g.removeAttribute('data-sig'); }
		}

		var row2g = document.getElementById('bands2gn');
		var c2g = document.getElementById('bands-2g');
		if (c2g && j.supported2g && j.supported2g.length) {
			if (row2g) { row2g.style.display = ''; }
			var sup2g = j.supported2g.map(function(o) { return o.band; });
			var en2g = j.enabled2g || [];
			if (!ctx.sameRender(c2g, sup2g.join(',') + '|' + en2g.join(','))) {
				c2g.innerHTML = '';
				if (sup2g.length) { buildBandButtonsNum(sup2g, en2g, '2g').forEach(function(b) { c2g.appendChild(b); }); }
			}
		} else if (row2g) {
			row2g.style.display = 'none';
			if (c2g) { c2g.innerHTML = ''; c2g.removeAttribute('data-sig'); }
		}

		var supLte = (j.supported || []).map(function(o) { return o.band; });
		var supNsa = (j.supported5gnsa || []).map(function(o) { return o.band; });
		var enLte  = j.enabled || [];
		var enNsa  = j.enabled5gnsa || [];

		[ 'bandsn', 'bands5gn', 'bandsactn' ].forEach(function(id) {
			var e = document.getElementById(id); if (e) { e.style.display = ''; }
		});
		var lteRow = document.getElementById('bandsn');
		if (lteRow) { lteRow.style.display = supLte.length ? '' : 'none'; }
		var warnRow = document.getElementById('bandwarnn');
		if (warnRow) { warnRow.style.display = j.bandwarn ? '' : 'none'; }

		if (supLte.length && !enLte.length && !nrC_hasEnabled(j)) {
			if ((_bandsRetry = (_bandsRetry || 0) + 1) <= _bandsRetryMax) {
				window.setTimeout(loadBandsModemband, 1500);
			}
		} else { _bandsRetry = 0; _bandsRetryMax = 3; }

		var lteC = document.getElementById('bands-lte');
		if (lteC && !ctx.sameRender(lteC, supLte.join(',') + '|' + enLte.join(','))) {
			lteC.innerHTML = '';
			if (supLte.length) { buildBandButtonsNum(supLte, enLte, 'lte').forEach(function(b) { lteC.appendChild(b); }); }
			else { lteC.textContent = '-'; }
		}
		var nrRow = document.getElementById('bands5gn');
		var nrC = document.getElementById('bands-nr');
		if (nrC) {
			if (!ctx.sameRender(nrC, supNsa.join(',') + '|' + enNsa.join(','))) {
				nrC.innerHTML = '';
				if (supNsa.length) { buildBandButtonsNum(supNsa, enNsa, 'nsa').forEach(function(b) { nrC.appendChild(b); }); }
			}
			if (!supNsa.length && nrRow) { nrRow.style.display = 'none'; }
		}

		renderSplitNr(j);
		renderNetModes(j);
		applyBandsReadOnly(!!j.mode_writable);
		bandFilterAll();
		_bandsRemember('vendor', j);
}

function renderNetModes(j) {
	var modeRow = document.getElementById('modeswn');
	var modeC = document.getElementById('modesw-btns');
	if (modeC && j.modes && j.modes.length) {
		if (!ctx.sameRender(modeC, String(j.currentmode) + '|' + j.modes.map(function(m){ return m.id; }).join(','))) {
			modeC.innerHTML = '';
			mutil.sortNetModes(j.modes).forEach(function(m) {
				var on = (String(j.currentmode) === String(m.id));
				modeC.appendChild(E('button', {
					'class': 'btn cbi-button' + (on ? ' tg-current' : ''),
					'data-mode': String(m.id),
					'click': function(ev) { ev.preventDefault(); setNetModeAT(m.id, _(m.label)); }
				}, [ _(m.label) ]));
			});
		}
		if (modeRow) { modeRow.style.display = ''; }
	} else if (modeRow) {
		modeRow.style.display = 'none';
	}
	return !!(j.modes && j.modes.length);
}

function switchToModemManager(btn) {
	if (btn) { btn.disabled = true; }
	return fs.exec('/usr/share/5gmodem/mkiface.sh', [ 'modem', 'modemmanager' ]).then(function(res) {
		var d = {}; try { d = JSON.parse((res && res.stdout) || '{}'); } catch (e) {}
		if (String(d.proto) === 'modemmanager') {
			ui.addNotification(null, E('p', _('Interface switched to ModemManager')), 'info');
			ctx.setMM(true);
			bandsReadOnly = false;
			bandsTakeover = false;
			_bandsRetry = 0;
			_bandsRetryMax = 20;
			window.setTimeout(loadBandsModemband, 3000);
		} else {
			ui.addNotification(null, E('p', _('Could not switch the interface to ModemManager')), 'error');
		}
	}).catch(function(err) {
		ui.addNotification(null, E('p', _('Could not switch the interface to ModemManager') + ' ' + (err.message || err)), 'error');
	}).finally(function() {
		if (btn) { btn.disabled = false; }
	});
}

function switchToXmm(btn) {
	if (btn) { btn.disabled = true; }
	ctx.setModemBusy(_('Switching the modem to XMM — it is rebooting and re-enumerating (~40 s)…'));
	return fs.exec('/usr/share/5gmodem/modemswitch.sh', [ 'xmm' ]).then(function(res) {
		var d = {}; try { d = JSON.parse((res && res.stdout) || '{}'); } catch (e) {}
		if (d.error) {
			ui.hideModal();
			ctx.clearModemBusy(true);
			if (btn) { btn.disabled = false; }
			ui.addNotification(null, E('p', _('Could not switch the modem to XMM') + ' ' + d.error), 'error');
			return;
		}
		window.setTimeout(function() { window.location.reload(); }, 50000);
	}).catch(function(err) {
		ui.hideModal();
		ctx.clearModemBusy(true);
		if (btn) { btn.disabled = false; }
		ui.addNotification(null, E('p', _('Could not switch the modem to XMM') + ' ' + (err.message || err)), 'error');
	});
}

function applyBandsReadOnly(modeWritable) {
	var ro = bandsReadOnly;
	[ 'bands-lte', 'bands-nr', 'bands-nr-sa', 'bands-3g', 'bands-2g', 'modesw-btns' ].forEach(function(id) {
		var c = document.getElementById(id);
		if (!c) { return; }
		var disabled = ro && !(id === 'modesw-btns' && modeWritable);
		c.querySelectorAll('button:not(.tg-bandmore)').forEach(function(b) {
			b.disabled = disabled;
			b.style.opacity = disabled ? '.55' : '';
			b.style.cursor = disabled ? 'not-allowed' : '';
		});
	});
	var act = document.getElementById('bandsactn');
	if (act && ro) { act.style.display = 'none'; }
}

var _applyBusy = null;

function _applyKeyNow() {
	return (ctx.pagePath && ctx.pagePath()) || '';
}

var BAND_GROUPS = { lte: 'bands-lte', nsa: 'bands-nr', sa: 'bands-nr-sa', '3g': 'bands-3g', '2g': 'bands-2g' };

function _applyReport(d) {
	var names = { mode: _('Network mode'), lte: 'LTE', nsa: '5G NSA', sa: '5G SA', '3g': '3G', '2g': '2G' };
	var parts = (d.failed || []).map(function(f) {
		// If a write was rejected the next reply can match the old render
		// signature even though the user has toggled the buttons since then.
		var group = BAND_GROUPS[f.what] && document.getElementById(BAND_GROUPS[f.what]);
		if (group) { group.removeAttribute('data-sig'); }
		var why;
		switch (String(f.why)) {
		case 'badband': why = _('band %s is not supported by the modem').format(String(f.arg || '')); break;
		case 'unsupported': why = _('not supported by this modem'); break;
		case 'mmtimeout': why = _('ModemManager did not pick up the modem in time'); break;
		default: why = _('the modem did not accept it') + (f.arg ? ' (' + String(f.arg) + ')' : '');
		}
		return (names[String(f.what)] || String(f.what)) + ' - ' + why;
	});
	if (!parts.length) { return; }
	ui.addNotification(null, E('p', _('Not applied: %s').format(parts.join('; '))), 'error');
}

function _applyWatch(w) {
	window.setTimeout(function() {
		if (_applyKeyNow() !== w.key) { return; }
		L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/bands.sh', [ 'applyresult' ].concat(_bandsFor())), '').then(function(out) {
			if (_applyKeyNow() !== w.key) { return; }
			var d = null;
			try { d = JSON.parse(String(out || '').trim()); } catch (e) { d = null; }
			if (d && (d.state === 'none' || (d.id && String(d.id) !== w.id))) {
				if (_applyBusy && _applyBusy.key === w.key) { _applyBusy = null; }
				return;
			}
			var st = (d && d.id) ? String(d.state) : '';
			if ((st === 'settling' || st === 'done') && !w.told) { w.told = true; _applyReport(d); }
			if (st === 'done' || --w.left <= 0) {
				if (_applyBusy && _applyBusy.key === w.key) { _applyBusy = null; }
				if (st === 'done' && _applyKeyNow() === w.key) { loadBandsModemband(true); }
				return;
			}
			_applyWatch(w);
		});
	}, 3000);
}

// Send only edited groups. Untouched buttons can hold stale or partial lists.
function _bandChanges(reset) {
	var args = [ 'setall' ], cleared = [], anySelected = false;
	for (var type in BAND_GROUPS) {
		var buttons = document.querySelectorAll('#' + BAND_GROUPS[type] + ' button[data-btype="' + type + '"]');
		if (!buttons.length) { continue; }
		var selected = [], changed = false;
		buttons.forEach(function(b) {
			var on = b.classList.contains('cbi-button-action');
			if (on) { selected.push(b.getAttribute('data-band')); }
			if (b.getAttribute('data-on0') !== (on ? '1' : '0')) { changed = true; }
		});
		if (selected.length) { anySelected = true; }
		if (!reset && !changed) { continue; }
		if (!reset && !selected.length) { cleared.push(buttons); continue; }
		args.push(type + '=' + (reset ? 'default' : selected.join(' ')));
	}
	// Clearing a row cannot disable a radio technology. Keep its saved mask
	// when applying another row, even if the next render has the same signature.
	// An unchanged LTE selection still counts when only the 3G row was cleared.
	if (cleared.length && !anySelected) { return null; }
	cleared.forEach(function(buttons) {
		buttons.forEach(function(b) {
			var on = b.getAttribute('data-on0') === '1';
			b.classList.toggle('cbi-button-action', on);
			b.classList.toggle('important', on);
		});
	});
	return args;
}

function applyBandsModemband(reset, confirmed) {
	if (_applyBusy && _applyBusy.key === _applyKeyNow() && Date.now() < _applyBusy.until) {
		ui.addNotification(null, E('p', _('The previous band change is still being applied - wait until the modem reconnects.')), 'info');
		return Promise.resolve();
	}
	if (bandsTakeover && !confirmed) {
		ui.showModal(_('Change bands'), [
			E('p', {}, _('To change bands the app briefly hands this modem to ModemManager, applies the change and reconnects. The connection will drop for up to a minute.')),
			E('div', { 'class': 'right' }, [
				E('button', { 'class': 'btn', 'click': ui.hideModal }, _('Cancel')),
				' ',
				E('button', { 'class': 'btn cbi-button-action important', 'click': function() {
					ui.hideModal();
					ui.addNotification(null, E('p', _('Applying bands — the connection will briefly drop, then reconnect.')), 'info');
					applyBandsModemband(reset, true);
				} }, _('Apply'))
			])
		]);
		return Promise.resolve();
	}
	var args = _bandChanges(reset);
	if (!args) {
		ui.addNotification(null, E('p', _('Select at least one band')), 'error');
		return Promise.resolve();
	}
	if (args.length < 2) {
		var msg = E('p', _('No band changes. Empty rows keep their previous selection. To use only one network type, select it in Network mode.'));
		if (ui.addTimeLimitedNotification) { ui.addTimeLimitedNotification(null, msg, 6000, 'info'); }
		else { ui.addNotification(null, msg, 'info'); }
		return loadBandsModemband(true);
	}
	var key = _applyKeyNow();
	return execW('/usr/share/5gmodem/bands.sh', args).then(ctx.forPage(function(res) {
		if (_applyKeyNow() !== key) { return; }
		var d = null;
		try { d = JSON.parse(String((res && res.stdout) || '').trim()); } catch (e) { d = null; }
		if (!d || !d.id) {
			var why = String((res && (res.stdout || res.stderr)) || '').trim();
			if (/^AT port \/dev\/\S+ is busy\b/.test(why)) {
				ui.addNotification(null, E('p', _('The modem AT port is busy, try again')), 'warning');
				return;
			}
			ui.addNotification(null, E('p', [ _('Failed to set bands') + (why ? ': ' + why : '') ]), 'error');
			return;
		}
		if (d.state === 'done') {
			_applyReport(d);
		} else {
			_applyBusy = (d.takeover || d.busy) ? { key: key, until: Date.now() + (d.takeover ? 300000 : 120000) } : null;
			_applyWatch({ id: String(d.id), key: key, left: d.takeover ? 100 : 40, told: false });
			if (d.busy) { return; }
		}
		return loadBandsModemband(true);
	})).catch(ctx.forPage(function(err) {
		ui.addNotification(null, E('p', _('Failed to set bands') + ': ' + (err.message || err)), 'error');
	}));
}

function revealMgmtWhenReady(tries) {
	return loadBands();
}

function applyBands() {
	if (bandSource == 'modemband') { return applyBandsModemband(false); }
	var sel = [], nrSel = [];
	var nrAt = document.querySelector('#bands-nr button[data-btype="nsa"]') != null;
	document.querySelectorAll('#bands-3g .cbi-button-action, #bands-lte .cbi-button-action, #bands-nr .cbi-button-action').forEach(function(b) {
		if (b.getAttribute('data-btype') == 'nsa') { nrSel.push(b.getAttribute('data-band')); return; }
		sel.push(b.getAttribute('data-band'));
	});
	if (nrAt && !nrSel.length) {
		ui.addNotification(null, E('p', _('Select at least one band')), 'error');
		return Promise.resolve();
	}
	if (!sel.length) {
		ui.addNotification(null, E('p', _('Select at least one band')), 'error');
		return Promise.resolve();
	}
	if (!ctx.getMmIdx()) {
		ui.addNotification(null, E('p', _('ModemManager does not manage this modem')), 'error');
		return Promise.resolve();
	}
	return execW('/usr/share/5gmodem/bands.sh', [ 'mmsetbands', bandsOther.concat(sel).filter(Boolean).join('|'), String(ctx.getMmIdx()) ]).then(ctx.forPage(function(res) {
		if (res.code !== 0) {
			ui.addNotification(null, E('p', [ _('Failed to set bands') + ': ' + (res.stderr || res.stdout || '') ]), 'error');
			return false;
		}
		return nrAt ? execW('/usr/share/5gmodem/bands.sh', [ 'setbands5gnsa', nrSel.join(' ') ]) : true;
	})).then(ctx.forPage(function(res2) {
		if (res2 === false) { return; }
		if (res2 !== true && res2.code !== 0) {
			ui.addNotification(null, E('p', [ _('Failed to set bands') + ': ' + (res2.stderr || res2.stdout || '') ]), 'error');
			return;
		}
		if (ui.addTimeLimitedNotification) {
			ui.addTimeLimitedNotification(null, E('p', _('Bands applied, refreshing…')), 4000, 'info');
		}
		window.setTimeout(ctx.forPage(loadBands), 1200);
		window.setTimeout(ctx.forPage(loadBands), 4000);
	})).catch(ctx.forPage(function(err) {
		ui.addNotification(null, E('p', _('Failed to set bands') + ': ' + (err.message || err)), 'error');
	}));
}

function resetBands() {
	if (bandSource == 'modemband') { return applyBandsModemband(true); }
	document.querySelectorAll('#bands-3g button[data-band], #bands-lte button[data-band], #bands-nr button[data-band]').forEach(function(b) {
		b.classList.add('cbi-button-action', 'important');
	});
	return applyBands();
}

function setNetMode(allowed, preferred, label) {
	if (!ctx.getMmIdx()) {
		ui.addNotification(null, E('p', _('ModemManager does not manage this modem')), 'error');
		return Promise.resolve();
	}
	ui.showModal(null, E('p', { 'class': 'spinning' }, _('Applying network mode...')));
	var isAuto = (allowed == '2g|3g|4g|5g' && preferred == '5g');
	var args = isAuto ? [ 'setmodemm', 'default' ]
		: (preferred ? [ 'setmodemm', allowed, preferred ] : [ 'setmodemm', allowed ]);
	return execW('/usr/share/5gmodem/bands.sh', args).then(ctx.forPage(function(res) {
		ui.hideModal();
		if (res.code === 0 && /"error"/.test(String(res.stdout || ''))) { res.code = 1; }
		if (res.code === 0) {
			if (ui.addTimeLimitedNotification) {
				ui.addTimeLimitedNotification(null, E('p', _('Network mode set: %s').format(label)), 5000, 'info');
			} else {
				ui.addNotification(null, E('p', _('Network mode set: %s').format(label)), 'info');
			}
			[ 2000, 8000, 16000, 25000 ].forEach(function(t) { window.setTimeout(ctx.forPage(loadBands), t); });
		} else {
			ui.addNotification(null, E('p', [ _('Failed to set network mode') + ': ' + (res.stderr || res.stdout || '') ]), 'error');
		}
	})).catch(ctx.forPage(function(err) {
		ui.hideModal();
		ui.addNotification(null, E('p', _('Failed to set network mode') + ': ' + err.message), 'error');
	}));
}

var _lastPoll = null;
var _modeRequest = null;

// The RPC starts a background job. Check live state, including when the frequency
// block is collapsed, and discard replies for a previous action or modem tab.
function _verifyRadio(request, verb, wanted, label) {
	var mode = verb === 'getmode';
	var waits = [ 1500, 3000, 6000, 10000, 15000 ];
	function current() {
		return request === (mode ? _modeRequest : _lockRequest) && request.path === _applyKeyNow();
	}
	function check() {
		if (!current()) { return; }
		L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/bands.sh', [ verb ].concat(_bandsFor())), '').then(function(out) {
			if (!current()) { return; }
			var value = String(out || '').trim();
			if (!mode && /^(off|cell [0-9]+ [0-9]+|arfcn [0-9]+)( (remembered|unlockable|readonly))?$/.test(value)) {
				if (verb === 'getcelllock') { renderCellLock(value, _earfcnOnly); }
				else { renderCellLock5g(value); }
				if (value === wanted || value === wanted + ' remembered' || value === wanted + ' unlockable') { return; }
			}
			if (mode && value === wanted) {
				var msg = E('p', _('Network mode set: %s').format(label));
				if (ui.addTimeLimitedNotification) { ui.addTimeLimitedNotification(null, msg, 5000, 'info'); }
				else { ui.addNotification(null, msg, 'info'); }
				loadBandsModemband(true);
				return;
			}
			if (waits.length) { window.setTimeout(check, waits.shift()); return; }
			var warning = mode ? _('The modem did not confirm the network mode change.') : _('The modem did not confirm the cell lock change.');
			ui.addNotification(null, E('p', warning), 'warning');
			loadBandsModemband(true);
		});
	}
	window.setTimeout(check, waits.shift());
}

function setNetModeAT(id, label) {
	var j = _lastPoll;
	// A phone SIM without VoLTE loses calls and SMS when it may only use LTE.
	if (j && j.backend === 'android' && (String(id) === '4' || String(id) === '20') && String(j.volte) !== '1') {
		ui.showModal(_('Network mode'), [
			E('p', {}, _('This SIM has no VoLTE. With LTE only, calls and SMS on it stop working until another mode is selected.')),
			E('div', { 'class': 'right' }, [
				E('button', { 'class': 'btn', 'click': ui.hideModal }, _('Cancel')),
				' ',
				E('button', { 'class': 'btn cbi-button-action important', 'click': function() {
					ui.hideModal();
					applyNetModeAT(id, label);
				} }, _('Apply'))
			])
		]);
		return Promise.resolve();
	}
	return applyNetModeAT(id, label);
}

function applyNetModeAT(id, label) {
	var request = _modeRequest = { path: (ctx && ctx.pagePath && ctx.pagePath()) || '', pending: true };
	ui.showModal(null, E('p', { 'class': 'spinning' }, _('Applying network mode...')));
	return execW('/usr/share/5gmodem/bands.sh', [ 'setmode', String(id) ]).then(function(res) {
		if (request !== _modeRequest) { return; }
		request.pending = false;
		ui.hideModal();
		if (!res || res.code !== 0) {
			var why = String(res && (res.stdout || res.stderr) || '').trim();
			ui.addNotification(null, E('p', [ _('Failed to set network mode') + (why ? ': ' + why : '') ]), 'error');
			return;
		}
		_verifyRadio(request, 'getmode', String(id), label);
	}).catch(function(err) {
		if (request !== _modeRequest) { return; }
		request.pending = false;
		ui.hideModal();
		ui.addNotification(null, E('p', _('Failed to set network mode') + ': ' + err.message), 'error');
	});
}

function setBands3gAT(id, label) {
	ui.showModal(null, E('p', { 'class': 'spinning' }, _('Applying 3G bands...')));
	return execW('/usr/share/5gmodem/bands.sh', [ 'setbands3g', String(id) ]).then(ctx.forPage(function(res) {
		ui.hideModal();
		if (res && typeof res.code === 'number' && res.code !== 0) {
			ui.addNotification(null, E('p', [ _('Failed to set 3G bands') + ': ' + String(res.stdout || res.stderr || '').trim() ]), 'error');
			return;
		}
		if (ui.addTimeLimitedNotification) {
			ui.addTimeLimitedNotification(null, E('p', _('3G bands set: %s').format(label)), 5000, 'info');
		} else {
			ui.addNotification(null, E('p', _('3G bands set: %s').format(label)), 'info');
		}
		window.setTimeout(ctx.forPage(loadBandsModemband), 4000);
	})).catch(ctx.forPage(function(err) {
		ui.hideModal();
		ui.addNotification(null, E('p', _('Failed to set 3G bands') + ': ' + err.message), 'error');
	}));
}

function onModemBusyCleared() {
	if (!_bandsAfterBusy) { return; }
	_bandsAfterBusy = false;
	if (bandSource === 'modemband') { loadBandsModemband(true); } else { loadBands(); }
}

var _bandsPollBusy = false;
function pollTick(firstDevice) {
	_bandsPollN = firstDevice ? 0 : (_bandsPollN + 1) % 3;
	if (_bandsPollN !== 0 || _bandsPollBusy) { return; }
	_bandsPollBusy = true;
	Promise.resolve(loadBands()).catch(function() {}).then(function() { _bandsPollBusy = false; });
}

var trialPage = '', trialAt = 0, trialBusy = false, trialForm = null;

function trialTargets(json, frequencyOnly, details) {
	var values = [];
	[ json ].concat(Array.isArray(json.neighbors) ? json.neighbors : []).forEach(function(c) {
		if (!c || /^n[0-9]+$/i.test(c.band || '') || (c.rat && !/^(lte|4g)$/i.test(c.rat)) ||
		    !/^(0|[1-9]\d{0,4})$/.test(String(c.earfcn))) { return; }
		if (!frequencyOnly && (!/^\d{1,3}$/.test(String(c.pci)) || +c.pci > 503)) { return; }
		var id = c.earfcn + ':' + (frequencyOnly ? '-' : +c.pci);
		if (values.indexOf(id) >= 0) { return; }
		values.push(id);
		if (details) {
			var band = /^B(\d{1,3})\b/i.exec(String(c === json ? json.pband : c.band));
			var label = band ? ['B' + band[1]] : [];
			// A frequency can describe several PCIs. Don't attribute a single
			// cell's reading to an entire frequency or use stale measurements.
			if (!frequencyOnly && !(+json.age > 30) && +c.rsrp < 0 && +c.rsrp >= -156) {
				label.push(+c.rsrp + ' dBm');
			}
			details[id] = label.join(' · ');
		}
	});
	return values;
}

function trialAllowed(j) {
	return !j.cell_writeonly && /^(off|cell [0-9]+ [0-9]+|arfcn [0-9]+)$/.test(j.celllock);
}

function applyCellPolicy(j) {
	_supportsBoth = j.earfcn_only === 0;
	renderCellLock(j.celllock, j.earfcn_only);
	_trialMask = !j.readonly;
	_trialWritable = _cellLockWritable && trialAllowed(j);
}

function trialRows(lines) {
	return lines.map(function(s) { return s.split(' '); }).filter(function(v) {
		return v.length === 11 && v.every(function(x, i) {
			return i === 2 ? /^(yes|no)$/.test(x) : /^(-|-?\d{1,12}(\.\d+)?)$/.test(x);
		});
	});
}

function trialFlags(value) {
	if (String(value || '').trim() === 'active') { return { active: true }; }
	var m = /^(cell|arfcn|both)( mask)?$/.exec(String(value || '').trim());
	return m && { both: m[1] === 'both', frequency: m[1] === 'arfcn', mask: !!m[2] };
}

var peerTrial = null;

function trialTick(json) {
	var box = document.getElementById('cell-trial');
	var path = ctx.pagePath && ctx.pagePath();
	if (!box || !path) { return; }
	var peer = path + '|' + String(json.vidpid || '');
	var supportsBoth = _supportsBoth, earfcnOnly = _earfcnOnly, trialMask = _trialMask, trialWritable = _trialWritable;
	if (json.openstick) {
		trialWritable = false;
		if (json.cell_trials === true) {
			if (!peerTrial || peerTrial.key !== peer) { peerTrial = { key: peer, next: 0 }; }
			var probe = peerTrial;
			if (Date.now() >= probe.next && !trialBusy) {
				probe.next = Date.now() + 30000;
				L.resolveDefault(execW('/usr/share/5gmodem/bands.sh', [ 'celltrial', 'info' ]), null).then(function(res) {
					if (probe !== peerTrial || ctx.pagePath() !== path) { return; }
					probe.flags = res && res.code === 0 ? trialFlags(res.stdout) : null;
					if (!probe.flags) { probe.next = Date.now() + 10000; }
				});
			}
			if (probe.flags) {
				supportsBoth = probe.flags.both; earfcnOnly = probe.flags.frequency;
				trialMask = probe.flags.mask; trialWritable = !probe.flags.active;
			}
		} else { peerTrial = null; }
	} else { peerTrial = null; }
	var key = peer + '|' + !!json.openstick + '|' + supportsBoth + '|' + earfcnOnly + '|' + trialMask;
	if (key !== trialPage || !box.contains(trialForm)) {
		trialPage = key; trialAt = 0; trialBusy = false; trialForm = null;
		box.textContent = '';
	}
	if (peerTrial && peerTrial.flags && peerTrial.flags.active) { trialBusy = true; }
	if (!trialWritable && !trialBusy) { box.textContent = ''; trialForm = null; return; }
	if (Date.now() < trialAt) { return; }
	var details = {}, targets = trialTargets(json, earfcnOnly, details);
	if (!trialForm) {
		var choice = E('div', { 'class': 'trial-buttons' });
		var report = E('div', { 'class': 'trial-report', 'style': 'overflow-x:auto' });
		function action(text, kind) {
			return E('button', { type: 'button', 'class': 'btn cbi-button ' + kind }, text);
		}
		var start = action(_('Start'), 'cbi-button-apply');
		var stop = action(_('Stop and restore'), 'cbi-button-reset');
		function select(button, on) {
			button.setAttribute('aria-pressed', String(on));
			button.classList.toggle('cbi-button-action', on);
			button.classList.toggle('important', on);
		}
		function toggle(text, on) {
			var button = action(text, '');
			select(button, on);
			button.onclick = function() {
				if (!trialBusy) { select(button, button.getAttribute('aria-pressed') !== 'true'); updateStart(); }
			};
			return button;
		}
		function selectedCells() {
			return Array.prototype.map.call(choice.querySelectorAll('button[aria-pressed="true"]'), function(n) { return n.value; });
		}
		function row(label, buttons, flag, kind) {
			return E('tr', { 'class': 'tr ' + (kind || (flag ? 'trial-flag' : 'trial-extra')) }, [
				E('td', { 'class': 'td left', width: '33%' }, label),
				E('td', { 'class': 'td left tginfo-modesw' }, buttons)
			]);
		}
		var statusKnown = false;
		function updateStart() {
			start.disabled = !statusKnown || !trialWritable || trialBusy || !selectedCells().length;
		}
		var mode = new ui.Dropdown('scan', {
			scan: _('Compare'), soft: _('Prefer with fallback'), hard: _('Hold until stopped')
		}, { id: 'trial-mode', sort: [ 'scan', 'soft', 'hard' ] });
		var frequency = new ui.Checkbox('0', { id: 'trial-frequency' });
		var sync = new ui.Checkbox('0', { id: 'trial-band' });
		var speed = new ui.Checkbox('0', { id: 'trial-speed' });
		var fields = [
			row(earfcnOnly ? 'EARFCN' : 'EARFCN / PCI', [ choice ], false, 'trial-picks'),
			row(_('Mode'), [ mode.render() ], false, 'trial-method')
		];
		if (supportsBoth) { fields.push(row(_('Lock frequency') + ' · EARFCN', [ frequency.render() ], true)); }
		if (trialMask) { fields.push(row(_('Limit LTE to the target band'), [ sync.render() ], true)); }
		fields.push(row([
			_('Speed test'), E('span', { 'class': 'trial-cost' }, _('Cloudflare · ≈6 MB'))
		], [ speed.render() ], true));
		if (!json.openstick) {
			var guarded = action(_('Apply with rollback'), 'cbi-button-action');
			guarded.onclick = function() {
				if (!statusKnown || trialBusy) { return; }
				var options = [], values = [];
				function addOption(label, type, value) {
					options.push(E('option', { 'value': String(values.length) }, label));
					values.push([ 'guard', type, value ]);
				}
				var chosen = selectedCells();
				if (chosen.length === 1) {
					var pair = chosen[0].split(':');
					var lock = pair[1] === '-' || (supportsBoth && frequency.isChecked()) ?
						'arfcn ' + pair[0] : 'cell ' + pair.join(' ');
					addOption(_('Cell lock') + ' · ' + chosen[0], 'cell', lock);
				}
				(_bandChanges(false) || []).slice(1).forEach(function(item) {
					var parts = item.split('=');
					addOption(parts[0].toUpperCase() + ' · ' + parts[1], parts[0], parts[1]);
				});
				document.querySelectorAll('#modesw-btns button[data-mode]:not(.tg-current)').forEach(function(b) {
					addOption(_('Network mode') + ' · ' + b.textContent, 'mode', b.getAttribute('data-mode'));
				});
				if (path === 'ccci' && document.querySelector('#mode5g-cell button[aria-pressed]')) {
					[ 'sa', 'nsa', 'sa+nsa' ].forEach(function(m) { addOption(m.toUpperCase(), 'arch', m); });
				}
				if (!values.length) { report.textContent = _('Select a cell or edit a band group first.'); return; }
				var select = E('select', { 'class': 'cbi-input-select' }, options);
				ui.showModal(_('Apply with rollback'), [
					E('p', {}, _('One setting at a time. If connectivity fails, the modem will try to restore its previous setting. Keep backup access and do not reboot.')),
					select, E('div', { 'class': 'right' }, [
						E('button', { 'class': 'btn', 'click': ui.hideModal }, _('Cancel')), ' ',
						E('button', { 'class': 'btn cbi-button-action', 'click': function() {
							ui.hideModal(); request(values[Number(select.value)]);
						} }, _('Apply'))
					])
				]);
			};
			fields.push(row(_('Connection check'), [ guarded ]));
		}
		fields.push(row('', [ start, stop ], false, 'trial-actions'));
		var options = action(_('Options'), 'trial-options');
		options.setAttribute('aria-expanded', 'false');
		options.onclick = function() {
			options.setAttribute('aria-expanded', String(options.getAttribute('aria-expanded') !== 'true'));
		};
		var form = trialForm = E('div', { 'class': 'cell-trial-form' }, [
			E('h4', {}, [ _('Compare LTE cells'), options ]),
			E('table', { 'class': 'table' }, fields),
			report
		]);
		box.appendChild(form);
		function request(args) {
			if (trialPage !== key || ctx.pagePath() !== path || form !== trialForm) { return; }
			trialAt = Date.now() + 5000;
			L.resolveDefault(execW('/usr/share/5gmodem/bands.sh', [ 'celltrial' ].concat(args)), null).then(function(res) {
				if (form !== trialForm || ctx.pagePath() !== path) { return; }
				if (!res || res.code !== 0) {
					report.textContent = _('Cell comparison unavailable');
					return;
				}
				if (args[0] !== 'status') { request([ 'status' ]); return; }
				var lines = String(res.stdout || '').trim().split('\n'), state = lines.shift();
				var labels = {
					idle: '', rejected: _('No verified connection or reversible setting.'),
					rolled_back: _('Previous setting restored.'), preparing: _('Preparing'), applying: _('Applying'), waiting: _('Waiting for registration'),
					measuring: _('Measuring'), restoring: _('Restoring settings'), fallback: _('Fallback active'),
					hard: _('Hold until stopped'), soft: _('Prefer with fallback'), done: _('Done'),
					cancelled: _('Cancelled'), failed: _('Check the modem and release any existing lock first.'),
					restore_failed: _('Check the modem settings manually.'),
					interrupted: _('Check the modem settings manually.')
				};
				trialBusy = /^(preparing|applying|waiting|measuring|restoring|fallback|hard|soft)$/.test(state);
				stop.style.display = trialBusy ? '' : 'none';
				statusKnown = true;
				updateStart();
				if (!trialBusy && peerTrial && peerTrial.flags && peerTrial.flags.active) { peerTrial = null; }
				report.textContent = labels[state] || '';
				var rows = trialRows(lines);
				var progress = lines[0] && lines[0].match(/^([1-6])\/([1-6])$/);
				if (progress && trialBusy) { report.appendChild(E('progress', { value: progress[1], max: progress[2] })); }
				// Store only numeric samples. Never store subscriber or modem identifiers.
				try {
					var historyKey = '5gm-lte-samples-' + String(json.vidpid || '').replace(/[^a-f0-9:]/gi, '').slice(0, 9);
					var saved = localStorage.getItem(historyKey) || '';
					var history = trialRows(saved.split('\n'));
					var seen = {};
					rows = rows.concat(history).filter(function(row) {
						var id = row.join(' ');
						if (seen[id]) { return false; }
						seen[id] = true; return true;
					}).slice(0, 21);
					var current = rows.map(function(row) { return row.join(' '); }).join('\n');
					if (current !== saved) { localStorage.setItem(historyKey, current); }
				} catch (e) {}
				if (!rows.length) { return; }
				var table = E('table', { 'style': 'white-space:nowrap;width:100%' });
				var headings = [ _('Time'), _('Target'), _('Serving cell'), 'RSRP', 'SINR', 'ms', '↓ Mbps', '↑ Mbps' ];
				function add(values) {
					table.appendChild(E('tr', {}, values.map(function(value, col) {
						var td = E('td', { 'style': 'padding:.25em', 'data-column': headings[col] }, [ String(value) ]);
						if (col === 3 || col === 4) { mutil.trialScale(td, col === 3 ? 'rsrp' : 'sinr', value); }
						return td;
					})));
				}
				add(headings);
				rows.forEach(function(v) {
					add([ new Date(+v[10]*1000).toLocaleString(), v[0] + '/' + v[1],
						(v[2] === 'yes' ? '✓ ' : '× ') + v[3] + '/' + v[4] ].concat(v.slice(5, 10)));
				});
				report.appendChild(table);
				table.querySelectorAll('td').forEach(mutil.refreshCellScale);
			});
		}
		start.onclick = function() {
			var selected = selectedCells(), method = mode.getValue();
			if (supportsBoth && frequency.isChecked()) {
				selected = selected.map(function(v) { return v.split(':')[0] + ':-'; })
					.filter(function(v, i, a) { return a.indexOf(v) === i; });
			}
			if (!selected.length || selected.length > (method === 'scan' ? 6 : 1)) {
				report.textContent = _('Choose one cell to hold or up to six to compare.'); return;
			}
			if (!window.confirm(_('The modem may restart several times. Keep a backup connection and do not power off during the test.') +
				(method === 'soft' ? '\n' + _('After 10 minutes without registration on the target, restore settings and retry once in an hour.') : '') +
				(speed.isChecked() ? '\nCloudflare · ' + _('Speed test (about 6 MB per sample)') : ''))) { return; }
			request([ method, speed.isChecked() ? 'speed' : 'ping', sync.isChecked() ? 'band' : 'keep' ].concat(selected));
		};
		stop.onclick = function() { request([ 'stop' ]); };
		start.disabled = true;
		stop.style.display = 'none';
		form.poll = function(items, current) {
			if (!trialBusy && choice.dataset.targets !== items.join(',')) {
				var checked = selectedCells();
				choice.textContent = ''; choice.dataset.targets = items.join(',');
				items.forEach(function(id) {
					var button = toggle(earfcnOnly ? id.split(':')[0] : id.replace(':', ' / '), checked.indexOf(id) >= 0);
					button.value = id;
					choice.appendChild(button);
				});
				updateStart();
			}
			Array.prototype.forEach.call(choice.children, function(b) {
				var info = current[b.value] || '';
				if (b.getAttribute('data-trial-info') !== info) { b.setAttribute('data-trial-info', info); }
			});
			request([ 'status' ]);
		};
	}
	trialForm.poll(targets, details);
}

function hwTick(json) {
	trialTick(json);
	_lastPoll = json;
	bandFilterTick(json);
	var hw = String(json.modem || '') + '|' + String(json.vidpid || '');
	if (hw !== '|' && window.__hwSig && window.__hwSig !== hw) {
		renderSplitNr();
		bandsReadOnly = false; bandsTakeover = false;
		bandsStaticNote = false;
		bandSource = 'mmcli';
		_bandsRetry = 0; _bandsRetryMax = 3; _revealTries = 0;
		[ 'bands-3g', 'bands-lte', 'bands-nr', 'bands-nr-sa', 'bands-2g', 'modesw-btns' ].forEach(function(id) {
			var c = document.getElementById(id);
			if (c) { c.innerHTML = ''; c.removeAttribute('data-sig'); }
		});
		window.setTimeout(ctx.forPage(loadBands), 300);
	}
	if (hw !== '|') { window.__hwSig = hw; }
}

function ungate() {
	_revealTries = 0;
	window.setTimeout(revealMgmtWhenReady, 500);
}

function setOther(list) { bandsOther = list || []; }

return baseclass.extend({
	API: 40303,
	mtkPackagePrompt: mtkPackagePrompt,
	init: function(c) { ctx = c; },
	loadBands: function() { return loadBands(); },
	loadBandsModemband: function(force) { return loadBandsModemband(force); },
	revealMgmtWhenReady: function() { return revealMgmtWhenReady(); },
	applyBands: function() { return applyBands(); },
	resetBands: function() { return resetBands(); },
	setNetMode: function(a, p, l) { return setNetMode(a, p, l); },
	switchToModemManager: function(b) { return switchToModemManager(b); },
	switchToXmm: function(b) { return switchToXmm(b); },
	buildBandButtons: function(s, c, p) { return buildBandButtons(s, c, p); },
	renderCellLock: function(st) { return renderCellLock(st); },
	earfcnOnly: function() { return _earfcnOnly; },
	cellLockWritable: function() { return _cellLockWritable; },
	lockCell: function(e, p) { return lockCell(e, p); },
	unlockCell: function() { return unlockCell(); },
	lockedCell: function() { return lockedCell(); },
	opActive: function() { return _bandsOpActive(); },
	render5gMode: function(st) { return render5gMode(st); },
	renderCaEnabled: function(st) { return renderCaEnabled(st); },
	onModemBusyCleared: onModemBusyCleared,
	pollTick: pollTick,
	hwTick: hwTick,
	ungate: ungate,
	setOther: setOther,
	isTakeover: function() { return bandsTakeover; },
	isReadOnly: function() { return bandsReadOnly; },
	isStaticNote: function() { return bandsStaticNote; },
	resetForModem: function() {
		renderSplitNr();
		_bandsWarmed = false; _bandsPollN = 0; _bandsRetry = 0;
		_bandReg = null; _bandAct = null; _bandFilterSig = '';
		_bandsAfterBusy = false; _has3gMM = false;
		bandsReadOnly = false; bandsTakeover = false;
		bandsStaticNote = false;
		bandSource = 'mmcli';
		_revealTries = 0; _bandsRetryMax = 3;
		bandsOther = [];
		[ 'bands-3g', 'bands-lte', 'bands-nr', 'bands-nr-sa', 'bands-2g', 'modesw-btns' ].forEach(function(id) {
			var c = document.getElementById(id);
			if (c) { c.innerHTML = ''; c.removeAttribute('data-sig'); }
		});
		window.__hwSig = null;
		window.setTimeout(ctx.forPage(loadBands), 300);
		if (_modeRequest && _modeRequest.pending) { ui.hideModal(); }
		_modeRequest = _lockRequest = null;
		render5gMode(null);
		renderCaEnabled(null); renderCellLock(null);
	}
});
