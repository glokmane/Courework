import threading
import unittest
from time import monotonic

from translator.audio import FRAME, FRAME_SECONDS, Normalizer, Segmenter, SpeechSession
from translator.engine import Segment, SpeechTranslation, TranslationWorker, stable_prefix
from translator.models import text_blocks


class PipelineTest(unittest.TestCase):
    def test_long_speech_yields_drafts_before_final(self):
        snapshots = []
        segmenter = Segmenter(bool_voice, snapshots.append)
        voiced = b"\x01\x00" * FRAME
        silence = b"\x00\x00" * FRAME
        for index in range(100):
            segmenter.accept(voiced, (index + 1) * FRAME_SECONDS)
        self.assertGreaterEqual(len(snapshots), 2)
        self.assertTrue(all(not snapshot.final for snapshot in snapshots))
        for index in range(16):
            segmenter.accept(silence, 2 + (index + 1) * FRAME_SECONDS)
        self.assertTrue(snapshots[-1].final)
        self.assertEqual(snapshots[-1].ended, 2)

    def test_single_asr_result_feeds_both_translations(self):
        translated, errors, transcript = [], [], []
        complete = threading.Event()
        worker = TranslationWorker(lambda: FakeTranslator())
        self.addCleanup(worker.close)

        def result(segment, language, value, *_):
            translated.append((segment.text, language, value))
            if len(translated) == 2:
                complete.set()

        speech = SpeechTranslation(worker, ("en", "zh"), lambda: True, result, errors.append)
        asr = FakeASR()

        def recognized(segment):
            transcript.append(segment)
            speech.submit(segment)

        session = SpeechSession(asr, bool_voice, recognized, errors.append)
        for index in range(30):
            session.accept(b"\x01\x00" * FRAME, index * FRAME_SECONDS)
        session.finish()
        session.wait()
        self.assertTrue(complete.wait(2))
        self.assertEqual(asr.calls, 1)
        self.assertEqual([row[1] for row in translated], ["en", "zh"])
        self.assertTrue(transcript[0].final)
        self.assertEqual(errors, [])

    def test_pending_draft_is_replaced_and_finals_are_preserved(self):
        delivered = []
        ready, blocked, resume = threading.Event(), threading.Event(), threading.Event()
        worker = TranslationWorker(lambda: FakeTranslator())
        self.addCleanup(worker.close)

        def block(*_):
            blocked.set()
            resume.wait(2)

        worker.submit(0, lambda: True, [block], self.fail)
        self.assertTrue(blocked.wait(2))

        def collect(segment, target, result, *_):
            delivered.append((segment.revision, target))
            if len(delivered) == 2:
                ready.set()

        speech = SpeechTranslation(worker, ("en", "zh"), lambda: True, collect, self.fail)
        now = monotonic()
        speech.submit(Segment(1, 1, "ранний", False, now, now))
        speech.submit(Segment(1, 2, "новый", False, now, now))
        speech.submit(Segment(1, 3, "финальный", True, now, now))
        resume.set()
        self.assertTrue(ready.wait(2))
        self.assertEqual(delivered, [(3, "en"), (3, "zh")])

    def test_frame_assembly(self):
        split = Normalizer(16000, 1)
        self.assertEqual(list(split.blocks(b"\x01" * FRAME, FRAME_SECONDS / 2)), [])
        self.assertEqual(list(split.blocks(b"\x01" * FRAME, FRAME_SECONDS)),
                         [(b"\x01" * (2 * FRAME), FRAME_SECONDS)])

    def test_text_splits_at_sentence_boundary(self):
        self.assertEqual(list(text_blocks("Одна фраза. Вторая!\n\nТретья")), [
            "Одна фраза.", "Вторая!", "Третья",
        ])
        self.assertEqual(stable_prefix("Новый эксперимент.", "Новый эксперимент начался"),
                         "Новый эксперимент")


def bool_voice(frame):
    return frame[:2] != b"\x00\x00"


class FakeTranslator:
    def translate(self, text, target):
        return f"{target}: {text}"

    def translate_many(self, text, targets):
        return {target: self.translate(text, target) for target in targets}


class FakeASR:
    def __init__(self):
        self.calls = 0

    def transcribe(self, audio, final, utterance):
        self.calls += 1
        return "Проверка."
