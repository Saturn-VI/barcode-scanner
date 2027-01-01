"""Barcode decoding with pyzbar preprocessing and optional zxing-cpp fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Iterator, Literal

import cv2
import numpy as np

Backend = Literal["auto", "pyzbar", "zxing"]


@dataclass(frozen=True)
class DecodedBarcode:
    """A single decoded barcode result."""

    data: str
    format: str
    backend: str
    polygon: list[tuple[int, int]] = field(default_factory=list)


def _to_grayscale(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 2:
        return frame
    if frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def _iter_preprocessed_variants(gray: np.ndarray, *, enabled: bool) -> Iterator[tuple[str, np.ndarray]]:
    """Yield progressively stronger preprocessed grayscale images for pyzbar.

    Raw frames are tried first so clean barcodes decode with zero overhead.
    Subsequent passes target common webcam failure modes: glare/uneven lighting
    (CLAHE), soft focus (unsharp mask), and low contrast/shadows (Otsu / adaptive).
    """
    yield ("raw", gray)
    if not enabled:
        return

    # 1. Local contrast boost (helps with glossy ID card glare & dim rooms).
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    yield ("clahe", enhanced)

    # 2. Unsharp mask (helps with slightly soft webcam focus).
    blurred = cv2.GaussianBlur(enhanced, (0, 0), sigmaX=1.5)
    sharpened = cv2.addWeighted(enhanced, 1.8, blurred, -0.8, 0)
    yield ("sharpen", sharpened)

    # 3. Otsu binary threshold (helps with low-contrast prints).
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    yield ("otsu", otsu)

    # 4. Adaptive threshold (helps with strong shadow gradients across a card).
    adaptive = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        11,
    )
    yield ("adaptive", adaptive)


def _import_pyzbar():
    try:
        from pyzbar import pyzbar  # type: ignore[import-untyped]
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "pyzbar could not be loaded. On Debian/Ubuntu install the system library with: "
            "sudo apt-get install -y libzbar0t64 (or libzbar0 on older releases)."
        ) from exc
    return pyzbar


_DEFAULT_EXCLUDED_ZBAR_SYMBOLS = frozenset({"NONE", "PARTIAL", "PDF417"})


def _parse_pyzbar_symbols(symbols: Iterable[str] | None):
    pyzbar = _import_pyzbar()
    if not symbols:
        # Exclude PDF417 by default to avoid zbar's noisy pdf417.c:89 assertion
        # warnings on Windows when background patterns mimic a PDF417 start marker.
        return [
            sym
            for sym in pyzbar.ZBarSymbol
            if sym.name not in _DEFAULT_EXCLUDED_ZBAR_SYMBOLS
        ]
    resolved = []
    for name in symbols:
        key = name.upper().replace("-", "")
        if not hasattr(pyzbar.ZBarSymbol, key):
            raise ValueError(f"Unknown pyzbar symbol type: {name}")
        resolved.append(getattr(pyzbar.ZBarSymbol, key))
    return resolved


def decode_with_pyzbar(
    frame: np.ndarray,
    *,
    symbols: Iterable[str] | None = None,
    preprocess: bool = True,
) -> list[DecodedBarcode]:
    """Decode barcodes from a BGR/grayscale image using pyzbar."""
    pyzbar = _import_pyzbar()
    resolved_symbols = _parse_pyzbar_symbols(symbols)
    gray = _to_grayscale(frame)

    for _variant_name, img in _iter_preprocessed_variants(gray, enabled=preprocess):
        raw_results = pyzbar.decode(img, symbols=resolved_symbols)
        if raw_results:
            decoded: list[DecodedBarcode] = []
            for item in raw_results:
                text = item.data.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                polygon = [(int(pt.x), int(pt.y)) for pt in item.polygon]
                decoded.append(
                    DecodedBarcode(
                        data=text,
                        format=str(item.type),
                        backend="pyzbar",
                        polygon=polygon,
                    )
                )
            if decoded:
                return deduplicate_barcodes(decoded)
    return []


def decode_with_zxing(frame: np.ndarray) -> list[DecodedBarcode]:
    """Decode barcodes from a BGR/grayscale image using zxing-cpp."""
    try:
        import zxingcpp
    except ImportError as exc:
        raise RuntimeError("zxing-cpp is not installed.") from exc

    gray = _to_grayscale(frame)
    results = zxingcpp.read_barcodes(gray)
    decoded: list[DecodedBarcode] = []
    for item in results:
        text = (item.text or "").strip()
        if not text:
            continue
        pos = item.position
        polygon = [
            (int(pos.top_left.x), int(pos.top_left.y)),
            (int(pos.top_right.x), int(pos.top_right.y)),
            (int(pos.bottom_right.x), int(pos.bottom_right.y)),
            (int(pos.bottom_left.x), int(pos.bottom_left.y)),
        ]
        decoded.append(
            DecodedBarcode(
                data=text,
                format=item.format.name,
                backend="zxing-cpp",
                polygon=polygon,
            )
        )
    return deduplicate_barcodes(decoded)


def deduplicate_barcodes(barcodes: Iterable[DecodedBarcode]) -> list[DecodedBarcode]:
    """Preserve order while removing duplicate (data, format) entries."""
    seen: set[tuple[str, str]] = set()
    unique: list[DecodedBarcode] = []
    for barcode in barcodes:
        key = (barcode.data, barcode.format)
        if key not in seen:
            seen.add(key)
            unique.append(barcode)
    return unique


def decode_frame(
    frame: np.ndarray,
    *,
    backend: Backend = "auto",
    symbols: Iterable[str] | None = None,
    preprocess: bool = True,
) -> list[DecodedBarcode]:
    """Decode barcodes using the selected backend.

    - ``pyzbar``: uses pyzbar (with optional multi-pass preprocessing).
    - ``zxing``: uses zxing-cpp directly (no system libzbar needed).
    - ``auto``: tries pyzbar first (with preprocessing), then falls back to
      zxing-cpp if nothing is decoded or if libzbar is unavailable.
    """
    if backend == "pyzbar":
        return decode_with_pyzbar(frame, symbols=symbols, preprocess=preprocess)
    if backend == "zxing":
        return decode_with_zxing(frame)

    if backend != "auto":
        raise ValueError(f"Unsupported backend: {backend!r}")

    pyzbar_error: Exception | None = None
    try:
        results = decode_with_pyzbar(frame, symbols=symbols, preprocess=preprocess)
        if results:
            return results
    except RuntimeError as exc:
        pyzbar_error = exc

    try:
        return decode_with_zxing(frame)
    except RuntimeError:
        if pyzbar_error is not None:
            raise pyzbar_error
        raise
