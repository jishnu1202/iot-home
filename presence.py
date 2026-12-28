"""Visit decisions depend only on fresh observations and a monotonic clock."""

from dataclasses import dataclass, replace

STALE_SECONDS = 2.0
CLEAR_SECONDS = 3.0


@dataclass(frozen=True)
class Observation:
    session: int
    sequence: int
    received: float
    people: int


@dataclass(frozen=True)
class Presence:
    session: int = 0
    sequence: int = -1
    received: float | None = None
    result_at: float | None = None
    status: str = "Unknown"
    visit: int = 0
    recent: tuple[Observation, ...] = ()
    empty_since: float | None = None
    negatives: int = 0

    def reset(self, session):
        return Presence(session=session, visit=self.visit)


def advance(state: Presence, now: float, frame: Observation | None = None) -> Presence:
    """Call with no frame for the watchdog. Never count a timer tick as evidence."""
    # Measure silence between accepted results without charging inference time twice.
    if state.result_at is not None and now - state.result_at >= STALE_SECONDS:
        # Retain the high-water mark so an old result cannot revive a stalled feed.
        state = Presence(session=state.session, sequence=state.sequence, visit=state.visit)
    if (frame is None or frame.session != state.session or frame.sequence <= state.sequence
            or not 0 <= now - frame.received < STALE_SECONDS
            or (state.received is not None and frame.received < state.received)):
        return state

    # A fast result after a slow one can hide a gap in the original images.
    if state.received is not None and frame.received - state.received >= STALE_SECONDS:
        state = state.reset(state.session)
    recent = tuple(f for f in state.recent[-2:] if frame.received - f.received <= 2) + (frame,)
    state = replace(state, received=frame.received, result_at=now, sequence=frame.sequence, recent=recent)
    if frame.people:
        state = replace(state, empty_since=None, negatives=0)
        if state.status != "Present" and sum(f.people > 0 for f in recent) >= 2:
            return replace(state, status="Present", visit=state.visit + 1)
        return state

    start = frame.received if state.empty_since is None else state.empty_since
    state = replace(state, negatives=state.negatives + 1, empty_since=start)
    if state.negatives >= 3 and frame.received - start >= CLEAR_SECONDS:
        return replace(state, status="Absent")
    return state
