import queue
import sys
import threading
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from math import log10
from time import monotonic

from .engine import Segment, stable_prefix

RATE = 16000
FRAME = 320
FRAME_SECONDS = FRAME / RATE


def timing_for(args, streaming):
    return {
        "first_ms": args.first_ms or (600 if streaming else 1000),
        "update_ms": args.update_ms or (300 if streaming else 500),
        "silence_ms": args.silence_ms,
    }


@dataclass(frozen=True)
class Snapshot:
    id: int
    revision: int
    pcm: bytes
    final: bool
    started: float
    ended: float
    queued: float


class Segmenter:
    def __init__(self, vad, offer, *, first_ms=1000, update_ms=500, silence_ms=320, max_ms=7000):
        self.vad = vad
        self.offer = offer
        self.first = first_ms // 20
        self.update = update_ms // 20
        self.silence = silence_ms // 20
        self.maximum = max_ms // 20
        self.preroll = deque(maxlen=8)
        self.frames = []
        self.id = 0
        self.revision = 0

    def accept(self, pcm, ended):
        voiced = self.vad(pcm)
        if not self.frames:
            self.preroll.append((pcm, ended, voiced))
            if not voiced or sum(item[2] for item in self.preroll) < 3:
                return
            self.id += 1
            self.revision = 0
            self.frames = [item[0] for item in self.preroll]
            self.started = next(item[1] for item in self.preroll if item[2]) - FRAME_SECONDS
            self.voiced = sum(item[2] for item in self.preroll)
            self.ended = ended
            self.quiet = 0
            self.preroll.clear()
            self.next_update = self.first
            return
        self.frames.append(pcm)
        if voiced:
            self.voiced += 1
            self.quiet = 0
            self.ended = ended
        else:
            self.quiet += 1
        if self.quiet >= self.silence or len(self.frames) >= self.maximum:
            self.finish()
        elif voiced and self.voiced >= 10 and len(self.frames) >= self.next_update:
            self.publish(False)
            self.next_update = len(self.frames) + self.update

    def finish(self):
        if self.frames and self.voiced >= 10:
            self.publish(True)
        self.frames.clear()
        self.preroll.clear()

    def publish(self, final):
        self.revision += 1
        frames = self.frames
        if final and self.quiet > 5:
            frames = frames[:-(self.quiet - 5)]
        self.offer(Snapshot(
            self.id, self.revision, b"".join(frames), final, self.started, self.ended, monotonic()
        ))


class SpeechSession:
    def __init__(self, asr, vad, recognized, problem, metrics=lambda *args: None, *,
                 native=(RATE, 1), timing=None, channel=None):
        self.asr = asr
        self.recognized = recognized
        self.problem = problem
        self.metrics = metrics
        self.audio = queue.Queue(maxsize=100)
        self.condition = threading.Condition()
        self.finals = deque()
        self.draft = None
        self.complete = False
        self.stopped = threading.Event()
        self.plan = Segmenter(vad, self._schedule, **(timing or {}))
        self.dropped = 0
        self.level = 0
        self.sequence = 0
        self.native = native
        self.channel = channel
        self.planner = threading.Thread(target=self._plan, daemon=True)
        self.recognizer = threading.Thread(target=self._recognize, daemon=True)
        self.planner.start()
        self.recognizer.start()

    def accept(self, pcm, ended, overflow=False):
        self.sequence += 1 + int(bool(overflow))
        if overflow:
            self.dropped += 1
        try:
            self.audio.put_nowait((self.sequence, pcm, ended))
        except queue.Full:
            self.dropped += 1

    def finish(self):
        self.stopped.set()

    def wait(self):
        self.planner.join()
        self.recognizer.join()

    def _plan(self):
        import numpy as np

        previous = None
        try:
            normalizer = Normalizer(*self.native, self.channel)
            while not self.stopped.is_set() or not self.audio.empty():
                try:
                    sequence, pcm, ended = self.audio.get(timeout=0.05)
                except queue.Empty:
                    self.level = 0
                    continue
                if previous is not None and sequence != previous + 1:
                    self.plan.finish()
                    normalizer = Normalizer(*self.native, self.channel)
                previous = sequence
                for block, finished in normalizer.blocks(pcm, ended):
                    samples = np.frombuffer(block, dtype="<i2").astype(np.int32)
                    self.level = int(np.abs(samples).max())
                    self.plan.accept(block, finished)
            self.plan.finish()
        except Exception as exc:
            self.problem(exc)
            self.finish()
        finally:
            with self.condition:
                self.complete = True
                self.condition.notify()

    def _schedule(self, snapshot):
        with self.condition:
            if snapshot.final:
                if self.draft and self.draft.id == snapshot.id:
                    self.draft = None
                if len(self.finals) >= 8:
                    self.problem(RuntimeError("Распознавание не успевает за речью."))
                    self.stopped.set()
                    return
                self.finals.append(snapshot)
            else:
                self.draft = snapshot
            self.condition.notify()

    def _recognize(self):
        import numpy as np

        previous_id, previous, displayed = 0, "", ""
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.complete or self.finals or self.draft)
                if self.finals:
                    work = self.finals.popleft()
                elif self.draft is not None:
                    work, self.draft = self.draft, None
                else:
                    return
            try:
                started = monotonic()
                samples = np.frombuffer(work.pcm, dtype="<i2").astype(np.float32) / 32768
                text = self.asr.transcribe(samples, work.final, work.id)
                self.metrics("asr", work.id, work.final, started - work.queued, monotonic() - started)
                if previous_id != work.id:
                    previous_id, previous, displayed = work.id, "", ""
                publish = text if work.final else stable_prefix(previous, text)
                previous = text
                if work.final or (publish and publish != displayed):
                    displayed = publish
                    self.recognized(Segment(
                        work.id, work.revision, publish, work.final, work.started, work.ended
                    ))
            except Exception as exc:
                self.problem(exc)
                self.finish()
                return


def web_vad():
    import webrtcvad

    instance = webrtcvad.Vad(2)
    return lambda pcm: instance.is_speech(pcm, RATE)


def microphone_devices():
    import sounddevice as sd

    result = []
    for index, info in enumerate(sd.query_devices()):
        if not info["max_input_channels"]:
            continue
        try:
            input_format(index)
        except sd.PortAudioError:
            continue
        host = sd.query_hostapis(info["hostapi"])["name"]
        result.append((index, f"{info['name']} · {host}"))
    return result


def input_format(device, channel=None, prefer_native=False):
    import sounddevice as sd

    info = sd.query_devices(device, "input")
    rate = round(info["default_samplerate"])
    if channel is not None:
        candidates = ((rate, 2), (RATE, 2))
    elif prefer_native:
        candidates = ((rate, 2), (rate, 1), (RATE, 1))
    else:
        candidates = ((RATE, 1), (rate, 1), (rate, 2))
    for candidate_rate, channels in candidates[:-1]:
        try:
            sd.check_input_settings(device=device, samplerate=candidate_rate, channels=channels, dtype="int16")
            return candidate_rate, channels
        except sd.PortAudioError:
            continue
    candidate_rate, channels = candidates[-1]
    sd.check_input_settings(device=device, samplerate=candidate_rate, channels=channels, dtype="int16")
    return candidate_rate, channels


def usb_input_rank(label):
    name = label.casefold()
    if "behringer" in name or "xenyx" in name:
        return 2 + int("wasapi" in name)
    if "usb audio" in name or "usb codec" in name:
        return 1 + int("wasapi" in name)
    return 0


def peak_dbfs(level):
    return max(-60, round(20 * log10(max(1, level) / 32768)))


class LevelCheck:
    def __init__(self, native, channel):
        self.native = native
        self.channel = channel
        self.packet = b"", 0.0

    def accept(self, pcm, ended, overflow=False):
        self.packet = pcm, ended

    @property
    def level(self):
        import numpy as np

        pcm, ended = self.packet
        if not pcm or monotonic() - ended > 0.25:
            return 0
        samples = np.frombuffer(pcm, dtype="<i2").reshape(-1, self.native[1])
        if self.channel is not None:
            samples = samples[:, self.channel]
        return int(np.abs(samples.astype(np.int32)).max())


class Normalizer:
    def __init__(self, rate, channels, channel=None):
        self.rate = rate
        self.channel = channel
        self.channels = 1 if channel is not None else channels
        self.pending = bytearray()
        self.resampler = None
        if (rate, self.channels) != (RATE, 1):
            from av import AudioFrame, AudioResampler

            self.make_frame = AudioFrame
            self.layout = "mono" if self.channels == 1 else "stereo"
            self.resampler = AudioResampler(format="s16", layout="mono", rate=RATE)

    def blocks(self, pcm, ended):
        if self.channel is not None:
            import numpy as np

            pcm = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)[:, self.channel].tobytes()
        if self.resampler is None:
            self.pending.extend(pcm)
        else:
            frame = self.make_frame(format="s16", layout=self.layout, samples=len(pcm) // (2 * self.channels))
            frame.planes[0].update(pcm)
            frame.sample_rate = self.rate
            for block in self.resampler.resample(frame):
                self.pending.extend(block.to_ndarray().tobytes())
        while len(self.pending) >= FRAME * 2:
            block = bytes(self.pending[:FRAME * 2])
            del self.pending[:FRAME * 2]
            yield block, ended - len(self.pending) / (2 * RATE)


@contextmanager
def microphone(device, session):
    import sounddevice as sd

    rate, channels = session.native

    def callback(indata, frames, times, status):
        capture_delay = times.currentTime - times.inputBufferAdcTime - frames / rate
        session.accept(bytes(indata), monotonic() - max(0, capture_delay), status.input_overflow)

    initialized = False
    if sys.platform == "win32":
        from ctypes import windll

        initialized = windll.ole32.CoInitializeEx(None, 0) in (0, 1)
    try:
        with sd.RawInputStream(device=device, samplerate=rate, channels=channels,
                               dtype="int16", blocksize=round(rate * FRAME_SECONDS),
                               callback=callback) as stream:
            yield stream
    finally:
        if initialized:
            windll.ole32.CoUninitialize()
