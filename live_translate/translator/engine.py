import re
import threading
from collections import deque
from dataclasses import dataclass
from time import monotonic


@dataclass(frozen=True)
class Segment:
    id: int
    revision: int
    text: str
    final: bool
    started: float
    ended: float


@dataclass
class Job:
    valid: object
    steps: object
    on_error: object
    queued: float


class TranslationWorker:
    """Run one inference at a time, yielding between blocks and languages."""

    def __init__(self, build_model):
        self.build_model = build_model
        self.condition = threading.Condition()
        self.lanes = [deque() for _ in range(4)]
        self.closed = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def submit(self, priority, valid, steps, on_error):
        with self.condition:
            if self.closed:
                return
            lane = self.lanes[priority]
            remaining = [job for job in lane if job.valid()]
            lane.clear()
            lane.extend(remaining)
            if len(lane) >= 32:
                on_error(RuntimeError("Очередь перевода переполнена."))
                return
            lane.append(Job(valid, iter(steps), on_error, monotonic()))
            self.condition.notify()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify()

    def _run(self):
        model = None
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or any(self.lanes))
                if self.closed:
                    return
                priority = next(i for i, lane in enumerate(self.lanes) if lane)
                job = self.lanes[priority].popleft()
            if not job.valid():
                continue
            step = next(job.steps, None)
            if step is None:
                continue
            try:
                if model is None:
                    model = self.build_model()
                if job.valid():
                    step(model, max(0, monotonic() - job.queued))
            except Exception as exc:
                if job.valid():
                    job.on_error(exc)
                continue
            job.queued = monotonic()
            with self.condition:
                self.lanes[priority].append(job)


def stable_prefix(older, newer):
    previous = older.split()
    current = newer.split()
    count = 0
    for left, right in zip(previous, current):
        if re.sub(r"[^\w-]", "", left.casefold()) != re.sub(r"[^\w-]", "", right.casefold()):
            break
        count += 1
    return " ".join(current[:count])


class SpeechTranslation:
    def __init__(self, worker, targets, alive, deliver, on_error):
        self.worker = worker
        self.targets = targets
        self.alive = alive
        self.deliver = deliver
        self.on_error = on_error
        self.latest = None

    def submit(self, segment):
        self.latest = segment

        def valid():
            return self.alive() and (segment.final or self.latest is segment)

        def steps():
            if segment.final and len(self.targets) > 1:
                def translate_final(model, queued):
                    started = monotonic()
                    results = model.translate_many(segment.text, self.targets)
                    spent = monotonic() - started
                    if valid():
                        for target in self.targets:
                            self.deliver(segment, target, results[target], queued, spent)
                yield translate_final
                return
            for target in self.targets:
                def translate(model, queued, language=target):
                    started = monotonic()
                    result = model.translate(segment.text, language)
                    if valid():
                        self.deliver(segment, language, result, queued, monotonic() - started)
                yield translate

        self.worker.submit(0 if segment.final else 1, valid, steps(), self.on_error)
