# barcode-scanner

Captures barcodes from a webcam (or an image file) and types the decoded value as simulated keyboard input (plus `Enter` by default).

## Requirements

- Python **3.11+**
- [`uv`](https://docs.astral.sh/uv/)
- For `pyzbar` on Debian/Ubuntu:
  ```bash
  sudo apt-get install -y libzbar0t64   # Ubuntu 24.04+ / Debian 13+
  # or on Debian 12 (bookworm):
  sudo apt-get install -y libzbar0
  ```
  (If you skip `libzbar`, `--backend auto` automatically falls back to `zxing-cpp`.)

## Usage

```bash
# Install dependencies into a uv-managed venv
uv sync

# Continuous webcam scanner with live preview (press q / Esc to quit)
uv run barcode-scanner

# Take frames until one barcode is decoded, type it + Enter, and exit
uv run barcode-scanner --once

# Test safely without typing into another window
uv run barcode-scanner --dry-run

# Decode from an existing image file
uv run barcode-scanner --image card.png --dry-run

# Force a specific backend or disable pyzbar preprocessing
uv run barcode-scanner --backend pyzbar
uv run barcode-scanner --backend zxing
uv run barcode-scanner --backend pyzbar --no-preprocess
```

### Useful flags

| Flag | Default | Description |
| --- | --- | --- |
| `--camera N` | `0` | Webcam index (`--list-cameras` probes 0–5) |
| `--width` / `--height` | `1280` / `720` | Requested webcam resolution |
| `--backend` | `auto` | `auto` (`pyzbar` + fallback to `zxing-cpp`), `pyzbar`, or `zxing` |
| `--once` | off | Decode one barcode, type it, and exit |
| `--timeout S` | none | Timeout in seconds for `--once` |
| `--cooldown S` | `10.0` | Minimum seconds before re-typing the same value |
| `--no-enter` | off | Skip pressing Enter after typing |
| `--delay S` | `0.0` | Wait before typing (handy for focusing the sign-in box) |
| `--no-preview` | off | Headless mode (no OpenCV window) |
| `--dry-run` | off | Print decoded values instead of sending keystrokes |
| `--debug-save PATH` | none | Save snapshot frame (`s` key in preview, or on `--once` timeout) |

## Development

```bash
uv sync --dev
uv run pytest
```
