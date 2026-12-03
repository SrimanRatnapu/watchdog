"""Intake runs the specialists at the same time but puts their evidence on the board in a fixed order, so evidence ids
(and so every prompt) are the same on every run of a listing, whichever specialist answers first."""
import asyncio

from deadlang.api.events import EventBus
from deadlang.deliberation.facilitator import Facilitator
from tests.fakes import FakeDiscovery, FakeMarket, FakeTransport


class Delayed(FakeTransport):
    def __init__(self, delays, **kw):
        super().__init__(**kw)
        self.delays, self.finished = delays, []

    async def call_specialist(self, name, call, timeout: float = 45.0):
        await asyncio.sleep(self.delays.get(call.capability, 0))
        reply = await super().call_specialist(name, call, timeout)
        self.finished.append(call.capability)
        return reply


async def board_after_intake(delays):
    t = Delayed(delays)
    st = await Facilitator(FakeMarket(), t, FakeDiscovery(), EventBus(runs_dir=None)).run_intake("C-1", "L0101")
    return [(e.id, e.capability) for e in st.board.all()], t.finished


async def test_evidence_ids_do_not_depend_on_which_specialist_answers_first():
    caps = ["price_check", "seller_inventory", "linked_sellers", "legal_lookup", "material_exam"]
    fast_first, order_a = await board_after_intake({c: 0.01 * i for i, c in enumerate(caps)})
    slow_first, order_b = await board_after_intake({c: 0.01 * (len(caps) - i) for i, c in enumerate(caps)})
    assert order_a != order_b                              # they really finished in different orders
    assert fast_first == slow_first                        # ...and the board is identical
    assert [c for _, c in fast_first] == ["listing_snapshot", *caps]


async def test_early_evidence_is_released_before_a_slow_later_specialist():
    t = Delayed({"material_exam": 0.3})
    fac = Facilitator(FakeMarket(), t, FakeDiscovery(), EventBus(runs_dir=None))
    task = asyncio.create_task(fac.run_intake("C-2", "L0101"))
    await asyncio.sleep(0.1)
    st = fac._running["C-2"]
    assert st.board.count() == 5                           # E0 + four code checks are already on the board
    await task
