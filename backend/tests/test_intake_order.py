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


class RemovesDuringIntake(Delayed):
    """The listing disappears while the photo exam is still running."""

    def __init__(self, fac_ref, **kw):
        super().__init__({"material_exam": 0.05, "seller_inventory": 0.02}, **kw)
        self.fac_ref = fac_ref

    async def call_specialist(self, name, call, timeout: float = 45.0):
        if call.capability == "price_check":
            await self.fac_ref[0].notify_listing_removed(call.listing_id, None)
        return await super().call_specialist(name, call, timeout)


async def test_a_removal_noticed_during_intake_lands_after_the_specialists_evidence():
    boards = []
    for _ in range(2):
        ref = []
        fac = Facilitator(FakeMarket(), RemovesDuringIntake(ref), FakeDiscovery(), EventBus(runs_dir=None))
        ref.append(fac)
        st = await fac.run_intake("C-3", "L0101")
        boards.append([(e.id, e.capability) for e in st.board.all()])
    assert boards[0] == boards[1] and boards[0][-1][1] == "system_notice"
    assert [c for _, c in boards[0][:6]] == ["listing_snapshot", "price_check", "seller_inventory", "linked_sellers",
                                             "legal_lookup", "material_exam"]
