"""Contract between Linux transports and the shared SIM tooltip."""
import unittest
from unittest.mock import Mock, patch

from android_details import device_details
from connection import NetworkError
from diagnostics import diagnostic
from direct_radio import Radio
from luci_adapter import metrics
from modem import BUS_NAME, MODEM, THREE_GPP, ModemManager
from openstick import OpenStick
from profile_probes import radio_snapshot
from test_direct_link import Fake, QMI
from test_linux_diagnostics import example, OBJECT
from test_web import FakePanel

IDS = dict(imei='000000000000000', imsi='123456789012345', iccid='0' * 20)
CARD = dict(IDS, phone='+00000000000')


class IdentityTests(unittest.TestCase):
    def assert_card(self, row):
        self.assertEqual({k: row.get(k) for k in CARD}, CARD)

    def test_partial_mm_sim_and_3gpp_identifier(self):
        manager = ModemManager.__new__(ModemManager)
        manager.polling_paths, manager.setup_attempted = set(), set()
        sim = '/org/freedesktop/ModemManager1/SIM/1'
        manager.objects = Mock(return_value={
            OBJECT: {MODEM: dict(State=8, Sim=sim, OwnNumbers=[CARD['phone']], Model='Test'),
                     THREE_GPP: dict(Imei=IDS['imei'])},
            sim: {BUS_NAME + '.Sim': dict(Imsi=IDS['imsi'])}
        })
        manager.properties = Mock(return_value=dict(SimIdentifier=IDS['iccid']))
        with patch('modem.physical_profile', return_value=('usb/00000000', '/nonexistent/usb')):
            modem, = manager.read()
        self.assert_card(metrics(modem, 0))

    def test_qmi_optional_commands_and_cache(self):
        device = Fake()
        device.protocol = 'qmi'
        responses = {'--nas-get-serving-system': QMI,
                     '--dms-get-ids': "IMEI: '000000000000000'",
                     '--dms-uim-get-imsi': "[/dev/cdc-wdm9] IMSI: '123456789012345'",
                     '--dms-uim-get-iccid': "ICCID: '00000000000000000000F'",
                     '--dms-get-msisdn': "MSISDN: '+00000000000'"}
        radio = Radio(device)
        radio.cli = Mock(side_effect=lambda op, **kwargs: responses.get(op, ''))
        for _ in range(2):
            self.assert_card(metrics(dict(example(), **radio.read()), 0))
        self.assertEqual(sum(c.args == ('--dms-uim-get-imsi',) for c in radio.cli.call_args_list), 1)
        responses['--nas-get-serving-system'] = "Registration state: 'not-registered-searching'"
        responses['--uim-get-card-status'] = "Card state: 'absent'"
        self.assertEqual(radio.read()['details']['identity'], {'imei': IDS['imei']})
        responses['--nas-get-serving-system'] = QMI
        def unsupported(op, **kwargs):
            if op.startswith('--dms-'):
                raise NetworkError('unsupported')
            return responses.get(op, '')
        radio.cli = unsupported
        row = radio.read()
        self.assertEqual(row['state'], 'registered')
        self.assertEqual(row['details']['identity'], {'imei': IDS['imei']})

    def test_hilink_android_and_separate_modems(self):
        android = dict(example(), transport='adb', details=device_details(CARD))
        native = dict(example(), transport='hilink', luci=CARD.copy(), details={})
        for item in (native, android):
            self.assert_card(metrics(item, 0))
            self.assertFalse(set(('phone','iccid','imsi')) & metrics(dict(item, sim_state='absent'), 0).keys())
        self.assertFalse(set(CARD) & metrics(dict(native, luci={}), 0).keys())
        self.assertEqual(native['luci'], CARD)

    def test_openstick_local_and_panel(self):
        for local in (True, False):
            with self.subTest(local=local):
                panel = FakePanel()
                app = OpenStick(panel)
                with patch("openstick.link_info", return_value={}):
                    app.status()
                if local:
                    app.radio = dict(metrics=CARD)
                else:
                    panel.modem.update(CARD)
                with patch.object(app, 'status', return_value=panel.modem):
                    self.assert_card(app.snapshot())

    def test_not_in_diagnostics_or_radio_handoff(self):
        modem = dict(example(), details=dict(identity=IDS, phone=CARD['phone']), luci=CARD)
        row = metrics(modem, 0)
        self.assert_card(row)
        for text in (str(radio_snapshot(modem, 0)), diagnostic(['linux', 'sample'], row, modem),
                     diagnostic(['linux', 'sample', 'full'], row, modem)):
            for value in CARD.values():
                self.assertNotIn(value, text)
