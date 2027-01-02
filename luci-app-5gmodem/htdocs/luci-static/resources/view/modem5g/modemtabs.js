'use strict';
'require baseclass';
'require fs';
'require uci';
'require poll';
'require ui';
'require view.modem5g.mutil as mutil';
'require view.modem5g.networkcard as networkcard';
'require view.modem5g.workbench as workbench';
'require view.modem5g.privacy as privacy';

var DESIGN_KEY = '5gmodem.design.v1';
var SIMPLE_KEY = '5gmodem.simple.v1';
var simpleOverride = null;
var toolbarStyles;
var viewMotion = createViewMotion();

(function() {
	// A package upgrade can leave LuCI's own resource version unchanged.
	function styleURL(name) {
		var sheet = L.resource('view/modem5g/' + name);
		var version = (L.env && L.env.resource_version) || '';
		return sheet + (sheet.indexOf('?') < 0 ? '?' : '&') + 'v=' +
			encodeURIComponent(version + '-40304');
	}
	if (/\/argon\//.test(document.querySelector('link[href*="cascade.css"]') ? document.querySelector('link[href*="cascade.css"]').href : '')) {
		document.documentElement.classList.add('tg-theme-argon');
	}
	if (/\/cyberpunk\//.test(document.querySelector('link[href*="cascade.css"]') ? document.querySelector('link[href*="cascade.css"]').href : '')) {
		document.documentElement.classList.add('tg-theme-cyberpunk');
	}
	function sheetReady(id, name) {
		if (document.getElementById(id)) { return Promise.resolve(); }
		return new Promise(function(resolve) {
			var link = document.createElement('link');
			link.id = id;
			link.rel = 'stylesheet';
			link.href = styleURL(name);
			// A failed stylesheet must not lock users out of the controls.
			link.onload = link.onerror = function() { resolve(); };
			document.head.appendChild(link);
		});
	}
	if (document.getElementById('tg-design-css')) { return; }
	toolbarStyles = Promise.all([sheetReady('tg-modem-css', 'modem.css'), sheetReady('tg-design-css', 'page-design.css')]);
	// Some LuCI themes use a dark palette without setting data-darkmode.
	var body = document.body;
	if (body) {
		var rgb = getComputedStyle(body).color.match(/[0-9]+/g);
		if (rgb && +rgb[1] > 155) { document.documentElement.classList.add('tg-design-dark'); }
	}
	mountDesign();
})();

(function() {
	function run() {
		var de = document.documentElement;
		if (de.hasAttribute('data-tg-sec')) { return; }
		de.setAttribute('data-tg-sec', '1');
		var host = document.getElementById('view') || document.getElementById('maincontent') || document.body;
		if (!host) { return; }
		var p = document.createElement('div');
		p.className = 'cbi-section';
		p.style.cssText = 'position:absolute;left:-9999px;top:0;visibility:hidden';
		// Probe native controls without any app classes. In Bootstrap a section
		// is only a layout wrapper. Its network cards use .ifacebox instead.
		var card = document.createElement('div');
		card.className = 'ifacebox';
		var button = document.createElement('button');
		button.type = 'button';
		button.className = 'btn cbi-button';
		var field = document.createElement('input');
		field.type = 'text';
		field.className = 'cbi-input-text';
		p.append(card, button, field);
		host.appendChild(p);
		var cs = getComputedStyle(p);
		var bg = cs.backgroundColor || '';
		var framed = (parseFloat(cs.borderTopWidth) > 0 && cs.borderTopStyle !== 'none')
			|| (cs.boxShadow && cs.boxShadow !== 'none')
			|| (bg !== '' && bg !== 'transparent' && !/rgba\([^)]*,\s*0\)$/.test(bg));
		// A framed theme can deliberately use square corners. Never replace
		// its zero radius with a value from a different component.
		var radius = cs.borderTopLeftRadius;
		if (!framed && parseFloat(radius) === 0) { radius = getComputedStyle(card).borderTopLeftRadius; }
		var buttonRadius = getComputedStyle(button).borderTopLeftRadius;
		var fieldRadius = getComputedStyle(field).borderTopLeftRadius;
		de.style.setProperty('--db-native-card', radius);
		de.style.setProperty('--db-native-button', buttonRadius);
		de.style.setProperty('--db-native-field', fieldRadius);
		host.removeChild(p);
		if (framed) { de.classList.add('tg-boxed-sec'); }
	}
	if (document.body) { run(); }
	else { document.addEventListener('DOMContentLoaded', run); }
})();

// Match live sections across the two layouts. Network tiles get rebuilt,
// so use their existing sort keys instead of retaining a copy of the page.
function visiblePanels(view) {
	var panels = new Map(), chosen = new Set();
	// Keep the two SMS panes aligned while their borders and colours change.
	var selector = '.tginfo, .cbi-section:not(.tg-sms-pane), .tg-db-card, .netpri-btn, .tg-hist-card, .tg-btn-card, ' +
		'.tg-modem-pcard, .tg-sms-card, .tg-gps-tile, .tg-at-term, .tg-ussd-chat';
	view.querySelectorAll(selector).forEach(function(node) {
		// Moving a parent also moves its contents. Do not apply a second
		// transform to its children or to a map's own coordinate system.
		for (var p = node.parentElement; p && p !== view; p = p.parentElement) {
			if (chosen.has(p)) { return; }
		}
		var r = node.getBoundingClientRect();
		if (!r.width || !r.height || r.top >= window.innerHeight || r.bottom <= 0 ||
		    r.left >= window.innerWidth || r.right <= 0 || r.height > window.innerHeight * 1.5) { return; }
		if (node.matches('.tg-db-card[data-widget="route"],.tg-db-card[data-tile],.tg-db-card[data-widget="speed"]')) { return; }
		var key = node.dataset.wkey || (node.dataset.iface && 'iface:' + node.dataset.iface) || node;
		chosen.add(node);
		panels.set(key, { node: node, rect: r });
	});
	return panels;
}

// Both switches share one animation lifetime, including a late modem summary.
function createViewMotion() {
	var root = document.documentElement;
	var frame, animations = new Set();
	function enabled(view) {
		return !!(view && view.animate && !document.hidden && !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
	}
	// Editors and popovers measure live controls on click. Give them final
	// coordinates even if the user acts before the transition has finished.
	function stopMotion() {
		document.removeEventListener('click', stopMotion, true);
		animations.forEach(function(a) { a.onfinish = a.oncancel = null; a.cancel(); });
		animations.clear();
		root.classList.remove('tg-design-morph');
	}
	function animate(node, frames) {
		var motion = node.animate(frames, { duration: 230, easing: 'cubic-bezier(.22,.75,.25,1)' });
		if (!animations.size) { document.addEventListener('click', stopMotion, true); }
		animations.add(motion);
		motion.onfinish = motion.oncancel = function() {
			animations.delete(motion);
			if (!animations.size) { stopMotion(); }
		};
	}
	// On companion pages Classic has no summary. Move the entire page as
	// one layer so the two SMS panes and long forms stay aligned. No copy of
	// the outgoing SIM data survives the switch.
	function summaryHeight(box) {
		var rect = box.getBoundingClientRect();
		if (!rect.height || rect.bottom <= 0 || rect.top >= window.innerHeight) { return 0; }
		var style = getComputedStyle(box);
		return rect.height + (parseFloat(style.marginTop) || 0) + (parseFloat(style.marginBottom) || 0);
	}
	function shift(view, delta) {
		if (!delta) { return; }
		var start = { transform: 'translateY(' + delta + 'px)' }, end = { transform: 'none' };
		// Reveal the incoming card below the tabs, never over the toolbar.
		if (delta < 0) {
			start.clipPath = 'inset(' + -delta + 'px -32px -32px)';
			end.clipPath = 'inset(0px -32px -32px)';
		}
		animate(view, [start, end]);
	}
	function reveal(view, box) {
		if (!enabled(view)) { return; }
		var height = summaryHeight(box);
		if (!height) { return; }
		shift(view, -height);
		animate(box, [{ opacity: 0 }, { opacity: 1 }]);
	}
	function prepareSwitch(simple) {
		if (frame) { window.cancelAnimationFrame(frame); }
		stopMotion();
		var view = document.getElementById('view');
		var move = enabled(view);
		var summary = move && !simple && view._tgGlance;
		var closing = summary && summary.isConnected && summaryHeight(summary);
		var before = move && !summary && visiblePanels(view);
		// Rebuilt tiles cannot inherit a CSS transition from their old nodes.
		if (before) { before.forEach(function(panel, key) {
			if (typeof key !== 'string') { return; }
			var style = getComputedStyle(panel.node);
			panel.paint = { backgroundColor: style.backgroundColor, color: style.color,
				borderColor: style.borderColor, borderRadius: style.borderRadius, boxShadow: style.boxShadow };
		}); }
		root.classList.toggle('tg-design-morph', move);
		root.classList.add('tg-design-changing');
		frame = window.requestAnimationFrame(function() {
			frame = window.requestAnimationFrame(function() {
				root.classList.remove('tg-design-changing');
				frame = 0;
			});
			if (!animations.size || !view.isConnected) { return; }
			if (closing && !summary.isConnected) { shift(view, closing); }
			if (!before) { return; }
			// Read all final positions together. Only animate the painted
			// result, never grid dimensions, text metrics or form values.
			visiblePanels(view).forEach(function(panel, key) {
				var old = before.get(key), r = panel.rect;
				if (!old) {
					animate(panel.node, [{ opacity: .35, transform: 'translateY(3px) scale(.975)' },
						{ opacity: 1, transform: 'none' }]);
					return;
				}
				var a = old.rect;
				var dx = a.left - r.left + (a.width - r.width) / 2;
				var dy = a.top - r.top + (a.height - r.height) / 2;
				if (!dx && !dy && a.width === r.width && a.height === r.height && !old.paint) { return; }
				// Neighbours sometimes trade places. Keep travel inside the
				// space freed by scaling, plus a few pixels of the gutter.
				var scale = Math.max(.96, Math.min(a.width / r.width, r.width / a.width, a.height / r.height, r.height / a.height));
				var limit = Math.max(1, Math.abs(dx) / (3 + r.width * (1 - scale) / 2),
					Math.abs(dy) / (3 + r.height * (1 - scale) / 2));
				var from = 'translate(' + dx / limit + 'px,' + dy / limit + 'px) scale(' + scale + ')';
				animate(panel.node, [Object.assign({ transform: from }, old.paint), { transform: 'none' }]);
			});
		});
		if (move) { animate(view, [{ opacity: .92 }, { opacity: 1 }]); }
	}
	return { prepare: prepareSwitch, reveal: reveal };
}

// The layout is a per-browser preference. Do not reload LuCI or discard a form
// (or a pending modem selection) when switching presentation.
function designSwitch() {
	var root = document.documentElement;
	var bar = E('div', { 'class': 'tg-design', 'role': 'group', 'aria-label': _('Interface style') });
	function select(classic) {
		root.classList.toggle('tg-modern', !classic);
		bar.firstChild.setAttribute('aria-pressed', String(!classic));
		bar.lastChild.setAttribute('aria-pressed', String(classic));
	}
	[ _('New layout'), _('Classic') ].forEach(function(label, i) {
		bar.appendChild(E('button', { 'type': 'button', 'click': function(ev) {
			ev.preventDefault();
			if (root.classList.contains('tg-modern') === (i === 0)) { return; }
			viewMotion.prepare(false);
			if (i === 1) {
				document.querySelectorAll('.tg-template-search input').forEach(function(input) {
					if (!input.value) { return; }
					input.value = '';
					input.dispatchEvent(new Event('input'));
				});
			}
			select(i === 1);
			try { window.localStorage.setItem(DESIGN_KEY, i ? 'classic' : 'new'); } catch (e) {}
			window.dispatchEvent(new Event('tg-design-change'));
		} }, label));
	});
	var classic = true;
	try { classic = window.localStorage.getItem(DESIGN_KEY) !== 'new'; } catch (e) {}
	// A direct link to the widget editor is temporary, even in Classic.
	select(classic && window.location.hash !== '#widgets');
	return bar;
}

// Pro is the inverse of the existing simple_view option. Keep saved preferences.
// Standalone Web also runs against read-only OpenStick backends.
function simpleView() {
	if (simpleOverride !== null) { return simpleOverride; }
	if (window.location.hash === '#widgets') { return false; }
	if (L.env.standalone) {
		try {
			var saved = window.localStorage.getItem(SIMPLE_KEY);
			if (saved !== null) { return saved === '1'; }
		} catch (e) {}
	}
	return uci.get('5gmodem', '@5gmodem[0]', 'simple_view') === '1';
}

function simpleSwitch() {
	var name = _('Pro');
	var button = E('button', { 'class': 'tg-view-simple', 'type': 'button', 'role': 'switch',
		'title': _('Show only the essentials, or the full expert view'), 'aria-label': name, 'aria-checked': 'true' }, [
		E('span', { 'class': 'tg-view-track', 'aria-hidden': 'true' }),
		E('span', {}, name)
	]);
	function paint() {
		button.hidden = uci.get('5gmodem', '@5gmodem[0]', 'netonly') === '1';
		var simple = !button.hidden && simpleView();
		button.setAttribute('aria-checked', String(!simple));
		document.body.classList.toggle('sc-simple', simple);
	}
	button.disabled = true;
	// Reserve the switch without flashing Pro on while simple_view loads.
	button.style.visibility = 'hidden';
	L.resolveDefault(uci.load('5gmodem')).then(function() {
		var before = document.body.classList.contains('sc-simple');
		paint();
		button.disabled = false;
		button.style.removeProperty('visibility');
		// The first cached summary may have been skipped while UCI loaded.
		if (before !== document.body.classList.contains('sc-simple')) {
			window.dispatchEvent(new Event('tg-simple-change'));
		}
	});
	function changed(next) {
		// Initial UCI reads and cross-tab synchronisation are not user clicks.
		if (next !== null && button.isConnected && !button.hidden && next !== document.body.classList.contains('sc-simple')) {
			viewMotion.prepare(true);
		}
		simpleOverride = next;
		paint();
		window.dispatchEvent(new Event('tg-simple-change'));
	}
	button.onclick = function() {
		var next = !simpleView(), value = next ? '1' : '0';
		button.disabled = true;
		Promise.resolve().then(function() {
			if (L.env.standalone) {
				window.localStorage.setItem(SIMPLE_KEY, value);
				return;
			}
			// The Settings form already owns its write queue and field values.
			if (button.saveInForm) { return button.saveInForm(value); }
			return fs.exec('/usr/share/5gmodem/setopt.sh', ['simpleview', value]).then(function(result) {
				if (result.code) { throw new Error(result.stderr || String(result.code)); }
			});
		}).then(function() {
			changed(next);
		}).catch(function(err) {
			ui.addNotification(null, E('p', {}, err.message), 'error');
		}).finally(function() { button.disabled = false; });
	};
	button.syncFromForm = changed;
	if (L.env.standalone) {
		window.addEventListener('storage', function(e) {
			if (e.key !== SIMPLE_KEY && e.key !== null) { return; }
			changed(null);
		});
	}
	return button;
}

// The same host sits above the section menu on pages with and without
// a modem selector. Rebuilding the modem list must not replace the tools.
function mountDesign(modems) {
	var header = document.querySelector('.tg-view-header');
	if (!header) {
		var tools = E('div', { 'class': 'tg-view-tools', 'role': 'group', 'aria-label': _('Interface style') },
			[E('div', { 'class': 'tg-view-context' }), designSwitch(), simpleSwitch()]);
		header = E('div', { 'class': 'tg-view-header' }, [tools]);
		// Mount the toolbar synchronously for privacy and view controllers.
		// Give the theme no unstyled button geometry to animate from.
		header.style.minHeight = '40px';
		tools.style.setProperty('display', 'none', 'important');
		Promise.resolve(toolbarStyles).then(function() {
			header.style.removeProperty('min-height');
			tools.style.removeProperty('display');
		});
		placeBar(header);
	}
	if (modems && modems.parentNode !== header) { header.insertBefore(modems, header.firstChild); }
}

// Search only the template list currently loaded by the view. A query never
// touches the command input or an RPC. Clearing it restores the original DOM.
function templateSearch(list) {
	var field = E('input', { type: 'search', 'class': 'cbi-input-text',
		placeholder: _('Search'), 'aria-label': _('Search'), autocomplete: 'off', maxlength: '100' });
	var empty = E('small', { role: 'status' }, _('Nothing found'));
	var wrap = E('div', { 'class': 'tg-template-search' }, [ field, empty ]);
	function update() {
		var query = field.value.trim().toLowerCase();
		var count = 0;
		list.querySelectorAll('.tg-at-row,.tg-ussd-code').forEach(function(row) {
			var match = !query || row.textContent.toLowerCase().indexOf(query) !== -1;
			row.hidden = !match;
			if (match) { count++; }
		});
		list.querySelectorAll('.tg-at-group').forEach(function(group) {
			var panel = group.lastElementChild, heading = group.firstElementChild;
			var match = !!query && !!group.querySelector('.tg-at-row:not([hidden])');
			group.hidden = !!query && !match;
			heading.disabled = !!query;
			var expanded = match || group.classList.contains('open');
			heading.setAttribute('aria-expanded', String(expanded));
			panel.classList.toggle('open', expanded);
			panel.inert = !expanded;
		});
		empty.hidden = !query || count > 0;
		list.scrollTop = 0;
	}
	empty.hidden = true;
	field.addEventListener('input', update);
	field.addEventListener('keydown', function(ev) {
		if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); }
	});
	return wrap;
}

function vendor(m) {
	var pr = String((m && m.product) || '');
	if (/VOS_5G|RXMG1/i.test(pr)) { return 'Compal'; }
	var vid = String((m && m.vidpid) || '').split(':')[0].toLowerCase();
	if (vid === '0e8d' && !/^0e8d:712/i.test(String(m.vidpid))) { return ''; }
	// 05c6 is deliberately absent, see docs/subsystems/ui.md#modem-tab-labels
	var map = {
		'1bc7': 'Telit', '2c7c': 'Quectel', '2cb7': 'Fibocom',
		'0e8d': 'Fibocom', '1e2d': 'Cinterion', '12d1': 'Huawei', '19d2': 'ZTE',
		'2dee': 'MeigLink', '0489': 'Foxconn', '413c': 'Dell',
		'1e0e': 'SIMCom'
	};
	return map[vid] || '';
}

var MODEL_BY_VIDPID = {
	'2c7c:0121': 'EC21',    '2c7c:0125': 'EC25',   '2c7c:0296': 'BG96',
	'2c7c:0306': 'EP06',    '2c7c:0512': 'EG12',   '2c7c:0620': 'EM160R',
	'2c7c:0800': 'RM500Q',  '2c7c:0801': 'RM520N', '2c7c:0900': 'RM500U',
	'2c7c:0901': 'EC200U',  '2c7c:0700': 'BG95',   '2c7c:0203': 'BG95-M3'
};

function modelName(m) {
	if (m && m.model) { return String(m.model).trim(); }
	var id = String((m && m.vidpid) || '').toLowerCase();
	if (MODEL_BY_VIDPID[id]) { return MODEL_BY_VIDPID[id]; }
	var p = (m && m.product) ? String(m.product).trim() : '';
	if (/^(VOS_5G|RXMG1|RXM-G1)$/i.test(p)) { return 'RXM-G1'; }
	return p;
}

function dedupLabels(modems) {
	return workbench.distinguishModems(modems, label, function(m) { return m.path; },
		function(m) { return m && m.alias; });
}

function label(m, i) {
	if (m && m.alias) { return String(m.alias).trim(); }
	var p = modelName(m);
	var v = vendor(m);
	var generic = (!p || /^android$/i.test(p) || /^usb/i.test(p) || /^simtech/i.test(p)
		|| (/modem/i.test(p) && p.length < 6));
	if (generic) { return v ? (v + ' ' + _('modem')) : _('Modem %d').format(i + 1); }
	if (v && p.toLowerCase().indexOf(v.toLowerCase()) < 0) { return v + ' ' + p; }
	return p;
}

function loadModems() {
	return Promise.all([
		L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/listmodems.sh'), '[]'),
		L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/modemswitch.sh', [ 'active' ]), '')
	]).then(function(res) {
		var modems = [];
		try { modems = JSON.parse(res[0] || '[]') || []; } catch (e) {}
		if (!Array.isArray(modems)) { modems = []; }
		var active = String(res[1] || '').trim();
		var _sel = '';
		try { _sel = window.sessionStorage.getItem('5gm-tab') || ''; } catch (e) {}
		if (_sel && modems.some(function(m) { return m.path === _sel; })) {
			active = _sel;
		}
		var chosen = workbench.selectedModem(modems, active, 'path');
		return { modems: modems, active: chosen ? chosen.path : '' };
	});
}

var ESIM_SEEN_BASE = '5gmodem.esim.active';
function esimSeenKey() {
	var p = '';
	try { p = (uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || ''); } catch (e) {}
	return p ? (ESIM_SEEN_BASE + '.' + p) : ESIM_SEEN_BASE;
}

function esimHideRule(on) {
	gateHideRule('esim-tab-hide', 'esim', on);
}

(function() {
	var was = '0', keyed = false;
	try {
		var k = esimSeenKey();
		keyed = (k !== ESIM_SEEN_BASE);
		// before uci is loaded the modem is unknown: the last answer for any modem (the base key)
		// draws the tab at once instead of hiding it and showing it a second later
		was = localStorage.getItem(keyed ? k : ESIM_SEEN_BASE) || '0';
	} catch (e) {}
	esimHideRule(was !== '1');
})();

var GPS_SEEN_BASE = '5gmodem.gps.supported';
function gpsSeenKey() {
	var p = '';
	try { p = (uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || ''); } catch (e) {}
	return p ? (GPS_SEEN_BASE + '.' + p) : GPS_SEEN_BASE;
}

// hidden until this modem was seen with a GNSS receiver, see docs/subsystems/gps.md#tab
function gpsSeenHide() {
	if (L.env && L.env.standalone) { return; }
	try {
		// the base key holds the last answer for any modem: used until uci says which modem is active
		gateHideRule('gps-tab-hide', 'gps', localStorage.getItem(gpsSeenKey()) !== '1');
	} catch (e) { gateHideRule('gps-tab-hide', 'gps', true); }
}
gpsSeenHide();

var USSD_SEEN_BASE = '5gmodem.ussd.supported';
function ussdSeenKey() {
	var p = '';
	try { p = (uci.get('5gmodem', '@5gmodem[0]', 'active_modem') || ''); } catch (e) {}
	return p ? (USSD_SEEN_BASE + '.' + p) : USSD_SEEN_BASE;
}

function ussdHideRule(on) {
	gateHideRule('ussd-tab-hide', 'sendussd', on);
}

(function() {
	try {
		var k = ussdSeenKey();
		if (k !== USSD_SEEN_BASE && localStorage.getItem(k) === '0') { ussdHideRule(true); }
	} catch (e) {}
})();

function gateHideRule(id, sub, on) {
	// Standalone Web renders a fixed menu. Capability checks belong to each
	// page and must not move links while the modem is being detected.
	if (L.env && L.env.standalone) { return; }
	var st = document.getElementById(id);
	if (on) {
		if (!st) {
			st = E('style', { 'id': id, 'type': 'text/css' },
				'a[href*="5gmodem/' + sub + '"], li:has(> a[href*="5gmodem/' + sub + '"]) { display: none !important; }');
			document.head.appendChild(st);
		}
	} else if (st && st.parentNode) {
		st.parentNode.removeChild(st);
	}
}

var NETONLY_TABS = [ 'esim', 'diagnostics', 'align', 'gps', 'sms', 'sendussd', 'sendat' ];

function netonlyHideTabs(on) {
	NETONLY_TABS.forEach(function(sub) {
		gateHideRule('netonly-' + sub + '-hide', sub, on);
	});
}

function applyGateTabs() {
	if (L.env && L.env.standalone) { return Promise.resolve(); }
	return L.resolveDefault(uci.load('5gmodem')).then(function() {
		var ss = uci.sections('5gmodem', '5gmodem');
		var sid = (ss && ss[0]) ? ss[0]['.name'] : null;
		var al = sid ? String(uci.get('5gmodem', sid, 'align_enabled') || '') : '';
		var stt = sid ? String(uci.get('5gmodem', sid, 'show_stats') || '') : '';
		var no = sid ? String(uci.get('5gmodem', sid, 'netonly') || '') : '';
		gateHideRule('align-tab-hide', 'align', al !== '1' || no === '1');
		var gp = sid ? String(uci.get('5gmodem', sid, 'show_gps') || '') : '';
		gateHideRule('stats-tab-hide', 'stats', !L.env.desktop && stt === '0');
		gateHideRule('gpsopt-tab-hide', 'gps', gp === '0');
		netonlyHideTabs(no === '1');
		try {
			localStorage.setItem('5gmodem.gate.align', al === '1' ? '1' : '0');
			localStorage.setItem('5gmodem.gate.stats', stt === '0' ? '0' : '1');
			localStorage.setItem('5gmodem.gate.netonly', no === '1' ? '1' : '0');
			localStorage.setItem('5gmodem.gate.gps', gp === '0' ? '0' : '1');
		} catch (e) {}
	});
}

(function() {
	try {
		if (localStorage.getItem('5gmodem.gate.align') !== '1') { gateHideRule('align-tab-hide', 'align', true); }
		if (localStorage.getItem('5gmodem.gate.stats') === '0') { gateHideRule('stats-tab-hide', 'stats', true); }
		if (localStorage.getItem('5gmodem.gate.netonly') === '1') { netonlyHideTabs(true); }
		if (localStorage.getItem('5gmodem.gate.gps') === '0') { gateHideRule('gpsopt-tab-hide', 'gps', true); }
	} catch (e) {}
})();

function applyUssdTabVisibility() {
	if (L.env && L.env.standalone) { return Promise.resolve(); }
	return L.resolveDefault(uci.load('5gmodem'))
		.then(function() {
			return L.resolveDefault(fs.exec('/usr/share/5gmodem/modemswitch.sh', [ 'ussdsupport' ]), {});
		})
		.then(function(r) {
			var st = {};
			try { st = JSON.parse((r && r.stdout) || '{}'); } catch (e) {}
			var bad = (String(st.supported) === '0');
			ussdHideRule(bad);
			try { localStorage.setItem(ussdSeenKey(), bad ? '0' : '1'); } catch (e) {}
			mutil.lsTouch(ussdSeenKey());
		});
}

function applyEsimTabVisibility(tries) {
	if (L.env && L.env.standalone) { return Promise.resolve(); }
	return L.resolveDefault(uci.load('5gmodem'))
		.then(function() {
			return L.resolveDefault(fs.exec('/usr/share/5gmodem/esim.sh', [ 'status' ]), {});
		})
		.then(function(r) {
			var st = {};
			try { st = JSON.parse((r && r.stdout) || '{}'); } catch (e) {}
			if (st && st.pending) {
				var t = (typeof tries === 'number') ? tries : 0;
				if (t < 2) { window.setTimeout(function() { applyEsimTabVisibility(t + 1); }, 2000); }
				return;
			}
			var have = !!(st && st.available);
			esimHideRule(!have);
			try { localStorage.setItem(esimSeenKey(), have ? '1' : '0'); localStorage.setItem(ESIM_SEEN_BASE, have ? '1' : '0'); } catch (e) {}
			mutil.lsTouch(esimSeenKey());
		});
}

function applyGpsTabVisibility(attempt) {
	attempt = attempt || 0;
	if (L.env && L.env.standalone) { return Promise.resolve(); }
	var key;
	return L.resolveDefault(uci.load('5gmodem'))
		.then(function() {
			if (String(uci.get('5gmodem', '@5gmodem[0]', 'show_gps') || '') === '0') { return null; }
			key = gpsSeenKey();
			gpsSeenHide();
			return L.resolveDefault(fs.exec('/usr/share/5gmodem/gps.sh', [ 'caps' ]), null);
		})
		.then(function(r) {
			if (!key || key !== gpsSeenKey()) { return; }
			var st;
			try { if (r && r.code === 0) { st = JSON.parse(r.stdout); } } catch (e) {}
			if (!st || st.pending || st.busy || (st.supported !== 0 && st.supported !== 1)) {
				if (attempt < 5) {
					window.setTimeout(function() {
						if (key === gpsSeenKey()) { applyGpsTabVisibility(attempt + 1); }
					}, 5000 + attempt * 3000);
				}
				return;
			}
			try {
				var gv = String(st.supported);
				localStorage.setItem(key, gv); localStorage.setItem(GPS_SEEN_BASE, gv);
			} catch (e) {}
			mutil.lsTouch(key);
			gpsSeenHide();
		});
}

function ghostBar() {
	var items = tabsCacheLoad() || [ { label: null, active: true } ];

	return E('div', { 'class': 'modemtabs-bar' }, items.map(function(it) {
		return E('button', {
			'class': 'btn cbi-button modemtab modemtab-ghost'
				+ (it.label ? '' : ' modemtab-blank')
				+ (it.active ? ' active' : '')
		}, [
			E('img', {
				'class': 'modemtab-ic',
				'src': it.op ? mutil.icon('icons/5gmodem/' + it.op + '.svg')
				             : mutil.icon(it.usb ? 'icons/5gmodem/cusb.svg' : 'icons/5gmodem/cmodem.svg'),
				'width': 16, 'height': 16, 'alt': ''
			}),
			E('span', {}, [ it.label || _('Modem') ])
		]);
	}));
}

function placeBar(el) {
	var view = document.getElementById('view');
	if (view && view.parentNode) { view.parentNode.insertBefore(el, view); }
	var tries = 0;
	(function place() {
		var anchor = document.querySelector('#web-modems') || document.querySelector('#tabmenu')
			|| document.querySelector('#maincontent ul.cbi-tabmenu');
		if (anchor && anchor.parentNode && (!view || !view.contains(anchor))) {
			if (anchor.previousElementSibling !== el) { anchor.parentNode.insertBefore(el, anchor); }
			return;
		}
		if (tries++ < 20) { window.setTimeout(place, 150); return; }
		if (!el.parentNode) {
			var c = document.getElementById('maincontent') || document.body;
			if (c) { c.insertBefore(el, c.firstChild); }
		}
	})();
}

var TABS_CACHE = '5gmodem.modemtabs';

function isUsbStick(m) {
	return (/^12d1:/i).test((m && m.vidpid) || '');
}

function tabBadge(m) {
	return mutil.operatorIcon(m.operator, m.operator_plmn) || ((m.tether || m.sim_icon === true) ? 'op-sim' : null);
}
function tabIconSrc(m) {
	var opIcon = tabBadge(m);
	if (opIcon) { return mutil.icon('icons/5gmodem/' + opIcon + '.svg'); }
	return mutil.icon(isUsbStick(m) ? 'icons/5gmodem/cusb.svg' : 'icons/5gmodem/cmodem.svg');
}

function tabsCacheSave(modems, active) {
	try {
		var lbl = dedupLabels(modems);
		window.localStorage.setItem(TABS_CACHE, JSON.stringify(modems.map(function(m, i) {
			return { label: lbl[i], active: (m.path === active), usb: isUsbStick(m),
			         op: tabBadge(m) };
		})));
	} catch (e) {}
}

function tabsCacheLoad() {
	try {
		var a = JSON.parse(window.localStorage.getItem(TABS_CACHE) || 'null');
		return (Array.isArray(a) && a.length) ? a : null;
	} catch (e) { return null; }
}

var LIST_CACHE = '/tmp/5gmodem/listmodems.cache';

function pathsSig(list) {
	return list.map(function(m) {
		return [ m.path, m.vidpid || '', m.model || '', m.operator || '', m.operator_plmn || '', m.sim_icon === true ].join('|');
	}).sort().join(',');
}

// A read-only summary on secondary pages. Do not mount Network itself here:
// it owns the dialler, AT polling, the history and its popovers.
// Render the same field grid without Network's live form IDs or actions.
// Only the cached snapshot for the selected device is used.
function glanceValues(data, brand, links) {
	var op = mutil.cellVal(data.operator_name) || mutil.cellVal(data.home_operator);
	var empty = data.registration === 'SIM not inserted', locked = data.registration === 'SIM is locked';
	var label = empty ? _('SIM not inserted') : locked ? _('SIM is locked') : op || _('Modem');
	var logo = empty ? 'op-nosim' : brand || 'op-sim';
	var sim = E('span', { 'class': 'tg-sum-simv' }, E('img', { 'class': 'tg-sum-simicon',
		'src': mutil.icon('icons/5gmodem/' + logo + '.svg'), 'alt': '' }));
	var level = parseInt(data.signal, 10), signal = E('div', { 'class': 'tginfo-signal tg-sum-signal' });
	networkcard.paintSignal(E, signal, level >= 0 && level <= 100 ? level : null);
	var registration = { 0: _('Not registered'), 1: _('Registered'), 2: _('Searching..'),
		3: _('Registering denied'), 5: _('Roaming'), 6: _('Registered, only SMS'), 7: _('Online, only SMS') };
	var status = [ E('div', { 'class': 'tginfo-op tg-sum-operator' }, label),
		E('div', { 'class': 'tginfo-reg tg-sum-sim' }, registration[data.registration] || '') ];
	var mode = mutil.formatModeDisplay(mutil.cellVal(data.mode), data) || '';
	var idle = [], widths = [];
	for (var i = 0; i <= 4; i++) {
		var raw = mutil.cellVal(data[(i ? 's' + i : 'p') + 'band']);
		if (!raw) { continue; }
		if (i && /deactiv|inactiv/i.test(data['s' + i + 'state'] || '')) {
			var band = raw.match(/^[Bn]\d+/);
			if (band && data['s' + i + 'state'] === 'deactivated') { idle.push(band[0]); }
			continue;
		}
		widths.push(parseFloat(mutil.caSplitBand(raw).bw || (i ? '' : data.bandwidth)));
	}
	var width = '';
	if (widths.length && widths.every(function(w) { return isFinite(w) && w > 0; })) {
		width = widths.reduce(function(a,b) { return a + b; }, 0) + ' MHz';
	}
	var air = E('span', { 'class': 'tginfo-tech tg-sum-mode',
		'data-db-label': _('On air') + (width ? ' · ' + width : ''), 'data-db-width': width || null });
	air.innerHTML = networkcard.carrierLine(_, mode, idle);
	var distance = parseInt(data.bs_distance, 10);
	if (distance > 0) {
		air.appendChild(E('span', { 'class': 'tginfo-freq tginfo-dist' },
			'~' + (distance >= 1000 ? (distance / 1000).toFixed(1) + ' km' : distance + ' m')));
	}
	if (widths.length > 1) { air.appendChild(E('span', { 'class': 'tginfo-ca' }, widths.length + 'CA')); }
	var radio = networkcard.radioBlock(E, air);
	networkcard.paintRank(radio, _, mode ? data : {});
	var connection = [radio], actions = [];
	var temp = parseFloat(data.mtemp);
	if (isFinite(temp)) {
		actions.push(E('div', { 'class': 'tginfo-envrow' }, E('div', { 'class': 'tginfo-temp tg-sum-tempn',
			'title': _('Modem temperature') }, [
			E('img', { 'src': mutil.icon('icons/5gmodem/ctemp.svg'), 'width': 16, 'height': 16, 'alt': '' }),
			E('span', {}, temp + ' °C')
		])));
	}
	function address(v, ip) {
		if (!ip || ip === '0.0.0.0' || ip === '::') { return; }
		var field = 'tg-sum-modemip' + (v === 6 ? '6' : '');
		connection.push(E('div', { 'class': 'tginfo-ip ' + field + 'n' }, [
			E('span', { 'class': 'tginfo-iplabel' }, 'IPv' + v + ':'),
			E('span', { 'class': field + ' tg-private-field' }, ip)
		]));
	}
	if (!empty && !locked) {
		if (mutil.cellVal(data.phone).length > 3) {
			status.push(E('span', { 'class': 'tginfo-phone tg-sum-phone tg-private-field' }, mutil.formatPhone(data.phone, data)));
		}
		var secs = parseInt(data.conn_time_sec, 10), rx = mutil.cellVal(data.rx), tx = mutil.cellVal(data.tx);
		if (secs >= 0 || rx || tx) {
			var conn = E('div', { 'class': 'tginfo-conn tg-sum-connst' });
			networkcard.paintConnection(E, conn, secs >= 0 ? secs + Math.max(0, Number(data.age) || 0) : '-',
				mutil.localizeBytes(rx || '-'), mutil.localizeBytes(tx || '-'), true, _);
			connection.push(conn);
		}
		address(4, mutil.cellVal(data.ipaddr));
		address(6, mutil.cellVal(data.ipaddr6));
		var apn = mutil.cellVal(data.iface_apn), pdp = mutil.cellVal(mutil.pdpLabel(data.iface_pdptype));
		if (data.backend !== 'hilink' && data.at_debug !== '1' && (apn || pdp)) {
			actions.push(E('div', { 'class': 'tg-sum-apnline' }, [ E('strong', {}, 'APN: '),
				E('span', { 'class': 'tg-private-field' }, (apn || _('default')) + (pdp ? ' | ' + pdp : '')) ]));
		}
	}
	var general = networkcard.summary(E, { signal: signal, sim: sim, status: status, connection: connection,
		actions: E('div', { 'class': 'tginfo-right' }, actions) });
	var alias = mutil.cellVal(data.alias).trim();
	var name = alias || mutil.cellVal(data.modem) || _('Modem');
	var proto = data.backend === 'hilink' ? 'HiLink' : mutil.cellVal(mutil.protoLabel(data.iface_proto || data.protocol));
	return [ E('h3', { 'class': 'tg-sum-modemname' }, [
		E('span', { 'class': alias ? 'tg-personal-only' : '' }, name),
		proto ? E('span', { 'class': 'tginfo-proto' }, proto) : '',
		networkcard.simpleLine(E, _, networkcard.simpleStatus(data, _, links), false)
	]), general ];
}

function paintGlance(box,j,links) {
	var data = networkcard.withSimStatus(j), brand = networkcard.summaryBrand(data);
	box.dataset.modernRat = networkcard.ratFill(data.mode);
	box.replaceChildren.apply(box, glanceValues(data, brand, links));
	networkcard.paintSummaryDetails(box, data, brand, mutil.icon, _);
}

function attachGlance(path, reserve) {
	var host = document.getElementById('view');
	if (!host || host._tgGlance) { return; }
	var box = E('section', { 'class': 'tg-glance tginfo tg-db-ready', 'aria-label': _('Modem') });
	host._tgGlance = box;
	var pending = false, entering = false, expiry, appearance, glanceEpoch = 0;
	function selected() {
		var tab = document.querySelector('.modembar .modemtab.active[data-path]');
		if (path) { return path; }
		if (tab) { return tab.getAttribute('data-path'); }
		try { return window.sessionStorage.getItem('5gm-tab') || ''; } catch (e) { return ''; }
	}
	function placeholder() {
		delete box.dataset.modernRat;
		box.replaceChildren(E('div', { 'class': 'tg-glance-loading', 'aria-hidden': 'true' }, [
			E('span', { 'class': 'tgm-skel-bar' }), E('span', { 'class': 'tgm-skel-bar' })
		]));
		if (!box.isConnected) { host.insertBefore(box, host.firstChild); }
	}
	function clear() {
		entering = false;
		window.clearTimeout(expiry);
		networkcard.paintSummaryDetails(box, null);
		if (reserve && visible() && host.isConnected) { placeholder(); }
		else { box.remove(); }
	}
	if (reserve) {
		box.finishProbe = function() {
			reserve = false;
			delete box.finishProbe;
			// A stale snapshot must never supply SIM data, even temporarily.
			if (box.querySelector('.tg-glance-loading')) { update(); }
		};
	}
	function visible() {
		return document.documentElement.classList.contains('tg-modern');
	}
	function update() {
		if (!host.isConnected || !visible() || document.hidden || pending) { return Promise.resolve(); }
		if (!appearance) {
			appearance = Promise.all([toolbarStyles, L.resolveDefault(mutil.loadLook(fs))]);
		}
		var want = selected(), requestEpoch = glanceEpoch;
		if (box._path && box._path !== want && want) { clear(); }
		pending = true;
		var j;
		var snapshot = L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/5gmodem.sh', want ? ['peek', want] : ['peek']), '').then(function(out) {
			try { j = JSON.parse(out); } catch (e) {}
			if (requestEpoch !== glanceEpoch || !j || j.error || !j.iface || j.iface === '-' || Number(j.age) >= 30 ||
				(want && want !== j.path) || !visible() || want !== selected()) { return ''; }
			// There is no priority bar on secondary pages. Read the cached verdict
			// for this interface only, without starting an OpenWrt operator scan.
			return L.resolveDefault(fs.exec_direct('/usr/share/5gmodem/netpri.sh',
				L.env.desktop ? ['list'] : ['verdict', j.iface]), '');
		});
		return Promise.all([snapshot, appearance]).then(function(values) {
			if (requestEpoch !== glanceEpoch) { return; }
			pending = false;
			var links;
			try { links = JSON.parse(values[0]); } catch (e) {}
			if (!visible() || !host.isConnected || want !== selected() || !j || !j.path ||
				(want && want !== j.path) || j.error || String(j.onbus) === '0' || Number(j.age) >= 30) {
				clear();
				return;
			}
			box._path = j.path;
			paintGlance(box,j,links);
			if (!box.isConnected) {
				host.insertBefore(box, host.firstChild);
				if (entering) { viewMotion.reveal(host, box); }
			}
			entering = false;
			window.clearTimeout(expiry);
			expiry = window.setTimeout(clear, (30 - Math.max(0, Number(j.age) || 0)) * 1000);
		});
	}
	box.selectModem = function(next) {
		glanceEpoch++;
		path = next;
		pending = false;
		clear();
		update();
	};
	function sync() {
		if (!visible()) { clear(); }
		else if (!box.isConnected) { entering = true; update(); }
	}
	window.addEventListener('tg-design-change', sync);
	document.addEventListener('visibilitychange', function() { if (!document.hidden) { update(); } });
	// LuCI inserts the view after render returns. Avoid placing the card in
	// the loading placeholder that gets replaced during the same frame.
	box.ready = new Promise(function(resolve) {
		window.requestAnimationFrame(function() {
			if (reserve && visible() && host.isConnected && !box.isConnected) {
				placeholder();
			}
			update().then(resolve, function() { clear(); resolve(); });
		});
	});
	poll.add(update, 10);
}

function watchModems(bar, sig) {
	if (bar._watched) { return; }
	bar._watched = true;
	poll.add(function() {
		if (document.hidden || switching) { return Promise.resolve(); }
		var serial = switchSerial;
		return L.resolveDefault(fs.read(LIST_CACHE), '').then(function(txt) {
			var list = [];
			try { list = JSON.parse(txt || '[]') || []; } catch (e) { return; }
			if (!Array.isArray(list) || !list.length) { return; }

			var now = pathsSig(list);
			if (now === sig) { return; }
			if (bar.querySelector('.modemtab-input')) { return; }
			return loadModems().then(function(st) {
				if (serial !== switchSerial || switching) { return; }
				sig = now;
				var fresh = tabsBar(st.modems, st.active);
				if (bar.firstChild) { bar.replaceChild(fresh, bar.firstChild); }
				else { bar.appendChild(fresh); }
			});
		});
	}, 10);
}

function endRename(tab) {
	if (!tab) { return; }
	if (tab._renameOutside) {
		document.removeEventListener('mousedown', tab._renameOutside, true);
		tab._renameOutside = null;
	}
	tab.querySelectorAll('.modemtab-input, .modemtab-editctl').forEach(function(e) {
		e.parentNode && e.parentNode.removeChild(e);
	});
	var nameEl = tab.querySelector('.modemtab-name');
	var pen = tab.querySelector('.modemtab-edit');
	if (nameEl) { nameEl.style.display = ''; }
	if (pen) { pen.style.display = ''; }
}

function startRename(tab, m, current) {
	if (!tab || tab.querySelector('.modemtab-input')) { return; }
	var bar = tab.parentNode;
	if (bar) {
		bar.querySelectorAll('.modemtab').forEach(function(other) {
			if (other !== tab) { endRename(other); }
		});
	}
	var nameEl = tab.querySelector('.modemtab-name');
	var pen = tab.querySelector('.modemtab-edit');
	if (!nameEl) { return; }
	var inp = E('input', {
		'type': 'text',
		'class': 'modemtab-input',
		'value': (m && m.alias) ? String(m.alias) : String(current || ''),
		'placeholder': current,
		'maxlength': 32,
		'click': function(ev) { ev.stopPropagation(); },
		'keydown': function(ev) {
			if (ev.key === 'Enter') { ev.preventDefault(); save(); }
			if (ev.key === 'Escape') { ev.preventDefault(); endRename(tab); }
		}
	});
	var ok = E('span', { 'class': 'modemtab-edit modemtab-editctl', 'title': _('Save'),
		'click': function(ev) { ev.preventDefault(); ev.stopPropagation(); save(); } }, '✓');
	function save() {
		var v = String(inp.value || '').trim();
		inp.disabled = true;
		L.resolveDefault(fs.exec('/usr/share/5gmodem/modemswitch.sh',
			[ 'setalias', m.path, v ]), {}).then(function() {
			window.location.reload();
		});
	}
	nameEl.style.display = 'none';
	if (pen) { pen.style.display = 'none'; }
	tab.appendChild(inp);
	tab.appendChild(ok);
	tab._renameOutside = function(ev) {
		if (!tab.contains(ev.target)) { endRename(tab); }
	};
	document.addEventListener('mousedown', tab._renameOutside, true);
	inp.focus();
	inp.select();
}

function switchFailure(res) {
	if (!res || typeof res.code !== 'number') { return _('Could not switch the modem'); }
	var d = {};
	try { d = JSON.parse(String(res.stdout || '').trim() || '{}') || {}; } catch (e) {}
	if (d.error) {
		if (d.error === 'not a modem') { return _('The selected device is not a modem'); }
		if (d.error === 'no path') { return _('No modem selected'); }
		return _('Could not switch the modem') + ': ' + d.error;
	}
	if (res.code !== 0) {
		var t = String(res.stderr || '').trim();
		return _('Could not switch the modem') + (t ? ': ' + t : '');
	}
	return null;
}

function revertTabSwitch(row, prevPath) {
	try {
		if (prevPath) { window.sessionStorage.setItem('5gm-tab', prevPath); }
		else { window.sessionStorage.removeItem('5gm-tab'); }
	} catch (e) {}
	if (!row) { return; }
	row.querySelectorAll('.modemtab').forEach(function(b) {
		b.style.pointerEvents = '';
		if (b.getAttribute('data-path') === prevPath) { b.classList.add('active'); }
		else { b.classList.remove('active'); }
	});
}

// The card follows the click immediately. Serialize persistent writes so
// a slow switch cannot become the final active modem after a newer choice.
var switchSerial = 0, committedPath = '', switching = false;
function queueSwitch(row, previous, path, inplace) {
	var serial = ++switchSerial;
	if (!switching) { committedPath = previous; }
	switching = true;
	var wait = window.__5gmSwitchP || Promise.resolve();
	window.__5gmSwitchP = wait.then(function() {
		if (serial !== switchSerial) { return null; }
		return fs.exec('/usr/share/5gmodem/modemswitch.sh', [ 'switch', path ]);
	}).catch(function() { return {}; }).then(function(res) {
		var err = switchFailure(res);
		if (!err) { committedPath = path; }
		if (serial !== switchSerial) { return; }
		switching = false;
		if (!err) { return; }
		revertTabSwitch(row, committedPath);
		if (committedPath) { inplace(committedPath); }
		ui.addNotification(null, E('p', err), 'error');
	});
	inplace(path);
}

function tabsBar(modems, active) {
	tabsCacheSave(modems, active);
	var labels = dedupLabels(modems);
	var tabs = modems.map(function(m, i) {
		var isActive = (m.path === active);
		return E('button', {
			'class': 'btn cbi-button modemtab' + (isActive ? ' active' : ''),
			'data-path': m.path,
			'data-tooltip': (m.vidpid || '') + ' @ ' + (m.path || ''),
			'click': function(ev) {
				var path = ev.currentTarget.getAttribute('data-path');
				var card = ev.currentTarget, row = card.parentNode;
				var curActive = active;
				if (row) {
					var _a = row.querySelector('.modemtab.active');
					if (_a) { curActive = _a.getAttribute('data-path'); }
				}
				if (path === curActive || card.style.pointerEvents === 'none') { return; }
				if (row) {
					row.querySelectorAll('.modemtab.active').forEach(function(b) { b.classList.remove('active'); });
					row.querySelectorAll('.modemtab').forEach(function(b) { b.style.pointerEvents = 'none'; });
				}
				card.classList.add('active');
				try { window.sessionStorage.setItem('5gm-tab', path); } catch (e) {}
				var _inplace = window.__5gmInPlaceSwitch;
				if (typeof _inplace === 'function' && (document.getElementById('modemname') || document.querySelector('#view .tg-gps'))) {
					try {
						queueSwitch(row, curActive, path, function(next) {
							var host = document.getElementById('view');
							if (host && host._tgGlance) { host._tgGlance.selectModem(next); }
							_inplace(next);
						});
					}
					catch (e) { pageLeaveThenReload(); return; }
					if (row) { row.querySelectorAll('.modemtab').forEach(function(b) { b.style.pointerEvents = ''; }); }
				} else {
					var guard = window.setTimeout(function() { pageLeaveThenReload(); }, 12000);
					L.resolveDefault(fs.exec('/usr/share/5gmodem/modemswitch.sh', [ 'switch', path ]), {})
						.then(function(res) {
							var err = switchFailure(res);
							if (!err) { pageLeaveThenReload(); return; }
							window.clearTimeout(guard);
							revertTabSwitch(row, curActive);
							ui.addNotification(null, E('p', err), 'error');
						});
				}
			}
		}, [
			E('img', {
				'class': 'modemtab-ic',
				'src': tabIconSrc(m),
				'width': 16, 'height': 16, 'alt': '',
				'title': m.operator || ''
			}),
			E('span', { 'class': 'modemtab-name' + (m.alias ? ' tg-personal-only' : '') }, [ labels[i] ]),
			E('span', {
				'class': 'modemtab-edit',
				'title': _('Rename'),
				'click': function(ev) {
					ev.preventDefault();
					ev.stopPropagation();
					startRename(ev.currentTarget.parentNode, m, labels[i]);
				}
			}, '✎')
		]);
	});
	return E('div', { 'class': 'modemtabs-bar' }, tabs);
}

var _pageLeaving = false;
function pageLeaveThenReload() {
	if (_pageLeaving) { return; }
	_pageLeaving = true;
	var el = document.getElementById('view') || document.querySelector('.cbi-map, #maincontent');
	if (el) {
		el.classList.add('tgpage-leave');
		window.setTimeout(function() { el.classList.remove('tgpage-leave'); }, 1200);
	}
	window.setTimeout(function() { window.location.reload(); }, el ? 160 : 0);
}

function pageFadeIn() {
	var el = document.getElementById('view') || document.querySelector('.cbi-map, #maincontent');
	if (!el || el.classList.contains('tgpage-in')) { return; }
	el.classList.add('tgpage-in');
	window.setTimeout(function() { el.classList.remove('tgpage-in'); }, 400);
}

return baseclass.extend({
	API: 40304,
	stylesReady: toolbarStyles,
	templateSearch: templateSearch,

	serialLabel: function(m) {
		if (!m) return '';
		return E('span', {}, [
			m.modem || '',
			m.user_desc ? E('span', { 'class': 'tg-private-field' }, ' (' + m.user_desc + ')') : ''
		]);
	},
	renderBar: function() {
		pageFadeIn();
		return loadModems().then(function(st) {
			return E('div', { 'class': 'modembar' }, [ tabsBar(st.modems, st.active) ]);
		});
	},

	render: function() {
		return loadModems().then(function(st) {
			if (st.modems.length <= 1) { return null; }
			return E('div', { 'class': 'modembar' }, [ tabsBar(st.modems, st.active) ]);
		});
	},

	refreshEsimTab: function() { applyEsimTabVisibility(0); },
	refreshUssdTab: function() { applyUssdTabVisibility(); },
	refreshGpsTab: function() { return applyGpsTabVisibility(); },
	refreshGateTabs: function() { return applyGateTabs(); },
	// for pages without the modem bar: settings gates plus the remembered eSIM/USSD state, no modem calls
	refreshMenuTabs: function() {
		return applyGateTabs().then(function() {
			try {
				var k = esimSeenKey();
				esimHideRule(!(k !== ESIM_SEEN_BASE && localStorage.getItem(k) === '1'));
				var u = ussdSeenKey();
				ussdHideRule(u !== USSD_SEEN_BASE && localStorage.getItem(u) === '0');
			} catch (e) {}
			gpsSeenHide();
		});
	},

	paintGlance: paintGlance,
	attachGlance: attachGlance,
	// A long eSIM probe can occupy the same RPC queue as the cached summary.
	// Give the latter a head start, but never block the probe on a failed read.
	afterGlance: function(probe) {
		var host = document.getElementById('view');
		var box = host && host._tgGlance;
		if (!box) { return probe(); }
		if (!document.documentElement.classList.contains('tg-modern')) {
			return probe().finally(function() { if (box.finishProbe) { box.finishProbe(); } });
		}
		var timer;
		var limit = new Promise(function(resolve) { timer = window.setTimeout(resolve, 1200); });
		return Promise.race([box.ready, limit]).then(function() {
			window.clearTimeout(timer);
			return probe();
		}).finally(function() { if (box.finishProbe) { box.finishProbe(); } });
	},
	simpleView: simpleView,
	attach: function(opts) {
		if (!opts || !opts.network) { attachGlance(opts && opts.path, opts && opts.reserve); }
		window.setTimeout(function() {
			applyEsimTabVisibility(0);
			applyUssdTabVisibility();
			applyGpsTabVisibility();
		}, 1000);
		applyGateTabs();

		var bar = document.querySelector('.modembar');
		if (bar && !bar.classList.contains('modembar-loading')) { mountDesign(bar); return Promise.resolve(); }

		if (!bar) {
			bar = E('div', { 'class': 'modembar modembar-loading' }, [ ghostBar() ]);
		}
		mountDesign(bar);

		return loadModems().then(function(st) {
			bar.classList.remove('modembar-loading');
			var fresh = tabsBar(st.modems, st.active);
			if (bar.firstChild) { bar.replaceChild(fresh, bar.firstChild); }
			else { bar.appendChild(fresh); }
			watchModems(bar, pathsSig(st.modems));
		});
	},

	// kept empty for existing callers, see docs/subsystems/ui.md#busy-overlay
	_busyCss: function() {},

	setBusy: function(sel, msg, safetyMs, progressSec) {
		var block = document.querySelector(sel);
		if (!block) { return; }
		this._busyCss();
		var txt = msg || _('The modem is restarting…');
		var ov = document.getElementById('modem-busy-ov');
		var txtCls = progressSec ? '' : 'spinning';
		if (!ov) {
			block.style.position = 'relative';
			ov = E('div', { 'id': 'modem-busy-ov' }, [
				E('span', { 'id': 'modem-busy-txt', 'class': txtCls, 'style': 'font-weight:600;' }, txt)
			]);
			block.appendChild(ov);
		} else {
			ov.style.display = 'flex';
			var sp = ov.querySelector('#modem-busy-txt');
			if (sp) { sp.textContent = txt; sp.className = txtCls; }
		}
		var bar = document.getElementById('modem-busy-bar');
		if (this._busyBarTimer) { window.clearInterval(this._busyBarTimer); this._busyBarTimer = null; }
		if (progressSec) {
			if (!bar) {
				bar = E('div', { 'id': 'modem-busy-bar', 'class': 'cbi-progressbar',
					'title': '', 'style': 'width:70%;max-width:24em;margin-top:10px' }, E('div'));
				ov.appendChild(bar);
			}
			var t0 = Date.now(), inner = bar.firstElementChild;
			if (inner) {
				inner.style.width = '0%';
				this._busyBarTimer = window.setInterval(function() {
					var pc = Math.min(97, Math.round((Date.now() - t0) / (progressSec * 10)));
					inner.style.width = pc + '%';
				}, 500);
			}
		} else if (bar) {
			bar.remove();
		}
		if (this._busyTimer) { window.clearTimeout(this._busyTimer); }
		var self = this;
		this._busyTimer = window.setTimeout(function() { self.clearBusy(); }, safetyMs || 120000);
	},

	clearBusy: function() {
		if (this._busyTimer) { window.clearTimeout(this._busyTimer); this._busyTimer = null; }
		if (this._busyBarTimer) { window.clearInterval(this._busyBarTimer); this._busyBarTimer = null; }
		var ov = document.getElementById('modem-busy-ov');
		if (!ov) { return; }
		var inner = ov.querySelector('#modem-busy-bar > div');
		if (inner) {
			inner.style.width = '100%';
			window.setTimeout(function() { ov.remove(); }, 350);
		} else {
			ov.remove();
		}
	},
});
