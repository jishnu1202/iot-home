"""Local-only camera integration tests. No ESP32 or external service required."""

import os
import unittest
from time import monotonic
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import cv2
import numpy as np
from PyQt5.QtNetwork import QHostAddress
from PyQt5.QtTest import QTest
from PyQt5.QtWebSockets import QWebSocketServer

from detect import QApplication, ESPInterface
from settings import Settings


def wait_until(condition, seconds=3):
    deadline = monotonic() + seconds
    while not condition() and monotonic() < deadline:
        QTest.qWait(10)
    if not condition():
        raise AssertionError("Timed out waiting for Qt event")


class LocalCamera(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.server = QWebSocketServer("fake camera", QWebSocketServer.NonSecureMode)
        self.assertTrue(self.server.listen(QHostAddress.LocalHost, 0))
        self.window = ESPInterface(Settings(), preview=True)
        self.window.address.setText(f"127.0.0.1:{self.server.serverPort()}/video")
        self.jpeg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()

    def tearDown(self):
        self.window.close()
        wait_until(lambda: self.window.camera is None)
        self.server.close()

    def connect_camera(self):
        self.window.start()
        wait_until(self.server.hasPendingConnections)
        peer = self.server.nextPendingConnection()
        self.assertEqual(peer.requestUrl().path(), "/video")
        return peer

    def test_repeated_start_stop(self):
        for _ in range(20):
            peer = self.connect_camera()
            peer.sendBinaryMessage(self.jpeg)
            wait_until(lambda: self.window.last_frame is not None)
            self.window.stop()
            wait_until(lambda: self.window.camera is None)
            self.assertIsNone(self.window.last_frame)
            peer.deleteLater()

    @unittest.skipUnless(os.environ.get("IOT_TEST_MODEL") == "1", "Opt-in local model test")
    def test_monitor_restart_with_local_model(self):
        self.window.close()
        with patch("detect.QSerialPortInfo.availablePorts", return_value=[]):
            self.window = ESPInterface(Settings())
        self.window.address.setText(f"127.0.0.1:{self.server.serverPort()}/video")
        for _ in range(2):
            peer = self.connect_camera()
            peer.sendBinaryMessage(self.jpeg)
            wait_until(lambda: self.window.state.received is not None, seconds=8)
            self.window.stop()
            wait_until(lambda: self.window.camera is None)
            peer.deleteLater()

    def test_corrupt_image_then_disconnect(self):
        peer = self.connect_camera()
        peer.sendBinaryMessage(b"not an image")
        wait_until(lambda: self.window.camera.invalid == 1)
        peer.sendBinaryMessage(self.jpeg)
        wait_until(lambda: self.window.last_frame is not None)
        peer.close()
        wait_until(lambda: self.window.camera.retry.isActive())
        self.assertIsNone(self.window.last_frame)
        self.window.close()
        wait_until(lambda: self.window.camera is None)

    def test_burst_keeps_only_latest_pending(self):
        peer = self.connect_camera()
        camera = self.window.camera
        for _ in range(25):
            camera._receive(self.jpeg)
        self.assertEqual(camera.skipped, 23)
        self.assertEqual(camera.latest[0][1], 25)
        wait_until(lambda: not camera.busy)
        self.assertIsNone(camera.latest)
        peer.close()

    def test_slow_processing_does_not_trigger_reconnect(self):
        peer = self.connect_camera()
        camera = self.window.camera
        # Hold the worker busy while messages arrive, then finish an expired job.
        camera.busy = True
        with patch.object(camera.watch, "start", wraps=camera.watch.start) as restart:
            peer.sendBinaryMessage(self.jpeg)
            wait_until(lambda: camera.latest is not None)
            restart.assert_called_once()
            camera._result((camera.session, 0, monotonic() - 2.1), None, 1, "")
            self.assertIn("delayed", self.window.status.text())
            self.assertIsNone(self.window.last_frame)
            wait_until(lambda: self.window.last_frame is not None)
            self.assertEqual(self.window.status.text(), "Live")
            restart.assert_called_once()
        # Silence still triggers recovery, even if the socket stays open.
        camera.watch.start(50)
        wait_until(camera.retry.isActive)
        self.assertIsNone(self.window.last_frame)
