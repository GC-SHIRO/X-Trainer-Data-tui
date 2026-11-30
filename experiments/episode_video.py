"""Render one recorded episode as a 3x2 overview video.

    Top row:    top camera | gel1 (GelSight) | left camera
    Bottom row: joints 1-3 (deg) | joints 4-6 (deg) | gripper (0-1), with a moving time cursor

    python experiments/episode_video.py <episode_dir>
    python experiments/episode_video.py <episode_dir> --fps 30

The video is written to output/<episode_name>.mp4 (output/ at the repo root), together with a
middle-frame still output/<episode_name>_preview.jpg.
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

import json
import pickle
from dataclasses import dataclass
from typing import List, Optional

import cv2
import numpy as np
import tyro

OUTPUT_DIR = os.path.join(BASE_DIR, "output")
W, H = 640, 480                                   # size of every cell
CELLS = (("top", "topImg"), ("gel1", "gel1Img"), ("left", "leftImg"))   # top row, left to right

COLORS = [(80, 80, 255), (80, 200, 80), (255, 150, 60)]   # BGR: red, green, blue
BG, GRID, AX, TXT = (24, 24, 24), (55, 55, 55), (140, 140, 140), (230, 230, 230)
ML, MR, MT, MB = 70, 20, 50, 40                   # plot margins: left, right, top, bottom
FONT = cv2.FONT_HERSHEY_SIMPLEX


@dataclass
class Args:
    episode: tyro.conf.Positional[str]           # episode directory (contains observation/, topImg/ ...)
    fps: Optional[float] = None                   # default: estimated from the observation file times
    out: Optional[str] = None                     # default: output/<episode_name>.mp4


def put(img, s, org, scale=0.6, color=TXT, th=1):
    """Text with a dark outline."""
    cv2.putText(img, s, org, FONT, scale, (0, 0, 0), th + 2, cv2.LINE_AA)
    cv2.putText(img, s, org, FONT, scale, color, th, cv2.LINE_AA)


def put_box(img, s, org, scale=0.7, th=2):
    """Text on a black box (readable on any camera image)."""
    (w, h), base = cv2.getTextSize(s, FONT, scale, th)
    x, y = org
    cv2.rectangle(img, (x - 6, y - h - 6), (x + w + 6, y + base + 4), (0, 0, 0), -1)
    cv2.putText(img, s, org, FONT, scale, TXT, th, cv2.LINE_AA)


class Plot:
    """One W x H line chart; the static part is drawn once, draw(i) adds the cursor."""

    def __init__(self, title: str, series: np.ndarray, names: List[str], unit: str, fps: float):
        self.series, self.names, self.unit = series, names, unit
        n = len(series)
        self.n = n
        lo, hi = float(series.min()), float(series.max())
        pad = max((hi - lo) * 0.1, 1.0 if unit else 0.01)
        self.lo, self.hi = lo - pad, hi + pad

        img = np.full((H, W, 3), BG, np.uint8)
        for k in range(6):                                        # y grid + labels
            v = self.lo + (self.hi - self.lo) * k / 5
            y = int(self.y(v))
            cv2.line(img, (ML, y), (W - MR, y), GRID, 1)
            put(img, f"{v:.0f}" if unit else f"{v:.2f}", (5, y + 5), 0.45, AX)
        for k in range(6):                                        # x grid + labels (seconds)
            x = ML + (W - ML - MR) * k // 5
            cv2.line(img, (x, MT), (x, H - MB), GRID, 1)
            put(img, f"{(n - 1) * k / 5 / fps:.0f}s", (x - 12, H - MB + 22), 0.45, AX)
        cv2.rectangle(img, (ML, MT), (W - MR, H - MB), AX, 1)
        xs = self.x(np.arange(n))
        for j in range(series.shape[1]):
            pts = np.stack([xs, self.y(series[:, j])], 1).astype(np.int32)
            cv2.polylines(img, [pts], False, COLORS[j], 2, cv2.LINE_AA)
        put(img, title, (ML, 30), 0.7, TXT, 2)
        self.base = img

    def x(self, i):
        return (ML + (W - ML - MR) * np.asarray(i) / max(self.n - 1, 1)).astype(np.int32)

    def y(self, v):
        return (H - MB - (H - MB - MT) * (np.asarray(v) - self.lo) / (self.hi - self.lo)).astype(np.int32)

    def draw(self, i: int) -> np.ndarray:
        img = self.base.copy()
        x = int(self.x(i))
        cv2.line(img, (x, MT), (x, H - MB), (255, 255, 255), 1)
        for j in range(self.series.shape[1]):
            v = float(self.series[i, j])
            cv2.circle(img, (x, int(self.y(v))), 5, COLORS[j], -1, cv2.LINE_AA)
            s = f"{self.names[j]} {v:7.1f}{self.unit}" if self.unit else f"{self.names[j]} {v:.3f}"
            put(img, s, (W - MR - 190, 30 + 22 * j), 0.55, COLORS[j], 1)
        return img


def stream_dirs(ep: str) -> dict:
    """{cell name: image folder}, from meta.json when present."""
    dirs = {name: d for name, d in CELLS}
    try:
        with open(os.path.join(ep, "meta.json"), encoding="utf-8") as f:
            for name, s in json.load(f).get("streams", {}).items():
                if name in dirs:
                    dirs[name] = s.get("dir", dirs[name])
    except (OSError, ValueError):
        pass
    return dirs


def estimate_fps(ep: str, frames: List[int]) -> float:
    """Recording rate from the observation file times (no timestamps are stored)."""
    t0, t1 = (os.path.getmtime(os.path.join(ep, "observation", f"{i}.pkl")) for i in (frames[0], frames[-1]))
    return (len(frames) - 1) / (t1 - t0) if t1 > t0 else 30.0


def camera_cell(ep: str, folder: str, i: int, label: str) -> np.ndarray:
    img = cv2.imread(os.path.join(ep, folder, f"{i}.jpg"))
    img = np.zeros((H, W, 3), np.uint8) if img is None else cv2.resize(img, (W, H))
    put_box(img, label, (12, 32), 0.8, 2)
    return img


def main(args: Args) -> int:
    ep = os.path.abspath(args.episode.rstrip("/\\"))
    obs_dir = os.path.join(ep, "observation")
    if not os.path.isdir(obs_dir):
        print(f"not an episode directory (no observation/): {ep}")
        return 1
    frames = sorted(int(f[:-4]) for f in os.listdir(obs_dir) if f.endswith(".pkl") and f[:-4].isdigit())
    if len(frames) < 2:
        print(f"too few frames in {obs_dir}: {len(frames)}")
        return 1

    q = []
    for i in frames:
        with open(os.path.join(obs_dir, f"{i}.pkl"), "rb") as f:
            q.append(pickle.load(f)["joint_positions"])
    q = np.asarray(q, dtype=float)                      # (N, 7): 6 joints (rad) + gripper
    n = len(frames)
    fps = args.fps or estimate_fps(ep, frames)
    print(f"{ep}: {n} frames, {fps:.1f} fps, {n / fps:.1f} s")

    deg = np.rad2deg(q[:, :6])
    plots = [Plot("Joints 1-3 (deg)", deg[:, 0:3], ["J1", "J2", "J3"], " deg", fps),
             Plot("Joints 4-6 (deg)", deg[:, 3:6], ["J4", "J5", "J6"], " deg", fps),
             Plot("Gripper (0-1)", q[:, 6:7], ["grip"], "", fps)]
    dirs = stream_dirs(ep)

    out = args.out or os.path.join(OUTPUT_DIR, os.path.basename(ep) + ".mp4")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    vw = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (3 * W, 2 * H))
    if not vw.isOpened():
        print(f"cannot open video writer for {out}")
        return 1
    try:
        for k, i in enumerate(frames):
            top = np.hstack([camera_cell(ep, dirs[name], i, name) for name, _ in CELLS])
            bottom = np.hstack([p.draw(k) for p in plots])
            canvas = np.vstack([top, bottom])
            put_box(canvas, f"frame {i}/{frames[-1]}  t={k / fps:.1f}s", (3 * W - 300, 32), 0.6, 1)
            vw.write(canvas)
            if k == n // 2:
                cv2.imwrite(os.path.splitext(out)[0] + "_preview.jpg", canvas)
            if k % 200 == 0:
                print(f"  {k}/{n}", flush=True)
    finally:
        vw.release()
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(tyro.cli(Args)))
