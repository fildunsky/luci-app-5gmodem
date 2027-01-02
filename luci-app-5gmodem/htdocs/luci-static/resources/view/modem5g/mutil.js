'use strict';
'require baseclass';
'require view.modem5g.icons as icons';
'require view.modem5g.networkcard as networkcard';
'require view.modem5g.workbench as workbench';

function ratLabel(mv) {
	if (!mv) { return mv; }
	var reps = [
		[/^5G[ \-]?SA\b/i,  '5G'],
		[/^5G[ \-]?NSA\b/i, '5G'],
		[/^5G\b/i,          '5G'],
		[/^LTE_CA\b/i,      '4G+'],
		[/^LTE-A\b/i,       '4G+'],
		[/^LTE\b/i,         '4G'],
		[/^HSPA\+/i,        'H+'],
		[/^HSPA\b/i,        'H+'],
		[/^HSDPA\b/i,       'H'],
		[/^HSUPA\b/i,       'H'],
		[/^UMTS\b/i,        '3G'],
		[/^WCDMA\b/i,       '3G'],
		[/^EDGE\b/i,        'E'],
		[/^GPRS\b/i,        '2G'],
		[/^GSM\b/i,         '2G']
	];
	for (var i = 0; i < reps.length; i++) {
		if (reps[i][0].test(mv)) { return mv.replace(reps[i][0], reps[i][1]); }
	}
	return mv;
}

var BAND_MHZ_4G = {1:2100,2:1900,3:1800,4:1700,5:850,7:2600,8:900,11:1500,12:700,13:700,14:700,17:700,18:850,19:850,20:800,21:1500,24:1600,25:1900,26:850,28:700,29:700,30:2300,31:450,32:1500,34:2000,37:1900,38:2600,39:1900,40:2300,41:2500,42:3500,43:3700,46:5200,47:5900,48:3500,50:1500,51:1500,53:2400,54:1600,65:2100,66:1700,67:700,69:2600,70:1700,71:600,72:450,73:450,74:1500,75:1500,76:1500,85:700,87:410,88:410,103:700,106:900};

var BAND_MHZ_5G = {1:2100,2:1900,3:1800,5:850,7:2600,8:900,12:700,13:700,14:700,18:850,20:800,24:1600,25:1900,26:850,28:700,29:700,30:2300,34:2000,38:2600,39:1900,40:2300,41:2500,46:5200,47:5900,48:3500,50:1500,51:1500,53:2400,54:1600,65:2100,66:2100,67:700,70:2000,71:600,74:1500,75:1500,76:1500,77:3700,78:3500,79:4700,80:1800,81:900,82:800,83:700,84:2100,85:700,86:1700,89:850,90:2500,95:2100,96:6000,97:2300,98:1900,99:1600,100:900,101:1900,102:6200,104:6700,105:600,106:900};

var BAND_DL_ONLY_4G = { 29: 'SDL', 32: 'SDL', 46: 'LAA', 67: 'SDL', 69: 'SDL', 75: 'SDL', 76: 'SDL' };
var BAND_DL_ONLY_5G = { 29: 'SDL', 46: 'NR-U', 75: 'SDL', 76: 'SDL' };

function bandTitle(n, is5g) {
	n = parseInt(n, 10);
	var mhz = is5g ? BAND_MHZ_5G[n] : BAND_MHZ_4G[n];
	var dl = is5g ? BAND_DL_ONLY_5G[n] : BAND_DL_ONLY_4G[n];
	var parts = [];
	if (mhz) { parts.push(mhz + ' MHz'); }
	if (dl) { parts.push(_('%s - receive only, works only as an aggregation carrier').format(dl)); }
	return parts.join(' - ');
}

function formatModeDisplay(mv, row) {
	if (!mv) { return mv; }
	var t = ratLabel(mv);
	// Some providers include only the primary carrier in the mode string.
	var rat = t.match(/^(?:4G\+?|5G(?:\s*\|\s*4G\+?)?)(?=$|\s*\|?\s*[Bn]\d)/);
	if (row && rat) {
		var carrier = function(v) { return (String(v || '').trim().match(/^([Bn]\d{1,3})\b/) || [])[1]; };
		var primary = carrier(row.pband);
		if (primary) {
			var labels = [ primary ];
			for (var i = 1; i <= 4; i++) {
				var extra = carrier(row['s' + i + 'band']);
				if (extra && !/deactiv|inactiv/i.test(row['s' + i + 'state'] || '')) { labels.push(extra); }
			}
			// Match each occurrence once: two different channels can share a band.
			// Leave conflicting vendor and telemetry snapshots separate.
			var shown = t.match(/\b[Bn]\d{1,3}\b/g) || [];
			var missing = labels.slice();
			if ((!shown.length || shown[0] === primary) && shown.every(function(b) {
				var index = missing.indexOf(b);
				if (index < 0) { return false; }
				missing.splice(index, 1);
				return true;
			}) && missing.length) {
				if (rat[0] === '4G' && labels.length > 1 && labels.every(function(b) { return b[0] === 'B'; })) {
					t = '4G+' + t.slice(2);
				}
				t += (shown.length ? ' + ' : ' | ') + missing.join(' + ');
			}
		}
	}
	var m = t.match(/^(5G|4G\+|4G|H\+|H|3G|2G|E)(\b|\s|$)/);
	if (!m) { return t; }
	var label = m[1];
	var rest = t.slice(m[1].length).replace(/^\s*\|?\s*/, '');
	if (!rest) { return label; }
	rest = rest.replace(/\bB(\d+)\b(?!\s*\()/g, function(s, n) {
		return BAND_MHZ_4G[n] ? ('B' + n + ' (' + BAND_MHZ_4G[n] + ' MHz)') : s;
	}).replace(/\bn(\d+)\b(?!\s*\()/g, function(s, n) {
		return BAND_MHZ_5G[n] ? ('n' + n + ' (' + BAND_MHZ_5G[n] + ' MHz)') : s;
	});
	return label + ' | ' + rest;
}

function cellVal(v) {
	v = (v == null) ? '' : String(v);
	return (v === '' || v === '-') ? '' : v;
}

function fourcellsServingCell(j) {
	if (!j || j.error || +j.age > 30) { return {}; }
	var mode = String(j.mode || '').toUpperCase().split('|')[0].trim();
	var technology = /^(?:5G|NR5G|NR)[ _-]*NSA\b/.test(mode) || /^5G\s*\|\s*4G\b/i.test(j.mode) ? 'lte' :
		/^(?:5G|NR5G|NR)(?:\b|_)/.test(mode) ? 'nr' :
		/^(?:LTE|4G)(?:\b|_)/.test(mode) ? 'lte' :
		/^(?:WCDMA|UMTS|HSPA|HSDPA|HSUPA|DC-HSPA|3G)\b/.test(mode) ? 'wcdma' :
		/^(?:GSM|EDGE|GPRS|2G)\b/.test(mode) ? 'gsm' : '';
	var mcc = String(j.operator_mcc || '').trim(), mnc = String(j.operator_mnc || '').trim();
	var plmn = /^\d{3}$/.test(mcc) && /^\d{1,3}$/.test(mnc) ? mcc + mnc.padStart(3, '0') : '';
	var cell = { technology: technology, plmn: plmn };
	if (!plmn || !technology || technology === 'nr') { return cell; }

	var cid = unsignedDecimal(j.cid_dec, technology === 'gsm' ? 65535 : 268435455);
	var lac = unsignedDecimal(j.lac_dec, 65535);
	var tech, number;
	if (technology === 'lte') {
		tech = 3;
		number = unsignedDecimal(j.enbid, 1048575) || (cid !== null ? Math.floor(cid / 256) : null);
		if (!number) { return cell; }
	} else {
		tech = technology === 'gsm' ? 1 : 2;
		if (!cid || (tech === 2 && lac === null)) { return cell; }
		number = tech === 2 ? cid % 65536 : cid;
	}
	cell.number = number;
	cell.lac = lac;
	cell.tech = tech;
	cell.url = 'https://4cells.ru/?plmn=' + plmn + '&tech=' + tech + '&num=' + number +
		(tech === 2 ? '&lac=' + lac : '');
	return cell;
}

function unsignedDecimal(value, max) {
	var digits = String(value == null ? '' : value).trim();
	return /^\d+$/.test(digits) && +digits <= max ? +digits : null;
}

function decHexPair(d, h) {
	d = cellVal(d); h = cellVal(h);
	return (d && h) ? (d + ' (' + h + ')') : (d || h);
}

function caSplitBand(s) {
	s = String(s || '');
	var p = s.split(' @');
	return { band: (p[0] || '').trim(), bw: (p[1] || '').trim() };
}

function bandLabel(b) {
	if (b.indexOf('eutran-') == 0) { return 'B' + b.substring(7); }
	if (b.indexOf('ngran-') == 0) { return 'n' + b.substring(6); }
	if (b.indexOf('utran-') == 0) { return 'B' + b.substring(6); }
	return b;
}

function netModeRank(label) {
	var s = String(label || '');
	if (/auto|авто/i.test(s)) { return -1; }
	var gens = (s.match(/([0-9])\s*G/gi) || []).map(function(x) { return parseInt(x, 10); });
	if (!gens.length) { return 999; }
	var mn = Math.min.apply(null, gens), mx = Math.max.apply(null, gens);
	return mn * 10 + (mx - mn);
}

function sortNetModes(modes) {
	return (modes || []).slice().sort(function(a, b) {
		return netModeRank(a.label) - netModeRank(b.label);
	});
}

function protoLabel(v) {
	return ({
		'qmi': 'QMI', 'qmiraw': 'QMI raw-ip', 'mbim': 'MBIM', 'mbimp': 'MBIM+MM', 'ncm': 'NCM', 'xmm': 'XMM', 'atc': 'ATC',
		'ppp': 'PPP', 'wwan': 'WWAN', '3g': '3G', 'modemmanager': 'ModemManager',
		'fibocom': 'Fibocom', 'dhcp': 'DHCP', 'ecm': 'ECM', 'rndis': 'RNDIS', 'sierra': 'Sierra'
	})[String(v || '').toLowerCase()] || (v || '');
}

var MM_PROTOS = [ 'modemmanager', 'mbimp' ];
var SHARED_PROXY_PROTOS = [ 'mbimp' ];

function protoKey(p) {
	return String(p == null ? '' : p).toLowerCase();
}

function isMMProto(p) {
	return MM_PROTOS.indexOf(protoKey(p)) >= 0;
}

function isSharedProxyProto(p) {
	return SHARED_PROXY_PROTOS.indexOf(protoKey(p)) >= 0;
}

function pdpLabel(v) {
	return ({ 'ipv4v6': 'IPv4v6', 'ipv4': 'IPv4', 'ipv6': 'IPv6' })[String(v || '').toLowerCase()] || (v || '');
}

function localizeBytes(v) {
	var t = String(v == null ? '' : v);
	var bytes = /^(\d+)\s*B$/.exec(t.trim());
	if (bytes) { return workbench.formatBytes(Number(bytes[1]), _, true); }
	return t.replace(/\b(KiB|MiB|GiB|TiB)\b/g, function(u) {
		return { 'KiB': _('KiB'), 'MiB': _('MiB'), 'GiB': _('GiB'), 'TiB': _('TiB') }[u] || u;
	}).replace(/\bB\b/g, _('B'));
}

function formatDateTime(s) {
	if (s == null || !String(s).length) { return ''; }
	if (s.length == 14) {
		return s.replace(/(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})/, "$1-$2-$3 $4:$5:$6");
	} else if (s.length == 12) {
		return s.replace(/(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})/, "$1-$2-$3 $4:$5");
	} else if (s.length == 8) {
		return s.replace(/(\d{4})(\d{2})(\d{2})/, "$1-$2-$3");
	} else if (s.length == 6) {
		return s.replace(/(\d{4})(\d{2})/, "$1-$2");
	}
	return s;
}

var LS_IDX = '5gmodem.lsidx';

function lsIdxRead() {
	try { return JSON.parse(window.localStorage.getItem(LS_IDX) || '{}') || {}; } catch (e) { return {}; }
}
function lsIdxWrite(o) {
	try { window.localStorage.setItem(LS_IDX, JSON.stringify(o)); } catch (e) {}
}
function lsTouch(key) {
	if (!key) { return; }
	var idx = lsIdxRead();
	idx[key] = Math.floor(Date.now() / 1000);
	lsIdxWrite(idx);
}
function lsSweep(prefixes, maxAgeDays) {
	if (!prefixes || !prefixes.length) { return; }
	var now = Math.floor(Date.now() / 1000);
	var ttl = (maxAgeDays || 30) * 86400;
	var keys = [], idx = lsIdxRead(), seen = {}, i, j, k;
	try {
		for (i = 0; i < window.localStorage.length; i++) { keys.push(window.localStorage.key(i)); }
	} catch (e) { return; }
	for (i = 0; i < keys.length; i++) {
		k = keys[i];
		if (!k || k === LS_IDX) { continue; }
		var mine = false;
		for (j = 0; j < prefixes.length; j++) {
			if (k.indexOf(prefixes[j]) === 0) { mine = true; break; }
		}
		if (!mine) { continue; }
		seen[k] = true;
		if (idx[k] == null || idx[k] > now) { idx[k] = now; continue; }
		if (now - idx[k] > ttl) {
			try { window.localStorage.removeItem(k); } catch (e) {}
			delete idx[k];
			delete seen[k];
		}
	}
	for (k in idx) { if (!seen[k]) { delete idx[k]; } }
	lsIdxWrite(idx);
}

var BAND_CC_SRC = '2026-09';
var BAND_CC = {
	RU: { lte: [ 1, 3, 7, 8, 20, 31, 38, 40, 41 ], nr: [ 1, 7, 40, 79 ], umts: [ 1, 8 ], gsm: [ 900, 1800 ] },
	US: { lte: [ 2, 4, 5, 12, 13, 14, 17, 25, 26, 29, 30, 41, 46, 48, 66, 71 ], nr: [ 2, 5, 25, 41, 66, 70, 71, 77, 258, 260, 261 ] },
	CA: { lte: [ 2, 4, 5, 7, 12, 13, 17, 29, 66, 71 ], nr: [ 66, 71, 77, 78 ] },
	MX: { lte: [ 2, 4, 5, 7, 28, 66 ], nr: [ 7, 78 ] },
	BR: { lte: [ 1, 3, 5, 7, 28, 38, 40 ], nr: [ 1, 3, 7, 28, 78 ] },
	AR: { lte: [ 2, 4, 5, 7, 28, 66 ], nr: [ 78 ] },
	CL: { lte: [ 2, 4, 5, 7, 28, 66 ], nr: [ 28, 66, 78 ] },
	CO: { lte: [ 2, 4, 5, 7, 28, 66 ], nr: [ 78 ] },
	PE: { lte: [ 2, 4, 5, 7, 8, 28, 66 ], nr: [ 78 ] },
	CN: { lte: [ 1, 3, 5, 8, 34, 38, 39, 40, 41 ], nr: [ 1, 5, 8, 28, 41, 78, 79 ] },
	HK: { lte: [ 1, 3, 7, 8, 40 ], nr: [ 1, 78, 79 ] },
	TW: { lte: [ 1, 3, 7, 8, 28 ], nr: [ 1, 78 ] },
	JP: { lte: [ 1, 3, 8, 11, 18, 19, 21, 26, 28, 41, 42 ], nr: [ 3, 28, 77, 78, 79, 257 ] },
	KR: { lte: [ 1, 3, 5, 7, 8 ], nr: [ 78 ] },
	IN: { lte: [ 1, 3, 5, 8, 28, 40, 41 ], nr: [ 28, 78, 258 ] },
	ID: { lte: [ 1, 3, 5, 8, 40 ], nr: [ 1, 3, 40 ] },
	TH: { lte: [ 1, 3, 8, 28, 40, 41 ], nr: [ 1, 28, 41, 258 ] },
	VN: { lte: [ 1, 3, 8, 28 ], nr: [ 41, 78 ] },
	PH: { lte: [ 1, 3, 5, 7, 28, 40, 41 ], nr: [ 28, 41, 78 ] },
	MY: { lte: [ 1, 3, 7, 8, 28, 38, 40 ], nr: [ 28, 78 ] },
	SG: { lte: [ 1, 3, 7, 8, 28, 38, 40 ], nr: [ 1, 3, 28, 78, 258 ] },
	AU: { lte: [ 1, 3, 5, 7, 8, 28, 40 ], nr: [ 1, 3, 5, 28, 40, 78, 258 ] },
	NZ: { lte: [ 1, 3, 7, 8, 28, 40 ], nr: [ 40, 78 ] },
	PK: { lte: [ 1, 3, 5, 8 ], nr: [ 41, 78 ] },
	BD: { lte: [ 1, 3, 8, 40, 41 ], nr: [ 41 ] },
	GB: { lte: [ 1, 3, 7, 8, 20, 28, 32, 38, 40 ], nr: [ 1, 3, 28, 78 ] },
	DE: { lte: [ 1, 3, 7, 8, 20, 28, 32 ], nr: [ 1, 3, 28, 78 ] },
	FR: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 1, 3, 28, 78 ] },
	IT: { lte: [ 1, 3, 7, 8, 20, 28, 32 ], nr: [ 28, 78, 258 ] },
	ES: { lte: [ 1, 3, 7, 8, 20 ], nr: [ 28, 78 ] },
	PT: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 28, 78 ] },
	NL: { lte: [ 1, 3, 7, 8, 20, 28, 32, 38 ], nr: [ 1, 28, 78 ] },
	BE: { lte: [ 1, 3, 7, 8, 20 ], nr: [ 28, 78 ] },
	CH: { lte: [ 1, 3, 7, 8, 20, 28, 32, 38, 75 ], nr: [ 1, 28, 78 ] },
	AT: { lte: [ 1, 3, 7, 8, 20, 28, 32, 38 ], nr: [ 28, 78 ] },
	PL: { lte: [ 1, 3, 7, 8, 20, 40 ], nr: [ 1, 28, 38, 78 ] },
	CZ: { lte: [ 1, 3, 7, 8, 20, 38 ], nr: [ 1, 28, 78 ] },
	SK: { lte: [ 1, 3, 7, 8, 20 ], nr: [ 28, 78 ] },
	HU: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 28, 78 ] },
	RO: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 78 ] },
	BG: { lte: [ 1, 3, 8, 20 ], nr: [ 1, 78 ] },
	GR: { lte: [ 1, 3, 7, 8, 20 ], nr: [ 28, 78 ] },
	SE: { lte: [ 1, 3, 7, 8, 20, 28, 38 ], nr: [ 28, 78 ] },
	NO: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 28, 78 ] },
	FI: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 28, 78 ] },
	DK: { lte: [ 1, 3, 7, 8, 20, 28, 32, 38 ], nr: [ 28, 78 ] },
	IE: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 28, 78 ] },
	EE: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 78 ] },
	LV: { lte: [ 3, 7, 20, 28 ], nr: [ 78 ] },
	LT: { lte: [ 1, 3, 7, 8, 20, 28 ], nr: [ 78 ] },
	RS: { lte: [ 1, 3, 8, 20 ], nr: [ 28, 78 ] },
	HR: { lte: [ 1, 3, 7, 8, 20 ], nr: [ 28, 78 ] },
	TR: { lte: [ 1, 3, 7, 8, 20 ], nr: [ 28, 78 ] },
	UA: { lte: [ 1, 3, 7, 8 ], nr: [ 28, 78 ] },
	BY: { lte: [ 3, 7, 20 ], nr: [ 78 ] },
	KZ: { lte: [ 3, 7, 8, 20 ], nr: [ 78 ] },
	UZ: { lte: [ 3, 7, 20 ], nr: [ 78 ] },
	KG: { lte: [ 3, 7, 20 ], nr: [ 78 ] },
	TJ: { lte: [ 3, 20 ], nr: [ 78 ] },
	AM: { lte: [ 3, 7, 20 ], nr: [ 20 ] },
	GE: { lte: [ 3, 7, 20 ], nr: [ 78 ] },
	AZ: { lte: [ 3, 7 ], nr: [  ] },
	MD: { lte: [ 3, 7, 8, 20 ], nr: [ 78 ] },
	IL: { lte: [ 1, 3, 7, 28 ], nr: [ 28, 78 ] },
	AE: { lte: [ 1, 3, 7, 20 ], nr: [ 41, 78 ] },
	SA: { lte: [ 1, 3, 8, 20, 38, 40, 41 ], nr: [ 41, 78 ] },
	QA: { lte: [ 3, 7, 20 ], nr: [ 78 ] },
	EG: { lte: [ 3 ], nr: [ 41 ] },
	IR: { lte: [ 3, 7, 42 ], nr: [ 78 ] },
	ZA: { lte: [ 1, 3, 7, 8, 20, 28, 38, 40 ], nr: [ 78 ] },
	NG: { lte: [ 3, 7, 8, 20, 28 ], nr: [ 78 ] },
	KE: { lte: [ 1, 3, 8, 20, 28 ], nr: [ 78 ] },
	MA: { lte: [ 3, 7, 20 ], nr: [ 28, 78 ] }
};
var BAND_MCC = {
	'250': 'RU', '310': 'US', '311': 'US', '312': 'US', '313': 'US', '314': 'US', '315': 'US', '316': 'US',
	'302': 'CA', '334': 'MX', '724': 'BR', '722': 'AR', '730': 'CL', '732': 'CO', '716': 'PE', '460': 'CN',
	'454': 'HK', '466': 'TW', '440': 'JP', '441': 'JP', '450': 'KR', '404': 'IN', '405': 'IN', '406': 'IN',
	'510': 'ID', '520': 'TH', '452': 'VN', '515': 'PH', '502': 'MY', '525': 'SG', '505': 'AU', '530': 'NZ',
	'410': 'PK', '470': 'BD', '234': 'GB', '235': 'GB', '262': 'DE', '208': 'FR', '222': 'IT', '214': 'ES',
	'268': 'PT', '204': 'NL', '206': 'BE', '228': 'CH', '232': 'AT', '260': 'PL', '230': 'CZ', '231': 'SK',
	'216': 'HU', '226': 'RO', '284': 'BG', '202': 'GR', '240': 'SE', '242': 'NO', '244': 'FI', '238': 'DK',
	'272': 'IE', '248': 'EE', '247': 'LV', '246': 'LT', '220': 'RS', '219': 'HR', '286': 'TR', '255': 'UA',
	'257': 'BY', '401': 'KZ', '434': 'UZ', '437': 'KG', '436': 'TJ', '283': 'AM', '282': 'GE', '400': 'AZ',
	'259': 'MD', '425': 'IL', '424': 'AE', '430': 'AE', '431': 'AE', '420': 'SA', '427': 'QA', '602': 'EG',
	'432': 'IR', '655': 'ZA', '621': 'NG', '639': 'KE', '604': 'MA'
};
function bandRegion(json) {
	var j = json || {};
	var pick = function(v) { var s = String(v == null ? '' : v).trim(); return (/^\d{3}$/).test(s) ? s : ''; };
	var cands = [ pick(j.operator_mcc) ];
	if (!cands[0]) {
		cands = [ pick(j.home_mcc) ];
		var im = String(j.imsi == null ? '' : j.imsi).trim();
		if (/^\d{6,}$/.test(im)) { cands.push(im.slice(0, 3)); }
	}
	for (var i = 0; i < cands.length; i++) {
		var cc = cands[i] && BAND_MCC[cands[i]];
		if (cc && BAND_CC[cc]) { return { mcc: cands[i], cc: cc, src: BAND_CC_SRC, bands: BAND_CC[cc] }; }
	}
	return null;
}

function flagEmoji(cc) {
	cc = String(cc || '').toUpperCase();
	if (!/^[A-Z]{2}$/.test(cc)) { return ''; }
	return String.fromCodePoint(0x1F1E6 + cc.charCodeAt(0) - 65, 0x1F1E6 + cc.charCodeAt(1) - 65);
}

// The command is selectable even on routers served over plain HTTP.
function driverCommand(cmd) {
	// Keep package names together on phones without adding line breaks to the clipboard.
	var code = E('code');
	cmd.split(' ').forEach(function(word, i) {
		if (i) { code.appendChild(document.createTextNode(' ')); }
		code.appendChild(word.indexOf('kmod-') === 0 ? E('span', {}, word) : document.createTextNode(word));
	});
	var mark = E('span', { 'aria-hidden': 'true' });
	mark.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>';
	var label = E('span', { 'aria-live': 'polite' }, _('Copy command'));
	var button = E('button', { 'type': 'button', 'class': 'cbi-button', 'title': _('Copy command') }, [ mark, label ]);
	var reset;
	function copied() {
		label.textContent = _('Copied');
		button.setAttribute('data-copied', '');
		window.clearTimeout(reset);
		reset = window.setTimeout(function() {
			label.textContent = _('Copy command');
			button.removeAttribute('data-copied');
		}, 1800);
	}
	function select() {
		var selection = window.getSelection(), range = document.createRange();
		range.selectNodeContents(code);
		selection.removeAllRanges();
		selection.addRange(range);
		try {
			if (document.execCommand('copy')) { selection.removeAllRanges(); copied(); }
		} catch (e) { /* Leave the command selected for manual copy. */ }
	}
	button.addEventListener('click', function(ev) {
		ev.preventDefault();
		if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
			navigator.clipboard.writeText(cmd).then(copied, select);
		} else { select(); }
	});
	return E('div', { 'class': 'tg-code tg-modem-out tg-driver-command' }, [
		E('div', { 'class': 'tg-code-lang' }, [
			E('span', {}, 'sh'),
			E('span', { 'class': 'tg-modem-outact' }, [ button ])
		]),
		E('pre', { 'class': 'tg-code-body', 'dir': 'ltr' }, [ code ])
	]);
}

function driverHint(row) {
	var title = row.missing ? _('Missing modem drivers') : _('Modem drivers did not bind');
	var hint = E('details', {}, [
		E('summary', {}, [ E('span', {}, title), E('small', {}, [ row.bus + ' ' + row.path + ' · ' + row.id ]) ])
	]);
	if (row.missing) {
		if (/^(?:apk update && apk add|opkg update && opkg install)(?: kmod-[a-z0-9-]+)+$/.test(row.command)) {
			hint.appendChild(E('div', {}, _('Run this command on the router over SSH.')));
			hint.appendChild(driverCommand(row.command));
			if (row.bus === 'USB') { hint.appendChild(E('div', {}, _('Reconnect the USB modem after installation.'))); }
		} else {
			hint.appendChild(E('code', {}, [ row.packages ]));
		}
	}
	if (row.unbound) {
		hint.appendChild(E('div', {}, [ _('Drivers are present but did not bind. Check the kernel log (dmesg).'), ' ', E('code', {}, [ row.unbound ]) ]));
	}
	return hint;
}

// Scope the result to this placeholder and selection. Do not start a report
// or an extra timer. Leave an open hint intact on repeated metrics updates.
function driverHints(fs, host, path, fallback) {
	if (!host || L.env.desktop || L.env.standalone) { return; }
	var state = host._driverCheck;
	if (!state || state.path !== path) {
		state = host._driverCheck = { path: path };
		host.textContent = '';
		if (fallback) { fallback.hidden = false; }
	}
	if (path === null || state.pending || Date.now() < state.next) { return; }
	state.pending = true;
	return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/collect.sh', [ 'drivers' ]), '[]').then(function(raw) {
		if (host._driverCheck !== state) { return; }
		state.pending = false;
		state.next = Date.now() + 30000;
		if (raw === state.raw) { return; }
		state.raw = raw;
		host.textContent = '';
		var rows;
		try { rows = JSON.parse(raw); } catch (e) {}
		if (Array.isArray(rows)) {
			rows.forEach(function(row) {
				if (!row || (path && path !== row.path) || !/^[0-9a-f:.-]+$/.test(row.path) ||
				    !/^[0-9a-f]{4}:[0-9a-f]{4}$/.test(row.id) || !/^(USB|PCIe)$/.test(row.bus) ||
				    !(row.missing || row.unbound)) { return; }
				host.appendChild(driverHint(row));
			});
		}
		if (fallback) { fallback.hidden = !!host.firstChild; }
	});
}

// The optional third record is shared by simple and Pro on this host.
var lookPending;
// Stable flag positions shared by the Network card and the other pages.
var summaryFields = ['phone', 'apn', 'ip', 'temp', 'distance', 'rank', 'clock', 'traffic', 'speed', 'logo'];
// The original 'auto' record selects the default continuous meter.
function meterOptions() {
	return [['auto', _('Smooth')], ['bars', _('Segments')], ['ring', _('Ring')], ['value', _('Numbers')]];
}
function applyLook(value) {
	var m = /^(0|[1-9][0-9]{0,8}):(soft|full|none)-(auto|bars|ring|value)(?:-(auto|blue|green|purple|rose)-([0-3][0-9a-f]{2}))?$/.exec(value || '0:soft-auto');
	if (!m) { throw Error(); }
	var root = document.documentElement;
	var hidden = parseInt(m[5], 16) || 0;
	root.dataset.tgTint = m[2];
	root.dataset.tgPalette = m[4] || 'auto';
	root.dataset.tgOmit = summaryFields.filter(function(k, i) { return hidden & (1 << i); }).join(' ');
	if (root.dataset.tgMeter !== m[3]) {
		root.dataset.tgMeter = m[3];
		document.querySelectorAll('.tg-reading-meter, [data-blk=cell] td').forEach(networkcard.refreshCellScale);
	}
	return { revision: m[1], tint: m[2], meter: m[3], color: m[4] || 'auto', hidden: hidden,
		extra: m[4] ? '-' + m[4] + '-' + m[5] : '' };
}
function loadLook(fs, args) {
	if (!args && lookPending) { return lookPending; }
	var read = fs.exec('/usr/share/5gmodem/setopt.sh', ['widgets'].concat(args || [])).then(function(r) {
		if (r.code !== 0) { throw Error(); }
		var result = JSON.parse(r.stdout);
		if (result.conflict || !result.pro || !result.simple) { throw Error(); }
		return applyLook(result.look);
	});
	lookPending = read;
	function done() { if (lookPending === read) { lookPending = null; } }
	read.then(done, done);
	return read;
}

// Only the Statistics page and the optional SIM limit widget read the plan.
function quotaOption(key) {
	// Avoid putting a raw SIM identifier in a configuration option name.
	var a = 2166136261, b = 5381;
	for (var i = 0; i < key.length; i++) {
		a = Math.imul(a ^ key.charCodeAt(i), 16777619);
		b = Math.imul(b, 33) ^ key.charCodeAt(i);
	}
	return 'quota_' + (a >>> 0).toString(16) + '_' + (b >>> 0).toString(16);
}

function cycleStart(now, first) {
	return new Date(now.getFullYear(), now.getMonth() - (now.getDate() < first ? 1 : 0), first);
}

function cycleBytes(data, key, now, first) {
	var start = cycleStart(now, first);
	return Object.keys(data).reduce(function(sum, item) {
		var parts = item.split('|'), y = parts[1] && parts[1].split('-');
		if (parts[0] !== key || !y || y.length !== 2) { return sum; }
		var v = data[item], month = new Date(+y[0], +y[1] - 1, 1);
		if (month > now) { return sum; }
		if (month >= start) { return sum + Number(v.rx) + Number(v.tx); }
		return sum + Object.keys(v.days || {}).reduce(function(total, d) {
			var date = new Date(+y[0], +y[1] - 1, +d);
			return total + (date >= start && date <= now ? Number(v.days[d]) : 0);
		}, 0);
	}, 0);
}

return baseclass.extend({
	quotaOption: quotaOption,
	cycleStart: cycleStart,
	cycleBytes: cycleBytes,
	summaryFields: summaryFields,
	applyLook: applyLook,
	meterOptions: meterOptions,
	loadLook: loadLook,
	driverHints: driverHints,
	isOpenStick: function(uci, section) {
		return uci.get('5gmodem', section, 'vidpid') === '18d1:d001' &&
			uci.get('5gmodem', section, 'product') === 'HandsomeMod Device';
	},
	icon: function(p) { return icons.url(p); },
	API: 40304,
	signalSvg: networkcard.signalSvg,
	signalSet: networkcard.signalSet,
	QUAL_T: networkcard.QUAL_T,
	QUAL_COLOR: networkcard.QUAL_COLOR,
	QUAL_GRAD: networkcard.QUAL_GRAD,
	ratFill: networkcard.ratFill,
	qualRat: networkcard.qualRat,
	qualThresholds: networkcard.qualThresholds,
	qualLevel: networkcard.qualLevel,
	qualRssiCap: networkcard.qualRssiCap,
	qualPct: networkcard.qualPct,
	trialScale: networkcard.trialScale,
	readingScale: networkcard.readingScale,
	tileMeter: networkcard.tileMeter,
	refreshCellScale: networkcard.refreshCellScale,
	bandRegion: bandRegion,
	flagEmoji: flagEmoji,
	ratLabel: ratLabel,
	formatModeDisplay: formatModeDisplay,
	cellVal: cellVal,
	externalMapLayersEnabled: false,
	fourcellsServingCell: fourcellsServingCell,
	decHexPair: decHexPair,
	caSplitBand: caSplitBand,
	bandLabel: bandLabel,
	netModeRank: netModeRank,
	sortNetModes: sortNetModes,
	protoLabel: protoLabel,
	isMMProto: isMMProto,
	isSharedProxyProto: isSharedProxyProto,
	pdpLabel: pdpLabel,
	operatorIcon: networkcard.operatorIcon,
	localizeBytes: localizeBytes,
	formatPhone: networkcard.formatPhone,
	formatDuration: networkcard.formatDuration,
	formatDateTime: formatDateTime,
	lsTouch: lsTouch,
	lsSweep: lsSweep,
	bandTitle: bandTitle,
	BAND_DL_ONLY_4G: BAND_DL_ONLY_4G,
	BAND_DL_ONLY_5G: BAND_DL_ONLY_5G,
	BAND_MHZ_4G: BAND_MHZ_4G,
	BAND_MHZ_5G: BAND_MHZ_5G
});
