import argparse
import os
from pathlib import Path


def main():
    def frame_timing(value):
        ms = int(value)
        if not 200 <= ms <= 2000 or ms % 20:
            raise argparse.ArgumentTypeError("Укажите 200–2000 мс с шагом 20 мс.")
        return ms

    base = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Живой перевод русского текста и речи")
    parser.add_argument("--nllb", type=Path, default=base / "models" / "nllb-ct2")
    parser.add_argument("--whisper", default=str(base / "models" / "whisper-small"))
    parser.add_argument("--vosk", type=Path, help="Каталог модели Vosk RU для потокового ASR")
    parser.add_argument("--asr-device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--asr-threads", type=int, choices=range(1, 13))
    parser.add_argument("--mt-device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--mt-threads", type=int, choices=range(1, 9),
                        default=max(1, min(4, (os.cpu_count() or 2) // 2)))
    parser.add_argument("--beam", type=int, choices=(1, 3), default=1)
    parser.add_argument("--first-ms", type=frame_timing)
    parser.add_argument("--update-ms", type=frame_timing)
    parser.add_argument("--silence-ms", type=frame_timing, default=320)
    parser.add_argument("--glossary", type=Path)
    parser.add_argument("--conference", action="store_true", help="Открыть вкладку конференции")
    subcommands = parser.add_subparsers(dest="command")
    bench = subcommands.add_parser("bench", help="Замер на WAV в темпе реального времени")
    bench.add_argument("wav", type=Path)
    bench.add_argument("--targets", nargs="+", choices=("en", "zh"), default=("en", "zh"))
    bench.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "bench":
            from .bench import run
        else:
            from .ui import run
        return run(args)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Ошибка запуска: {exc}\nСм. README.md для установки зависимостей и моделей.\n")


if __name__ == "__main__":
    raise SystemExit(main())
