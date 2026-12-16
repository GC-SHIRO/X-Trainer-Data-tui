"""Screw-task dashboard: the collection TUI plus the J1-J5 axis lock (key `a`) and preset poses (key `p`)."""
import re

from rich.text import Text
from textual.binding import Binding

from dobot_control.screw_collector import ScrewCollectorSession
from dobot_control.tui import i18n
from dobot_control.tui.app import CollectorApp, Panel, _flag
from dobot_control.tui.preset_screen import PresetScreen

i18n.EN.update({
    "Dobot X-Trainer 拧螺丝（轴线锁定）": "Dobot X-Trainer Screw Task (axis lock)",
    "轴线锁定": "Axis lock",
    "\n轴线 ": "\nAxis ",
    "已锁定 J1–J5": "J1–J5 locked",
    "未锁定": "Not locked",
    "\n只有 J6 和夹爪跟随主臂": "\nOnly J6 and the gripper follow the leader",
    "\n同步中对准螺丝轴线后按 a 锁定": "\nWhile servoing, align with the screw axis, then press a",
    "请先连接（c）": "Connect first (c)",
    "请先长按 A 开始同步，把夹爪对准螺丝轴线后再锁定":
        "Long-press A to start servoing and align the gripper with the screw axis before locking",
    "请先长按 A 停止同步，再解除轴线锁定": "Long-press A to stop servoing before unlocking the axis",
    "正在锁定轴线...": "Locking the axis...",
    "正在解除轴线锁定...": "Unlocking the axis...",
    "未在同步，无法锁定轴线": "Not servoing, cannot lock the axis",
    "同步中不能解除轴线锁定": "Cannot unlock the axis while servoing",
    "轴线锁定已解除：下次开始同步时从臂会插值回主臂姿态":
        "Axis unlocked: the follower interpolates back to the leader at the next servo start",
    "轴线未锁定，不能录制：先对准螺丝轴线并按 a 锁定":
        "Axis not locked, recording refused: align with the screw axis and press a first",
    "预存位置": "Presets",
    "预存位置：保存从臂当前的 J1–J6，或让从臂移动到某个预存位置并锁定轴线。":
        "Presets: save the follower's current J1–J6, or move the follower to a saved pose and lock the axis.",
    "新位置的名字（留空自动命名，同名会覆盖）": "Name for the new pose (empty = automatic; same name overwrites)",
    "保存当前位置": "Save current pose",
    "移动到选中位置": "Move to selected",
    "删除选中位置": "Delete selected",
    "关闭": "Close",
    "（还没有预存位置）": "(no saved poses yet)",
    "未连接：只能查看和删除。按 c 连接后才能保存或移动。":
        "Not connected: view and delete only. Press c to connect before saving or moving.",
    "同步或录制中：可以保存当前位置；移动前请先长按 A 停止同步、停止录制。":
        "Servoing or recording: you can save the current pose; stop servoing (long A) and recording before moving.",
    "请先选中一个预存位置": "Select a preset first",
    "从臂将按关节插值慢速移动到「{}」，到位后锁定 J1–J5。\n{}\n请确认路径上没有人和障碍物（尤其是握柄和底座）。":
        "The follower will move slowly (joint interpolation) to \"{}\" and lock J1–J5 there.\n{}\n"
        "Make sure no one and nothing is in the way (especially the grip and the post).",
    "删除预存位置「{}」？": "Delete preset \"{}\"?",
    "正在保存当前位置...": "Saving the current pose...",
    "正在移动到预存位置...": "Moving to the preset...",
    "请先停止录制，再移动到预存位置": "Stop recording before moving to a preset",
    "请先锁定轴线（同步中按 a），再移动到预存位置，否则从臂会瞬移":
        "Lock the axis first (press a while servoing) before moving to a preset, or the follower will jump",
    "轴线未锁定，已取消移动到预存位置：先同步并按 a 锁定":
        "Axis not locked, move to preset cancelled: servo and press a to lock first",
    "轴线未锁定：移动前必须先锁定（同步中按 a），再停止同步，否则从臂会瞬移。":
        "Axis not locked: lock it first (press a while servoing), then stop servoing, or the follower will jump.",
    "请先长按 A 停止同步，再移动到预存位置": "Long-press A to stop servoing before moving to a preset",
    "同步或录制中，已取消移动到预存位置": "Servoing or recording: move to preset cancelled",
    "已回初始位，轴线锁定已解除，需要重新对准": "Back at the start pose: axis lock cleared, align again",
    "轴线未锁定，已取消录制：先对准螺丝轴线并按 a 锁定":
        "Axis not locked, recording cancelled: align with the screw axis and press a first",
})
i18n.MESSAGES.extend((re.compile(p), t) for p, t in (
    (r"轴线已锁定：(.+)", "Axis locked: {}"),
    (r"锁定位姿已保存：(.+)", "Locked pose saved: {}"),
    (r"已保存预存位置「(.+)」：(.+)", "Saved preset \"{}\": {}"),
    (r"从臂正在移动到预存位置「(.+)」\.\.\.", "Moving the follower to preset \"{}\"..."),
    (r"已到预存位置「(.+)」，轴线已锁定：(.+)", "At preset \"{}\", axis locked: {}"),
    (r"预存位置「(.+)」未通过安全检查，未移动：(.+)", "Preset \"{}\" failed the safety check, not moved: {}"),
    (r"锁定位姿未通过安全检查，未锁定：(.+)", "Lock pose failed the safety check, not locked: {}"),
))


class ScrewCollectorApp(CollectorApp):
    TITLE = "Dobot X-Trainer 拧螺丝（轴线锁定）"

    BINDINGS = CollectorApp.BINDINGS + [Binding("a", "toggle_axis_lock", "轴线锁定"),
                                        Binding("p", "presets", "预存位置")]
    MAIN_ACTIONS = CollectorApp.MAIN_ACTIONS | {"toggle_axis_lock", "presets"}

    def _begin_session(self) -> None:
        old = self.session
        self.session = ScrewCollectorSession(self.settings, backend=self.backend)
        self.session.add_listener(self._events.put)
        self._connect_worker(self.session, self.node, old)

    def action_toggle_axis_lock(self) -> None:
        if not isinstance(self.session, ScrewCollectorSession):
            self.notify(self.tr("请先连接（c）"), severity="warning")
            return
        msg = self.session.request_lock_toggle()
        warn = not msg.startswith("正在")
        self.notify(self.tr(msg), severity="warning" if warn else "information")

    def action_presets(self) -> None:
        s = self.session if isinstance(self.session, ScrewCollectorSession) else None
        connected = bool(s and s.state.phase == "running")
        can_move = bool(connected and not s.state.servo and not s.state.recording)

        def no_session(*_):
            return "请先连接（c）"

        locked = bool(s and s.axis_lock is not None)
        self.push_screen(PresetScreen(connected, can_move, locked,
                                      s.request_preset_save if s else no_session,
                                      s.request_preset_move if s else no_session))

    def refresh_view(self) -> None:
        super().refresh_view()
        s = self.session.snapshot() if self.session else None
        lock = getattr(self.session, "axis_lock", None)
        t = Text()
        t.append(self.tr("锁定 "))
        t.append_text(_flag(bool(s and s.unlocked), self.tr("已解锁"), self.tr("已锁定"), "bold black on yellow"))
        t.append(self.tr("\n同步 "))
        t.append_text(_flag(bool(s and s.servo), self.tr("同步中"), self.tr("未同步"), "bold black on green"))
        t.append(self.tr("\n轴线 "))
        t.append_text(_flag(lock is not None, self.tr("已锁定 J1–J5"), self.tr("未锁定"), "bold white on blue"))
        if lock is not None:
            t.append("\n" + lock.describe(), style="cyan")
            t.append(self.tr("\n只有 J6 和夹爪跟随主臂"), style="grey70")
        else:
            t.append(self.tr("\n同步中对准螺丝轴线后按 a 锁定"), style="grey70")
        self.query_one("#hand", Panel).update(t)
