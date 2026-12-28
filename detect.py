"""Desktop launcher for IoT Home."""

import argparse
from time import monotonic

import cv2
from PyQt5.QtCore import QIODevice, Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtSerialPort import QSerialPort, QSerialPortInfo
from PyQt5.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import demo
from camera import Camera
from cloud import Cloud
from presence import Presence, STALE_SECONDS, advance
from settings import Settings, camera_url, load_settings
from telemetry import Telemetry


class ESPInterface(QWidget):
    def __init__(self, settings, *, replay=False, preview=False):
        super().__init__()
        self.settings = settings
        self.replay = replay
        self.preview = preview
        self.camera = self.port = self.cloud = None
        self.closing = False
        self.state = Presence()
        self.source = Telemetry()
        self.last_alert = float("-inf")
        self.last_frame = None
        self.step = 0
        self.upload = "Waiting" if settings.write_key else "Off"
        self.setWindowTitle("IoT Home")
        self._layout()

        self.timer = QTimer(self)
        if replay:
            self.timer.timeout.connect(self._tick)
            self.start()
        else:
            if not preview and (settings.token or settings.write_key):
                self.cloud = Cloud(settings, self)
                self.cloud.alert_status.connect(lambda result: self.log(f"Telegram · {result}"))
                self.cloud.upload_status.connect(self._uploaded)
            self.timer.timeout.connect(self._tick)
            self.timer.start(200)
            self._tick()

    def _layout(self):
        self.setStyleSheet("""
            QWidget { background: #f4f7f9; color: #23374b; font-size: 13px; }
            QLineEdit, QComboBox, QListWidget {
                background: white; border: 1px solid #cdd9e1; border-radius: 5px; padding: 4px;
            }
            QListWidget::item { padding: 2px 5px; }
            QPushButton {
                background: #11685e; color: white; font-weight: bold;
                border-radius: 5px; padding: 7px 14px;
            }
            QPushButton:hover { background: #084a43; }
            QPushButton:disabled { background: #dde5ea; color: #627583; }
        """)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(16, 12, 16, 12)
        mode = ("Demo · outputs disabled" if self.replay else
                "Camera preview · outputs disabled" if self.preview else "Monitor · serial read-only")
        title = QLabel(f"IoT Home     /     {mode}")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #17665e")
        controls = QHBoxLayout()
        if self.replay:
            controls.addWidget(title, 1)
        else:
            layout.addWidget(title)
        layout.addLayout(controls)
        self.address = QLineEdit(self.settings.camera)
        self.address.setAccessibleName("Camera WebSocket address")
        self.address.setVisible(not self.replay)
        controls.addWidget(self.address)
        self.start_button = QPushButton("Replay" if self.replay else "Start camera")
        self.start_button.clicked.connect(self.start)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        if not self.replay and not self.preview:
            row = QHBoxLayout()
            layout.addLayout(row)
            self.ports = QComboBox()
            self.refresh = QPushButton("Refresh ports")
            self.refresh.clicked.connect(self.refresh_ports)
            self.serial_button = QPushButton("Connect serial")
            self.serial_button.clicked.connect(self.toggle_serial)
            for widget in (self.ports, self.refresh, self.serial_button):
                row.addWidget(widget)
            self.refresh_ports()
        self.status = QLabel("Stopped")
        self.status.setWordWrap(True)
        self.video = QLabel("Waiting for camera")
        self.video.setMinimumSize(320, 180)
        self.video.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.video.setAlignment(Qt.AlignCenter)
        self.video.setStyleSheet("background: #192430; color: #e6f1fb; font-size: 16px")
        self.summary = QLabel()
        self.summary.setStyleSheet("font-weight: bold; color: #17665e")
        self.sensors = QLabel()
        self.sensors.setWordWrap(True)
        self.sensors.setVisible(not self.preview)
        self.history = QListWidget()
        self.history.setFixedHeight(86)
        for widget in (self.status, self.video, self.summary, self.sensors, self.history):
            layout.addWidget(widget, int(widget is self.video))
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(672, screen.width() - 40), min(815 if not self.replay else 758, screen.height() - 60))
        if not self.replay and not self.preview:
            notifications = "Photos" if self.settings.photos else "Text" if self.settings.token else "Off"
            self.log(f"Telegram · {notifications}    /    ThingSpeak · {self.upload}")

    def log(self, text):
        if self.history.count() >= 60:
            self.history.takeItem(0)
        self.history.addItem(text)
        self.history.scrollToBottom()

    def refresh_ports(self):
        self.ports.clear()
        self.ports.addItems([p.portName() for p in QSerialPortInfo.availablePorts()])
        self.serial_button.setEnabled(self.ports.count() > 0)

    def toggle_serial(self):
        if self.port:
            self.disconnect_serial()
            return
        port = QSerialPort(self)
        port.setPortName(self.ports.currentText())
        port.setBaudRate(115200)
        port.setReadBufferSize(16384)
        if not port.open(QIODevice.ReadOnly):
            self.log("Port unavailable. Check the connection and close other serial monitors.")
            port.deleteLater()
            return
        self.port = port
        port.readyRead.connect(self._read)
        port.errorOccurred.connect(self._serial_error)
        self.ports.setEnabled(False)
        self.refresh.setEnabled(False)
        self.serial_button.setText("Disconnect serial")
        self.log(f"Reading {port.portName()} at 115200 baud")
        if self.cloud:
            self.cloud.monitor(self.source)

    def _read(self):
        if self.port:
            self.source.feed(bytes(self.port.readAll()), monotonic())

    def _serial_error(self, error):
        if self.port and error != QSerialPort.NoError:
            self.log("Serial connection lost. Refresh ports to reconnect.")
            self.disconnect_serial()

    def disconnect_serial(self):
        port, self.port = self.port, None
        if port:
            port.close()
            port.deleteLater()
            self.source = Telemetry()
            self.ports.setEnabled(True)
            self.refresh.setEnabled(True)
            self.serial_button.setText("Connect serial")
            if self.cloud:
                self.cloud.monitor(None)

    def _uploaded(self, result):
        self.upload = result
        self.log(f"ThingSpeak · {result}")

    def start(self):
        if self.replay:
            self.history.clear()
            self.step = 0
            self.source = Telemetry()
            self.source.feed(demo.READING, 0)
            self.state = Presence(session=self.state.session + 1)
            self.last_alert = float("-inf")
            self.timer.start(500)
            self._tick()
        else:
            try:
                address = camera_url(self.address.text())
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self.camera = Camera(self.settings.model_dir, self.preview, self,
                                 session=self.state.session)
            self.camera.status.connect(self.status.setText)
            self.camera.frame.connect(self._frame)
            self.camera.reset.connect(self._reset)
            self.camera.finished.connect(self._finished)
            self.camera.start(address)
        self.address.setEnabled(False)
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)

    def _reset(self, session):
        self.state = self.state.reset(session)
        self.last_frame = None
        self.video.setText("No current image")

    def stop(self):
        self.stop_button.setEnabled(False)
        if self.replay:
            self.timer.stop()
            self._reset(self.state.session + 1)
            self.summary.clear()
            self.status.setText("Stopped")
            self.start_button.setEnabled(True)
        elif self.camera:
            self.camera.stop()

    def _finished(self):
        self.camera.deleteLater()
        self.camera = None
        self.address.setEnabled(True)
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        if self.closing:
            self.close()

    def _frame(self, observation, image):
        now = observation.received if self.replay else monotonic()
        if not self.preview:
            previous = self.state
            self.state = advance(previous, now, observation)
            if self.state.sequence != observation.sequence or self.state.session != observation.session:
                return
            if self.state.visit != previous.visit:
                self._visit(now, image)
            elif self.state.status == "Absent" and previous.status != "Absent":
                self.log("Absent · confirmed empty for 3 seconds · no device write")
        self.last_frame = observation.received
        height, width = image.shape[:2]
        view = QImage(image.data, width, height, image.strides[0], QImage.Format_BGR888)
        self.video.setPixmap(QPixmap.fromImage(view).scaled(
            self.video.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _visit(self, now, image):
        self.log(f"Visit {self.state.visit} · two positive frames · no device write")
        if self.source.get("security", now) is not True:
            self.log("Alert suppressed · armed state unconfirmed or off")
        elif now - self.last_alert < 10:
            self.log("Alert suppressed · 10 second cooldown")
        elif self.replay:
            self.last_alert = now
            self.log("Would alert · simulated timeout" if self.state.visit > 1 else "Would alert · simulated success")
        elif self.settings.token:
            photo = None
            if self.settings.photos:
                try:
                    ok, buffer = cv2.imencode(".jpg", image)
                except cv2.error:
                    ok = False
                if not ok:
                    self.log("Cannot encode photo · alert skipped")
                    return
                photo = buffer.tobytes()
            if self.cloud.notify_visit(photo):
                self.last_alert = now
                self.log("Telegram · sending")
            else:
                self.log("Telegram · previous alert pending")

    def _tick(self):
        now = self.step / 2 if self.replay else monotonic()
        if self.replay:
            observation, image = demo.sample(self.step, self.state.session)
            self.status.setText("Replaying camera" if observation else "Simulated camera freeze")
            if observation:
                self._frame(observation, image)
            if self.step == demo.END:
                self.timer.stop()
                self.status.setText("Replay complete")
                self.start_button.setEnabled(True)
                self.stop_button.setEnabled(False)
            self.step += 1

        previous = self.state
        self.state = advance(previous, now)
        if previous.result_at is not None and self.state.result_at is None:
            self.log("Detection results expired · previous evidence cleared")
        age = None if self.last_frame is None else now - self.last_frame
        if age is not None and age >= STALE_SECONDS:
            self.video.setText("Monitoring unavailable · no fresh frame")
            if not self.replay:
                self.status.setText("Waiting for a fresh frame" if self.preview else "Waiting for a fresh detection result")
            self.last_frame = age = None
        age_label = "No fresh frame" if age is None else f"Frame age {age:.1f}s"
        if self.camera:
            age_label += f"    /    Skipped {self.camera.skipped}    /    Invalid {self.camera.invalid}"
        if self.preview:
            self.summary.setText(age_label)
            return
        mode = {True: "Armed", False: "Disarmed", None: "Unknown"}[self.source.get("security", now)]
        presence = self.state.status if age is not None else "Unknown"
        self.summary.setText(f"Presence · {presence}    /    Security · {mode}    /    {age_label}")
        source = "Replay" if self.replay else self.port.portName() if self.port else "Serial offline"
        sensor = f"{source}    /    Valid samples {self.source.samples}    /    Invalid {self.source.invalid}"
        if self.source.samples:
            fields = self.source.fields(now)
            sensor += f"    /    Temperature {fields.get('field6', '—')}    /    Humidity {fields.get('field5', '—')}"
        if self.settings.write_key:
            last = self.cloud.last_success
            stamp = "never" if last is None else f"{int(now - last)}s ago"
            sensor += f"\nThingSpeak · {self.upload}    /    Last confirmed {stamp}    /    Coalesced {self.cloud.skipped}"
        self.sensors.setText(sensor)

    def closeEvent(self, event):
        self.closing = True
        self.timer.stop()
        self.disconnect_serial()
        if self.cloud:
            self.cloud.close()
        if self.camera:
            event.ignore()
            self.setEnabled(False)
            self.stop()
        else:
            event.accept()


def main(argv=None):
    parser = argparse.ArgumentParser(description="IoT Home person monitor")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--demo", action="store_true", help="Replay synthetic visits offline")
    modes.add_argument("--preview", action="store_true", help="Camera only, without inference or outputs")
    args = parser.parse_args(argv)
    try:
        settings = Settings() if args.demo or args.preview else load_settings()
    except ValueError as exc:
        parser.error(f"{exc} Run with --demo for offline replay.")
    app = QApplication([])
    window = ESPInterface(settings, replay=args.demo, preview=args.preview)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
