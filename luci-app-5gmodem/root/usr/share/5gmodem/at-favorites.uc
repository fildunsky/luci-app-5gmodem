'use strict';
import * as fs from 'fs';

const file = '/etc/5gmodem/modem/at-favorites.json';

function valid(key, rows) {
	if (type(key) != 'string' || index(key, '5gmodem:at:favorites:') != 0 || type(rows) != 'array')
		return false;
	for (let row in rows) {
		if (type(row) != 'object' || row.type !== 'cmd' || type(row.name) != 'string' ||
		    type(row.code) != 'string' || !match(row.code, /^AT/i) || match(row.code, /[\r\n]/))
			return false;
	}
	return true;
}

function save(edit) {
	if (type(edit) != 'object' || !valid(edit.key, edit.items) || !length(edit.items))
		exit(1);

	// Lock a stable inode across replacement of the JSON file.
	let lock = fs.open('/var/run/5gmodem-at-favorites.lock', 'a');
	if (!lock || !lock.lock('x'))
		exit(1);
	let groups = json(fs.readfile(file));
	if (type(groups) != 'object')
		exit(1);
	for (let key, list in groups)
		if (!valid(key, list)) exit(1);

	let rows = groups[edit.key] || [];
	let bycode = {};
	for (let row in rows) bycode[row.code] = row.name;
	if (edit.action === 'import') {
		for (let row in edit.items) {
			if (row.code in bycode) continue;
			push(rows, row);
			bycode[row.code] = row.name;
		}
	} else {
		let item = edit.items[0];
		if (length(edit.items) != 1 || (edit.action !== 'put' && edit.action !== 'remove') ||
		    !('previous' in edit) || edit.previous !== bycode[item.code])
			exit(1);
		rows = filter(rows, row => row.code !== item.code);
		if (edit.action === 'put') unshift(rows, item);
	}
	if (length(rows)) groups[edit.key] = rows;
	else delete groups[edit.key];
	let text = sprintf('%J', groups);
	if (length(text) > 32768) exit(1);
	let tmp = file + '.new';
	let f = fs.open(tmp, 'w', 0600);
	if (!f || f.write(text) != length(text) || !f.flush() || !f.close() || !fs.rename(tmp, file)) {
		fs.unlink(tmp);
		exit(1);
	}
	print(sprintf('%J\n', { rows: rows }));
}

try {
	save(json(getenv('TG_AT_FAVORITES')));
} catch (e) {
	exit(1);
}
