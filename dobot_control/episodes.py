"""Browse, check and discard recorded episodes.

Layout (written by CollectorSession, single-arm GelSight build):
    <save_root>/<project>/collect_data/<stamp>/{topImg,leftImg,gel1Img[,gel2Img]}/<idx>.jpg
                                              /observation/<idx>.pkl
                                              /meta.json   (streams; absent in older episodes)
Discarded episodes are moved to <save_root>/<project>/trash/<stamp> (never deleted here),
so they can be restored by moving the directory back.
"""
import datetime
import json
import os
import pickle
import shutil
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

REQUIRED_IMAGE_DIRS = ("topImg", "leftImg")
OBS_DIR = "observation"
DOF = 7
PKL_KEYS = {"joint_positions", "joint_velocities", "ee_pos_quat", "gripper_position", "control"}


def _ext(sub: str) -> str:
    return ".pkl" if sub == OBS_DIR else ".jpg"


def expected_subdirs(path: str) -> List[str]:
    """Image dirs listed in meta.json (or the required ones plus any *Img dir), then observation."""
    dirs = list(REQUIRED_IMAGE_DIRS)
    try:
        with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
            dirs = [s["dir"] for s in json.load(f)["streams"].values()]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        extra = sorted(e.name for e in os.scandir(path) if e.is_dir() and e.name.endswith("Img"))
    except OSError:
        extra = []
    return dirs + [d for d in extra if d not in dirs] + [OBS_DIR]


@dataclass
class EpisodeInfo:
    name: str
    path: str
    counts: Dict[str, int] = field(default_factory=dict)
    first_idx: Optional[int] = None
    last_idx: Optional[int] = None
    size_bytes: int = 0
    issues: List[str] = field(default_factory=list)
    verified: Optional[bool] = None       # None = not deep-checked yet

    @property
    def frames(self) -> int:
        return self.counts.get(OBS_DIR, 0)

    @property
    def ok(self) -> bool:
        return not self.issues

    @property
    def start_time(self) -> Optional[datetime.datetime]:
        try:
            return datetime.datetime.strptime(self.name, "%Y%m%d%H%M%S")
        except ValueError:
            return None


def _indices(d: str, ext: str) -> List[int]:
    out = []
    try:
        entries = list(os.scandir(d))
    except FileNotFoundError:
        return out
    for e in entries:
        stem, e_ext = os.path.splitext(e.name)
        if e_ext == ext and stem.isdigit():
            out.append(int(stem))
    return sorted(out)


def _dir_size(path: str) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def scan_episode(path: str) -> EpisodeInfo:
    """Fast structural check: every stream present, same frame indices, no gaps."""
    info = EpisodeInfo(name=os.path.basename(path.rstrip("/\\")), path=path)
    idx_sets = {}
    for sub in expected_subdirs(path):
        d = os.path.join(path, sub)
        if not os.path.isdir(d):
            info.issues.append(f"缺少 {sub}/")
            info.counts[sub] = 0
            continue
        idx = _indices(d, _ext(sub))
        idx_sets[sub] = idx
        info.counts[sub] = len(idx)
    obs = idx_sets.get(OBS_DIR, [])
    if obs:
        info.first_idx, info.last_idx = obs[0], obs[-1]
        if obs[-1] - obs[0] + 1 != len(obs):
            info.issues.append(f"帧号不连续（{obs[0]}..{obs[-1]} 中只有 {len(obs)} 帧）")
    elif OBS_DIR in idx_sets:
        info.issues.append("空 episode")
    ref = set(obs)
    for sub, idx in idx_sets.items():
        if sub != OBS_DIR and set(idx) != ref:
            info.issues.append(f"{sub}：{len(idx)} 张图像，observation {len(obs)} 帧")
    info.size_bytes = _dir_size(path)
    return info


def verify_episode(info: EpisodeInfo, max_frames: Optional[int] = None) -> EpisodeInfo:
    """Deep check: every pkl loads with the expected keys/shapes and every jpg is non-empty."""
    issues = []
    obs_dir = os.path.join(info.path, OBS_DIR)
    image_dirs = [d for d in expected_subdirs(info.path) if d != OBS_DIR]
    idx = _indices(obs_dir, ".pkl")
    if max_frames is not None:
        idx = idx[:max_frames]
    for i in idx:
        p = os.path.join(obs_dir, f"{i}.pkl")
        try:
            with open(p, "rb") as f:
                obs = pickle.load(f)
            missing = PKL_KEYS - set(obs)
            if missing:
                issues.append(f"{i}.pkl 缺少字段 {sorted(missing)}")
            elif np.asarray(obs["joint_positions"]).shape != (DOF,) or np.asarray(obs["control"]).shape != (DOF,):
                issues.append(f"{i}.pkl 数组形状不对（应为 {DOF} 维）")
        except Exception as e:
            issues.append(f"{i}.pkl 无法读取（{type(e).__name__}）")
        for sub in image_dirs:
            jp = os.path.join(info.path, sub, f"{i}.jpg")
            if os.path.exists(jp) and os.path.getsize(jp) == 0:
                issues.append(f"{sub}/{i}.jpg 是空文件")
        if len(issues) > 20:
            issues.append("……（超过 20 个问题，停止检查）")
            break
    info.issues = [x for x in info.issues if not x.startswith("深度检查：")] + [f"深度检查：{x}" for x in issues]
    info.verified = not issues
    return info


def list_episodes(save_dir: str) -> List[EpisodeInfo]:
    """All episodes in a collect_data directory, newest first."""
    if not os.path.isdir(save_dir):
        return []
    eps = [scan_episode(e.path) for e in os.scandir(save_dir) if e.is_dir()]
    return sorted(eps, key=lambda e: e.name, reverse=True)


def list_projects(save_root: str) -> List[str]:
    if not os.path.isdir(save_root):
        return []
    return sorted(e.name for e in os.scandir(save_root)
                  if e.is_dir() and os.path.isdir(os.path.join(e.path, "collect_data")))


def trash_dir_for(save_dir: str) -> str:
    """<project>/collect_data -> <project>/trash"""
    return os.path.join(os.path.dirname(os.path.normpath(save_dir)), "trash")


def trash_episode(info: EpisodeInfo, trash_dir: str) -> str:
    """Move an episode directory into trash_dir; returns the new path."""
    os.makedirs(trash_dir, exist_ok=True)
    dest = os.path.join(trash_dir, info.name)
    n = 1
    while os.path.exists(dest):
        dest = os.path.join(trash_dir, f"{info.name}_{n}")
        n += 1
    shutil.move(info.path, dest)
    return dest


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
