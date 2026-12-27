"""Keyboard input typing with per-barcode cooldown debouncing."""

from __future__ import annotations

import time
from typing import Callable, Protocol


class _KeyControllerProtocol(Protocol):
    def type(self, string: str) -> None: ...
    def press(self, key: object) -> None: ...
    def release(self, key: object) -> None: ...


class KeyboardTyper:
    """Types decoded barcode strings as simulated keyboard input.

    Includes a cooldown tracker so holding a barcode in front of a webcam
    does not spam duplicate keystrokes (e.g. into lasarobotics/signin).
    """

    def __init__(
        self,
        *,
        press_enter: bool = True,
        prefix: str = "",
        suffix: str = "",
        cooldown_seconds: float = 10.0,
        delay_before_type: float = 0.0,
        key_interval: float = 0.0,
        dry_run: bool = False,
        controller: _KeyControllerProtocol | None = None,
        enter_key: object | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.press_enter = press_enter
        self.prefix = prefix
        self.suffix = suffix
        self.cooldown_seconds = cooldown_seconds
        self.delay_before_type = delay_before_type
        self.key_interval = key_interval
        self.dry_run = dry_run
        self._controller = controller
        self._enter_key = enter_key
        self._clock = clock
        self._sleeper = sleeper
        self._last_typed: dict[str, float] = {}

    def _ensure_controller(self) -> tuple[_KeyControllerProtocol, object]:
        if self._controller is None or self._enter_key is None:
            # Lazy-imported so headless/--dry-run/--image usage does not require a display server.
            from pynput.keyboard import Controller, Key

            if self._controller is None:
                self._controller = Controller()
            if self._enter_key is None:
                self._enter_key = Key.enter
        return self._controller, self._enter_key

    def should_emit(self, value: str) -> bool:
        """Return True if value is not currently within its cooldown window."""
        if self.cooldown_seconds <= 0:
            return True
        now = self._clock()
        last = self._last_typed.get(value)
        if last is None:
            return True
        return (now - last) >= self.cooldown_seconds

    def emit(self, value: str, *, force: bool = False) -> bool:
        """Type ``prefix + value + suffix`` (and optional Enter).

        Returns True if emitted, False if suppressed by cooldown.
        """
        if not value:
            return False
        if not force and not self.should_emit(value):
            return False

        payload = f"{self.prefix}{value}{self.suffix}"
        self._last_typed[value] = self._clock()

        if self.delay_before_type > 0:
            self._sleeper(self.delay_before_type)

        if self.dry_run:
            return True

        controller, enter_key = self._ensure_controller()
        if self.key_interval > 0:
            for ch in payload:
                controller.type(ch)
                self._sleeper(self.key_interval)
        else:
            controller.type(payload)

        if self.press_enter:
            controller.press(enter_key)
            controller.release(enter_key)

        return True
