'use strict';
'require baseclass';

var OSM_TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
var OSM_ATT = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
// Ready map styles. u: tile address; z: deepest zoom; nz: deepest zoom the server has tiles for
// (deeper ones are the last level stretched: OpenTopoMap draws 16+ on demand and often times out); inv: a light map, darkened by a CSS filter
// in a dark interface; crs 3395: Yandex tiles are cut in the elliptical Mercator projection, on
// the usual one the position would sit hundreds of metres off.
var MAPS = [
	{ k: 'osm', n: 'OpenStreetMap', u: OSM_TILES, z: 19, inv: 1, a: OSM_ATT },
	{ k: 'osm-hot', n: 'OpenStreetMap HOT', u: 'https://a.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png', z: 19, inv: 1, a: OSM_ATT + ', HOT' },
	{ k: 'topo', n: 'OpenTopoMap', u: 'https://a.tile.opentopomap.org/{z}/{x}/{y}.png', z: 19, nz: 15, inv: 1, a: OSM_ATT + ', SRTM | &copy; OpenTopoMap (CC-BY-SA)' },
	{ k: 'esri-street', n: 'Esri Streets', u: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', z: 19, inv: 1, a: 'Tiles &copy; Esri' },
	{ k: 'esri-sat', n: 'Esri Satellite', u: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', z: 19, a: 'Tiles &copy; Esri, Maxar, Earthstar Geographics' },
	{ k: 'yandex', n: 'Yandex', u: 'https://core-renderer-tiles.maps.yandex.net/tiles?l=map&x={x}&y={y}&z={z}&scale=1&lang=ru_RU', z: 19, inv: 1, crs: 3395, a: '&copy; Yandex' },
	{ k: 'yandex-dark', n: 'Yandex Dark', u: 'https://core-renderer-tiles.maps.yandex.net/tiles?l=map&theme=dark&x={x}&y={y}&z={z}&scale=1&lang=ru_RU', z: 19, crs: 3395, a: '&copy; Yandex' },
	{ k: 'yandex-sat', n: 'Yandex Satellite', u: 'https://core-sat.maps.yandex.net/tiles?l=sat&x={x}&y={y}&z={z}&scale=1&lang=ru_RU', z: 19, crs: 3395, a: '&copy; Yandex' }
];
function mapByKey(k) {
	for (var i = 0; i < MAPS.length; i++) { if (MAPS[i].k === k) { return MAPS[i]; } }
	return null;
}
var OPENFREEMAP_ATT = '<a href="https://openfreemap.org/" target="_blank" rel="noopener">OpenFreeMap</a> &copy; <a href="https://openmaptiles.org/" target="_blank" rel="noopener">OpenMapTiles</a> ' + OSM_ATT;
[ 'liberty', 'positron', 'bright', 'dark' ].forEach(function(style) {
	MAPS.push({ k: 'ofm-' + style, n: 'OpenFreeMap ' + style.charAt(0).toUpperCase() + style.slice(1),
		u: 'https://tiles.openfreemap.org/styles/' + style, vector: true, z: 20, a: OPENFREEMAP_ATT });
});

function preference(setting) {
	// gps_tiles: a style key from MAPS, or an https address template of your own (the older form)
	var tilesCfg = setting || 'osm';
	var customMap = null;
	if (!mapByKey(tilesCfg)) {
		if (/^https:\/\/[^\s"'<>]+\{z\}[^\s"'<>]*$/.test(tilesCfg) && tilesCfg !== OSM_TILES) {
			customMap = { k: 'custom', n: (tilesCfg.match(/^https:\/\/([^\/:]+)/) || [ '', tilesCfg ])[1], u: tilesCfg, z: 19, inv: 1, a: '' };
		}
		tilesCfg = customMap ? 'custom' : 'osm';
	}
	var styleOf = function(k) { return (k === 'custom' && customMap) ? customMap : (mapByKey(k) || MAPS[0]); };
	// the style picked on the map is remembered in this browser and wins over the setting
	var mapKey = tilesCfg;
	try { var _mk = window.localStorage.getItem('5gmodem.gps.map'); if (_mk && (mapByKey(_mk) || (_mk === 'custom' && customMap))) { mapKey = _mk; } } catch (e) {}
	return { key:mapKey, custom:customMap, styleOf:styleOf };
}

return baseclass.extend({ maps:MAPS, preference:preference });
