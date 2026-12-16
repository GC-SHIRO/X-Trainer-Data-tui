"""Screw task: hold J1-J5 at a hand-aligned pose, only J6 and the gripper follow / act.

The operator aligns the J6 axis with the screw axis by teleoperation, then locks it. From then on
every 7-dof command (6 arm joints + gripper) gets its J1-J5 replaced by the locked values:
  * data collection: the leader's J1-J5 are ignored, recorded actions carry the locked values;
  * VLA inference: the model's J1-J5 outputs are masked the same way (`AxisLock.apply`).

The lock is saved as JSON so a run can be traced back to the pose it used.
"""
import datetime
import json
import os
from dataclasses import asdict, dataclass
from typing import List, Optional

import numpy as np

LOCKED = slice(0, 5)          # J1..J5 in a 7-dof joint vector
LOCKED_NAMES = ("J1", "J2", "J3", "J4", "J5")
LOCK_FILE = "axis_lock.json"
HISTORY_FILE = "axis_lock_history.jsonl"


@dataclass(frozen=True)
class AxisLock:
    joints: tuple             # J1..J5 in rad
    locked_at: str            # ISO time

    @classmethod
    def from_action(cls, action: np.ndarray) -> "AxisLock":
        return cls(joints=tuple(float(v) for v in np.asarray(action)[LOCKED]),
                   locked_at=datetime.datetime.now().isoformat(timespec="seconds"))

    def apply(self, action: np.ndarray) -> np.ndarray:
        """Copy of `action` with J1-J5 replaced by the locked values."""
        out = np.array(action, dtype=float, copy=True)
        out[LOCKED] = self.joints
        return out

    def to_dict(self) -> dict:
        d = asdict(self)
        d["joints"] = list(self.joints)
        d["joints_deg"] = [round(float(np.rad2deg(v)), 3) for v in self.joints]
        d["names"] = list(LOCKED_NAMES)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "AxisLock":
        return cls(joints=tuple(float(v) for v in d["joints"]), locked_at=d["locked_at"])

    def describe(self) -> str:
        return "  ".join(f"{n} {np.rad2deg(v):7.2f}°" for n, v in zip(LOCKED_NAMES, self.joints))


def save_lock(lock: AxisLock, directory: str) -> str:
    """Write `axis_lock.json` (current) and append to `axis_lock_history.jsonl`."""
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, LOCK_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(lock.to_dict(), f, ensure_ascii=False, indent=2)
    with open(os.path.join(directory, HISTORY_FILE), "a", encoding="utf-8") as f:
        f.write(json.dumps(lock.to_dict(), ensure_ascii=False) + "\n")
    return path


def load_lock(directory: str) -> Optional[AxisLock]:
    try:
        with open(os.path.join(directory, LOCK_FILE), encoding="utf-8") as f:
            return AxisLock.from_dict(json.load(f))
    except (OSError, ValueError, KeyError):
        return None


# --------------------------------------------------------------------------- presets
# Saved grasp poses (J1-J6), so the arm can go back to an aligned pose without re-aligning by hand.
PRESET_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "scripts", "dobot_config", "axis_presets.json")
PRESET_NAMES = ("J1", "J2", "J3", "J4", "J5", "J6")


@dataclass(frozen=True)
class Preset:
    name: str
    joints: tuple             # J1..J6 in rad
    saved_at: str

    def describe(self) -> str:
        return "  ".join(f"{n} {np.rad2deg(v):.1f}°" for n, v in zip(PRESET_NAMES, self.joints))

    def to_dict(self) -> dict:
        return {"name": self.name, "joints": list(self.joints),
                "joints_deg": [round(float(np.rad2deg(v)), 3) for v in self.joints],
                "saved_at": self.saved_at}


def load_presets(path: Optional[str] = None) -> List[Preset]:
    path = path or PRESET_FILE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for d in data.get("presets", []):
        try:
            joints = tuple(float(v) for v in d["joints"])
            if len(joints) == 6:
                out.append(Preset(str(d["name"]), joints, str(d.get("saved_at", ""))))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def save_presets(presets: List[Preset], path: Optional[str] = None) -> None:
    path = path or PRESET_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"presets": [p.to_dict() for p in presets]}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def put_preset(name: str, joints, path: Optional[str] = None) -> Preset:
    """Add a preset, replacing one with the same name."""
    p = Preset(name, tuple(float(v) for v in np.asarray(joints)[:6]),
               datetime.datetime.now().isoformat(timespec="seconds"))
    presets = [q for q in load_presets(path) if q.name != name] + [p]
    save_presets(presets, path)
    return p


def delete_preset(name: str, path: Optional[str] = None) -> None:
    save_presets([q for q in load_presets(path) if q.name != name], path)


class LockedAgent:
    """Wraps the leader agent: act() returns the leader pose with J1-J5 replaced while locked.

    Everything that drives the follower from the leader (approach on servo start, the servo
    loop, the jump / safety checks, recording) goes through act(), so it all sees the lock."""

    def __init__(self, agent):
        self._agent = agent
        self.lock: Optional[AxisLock] = None

    def act(self, obs) -> np.ndarray:
        action = np.array(self._agent.act(obs), dtype=float, copy=True)
        return self.lock.apply(action) if self.lock is not None else action

    def __getattr__(self, name):
        return getattr(self._agent, name)
