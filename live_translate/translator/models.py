import json
import os
import re
from collections import OrderedDict
from pathlib import Path

TARGETS = {"en": "eng_Latn", "zh": "zho_Hans"}


def load_glossary(path):
    if not path:
        return {}
    glossary = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(glossary, dict):
        raise ValueError("Глоссарий должен содержать объект JSON.")
    if isinstance(glossary.get("terms"), list):
        entries = [item["names"] for item in glossary["terms"]
                   if isinstance(item, dict) and isinstance(item.get("names"), dict)]
        return {names["ru"]: names for names in entries if isinstance(names.get("ru"), str)}
    return {term: values for term, values in glossary.items() if isinstance(values, dict)}


class Translator:
    def __init__(self, path, device="cpu", threads=2, glossary=None):
        from ctranslate2 import Translator as CTranslateTranslator
        from tokenizers import Tokenizer

        path = Path(path)
        if not (path / "model.bin").is_file():
            raise FileNotFoundError(f"Модель перевода отсутствует: {path}. См. README.md.")
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.engine = CTranslateTranslator(
            str(path), device=device, compute_type="int8" if device == "cpu" else "int8_float16",
            inter_threads=1, intra_threads=threads,
        )
        self.cache = OrderedDict()
        self.glossary = glossary or {}

    def translate(self, text, target):
        return self.translate_many(text, (target,))[target]

    def translate_many(self, text, targets):
        results, pending = {}, []
        for language in targets:
            key = text, language
            if key in self.cache:
                self.cache.move_to_end(key)
                results[language] = self.cache[key]
            else:
                pending.append(language)
        if not pending:
            return results
        text_for_model = " ".join(text.split())
        pieces = self.tokenizer.encode(text_for_model, add_special_tokens=False).tokens
        tokens = ["rus_Cyrl", *pieces, "</s>"]
        if len(tokens) > 160:
            raise ValueError("Разбейте длинный текст на более короткие предложения.")
        hypotheses = self.engine.translate_batch(
            [tokens] * len(pending), target_prefix=[[TARGETS[target]] for target in pending],
            beam_size=1, return_scores=False,
            max_decoding_length=min(192, max(32, 4 * len(tokens))) + 1,
        )
        for target, result in zip(pending, hypotheses, strict=True):
            translated = self._decode(result.hypotheses[0], text, target)
            results[target] = self.cache[text, target] = translated
            if len(self.cache) > 512:
                self.cache.popitem(last=False)
        return results

    def _decode(self, result, text, target):
        token_ids = [self.tokenizer.token_to_id(piece) for piece in result]
        if any(id_ is None for id_ in token_ids):
            raise RuntimeError("Словарь модели перевода не совпадает с токенизатором.")
        translated = self.tokenizer.decode(token_ids, skip_special_tokens=True).strip()
        if not translated:
            raise RuntimeError("Модель вернула пустой перевод.")
        for term, translations in self.glossary.items():
            preferred = translations.get(target)
            if isinstance(preferred, str) and term.casefold() in text.casefold():
                pattern = re.escape(term)
                if target == "en":
                    pattern = rf"(?<!\w){pattern}(?!\w)"
                translated = re.sub(pattern, lambda _: preferred, translated, flags=re.IGNORECASE)
        return translated


class Whisper:
    def __init__(self, model, device="cpu", beam=1, glossary=None, threads=None):
        from faster_whisper import WhisperModel

        if ("/" in model or "\\" in model) and not Path(model).is_dir():
            raise FileNotFoundError(f"Модель распознавания отсутствует: {model}. См. README.md.")
        self.beam = beam
        self.hotwords = ", ".join(glossary or ())[:300] or None
        self.engine = WhisperModel(
            model, device=device, compute_type="int8" if device == "cpu" else "int8_float16",
            cpu_threads=threads or max(1, min(4, (os.cpu_count() or 2) // 2)), num_workers=1,
            local_files_only=True,
        )

    def transcribe(self, audio, final, utterance=0):
        segments, _ = self.engine.transcribe(
            audio, language="ru", task="transcribe", beam_size=self.beam if final else 1,
            temperature=0.0, condition_on_previous_text=False, without_timestamps=True,
            hotwords=self.hotwords,
        )
        return " ".join(segment.text.strip() for segment in segments if segment.text.strip())


class Vosk:
    def __init__(self, path):
        from vosk import KaldiRecognizer, Model, SetLogLevel

        if not path.is_dir():
            raise FileNotFoundError(f"Модель Vosk отсутствует: {path}.")
        SetLogLevel(-1)
        self.make_recognizer = KaldiRecognizer
        model_path = str(path)
        if os.name == "nt":
            # The Windows Vosk library cannot always open an absolute Unicode path.
            try:
                relative = os.path.relpath(path)
                if relative.isascii():
                    model_path = relative
            except ValueError:
                pass  # The model is on another drive.
        try:
            self.model = Model(model_path)
        except Exception as exc:
            raise RuntimeError(f"Не удалось открыть Vosk: {path}. Проверьте каталог модели.") from exc
        self.utterance = None

    def transcribe(self, audio, final, utterance=0):
        if utterance != self.utterance:
            self.recognizer = self.make_recognizer(self.model, 16000)
            self.utterance, self.processed, self.finished = utterance, 0, []
        samples = (audio[self.processed:] * 32768).astype("<i2").tobytes()
        self.processed = len(audio)
        if samples and self.recognizer.AcceptWaveform(samples):
            self.finished.append(json.loads(self.recognizer.Result()).get("text", ""))
        if final:
            tail = json.loads(self.recognizer.FinalResult()).get("text", "")
            self.utterance = None
        else:
            tail = json.loads(self.recognizer.PartialResult()).get("partial", "")
        text = " ".join(part for part in (*self.finished, tail) if part)
        return text[:1].upper() + text[1:] + ("." if final and text else "")


def build_asr(args, glossary, vosk_path=None):
    if vosk_path:
        return Vosk(vosk_path)
    return Whisper(args.whisper, args.asr_device, args.beam, glossary, args.asr_threads)


def text_blocks(text, limit=200):
    """Split at paragraph, sentence and word boundaries with a bounded fallback."""
    for paragraph in text.splitlines():
        if not paragraph.strip():
            continue
        for sentence in re.split(r"(?<=[.!?…])\s+", paragraph.strip()):
            while len(sentence) > limit:
                cut = sentence.rfind(" ", 0, limit + 1)
                if cut < limit // 2:
                    cut = limit
                yield sentence[:cut]
                sentence = sentence[cut:].lstrip()
            if sentence:
                yield sentence
