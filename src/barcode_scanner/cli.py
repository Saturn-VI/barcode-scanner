"""CLI entry point for the webcam barcode scanner."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from .decoder import Backend, DecodedBarcode, decode_frame
from .typer import KeyboardTyper


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="barcode-scanner",
        description=(
            "Capture barcodes from a webcam (or image file) and type them as "
            "keyboard input. Designed for apps like lasarobotics/signin."
        ),
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=0,
        help="Webcam device index (default: 0).",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1280,
        help="Requested webcam width in pixels (default: 1280).",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=720,
        help="Requested webcam height in pixels (default: 720).",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "pyzbar", "zxing"),
        default="auto",
        help=(
            "Decoder backend: 'auto' tries pyzbar with preprocessing then falls "
            "back to zxing-cpp; 'pyzbar' uses only pyzbar; 'zxing' uses only zxing-cpp."
        ),
    )
    parser.add_argument(
        "--no-preprocess",
        action="store_true",
        help="Disable multi-pass image preprocessing (CLAHE, sharpen, thresholds) for pyzbar.",
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        default=None,
        help="Optional pyzbar symbol types to restrict decoding (e.g. CODE128 CODE39 QRCODE).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Capture until a barcode is decoded, type it, and exit.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Optional timeout in seconds when running with --once.",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=5,
        help="Number of initial camera frames to skip for auto-exposure warmup (default: 5).",
    )
    parser.add_argument(
        "--image",
        type=Path,
        default=None,
        help="Decode barcode(s) from an image file instead of the webcam.",
    )
    parser.add_argument(
        "--cooldown",
        type=float,
        default=10.0,
        help="Seconds before the same barcode can be typed again (default: 10.0).",
    )
    parser.add_argument(
        "--no-enter",
        action="store_true",
        help="Do not press Enter after typing the barcode.",
    )
    parser.add_argument(
        "--prefix",
        default="",
        help="Optional string typed before the barcode.",
    )
    parser.add_argument(
        "--suffix",
        default="",
        help="Optional string typed after the barcode.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.0,
        help="Seconds to wait before typing each decoded barcode (useful to focus a window).",
    )
    parser.add_argument(
        "--key-interval",
        type=float,
        default=0.0,
        help="Seconds between individual keystrokes (default: 0.0).",
    )
    parser.add_argument(
        "--no-preview",
        action="store_true",
        help="Run without opening the OpenCV preview window.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print decoded barcodes instead of typing them via keyboard input.",
    )
    parser.add_argument(
        "--debug-save",
        type=Path,
        default=None,
        help="Save the captured frame to this path when decoding fails or on exit.",
    )
    parser.add_argument(
        "--list-cameras",
        action="store_true",
        help="List available camera indices (0-5) and exit.",
    )
    return parser


def list_cameras(max_index: int = 6) -> int:
    found = []
    for idx in range(max_index):
        cap = cv2.VideoCapture(idx)
        if cap.isOpened():
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            found.append((idx, width, height))
        cap.release()
    if not found:
        print("No cameras detected.", file=sys.stderr)
        return 1
    for idx, width, height in found:
        print(f"Camera {idx}: {width}x{height}")
    return 0


def _draw_overlay(frame: np.ndarray, barcodes: Sequence[DecodedBarcode]) -> np.ndarray:
    canvas = frame.copy()
    for barcode in barcodes:
        if len(barcode.polygon) >= 2:
            pts = np.array(barcode.polygon, dtype=np.int32).reshape((-1, 1, 2))
            cv2.polylines(canvas, [pts], isClosed=True, color=(0, 220, 0), thickness=3)
            x, y = barcode.polygon[0]
            label = f"{barcode.data} ({barcode.format}, {barcode.backend})"
            cv2.putText(
                canvas,
                label,
                (max(x, 8), max(y - 10, 24)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (0, 220, 0),
                2,
                cv2.LINE_AA,
            )
    return canvas


def _handle_decoded(
    barcodes: Sequence[DecodedBarcode],
    typer: KeyboardTyper,
    *,
    force: bool = False,
) -> int:
    emitted = 0
    for barcode in barcodes:
        did_emit = typer.emit(barcode.data, force=force)
        if did_emit:
            action = "DRY-RUN" if typer.dry_run else "TYPED"
            print(
                f"[{action}] {barcode.data} "
                f"(format={barcode.format}, backend={barcode.backend})",
                flush=True,
            )
            emitted += 1
    return emitted


def _run_image_mode(args: argparse.Namespace, typer: KeyboardTyper) -> int:
    image = cv2.imread(str(args.image))
    if image is None:
        print(f"Error: could not read image file: {args.image}", file=sys.stderr)
        return 1

    barcodes = decode_frame(
        image,
        backend=args.backend,
        symbols=args.symbols,
        preprocess=not args.no_preprocess,
    )
    if not barcodes:
        print(f"No barcode found in {args.image}", file=sys.stderr)
        return 1

    _handle_decoded(barcodes, typer, force=True)
    return 0


def _open_camera(camera_index: int, width: int, height: int) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open webcam at index {camera_index}.")
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)
    return cap


def _run_webcam_mode(args: argparse.Namespace, typer: KeyboardTyper) -> int:
    try:
        cap = _open_camera(args.camera, args.width, args.height)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(
        f"Opened camera {args.camera} ({actual_w}x{actual_h}), "
        f"backend={args.backend}, preprocess={not args.no_preprocess}. "
        "Press 'q' or Esc in preview (or Ctrl+C) to quit.",
        flush=True,
    )

    show_preview = not args.no_preview
    backend: Backend = args.backend
    last_frame: np.ndarray | None = None
    start_time = time.monotonic()

    try:
        # Let auto-exposure / focus settle before attempting to decode.
        for _ in range(max(0, args.warmup)):
            cap.read()

        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                print("Error: failed to grab frame from webcam.", file=sys.stderr)
                return 1
            last_frame = frame

            barcodes = decode_frame(
                frame,
                backend=backend,
                symbols=args.symbols,
                preprocess=not args.no_preprocess,
            )

            if barcodes:
                emitted = _handle_decoded(barcodes, typer)
                if args.once and emitted > 0:
                    return 0

            if args.once and args.timeout is not None:
                if (time.monotonic() - start_time) >= args.timeout:
                    print("Timed out waiting for a barcode.", file=sys.stderr)
                    if args.debug_save is not None:
                        cv2.imwrite(str(args.debug_save), frame)
                        print(f"Saved last frame to {args.debug_save}", file=sys.stderr)
                    return 1

            if show_preview:
                display = _draw_overlay(frame, barcodes) if barcodes else frame
                cv2.imshow("Barcode Scanner (q/Esc to quit, s to save)", display)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    return 0
                if key == ord("s"):
                    out_path = args.debug_save or Path("debug_frame.png")
                    cv2.imwrite(str(out_path), frame)
                    print(f"Saved snapshot to {out_path}", flush=True)
    except KeyboardInterrupt:
        return 0
    finally:
        if args.debug_save is not None and last_frame is not None and args.once:
            cv2.imwrite(str(args.debug_save), last_frame)
        cap.release()
        if show_preview:
            cv2.destroyAllWindows()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_cameras:
        return list_cameras()

    typer = KeyboardTyper(
        press_enter=not args.no_enter,
        prefix=args.prefix,
        suffix=args.suffix,
        cooldown_seconds=args.cooldown,
        delay_before_type=args.delay,
        key_interval=args.key_interval,
        dry_run=args.dry_run,
    )

    if args.image is not None:
        return _run_image_mode(args, typer)

    return _run_webcam_mode(args, typer)


if __name__ == "__main__":
    raise SystemExit(main())
