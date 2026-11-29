import unittest

from android_details import device_details


class CarrierTests(unittest.TestCase):
    def test_provider_preserves_direct_measurements_and_passes_neighbours_to_the_view(self):
        neighbor = {"pci": "15", "earfcn": "1275", "band": "3", "rsrp": "-85", "age": "1"}
        details = device_details({
            "s1state": "activated", "s1pci": "15", "s1rsrq": "-9", "earfcn": "525", "pci": "23",
            "neighbors": [neighbor],
        })
        self.assertEqual(details["cell"]["band"], "B1")
        self.assertEqual(details["carriers"], [{
            "band": None, "channel": None, "pci": 15, "bandwidth": None, "rat": "lte", "rsrq": -9,
        }])
        self.assertEqual(details["neighbors"], [neighbor])
