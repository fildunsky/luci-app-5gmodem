'use strict';
'require baseclass';
'require ui';

// A display preference, never a transformation of the modem or form data.
// All views load modemtabs before render. Install the mask synchronously,
// without waiting for CSS downloads, the first RPC or the first poll.
var key = '5gmodem.privacy.v1';
var root = document.documentElement;
var active = false;
var hints = new WeakMap();
var eye, row;
var hidden = _('Hide private data');
var reveal = _('Show private data');
var mask = [
	'.tg-personal-only', '.modemtab-ghost span', '.tg-sms-card', '.modemtab-input', '#phone', '#location', '#modemip', '#modemip6', '#apnline', '#cid', '#lac', '#tac', '#enbid',
	'#ca-table td[data-l="PCI"]', '#ca-table td:nth-child(4)', '#nb-table td[data-l="PCI"]', '#nb-locknote', '#celllock-cell', '#cell-trial',
	'#preout', '#pre', '.tg-private-field', '.tg-private-match',
	'.netpri-st .netpri-ip', '.netpri-ssclash .netpri-ip', '.tg-uplink .netpri-address',
	'.netpri-private-name',
	'.tg-modem-papn', '.tg-modem-pst a', '.tg-modem-zapn-cur',
	'.tg-modem-account', '#hw-sta-park-st', '.tg-modem-zapn-hint', '.tg-modem-zapn-st',
	'.tg-hist-tip', '.tg-stats-trname b', '.tg-stats-leg', '.tg-align-main', '.tg-align .tginfo-loc',
	'.tg-align table td:nth-child(2)', '.tg-align table td:nth-child(3)',
	'.tg-gps-mapsec:not(.tg-map-switch)', '.tg-esim-pinfo', '.tg-esim-sub', '#esim-meta', '#esim-hmain',
	'.esim-log', '.esim-note', '.tg-sms-head .tginfo-reg:not(.tg-sms-inbox)', '.tg-sms-item', '.tg-sms-who', '.tg-sms-av', '.tg-sms-bub',
	'.tg-sms-comp', '.tg-sms-stbox', '.tg-sms-log', '.tg-sms-alert', '.tg-sms-chip', '.tg-ussd-body', '.tg-ussd-codes',
	'.tg-at-in', '.tg-ussd-in', '.tg-at-term', '.tg-at-list', '.tg-at-danger-cmd', '.tg-btn-list', '.tg-btn-add', '.tg-btn-status',
	'#view pre', '#view .cbi-dropdown', '#view .cbi-dynlist', '#view [contenteditable=true]',
	'#view .alert-message', '.alert-message', '#view .web-private', '.tg-sms-menu', '#view a[href*=".5gmodem-usb"]'
].join(',');
var controls = 'input:not([type=hidden],[type=checkbox],[type=radio],[type=button],[type=submit],[type=range],#st-path.tg-stats-path,.tg-sms-search > input[type=search]),textarea,select';
var field = 'html.tg-private :is(' + mask + ')';
var inputBox = 'html.tg-private #view .cbi-value-field:has(> :is(' + controls + '))';
// Same radius, height and neutral tint as .tgm-skel-bar, without shimmer.
var bar = 'content:""!important;display:block!important;visibility:visible!important;position:absolute!important;'
	+ 'pointer-events:none!important;inset:50% auto auto 0!important;transform:translateY(-50%)!important;'
	+ 'width:min(100%,12em)!important;height:.82em!important;border-radius:.5em!important;'
	+ 'background:rgba(130,130,140,.25)!important;animation:none!important;transition:none!important;'
	+ 'padding:0!important;margin:0!important;border:none!important;box-shadow:none!important';
var css = document.createElement('style');
css.id = 'tg-privacy-style';
css.textContent = [
	'#tabmenu.tg-privacy-tabs{display:flex;flex-wrap:nowrap;align-items:center;gap:.4rem;width:100%;box-sizing:border-box;margin-bottom:.5rem}',
	'#tabmenu.tg-privacy-tabs > ul{margin-block:0!important;min-width:0}',
	'.tg-privacy-tabs > button.tg-privacy,.tg-privacy-slot{margin-inline-start:auto!important;flex:none;align-self:center;list-style:none}',
	'#top .web-bar > button.tg-privacy{margin-inline-start:auto;flex:none;width:40px}',
	'#top .web-bar > .tg-privacy + #menu-style{margin-inline-start:0}',
	'@media(max-width:1023px){#top .web-bar > .tg-privacy{grid-row:2;grid-column:3}#top .web-bar:has(.tg-privacy) > nav{grid-column:1/3}}',
	'html.tg-private .tg-map-live,html:not(.tg-private) .tg-map-demo{display:none!important}',
	'html.tg-private .tg-gps-coord:not(.tg-map-switch){visibility:hidden!important}',
	'.tg-gps-demo-badge{position:absolute;top:10px;right:10px;z-index:2;background:#203349;color:#fff;padding:4px 9px;border-radius:6px;font-size:12px;font-weight:600;pointer-events:none}',
	'button.tg-privacy-fallback{float:right;position:relative;z-index:2}',
	'button.tg-privacy{display:inline-flex;align-items:center;justify-content:center;cursor:pointer;width:2rem;height:2rem;padding:0;border:0;border-radius:50%;background:none;box-shadow:none;color:inherit;vertical-align:middle}',
	'button.tg-privacy:hover,button.tg-privacy:focus-visible,button.tg-privacy[aria-pressed=true]{background:rgba(100,135,170,.16);color:var(--primary-color,inherit)}',
	'button.tg-privacy svg{width:1.2rem;height:1.2rem;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}',
	'html.tg-privacy-away body{opacity:0!important;transition:none!important}',
	'html.tg-private #simtip,html.tg-private .cbi-tooltip,html.tg-private #tooltip{display:none!important}',
	// Preserve the original line boxes and intrinsic widths, even on live updates.
	// Zero specificity keeps existing absolute/sticky positioning intact.
	':where(html.tg-private) :where(' + mask + '){position:relative}',
	field + ',' + field + ' *,' + field + '::before,html.tg-private .modemtab-edit{visibility:hidden!important;pointer-events:none!important;user-select:none!important;transition:none!important}',
	field + '::after,' + inputBox + '::before{' + bar + '}',
	// A fixed Proton toast has no layout slot. Keep it masked without
	// projecting a placeholder over unrelated controls as the page scrolls.
	field + '.proton-alert-floating::after{display:none!important}',
	field + ' :is(' + mask + ')::after,' + field + ' .cbi-value-field::before{visibility:hidden!important}',
	// Text-sized fields follow their full box. Keep the cap for panels and form rows.
	'html.tg-private #view :is(#apnline,#phone,#location,#modemip,#modemip6,.tg-modem-papn,.tg-modem-zapn-cur,.netpri-st .netpri-ip,.netpri-ssclash .netpri-ip,.netpri-address,.netpri-private-name,span.tg-private-field,span.tg-personal-only)::after{width:100%!important}',
	field + ' .tg-country-flag{visibility:visible!important}',
	'html.tg-private #view :is(#modemip,#modemip6,.netpri-st .netpri-ip,.netpri-ssclash .netpri-ip,.netpri-address):has(.tg-country-flag)::after{left:1.6em!important;width:calc(100% - 1.6em)!important}',
	'html.tg-private :is(#view,#modal_overlay) :is(' + controls + '){visibility:hidden!important;pointer-events:none!important;transition:none!important}',
	// Keep the search affordance and placeholder. Only a typed query is private.
	'html.tg-private #view .tg-sms-search > input[type=search]:not(:placeholder-shown){color:transparent!important;-webkit-text-fill-color:transparent!important;text-shadow:none!important;caret-color:transparent!important;transition:none!important}',
	'html.tg-private #view .tg-sms-search > input::selection{color:transparent!important;background:transparent!important}',
	'html.tg-private #view .tg-sms-search:has(> input:not(:placeholder-shown))::after{' + bar + 'left:32px!important;width:min(8em,calc(100% - 60px))!important}',
	':where(' + inputBox + '){position:relative}',
	'html.tg-private #view :is(.tg-sms-bub,.tg-sms-item,.tg-ussd-body,.tg-at-term)::after{width:65%!important;left:8%!important}',
	'html.tg-private #modal_overlay .modal:not(.tg-sim-dialog){visibility:hidden!important}',
	'html.tg-private #modal_overlay .modal:not(.tg-sim-dialog) > :not(.tg-privacy-close){display:none!important}',
	'html.tg-private #modal_overlay .tg-privacy-close{visibility:visible!important}',
	'html:not(.tg-private) .tg-privacy-close{display:none!important}'
].join('\n');
document.head.appendChild(css);

function stored() {
	try { return window.localStorage.getItem(key) === '1'; }
	catch (e) { return true; }
}

// Catch addresses in mixed status lines as well as dedicated fields.
// Use CSS instead of rewriting textContent: renderers also read these nodes.
var sensitive = /(?:\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:[\da-f]{2}[:-]){5}[\da-f]{2}|(?:[\da-f]{0,4}:){2,7}:[\da-f]*|(?:[\da-f]{1,4}:){4,7}[\da-f]+|\d{10,}|\+\d[\d ()-]{8,}\d|\b(?:IMEI|IMSI|ICCID|MSISDN|EID|PCI|PSC|TAC|LAC|eNB|gNB|Cell ID)\s*[:=#]?\s*\d)/i;

function inspect(el) {
	if (!el || el.nodeType !== 1 || el === eye || el.matches('style,script,svg,option,button.tg-privacy')) return;
	var match = false;
	for (var child = el.firstChild; child; child = child.nextSibling) {
		if (child.nodeType === 3 && sensitive.test(child.nodeValue)) { match = true; break; }
	}
	if (el.classList.contains('tg-private-match') !== match)
		el.classList.toggle('tg-private-match', match);
	// A browser tooltip can outlive the element underneath it.
	['title', 'data-tooltip'].forEach(function(attr) {
		var value = el.getAttribute(attr);
		if (!value) return;
		var old = hints.get(el) || {};
		old[attr] = value;
		hints.set(el, old);
		el.setAttribute('data-tg-hint', '');
		el.removeAttribute(attr);
	});
}
function scan(node) {
	if (!node || node.nodeType !== 1) return;
	inspect(node);
	node.querySelectorAll('*').forEach(inspect);
}
function mount() {
	var view = document.getElementById('view');
	if (!view || !view.parentNode) return;
	var web = document.querySelector('#top .web-bar');
	var tabs = document.getElementById('tabmenu') || document.querySelector('#maincontent ul.cbi-tabmenu');
	var tools = document.querySelector('.tg-view-tools');
	if (tools) {
		if (tools.lastElementChild !== eye) tools.appendChild(eye);
	} else if (web) {
		var anchor = web.querySelector('#menu-style');
		if (eye.parentNode !== web || eye.nextElementSibling !== anchor) web.insertBefore(eye, anchor);
	} else if (tabs) {
		if (!tabs.classList.contains('tg-privacy-tabs')) tabs.classList.add('tg-privacy-tabs');
		if (tabs.matches('ul,ol')) {
			if (eye.parentNode !== row) row.appendChild(eye);
			if (tabs.lastElementChild !== row) tabs.appendChild(row);
		} else if (tabs.lastElementChild !== eye) tabs.appendChild(eye);
	} else if (eye.parentNode !== view.parentNode) {
		// Some themes have no tab container. Keep the control out of the page flow.
		view.parentNode.insertBefore(eye, view);
	}
	if (eye.parentNode !== row && row.parentNode) row.remove();
	if (eye.classList.contains('tg-privacy-fallback') !== !(tools || web || tabs))
		eye.classList.toggle('tg-privacy-fallback', !(tools || web || tabs));
	var dialog = document.querySelector('#modal_overlay .modal');
	if (active && dialog && !dialog.classList.contains('tg-sim-dialog') && !dialog.querySelector('.tg-privacy-close')) {
		var close = document.createElement('button');
		close.type = 'button';
		close.className = 'btn cbi-button tg-privacy-close';
		close.textContent = _('Private data hidden. Close');
		close.onclick = function() { ui.hideModal(); };
		dialog.appendChild(close);
	}
}
function setMode(on) {
	active = on;
	root.classList.toggle('tg-private', active);
	window.dispatchEvent(new Event('tg-privacy-change'));
	eye.setAttribute('aria-pressed', String(active));
	eye.title = active ? reveal : hidden;
	eye.setAttribute('aria-label', eye.title);
	eye.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24">' +
		(active ? '<path d="M3 3l18 18M9.6 5.3A11 11 0 0 1 12 5c6.5 0 10 7 10 7a19 19 0 0 1-3 4M6 6.7A18 18 0 0 0 2 12s3.5 7 10 7c1.8 0 3.4-.5 4.8-1.3M10 10a3 3 0 0 0 4 4"/>' :
			'<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>') + '</svg>';
	if (active) {
		if (window.speechSynthesis) window.speechSynthesis.cancel();
		scan(document.getElementById('maincontent') || document.getElementById('view'));
		document.querySelectorAll('#modal_overlay,.modembar').forEach(scan);
	} else {
		document.querySelectorAll('[data-tg-hint]').forEach(function(el) {
			var old = hints.get(el) || {};
			Object.keys(old).forEach(function(attr) { if (!el.hasAttribute(attr)) el.setAttribute(attr, old[attr]); });
			el.removeAttribute('data-tg-hint');
			hints.delete(el);
		});
		document.querySelectorAll('.tg-private-match').forEach(function(el) { el.classList.remove('tg-private-match'); });
	}
	mount();
}
eye = document.createElement('button');
eye.type = 'button';
eye.className = 'tg-privacy';
row = document.createElement('li');
row.className = 'tg-privacy-slot';
eye.onclick = function(event) {
	event.stopPropagation();
	var next = !active;
	try { window.localStorage.setItem(key, next ? '1' : '0'); } catch (e) {}
	setMode(next);
};
setMode(stored());
new MutationObserver(function(records) {
	var changed = false;
	records.forEach(function(r) {
		if (r.type === 'childList' || r.target === document.body) changed = true;
		if (!active) return;
		if (r.attributeName === 'class' && !r.target.classList.contains('tg-private-match') && (r.oldValue || '').indexOf('tg-private-match') === -1) return;
		var el = r.target.nodeType === 3 ? r.target.parentElement : r.target;
		if (!el || !el.closest || !el.closest('#maincontent,#view,#modal_overlay,.modembar')) return;
		inspect(el);
		if (r.type === 'childList') r.addedNodes.forEach(scan);
	});
	if (changed) mount();
}).observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeOldValue: true, attributeFilter: ['title', 'data-tooltip', 'class'] });
window.addEventListener('storage', function(e) {
	if (e.key === key || e.key === null) setMode(stored());
});
// Background tabs can have their storage event delayed until activation.
document.addEventListener('visibilitychange', function() {
	if (document.hidden) return;
	var next = stored();
	if (active !== next) setMode(next);
});
window.addEventListener('pagehide', function() { root.classList.add('tg-privacy-away'); });
window.addEventListener('pageshow', function() {
	setMode(stored());
	root.classList.remove('tg-privacy-away');
});
return baseclass.extend({ enabled: function() { return active; } });
