from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

import numpy as np
from PIL import Image
from scipy.ndimage import binary_closing, gaussian_filter

_OCR_LOCK = threading.Lock()
_OCR_SWIFT = Path(__file__).resolve().parent / "ocr_helper.swift"
_OCR_BIN = Path(tempfile.gettempdir()) / "digikala_ocr_helper"

_HOMOGLYPHS = str.maketrans({
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
    "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X", "₽": "P",
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x",
    "Ł": "L", "Э": "3",
})


def _ensure_ocr_binary() -> Path:
    """Compile ocr_helper.swift into a temp binary if missing or outdated."""
    with _OCR_LOCK:
        if not _OCR_BIN.exists() or _OCR_BIN.stat().st_mtime < _OCR_SWIFT.stat().st_mtime:
            subprocess.run(
                ["swiftc", "-O", str(_OCR_SWIFT), "-o", str(_OCR_BIN)],
                check=True,
                capture_output=True,
                text=True,
            )
    return _OCR_BIN


def _preprocess_mask(mask: np.ndarray) -> Image.Image:
    """Convert a boolean foreground mask into a smoothed black-on-white OCR image."""
    h, w = mask.shape
    pad = 60
    canvas = np.full((h + 2 * pad, w + 2 * pad), 255.0, dtype=np.float32)
    canvas[pad : pad + h, pad : pad + w] = np.where(mask, 0.0, 255.0)
    smoothed = gaussian_filter(canvas, sigma=1.2)
    img = Image.fromarray(np.clip(smoothed, 0, 255).astype(np.uint8), mode="L")
    target_h = max(120, int(240 * canvas.shape[0] / canvas.shape[1]))
    return img.resize((240, target_h), Image.Resampling.LANCZOS)


def _extract_red_mask(pil_image: Image.Image) -> np.ndarray:
    """Isolate red text pixels and bridge horizontal scanline gaps."""
    arr = np.asarray(pil_image.convert("RGB"), dtype=np.int16)
    redness = arr[:, :, 0] - np.maximum(arr[:, :, 1], arr[:, :, 2])
    mask = redness > 35
    return binary_closing(mask, structure=np.ones((5, 3)))


def _clean_ocr_text(raw: str) -> str:
    """Normalize homoglyphs and strip characters unsafe for filenames."""
    text = raw.translate(_HOMOGLYPHS)
    for ch in (" | ", " ", "\t", "\n", "\r", ".", ":", "/", "\\"):
        text = text.replace(ch, "")
    return text.upper()


def _run_tesseract(img_path: Path) -> str:
    """Fallback OCR via tesseract with a strict character whitelist."""
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return ""
    res = subprocess.run(
        [
            tesseract,
            str(img_path),
            "stdout",
            "--psm",
            "6",
            "-c",
            "tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#&%+?",
        ],
        capture_output=True,
        text=True,
    )
    return _clean_ocr_text(res.stdout) if res.returncode == 0 else ""


def extract_text_from_image(pil_image: Image.Image) -> str:
    """Read the 2-line red code from a matched Digikala treasure-hunt image."""
    mask = _extract_red_mask(pil_image)
    full_img = _preprocess_mask(mask)
    use_vision = sys.platform == "darwin" and shutil.which("swiftc") is not None

    if not use_vision and not shutil.which("tesseract"):
        raise RuntimeError(
            "OCR requires tesseract on Linux. Install it with: sudo apt install tesseract-ocr"
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        full_png = tmp / "full.png"
        full_img.save(full_png)

        if use_vision:
            ocr_bin = _ensure_ocr_binary()
            res = subprocess.run(
                [str(ocr_bin), str(full_png)],
                capture_output=True,
                text=True,
            )
            raw = res.stdout.split("\t", 1)[1].strip() if "\t" in res.stdout else ""
            text = _clean_ocr_text(raw)

            # If Vision missed the bottom line, fall back to tesseract on the bottom half.
            if len(text) < 6:
                mid = mask.shape[0] // 2
                bot_png = tmp / "bot.png"
                _preprocess_mask(mask[mid:, :]).save(bot_png)
                bot_text = _run_tesseract(bot_png)
                if bot_text and bot_text not in text:
                    text = f"{text}{bot_text}"
        else:
            text = _run_tesseract(full_png)

    return text
