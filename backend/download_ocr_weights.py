#!/usr/bin/env python3
"""Загрузчик и менеджер весов OCR для счётчиков моточасов (м/ч) и пробега / одометра (км).

Позволяет подготовить папку `backend/ocr_weights/` для 100% оффлайн-распознавания
(Tesseract, EasyOCR, PaddleOCR или собственной ONNX-модели) либо проверить/импортировать
веса, скачанные вручную.

Примеры запуска:
  python backend/download_ocr_weights.py --status
  python backend/download_ocr_weights.py --engine tesseract
  python backend/download_ocr_weights.py --engine easyocr
  python backend/download_ocr_weights.py --engine paddleocr
  python backend/download_ocr_weights.py --import-file ./my_meter_crnn.onnx --engine-type onnx --name meter_crnn_v1
  python backend/download_ocr_weights.py --verify
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BACKEND_ROOT = Path(__file__).resolve().parent
DEFAULT_WEIGHTS_DIR = (BACKEND_ROOT / "ocr_weights").resolve()

ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "huggingface.co",
    "paddleocr.bj.bcebos.com",
}

TESSERACT_PRESETS: List[Dict[str, str]] = [
    {
        "name": "tesseract_eng_fast",
        "filename": "eng.traineddata",
        "subdir": "tesseract",
        "engine": "tesseract",
        "url": "https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata",
        "description": "Быстрая модель Tesseract для цифр и латиницы (одометр / моточасы)",
    },
    {
        "name": "tesseract_rus_fast",
        "filename": "rus.traineddata",
        "subdir": "tesseract",
        "engine": "tesseract",
        "url": "https://github.com/tesseract-ocr/tessdata_fast/raw/main/rus.traineddata",
        "description": "Быстрая модель Tesseract для кириллицы (подписи приборной панели)",
    },
]

MAX_DOWNLOAD_BYTES = 500 * 1024 * 1024  # 500 MB safety cap per file


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_target(base_dir: Path, *parts: str) -> Path:
    base = base_dir.resolve()
    target = (base.joinpath(*parts)).resolve()
    if not (target == base or target.is_relative_to(base)):
        raise ValueError(f"Небезопасный путь за пределами {base}: {target}")
    return target


def _validate_download_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError(f"Разрешены только HTTPS-источники: {url}")
    if parsed.hostname.lower() not in ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(
            f"Хост «{parsed.hostname}» не входит в доверенный список источников весов OCR."
        )


def _load_manifest(weights_dir: Path) -> Dict[str, Any]:
    path = _safe_target(weights_dir, "manifest.json")
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("models"), list):
                return data
        except Exception:
            pass
    return {"schemaVersion": 1, "updatedAt": None, "models": []}


def _save_manifest(weights_dir: Path, manifest: Dict[str, Any]) -> None:
    weights_dir.mkdir(parents=True, exist_ok=True)
    manifest["updatedAt"] = datetime.now(timezone.utc).isoformat()
    path = _safe_target(weights_dir, "manifest.json")
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def _upsert_manifest_entry(manifest: Dict[str, Any], entry: Dict[str, Any]) -> None:
    models: List[Dict[str, Any]] = manifest.setdefault("models", [])
    rel = entry["relativePath"]
    for idx, existing in enumerate(models):
        if existing.get("relativePath") == rel:
            models[idx] = entry
            return
    models.append(entry)


def _download_file(url: str, dest: Path) -> int:
    _validate_download_url(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "SpecialTech-ERP-OCR-Loader/1.0"})
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            final_url = resp.geturl()
            _validate_download_url(final_url)
            with tmp_path.open("wb") as out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise ValueError(f"Превышен лимит размера файла ({MAX_DOWNLOAD_BYTES // (1024 * 1024)} МБ).")
                    out.write(chunk)
        tmp_path.replace(dest)
        return total
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def download_tesseract(weights_dir: Path, manifest: Dict[str, Any]) -> bool:
    print("\n[Tesseract] Загрузка .traineddata для распознавания цифр и панели...")
    ok = True
    for item in TESSERACT_PRESETS:
        dest = _safe_target(weights_dir, item["subdir"], item["filename"])
        try:
            print(f"  -> {item['filename']} ({item['url']})")
            size = _download_file(item["url"], dest)
            digest = _sha256_file(dest)
            rel = dest.relative_to(weights_dir.resolve()).as_posix()
            _upsert_manifest_entry(
                manifest,
                {
                    "name": item["name"],
                    "engine": "tesseract",
                    "relativePath": rel,
                    "sizeBytes": size,
                    "sha256": digest,
                    "source": item["url"],
                    "description": item["description"],
                    "installedAt": datetime.now(timezone.utc).isoformat(),
                },
            )
            print(f"     OK: {size / (1024 * 1024):.2f} МБ · sha256={digest[:16]}...")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            ok = False
            print(f"     ОШИБКА: {exc}")
            print(
                f"     Оффлайн-способ: скачайте {item['filename']} вручную и выполните:\n"
                f"     python backend/download_ocr_weights.py --import-file <путь/{item['filename']}> --engine-type tesseract"
            )
    if shutil.which("tesseract") is None:
        print("  [!] Системный пакет Tesseract OCR не найден в PATH (Windows: UB-Mannheim installer, Ubuntu: apt install tesseract-ocr).")
    return ok


def download_easyocr(weights_dir: Path, manifest: Dict[str, Any]) -> bool:
    print("\n[EasyOCR] Подгрузка оффлайн-весов детектора CRAFT и распознавания цифр...")
    if not _has_module("easyocr"):
        print("  [!] Библиотека easyocr не установлена. Установите: pip install pillow numpy easyocr")
        return False
    target_dir = _safe_target(weights_dir, "easyocr")
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        import easyocr

        easyocr.Reader(
            ["en"],
            gpu=False,
            model_storage_directory=str(target_dir),
            download_enabled=True,
            verbose=True,
        )
        registered = 0
        for fpath in sorted(target_dir.glob("*.pth")):
            rel = fpath.relative_to(weights_dir.resolve()).as_posix()
            _upsert_manifest_entry(
                manifest,
                {
                    "name": f"easyocr_{fpath.stem}",
                    "engine": "easyocr",
                    "relativePath": rel,
                    "sizeBytes": fpath.stat().st_size,
                    "sha256": _sha256_file(fpath),
                    "source": "easyocr.Reader(['en'])",
                    "description": "Веса EasyOCR (оффлайн-режим)",
                    "installedAt": datetime.now(timezone.utc).isoformat(),
                },
            )
            registered += 1
        print(f"  OK: зарегистрировано файлов весов EasyOCR: {registered} ({target_dir})")
        return registered > 0
    except Exception as exc:
        print(f"  ОШИБКА загрузки EasyOCR: {exc}")
        return False


def download_paddleocr(weights_dir: Path, manifest: Dict[str, Any]) -> bool:
    print("\n[PaddleOCR] Подгрузка оффлайн-весов PP-OCR...")
    if not _has_module("paddleocr"):
        print("  [!] Библиотека paddleocr не установлена. Установите: pip install pillow numpy paddleocr paddlepaddle")
        return False
    target_dir = _safe_target(weights_dir, "paddleocr")
    det_dir = _safe_target(target_dir, "det")
    rec_dir = _safe_target(target_dir, "rec")
    det_dir.mkdir(parents=True, exist_ok=True)
    rec_dir.mkdir(parents=True, exist_ok=True)
    try:
        from paddleocr import PaddleOCR

        PaddleOCR(
            use_angle_cls=False,
            lang="en",
            det_model_dir=str(det_dir),
            rec_model_dir=str(rec_dir),
            show_log=False,
        )
        registered = 0
        for fpath in sorted(target_dir.rglob("*.pdiparams")):
            rel = fpath.relative_to(weights_dir.resolve()).as_posix()
            _upsert_manifest_entry(
                manifest,
                {
                    "name": f"paddleocr_{fpath.parent.name}",
                    "engine": "paddleocr",
                    "relativePath": rel,
                    "sizeBytes": fpath.stat().st_size,
                    "sha256": _sha256_file(fpath),
                    "source": "paddleocr(lang='en')",
                    "description": "Веса PaddleOCR (оффлайн-режим)",
                    "installedAt": datetime.now(timezone.utc).isoformat(),
                },
            )
            registered += 1
        print(f"  OK: зарегистрировано файлов весов PaddleOCR: {registered} ({target_dir})")
        return registered > 0
    except Exception as exc:
        print(f"  ОШИБКА загрузки PaddleOCR: {exc}")
        return False


def import_local_weight(
    weights_dir: Path,
    manifest: Dict[str, Any],
    source_file: str,
    engine_type: str,
    name: Optional[str],
    alphabet: Optional[str],
) -> bool:
    src = Path(source_file).expanduser().resolve()
    if not src.is_file():
        print(f"ОШИБКА: файл не найден: {src}")
        return False

    subdir_map = {
        "onnx": "onnx",
        "tesseract": "tesseract",
        "easyocr": "easyocr",
        "paddleocr": "paddleocr",
        "yolo": "onnx",
    }
    subdir = subdir_map[engine_type]
    dest = _safe_target(weights_dir, subdir, src.name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)

    digest = _sha256_file(dest)
    rel = dest.relative_to(weights_dir.resolve()).as_posix()
    entry: Dict[str, Any] = {
        "name": name or src.stem,
        "engine": "onnx" if engine_type == "yolo" else engine_type,
        "relativePath": rel,
        "sizeBytes": dest.stat().st_size,
        "sha256": digest,
        "source": f"local-import:{src.name}",
        "description": "Локально импортированные веса OCR",
        "installedAt": datetime.now(timezone.utc).isoformat(),
    }
    if alphabet:
        entry["alphabet"] = alphabet
    _upsert_manifest_entry(manifest, entry)
    _save_manifest(weights_dir, manifest)
    print(f"OK: импортировано {rel} ({dest.stat().st_size / (1024 * 1024):.2f} МБ · sha256={digest[:16]}...)")
    return True


def verify_manifest(weights_dir: Path, manifest: Dict[str, Any]) -> bool:
    models = manifest.get("models", [])
    if not models:
        print(f"В {weights_dir / 'manifest.json'} нет зарегистрированных весов OCR.")
        return True
    all_ok = True
    for item in models:
        rel = str(item.get("relativePath", ""))
        expected = str(item.get("sha256", ""))
        try:
            target = _safe_target(weights_dir, rel)
        except ValueError as exc:
            print(f"  [FAIL] {rel}: {exc}")
            all_ok = False
            continue
        if not target.is_file():
            print(f"  [MISSING] {rel}")
            all_ok = False
            continue
        actual = _sha256_file(target)
        if expected and actual != expected:
            print(f"  [HASH MISMATCH] {rel}: ожидалось {expected[:12]}..., получено {actual[:12]}...")
            all_ok = False
        else:
            print(f"  [OK] {rel} ({item.get('engine')}) · sha256={actual[:16]}...")
    return all_ok


def print_status(weights_dir: Path) -> None:
    manifest = _load_manifest(weights_dir)
    print(f"Директория весов OCR: {weights_dir}")
    print(f"Установленные библиотеки:")
    for mod in ("PIL", "numpy", "cv2", "onnxruntime", "easyocr", "paddleocr", "pytesseract", "google.genai"):
        print(f"  - {mod:14s}: {'OK' if _has_module(mod) else 'не установлен'}")
    print(f"  - tesseract bin : {'OK' if shutil.which('tesseract') else 'не найден в PATH'}")

    models = manifest.get("models", [])
    print(f"\nЗарегистрировано весов в manifest.json: {len(models)}")
    for m in models:
        size_mb = (m.get("sizeBytes") or 0) / (1024 * 1024)
        print(f"  - [{m.get('engine')}] {m.get('relativePath')} ({size_mb:.2f} МБ)")

    if not models:
        print(
            "\nПодсказка: если веса OCR не загружены, система и бот водителя НЕ ломаются — "
            "они напоминают загрузить фото счётчика или ввести показания вручную в поля START / STOP.\n"
            "Чтобы включить локальный OCR, выполните одну из команд:\n"
            "  python backend/download_ocr_weights.py --engine tesseract\n"
            "  python backend/download_ocr_weights.py --engine easyocr\n"
            "  python backend/download_ocr_weights.py --import-file ./model.onnx --engine-type onnx"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Менеджер и загрузчик весов OCR для счётчиков моточасов (м/ч) и пробега (км)."
    )
    parser.add_argument("--weights-dir", default=str(DEFAULT_WEIGHTS_DIR), help="Папка хранения весов OCR")
    parser.add_argument("--status", action="store_true", help="Показать статус библиотек и установленных весов")
    parser.add_argument(
        "--engine",
        choices=["tesseract", "easyocr", "paddleocr", "all"],
        help="Скачать открытые веса для выбранного OCR-движка",
    )
    parser.add_argument("--import-file", help="Импортировать локально скачанный файл весов (.onnx/.pth/.traineddata)")
    parser.add_argument(
        "--engine-type",
        choices=["onnx", "tesseract", "easyocr", "paddleocr", "yolo"],
        default="onnx",
        help="Тип движка для --import-file",
    )
    parser.add_argument("--name", help="Короткое имя модели в manifest.json")
    parser.add_argument("--alphabet", help="Алфавит CTC для ONNX-модели (по умолчанию '0123456789.')")
    parser.add_argument("--verify", action="store_true", help="Проверить целостность SHA-256 всех весов")

    args = parser.parse_args()
    weights_dir = Path(args.weights_dir).expanduser().resolve()
    weights_dir.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest(weights_dir)

    if args.import_file:
        return 0 if import_local_weight(weights_dir, manifest, args.import_file, args.engine_type, args.name, args.alphabet) else 1

    if args.engine:
        results = []
        if args.engine in ("tesseract", "all"):
            results.append(download_tesseract(weights_dir, manifest))
        if args.engine in ("easyocr", "all"):
            results.append(download_easyocr(weights_dir, manifest))
        if args.engine in ("paddleocr", "all"):
            results.append(download_paddleocr(weights_dir, manifest))
        _save_manifest(weights_dir, manifest)
        return 0 if any(results) else 1

    if args.verify:
        return 0 if verify_manifest(weights_dir, manifest) else 1

    print_status(weights_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
