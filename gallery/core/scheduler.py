import math
import time
import uuid
from collections import deque
from itertools import count

from .node import Node

__all__ = ['Scheduler']


class Scheduler(Node):
    """Schedule dependent steps by monotonic deadline without blocking the loop.

    Inputs are dictionaries containing ``steps`` and optional ``metadata``.
    Each step has a non-negative ``seconds`` and an optional ``on_failure``
    list of steps. Call ``begin`` after delivering a started event, and
    ``complete`` after resolving a ready event.
    """

    def __init__(self, name=None, clock=time.monotonic):
        super().__init__(name=name, endpoints=['in', 'out'])
        self.clock = clock
        self.plans = {}
        self.in_flight = None
        self.reservations = {}
        self.group_times = {}
        self.events = deque()
        self.last_event = None
        self.order = count()

    def reserve(self, group, received_at=None):
        if not isinstance(group, str) or not group:
            raise ValueError('Scheduler reservation group must be a non-empty string')
        received_at = self.clock() if received_at is None else received_at
        if isinstance(received_at, bool) or not isinstance(received_at, (int, float)):
            raise TypeError('Scheduler reservation time must be a number')
        if not math.isfinite(received_at):
            raise ValueError('Scheduler reservation time must be finite')
        is_intervention = any(
            plan['group'] == group and (
                (plan['current'] is not None and plan['current']['due'] is not None)
                or (self.in_flight is not None and self.in_flight[0] == plan_id)
            )
            for plan_id, plan in self.plans.items()
        )
        if (not any(plan['group'] == group for plan in self.plans.values())
                and not any(existing_group == group for existing_group, _, _ in self.reservations.values())):
            self.group_times[group] = None
        reservation = uuid.uuid4().hex
        self.reservations[reservation] = (group, received_at, is_intervention)
        return reservation

    def cancel_reservation(self, reservation):
        if reservation not in self.reservations:
            raise ValueError('Unknown scheduler reservation')
        del self.reservations[reservation]
        self._active = bool(self.plans or self.events or self.ep['in'])

    def begin(self, step_id):
        for plan_id, plan in self.plans.items():
            current = plan['current']
            if current is not None and current['id'] == step_id:
                if current['due'] is not None:
                    raise ValueError('Scheduler step has already begun')
                now = self.clock()
                current['due'] = now + current['step']['seconds']
                start_at = current.pop('start_at')
                current['deadline'] = (now if start_at is None else start_at) + current['step']['seconds']
                group = plan['group']
                if group is not None:
                    other_active = any(
                        other_id != plan_id and other['group'] == group
                        and other['current'] is not None and other['current']['due'] is not None
                        for other_id, other in self.plans.items()
                    ) or (
                        self.in_flight is not None and self.in_flight[0] != plan_id
                        and self.plans[self.in_flight[0]]['group'] == group
                    )
                    pending = any(item_group == group for item_group, _, _ in self.reservations.values())
                    if self.group_times[group] is None or (not other_active and not pending):
                        self.group_times[group] = now
                self._active = True
                return
        raise ValueError('Unknown scheduler step')

    def abort(self, step_id):
        for plan_id, plan in list(self.plans.items()):
            current = plan['current']
            in_flight = self.in_flight is not None and self.in_flight[0] == plan_id
            if ((current is not None and current['id'] == step_id)
                    or (in_flight and self.in_flight[1] == step_id)):
                return self.abort_plan(plan_id)
        raise ValueError('Unknown scheduler step')

    def abort_plan(self, plan_id):
        if plan_id not in self.plans:
            raise ValueError('Unknown scheduler plan')
        plan = self.plans.pop(plan_id)
        if self.in_flight is not None and self.in_flight[0] == plan_id:
            self.in_flight = None
        self.events = deque(event for event in self.events if event['plan_id'] != plan_id)
        self._active = bool(self.plans or self.events or self.ep['in'])
        return plan['metadata']

    def refresh(self, group, *, exclude_plan=None):
        for plan_id, plan in self.plans.items():
            if plan_id == exclude_plan or plan['group'] != group or plan['current'] is None:
                continue
            current = plan['current']
            self.events.append({
                'event': 'refreshed', 'id': current['id'], 'step': current['step'],
                'plan_id': plan_id, 'metadata': plan['metadata'], 'deadline': current['deadline'],
            })
        self._active = bool(self.plans or self.events or self.ep['in'])

    @staticmethod
    def _steps(steps):
        if not isinstance(steps, list) or not steps:
            raise ValueError('Scheduler steps must be a non-empty list')
        result = []
        for step in steps:
            if not isinstance(step, dict):
                raise TypeError('Scheduler step must be an object')
            seconds = step.get('seconds')
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
                raise TypeError('Scheduler step seconds must be a number')
            if not math.isfinite(seconds) or seconds < 0:
                raise ValueError('Scheduler step seconds must be finite and non-negative')
            recovery = step.get('on_failure', [])
            if not isinstance(recovery, list):
                raise TypeError('Scheduler recovery steps must be a list')
            result.append(dict(step, on_failure=Scheduler._steps(recovery) if recovery else []))
        return result

    def complete(self, step_id, success):
        if not isinstance(success, bool):
            raise TypeError('Scheduler outcome must be a boolean')
        if self.in_flight is None or self.in_flight[1] != step_id:
            raise ValueError('Scheduler outcome does not match the in-flight step')
        plan_id, _, step, deadline = self.in_flight
        plan = self.plans[plan_id]
        if plan['group'] is not None:
            self.group_times[plan['group']] = max(self.group_times[plan['group']], deadline)
        if not success:
            plan['steps'] = deque(step['on_failure'])
        plan['start_at'] = None
        self.events.append({
            'event': 'finished', 'id': step_id, 'step': step,
            'plan_id': plan_id, 'metadata': plan['metadata'], 'success': success,
        })
        self.refresh(plan['group'], exclude_plan=plan_id)
        self.in_flight = None
        if not plan['steps']:
            del self.plans[plan_id]
        self._active = bool(self.plans or self.events or self.ep['in'])

    async def process(self):
        for message in self._take_messages('in'):
            if not isinstance(message, dict):
                raise TypeError('Scheduler input must be an object')
            steps = self._steps(message.get('steps'))
            reservation = message.get('reservation')
            if reservation is not None:
                if reservation not in self.reservations:
                    raise ValueError('Unknown scheduler reservation')
                group, received_at, is_intervention = self.reservations.pop(reservation)
                start_at = received_at if is_intervention else None
            else:
                group, start_at = None, None
            plan_id = uuid.uuid4().hex
            self.plans[plan_id] = {
                'steps': deque(steps), 'metadata': message.get('metadata', {}),
                'current': None, 'group': group, 'start_at': start_at,
                'order': next(self.order),
            }

        now = self.clock()
        for plan_id, plan in self.plans.items():
            if plan['current'] is None and not (
                self.in_flight is not None and self.in_flight[0] == plan_id
            ):
                step = plan['steps'].popleft()
                step_id = uuid.uuid4().hex
                started_at = plan.pop('start_at', None)
                plan['current'] = {
                    'deadline': None, 'due': None, 'start_at': started_at,
                    'id': step_id, 'step': step,
                }
                self.events.append({
                    'event': 'started', 'id': step_id, 'step': step,
                    'plan_id': plan_id, 'metadata': plan['metadata'],
                })

        ready = [
            (plan['current']['deadline'], plan_id, plan['current'])
            for plan_id, plan in self.plans.items()
            if plan['current'] is not None and plan['current']['due'] is not None
            and plan['current']['due'] <= now and not any(
                group == plan['group'] and received_at <= plan['current']['deadline']
                for group, received_at, _ in self.reservations.values()
            )
            and not any(
                other_id != plan_id and other['group'] == plan['group']
                and other['current'] is not None
                and other['current']['deadline'] is not None
                and (other['current']['deadline'], other['order'])
                    < (plan['current']['deadline'], plan['order'])
                for other_id, other in self.plans.items()
            )
        ]
        if self.events:
            self.last_event = self.events.popleft()
            self.ep['out'].append(self.last_event)
        elif self.in_flight is None and ready:
            deadline, plan_id, current = min(
                ready, key=lambda entry: (entry[0], self.plans[entry[1]]['order']),
            )
            step_id, step = current['id'], current['step']
            plan = self.plans[plan_id]
            plan['current'] = None
            self.in_flight = (plan_id, step_id, step, deadline)
            self.last_event = {
                'event': 'ready', 'id': step_id, 'step': step,
                'plan_id': plan_id, 'metadata': plan['metadata'], 'deadline': deadline,
                'elapsed_seconds': (max(0, deadline - self.group_times[plan['group']])
                                    if plan['group'] is not None else step['seconds']),
            }
            self.ep['out'].append(self.last_event)

        await super().process()
        self._active = bool(self.plans or self.events or self.ep['in'])
