#!/usr/bin/env python3
"""Unit tests for esp32/tools/masko_pack.py interpolation and cadence helpers."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "tools"))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import masko_pack  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None

try:
    import cv2
except ImportError:
    cv2 = None


def _make_disc_frame(size: int, cx: float, cy: float, radius: float,
                     bg: tuple[int, int, int] = (0, 0, 0),
                     fg: tuple[int, int, int] = (240, 170, 40)):
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    alpha = np.clip(radius + 0.5 - dist, 0.0, 1.0)[..., None]
    bg_arr = np.array(bg, dtype=np.float32).reshape(1, 1, 3)
    fg_arr = np.array(fg, dtype=np.float32).reshape(1, 1, 3)
    return np.clip(fg_arr * alpha + bg_arr * (1.0 - alpha), 0, 255).round().astype(np.uint8)


def _make_orbit_frames(count: int, size: int = 128, radius: float = 16.0,
                       orbit: float = 28.0, bg: tuple[int, int, int] = (0, 0, 0),
                       on_twos: bool = False) -> list:
    frames = []
    center = size / 2.0
    for i in range(count):
        step = (i // 2) * 2 if on_twos else i
        angle = 2.0 * math.pi * step / count
        cx = center + orbit * math.cos(angle)
        cy = center + orbit * math.sin(angle)
        frames.append(_make_disc_frame(size, cx, cy, radius, bg=bg))
    return frames


@unittest.skipUnless(np is not None, "numpy not installed")
class CadenceTests(unittest.TestCase):
    def test_detect_cadence_animated_on_2s(self) -> None:
        frames = _make_orbit_frames(24, on_twos=True)
        stride, ratio = masko_pack.detect_cadence(frames, loop=True)
        self.assertEqual(stride, 2)
        self.assertGreaterEqual(ratio, 2.2)

    def test_detect_cadence_smooth_1s(self) -> None:
        frames = _make_orbit_frames(24, on_twos=False)
        stride, ratio = masko_pack.detect_cadence(frames, loop=True)
        self.assertEqual(stride, 1)
        self.assertLess(ratio, 2.2)

    def test_detect_cadence_odd_frame_count(self) -> None:
        frames = _make_orbit_frames(24, on_twos=True)
        frames.append(frames[0].copy())  # 25 frames (odd, matching 73-frame loops)
        stride, ratio = masko_pack.detect_cadence(frames, loop=True)
        self.assertEqual(stride, 2)
        self.assertGreaterEqual(ratio, 2.2)


@unittest.skipUnless(np is not None and cv2 is not None, "opencv-python / numpy not installed")
class InterpolateTests(unittest.TestCase):
    def test_interpolate_frames_loop_smoothness(self) -> None:
        bg = (16, 24, 32)
        keyframes = _make_orbit_frames(12, size=128, radius=16.0, orbit=28.0, bg=bg)
        out = masko_pack.interpolate_frames(keyframes, 60, loop=True, border_rgb=bg)

        self.assertEqual(len(out), 60)
        ratio = masko_pack.cadence_uniformity(out, loop=True, period=5)
        self.assertLess(ratio, 1.35)

        diffs = [
            float(np.mean(np.abs(out[(i + 1) % 60].astype(np.float32) - out[i].astype(np.float32))))
            for i in range(60)
        ]
        median_diff = float(np.median(diffs))
        seam_diff = diffs[-1]
        self.assertLessEqual(seam_diff, median_diff * 1.5)

        # Verify border_rgb is preserved in corners (no black border bleed).
        for f in out:
            for cy, cx in ((0, 0), (0, 127), (127, 0), (127, 127)):
                self.assertEqual(tuple(int(v) for v in f[cy, cx]), bg)

    def test_interpolate_frames_non_loop(self) -> None:
        keyframes = [
            _make_disc_frame(96, 24.0 + i * 9.0, 48.0, 12.0)
            for i in range(6)
        ]
        out = masko_pack.interpolate_frames(keyframes, 16, loop=False)

        self.assertEqual(len(out), 16)
        np.testing.assert_array_equal(out[0], keyframes[0])
        np.testing.assert_array_equal(out[-1], keyframes[-1])


@unittest.skipUnless(
    np is not None and cv2 is not None
    and shutil.which("ffmpeg") is not None
    and shutil.which("ffprobe") is not None,
    "requires ffmpeg, ffprobe, numpy, and opencv-python",
)
class EndToEndPackTests(unittest.TestCase):
    def test_end_to_end_build_verify_60fps(self) -> None:
        tool = os.path.join(TOOLS_DIR, "masko_pack.py")
        with tempfile.TemporaryDirectory() as tmp:
            src_mp4 = os.path.join(tmp, "twos.mp4")
            out_mkpk = os.path.join(tmp, "out.mkpk")

            frames = _make_orbit_frames(48, size=128, radius=16.0, orbit=28.0, on_twos=True)
            cmd = [
                "ffmpeg", "-hide_banner", "-y", "-v", "error",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "128x128", "-r", "24",
                "-i", "pipe:0",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
                src_mp4,
            ]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            _, err = proc.communicate(input=b"".join(f.tobytes() for f in frames))
            self.assertEqual(proc.returncode, 0, err.decode(errors="replace"))

            res_build = subprocess.run(
                [sys.executable, tool, "build", src_mp4,
                 "--fps", "60", "--interpolate", "--size", "128", "-o", out_mkpk],
                capture_output=True, text=True,
            )
            self.assertEqual(res_build.returncode, 0, res_build.stdout + res_build.stderr)
            self.assertIn("stride=2", res_build.stdout)

            res_verify = subprocess.run(
                [sys.executable, tool, "verify", out_mkpk],
                capture_output=True, text=True,
            )
            self.assertEqual(res_verify.returncode, 0, res_verify.stdout + res_verify.stderr)

            with open(out_mkpk, "rb") as f:
                hdr = masko_pack.read_header(f.read())
            self.assertEqual(hdr["fps_num"], 60)
            self.assertEqual(hdr["frame_count"], 120)
            self.assertTrue(hdr["header_crc_ok"])

            preview_mp4 = os.path.join(tmp, "preview.mp4")
            res_preview = subprocess.run(
                [sys.executable, tool, "preview", out_mkpk, "-o", preview_mp4],
                capture_output=True, text=True,
            )
            self.assertEqual(res_preview.returncode, 0, res_preview.stdout + res_preview.stderr)
            self.assertGreater(os.path.getsize(preview_mp4), 0)
            self.assertAlmostEqual(masko_pack.probe_fps(preview_mp4), 60.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
