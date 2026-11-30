"""GelSight Mini tactile sensor, read as a USB (UVC) camera through OpenCV.

The Mini enumerates as a webcam whose V4L2 name contains "GelSight Mini" and its serial,
e.g. "GelSight Mini R0B 2BNK-CE1Q". A device in [GELSIGHT] can be given as
  * a V4L2 name fragment (the serial, e.g. 2BNK-CE1Q) - looked up in /sys/class/video4linux,
  * a device path (/dev/video2 or /dev/v4l/by-id/...), or
  * a plain OpenCV index (2).
Frames are processed like gsrobotics' resize_crop_mini(): a border is cropped on every side
(the sensor edge is dark / distorted) and the rest is resized to the output size.
"""
import glob
import os
import sys
import threading
from dataclasses import dataclass
from typing import List, Optional, Tuple, Union

import cv2
import numpy as np

GELSIGHT_NAME = "GelSight Mini"


@dataclass
class GelSightDevice:
    path: str          # /dev/videoN
    name: str          # V4L2 card name, e.g. "GelSight Mini R0B 2BNK-CE1Q"

    @property
    def serial(self) -> str:
        """The Mini's serial, used as the ini value.

        V4L2 card names are "<product>: <product>" cut to 31 chars, e.g.
        "GelSight Mini R0B 2BNK-CE1Q: Ge", so take the last word before the first ':'."""
        words = self.name.split(":")[0].split()
        return words[-1] if words else self.path


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def list_gelsight_devices() -> List[GelSightDevice]:
    """Connected GelSight Minis (Linux only; one entry per sensor, metadata nodes skipped)."""
    out = []
    for d in sorted(glob.glob("/sys/class/video4linux/video*"),
                    key=lambda p: int("".join(ch for ch in os.path.basename(p) if ch.isdigit()) or 0)):
        name = _read(os.path.join(d, "name"))
        if GELSIGHT_NAME.lower() not in name.lower():
            continue
        if _read(os.path.join(d, "index")) not in ("", "0"):   # second node = UVC metadata
            continue
        out.append(GelSightDevice(path="/dev/" + os.path.basename(d), name=name))
    return out


def resolve_device(device: str) -> Union[int, str]:
    """Turn an ini value into something cv2.VideoCapture accepts."""
    device = device.strip()
    if not device:
        raise ValueError("未配置 GelSight 设备")
    if device.isdigit():
        return int(device)
    if device.startswith("/dev/"):
        return os.path.realpath(device)
    for dev in list_gelsight_devices():
        if device.lower() in dev.name.lower():
            return dev.path
    raise RuntimeError(f"找不到 GelSight 设备 {device!r}（已连接：" +
                       (", ".join(d.name for d in list_gelsight_devices()) or "无") + "）")


def crop_resize(img: np.ndarray, border: float, size: Tuple[int, int]) -> np.ndarray:
    """Cut `border` (fraction of width/height) from every side, then resize to size=(w, h)."""
    h, w = img.shape[:2]
    bh, bw = int(h * border), int(w * border)
    if bh or bw:
        img = img[bh:h - bh, bw:w - bw]
    if (img.shape[1], img.shape[0]) != tuple(size):
        img = cv2.resize(img, tuple(size))
    return img


class GelSightCamera:
    """CameraDriver-compatible: read() -> (rgb, None)."""

    def __repr__(self) -> str:
        return f"GelSightCamera(device={self._device!r})"

    def __init__(self, device: str, size: Tuple[int, int] = (320, 240), border: float = 1 / 7,
                 warmup_frames: int = 10):
        self._device = device
        self._size = tuple(size)
        self._border = border
        self._lock = threading.Lock()
        src = resolve_device(device)
        api = cv2.CAP_V4L2 if sys.platform.startswith("linux") else cv2.CAP_ANY
        self._cap = cv2.VideoCapture(src, api)
        if not self._cap.isOpened():
            raise RuntimeError(f"无法打开 GelSight {device}（{src}）")
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # always hand out the newest frame
        for _ in range(warmup_frames):              # the first frames after open are dark
            self._grab()

    def _grab(self) -> np.ndarray:
        ok, frame = self._cap.read()
        if not ok or frame is None:
            raise RuntimeError(f"GelSight {self._device} 读取失败（设备断开？）")
        return frame

    def read(self, img_size: Optional[Tuple[int, int]] = None) -> Tuple[np.ndarray, None]:
        with self._lock:
            bgr = self._grab()
        img = crop_resize(bgr, self._border, img_size or self._size)
        return img[:, :, ::-1], None

    def stop(self) -> None:
        with self._lock:
            self._cap.release()


if __name__ == "__main__":
    devs = list_gelsight_devices()
    print("GelSight devices:", devs)
    cam = GelSightCamera(sys.argv[1] if len(sys.argv) > 1 else (devs[0].serial if devs else "0"))
    while True:
        rgb, _ = cam.read()
        cv2.imshow("gelsight", rgb[:, :, ::-1])
        if cv2.waitKey(1) == 27:
            break
    cam.stop()
