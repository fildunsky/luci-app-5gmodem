'use strict';
'require baseclass';
'require rpc';

var status = rpc.declare({ object: '5gmodem_maps', method: 'status', expect: { '': {} } });
var signIn = rpc.declare({ object: '5gmodem_maps', method: 'login', params: [ 'login', 'password', 'service' ], expect: { '': {} } });
var setProxy = rpc.declare({ object: '5gmodem_maps', method: 'set_proxy', params: [ 'proxy' ], expect: { '': {} } });

function message(code) {
	return ({
		rejected: _('Sign-in rejected'), network: _('Could not connect to the service'),
		unavailable: _('Service unavailable'), rate_limited: _('Too many requests. Try again later.'),
		curl_required: _('Install curl to connect to these services.'),
		password_required: _('Enter the password for this account.'),
		invalid: _('Check the login and password.'), storage: _('Could not save the account.'),
		busy: _('An account operation is already running.'),
		proxy_failed: _('Could not connect through the map proxy.'),
		proxy_invalid: _('Enter a proxy URL with a port and no credentials.')
	})[code] || _('Could not connect to the service');
}

return baseclass.extend({
	build: function() {
		var forms = [];
		var proxy = E('input', { 'class': 'cbi-input-text', 'type': 'text', 'autocomplete': 'off',
			'maxlength': '280', 'id': 'maps-proxy', 'placeholder': 'http://127.0.0.1:7895' });
		var proxyResult = E('div', { 'class': 'cbi-value-description', 'role': 'status', 'aria-live': 'polite' });
		var proxySave = E('button', { 'class': 'cbi-button cbi-button-action', 'type': 'button', 'click': saveProxy }, _('Save'));
		function lockAll(disabled) {
			proxy.disabled = proxySave.disabled = disabled;
			forms.forEach(function(form) { form.lock(disabled); });
		}
		function saveProxy() {
			lockAll(true);
			proxyResult.textContent = '';
			return setProxy(proxy.value.trim()).then(function(j) {
				if (!j.ok) { throw new Error(message(j.error)); }
				proxy.value = j.proxy || '';
				proxyResult.textContent = _('Saved');
			}).catch(function(e) {
				proxyResult.textContent = e.message || message('storage');
			}).finally(function() { lockAll(false); });
		}
		function account(service, title) {
			var loginId = service + '-login', passwordId = service + '-password';
			var login = E('input', { 'class': 'cbi-input-text', 'type': 'text', 'autocomplete': 'username', 'maxlength': '254', 'id': loginId });
			var password = E('input', { 'class': 'cbi-input-text', 'type': 'password', 'autocomplete': 'current-password', 'maxlength': '1024', 'id': passwordId });
			var hint = E('div', { 'class': 'cbi-value-description' });
			var result = E('p', { 'role': 'status', 'aria-live': 'polite' });
			var button = E('button', { 'class': 'cbi-button cbi-button-action', 'type': 'button', 'click': signInHere }, _('Sign in'));

			function row(label, widget, id, description) {
				return E('div', { 'class': 'cbi-value' }, [
					E('label', { 'class': 'cbi-value-title', 'for': id }, label),
					E('div', { 'class': 'cbi-value-field' }, description ? [ widget, description ] : [ widget ])
				]);
			}
			function lock(disabled) {
				login.disabled = password.disabled = button.disabled = disabled;
			}
			function paint(j) {
				if (!j.ok) { throw new Error(message(j.error)); }
				var speed = service === 'speedmetrics';
				login.value = (speed ? j.speedmetrics_login : j.login) || '';
				hint.textContent = (speed ? j.speedmetrics_configured : j.configured) ?
					_('A password is saved. Leave this field empty to keep it.') : '';
			}
			function error(e) { result.textContent = e.message || message('network'); }
			function signInHere() {
				lockAll(true);
				result.textContent = _('Checking…');
				return signIn(login.value.trim(), password.value, service).then(function(j) {
					paint(j);
					result.textContent = _('Signed in');
				}).catch(error).finally(function() {
					password.value = '';
					lockAll(false);
				});
			}
			forms.push({ paint: paint, lock: lock, error: error });
			return E('div', {}, [
				E('h4', {}, title),
				row(_('Login'), login, loginId),
				row(_('Password'), password, passwordId, hint),
				E('div', { 'class': 'cbi-value' }, [ E('div', { 'class': 'cbi-value-field' }, button) ]),
				result
			]);
		}

		var node = E('div', { 'class': 'tg-mapaccount' }, [
			E('h3', {}, '4Cells / Speedmetrics'),
			E('p', {}, _('Sign in to use the map layers. No measurements are sent.')),
			E('div', { 'class': 'cbi-value' }, [
				E('label', { 'class': 'cbi-value-title', 'for': 'maps-proxy' }, _('Map proxy')),
				E('div', { 'class': 'cbi-value-field' }, [ proxy, ' ', proxySave,
					E('div', { 'class': 'cbi-value-description' }, _('HTTP, HTTPS or SOCKS proxy for 4Cells and Speedmetrics. Leave blank to use the default connection.')),
					proxyResult ])
			]),
			account('fourcells', '4Cells'),
			account('speedmetrics', 'Speedmetrics')
		]);
		lockAll(true);
		status().then(function(j) {
			proxy.value = j.proxy || '';
			forms.forEach(function(form) { form.paint(j); });
		}).catch(function(e) {
			forms.forEach(function(form) { form.error(e); });
		}).finally(function() {
			lockAll(false);
		});
		return node;
	}
});
