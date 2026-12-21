"""
OCR backends: Tesseract (default), PaddleOCR, EasyOCR.
AI models (PaddleOCR, EasyOCR) are faster on GPU and often more accurate on complex images.
"""

import logging
from typing import Optional, Callable

logger = logging.getLogger(__name__)

# Lazy-loaded engines (one per backend and language set)
_paddleocr_engine = None
_paddleocr_key = None
_easyocr_reader = None
_easyocr_key = None

# Tesseract language names (index.ocr_languages) to the codes EasyOCR and
# PaddleOCR use. Tesseract itself takes the setting as it is.
_SHORT_CODES = {
    "eng": "en", "ben": "bn", "hin": "hi", "mar": "mr", "nep": "ne", "tam": "ta", "tel": "te",
    "urd": "ur", "ara": "ar", "fra": "fr", "deu": "de", "spa": "es", "por": "pt", "ita": "it",
    "rus": "ru", "jpn": "ja", "kor": "ko", "chi_sim": "ch_sim", "chi_tra": "ch_tra",
}


def ocr_languages(value) -> list:
    """index.ocr_languages ("eng+ben+hin" or a list) as a list of Tesseract names."""
    if isinstance(value, (list, tuple)):
        langs = [str(v).strip() for v in value]
    else:
        langs = str(value or "eng").replace(",", "+").split("+")
    return [lang for lang in (x.strip() for x in langs) if lang] or ["eng"]


def _detect_gpu_for_paddle() -> bool:
    """Detect if PaddlePaddle can use GPU (CUDA)."""
    try:
        import paddle
        return paddle.device.is_compiled_with_cuda()
    except Exception:
        return False


def _detect_gpu_for_easyocr() -> bool:
    """Detect if EasyOCR can use GPU (CUDA only; MPS/Apple Silicon has limited support)."""
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:
        return False


def _tesseract_extract(file_path: str, languages=("eng",)) -> Optional[str]:
    """Extract text using pytesseract (Tesseract OCR)."""
    global _tesseract_fn
    try:
        import pytesseract
        from PIL import Image
    except ImportError as e:
        logger.debug(f"Tesseract dependencies not available: {e}")
        return None

    try:
        img = Image.open(file_path)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        lang = "+".join(languages)
        try:
            text = pytesseract.image_to_string(img, lang=lang)
        except pytesseract.TesseractError as e:
            if lang == "eng":
                raise
            # A missing language pack: say which, and read English instead.
            logger.warning(f"Tesseract could not use languages {lang!r} ({e}). Install their language "
                           f"packs (for example tesseract-ocr-ben, tesseract-ocr-hin); reading English only.")
            text = pytesseract.image_to_string(img, lang="eng")
        return text.strip() if text else None
    except Exception as e:
        logger.debug(f"Tesseract OCR failed for {file_path}: {e}")
        return None


def _paddleocr_extract(file_path: str, languages=("eng",)) -> Optional[str]:
    """Extract text using PaddleOCR (AI-based, faster on GPU)."""
    global _paddleocr_engine, _paddleocr_key
    try:
        from paddleocr import PaddleOCR
        import numpy as np
        from PIL import Image
    except ImportError as e:
        logger.debug(f"PaddleOCR dependencies not available: {e}")
        return None

    try:
        # PaddleOCR reads one language at a time: the first one that isn't English.
        others = [_SHORT_CODES.get(x, x) for x in languages if x != "eng"]
        lang = others[0] if others else "en"
        if _paddleocr_engine is None or _paddleocr_key != lang:
            use_gpu = _detect_gpu_for_paddle()
            logger.info(f"Initializing PaddleOCR (use_gpu={use_gpu})")
            _paddleocr_engine = PaddleOCR(
                use_angle_cls=True,
                lang=lang,
                use_gpu=use_gpu,
                show_log=False,
            )
            _paddleocr_key = lang

        img = Image.open(file_path)
        if img.mode != "RGB":
            img = img.convert("RGB")
        img_np = np.array(img)

        result = _paddleocr_engine.ocr(img_np, cls=True)
        if not result or result[0] is None:
            return None

        # result[0] = [[[bbox], (text, conf)], ...]
        texts = [line[1][0] for line in result[0]]
        return " ".join(texts).strip() or None
    except Exception as e:
        logger.debug(f"PaddleOCR failed for {file_path}: {e}")
        return None


def _easyocr_extract(file_path: str, languages=("eng",)) -> Optional[str]:
    """Extract text using EasyOCR (AI-based, good accuracy)."""
    global _easyocr_reader, _easyocr_key
    try:
        import easyocr
        from PIL import Image
    except ImportError as e:
        logger.debug(f"EasyOCR dependencies not available: {e}")
        return None

    try:
        langs = list(dict.fromkeys(_SHORT_CODES.get(x, x) for x in languages))
        if _easyocr_reader is None or _easyocr_key != langs:
            use_gpu = _detect_gpu_for_easyocr()
            logger.info(f"Initializing EasyOCR (gpu={use_gpu}, languages={langs})")
            _easyocr_reader = easyocr.Reader(langs, gpu=use_gpu)
            _easyocr_key = langs

        img = Image.open(file_path)
        if img.mode != "RGB":
            img = img.convert("RGB")
        import numpy as np
        img_np = np.array(img)

        detections = _easyocr_reader.readtext(img_np)
        # Filter by confidence, join text
        text = " ".join(
            t for (_, t, conf) in detections if conf >= 0.5
        ).strip()
        return text or None
    except Exception as e:
        logger.debug(f"EasyOCR failed for {file_path}: {e}")
        return None


def get_ocr_extractor(backend: str, languages="eng") -> Callable[[str], Optional[str]]:
    """
    Return OCR extract function for the given backend and languages
    (index.ocr_languages, such as "eng+ben+hin").
    Falls back to tesseract if the requested backend is unavailable.
    """
    backend = (backend or "tesseract").lower().strip()
    extractors = {
        "tesseract": _tesseract_extract,
        "paddleocr": _paddleocr_extract,
        "easyocr": _easyocr_extract,
    }
    fn = extractors.get(backend, _tesseract_extract)
    langs = tuple(ocr_languages(languages))
    return lambda file_path: fn(file_path, langs)
