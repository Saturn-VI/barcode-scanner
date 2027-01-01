"""Tests for barcode decoding, keyboard typing, and CLI image mode."""

from __future__ import annotations

import io
from pathlib import Path

import barcode
from barcode.writer import ImageWriter
import cv2
import numpy as np
import pytest
import qrcode

from barcode_scanner.cli import main
from barcode_scanner.decoder import decode_frame
from barcode_scanner.typer import KeyboardTyper


def _make_code128_bgr(value: str) -> np.ndarray:
    buf = io.BytesIO()
    code = barcode.get("code128", value, writer=ImageWriter())
    code.write(buf, options={"write_text": False, "quiet_zone": 6.5})
    data = np.frombuffer(buf.getvalue(), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    assert img is not None
    return img


def _make_qr_bgr(value: str) -> np.ndarray:
    pil_img = qrcode.make(value).convert("RGB")
    rgb = np.array(pil_img)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _pyzbar_available() -> bool:
    try:
        from pyzbar import pyzbar  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


class _FakeController:
    def __init__(self) -> None:
        self.events: list[tuple[str, object]] = []

    def type(self, string: str) -> None:
        self.events.append(("type", string))

    def press(self, key: object) -> None:
        self.events.append(("press", key))

    def release(self, key: object) -> None:
        self.events.append(("release", key))


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_decode_code128_auto() -> None:
    img = _make_code128_bgr("123456")
    results = decode_frame(img, backend="auto")
    assert results
    assert results[0].data == "123456"


def test_decode_qr_zxing() -> None:
    img = _make_qr_bgr("LASA-418")
    results = decode_frame(img, backend="zxing")
    assert results
    assert results[0].data == "LASA-418"
    assert results[0].backend == "zxing-cpp"


def test_decode_degraded_low_contrast_image() -> None:
    img = _make_code128_bgr("987654")
    # Simulate dim, low-contrast, slightly soft webcam frame.
    low_contrast = np.clip(img.astype(np.float32) * 0.35 + 90.0, 0, 255).astype(np.uint8)
    blurred = cv2.GaussianBlur(low_contrast, (3, 3), sigmaX=0.8)
    results = decode_frame(blurred, backend="auto")
    assert results
    assert results[0].data == "987654"


@pytest.mark.skipif(not _pyzbar_available(), reason="libzbar system library not installed")
def test_decode_code128_pyzbar_directly() -> None:
    img = _make_code128_bgr("246810")
    results = decode_frame(img, backend="pyzbar", preprocess=True)
    assert results
    assert results[0].data == "246810"
    assert results[0].backend == "pyzbar"


@pytest.mark.skipif(not _pyzbar_available(), reason="libzbar system library not installed")
def test_pyzbar_default_symbols_exclude_pdf417() -> None:
    from barcode_scanner.decoder import _parse_pyzbar_symbols

    default_names = {sym.name for sym in _parse_pyzbar_symbols(None)}
    assert "PDF417" not in default_names
    assert "CODE128" in default_names

    explicit_names = {sym.name for sym in _parse_pyzbar_symbols(["PDF417"])}
    assert explicit_names == {"PDF417"}


def test_typer_cooldown_and_enter() -> None:
    ctrl = _FakeController()
    clock = _FakeClock(10.0)
    typer = KeyboardTyper(
        press_enter=True,
        prefix="",
        suffix="",
        controller=ctrl,
        enter_key="ENTER",
        clock=clock,
    )

    assert typer.cooldown_seconds == 10.0
    assert typer.emit("123456") is True
    assert typer.emit("123456") is False  # suppressed within cooldown
    assert typer.emit("654321") is True  # different barcode is allowed immediately

    clock.advance(9.9)
    assert typer.emit("123456") is False  # still within 10s cooldown

    clock.advance(0.2)
    assert typer.emit("123456") is True  # cooldown expired

    assert ctrl.events == [
        ("type", "123456"),
        ("press", "ENTER"),
        ("release", "ENTER"),
        ("type", "654321"),
        ("press", "ENTER"),
        ("release", "ENTER"),
        ("type", "123456"),
        ("press", "ENTER"),
        ("release", "ENTER"),
    ]


def test_typer_prefix_suffix_no_enter_and_interval() -> None:
    ctrl = _FakeController()
    sleeps: list[float] = []
    typer = KeyboardTyper(
        press_enter=False,
        prefix="ID:",
        suffix="!",
        cooldown_seconds=0.0,
        key_interval=0.01,
        controller=ctrl,
        enter_key="ENTER",
        sleeper=sleeps.append,
    )

    assert typer.emit("42") is True
    assert ctrl.events == [
        ("type", "I"),
        ("type", "D"),
        ("type", ":"),
        ("type", "4"),
        ("type", "2"),
        ("type", "!"),
    ]
    assert len(sleeps) == 6


def test_typer_dry_run_skips_controller() -> None:
    ctrl = _FakeController()
    typer = KeyboardTyper(dry_run=True, controller=ctrl, enter_key="ENTER")
    assert typer.emit("123456") is True
    assert ctrl.events == []


def test_cli_image_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    img_path = tmp_path / "student_id.png"
    cv2.imwrite(str(img_path), _make_code128_bgr("765432"))

    rc = main(["--image", str(img_path), "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "[DRY-RUN] 765432" in out


def test_cli_image_no_barcode(tmp_path: Path) -> None:
    blank_path = tmp_path / "blank.png"
    blank = np.full((200, 400, 3), 255, dtype=np.uint8)
    cv2.imwrite(str(blank_path), blank)

    rc = main(["--image", str(blank_path), "--dry-run"])
    assert rc == 1
