"""Webcam barcode scanner that types decoded values as keyboard input."""

from .decoder import DecodedBarcode, decode_frame
from .typer import KeyboardTyper

__all__ = ["DecodedBarcode", "KeyboardTyper", "decode_frame"]
