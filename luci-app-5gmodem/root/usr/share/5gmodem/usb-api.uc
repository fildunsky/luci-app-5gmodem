'use strict';
// HTTPS CGI for the private USB listener only. Nothing here is served by LuCI.
import * as fs from 'fs';
const sha256 = require('digest').sha256;
import { nonce, pairing } from './usb-pair.uc';
import { run } from './usb-native.uc';

const folder = '/var/run/5gmodem-api/';
const config = json(fs.readfile('/etc/5gmodem/usb-api/peer.json'));
const client = getenv('REMOTE_ADDR');
const method = getenv('REQUEST_METHOD');
const route = getenv('REQUEST_URI');
const origin = 'https://' + config.address + ':9443';
const now = time();

function respond(code, object, cookie) {
	printf('Status: %d %s\r\n', code, code == 200 ? 'OK' : 'Rejected');
	print('Content-Type: application/json\r\nCache-Control: no-store\r\nX-5gmodem-API: openstick\r\n');
	if (cookie)
		printf('Set-Cookie: openstick_session=%s; Path=/api/; HttpOnly; Secure; SameSite=Strict\r\n', cookie);
	printf('\r\n%J\n', object);
	exit(0);
}

// A LAN bridge may also carry Wi-Fi. Match the requesting station to the
// physical gadget port, including the high byte of the bridge port number.
function onUSB() {
	let usb = config.usb;
	if (getenv('HTTPS') != 'on' || getenv('SERVER_ADDR') != config.address ||
	    !match(usb, /^((usb|rndis|ncm|ecm)[0-9]+|lan:[a-zA-Z0-9_.-]+)$/) || !match(client, /^[0-9.]+$/)) return false;
	for (let line in split(fs.readfile('/proc/net/arp') || '', '\n')) {
		let row = split(trim(line), /\s+/);
		if (row[0] != client || row[2] != '0x2' || !match(row[5], /^[A-Za-z0-9_-]+$/)) continue;
		if (substr(usb, 0, 4) == 'lan:') {
			if (row[5] != substr(usb, 4)) return false;
			let f = fs.popen("ubus call network.interface.lan status", "r");
			if (!f) return false;
			let status = json(f.read("all"));
			return f.close() == 0 && status.up && status.l3_device == row[5] &&
				length(filter(status["ipv4-address"], a => a.address == config.address)) > 0;
		}
		if (row[5] == usb) return true;
		let dir = '/sys/class/net/' + row[5] + '/';
		let port = int(trim(fs.readfile(dir + 'brif/' + usb + '/port_no') || ''), 16);
		if (!port) continue;
		let mac = replace(lc(row[3]), /:/g, '');
		let fdb = fs.readfile(dir + 'brforward', 65536) || '';
		for (let p = 0; p+16 <= length(fdb); p += 16) {
			if (hexenc(substr(fdb, p, 6)) == mac && ord(substr(fdb, p+7, 1)) == 0 &&
			    ord(substr(fdb, p+6, 1)) + 256 * ord(substr(fdb, p+12, 1)) == port) return true;
		}
	}
	return false;
}

function main() {
	if (!onUSB() || getenv('HTTP_HOST') != substr(origin, 8)) respond(403, {});
	let write = method == 'POST', data = null;
	if (write) {
		let n = int(getenv('CONTENT_LENGTH'));
		if (getenv('HTTP_ORIGIN') != origin || getenv('CONTENT_TYPE') != 'application/json' ||
		    !(n > 0 && n <= 2048)) respond(403, {});
		data = json(fs.stdin);
		if (type(data) != 'object') respond(400, {});
	} else if (method != 'GET') respond(405, {});
	if (!write && route == '/api/certificate') respond(200, pairing('certificate'));
	if (write && route == '/api/pair') {
		let peer = pairing('pair', data);
		respond(peer ? 200 : 403, peer || {});
	}
	if (route == '/api/login' && write) {
		if (data.login != 'root' || type(data.password) != 'string' ||
		    !match(data.password, /^[A-Za-z0-9_-]{32}$/)) respond(401, {});
		let auth = { id: data.id, digest: sha256(data.password) };
		if (data.id != null ? !pairing('check', auth) : auth.digest !== config.digest)
			respond(401, {});
		let live = [];
		for (let name in fs.lsdir(folder)) {
			if (!match(name, /^[a-f0-9]{64}$/)) continue;
			if (fs.stat(folder + name).mtime < now - 1800) fs.unlink(folder + name);
			else push(live, name);
		}
		if (length(live) >= 16) respond(429, {});
		let token = nonce(), session = { csrf: nonce(), address: client, issued: now, pair: auth.digest, id: auth.id };
		session.owner = run('owner', null, null);
		if (!fs.writefile(folder + sha256(token), sprintf('%J', session))) respond(503, {});
		respond(200, { authenticated: true, csrf: session.csrf }, token);
	}
	let m = match(getenv('HTTP_COOKIE') || '', /(^|; *)openstick_session=([a-f0-9]{64})(;|$)/);
	let file = m ? folder + sha256(m[2]) : null;
	let record = file ? fs.readfile(file) : null;
	let s = record ? json(record) : null;
	let active = s && s.address == client &&
		(s.id != null ? pairing('check', { id: s.id, digest: s.pair }) : s.pair && s.pair === config.digest) &&
		now >= s.issued && now - s.issued < 86400 && now - fs.stat(file).mtime < 1800;
	if (!write && route == '/api/session') respond(200, { authenticated: !!active });
	if (!active) respond(401, {});
	// uhttpd only exports a fixed set of headers to CGI, excluding X-CSRF-Token.
	if (write) {
		if (!s.csrf || (getenv('HTTP_X_CSRF_TOKEN') !== s.csrf && data._csrf !== s.csrf)) respond(403, {});
		delete data._csrf;
	}
	if (write && route == '/api/logout') {
		fs.unlink(file);
		respond(200, { ok: true });
	}
	let paths = write ? ['/api/native-gps','/api/native-bands','/api/bands','/api/radio','/api/at'] : ['/api/status','/api/history','/api/sms','/api/sms/outgoing'];
	if (route == '/api/history' && s.id == null) respond(404, {});
	if (route == '/api/native-gps' && substr(config.usb, 0, 4) != 'lan:') respond(404, {});
	if (index(paths, route) < 0) respond(404, {});
	// Legacy password-only sessions have no per-controller pairing.
	let allowAt = s.id == null ? false : config.allow_at;
	let output = run(substr(route, 5), data, s.owner, allowAt, s.id != null,
		s.id != null && substr(config.usb, 0, 4) == 'lan:');
	if (!fs.writefile(file, record)) respond(503, {});
	respond(200, output);
}

try { main(); } catch (e) { respond(409, { error: 'Operation unavailable' }); }
