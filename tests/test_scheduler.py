import unittest

from uworkflow.gallery.core.node import Node
from uworkflow.gallery.core.scheduler import Scheduler


class SchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 0
        self.scheduler = Scheduler(clock=lambda: self.now)
        self.scheduler.debug = False
        self.sink = Node()
        self.sink.debug = False
        self.scheduler.link(self.sink)

    def submit(self, steps, metadata=None):
        self.scheduler.inject('in', {'steps': steps, 'metadata': metadata or {}})

    async def events(self):
        await self.scheduler.process()
        events = self.sink._take_messages('in')
        for event in events:
            if event['event'] == 'started':
                self.scheduler.begin(event['id'])
        return events

    async def next_event(self, kind):
        for _ in range(10):
            events = await self.events()
            if events and events[0]['event'] == kind:
                return events[0]
        self.fail(f'No {kind} event')

    async def test_parallel_deadlines_and_dependent_steps(self):
        self.submit([{'seconds': 5, 'action': 'first'}, {'seconds': 1, 'action': 'next'}])
        self.submit([{'seconds': 2, 'action': 'intervene'}])
        self.assertEqual((await self.next_event('started'))['step']['action'], 'first')
        self.assertEqual((await self.next_event('started'))['step']['action'], 'intervene')
        self.now = 2
        event = await self.next_event('ready')
        self.assertEqual(event['step']['action'], 'intervene')
        self.scheduler.complete(event['id'], True)
        self.now = 5
        event = await self.next_event('ready')
        self.assertEqual(event['step']['action'], 'first')
        self.scheduler.complete(event['id'], True)
        self.assertEqual((await self.next_event('started'))['step']['action'], 'next')
        self.now = 6
        event = await self.next_event('ready')
        self.scheduler.complete(event['id'], True)
        await self.next_event('finished')
        self.assertFalse(self.scheduler._active)

    async def test_failure_retains_only_explicit_recovery(self):
        self.submit([
            {'seconds': 1, 'action': 'door', 'on_failure': [{'seconds': 2, 'action': 'key'}]},
            {'seconds': 1, 'action': 'enter'},
        ])
        await self.events()
        self.now = 1
        event = (await self.events())[0]
        self.scheduler.complete(event['id'], False)
        self.assertEqual((await self.next_event('started'))['step']['action'], 'key')
        self.now = 3
        event = await self.next_event('ready')
        self.scheduler.complete(event['id'], True)
        await self.next_event('finished')
        self.assertFalse(self.scheduler._active)

    async def test_failure_does_not_cancel_other_plan(self):
        self.submit([{'seconds': 1, 'action': 'door'}, {'seconds': 1, 'action': 'enter'}])
        self.submit([{'seconds': 2, 'action': 'other'}])
        await self.events()
        await self.events()
        self.now = 1
        failed = await self.next_event('ready')
        self.scheduler.complete(failed['id'], False)
        self.now = 2
        other = await self.next_event('ready')
        self.assertEqual(other['step']['action'], 'other')
        self.scheduler.complete(other['id'], True)
        await self.next_event('finished')
        self.assertFalse(self.scheduler._active)

    async def test_finished_event_can_cancel_later_steps_and_queued_events(self):
        self.submit([{'seconds': 1, 'action': 'first'}, {'seconds': 1, 'action': 'next'}])
        await self.next_event('started')
        self.now = 1
        ready = await self.next_event('ready')
        self.scheduler.complete(ready['id'], True)
        finished = await self.next_event('finished')
        self.scheduler.abort_plan(finished['plan_id'])
        self.assertEqual(await self.events(), [])
        self.assertFalse(self.scheduler._active)

    async def test_rejects_invalid_duration_and_unknown_completion(self):
        self.submit([{'seconds': float('nan')}])
        with self.assertRaises(ValueError):
            await self.events()
        with self.assertRaises(ValueError):
            self.scheduler.complete('unknown', True)

    async def test_waits_for_interpretation_received_before_deadline_in_same_group(self):
        first = self.scheduler.reserve('world', 0)
        self.scheduler.inject('in', {'steps': [{'seconds': 10, 'action': 'first'}],
                                     'reservation': first})
        await self.events()
        intervening = self.scheduler.reserve('world', 4)
        self.now = 12
        self.assertEqual(await self.events(), [])
        self.scheduler.inject('in', {'steps': [{'seconds': 2, 'action': 'intervene'}],
                                     'reservation': intervening})
        self.assertEqual((await self.next_event('started'))['step']['action'], 'intervene')
        self.assertEqual(await self.events(), [])
        self.now = 14
        event = await self.next_event('ready')
        self.assertEqual(event['step']['action'], 'intervene')
        self.scheduler.complete(event['id'], True)
        self.assertEqual((await self.next_event('ready'))['step']['action'], 'first')

    async def test_model_latency_before_first_notice_does_not_prevent_intervention(self):
        first = self.scheduler.reserve('world', 0)
        self.scheduler.inject('in', {'steps': [{'seconds': 10, 'action': 'first'}],
                                     'reservation': first})
        self.now = 30
        await self.next_event('started')
        self.now = 32
        intervening = self.scheduler.reserve('world')
        self.now = 35
        self.scheduler.inject('in', {'steps': [{'seconds': 2, 'action': 'intervene'}],
                                     'reservation': intervening})
        await self.next_event('started')
        self.now = 37
        event = await self.next_event('ready')
        self.assertEqual(event['step']['action'], 'intervene')
        self.assertEqual(event['elapsed_seconds'], 4)
        self.scheduler.complete(event['id'], True)
        self.now = 40
        event = await self.next_event('ready')
        self.assertEqual(event['step']['action'], 'first')
        self.assertEqual(event['elapsed_seconds'], 6)

    async def test_equal_deadlines_preserve_input_order(self):
        first = self.scheduler.reserve('world', 0)
        self.scheduler.inject('in', {'steps': [{'seconds': 20, 'action': 'first'}],
                                     'reservation': first})
        await self.next_event('started')
        earlier = self.scheduler.reserve('world', 2)
        later = self.scheduler.reserve('world', 3)
        self.now = 5
        self.scheduler.inject('in', {'steps': [{'seconds': 8, 'action': 'earlier'}],
                                     'reservation': earlier})
        self.scheduler.inject('in', {'steps': [{'seconds': 7, 'action': 'later'}],
                                     'reservation': later})
        await self.next_event('started')
        await self.next_event('started')
        self.now = 12
        self.assertEqual(await self.events(), [])
        self.now = 13
        self.assertEqual((await self.next_event('ready'))['step']['action'], 'earlier')


if __name__ == '__main__':
    unittest.main()
