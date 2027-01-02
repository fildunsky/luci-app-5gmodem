const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/sms.js'), 'utf8');
function section(start, end) {
	const pos = source.indexOf(start);
	assert.ok(pos >= 0 && source.indexOf(end, pos) > pos);
	return source.slice(pos, source.indexOf(end, pos));
}
const first = '00000000001', second = '00000000002';
function fixture() {
	const noop = () => {};
	const c = { status: {}, ta: { value: 'test' }, update: noop, setBusy(on) { this.busy = on; } };
	const f = {
		c, nw: { num: { value: first }, comp: c }, calls: [], prompts: [], enabled: '1',
		uci: { get: (_, sec, key) => key === 'sendingroup' ? f.enabled : '0', unload: noop, load: async () => {} },
		fs: { read_direct: async () => f.book },
		window: { confirm: question => { f.prompts.push(question); return f.accept; } },
		document: { documentElement: { classList: { contains: () => !!f.private } } },
		smsExec: async args => {
			f.calls.push(args.slice(1, 3).join('/'));
			if (f.reject) throw Error('failed');
			return { stdout: 'error' };
		},
		smsPort: () => 'mock', smsCanSend: () => true, dom: { content: noop }, ui: { addNotification: noop },
		L: { resolveDefault: p => p }, E: noop, paintChips: noop, renderAll: noop, addSent: noop,
		openDlg: () => ({ raw: f.thread }), showStatus: (comp, state, msg, retry) => { f.retry = retry; }
	};
	vm.runInNewContext([
		"String.prototype.format = function(n) { return this.replace('%d', n); }; function _(s) { return s; }",
		'var self = {', section('isBundledContact: function', 'handleContacts: function'), '};',
		section('function sms_is_number', '/* ---------- encoding'),
		section('var bookChanged', 'Promise.resolve(self._bookP)'),
		section('self._bookSaved =', 'var fab = mkWrite'),
		section('function sendTo(', 'self._clearNew =')
	].join('\n'), f);
	return f;
}

test('a reply to a local sender stays in the same conversation as the prefixed contact', async () => {
	const local = '4000000000';
	for (const prefix of ['+1', '+44', '44', '+84', '+886', '+7']) {
		const f = fixture();
		const international = '+' + prefix.replace('+', '') + local;
		const other = (prefix === '+7' ? '+44' : '+7') + local;
		f.uci.get = (_, sec, key) => ({ prefix: '1', pnumber: prefix })[key];
		f.S = { msgs: [{ raw: local, shown: '##########', epoch: 1 }], sent: {} };
		f.sms_local_now = () => '12:00';
		f.smsExec = async args => { f.calls.push(args[1]); return { stdout: 'sms sent sucessfully' }; };
		vm.runInNewContext([
			section('var bookName = function', 'var S = {'),
			section('function buildDialogs()', 'function dlgTitle('),
			section('var sentId = 0', 'function sendTo(')
		].join('\n'), f);
		f.loadBook('Other;' + other + '\nTest;' + international);
		f.S.open = f.buildDialogs()[0].key;
		await f.sendTo(f.c, local, 'test', false);
		assert.deepEqual(f.calls, [prefix + local]);
		assert.equal(f.buildDialogs().length, 1, prefix);
		assert.equal(f.openDlg().name, 'Test');
		assert.equal(f.openDlg().out[0].state, 'ok');
		assert.equal(f.openDlg().msgs[0].shown, '##########');
		f.addSent(other, 'different country', 'ok');
		assert.equal(f.buildDialogs().length, 2);
	}
});

test('no bundled destination, including upgrades with a mixed contact file', () => {
	assert.equal(fs.readFileSync(path.join(__dirname, '../../root/etc/5gmodem/modem/phonebook.user'), 'utf8').trim(), '');
	const f = fixture();
	const legacy = source.match(/var isAuthor = \/\^(.+?)\$\/i/)[1].replaceAll('\\', '');
	f.loadBook(legacy + ';' + first + '\nTest;' + second);
	assert.deepEqual(Array.from(f.smsBook, e => e.code), [second]);
	f.self._bookSaved('Test;' + first);
	assert.equal(f.nw.num.value, first);
	f.self._bookSaved('Test;' + second);
	assert.equal(f.nw.num.value, '');
});

for (const reject of [true, false]) test('retry reads current number and text, rejection=' + reject, async () => {
	const f = fixture();
	f.reject = reject;
	const pending = f.sendTo(f.c, first, 'test', true);
	f.sendTo(f.c, first, 'test', true);
	await pending;
	f.nw.num.value = second;
	f.c.ta.value = 'edited';
	await f.retry();
	assert.deepEqual(f.calls, [first + '/test', second + '/edited']);
	assert.equal(f.c.busy, false);
});

test('cancel stale recipient during settings load and after switching threads', async () => {
	const f = fixture();
	const pending = f.sendTo(f.c, first, 'test', true);
	f.nw.num.value = second;
	await pending;
	assert.deepEqual(f.calls, []);
	f.thread = first;
	await f.sendTo(f.c, first, 'test');
	f.thread = second;
	await f.retry();
	assert.deepEqual(f.calls, [first + '/test']);
});

test('group requires empty recipient, fresh list and confirmation', async () => {
	const f = fixture();
	f.loadBook('Old;' + first);
	f.book = 'New;' + second;
	const send = () => f.sendGroup(f.c, 'test');
	await send();
	f.nw.num.value = '';
	f.enabled = '0';
	await send();
	assert.equal(f.prompts.length, 0);
	f.enabled = '1';
	await send();
	assert.ok(f.prompts[0].includes(second));
	assert.deepEqual(f.calls, []);
	f.private = f.accept = true;
	await send();
	assert.ok(!f.prompts[1].includes(second));
	assert.deepEqual(f.calls, [second + '/test']);
	f.book = '';
	await send();
	f.fs.read_direct = async () => { throw Error('unavailable'); };
	await send();
	assert.equal(f.calls.length, 1);
	assert.equal(f.c.busy, false);
});
