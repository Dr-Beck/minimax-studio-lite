"""Public numeric progress for the single owned writer; never expose prompts."""
from collections import deque
import math
import time


class WriterProgress:
    def __init__(self, job_id=None, mtp=False, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.ended = None
        self.updated = None
        self.last_token = None
        self.job_id = job_id
        self.mtp = mtp
        self.phase = 'loading'
        self.tokens = None
        self.speed = None
        self.available = False
        self.task = None
        self.samples = deque()

    def observe(self, slots):
        if not isinstance(slots, list):
            raise ValueError('Invalid slots response')
        slot = next((row for row in slots if isinstance(row, dict) and row.get('is_processing')), None)
        if slot is None:
            return
        token = slot.get('next_token', {})
        # b11514 returns a one-item array; older builds used an object.
        if isinstance(token, list):
            token = token[0] if len(token) == 1 else {}
        count = token.get('n_decoded') if isinstance(token, dict) else None
        if type(count) is not int or count < 0:
            raise ValueError('Missing decoded token counter')
        now = self.clock()
        if self.task != slot.get('id_task') or (self.tokens is not None and count < self.tokens):
            self.samples.clear()
            self.speed = None
            self.tokens = None
            self.last_token = None
        self.task = slot.get('id_task')
        if count > (self.tokens or 0):
            self.last_token = now
        self.tokens = count
        self.phase = 'generating' if count else 'processing'
        self.available = True
        self.updated = now
        self.samples.append((now, count))
        while len(self.samples) > 2 and now - self.samples[0][0] > 5:
            self.samples.popleft()
        first_time, first_count = self.samples[0]
        if now - first_time >= .5 and count:
            self.speed = round(max(0, count - first_count) / (now - first_time), 1)

    def unavailable(self):
        self.available = False
        self.speed = None

    def finish(self, result=None, error=False):
        self.ended = self.clock()
        self.phase = 'error' if error else 'completed'
        if isinstance(result, dict):
            count = result.get('usage', {}).get('completion_tokens')
            if type(count) is int and count >= 0:
                self.tokens = count
            speed = result.get('timings', {}).get('predicted_per_second')
            if type(speed) in (int, float) and math.isfinite(speed) and speed >= 0:
                self.speed = round(speed, 1)

    def snapshot(self):
        now = self.ended if self.ended is not None else self.clock()
        return {'job_id': self.job_id, 'phase': self.phase, 'elapsed_seconds': round(max(0, now-self.started), 1),
                'generated_tokens': self.tokens, 'tokens_per_second': self.speed,
                'metrics_available': self.available, 'mtp': self.mtp,
                'seconds_since_update': round(max(0, now-self.updated), 1) if self.updated is not None else None,
                'seconds_without_tokens': round(max(0, now-self.last_token), 1) if self.last_token is not None else None}
