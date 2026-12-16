// uhttpd exposes only a fixed set of CGI headers. Carry the headers used by
// HiLink in one of them for same-origin requests, outside URLs and cookies.
(function() {
	'use strict';
	var supported = ['__requestverificationtoken', 'x-requestverificationtoken', 'x-csrf-token', 'x-requested-with'];
	var carrier = 'X-HTTP-Method-Override';
	function pack(fields) { return 'usb-' + btoa(JSON.stringify(fields)); }
	var xhr = XMLHttpRequest.prototype, open = xhr.open, set = xhr.setRequestHeader, send = xhr.send;
	var pending = new WeakMap();
	xhr.open = function(method, url) {
		pending.delete(this);
		if (new URL(url, document.baseURI).origin === location.origin) pending.set(this, {});
		return open.apply(this, arguments);
	};
	xhr.setRequestHeader = function(name, value) {
		var fields = pending.get(this), key = String(name).toLowerCase();
		if (fields && supported.indexOf(key) >= 0) fields[key] = String(value);
		return set.apply(this, arguments);
	};
	xhr.send = function() {
		var fields = pending.get(this);
		if (fields && Object.keys(fields).length) set.call(this, carrier, pack(fields));
		return send.apply(this, arguments);
	};
	if (!window.fetch) return;
	var fetch = window.fetch;
	window.fetch = function(input, init) {
		var url = input instanceof Request ? input.url : input;
		if (new URL(url, document.baseURI).origin === location.origin) {
			var headers = new Headers((init && init.headers) || (input instanceof Request ? input.headers : undefined));
			var fields = {};
			supported.forEach(function(key) { if (headers.has(key)) fields[key] = headers.get(key); });
			if (Object.keys(fields).length) {
				headers.set(carrier, pack(fields));
				return fetch.call(window, input, Object.assign({}, init, { headers: headers }));
			}
		}
		return fetch.apply(window, arguments);
	};
})();
