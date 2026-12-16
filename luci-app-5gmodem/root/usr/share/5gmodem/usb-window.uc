'use strict';
// Each CGI request rechecks the transient listener, USB device and both routes.
import * as fs from 'fs';
const start = '/.5gmodem-usb', resources = '/usr/share/5gmodem/';
const dir = ARGV[1] || fs.dirname(getenv('DOCUMENT_ROOT'));
let cfg;
function check(ok) { if (!ok) die('Unavailable'); }
function random() {
	let f = fs.open('/dev/urandom', 'r'), bytes = f.read(32);
	f.close();
	check(length(bytes) == 32);
	return hexenc(bytes);
}
function privateIP(ip) {
	let a = iptoarr(ip);
	return length(a) == 4 && (a[0] == 10 || (a[0] == 192 && a[1] == 168) ||
		(a[0] == 172 && a[1] >= 16 && a[1] <= 31));
}
function onlink(cidr, addr) {
	let a = iptoarr(cidr[0]), b = iptoarr(addr), bits = int(cidr[1]);
	if (length(a) != 4 || length(b) != 4 || bits < 8 || bits > 31 || addr == cidr[0]) return false;
	for (let i = 0; bits > 0; i++, bits -= 8)
		if (((a[i] ^ b[i]) & (255 << (bits < 8 ? 8 - bits : 0))) != 0) return false;
	return true;
}
function live() {
	let node = '/sys/bus/usb/devices/' + cfg.path;
	return clock(true)[0] - cfg.created < (fs.stat(dir + '/peer') ? 600 : 30) &&
		fs.readfile('/var/run/5gmodem-windows/' + cfg.path) == cfg.dir &&
		trim(fs.readfile(node + '/devnum') || '') == cfg.number &&
		fs.realpath('/sys/class/net/' + cfg.usb + '/device/..') == fs.realpath(node) &&
		!fs.stat('/sys/class/net/' + cfg.usb + '/master');
}
function route(ip, device) {
	check(match(ip, /^[0-9.]+$/) && length(iptoarr(ip)) == 4);
	let proc = fs.popen('ip -4 route get ' + ip, 'r');
	let first = split(trim(proc.read('line') || ''), /[ \t]+/);
	proc.close();
	return first[0] == ip && first[1] == 'dev' && first[2] == device;
}
function target(port) {
	return cfg.gateway + (port == 80 ? '' : ':' + port);
}
function connectTo(port, seconds, request) {
	check(live() && route(cfg.gateway, cfg.usb) && (port == 80 || port == 8088));
	// BusyBox nc in OpenWrt is client-only. Use an unlinked temporary file
	// to keep headers, cookies and binary POST data out of process arguments.
	let input = fs.mkstemp();
	check(input && input.write(request) == length(request));
	input.seek(0);
	// Stock BusyBox does not include timeout or nc -w on all releases.
	let proc = fs.popen('nc ' + cfg.gateway + ' ' + port + ' < /proc/self/fd/' + input.fileno() +
		' & client=$!; (sleep ' + seconds + '; kill "$client" 2>/dev/null) >/dev/null &' +
		' timer=$!; wait "$client"; kill "$timer" 2>/dev/null', 'r');
	input.close();
	return proc;
}
function detect(port, uri, needle) {
	let f = connectTo(port, 1, 'GET ' + uri + ' HTTP/1.0\r\nHost: ' + target(port) + '\r\nConnection: close\r\n\r\n');
	let text = f.read(16384) || '';
	f.close();
	return index(text, needle) >= 0;
}
function prepare() {
	cfg = { dir, path: ARGV[2], number: ARGV[3], lan: ARGV[4], local: split(ARGV[5], '/'),
		usb: ARGV[6], gateway: ARGV[8], kind: ARGV[9], port: 80, landing: '/',
		created: clock(true)[0], secret: random(), prefix: 'usb_' + substr(random(), 0, 16) + '_' };
	cfg.cookie = 'grant_' + cfg.prefix + '=' + random();
	check(privateIP(cfg.local[0]) && privateIP(cfg.gateway) && cfg.gateway != cfg.local[0] &&
		onlink(split(ARGV[7], '/'), cfg.gateway) && live() && route(cfg.gateway, cfg.usb));
	if (cfg.kind == 'tether') {
		if (detect(80, '/cgi-bin/luci/', 'luci-static/')) cfg.landing = '/cgi-bin/luci/admin/modem/5gmodem/settings#tele';
		else if (detect(8088, '/', '<title>5gmodem Web</title>')) { cfg.port = 8088; cfg.landing = '/settings#tele'; }
	}
	let port = 49152 + (int(substr(random(), 0, 4), 16) % 16384);
	cfg.origin = 'http://' + cfg.local[0] + ':' + port;
	check(fs.writefile(dir + '/state', sprintf('%J', cfg)));
	print(port);
}
function watch() {
	check(live());
	let ticket = dir + '/result';
	check(fs.writefile(ticket + '.tmp', sprintf('%J\n', { url: cfg.origin + start + '#' + cfg.secret })) &&
		fs.rename(ticket + '.tmp', ticket));
	while (live()) sleep(1000);
}
function reply(status, body, lines) {
	print('Status: ', status, '\r\nCache-Control: no-store\r\nReferrer-Policy: same-origin\r\n',
		lines || '', '\r\n', body || '');
}
const returned = ['content-type', 'content-encoding', 'content-language', 'content-disposition', 'www-authenticate',
	'content-security-policy', 'x-content-type-options', 'x-frame-options', '__requestverificationtoken',
	'__requestverificationtokenone', '__requestverificationtokentwo'];
function response(f, method) {
	let status = match(f.read('line') || '', /^HTTP\/1\.[01] ([2-5][0-9][0-9]) /);
	check(status);
	let lines = '', html = false, compressed = false;
	for (let n = 0; ; ) {
		let row = f.read('line');
		check(row && (n += length(row)) < 32768);
		if (row == '\r\n' || row == '\n') break;
		let pair = match(trim(row), /^([a-zA-Z0-9_-]+):[ \t]*([^\r\n]*)$/);
		check(pair);
		let key = lc(pair[1]), value = pair[2];
		check(key != 'transfer-encoding');
		if (key == 'set-cookie') {
			if (!match(value, /^[A-Za-z0-9_.-]+=/)) continue;
			value = cfg.prefix + replace(value, /;[ \t]*domain=[^;]*/gi, '');
		} else if (key == 'location') {
			let base = 'http://' + target(cfg.port);
			if (index(value, base + '/') == 0) value = substr(value, length(base));
			check(match(value, /^(\/|[A-Za-z0-9_.-]+(\/|$))/) && index(value, '//') != 0 && index(value, '\\') < 0);
		} else if (index(returned, key) < 0) continue;
		if (key == 'content-type') html = index(lc(value), 'text/html') == 0;
		if (key == 'content-encoding') compressed = true;
		lines += key + ': ' + value + '\r\n';
	}
	reply(status[1] + ' USB', '', lines);
	if (method == 'HEAD') return;
	for (let n = 0; n < 8388608 && live();) {
		let chunk = f.read(16384);
		if (!chunk) break;
		// uhttpd exports a fixed set of CGI headers. HiLink XHR requests
		// carry their verification tokens in one of those standard fields.
		if (!n && html && !compressed && cfg.kind == 'hilink')
			chunk = replace(chunk, /<head(\s[^>]*)?>/i, m => m + '<script src="/.5gmodem-headers.js"></script>');
		print(chunk);
		n += length(chunk);
	}
}
function forward(method, uri, body, cookies) {
	let host = target(cfg.port);
	let req = method + ' ' + uri + ' HTTP/1.0\r\nHost: ' + host + '\r\nConnection: close\r\n';
	for (let key in ['content-type','accept','accept-language','user-agent','authorization']) {
		let v = getenv((key == 'content-type' ? '' : 'HTTP_') + uc(replace(key, '-', '_')));
		if (v && !match(v, /[\r\n]/)) req += key + ': ' + v + '\r\n';
	}
	let extra = getenv('HTTP_X_HTTP_METHOD_OVERRIDE') || '';
	if (cfg.kind == 'hilink' && index(extra, 'usb-') == 0) {
		let fields = json(b64dec(substr(extra, 4)));
		for (let key in ['__requestverificationtoken', 'x-requestverificationtoken', 'x-csrf-token', 'x-requested-with']) {
			let v = fields[key];
			if (type(v) == 'string' && match(v, /^[ -~]+$/)) req += key + ': ' + v + '\r\n';
		}
	}
	if (getenv('HTTP_ORIGIN')) req += 'Origin: http://' + host + '\r\n';
	let ref = getenv('HTTP_REFERER') || '';
	if (index(ref, cfg.origin + '/') == 0)
		req += 'Referer: http://' + host + substr(ref, length(cfg.origin)) + '\r\n';
	if (length(cookies)) req += 'Cookie: ' + join('; ', cookies) + '\r\n';
	if (getenv('CONTENT_LENGTH')) req += 'Content-Length: ' + length(body) + '\r\n';
	let f = connectTo(cfg.port, 10, req + '\r\n' + body);
	try { response(f, method); }
	catch (err) { reply('502 Bad Gateway'); }
	f.close();
}
function handle() {
	let peer = getenv('REMOTE_ADDR'), method = getenv('REQUEST_METHOD'), uri = getenv('REQUEST_URI');
	let origin = getenv('HTTP_ORIGIN');
	check(live() && onlink(cfg.local, peer) && route(peer, cfg.lan) &&
		'http://' + getenv('HTTP_HOST') == cfg.origin && (!origin || origin == cfg.origin));
	check(match(method, /^(GET|HEAD|POST|PUT|DELETE)$/) &&
		match(uri, /^\/[^ \r\n\\]*$/) && index(uri, '//') != 0);
	if (uri == start && method == 'GET')
		return reply('200 OK', fs.readfile(resources + 'usb-window.html'), 'Content-Type: text/html\r\nX-Frame-Options: DENY\r\n');
	check(method == 'GET' || method == 'HEAD' || origin == cfg.origin);
	let size = getenv('CONTENT_LENGTH') || '0';
	check(match(size, /^[0-9]{1,7}$/) && int(size) <= 1048576);
	let body = int(size) ? fs.stdin.read(int(size)) : '';
	check(length(body) == int(size));
	if (uri == start && method == 'POST') {
		check(body === cfg.secret && fs.mkdir(dir + '/claimed'));
		check(fs.writefile(dir + '/peer', peer));
		return reply('200 OK', cfg.landing, 'Set-Cookie: ' + cfg.cookie + '; Path=/; Max-Age=600; HttpOnly; SameSite=Strict\r\n');
	}
	let cookies = map(split(getenv('HTTP_COOKIE') || '', ';'), c => trim(c));
	check(fs.readfile(dir + '/peer') == peer && index(cookies, cfg.cookie) >= 0);
	if (uri == '/.5gmodem-headers.js' && cfg.kind == 'hilink')
		return reply('200 OK', fs.readfile(resources + 'usb-headers.js'), 'Content-Type: application/javascript\r\n');
	let own = map(filter(cookies, c => index(c, cfg.prefix) == 0), c => substr(c, length(cfg.prefix)));
	forward(method, uri, body, own);
}
if (ARGV[0] == 'prepare') prepare();
else {
	cfg = json(fs.readfile(dir + '/state'));
	if (ARGV[0] == 'watch') watch();
	else {
		try { handle(); }
		catch (err) { reply('403 Forbidden'); }
	}
}
