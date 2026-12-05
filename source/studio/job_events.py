"""Bounded in-memory event journal. Streaming readers never hold the Store lock."""
import collections
import copy
import threading
import uuid


class JobEvents:
    def __init__(self):
        self.condition = threading.Condition()
        self.items = collections.deque(maxlen=2048)
        self.sequence = 0
        self.epoch = uuid.uuid4().hex

    def publish(self, job):
        with self.condition:
            self.sequence += 1
            event={'cursor': self.sequence, 'epoch': self.epoch, 'job_id': job['id'],
                   'project_id': job.get('project_id'), 'status': job.get('status')}
            if job.get('engine_ready'):
                event['engine_ready']=copy.deepcopy(job['engine_ready'])
            self.items.append(event)
            self.condition.notify_all()

    def read(self, cursor, timeout=15):
        with self.condition:
            if self.sequence <= cursor:
                self.condition.wait(timeout)
            return self.sequence, copy.deepcopy([row for row in self.items if row['cursor'] > cursor])
