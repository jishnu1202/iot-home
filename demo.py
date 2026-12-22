"""A deterministic half-second replay with no external inputs or outputs."""

import cv2
import numpy as np

from presence import Observation
from vision import annotate

READING = (b'{"Energy1":12,"EnergyFan":3,"temperature":24,"humidity":52,'
           b'"security":true}\n')
END = 36


def sample(step, session):
    now = step / 2
    if 13 <= step <= 19:
        return None, None
    image = np.full((480, 640, 3), (48, 36, 25), np.uint8)
    for x in range(0, 640, 40):
        cv2.line(image, (x, 0), (x, 480), (62, 48, 34))
    for y in range(0, 480, 40):
        cv2.line(image, (0, y), (640, y), (62, 48, 34))
    cv2.rectangle(image, (30, 80), (610, 433), (116, 96, 80), 2)
    cv2.putText(image, f"ROOM 01    /    REPLAY    +{now:04.1f}s", (32, 48),
                cv2.FONT_HERSHEY_SIMPLEX, .65, (225, 220, 210), 1, cv2.LINE_AA)
    people = []
    if 8 <= step <= 12 or 28 <= step <= 35:
        x = 135 + (step % 7) * 55
        color = (217, 187, 145)
        cv2.circle(image, (x, 180), 23, color, -1)
        cv2.line(image, (x, 218), (x, 287), color, 40)
        for side in (-1, 1):
            cv2.line(image, (x, 220), (x + side * 44, 278), color, 14)
            cv2.line(image, (x, 287), (x + side * 28, 366), color, 19)
        people.append(([x - 62, 145, 124, 245], .94))
    return Observation(session, step, now, len(people)), annotate(image, people)
