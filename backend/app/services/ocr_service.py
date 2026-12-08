"""Resilient OCR service for hour meters (моточасы, м/ч) and odometers (пробег, км).

Design guarantees:
- Never throws unhandled exceptions when OCR libraries, model weights, network, or photos are missing.
- Never fabricates random meter values.
- Supports local offline engines reading weights strictly inside `OCR_WEIGHTS_DIR`:
    1. ONNX digit / CRNN model (.onnx + optional manifest metadata)
    2. EasyOCR (offline mode, download_enabled=False)
    3. PaddleOCR (offline local model directories)
    4. Tesseract (pytesseract with local tessdata or system tessdata)
- Supports optional Gemini Vision fallback when `OCR_ENGINE` is `auto` or `gemini` and `GEMINI_API_KEY` is set.
- When unavailable or unconfident, returns a structured Russian reminder asking the driver to upload a clear photo
  OR enter readings manually in the START (начало смены) and STOP (конец смены) cells.
"""

from __future__ import annotations

import base64
import binascii
import importlib.util
import io
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from app.core.config import get_settings

logger = logging.getLogger(__name__)

MeterKind = Literal["hour_meter", "odometer"]
MeterStage = Literal["start", "stop", "both"]

WEIGHT_EXTENSIONS = {".onnx", ".pt", ".pth", ".traineddata", ".pdiparams", ".pdmodel", ".pb", ".bin"}
DEFAULT_CTC_ALPHABET = "0123456789."

_ENGINE_CACHE: Dict[str, Any] = {}


def _is_module_installed(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _safe_child_path(base_dir: Path, relative_path: str) -> Optional[Path]:
    """Confine any manifest-referenced path strictly inside `base_dir`."""
    try:
        base_resolved = base_dir.resolve()
        candidate = (base_resolved / relative_path).resolve()
        if candidate == base_resolved or candidate.is_relative_to(base_resolved):
            return candidate
    except Exception:
        return None
    return None


def _load_manifest(weights_dir: Path) -> Dict[str, Any]:
    manifest_path = _safe_child_path(weights_dir, "manifest.json")
    if not manifest_path or not manifest_path.is_file():
        return {"models": []}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception as exc:
        logger.warning("Не удалось прочитать manifest.json OCR: %s", exc)
    return {"models": []}


def _scan_weight_files(weights_dir: Path) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    if not weights_dir.exists() or not weights_dir.is_dir():
        return found
    base_resolved = weights_dir.resolve()
    for root, _dirs, files in os.walk(base_resolved):
        root_path = Path(root).resolve()
        if not (root_path == base_resolved or root_path.is_relative_to(base_resolved)):
            continue
        for fname in sorted(files):
            fpath = root_path / fname
            if fpath.suffix.lower() not in WEIGHT_EXTENSIONS:
                continue
            try:
                rel = fpath.relative_to(base_resolved).as_posix()
                size_mb = round(fpath.stat().st_size / (1024 * 1024), 2)
                engine_hint = "onnx"
                if fpath.suffix.lower() == ".traineddata":
                    engine_hint = "tesseract"
                elif fpath.suffix.lower() in {".pth", ".pt"}:
                    engine_hint = "easyocr"
                elif fpath.suffix.lower() in {".pdiparams", ".pdmodel"}:
                    engine_hint = "paddleocr"
                found.append(
                    {
                        "name": fname,
                        "relativePath": rel,
                        "engine": engine_hint,
                        "sizeMb": size_mb,
                    }
                )
            except OSError:
                continue
    return found


def _detect_tesseract_binary() -> bool:
    if not _is_module_installed("pytesseract"):
        return False
    try:
        import shutil
        return shutil.which("tesseract") is not None
    except Exception:
        return False


def get_ocr_status() -> Dict[str, Any]:
    """Return current OCR engine readiness, installed weights, and offline CLI hint."""
    settings = get_settings()
    weights_dir = settings.ocr_weights_path
    weights_files = _scan_weight_files(weights_dir)
    manifest = _load_manifest(weights_dir)

    libs = {
        "pillow": _is_module_installed("PIL"),
        "numpy": _is_module_installed("numpy"),
        "opencv": _is_module_installed("cv2"),
        "onnxruntime": _is_module_installed("onnxruntime"),
        "easyocr": _is_module_installed("easyocr"),
        "paddleocr": _is_module_installed("paddleocr"),
        "pytesseract": _is_module_installed("pytesseract"),
        "tesseractBinary": _detect_tesseract_binary(),
        "googleGenai": _is_module_installed("google.genai"),
    }

    has_onnx_weights = any(w["engine"] == "onnx" for w in weights_files)
    has_easyocr_weights = any(
        w["engine"] == "easyocr" or w["relativePath"].startswith("easyocr/") for w in weights_files
    )
    has_paddle_weights = any(
        w["engine"] == "paddleocr" or w["relativePath"].startswith("paddleocr/") for w in weights_files
    )
    has_tess_weights = any(w["engine"] == "tesseract" for w in weights_files)
    has_gemini_key = bool(settings.gemini_api_key.strip())

    ready_engines: List[str] = []
    if has_onnx_weights and libs["onnxruntime"] and libs["pillow"] and libs["numpy"]:
        ready_engines.append("onnx")
    if has_easyocr_weights and libs["easyocr"] and libs["pillow"] and libs["numpy"]:
        ready_engines.append("easyocr")
    if has_paddle_weights and libs["paddleocr"] and libs["pillow"] and libs["numpy"]:
        ready_engines.append("paddleocr")
    if libs["tesseractBinary"] and libs["pillow"] and (has_tess_weights or True):
        # System tessdata may exist even if no custom .traineddata was placed in ocr_weights/
        ready_engines.append("tesseract")
    if has_gemini_key and libs["googleGenai"]:
        ready_engines.append("gemini")

    engine_cfg = (settings.ocr_engine or "auto").strip().lower()
    if not settings.ocr_enabled or engine_cfg == "disabled":
        active_engine: Optional[str] = None
        ready = False
        reminder = (
            "OCR отключён в настройках сервера. Прикрепите фото счётчика для архива "
            "или введите показания вручную в ячейки START (начало смены) и STOP (конец смены)."
        )
    elif engine_cfg == "local":
        local_ready = [e for e in ready_engines if e != "gemini"]
        active_engine = local_ready[0] if local_ready else None
        ready = active_engine is not None
        reminder = (
            f"Локальный OCR готов (движок: {active_engine})."
            if ready
            else (
                "Локальные веса OCR не найдены. Загрузите изображение счётчика для проверки "
                "или введите показания вручную в ячейки START (начало смены) и STOP (конец смены)."
            )
        )
    elif engine_cfg in {"onnx", "easyocr", "paddleocr", "tesseract", "gemini"}:
        active_engine = engine_cfg if engine_cfg in ready_engines else None
        ready = active_engine is not None
        reminder = (
            f"OCR готов (движок: {active_engine})."
            if ready
            else (
                f"Движок OCR «{engine_cfg}» не установлен или отсутствуют веса. "
                "Загрузите фото счётчика или введите показания вручную в ячейки START (начало смены) и STOP (конец смены)."
            )
        )
    else:
        active_engine = ready_engines[0] if ready_engines else None
        ready = active_engine is not None
        reminder = (
            f"OCR активен (движок: {active_engine})."
            if ready
            else (
                "Веса OCR не подключены — бот работает в штатном ручном режиме. "
                "Загрузите фото счётчика или введите показания вручную в ячейки START (начало смены) и STOP (конец смены)."
            )
        )

    return {
        "enabled": bool(settings.ocr_enabled and engine_cfg != "disabled"),
        "engineConfigured": engine_cfg,
        "ready": ready,
        "activeEngine": active_engine,
        "readyEngines": ready_engines,
        "weightsDir": str(weights_dir),
        "weightsCount": len(weights_files),
        "weightsFiles": weights_files,
        "manifestModelsCount": len(manifest.get("models", [])) if isinstance(manifest.get("models"), list) else 0,
        "minConfidence": float(settings.ocr_min_confidence),
        "installedLibraries": libs,
        "manualFallbackAlwaysSafe": True,
        "cliCommand": "python backend/download_ocr_weights.py --status",
        "reminder": reminder,
    }


def _decode_and_validate_image(image_base64: str, max_mb: int) -> Tuple[Optional[bytes], Optional[str], Optional[str]]:
    """Decode base64 image, check byte size limit and magic bytes (JPEG/PNG/WEBP)."""
    raw = image_base64.strip()
    if "," in raw and raw.lower().startswith("data:image/"):
        raw = raw.split(",", 1)[1].strip()
    if not raw:
        return None, None, "Пустое изображение."

    max_bytes = max_mb * 1024 * 1024
    # Quick base64 length guard before decoding
    if len(raw) > int(max_bytes * 1.4) + 128:
        return None, None, f"Размер изображения превышает лимит {max_mb} МБ."

    try:
        img_bytes = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None, None, "Некорректный формат base64-изображения."

    if len(img_bytes) == 0:
        return None, None, "Файл изображения пустой."
    if len(img_bytes) > max_bytes:
        return None, None, f"Размер изображения превышает лимит {max_mb} МБ."

    if img_bytes.startswith(b"\xff\xd8\xff"):
        return img_bytes, "image/jpeg", None
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return img_bytes, "image/png", None
    if len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return img_bytes, "image/webp", None

    return None, None, "Поддерживаются только изображения PNG, JPEG или WEBP."


def _normalize_meter_text(text: str) -> str:
    trans = str.maketrans({
        "O": "0", "o": "0", "О": "0", "о": "0",
        "I": "1", "l": "1", "|": "1",
        "S": "5", "s": "5",
        "B": "8",
        "Z": "2",
        ",": ".",
    })
    return text.translate(trans)


def _extract_best_meter_value(
    candidates: List[Tuple[str, float]],
    previous_stop_value: Optional[float],
    meter_kind: MeterKind,
) -> Tuple[Optional[float], float, str]:
    """Parse numeric meter readings from OCR fragments and pick the most plausible reading."""
    parsed: List[Tuple[float, float, str]] = []
    max_sane = 2_000_000.0 if meter_kind == "odometer" else 200_000.0

    for raw_text, conf in candidates:
        cleaned = _normalize_meter_text(raw_text)
        # Merge digit groups separated by single spaces inside LCD/mechanical counters like "005 420.5"
        compact = re.sub(r"(?<=\d)\s+(?=\d)", "", cleaned)
        for token in re.findall(r"\d+(?:\.\d{1,2})?", compact):
            try:
                val = float(token)
            except ValueError:
                continue
            if val <= 0 or val > max_sane:
                continue
            # Prefer readings with 3+ digits for real meters unless previous_stop_value is tiny
            if val < 10 and (previous_stop_value is None or previous_stop_value >= 50):
                continue
            parsed.append((round(val, 1), max(0.0, min(1.0, float(conf))), raw_text.strip()))

    if not parsed:
        raw_joined = " | ".join(t.strip() for t, _ in candidates if t.strip())[:240]
        return None, 0.0, raw_joined

    if previous_stop_value is not None and previous_stop_value >= 0:
        max_shift_delta = 1500.0 if meter_kind == "odometer" else 48.0

        def _score(item: Tuple[float, float, str]) -> Tuple[int, float, float]:
            val, conf, _ = item
            delta = val - previous_stop_value
            in_expected_forward = 1 if (0.0 <= delta <= max_shift_delta) else 0
            closeness = -abs(delta)
            return (in_expected_forward, round(conf, 2), closeness)

        best = max(parsed, key=_score)
    else:
        # Prefer longer digit count + higher confidence
        best = max(parsed, key=lambda item: (round(item[1], 2), len(str(int(item[0])))))

    return best[0], round(best[1], 3), best[2]


def _run_onnx_ocr(img_bytes: bytes, weights_dir: Path) -> List[Tuple[str, float]]:
    import numpy as np
    import onnxruntime as ort
    from PIL import Image

    manifest = _load_manifest(weights_dir)
    onnx_path: Optional[Path] = None
    alphabet = DEFAULT_CTC_ALPHABET

    for item in manifest.get("models", []):
        if isinstance(item, dict) and item.get("engine") == "onnx" and item.get("relativePath"):
            candidate = _safe_child_path(weights_dir, str(item["relativePath"]))
            if candidate and candidate.is_file() and candidate.suffix.lower() == ".onnx":
                onnx_path = candidate
                if isinstance(item.get("alphabet"), str) and item["alphabet"]:
                    alphabet = item["alphabet"]
                break

    if onnx_path is None:
        for f in _scan_weight_files(weights_dir):
            if f["engine"] == "onnx":
                candidate = _safe_child_path(weights_dir, f["relativePath"])
                if candidate and candidate.is_file():
                    onnx_path = candidate
                    break

    if onnx_path is None:
        return []

    cache_key = f"onnx:{onnx_path}"
    session = _ENGINE_CACHE.get(cache_key)
    if session is None:
        session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        _ENGINE_CACHE[cache_key] = session

    inp = session.get_inputs()[0]
    shape = inp.shape
    # Determine expected H x W from standard NCHW [N, C, H, W] or NHWC [N, H, W, C]
    if len(shape) == 4 and (shape[1] in (1, 3)):
        channels = int(shape[1])
        height = int(shape[2]) if isinstance(shape[2], int) and shape[2] > 0 else 32
        width = int(shape[3]) if isinstance(shape[3], int) and shape[3] > 0 else 128
        nchw = True
    elif len(shape) == 4 and (shape[3] in (1, 3)):
        channels = int(shape[3])
        height = int(shape[1]) if isinstance(shape[1], int) and shape[1] > 0 else 32
        width = int(shape[2]) if isinstance(shape[2], int) and shape[2] > 0 else 128
        nchw = False
    else:
        return []

    pil_img = Image.open(io.BytesIO(img_bytes)).convert("L" if channels == 1 else "RGB")
    pil_img = pil_img.resize((width, height))
    arr = np.asarray(pil_img, dtype=np.float32) / 255.0
    if channels == 1:
        arr = arr[:, :, None]
    if nchw:
        arr = np.transpose(arr, (2, 0, 1))
    arr = arr[None, ...]

    outputs = session.run(None, {inp.name: arr})
    if not outputs:
        return []
    logits = np.asarray(outputs[0])
    # Greedy CTC decode for standard [T, 1, C] or [1, T, C] outputs
    if logits.ndim == 3:
        if logits.shape[0] == 1:
            seq = logits[0]
        elif logits.shape[1] == 1:
            seq = logits[:, 0, :]
        else:
            return []
        num_classes = seq.shape[-1]
        if num_classes < len(alphabet):
            return []
        # Softmax confidence
        shifted = seq - np.max(seq, axis=-1, keepdims=True)
        probs = np.exp(shifted) / np.sum(np.exp(shifted), axis=-1, keepdims=True)
        indices = np.argmax(probs, axis=-1)
        chars: List[str] = []
        confs: List[float] = []
        prev = -1
        for t, idx in enumerate(indices):
            i = int(idx)
            # Index 0 reserved for CTC blank when num_classes == len(alphabet) + 1
            if num_classes == len(alphabet) + 1:
                if i != 0 and i != prev and (i - 1) < len(alphabet):
                    chars.append(alphabet[i - 1])
                    confs.append(float(probs[t, i]))
            else:
                if i != prev and i < len(alphabet):
                    chars.append(alphabet[i])
                    confs.append(float(probs[t, i]))
            prev = i
        decoded = "".join(chars).strip()
        if decoded:
            avg_conf = sum(confs) / len(confs) if confs else 0.5
            return [(decoded, avg_conf)]
    return []


def _run_easyocr(img_bytes: bytes, weights_dir: Path) -> List[Tuple[str, float]]:
    import easyocr
    import numpy as np
    from PIL import Image

    model_dir = _safe_child_path(weights_dir, "easyocr")
    if model_dir is None or not model_dir.exists():
        model_dir = weights_dir

    cache_key = f"easyocr:{model_dir}"
    reader = _ENGINE_CACHE.get(cache_key)
    if reader is None:
        reader = easyocr.Reader(
            ["en"],
            gpu=False,
            model_storage_directory=str(model_dir),
            download_enabled=False,
            verbose=False,
        )
        _ENGINE_CACHE[cache_key] = reader

    arr = np.asarray(Image.open(io.BytesIO(img_bytes)).convert("RGB"))
    results = reader.readtext(arr, allowlist="0123456789., ")
    return [(str(text), float(conf)) for _bbox, text, conf in results if text]


def _run_paddleocr(img_bytes: bytes, weights_dir: Path) -> List[Tuple[str, float]]:
    import numpy as np
    from paddleocr import PaddleOCR
    from PIL import Image

    paddle_dir = _safe_child_path(weights_dir, "paddleocr")
    if paddle_dir is None or not paddle_dir.exists():
        return []
    det_dir = _safe_child_path(paddle_dir, "det")
    rec_dir = _safe_child_path(paddle_dir, "rec")

    kwargs: Dict[str, Any] = {"use_angle_cls": False, "lang": "en", "show_log": False}
    if det_dir and det_dir.exists():
        kwargs["det_model_dir"] = str(det_dir)
    if rec_dir and rec_dir.exists():
        kwargs["rec_model_dir"] = str(rec_dir)

    cache_key = f"paddleocr:{paddle_dir}"
    ocr = _ENGINE_CACHE.get(cache_key)
    if ocr is None:
        ocr = PaddleOCR(**kwargs)
        _ENGINE_CACHE[cache_key] = ocr

    arr = np.asarray(Image.open(io.BytesIO(img_bytes)).convert("RGB"))
    raw = ocr.ocr(arr, cls=False) or []
    out: List[Tuple[str, float]] = []
    for block in raw:
        if not block:
            continue
        for line in block:
            if len(line) >= 2 and isinstance(line[1], (list, tuple)) and len(line[1]) >= 2:
                out.append((str(line[1][0]), float(line[1][1])))
    return out


def _run_tesseract(img_bytes: bytes, weights_dir: Path) -> List[Tuple[str, float]]:
    import pytesseract
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(img_bytes)).convert("L")
    img = ImageOps.autocontrast(img)

    tess_dir = _safe_child_path(weights_dir, "tesseract")
    tess_config = "--psm 7 -c tessedit_char_whitelist=0123456789.,"
    if tess_dir and tess_dir.exists() and any(tess_dir.glob("*.traineddata")):
        tess_config = f'--tessdata-dir "{tess_dir}" {tess_config}'

    data = pytesseract.image_to_data(img, config=tess_config, output_type=pytesseract.Output.DICT)
    texts = data.get("text", [])
    confs = data.get("conf", [])
    out: List[Tuple[str, float]] = []
    for txt, cf in zip(texts, confs):
        t = str(txt or "").strip()
        if not t:
            continue
        try:
            c = max(0.0, float(cf)) / 100.0
        except (TypeError, ValueError):
            c = 0.0
        out.append((t, c))

    if not out:
        fallback_txt = pytesseract.image_to_string(img, config="--psm 6").strip()
        if fallback_txt:
            out.append((fallback_txt, 0.55))
    return out


def _run_gemini_vision(
    img_bytes: bytes,
    mime_type: str,
    meter_kind: MeterKind,
    equipment_type: str,
    api_key: str,
) -> List[Tuple[str, float]]:
    from google import genai
    from google.genai import types

    label = "одометр / пробег (км)" if meter_kind == "odometer" else "счётчик моточасов (м/ч)"
    prompt = (
        f"На фото приборная панель спецтехники ({equipment_type}). "
        f"Считай точное числовое значение: {label}. "
        'Верни строго JSON без пояснений: {"value": <число или null>, "confidence": <0..1>, "raw_text": "<строка>"}.'
    )
    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[
            types.Part.from_bytes(data=img_bytes, mime_type=mime_type),
            prompt,
        ],
    )
    txt = (resp.text or "").strip()
    match = re.search(r"\{.*\}", txt, re.DOTALL)
    if not match:
        return [(txt, 0.6)] if txt else []
    payload = json.loads(match.group(0))
    val = payload.get("value")
    conf = float(payload.get("confidence", 0.0) or 0.0)
    raw_text = str(payload.get("raw_text") or (val if val is not None else ""))
    if val is None:
        return []
    return [(str(val), conf), (raw_text, conf * 0.9)]


def _manual_fallback_response(
    *,
    status: str,
    available: bool,
    engine: str,
    meter_kind: MeterKind,
    stage: MeterStage,
    previous_stop_value: Optional[float],
    reminder: str,
    confidence: float = 0.0,
    raw_text: str = "",
    detected_value: Optional[float] = None,
) -> Dict[str, Any]:
    unit = "км" if meter_kind == "odometer" else "м/ч"
    return {
        "success": False,
        "available": available,
        "status": status,
        "mode": "manual_fallback",
        "needsManualInput": True,
        "engine": engine,
        "meterKind": meter_kind,
        "unit": unit,
        "stage": stage,
        "detectedValue": detected_value,
        "confidence": round(confidence, 3),
        "rawText": raw_text,
        "suggestedStartValue": previous_stop_value,
        "discrepancyWarning": None,
        "reminder": reminder,
        "weightsHint": None if available else "python backend/download_ocr_weights.py --status",
        "extractedData": None,
    }


def recognize_meter_image(
    *,
    image_base64: Optional[str],
    meter_kind: MeterKind = "hour_meter",
    equipment_type: str = "excavator",
    stage: MeterStage = "stop",
    previous_stop_value: Optional[float] = None,
) -> Dict[str, Any]:
    """Recognize an hour-meter or odometer photo or gracefully fall back to manual START/STOP entry."""
    settings = get_settings()
    unit = "км" if meter_kind == "odometer" else "м/ч"
    meter_label = "пробега (одометра)" if meter_kind == "odometer" else "моточасов"
    prev_hint = (
        f" В ячейку START автоматически подставлено значение STOP прошлой смены: {previous_stop_value:g} {unit}."
        if previous_stop_value is not None
        else ""
    )

    ocr_status = get_ocr_status()
    if not ocr_status["enabled"]:
        return _manual_fallback_response(
            status="disabled",
            available=False,
            engine="disabled",
            meter_kind=meter_kind,
            stage=stage,
            previous_stop_value=previous_stop_value,
            reminder=(
                f"Автоматическое распознавание (OCR) отключено. Загрузите фото счётчика {meter_label} для фиксации "
                f"или введите показания вручную в ячейки START (начало смены) и STOP (конец смены).{prev_hint}"
            ),
        )

    if not ocr_status["ready"]:
        return _manual_fallback_response(
            status="manual_required",
            available=False,
            engine="none",
            meter_kind=meter_kind,
            stage=stage,
            previous_stop_value=previous_stop_value,
            reminder=(
                f"Модуль OCR не настроен (веса модели не загружены). Загрузите изображение счётчика {meter_label} "
                f"или введите показания вручную в ячейки START (начало смены) и STOP (конец смены).{prev_hint}"
            ),
        )

    if not image_base64 or not image_base64.strip():
        return _manual_fallback_response(
            status="no_image",
            available=True,
            engine=str(ocr_status["activeEngine"] or "none"),
            meter_kind=meter_kind,
            stage=stage,
            previous_stop_value=previous_stop_value,
            reminder=(
                f"Прикрепите фото счётчика {meter_label} для распознавания "
                f"или введите показания вручную в ячейки START (начало смены) и STOP (конец смены).{prev_hint}"
            ),
        )

    img_bytes, mime_type, err = _decode_and_validate_image(image_base64, settings.ocr_max_image_mb)
    if err or img_bytes is None or mime_type is None:
        return _manual_fallback_response(
            status="invalid_image",
            available=True,
            engine=str(ocr_status["activeEngine"] or "none"),
            meter_kind=meter_kind,
            stage=stage,
            previous_stop_value=previous_stop_value,
            reminder=(
                f"{err or 'Файл не распознан.'} Загрузите фото в формате JPG/PNG/WEBP "
                f"или введите значения вручную в ячейки START (начало смены) и STOP (конец смены).{prev_hint}"
            ),
        )

    engine_cfg = ocr_status["engineConfigured"]
    ready_engines: List[str] = list(ocr_status["readyEngines"])
    if engine_cfg == "local":
        order = [e for e in ready_engines if e != "gemini"]
    elif engine_cfg in ready_engines:
        order = [engine_cfg]
    else:
        order = ready_engines

    weights_dir = settings.ocr_weights_path
    best_val: Optional[float] = None
    best_conf = 0.0
    best_raw = ""
    used_engine = order[0] if order else "none"

    for eng in order:
        try:
            if eng == "onnx":
                fragments = _run_onnx_ocr(img_bytes, weights_dir)
            elif eng == "easyocr":
                fragments = _run_easyocr(img_bytes, weights_dir)
            elif eng == "paddleocr":
                fragments = _run_paddleocr(img_bytes, weights_dir)
            elif eng == "tesseract":
                fragments = _run_tesseract(img_bytes, weights_dir)
            elif eng == "gemini":
                fragments = _run_gemini_vision(
                    img_bytes, mime_type, meter_kind, equipment_type, settings.gemini_api_key.strip()
                )
            else:
                fragments = []

            val, conf, raw_text = _extract_best_meter_value(fragments, previous_stop_value, meter_kind)
            if val is not None and conf >= best_conf:
                best_val, best_conf, best_raw, used_engine = val, conf, raw_text, eng
                if best_conf >= settings.ocr_min_confidence:
                    break
        except Exception as exc:
            logger.warning("Ошибка движка OCR '%s' (безопасный переход к ручному вводу): %s", eng, exc)
            continue

    if best_val is None or best_conf < settings.ocr_min_confidence:
        return _manual_fallback_response(
            status="low_confidence" if best_val is not None else "manual_required",
            available=True,
            engine=used_engine,
            meter_kind=meter_kind,
            stage=stage,
            previous_stop_value=previous_stop_value,
            confidence=best_conf,
            raw_text=best_raw,
            detected_value=best_val,
            reminder=(
                f"Не удалось уверенно распознать показания счётчика {meter_label} по фото"
                + (f" (черновой вариант: {best_val:g} {unit}, точность {int(best_conf * 100)}%). " if best_val is not None else ". ")
                + f"Загрузите более чёткое изображение или введите показания вручную в ячейки START (начало смены) и STOP (конец смены).{prev_hint}"
            ),
        )

    discrepancy_warning: Optional[str] = None
    if stage == "stop" and previous_stop_value is not None and best_val < previous_stop_value:
        discrepancy_warning = (
            f"Распознанное значение STOP ({best_val:g} {unit}) меньше START прошлой смены ({previous_stop_value:g} {unit}). "
            "Проверьте фото и при необходимости скорректируйте показания вручную."
        )

    detected_start = best_val if stage == "start" else previous_stop_value
    detected_end = best_val if stage == "stop" else None
    calc_delta = (
        round(max(0.0, detected_end - detected_start), 1)
        if detected_start is not None and detected_end is not None
        else None
    )

    return {
        "success": True,
        "available": True,
        "status": "verified" if not discrepancy_warning else "review_required",
        "mode": "ocr",
        "needsManualInput": bool(discrepancy_warning),
        "engine": used_engine,
        "meterKind": meter_kind,
        "unit": unit,
        "stage": stage,
        "detectedValue": best_val,
        "confidence": round(best_conf, 3),
        "rawText": best_raw,
        "suggestedStartValue": previous_stop_value,
        "discrepancyWarning": discrepancy_warning,
        "reminder": (
            discrepancy_warning
            or f"Показание счётчика ({stage.upper()}): {best_val:g} {unit} (точность {int(best_conf * 100)}%, движок {used_engine})."
        ),
        "weightsHint": None,
        "extractedData": {
            "hourMeterPhotoConfidence": round(best_conf, 3),
            "detectedStartHours": detected_start,
            "detectedEndHours": detected_end,
            "detectedValue": best_val,
            "calculatedWorkHours": calc_delta,
            "anomalyScore": round(max(0.0, 1.0 - best_conf), 3),
            "status": "verified" if not discrepancy_warning else "review_required",
            "engine": used_engine,
            "unit": unit,
        },
    }
