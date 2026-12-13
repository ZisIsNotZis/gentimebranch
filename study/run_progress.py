"""Small sampled status snapshot for a running, archived benchmark."""
from contextlib import contextmanager
import json
from threading import Event, Lock, Thread
from time import time


class RunProgress:
    def __init__(self, path, schedule, endpoints):
        self.path = path
        self.temporary = path.with_suffix(".tmp")
        self.total = len(schedule)
        self.endpoints = endpoints
        self.active = set()
        self.finished = 0
        self.lock = Lock()

    def record(self, state):
        with self.lock:
            current = dict(state=state, utc=time(), total=self.total, finished=self.finished,
                           waiting=self.total - self.finished - len(self.active),
                           active=sorted(self.active), endpoints=self.endpoints())
        self.temporary.write_text(json.dumps(current) + "\n")
        self.temporary.replace(self.path)

    @contextmanager
    def monitor(self):
        done = Event()

        def sample():
            while not done.wait(2):
                self.record("running")

        self.record("running")
        worker = Thread(target=sample, daemon=True)
        worker.start()
        state = "interrupted"
        try:
            yield self
            state = "complete"
        finally:
            done.set()
            worker.join()
            self.record(state)

    def evaluate(self, fn, job):
        with self.lock:
            self.active.add(job)
        try:
            return fn(job)
        finally:
            with self.lock:
                self.active.remove(job)
                self.finished += 1
