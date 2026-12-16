"""Preset grasp poses dialog (key p in the screw TUI): save the current pose, move to a saved one."""
import datetime
from typing import Callable, List, Optional

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from dobot_control.axis_lock import Preset, delete_preset, load_presets
from dobot_control.tui.widgets import ConfirmScreen


class PresetScreen(ModalScreen):
    """Lists the saved poses. Dismisses with None; actions go through the callbacks."""

    BINDINGS = [Binding("escape", "close", "关闭")]
    DEFAULT_CSS = """
    PresetScreen { align: center middle; }
    PresetScreen > Vertical { width: 96; max-width: 100%; height: auto; max-height: 90%;
                              border: thick $accent; background: $surface; padding: 1 2; }
    PresetScreen Static { height: auto; margin-bottom: 1; }
    PresetScreen OptionList { height: auto; max-height: 12; margin-bottom: 1; }
    PresetScreen Input { margin-bottom: 1; }
    PresetScreen Horizontal { height: auto; }
    PresetScreen Button { margin-right: 1; }
    """

    def __init__(self, connected: bool, can_move: bool, locked: bool,
                 on_save: Callable[[str], str], on_move: Callable[[Preset], str]):
        super().__init__()
        self._connected = connected
        self._can_move = can_move
        self._locked = locked
        self._on_save = on_save
        self._on_move = on_move
        self._presets: List[Preset] = []

    def compose(self) -> ComposeResult:
        tr = self.app.tr
        with Vertical():
            yield Static(tr("预存位置：保存从臂当前的 J1–J6，或让从臂移动到某个预存位置并锁定轴线。"))
            yield OptionList(id="presets")
            yield Input(placeholder=tr("新位置的名字（留空自动命名，同名会覆盖）"), id="name")
            with Horizontal():
                yield Button(tr("保存当前位置"), id="save", variant="primary")
                yield Button(tr("移动到选中位置"), id="move", variant="warning")
                yield Button(tr("删除选中位置"), id="delete", variant="error")
                yield Button(tr("关闭"), id="close")
            yield Static("", id="hint")

    def on_mount(self) -> None:
        self._reload()
        hint = ""
        if not self._connected:
            hint = "未连接：只能查看和删除。按 c 连接后才能保存或移动。"
        elif not self._locked:
            hint = "轴线未锁定：移动前必须先锁定（同步中按 a），再停止同步，否则从臂会瞬移。"
        elif not self._can_move:
            hint = "同步或录制中：可以保存当前位置；移动前请先长按 A 停止同步、停止录制。"
        self.query_one("#hint", Static).update(self.app.tr(hint) if hint else "")
        self.query_one("#save", Button).disabled = not self._connected
        self.query_one("#move", Button).disabled = not (self._connected and self._can_move and self._locked)

    def _reload(self) -> None:
        self._presets = load_presets()
        ol = self.query_one("#presets", OptionList)
        ol.clear_options()
        if not self._presets:
            ol.add_option(Option(self.app.tr("（还没有预存位置）"), disabled=True))
            return
        for p in self._presets:
            ol.add_option(Option(f"{p.name}    {p.describe()}    {p.saved_at}"))
        ol.highlighted = len(self._presets) - 1

    def _selected(self) -> Optional[Preset]:
        i = self.query_one("#presets", OptionList).highlighted
        if i is None or not self._presets or i >= len(self._presets):
            return None
        return self._presets[i]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        tr = self.app.tr
        bid = event.button.id
        if bid == "close":
            self.dismiss(None)
        elif bid == "save":
            name = self.query_one("#name", Input).value.strip() or \
                datetime.datetime.now().strftime("pose-%m%d-%H%M%S")
            msg = self._on_save(name)
            self.app.notify(tr(msg), severity="information" if msg.startswith("正在") else "warning")
            self.dismiss(None)
        elif bid in ("move", "delete"):
            p = self._selected()
            if p is None:
                self.app.notify(tr("请先选中一个预存位置"), severity="warning")
                return
            if bid == "move":
                def done(yes: bool) -> None:
                    if yes:
                        msg = self._on_move(p)
                        self.app.notify(tr(msg), severity="information" if msg.startswith("正在") else "warning")
                        self.dismiss(None)
                self.app.push_screen(ConfirmScreen(tr(
                    "从臂将按关节插值慢速移动到「{}」，到位后锁定 J1–J5。\n{}\n"
                    "请确认路径上没有人和障碍物（尤其是握柄和底座）。", p.name, p.describe())), done)
            else:
                def done(yes: bool) -> None:
                    if yes:
                        delete_preset(p.name)
                        self._reload()
                self.app.push_screen(ConfirmScreen(tr("删除预存位置「{}」？", p.name)), done)

    def action_close(self) -> None:
        self.dismiss(None)
