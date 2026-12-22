"""Explicit photo delivery test. Importing this module performs no I/O."""

import argparse
from pathlib import Path

from PyQt5.QtCore import QCoreApplication

from cloud import Cloud
from settings import load_settings


def main(argv=None):
    parser = argparse.ArgumentParser(description="Send a selected JPEG to your configured chat.")
    parser.add_argument("--send-photo", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        if not settings.token or not settings.photos:
            parser.error("Enable both telegram_enabled and telegram_photos first.")
        photo = args.send_photo.read_bytes()
        if not photo.startswith(b"\xff\xd8"):
            parser.error("Choose a JPEG file.")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    app = QCoreApplication([])
    client = Cloud(settings)

    def done(result):
        print(result)
        app.exit(0 if result == "Confirmed" else 1)

    client.alert_status.connect(done)
    client.notify_visit(photo)
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
