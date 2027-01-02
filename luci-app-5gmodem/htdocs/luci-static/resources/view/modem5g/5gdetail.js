'use strict';
'require baseclass';
'require form';
'require fs';
'require view';
'require view.modem5g.modemtabs as modemtabs';
'require view.modem5g.netpri as netpri';
'require view.modem5g.extip as extip';
'require view.modem5g.mutil as mutil';
'require view.modem5g.networkcard as networkcard';
'require view.modem5g.bandsui as bandsui';
'require ui';
'require uci';
'require poll';
'require dom';
'require tools.widgets as widgets';
'require view.modem5g.healthform as healthform';
'require view.modem5g.fresh as fresh';
'require view.modem5g.netarrange as netarrange';
'require view.modem5g.mobileview as mobileview';
'require view.modem5g.dashboard as dashboard';

/*
	Copyright 2021-2025 Rafał Wabik - IceG - From eko.one.pl forum
	
	Licensed to the GNU General Public License v3.0.
	
	Thanks to https://github.com/koshev-msk for the initial progress bar calculation for rssi/rsrp/rsrq/sinnr.
*/

var _qualRat = 'lte';
var qualRat = mutil.qualRat;
function qualSetMode(mode) {
	if (mode != null && mode !== '' && mode !== '-') { _qualRat = qualRat(mode); }
	return _qualRat;
}
function qualBandRat(band) {
	return (/^\s*n\d/).test(String(band == null ? '' : band)) ? 'nr' : _qualRat;
}
window.addEventListener('tg-design-change', function() {
	var card = document.getElementById('modem-info-block');
	if (card && (card.hasAttribute('data-rat') || card.hasAttribute('data-modern-rat'))) {
		setCardStyle(card, card.getAttribute('data-rat') || card.getAttribute('data-modern-rat') || '');
	}
	if (_lastJson && document.documentElement.classList.contains('tg-modern')) {
		mobileview.redraw(_lastJson);
	}
});

function sinrUnmeasured(sinr, rsrq) {
	var s = String(sinr == null ? '' : sinr).trim(), q = String(rsrq == null ? '' : rsrq).trim();
	if (!/^-?[0-9]+(\.[0-9]+)?( ?dB)?$/.test(s) || parseFloat(s) !== 0) { return false; }
	if (!/^-?[0-9]+(\.[0-9]+)?( ?dB)?$/.test(q)) { return false; }
	return parseFloat(q) >= -14;
}
var QUAL_NAMES = [ 'red', 'orange', 'yellow', 'green' ];
var _QC = mutil.QUAL_COLOR || [];
var CA_COLOR = { red: _QC[0], orange: _QC[1], yellow: _QC[2], green: _QC[3] };
function caQuality(key, v, rat, cap) {
	var l = mutil.qualLevel(key, v, rat || _qualRat, cap);
	return l == null ? null : QUAL_NAMES[l];
}
function _qualLabel(lvl) { return networkcard.qualLabel(lvl, _); }
function metricBarEl(id) { return networkcard.metricBarEl(E, id, IS_PROTON); }
var _androidSwitchSlot = null;
var _modemBusyTimer = null;
var _modemBusySince = 0;
var MODEM_BUSY_MIN_MS = 8000;
var _modemBusyBarTimer = null;
function setModemBusy(msg, progressSec) {
	var block = document.getElementById('modem-info-block') || document.querySelector('.cbi-section.tginfo');
	if (!block) { return; }
	var txt = msg || _('The modem is restarting…');
	var txtCls = progressSec ? '' : 'spinning';
	var ov = document.getElementById('modem-busy-ov');
	if (!ov) {
		block.style.position = 'relative';
		ov = E('div', { 'id': 'modem-busy-ov' }, [
			E('span', { 'id': 'modem-busy-txt', 'class': txtCls, 'style': 'font-weight:600;' }, txt)
		]);
		block.appendChild(ov);
	} else {
		ov.style.display = 'flex';
		var s = ov.querySelector('#modem-busy-txt') || ov.querySelector('.spinning');
		if (s) { s.textContent = txt; s.className = txtCls; }
	}
	var bar = document.getElementById('modem-busy-bar');
	if (_modemBusyBarTimer) { window.clearInterval(_modemBusyBarTimer); _modemBusyBarTimer = null; }
	if (progressSec) {
		if (!bar) {
			bar = E('div', { 'id': 'modem-busy-bar', 'class': 'cbi-progressbar',
				'title': '', 'style': 'width:70%;max-width:24em;margin-top:10px' }, E('div'));
			ov.appendChild(bar);
		}
		var t0 = Date.now(), inner = bar.firstElementChild;
		if (inner) {
			inner.style.width = '0%';
			_modemBusyBarTimer = window.setInterval(function() {
				var pc = Math.min(97, Math.round((Date.now() - t0) / (progressSec * 10)));
				inner.style.width = pc + '%';
			}, 500);
		}
	} else if (bar) {
		bar.remove();
	}
	_modemBusySince = Date.now();
	if (_modemBusyTimer) { window.clearTimeout(_modemBusyTimer); }
	_modemBusyTimer = window.setTimeout(function() { clearModemBusy(true); }, 120000);
}
function clearModemBusy(force) {
	if (!force && _modemBusySince && (Date.now() - _modemBusySince) < MODEM_BUSY_MIN_MS) { return; }
	_androidSwitchSlot = null;
	var ov = document.getElementById('modem-busy-ov');
	if (_modemBusyBarTimer) { window.clearInterval(_modemBusyBarTimer); _modemBusyBarTimer = null; }
	if (ov) {
		var inner = ov.querySelector('#modem-busy-bar > div');
		if (inner) {
			inner.style.width = '100%';
			window.setTimeout(function() { ov.style.display = 'none'; }, 350);
		} else {
			ov.style.display = 'none';
		}
	}
	_modemBusySince = 0;
	if (_modemBusyTimer) { window.clearTimeout(_modemBusyTimer); _modemBusyTimer = null; }
	bandsui.onModemBusyCleared();
}
function modemBusyActive() {
	var ov = document.getElementById('modem-busy-ov');
	return !!(ov && ov.style.display !== 'none');
}

var _afpQueue = [];
var _afpDone = false;
function runAfterFirstPoll() {
	if (_afpDone) { return; }
	_afpDone = true;
	_afpQueue.splice(0).forEach(function(fn) { try { fn(); } catch (e) {} });
}
function afterFirstPoll(fn) {
	if (_afpDone) { fn(); return; }
	_afpQueue.push(fn);
	window.setTimeout(runAfterFirstPoll, 1500);
}

var simSlotsSeen = false;
var simSlotsTries = 0;

var slotImsiSeen = null;
var slotIdleTicks = 0;
var SLOT_IDLE_TICKS = 12;
function refreshSlotsIfChanged(json) {
	if (!simSlotsSeen) {
		if (++slotIdleTicks >= 2) { slotIdleTicks = 0; loadSimSlots(); }
		return;
	}
	var imsi = String((json && json.imsi) || '');
	var fresh = (imsi && imsi !== '-');
	var changed = (fresh && slotImsiSeen !== null && imsi !== slotImsiSeen);
	if (fresh) { slotImsiSeen = imsi; }
	if (changed || ++slotIdleTicks >= SLOT_IDLE_TICKS) {
		slotIdleTicks = 0;
		loadSimSlots();
	}
}
function pollSlotUntilSwitched(wantId, delays) {
	if (!delays.length) { return; }
	var ms = delays.shift();
	window.setTimeout(forPage(function() {
		loadSimSlots(forPage(function(st) {
			if (st && String(st.active) === String(wantId)) { return; }
			pollSlotUntilSwitched(wantId, delays);
		}));
	}), ms);
}

// newcount forks jsonfilter+awk (an adb round trip on phones): ask at most every
// 15 s and never stack calls when the router answers slowly.
var _smsEnvAt = 0, _smsEnvBusy = false;
function paintSmsEnvelope(out) {
	var env = document.getElementById('smsenv');
	if (!env) { return; }
	var count = Number(String(out == null ? '' : out).trim());
	var unread = Number.isSafeInteger(count) && count > 0;
	env.style.display = unread ? '' : 'none';
	if (unread) { env.dataset.unread = count > 99 ? '99+' : String(count); }
	else { delete env.dataset.unread; }
	env.title = _('Unread SMS — open Incoming') + (unread ? ' (' + count + ')' : '');
	env.setAttribute('aria-label', env.title);
}

function updateSmsEnvelope() {
	if (!document.getElementById('smsenv')) { return; }
	if (_smsEnvBusy || Date.now() - _smsEnvAt < 15000) { return; }
	_smsEnvBusy = true;
	_smsEnvAt = Date.now();
	var _args = [ 'newcount' ];
	if (pageModemPath) { _args.push('for=' + pageModemPath); }
	L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/smsbridge.sh', _args), '')
		.then(forPage(paintSmsEnvelope))
		.then(function() { _smsEnvBusy = false; }, function() { _smsEnvBusy = false; });
}

function finishAndroidSwitch(json) {
	if (_androidSwitchSlot !== null && json.backend === 'android'
		&& String(Number(json.android_slot) + 1) === _androidSwitchSlot && String(json.data_state) === '2') {
		clearModemBusy(true);
	}
}

function switchSimSlot(id, label, type, ev) {
	ev.preventDefault();
	if (type === 'android') { _androidSwitchSlot = String(id); setModemBusy(_('Switching the mobile-data SIM…'), 15); }
	if (type !== 'android') { ui.showModal(null, E('p', { 'class': 'spinning' }, _('Switching SIM slot...'))); }
	var args = [ 'set', String(id) ];
	if (pageModemPath) { args.push('for=' + pageModemPath); }
	return fs.exec('/usr/share/5gmodem/simslot.sh', args).then(forPage(function(res) {
		if (type !== 'android') { ui.hideModal(); }
		var result = {};
		try { result = JSON.parse((res && res.stdout) || '{}') || {}; } catch (e) {}
		var ok = (type === 'android') ? result.ok === true : result.result === 'ok' || result.ok === true;
		if (!ok && type === 'android') { clearModemBusy(true); }
		if (ok && type !== 'android') { setModemBusy(_('The modem is restarting after the SIM switch…')); }
		var notification = E('p', ok ? _('SIM slot switched: %s').format(label) : _('SIM slot switch failed'));
		if (ui.addTimeLimitedNotification) { ui.addTimeLimitedNotification(null, notification, 6000, ok ? 'info' : 'error'); }
		else { ui.addNotification(null, notification, ok ? 'info' : 'error'); }
		if (ok) { pollSlotUntilSwitched(id, [ 3000, 8000, 15000, 25000, 40000, 60000, 90000 ]); }
	})).catch(forPage(function() { if (type === 'android') { clearModemBusy(true); } else { ui.hideModal(); } }));
}

function renderSimSlots(st, cb) {
	var box = document.getElementById('simslotn');
	if (!box) { if (cb) { cb(null); } return; }
	if (!st.slots || st.slots.length < 2) {
		if (!simSlotsSeen) { box.style.display = 'none'; }
		if (cb) { cb(null); }
		return;
	}
	simSlotsSeen = true;
	if (cb) { cb(st); }
	if (sameRender(box, JSON.stringify(st))) { return; }
	box.innerHTML = '';
	st.slots.forEach(function(slot) {
		var active = String(st.active) === String(slot.id);
		var noCard = slot.present !== undefined && String(slot.present) === '0';
		box.appendChild(E('button', {
			'class': 'btn cbi-button' + (active ? ' tg-current' : '') + (noCard && !active ? ' tg-slot-empty' : ''),
			'title': noCard ? _('Slot is empty (no SIM inserted)') : null,
			'disabled': (st.writable === false || (st.type === 'android' && noCard)) ? true : null,
			'click': function(ev) {
				if (active || st.writable === false || (st.type === 'android' && noCard)) { ev.preventDefault(); return; }
				return switchSimSlot(slot.id, slot.label, st.type, ev);
			}
		}, [ slot.label ]));
	});
	box.style.display = '';
}

// This tab only needs to remember which port last had a second slot.
// Never restore a button, SIM identity or active slot from that hint.
function slotRowHint(multiple) {
	try {
		var key = '5gm-slot-row';
		var known = !!pageModemPath && window.sessionStorage.getItem(key) === pageModemPath;
		if (multiple === undefined) { return known; }
		if (multiple && pageModemPath && !known) { window.sessionStorage.setItem(key, pageModemPath); }
		if (!multiple && known) { window.sessionStorage.removeItem(key); }
	} catch (e) { /* Storage is optional. */ }
	return false;
}
var slotsInflight = false;
function loadSimSlots(cb) {
	if (slotsInflight) { if (cb) { cb(null); } return; }
	slotsInflight = true;
	var args = [ 'status' ];
	if (pageModemPath) { args.push('for=' + pageModemPath); }
	L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/simslot.sh', args), '').then(forPage(function(out) {
		slotsInflight = false;
		var box = document.getElementById('simslotn');
		if (box) { box.classList.remove('tg-slot-pending'); }
		var status;
		try { status = JSON.parse(out) || {}; } catch (e) { if (cb) { cb(null); } return; }
		if (Array.isArray(status.slots) && status.slots.length) { slotRowHint(status.slots.length > 1); }
		renderSimSlots(status, cb);
	}, function() { if (cb) { cb(null); } })).catch(function() {
		slotsInflight = false;
		if (cb) { cb(null); }
	});
}

var _extScope = '';
var _ipLast = { v4: '', v6: '' };

function paintIpRow(kind) {
	var v4 = (kind === 'v4');
	var row = document.getElementById(v4 ? 'modemipn' : 'modemip6n');
	var val = document.getElementById(v4 ? 'modemip' : 'modemip6');
	if (!row || !val) { return; }
	var local = _ipLast[kind];
	// The empty scope belongs to the router's default route, not this modem.
	var st = _extScope ? extip.state(_extScope) : {};
	var ext = v4 ? st.ip : st.ip6;
	if (!local && !ext) { row.style.display = 'none'; val.textContent = ''; return; }
	var src = v4 ? st.src : st.src6;
	var country = v4 || st.cc6 == null ? st.cc : st.cc6;
	var srcTxt = src ? (' (' + src + ')') : '';
	var same = !!(ext && ext === local);
	val.classList.toggle('has-ext', !!(local && ext && !same));
	row.style.display = '';
	// Called twice per poll tick: keep the nodes (and an open tooltip) when nothing changed.
	if (sameRender(val, [ local || '', ext || '', country || '', srcTxt ].join('|'))) { return; }
	var extEl = function(tip) {
		return E('span', { 'class': 'tginfo-extip', 'data-tooltip': tip },
			extip.withFlag(ext, country));
	};
	var kids;
	if (!local) {
		kids = [ extEl(_('External address as seen from the internet%s').format(srcTxt)) ];
	} else if (!ext) {
		kids = [ E('span', { 'class': 'tginfo-locip' }, local) ];
	} else if (same) {
		kids = [ extEl(_('The address is public: the interface has exactly what the internet sees%s').format(srcTxt)) ];
	} else {
		kids = [
			E('span', { 'class': 'tginfo-locip' }, local),
			E('span', { 'class': 'tginfo-extsep' }, '|'),
			extEl(_('External address as seen from the internet%s').format(srcTxt))
		];
	}
	dom.content(val, kids);
}

function applyExtIp() {
	paintIpRow('v4');
	paintIpRow('v6');
	var box = document.querySelector('#modem-info-block.tg-db-ready');
	if (box) { networkcard.summaryAddresses(box, true); }
}

function updateIpRows(json) {
	var iface = json.iface && json.iface !== '-' ? json.iface : '';
	if (iface !== _extScope) {
		if (_extScope) { extip.unwatch(_extScope); }
		_extScope = iface;
	}
	if (_extScope) { extip.watch(_extScope); }
	_ipLast.v4 = (json.ipaddr  && json.ipaddr  != '-') ? json.ipaddr  : '';
	_ipLast.v6 = (json.ipaddr6 && json.ipaddr6 != '-') ? json.ipaddr6 : '';
	applyExtIp();
}

function SIMdata(data) {
	var sdata = {};
	if (data && typeof data === 'object') { sdata = data; }
	else { try { sdata = JSON.parse(data) || {}; } catch (e) {} }

	var rows = [];
	if (sdata.simslot != null && String(sdata.simslot).length > 0 && sdata.simslot != '-')
		rows.push(_('SIM Slot'), sdata.simslot);
	rows.push(_('SIM IMSI'), sdata.imsi || '-');
	rows.push(_('SIM ICCID'), sdata.iccid || '-');
	rows.push(_('Modem IMEI'), sdata.imei || '-');
	if (sdata.phone && /^\+?\d{4,15}$/.test(sdata.phone))
		rows.push('MSISDN', mutil.formatPhone(sdata.phone, sdata));
	return ui.itemlist(E('span'), rows);
}

var _GLOSS = null;
function gl(term) {
	if (!_GLOSS) {
		var QT = mutil.QUAL_T;
		_GLOSS = {
			'RSRP': _('Signal strength received from the cell tower. On LTE and 5G %d dBm or better is excellent, below %d dBm is poor.').format(QT.lte.rsrp[2], QT.lte.rsrp[0]),
			'RSRQ': _('Signal quality. On LTE %d dB or better is excellent, below %d dB is poor; on 5G below %d dB is poor.').format(QT.lte.rsrq[2], QT.lte.rsrq[0], QT.nr.rsrq[0]),
			'SINR': _('Signal-to-noise ratio. On LTE and 5G %d dB or better is excellent, below %d dB is poor.').format(QT.lte.sinr[2], QT.lte.sinr[0]),
			'RSSI': _('Total power received in the channel, including noise and interference. On LTE %d dBm or better is excellent, below %d dBm is poor.').format(QT.lte.rssi[2], QT.lte.rssi[0]),
			'CSQ': _('Signal quality index reported by the modem: 0-31, higher is better.'),
			'TAC': _('Tracking area code: a group of cells of the operator network.'),
			'LAC': _('Location area code in 2G/3G networks.'),
			'Cell ID': _('Identifier of the cell the modem is connected to.'),
			'eNB ID': _('Number of the base station. Used to find it on coverage maps.'),
			'MCC MNC': _('Country code and operator code.'),
			'PCI': _('Physical cell identity on the radio interface.'),
			'EARFCN': _('Number of the LTE radio channel (frequency).'),
			'Path loss': _('How much the signal weakens on its way from the tower.'),
			'TX power': _('Transmit power of the modem right now.'),
			'CQI': _('Channel quality estimated by the modem: 0-15, higher is better.'),
			'RI': _('Transmission rank: how many parallel data streams the network is really sending. 1 means SISO, 2 means MIMO 2x2.'),
			'UE category': _('LTE speed category of the modem.'),
			'Max speed': _('What the modem itself can do. Not the speed of the current connection.'),
			'Operator limit': _('Speed ceiling the operator set for this connection (AMBR) and its QoS class (QCI). A low value explains a slow connection with a good signal.'),
			'VoLTE': _('Voice calls over the LTE network, without falling back to 3G.'),
			'Band': _('LTE frequency band.'),
			'BW': _('Channel bandwidth: wider is faster.'),
			'MIMO': _('Number of parallel data streams.'),
			'Mod': _('Modulation: higher QAM means faster data.'),
			'CC': _('Component carrier: PCC is the main one, SCC are added by carrier aggregation.')
		};
	}
	var t = _GLOSS[term];
	var lbl = _(term);
	return t ? E('span', { 'class': 'tg-gloss', 'title': t }, lbl) : lbl;
}

var CELL_ROWS = [
	{ id: 'mccmnc', text: function(j) {
		var m = mutil.cellVal(j.operator_mcc), n = mutil.cellVal(j.operator_mnc);
		return (m && n) ? (m + ' ' + n) : ''; } },
	{ id: 'lac', text: function(j) { return (j.backend === 'android' ? (mutil.decHexPair(j.tac_d, j.tac_h) || mutil.decHexPair(j.tac_dec, j.tac_hex)) : '') || mutil.decHexPair(j.lac_dec, j.lac_hex); } },
	{ id: 'tac', text: function(j) {
		if (j.backend === 'android') { return ''; }
		return mutil.decHexPair(j.tac_d, j.tac_h) || mutil.decHexPair(j.tac_dec, j.tac_hex); } },
	{ id: 'pathloss', text: function(j) { return mutil.cellVal(j.pathloss); } },
	{ id: 'txpower',  text: function(j) {
		return mutil.cellVal(j.txpower) || (j.tx_idle === '1' ? _('registered, idle') :
			j.gps_radio_limit === '1' ? _('Unavailable while GPS is on') : ''); } },
	{ id: 'cqi',      text: function(j) { return mutil.cellVal(j.cqi); } },
	{ id: 'ri',       text: function(j) { return mutil.cellVal(j.ri); } },
	{ id: 'uecat',    text: function(j) { return mutil.cellVal(j.uecat); } },
	{ id: 'maxrate',  text: function(j) {
		var d = mutil.cellVal(j.maxdl), u = mutil.cellVal(j.maxul);
		return (d && u) ? (d + ' / ' + u + ' ' + _('Mbps')) : ''; } },
	{ id: 'ambr',     text: function(j) {
		var d = mutil.cellVal(j.ambrdl), u = mutil.cellVal(j.ambrul);
		var label = j.backend === 'fg360' ? '5QI' : 'QCI';
		var q = mutil.cellVal(j.backend === 'fg360' ? j.qos_5qi : j.qci);
		return (d && u) ? (d + ' / ' + u + ' ' + _('Mbps') + (q ? ' · ' + label + ' ' + q : '')) : ''; } },
	{ id: 'imsreg', text: function(j) {
		return j.ims_registration === '1' ? _('Yes') : j.ims_registration === '0' ? _('No') : ''; } },
	{ id: 'volte',    text: function(j) {
		if (j.backend === 'android') { return j.volte === '1' ? _('Yes') : (j.volte === '0' ? _('No') : ''); }
		return mutil.cellVal(j.volte); } },
	{ id: 'pband', always: true, text: function(j) {
		var b = mutil.cellVal(j.pband);
		if (j.uarfcn && j.radio_metrics) {
			return [ b, j.psc != null ? 'PSC ' + j.psc : '', 'UARFCN ' + j.uarfcn ].filter(Boolean).join(' | ');
		}
		var p = mutil.cellVal(j.pci), e = mutil.cellVal(j.earfcn);
		if (!b) { return p ? ('- | ' + p + (e ? ' ' + e : '')) : '-'; }
		return (p && e) ? (b + ' | ' + p + ' ' + e) : b; } },
	{ id: 'enbid', render: function(j, el, c4) {
		var val = mutil.cellVal(j.enbid);
		if (c4 && c4.tech === 3) { val = String(c4.number); }
		setRowVisible(el, !!val);
		if (!val) { el.textContent = '-'; return; }
		if (c4 && c4.tech === 3) {
			if (!sameRender(el, 'enb|' + val + '|' + c4.url)) {
				el.innerHTML = '';
				el.appendChild(mapPinButton(c4, val));
			}
		} else if (!sameRender(el, 'plain|' + val)) {
			el.textContent = val;
		} } },
	{ id: 'cid', render: function(j, el, c4) {
		var t = mutil.decHexPair(j.cid_dec, j.cid_hex);
		setRowVisible(el, !!t);
		var url4 = (c4 && c4.tech !== 3 && mutil.cellVal(j.cid_dec)) ? c4.url : null;
		if (url4) {
			if (!sameRender(el, 'cid|' + j.cid_dec + '|' + url4)) {
				el.innerHTML = '';
				el.appendChild(mapPinButton(c4, j.cid_dec));
			}
		} else if (!sameRender(el, 'plain|' + (t || '-'))) {
			el.textContent = t || '-';
		} } }
];
function renderCellRows(json) {
	var cell = mutil.fourcellsServingCell(json);
	var c4 = cell.url ? cell : null;
	CELL_ROWS.forEach(function(r) {
		var el = document.getElementById(r.id);
		if (!el) { return; }
		if (r.render) { r.render(json, el, c4); return; }
		var t = '';
		try { t = r.text(json) || ''; } catch (e) { t = ''; }
		// Isolate just the cell identifier so the band and channel never move.
		var parts = r.id === 'pband' && t.match(/^(.*?\s\|\s(?:PSC )?)(\S+)( .*)?$/);
		if (parts && !parts[2].startsWith('UARFCN')) {
			dom.content(el, [ parts[1], E('span', { 'class': 'tg-private-field' }, parts[2]), parts[3] || '' ]);
		} else {
			el.textContent = t || '-';
		}
		if (!r.always) { setRowVisible(el, !!t); }
	});
}

function setRowVisible(view, hasData) {
	var tr = view && view.parentNode;
	if (!tr) { return; }
	if (hasData) {
		tr.style.display = '';
		tr.removeAttribute('data-empty');
		tr.setAttribute('data-hadata', '1');
		return;
	}
	if (tr.getAttribute('data-hadata') === '1') { return; }
	var n = (parseInt(tr.getAttribute('data-empty'), 10) || 0) + 1;
	tr.setAttribute('data-empty', String(n));
	if (n >= 3) { tr.style.display = 'none'; }
}

var IS_PROTON = (function() {
	var base = String((window.L && L.env && L.env.mediaurlbase) || '');
	if (/proton2025/.test(base)) { return true; }
	return !!document.querySelector('link[href*="proton2025"]');
})();

function paintMetricCell(td, key, v, text, rat, cap) {
	networkcard.paintMetricCell(E, td, key, v, text, rat || _qualRat, cap, IS_PROTON);
}

function renderNeighbors(json) {
	var wrap = document.getElementById('nb-comp');
	var tbl = document.getElementById('nb-table');
	if (!wrap || !tbl) { return; }
	var list = (json && Array.isArray(json.neighbors)) ? json.neighbors : [];
	if (!list.length) {
		if (json && (json.backend === 'android' || json.backend === 'fg360')) { wrap.style.display = 'none'; return; }
		if (wrap.getAttribute('data-hadata') !== '1') { wrap.style.display = 'none'; }
		else { nbLockNote(json); }
		return;
	}
	wrap.style.display = '';
	wrap.setAttribute('data-hadata', '1');
	var channelHead = document.getElementById('nb-channel-title');
	var hasNr = list.some(function(c) { return c.rat === 'nr'; });
	if (channelHead && !sameRender(channelHead, hasNr ? 'mixed' : 'lte')) {
		dom.content(channelHead, hasNr ? [ gl('EARFCN'), ' / NR-ARFCN' ] : [ gl('EARFCN') ]);
	}
	var dash = function(v) { return (v === undefined || v === null || v === '') ? '-' : String(v); };

	var have = tbl.querySelectorAll('.nb-row').length;
	var need = Math.max(list.length, have);
	var k;
	for (k = have; k < need; k++) {
		tbl.appendChild(E('tr', { 'class': 'tr nb-row' }, [
			E('td', { 'class': 'td left' }, []),
			E('td', { 'class': 'td left', 'data-l': 'Band' }, []),
			E('td', { 'class': 'td', 'data-l': 'PCI' }, []),
			E('td', { 'class': 'td', 'data-l': 'EARFCN' }, []),
			E('td', { 'class': 'td', 'data-l': 'RSRP', 'data-m': 'rsrp' }, []),
			E('td', { 'class': 'td', 'data-l': 'RSRQ', 'data-m': 'rsrq' }, []),
			E('td', { 'class': 'td', 'data-l': 'RSSI', 'data-m': 'rssi' }, []),
			E('td', { 'class': 'td nb-lock' }, [])
		]));
	}
	var rows = tbl.querySelectorAll('.nb-row');
	for (k = 0; k < list.length && k < rows.length; k++) {
		var row = rows[k];
		var td = row.querySelectorAll('td');
		var c = list[k];
		var isNr = c.rat === 'nr';
		var rat = isNr ? 'nr' : _qualRat;
		var serving = (String(c.serving) === '1' || c.serving === true);
		row.style.display = '';
		row.className = 'tr nb-row' + (serving ? ' nb-serving' : '');
		td[0].textContent = serving ? _('serving') : _('neighbour');
		if (Number.isInteger(c.rxlev) && c.rxlev >= 0 && c.rxlev <= 63) {
			td[0].textContent += ' · RXLEV ' + c.rxlev + '/63';
		}
		td[1].textContent = c.band ? (/^[Bn]\d+$/.test(c.band) ? c.band : 'B' + c.band) : (isNr ? '5G' : '-');
		td[2].textContent = dash(c.pci);
		td[3].setAttribute('data-l', isNr ? 'NR-ARFCN' : 'EARFCN');
		td[3].textContent = dash(c.earfcn);
		paintMetricCell(td[4], 'rsrp', c.rsrp, null, rat);
		paintMetricCell(td[5], 'rsrq', c.rsrq, null, rat);
		paintMetricCell(td[6], 'rssi', c.rssi, null, rat, c.rsrq);
		if (td[7]) { nbLockCell(td[7], c, serving); }
	}
	for (; k < rows.length; k++) { rows[k].style.display = 'none'; }
	nbLockNote(json);
}

function _nbSame(lk, ear, pci) {
	return !!lk && String(lk.ear) === String(ear) && (lk.pci == null || String(lk.pci) === String(pci));
}

// One place for the lock: state, Unlock, and a warning when the modem stays on another cell.
function nbLockNote(json) {
	var wrap = document.getElementById('nb-comp');
	if (!wrap) { return; }
	var box = document.getElementById('nb-locknote');
	if (!box) { box = E('div', { 'id': 'nb-locknote', 'style': 'margin-top:.4em' }); wrap.appendChild(box); }
	var lk = bandsui.lockedCell ? bandsui.lockedCell() : null;
	var busy = bandsui.opActive && bandsui.opActive();
	if (!lk || busy) { box.style.display = 'none'; box.removeAttribute('data-sig'); return; }
	var se = String((json || {}).earfcn || ''), sp = String(json && json.pci != null ? json.pci : '');
	var known = se && se !== '-' && sp && sp !== '-';
	var off = known && !lk.saved && !_nbSame(lk, se, sp);
	var sig = [ lk.ear, lk.pci, lk.saved, off ? se + '/' + sp : '' ].join('|');
	box.style.display = '';
	if (box.getAttribute('data-sig') === sig) { return; }
	box.setAttribute('data-sig', sig);
	var kids = [
		E('span', { 'style': 'margin-right:.6em' }, [ lk.saved
			? _('Saved lock (unconfirmed): %s').format('EARFCN ' + lk.ear + (lk.pci != null ? ', PCI ' + lk.pci : ''))
			: lk.pci != null
			? _('Locked to cell: EARFCN %s, PCI %s').format(lk.ear, lk.pci)
			: _('Locked to frequency: EARFCN %s').format(lk.ear) ]),
		E('button', {
			'class': 'btn cbi-button cbi-button-negative',
			'style': 'padding:1px 9px',
			'title': lk.pci == null ? _('Unlock') : lk.saved ? _('Reset cell lock') : _('Locked to this cell. Click to unlock'),
			'click': function(ev) { ev.preventDefault(); bandsui.unlockCell(); }
		}, [ lk.pci == null ? _('Unlock') : _('Unlock cell') ])
	];
	if (off) {
		kids.push(E('div', { 'class': 'tg-nb-lockwarn' }, [
			_('The modem is still on EARFCN %s, PCI %s: the lock has not taken effect. The cell may be out of reach.').format(se, sp)
		]));
	}
	dom.content(box, kids);
}

function nbLockCell(td, c, serving) {
	var ear = c.earfcn, pci = c.pci;
	var frequency = bandsui.earfcnOnly && bandsui.earfcnOnly();
	var ok = c.rat !== 'nr' && /^\d{1,5}$/.test(String(ear)) &&
		(frequency || (/^\d{1,3}$/.test(String(pci)) && Number(pci) <= 503));
	var lk = bandsui.lockedCell && bandsui.lockedCell();
	var here = ok && lk && !lk.saved && _nbSame(lk, ear, pci);
	var can = ok && bandsui.cellLockWritable && bandsui.cellLockWritable();
	if (!can) {
		if (td.getAttribute('data-lk')) { td.removeAttribute('data-lk'); dom.content(td, ''); }
		return;
	}
	var key = ear + ':' + pci + (frequency ? ':freq' : '') + (here ? ':on' : '');
	if (td.getAttribute('data-lk') === key) { return; }
	td.setAttribute('data-lk', key);
	var btn = E('button', {
		'class': 'btn cbi-button ' + (here ? 'cbi-button-negative' : 'cbi-button-action'),
		'style': 'padding:1px 9px;display:inline-flex;align-items:center;justify-content:center;gap:.35em;white-space:nowrap',
		'title': frequency ? (here ? _('Unlock') : _('Lock frequency')) + ' · EARFCN ' + ear : here ? _('Locked to this cell. Click to unlock')
			: _('Lock to this cell (EARFCN %s, PCI %s)').format(ear, pci),
		'click': function(ev) {
			ev.preventDefault();
			if (td.getAttribute('data-lk') !== key || !bandsui.cellLockWritable() ||
			    frequency !== (bandsui.earfcnOnly && bandsui.earfcnOnly())) { return; }
			if (here) { bandsui.unlockCell(); } else { bandsui.lockCell(String(ear), pci); }
		}
	});
	btn.innerHTML = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display:block;flex:none"><rect x="5" y="11" width="14" height="10" rx="1"></rect><path d="M8 11V7a4 4 0 0 1 8 0v4"></path></svg>';
	btn.appendChild(E('span', {}, [ frequency ? (here ? _('Unlock') : _('Lock frequency')) : here ? _('Unlock cell') : _('Lock cell') ]));
	btn.setAttribute('aria-label', btn.title);
	dom.content(td, btn);
}

function caSummary(json) {
	var n = 0, bw = 0;
	var mhz = function(v) { var m = String(v || '').match(/(\d+(?:\.\d+)?)\s*MHz/i); return m ? parseFloat(m[1]) : 0; };
	var p = String(json.pband || '').trim();
	if (p && p !== '-') { n++; bw += mhz(mutil.caSplitBand(p).bw) || mhz(json.bandwidth); }
	for (var i = 1; i <= 4; i++) {
		var b = String(json['s' + i + 'band'] || '').trim();
		if (!b || b === '-' || /deactiv|inactiv/i.test(String(json['s' + i + 'state'] || ''))) { continue; }
		n++;
		bw += mhz(mutil.caSplitBand(b).bw);
	}
	var phoneN = parseInt(json.android_ca_carriers, 10), phoneBw = parseFloat(json.android_ca_bandwidth);
	if (json.backend === 'android' && phoneN > n) { n = phoneN; bw = phoneBw > 0 ? phoneBw : bw; }
	return { n: n, bw: Math.round(bw) };
}

function caTip(ca) {
	return ca.bw ? _('Carrier aggregation: %d carriers combined, %d MHz in total').format(ca.n, ca.bw)
		: _('Carrier aggregation: %d carriers combined').format(ca.n);
}

// Never turn an inferred neighbour match or an NR channel into an LTE lock.
function caLockTarget(json, slot, frequencyOnly) {
	var key = 's' + slot, ear = json[key + 'earfcn'], pci = json[key + 'pci'];
	if (!/^B[1-9]\d*\b/i.test(String(json[key + 'band'] || '').trim()) ||
	    parseInt(json.age, 10) >= 30 || !/^\d{1,5}$/.test(String(ear)) ||
	    (!frequencyOnly && (!/^\d{1,3}$/.test(String(pci)) || Number(pci) > 503))) {
		return null;
	}
	return { rat: 'lte', earfcn: String(ear), pci: frequencyOnly ? '' : String(pci) };
}

function renderCaTable(json) {
	var tbl = document.getElementById('ca-table');
	var sec = document.getElementById('ca-comp');
	if (!tbl) { return; }
	var data = json._ca || caComponents(json);
	var hasPcc = !!data.PCC;
	var caSum = document.getElementById('ca-sum');
	if (caSum) {
		var label = json._caLabel || caLabel(json);
		var caTxt = label.text, caTitle = label.title;
		if (caSum.textContent !== caTxt || caSum.title !== caTitle) { caSum.textContent = caTxt; caSum.title = caTitle; }
		caSum.style.display = caTxt ? '' : 'none';
	}
	var rx = document.getElementById('ca-rx-chains');
	if (rx) {
		var lines = [];
		[1, 2, 3, 4].forEach(function(i) {
			var cc = data['SCC' + i], levels = [];
			if (!cc) return;
			var reading = json._chains && json._chains[i];
			String(reading ? reading.ports : json['s' + i + 'antports'] || '').split(/\s+/).forEach(function(port) {
				var m = /^([1-4]):(-[0-9]{1,3}):$/.exec(port);
				if (m && +m[2] > -140) levels.push('RX' + (m[1] - 1) + ' ' + m[2]);
			});
			if (levels.length) {
				var when = networkcard.readingTime(reading, _);
				lines.push('SCC' + i + ' · ' + cc.band + ' · ' + levels.join(' / ') + ' dBm' + (when ? ' · ' + when : ''));
			}
		});
		rx.textContent = lines.join('\n');
	}
	var note = document.getElementById('ca-neighbor-note');
	if (note) {
		note.hidden = !Object.keys(data).some(function(key) { return !!data[key].neighbor_metrics; });
	}
	if (sec) {
		if (hasPcc) {
			sec.style.display = '';
			sec.removeAttribute('data-empty');
			sec.setAttribute('data-hadata', '1');
		} else if (sec.getAttribute('data-hadata') !== '1') {
			var n = (parseInt(sec.getAttribute('data-empty'), 10) || 0) + 1;
			sec.setAttribute('data-empty', String(n));
			if (n >= 3) { sec.style.display = 'none'; }
		}
	}
	var txt = function(v) { return (v != null && v !== '' && v !== '-') ? String(v) : '-'; };
	function paintCell(td, key, c) {
		if (networkcard.CARRIER_METRICS.indexOf(key) !== -1) {
			networkcard.paintCarrierMetric(E, _, td, key, c, c.rat || qualBandRat(c.band), IS_PROTON);
			return;
		}
		var up = txt(c['ul' + key]);
		td.textContent = up === '-' ? txt(c[key]) : '↓ ' + txt(c[key]) + '\n↑ ' + up;
		td.style.color = '';
		td.style.fontWeight = '';
	}
	var cols = [ 'band', 'bw', 'pci', 'earfcn', 'rsrp', 'rsrq', 'rssi', 'sinr', 'mimo', 'mod', 'state' ];
	var canLockScc = false;
	tbl.querySelectorAll('tr.ca-row').forEach(function(row) {
		var cc = row.getAttribute('data-cc');
		var c = data[cc] || {};
		var tds = row.querySelectorAll('td');
		cols.forEach(function(k, j) { if (tds[j + 1]) { paintCell(tds[j + 1], k, c); } });

		if (cc === 'PCC') { return; }
		var action = row.querySelector('.ca-lock');
		if (action) {
			if (paintCaLock(action, data[cc] && json, cc.slice(3))) { canLockScc = true; }
		}
		var has = !!data[cc];
		if (has) {
			row.style.display = '';
			row.setAttribute('data-hadata', '1');
		} else if (row.getAttribute('data-hadata') !== '1') {
			row.style.display = 'none';
		}
	});
	tbl.classList.toggle('ca-has-action', canLockScc);
}

// Both layouts must use the same reported components and the same lock checks.
// A measured neighbour can fill gaps in the display, never in the lock target.
function caLabel(json) {
	var ca = caSummary(json);
	// "B3+B1": carriers the modem also uploads on (FM350 reports it per secondary carrier)
	var ul = /^[Bn]\d+(\+[Bn]\d+)+$/.test(String(json.ulcc || '')) ? String(json.ulcc) : '';
	var caTxt = ca.n > 1 ? ca.n + 'CA' + (ca.bw ? ' · ' + ca.bw + ' MHz' : '') + (ul ? ' · UL ' + ul : '') : '';
	var caTitle = ca.n > 1 ? caTip(ca) + (ul ? '\n' + _('Upload is aggregated too: %s').format(ul) : '') : '';
	return { text: caTxt, title: caTitle, summary: ca };
}

function caComponents(json) {
	var data = {}, hasPcc = json.pband && json.pband != '-';
	if (hasPcc) {
		var p = mutil.caSplitBand(json.pband);
		data['PCC'] = { band: p.band, bw: p.bw || json.bandwidth, pci: json.pci, earfcn: json.earfcn,
			rsrp: json.rsrp, rsrq: json.rsrq, rssi: json.rssi,
			sinr: sinrUnmeasured(json.sinr, json.rsrq) ? '-' : json.sinr,
			mimo: json.pmimo, mod: json.pmod,
			ulbw: json.pulbw, ulmimo: json.pulmimo, ulmod: json.pulmod,
			state: _('activated') };
	}
	[ '1', '2', '3', '4' ].forEach(function(i) {
		var prefix = 's' + i;
		var st = String(json[prefix + 'state'] || '');
		var sb = mutil.caSplitBand(mutil.cellVal(json[prefix + 'band']));
		var canInfer = json.backend === 'android' && st === 'activated' && !!mutil.cellVal(json[prefix + 'pci']);
		if (sb.band || canInfer) {
			var component = { band: sb.band, bw: sb.bw,
				pci: json[prefix + 'pci'], channel: json[prefix + 'earfcn'],
				rat: qualBandRat(sb.band),
				rsrp: json['s' + i + 'rsrp'], rsrq: json['s' + i + 'rsrq'],
				rssi: json['s' + i + 'rssi'], sinr: json['s' + i + 'sinr'],
				ulbw: json[prefix + 'ulbw'], ulmimo: json[prefix + 'ulmimo'], ulmod: json[prefix + 'ulmod'],
				mimo: json['s' + i + 'mimo'], mod: json['s' + i + 'mod'],
				state: (st === 'activated') ? _('activated')
					: (st === 'deactivated') ? _('deactivated') : '' };
			if (!/deactiv|inactiv/i.test(st)) {
				component = networkcard.carrierFromNeighbor(component,
					{ pci: json.pci, channel: json.earfcn }, json.neighbors, json.age, canInfer);
			}
			component.earfcn = component.channel;
			data['SCC' + i] = component;
		}
	});
	return data;
}

function paintCaLock(action, json, slot) {
	var target = json && bandsui.cellLockWritable() && caLockTarget(json, slot, bandsui.earfcnOnly());
	nbLockCell(action, target || {}, false);
	return !!target;
}

function detectBoxedHeading() {
	if (document.documentElement.hasAttribute('data-tg-h3')) { return; }
	document.documentElement.setAttribute('data-tg-h3', '1');
	var probe = E('div', { 'class': 'cbi-section tginfo',
		'style': 'position:absolute;left:-9999px;top:0;visibility:hidden' }, [ E('h3', {}, 'x') ]);
	document.body.appendChild(probe);
	var pad = parseFloat(getComputedStyle(probe.firstChild).paddingLeft) || 0;
	document.body.removeChild(probe);
	if (pad >= 8) { document.documentElement.classList.add('tg-boxed-h3'); }
}
if (document.body) { detectBoxedHeading(); }
else { document.addEventListener('DOMContentLoaded', detectBoxedHeading); }

function sameRender(el, sig) {
	if (!el) { return false; }
	if (el.getAttribute('data-sig') === sig) { return true; }
	el.setAttribute('data-sig', sig);
	return false;
}

var mmIdx = '';
var ifaceProtoIsMM = false;
var pageModemPath = '';

// Write actions wait for a tab switch still running on the router (modemswitch.sh switch takes
// seconds): the scripts act on uci active_modem, which is the previous modem until it returns.
// Every write also names the page modem (for=<usb path>, read when the action starts), so it
// cannot land on another modem when active_modem is not the one shown. Only for scripts that
// take for=: reboot_modem.sh here.
function forArgs(args) {
	return pageModemPath ? (args || []).concat([ 'for=' + pageModemPath ]) : args;
}
function execW(bin, args) {
	var p = window.__5gmSwitchP || Promise.resolve();
	var a = forArgs(args);
	return p.then(forPage(function() { return fs.exec(bin, a); }));
}
var pollTickFn = null;
var metricsEpoch = 0, pendingMetrics = null, usbGeneration = '';

function resetStickyForModem() {
	// Clear all projections of the old reading before starting any RPC.
	[ 'signal', 'operator', 'connst', 'modem', 'fw', 'cport', 'protocol', 'sim',
		'modemname-text', 'modemchips', 'simtip', 'sc-text', 'sc-advice', 'location', 'apnline' ].forEach(function(id) {
		var el = document.getElementById(id);
		if (!el) { return; }
		el.removeAttribute('data-sig');
		el.removeAttribute('title');
		el.textContent = id === 'modemname-text' ? _('Modem') : '';
		if (id === 'sc-text' && el.parentElement) { el.parentElement.removeAttribute('title'); }
		if (id === 'apnline' || id === 'location') { el.style.display = 'none'; }
	});
	[ 'router-admin-link', 'webpass-hint', 'usbflap-warn', 'dbgmode-btn' ].forEach(function(id) {
		var el = document.getElementById(id);
		if (el) { el.remove(); }
	});
	var lamp = document.getElementById('sc-lamp'), mark = document.getElementById('stale-mark');
	if (lamp) { lamp.className = 'netpri-svcdot'; }
	if (mark) { mark.hidden = true; }
	updateSimIcon('', '');
	renderBattery({});
	networkcard.paintTemperatures(E, _, document.getElementById('tempsn'), document.getElementById('tempn'), '', false);
	networkcard.METRICS.forEach(function(metric) {
		networkcard.paintMetric(E, _, document.getElementById(metric[0]), {values: {}}, metric[0]);
	});
	_qualRat = 'lte';
	var drop = function(el) {
		if (!el) { return; }
		[ 'data-hadata', 'data-empty', 'data-sig' ].forEach(function(a) { el.removeAttribute(a); });
	};
	CELL_ROWS.forEach(function(r) {
		var el = document.getElementById(r.id);
		if (!el) { return; }
		drop(el); drop(el.parentNode);
		el.textContent = '-';
	});
	var t = document.getElementById('temp');
	if (t) {
		drop(t); drop(t.parentNode);
		t.textContent = '-';
		t.removeAttribute('title');
		if (t.parentNode) { t.parentNode.style.display = 'none'; }
	}
	var pv = document.getElementById('phone');
	if (pv) {
		pv.removeAttribute('data-hadata');
		pv.removeAttribute('data-imsi');
		pv.textContent = '';
		pv.style.display = 'none';
	}
	var mv = document.getElementById('mode');
	if (mv) { mv.textContent = '-'; mv.removeAttribute('data-mh'); networkcard.paintRank(mv.parentElement, _, {}); }
	var _mibR = document.getElementById('modem-info-block');
	if (_mibR) { _mibR.removeAttribute('data-rat'); _mibR.removeAttribute('data-modern-rat'); }
	var nbw = document.getElementById('nb-comp');
	if (nbw) {
		drop(nbw);
		nbw.style.display = 'none';
		nbw.querySelectorAll('.nb-row').forEach(function(r) { r.parentNode.removeChild(r); });
	}
	var apb = document.getElementById('antports-block');
	var apt = document.getElementById('antports-table');
	if (apb) { drop(apb); apb.style.display = 'none'; }
	if (apt) { drop(apt); apt.innerHTML = ''; }
	var rxl = document.getElementById('rxdiv-line');
	if (rxl) { drop(rxl); rxl.textContent = ''; rxl.style.display = 'none'; }
	var cas = document.getElementById('ca-comp');
	if (cas) {
		drop(cas);
		cas.style.display = 'none';
		cas.querySelectorAll('tr.ca-row').forEach(function(r) {
			drop(r);
			if (r.getAttribute('data-cc') !== 'PCC') { r.style.display = 'none'; }
		});
	}
	_connBase = null;
	_advSticky = false;
	_lastJson = null;
	_readChains = networkcard.antennaCache();
	usbGeneration = '';
}

function switchModemInPlace(path, replaced) {
	if (!path || (!replaced && path === pageModemPath)) { return; }
	pageModemPath = String(path);
	var epoch = ++metricsEpoch;
	pendingMetrics = null;
	clearDriverHints();
	_histSeedAt = 0;
	try { window.sessionStorage.setItem('5gm-tab', pageModemPath); } catch (e) {}
	ifaceProtoIsMM = false;
	mmIdx = '';
	_inPlaceAt = Date.now();
	foreignTicks = 0;
	simSlotsSeen = false;
	slotImsiSeen = null;
	slotIdleTicks = 1;
	slotsInflight = false;
	_smsEnvAt = 0;
	paintSmsEnvelope(0);
	var _ssb = document.getElementById('simslotn');
	if (_ssb) { _ssb.style.display = 'none'; _ssb.innerHTML = ''; _ssb.removeAttribute('data-sig'); }
	resetStickyForModem();
	updateIpRows({});
	initPowerBtn();
	histDraw(null);
	if (typeof bandsui.resetForModem === 'function') { bandsui.resetForModem(); }
	clearModemBusy(true);
	if (typeof mobileview.reset === 'function') { try { mobileview.reset(); } catch (e) {} }
	loadMmIdx();
	if (modemtabs.refreshEsimTab) { modemtabs.refreshEsimTab(); }
	if (modemtabs.refreshUssdTab) { modemtabs.refreshUssdTab(); }
	if (modemtabs.refreshGpsTab) { modemtabs.refreshGpsTab(); }
	L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', [ 'peek', pageModemPath ]), '{}')
		.then(function(out) {
			if (metricsEpoch !== epoch || _lastJson) { return; }
			var j = null; try { j = JSON.parse(out); } catch (e) {}
			if (j && (j.modem || j.signal)) { applyMetrics(j); }
			else { setModemBusy(_('Switching to the modem…')); }
		});
	if (typeof pollTickFn === 'function') {
		pollTickFn();
		window.setTimeout(function() { if (metricsEpoch === epoch && pollTickFn) { pollTickFn(); } }, 900);
		window.setTimeout(function() { if (metricsEpoch === epoch && pollTickFn) { pollTickFn(); } }, 2200);
	}
}
var foreignTicks = 0;
var _inPlaceAt = 0;
var _mmIdxAt = 0;

function forPage(fn, onStale) {
	var p = pageModemPath, epoch = metricsEpoch;
	return function(v) {
		if (p !== pageModemPath || epoch !== metricsEpoch) { return onStale ? onStale(v) : undefined; }
		return fn(v);
	};
}

function loadMmIdx() {
	var args = [ 'mmindex' ];
	if (pageModemPath) { args.push(pageModemPath); }
	return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/modemswitch.sh', args), '')
		.then(forPage(function(idx) { mmIdx = String(idx || '').trim(); }));
}

var onBlockExpand = {};
function blockExpanded(key) {
	if (document.documentElement.classList.contains('tg-modern')) { return true; }
	try { return localStorage.getItem('5gm-blk-' + key) !== '0'; } catch (e) { return true; }
}
// The same live forms move between Classic and widgets. Keep the actual
// open state in sync for band loading and history, without saving a toggle.
function setBlockOpen(section, expanded) {
	var body = section.querySelector('.tg-collapse');
	if (expanded === body.classList.contains('open')) { return; }
	var key = section.dataset.blk;
	body.classList.toggle('open', expanded);
	section.querySelector('.tg-block-title').style.marginBottom = expanded ? '.5em' : '0';
	section.querySelector('.tg-block-chevron').style.transform = 'rotate(' + (expanded ? '180' : '0') + 'deg)';
	if (expanded && typeof onBlockExpand[key] === 'function') { onBlockExpand[key](); }
}
window.addEventListener('tg-design-change', function() {
	document.querySelectorAll('#view [data-blk] > .tg-block-title').forEach(function(title) {
		var section = title.parentNode;
		setBlockOpen(section, blockExpanded(section.dataset.blk));
	});
});
function collapsibleSection(key, titleText, content, extraAttrs) {
	var expanded = blockExpanded(key);
	var chev = E('span', { 'class': 'tg-block-chevron', 'style': 'display:inline-flex;transition:transform .15s ease;transform:rotate(' + (expanded ? '180' : '0') + 'deg)' });
	chev.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><path d="M7 10l5 5 5-5z"/></svg>';
	var inner = E('div', { 'class': 'tg-collapse-inner' }, content);
	var body = E('div', { 'class': 'tg-collapse' + (expanded ? ' open' : '') }, [ inner ]);
	var title = E('h3', {
		'class': 'tg-block-title',
		'style': 'display:flex;align-items:center;gap:.35em;cursor:pointer;user-select:none;margin-bottom:' + (expanded ? '.5em' : '0'),
		'click': function() {
			if (document.documentElement.classList.contains('tg-modern')) { return; }
			var exp = !body.classList.contains('open');
			try { localStorage.setItem('5gm-blk-' + key, exp ? '1' : '0'); } catch (e) {}
			setBlockOpen(title.parentNode, exp);
		}
	}, [ chev, E('span', {}, titleText) ]);
	var attrs = { 'class': 'cbi-section tginfo', 'data-blk': key };
	if (extraAttrs) { for (var k in extraAttrs) { attrs[k] = extraAttrs[k]; } }
	return E('div', attrs, [ title, body ]);
}
onBlockExpand['freq'] = function() {
	if (typeof bandsui.loadBands === 'function') { bandsui.loadBands(); }
};

var HIST_SPAN = 600, HIST_MIN_SPAN = 120, HIST_CAP = 240, HIST_GAP = 20, HIST_W = 300, HIST_H = 64;
var HIST_KEYS = [ [ 'rsrp', 'RSRP', 'dBm' ], [ 'rsrq', 'RSRQ', 'dB' ], [ 'sinr', 'SINR', 'dB' ], [ 'rssi', 'RSSI', 'dBm' ] ];
var _histOn = true, _hist = null, _histUi = null;
function histNum(v) {
	var n = parseFloat(v);
	return (v == null || v === '' || v === '-' || !isFinite(n)) ? null : n;
}
function histId(v) {
	var s = String(v == null ? '' : v).trim();
	return (s === '' || s === '-') ? '' : s;
}
function histStore() {
	if (_hist) { return _hist; }
	_hist = {};
	try {
		var o = JSON.parse(window.sessionStorage.getItem('5gm-hist') || '{}') || {};
		var now = Date.now() / 1000;
		Object.keys(o).forEach(function(k) {
			var h = o[k];
			if (!h || !Array.isArray(h.p)) { return; }
			_hist[k] = { c: String(h.c || ''), p: h.p.filter(function(p) {
				return Array.isArray(p) && typeof p[0] === 'number' && p[0] > now - HIST_SPAN && p[0] < now + 5;
			}).slice(-HIST_CAP) };
		});
	} catch (e) { _hist = {}; }
	return _hist;
}
function histKey(json) {
	return String(pageModemPath || (json && json.path) || '-') + (json && json.usb_generation ? '@' + json.usb_generation : '');
}
function histBand(raw) {
	var band = mutil.caSplitBand(histId(raw)).band;
	return (band.match(/^(?:[Bn]\d+|GSM \d+)\b/) || [])[0] || '';
}
function histValues(json, prefix) {
	var rsrq = json[prefix + 'rsrq'], sinr = json[prefix + 'sinr'];
	return [histNum(json[prefix + 'rsrp']), histNum(rsrq),
		sinrUnmeasured(sinr, rsrq) ? null : histNum(sinr), histNum(json[prefix + 'rssi'])];
}
// SCC numbers are slots, not identities. The same band may also occur
// more than once. Start a new series if either the anchor or the slot changes.
function histCarriers(json) {
	var rows = [];
	if (!json || json.error || parseInt(json.age, 10) >= 30) { return rows; }
	var key = histKey(json);
	for (var i = 0; i <= 4; i++) {
		var p = i ? 's' + i : '', band = histBand(json[(p || 'p') + 'band']);
		var pci = histId(json[p + 'pci']), ear = histId(json[p + 'earfcn']);
		if (i && (/deactiv|inactiv/i.test(json[p + 'state'] || '') || (!band && !ear))) { continue; }
		var values = histValues(json, p);
		var measured = values.some(function(v) { return v != null; });
		if (i && !measured) { continue; }
		rows.push({
			key: i ? JSON.stringify([key, i]) : key, slot: i, band: band,
			cell: i ? [histId(json.pci), histId(json.earfcn), band, pci, ear].join('/') : (pci && ear ? pci + '/' + ear : ''),
			values: values, measured: measured
		});
	}
	return rows;
}
function histPush(rows) {
	var st = histStore(), now = Math.round(Date.now() / 100) / 10, changed = false;
	rows.forEach(function(row) {
		if (!row.measured) { return; }
		var h = st[row.key];
		if (!h || (row.slot && h.c !== row.cell)) { h = st[row.key] = { c: '', p: [] }; }
		var mark = '';
		if (!row.slot && row.cell && h.c && row.cell !== h.c) {
			var parts = row.cell.split('/');
			mark = (row.band || ('EARFCN ' + parts[1])) + ' · PCI ' + parts[0];
		}
		if (!mark && h.p.length && now - h.p[h.p.length - 1][0] < 3) { return; }
		if (row.cell) { h.c = row.cell; }
		h.p.push([now].concat(row.values, mark, row.cell + '/' + row.band));
		while (h.p.length > HIST_CAP || (h.p.length && h.p[0][0] < now - HIST_SPAN)) { h.p.shift(); }
		changed = true;
	});
	if (changed) {
		try { window.sessionStorage.setItem('5gm-hist', JSON.stringify(st)); } catch (e) {}
	}
}
// The detailed PCC chart includes handovers. A card describes only the
// current carrier. Project the matching tail of the same ring onto its SVG.
function histSparks(rows) {
	var store = histStore(), since = Date.now() / 1000 - HIST_SPAN, traces = {};
	rows.forEach(function(row) {
		var h = store[row.key], id = row.cell + '/' + row.band;
		if (!row.slot && h) { traces.cells = h.p; }
		if (!row.measured || !h || (row.slot && h.c !== row.cell)) { return; }
		var start = h.p.length;
		while (start && h.p[start - 1][0] >= since && h.p[start - 1][6] === id) { start--; }
		var series = traces[row.slot] = {};
		HIST_KEYS.forEach(function(m, i) {
			if (row.values[i] == null) { return; }
			var values = [], x = [];
			for (var j = start; j < h.p.length; j++) {
				var p = h.p[j];
				if (!Number.isFinite(p[i + 1])) { continue; }
				values.push(p[i + 1]);
				x.push(p[0]);
			}
			var times = x, span = x[x.length - 1] - x[0];
			if (span > 0) {
				// Background samples may be much further apart than live ones.
				var first = x[0];
				x = x.map(function(t) { return (t - first) * 100 / span; });
			}
			series[m[0]] = { values: values, x: x };
			if (m[0] === 'rsrp') { series[m[0]].times = times; }
		});
	});
	return traces;
}
function histUpdate(json) {
	if (!_histOn || !_histUi) { return; }
	var rows = histCarriers(json);
	// A tether may expose only the host interface. Paired routers with
	// radio measurements use the same local charts as directly attached devices.
	var show = json.backend !== 'router' || rows.some(function(r) { return r.measured; });
	histShow(show);
	if (show) {
		histPush(rows);
		histDraw(json, rows);
	}
	var now = Date.now();
	if (rows.some(function(r) { return r.measured; }) ||
	    (rows.length && (histNum(json.mtemp) != null || histNum(json.rx) != null || histNum(json.tx) != null))) {
		if (!_histSeedAt || now - _histLastSample > 30000 || (histOpen() && now - _histSeedAt > 30000)) {
			histSeed();
		}
		_histLastSample = now;
	}
	return histSparks(rows);
}
var _histSeedAt = 0, _histLastSample = 0;
// Convert both older PCC-only samples and the new optional list of
// secondaries through the same normalization as live measurements.
function histMergeSeed(arr, json, now) {
	var st = histStore(), active = histCarriers(json), series = {}, anchor = '';
	if (!active.length || !Array.isArray(arr)) { return; }
	active.forEach(function(row) { series[row.slot] = []; });
	var fields = ['rsrp','rsrq','sinr','rssi','pci','earfcn','band'];
	arr.slice(-260).forEach(function(r) {
		if (!Array.isArray(r) || r.length < 8 || !Number.isFinite(r[0]) || r[0] < 0 || r[0] > HIST_SPAN) { return; }
		var sample = { path: json.path };
		function add(v, p) {
			fields.forEach(function(k, i) {
				sample[(p || (k === 'band' ? 'p' : '')) + k] = v[i + 1];
			});
		}
		add(r, '');
		if (Array.isArray(r[8])) {
			r[8].slice(0, 4).forEach(function(s) {
				if (Array.isArray(s) && s.length === 8 && Number.isInteger(s[0]) && s[0] >= 1 && s[0] <= 4) {
					add(s, 's' + s[0]);
				}
			});
		}
		histCarriers(sample).forEach(function(row) {
			var pts = series[row.slot], mark = '';
			if (!pts || !row.measured) { return; }
			if (row.slot) {
				var current = active.find(function(c) { return c.slot === row.slot; });
				// Do not splice two runs together when a slot is reassigned.
				if (current.cell !== row.cell) { pts.length = 0; return; }
			} else if (row.cell) {
				if (anchor && anchor !== row.cell) {
					mark = (row.band || ('EARFCN ' + sample.earfcn)) + ' · PCI ' + sample.pci;
				}
				anchor = row.cell;
			}
			pts.push([Math.round((now - r[0]) * 10) / 10].concat(row.values, mark, row.cell + '/' + row.band));
		});
	});
	active.forEach(function(row) {
		var h = st[row.key], pts = series[row.slot];
		if (!pts.length) { return; }
		if (!h || (row.slot && h.c !== row.cell)) { h = st[row.key] = { c: row.cell, p: [] }; }
		// Prefer the most recent reading when a live and a background poll overlap.
		var merged = h.p.concat(pts).sort(function(a, b) { return b[0] - a[0]; }), res = [];
		merged.forEach(function(p) {
			if (p[0] < now - HIST_SPAN) { return; }
			var last = res[res.length - 1];
			if (last && last[0] - p[0] < 3) { if (!last[5] && p[5]) { last[5] = p[5]; } return; }
			res.push(p);
		});
		h.p = res.slice(0, HIST_CAP).reverse();
		if (!h.c && anchor) { h.c = anchor; }
	});
	try { window.sessionStorage.setItem('5gm-hist', JSON.stringify(st)); } catch (e) {}
}
function histSeed() {
	if (!_histOn || !histCarriers(_lastJson).length) { return Promise.resolve(); }
	_histSeedAt = Date.now();
	var key = histKey(_lastJson), epoch = metricsEpoch;
	var args = [ 'hist' ];
	if (pageModemPath) {
		args.push('for=' + pageModemPath);
		if (_lastJson.usb_generation) { args.push('generation=' + _lastJson.usb_generation); }
	}
	return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', args), '[]').then(function(out) {
		var arr = [];
		try { arr = JSON.parse(out || '[]') || []; } catch (e) {}
		if (!_histOn || !Array.isArray(arr) || !arr.length || epoch !== metricsEpoch || key !== histKey(_lastJson)) { return; }
		histMergeSeed(arr, _lastJson, Date.now() / 1000);
		var rows = histCarriers(_lastJson);
		histDraw(_lastJson, rows);
		if (rows.length) {
			var traces = histSparks(rows);
			// Optional device samples follow the SCC list in the same response.
			traces.device = arr;
			mobileview.setHistory(_lastJson, traces);
		}
	});
}
function histSvg(tag, attrs) {
	var el = document.createElementNS('http://www.w3.org/2000/svg', tag);
	for (var k in attrs) { el.setAttribute(k, attrs[k]); }
	return el;
}
function histClock(sec) {
	sec = Math.max(0, Math.round(sec));
	var s = sec % 60;
	return _('%s ago').format(Math.floor(sec / 60) + ':' + (s < 10 ? '0' : '') + s);
}
function histFmt(v) {
	return String(Math.round(v * 10) / 10);
}
function histBuild() {
	var ui = { cards: {}, t0: 0, span: HIST_SPAN, pts: [], hover: null, slot: 0 };
	ui.picker = E('div', { 'class': 'tg-hist-carriers', role: 'group', 'aria-label': _('Carriers') });
	ui.picker.hidden = true;
	var nodes = HIST_KEYS.map(function(m) {
		var c = { key: m[0], idx: HIST_KEYS.indexOf(m) + 1, unit: m[2] };
		c.avg = histSvg('line', { 'class': 'tg-hist-avg', x1: 0, x2: HIST_W, y1: 0, y2: 0, 'vector-effect': 'non-scaling-stroke', visibility: 'hidden' });
		c.area = histSvg('path', { 'class': 'tg-hist-area', d: '' });
		c.line = histSvg('path', { 'class': 'tg-hist-line', d: '', 'vector-effect': 'non-scaling-stroke' });
		c.samples = histSvg('path', { 'class': 'tg-hist-samples', d: '', 'vector-effect': 'non-scaling-stroke' });
		c.marks = histSvg('path', { 'class': 'tg-hist-mark', d: '', 'vector-effect': 'non-scaling-stroke' });
		c.cur = histSvg('line', { 'class': 'tg-hist-cur', x1: 0, x2: 0, y1: 0, y2: HIST_H, 'vector-effect': 'non-scaling-stroke', visibility: 'hidden' });
		c.svg = histSvg('svg', { viewBox: '0 0 ' + HIST_W + ' ' + HIST_H, preserveAspectRatio: 'none', role: 'img', 'aria-label': m[1] });
		[ c.avg, c.area, c.line, c.samples, c.marks, c.cur ].forEach(function(n) { c.svg.appendChild(n); });
		c.dot = E('span', { 'class': 'tg-hist-dot', 'style': 'display:none' });
		c.hdot = E('span', { 'class': 'tg-hist-dot tg-hist-hdot', 'style': 'display:none' });
		c.tip = E('span', { 'class': 'tg-hist-tip', 'style': 'display:none' });
		c.empty = E('span', { 'class': 'tg-hist-empty' }, _('No data yet'));
		c.plot = E('div', { 'class': 'tg-hist-plot' }, [ c.svg, c.dot, c.hdot, c.tip, c.empty ]);
		c.lvDot = E('i', {});
		c.lvTxt = E('span', {}, '');
		c.now = E('span', { 'class': 'tg-hist-now' }, '-');
		c.left = E('span', {}, histClock(HIST_SPAN));
		c.stat = E('div', { 'class': 'tg-hist-s' }, '');
		c.root = E('div', { 'class': 'tg-hist-card', 'data-k': m[0] }, [
			E('div', { 'class': 'tg-hist-h' }, [
				E('span', { 'class': 'tg-hist-name' }, [ E('b', {}, m[1]), E('span', { 'class': 'tg-hist-lv' }, [ c.lvDot, c.lvTxt ]) ]),
				c.now
			]),
			c.stat,
			c.plot,
			E('div', { 'class': 'tg-hist-f' }, [ c.left, E('span', {}, _('now')) ])
		]);
		var move = function(ev) {
			var r = c.svg.getBoundingClientRect();
			if (!r.width) { return; }
			ui.hover = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
			histHover();
		};
		var leave = function() { ui.hover = null; histHover(); };
		c.plot.addEventListener('pointermove', move);
		c.plot.addEventListener('pointerdown', move);
		c.plot.addEventListener('pointerleave', leave);
		c.plot.addEventListener('pointercancel', leave);
		ui.cards[m[0]] = c;
		return c.root;
	});
	_histUi = ui;
	return E('div', {}, [
		ui.picker,
		E('div', { 'class': 'tg-hist-grid' }, nodes),
		E('div', { 'class': 'tg-hist-note' }, _('Each metric has its own scale. The dashed line is the average; a thin vertical line marks a cell or band change. Point at a chart to read the value.'))
	]);
}
function histHover() {
	var ui = _histUi;
	if (!ui) { return; }
	Object.keys(ui.cards).forEach(function(k) {
		var c = ui.cards[k], best = null, bd = HIST_GAP;
		if (ui.hover != null) {
			var t = ui.t0 + ui.hover * ui.span;
			ui.pts.forEach(function(p) {
				var d = Math.abs(p[0] - t);
				if (p[c.idx] != null && d <= bd) { bd = d; best = p; }
			});
		}
		if (!best) {
			c.cur.setAttribute('visibility', 'hidden');
			c.tip.style.display = 'none';
			c.hdot.style.display = 'none';
			return;
		}
		var f = (best[0] - ui.t0) / ui.span, x = f * HIST_W;
		c.cur.setAttribute('x1', x); c.cur.setAttribute('x2', x);
		c.cur.setAttribute('visibility', 'visible');
		c.hdot.style.display = '';
		c.hdot.style.left = (f * 100).toFixed(2) + '%';
		c.hdot.style.top = c.y(best[c.idx]).toFixed(1) + 'px';
		var mark = '';
		ui.pts.forEach(function(p) { if (p[5] && Math.abs(p[0] - best[0]) <= HIST_GAP / 2) { mark = p[5]; } });
		c.tip.textContent = histFmt(best[c.idx]) + ' ' + c.unit + ' · ' + histClock(ui.t0 + ui.span - best[0]) + (mark ? ' · ' + mark : '');
		c.tip.style.display = '';
		var w = c.plot.clientWidth || 1, half = c.tip.offsetWidth / 2 + 2;
		c.tip.style.left = Math.max(half, Math.min(w - half, f * w)) + 'px';
	});
}
function histSelect(ui, rows, key) {
	var options = JSON.stringify(rows.map(function(row) { return [row.slot, row.band]; }));
	var selected = rows.find(function(row) { return row.slot === ui.slot; });
	if (ui.modem !== key || !selected || (ui.slot && ui.cell !== selected.cell)) {
		ui.slot = 0;
		selected = rows[0];
		ui.hover = null;
	}
	ui.modem = key;
	ui.cell = selected && selected.cell;
	if (options !== ui.options) {
		ui.options = options;
		ui.picker.textContent = '';
		ui.picker.hidden = rows.length < 2;
		if (!ui.picker.hidden) {
			rows.forEach(function(row) {
				var label = (row.slot ? 'SCC' + row.slot : 'PCC') + (row.band ? ' · ' + row.band : '');
				var btn = E('button', { type: 'button', 'data-slot': row.slot }, label);
				btn.onclick = function(ev) {
					ev.preventDefault();
					ev.stopPropagation();
					var current = histCarriers(_lastJson).find(function(c) { return c.slot === row.slot; });
					if (!current) { return; }
					ui.slot = current.slot;
					ui.cell = current.cell;
					ui.hover = null;
					histDraw(_lastJson);
				};
				ui.picker.appendChild(btn);
			});
		}
	}
	ui.picker.querySelectorAll('button').forEach(function(b) {
		b.setAttribute('aria-pressed', String(Number(b.dataset.slot) === ui.slot));
	});
	return selected;
}
function histDraw(json, rows) {
	var ui = _histUi;
	if (!ui || !_histOn) { return; }
	var body = document.querySelector('[data-blk="hist"] .tg-collapse');
	if (!body || !body.classList.contains('open')) { return; }
	var key = histKey(json), selected = histSelect(ui, rows || histCarriers(json), key);
	var h = (json && histStore()[selected ? selected.key : key]) || { p: [] };
	if (ui.slot && (!selected || h.c !== selected.cell)) { h = { p: [] }; }
	var now = Date.now() / 1000;
	var pts = h.p.filter(function(p) { return p[0] >= now - HIST_SPAN; });
	var span = pts.length ? Math.max(HIST_MIN_SPAN, Math.min(HIST_SPAN, now - pts[0][0])) : HIST_SPAN;
	var t0 = now - span;
	ui.t0 = t0; ui.span = span; ui.pts = pts;
	var X = function(t) { return (t - t0) / span * HIST_W; };
	var marks = '';
	pts.forEach(function(p) { if (p[5]) { var mx = X(p[0]).toFixed(1); marks += 'M' + mx + ' 0V' + HIST_H; } });
	Object.keys(ui.cards).forEach(function(k) {
		var c = ui.cards[k], i = c.idx, vals = [];
		pts.forEach(function(p) { if (p[i] != null) { vals.push(p[i]); } });
		var unsupported = (' ' + String(json && json.na || '') + ' ').indexOf(' ' + k + ' ') >= 0;
		c.root.style.display = (ui.slot ? !vals.length : unsupported || (k === 'rssi' && !vals.length)) ? 'none' : '';
		c.left.textContent = histClock(span);
		c.marks.setAttribute('d', marks);
		if (!vals.length) {
			c.line.setAttribute('d', ''); c.samples.setAttribute('d', ''); c.area.setAttribute('d', '');
			c.avg.setAttribute('visibility', 'hidden');
			c.dot.style.display = 'none'; c.empty.style.display = '';
			c.now.textContent = '-'; c.stat.innerHTML = ''; c.stat.appendChild(E('span', {}, '\u00a0')); c.lvTxt.textContent = ''; c.lvDot.style.background = 'transparent';
			return;
		}
		c.empty.style.display = 'none';
		var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), sum = 0;
		vals.forEach(function(v) { sum += v; });
		var avg = sum / vals.length;
		var a = lo, b = hi;
		if (b - a < 6) { var mid = (a + b) / 2; a = mid - 3; b = mid + 3; }
		var pad = (b - a) * 0.15;
		a -= pad; b += pad;
		var Y = function(v) { return HIST_H - 4 - (v - a) / (b - a) * (HIST_H - 8); };
		c.y = Y;
		var line = '', area = '', samples = '', seg = [], prevT = null;
		var flush = function() {
			if (!seg.length) { return; }
			var d = '';
			seg.forEach(function(q, n) { d += (n ? 'L' : 'M') + q[0].toFixed(1) + ' ' + q[1].toFixed(1); });
			// A background poll can be minutes apart. Make those samples visible
			// without drawing a continuous line across an unobserved interval.
			if (seg.length === 1) { samples += d + 'h0.01'; }
			else { line += d; }
			if (seg.length > 1) { area += d + 'L' + seg[seg.length - 1][0].toFixed(1) + ' ' + HIST_H + 'L' + seg[0][0].toFixed(1) + ' ' + HIST_H + 'Z'; }
			seg = [];
		};
		pts.forEach(function(p) {
			if (p[i] == null || (prevT != null && p[0] - prevT > HIST_GAP)) { flush(); }
			if (p[i] != null) { seg.push([ X(p[0]), Y(p[i]) ]); }
			prevT = p[0];
		});
		flush();
		c.line.setAttribute('d', line);
		c.samples.setAttribute('d', samples);
		c.area.setAttribute('d', area);
		c.avg.setAttribute('y1', Y(avg).toFixed(1)); c.avg.setAttribute('y2', Y(avg).toFixed(1));
		c.avg.setAttribute('visibility', 'visible');
		var last = pts[pts.length - 1], cur = last[i];
		if (cur != null && now - last[0] <= HIST_GAP) {
			c.dot.style.display = '';
			c.dot.style.left = (X(last[0]) / HIST_W * 100).toFixed(2) + '%';
			c.dot.style.top = Y(cur).toFixed(1) + 'px';
			c.now.textContent = '';
			c.now.appendChild(document.createTextNode(histFmt(cur) + ' '));
			c.now.appendChild(E('small', {}, c.unit));
			var q = caQuality(k, cur, selected && qualBandRat(selected.band));
			c.lvDot.style.background = q ? CA_COLOR[q] : 'transparent';
			c.lvTxt.textContent = q ? _qualLabel(QUAL_NAMES.indexOf(q)) : '';
		} else {
			c.dot.style.display = 'none';
			c.now.textContent = '-'; c.lvTxt.textContent = ''; c.lvDot.style.background = 'transparent';
		}
		c.stat.innerHTML = '';
		[ [ 'min', lo ], [ 'avg', avg ], [ 'max', hi ] ].forEach(function(p) {
			c.stat.appendChild(E('span', {}, _(p[0]) + ' ' + histFmt(p[1])));
		});
	});
	histHover();
}
function histOpen() {
	var body = document.querySelector('[data-blk="hist"] .tg-collapse');
	return !!(body && body.classList.contains('open'));
}
function histShow(on) {
	var el = document.querySelector('[data-blk="hist"]');
	if (el) { el.style.display = on ? '' : 'none'; }
}
onBlockExpand['hist'] = function() {
	histDraw(_lastJson);
	// Reuse the cards’ initial request when the block opens soon after loading.
	if (Date.now() - _histSeedAt > 30000) { histSeed(); }
};

function renderDebugBtn(json) {
	var head = document.getElementById('modemname');
	if (!head) { return; }
	var btn = document.getElementById('dbgmode-btn');
	if (json.backend !== 'hilink' || !hilinkHasDebug(json)) { if (btn) { btn.remove(); } return; }
	if (btn) { return; }
	head.appendChild(E('button', {
		'id': 'dbgmode-btn',
		'class': 'btn cbi-button',
		'style': 'float:right; font-size:70%; padding:.15em .6em; margin-left:.8em;',
		'title': _('Switch the modem into the mode with AT ports: TAC, bands, EARFCN, USSD and the AT console become available. The mode resets when the modem reboots.'),
		'click': ui.createHandlerFn(this, function(ev) { switchToDebug(ev.currentTarget); })
	}, _('debug')));
}

function hilinkHasDebug(json) {
	return json.can_debug !== false && (!json.vidpid || json.web_debug === 'enable');
}

// A mode-only response sets a static band note. Keep the controls visible
// on later polls even when the note itself no longer needs updating.
function showFrequencyBlock(json) {
	if (json.backend === 'router') { return !!json.openstick && json.hl_modes === '1'; }
	if (json.backend === 'hilink' && !bandsui.isStaticNote() && !hilinkHasDebug(json)) { return json.hl_modes === '1'; }
	return true;
}

function modemRestarts(json, desktop) {
	if (json.backend === 'fg360' && !desktop) { return { radio: true, full: json.protocol === 'telstra' && json.can_restart === true }; }
	if (json.backend === 'android') { return { radio: false, full: false }; }
	if (json.backend === 'router') { return { radio: !!(desktop && json.radio_restart), full: false }; }
	if (json.backend === 'hilink') { return { radio: false, full: !desktop || !!json.can_restart }; }
	return { radio: true, full: true };
}

function renderWebPassHint(json) {
	var head = document.getElementById('modemname');
	if (!head) { return; }
	var el = document.getElementById('webpass-hint');
	if (json.backend !== 'hilink' || json.web_auth !== 'fail') { if (el) { el.remove(); } return; }
	if (el) { return; }
	head.appendChild(E('a', {
		'id': 'webpass-hint',
		'class': 'webpass-hint',
		'href': L.url('admin/modem/5gmodem/diagnostics'),
		'title': _('The modem asks for its web password - enter it on the Modem page')
	}, _('Password needed')));
}

function renderTemps(json) {
	networkcard.paintTemperatures(E, _, document.getElementById('tempsn'),
		document.getElementById('tempn'), json.temps, json.backend === 'fg360' || json.thermal_family === 'fg360');
}

function renderAndroidSlots(json) {
	var lacLabel = document.querySelector('#lacn > td:first-child');
	if (json.backend !== 'android') {
		if (lacLabel && lacLabel.getAttribute('data-android') === '1') { dom.content(lacLabel, [ gl('LAC') ]); lacLabel.removeAttribute('data-android'); }
		return;
	}
	if (lacLabel) { lacLabel.textContent = _('LAC/TAC'); lacLabel.setAttribute('data-android', '1'); }
	var msmWeb = json.msm_web === true;
	renderSimSlots({
		type: 'android', active: String(Number(json.android_slot) + 1),
		writable: json.android_sim_switch === '1',
		slots: (json.android_sims || []).map(function(sim) {
			return { id: String(Number(sim.slot) + 1), label: 'SIM ' + (Number(sim.slot) + 1), present: msmWeb ? undefined : (sim.subscription_id ? '1' : '0') };
		})
	});
}

function tempsOpen() {
	try { return localStorage.getItem('5gm-temps-open') === '1'; } catch (e) { return false; }
}

function toggleTemps(ev) {
	var row = this.parentNode, box = document.getElementById('tempsn');
	if (ev && ev.target && ev.target.closest && ev.target.closest('.tg-tpop')) { return; }
	if (this.querySelector('.tg-tpop-fg360')) {
		var main = this;
		if (main._closeSensors) { main._closeSensors(); return; }
		main.classList.add('tg-sensors-open');
		main._closeSensors = function(e) {
			if (e && (e.type === 'keydown' ? e.key !== 'Escape' : main.contains(e.target))) { return; }
			main.classList.remove('tg-sensors-open');
			document.removeEventListener('pointerdown', main._closeSensors);
			document.removeEventListener('keydown', main._closeSensors);
			delete main._closeSensors;
		};
		document.addEventListener('pointerdown', main._closeSensors);
		document.addEventListener('keydown', main._closeSensors);
		return;
	}
	if (!row || !box || box.style.display === 'none') { return; }
	var open = !row.classList.contains('tg-topen');
	row.classList.toggle('tg-topen', open);
	try { localStorage.setItem('5gm-temps-open', open ? '1' : '0'); } catch (e) {}
}

function renderNa(json) {
	var na = ' ' + String(json.na || '') + ' ';
	var off = function(k) { return na.indexOf(' ' + k + ' ') >= 0; };
	[ [ 'csq', 'csqn' ], [ 'rssi', 'rssin' ], [ 'sinr', 'sinrn' ], [ 'rsrq', 'rsrqn' ] ].forEach(function(r) {
		var el = document.getElementById(r[1]);
		if (el) { el.style.display = off(r[0]) ? 'none' : ''; }
	});
	var pb = document.getElementById('pband');
	if (pb && pb.parentNode) { pb.parentNode.style.display = off('pband') ? 'none' : ''; }
}

function renderBattery(json) {
	networkcard.paintBattery(document.getElementById('battn'), json, _);
}

function chipBox(head) {
	var meta = document.getElementById('modemmeta');
	if (!meta) {
		meta = E('span', { 'id': 'modemmeta' });
		head.appendChild(meta);
	}
	var box = document.getElementById('modemchips');
	if (!box) { box = E('span', { 'id': 'modemchips' }); }
	if (box.parentNode !== meta) { meta.insertBefore(box, meta.firstChild); }
	return box;
}

function placeStatusChip(el) {
	var head = document.getElementById('modemname');
	if (!head) { return; }
	var meta = chipBox(head).parentNode;
	if (el.parentNode !== meta) { meta.appendChild(el); }
}

function renderVidPid(json) {
	var head = document.getElementById('modemname');
	if (!head) { return; }
	var el = document.getElementById('modemvidpid');
	var vp = String(json.vidpid || '').trim();
	if (!vp || vp === ':') { if (el) { el.remove(); } return; }
	if (!el) {
		el = E('span', {
			'id': 'modemvidpid',
			'class': 'tginfo-vidpid',
			'title': _('USB vendor and product ID')
		}, '');
		var box = chipBox(head);
		box.insertBefore(el, box.firstChild);
	}
	if (el.textContent !== vp) { el.textContent = vp; }
}

function renderProtoChip(json) {
	var head = document.getElementById('modemname');
	if (!head) { return; }
	var chip = document.getElementById('proto-chip');
	var txt = (json.backend === 'hilink') ? 'HiLink'
		: mutil.protoLabel(json.iface_proto || json.protocol);
	var adm = document.getElementById('router-admin-link');
	var gw = String(json.gateway || '');
	if (json.tether === 'router' && /^\d{1,3}(\.\d{1,3}){3}$/.test(gw)) {
		if (!adm) {
			adm = routerAdminIcon(gw);
			adm.id = 'router-admin-link';
			var name = document.getElementById('modemname-text');
			name.parentNode.insertBefore(adm, name);
		}
		adm.href = 'http://' + gw + '/';
		adm.title = _('Open its admin page (%s)').format(gw);
	} else if (adm) { adm.remove(); }
	if (!txt) { if (chip) { chip.remove(); } return; }
	if (!chip) {
		chip = E('span', {
			'id': 'proto-chip',
			'class': 'tginfo-proto',
			'title': _('Current interface protocol')
		}, '');
		chip._ghost = E('img', {
			'src': mutil.icon('icons/5gmodem/cghost.svg'), 'alt': '',
			'title': _('hidden from ModemManager'),
			'style': 'width:11px; height:11px; margin-right:.3em; opacity:.8;'
				+ 'vertical-align:-1px; display:none; pointer-events:none;'
		});
		chip._label = E('span', {}, '');
		chip.appendChild(chip._ghost);
		chip.appendChild(chip._label);
		chipBox(head).appendChild(chip);
	}
	if (chip._label.textContent !== txt) { chip._label.textContent = txt; }
	var hidden = (String(json.mm_running) === '1' && String(json.mm_hidden) === '1');
	chip._ghost.style.display = hidden ? 'inline-block' : 'none';
}

function renderApnLine(json) {
	var el = document.getElementById('apnline');
	if (!el) { return; }
	var apn = String(json.iface_apn || '').trim();
	if (apn === '-') { apn = ''; }
	var pdp = mutil.pdpLabel(json.iface_pdptype);
	if (pdp === '-') { pdp = ''; }
	if (json.backend === 'hilink' || json.at_debug === '1' || (!apn && !pdp)) { el.style.display = 'none'; return; }
	el.style.display = '';
	if (sameRender(el, apn + '|' + pdp)) { return; }
	el.innerHTML = '';
	var mono = 'font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;';
	var row = [
		E('strong', {}, 'APN: '),
		E('span', { 'style': mono }, [ apn || _('default') ])
	];
	if (pdp) {
		row.push(E('span', { 'style': 'opacity:.6; margin:0 .4em;' }, '|'));
		row.push(E('span', { 'style': mono }, [ pdp ]));
	}
	el.appendChild(E('div', {}, row));
}

function switchToDebug(btn) {
	if (L.env.desktop) { return; }
	if (btn) { btn.disabled = true; }
	setModemBusy(_('Switching the modem into the mode with AT ports…'));
	L.resolveDefault(fs.exec('/usr/share/5gmodem/modemswitch.sh', [ 'autosetup',
		(pageModemPath || uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '') ]), {});
	reloadWhenDebugReady();
}

function reloadWhenDebugReady(tries) {
	tries = tries || 0;
	var _rdArgs = [ 'cached', '4' ];
	if (pageModemPath) { _rdArgs.push('for=' + pageModemPath); }
	L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', _rdArgs), '').then(forPage(function(out) {
		var ready = false;
		try { var j = JSON.parse(out || '{}'); ready = ((String(j.backend || '').toLowerCase() !== 'hilink') && (j.at_debug === '1')) || j.web_debug === 'ready'; } catch (e) {}
		if (ready || tries >= 18) { window.location.reload(); }
		else { window.setTimeout(forPage(function() { reloadWhenDebugReady(tries + 1); }), 3000); }
	}));
}

function mapPinButton(c4, label) {
	return E('button', {
		'class': 'cbi-button',
		'style': 'margin:0;',
		'title': _('View the tower on the 4cells.ru map'),
		'click': function() { window.open(c4.url, '_blank', 'noopener'); }
	}, [ '\u{1F4CD}' + label ]);
}

function rebootModem(hard) {
	if (L.env.desktop && !pageModemPath) {
		ui.addNotification(null, E('p', _('No modem connected')), 'error');
		return;
	}
	if (hard) { setModemBusy(_('The modem is restarting…'), 90); }
	return execW('/usr/share/5gmodem/reboot_modem.sh', [ hard ? 'hard' : 'soft' ]).then(function(res) {
		var d = {}; try { d = JSON.parse((res && res.stdout) || '{}'); } catch (e) {}
		if (d.success === false || (L.env.desktop && d.success !== true)) {
			if (hard) { clearModemBusy(true); }
			ui.addNotification(null, E('p', L.env.desktop || d.error === 'CCCI restart failed' ? _('Failed to restart the modem')
				: d.error === 'AT port busy' ? _('The modem AT port is busy, try again') : _('Modem AT port not found')), 'error');
			return;
		}
		if (!hard) {
			if (ui.addTimeLimitedNotification)
				ui.addTimeLimitedNotification(null, E('p', _('The modem is restarting. This can take a minute.')), 8000, 'info');
			else
				ui.addNotification(null, E('p', _('The modem is restarting. This can take a minute.')), 'info');
		}
	}).catch(function(err) {
		if (hard) { clearModemBusy(true); }
		ui.addNotification(null, E('p', _('Failed to restart the modem') + ': ' + (err.message || err)), 'error');
	});
}

var _powerRebootMode = '';
function rebootModemPower() {
	if (!_powerRebootMode) { return; }
	setModemBusy(_('The modem is restarting…'), 120);
	return execW('/usr/share/5gmodem/reboot_modem.sh', [ _powerRebootMode ]).then(function(res) {
		var d = {}; try { d = JSON.parse((res && res.stdout) || '{}'); } catch (e) {}
		if (d.success === false) {
			clearModemBusy(true);
			ui.addNotification(null, E('p', d.error === 'USB power cycle failed'
				? _('Failed to power-cycle the modem') : _('No modem power GPIO on this board')), 'error');
			return;
		}
		if (ui.addTimeLimitedNotification)
			ui.addTimeLimitedNotification(null, E('p', _('The modem is power-cycling. This can take up to 3 minutes; if it does not come back, the app retries by itself.')), 8000, 'info');
		else
			ui.addNotification(null, E('p', _('The modem is power-cycling. This can take up to 3 minutes; if it does not come back, the app retries by itself.')), 'info');
	}).catch(function(err) {
		clearModemBusy(true);
		ui.addNotification(null, E('p', _('Failed to power-cycle the modem') + ': ' + (err.message || err)), 'error');
	});
}

function initPowerBtn() {
	var b = document.getElementById('btn-power-reboot');
	_powerRebootMode = '';
	if (!b) { return; }
	b.style.display = 'none';
	L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/reboot_modem.sh', forArgs([ 'haspower' ])), '').then(forPage(function(out) {
		var g = ''; try { g = (JSON.parse(out || '{}').gpio) || ''; } catch (e) {}
		if (g) { _powerRebootMode = 'power'; b.style.display = ''; return; }
		return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/reboot_modem.sh', forArgs([ 'hasusbpower' ])), '').then(forPage(function(out2) {
			var m = ''; try { m = (JSON.parse(out2 || '{}').method) || ''; } catch (e) {}
			if (m) { _powerRebootMode = (m === 'xhci-mtk' || m === 'usb-enable') ? 'usbvbus' : 'usbpower'; b.style.display = ''; }
		}));
	}));
}

function applyTTL(has6) {
	var g = function(id) { var e = document.getElementById(id); return e ? String(e.value).trim() : ''; };
	var cfg = function(k) { var v = uci.get('5gmodem', '@5gmodem[0]', k); return (v == null) ? '' : String(v); };
	var vals = [ g('ttl4in'), g('ttl4out'), has6 ? g('ttl6in') : cfg('ttl6in'), has6 ? g('ttl6out') : cfg('ttl6out') ];
	for (var i = 0; i < vals.length; i++) {
		if (vals[i] !== '' && (!/^\d+$/.test(vals[i]) || +vals[i] < 1 || +vals[i] > 255)) {
			ui.addNotification(null, E('p', _('TTL must be a number between 1 and 255, or empty to disable')), 'error');
			return Promise.resolve();
		}
	}
	ui.showModal(null, E('p', { 'class': 'spinning' }, _('Applying TTL...')));
	return fs.exec('/usr/share/5gmodem/ttl.sh', [ 'set' ].concat(vals)).then(function(res) {
		ui.hideModal();
		if (res.code === 0) {
			if (ui.addTimeLimitedNotification) {
				ui.addTimeLimitedNotification(null, E('p', _('TTL applied')), 4000, 'info');
			} else {
				ui.addNotification(null, E('p', _('TTL applied')), 'info');
			}
		} else {
			ui.addNotification(null, E('p', _('Failed to apply TTL') + ': ' + (res.stderr || res.stdout || '')), 'error');
		}
	}).catch(function(err) {
		ui.hideModal();
		ui.addNotification(null, E('p', _('Failed to apply TTL') + ': ' + err.message), 'error');
	});
}

function simProblem(reg) {
	return networkcard.simProblem(reg, _);
}

function hasSessionAddress(json) {
	return networkcard.hasSessionAddress(json);
}

function dataSessionUp(json) {
	if (!/^(1|5)$/.test(String(json.registration))) { return false; }
	if (json.data_connected != null) { return json.data_connected === true; }
	// Older web backends supply a session state without a duration.
	return hasSessionAddress(json) && /^(?:ppp_connected|connected|online|901)$/i.test(String(json.conn_status || '').trim());
}

function connStageText(json) {
	var reg = String(json.registration || '').trim();
	if (simProblem(reg)) { return simProblem(reg); }
	var sig = String(json.signal || '').trim();
	var cs  = String(json.conn_status || '').toLowerCase();
	var hasSig = sig && sig != '-' && sig != '0';
	var tail = '';
	var en = parseInt(json.usb_enum, 10);
	if (en > 1) { tail = ' ' + _('(#%d)').format(en); }
	if (/roaming.*not allowed|roaming_not_allowed/.test(cs)) { return _('Data roaming is off'); }
	if (reg == '3') { return _('Registration denied'); }
	if (json.no_at == '1' && (reg == '' || reg == '-')) { return _('Establishing connection…') + tail; }
	if (reg != '1' && reg != '5') {
		return (hasSig ? _('Searching for network…') : _('Initialising modem…')) + tail;
	}
	if (/no ip|retry|(?:^|[^a-z])connected\b|cgpaddr|address|адрес/.test(cs)) { return _('Obtaining IP…') + tail; }
	return _('Establishing connection…') + tail;
}

function noAtStatusText(json) {
	return networkcard.noAtStatusText(json, _);
}

function updateUsbFlapWarn(json) {
	var head = document.getElementById('modemname');
	if (!head) { return; }
	var w = document.getElementById('usbflap-warn');
	var n = parseInt(json.usb_flaps, 10);
	if (!(n >= 3)) {
		if (w) { w.remove(); }
		return;
	}
	var txt = _('The modem keeps reconnecting over USB (%d times in 10 minutes) - usually not enough power: try another port, a shorter cable or a powered hub.').format(n);
	if (!w) {
		w = E('span', {
			'id': 'usbflap-warn', 'title': txt,
			'class': 'tg-status-chip', 'style': 'opacity:.85'
		}, [
			E('img', {
				'src': mutil.icon('icons/5gmodem/cwarn.svg'), 'title': txt, 'alt': '⚠',
				'style': 'width:13px;height:13px'
			})
		]);
		head.appendChild(w);
	} else {
		w.title = txt;
		var wi = w.querySelector('img');
		if (wi) { wi.title = txt; }
	}
	placeStatusChip(w);
}

function updateSimIcon(name, plmn) {
	var si = document.getElementById('simicon');
	if (!si) { return; }
	var ic = mutil.operatorIcon(name, plmn);
	var want = mutil.icon('icons/5gmodem/' + (ic || (!name || name === '-' ? 'op-nosim' : 'op-sim')) + '.svg');
	if (si.getAttribute('src') != want) { si.setAttribute('src', want); }
}

function fillAntPorts(reading, rxdiv, isFg360, antennaMode, gpsLimited) {
	var block = document.getElementById('antports-block');
	var tbl = document.getElementById('antports-table');
	if (!block || !tbl) { return; }

	var rxl = document.getElementById('rxdiv-line');
	if (rxl) {
		var txt = null, red = false;
		if (rxdiv === '4rx')      { txt = _('Receive diversity: on, 4 receivers (4RX)'); }
		else if (rxdiv === '2rx') { txt = _('Receive diversity: on (2RX)'); }
		else if (rxdiv === 'off') { txt = _('Receive diversity: off - the second antenna is not used'); red = true; }
		else if (rxdiv === 'noant') { txt = _('Receive diversity: on, but the second antenna is not connected'); red = true; }
		if (isFg360) {
			var modeLabel = { internal: _('Internal antennas'), external: _('External antennas'), switching: _('Switching antennas') }[antennaMode];
			if (modeLabel) { txt = txt ? txt + ' · ' + modeLabel : modeLabel; }
		}
		if (txt) {
			rxl.style.display = '';
			rxl.style.color = red ? '#c00' : '';
			rxl.textContent = txt;
		} else if (isFg360 || gpsLimited || rxl.getAttribute('data-hadata') !== '1') {
			rxl.style.display = 'none';
		}
		if (txt) { rxl.setAttribute('data-hadata', '1'); }
	}
	if (!reading || !reading.ports) {
		block.style.display = 'none';
		return;
	}
	var rows = reading.ports.split(' ');
	var hasRsrq = !isFg360 || rows.some(function(l) { return !!l.split(':')[2]; });
	var hasRssi = rows.some(function(l) { return (/^[^:]*:[^:]*:[^:]*:-?\d/).test(l); });
	block.style.display = '';

	var ports = rows.map(function(l) { return l.split(':')[0]; }).join(',')
		+ (hasRsrq ? '+rsrq' : '') + (hasRssi ? '+rssi' : '');
	var title = document.getElementById('antports-title');
	var when = networkcard.readingTime(reading, _);
	var label = (isFg360 ? _('Receive chains') : _('Antenna ports')) + (when ? ' · ' + when : '');
	if (title && title.textContent !== label) { title.textContent = label; }
	if (!sameRender(tbl, (isFg360 ? 'rx:' : '') + ports)) {
		tbl.innerHTML = '';
		tbl.appendChild(E('tr', { 'class': 'tr table-titles' }, [
			E('th', { 'class': 'th left' }, isFg360 ? 'RX' : _('Antenna port')),
			E('th', { 'class': 'th left' }, [ gl('RSRP') ]),
		].concat(hasRsrq ? [ E('th', { 'class': 'th left' }, [ gl('RSRQ') ]) ] : [])
			.concat(hasRssi ? [ E('th', { 'class': 'th left' }, [ gl('RSSI') ]) ] : []).concat([
			E('th', { 'class': 'th left' }, _('State'))
		])));
		rows.forEach(function(l) {
			var port = parseInt(l.split(':')[0], 10);
			var label = isFg360 ? 'RX' + (port - 1) : _('Port %d').format(port);
			tbl.appendChild(E('tr', { 'class': 'tr ant-row' }, [
				E('td', { 'class': 'td left ant-port' }, label),
				E('td', { 'class': 'td left', 'data-l': _('RSRP') }, '-'),
			].concat(hasRsrq ? [ E('td', { 'class': 'td left', 'data-l': _('RSRQ') }, '-') ] : [])
				.concat(hasRssi ? [ E('td', { 'class': 'td left', 'data-l': _('RSSI') }, '-') ] : []).concat([
				E('td', { 'class': 'td left', 'data-l': _('State') }, '-')
			])));
		});
	}

	var trs = tbl.querySelectorAll('tr.ant-row');
	rows.forEach(function(l, i) {
		var tr = trs[i];
		if (!tr) { return; }
		var td = tr.querySelectorAll('td');
		var p = l.split(':');
		var rsrp = parseInt(p[1], 10);
		var st, col;
		if (isNaN(rsrp)) {
			st = '-'; col = null;
		} else if (rsrp <= -130) {
			st = _('Signal too low to assess'); col = 'red';
		} else {
			col = caQuality('rsrp', rsrp);
			st = (col === 'green' || col === 'yellow') ? _('Signal: good')
			   : (col === 'orange') ? _('Signal: weak')
			   : _('Signal: poor');
		}
		var paint = function(cell, key, v, text, cap) {
			paintMetricCell(cell, key, v, text, undefined, cap);
		};
		if (td[1]) { paint(td[1], 'rsrp', p[1], p[1] + ' dBm'); }
		var stCell = 2;
		if (hasRsrq) { paint(td[stCell++], 'rsrq', p[2], p[2] + ' dB'); }
		if (hasRssi) { paint(td[stCell++], 'rssi', p[3], p[3] + ' dBm', p[2]); }
		if (td[stCell]) {
			td[stCell].textContent = st;
			td[stCell].style.color = col ? CA_COLOR[col] : '';
			td[stCell].style.fontWeight = col ? '600' : '';
		}
	});
}

function active_select() {
	L.resolveDefault(uci.load('modemdefine'), null).then(function() {
		var modemz = (uci.get('modemdefine', '@modemdefine[1]', 'comm_port'));
		var btn = document.getElementById("modc");
		if (!btn) { return; }
		if (!modemz) {
			btn.style.display = 'none';
		}
		else {
			btn.style.display = 'block';
			btn.disabled = false;
		}
	});
}

var _connBase = null;
function connTick() {
	if (document.hidden || !_connBase) { return; }
	var el = document.getElementById('conndur');
	if (!el) { return; }
	var sec = _connBase.sec + Math.floor((Date.now() - _connBase.at) / 1000);
	el.textContent = mutil.formatDuration(sec);
}
window.setInterval(connTick, 1000);

function checkOperatorName(t) {
    var w = t.split(" ");
    var f = {};

    for (var i = 0; i < w.length; i++) {
        var wo = w[i].toLowerCase(); 
        if (!f.hasOwnProperty(wo)) {
            f[wo] = i;
        }
    }

    var u = Object.keys(f).map(function(wo) {
        return w[f[wo]];
    });

    var r = u.join(" ");
    return r;
}

function clearDriverHints() {
	var box = document.getElementById('modem-none-text');
	if (box && mutil.driverHints) {
		mutil.driverHints(fs, box.querySelector('.tg-driver-hints'), null, box.firstElementChild);
	}
}

function buildNoModemBlock() {
	return E('div', { 'class': 'cbi-section tginfo', 'id': 'modem-none-block' }, [
		E('h3', { 'style': 'font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; display:flow-root;' }, _('Modem')),
		E('div', { 'class': 'tgm-nomodem', 'id': 'modem-none-text' }, [
			E('span', {}, [
				_('No modem connected'),
				E('div', { 'style': 'font-size:85%; opacity:.75; margin-top:.4em; font-weight:normal' },
					_('Plug the modem into USB — setup is automatic'))
			]),
			E('div', { 'class': 'tg-driver-hints' })
		])
	]);
}

function noModemRemember(yes) {
	try {
		if (yes) { window.localStorage.setItem('tgm-nomodem', '1'); }
		else { window.localStorage.removeItem('tgm-nomodem'); }
	} catch (e) {}
}
function noModemRemembered() {
	try { return window.localStorage.getItem('tgm-nomodem') === '1'; } catch (e) { return false; }
}

var _advSticky = false;
var _lastJson = null;
var _readChains = networkcard.antennaCache();
function netOnlyOn() {
	return uci.get('5gmodem', '@5gmodem[0]', 'netonly') === '1';
}
function simpleOn() {
	return modemtabs.simpleView();
}
function applySimpleVis() {
	var on = simpleOn();
	document.body.classList.toggle('sc-simple', on);
	netarrange.simple(on);
	if (_lastJson) {
		mobileview.redraw(_lastJson);
		updateSimpleLine(_lastJson);
	}
}
function buildSimpleUI() {
	if (document.getElementById('sc-style')) { applySimpleVis(); return; }
	var mib = document.getElementById('modem-info-block');
	if (!mib || !mib.parentNode) { return; }
	document.head.appendChild(E('style', { 'id': 'sc-style' },
		'body.sc-simple [data-blk="cell"], body.sc-simple [data-blk="freq"],' +
		'body.sc-simple [data-blk="ttl"], body.sc-simple [data-blk="hist"] { display:none !important; }' +
		'body.sc-simple #modem-info-block table.table tr { display:none !important; }' +
		'html:not(.tg-modern) body.sc-simple #modemchips,' +
		'html:not(.tg-modern) body.sc-simple #apnline { display:none !important; }' +
		'html:not(.tg-modern) body.sc-simple #modemname #stale-mark { font-size:.78rem; line-height:1.4; height:1.4em; }' +
		'html:not(.tg-modern) body.sc-simple #modem-info-block[data-rat] #stale-mark { height:calc(1.4em + 4px); }' +
		'html:not(.tg-modern) body.sc-simple #mode .tginfo-freq:not(.tginfo-dist) { display:none !important; }' +
		'html:not(.tg-modern) body.sc-simple #modemname { border-bottom:none !important; box-shadow:none !important; }' +
		'#sc-line { display:none; }' +
		'body.sc-simple #sc-line { display:inline-flex; }' +
		'html:not(.tg-modern) body:not(.sc-simple) #sc-advice { display:none !important; }'));
	var head = document.getElementById('modemname');
	if (head) {
		head.appendChild(networkcard.simpleLine(E, _, null, true));
	}
	var gen = mib.querySelector('.tginfo-general');
	if (gen) {
		gen.parentNode.insertBefore(E('div', { 'id': 'sc-advice',
			'style': 'display:none; font-size:90%; opacity:.8; margin:.5em 0 .2em' }), gen.nextSibling);
	}
	buildUpdBar(document.querySelector('.tg-view-context'));
	window.addEventListener('tg-simple-change', applySimpleVis);
	applySimpleVis();
}

var _upd = null;
function updSec() {
	return parseInt(L.env.pollinterval, 10) || 5;
}
function buildUpdBar(row) {
	if (!row || document.getElementById('tg-updbar')) { return; }
	_upd = networkcard.updateIndicator(E, _, 'tg-updbar');
	row.insertBefore(_upd.box, row.firstChild);
}
function updBarTick(json) {
	if (!_upd || !_upd.box.isConnected || !json || json.error) { return; }
	var age = parseInt(json.age, 10) || 0;
	var at = Date.now() - age * 1000;
	if (_upd.at && Math.abs(at - _upd.at) < 2500) { return; }
	if (_upd.at) {
		var gap = (at - _upd.at) / 1000;
		if (gap > 1 && gap < 60) { _upd.period = _upd.period ? (_upd.period * 0.6 + gap * 0.4) : gap; }
	}
	_upd.at = at;
	networkcard.paintUpdate(_upd, at, Math.max(0.3, (_upd.period || updSec()) - age));
}
function tetherText(json) {
	return networkcard.tetherText(json, _);
}

function routerAdminIcon(gw) {
	var a = E('a', { 'href': 'http://' + gw + '/', 'target': '_blank', 'rel': 'noopener',
		'title': _('Open its admin page (%s)').format(gw),
		'style': 'display:inline-block; width:1.05em; height:1.05em; margin-right:.4em; vertical-align:-.12em; color:inherit;' });
	a.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="100%" height="100%" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 13 5 5"/><path d="M17 13l2-8"/><circle cx="7.5" cy="16.5" r=".6" fill="currentColor"/><circle cx="10.5" cy="16.5" r=".6" fill="currentColor"/><path d="M14 16.5h3.5"/></svg>';
	return a;
}

function tetherAdminLink(el, json) {
	var gw = String(json.gateway || '');
	if (json.tether !== 'router' || json.tether_state !== 'ready' || !/^\d{1,3}(\.\d{1,3}){3}$/.test(gw)) { return; }
	el.insertBefore(routerAdminIcon(gw), el.firstChild);
}

var _simpleLinks = null, _simpleLinksAt = 0;
function simpleLinks(rows, at) {
	_simpleLinks = rows;
	_simpleLinksAt = at;
	if (_lastJson) { updateSimpleLine(_lastJson); }
}
function updateSimpleLine(json) {
	var lamp = document.getElementById('sc-lamp');
	var text = document.getElementById('sc-text');
	// The modern heading also uses the status to size its shared row in Pro.
	if (!lamp || !text || (!simpleOn() && !document.documentElement.classList.contains('tg-modern'))) { return; }
	var status = networkcard.simpleStatus(json, _, Date.now() - _simpleLinksAt < 30000 ? _simpleLinks : null);
	lamp.className = 'netpri-svcdot ' + status.state;
	text.textContent = status.text;
	text.parentElement.title = status.tip || '';
	text.parentElement.classList.toggle('tg-long-state', status.text.length > 35);
	if (json.tether) { tetherAdminLink(text, json); }
	var adv = document.getElementById('sc-advice');
	if (adv) {
		var _rs = parseFloat(json.rsrp);
		var _pc = parseInt(json.signal, 10);
		var _bad  = !isNaN(_pc) ? (_pc <= 35) : (!isNaN(_rs) && _rs <= -110);
		var _good = !isNaN(_pc) ? (_pc >= 45) : (isNaN(_rs) || _rs >= -106);
		if (status.registered && _bad) { _advSticky = true; }
		else if (!status.registered || _good) { _advSticky = false; }
		if (_advSticky) {
			if (!adv.firstChild) {
				adv.appendChild(document.createTextNode(
					_('Weak signal — try moving the router closer to a window or connecting an external antenna') + ' '));
				if (uci.get('5gmodem', '@5gmodem[0]', 'align_enabled') === '1') {
					adv.appendChild(E('a', { 'href': L.url('admin/modem/5gmodem/align') }, _('Antenna alignment')));
				}
			}
			adv.style.display = '';
		} else {
			adv.style.display = 'none';
		}
	}
}

// The legacy RAT gradients also force the foreground of nested icons to white.
function setCardStyle(card, rat) {
	var modern = document.documentElement.classList.contains('tg-modern');
	card.removeAttribute(modern ? 'data-rat' : 'data-modern-rat');
	card.setAttribute(modern ? 'data-modern-rat' : 'data-rat', rat);
}
function applyMetrics(json) {
					var foreign = !!(json && (json.error === 'not_active'
						|| (json.path && pageModemPath && json.path !== pageModemPath)));
					if (foreign) {
						if (Date.now() - _inPlaceAt < 20000) { return; }
						if (++foreignTicks >= 3) {
							foreignTicks = 0;
							try { window.sessionStorage.removeItem('5gm-tab'); } catch (e) {}
							window.location.reload();
						}
						return;
					}
					foreignTicks = 0;
					if (usbGeneration && json.usb_generation && usbGeneration !== json.usb_generation) {
						switchModemInPlace(pageModemPath || json.path, true);
						return;
					}
					if (json.usb_generation) { usbGeneration = json.usb_generation; }
					if (json.error && String(json.onbus) === '0' && (usbGeneration || (_lastJson && !_lastJson.error))) {
						resetStickyForModem();
						updateIpRows({});
						mobileview.reset();
					}
					if (L.env.desktop && json.ip_revision != null && extip.observeLinks) {
						if (json.error === 'no_modem') { updateIpRows({}); }
						extip.observeLinks(json.ip_revision);
					}
					// Web may have requested the band list before the first USB snapshot.
					var firstDevice = L.env.desktop && _afpDone && (!_lastJson || _lastJson.error === 'no_modem');
					json = networkcard.withSimStatus(json);
					json = Object.assign({}, json, { _chains: _readChains(json) });
					qualSetMode(json.mode);
					if (!json.error) {
						json._ca = caComponents(json);
						json._caLabel = caLabel(json);
					}
					_lastJson = json;
					updateSimpleLine(json);
					var sparks = histUpdate(json);
					try { mobileview.tick(json, sparks); } catch (e) {}
					updBarTick(json);

					runAfterFirstPoll();
					refreshSlotsIfChanged(json);
					updateSmsEnvelope();

					var _age = parseInt(json.age, 10);
					var _stale = (!isNaN(_age) && _age >= 30);
					var _present = (String(json.onbus) === '1') || !!json.modem;
					var _noModem = (json.error && json.error !== 'busy' && !json.modem) || (_stale && !_present);
					var _onbus = (String(json.onbus) === '1');
					var _mib = document.getElementById('modem-info-block');
					var _none = document.getElementById('modem-none-block');
					var _cell = document.querySelector('[data-blk="cell"]');
					var _freq = document.querySelector('[data-blk="freq"]');
					var _ttl = document.querySelector('[data-blk="ttl"]');
					var _rbb = document.getElementById('modem-reboot-block');
					noModemRemember(_noModem && !_onbus);
					if (_noModem) {
						if (_mib) { _mib.style.display = 'none'; }
						if (_cell) { _cell.style.display = 'none'; }
						if (_ttl) { _ttl.style.display = 'none'; }
						histShow(false);
						var _ctl = _onbus && !json.tether;
						if (_freq) { _freq.style.display = _ctl ? '' : 'none'; }
						if (_rbb) { _rbb.style.display = _ctl ? '' : 'none'; }
						if (!_none && _mib && _mib.parentNode) {
							_none = buildNoModemBlock();
							_mib.parentNode.insertBefore(_none, _mib);
						}
						var _nt = document.getElementById('modem-none-text');
						if (_nt) {
							_nt.classList.toggle('tgm-nomodem-note', !!_onbus);
							var _ns = _nt.firstElementChild || _nt;
							_ns.textContent = !_onbus ? _('No modem connected')
								: json.tether ? tetherText(json)
								: (String(json.hasports) === '1')
									? _('The modem is on the USB bus, but its AT port is not answering: it is busy or the modem is stuck. If this lasts, restart the modem with the Restart modem buttons below.')
									: _('A device is present on the USB bus, but it does not respond to AT commands. It looks like a mobile phone. It can share internet, but signal, operator and SMS management are unavailable.');
							if (L.env.desktop && json.panel_available) {
								_ns.textContent = '';
								_ns.appendChild(E('a', { href: L.url('admin/modem/5gmodem/diagnostics') }, _('Sign in to the USB modem')));
							} else if (_onbus && json.tether) { tetherAdminLink(_ns, json); }
							if (mutil.driverHints) {
								var hintPath = _onbus ? (json.path || pageModemPath || '') : '';
								mutil.driverHints(fs, _nt.querySelector('.tg-driver-hints'), json.tether ? null : hintPath, _ns);
							}
						}
						if (_none) { _none.style.display = ''; }
						return;
					}
					if (_none && _none.style.display !== 'none') {
						_none.style.display = 'none';
						clearDriverHints();
					}
					if (_mib) { _mib.style.display = ''; }
					var _remote = (json.backend === 'router');
					if (_cell) { _cell.style.display = _remote && !json.radio_metrics ? 'none' : ''; }
					if (_freq) { _freq.style.display = showFrequencyBlock(json) ? '' : 'none'; }
					var restarts = modemRestarts(json, L.env.desktop);
					if (_rbb) { _rbb.style.display = restarts.radio || restarts.full ? '' : 'none'; }
					var hardBtn = document.getElementById('rb-full-btn');
					if (hardBtn) {
						hardBtn.style.display = restarts.full ? '' : 'none';
						if (!hardBtn.dataset.defaultTip) { hardBtn.dataset.defaultTip = hardBtn.getAttribute('data-tooltip'); }
						hardBtn.setAttribute('data-tooltip', json.backend === 'fg360' ? _('Full restart') : hardBtn.dataset.defaultTip);
					}
					var radioBtn = document.getElementById('rb-radio-btn');
					if (radioBtn) { radioBtn.style.display = restarts.radio ? '' : 'none'; }
					if (_ttl) { _ttl.style.display = ''; }

					if (json.backend === 'hilink') {
						[ 'tacn', 'lacn', 'ca-comp' ].forEach(function(id) {
							var el = document.getElementById(id);
							if (el) { el.style.display = 'none'; }
						});
					}

					if (_androidSwitchSlot !== null) {
						finishAndroidSwitch(json);
					} else if (modemBusyActive()) {
						var _reg = String(json.registration || '');
						var _sig = parseInt(json.signal, 10);
						var _noAtUp = (json.no_at == '1' && (_reg === '' || _reg === '-') && hasSessionAddress(json));
						var _fresh = !json.error && !_stale && (isNaN(_age) || Date.now() - _age * 1000 >= _modemBusySince);
						if (_fresh && (_reg === '1' || _reg === '5' || (!isNaN(_sig) && _sig > 0) || _noAtUp)) { clearModemBusy(); }
					}

					bandsui.pollTick(firstDevice);
					if (json.error !== 'busy') {
						fillAntPorts(json._chains[0], json.rxdiv, json.backend === 'fg360', json.antenna_mode,
							json.gps_radio_limit === '1');
					}

					var t;
					var wicon = mutil.icon('icons/5gmodem/cloading.svg');

					var p = parseInt(json.signal, 10);
					if (isNaN(p) || p < 0)
						p = json.at_unavailable === '1' ? null : 0;

					networkcard.paintSignal(E, document.getElementById('signal'), p);

					if (document.getElementById('connst')) {
						var view = document.getElementById("connst");
						var _ctCand = (parseInt(json.conn_time_sec, 10) || 0) + (parseInt(json.age, 10) || 0);
						var _ctExp = _connBase ? _connBase.sec + Math.floor((Date.now() - _connBase.at) / 1000) : null;
						if (_ctExp === null || Math.abs(_ctCand - _ctExp) > 3) {
							_connBase = { sec: _ctCand, at: Date.now() };
						}
						if (dataSessionUp(json) && (json.conn_time_sec == null || json.conn_time === '-' || json.conn_time === '')) {
							_connBase = null;
							if ((!json.rx || json.rx === '-') && (!json.tx || json.tx === '-')) {
								view.textContent = _('Online');
							} else {
								networkcard.paintConnection(E, view, '-', mutil.localizeBytes(json.rx), mutil.localizeBytes(json.tx), false, _);
							}
						}
						else if (json.conn_time == '' || json.conn_time == '-' ||
							(json.conn_time == null && json.conn_time_sec == null && !json.rx && !json.tx)) {
							_connBase = null;
						var _msg = connStageText(json);
						view.innerHTML = String.format('<img style="width: 16px; height: 16px; vertical-align: middle;" src="%s"/> ', wicon)
							+ '<span class="tginfo-connstatus">' + _msg + '</span>';
						}
						else {
						networkcard.paintConnection(E, view,
								_connBase ? _connBase.sec + Math.floor((Date.now() - _connBase.at) / 1000) : json.conn_time_sec,
								mutil.localizeBytes(json.rx), mutil.localizeBytes(json.tx), false, _);
						}
					}

					updateUsbFlapWarn(json);

					if (document.getElementById('operator')) {
						var view = document.getElementById("operator");
						var _visited = String(json.operator_name || '');
						var _home = String(json.home_operator || '');
						var _roam = (json.roaming == '1') || json.registration == '5' || json.registration == '7';
						var _iconName = _visited;
						var _iconPlmn = json.sim_operator_code || String(json.operator_mcc || '') + String(json.operator_mnc || '');
						var _simProb = json.registration === 'SIM not inserted'
							? _('SIM not detected: reinsert the card') : simProblem(json.registration);
						if (_visited.length <= 1) {
							view.textContent = _simProb || '-';
						} else if (_roam && _home.length > 1 &&
						           checkOperatorName(_home).toLowerCase() !== checkOperatorName(_visited).toLowerCase()) {
							view.textContent = checkOperatorName(_home) + ' | ' + checkOperatorName(_visited);
							_iconName = _home;
							_iconPlmn = String(json.home_mcc || '') + String(json.home_mnc || '');
						} else {
							view.textContent = checkOperatorName(_visited);
						}
						if (_visited.length > 1 && json.path && uci.get('5gmodem',
							'm_' + String(json.path).replace(/[^A-Za-z0-9]/g, '_'), 'netsel') === 'manual') {
							view.appendChild(E('span', { 'class': 'tg-netsel',
								'title': _('The network is selected manually on the Modem tab') }, _('manual')));
						}
						updateSimIcon(_iconName, _simProb ? '' : _iconPlmn);
						var _st = document.getElementById('simtip');
						if (_st && !sameRender(_st, [ json.simslot, json.imsi, json.home_mcc,
						                             json.iccid, json.imei, json.phone ].join('|'))) {
							_st.innerHTML = '';
							_st.appendChild(SIMdata(json));
						}
					}

					var _hasPhone = (json.phone && String(json.phone).length > 3 && json.phone != '-');
					if (document.getElementById('phone')) {
						var pv = document.getElementById('phone');
						var _imsiNow = json.backend === 'android' ? 'android:' + String(json.android_data_subscription || '') : String(json.imsi || '');
						if (_imsiNow && _imsiNow !== '-' && pv.getAttribute('data-imsi') !== _imsiNow) {
							if (pv.getAttribute('data-imsi') != null) { pv.removeAttribute('data-hadata'); }
							pv.setAttribute('data-imsi', _imsiNow);
						}
						if (_hasPhone) {
							pv.textContent = mutil.formatPhone(json.phone, json);
							pv.style.display = '';
							pv.setAttribute('data-hadata', '1');
						} else if (json.backend === 'fg360' || json.sim_state === 'absent' || pv.getAttribute('data-hadata') !== '1') {
							if (json.backend === 'fg360' || json.sim_state === 'absent') {
								pv.textContent = '';
								pv.removeAttribute('data-hadata');
							}
							pv.style.display = 'none';
						}
						_hasPhone = _hasPhone || pv.getAttribute('data-hadata') === '1';
					}

					if (document.getElementById('location')) {
						var viewloc = document.getElementById("location");
						var _loc = String(json.location || '');
						if (!_hasPhone && _loc.length > 1 && _loc != '-') {
							viewloc.style.display = '';
							viewloc.textContent = _(_loc);
						} else {
							viewloc.style.display = 'none';
						}
					}

					if (document.getElementById('sim')) {
						var view = document.getElementById("sim");
						var sv = document.getElementById("simv");
						if (json.no_at == '1' && (json.registration == '' || json.registration == '-')) {
							view.textContent = noAtStatusText(json);
						}
						else if (json.registration == '') { 
						view.textContent = '-';
						}
						else {
						sv.style.visibility = "visible";
						view.textContent = simProblem(json.registration) || json.registration;
						if (json.registration == '0') { 
							view.textContent = _('Not registered');
						}
						if (json.registration == '1') { 
							view.textContent = _('Registered');
						}
						if (json.registration == '2') { 
							view.textContent = _('Searching..');
						}
						if (json.registration == '3') { 
							view.textContent = _('Registering denied');
						}
						if (json.registration == '5') {
							view.innerHTML = '<span class="tginfo-roam" title="' + _('Roaming') + '">®</span>';
							view.appendChild(document.createTextNode(_('Online')));
						}
						if (json.registration == '6') {
							view.textContent = _('Registered, only SMS');
						}
						if (json.registration == '7') {
							view.innerHTML = '<span class="tginfo-roam" title="' + _('Roaming') + '">®</span>';
							view.appendChild(document.createTextNode(_('Online, only SMS')));
						}
					}
					}

					if (document.getElementById('mode')) {
						var view = document.getElementById("mode");
						var mv = String(json.mode || '').trim();
						networkcard.paintRank(view.parentElement, _, mv && mv !== '-' ? json : {});
						var _mibR = document.getElementById('modem-info-block');
						if (_mibR && mutil.ratFill) {
							setCardStyle(_mibR, mutil.ratFill(mv));
						}
						if (mv && mv != '-') {
							var _inact = [];
							for (var _ci = 1; _ci <= 4; _ci++) {
								if (String(json['s' + _ci + 'state'] || '') !== 'deactivated') { continue; }
								var _cbm = String(json['s' + _ci + 'band'] || '').match(/[Bn]\d+/);
								if (!_cbm) { continue; }
								_inact.push(_cbm[0]);
							}
							var _mh = networkcard.carrierLine(_, mutil.formatModeDisplay(mv, json), _inact);
							var _bsd = parseInt(json.bs_distance, 10);
							if (_bsd > 0) {
								var _bskm = (_bsd >= 1000) ? ('~' + (_bsd / 1000).toFixed(1) + ' km') : ('~' + _bsd + ' m');
								_mh += ' <span class="tginfo-freq tginfo-dist">' + _bskm + '</span>';
							}
							var _ca = json._caLabel ? json._caLabel.summary : caSummary(json);
							if (_ca.n > 1) {
								_mh += ' <span class="tginfo-ca" title="' + caTip(_ca) + '">' + _ca.n + 'CA</span>';
							}
							if (view.getAttribute('data-mh') !== _mh) {
								view.innerHTML = _mh;
								view.setAttribute('data-mh', _mh);
							}
						}
						else if (!view.textContent || !view.textContent.trim()) {
							view.textContent = '-';
						}
					}

					updateIpRows(json);

					if (document.getElementById('modem')) {
						var view = document.getElementById("modem");
						if (!json.modem || json.modem.length <= 1) {
						view.textContent = '-';
						}
						else {
						view.textContent = json.modem;
						}
					}

					if (document.getElementById('modemname')) {
						var _al = (json.alias && json.alias !== '-') ? String(json.alias).trim() : '';
						var _nm = _al ? _al
							: ((json.modem && json.modem.length > 1) ? json.modem : _('Modem'));
						if (json.backend === 'hilink') { _nm += ' (HiLink)'; }
						else if (json.at_debug === '1' && json.at_native !== '1') { _nm += ' (Debug)'; }
						var _nt = document.getElementById('modemname-text');
						if (_nt) _nt.classList.toggle('tg-personal-only', !!_al);
						if (_nt && _nt.textContent !== _nm) { _nt.textContent = _nm; }
						renderDebugBtn(json);
						renderWebPassHint(json);
						renderBattery(json);
						renderNa(json);
						renderTemps(json);
						renderAndroidSlots(json);
						renderProtoChip(json);
						renderVidPid(json);
						renderApnLine(json);
					}

					if (document.getElementById('fw')) {
						var view = document.getElementById("fw");
						if (!json.firmware || json.firmware.length <= 1) { 
						view.textContent = '-';
						}
						else {
						view.textContent = json.firmware;
						}
					}

					if (document.getElementById('cport')) {
						var view = document.getElementById("cport");
						if (!json.cport || json.cport.length <= 1) { 
						view.textContent = '-';
						}
						else {
						view.textContent = json.cport;
						}
					}

					if (document.getElementById('protocol')) {
						var view = document.getElementById("protocol");
						if (!json.protocol || json.protocol.length <= 1) {
						view.textContent = '-';
						}
						else {
						view.textContent = mutil.protoLabel(json.protocol);
						}
					}

					bandsui.hwTick(json);

					if (json.iface_proto && json.iface_proto != '-') {
						var _liveMM = mutil.isMMProto(json.iface_proto);
						if (_liveMM && !ifaceProtoIsMM) {
							ifaceProtoIsMM = true;
							bandsui.ungate();
						} else if (!_liveMM) {
							ifaceProtoIsMM = false;
						}
						if (_liveMM && !mmIdx && Date.now() - _mmIdxAt > 15000) {
							_mmIdxAt = Date.now();
							loadMmIdx();
						}
					}

					if (document.getElementById('bandnote-text') && json.protocol && json.protocol != '-' && !bandsui.isStaticNote()) {
						var xmmCap = (json.xmm_capable === '1');
						var isXmm = (String(json.iface_proto || '').toLowerCase() === 'xmm');
						var isHilink = (String(json.backend || '').toLowerCase() === 'hilink');
						var mmBtn = document.getElementById('bandnote-mm-btn');
						var xmmBtn = document.getElementById('bandnote-xmm-btn');
						var dbgBtn = document.getElementById('bandnote-dbg-btn');
						if (json.openstick || (isHilink && !hilinkHasDebug(json))) {
							document.getElementById('bandnote-text').textContent =
								bandsui.isReadOnly() ? _('Band selection is read-only.') :
								_('This modem does not let the router change bands. Only the network mode can be switched.');
							if (mmBtn) { mmBtn.style.display = 'none'; }
							if (xmmBtn) { xmmBtn.style.display = 'none'; }
							if (dbgBtn) { dbgBtn.style.display = 'none'; }
						} else if (bandsui.isTakeover()) {
							document.getElementById('bandnote-text').textContent =
								_('Changing bands briefly interrupts the connection: the app hands the modem to ModemManager, applies the change and reconnects (up to a minute).');
							if (mmBtn) { mmBtn.style.display = 'none'; }
							if (xmmBtn) { xmmBtn.style.display = 'none'; }
							if (dbgBtn) { dbgBtn.style.display = 'none'; }
						} else if (isHilink) {
							document.getElementById('bandnote-text').textContent =
								_('Band and network-mode management is not available in HiLink (web API) mode. Switch the modem to Debug mode (button below): it exposes AT ports for bands, network mode and USSD while keeping the connection.');
							if (mmBtn) { mmBtn.style.display = 'none'; }
							if (xmmBtn) { xmmBtn.style.display = 'none'; }
							if (dbgBtn) { dbgBtn.style.display = hilinkHasDebug(json) ? '' : 'none'; }
						} else if (xmmCap && !isXmm) {
							document.getElementById('bandnote-text').textContent =
								_('Band and network-mode management is not available in %s mode. Switch this modem to XMM mode (button below) to manage bands.').format(mutil.protoLabel(json.protocol));
							if (mmBtn) { mmBtn.style.display = 'none'; }
							if (xmmBtn) { xmmBtn.style.display = ''; }
							if (dbgBtn) { dbgBtn.style.display = 'none'; }
						} else if (!json.modem && !json.imei && String(json.protocol || '') === 'dhcp') {
							document.getElementById('bandnote-text').textContent =
								_('This is a plain USB network device (phone tethering or similar), not a modem: it has no AT port and no control channel. Bands, network mode and other cellular settings are managed on the device itself.');
							if (mmBtn) { mmBtn.style.display = 'none'; }
							if (xmmBtn) { xmmBtn.style.display = 'none'; }
							if (dbgBtn) { dbgBtn.style.display = 'none'; }
						} else {
							var _mbimpWait = mutil.isSharedProxyProto(json.iface_proto);
							document.getElementById('bandnote-text').textContent = _mbimpWait
								? _('ModemManager is still picking up the modem: bands and network mode unlock by themselves in a minute or two, the connection is not affected.')
								: bandsui.isReadOnly()
								? _('Bands and network mode are shown read-only: in %s mode they can be read but not changed. Switch the interface to ModemManager to manage them.').format(mutil.protoLabel(json.protocol))
								: _('Band and network-mode management is not available in %s mode. Switch the interface to ModemManager (in the modem settings) to manage bands.').format(mutil.protoLabel(json.protocol));
							if (mmBtn) { mmBtn.style.display = _mbimpWait ? 'none' : ''; }
							if (xmmBtn) { xmmBtn.style.display = 'none'; }
							if (dbgBtn) { dbgBtn.style.display = 'none'; }
						}
					}

					(function() {
						var mark = document.getElementById('stale-mark');
						if (!mark) { return; }
						var age = parseInt(json.age, 10);
						mark.hidden = !(age > 10);
						if (mark.hidden) { return; }
						var txt = (age < 120)
							? _('Data has not been updated for %d s (shown from the last snapshot)').format(age)
							: _('Data has not been updated for %d min (shown from the last snapshot)').format(Math.round(age / 60));
						mark.title = txt;
						mark.firstElementChild.title = txt;
					}());

					if (document.getElementById('temp')) {
						var view = document.getElementById("temp");
						var viewn = document.getElementById("tempn");
						var t = json.mtemp;
						if (t == null || t == '' || t == '-' || (String(t).length <= 1 && String(t).indexOf(' ') >= 0)) {
						var lv = parseInt(json.mtherm, 10);
						if (!isNaN(lv) && lv >= 0 && lv <= 3) {
							var lbl = [ _('Normal'), _('Warm'), _('Hot'), _('Critical') ][lv];
							view.textContent = lbl;
							view.title = _('Modem thermal throttling level: %d of 3').format(lv);
							setRowVisible(view, true);
						} else {
							setRowVisible(view, false);
						}
						}
						else {
						setRowVisible(view, true);
						var raw = String(t).replace('&deg;', '°');
						var m = raw.match(/-?\d+(?:\.\d+)?/);
						var num = m ? m[0] : raw.replace(/\s*°?\s*C\s*$/, '');
						var txt = m ? (m[0] + ' °C') : raw;
						var lv2 = parseInt(json.mtherm, 10);
						var thermSuffix = '';
						if (!isNaN(lv2) && lv2 >= 1 && lv2 <= 3) {
							thermSuffix = ', ' + [ _('Normal'), _('Warm'), _('Hot'), _('Critical') ][lv2];
							view.title = _('Modem thermal throttling level: %d of 3').format(lv2);
						}
						if (!sameRender(view, num + '|' + thermSuffix)) {
							view.innerHTML = '';
							view.appendChild(document.createTextNode(num + '°'));
							view.appendChild(E('span', { 'class': 'deg-unit' }, 'C'));
							if (thermSuffix) { view.appendChild(document.createTextNode(thermSuffix)); }
						}
						}
					}

					var metrics = { rat: _qualRat, values: {
						csq: json.csq, rssi: json.rssi, rsrp: json.rsrp, rsrq: json.rsrq,
						sinr: sinrUnmeasured(json.sinr, json.rsrq) ? '-' : json.sinr,
						rscp: json.rscp, ecio: json.ecio
					} };
					mutil.qualRssiCap(json.rsrq);
					networkcard.METRICS.forEach(function(metric) {
						var key = metric[0], view = document.getElementById(key);
						if (!view) { return; }
						var value = json[key];
						if (key === 'rscp' || key === 'ecio') {
							var row = document.getElementById(key === 'rscp' ? 'rscpn' : 'ection');
							if (!row) { return; }
							row.style.display = value && value !== '-' ? '' : 'none';
						} else {
							var hide = value == null || value === '' || value === '-';
							view.style.visibility = hide ? 'hidden' : 'visible';
						}
						// Clear a missing reading and its segments together, including
						// rows that can reappear when a standalone widget is removed.
						networkcard.paintMetric(E, _, view, metrics, key);
					});

					renderCellRows(json);

					renderCaTable(json);
					renderNeighbors(json);
}

return view.extend({

modemDialog: baseclass.extend({
		__init__: function(title, description, callback) {
			this.title       = title;
			this.description = description;
			this.callback    = callback;
		},

		load: function() {
			return uci.load('modemdefine');
		},

		render: function(content) {

			var sections = uci.sections('modemdefine');
			var portM = sections.length;

    			var result = "";
    			for (var i = 1; i < portM; i++) {
       			       	result += sections[i].comm_port + '_' + sections[i].network + '#' + sections[i].comm_port + ' - ' + sections[i].modem + ' (' + sections[i].user_desc + ');';
    			}
			var result = result.slice(0, -1);
			var result = result.replace(/\(undefined\)/g, "");

			ui.showModal(this.title, [
				E('div', { 'class': 'cbi-section' }, [
					E('div', { 'class': 'cbi-section-descr' }, this.description),
					E('div', { 'class': 'cbi-section' },
						E('p', {},
							E('div', { 'class': 'cbi-value' }, [
							E('p'),
							E('label', { 'class': 'cbi-value-title' }, [ _('Modem') ]),
							E('div', { 'class': 'cbi-value-field' }, [
								(function() {
									var ch = {}; var order = [];
									(result || "").trim().split(/;/).forEach(function(cmd) {
										var fields = cmd.split(/#/);
										if (!fields[0]) { return; }
										ch[fields[0]] = fields[1] || fields[0];
										order.push(fields[0]);
									});
									var w = new ui.Dropdown(order[0] || '', ch,
										{ id: 'mselect', sort: order });
									var n = w.render();
									n.style.width = '100%';
									return n;
								})()
							]) 
						]),
						)
					),
				]),
				E('div', { 'class': 'right' }, [
					E('button', {
						'class': 'btn',
						'click': ui.createHandlerFn(this, this.handleDissmis),
					}, _('Cancel')),

					' ',
					E('button', {
						'id': 'btn_save',
						'class': 'btn cbi-button-positive important',
						'click': ui.createHandlerFn(this, this.handleSave),
					}, _('Save')),

				]),
			]);
		},

		handleSave: function(ev) {

			return uci.load('modemdefine').then(function() {

				var _msn = document.getElementById('mselect');
				var _msw = _msn ? dom.findClassInstance(_msn) : null;
				var vx = _msw ? String(_msw.getValue() || '') : '';
				var marr = vx.split('_');

				uci.set('modemdefine', '@general[0]', 'main_modem', marr[0].toString());
				uci.set('modemdefine', '@general[0]', 'main_network', marr[1].toString());

				uci.save();
				uci.apply();

				window.setTimeout(function() {
					if (!poll.active()) poll.start();
					location.reload();
				}, 2000);
			});

		},

		handleDissmis: function(ev) {
				ui.hideModal();
				if (!poll.active()) poll.start();
		},

		show: function() {
			ui.showModal(null,
				E('p', { 'class': 'spinning' }, _('Loading'))
			);
			poll.stop();
			this.load().then(content => {
				ui.hideModal();
				return this.render(content);
			}).catch(e => {
				ui.hideModal();
				if (!poll.active()) poll.start();
				ui.addNotification(null, E('p', {}, _('Failed to read modem data') + ': ' + (e.message || e)), 'error');
			})
		},
	}),

simDialog: baseclass.extend({
		__init__: function(title, description, callback) {
			this.title       = title;
			this.description = description;
			this.callback    = callback;
		},

		load: function() {
			var _sArgs = [ 'cached', '10' ];
			if (pageModemPath) { _sArgs.push('for=' + pageModemPath); }
			return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', _sArgs), '{}');
		},

		render: function(content) {

			var json = {};
			try { json = JSON.parse(content) || {}; } catch (e) {}

			if (![json.imei, json.imsi, json.iccid].some(function(v) { return v && String(v).length >= 3; })) {
				if (!poll.active()) poll.start();
				ui.addNotification(null, E('p', {}, _('The modem port is busy, try again in a few seconds')), 'warning');
				return;
			}

			var simRow = function(label, val) {
				return E('tr', { 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'style': 'width:35%; white-space:nowrap; padding:8px 12px 8px 0; vertical-align:top; font-weight:600;' }, [ label ]),
					E('td', { 'class': 'td left tg-private-field', 'style': 'padding:8px 0; font-family:monospace; word-break:break-all; user-select:text;' }, [ (val && String(val).length) ? String(val) : '-' ]),
				]);
			};

			var typeRow = E('tr', { 'class': 'tr', 'style': 'display:none' }, [
				E('td', { 'class': 'td left', 'style': 'width:35%; white-space:nowrap; padding:8px 12px 8px 0; vertical-align:top; font-weight:600;' }, [ _('SIM type') ]),
				E('td', { 'class': 'td left', 'style': 'padding:8px 0; font-family:monospace; user-select:text;', 'id': 'simslot-type' }, [ '-' ]),
			]);

			ui.showModal(this.title, [
				E('div', { 'class': 'cbi-section' }, [
					E('div', { 'class': 'cbi-section-descr' }, this.description),
					E('table', { 'class': 'table', 'style': 'width:100%; background:transparent; border:none; box-shadow:none;' }, [
						simRow(_('SIM IMSI'), json.imsi),
						simRow(_('SIM ICCID'), json.iccid),
						simRow(_('Modem IMEI'), json.imei),
						typeRow,
					]),
				]),
				E('div', { 'class': 'right' }, [
					E('button', {
						'class': 'btn',
						'click': ui.createHandlerFn(this, this.handleDissmis),
					}, _('Close')),
				]),
			], 'tg-sim-dialog');

			var _stArgs = [ 'status' ];
			if (pageModemPath) { _stArgs.push('for=' + pageModemPath); }
			L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/simslot.sh', _stArgs), '').then(function(out) {
				var st = {};
				try { st = JSON.parse(out) || {}; } catch (e) { return; }
				if (st.type) {
					var tc = document.getElementById('simslot-type');
					if (tc) { tc.textContent = st.type; typeRow.style.display = ''; }
				}
			});
		},

		handleDissmis: function(ev) {
				ui.hideModal();
				if (!poll.active()) poll.start();
		},

		show: function() {
			ui.showModal(null,
				E('p', { 'class': 'spinning' }, _('Loading'))
			);
			poll.stop();
			this.load().then(content => {
				ui.hideModal();
				return this.render(content);
			}).catch(e => {
				ui.hideModal();
				if (!poll.active()) poll.start();
				ui.addNotification(null, E('p', {}, _('Failed to read modem data') + ': ' + (e.message || e)), 'error');
			})
		},
	}),

	formdata: { threeginfo: {} },
	
	load: function() {
		var self = this, args = arguments;
		return fresh.check(40304, [ bandsui, extip, modemtabs, mutil, netpri, healthform, netarrange, mobileview, dashboard ]).then(function() { return self._load5g.apply(self, args); });
	},

	_load5g: function() {
		mutil.lsSweep([ 'bands5g2-', 'bands5g-', '5gmodem.esim.active', '5gmodem.ussd.supported',
		                'netpri-pingstate', 'netpri-ssclash-', 'btninfo:' ], 30);
		var config = L.resolveDefault(uci.load('5gmodem'));
		return Promise.all([
			config,
			L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', [ 'peek' ]), '{}'),
			L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/listmodems.sh'), '[]'),
			L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/bands.sh', [ 'mtk-package-needed' ]), '0'),
			config.then(function() {
				if (!netOnlyOn() && dashboard.preloadLayout) { return dashboard.preloadLayout(); }
			}),
			modemtabs.stylesReady
		]).then(function(res) {
			var _lmPaths = [];
			try {
				_lmPaths = (JSON.parse(res[2] || '[]') || []).map(function(m) { return m.path; });
			} catch (e) {}
			var _pk = {};
			try { _pk = JSON.parse(res[1] || '{}') || {}; } catch (e) {}
			var _tabSel = '';
			try { _tabSel = window.sessionStorage.getItem('5gm-tab') || ''; } catch (e) {}
			if (_tabSel) {
				var _tabSec = 'm_' + _tabSel.replace(/[^A-Za-z0-9]/g, '_');
				if ((uci.get('5gmodem', _tabSec, 'path') || '') !== _tabSel
				    || (_lmPaths.length && _lmPaths.indexOf(_tabSel) < 0)) {
					_tabSel = '';
					try { window.sessionStorage.removeItem('5gm-tab'); } catch (e) {}
				}
			}
			pageModemPath = String(_tabSel || _pk.path || uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '');
			loadMmIdx();
			bandsui.init({
				setModemBusy: setModemBusy,
				clearModemBusy: clearModemBusy,
				sameRender: sameRender,
				blockExpanded: blockExpanded,
				pagePath: function() { return pageModemPath; },
				forPage: forPage,
				getMmIdx: function() { return mmIdx; },
				isMM: function() { return ifaceProtoIsMM; },
				setMM: function(v) { ifaceProtoIsMM = !!v; }
			});
			return [ String(res[1] || '{}'), '', null, '{}', String(res[3]).trim() === '1', res[4] ];
		});
	},

	render: function(res) {
		modemtabs.attach({ network: true });
		var _netOnly = netOnlyOn();
		document.body.classList.toggle('sc-netonly', _netOnly);
		if (!_netOnly && noModemRemembered()) {
			var _nmTry = 0;
			var _nmTick = function() {
				var _mib = document.getElementById('modem-info-block');
				if (!_mib) {
					if (++_nmTry < 40) { window.setTimeout(_nmTick, 50); }
					return;
				}
				if (document.getElementById('modem-none-block')) { return; }
				_mib.style.display = 'none';
				[ '[data-blk="cell"]', '[data-blk="freq"]', '[data-blk="ttl"]', '[data-blk="hist"]', '#modem-reboot-block' ].forEach(function(sel) {
					var el = document.querySelector(sel);
					if (el) { el.style.display = 'none'; }
				});
				_mib.parentNode.insertBefore(buildNoModemBlock(), _mib);
			};
			window.setTimeout(_nmTick, 0);
		}
		var m, s, o;

		var showTtl = (uci.get('5gmodem', '@5gmodem[0]', 'show_ttl') !== '0');
		_histOn = (uci.get('5gmodem', '@5gmodem[0]', 'show_history') !== '0');

		var data = Array.isArray(res) ? res[0] : res;
		var mmK  = Array.isArray(res) ? (res[1] || '') : '';

		var initjson = {};
		try { initjson = JSON.parse(data) || {}; } catch (e) {}
		var has6 = (initjson.ipaddr6 != null && String(initjson.ipaddr6).length > 3 && String(initjson.ipaddr6) != '-');
		var ttlv = function(k) { var v = uci.get('5gmodem', '@5gmodem[0]', k); return (v == null) ? '' : v; };

		var ttlget = {};
		try { ttlget = JSON.parse((Array.isArray(res) ? (res[3] || '') : '') || '{}') || {}; } catch (e) {}
		var def4 = ttlget.def4 || '64';
		var def6 = ttlget.def6 || '64';

		ifaceProtoIsMM = mutil.isMMProto(initjson.iface_proto || initjson.protocol);

		var mmHasModem = /current-modes/.test(mmK);
		var mmModes = (function() {
			var mm = mmK.match(/current-modes\s*:\s*allowed:\s*([^;]+);\s*preferred:\s*(\S+)/);
			if (!mm) { return null; }
			return {
				allowed: mm[1].split(',').map(function(x) { return x.trim(); }).sort().join('|'),
				pref: (mm[2].trim() == 'none' ? '' : mm[2].trim())
			};
		})();
		var mmSup = [], mmCur = [];
		mmK.split('\n').forEach(function(ln) {
			var b = ln.match(/^modem\.generic\.(supported|current)-bands\.value\[\d+\]\s*:\s*(\S+)/);
			if (b) { (b[1] == 'supported' ? mmSup : mmCur).push(b[2]); }
		});
		bandsui.setOther(mmCur.filter(function(b) { return b.indexOf('eutran-') != 0 && b.indexOf('ngran-') != 0 && b.indexOf('utran-') != 0; }));
		var msStyle = mmHasModem ? null : 'display:none';
		var has3g = mmHasModem && mmSup.some(function(b) { return b.indexOf('utran-') == 0; });
		var modeActive = function(allowed, preferred) {
			return mmModes &&
			       mmModes.allowed == allowed.split('|').sort().join('|') &&
			       (mmModes.pref || '') == (preferred || '');
		};

		afterFirstPoll(bandsui.loadBands);

		active_select();
		afterFirstPoll(loadSimSlots);

		var upModemDialog = new this.modemDialog(
			_('Defined modems'),
			_('Interface for selecting user defined modems'),
		);

		var upSIMDialog = new this.simDialog(
			_('SIM card menu'),
			_('Information read from the SIM card and device'),
		);

		if (data != null){
		try {

		var json = JSON.parse(data);

		json = networkcard.withSimStatus(json);
		window._lastJson = json;

			if(!json.hasOwnProperty('error')){
				
				if (json.no_at != '1' && (json.registration == 'SIM not inserted' || json.registration == '-')) {
					if (ui.addTimeLimitedNotification)
						ui.addTimeLimitedNotification(null, E('p', _('Problem with registering to the network, check the SIM card')), 5000, 'info');
					else
						ui.addNotification(null, E('p', _('Problem with registering to the network, check the SIM card')), 'info');
				}
				if (json.registration == 'SIM PIN required') { 
					ui.addNotification(null, E('p', _('SIM PIN required')), 'info');
				}
				if (json.registration == 'SIM PUK required') { 
					ui.addNotification(null, E('p', _('SIM PUK required')), 'info');
				}
				if (json.registration == 'SIM failure') { 
					ui.addNotification(null, E('p', _('SIM failure')), 'info');
				}
				if (json.registration == 'SIM busy') { 
					ui.addNotification(null, E('p', _('SIM busy')), 'info');
				}
				if (json.registration == 'SIM wrong') { 
					ui.addNotification(null, E('p', _('SIM wrong')), 'info');
				}
				if (json.registration == 'Network personalization PIN required') {
					ui.addNotification(null, E('p', _('Network personalization PIN required')), 'info');
				}
				if (json.registration == 'SIM PIN2 required') { 
					ui.addNotification(null, E('p', _('SIM PIN2 required')), 'info');
				}
				if (json.registration == 'SIM PUK2 required') { 
					ui.addNotification(null, E('p', _('SIM PUK2 required')), 'info');
				}
				{
					if (json.connt == '' || json.connt == '-') {
						if (ui.addTimeLimitedNotification)
							ui.addTimeLimitedNotification(null, E('p', _('Waiting for the modem to connect…')), 4000, 'info');
					}

			}
			}

			pollTickFn = function() {
				if (document.hidden) { return Promise.resolve(); }
				var requestedPath = pageModemPath, epoch = metricsEpoch;
				if (pendingMetrics) { return pendingMetrics; }
				var _mArgs = [ 'cached', ifaceProtoIsMM ? '6' : '10' ];
				if (pageModemPath) { _mArgs.push('for=' + pageModemPath); }
				pendingMetrics = L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', _mArgs), '')
					.then(function(res) {
						if (epoch !== metricsEpoch || requestedPath !== pageModemPath) { return; }
						var _mj = null;
						try { _mj = JSON.parse(res); } catch (e) {}
						if (L.env.desktop && _mj) {
							// An already open window can outlive a USB port or its owner.
							var next = _mj.error === 'not_active' ? _mj.replacement_path :
								(!requestedPath && !_mj.error && _mj.path);
							if (next && next !== requestedPath) { switchModemInPlace(next); return; }
						}
						if (_mj) { applyMetrics(_mj); }
					}).finally(function() {
						if (epoch === metricsEpoch) { pendingMetrics = null; }
					});
				return pendingMetrics;
				};
				if (!_netOnly) { poll.add(pollTickFn); }
				if (!_netOnly && L.env.desktop) {
					document.addEventListener('visibilitychange', function() {
						if (!document.hidden && poll.active()) { pollTickFn(); }
					});
				}
				window.__5gmInPlaceSwitch = function(p) { switchModemInPlace(p); };

		} catch (err) {
				ui.addNotification(null, E('p', _('Error:') + ' ' + err.message), 'error');
				}
		}

		extip.init().then(function(fl) {
			if (fl.enabled) { extip.subscribe(applyExtIp); }
		});

		var info = _('').format('');
		m = new form.JSONMap(this.formdata, '', '');

		s = m.section(form.TypedSection, '5gmodem', '', null);
		s.anonymous = true;

		s.render = L.bind(function(view, section_id) {

			return E([], [

			netpri.mount(simpleLinks),

			res[4] ? E('div', { 'class': 'cbi-section tginfo' }, [ bandsui.mtkPackagePrompt() ]) : '',

			E('div', { 'class': 'cbi-section tginfo', 'id': 'modem-info-block' }, [

			E('div', { 'class': 'right' }, [
				E('button', {
					'id': 'modc',
					'style': 'position:relative; display:none; margin:0 !important; margin-top:-3% !important; left:95%; top:',
 					'disabled': 'true',
					'data-tooltip': _('Modem selection menu'),
					'class': 'btn cbi-button',
					'click': ui.createHandlerFn(this, function() {
							return upModemDialog.show();
					}),
				}, _('☰')),
			]),

			E('h3', { 'id': 'modemname', 'style': 'font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;' }, [
				E('span', { 'id': 'modemtitle' }, [
					E('span', { 'id': 'modemname-text' }, _('Modem'))
				]),
				E('span', { 'id': 'modemmeta' }, [
					E('span', { 'id': 'stale-mark', 'class': 'tg-status-chip', 'hidden': true, 'style': 'opacity:.55' }, [
						E('img', {
							'src': mutil.icon('icons/5gmodem/cloading.svg'), 'alt': '⌛',
							'style': 'width:12px;height:12px'
						})
					]),
					E('span', { 'id': 'modemchips' })
				])
			]),

			networkcard.summary(E, {
				sim: E('span', {
					'title': null,
					'id': 'simv',
					'style': 'visibility: hidden; display:inline-flex; align-items:center; cursor:pointer; vertical-align:middle;',
					'click': ui.createHandlerFn(this, function() {
							return upSIMDialog.show();
					}),
				}, [
					E('div', { 'class': 'cbi-tooltip-container' }, [
						E('img', {
							'id': 'simicon',
							'src': mutil.icon('icons/5gmodem/op-nosim.svg'),
							'title': _(''),
							'class': 'middle',
						}),
						E('span', { 'id': 'simtip', 'class': 'cbi-tooltip', 'style': 'text-align:left;font-size:80%' }, SIMdata(data)),
					]),
				]),

				status: [
					E('div', { 'id': 'sim', 'class': 'tginfo-reg' }, [ '-' ]),
					E('div', { 'id': 'operator', 'class': 'tginfo-op' }, [ '-' ]),
					E('div', { 'id': 'phone', 'class': 'tginfo-phone', 'style': 'display:none' }, [ '' ]),
					E('div', { 'id': 'location', 'class': 'tginfo-loc' }, [ '-' ]),
				],

				connection: [
					networkcard.radioBlock(E, E('span', { 'id': 'mode', 'class': 'tginfo-tech' }, [ '-' ])),
					E('div', { 'class': 'tginfo-ip', 'id': 'modemipn', 'style': 'display:none' }, [
						E('span', { 'class': 'tginfo-iplabel' }, 'IPv4:'),
						E('span', { 'id': 'modemip' }, [ '' ]),
					]),
					E('div', { 'class': 'tginfo-ip', 'id': 'modemip6n', 'style': 'display:none' }, [
						E('span', { 'class': 'tginfo-iplabel' }, 'IPv6:'),
						E('span', { 'id': 'modemip6' }, [ '' ]),
					]),
					E('div', { 'id': 'connst', 'class': 'tginfo-conn' }, [ '-' ]),
				],

				actions: E('div', { 'class': 'tginfo-right' }, [
					E('div', { 'class': 'tginfo-simslot-row' }, [
						(function() {
							var _env = E('a', { 'id': 'smsenv', 'class': 'tg-smsenv',
								'href': L.url('admin/modem/5gmodem/sms'),
								'title': _('Unread SMS — open Incoming'),
								'style': 'display:none' }, []);
							_env.innerHTML = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="m3 7 9 6 9-6"></path></svg>';
							return _env;
						})(),
						E('div', { 'class': 'tginfo-simslot' + (slotRowHint() ? ' tg-slot-pending' : ''), 'id': 'simslotn', 'style': 'display:none' }, [ '' ]),
					]),
					E('div', { 'class': 'tginfo-envrow' + (tempsOpen() ? ' tg-topen' : '') }, [
						E('div', { 'class': 'tginfo-temp tginfo-batt', 'id': 'battn', 'style': 'display:none' }, []),
						E('div', { 'class': 'tginfo-temp tginfo-temps', 'id': 'tempsn', 'style': 'display:none' }, []),
						E('div', { 'class': 'tginfo-temp', 'id': 'tempn', 'style': 'display:none', 'click': toggleTemps }, [
							E('span', { 'class': 'tginfo-thermo' }, [
								E('img', { 'src': mutil.icon('icons/5gmodem/ctemp.svg'), 'width': '16', 'height': '16', 'alt': _('Modem temperature') })
							]),
							E('span', { 'id': 'temp' }, [ '-' ]),
						]),
					]),
					E('div', { 'id': 'apnline',
						'style': 'text-align:right; font-size:85%; opacity:.8; margin-top:auto; display:none;' }, []),
				]),
			}),
			]),

			collapsibleSection('reboot', _('Restart modem'), [
			E('table', { 'class': 'table' }, [
				E('tr', { 'class': 'tr', 'id': 'rebootn' }, [
					E('td', { 'class': 'td left tg-rb-pad', 'width': '33%' }, []),
					E('td', { 'class': 'td left tginfo-modesw' }, [
						E('button', {
							'id': 'rb-radio-btn',
							'class': 'btn cbi-button cbi-button-remove',
							'data-tooltip': L.env.desktop ? _('Restart radio') : _('Radio restart (CFUN=4→1): quickly re-registers on the network without re-enumerating USB. Try this first.'),
							'click': ui.createHandlerFn(this, function() { return rebootModem(false); })
						}, _('Restart radio')),
						' ',
						E('button', {
							'id': 'rb-full-btn',
							'class': 'btn cbi-button cbi-button-remove',
							'data-tooltip': L.env.desktop ? _('Full restart') : _('Full restart (CFUN=1,1): the modem reboots and re-enumerates on USB. Slower, connection drops ~1 min; use when the radio restart did not help.'),
							'click': ui.createHandlerFn(this, function() { return rebootModem(true); })
						}, _('Full restart')),
						' ',
						E('button', {
							'id': 'btn-power-reboot',
							'class': 'btn cbi-button cbi-button-negative',
							'style': 'display:none',
							'data-tooltip': _('Cuts power to the modem slot for a few seconds - as if you unplugged it. The modem comes back in ~1 min. Use when a full restart did not help.'),
							'click': ui.createHandlerFn(this, function() { return rebootModemPower(); })
						}, _('Power restart'))
					]),
					]),
			]),
			], { 'id': 'modem-reboot-block' }),

			collapsibleSection('cell', _('Cell / Signal Information'), [
			E('table', { 'class': 'table' }, [
				E('tr', { 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('MCC MNC') ]),
					E('td', { 'class': 'td left', 'id': 'mccmnc' }, [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'cidn' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('Cell ID') ]),
					E('td', { 'class': 'td left', 'id': 'cid' }, [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'tacn' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('TAC') ]),
					E('td', { 'class': 'td left', 'id': 'tac' }, [ '-' ]),
					]),
				E('tr', { 'id': 'lacn', 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('LAC') ]),
					E('td', { 'class': 'td left', 'id': 'lac' }, [ '-' ]),
					]),
				E('tr', { 'id': 'enbidn', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
						gl('eNB ID'),
						E('div', { 'class': 'tg-sublabel' }, [ _('(base station)') ]),
					]),
					E('td', { 'class': 'td left', 'id': 'enbid' }, [ '-' ]),
					]),
				E('tr', { 'id': 'pathlossn', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
						gl('Path loss'),
						E('div', { 'class': 'tg-sublabel' }, [ _('(signal attenuation)') ]),
					]),
					E('td', { 'class': 'td left', 'id': 'pathloss' }, [ '-' ]),
					]),
				E('tr', { 'id': 'txpowern', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
						gl('TX power'),
						E('div', { 'class': 'tg-sublabel' }, [ _('(modem transmit level)') ]),
					]),
					E('td', { 'class': 'td left', 'id': 'txpower' }, [ '-' ]),
					]),
				E('tr', { 'id': 'cqin', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('CQI') ]),
					E('td', { 'class': 'td left', 'id': 'cqi' }, [ '-' ]),
					]),
				E('tr', { 'id': 'rin', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
						gl('RI'),
						E('div', { 'class': 'tg-sublabel' }, [ _('(transmission rank)') ]),
					]),
					E('td', { 'class': 'td left', 'id': 'ri' }, [ '-' ]),
					]),
				E('tr', { 'id': 'uecatn', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('UE category') ]),
					E('td', { 'class': 'td left', 'id': 'uecat' }, [ '-' ]),
					]),
				E('tr', { 'id': 'maxraten', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('Max speed') ]),
					E('td', { 'class': 'td left', 'id': 'maxrate' }, [ '-' ]),
					]),
				E('tr', { 'id': 'ambrn', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('Operator limit') ]),
					E('td', { 'class': 'td left', 'id': 'ambr' }, [ '-' ]),
					]),
				E('tr', { 'id': 'imsregn', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ 'IMS' ]),
					E('td', { 'class': 'td left', 'id': 'imsreg' }, [ '-' ]),
					]),
				E('tr', { 'id': 'volten', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ gl('VoLTE') ]),
					E('td', { 'class': 'td left', 'id': 'volte' }, [ '-' ]),
					]),

				E('tr', { 'id': 'csqn', 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					gl('CSQ'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(Signal Strength)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('csq'))
					]),
				E('tr', { 'id': 'rssin', 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					gl('RSSI'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(Received Signal Strength Indicator)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('rssi'))
					]),
				E('tr', { 'id': 'rsrpn', 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					gl('RSRP'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(Reference Signal Receive Power)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('rsrp'))
					]),
				E('tr', { 'id': 'sinrn', 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					gl('SINR'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(Signal to Interference plus Noise Ratio)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('sinr'))
					]),
				E('tr', { 'id': 'rsrqn', 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					gl('RSRQ'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(Reference Signal Received Quality)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('rsrq'))
					]),
				E('tr', { 'id': 'rscpn', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					_('RSCP'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(Received Signal Code Power, 3G)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('rscp'))
					]),
				E('tr', { 'id': 'ection', 'class': 'tr', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [
					_('Ec/No'),
					E('div', { 'class': 'tg-sublabel' }, [ _('(chip energy to noise ratio, 3G)') ]),
					]),
					E('td', { 'class': 'td' }, metricBarEl('ecio'))
					]),
				E('tr', { 'class': 'tr' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('Primary band (PCC) | PCI & EARFCN')]),
					E('td', { 'class': 'td left', 'id': 'pband' }, [ '-' ]),
					]),

				]),
				E('div', { 'id': 'ca-comp', 'style': 'display:none;margin-top:.6em' }, [
					E('h4', { 'style': 'margin:.2em 0 .4em 0' }, [ _('Carrier aggregation (per component)'), E('span', { 'class': 'tginfo-ca', 'id': 'ca-sum', 'style': 'display:none' }, []) ]),
					E('table', { 'class': 'table', 'id': 'ca-table' }, [
					E('tr', { 'class': 'tr table-titles ca-head' }, [
						E('th', { 'class': 'th left' }, [ gl('CC') ]),
						E('th', { 'class': 'th left' }, [ gl('Band') ]),
						E('th', { 'class': 'th' }, [ gl('BW') ]),
						E('th', { 'class': 'th' }, [ gl('PCI') ]),
						E('th', { 'class': 'th' }, [ gl('EARFCN') ]),
						E('th', { 'class': 'th' }, [ gl('RSRP') ]),
						E('th', { 'class': 'th' }, [ gl('RSRQ') ]),
						E('th', { 'class': 'th' }, [ gl('RSSI') ]),
						E('th', { 'class': 'th' }, [ gl('SINR') ]),
						E('th', { 'class': 'th' }, [ gl('MIMO') ]),
						E('th', { 'class': 'th' }, [ gl('Mod') ]),
						E('th', { 'class': 'th' }, [ _('State') ]),
						E('th', { 'class': 'th ca-action' }),
					]),
				].concat([ 'PCC', 'SCC1', 'SCC2', 'SCC3', 'SCC4' ].map(function(cc) {
					return E('tr', { 'class': 'tr ca-row', 'data-cc': cc }, [
						E('td', { 'class': 'td left ca-cc' }, [ cc ]),
						E('td', { 'class': 'td left', 'data-l': 'Band' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'BW' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'PCI' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'EARFCN' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'RSRP' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'RSRQ' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'RSSI' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'SINR' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'MIMO' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': 'Mod' }, [ '-' ]),
						E('td', { 'class': 'td', 'data-l': _('State') }, [ '-' ]),
						E('td', { 'class': 'td ca-action' }, cc === 'PCC' ? [] : [ E('span', { 'class': 'ca-lock' }) ]),
					]);
				}))),
					E('p', { 'id': 'ca-neighbor-note', 'class': 'tg-ca-neighbor-note', 'hidden': true },
						[ '* ', networkcard.carrierMetricSource(_) ])
				]),
				E('div', { 'id': 'nb-comp', 'style': 'display:none;margin-top:.6em' }, [
					E('h4', { 'style': 'margin:.2em 0 .4em 0' }, _('Neighbour cells')),
					E('table', { 'class': 'table', 'id': 'nb-table' }, [
						E('tr', { 'class': 'tr table-titles nb-head' }, [
							E('th', { 'class': 'th left' }, [ _('Cell') ]),
							E('th', { 'class': 'th left' }, [ gl('Band') ]),
							E('th', { 'class': 'th' }, [ gl('PCI') ]),
							E('th', { 'class': 'th', 'id': 'nb-channel-title' }, [ gl('EARFCN') ]),
							E('th', { 'class': 'th' }, [ gl('RSRP') ]),
							E('th', { 'class': 'th' }, [ gl('RSRQ') ]),
							E('th', { 'class': 'th' }, [ gl('RSSI') ]),
							E('th', { 'class': 'th', 'title': _('Cell lock') }, [ _('Lock') ]),
						])
					])
				]),

				E('div', { 'id': 'cell-trial' }),
				E('div', { 'id': 'antports-block', 'style': 'display:none;margin-top:.6em' }, [
					E('h4', { 'id': 'antports-title', 'style': 'margin:.2em 0 .4em 0' }, _('Antenna ports')),
					E('table', { 'class': 'table', 'id': 'antports-table' }, []),
					E('div', { 'id': 'ca-rx-chains', 'style': 'white-space:pre-line;font-size:90%' })
				]),
				E('div', { 'id': 'rxdiv-line',
					'style': 'display:none;font-size:90%;padding:.4em 0 0 0' }, '')
			]),

			collapsibleSection('freq', _('Frequency management'), [
			E('table', { 'class': 'table' }, [
				E('tr', { 'class': 'tr', 'id': 'modeswn', 'style': msStyle }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('Network mode')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'modesw-btns' },
						[
							[ _('Auto'), '2g|3g|4g|5g', '5g' ],
							[ '2G', '2g', '' ],
							[ '3G', '3g', '' ],
							[ '4G', '3g|4g', '4g', '4g' ],
							[ '4G+5G', '3g|4g|5g', '5g' ],
							[ '5G', '3g|5g', '5g', '5g' ]
						].map(L.bind(function(mdef) {
							return E('button', {
								'class': 'btn cbi-button' + (modeActive(mdef[1], mdef[2]) ? ' tg-current' : ''),
								'data-allowed': mdef[1],
								'data-preferred': mdef[2],
								'data-pure': mdef[3] || '',
								'click': ui.createHandlerFn(this, function(ev) {
									var b = ev.currentTarget;
									return bandsui.setNetMode(b.getAttribute('data-allowed'), b.getAttribute('data-preferred'), mdef[0]);
								})
							}, mdef[0]);
						}, this))
					),
					]),
				E('tr', { 'class': 'tr', 'id': 'bands2gn', 'style': 'display:none' }, [
						E('td', { 'class': 'td left', 'width': '33%' }, [ _('2G bands')]),
						E('td', { 'class': 'td left tginfo-modesw', 'id': 'bands-2g' }, [ '-' ]),
						]),
				E('tr', { 'class': 'tr', 'id': 'bands3gn', 'style': has3g ? msStyle : 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('3G bands')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'bands-3g' },
						mmHasModem ? bandsui.buildBandButtons(mmSup, mmCur, 'utran-') : [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'bandsn', 'style': msStyle }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('4G bands')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'bands-lte' },
						mmHasModem ? bandsui.buildBandButtons(mmSup, mmCur, 'eutran-') : [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'bands5gn', 'style': msStyle }, [
					E('td', { 'class': 'td left', 'width': '33%', 'id': 'bands-nr-label' }, [ _('5G bands')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'bands-nr' },
						mmHasModem ? bandsui.buildBandButtons(mmSup, mmCur, 'ngran-') : [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'bands5gsa', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, '5G SA'),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'bands-nr-sa' }),
					]),
				E('tr', { 'class': 'tr', 'id': 'caenn', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('Carrier aggregation')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'caen-cell' }, [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'mode5gn', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('5G in modem')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'mode5g-cell' }, [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'celllockn', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ _('Cell lock')]),
					E('td', { 'class': 'td left tginfo-modesw', 'id': 'celllock-cell' }, [ '-' ]),
					]),
				E('tr', { 'class': 'tr', 'id': 'bandwarnn', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ '' ]),
					E('td', { 'class': 'td left tginfo-modesw' }, [
						E('div', { 'class': 'cbi-value-description' }, _('Changing bands briefly drops the connection: the IP disappears for ~15–20 seconds and comes back automatically. This is normal for this modem.'))
					]),
					]),
				E('tr', { 'class': 'tr', 'id': 'bandsactn', 'style': msStyle }, [
					E('td', { 'class': 'td left', 'width': '33%' }, [ '' ]),
					E('td', { 'class': 'td left tginfo-modesw' }, [
						E('button', {
							'class': 'btn cbi-button cbi-button-action important',
							'click': ui.createHandlerFn(this, function() { return bandsui.applyBands(); })
						}, _('Apply')),
						' ',
						E('button', {
							'class': 'btn cbi-button',
							'id': 'bands-reset',
							'data-tooltip': _('Enable all supported bands'),
							'click': ui.createHandlerFn(this, function() { return bandsui.resetBands(); })
						}, _('All bands'))
					]),
					]),
				E('tr', { 'class': 'tr', 'id': 'bandnote', 'style': 'display:none' }, [
					E('td', { 'class': 'td left', 'width': '33%' }, ' '),
					E('td', { 'class': 'td left' }, [
						E('div', { 'class': 'alert-message info' }, [
							E('p', { 'id': 'bandnote-text', 'style': 'margin:0' },
								_('Band and network-mode switching is unavailable for this modem in the current interface mode. Switch the interface to ModemManager (in the modem settings) to manage bands.')),
							E('div', { 'style': 'margin-top:.6em' }, [
								E('button', {
									'id': 'bandnote-mm-btn',
									'class': 'btn cbi-button cbi-button-action',
									'click': function(ev) {
										ev.preventDefault();
										bandsui.switchToModemManager(ev.target);
									}
								}, _('Switch to ModemManager')),
								E('button', {
									'id': 'bandnote-xmm-btn',
									'class': 'btn cbi-button cbi-button-action',
									'style': 'display:none',
									'click': function(ev) {
										ev.preventDefault();
										bandsui.switchToXmm(ev.target);
									}
								}, _('Switch to XMM')),
								E('button', {
									'id': 'bandnote-dbg-btn',
									'class': 'btn cbi-button cbi-button-action',
									'style': 'display:none',
									'click': function(ev) {
										ev.preventDefault();
										switchToDebug(ev.target);
									}
								}, _('Switch to Debug mode'))
							])
						])
					]),
					]),
			]),
			]),

			showTtl ? collapsibleSection('ttl', _('TTL fixing'), [
				(function() {
					var mkin = function(id, ph) { return E('input', { 'id': id,
						'aria-label': (id.indexOf('ttl4') === 0 ? 'IPv4 TTL ' : 'IPv6 Hop Limit ') + (id.endsWith('in') ? '↓' : '↑'),
						'class': 'cbi-input-text', 'type': 'text', 'inputmode': 'numeric', 'maxlength': '3', 'style': 'width:3.5em;text-align:center', 'placeholder': ph, 'value': ttlv(id) }); };
					return E('div', { 'style': 'display:flex;flex-wrap:wrap;align-items:center;gap:.35em .9em;padding:.2em 0' }, [
						E('span', { 'style': 'display:inline-flex;align-items:center;gap:.35em' }, [
							E('span', { 'style': 'opacity:.8' }, _('TTL IPv4 (in / out)')),
							mkin('ttl4in', def4), ' / ', mkin('ttl4out', def4)
						]),
						has6 ? E('span', { 'style': 'display:inline-flex;align-items:center;gap:.35em' }, [
							E('span', { 'style': 'opacity:.8' }, _('Hop Limit IPv6 (in / out)')),
							mkin('ttl6in', def6), ' / ', mkin('ttl6out', def6)
						]) : '',
						E('button', {
							'class': 'btn cbi-button cbi-button-action important',
							'style': 'white-space:nowrap',
							'click': ui.createHandlerFn(this, function() { return applyTTL(has6); })
						}, _('Apply'))
					]);
				}).call(this)
			]) : '',

			_histOn ? collapsibleSection('hist', _('History'), [ histBuild() ]) : ''
		]);
		}, o, this);

		return m.render().then(function(node) {
			try { netarrange.prepare(node); } catch (e) {}
			var caSection = node.querySelector('#ca-comp');
			if (caSection) { caSection.tgPaintLock = paintCaLock; }
			if (!netOnlyOn()) {
				try { mobileview.prepare(node, sinrUnmeasured, res[5]); } catch (e) {}
				if (initjson && (initjson.modem || initjson.signal)) {
					// LuCI attaches the form after render returns. Paint its cached
					// RAT before the first frame, unless a newer reading won the race.
					var initialEpoch = metricsEpoch, previous = _lastJson, initialCard = node.querySelector('#modem-info-block');
					window.requestAnimationFrame(function() {
						if (initialEpoch === metricsEpoch && previous === _lastJson && initialCard && initialCard.isConnected) {
							applyMetrics(initjson);
						}
					});
				}
			}
			window.setTimeout(initPowerBtn, 0);
			window.setTimeout(buildSimpleUI, 0);
			window.setTimeout(function() { try { netarrange.attach(); } catch (e) {} }, 0);
			return node;
		});
	},

	handleSaveApply: null,
	handleSave: null,
	handleReset: null
});
