import os
import unittest
from time import monotonic
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtWidgets import QApplication

from cloud import Cloud, upload_result
from settings import Settings
from telemetry import Telemetry


class SerialInput(unittest.TestCase):
    def test_10000_readings_stay_bounded(self):
        source = Telemetry()
        for i in range(10000):
            source.feed(b'{"Energy1":%d}\n' % i, i)
        self.assertEqual(source.fields(9999), {"field1": 9999})
        self.assertEqual(len(source.values), 1)
        self.assertEqual(source.samples, 10000)

    def test_bad_records_and_fragmented_lines(self):
        source = Telemetry()
        source.feed(b'{"Energy1":2}\n\xff\n[]\n{"humidity":NaN}\n{"temperature":false}\n', 0)
        source.feed(b"x" * 4097, 0)
        source.feed(b'{"Energy2":3}\n{"Energy1":', 1)
        self.assertEqual(source.invalid, 5)
        self.assertEqual(source.fields(1), {"field1": 2})
        source.feed(b'3,"security":true}\r\n', 2)
        self.assertEqual(source.samples, 2)
        self.assertEqual(source.fields(2), {"field1": 3})
        self.assertIs(source.get("security", 2), True)
        source.feed(b'{"temperature":"23.4"}\n', 55)
        self.assertEqual(source.fields(62), {"field6": 23.4})
        self.assertIsNone(source.get("security", 62))

    def test_api_results(self):
        for status, body, result in [(200, b"0", "Rejected"), (200, b"13\n", "Confirmed"),
                                     (429, b"1", "Rate limited"), (None, b"", "Unconfirmed"),
                                     (200, b"Bad", "Rejected")]:
            self.assertEqual(upload_result(status, body), result)

    def test_schedule_and_backoff(self):
        app = QApplication.instance() or QApplication([])
        client = Cloud(Settings(write_key="DUMMY"))
        source = Telemetry()
        client.monitor(source)
        results = []
        client.upload_status.connect(results.append)
        with patch.object(client, "_post") as post:
            client._upload()
            post.assert_not_called()
            for status, body in [(200, b"0"), (429, b""), (None, b""), (200, b"5")]:
                source.feed(b'{"Energy1":5,"security":1}\n', monotonic())
                client._upload()
                url, payload, callback, key = post.call_args.args
                self.assertEqual(payload, b"field1=5.0")
                self.assertNotIn(key, url)
                callback(status, body)
            self.assertEqual(results, ["Rejected", "Rate limited", "Unconfirmed", "Confirmed"])
            self.assertEqual(client.interval, 20)
            self.assertIsNotNone(client.last_success)
        client.close()
        self.assertFalse(client.schedule.isActive())
