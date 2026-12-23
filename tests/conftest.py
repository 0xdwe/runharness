import pytest

from runharness import demo, plan
from runharness.coach import Coach
from runharness.store import Store

TODAY = "2030-05-15"  # a Wednesday


@pytest.fixture
def world():
    """A demo runner with eight weeks behind them, today's run waiting for feedback, and a scripted brain."""
    return make_world()


def make_world(brain=None, today=TODAY, path=":memory:", finished="sub_t"):
    """`finished` is the kind of run that was done today: the demo week is turned until it fits."""
    week, turn = demo.WEEK, {"sub_t": 0, "easy": 2}[finished]
    demo.WEEK = {(k - turn) % 7: v for k, v in week.items()}
    try:
        srv, box = demo.server(today), {"brain": brain or demo.ScriptedBrain()}
        box["hub"], hub = srv, srv.client()
        c = Coach(Store(path), hub=lambda: hub, brain=lambda: box["brain"], today=lambda: box.get("today", today))
        box["brain"], own = demo.ScriptedBrain(), box["brain"]  # the past is written by the plain demo brain
        demo.fill(c)
        box["brain"] = own
    finally:
        demo.WEEK = week
    c.box = box
    return c
