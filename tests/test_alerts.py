import os
import unittest
from time import monotonic
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np
from PyQt5.QtNetwork import QHostAddress, QTcpServer

from cloud import Cloud, telegram_body
from detect import QApplication, ESPInterface
from presence import Observation
from settings import Settings
from tests.test_camera import wait_until


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_expired_image_is_hidden_without_splitting_a_slow_visit(self):
        with patch("detect.QSerialPortInfo.availablePorts", return_value=[]), \
                patch("detect.monotonic", return_value=0) as clock, \
                patch("cloud.Cloud.notify_visit", return_value=True) as notify:
            window = ESPInterface(Settings(token="123:fake", chat="fake"))
            self.addCleanup(window.close)
            window.source.feed(b'{"security":true}\n', 0)
            image = np.zeros((48, 64, 3), dtype=np.uint8)
            for i in range(12):
                clock.return_value = i * 1.1 + 1.1
                window._frame(Observation(0, i, i * 1.1, 1), image)
                window._tick()
                if i:
                    self.assertIn("Present", window.summary.text())
                clock.return_value = i * 1.1 + 2.05
                window._tick()
                self.assertIsNone(window.last_frame)
                self.assertIn("Unknown", window.summary.text())
            self.assertEqual(window.state.visit, 1)
            notify.assert_called_once()
            clock.return_value += 2
            window._tick()
            self.assertEqual(window.state.status, "Unknown")
            self.assertFalse(window.state.recent)

    def test_notification_status_never_changes_visit_or_writes_a_file(self):
        states = []
        for token, status in [("", None), ("123:fake", 200), ("123:fake", None)]:
            config = Settings(token=token, chat="fake", photos=bool(token))
            with patch("detect.QSerialPortInfo.availablePorts", return_value=[]), \
                    patch("cloud.Cloud._post") as post, patch("detect.cv2.imwrite") as write:
                window = ESPInterface(config)
                now = monotonic()
                window.source.feed(b'{"security":true}\n', now)
                image = np.zeros((48, 64, 3), dtype=np.uint8)
                for i in range(15):
                    window._frame(Observation(0, i, now, 1), image)
                    if token and i == 1:
                        post.call_args.args[2](status, b'{"ok":true}')
                self.assertEqual(post.call_count, int(bool(token)))
                write.assert_not_called()
                states.append((window.state.status, window.state.visit))
                window.close()
        self.assertEqual(states, [("Present", 1)] * 3)

    def test_rate_limited_alert_can_be_cancelled(self):
        client = Cloud(Settings(token="123:fake", chat="fake"))
        with patch.object(client, "_post") as post:
            self.assertTrue(client.notify_visit())
            post.call_args.args[2](429, b'{"parameters":{"retry_after":5}}')
            self.assertTrue(client.retry.isActive())
            self.assertFalse(client.notify_visit())
            client.close()
            self.assertFalse(client.retry.isActive())
            self.assertIsNone(client.alert)

    def test_multipart_payload_and_abort_on_loopback(self):
        server = QTcpServer()
        self.assertTrue(server.listen(QHostAddress.LocalHost, 0))
        client = Cloud(Settings())
        try:
            url = f"http://127.0.0.1:{server.serverPort()}/test"
            results = []
            client._post(url, telegram_body("fakechat", b"test-image"),
                         lambda *args: results.append(args))
            wait_until(server.hasPendingConnections)
            peer = server.nextPendingConnection()
            wait_until(lambda: b"test-image" in bytes(peer.peek(8192)))
            request = bytes(peer.readAll())
            self.assertIn(b"fakechat", request)
            self.assertIn(b"image/jpeg", request)
            peer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            wait_until(lambda: bool(results))
            self.assertEqual(results, [(200, b"ok")])
            client._post(url, b"field1=10", lambda *args: results.append(args), "FAKE")
            wait_until(server.hasPendingConnections)
            peer = server.nextPendingConnection()
            wait_until(lambda: peer.bytesAvailable() > 0)
            self.assertIn(b"THINGSPEAKAPIKEY: FAKE", bytes(peer.readAll()))
            client.close()
            self.assertFalse(client.pending)
            self.assertEqual(len(results), 1)
        finally:
            client.close()
            server.close()
