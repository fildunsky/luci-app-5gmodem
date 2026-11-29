/* The real LuCI controls keep their layout and handlers. GTK paints over their slots. */
(() => {
	const bridge = window.webkit?.messageHandlers?.desktopGpsControls;
	if (!bridge) return;

	const ids = new WeakMap();
	const selector = '.tg-gps button, .tg-gps input[type="checkbox"], .tg-gps select, ' +
		'.tg-gps [role="button"], .tg-gps .leaflet-bar a, .tg-gps .tg-gps-open a, #modal_overlay button';
	const icons = {
		'tg-gps-copy': 'edit-copy-symbolic',
		'tg-gps-layerbutton': 'view-list-symbolic',
		'tg-gps-layerclose': 'window-close-symbolic',
		'leaflet-control-zoom-in': 'zoom-in-symbolic',
		'leaflet-control-zoom-out': 'zoom-out-symbolic',
	};
	let next = 0, frame = 0, last = '', controls = new Map();

	function insideScrollClips(node, rect) {
		for (let parent = node.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
			const style = getComputedStyle(parent);
			const clips = value => value === 'auto' || value === 'scroll' || value === 'hidden' || value === 'clip';
			const clipX = clips(style.overflowX), clipY = clips(style.overflowY);
			if (!clipX && !clipY) continue;
			const bounds = parent.getBoundingClientRect();
			const left = bounds.left + parent.clientLeft, top = bounds.top + parent.clientTop;
			if (clipX && (rect.left < left - 1 || rect.right > left + parent.clientWidth + 1)) return false;
			if (clipY && (rect.top < top - 1 || rect.bottom > top + parent.clientHeight + 1)) return false;
		}
		return true;
	}

	function publish() {
		frame = 0;
		const visible = [];
		const references = new Map();
		for (const node of document.querySelectorAll(selector)) {
			if (node.getAttribute('aria-disabled') === 'true' && node.matches('.tg-gps-open a')) continue;
			node.setAttribute('data-desktop-gps-slot', '');
			const rect = node.getBoundingClientRect();
			if (!rect.width || !rect.height || rect.left < -1 || rect.top < -1 ||
				rect.right > innerWidth + 1 || rect.bottom > innerHeight + 1 || !insideScrollClips(node, rect)) continue;
			const target = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
			if (!target || (target !== node && !node.contains(target))) continue;
			if (!ids.has(node)) {
				ids.set(node, ++next);
				node.tabIndex = -1;
			}
			const id = ids.get(node);
			const check = node.matches('input');
			const select = node.matches('select');
			const title = node.getAttribute('aria-label') || node.title ||
				(check ? node.closest('label')?.textContent.trim() || '' : '');
			const name = node.textContent.trim();
			const icon = Object.keys(icons).find(key => node.classList.contains(key));
			let symbolic = icon ? icons[icon] : '';
			if (!symbolic && !name && node.matches('.tg-gps-ctl a, .tg-gps-ctl button')) {
				symbolic = node.hasAttribute('aria-pressed') ? 'find-location-symbolic' : 'edit-clear-symbolic';
			}
			const link = node.matches('.tg-gps-open a') ? node.href : '';
			const copy = node.classList.contains('tg-gps-copy')
				? document.querySelector('.tg-gps-coord > span')?.textContent.trim() : '';
			visible.push({
				id, type: check ? 'check' : select ? 'select' : 'button',
				rect: [rect.left, rect.top, rect.width, rect.height].map(Math.round),
				label: name, title, icon: symbolic, link, copy,
				mapButton: node.matches('.tg-gps .leaflet-bar a, .tg-gps .leaflet-bar button, .tg-gps-layerclose'),
				active: check ? node.checked : node.getAttribute('aria-pressed') === 'true' || node.classList.contains('tg-current'),
				expanded: node.getAttribute('aria-expanded'),
				enabled: !node.disabled && node.getAttribute('aria-disabled') !== 'true',
				value: select ? node.value : '',
				options: select ? Array.from(node.options, option => [option.value, option.textContent, option.disabled]) : [],
			});
			references.set(id, node);
		}
		controls = references;
		const payload = JSON.stringify({ width: innerWidth, height: innerHeight, controls: visible });
		if (payload !== last) {
			last = payload;
			bridge.postMessage(payload);
		}
	}

	function request() {
		if (!frame) frame = requestAnimationFrame(publish);
	}
	window.desktopGpsActivate = (id, value) => {
		const node = controls.get(id);
		if (!node || !node.isConnected || node.disabled || node.getAttribute('aria-disabled') === 'true') return;
		if (node.matches('select')) {
			node.value = value;
			node.dispatchEvent(new Event('change', { bubbles: true }));
		} else if (!node.matches('input') || node.checked !== value) {
			node.click();
		}
		request();
	};
	window.desktopGpsFocus = id => {
		const node = controls.get(id);
		if (node?.matches('select')) node.dispatchEvent(new Event('focus'));
	};
	window.addEventListener('scroll', request, true);
	window.addEventListener('resize', request);
	new MutationObserver(request).observe(document.body, {
		childList: true, subtree: true, characterData: true, attributes: true,
		attributeFilter: ['style', 'class', 'disabled', 'aria-pressed', 'aria-expanded', 'aria-disabled', 'href', 'checked'],
	});
	window.setInterval(request, 180); // Reposition during a CSS transition and after map tiles settle.
	request();
})();
