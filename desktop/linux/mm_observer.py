"""Read approved radio measurements for an MM bearer through its MBIM proxy."""
from threading import Event, Lock
from time import monotonic

from gi.repository import GLib

from connection import NetworkError
from modem import MODEM, ModemManager, bearer_properties, radio_mode
from profile_catalog import capabilities
from profile_probes import ProfileProbes, radio_snapshot


def eligible(device):
    profile = capabilities(device.profile)
    return device.protocol == 'mbim' and bool(profile.get('PROFILE_MBIM_NAS') or
                                               profile.get('PROFILE_TS_SENSORS'))


class Observer:
    """Same local socket and peer checks as the direct owner, no link operations."""
    def __init__(self, device):
        if not eligible(device):
            raise NetworkError('Этот профиль не использует дополнительные датчики MBIM.')
        self.device = device
        self.wake, self.radio_lock = Event(), Lock()
        self.probes = ProfileProbes()
        self.manager = ModemManager()
        self.sample = None
        self.session = None

    def connected(self):
        dev = self.device
        objects = self.manager.objects()
        for path, interfaces in objects.items():
            m = interfaces.get(MODEM, {})
            if (m.get('PrimaryPort') != dev.port or m.get('State') != 11 or
                    str(dev.parent) not in (m.get('Physdev'), m.get('Device')) or
                    (dev.port, 7) not in map(tuple, m.get('Ports', []))):
                continue
            for bearer in m.get('Bearers', []):
                props = bearer_properties(self.manager, objects, bearer)
                if props.get('Connected') and props.get('Interface') == dev.nic:
                    return dict(id='mm:' + path, state='connected', primary_port=dev.port,
                                mode=radio_mode(m.get('AccessTechnologies', 0)),
                                details=dict(profile=dev.profile),
                                connection=dict(interface=dev.nic, bearer=bearer))

    def poll(self):
        self.device.check()
        try:
            row = self.connected()
        except GLib.Error:
            row = None
        session = (row['id'], row['connection']['bearer'], row['mode']) if row else None
        if session != self.session:
            self.sample = None
            self.probes.close()
            self.probes = ProfileProbes()
            self.session = session
        if row:
            # Only the existing profile's NAS and TS reads. No AT, SMS,
            # ModemManager inhibition, data-session changes or route updates.
            self.probes.collect_proxy(row)
            self.device.check()
            self.sample = monotonic(), radio_snapshot(row, None)

    def request(self, action, ident, args):
        if action != 'radio' or not ident or args:
            raise NetworkError('Доступно только чтение показателей.')
        try:
            self.device.check()
        except OSError as exc:
            raise NetworkError('Устройство сменилось.') from exc
        sample = self.sample
        if not sample or monotonic() - sample[0] > 20 or sample[1]['id'] != ident:
            return {}
        return sample[1]

    def stop(self):
        self.manager.close()
