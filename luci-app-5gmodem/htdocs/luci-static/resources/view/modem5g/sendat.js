'use strict';
'require dom';
'require form';
'require fs';
'require ui';
'require uci';
'require view';
'require view.modem5g.modemtabs as modemtabs';
'require sms-tool-5gm.editors as editors';
'require view.modem5g.mutil as mutil';
'require view.modem5g.fresh as fresh';
'require view.modem5g.atexplain as atexplain';
'require view.modem5g.workbench as workbench';

/*
	Copyright 2022-2026 Rafał Wabik - IceG - From eko.one.pl forum
	
	Licensed to the GNU General Public License v3.0.
*/

var FAVORITES = '/etc/5gmodem/modem/at-favorites.json';

function validFavorite(row) {
	return row && row.type === 'cmd' && typeof row.name === 'string' &&
		typeof row.code === 'string' && /^AT/i.test(row.code) && !/[\r\n]/.test(row.code);
}

function atFilePath(name) {
	return (name === '__user__') ? '/etc/5gmodem/modem/atcmmds.user'
	                             : '/etc/5gmodem/modem/atcmmds/' + name;
}

// Page layout: header card like the Network page, a terminal with the session's commands on the
// left, templates on the right. See docs/subsystems/diagnostics.md, "AT console".
var AT_TIMEOUT = 8;
var CSS_ID = 'tg-page-at-css';
function loadPageCss() {
	if (document.getElementById(CSS_ID)) { return; }
	document.head.appendChild(E('link', { 'id': CSS_ID, 'rel': 'stylesheet', 'type': 'text/css',
		'href': L.resource('view/modem5g/page-at.css') }));
}

var ICONS = {
	star: '<path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" d="m12 2 3 6.5 7 .9-5.2 5 1.3 7-6.1-3.5-6.1 3.5 1.3-7L2 9.4l7-.9Z"/>',
	term: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3M13 15h4"/></g>',
	send: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4Z"/></g>',
	trash: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v5M14 11v5"/></g>',
	pen: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L19 9l-4-4L4 16Z"/><path d="m13.5 6.5 4 4"/></g>',
	warn: '<g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5 2.5 20h19Z"/><path d="M12 10v4.5M12 17.2v.3"/></g>'
};
function svg(name, size) {
	return '<svg viewBox="0 0 24 24" width="' + size + '" height="' + size + '" aria-hidden="true">' + ICONS[name] + '</svg>';
}
function icon(name, size, cls) {
	var s = E('span', { 'class': cls || 'tg-at-i' });
	s.innerHTML = svg(name, size);
	return s;
}
function pill(kind, text, cls) {
	return E('span', { 'class': 'tg-at-pill ' + kind + (cls ? ' ' + cls : '') }, [ E('i'), E('span', {}, text) ]);
}
function iconButton(name, label, cls, attrs) {
	var b = E('button', Object.assign({ 'type': 'button', 'class': 'cbi-button ' + (cls || '') }, attrs || {}));
	b.innerHTML = svg(name, 15);
	if (label) { b.appendChild(E('span', {}, label)); }
	return b;
}

function hms() {
	var d = new Date(), p = function(n) { return (n < 10 ? '0' : '') + n; };
	return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}

function atPort() {
	if (window._sendatUnavailable) { return ''; }
	if (L.env && L.env.atConsole) { return window._sendatLmPort || ''; }
	if (window._sendatLmPort === 'ccci' || (window._sendatLmPort || '').indexOf('usb-api:') === 0) { return window._sendatLmPort; }
	var port = uci.get('5gmodem', 'sms', 'atport');
	if (!port) {
		var ap = String(uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '').replace(/[^A-Za-z0-9]/g, '_');
		if (ap) { port = uci.get('5gmodem', 'm_' + ap, 'at_port') || ''; }
	}
	return port || window._sendatLmPort || '';
}

return view.extend({
	viewName: 'sendat',

	restoreSettingsFromLocalStorage: function() {
		try {
			return localStorage.getItem('luci-app-' + this.viewName
				+ '-selectedFile:' + (window._sendatLmVp || ''));
		} catch(e) {
			return null;
		}
	},

	saveSettingsToLocalStorage: function(fileName) {
		try {
			localStorage.setItem('luci-app-' + this.viewName
				+ '-selectedFile:' + (window._sendatLmVp || ''), fileName);
		} catch(e) {}
	},

	/* ---------- terminal ---------- */

	termEmpty: function() {
		var t = this._t;
		t.term.innerHTML = '';
		t.term.appendChild(E('div', { 'class': 'tg-at-empty' }, _('Pick a template or type a command below.')));
	},

	addEntry: function(cmd) {
		var t = this._t;
		var empty = t.term.querySelector('.tg-at-empty');
		if (empty) { empty.remove(); }
		var out = E('div', { 'class': 'tg-at-out' }, [ E('span', { 'class': 'tg-at-spin' }) ]);
		var el = E('div', { 'class': 'tg-at-entry' }, [
			E('div', { 'class': 'tg-at-cmdline' }, [
				E('span', { 'class': 't' }, hms()), ' ',
				E('span', { 'class': 'p' }, '›'), ' ',
				E('span', { 'class': 'c' }, cmd)
			]),
			out
		]);
		t.term.appendChild(el);
		t.term.scrollTop = t.term.scrollHeight;
		return { el: el, out: out, cmd: cmd };
	},

	fillEntry: function(entry, stdout, stderr) {
		var out = entry.out;
		out.innerHTML = '';
		var lines = [];
		String(stdout || '').split('\n').forEach(function(l) { if (l !== '') { lines.push([ l, false ]); } });
		String(stderr || '').split('\n').forEach(function(l) { if (l !== '') { lines.push([ l, true ]); } });
		if (!lines.length) { lines.push([ _('No response from modem'), true ]); }
		lines.forEach(function(it) {
			var l = it[0], cls = '';
			if (it[1] || /^(\+CM[ES] )?ERROR\b/.test(l.trim())) { cls = 'e'; }
			else if (/^OK$/.test(l.trim())) { cls = 'ok'; }
			out.appendChild(E('div', cls ? { 'class': cls } : {}, l));
		});
		this.explainEntry(entry, stdout);
		if (this._t) { this._t.term.scrollTop = this._t.term.scrollHeight; }
	},

	// Our own reading of a known command and its reply, under the raw answer (atexplain.js).
	explainEntry: function(entry, stdout) {
		var ex = null;
		try { ex = atexplain.explain(entry.cmd, stdout); } catch (e) {}
		if (!ex) { return; }
		var many = ex.length > 1;
		var box = E('div', { 'class': 'tg-at-expl' }, [ E('div', { 'class': 'tg-at-expl-h' }, _('Explanation')) ]);
		ex.forEach(function(it) {
			box.appendChild(E('div', { 'class': 'tg-at-expl-m' }, [
				many ? E('code', {}, [ it.cmd ]) : '', many ? ' ' : '', it.meaning ]));
			if (it.lines.length) {
				box.appendChild(E('ul', { 'class': 'tg-at-expl-l' }, it.lines.map(function(l) { return E('li', {}, [ l ]); })));
			}
		});
		entry.el.appendChild(box);
	},

	setBusy: function(on) {
		this._busy = !!on;
		if (this._t) { this._t.send.disabled = !!on; }
	},

	handleCommand: function(exec, args, cmd) {
		var self = this;
		var entry = this.addEntry(cmd);
		this.setBusy(true);
		return fs.exec(exec, args).then(function(res) {
			var so = (res && res.stdout || '').replace(/^(?=\n)$|^\s*|\s*$|\n\n+/gm, '');
			var se = (res && res.stderr || '').replace(/^(?=\n)$|^\s*|\s*$|\n\n+/gm, '');
			if (se === 'port busy') { se = _('The modem AT port is busy, try again'); }
			self.fillEntry(entry, so, se);
		}).catch(function(err) {
			self.fillEntry(entry, '', String(err));
		}).finally(function() {
			self.setBusy(false);
		});
	},

	handleGo: function(ev, confirmed) {
		if (this._busy) { return false; }
		var input = document.getElementById('cmdvalue');
		var atcmd = String((input && input.value) || '').trim();
		var port = atPort();

		if (atcmd.length < 2) {
			ui.addNotification(null, E('p', _('Please specify the command to send')), 'info');
			return false;
		}
		if (!port) {
			ui.addNotification(null, E('p', _('Please set the port for communication with the modem')), 'info');
			return false;
		}
		if (confirmed && (confirmed.command !== atcmd || confirmed.port !== port)) { return false; }
		if (!confirmed && workbench.isDangerousAt(atcmd)) {
			var self = this;
			var m = ui.showModal(_('Dangerous AT command'), [
				E('div', { 'class': 'tg-at-warnrow' }, [ icon('warn', 18),
					E('p', {}, _('This command can change the modem composition or disable its ports for good. On some modules it removes all USB ports, and only reflashing over EDL brings them back.')) ]),
				E('pre', { 'class': 'tg-at-danger-cmd' }, atcmd),
				E('div', { 'class': 'right' }, [
					E('button', { 'class': 'cbi-button', 'click': ui.hideModal }, [ _('Cancel') ]),
					' ',
					E('button', { 'class': 'cbi-button cbi-button-negative', 'click': function() {
						ui.hideModal();
						self.handleGo(ev, { command: atcmd, port: port });
					} }, [ _('Send anyway') ])
				])
			]);
			if (m && m.classList) { m.classList.add('tg-at-modal'); }
			return false;
		}

		var h = this._hist;
		if (h[h.length - 1] !== atcmd) { h.push(atcmd); if (h.length > 50) { h.shift(); } }
		this._histPos = null;
		return this.handleCommand('/usr/share/5gmodem/atcmd.sh', [ port, atcmd, String(AT_TIMEOUT) ], atcmd);
	},

	handleClear: function(ev) {
		if (this._t) { this.termEmpty(); }
		var ov = document.getElementById('cmdvalue');
		if (ov) { ov.value = ''; ov.focus(); }
	},

	handleCopy: function(code) {
		var ov = document.getElementById('cmdvalue');
		if (!ov || !code) { return; }
		ov.value = code;
		ov.focus();
	},

	recall: function(dir) {
		var h = this._hist, ov = document.getElementById('cmdvalue');
		if (!h.length || !ov) { return; }
		var pos = (this._histPos == null) ? h.length : this._histPos;
		pos += dir;
		if (pos < 0) { pos = 0; }
		if (pos >= h.length) { this._histPos = null; ov.value = ''; return; }
		this._histPos = pos;
		ov.value = h[pos];
	},

	favoriteKey: function() {
		return '5gmodem:at:favorites:' + JSON.stringify([window._sendatLmVp || '', window._sendatLmModel || '']);
	},

	legacyFavorites: function() {
		try {
			var rows = JSON.parse(localStorage.getItem(this.favoriteKey()) || '[]');
			return rows.filter(validFavorite);
		} catch (e) { return []; }
	},

	readFavorites: function() {
		return fs.read_direct(FAVORITES).then(function(text) {
			var groups = JSON.parse(text);
			if (!groups || typeof groups !== 'object' || Array.isArray(groups) ||
			    !Object.keys(groups).every(function(key) {
				    return key.indexOf('5gmodem:at:favorites:') === 0 &&
					    Array.isArray(groups[key]) && groups[key].every(validFavorite);
			    })) { throw new Error('Invalid AT favorites'); }
			return groups;
		});
	},

	saveFavorites: async function(key, change) {
		if (this._savingFavorite || key !== this.favoriteKey()) { return false; }
		this._savingFavorite = true;
		try {
			// Refresh first so another browser's edits to other models survive.
			var groups = await this.readFavorites();
			var rows = change(groups[key] || []);
			if (rows.length) { groups[key] = rows; } else { delete groups[key]; }
			var text = JSON.stringify(groups);
			if (new Blob([text]).size > 32768) { throw new Error('Favorites full'); }
			await fs.write(FAVORITES, text, 384);
			var saved = await this.readFavorites();
			if (JSON.stringify(saved[key] || []) !== JSON.stringify(rows)) { throw new Error('Write failed'); }
			ui.hideModal();
			if (key === this.favoriteKey()) {
				this._t.file.value = '__favorites__';
				this.saveSettingsToLocalStorage('__favorites__');
				this.fillList(rows);
			}
			return true;
		} catch (e) {
			ui.addNotification(null, E('p', {}, _('Could not save favorites.')), 'error');
			return false;
		} finally { this._savingFavorite = false; }
	},

	importFavorites: function(button) {
		var self = this, key = this.favoriteKey(), old = this.legacyFavorites();
		ui.showModal(_('Import from this browser'), [
			E('p', {}, _('Favorites are shared on this device. Do not save passwords or PINs.')),
			E('pre', { 'class': 'tg-at-danger-cmd' }, [old.map(function(row) { return row.code; }).join('\n')]),
			E('div', { 'class': 'right' }, [
				E('button', { 'type': 'button', 'class': 'cbi-button', 'click': ui.hideModal }, [_('Cancel')]),
				' ', E('button', { 'type': 'button', 'class': 'cbi-button cbi-button-action',
					'click': async function() {
						if (await self.saveFavorites(key, function(rows) {
							old.forEach(function(row) {
								if (!rows.some(function(item) { return item.code === row.code; })) { rows.push(row); }
							});
							return rows;
						})) {
							try { localStorage.removeItem(key); } catch (e) {}
							button.remove();
						}
					} }, [_('Save')])
			])
		]);
	},

	editFavorite: async function() {
		var self = this, key = this.favoriteKey(), code = this._t.input.value.trim();
		if (!code) {
			this._t.file.value = '__favorites__';
			return this.handleFileChange('__favorites__');
		}
		if (!/^AT/i.test(code) || /[\r\n]/.test(code)) {
			ui.addNotification(null, E('p', {}, _('Please specify the command to send')), 'info');
			return;
		}
		var groups;
		try { groups = await this.readFavorites(); }
		catch (e) {
			ui.addNotification(null, E('p', {}, _('Could not load favorites.')), 'error');
			return;
		}
		if (key !== this.favoriteKey()) { return; }
		var current = (groups[key] || []).find(function(row) { return row.code === code; });
		var name = E('input', { 'class': 'cbi-input-text', 'type': 'text', 'maxlength': '80',
			'placeholder': _('Name'), 'aria-label': _('Name'), 'value': current ? current.name : '' });
		function update(remove) {
			return self.saveFavorites(key, function(rows) {
				rows = rows.filter(function(row) { return row.code !== code; });
				if (!remove) { rows.unshift({ type: 'cmd', name: name.value.trim() || code, code: code }); }
				return rows;
			});
		}
		ui.showModal(_('Favorites'), [
			E('pre', { 'class': 'tg-at-danger-cmd' }, [code]),
			name,
			E('p', {}, _('Favorites are shared on this device. Do not save passwords or PINs.')),
			E('div', { 'class': 'right' }, [
				current ? E('button', { 'type': 'button', 'class': 'cbi-button cbi-button-negative',
					'click': function() { return update(true); } }, [_('Remove')]) : '',
				' ', E('button', { 'type': 'button', 'class': 'cbi-button', 'click': ui.hideModal }, [_('Cancel')]),
				' ', E('button', { 'type': 'button', 'class': 'cbi-button cbi-button-action',
					'click': function() { return update(false); } }, [_('Save')])
			])
		]);
		name.focus();
	},

	handleFileChange: function(fileName, initial) {
		var self = this, t = this._t;
		if (!fileName) { return; }
		if (!initial) { this.saveSettingsToLocalStorage(fileName); }
		if (fileName === '__favorites__') {
			var key = this.favoriteKey();
			return this.readFavorites().then(function(groups) {
				if (self._t === t && t.file.value === fileName && key === self.favoriteKey()) {
					self.fillList(groups[key] || []);
				}
			}).catch(function() {
				if (self._t !== t || t.file.value !== fileName) { return; }
				self.fillList([]);
				ui.addNotification(null, E('p', {}, _('Could not load favorites.')), 'error');
			});
		}
		return fs.read_direct(atFilePath(fileName)).then(function(content) {
			if (self._t === t && t.file.value === fileName) { self.fillList(workbench.parseTemplates(content, _)); }
		}).catch(function(err) {
			if (self._t !== t || t.file.value !== fileName) { return; }
			self.fillList([]);
			ui.addNotification(null, E('p', [ _('Error loading AT commands file:') + ' ' + fileName ]), 'error');
		});
	},

	fillList: function(items) {
		var self = this, host = this._t && this._t.list;
		if (!host) { return; }
		var search = host.previousElementSibling;
		if (search && search.classList.contains('tg-template-search')) {
			search.firstElementChild.value = '';
			search.lastElementChild.hidden = true;
		}
		host.innerHTML = '';
		if (!items.some(function(it) { return it.type === 'cmd'; })) {
			host.appendChild(E('div', { 'class': 'tg-at-none' }, _('No AT commands available')));
			return;
		}
		var rows = host, openGroup = null;
		function setGroup(group, expanded) {
			group.classList.toggle('open', expanded);
			group.firstElementChild.setAttribute('aria-expanded', String(expanded));
			group.lastElementChild.classList.toggle('open', expanded);
			group.lastElementChild.inert = !expanded;
		}
		items.forEach(function(it) {
			if (it.type === 'section') {
				var summary = E('button', { 'type': 'button', 'class': 'tg-at-grp', 'click': function() {
					var expanded = openGroup !== group;
					if (openGroup) { setGroup(openGroup, false); }
					setGroup(group, expanded);
					openGroup = expanded ? group : null;
				} }, [ it.name ]);
				rows = E('div', { 'class': 'tg-collapse-inner' });
				var group = E('div', { 'class': 'tg-at-group' }, [ summary,
					E('div', { 'class': 'tg-collapse' }, [ rows ]) ]);
				setGroup(group, !openGroup);
				if (!openGroup) { openGroup = group; }
				host.appendChild(group);
				return;
			}
			var same = (it.name === it.code);
			rows.appendChild(E('div', {
				'class': 'tg-at-row' + (same ? ' same' : ''), 'role': 'button', 'tabindex': '0', 'title': it.code,
				'click': function() { self.handleCopy(it.code); },
				'keydown': function(ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); self.handleCopy(it.code); } }
			}, same ? [ E('code', {}, [ it.code ]) ] : [ E('span', {}, [ it.name ]), E('code', {}, [ it.code ]) ]));
		});
	},

	handleModemChange: function(ev) {
		let sections = uci.sections('defmodems', 'defmodems');
		if (!sections || sections.length === 0) return;

		let serialModems = sections.filter(function(s) {
			return s.modemdata === 'serial';
		});

		if (serialModems.length === 0) return;

		let currentPort = uci.get('5gmodem', 'sms', 'atport');
		let currentIndex = serialModems.findIndex(function(s) {
			return s.comm_port === currentPort;
		});

		if (currentIndex === -1) currentIndex = 0;

		let direction = ev.currentTarget.classList.contains('next') ? 1 : -1;
		let newIndex = (currentIndex + direction + serialModems.length) % serialModems.length;
		let newModem = serialModems[newIndex];

		if (newModem && newModem.comm_port) {
			uci.set('5gmodem', 'sms', 'atport', newModem.comm_port);
			L.resolveDefault(fs.exec('/usr/share/5gmodem/modemswitch.sh', [ 'smsopt', 'atport=' + newModem.comm_port ]), null).then(function() {
				let modemText = document.querySelector('.modem-display-text');
				if (modemText) {
					dom.content(modemText, modemtabs.serialLabel(newModem));
				}
			});
		}
	},

	load: function() {
		var self = this, args = arguments;
		return fresh.check(40302, [ editors, modemtabs, mutil, atexplain ]).then(function() { return self._load5g.apply(self, args); });
	},

	_load5g: function() {
		window._sendatUnavailable = false;
		window._sendatLmPort = '';
		window._sendatLmModel = window._sendatLmVp = '';
		this._consoleModem = null;
		var self = this;
		// one round to the router: the modem list is asked together with the files, not after them
		var lmP = L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/listmodems.sh', []), '[]');
		return Promise.all([
			L.resolveDefault(fs.read_direct('/etc/5gmodem/modem/atcmmds.user'), null),
			L.resolveDefault(fs.list('/etc/5gmodem/modem/atcmmds'), []),
			uci.load('5gmodem'),
			L.resolveDefault(uci.load('defmodems'))
		]).then(function(res) {
			return lmP.then(function(out) {
				try {
					var act = String(uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || '');
					(JSON.parse(out) || []).forEach(function(m) {
						if (m.path === act && m.tty && m.tty.length) {
							window._sendatLmPort = m.tty[0];
						}
						if (m.path === act) {
							self._consoleModem = m;
							if (m.backend === 'fg360') { window._sendatLmPort = m.path; }
							window._sendatLmVp = String(m.vidpid || '').toLowerCase();
							window._sendatLmModel = String(m.model || '');
						}
					});
					var section = 'm_' + act.replace(/[^A-Za-z0-9]/g, '_');
					var paired = uci.get('5gmodem', section, 'usb_paired') === '1';
					var soc = /\.remoteproc$/.test(act) && uci.get('5gmodem', section, 'mm_at') !== '1';
					if (L.env.atConsole) {
						window._sendatUnavailable = !!self._consoleModem && self._consoleModem.at_console === 'api-unavailable';
					} else if (paired || soc) {
						window._sendatUnavailable = true;
						return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', [ 'cached', '5', 'for=' + act ]), '{}').then(function(raw) {
							var row = JSON.parse(raw);
							if (row.path !== act || row.error) { return res; }
							if (paired && row.usb_at === true) {
								window._sendatLmPort = 'usb-api:' + act;
								window._sendatUnavailable = false;
							} else if (soc && !paired && String(row.mm_running) === '0') {
								window._sendatUnavailable = false;
							}
							return res;
						}).catch(function() { return res; });
					}
				} catch (e) {}
				return res;
			});
		});
	},

	renderHead: function() {
		var port = atPort();
		var info = L.env && L.env.atConsole && L.env.atConsole(this._consoleModem, port);
		if (port.indexOf('usb-api:') === 0) {
			info = { label: '5gmodem API', note: _('Commands go through atcmd.sh: the port and the command form are checked on the router. The reply is awaited up to %d seconds.').format(AT_TIMEOUT) };
		}
		var model = String(window._sendatLmModel || '');
		var ico = E('div', { 'class': 'tginfo-signal tg-at-ico' + (port ? '' : ' bad') });
		ico.innerHTML = svg('term', 36);
		ico.appendChild(E('medium', {}, 'AT'));
		var kind = port ? 'ok' : 'bad';
		var text = port ? _('AT port') : (info ? info.status : _('Modem AT port not found'));
		return E('div', { 'class': 'cbi-section tg-pg-head tg-at-head' }, [
			E('h3', { 'class': 'tg-pg-title tg-at-title' }, [
				E('span', {}, 'AT'),
				port ? E('span', { 'class': 'tg-proto-badge' }, info ? info.label : port) : '',
				pill(kind, text, 'tg-at-pillm')
			]),
			E('div', { 'class': 'tginfo-general' }, [
				ico,
				E('div', { 'class': 'tginfo-status' }, [
					model ? E('div', { 'class': 'tginfo-reg' }, _('Modem') + ' ' + model) : '',
					E('div', { 'class': 'tginfo-op tg-at-main' }, _('AT command console')),
					E('div', { 'class': 'tginfo-loc' }, info ? info.note : _('Commands go through atcmd.sh: the port and the command form are checked on the router. The reply is awaited up to %d seconds.').format(AT_TIMEOUT))
				]),
				E('div', { 'class': 'tginfo-right' }, [ pill(kind, text) ])
			])
		]);
	},

	renderModemPager: function() {
		let sections = uci.sections('defmodems', 'defmodems') || [];
		let serialModems = sections.filter(function(s) { return s.modemdata === 'serial'; });
		if (!serialModems.length) { return ''; }
		let currentPort = uci.get('5gmodem', 'sms', 'atport');
		let currentModem = serialModems.find(function(s) { return s.comm_port === currentPort; }) || serialModems[0];
		let label = modemtabs.serialLabel(currentModem);
		let buttonsDisabled = (serialModems.length > 1) ? null : true;
		return E('div', { 'class': 'tg-at-pager' }, [
			E('span', { 'class': 'tg-at-lbl' }, _('Select modem')),
			E('div', { 'class': 'pager center tg-row' }, [
				E('button', { 'class': 'btn cbi-button-neutral tg-col-narrow prev', 'aria-label': _('Previous modem'),
					'click': ui.createHandlerFn(this, 'handleModemChange'), 'disabled': buttonsDisabled }, [ ' ◄ ' ]),
				E('div', { 'class': 'text modem-display-text tg-col-center' }, [ label ]),
				E('button', { 'class': 'btn cbi-button-neutral tg-col-narrow next', 'aria-label': _('Next modem'),
					'click': ui.createHandlerFn(this, 'handleModemChange'), 'disabled': buttonsDisabled }, [ ' ► ' ])
			])
		]);
	},

	render: function (loadResults) {
		modemtabs.attach();
		loadPageCss();
		if (window._sendatUnavailable) {
			return E('p', { 'class': 'tg-at-unavailable' }, _('AT unavailable'));
		}
		if (L.env && L.env.atConsole && !atPort()) {
			return E('div', { 'class': 'tg-at' }, [
				this.renderHead(),
				E('button', { 'type': 'button', 'class': 'btn cbi-button',
					'click': function() { window.location.reload(); } }, L.env.atConsole(this._consoleModem, '').retry)
			]);
		}
		var self = this;
		this._hist = [];
		this._histPos = null;

		/* ---------- terminal ---------- */
		var t = this._t = {};
		t.term = E('div', { 'class': 'tg-at-term', 'aria-live': 'polite' });
		t.input = E('input', {
			'class': 'cbi-input-text',
			'type': 'text',
			'id': 'cmdvalue',
			'autocomplete': 'off',
			'autocapitalize': 'characters',
			'spellcheck': 'false',
			'placeholder': _('Command to send'),
			'aria-label': _('Command to send'),
			'data-tooltip': _('Press [Enter] to send the command, press [Ctrl+Delete] to clear the field'),
			'keydown': function(ev) {
				if (ev.keyCode === 13) {
					ev.preventDefault();
					self.handleGo(ev);
				}
				else if (ev.keyCode === 46 && (ev.ctrlKey || ev.shiftKey)) {
					ev.preventDefault();
					t.input.value = '';
					t.input.focus();
				}
				else if (ev.key === 'ArrowUp' || ev.key === 'ArrowDown') {
					ev.preventDefault();
					self.recall(ev.key === 'ArrowUp' ? -1 : 1);
				}
			}
		});
		t.send = iconButton('send', _('Send command'), 'cbi-button-action important', {
			'id': 'execute', 'click': function(ev) { self.handleGo(ev); } });
		var clr = iconButton('trash', '', 'tg-at-ico-btn', {
			'id': 'clr', 'title': _('Clear form'), 'aria-label': _('Clear form'),
			'click': function(ev) { self.handleClear(ev); } });
		var console_ = E('div', { 'class': 'cbi-section tg-at-console' }, [
			E('div', { 'class': 'tg-at-bar' }, [
				E('span', {}, _('Reply')),
				E('span', { 'class': 'tg-at-hint' }, _('History is kept until the page is closed · ↑ recalls the previous command'))
			]),
			t.term,
			E('div', { 'class': 'tg-at-in' }, [ t.input, t.send, clr ])
		]);
		this.termEmpty();

		/* ---------- templates ---------- */
		let atFiles = loadResults[1] || [];
		let userFiles = atFiles.filter(function(file) {
			return file.type === 'file' && file.name && file.name.match(/\.user$/);
		});
		userFiles.sort(function(a, b) {
			var ga = (a.name === 'generic.user') ? 0 : 1;
			var gb = (b.name === 'generic.user') ? 0 : 1;
			return (ga - gb) || a.name.localeCompare(b.name);
		});
		if (loadResults[0]) { userFiles.push({ type: 'file', name: '__user__' }); }

		userFiles.push({ type: 'file', name: '__favorites__' });
		var fam = workbench.atFamilyFor(window._sendatLmVp, window._sendatLmModel);
		var famFile = fam ? fam + '.user' : null;
		var start = null;
		if (userFiles.length) {
			var saved = this.restoreSettingsFromLocalStorage();
			start = userFiles[0].name;
			[ saved, famFile, 'generic.user' ].some(function(want) {
				if (!want) { return false; }
				if (userFiles.some(function(f) { return f.name === want; })) { start = want; return true; }
				return false;
			});
		}

		t.list = E('div', { 'class': 'tg-at-list' });
		var fileSel = '';
		if (userFiles.length) {
			fileSel = E('select', {
				'class': 'cbi-input-select tg-at-file',
				'aria-label': _('Defined AT command files'),
				'title': _('Select file with AT commands to load'),
				'change': function(ev) { self.handleFileChange(ev.target.value); }
			}, userFiles.map(function(f) {
				var label = (f.name === '__user__') ? _('My commands') : f.name.replace(/\.user$/, '').toUpperCase();
				if (f.name === '__favorites__') { label = _('Favorites'); }
				if (f.name === famFile) { label = _('%s (by modem)').format(label); }
				return E('option', { 'value': f.name, 'selected': (f.name === start) ? true : null }, label);
			}));
		}
		t.file = fileSel;
		var tplSec = E('div', { 'class': 'cbi-section tg-at-tplsec' }, [
			E('h3', {}, _('AT commands')),
			this.renderModemPager(),
			fileSel,
			modemtabs.templateSearch && modemtabs.templateSearch(t.list),
			t.list,
			E('div', { 'class': 'tg-at-actions' }, [
				iconButton('star', _('Favorites'), '', { 'click': function() { self.editFavorite(); } }),
				this.legacyFavorites().length ? E('button', { 'class': 'cbi-button', 'type': 'button',
					'click': function(ev) { self.importFavorites(ev.currentTarget); } }, [_('Import from this browser')]) : '',
				iconButton('pen', _('AT templates'), '', { 'click': function() {
					new editors.atCommandsManagerDialog(_('AT templates')).show();
				} })
			])
		]);
		if (start) {
			t.list.appendChild(E('div', { 'class': 'tg-at-none' }, E('span', { 'class': 'tg-at-spin' })));
			this.handleFileChange(start, true);
		} else {
			this.fillList([]);
		}

		return E('div', { 'class': 'tg-at' }, [
			this.renderHead(),
			E('div', { 'class': 'tg-at-grid' }, [ console_, E('div', { 'class': 'tg-at-side' }, [ tplSec ]) ])
		]);
	}
});
