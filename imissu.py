"""Show a selected photo or video as animated ASCII art in the terminal."""
import argparse
import math
import os
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np

try:
    import tkinter as tk
    from tkinter import filedialog
except ImportError:
    tk = None


def choose_media():
    if tk is None:
        return None
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    name = filedialog.askopenfilename(
        title="Choose a photo or video for the ASCII effect",
        initialdir=str(Path(__file__).resolve().parent),
        filetypes=[
            ("Photos and videos", "*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff *.mp4 *.mov *.avi *.mkv *.webm *.m4v"),
            ("All files", "*.*"),
        ],
    )
    root.destroy()
    return name or None


@contextmanager
def screen():
    restore = None
    if os.name == "nt" and sys.stdout.isatty():
        import ctypes
        from ctypes import wintypes
        import msvcrt

        kernel = ctypes.WinDLL("kernel32")
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdout.fileno()))
        mode = wintypes.DWORD()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)) or not kernel.SetConsoleMode(handle, mode.value | 4):
            raise SystemExit("Please run this in the VS Code terminal or Windows Terminal.")
        restore = mode.value
    try:
        sys.stdout.write("\033[?1049h\033[?25l\033[2J")
        sys.stdout.flush()
        yield
    finally:
        sys.stdout.write("\033[0m\033[?25h\033[?1049l")
        sys.stdout.flush()
        if restore is not None:
            kernel.SetConsoleMode(handle, restore)


def render(frame, palette, width, aspect, levels, fill=False, color=True, reveal_rows=None):
    cols, rows = shutil.get_terminal_size()
    cols, rows = max(1, cols), max(1, rows)
    limit = min(width or cols, cols)
    h, w = frame.shape[:2]
    if fill:
        ratio = limit / (rows * aspect)
        cw = min(w, max(1, round(h * ratio)))
        ch = min(h, max(1, round(w / ratio)))
        x, y = (w - cw) // 2, (h - ch) // 2
        frame = frame[y:y + ch, x:x + cw]
        size = limit, rows
    else:
        scale = min(limit / w, aspect * rows / h)
        size = max(1, round(w * scale)), max(1, round(h * scale / aspect))
    left, top = (cols - size[0]) // 2, (rows - size[1]) // 2
    small = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    low, high = np.percentile(gray, [1, 99])
    target = np.array([min(low, 65), max(high, 190)])
    if levels:
        target = 0.85 * levels[0] + 0.15 * target
    levels[:] = [target]
    low, high = target
    blur = cv2.GaussianBlur(gray, (5, 5), 1.0)
    sharp = cv2.addWeighted(gray, 1.75, blur, -0.75, 0)
    tone = np.clip((np.arange(256) - low) / (high - low), 0, 1)
    gray = np.rint(255 * tone ** 0.85).astype(np.uint8)[sharp]
    glyphs = palette[gray]
    lines = []
    if color:
        rgb = cv2.LUT(small, np.rint(255 * (np.arange(256) / 255) ** 0.7).astype(np.uint8))
    limit_rows = len(glyphs) if reveal_rows is None else min(reveal_rows, len(glyphs))
    for i, row in enumerate(glyphs[:limit_rows]):
        if color:
            line = "".join(
                f"\033[38;2;{r};{g};{b}m{chr(c)}" if c != 32 else " "
                for c, (b, g, r) in zip(row.tolist(), rgb[i].tolist())
            )
        else:
            line = row.tobytes().decode("ascii")
        lines.append(f"\033[{top + i + 1};{left + 1}H" + line)
    return "".join(lines) + "\033[0m", (cols, rows, size)


def poll_key():
    if os.name != "nt":
        return None
    import msvcrt
    if msvcrt.kbhit():
        return msvcrt.getwch().lower()
    return None


def wait_for_key():
    if os.name == "nt":
        import msvcrt
        while True:
            key = msvcrt.getwch()
            if key:
                return
    input("Press Enter to close the photo preview...")


def play_video(args, palette):
    video = cv2.VideoCapture(args.media)
    try:
        ok, frame = video.read()
        if not ok:
            raise SystemExit("Cannot read video. Check the file path and video format.")
        fps = video.get(cv2.CAP_PROP_FPS)
        if not math.isfinite(fps) or fps <= 0:
            fps = 30
        interval = 1 / (fps * args.speed)
        deadline = time.perf_counter()
        levels = []
        previous = None
        paused = False
        print("Video is playing as ASCII in the terminal. Press Q to stop, Space to pause/resume.")
        with screen():
            while ok:
                key = poll_key()
                if key in ("q", "\x1b"):
                    break
                if key == " ":
                    paused = not paused
                if paused:
                    time.sleep(0.03)
                    continue

                art, layout = render(frame, palette, args.width, args.aspect, levels, args.fill, not args.mono)
                time.sleep(max(0, deadline - time.perf_counter()))
                deadline = max(deadline + interval, time.perf_counter() + interval * 0.9)
                sys.stdout.write(("\033[2J" if previous != layout else "") + art)
                previous = layout
                sys.stdout.flush()
                ok, frame = video.read()
    finally:
        video.release()


def play_photo(args, palette):
    frame = cv2.imread(args.media)
    if frame is None:
        raise SystemExit("Cannot read photo. Try PNG, JPG, BMP, or WEBP.")
    levels = []
    art, layout = render(frame, palette, args.width, args.aspect, levels, args.fill, not args.mono)
    rows_to_reveal = layout[2][1]
    print("Photo is forming from ASCII dots in the terminal. Press any key to close it.")
    with screen():
        for visible in range(1, rows_to_reveal + 1):
            partial, _ = render(
                frame, palette, args.width, args.aspect, [], args.fill, not args.mono,
                reveal_rows=visible,
            )
            sys.stdout.write("\033[2J" + partial)
            sys.stdout.flush()
            time.sleep(0.035)
        wait_for_key()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", nargs="?", help="Optional photo or video path")
    parser.add_argument("--width", type=int, help="Maximum terminal columns")
    parser.add_argument("--speed", type=float, default=0.5, help="Video playback multiplier")
    parser.add_argument("--aspect", type=float, default=2, help="Font cell height divided by width")
    parser.add_argument("--chars", default=" .:;i!+*oxOX#%MW@", help="ASCII characters from dark to bright")
    parser.add_argument("--invert", action="store_true", help="Reverse brightness for light backgrounds")
    parser.add_argument("--fill", action="store_true", help="Crop the center to fill the terminal")
    parser.add_argument("--mono", action="store_true", help="Disable RGB colors")
    args = parser.parse_args()

    if not all(math.isfinite(x) and x > 0 for x in (args.speed, args.aspect)):
        parser.error("Speed and aspect must be positive finite numbers.")
    if (args.width is not None and args.width < 1) or len(args.chars) < 2 or not args.chars.isascii() or not args.chars.isprintable():
        parser.error("Use a positive width and at least two printable ASCII characters.")

    if not args.media:
        args.media = choose_media()
        if not args.media:
            sample = Path(__file__).resolve().with_name("video.mp4")
            if sample.is_file():
                args.media = str(sample)
            else:
                raise SystemExit("No photo or video selected.")

    media_path = Path(args.media).expanduser().resolve()
    if not media_path.is_file():
        raise SystemExit(f"File not found: {media_path}")
    args.media = str(media_path)
    chars = args.chars[::-1] if args.invert else args.chars
    palette = np.frombuffer(chars.encode("ascii"), dtype=np.uint8)[
        np.linspace(0, len(chars) - 1, 256).round().astype(int)
    ]

    if media_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}:
        play_photo(args, palette)
    elif media_path.suffix.lower() in {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}:
        play_video(args, palette)
    else:
        raise SystemExit("Choose a supported photo or video file.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
