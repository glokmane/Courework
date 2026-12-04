"""Download the original checkpoints and convert NLLB once."""

import argparse
import shutil
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--whisper", choices=("base", "small"), default="small")
    parser.add_argument("--models", type=Path, default=Path(__file__).resolve().parent / "models")
    parser.add_argument("--source", type=Path, help="Local original NLLB checkpoint")
    parser.add_argument("--skip-whisper", action="store_true")
    args = parser.parse_args()

    from huggingface_hub import snapshot_download

    args.models.mkdir(parents=True, exist_ok=True)
    nllb = args.models / "nllb-ct2"
    if not (nllb / "model.bin").exists():
        import torch
        from ctranslate2.converters import TransformersConverter

        name = "facebook/nllb-200-distilled-600M"
        download = str(args.source.resolve()) if args.source else snapshot_download(name, allow_patterns=[
            "*.json", "sentencepiece.bpe.model", "pytorch_model.bin",
        ])
        with tempfile.TemporaryDirectory(dir=args.models) as temp:
            output = Path(temp) / "converted"
            TransformersConverter(
                download, copy_files=["tokenizer.json", "tokenizer_config.json",
                                      "special_tokens_map.json", "sentencepiece.bpe.model"],
            ).convert(str(output), quantization="int8")
            if nllb.exists():
                raise FileExistsError(f"Choose an empty model destination: {nllb}")
            shutil.move(output, nllb)
    if not args.skip_whisper:
        snapshot_download(
            f"Systran/faster-whisper-{args.whisper}",
            local_dir=args.models / f"whisper-{args.whisper}",
            allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary.*", "preprocessor_config.json"],
        )
    print(args.models.resolve())


if __name__ == "__main__":
    main()
