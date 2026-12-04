import json
import math
import threading
import wave
from time import monotonic, sleep

from .audio import FRAME, FRAME_SECONDS, RATE, SpeechSession, timing_for, web_vad
from .engine import SpeechTranslation, TranslationWorker
from .models import Translator, build_asr, load_glossary


def distribution(values):
    if not values:
        return None
    ordered = sorted(values)
    return {
        f"p{int(percent * 100)}_ms": round(1000 * ordered[math.ceil(len(ordered) * percent) - 1], 1)
        for percent in (0.50, 0.95)
    }


def benchmark(args):
    import numpy as np

    targets = tuple(dict.fromkeys(args.targets))
    translations, timing, errors = [], [], []
    model_ready, done = threading.Event(), threading.Event()
    initial = monotonic()
    glossary = load_glossary(args.glossary)
    asr = build_asr(args, glossary, args.vosk)
    timing_options = timing_for(args, bool(args.vosk))
    asr.transcribe(np.zeros(RATE, dtype=np.float32), True)
    worker = TranslationWorker(lambda: Translator(args.nllb, args.mt_device, args.mt_threads, glossary))

    def failed(exc):
        errors.append(str(exc))
        done.set()
        model_ready.set()

    steps = [
        lambda model, _, t=target: model.translate("Перевод готов.", t) for target in targets
    ]
    steps.append(lambda model, _: model_ready.set())
    worker.submit(2, lambda: True, steps, failed)
    try:
        if not model_ready.wait(120) or errors:
            raise RuntimeError(errors[0] if errors else "Превышено время загрузки перевода.")
        warming = monotonic() - initial

        def capture(segment, target, result, waited, spent):
            now = monotonic()
            translations.append({
                "segment": segment.id, "target": target, "final": segment.final,
                "from_start_s": now - segment.started,
                "from_end_s": max(0, now - segment.ended),
                "wait_s": waited, "inference_s": spent,
            })

        def metric(stage, id_, final, waited, spent):
            timing.append({
                "stage": stage, "segment": id_, "final": final,
                "wait_s": waited, "inference_s": spent,
            })

        speech = SpeechTranslation(worker, targets, lambda: not errors, capture, failed)
        with wave.open(str(args.wav), "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (RATE, 1, 2):
                raise ValueError("Для замера нужен WAV: PCM 16 бит, 16 кГц, моно.")
            session = SpeechSession(
                asr, web_vad(), lambda segment: speech.submit(segment) if segment.text else None,
                failed, metric, timing=timing_options,
            )
            frame_end = monotonic()
            try:
                while pcm := source.readframes(FRAME):
                    if errors:
                        break
                    frame_end += FRAME_SECONDS
                    sleep(max(0, frame_end - monotonic()))
                    session.accept(pcm.ljust(FRAME * 2, b"\x00"), frame_end)
            finally:
                session.finish()
                session.wait()
        worker.submit(3, lambda: True, [lambda model, _: done.set()], failed)
        if not done.wait(120) or errors:
            raise RuntimeError(errors[0] if errors else "Перевод не опустошил очередь за 120 с.")
        summary = {}
        for target in targets:
            first = {}
            final = []
            for entry in translations:
                if entry["target"] != target:
                    continue
                first.setdefault(entry["segment"], entry["from_start_s"])
                if entry["final"]:
                    final.append(entry["from_end_s"])
            summary[target] = {
                "segments": len(final),
                "first_translation": distribution(list(first.values())),
                "final_translation": distribution(final),
            }
        return {
            "warmup_s": round(warming, 3), "dropped_audio_blocks": session.dropped,
            "settings": {"asr": "vosk" if args.vosk else str(args.whisper),
                         "asr_device": "cpu" if args.vosk else args.asr_device, "mt_device": args.mt_device,
                         "beam": args.beam if not args.vosk else None, **timing_options},
            "translation": summary, "asr_events": timing, "translation_events": translations,
        }
    finally:
        worker.close()


def run(args):
    result = json.dumps(benchmark(args), ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    else:
        print(result)
