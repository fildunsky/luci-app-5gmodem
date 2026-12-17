'use strict';
// Never send a code until the public certificate matches the out-of-band pin.
import * as fs from 'fs';
const action = ARGV[0];
if (action == 'encode') {
	printf('%J', { action: ARGV[1], args: slice(ARGV, 2) });
	exit(0);
}
let data = json(fs.stdin);
if (action == 'native') {
	if (data.modem?.present !== true) exit(1);
	if (ARGV[1] == 'celltrial') {
		if (data.modem.cell_trials !== true) exit(1);
	} else if (data.modem.native_controls !== true) exit(3);
	exit(0);
}
if (action == 'value') {
	// Native band RPC does not expose remote cell lock operations.
	let view = data.value?.bands ?? data.value;
	if (type(view) == 'object') {
		delete view.celllock;
		delete view.celllock5g;
	}
	if (type(data.value) == 'string') print(data.value);
	else if (type(data.value) == 'object') printf('%J\n', data.value);
	else exit(1);
	exit(0);
}
if (action == 'cert') {
	if (type(data.cert) != 'string' || length(data.cert) > 16384 ||
	    !match(data.cert, /^[A-Za-z0-9+\/]+=*$/) || !fs.writefile(ARGV[1], b64dec(data.cert))) exit(1);
	print('-----BEGIN CERTIFICATE-----\n');
	for (let i=0; i<length(data.cert); i+=64) print(substr(data.cert, i, 64), '\n');
	print('-----END CERTIFICATE-----\n');
} else if (action == 'save') {
	if (type(data.id) != 'string' || !match(data.id, /^[a-f0-9]{16}$/) ||
	    type(data.password) != 'string' || !match(data.password, /^[a-f0-9]{32}$/)) exit(1);
	printf('%J\n', { id: data.id, password: data.password, address: ARGV[1],
		certificate: fs.readfile(ARGV[2]), usb: ARGV[3] });
} else if (action == 'load') {
	if (data.address !== ARGV[1] || data.usb !== ARGV[3] || !fs.writefile(ARGV[2], data.certificate)) exit(1);
	printf('%J\n', { login: 'root', id: data.id, password: data.password });
} else if (action == 'csrf') {
	data._csrf = trim(substr(fs.readfile(ARGV[1]), length('X-CSRF-Token: ')));
	printf('%J\n', data);
} else exit(1);
