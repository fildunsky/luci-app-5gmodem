"""Run the packaged ash profiles over the Linux transport with synthetic replies."""
from unittest import TestCase
from profile_runtime import run_profile


class ProfileReadback(TestCase):
    def test_numeric_sensor_fields_only_and_one_value_per_response(self):
        for sku, model in [('0306', 'EP06-A'), ('6004', 'EC200T'), ('6005', 'EC200A'), ('0125', 'EC25')]:
            for value, expected in [("37,255,255", "37"), ("-5,-7,-3,255,", "-3"),
                                    ("40\r\n+QTEMP: 41,42", "42"), ('"sensor90",255,,-127', None)]:
                with self.subTest(sku=sku, value=value):
                    result = run_profile('usb/2c7c' + sku,
                                         lambda c: '+QTEMP: ' + value if 'qtemp' in c.lower() else None,
                                         model=model)
                    self.assertEqual(result.get('mtemp'), expected and expected + ' &deg;C')

    def test_named_sensors_and_neighbor_band_labels(self):
        def query(command):
            if 'qtemp' in command.lower():
                return '+QTEMP: "tsens_tz_sensor90","-5"\r\n+QTEMP: "pa1",255'
            if 'neighbourcell' in command.lower():
                return ('+QENG: "neighbourcell inter","LTE",5100,10,-10,-92,-70\r\n'
                        '+QENG: "neighbourcell inter","LTE",66500,11,-11,-90,-71')
        row = run_profile('usb/2c7c0512', query, model='EM12')
        self.assertEqual(row.get('mtemp'), '-5 &deg;C')
        row = run_profile('usb/2c7c0306', query, model='EP06-A')
        self.assertEqual([v['band'] for v in row['neighbors']], ['12', '66'])

    def test_lte_table_is_specific_to_rm505q_ae(self):
        def bands(model):
            row = run_profile('usb/2c7c0800', lambda _: None, model=model, bands=True)
            return set(row['supported'].split())
        self.assertTrue({'7', '38'} <= bands('RM505Q-AE'))
        self.assertNotEqual(bands('RM505Q-AE'), bands('RG500Q-EA'))

    def test_multiple_pairs_truncated_reply_and_invalid_pci_are_never_written(self):
        for sku, model in [('0306', 'EP06-A'), ('0800', 'RG500Q-EA'), ('0620', 'EM160R-GL')]:
            for value, expected in [('2,1749,0,1850,503', 'multi 1749 0 1850 503 readonly'),
                                    ('2,1749,226', None), ('1,1749,504', None),
                                    ('2,1749,0,1850,504', None), ('0,1749,226', None)]:
                with self.subTest(sku=sku, value=value):
                    calls = []
                    def query(command):
                        calls.append(command)
                        return '+QNWLOCK: "common/4g",' + value
                    for action in ('get', 'off', 'cell 1300 0'):
                        result = run_profile('usb/2c7c'+sku, query, model=model, bands=True, cell=action)
                        self.assertEqual(result.get('celllock'), expected if action == 'get' else None)
                    self.assertEqual(set(calls), {'at+qnwlock="common/4g"'})

    def test_fm350_confirmation_is_per_reader_and_sensor(self):
        first, second = {}, {}
        def poll(temp, state, fallback=False):
            def query(c):
                if not fallback and c == 'AT+ETHERMAL?':
                    return '+ETHERMAL: 0,' + str(temp)
                if fallback and c == 'AT+GTSENRDTEMP=1':
                    return '+GTSENRDTEMP: 1,' + str(temp * 1000)
            return run_profile('usb/0e8d7127', query, model='FM350-GL', temperature=state).get('mtemp')
        for v in (55, 25, 86, 23):
            self.assertEqual(poll(v, first), '55.0 &deg;C')
        self.assertEqual(poll(21, second), '21.0 &deg;C')
        self.assertEqual(poll(24, first), '55.0 &deg;C')
        self.assertEqual(poll(25, first), '25.0 &deg;C')
        self.assertEqual(poll(62, first, True), '62.0 &deg;C')
