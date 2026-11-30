"""Make a smaller copy of the embedding model that fits on a free 512 MB server.

    uv run python -m copilot.quantize            # official 8-bit file -> models/jina-de-int8/
    uv run python -m copilot.quantize --self     # quantize it ourselves instead

The model's weights are stored as 32-bit floats (4 bytes each, ~640 MB). An 8-bit version
stores them as 1-byte integers plus scale factors, so the file is ~4x smaller and the
server needs ~350 MB instead of ~1 GB of memory.

Done carelessly, this ruins the model. Measured with compare_models (Nov 30), the answer
passage was in the top 5 for 36 of 49 questions with the original model, and for:
  - 1/49 with our first attempt (one scale factor per matrix, every layer quantized)
  - 18/49 with Jina's own 8-bit file (onnx/model_quantized.onnx on Hugging Face)
`--self` now uses gentler settings (see quantize_file). Re-measure after any change.

Always check the quality before using it:
    uv run python -m copilot.compare_models models/jina-de-int8

Use it by setting EMBEDDING_MODEL_PATH=models/jina-de-int8 in .env (or on the server).
Documents and questions must be embedded by the SAME model, so run `ingest load` again
after switching.
"""

import argparse
import shutil
from pathlib import Path

from copilot.embed import MODEL_NAME

OUTPUT_DIR = Path("models/jina-de-int8")
MODEL_FILE = Path("onnx/model.onnx")  # where fastembed expects the model inside the folder
OFFICIAL_INT8_FILE = "onnx/model_quantized.onnx"  # Jina's own 8-bit file on Hugging Face


def find_original_model() -> Path:
    """The folder fastembed downloaded the original model into (it contains onnx/model.onnx)."""
    from fastembed.common.utils import define_cache_dir

    cache = define_cache_dir()
    pattern = f"models--{MODEL_NAME.replace('/', '--')}/snapshots/*/{MODEL_FILE}"
    matches = sorted(cache.glob(pattern))
    if not matches:
        raise SystemExit(
            f"Original model not found under {cache}.\n"
            "Run something that loads it first, e.g. uv run python -m copilot.compare_models"
        )
    return matches[-1].parent.parent


def quantize_file(source: Path, target: Path) -> None:
    """Our own 8-bit version, with the settings that lose the least precision:

    - per_channel: one scale factor per output channel instead of one per whole matrix.
    - reduce_range: 7-bit weights. Many CPUs (older Intel ones, like many cloud servers)
      multiply 8-bit numbers in a way that can overflow; 7 bits avoids that.
    - MatMul only: the big matrix multiplications hold most of the weights. Leaving the
      word-embedding table and the small layers in full precision costs little space.
    """
    from onnxruntime.quantization import QuantType, quantize_dynamic

    target.parent.mkdir(parents=True, exist_ok=True)
    quantize_dynamic(
        source,
        target,
        weight_type=QuantType.QInt8,
        per_channel=True,
        reduce_range=True,
        op_types_to_quantize=["MatMul"],
    )


def download_official(target: Path) -> None:
    """Jina's own 8-bit file (~160 MB), downloaded once into the Hugging Face cache."""
    from huggingface_hub import hf_hub_download

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(hf_hub_download(MODEL_NAME, OFFICIAL_INT8_FILE), target)


def build(original: Path, output: Path = OUTPUT_DIR, ourselves: bool = False) -> Path:
    """Copy the tokenizer and config files, and put the 8-bit model next to them."""
    output.mkdir(parents=True, exist_ok=True)
    for item in original.iterdir():
        if item.is_file() and item.suffix != ".onnx":
            # copyfile copies only the contents, not the cache's read-only file permissions
            # (copying those made the next run fail with "Permission denied").
            shutil.copyfile(item.resolve(), output / item.name)
    (output / MODEL_FILE).unlink(missing_ok=True)  # replace any earlier version
    if ourselves:
        quantize_file((original / MODEL_FILE).resolve(), output / MODEL_FILE)
    else:
        download_official(output / MODEL_FILE)
    return output


def size_mb(path: Path) -> float:
    return path.stat().st_size / 1024 / 1024


def main() -> None:
    parser = argparse.ArgumentParser(prog="copilot.quantize")
    parser.add_argument("--self", dest="ourselves", action="store_true", help="quantize locally")
    args = parser.parse_args()

    original = find_original_model()
    print(f"Original: {original / MODEL_FILE} ({size_mb(original / MODEL_FILE):.0f} MB)")
    print("Quantizing..." if args.ourselves else f"Downloading Jina's {OFFICIAL_INT8_FILE}...")
    output = build(original, ourselves=args.ourselves)
    print(f"Done:     {output / MODEL_FILE} ({size_mb(output / MODEL_FILE):.0f} MB)")
    print("\nCheck quality: uv run python -m copilot.compare_models models/jina-de-int8")


if __name__ == "__main__":
    main()
