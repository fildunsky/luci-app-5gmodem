'use strict';
'require baseclass';

var YT_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true">' +
	'<rect x="2" y="4.5" width="20" height="15" rx="4.2" fill="#FF0000"/>' +
	'<path d="M10 8.5l6 3.5-6 3.5z" fill="#fff"/></svg>';
var PING_PRESETS = {
	'youtube.com':    { name: 'YouTube',    svg: YT_ICON },
	'api.telegram.org': { name: 'Telegram', img: 'tg.svg', plain: true },
	'github.com':     { name: 'GitHub',     img: 'github.svg' },
	'google.com':     { name: 'Google',     color: '#4285F4', glyph: 'G' },
	'cloudflare.com': { name: 'Cloudflare', color: '#F38020', glyph: '☁' },
	'yandex.ru':      { name: 'Yandex',     color: '#FF3B30', glyph: 'Я' }
};
function pingInfo(host) {
	host = String(host || 'youtube.com').trim();
	var p = PING_PRESETS[host.toLowerCase()];
	if (p) { return { host: host, name: p.name, color: p.color, glyph: p.glyph, svg: p.svg, img: p.img, plain: p.plain, custom: false }; }
	return { host: host, name: host, color: null, glyph: '⚡', custom: true };
}

var DANGEROUS_AT = [
	/\+CFUN\s*=\s*[0-9]/i,
	/\+(?:EUSB|EGMR|EPON|EPOF|ESIMS|QPOWD|QRESET|RESET|FACTORY)(?:\s*=|\s*;|\s*$)/i,
	/\^SETPORT\s*=/i,
	/^AT\s*(&F|Z)\d*\s*(;|$)/i,
	/\+QPCIE\s*=\s*"adb"/i,
	/\+QCFG\s*=\s*"usbcfg"\s*,/i,
	/\+QCFG\s*=\s*"data_interface"\s*,/i,
	/\+QCFG\s*=\s*"pcie\/mode"\s*,/i,
	/\+QFASTBOOT/i,
	/\+QPRTPARA\s*=\s*3/i
];

function isDangerousAt(cmd) {
	var s = String(cmd || '');
	return DANGEROUS_AT.some(function(re) { return re.test(s); });
}

function formatBytes(n, tr, iec) {
	n = Number(n) || 0;
	var units = iec ? [ tr('B'), tr('KiB'), tr('MiB'), tr('GiB'), tr('TiB') ]
	                : [ tr('B'), tr('KB'), tr('MB'), tr('GB'), tr('TB') ];
	var i = 0;
	while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
	var d = (i === 0) ? 0 : (n < 10 ? 2 : (n < 100 ? 1 : 0));
	return n.toFixed(d) + ' ' + units[i];
}

function mapLinks(lat, lon) {
	var la = Number(lat).toFixed(6), lo = Number(lon).toFixed(6);
	return {
		ya: 'https://yandex.ru/maps/?pt=' + lo + ',' + la + '&z=16&l=map',
		g: 'https://www.google.com/maps?q=' + la + ',' + lo,
		'2gis': 'https://2gis.ru/geo/' + lo + ',' + la,
		osm: 'https://www.openstreetmap.org/?mlat=' + la + '&mlon=' + lo + '#map=16/' + la + '/' + lo
	};
}

function atChain(cmds) {
	return cmds.map(function(c, i) {
		c = String(c).trim();
		return (i === 0) ? c : c.replace(/^at(?=[+^$*#])/i, '');
	}).join(';');
}

function isAtLine(s) { return (/^at/i).test(String(s || '').trim()); }

function parseLegacyLine(s) {
	var m = s.match(/^(.*?)\s*(?:➜|→|->)\s*(.*)$/);
	if (m) {
		var name = m[1].trim();
		var parts = m[2].split(';');
		if (parts.length > 1 && parts[0].trim() === parts[1].trim()) { parts.shift(); }
		var code = atChain(parts);
		return code ? { name: (name || code), code: code } : null;
	}
	if (s.indexOf(';') >= 0 && !isAtLine(s)) {
		var f = s.split(';');
		var c2 = atChain(f.slice(1));
		if (c2) { return { name: f[0].trim() || c2, code: c2 }; }
	}
	return null;
}

function parseTemplates(content, translate) {
	var tr = function(s) { return s ? translate(s) : s; };
	var out = [], desc = null;
	String(content || '').split('\n').forEach(function(raw) {
		var s = raw.trim();
		if (s === '') { desc = null; return; }
		if (s.slice(0, 2) === '##') {
			out.push({ type: 'section',
				name: tr(s.replace(/^#+/, '').replace(/[═=─\-\s]+$/, '').trim()) });
			desc = null; return;
		}
		if (s.charAt(0) === '#') { desc = s.replace(/^#+\s?/, '').trim(); return; }
		var legacy = parseLegacyLine(s);
		if (legacy) { out.push({ type: 'cmd', name: tr(legacy.name), code: legacy.code }); desc = null; return; }
		var code = atChain(s.split(';'));
		if (code) { out.push({ type: 'cmd', name: desc ? tr(desc) : code, code: code }); }
		desc = null;
	});
	return out;
}

function atFamilyFor(vp, model) {
	vp = String(vp || '').toLowerCase();
	var m = String(model || '').toLowerCase();
	if (/compal|vos_5g|rxm|sg500/.test(m)) { return 'compal'; }
	if (/fm350/.test(m) || vp.indexOf('0e8d:712') === 0) { return 'fm350'; }
	if (/l850|l860/.test(m) || vp === '8087:095a' || vp === '413c:81d9') { return 'xmm'; }
	if (vp === '1199:a001' || /em7345/.test(m)) { return 'xmm7160'; }
	if (vp === '05c6:90d6') { return 'compal'; }
	if (vp === '1bc7:1910' || vp === '1bc7:1911') { return 'qualcomm'; }
	if (vp.indexOf('1bc7:') === 0 || /telit|lm9/.test(m)) { return 'telit'; }
	if (vp.indexOf('2c7c:') === 0 || /quectel|^e[gmp]\d|^r[gm]5/.test(m)) { return 'quectel'; }
	if (vp.indexOf('1e0e:') === 0 || /simcom|sim7/.test(m)) { return 'simcom'; }
	if (vp.indexOf('12d1:') === 0 || /huawei/.test(m)) { return 'huawei'; }
	if (vp === '19d2:1485' || vp === '19d2:1432' || vp === '19d2:1489' || vp === '19d2:1275' || /mf28/.test(m)) { return 'zte'; }
	if (vp === '413c:81d7' || vp === '413c:81e0' || vp === '413c:81e4' || vp === '413c:81e6' || vp === '413c:81d8' || vp === '0489:e0b5' || vp === '0489:e0b4' || vp === '05c6:9025'
		|| vp === '05c6:90d5' || vp.indexOf('1e2d:00b') === 0 || /t99w|t77w|dw58|mv31/.test(m)) { return 'qualcomm'; }
	return null;
}

function selectedModem(modems, active, key) {
	return modems.find(function(modem) { return modem[key] === active; }) || modems[0] || null;
}

function distinguishModems(modems, name, suffix, hasAlias) {
	var names = modems.map(name);
	return names.map(function(value, index) {
		var modem = modems[index];
		return (!hasAlias || !hasAlias(modem)) && names.indexOf(value) !== names.lastIndexOf(value)
			? value + ' (' + (suffix(modem) || index + 1) + ')' : value;
	});
}

return baseclass.extend({
	pingInfo: pingInfo, isDangerousAt: isDangerousAt, formatBytes: formatBytes, mapLinks: mapLinks,
	parseTemplates: parseTemplates, atFamilyFor: atFamilyFor,
	selectedModem: selectedModem, distinguishModems: distinguishModems
});
