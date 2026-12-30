const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../htdocs/luci-static/resources/view/modem5g/sms.js'), 'utf8');
const cut = (from, to) => source.slice(source.indexOf(from), source.indexOf(to));

function element(tag, attrs = {}, children = []) {
	return {
		tag, attrs, children: Array.isArray(children) ? children : [ children ], style: {},
		classList: { toggle() {} },
		setAttribute(name, value) { attrs[name] = value; },
		addEventListener(name, fn) { attrs[name] = fn; }
	};
}

function checkboxes(node) {
	if (!node || !node.children) { return []; }
	return node.children.flatMap(check => check.tag === 'input' && check.attrs.type === 'checkbox'
		? [ check ] : checkboxes(check));
}

test('the initial desktop preview picks the newest conversation without marking it read', () => {
	const S = { screen: 'list', autoOpen: true, open: null };
	const dialogs = [{ key: 'Newest', newCount: 1 }, { key: 'Other', newCount: 1 }];
	let phone = true;
	const ctx = vm.createContext({ S, isPhone: () => phone, buildDialogs: () => dialogs });
	vm.runInContext(cut('function openDlg(', 'function dlgTitle(') +
		cut('function autoPick(', 'function paintOpen('), ctx);
	ctx.autoPick();
	assert.equal(S.open, null);
	phone = false;
	ctx.autoPick();
	assert.equal(S.open, 'Newest');
	assert.equal(S.screen, 'list');
	assert.equal(dialogs[0].newCount, 1);
	S.open = 'Other';
	ctx.autoPick();
	assert.equal(S.open, 'Other');
});

test('the mobile pane stays valid when desktop has no thread, shows the feed or has a draft', () => {
	const S = { screen: 'list', view: 'dlg', threadSel: new Set(), pushed: false };
	const root = element('div');
	const ctx = vm.createContext({
		S, root, isPhone: () => false, openDlg: () => S.open, paintOpen() {},
		viewSegs: [], lp: {}, setSelMode() {}, setThreadSelMode() {}
	});
	S.sel = new Set();
	vm.runInContext(cut('function setScreen(', 'function goScreen(') +
		cut('function setView(', 'function setSelMode('), ctx);
	ctx.setScreen('thread');
	assert.equal(root.attrs['data-screen'], 'list');
	S.open = 'Sender';
	ctx.setScreen('thread');
	assert.equal(root.attrs['data-screen'], 'thread');
	ctx.setView('feed');
	assert.equal(root.attrs['data-screen'], 'list');
	ctx.setScreen('thread');
	assert.equal(root.attrs['data-screen'], 'list');
	ctx.setScreen('new');
	ctx.setView('dlg');
	assert.equal(root.attrs['data-screen'], 'new');
});

function fixture() {
	const message = (index, text, parts, epoch) =>
		({ index, text, parts, epoch, raw: 'Sender', local: '09:00', isNew: false });
	const dialogue = {
		key: 'Sender', shown: 'Sender', alpha: true,
		msgs: [ message('1', 'leave', 1, 1), message('7-8', 'multipart', 2, 2) ],
		out: [{ id: 1, text: 'outgoing', state: 'ok', local: '09:01', epoch: 3 }]
	};
	const other = { key: 'Second', shown: 'Second', msgs: [ message('9', 'beta', 1, 4) ], out: [] };
	const state = {
		screen: 'thread', threadSelMode: false, threadSel: new Set(), msgSource: 'modem:ME',
		view: 'feed', selMode: false, sel: new Set(), filter: '', msgs: dialogue.msgs.concat(other.msgs),
		deleting: false
	};
	const calls = [], removed = [], notices = [];
	const records = [1, 7, 8, 9].map(index => ({ index, sender: 'Fixture', timestamp: '09:00', content: 'part' + index }));
	let batch;
	const self = {
		_S: state, _listProgress() {}, _setDeleting(on) { state.deleting = on; },
		_removeMsgs(indexes) { removed.push(...indexes); },
		_doRefresh() {}
	};
	const context = vm.createContext({
		S: state, self, smsReadOnly: false, smsStoragePending: false, currentSource: state.msgSource,
		smsPort: () => '', smsExec: args => context.fs.exec_direct('smsbridge', args), sms_cache_key: () => context.currentSource,
		sms_storage: () => 'ME', sms_parse_status: () => ({}),
		uci: { load: () => Promise.resolve(), get: () => undefined },
		L: { resolveDefault: value => Promise.resolve(value) },
		fs: { exec_direct(_, args) {
			calls.push(Array.from(args));
			if (args[0] === 'recv') { return JSON.stringify({ msg: records, snapshot: 'fixture' }); }
			if (args[0] === 'delete-start') { batch = args[1].split(',').map(Number); return '{"state":"running"}'; }
			if (args[0] === 'delete-status') { return JSON.stringify({ state: 'done', ok: batch }); }
			return '';
		} },
		ui: { addNotification(_, msg) { notices.push(msg); } }, window: { setTimeout(callback) { callback(); }, addEventListener() {} },
		_: label => label, E: element, ibtn: (_, label, cls, attrs) => element('button', attrs, label),
		icon: name => element('span', {}, name), dom: { content(node, children) { node.children = children; } },
		openDlg: () => dialogue, autoPick() {}, paintOpen() {}, isPhone: () => false,
		buildDialogs: () => [ dialogue, other ], sms_fmt_sender: value => value,
		sms_feed_time: time => time, sms_short_time: time => time,
		avatar: () => ({ childNodes: [] }), dlgTitle: d => d.shown,
		threadSec: element('section'), reply: { el: element('div'), lock() {} },
		deleteProgress: () => ({}), sms_hm: time => time, sms_day_label: () => '',
		sms_rich: text => [ text ]
	});
	vm.runInContext([
		'String.prototype.format = function(n) { return this.replace("%d", n); };',
		cut('var smsDirect = false;', '// what the backend'),
		cut('function sms_slots(', 'function sms_keys_apply('),
		cut('var lp = {};', 'lp.items = E('),
		'lp.items = E("div");',
		cut('function setSelMode(', '/* ---------- conversations ---------- */'),
		cut('function matches(', 'function openDialog('),
		cut('var th = {};', 'var reply = makeComposer'),
		cut('function setThreadSelMode(', 'function renderHead()'),
		'Object.assign(self, {' + cut('\n\thandleDelete:', '\n\tpopTimeout:') + '});',
		'renderThread(false);'
	].join('\n'), context);
	state.slots = context.sms_slots(records);
	const deleteMessages = self.handleDelete.bind(self);
	let deletion;
	self.handleDelete = (...args) => { deletion = deleteMessages(...args); return deletion; };
	return {
		context, calls, removed, dialogue, state, records, notices,
		select() { context.th.selBtn.attrs.click(); return checkboxes(context.th.body); },
		deleteSelected() { context.th.selDel.attrs.click(); return deletion; },
		deleteFromList() { context.lp.bDel.attrs.click(); return deletion; }
	};
}

test('unread filter clears previous selections and keeps read SMS outside bulk actions', () => {
	const { context: c, state, dialogue } = fixture();
	state.msgs[0].isNew = true;
	dialogue.newCount = 1;
	state.sel.add('9');
	c.setUnread(true);
	assert.equal(c.lp.items.children.length, 1);
	assert.equal(state.sel.size, 0);
	state.sel.add('1');
	assert.deepEqual(Array.from(c.selectedMsgs(), m => m.index), ['1']);
	state.view = 'dialogs';
	c.setUnread(true);
	assert.equal(c.lp.items.children.length, 1);
	state.sel.add('Sender');
	assert.deepEqual(Array.from(c.selectedMsgs(), m => m.index), ['1']);
	c.setUnread(false);
	assert.equal(state.sel.size, 0);
	assert.equal(c.lp.items.children.length, 2);
	state.sel.add('Sender');
	assert.deepEqual(Array.from(c.selectedMsgs(), m => m.index), ['1', '7-8']);
});

test('conversation deletion submits only the selected SMS and all of its parts', async () => {
	const f = fixture();
	const checks = f.select();
	assert.equal(checks.length, 2, 'outgoing bubble has no checkbox');
	assert.equal(f.context.th.selDel.disabled, true);
	checks[1].checked = true;
	checks[1].attrs.change();
	assert.equal(f.context.th.selDel.disabled, false);
	await f.deleteSelected();
	assert.deepEqual(f.calls.filter(args => args[0] === 'delete-start'), [
		[ 'delete-start', '8,7', 'ME', '-', 'fixture' ]
	]);
	assert.deepEqual(f.removed, [ '7-8' ]);
});

test('refresh prunes a selection when its modem slot now contains another SMS', () => {
	const f = fixture();
	const [check] = f.select();
	check.checked = true;
	check.attrs.change();
	f.dialogue.msgs[0] = { ...f.dialogue.msgs[0], text: 'other' };
	f.context.renderThread(false);
	assert.equal(f.state.threadSel.size, 0);
	assert.equal(checkboxes(f.context.th.body)[0].checked, false);
	assert.equal(f.context.th.selDel.disabled, true);
});

test('read-only conversations cannot select or delete messages', () => {
	const f = fixture();
	f.context.smsReadOnly = true;
	f.context.renderThread(false);
	assert.equal(f.context.th.selBtn.style.display, 'none');
	assert.equal(f.select().length, 0);
	assert.equal(f.deleteSelected(), undefined);
	assert.deepEqual(f.calls, []);
});

function usbInbox() {
	const f = fixture();
	const path = 'web_1-2_1';
	const c = f.context;
	c.document = { hidden: false };
	c.root = { isConnected: true };
	c.L.env = { usbInbox: {} };
	c.uci.get = () => path;
	c.smsPath = () => path;
	c.usbUnread = 11;
	c.fs.exec_direct = (_, args) => {
		f.calls.push(Array.from(args));
		return args[0] === 'usb-import' ? '{"imported":true}' : '{"msg":[]}';
	};
	vm.runInContext(cut('var usbImport = null;', 'function doRefreshInner('), c);
	f.load = (port = path) => c.receiveInbox(c.currentSource, [ 'SM', '/dev/5gmodem/' + port ]);
	return f;
}

test('opening the USB inbox loads unread records before the list, once even during a poll', async () => {
	const f = usbInbox();
	await Promise.all([f.load(), f.load()]);
	assert.deepEqual(f.calls, [
		['usb-import', 'for=web_1-2_1'], ['recv', 'SM', '/dev/5gmodem/web_1-2_1']
	]);
	assert.equal(f.context.usbUnread, 0);
	await f.load();
	assert.equal(f.calls.filter(args => args[0] === 'usb-import').length, 1);
});

test('a hidden inbox, composer, stale page or different modem must not mark unread SMS', async () => {
	const f = usbInbox();
	f.context.document.hidden = true;
	await f.load();
	f.context.document.hidden = false;
	f.state.screen = 'new';
	await f.load();
	f.state.screen = 'list';
	await f.load('web_1-3_2');
	f.context.root.isConnected = false;
	await f.load();
	assert.equal(f.calls.some(args => args[0] === 'usb-import'), false);
	assert.equal(f.context.usbUnread, 11);
});

test('a failed USB read remains retryable and a late reply cannot replace another inbox', async () => {
	const f = usbInbox();
	const exec = f.context.fs.exec_direct;
	f.context.fs.exec_direct = () => '{}';
	assert.ok(JSON.parse(await f.load()).error);
	assert.equal(f.context.usbUnread, 11);
	f.context.fs.exec_direct = exec;
	const pending = f.load();
	f.context.currentSource = 'another';
	await pending;
	assert.deepEqual(f.calls, [['usb-import', 'for=web_1-2_1']]);
	assert.equal(f.context.usbUnread, 11);
});

test('USB previews use their own notice and keep deletion disabled', () => {
	const f = fixture();
	f.context.L.env = { usbInbox: { note: 'USB' } };
	f.context.smsReadOnly = true;
	assert.match(f.context.readOnlyText(), /Android/);
	f.context.usbUnread = 0;
	assert.equal(f.context.readOnlyText(), 'USB');
	f.context.renderThread(false);
	assert.equal(f.context.th.selBtn.style.display, 'none');
	assert.equal(f.deleteSelected(), undefined);
	assert.deepEqual(f.calls, []);
});

test('direct MBIM and QMI inboxes can be marked locally but not deleted', () => {
	const f = fixture();
	f.context.L.env = { usbInbox: { direct: 'Direct' } };
	f.context.smsReadOnly = f.context.smsDirect = true;
	assert.equal(f.context.readOnlyText(), 'Direct');
	f.context.renderThread(false);
	assert.equal(f.context.th.selBtn.style.display, 'none');
	assert.equal(f.deleteSelected(), undefined);
	assert.deepEqual(f.calls, []);
});

test('a changed SMS source blocks a pending deletion', async () => {
	const f = fixture();
	const [check] = f.select();
	check.checked = true;
	check.attrs.change();
	const deletion = f.deleteSelected();
	f.context.currentSource = 'modem:SM';
	await deletion;
	assert.deepEqual(f.calls, []);
	f.context.renderThread(false);
	assert.equal(f.state.threadSel.size, 0);
	assert.equal(f.context.th.selBtn.style.display, 'none');
});

for (const view of [ 'feed', 'dialogs' ]) {
	test(`searching for B discards the selection of A in ${view}`, () => {
		const f = fixture();
		const { lp } = f.context;
		f.state.view = view;
		f.context.renderList();
		if (view === 'dialogs') { lp.selBtn.attrs.click(); }
		lp.items.children[0].attrs.click({ target: {} });
		assert.equal(lp.bDel.disabled, false);

		lp.search.value = '  BETA  ';
		lp.search.attrs.input();
		assert.equal(lp.items.children.length, 1);
		assert.equal(lp.items.children[0].attrs[view === 'feed' ? 'data-index' : 'data-key'],
			view === 'feed' ? '9' : 'Second');
		assert.equal(f.state.sel.size, 0);
		assert.equal(lp.selbar.style.display, 'none');
		assert.equal(lp.bDel.disabled, true);
		assert.equal(f.deleteFromList(), undefined);
		assert.deepEqual(f.calls, []);
	});
}

test('changing search also cancels individual message selection in the thread pane', () => {
	const f = fixture();
	const [check] = f.select();
	check.checked = true;
	check.attrs.change();
	assert.equal(f.context.th.selDel.disabled, false);

	const { lp } = f.context;
	lp.search.value = 'beta';
	lp.search.attrs.input();
	assert.equal(f.state.threadSel.size, 0);
	assert.equal(f.state.threadSelMode, false);
	assert.equal(f.deleteSelected(), undefined);
	assert.deepEqual(f.calls, []);
});

for (const view of ['feed', 'dlg']) {
	test('delete all requires confirmation and only submits incoming parts in ' + view, async () => {
		const f = fixture();
		f.state.view = view;
		f.context.renderList();
		const button = f.context.lp.bDelAll;
		assert.equal(button.style.display, '');
		let confirmations = 0;
		f.context.window.confirm = text => {
			assert.match(text, /3 messages/);
			return ++confirmations === 2;
		};
		await button.attrs.click();
		assert.deepEqual(f.calls, []);
		await button.attrs.click();
		assert.equal(confirmations, 2);
		assert.deepEqual(f.calls.filter(args => args[0] === 'delete-start'), [
			['delete-start', '9,8,7', 'ME', '-', 'fixture'],
			['delete-start', '1', 'ME', '-', 'fixture']
		]);
		assert.deepEqual(f.removed, ['1', '7-8', '9']);
		assert.equal(f.dialogue.out.length, 1);
	});
}

test('delete all is unavailable for stale, filtered, selected, busy or read-only inboxes', () => {
	for (const change of [{ msgs: [] }, { msgSource: null }, { filter: 'beta' }, { selMode: true },
		{ threadSelMode: true }, { loading: true }, { error: true }, { deleting: true },
		{ smsReadOnly: true }, { smsStoragePending: true }]) {
		const f = fixture();
		Object.assign('smsReadOnly' in change || 'smsStoragePending' in change ? f.context : f.state, change);
		f.context.renderList();
		assert.equal(f.context.lp.bDelAll.style.display, 'none');
		f.context.window.confirm = () => assert.fail('unexpected confirmation');
		f.context.lp.bDelAll.attrs.click();
		assert.deepEqual(f.calls, []);
	}
});

test('changing storage or replacing the inbox invalidates confirmation before dispatch', async () => {
	for (const change of [f => { f.context.currentSource = 'modem:SM'; },
		f => { f.state.msgs = f.state.msgs.slice(1); }]) {
		const f = fixture();
		f.context.window.confirm = () => true;
		const pending = f.context.lp.bDelAll.attrs.click();
		change(f);
		await pending;
		assert.deepEqual(f.calls, []);
	}
});

test('Stop in the list or conversation prevents the next batch without interrupting the worker', async () => {
	for (const thread of [false, true]) {
		const f = fixture();
		const c = f.context;
		const exec = c.fs.exec_direct;
		c.fs.exec_direct = (_, args) => {
			if (args[0] === 'delete-start') {
				const stop = (thread ? c.th : c.lp).prog.stop;
				stop.attrs.click();
				assert.equal(stop.disabled, true);
			}
			return exec(_, args);
		};
		if (thread) {
			f.dialogue.msgs = f.state.msgs;
			c.window.confirm = () => true;
			c.th.del.attrs.click();
			await new Promise(resolve => setImmediate(resolve));
		} else {
			f.state.sel = new Set(f.state.msgs.map(m => m.index));
			c.renderList();
			await f.deleteFromList();
		}
		assert.deepEqual(f.calls.map(row => row[0]), ['recv', 'delete-start', 'delete-status']);
		assert.equal(f.state.deleting, false);
	}
});

test('Stop during the inbox check prevents dispatch', async () => {
	const f = fixture();
	f.context.window.confirm = () => true;
	const exec = f.context.fs.exec_direct;
	f.context.fs.exec_direct = (_, args) => {
		f.context.lp.prog.stop.attrs.click();
		return exec(_, args);
	};
	await f.context.lp.bDelAll.attrs.click();
	assert.deepEqual(f.calls.map(row => row[0]), ['recv']);
	assert.equal(f.state.deleting, false);
});

test('a replaced or ambiguous slot, changed modem or failed read between batches stops deletion', async () => {
	for (const change of [
		f => { f.records[0].content = 'new arrival'; },
		f => { f.records.shift(); },
		f => { f.records.push(f.records[0]); },
		f => { f.context.currentSource = 'other:ME'; },
		f => { f.context.fs.exec_direct = () => Promise.reject(new Error('offline')); }
	]) {
		const f = fixture();
		f.context.window.confirm = () => true;
		let yielded = false;
		f.context.window.setTimeout = (cb, ms) => {
			if (ms === 500) { yielded = true; change(f); }
			cb();
		};
		await f.context.lp.bDelAll.attrs.click();
		assert.ok(yielded);
		assert.deepEqual(f.calls.filter(row => row[0] === 'delete-start').map(row => row[1]), ['9,8,7']);
		assert.equal(f.state.deleting, false);
	}
});

test('additional inbox slots never enter the original deletion set', async () => {
	const f = fixture();
	f.context.window.confirm = () => true;
	f.records.push({ index: 10, content: 'new arrival' });
	await f.context.lp.bDelAll.attrs.click();
	assert.deepEqual(f.calls.filter(row => row[0] === 'delete-start').map(row => row[1]), ['9,8,7', '1']);
});

test('120 messages use short batches and recheck after contention without repeating a delete', async () => {
	const f = fixture();
	f.records.splice(0, f.records.length, ...Array.from({ length: 120 }, (_, index) =>
		({ index, sender: 'Fixture', timestamp: '09:00', content: 'item' + index })));
	f.state.slots = f.context.sms_slots(f.records);
	f.state.msgs = f.records.map(m => ({ index: String(m.index) }));
	let pauses = 0, waits = 0;
	f.context.window.setTimeout = (cb, ms) => {
		if (ms === 500) { pauses++; }
		if (ms === 1000) { waits++; }
		cb();
	};
	const exec = f.context.fs.exec_direct;
	f.context.fs.exec_direct = (_, args) =>
		args[0] === 'recv' && waits === 0 ? '{"error":"busy"}' : exec(_, args);
	f.context.window.confirm = () => true;
	await f.context.lp.bDelAll.attrs.click();
	const batches = f.calls.filter(row => row[0] === 'delete-start').map(row => row[1].split(',').map(Number));
	assert.equal(batches.length, 40);
	assert.ok(batches.every(batch => batch.length === 3));
	assert.deepEqual(batches.flat(), f.records.map(m => m.index).reverse());
	assert.equal(waits, 1);
	assert.equal(pauses, 39);
	assert.equal(f.removed.length, 120);
});

test('a different worker or a partially failed batch never advances the queue', async () => {
	for (const job of [{ pid: 2, ok: [9, 8, 7] }, { pid: 1, ok: [9], fail: [{ why: 'busy' }] }]) {
		const f = fixture();
		f.context.window.confirm = () => true;
		const exec = f.context.fs.exec_direct;
		f.context.fs.exec_direct = (_, args) => {
			const res = exec(_, args);
			if (args[0] === 'delete-start') { return '{"state":"running","pid":1}'; }
			if (args[0] === 'delete-status') { return JSON.stringify({ state: 'done', ...job }); }
			return res;
		};
		await f.context.lp.bDelAll.attrs.click();
		assert.equal(f.calls.filter(row => row[0] === 'delete-start').length, 1);
		assert.deepEqual(f.removed, job.pid === 1 ? ['9'] : []);
		assert.equal(f.state.deleting, false);
	}
});

test('persistent dialer contention stops without issuing another read or a delete', async () => {
	const f = fixture();
	let reads = 0, refreshes = 0;
	f.context.self._doRefresh = () => { refreshes++; };
	f.context.window.confirm = () => true;
	f.context.fs.exec_direct = (_, args) => {
		assert.equal(args[0], 'recv');
		reads++;
		return '{"error":"busy"}';
	};
	await f.context.lp.bDelAll.attrs.click();
	assert.equal(reads, 4);
	assert.equal(refreshes, 0);
	assert.equal(f.state.deleting, false);
	assert.deepEqual(f.removed, []);
});

test('260 SMS: HiLink lock before dispatch retries only unconfirmed slots on a fresh read', async () => {
	const f = fixture();
	f.records.splice(0, f.records.length, ...Array.from({ length: 260 }, (_, index) =>
		({ index, sender: 'Fixture', timestamp: '09:00', content: 'item' + index })));
	f.state.slots = f.context.sms_slots(f.records);
	f.state.msgs = f.records.map(m => ({ index: String(m.index) }));
	f.context.window.confirm = () => true;
	const exec = f.context.fs.exec_direct;
	const submitted = [];
	let batch, checks = 0, lock = true;
	f.context.fs.exec_direct = (_, args) => {
		const reply = exec(_, args);
		if (args[0] === 'recv') checks++;
		if (args[0] === 'delete-start') batch = args[1].split(',').map(Number);
		if (args[0] === 'delete-status') {
			if (lock && submitted.length === 24) {
				lock = false;
				submitted.push(batch[0]);
				return JSON.stringify({state: 'done', ok: [batch[0]], fail: [
					{index: batch[1], why: 'busy', arg: 'hilink-lock'}]});
			}
			submitted.push(...batch);
		}
		return reply;
	};
	await f.context.lp.bDelAll.attrs.click();
	assert.equal(lock, false);
	assert.equal(checks, 88);
	assert.deepEqual(submitted, f.records.map(m => m.index).reverse());
	assert.equal(f.removed.length, 260);
});

test('local lock retries stop on a changed slot, Stop, or continued contention', async () => {
	for (const scenario of ['changed', 'stop', 'persistent', 'unknown']) {
		const f = fixture();
		f.context.window.confirm = () => true;
		const exec = f.context.fs.exec_direct;
		let attempts = 0;
		f.context.fs.exec_direct = (_, args) => {
			const reply = exec(_, args);
			if (args[0] === 'delete-start') attempts++;
			if (args[0] === 'delete-status') {
				if (scenario === 'changed') f.records.forEach(r => { r.content = 'new incoming'; });
				if (scenario === 'stop') f.state.stopDelete = true;
				return JSON.stringify({state: 'done', ok: [], fail: [{index: 9, why: 'busy',
					arg: scenario === 'unknown' ? 'unknown' : 'hilink-lock'}]});
			}
			return reply;
		};
		await f.context.lp.bDelAll.attrs.click();
		assert.equal(attempts, scenario === 'persistent' ? 4 : 1, scenario);
		assert.deepEqual(f.removed, []);
	}
});
