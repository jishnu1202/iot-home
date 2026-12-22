import unittest

import numpy as np

from presence import Observation, Presence, advance
from vision import annotate, detections


class Visits(unittest.TestCase):
    def test_one_frame_cannot_vote_twice(self):
        state = Presence()
        for i in range(100):
            state = advance(state, i / 100, Observation(0, 1, 0, 5))
        self.assertEqual(state.status, "Unknown")
        self.assertEqual(state.visit, 0)
        self.assertEqual(len(state.recent), 1)

    def test_stale_results_and_old_sessions(self):
        state = advance(Presence(), 0, Observation(0, 1, 0, 1))
        state = advance(state, .5, Observation(0, 2, .5, 1))
        self.assertEqual(state.status, "Present")
        self.assertEqual(advance(state, 2.5).status, "Unknown")
        self.assertEqual(advance(state, 3, Observation(0, 3, .8, 1)).status, "Unknown")
        reset = state.reset(1)
        self.assertEqual(advance(reset, 1, Observation(0, 5, 1, 2)), reset)

    def test_one_transition_per_visit_and_empty_period(self):
        state = Presence()
        changes = []
        for n, count in enumerate([1, 0, 1, 2, 1] + [0] * 20 + [1, 1]):
            t = n * .5
            updated = advance(state, t, Observation(0, n, t, count))
            if updated.status != state.status:
                changes.append((n, updated.status))
            state = updated
        self.assertEqual(changes, [(2, "Present"), (11, "Absent"), (26, "Present")])
        self.assertEqual(state.visit, 2)

    def test_no_empty_transition_across_an_outage(self):
        state = Presence()
        for t in [0, 1, 5, 6]:
            state = advance(state, t, Observation(0, t, t, 0))
        self.assertEqual(state.status, "Unknown")

    def test_retained_boxes_and_original_image(self):
        rows = np.array([[.5, .5, .2, .2, 1, .9]] * 5 + [[.2, .2, .1, .1, 1, .3]])
        people = detections([rows], 100, 100)
        self.assertEqual(len(people), 1)
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        self.assertTrue(annotate(frame, people).any())
        self.assertFalse(frame.any())
        self.assertEqual(detections([rows[-1:]], 100, 100), [])
