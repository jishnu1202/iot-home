import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import cv2
import demo
from detect import QApplication, ESPInterface
from settings import ROOT, Settings, camera_url, load_settings
from vision import load_model


class Startup(unittest.TestCase):
    def test_imports_without_settings_or_io_from_another_directory(self):
        script = """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from PyQt5 import QtSerialPort, QtNetwork, QtWebSockets
def forbidden(*args, **kwargs):
    raise AssertionError("external I/O during import")
with patch("pathlib.Path.open", forbidden), patch("socket.socket.connect", forbidden), \\
     patch.object(QtSerialPort.QSerialPort, "open", forbidden), \\
     patch.object(QtWebSockets.QWebSocket, "open", forbidden), \\
     patch.object(QtNetwork.QNetworkAccessManager, "post", forbidden):
    import detect, data_work
"""
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, "-B", "-c", script, str(ROOT)],
                           cwd=directory, check=True, timeout=15)

    def test_settings_optional_and_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(load_settings(path), Settings())
            path.write_text('{"telegram_bot_token":"private","api_url":"legacy"}')
            cfg = load_settings(path)
            self.assertFalse(cfg.token or cfg.write_key)
            self.assertEqual(cfg.model_dir, path.parent)
            for text in ('{"telegram_enabled":true}', '{"thingspeak_enabled":true}',
                         '{"telegram_enabled":"false"}', '[]', 'bad json'):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    load_settings(path)

    def test_camera_endpoint(self):
        self.assertEqual(camera_url("192.168.0.3:81/live"), "ws://192.168.0.3:81/live")
        self.assertEqual(camera_url("wss://esp32.local/stream"), "wss://esp32.local/stream")
        for value in ("", "http://camera", "host:65537", "999.0.2.1", "user@host", "a b"):
            with self.assertRaises(ValueError):
                camera_url(value)

    def test_model_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaisesRegex(ValueError, "Missing"):
                load_model(path)
            (path / "yolov3_custom.cfg").write_text("invalid")
            weights = path / "yolov3_custom_final.weights"
            weights.write_text("version https://git-lfs.github.com/spec/v1")
            with self.assertRaisesRegex(ValueError, "LFS pointer"):
                load_model(path)
            weights.write_bytes(b"bad weights")
            (path / "obj.names").write_text("person")
            with patch("vision.cv2.dnn.readNetFromDarknet", side_effect=cv2.error()):
                with self.assertRaisesRegex(ValueError, "Invalid Darknet"):
                    load_model(path)

    def test_offline_replay(self):
        app = QApplication.instance() or QApplication([])
        with patch("detect.QSerialPortInfo") as ports, patch("detect.Camera") as camera, \
                patch("detect.Cloud") as cloud, patch("detect.QSerialPort") as port:
            window = ESPInterface(Settings(), replay=True)
            window.show()
            app.processEvents()
            for _ in range(demo.END):
                window._tick()
            events = [window.history.item(i).text() for i in range(window.history.count())]
            self.assertEqual(window.state.visit, 2)
            self.assertEqual(sum("Would alert" in x for x in events), 2)
            self.assertTrue(any("expired" in x for x in events))
            self.assertTrue(any("timeout" in x for x in events))
            self.assertTrue(window.start_button.isEnabled())
            window.start()
            self.assertEqual(window.state.visit, 0)
            window.close()
            ports.availablePorts.assert_not_called()
            for client in (camera, cloud, port):
                client.assert_not_called()
