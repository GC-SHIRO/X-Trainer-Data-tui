"""Short-press A to lock/unlock the (left) master hand and print its calibrated joint angles,
e.g. to adjust the handle. Same as the TUI calibration tab "手柄检查".

    python scripts/3_just_buttonA.py
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

import time

import numpy as np

from dobot_control.calibration import HandCheck


def main() -> None:
    hc = HandCheck(log=lambda level, msg: print(f"[{level.upper()}] {msg}", flush=True))
    hc.start()
    try:
        while True:
            s = hc.snapshot()
            if s.error:
                break
            if s.joints is not None:
                deg = "  ".join(f"{v:7.1f}" for v in np.rad2deg(s.joints[:6]))
                print(f"{'unlocked' if s.unlocked else 'locked  '}  joints(deg) {deg}  trigger {s.joints[6]:.2f}",
                      flush=True)
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        hc.stop()


if __name__ == "__main__":
    main()
