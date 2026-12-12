"""Calibration tools (P3): the four setup scripts as tabs.

    Ports      scripts/1_find_port.py     find master-hand / gripper serial ports
    Offsets    scripts/2_get_offset.py    master-hand joint offsets + trigger range
    Hand check scripts/3_just_buttonA.py  A short press locks/unlocks, live joint angles
    Cameras    scripts/5_camera_read.py   RealSense serials -> top / left, GelSight -> gel1 / gel2

Single-arm build: only the left master hand / gripper / follower.

Results are shown first and only written to the ini with the Save buttons. With the fake
backend nothing is written (dry run) unless allow_write is set.
"""
import datetime
import time
from typing import Dict, Optional

import numpy as np
from rich.cells import cell_len
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Label, RichLog, Select, Static, TabbedContent, TabPane

from dobot_control import calibration as cal
from dobot_control.config import load_ini_data_camera, load_ini_data_gripper, load_ini_data_hands
from dobot_control.preview import get_preview
from dobot_control.tui.widgets import ConfirmScreen

LEVEL_STYLE = {"info": "white", "warn": "yellow", "error": "bold red"}
OFFSET_WARN_RAD = 0.5   # a bigger change usually means the hand was not in the start pose
NOT_FOUND = "未找到"
NOT_USED = "（不使用）"


def _pad(text: str, width: int) -> str:
    """Left-align to a terminal cell width (CJK characters take two cells)."""
    return text + " " * max(1, width - cell_len(text))


class CalibrationScreen(Screen):
    BINDINGS = [Binding("escape", "back", "返回")]
    DEFAULT_CSS = """
    CalibrationScreen TabbedContent { height: 1fr; }
    CalibrationScreen ContentSwitcher { height: 1fr; }
    CalibrationScreen TabPane { height: 1fr; padding: 0 1; }
    CalibrationScreen .help { color: $text-muted; height: auto; margin-bottom: 1; }
    CalibrationScreen .buttons { height: auto; margin-bottom: 1; }
    CalibrationScreen .buttons Button { margin-right: 1; }
    CalibrationScreen .result { height: auto; }
    CalibrationScreen .cam-row { height: auto; }
    CalibrationScreen .cam-row Label { width: 18; padding: 1 0 0 0; }
    CalibrationScreen .cam-row Select { width: 44; }
    CalibrationScreen #cal-log { height: 10; border: round $accent; }
    """

    def __init__(self, hooks: Optional[Dict[str, dict]] = None, allow_write: bool = True):
        super().__init__()
        self.hooks = hooks or {}
        self.allow_write = allow_write
        self.port_result: Optional[cal.PortScanResult] = None
        self.offset_result: Optional[Dict[str, cal.HandOffset]] = None
        self.camera_result: Optional[cal.CameraCheck] = None
        self.hand_check: Optional[cal.HandCheck] = None
        self.preview_cams = None          # cameras opened for the preview window

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="cal-tabs"):
            with TabPane(self.app.tr("串口"), id="tab-ports"):
                with VerticalScroll():
                    yield Static(self.app.tr("插好主臂和夹爪后扫描。先探测主臂（Dynamixel，2M / 1M 波特率），再在剩下的串口里找夹爪。"),
                                 classes="help")
                    with Horizontal(classes="buttons"):
                        yield Button(self.app.tr("扫描串口"), id="ports-scan", variant="primary")
                        yield Button(self.app.tr("保存串口"), id="ports-save", disabled=True)
                    yield Static(self._ports_text(), id="ports-result", classes="result")
            with TabPane(self.app.tr("零位"), id="tab-offsets"):
                with VerticalScroll():
                    yield Static(self.app.tr("作用：把主臂读数和从臂关节零位对齐。标定后，主臂处于读取时的姿态，从臂就对应 start_joints（从臂初始位 -90,0,-90,0,90,90 度）。\n操作：可先点「从臂回初始位」让从臂作参照，再把主臂摆成和从臂相同的姿态，松开扳机，然后读取；读取和保存零位本身不会让臂动。"),
                                 classes="help")
                    with Horizontal(classes="buttons"):
                        yield Button(self.app.tr("从臂回初始位"), id="offsets-home")
                        yield Button(self.app.tr("读取零位"), id="offsets-read", variant="primary")
                        yield Button(self.app.tr("保存零位"), id="offsets-save", disabled=True)
                    yield Static("", id="offsets-result", classes="result")
            with TabPane(self.app.tr("手柄检查"), id="tab-hands"):
                with VerticalScroll():
                    yield Static(self.app.tr("短按主臂 A 键解锁（关闭力矩，可自由转动），再按一次锁定。用来调整手柄；显示的是标定后的角度。"),
                                 classes="help")
                    with Horizontal(classes="buttons"):
                        yield Button(self.app.tr("开始"), id="hands-start", variant="primary")
                        yield Button(self.app.tr("停止"), id="hands-stop", disabled=True)
                    yield Static("", id="hands-result", classes="result")
            with TabPane(self.app.tr("相机"), id="tab-cameras"):
                with VerticalScroll():
                    yield Static(self.app.tr("检测已连接的 RealSense 相机（会重置相机，需要几秒）和 GelSight Mini，把 RealSense 序列号分配给 top / left，GelSight 分配给 gel1（gel2 预留，可不用）。检测前先关闭其他占用相机的程序。"),
                                 classes="help")
                    with Horizontal(classes="buttons"):
                        yield Button(self.app.tr("检测"), id="cams-detect", variant="primary")
                        yield Button(self.app.tr("保存相机"), id="cams-save", disabled=True)
                        yield Button(self.app.tr("相机窗口"), id="cams-view")
                    yield Static("", id="cams-result", classes="result")
                    with Vertical(id="cams-assign"):
                        for k in cal.CAMERA_KEYS:
                            with Horizontal(classes="cam-row"):
                                yield Label(k)
                                yield Select([], id=f"cam-{k}", prompt=self.app.tr("（请先检测）"))
                        for k in cal.GEL_SLOTS:
                            with Horizontal(classes="cam-row"):
                                yield Label(f"GelSight {k}" + (self.app.tr("（预留）") if k == "gel2" else ""))
                                yield Select([], id=f"cam-{k}", prompt=self.app.tr("（请先检测）"))
        log = RichLog(id="cal-log", wrap=True, markup=False, max_lines=1000)
        log.border_title = self.app.tr("日志")
        yield log
        yield Footer()

    def on_mount(self) -> None:
        self.app.tr.localize_bindings(self)
        self.sub_title = self.app.tr("标定") + ("" if self.allow_write else self.app.tr("  [模拟硬件：演示模式，不写 ini]"))
        self.set_interval(0.1, self._refresh_hands)

    # ------------------------------------------------------------------ helpers
    def cal_log(self, level: str, msg: str) -> None:
        """Thread-safe log line (calibration functions call this from workers)."""
        def write():
            ts = datetime.datetime.now().strftime("%H:%M:%S")
            line = Text(f"{ts} ", style="grey50")
            line.append(self.app.tr.message(msg), style=LEVEL_STYLE.get(level, "white"))
            self.query_one("#cal-log", RichLog).write(line)
        try:
            self.app.call_from_thread(write)
        except RuntimeError:  # already on the UI thread
            write()

    def _ui(self, fn, *args) -> None:
        self.app.call_from_thread(fn, *args)

    def _write_guard(self, what: str) -> bool:
        if self.allow_write:
            return True
        what = self.app.tr(what)
        self.notify(self.app.tr("模拟硬件：{}未写入（演示模式）", what), severity="warning")
        self.cal_log("warn", self.app.tr("演示模式：{}未写入 ini", what))
        return False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        handler = {
            "ports-scan": self._scan_ports, "ports-save": self._save_ports,
            "offsets-read": self._read_offsets, "offsets-save": self._save_offsets,
            "offsets-home": self._home_followers,
            "hands-start": self._start_hands, "hands-stop": self._stop_hands,
            "cams-detect": self._detect_cams, "cams-save": self._save_cams,
            "cams-view": self._toggle_view,
        }.get(event.button.id)
        if handler:
            handler()

    def action_back(self) -> None:
        self._stop_hands()
        self._close_view()
        self.dismiss(None)   # (not pop_screen) so the app's callback reloads [GELSIGHT]

    def on_unmount(self) -> None:
        self._stop_hands()
        self._close_view()

    # ------------------------------------------------------------------ ports
    def _ports_text(self) -> Text:
        _, hands = load_ini_data_hands()
        _, grippers = load_ini_data_gripper()
        r = self.port_result
        t = Text()
        t.append(_pad(self.app.tr("设备"), 16) + _pad(self.app.tr("ini 当前值"), 26) + self.app.tr("扫描结果\n"), style="bold")
        for s in cal.HAND_SECTIONS:
            cur = f"{hands[s].port} @ {hands[s].baud_rate}"
            new = (f"{r.hands[s][0]} @ {r.hands[s][1]}" if s in r.hands else NOT_FOUND) if r else "-"
            t.append(f"{s:<16}{cur:<26}")
            t.append(self.app.tr(new) + "\n", style="red" if new == NOT_FOUND else ("green" if r else ""))
        for s in cal.GRIPPER_SECTIONS:
            new = (r.grippers.get(s, NOT_FOUND)) if r else "-"
            t.append(f"{s:<16}{grippers[s].port:<26}")
            t.append(self.app.tr(new) + "\n", style="red" if new == NOT_FOUND else ("green" if r else ""))
        if r:
            if r.leftover:
                t.append(self.app.tr("未分配的串口：{}\n", ', '.join(r.leftover)), style="yellow")
            for e in r.errors:
                t.append(self.app.tr.message(e) + "\n", style="red")
            if r.complete:
                t.append(self.app.tr("主臂和夹爪都已找到。"), style="green")
        return t

    def _scan_ports(self) -> None:
        self.query_one("#ports-scan", Button).disabled = True
        self.cal_log("info", self.app.tr("正在扫描串口 ..."))
        self._scan_ports_worker()

    @work(thread=True, group="ports")
    def _scan_ports_worker(self) -> None:
        try:
            res = cal.find_ports(log=self.cal_log, **self.hooks.get("find_ports", {}))
        except Exception as e:
            self.cal_log("error", self.app.tr("串口扫描失败：{}", e))
            res = None
        self._ui(self._ports_done, res)

    def _ports_done(self, res) -> None:
        self.query_one("#ports-scan", Button).disabled = False
        if res is None:
            return
        self.port_result = res
        self.query_one("#ports-result", Static).update(self._ports_text())
        self.query_one("#ports-save", Button).disabled = not (res.hands or res.grippers)

    def _save_ports(self) -> None:
        r = self.port_result
        if not r or not self._write_guard("串口"):
            return

        def done(yes: bool) -> None:
            if yes:
                cal.save_ports(r)
                self.cal_log("info", self.app.tr("串口已写入 ini"))
                self.notify(self.app.tr("串口已保存"))
                self.query_one("#ports-result", Static).update(self._ports_text())

        if r.complete:
            done(True)
        else:
            self.app.push_screen(ConfirmScreen(self.app.tr("没有找全所有设备。只保存找到的串口吗？（没找到的保持 ini 原值）")), done)

    # ------------------------------------------------------------------ offsets
    def _home_followers(self) -> None:
        def done(yes: bool) -> None:
            if yes:
                self.query_one("#offsets-home", Button).disabled = True
                self._home_worker()

        self.app.push_screen(ConfirmScreen(
            self.app.tr("从臂将运动到初始位（-90,0,-90,0,90,90 度）。\n请确认从臂周围没有人和障碍物。")), done)

    @work(thread=True, group="home")
    def _home_worker(self) -> None:
        try:
            ensure = getattr(self.app, "ensure_robot_server", None)
            if ensure is None:
                raise RuntimeError(self.app.tr("当前界面无法启动从臂服务"))
            node = self.app.call_from_thread(ensure)
            if node is not None and node.state == "starting":
                self.cal_log("info", self.app.tr("等待从臂服务就绪（最长 60 秒）..."))
                if not node.wait_ready(60):
                    raise RuntimeError(self.app.tr("从臂服务启动失败：") + (node.tail[-1] if node.tail else self.app.tr("无输出")))
            net = self.app.settings.network
            cal.move_followers_home(net.zmq_host, net.zmq_port, log=self.cal_log)
            self._ui(self.notify, self.app.tr("从臂已到初始位，现在把主臂摆成相同姿态后读取零位"))
        except Exception as e:
            from dobot_control.collector import describe_error
            self.cal_log("error", self.app.tr("从臂回初始位失败：{}", self.app.tr.message(describe_error(e))))
        finally:
            self._ui(self._home_done)

    def _home_done(self) -> None:
        try:
            self.query_one("#offsets-home", Button).disabled = False
        except Exception:
            pass

    def _read_offsets(self) -> None:
        self.query_one("#offsets-read", Button).disabled = True
        self.cal_log("info", self.app.tr("正在读取主臂关节 ..."))
        self._read_offsets_worker()

    @work(thread=True, group="offsets")
    def _read_offsets_worker(self) -> None:
        try:
            res = cal.read_offsets(log=self.cal_log, **self.hooks.get("read_offsets", {}))
        except Exception as e:
            self.cal_log("error", self.app.tr("读取零位失败：{}（请先检查串口）", e))
            res = None
        self._ui(self._offsets_done, res)

    def _offsets_done(self, res) -> None:
        self.query_one("#offsets-read", Button).disabled = False
        if res is None:
            return
        self.offset_result = res
        t = Text()
        for s, r in res.items():
            t.append(f"{s}\n", style="bold")
            t.append(self.app.tr("  原始关节角（度） {}\n", np.round(np.rad2deg(r.raw_joints), 1).tolist()))
            t.append(self.app.tr("  零位  当前 {}\n", r.old_offsets))
            t.append(self.app.tr("        新值 {}\n", r.offsets), style="green")
            change = r.max_change
            t.append(self.app.tr("        最大变化 {:.2f} rad\n", change),
                     style="bold yellow" if change > OFFSET_WARN_RAD else "grey70")
            t.append(self.app.tr("  夹爪  当前 {}  新值 {}\n", r.old_gripper_config, r.gripper_config))
        if any(r.max_change > OFFSET_WARN_RAD for r in res.values()):
            t.append(self.app.tr("\n有零位变化超过 {} rad：请确认主臂确实在初始姿态。", OFFSET_WARN_RAD), style="yellow")
        self.query_one("#offsets-result", Static).update(t)
        self.query_one("#offsets-save", Button).disabled = False

    def _save_offsets(self) -> None:
        r = self.offset_result
        if not r or not self._write_guard("零位"):
            return

        def done(yes: bool) -> None:
            if yes:
                cal.save_offsets(r)
                self.cal_log("info", self.app.tr("零位和夹爪参数已写入 ini"))
                self.notify(self.app.tr("零位已保存"))

        if any(x.max_change > OFFSET_WARN_RAD for x in r.values()):
            self.app.push_screen(ConfirmScreen(self.app.tr("有零位变化超过 {} rad，仍然保存吗？", OFFSET_WARN_RAD)), done)
        else:
            done(True)

    # ------------------------------------------------------------------ hand check
    def _start_hands(self) -> None:
        if self.hand_check:
            return
        self.query_one("#hands-start", Button).disabled = True
        self._start_hands_worker()

    @work(thread=True, group="hands")
    def _start_hands_worker(self) -> None:
        hc = cal.HandCheck(log=self.cal_log, **self.hooks.get("HandCheck", {}))
        try:
            hc.start()
        except Exception as e:
            self.cal_log("error", self.app.tr("无法打开主臂：{}", e))
            self._ui(self._hands_stopped)
            return
        self.hand_check = hc
        self._ui(self._hands_started)

    def _hands_started(self) -> None:
        self.query_one("#hands-stop", Button).disabled = False

    def _hands_stopped(self) -> None:
        self.query_one("#hands-start", Button).disabled = False
        self.query_one("#hands-stop", Button).disabled = True

    def _stop_hands(self) -> None:
        hc, self.hand_check = self.hand_check, None
        if hc:
            hc.stop()
            self.cal_log("info", self.app.tr("手柄检查已停止，主臂已锁定"))
            try:
                self._hands_stopped()
            except Exception:
                pass

    def _refresh_hands(self) -> None:
        hc = self.hand_check
        if not hc:
            return
        s = hc.snapshot()
        if s.error:
            self._stop_hands()
            return
        t = Text()
        t.append(self.app.tr("主臂  "))
        t.append(self.app.tr(" 已解锁 ") if s.unlocked else self.app.tr(" 已锁定 "),
                 style="bold black on yellow" if s.unlocked else "grey50")
        if s.keys is not None:
            a, b = s.keys[0], s.keys[1]
            pressed, released = self.app.tr("按下"), self.app.tr("松开")
            t.append(f"   A {pressed if a == 0 else released}  B {pressed if b == 0 else released}")
        t.append("\n")
        if s.joints is not None:
            j = s.joints[:7]
            t.append(self.app.tr("  关节角（度） ") + "  ".join(f"{v:7.1f}" for v in np.rad2deg(j[:6])))
            t.append(self.app.tr("   扳机 {:.2f}\n", j[6]))
        self.query_one("#hands-result", Static).update(t)

    # ------------------------------------------------------------------ cameras
    def _detect_cams(self) -> None:
        self._close_view()  # detection resets the devices
        self.query_one("#cams-detect", Button).disabled = True
        self.cal_log("info", self.app.tr("正在检测 RealSense 相机和 GelSight ..."))
        self._detect_worker()

    @work(thread=True, group="cams")
    def _detect_worker(self) -> None:
        try:
            res = cal.check_cameras(**self.hooks.get("check_cameras", {}))
        except Exception as e:
            self.cal_log("error", self.app.tr("相机检测失败：{}", e))
            res = None
        self._ui(self._cams_done, res)

    def _cams_done(self, res) -> None:
        self.query_one("#cams-detect", Button).disabled = False
        if res is None:
            return
        self.camera_result = res
        t = Text(self.app.tr("RealSense 找到 {} 个：{}\n", len(res.found), ", ".join(res.found) or self.app.tr("无")))
        for k, serial in res.assigned.items():
            ok = serial in res.found
            t.append(f"  {k:<6}{serial:<16}")
            t.append(self.app.tr("已连接\n") if ok else self.app.tr("未连接\n"), style="green" if ok else "red")
        if res.unassigned:
            t.append(self.app.tr("未分配：{}\n", ', '.join(res.unassigned)), style="yellow")
        gel_ids = [d.serial for d in res.gel_found]
        t.append(self.app.tr("GelSight 找到 {} 个：", len(gel_ids)) +
                 (", ".join(self.app.tr("{}（{}）", d.serial, d.path) for d in res.gel_found) or self.app.tr("无")) + "\n")
        if res.gel_error:
            t.append(self.app.tr("GelSight 检测失败：{}\n", res.gel_error), style="red")
        for k, dev in res.gel_assigned.items():
            if not dev:
                t.append(self.app.tr("  {:<6}（不使用）\n", k), style="grey50")
                continue
            ok = any(dev.lower() in d.name.lower() for d in res.gel_found) or dev.startswith("/dev/") or dev.isdigit()
            t.append(f"  {k:<6}{dev:<16}")
            t.append(self.app.tr("已连接\n") if ok else self.app.tr("未连接\n"), style="green" if ok else "red")
        self.query_one("#cams-result", Static).update(t)
        options = sorted(set(res.found) | set(res.assigned.values()))
        for k in cal.CAMERA_KEYS:
            sel = self.query_one(f"#cam-{k}", Select)
            sel.set_options([(o + ("" if o in res.found else self.app.tr("（未连接）")), o) for o in options])
            sel.value = res.assigned[k]
        gel_options = sorted(set(gel_ids) | {v for v in res.gel_assigned.values() if v})
        for k in cal.GEL_SLOTS:
            sel = self.query_one(f"#cam-{k}", Select)
            sel.set_options([(self.app.tr(NOT_USED), "")] +
                            [(o + ("" if o in gel_ids else self.app.tr("（未连接）")), o) for o in gel_options])
            cur = res.gel_assigned.get(k, "")
            if k == "gel1" and not cur and gel_ids:
                cur = gel_ids[0]   # one sensor found and nothing assigned yet: propose it
            sel.value = cur
        self.query_one("#cams-save", Button).disabled = False
        self.cal_log("info", self.app.tr("找到 {} 个 RealSense、{} 个 GelSight", len(res.found), len(gel_ids)))

    def _gel_values(self) -> Dict[str, str]:
        out = {}
        for k in cal.GEL_SLOTS:
            v = self.query_one(f"#cam-{k}", Select).value
            out[k] = v if isinstance(v, str) else ""
        return out

    def _save_cams(self) -> None:
        values = {k: self.query_one(f"#cam-{k}", Select).value for k in cal.CAMERA_KEYS}
        if any(not isinstance(v, str) for v in values.values()):
            self.notify(self.app.tr("请为 top / left 都分配相机"), severity="error")
            return
        if len(set(values.values())) != len(values):
            self.notify(self.app.tr("各相机必须是不同的序列号"), severity="error")
            return
        gel = self._gel_values()
        used = [v for v in gel.values() if v]
        if len(set(used)) != len(used):
            self.notify(self.app.tr("两个 GelSight 槽位不能是同一个设备"), severity="error")
            return
        if values == load_ini_data_camera() and gel == cal.gel_assigned():
            self.notify(self.app.tr("没有改动"))
            return
        if not self._write_guard("相机"):
            return
        cal.save_cameras(values, gel)
        self.cal_log("info", self.app.tr("相机已写入 ini：{}，GelSight：{}", values, gel))
        self.notify(self.app.tr("相机已保存") + ("" if used else self.app.tr("（未分配 GelSight）")))

    # ------------------------------------------------------------------ camera window
    def _view_assignment(self) -> Dict[str, str]:
        """Devices chosen in the selects (after Detect), otherwise the ini."""
        assigned = load_ini_data_camera()
        for k in cal.CAMERA_KEYS:
            v = self.query_one(f"#cam-{k}", Select).value
            if isinstance(v, str):
                assigned[k] = v
        gel = cal.gel_assigned()
        if self.camera_result is not None:
            gel = self._gel_values()
        assigned.update(gel)
        return assigned

    def _toggle_view(self) -> None:
        if self.preview_cams is not None:
            self._close_view()
            return
        button = self.query_one("#cams-view", Button)
        button.disabled = True
        assigned = self._view_assignment()
        self.cal_log("info", self.app.tr("正在打开相机：{}", assigned))
        self._open_view_worker(assigned)

    @work(thread=True, group="cams-view")
    def _open_view_worker(self, assigned: Dict[str, str]) -> None:
        try:
            cams = cal.open_cameras(assigned, **self.hooks.get("open_cameras", {}))
        except Exception as e:
            self.cal_log("error", self.app.tr("无法打开相机：{}", e))
            self._ui(self._view_closed_ui)
            return
        try:
            get_preview().show(lambda: cal.camera_frames(cams), on_close=self._view_closed_by_window)
        except RuntimeError as e:
            cal.close_cameras(cams)
            self.cal_log("warn", str(e))
            self._ui(self._view_closed_ui)
            return
        self.preview_cams = cams
        self._ui(self._view_opened_ui)

    def _view_opened_ui(self) -> None:
        b = self.query_one("#cams-view", Button)
        b.disabled, b.label = False, self.app.tr("关闭窗口")
        self.cal_log("info", self.app.tr("相机窗口已打开（top | left | GelSight）"))

    def _view_closed_ui(self) -> None:
        b = self.query_one("#cams-view", Button)
        b.disabled, b.label = False, self.app.tr("相机窗口")

    def _view_closed_by_window(self, error) -> None:
        # preview thread: X button or read error
        cams, self.preview_cams = self.preview_cams, None
        if cams:
            cal.close_cameras(cams)
        self.cal_log("warn" if error else "info",
                     self.app.tr("相机窗口出错：{}", error) if error else self.app.tr("相机窗口已关闭"))
        try:
            self._ui(self._view_closed_ui)
        except Exception:
            pass

    def _close_view(self) -> None:
        cams, self.preview_cams = self.preview_cams, None
        if cams is None:
            return
        get_preview().hide()
        cal.close_cameras(cams)
        self.cal_log("info", self.app.tr("相机窗口已关闭"))
        try:
            self._view_closed_ui()
        except Exception:
            pass
