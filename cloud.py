"""Opt-in asynchronous HTTP. Status messages never include URLs or response bodies."""

import json
from time import monotonic
from urllib.parse import urlencode

from PyQt5.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt5.QtNetwork import (QHttpMultiPart, QHttpPart, QNetworkAccessManager,
                             QNetworkReply, QNetworkRequest)


def upload_result(status, body):
    entry = bytes(body).strip()
    if status == 200 and entry.isdigit() and entry.strip(b"0"):
        return "Confirmed"
    if status == 429:
        return "Rate limited"
    return "Rejected" if status else "Unconfirmed"


def telegram_body(chat, photo):
    body = QHttpMultiPart(QHttpMultiPart.FormDataType)

    def add(name, value, jpeg=False):
        part = QHttpPart()
        disposition = f'form-data; name="{name}"'
        if jpeg:
            disposition += '; filename="visit.jpg"'
            part.setHeader(QNetworkRequest.ContentTypeHeader, "image/jpeg")
        part.setHeader(QNetworkRequest.ContentDispositionHeader, disposition)
        part.setBody(value)
        body.append(part)

    add("chat_id", chat.encode())
    if photo is None:
        add("text", b"Person detected")
    else:
        add("photo", photo, True)
    return body


class Cloud(QObject):
    alert_status = pyqtSignal(str)
    upload_status = pyqtSignal(str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.network = QNetworkAccessManager(self)
        self.pending = set()
        self.alert = None
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._send_alert)
        self.schedule = QTimer(self)
        self.schedule.setSingleShot(True)
        self.schedule.timeout.connect(self._upload)
        self.source = None
        self.skipped = 0
        self.last_success = None
        self.interval = 20

    def _post(self, url, body, callback, key=None):
        request = QNetworkRequest(QUrl(url))
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                             QNetworkRequest.ManualRedirectPolicy)
        if key:
            request.setRawHeader(b"THINGSPEAKAPIKEY", key.encode())
            request.setHeader(QNetworkRequest.ContentTypeHeader,
                              "application/x-www-form-urlencoded")
        reply = self.network.post(request, body)
        if isinstance(body, QHttpMultiPart):
            body.setParent(reply)
        self.pending.add(reply)
        deadline = QTimer(reply)
        deadline.setSingleShot(True)
        deadline.timeout.connect(reply.abort)

        def finished():
            deadline.stop()
            reply.deleteLater()
            if reply not in self.pending:
                return
            self.pending.remove(reply)
            status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
            if reply.error() != QNetworkReply.NoError and (not status or status < 400):
                status = None
            callback(status, bytes(reply.readAll()) if status else b"")

        reply.finished.connect(finished)
        deadline.start(8000)

    def monitor(self, source):
        self.source = source
        self.last_sample = 0
        self.interval = 20
        self.schedule.stop()
        if source is not None and self.settings.write_key:
            self.schedule.start(20000)

    def _upload(self):
        source = self.source
        fields = source.fields(monotonic())
        if not fields or source.samples == self.last_sample:
            self.schedule.start(20000)
            return
        self.skipped += max(0, source.samples - self.last_sample - 1)
        self.last_sample = source.samples

        def complete(status, body):
            if source is not self.source:
                return
            result = upload_result(status, body)
            if result == "Confirmed":
                self.interval = 20
                self.last_success = monotonic()
            else:
                self.interval = min(300, self.interval * 2)
            self.upload_status.emit(result)
            self.schedule.start(self.interval * 1000)

        self._post("https://api.thingspeak.com/update", urlencode(fields).encode(),
                   complete, self.settings.write_key)

    def notify_visit(self, photo=None):
        if not self.settings.token or self.alert is not None:
            return False
        if photo is not None and not self.settings.photos:
            return False
        self.alert = (photo, monotonic() + 30)
        self._send_alert()
        return True

    def _send_alert(self):
        photo, expires = self.alert
        if monotonic() >= expires:
            self.alert = None
            self.alert_status.emit("Expired")
            return
        action = "sendPhoto" if photo is not None else "sendMessage"
        url = f"https://api.telegram.org/bot{self.settings.token}/{action}"
        self._post(url, telegram_body(self.settings.chat, photo), self._alert_done)

    def _alert_done(self, status, body):
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        result = "Rejected" if status else "Unconfirmed"
        if status == 200:
            result = "Confirmed" if data.get("ok") is True else "Unconfirmed"
        elif status == 429:
            params = data.get("parameters")
            delay = params.get("retry_after") if isinstance(params, dict) else None
            if type(delay) is int and 0 < delay < self.alert[1] - monotonic():
                self.retry.start(delay * 1000)
                return
            result = "Rate limited"
        self.alert = None
        self.alert_status.emit(result)

    def close(self):
        self.schedule.stop()
        self.retry.stop()
        self.alert = None
        self.source = None
        pending, self.pending = self.pending, set()
        for reply in pending:
            reply.abort()
