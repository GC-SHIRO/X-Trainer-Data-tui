"""Collector for the screw task: CollectorSession plus a hand-aligned J1-J5 axis lock.

Flow (keyboard `a` in the TUI):
  1. servo normally (A long) and move the master arm until the J6 axis lines up with the screw
     and the open gripper straddles two flats of the grip;
  2. lock (`a` while servoing): J1-J5 are frozen at the follower's current command; from now on
     only J6 and the gripper follow the master arm;
  3. record (B) - recording is refused while the axis is not locked;
  4. unlock (`a`) only while not servoing: otherwise the follower would jump to wherever the
     master arm's J1-J5 have drifted. The next servo start interpolates back to the leader.

A lock lives for one session: every new connection starts unlocked and must be aligned again.

Presets (key `p`): a saved J1-J6 grasp pose. "Move to preset" (axis locked, servo off, not recording) drives
the follower there slowly by joint interpolation and locks J1-J5 at it, so a session can start
from a known aligned pose without aligning by hand. "Save" stores the follower's current J1-J6.
The axis must be locked before the move: unlocked, the next servo start would let J1-J5 follow
the leader again and the follower would jump away from the preset.
"""
import os
import threading
from typing import Optional, Tuple

import numpy as np

from dobot_control.axis_lock import AxisLock, LockedAgent, Preset, put_preset, save_lock
from dobot_control.collector import CollectorSession
from dobot_control.motion import GRIPPER, _move_to
from dobot_control.safety import check_command


class ScrewCollectorSession(CollectorSession):
    def __init__(self, settings, backend: str = "real"):
        super().__init__(settings, backend)
        self._lock_request: Optional[str] = None      # "lock" | "unlock", handled in the loop thread
        self._request_mutex = threading.Lock()
        self._preset_request: Optional[Tuple[str, object]] = None   # ("save", name) | ("move", Preset)
        self.axis_lock: Optional[AxisLock] = None

    # ------------------------------------------------------------- setup
    def _connect(self) -> None:
        super()._connect()
        # route every leader read through the lock (approach, servo, checks, recording)
        self.agent = LockedAgent(self.agent)
        self.buttons._agent = self.agent

    def _project_dir(self) -> str:
        return os.path.dirname(self.state.save_dir)    # <save_root>/<project>

    # ------------------------------------------------------------- requests from the UI
    def request_lock_toggle(self) -> str:
        """Called from the UI thread. Returns a message for the user (the loop applies it)."""
        st = self.state
        if st.phase != "running":
            return "请先连接（c）"
        if self.axis_lock is None:
            if not st.servo:
                return "请先长按 A 开始同步，把夹爪对准螺丝轴线后再锁定"
            req = "lock"
        else:
            if st.servo:
                return "请先长按 A 停止同步，再解除轴线锁定"
            req = "unlock"
        with self._request_mutex:
            self._lock_request = req
        return "正在锁定轴线..." if req == "lock" else "正在解除轴线锁定..."

    def request_preset_save(self, name: str) -> str:
        if self.state.phase != "running":
            return "请先连接（c）"
        with self._request_mutex:
            self._preset_request = ("save", name)
        return "正在保存当前位置..."

    def request_preset_move(self, preset: Preset) -> str:
        st = self.state
        if st.phase != "running":
            return "请先连接（c）"
        if st.recording:
            return "请先停止录制，再移动到预存位置"
        if self.axis_lock is None:
            return "请先锁定轴线（同步中按 a），再移动到预存位置，否则从臂会瞬移"
        if st.servo:
            return "请先长按 A 停止同步，再移动到预存位置"
        with self._request_mutex:
            self._preset_request = ("move", preset)
        return "正在移动到预存位置..."

    def _handle_preset(self, kind: str, arg) -> None:
        if kind == "save":
            q = np.asarray(self.env.get_obs()["joint_positions"], dtype=float)
            p = put_preset(arg, q[:6])
            self.log("info", f"已保存预存位置「{p.name}」：{p.describe()}")
            return
        preset: Preset = arg
        if self._servoing() or self.state.recording:
            self.log("warn", "同步或录制中，已取消移动到预存位置")
            return
        if self.axis_lock is None:
            self.log("warn", "轴线未锁定，已取消移动到预存位置：先同步并按 a 锁定")
            return
        q = np.asarray(self.env.get_obs()["joint_positions"], dtype=float)
        target = np.r_[np.asarray(preset.joints, dtype=float), q[GRIPPER]]
        warnings = check_command(target, target, 1.0, self.state.robot_type, self.settings.safety)
        if warnings:
            self.log("warn", f"预存位置「{preset.name}」未通过安全检查，未移动：" + "；".join(warnings))
            return
        self.log("info", f"从臂正在移动到预存位置「{preset.name}」...")
        _move_to(self.env, target)
        lock = AxisLock.from_action(target)
        save_lock(lock, self._project_dir())
        self.axis_lock = lock
        self.agent.lock = lock
        self.log("info", f"已到预存位置「{preset.name}」，轴线已锁定：{lock.describe()}")

    def _handle_requests(self) -> None:
        with self._request_mutex:
            req, self._lock_request = self._lock_request, None
            preset_req, self._preset_request = self._preset_request, None
        if preset_req is not None:
            self._handle_preset(*preset_req)
        if req == "lock" and self.axis_lock is None:
            if not self.state.servo or self._last_action is None:
                self.log("warn", "未在同步，无法锁定轴线")
                return
            lock = AxisLock.from_action(self._last_action)
            # The lock pose must itself pass the same checks every servo step runs (workspace,
            # J3 < 0); otherwise every step after locking would stop the session.
            pose = lock.apply(self._last_action)
            warnings = check_command(pose, pose, 1.0, self.state.robot_type, self.settings.safety)
            if warnings:
                self.log("warn", "锁定位姿未通过安全检查，未锁定：" + "；".join(warnings))
                return
            path = save_lock(lock, self._project_dir())
            self.axis_lock = lock
            self.agent.lock = lock
            self.log("info", f"轴线已锁定：{lock.describe()}")
            self.log("info", f"锁定位姿已保存：{path}")
        elif req == "unlock" and self.axis_lock is not None:
            if self.state.servo:
                self.log("warn", "同步中不能解除轴线锁定")
                return
            self.axis_lock = None
            self.agent.lock = None
            self.log("info", "轴线锁定已解除：下次开始同步时从臂会插值回主臂姿态")

    def _go_home(self) -> None:
        # n (back to the start pose) moves J1-J5 away from the locked pose: the lock is void.
        had_lock = self.axis_lock is not None
        super()._go_home()
        if had_lock and not self._servoing():
            self.axis_lock = None
            self.agent.lock = None
            self.log("info", "已回初始位，轴线锁定已解除，需要重新对准")

    # ------------------------------------------------------------- loop
    def _new_episode(self) -> None:
        # ButtonMonitor calls this under its lock right after setting what_to_do[2] = 1 on B.
        # Undo the start while the axis is not locked. The B path adds 1 to the press count
        # after this returns, so leave it even here: the count ends odd and the next B starts.
        if self.axis_lock is None:
            self.buttons.what_to_do[2] = 0
            self.buttons.keys_press_count[2] &= ~1
            self.log("warn", "轴线未锁定，不能录制：先对准螺丝轴线并按 a 锁定")
            return
        super()._new_episode()

    def _step(self) -> None:
        if self.buttons is not None:
            self._handle_requests()
            if self.axis_lock is None and self.buttons.snapshot()[2]:
                self.buttons.request_recording(False)
                self.log("warn", "轴线未锁定，已取消录制：先对准螺丝轴线并按 a 锁定")
        super()._step()

    def _write_meta(self, episode_dir: str) -> None:
        super()._write_meta(episode_dir)
        import json
        path = os.path.join(episode_dir, "meta.json")
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
        meta["task"] = "screw"
        meta["axis_lock"] = self.axis_lock.to_dict() if self.axis_lock else None
        with open(path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
