'use strict';
'require baseclass';
'require fs';

function local(args) {
	return fs.exec_direct('/usr/share/5gmodem/usb-control.sh', args).then(function(text) {
		return JSON.parse(text);
	});
}
function button(title, action) {
	return E('button', { type: 'button', 'class': 'cbi-button cbi-button-action', click: action }, title);
}
function block() {
	return E('div', { style: 'display:grid;gap:10px;justify-items:start;min-width:0;overflow-wrap:anywhere' });
}
function status() { return E('small', { role: 'status', 'aria-live': 'polite' }); }
function accessNotice() {
	return E('small', {}, _('Anyone who can open Web can read SMS and control the modem. You can set a Web password in Settings.'));
}

function server(call, openWeb) {
	call = call || function(action, id) { return local(id ? [action, id] : [action]); };
	var box = block(), timer;
	function draw(state) {
		clearTimeout(timer);
		box.replaceChildren();
		if (typeof state.enabled !== 'boolean' || state.available === false) { return; }
		var toggle = E('input', { type: 'checkbox' });
		toggle.checked = state.enabled;
		var message = status();
		function act(action, id) {
			box.querySelectorAll('input,button').forEach(function(n) { n.disabled = true; });
			message.textContent = _('Please wait…');
			return call(action, id).then(function(reply) {
				if (reply.error === 'openssl') { throw new Error('openssl'); }
				if (reply.error) { throw new Error(); }
				if (reply.code) {
					draw(state);
					var code = E('input', { type: 'text', readonly: 'readonly', autocomplete: 'off',
						style: 'font-family:monospace;width:100%;max-width:38ch;box-sizing:border-box' });
					code.value = reply.code.match(/.{4}/g).join('-');
					code.addEventListener('click', function() { code.select(); });
					box.append(code, E('small', {}, _('Enter this code on the other device within two minutes.')),
						button(_('Cancel pairing'), function() { act('cancel'); }));
					timer = setTimeout(function() { code.value = ''; draw(state); }, reply.expires * 1000);
					return;
				}
				return call('status').then(draw);
			}).catch(function(e) {
				draw(state);
				box.append(E('small', { role: 'alert' }, e.message === 'openssl'
					? _('Install openssl-util to generate a USB certificate.')
					: _('Could not update USB access. Check the USB interface and required packages.')));
			});
		}
		toggle.addEventListener('change', function() { act(toggle.checked ? 'enable' : 'disable'); });
		box.append(E('label', { style: 'display:flex;align-items:center;gap:8px' },
			[toggle, E('strong', {}, state.lan ? _('Allow paired devices on the local network to control this modem') : _('Allow modem control over USB'))]));
		if (openWeb) box.append(accessNotice());
		if (state.enabled) {
			box.append(E('small', {}, _('Paired devices can read SMS and change network settings.')),
				button(_('Pair device'), function() { act('issue'); }));
		}
		(state.peers || []).forEach(function(peer) {
			box.append(E('div', { style: 'display:flex;align-items:center;gap:12px;flex-wrap:wrap' }, [
				E('span', { 'class': 'tg-private-field' }, peer.name + ' · ' + peer.id.slice(-6)),
				button(_('Revoke access'), function() { act('revoke', peer.id); })
			]));
		});
		box.append(message);
	}
	return call('status').then(function(state) {
		draw(state);
		if (state.error) box.append(E('small', {}, _('Could not update USB access. Check the USB interface and required packages.')));
		return box.childElementCount ? box : null;
	}).catch(function() { return null; });
}

function webButton(launch) {
	var wrap = block(), message = status();
	var open = button(_('Open modem web interface'), function() {
		var tab = window.open('about:blank', '_blank');
		if (tab) tab.opener = null;
		open.disabled = true;
		message.textContent = _('Please wait…');
		Promise.resolve().then(launch).then(function(result) {
			if (!/^http:\/\/\d+\.\d+\.\d+\.\d+:\d+\/\.5gmodem-usb#[a-f0-9]{64}$/.test(result.url)) throw new Error();
			var notice = _('Access expires in 10 minutes. Reopen the modem web interface to continue.');
			if (tab && !tab.closed) {
				tab.location.replace(result.url);
				message.textContent = notice;
				return;
			}
			// A browser may block pop-ups. The desktop WebKit shell opens
			// regular links with a user gesture in the system browser.
			var link = E('a', { href: result.url, target: '_blank', rel: 'noreferrer noopener' },
				_('Open modem web interface'));
			message.replaceChildren(link);
			link.addEventListener('click', function() { setTimeout(function() { message.textContent = notice; }, 0); });
			setTimeout(function() {
				if (link.isConnected) message.textContent = _('Allow pop-ups to open the modem web interface.');
			}, 30000);
		}).catch(function() {
			if (tab) tab.close();
			message.textContent = _('Could not open the modem web interface. Check the USB connection.');
		}).finally(function() { open.disabled = false; });
	});
	wrap.append(open, message);
	return wrap;
}

function client(info, send, launch) {
	var box = block(), message = status(), code;
	if (info.lan && /^\d+\.\d+\.\d+\.\d+$/.test(info.lan))
		box.append(E('a', { href: 'http://' + info.lan + '/', target: '_blank', rel: 'noreferrer noopener' }, _('Open modem web interface')));
	else if (launch) box.append(webButton(launch));
	function field(title, type, autocomplete) {
		var input = E('input', { type: type, 'class': 'cbi-input-text', autocomplete: autocomplete,
			'aria-label': title, placeholder: title, style: 'width:100%;box-sizing:border-box;max-width:42ch' });
		box.append(input);
		return input;
	}
	if (info.saved) box.append(E('strong', {}, _('Paired device') + ' · ' + info.peer.slice(-6)));
	if (!info.paired && !info.saved) {
		box.append(E('small', {}, _('On the USB device, open Settings → Telemetry and select Pair device.')));
		code = field(_('One-time code'), 'text', 'one-time-code');
		code.maxLength = 48;
		code.spellcheck = false;
	}
	if (info.open) box.append(accessNotice());
	function submit(action, legacy) {
		var data = {};
		if (action === 'disconnect') data.disconnect = true;
		else if (legacy) data.password = legacy.value;
		else {
			if (action === 'forget') data.forget = true;
			else if (code) {
				data.code = code.value.toLowerCase().replace(/[-\s]/g, '');
				if (!/^[0-9a-f]{32}$/.test(data.code)) { message.textContent = _('Check the pairing code.'); return; }
			}
		}
		box.querySelectorAll('button').forEach(function(b) { b.disabled = true; });
		message.textContent = _('Please wait…');
		send(data).catch(function() {
			message.textContent = legacy ? _('Check the USB connection and API password.')
				: code ? _('Check the USB connection and pairing code.') : _('Check the USB connection.');
			box.querySelectorAll('button').forEach(function(b) { b.disabled = false; });
		}).finally(function() {
			if (legacy) legacy.value = '';
			if (code) code.value = '';
		});
	}
	var actions = E('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' });
	if (info.paired && !info.permanent)
		actions.append(button(_('Disconnect session'), function() { submit('disconnect'); }));
	else if (!info.paired)
		actions.append(button(info.saved ? _('Connect') : _('Pair device'), function() { submit('connect'); }));
	if (info.saved) actions.append(button(_('Forget device'), function() { submit('forget'); }));
	box.append(actions, message);
	if (info.legacy && !info.saved && !info.paired) {
		var extra = E('details', {}, [E('summary', {}, _('Manual API login'))]);
		var pass = field(_('API password'), 'password', 'current-password');
		extra.append(pass, button(_('Connect'), function() { submit('connect', pass); }));
		box.append(extra);
	}
	return box;
}

return baseclass.extend({
	API: 40233,
	server: server,
	client: client,
	webButton: webButton,
	router: function(path, hilink) {
		function launch() { return local(['window', path]); }
		if (hilink) return Promise.resolve(webButton(launch));
		return local(['client', path]).then(function(info) {
			if (typeof info.saved !== 'boolean') return webButton(launch);
			info.permanent = true;
			info.paired = info.saved;
			return client(info, function(data) {
				return local(data.forget ? ['forget', path] : ['join', path, data.code]).then(function(r) {
					if (!r.ok) throw new Error();
					window.location.reload();
				});
			}, launch);
		}).catch(function() { return webButton(launch); });
	}
});
