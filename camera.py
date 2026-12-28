"""Event-driven camera connection with one active and one replaceable pending frame."""

import random
from time import monotonic

from PyQt5.QtCore import QObject, QThread, QTimer, QUrl, pyqtSignal, pyqtSlot
from PyQt5.QtWebSockets import QWebSocket

from presence import Observation, STALE_SECONDS
from vision import Inference


class Camera(QObject):
    work = pyqtSignal(object, bytes)
    status = pyqtSignal(str)
    reset = pyqtSignal(int)
    frame = pyqtSignal(object, object)
    finished = pyqtSignal()

    def __init__(self, directory, preview, parent=None, *, session=0):
        super().__init__(parent)
        self.thread_handle = QThread(self)
        self.worker = Inference(directory, preview)
        self.worker.moveToThread(self.thread_handle)
        self.thread_handle.started.connect(self.worker.initialize)
        self.thread_handle.finished.connect(self.worker.deleteLater)
        self.thread_handle.finished.connect(self.finished)
        self.worker.ready.connect(self._ready)
        self.work.connect(self.worker.process)
        self.worker.result.connect(self._result)
        self.socket = None
        self.running = False
        self.session = session
        self.sequence = self.skipped = self.invalid = 0
        self.busy = False
        self.latest = None
        self.watch = QTimer(self)
        self.watch.setInterval(5000)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(self._retry)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._connect)

    def start(self, address):
        if self.running:
            return
        self.running = True
        self.address = address
        self.delay = 1
        self.status.emit("Preparing camera…")
        self.thread_handle.start()

    @pyqtSlot(str)
    def _ready(self, error):
        if not self.running:
            return
        if error:
            self.stop()
            self.status.emit(error)
        else:
            self._connect()

    def _connect(self):
        if not self.running:
            return
        self.status.emit("Connecting…")
        ws = QWebSocket(parent=self)
        self.socket = ws
        ws.setMaxAllowedIncomingMessageSize(2 * 1024 * 1024)
        ws.setMaxAllowedIncomingFrameSize(2 * 1024 * 1024)
        ws.binaryMessageReceived.connect(self._receive)
        ws.disconnected.connect(self._retry)
        ws.error.connect(self._retry)
        self.watch.start()
        ws.open(QUrl(self.address))

    def _disconnect(self):
        self.watch.stop()
        self.latest = None
        self.session += 1
        self.reset.emit(self.session)
        ws, self.socket = self.socket, None
        if ws is not None:
            ws.blockSignals(True)
            ws.abort()
            ws.deleteLater()

    def _retry(self):
        if self.socket is None or not self.running:
            return
        self._disconnect()
        self.status.emit(f"Camera unavailable · retrying in {self.delay}s")
        self.retry.start(1000 * self.delay + random.randrange(250))
        self.delay = min(self.delay * 2, 15)

    def _receive(self, payload):
        if not payload or self.socket is None:
            return
        # Only a gap in incoming data should trigger the connection watchdog.
        self.watch.start()
        self.sequence += 1
        stamp = (self.session, self.sequence, monotonic())
        if self.latest is not None:
            self.skipped += 1
        self.latest = (stamp, bytes(payload))
        self._dispatch()

    def _dispatch(self):
        if not self.busy and self.latest is not None:
            self.busy = True
            job, self.latest = self.latest, None
            self.work.emit(*job)

    @pyqtSlot(object, object, int, str)
    def _result(self, stamp, image, count, error):
        self.busy = False
        if self.running and stamp[0] == self.session:
            if error:
                self.invalid += 1
                self.status.emit(error)
            elif monotonic() - stamp[2] < STALE_SECONDS:
                self.delay = 1
                self.status.emit("Live")
                self.frame.emit(Observation(*stamp, count), image)
            else:
                self.status.emit("Processing delayed · frame too old to display")
        self._dispatch()

    def stop(self):
        self.running = False
        self.retry.stop()
        self._disconnect()
        self.thread_handle.quit()
        self.status.emit("Stopped")
