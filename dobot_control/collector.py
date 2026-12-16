"""Teleoperation + recording core, shared by the CLI (experiments/run_control.py) and the TUI.

Single-arm GelSight build: one leader (left master hand) drives one follower (left Dobot arm).
  * master-hand buttons -> lock/unlock (A short), servo on/off (A long), record start/stop (B)
  * when servoing starts the follower is interpolated to the leader pose first
  * every servo step is jump-checked and safety-checked before being sent
  * while recording, each step saves one jpg per stream and observation/{idx}.pkl:
        topImg/ leftImg/            RealSense top and left-wrist cameras
        gel1Img/ (gel2Img/)         GelSight Mini tactile images (when [GELSIGHT] is enabled)
        observation/{idx}.pkl       joint_positions(7) joint_velocities ee_pos_quat gripper_position control(7)
    plus meta.json describing the streams.

Errors (jump check, safety, camera / sensor death) stop the session with a red light and an
`error` state instead of assert/exit(); the process is not killed.
"""
import collections
import datetime
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, replace
from typing import Callable, Deque, List, Optional, Tuple

import cv2
import numpy as np

from dobot_control.settings import Settings
from dobot_control.utils import mk_dir, wait_period
from dobot_control.format_obs import save_frame
from dobot_control.motion import GRIPPER, dynamic_approach, robot_pose_init, servo_action_check, set_light
from dobot_control.safety import check_command

REALSENSE_STREAMS = (("top", True), ("left", False))   # (name, rotate 180)
GEL_SLOTS = ("gel1", "gel2")
HAND_ZH = "主臂"
DOF = 7

ZMQ_TIMEOUT_MS = 10000   # robot server silent this long -> error instead of hanging forever


def image_dir(stream: str) -> str:
    return f"{stream}Img"


class CollectorError(RuntimeError):
    pass


def describe_error(e: BaseException) -> str:
    if type(e).__name__ == "Again":   # zmq.Again: the robot server did not answer
        return (f"从臂服务无响应（{ZMQ_TIMEOUT_MS // 1000} 秒超时），"
                "请检查 launch_nodes 是否在运行、从臂网络是否正常")
    return str(e) or type(e).__name__


@dataclass
class Event:
    time: float
    level: str        # "info" | "warn" | "error"
    message: str


@dataclass
class CollectorState:
    phase: str = "idle"                    # idle | connecting | ready | running | stopped | error
    unlocked: bool = False
    servo: bool = False
    recording: bool = False
    light: str = "dark"
    robot_type: Optional[str] = None
    episode: Optional[str] = None          # current/last episode directory name
    frames: int = 0                        # frames saved in the current/last episode
    episodes_recorded: int = 0
    loop_hz: float = 0.0
    camera_names: Tuple[str, ...] = ()
    camera_fps: Tuple[float, ...] = ()
    error: Optional[str] = None
    save_dir: str = ""


# --------------------------------------------------------------------------- cameras
def crop_fraction(img: np.ndarray, crop: Tuple[float, float, float, float]) -> np.ndarray:
    """Crop each side by a fraction (top, bottom, left, right), then scale back to the source size."""
    h, w = img.shape[:2]
    top_pct, bottom_pct, left_pct, right_pct = crop
    top_px = max(0, min(int(top_pct * h), h - 1))
    bottom_px = max(0, min(int(bottom_pct * h), h - 1 - top_px))
    left_px = max(0, min(int(left_pct * w), w - 1))
    right_px = max(0, min(int(right_pct * w), w - 1 - left_px))
    return cv2.resize(img[top_px:h - bottom_px, left_px:w - right_px], (w, h))


class CameraWorker:
    """Continuously reads one camera / tactile sensor and keeps the latest BGR frame.

    `camera.read()` returns (rgb, depth-or-None); the worker converts to BGR and applies the
    optional fractional crop (top camera)."""

    def __init__(self, camera, name: str, shape: Tuple[int, int] = (480, 640),
                 crop: Optional[Tuple[float, float, float, float]] = None, jpeg_quality: int = 95):
        self._camera = camera
        self.name = name
        self._crop = crop
        self.jpeg_quality = jpeg_quality
        self._lock = threading.Lock()
        self._frame = np.zeros((shape[0], shape[1], 3), dtype=np.uint8)
        self._stop = threading.Event()
        self._times: Deque[float] = collections.deque(maxlen=30)
        self.error: Optional[str] = None
        self._thread = threading.Thread(target=self._run, name=f"cam-{name}", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float) -> None:
        if self._thread.is_alive():
            self._thread.join(timeout)

    def _process(self, rgb: np.ndarray) -> np.ndarray:
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        return crop_fraction(bgr, self._crop) if self._crop else bgr

    def _run(self):
        try:
            while not self._stop.is_set():
                rgb, _ = self._camera.read()
                frame = self._process(rgb)
                with self._lock:
                    self._frame = frame
                self._times.append(time.time())
        except Exception as e:  # camera unplugged, librealsense timeout, ...
            self.error = f"{self.name} 相机：{e}"

    def latest(self) -> np.ndarray:
        with self._lock:
            return self._frame

    def fps(self) -> float:
        t = list(self._times)
        if len(t) < 2 or time.time() - t[-1] > 1.0:
            return 0.0
        return (len(t) - 1) / (t[-1] - t[0])


# --------------------------------------------------------------------------- buttons
class ButtonMonitor:
    """Translates master-hand button edges into what_to_do = [unlocked, servo, recording].

    Same logic as button_monitor_realtime() in the original run_control.py, for one hand:
    A short -> lock/unlock, A long (>1 s) -> servo on/off, B toggles recording but only
    starts it while the hand servos.
    """

    def __init__(self, agent, on_new_episode: Callable[[], None], log: Callable[[str, str], None],
                 sensor_protection: bool = False):
        self._agent = agent
        self._on_new_episode = on_new_episode
        self._log = log
        self._sensor_protection = sensor_protection
        self.lock = threading.Lock()
        self.what_to_do = np.zeros(3, dtype=int)
        self.keys_press_count = np.zeros(3, dtype=int)
        self.falling = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="buttons", daemon=True)

    def start(self):
        # Take the first real read as the baseline (idle buttons read 1) and arm B explicitly,
        # so no phantom edge starts a recording.
        self._baseline = np.asarray(self._agent.get_keys())
        self.keys_press_count[2] = 1
        self._thread.start()

    def stop(self):
        self._stop.set()

    def join(self, timeout: float) -> None:
        if self._thread.is_alive():
            self._thread.join(timeout)

    def snapshot(self) -> np.ndarray:
        with self.lock:
            return self.what_to_do.copy()

    # Programmatic equivalents of a B press (for keyboard / UI control).
    def request_recording(self, on: bool) -> bool:
        with self.lock:
            if on and not self.what_to_do[2] and self.what_to_do[1]:
                self._start_recording_locked()
                self.keys_press_count[2] = (self.keys_press_count[2] | 1) + 1   # even: next B stops
                return True
            if not on and self.what_to_do[2]:
                self.what_to_do[2] = 0
                self.keys_press_count[2] = self.keys_press_count[2] | 1         # odd: next B starts
                return True
        return False

    def _start_recording_locked(self):
        self.what_to_do[2] = 1
        self._on_new_episode()

    def _run(self):
        last_keys = self._baseline
        a_pressed = False
        tic = 0.0
        while not self._stop.is_set() and not self.falling:
            now_keys = np.asarray(self._agent.get_keys())
            dev_keys = now_keys - last_keys
            with self.lock:
                # button A: short press -> lock/unlock, long press -> servo on/off
                if dev_keys[0] == -1:
                    tic = time.time()
                    a_pressed = True
                if dev_keys[0] == 1 and a_pressed:
                    a_pressed = False
                    held = time.time() - tic
                    if held < 0.5:
                        self.keys_press_count[0] += 1
                        self.what_to_do[0] = self.keys_press_count[0] % 2
                        self._log("info", f"{HAND_ZH} A 键：{'解锁' if self.what_to_do[0] else '锁定'}")
                    elif held > 1:
                        self.keys_press_count[1] += 1
                        self.what_to_do[1] = self.keys_press_count[1] % 2
                        self._log("info", f"{HAND_ZH} A 键：{'开始同步' if self.what_to_do[1] else '停止同步'}")
                # button B (on release): toggle recording, start only while servoing
                if dev_keys[1] == 1:
                    if self.keys_press_count[2] % 2 == 1:
                        if self.keys_press_count[1] % 2 == 1:
                            self._start_recording_locked()
                            self.keys_press_count[2] += 1
                    else:
                        self.what_to_do[2] = 0
                        self.keys_press_count[2] += 1
                if self._sensor_protection and now_keys[2] and self.what_to_do[0]:
                    self._agent.set_torque(True)
                    self.falling = True
            last_keys = now_keys


# --------------------------------------------------------------------------- session
class CollectorSession:
    def __init__(self, settings: Settings, backend: str = "real"):
        assert backend in ("real", "fake")
        self.settings = settings
        self.backend = backend
        self.state = CollectorState(save_dir=self._save_dir())
        self.events: Deque[Event] = collections.deque(maxlen=500)
        self._listeners: List[Callable[[Event], None]] = []
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._loop_thread: Optional[threading.Thread] = None
        self.fake_hand = None   # FakeLeaderHand when backend == "fake" (for tests / UI)
        self.cameras: List[CameraWorker] = []
        self.buttons: Optional[ButtonMonitor] = None
        self.env = None
        self.agent = None
        # everything opened in _connect(), released by stop() so a new session can reopen it
        self._raw_cameras: list = []
        self._robot_client = None
        self._released = False
        # loop variables (same names as the original script)
        self._last_status = np.zeros(3, dtype=int)
        self._start_servo = False
        self._last_action = None
        self._obs = None
        self._safe_limit = 0
        self._curr_light = "dark"
        self._total_time = 0.04
        self._episode_stamp = 0
        self._idx = 0
        self._home_request = False      # set by request_home(), handled in the loop thread

    # ------------------------------------------------------------- events / state
    def add_listener(self, fn: Callable[[Event], None]) -> None:
        self._listeners.append(fn)

    def log(self, level: str, message: str) -> None:
        ev = Event(time.time(), level, message)
        self.events.append(ev)
        for fn in self._listeners:
            try:
                fn(ev)
            except Exception:
                pass

    def _set(self, **kw) -> None:
        with self._state_lock:
            self.state = replace(self.state, **kw)

    def snapshot(self) -> CollectorState:
        with self._state_lock:
            st = self.state
        return replace(st, camera_names=tuple(c.name for c in self.cameras),
                       camera_fps=tuple(round(c.fps(), 1) for c in self.cameras))

    def latest_images(self) -> List[np.ndarray]:
        return [c.latest() for c in self.cameras]

    def _save_dir(self) -> str:
        c = self.settings.collect
        return os.path.join(c.resolved_save_root(), c.project_name, "collect_data")

    # ------------------------------------------------------------- lifecycle
    def connect(self) -> None:
        """Open cameras, GelSight, the master hand and the follower arm, then move the arm home."""
        self._set(phase="connecting", error=None)
        try:
            self._connect()
        except Exception as e:
            self._fail(describe_error(e), light=False)
            raise
        self._set(phase="ready")
        self.log("info", "就绪：长按 A 开始同步，按 B 开始录制")

    def _gel_devices(self):
        gel = self.settings.gelsight
        devices = gel.devices()
        if gel.enabled and not devices and self.backend == "fake":
            return {"gel1": "fake"}           # simulate one sensor even before calibration
        if gel.enabled and not devices:
            raise CollectorError("已启用 GelSight 但没有配置设备：在标定页「相机」检测并保存，"
                                 "或在设置页「触觉」里关闭 GelSight")
        return devices

    def _connect(self) -> None:
        net, gel = self.settings.network, self.settings.gelsight
        mk_dir(self.state.save_dir)
        gel_devices = self._gel_devices()
        gel_shape = (gel.height, gel.width)

        if self.backend == "fake":
            from dobot_control.fake import FakeCamera, FakeLeaderHand, FakeRobot
            for name, _ in REALSENSE_STREAMS:
                self._raw_cameras.append((name, FakeCamera(name)))
            for slot in gel_devices:
                self._raw_cameras.append((slot, FakeCamera(slot, size=(gel.width, gel.height), tactile=True)))
            self.fake_hand = FakeLeaderHand("LEFT")
            self.agent = self.fake_hand
            robot_client = FakeRobot()
            robot_type = "Nova 2" if net.robot_type == "auto" else net.robot_type
        else:
            from dobot_control.agents.dobot_agent import DobotAgent
            from dobot_control.cameras.gelsight_camera import GelSightCamera
            from dobot_control.cameras.realsense_camera import RealSenseCamera
            from dobot_control.config import load_ini_data_camera, load_ini_data_hands
            from dobot_control.robots.controller_info import firmware_error, get_robot_type
            from dobot_control.robots.robot_node import ZMQClientRobot

            camera_ids = load_ini_data_camera()
            self.log("info", "正在打开相机...")
            for name, flip in REALSENSE_STREAMS:
                self._raw_cameras.append((name, RealSenseCamera(flip=flip, device_id=camera_ids[name])))
            for slot, device in gel_devices.items():
                self.log("info", f"正在打开 GelSight {slot}（{device}）...")
                self._raw_cameras.append((slot, GelSightCamera(device, size=(gel.width, gel.height),
                                                               border=gel.border)))
            self.log("info", "正在打开主臂...")
            _, hands_dict = load_ini_data_hands()
            self.agent = DobotAgent("LEFT", hands_dict["HAND_LEFT"])
            self.log("info", f"正在连接从臂服务 {net.zmq_host}:{net.zmq_port}...")
            robot_client = ZMQClientRobot(port=net.zmq_port, host=net.zmq_host, timeout_ms=ZMQ_TIMEOUT_MS)
            self._robot_client = robot_client
            if net.check_firmware:
                err = firmware_error(net.left_ip, "从臂")
                if err:
                    raise CollectorError(err)
            robot_type = get_robot_type(net.left_ip) if net.robot_type == "auto" else net.robot_type
            if robot_type is None:
                raise CollectorError(f"无法从 {net.left_ip} 获取机型")

        for name, cam in self._raw_cameras:
            if name in GEL_SLOTS:
                self.cameras.append(CameraWorker(cam, name, shape=gel_shape, jpeg_quality=gel.jpeg_quality))
            else:
                crop = self.settings.collect.top_crop if name == "top" else None
                self.cameras.append(CameraWorker(cam, name, crop=crop,
                                                 jpeg_quality=self.settings.collect.jpeg_quality))
        for c in self.cameras:
            c.start()
        time.sleep(2)  # let the camera threads fill their first frames (as before)
        self.log("info", "相机线程已启动：" + " / ".join(c.name for c in self.cameras))

        from dobot_control.env import RobotEnv
        self.env = RobotEnv(robot_client)
        dofs = self.env.robot().num_dofs()
        if dofs != DOF:
            raise CollectorError(f"从臂服务报告 {dofs} 个自由度，单臂版需要 {DOF} 个"
                                 "（是否连到了双臂版的 launch_nodes？）")
        for do in (1, 2, 3):
            self.env.set_do_status([do, 0])
        self.log("info", f"机型：{robot_type}，从臂正在回到初始位...")
        robot_pose_init(self.env)
        self._set(robot_type=robot_type, light="dark")

        self.buttons = ButtonMonitor(self.agent, self._new_episode, self.log)
        self.buttons.start()

    def start(self) -> None:
        """Run the control loop in a background thread."""
        if self.state.phase != "ready":
            raise CollectorError(f"当前状态 {self.state.phase!r} 下无法启动")
        self._stop.clear()
        self._loop_thread = threading.Thread(target=self.run, name="collector-loop", daemon=True)
        self._loop_thread.start()

    def run(self) -> None:
        """Run the control loop in the calling thread until stop() or an error."""
        self._set(phase="running")
        try:
            while not self._stop.is_set():
                self._step()
        except Exception as e:
            # no light change when the server is gone: that call would only time out again
            self._fail(describe_error(e), light=type(e).__name__ != "Again")
            return
        if self.state.recording:
            self._set(episodes_recorded=self.state.episodes_recorded + 1)
            self.log("info", f"已停止录制 {self.state.episode}（{self.state.frames} 帧）")
        self._set(phase="stopped", recording=False)
        self.log("info", "会话已停止")

    def stop(self) -> None:
        self._stop.set()
        if self._loop_thread and self._loop_thread is not threading.current_thread():
            self._loop_thread.join(timeout=5)
        if self.buttons:
            self.buttons.stop()
        for c in self.cameras:
            c.stop()
        self._release()
        if self.state.phase in ("ready", "connecting"):
            self._set(phase="stopped")

    def _release(self) -> None:
        """Close cameras, GelSight, the master-hand serial port and the robot-server connection (once)."""
        if self._released:
            return
        self._released = True
        if self.buttons:
            self.buttons.join(1.0)          # it polls the hand; stop it before closing it
        for c in self.cameras:
            c.join(2.0)
        for _, cam in self._raw_cameras:
            try:
                getattr(cam, "stop", lambda: None)()
            except Exception:
                pass
        close = getattr(self.agent, "close", None)
        if close and self.backend == "real":
            try:
                close()
            except Exception:
                pass
        if self._robot_client is not None:
            try:
                self._robot_client.close()
            except Exception:
                pass

    def _fail(self, message: str, light: bool = True) -> None:
        self.log("error", message)
        if light and self.env is not None:
            try:
                set_light(self.env, "red", 1)
            except Exception:
                pass
        self._set(phase="error", error=message, recording=False, light="red" if light else self.state.light)
        if self.buttons:
            self.buttons.stop()
        for c in self.cameras:
            c.stop()

    def fail(self, message: str) -> None:
        """Put the session into the error state from outside (e.g. robot server failed to start)."""
        self._fail(message, light=False)

    # ------------------------------------------------------------- recording API
    def start_recording(self) -> bool:
        """Same as pressing B to start; only works while the hand servos."""
        return bool(self.buttons and self.buttons.request_recording(True))

    def stop_recording(self) -> bool:
        return bool(self.buttons and self.buttons.request_recording(False))

    # ------------------------------------------------------------- back to the start pose
    def _servoing(self) -> bool:
        return bool(self.buttons is not None and self.buttons.snapshot()[1])

    def request_home(self) -> str:
        """UI thread: ask the control loop to drive the follower back to the start pose
        (the pose it goes to on connect). Refused while servoing or recording.
        Returns a message for the user."""
        if self.state.phase != "running":
            return "请先连接（c）"
        if self.state.recording:
            return "请先停止录制，再回初始位"
        if self._servoing():
            return "请先长按 A 停止同步，再回初始位"
        self._home_request = True
        return "从臂正在回到初始位..."

    def _go_home(self) -> None:
        """Loop thread."""
        if self._servoing() or self.state.recording:
            self.log("warn", "同步或录制中，已取消回初始位")
            return
        self.log("info", "从臂正在回到初始位...")
        robot_pose_init(self.env)
        self.log("info", "从臂已到初始位")

    def _new_episode(self) -> None:
        # called by ButtonMonitor (under its lock) when recording starts
        stamp = int(datetime.datetime.now().strftime("%Y%m%d%H%M%S"))
        while stamp <= self._episode_stamp or os.path.exists(os.path.join(self.state.save_dir, str(stamp))):
            stamp += 1
        self._episode_stamp = stamp
        self._idx = 0
        self._set(episode=str(stamp), frames=0)

    def _write_meta(self, episode_dir: str) -> None:
        streams = {}
        for c in self.cameras:
            h, w = c.latest().shape[:2]
            streams[c.name] = {"dir": image_dir(c.name), "width": w, "height": h,
                               "kind": "gelsight" if c.name in GEL_SLOTS else "realsense"}
        meta = {
            "format": "xtrainer-single-arm-gelsight/1",
            "arm": "left",
            "dof": DOF,
            "robot_type": self.state.robot_type,
            "streams": streams,
            "gelsight": {k: v for k, v in asdict(self.settings.gelsight).items()},
            "started": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        with open(os.path.join(episode_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

    def _light(self, color: str, status: int, track: bool = True) -> None:
        """Switch the tower light. `track=False` reproduces the original script, which turned
        the light off on servo stop without updating its `curr_light` variable."""
        set_light(self.env, color, status)
        if track:
            self._curr_light = color
        self._set(light=color if status else "dark")

    # ------------------------------------------------------------- one control step
    def _step(self) -> None:
        tic = time.time()
        for c in self.cameras:
            if c.error or not c.alive():
                raise CollectorError(c.error or f"{c.name} 相机线程退出，请检查相机")
        if self.buttons.falling:
            raise CollectorError("主臂跌落传感器触发")
        if self._home_request:
            self._home_request = False
            self._go_home()

        agent, env = self.agent, self.env
        what_to_do = self.buttons.snapshot()
        dev = what_to_do - self._last_status
        self._last_status = what_to_do

        # button A short press: lock / unlock
        if dev[0] != 0:
            agent.set_torque(not what_to_do[0])

        # button A long press: servo started -> approach the leader pose first
        if dev[1] == 1:
            self.log("info", "从臂正在插值靠近主臂姿态")
            agent.set_torque(True)
            try:
                self._last_action = dynamic_approach(env, agent)
            except AssertionError:
                raise CollectorError("主臂与从臂姿态相差过大，"
                                     "请把主臂摆到接近从臂的姿态后重试")
            if what_to_do[0]:
                agent.set_torque(False)
            self._start_servo = True
            self._obs = env.get_obs()
            if self._curr_light != "green":
                self._light("yellow", 1)

        # servo stopped
        if dev[1] == -1:
            self._light("green", 0, track=False)

        # recording transitions (bookkeeping only; the light is switched inside the servo branch)
        if dev[2] == 1:
            self.log("info", f"开始录制 {self.state.episode}")
        elif dev[2] == -1:
            self._set(episodes_recorded=self.state.episodes_recorded + 1)
            self.log("info", f"已停止录制 {self.state.episode}（{self.state.frames} 帧）")

        if what_to_do[1] and self._start_servo:
            action = agent.act({})
            ok, action = servo_action_check(action, self._last_action, self.settings.safety.servo_step_limit)
            if not ok:
                raise CollectorError("关节跳变过大（关节详情见终端输出）")

            if self._safe_limit < 1:
                self._safe_limit += 1
            else:
                warnings = check_command(action, self._last_action, self._total_time, self.state.robot_type,
                                         self.settings.safety)
                if warnings:
                    for w in warnings:
                        self.log("warn", w)
                    raise CollectorError("安全保护：" + "；".join(warnings))

            # button B: recording indicator
            if dev[2] == 1:
                self._light("green", 1)
            elif dev[2] == -1:
                self._light("yellow", 1)

            if what_to_do[2] == 1:
                self._save(action)

            self._obs = env.step(action)
            self._obs["joint_positions"][GRIPPER] = action[GRIPPER]
            self._last_action = action
        else:
            self._start_servo = False
            self._safe_limit = 0
            time.sleep(0.001)  # idle: the old loop yielded ~1 ms in cv2.waitKey

        hz = self.settings.collect.control_hz
        if hz > 0:
            wait_period(1000.0 / hz, tic)
        self._total_time = time.time() - tic
        self._set(unlocked=bool(what_to_do[0]), servo=bool(what_to_do[1]),
                  recording=bool(what_to_do[2]),
                  loop_hz=round(1.0 / self._total_time, 1) if self._total_time > 0 else 0.0)

    def _save(self, action: np.ndarray) -> None:
        self._idx += 1
        episode_dir = os.path.join(self.state.save_dir, str(self._episode_stamp))
        if self._idx == 1:
            mk_dir(episode_dir)
            self._write_meta(episode_dir)
        for cam in self.cameras:
            d = os.path.join(episode_dir, image_dir(cam.name))
            mk_dir(d)
            cv2.imwrite(os.path.join(d, f"{self._idx}.jpg"), cam.latest(),
                        [int(cv2.IMWRITE_JPEG_QUALITY), int(cam.jpeg_quality)])
        obs_dir = os.path.join(episode_dir, "observation") + os.sep
        mk_dir(obs_dir)
        save_frame(obs_dir, self._idx, self._obs, action)
        self._set(frames=self._idx)
