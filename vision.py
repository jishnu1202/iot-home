"""Single-class Darknet inference. Only the inference worker owns the network."""

import cv2
import numpy as np
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot


def load_model(directory):
    config, weights, labels = (directory / name for name in
                               ("yolov3_custom.cfg", "yolov3_custom_final.weights", "obj.names"))
    for path in (config, weights, labels):
        if not path.is_file():
            raise ValueError(f"Missing {path.name}. Check model_dir or use --preview / --demo.")
        with path.open("rb") as file:
            if file.read(64).startswith(b"version https://git-lfs.github.com/spec/"):
                raise ValueError(f"{path.name} is an LFS pointer. Supply the full model file.")
    if labels.read_text(encoding="utf-8").strip() != "person":
        raise ValueError("Expected the single class 'person' in obj.names.")
    try:
        net = cv2.dnn.readNetFromDarknet(str(config), str(weights))
        if len(net.getUnconnectedOutLayersNames()) != 3:
            raise ValueError("Expected three YOLO output layers.")
        return net
    except cv2.error:
        raise ValueError("Invalid Darknet model. Check the configuration and weights pair.") from None


def detections(outputs, width, height):
    boxes, scores = [], []
    for layer in outputs:
        if layer.ndim != 2 or layer.shape[1] != 6:
            raise ValueError("Expected a single-class detector.")
        for row in layer[layer[:, 5] > 0.5]:
            cx, cy, w, h = (row[:4] * [width, height, width, height]).astype(int)
            boxes.append([int(cx - w / 2), int(cy - h / 2), int(w), int(h)])
            scores.append(float(row[5]))
    indices = cv2.dnn.NMSBoxes(boxes, scores, 0.5, 0.3)
    return [(boxes[i], scores[i]) for i in np.asarray(indices, dtype=int).ravel()]


def annotate(frame, people):
    image = frame.copy()
    for (x, y, w, h), confidence in people:
        color = (139, 235, 52)
        cv2.rectangle(image, (x, y), (x + w, y + h), color, 2)
        cv2.putText(image, f"Person {confidence:.0%}", (x, max(y - 8, 20)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA)
    return image


class Inference(QObject):
    ready = pyqtSignal(str)
    result = pyqtSignal(object, object, int, str)

    def __init__(self, directory, preview):
        super().__init__()
        self.directory = directory
        self.preview = preview

    @pyqtSlot()
    def initialize(self):
        try:
            if not self.preview:
                self.net = load_model(self.directory)
            self.ready.emit("")
        except ValueError as exc:
            self.ready.emit(str(exc))
        except OSError:
            self.ready.emit("Cannot read model files. Check model_dir and permissions.")

    @pyqtSlot(object, bytes)
    def process(self, stamp, payload):
        try:
            raw = cv2.imdecode(np.frombuffer(payload, np.uint8), cv2.IMREAD_COLOR)
            if raw is None or max(raw.shape[:2]) > 4096:
                self.result.emit(stamp, None, 0, "Invalid camera image")
                return
            image = cv2.resize(raw, (640, 480))
            people = []
            if not self.preview:
                blob = cv2.dnn.blobFromImage(image, 1 / 255, (416, 416), swapRB=True)
                self.net.setInput(blob)
                outputs = self.net.forward(self.net.getUnconnectedOutLayersNames())
                people = detections(outputs, 640, 480)
                image = annotate(image, people)
            self.result.emit(stamp, image, len(people), "")
        except (cv2.error, ValueError, OverflowError):
            self.result.emit(stamp, None, 0, "Cannot process frame. Check model and camera format.")
