"""Network widget contracts. No live DNS, probes or system writes."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

import web_probes as probes
from web_widgets import BIN, Dashboard, Widgets, validate


class WidgetTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state = self.base / "state.json"
        self.widgets = Widgets(self.state, True)

    def test_speed_mode_upgrade_and_save(self):
        old = dict(self.widgets.config, widget_services='1', speedtest_url=probes.CLOUD)
        del old['speedtest_mode']
        self.state.write_text(json.dumps(old))
        widgets = Widgets(self.state, False)
        self.assertEqual(widgets.config, dict(old, speedtest_mode='full'))
        self.assertEqual(list(widgets.settings()['choices']['speedtest_mode']), ['full', 'quick'])
        widgets.settings(dict(old, speedtest_mode='quick'))
        widgets.settings(old)
        self.assertEqual(Widgets(self.state, True).config, dict(old, speedtest_mode='quick'))
        with self.assertRaises(ValueError):
            widgets.settings(dict(old, speedtest_mode='invalid'))
        self.assertEqual(widgets.config['speedtest_mode'], 'quick')

    @patch('web_widgets.probes', return_value=('down', 'up'))
    def test_full_default_snapshots_settings_and_stops(self, _discover):
        self.widgets.config['extip_enabled'] = '0'
        def measure(url, upload, stop, update, *, full):
            self.assertTrue(full)
            update(50_000_000, 2)
            result = self.widgets.speed('status')
            self.assertEqual((result['secs'], result['elapsed']), (15, 2))
            self.assertNotIn('byte_percent', result)
            self.widgets.speed('stop')
        with patch('web_widgets.Thread') as thread, patch('web_widgets.transfer', side_effect=measure) as test:
            self.widgets.speed('start')
            self.widgets.speed('start')
            thread.assert_called_once()
            self.assertEqual(self.widgets.speed('status')['secs'], 15)
            self.widgets.settings(dict(self.widgets.config, speedtest_mode='quick'))
            self.widgets.measure(*thread.call_args.kwargs['args'])
            test.assert_called_once()
            self.assertEqual(self.widgets.speed('status')['cancelled'], 1)
            self.widgets.speed('start')
            self.assertEqual(self.widgets.speed('status')['secs'], 12)

    def test_full_repeats_until_one_deadline_per_direction(self):
        # A fresh finite file every second, and a server accepting POSTs.
        for upload in (False, True):
            clock = [0]
            posted = []
            def connect(url, *, deadline):
                self.assertEqual(deadline, 15)
                client = Mock()
                reply = client.getresponse.return_value
                reply.__enter__ = Mock(return_value=reply)
                reply.__exit__ = Mock(return_value=False)
                reply.status = 200
                def send(data):
                    clock[0] += len(data) / 1048576
                    posted.append(len(data))
                client.send.side_effect = send
                def chunks():
                    reply.length = 32 * 65536
                    for _ in range(32):
                        clock[0] += 1 / 32
                        reply.length -= 65536
                        yield bytes(65536)
                    raise AssertionError('read beyond a completed HTTP response')
                reply.read1.side_effect = chunks()
                return client, '/'
            with patch('web_probes.connection', side_effect=connect) as conn, \
                    patch('web_probes.monotonic', side_effect=lambda: clock[0]):
                result = probes.transfer('test', upload, Event(), Mock(), full=True)
                self.assertEqual(result, 8.4 if upload else 16.8)
                self.assertEqual(clock[0], 15)
                self.assertGreater(conn.call_count, 1)
                if upload:
                    self.assertGreater(sum(posted), probes.UPLOAD)

    def test_full_rejects_empty_response_and_unconfirmed_post(self):
        for upload, code in ((False, 200), (True, 413)):
            client = Mock()
            reply = client.getresponse.return_value
            reply.__enter__ = Mock(return_value=reply)
            reply.__exit__ = Mock(return_value=False)
            reply.status = code
            reply.read1.return_value = b''
            with patch('web_probes.connection', return_value=(client, '/')) as conn:
                self.assertIsNone(probes.transfer('test', upload, Event(), Mock(), full=True))
                conn.assert_called_once()
                client.close.assert_called_once()

    def test_widget_background_upgrade(self):
        self.assertEqual(self.widgets.config['netpri_rank'], 'icon')
        original = dict(self.widgets.config, widget_speedtest='0')
        del original['netpri_rank']
        self.state.write_text(json.dumps(original))
        widget = Widgets(self.state, True)
        self.assertEqual(widget.config, dict(original, netpri_rank='icon'))
        for value in ('0', '1', 'icon'):
            widget.settings(dict(original, netpri_rank=value))
            for stick in (False, True):
                loaded = Widgets(self.state, stick)
                self.assertEqual(loaded.merge({'main': {}})['main']['netpri_rank'], value)
        with self.assertRaises(ValueError):
            widget.settings(dict(original, netpri_rank='unknown'))

    def test_alignment_is_opt_in_and_upgrade_preserves_other_choices(self):
        saved = dict(self.widgets.config, widget_speedtest='0', netpri_rank='icon')
        del saved['align_enabled']
        self.state.write_text(json.dumps(saved))
        for stick in (False, True):
            widget = Widgets(self.state, stick)
            self.assertEqual(widget.config, dict(saved, align_enabled='0'))
            widget.settings(dict(saved, align_enabled='1'))
            loaded = Widgets(self.state, stick)
            self.assertEqual(loaded.merge({'main': {}})['main']['align_enabled'], '1')
            self.assertEqual(loaded.config, dict(saved, align_enabled='1'))
            with self.assertRaises(ValueError):
                widget.settings(dict(saved, align_enabled='yes'))
            loaded.settings(dict(saved, align_enabled='0'))

    def test_roundtrip(self):
        changes = deepcopy(self.widgets.config)
        changes.update(widget_status="0", extip_ttl="60", pings=[dict(host="example.org", mode="30")])
        self.widgets.settings(changes)
        self.assertEqual(Widgets(self.state, True).config, changes)
        with self.assertRaises(ValueError):
            self.widgets.check("example.org")
        with self.assertRaises(ValueError):
            self.widgets.settings({**changes, "speedtest_up_url": "file:///example"})
        self.assertEqual(Widgets(self.state, True).config, changes)
        self.assertEqual(self.state.stat().st_mode & 0o077, 0)
        for host in ("example.org:25", "test\n.com", "example..org", "user@example.org", "localhost"):
            with self.assertRaises(ValueError):
                validate({**changes, "pings": [dict(host=host, mode="click")]})

    def test_uci_overlay_keeps_active_modem(self):
        inner = Mock()
        source = {"main": {"active_modem": "sample"}, "old": {".type": "pingwidget"}}
        inner.uci.return_value = {"values": source}
        api = Dashboard(inner, self.widgets)
        row = api.uci("get", {"config": "5gmodem"})["values"]
        self.assertEqual(row["main"]["active_modem"], "sample")
        self.assertNotIn("old", row)
        self.assertIn("old", source)
        self.assertEqual(len([s for s in row if s.startswith("web_ping_")]), 3)
        self.assertEqual(api.exec(BIN+"extip.sh", ["get", "unrelated"]), {})
        inner.exec.return_value = dict(iface="usb0")
        api.exec(BIN+"5gmodem.sh", ["peek"])
        inner.peer_location.return_value = dict(cc="ZZ")
        self.assertEqual(api.exec(BIN+"extip.sh", ["get", "usb0"]), dict(cc="ZZ"))
        self.widgets.config["extip_enabled"] = "0"
        self.assertEqual(api.exec(BIN+"extip.sh", ["get", "usb0"]), {})
        inner.peer_location.assert_called_once_with("usb0")

    def test_background_history_uses_saved_layouts_and_actual_results(self):
        w = self.widgets
        layout = self.base / 'widget-layouts.json'
        cfg = dict(w.config, pings=[dict(host='test.invalid', mode='30'), dict(host='manual.invalid', mode='click')])
        w.settings(cfg)
        with patch.object(w.links, 'sample'), patch('web_widgets.monotonic', return_value=800) as now, \
                patch('web_widgets._default_routes', return_value=((), ())), \
                patch('web_widgets.ping', return_value={'ok':1,'ms':12}) as probe:
            w.background(layout)
            layout.write_text(json.dumps({'pro':'1:time=4', 'phonepro':'2:auto'}))
            w.background(layout)
            probe.assert_not_called()
            layout.write_text(json.dumps({'pro':'1:time=4', 'phonepro':'2:timeline=16'}))

            def finish():
                with w.lock:
                    workers = list(w.pending.values())
                for worker in workers:
                    worker.join(1)

            w.background(layout)
            finish()
            w.background(layout)
            self.assertEqual(w.check('test.invalid')['sample'], 800)
            self.assertEqual(w.check('test.invalid')['ms'], 12)
            probe.assert_called_once_with('test.invalid')
            now.return_value = 830
            w.background(layout)
            self.assertEqual(probe.call_count, 1, 'visible page owns the next probe')
            now.return_value = 840
            probe.return_value = {'ok':0, 'ms':None}
            w.background(layout)
            finish()
            self.assertEqual(probe.call_count, 2)
            rows = Dashboard(Mock(),w).exec(BIN+'stats.sh',['connections'])
            self.assertEqual(rows['pings'], [('test.invalid',800,12),('test.invalid',840,-1)])
            now.return_value = 1400
            self.assertEqual(w.connections()['pings'], [('test.invalid',840,-1)])
            w.settings(dict(cfg,widget_status='0'))
            w.background(layout)
            self.assertEqual(probe.call_count, 2)
            self.assertEqual(w.connections()['pings'], [])

    def test_first_visit_after_eleven_minutes_without_a_browser(self):
        from luci_host import widget_layouts
        layout = self.base / 'widget-layouts.json'
        widget_layouts(layout, ['pro', '0', 'timeline=16,checks=8'])
        w = Widgets(self.state, False)
        hosts = [('slow.invalid', '60'), ('quick.invalid', '30'), ('manual.invalid', 'click')]
        w.settings(dict(w.config, pings=[dict(host=h, mode=m) for h, m in hosts]))
        with patch('web_widgets.monotonic') as clock, patch('uplink_health.monotonic') as link_clock, \
                patch('web_widgets.ping', return_value={'ok': 1, 'ms': 12}), \
                patch('web_widgets._default_routes', return_value=((), ())), patch.object(w.links, 'routes') as routes:
            for now in range(1000, 1661, 10):
                clock.return_value = link_clock.return_value = now
                routes.return_value = {'uplinka' if now < 1420 else 'uplinkb': (4, 100)}
                w.links.sample([])
                w.background(layout)
                with w.lock:
                    workers = list(w.pending.values())
                for worker in workers:
                    worker.join(1)
            data = Dashboard(None, w).exec(BIN + 'stats.sh', ['connections'])
        self.assertCountEqual(data['pings'], [(h, t, 12) for h, period in hosts[:2]
                                              for t in range(1660, 1060, -int(period))])
        self.assertEqual([r[0] for r in data['links']['events']], [1000, 1420])

    def test_ping_cache_coalesces(self):
        ready, done = Event(), Event()
        host = self.widgets.config['pings'][0]['host']
        def ping(_):
            ready.set()
            done.wait(2)
            return {"ok": 1, "ms": 5}
        with patch("web_widgets.ping", side_effect=ping) as check:
            self.assertTrue(self.widgets.check(host)['busy'])
            self.assertTrue(ready.wait(1))
            self.assertTrue(self.widgets.check(host)['pending'])
            worker = self.widgets.pending[("ping", host, self.widgets.ping_epoch)]
            done.set()
            worker.join(1)
            self.assertEqual(self.widgets.check(host)['ms'], 5)
            check.assert_called_once_with(host)

    def test_ping_cache_tracks_handover_return_and_replacement(self):
        host = self.widgets.config['pings'][0]['host']
        ready, done = Event(), Event()

        def run(_):
            if not ready.is_set():
                ready.set()
                done.wait(3)
                return {'ok': 1, 'ms': 11}
            return {'ok': 1, 'ms': 42}

        with patch('web_widgets.ping', side_effect=run) as check, \
                patch('web_widgets._default_routes', return_value=(('wifi',), ())) as routes:
            self.assertTrue(self.widgets.check(host)['pending'])
            self.assertTrue(ready.wait(1))
            old = self.widgets.pending[('ping', host, self.widgets.ping_epoch)]
            for device in ('mobile', 'wifi', 'replaced'):
                if device == 'replaced':
                    self.widgets.update_modems([{'id': 'new', 'connection': {'interface': 'test0'}}])
                else:
                    routes.return_value = ((device,), ())
                self.assertTrue(self.widgets.check(host)['pending'])
                with self.widgets.lock:
                    worker = self.widgets.pending.get(('ping', host, self.widgets.ping_epoch))
                if worker:
                    worker.join(1)
                self.assertEqual(self.widgets.check(host)['ms'], 42)
            done.set()
            old.join(1)
            self.assertEqual(self.widgets.check(host)['ms'], 42)
            self.assertEqual(check.call_count, 4)

    def test_external_ip_cache_tracks_late_ipv6_on_one_interface(self):
        route = '0' * 32 + ' 00 ' + '0' * 32 + ' 00 ' + '0' * 32 + ' 00000384 00000001 00000000 00000001 '
        with patch.object(Path, 'read_text', return_value=route + 'wwan9') as read:
            self.assertFalse(probes.ipv6_routes('wwan8'))
            expected = probes.ipv6_routes('wwan9')
            self.assertTrue(expected)
            read.return_value = route.replace('00000001', '00000002') + 'wwan9'
            self.assertEqual(probes.ipv6_routes('wwan9'), expected)
        with patch('web_widgets.ipv4', return_value='192.0.2.1'), patch.object(Path, 'read_text', return_value=''), \
                patch('web_widgets.ipv6_routes', return_value=()) as routes, \
                patch('web_widgets.external', return_value={'ip': '192.0.2.1'}) as lookup:
            self.assertNotIn('ip6', self.widgets.location('wwan9'))
            routes.return_value = expected
            self.assertEqual(self.widgets.location('wwan9', cached_only=True), {})
            lookup.return_value = {'ip': '192.0.2.1', 'ip6': '2001:db8::1'}
            self.assertEqual(self.widgets.location('wwan9')['ip6'], '2001:db8::1')
            self.assertEqual(self.widgets.location('wwan9')['ip6'], '2001:db8::1')
            self.assertEqual(lookup.call_count, 2)

    @patch('web_widgets.if_nametoindex', return_value=7)
    @patch('web_widgets.ipv4', return_value='192.0.2.1/24')
    @patch('web_widgets.ipv6_routes', return_value=())
    @patch.object(Path, 'read_text', return_value='')
    @patch('web_widgets.external')
    def test_external_ip_tracks_usb_owner(self, lookup, read, routes, local, index):
        old = dict(ip='198.51.100.1', ip6='2001:db8::1', cc='AA', cc6='BB')
        new = dict(ip='203.0.113.2', cc='CC')
        modem = dict(id='sample-a', connection=dict(interface='usb0'), state='connected')
        other = dict(id='sample-b', connection=dict(interface='usb1'))
        self.widgets.update_modems([modem, other])
        inner = Mock(spec=['exec'])
        inner.exec.return_value = dict(iface='usb0')
        dash = Dashboard(inner, self.widgets)
        sample = lambda: dash.exec(BIN + '5gmodem.sh', ['cached'])['ip_revision']
        revision = sample()
        lookup.return_value = old
        for scope in ('usb0', 'usb1', None):
            self.assertEqual(self.widgets.location(scope), old)
        self.widgets.update_modems([other, dict(modem, signal=43)])
        self.assertEqual(sample(), revision)
        self.assertEqual(self.widgets.location('usb0'), old)
        self.assertEqual(lookup.call_count, 3)

        # Replacement between polls, with identical IPv4 and route table.
        replacement = dict(modem, id='sample-c')
        self.widgets.update_modems([other, replacement])
        self.assertNotEqual(sample(), revision)
        self.assertEqual(self.widgets.location('usb0', cached_only=True), {})
        self.assertEqual(self.widgets.location(cached_only=True), {})
        self.assertEqual(self.widgets.location('usb1', cached_only=True), old)
        lookup.return_value = new
        self.assertEqual(dash.exec(BIN + 'extip.sh', ['get', 'usb0']), new)
        self.widgets.update_modems([other])
        self.assertEqual(dash.exec(BIN + 'extip.sh', ['get', 'usb0']), {})
        self.assertEqual(lookup.call_count, 4)
        self.widgets.update_modems([other, replacement])
        self.assertEqual(self.widgets.location('usb0', cached_only=True), {})
        self.assertEqual(self.widgets.location('usb0'), new)
        index.return_value = 8
        self.widgets.update_modems([other, replacement])
        self.assertEqual(self.widgets.location('usb0', cached_only=True), {})
        self.assertEqual(self.widgets.location('usb0'), new)
        self.widgets.update_modems([other, dict(replacement, state='disconnected')])
        self.assertEqual(self.widgets.location('usb0', cached_only=True), {})

    @patch('web_widgets.ipv4', return_value='192.0.2.1/24')
    @patch('web_widgets.ipv6_routes', return_value=())
    @patch.object(Path, 'read_text', return_value='')
    @patch('web_widgets.external')
    def test_missing_address_discards_previous_result(self, lookup, read, routes, local):
        lookup.side_effect = [dict(ip='198.51.100.1'), dict(ip='203.0.113.2')]
        self.assertEqual(self.widgets.location('usb0')['ip'], '198.51.100.1')
        local.side_effect = OSError('gone')
        self.assertEqual(self.widgets.location('usb0'), {})
        local.side_effect = None
        self.assertEqual(self.widgets.location('usb0')['ip'], '203.0.113.2')

    @patch('web_widgets.ipv4', return_value='192.0.2.1/24')
    @patch('web_widgets.ipv6_routes', return_value=())
    @patch.object(Path, 'read_text', return_value='')
    def test_late_external_ip_cannot_overwrite_replacement(self, *_):
        started, release = Event(), Event()
        modem = dict(id='sample-a', connection=dict(interface='usb0'))
        self.widgets.update_modems([modem])
        def delayed(*args):
            if not started.is_set():
                started.set()
                release.wait(4)
                return dict(ip='198.51.100.1')
            return dict(ip='203.0.113.2')
        result = []
        with patch('web_widgets.external', side_effect=delayed):
            caller = Thread(target=lambda: result.append(self.widgets.location('usb0')))
            caller.start()
            try:
                self.assertTrue(started.wait(1))
                worker = next(iter(self.widgets.pending.values()))
                self.widgets.update_modems([dict(modem, id='sample-b')])
                self.assertEqual(self.widgets.location('usb0'), dict(ip='203.0.113.2'))
            finally:
                release.set()
                caller.join(2)
            worker.join(2)
        self.assertEqual(result, [{}])
        self.assertEqual(self.widgets.location('usb0', cached_only=True), dict(ip='203.0.113.2'))
        self.assertEqual(len(self.widgets.cache), 1)

    def test_local_country_edges(self):
        (self.base / 'geoip').write_text('# table\n100,120,AA\n129,200,BB\n201,203,??\n')
        (self.base / 'geoip6').write_text('2001:db8::,2001:db8::ff,CC\n')
        for ip, cc in [(99, ''), (100, 'AA'), (120, 'AA'), (121, ''), (129, 'BB'),
                       (200, 'BB'), (201, ''), (220, ''), ('2001:db8::1', 'CC')]:
            self.assertEqual(probes.local_country(ip, self.base), cc)

    def test_country_follows_the_external_address_family_and_link(self):
        cfg = dict(self.widgets.config, extip_cc_url='https://api.country.is/{ip}')
        with patch('web_probes.public', side_effect=lambda ip: ip), \
                patch('web_probes.ipv6_routes', return_value=()) as routes, \
                patch('web_probes.fetch', side_effect=[b'{"ip":"192.0.2.1","country":"AA"}',
                       b'{"ip":"192.0.2.1","country":"AA"}', b'2001:db8::1', b'{"country":"BB"}']) as request:
            self.assertNotIn('ip6', probes.external(cfg, 'usb0'))
            self.assertEqual(request.call_count, 1)
            routes.return_value = ('usb0',)
            result = probes.external(cfg, 'usb0')
            self.assertEqual((result['cc'], result['cc6']), ('AA', 'BB'))
            request.assert_called_with('https://api.country.is/2001:db8::1', bind='usb0')

    def test_no_private_targets_or_invented_flags(self):
        for addr in ('127.0.0.1', '::1', '0.0.0.0', '192.0.2.1', '224.0.0.1', '169.254.1.1'):
            with self.assertRaises(ValueError):
                probes.public(addr)
        with patch('web_probes.public', side_effect=lambda ip: ip), patch('web_probes.fetch', side_effect=[
                b'"192.0.2.1"', OSError(), OSError()]), patch('web_probes.Path.read_text', return_value=''):
            row = probes.external({**self.widgets.config, 'extip_cc_url': 'https://api.country.is/{ip}'})
            self.assertEqual((row['ip'],row['cc']), ('192.0.2.1', ''))
            self.assertEqual(probes.parse_location(b'{"ip":"192.0.2.2","country":"zz"}'), ('192.0.2.2', 'ZZ'))
        self.assertEqual(probes.parse_location(b'unknown', True), '')

    @patch('web_widgets.transfer', side_effect=[11, 3])
    @patch('web_widgets.probes', return_value=('probe1', 'probe2'))
    def test_separate_sources_and_stop(self, discover, transfer):
        cfg = self.widgets.config
        cfg['speedtest_up_url'] = 'https://speed.cloudflare.com/__up'
        cfg['extip_enabled'] = '0'
        self.widgets.measure(cfg)
        self.assertEqual([c.args[:2] for c in transfer.call_args_list],
                         [('probe1', False), (cfg['speedtest_up_url'], True)])
        self.assertEqual(self.widgets.speed('status')['up_mbps'], 3)
        self.widgets.speed('stop')
        self.widgets.measure(cfg)
        self.assertEqual(transfer.call_count, 2)
        self.assertEqual(self.widgets.speed('status')['cancelled'], 1)

    @patch('web_widgets.probes', return_value=('sample-down', 'sample-up'))
    def test_fast_measurement_reaches_byte_limits_before_timeout(self, _discover):
        samples = []
        def measure(_url, upload, _stop, report, *, full):
            self.assertFalse(full)
            self.assertEqual(self.widgets.speed("status")["secs"], 12)
            limit = probes.UPLOAD if upload else probes.LIMIT
            for size in (limit // 2, limit):
                report(size, size / limit)
                status = self.widgets.speed('status')
                samples.append((status['phase'], status['byte_percent']))
            return limit * 8 / 1e6

        self.widgets.config['extip_enabled'] = '0'
        self.widgets.config['speedtest_mode'] = 'quick'
        with patch('web_widgets.transfer', side_effect=measure), patch('web_widgets.Thread') as thread:
            results = []
            for _ in range(2):
                self.widgets.speed('start')
                self.widgets.measure(self.widgets.config)
                results.append(self.widgets.speed('status'))
            self.assertEqual(thread.call_count, 2)
        self.assertEqual(samples, [('down', 50), ('down', 100), ('up', 50), ('up', 100)] * 2)
        self.assertEqual((results[0]['down_mbps'], results[0]['up_mbps']), (200, 32))
        self.assertNotEqual(results[0]['run'], results[1]['run'])

    @patch('web_widgets.probes', return_value=('sample-down', 'sample-up'))
    def test_partial_measurement_and_both_phases_failed(self, _discover):
        self.widgets.config['extip_enabled'] = '0'
        for down, up, ok in [(40, None, 1), (None, 5, 1), (None, None, 0)]:
            with patch('web_widgets.transfer', side_effect=[down, up]):
                self.widgets.measure(self.widgets.config)
            status = self.widgets.speed('status')
            self.assertEqual(status['ok'], ok)
            self.assertEqual('up_error' in status, up is None)

    def test_server_rejecting_upload_never_counts(self):
        client = Mock()
        client.getresponse.return_value.__enter__ = Mock(return_value=Mock(status=413))
        client.getresponse.return_value.__exit__ = Mock(return_value=False)
        with patch('web_probes.connection', return_value=(client, '/')), patch('web_probes.UPLOAD', 16):
            self.assertIsNone(probes.transfer('test', True, Event(), Mock()))
            client.close.assert_called_once()

    def test_fast_transfers_stop_at_bytes_without_waiting_for_timeout(self):
        # A local, deterministic stream at 200 Mbps down and 32 Mbps up.
        for upload, limit, rate in ((False, 25_000_000, 200), (True, 4_000_000, 32)):
            client = Mock()
            reply = client.getresponse.return_value
            reply.__enter__ = Mock(return_value=reply)
            reply.__exit__ = Mock(return_value=False)
            reply.status = 200
            sent = 0
            def chunk(n):
                nonlocal sent
                sent += n
                self.assertLessEqual(sent, limit)
                return bytes(n)
            reply.read1.side_effect = chunk
            client.send.side_effect = lambda data: chunk(len(data))
            report = Mock()
            with patch('web_probes.connection', return_value=(client, '/')), \
                    patch('web_probes.monotonic', side_effect=lambda: sent / limit):
                self.assertEqual(probes.transfer('test', upload, Event(), report), rate)
            report.assert_called_with(limit, 1)
            self.assertEqual(sent, limit)
            client.close.assert_called_once()


class PanelSettings(unittest.TestCase):
    def test_linux_ssclash_address_and_port(self):
        from service_cards import panel_config
        self.assertEqual(panel_config("addr=localhost:9091\n"), {"port": 9091, "scheme": "http"})
        config = 'export SSCLASH_ADDR="[::1]:10001"\nSSCLASH_TLS_CERT=example.pem\n'
        self.assertEqual(panel_config(config), {"port": 10001, "scheme": "https"})
        for value in ("0", "99999", "9091/extra", "text"):
            self.assertEqual(panel_config("addr=localhost:" + value), {})

    def test_disabled_service_does_not_run_status(self):
        from service_cards import service_status
        from unittest.mock import patch
        with patch("service_cards.run") as invoke:
            self.assertEqual(service_status("ssclash", []), {"svc": {}})
            invoke.assert_not_called()
