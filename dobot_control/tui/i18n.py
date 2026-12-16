"""Chinese source strings and their English TUI translations. Keep data values verbatim."""
import os
import re
from dataclasses import replace
from pathlib import Path


class Translator:
    def __init__(self):
        root = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        self.path = Path(root) / "xtrainer-tui" / "language"
        try:
            self.english = self.path.read_text(encoding="utf-8").strip() == "en"
        except (OSError, UnicodeError):
            self.english = False

    def toggle(self):
        self.english = not self.english

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("en\n" if self.english else "zh\n", encoding="utf-8")

    def __call__(self, source: str, *values) -> str:
        text = EN.get(source, source) if self.english else source
        return text.format(*values) if values else text

    def localize_bindings(self, node):
        # Textual caches class bindings. Replace only this instance's lists, never the class defaults.
        labels = {b.action: b.description for b in node.BINDINGS}
        labels.update({action: desc for _, action, desc in getattr(node, "FAKE_BINDINGS", ())})
        bindings = node._bindings.key_to_bindings
        for key, group in bindings.items():
            bindings[key] = [replace(b, description=self(labels[b.action])) if b.action in labels else b
                             for b in group]
        if hasattr(node, "refresh_bindings"):
            node.refresh_bindings()

    def message(self, text: str) -> str:
        """Translate already formatted messages from the shared CLI/backend at display time."""
        if not self.english:
            return text
        if text in EN:
            return EN[text]
        for prefix in ("深度检查：", "[从臂服务] ", "从臂服务启动失败：", "安全保护："):
            if text.startswith(prefix):
                rest = text[len(prefix):]
                if prefix == "安全保护：":
                    return EN[prefix] + "; ".join(self.message(w) for w in rest.split("；"))
                return EN[prefix] + self.message(rest)
        for pattern, template in MESSAGES:
            match = pattern.fullmatch(text)
            if match:
                return template.format(*match.groups())
        return text


EN = {
    # Back to the start pose (key n)
    "回初始位": "Reset pose",
    "从臂将回到初始位（-90,0,-90,0,90,90 度）。\n请确认从臂周围没有人和障碍物。":
        "The follower will move to the start pose (-90,0,-90,0,90,90 deg).\nMake sure no one and nothing is near the arm.",
    "请先停止录制，再回初始位": "Stop recording before resetting the pose",
    "请先长按 A 停止同步，再回初始位": "Long-press A to stop servoing before resetting the pose",
    "同步或录制中，已取消回初始位": "Servoing or recording: pose reset cancelled",
    # Dashboard and keyboard shortcuts
    "Dobot X-Trainer 单臂 + GelSight": "Dobot X-Trainer Single Arm + GelSight",
    "数据采集": "Data collection",
    "  [模拟硬件]": "  [Simulation]",
    "English": "中文",
    "语言偏好保存失败：{}": "Could not save language preference: {}",
    "连接": "Connect",
    "重启服务": "Restart",
    "停止": "Stop",
    "从臂服务": "Server",
    "相机窗口": "Preview",
    "设置": "Settings",
    "数据管理": "Episodes",
    "标定": "Calibration",
    "保存目录": "Save folder",
    "退出": "Quit",
    "A短": "Tap A",
    "A长": "Hold A",
    "返回": "Back",
    "否": "No",
    "是": "Yes",
    "是 (y)": "Yes (y)",
    "否 (n)": "No (n)",
    "会话": "Session",
    "主臂（左）": "Leader (left)",
    "录制": "Recording",
    "频率": "Rates",
    "事件": "Events",
    "未连接": "Disconnected",
    "连接中": "Connecting",
    "就绪": "Ready",
    "运行中": "Running",
    "已停止": "Stopped",
    "出错": "Error",
    "灭": "Off", "红": "Red", "黄": "Yellow", "绿": "Green",
    "信息": "Info", "警告": "Warning", "错误": "Error",
    "模拟硬件": "Simulated",
    "真机": "Real",
    "  后端：{}   机型：{}   项目：{}\n": "  Backend: {}   Model: {}   Project: {}\n",
    "保存目录：{}": "Save folder: {}",
    "\n从臂服务：": "\nFollower server: ",
    "\n错误：{}": "\nError: {}",
    "   按 r 重启全部服务": "   Press r to restart all services",
    "锁定 ": "Lock ",
    "已解锁": "Unlocked",
    "已锁定": "Locked",
    "\n同步 ": "\nSync ",
    "同步中": "Synced",
    "未同步": "Not synced",
    "● 录制中": "● Recording",
    "未录制": "Not recording",
    "   指示灯：": "   LED: ",
    "\nepisode：{}   帧数：{}\n本次会话已录：{} 条": "\nEpisode: {}   Frames: {}\nEpisodes this session: {}",
    "控制循环：{:6.1f} Hz\n": "Control loop: {:6.1f} Hz\n",
    "相机：    ": "Cameras:      ",
    "   GelSight 未启用": "   GelSight disabled",
    "会话已在运行": "Session already running",
    "正在重启，请稍候": "Restarting, please wait",
    "正在录制，再按一次 r 停止录制并重启全部服务": "Recording. Press r again to stop recording and restart all services.",
    "写入 ini 失败：{}": "Failed to write INI: {}",
    "设置已保存": "Settings saved",
    "，下次连接时生效": ". Changes apply on the next connection.",
    "请先连接（c）": "Connect first (c)",
    "无法打开相机窗口：{}": "Could not open preview: {}",
    "运行中（本界面启动，pid {}）": "Running (started here, PID {})",
    "启动中...": "Starting...",
    "远程 {}:{}（需在那台机器上启动）": "Remote {}:{} (start on that host)",
    "运行中（外部启动，端口 {}）": "Running (external, port {})",
    "已退出（代码 {}），按 Shift+N 重新启动": "Exited (code {}). Press Shift+N to restart.",
    "未启动（模拟硬件不需要）": "Off (not needed in simulation)",
    "未启动（连接时自动启动）": "Off (starts on connect)",
    "未启动（按 Shift+N 启动）": "Off (press Shift+N to start)",
    "无法启动从臂服务：{}": "Could not start follower server: {}",
    "远程从臂服务 {}:{} 未运行": "Remote follower server {}:{} is not running",
    "请先停止会话（s），再关闭从臂服务": "Stop the session (s) before shutting down the follower server.",
    "从臂服务地址是 {}，需要在那台机器上启动": "Start the follower server on host {}.",
    "端口 {} 上已有从臂服务在运行（外部启动）": "An external follower server is already running on port {}.",
    "请先停止会话（s）：标定需要占用主臂、相机和 GelSight": "Stop the session (s) first. Calibration needs the leader, cameras and GelSight.",
    "重新读取 GelSight 配置失败：{}": "Failed to reload GelSight settings: {}",
    "正在录制，再按一次 q 停止并退出": "Recording. Press q again to stop and quit.",

    # Settings and validation
    "采集": "Collection", "网络": "Network", "安全": "Safety", "触觉": "Tactile",
    "会话正在运行：现在保存，下次连接时生效。": "Session running. Saved changes apply on the next connection.",
    "保存到 scripts/dobot_config/dobot_settings.ini": "Save to scripts/dobot_config/dobot_settings.ini",
    "保存": "Save", "取消": "Cancel", "恢复本页默认值": "Reset tab",
    "取值无效": "Invalid value",
    "{}：已恢复默认值（尚未保存）": "{}: defaults restored (not saved)",
    "{}（{}）：{}": "{} ({}): {}",
    "数据根目录": "Data root", "项目名": "Project name", "JPEG 质量": "JPEG quality",
    "顶部相机裁剪": "Top camera crop", "控制频率": "Control rate",
    "左臂 IP": "Left arm IP", "从臂服务地址": "Follower host", "从臂服务端口": "Follower port",
    "检查固件": "Check firmware", "机型": "Robot model", "自动启动从臂服务": "Auto-start server",
    "启用安全检查": "Safety checks", "X 范围": "X range", "Y 范围": "Y range", "Z 下限": "Minimum Z",
    "最大下降速度": "Max descent speed", "单步关节跳变上限": "Joint step limit", "检查 J3": "Check J3",
    "启用 GelSight": "Enable GelSight", "GelSight 2（预留）": "GelSight 2 (spare)",
    "图像宽": "Image width", "图像高": "Image height", "边缘裁剪": "Border crop",
    "留空 = <仓库上一级>/datasets": "Blank = <repo parent>/datasets",
    "数据存到 <根目录>/<项目名>/collect_data": "Saved to <root>/<project>/collect_data",
    "连接后自动弹出相机窗口（TUI 中按 v 切换）": "Open preview on connect (v to toggle)",
    "按比例裁掉：上, 下, 左, 右": "Crop fractions: top, bottom, left, right",
    "0 = 不限速（与原版一致）": "0 = unlimited (original behavior)",
    "左臂控制器 IP": "Left arm controller IP",
    "launch_nodes.py 所在主机": "Host running launch_nodes.py",
    "launch_nodes.py 端口": "Port used by launch_nodes.py",
    "固件低于 V3.5.8.1 时拒绝连接": "Reject firmware older than V3.5.8.1",
    "auto = 向从臂控制器查询": "auto = query follower controller",
    "TUI 连接时本机没有 launch_nodes 就自动启动，退出 TUI 时一并关闭": "Start launch_nodes locally if needed on connect and stop it on exit.",
    "工作空间 / 下降速度 / J3 检查（关节跳变检查始终开启）": "Check workspace, descent speed and J3. Joint step checks are always on.",
    "夹爪尖 X 最小, 最大（mm）": "Gripper tip X min, max (mm)",
    "夹爪尖 Y 最小, 最大（mm）": "Gripper tip Y min, max (mm)",
    "夹爪尖 Z 须高于（mm）": "Gripper tip Z must exceed this value (mm)",
    "末端最大下降速度（m/s）": "Maximum TCP descent speed (m/s)",
    "相邻两次主臂指令的最大关节跳变（rad）": "Maximum joint change between leader commands (rad)",
    "J3 变号时停止": "Stop if J3 changes sign",
    "录制 GelSight 触觉图像（关闭时 gel1/gel2 都不打开）": "Record tactile images. When off, neither gel1 nor gel2 opens.",
    "序列号（如 2BNK-CE1Q）、/dev/videoN 或编号；标定页「相机」可检测": "Serial (e.g. 2BNK-CE1Q), /dev/videoN or index. Detect under Calibration > Cameras.",
    "第二个传感器，留空 = 不使用": "Second sensor. Leave blank if unused.",
    "保存的触觉图像宽（像素）": "Saved tactile image width (px)",
    "保存的触觉图像高（像素）": "Saved tactile image height (px)",
    "缩放前每边裁掉的比例，[0, 0.5)；默认 1/7 同 gsrobotics": "Fraction cropped per edge before resizing, [0, 0.5). Default: 1/7 (gsrobotics).",
    "不能为空，且不能包含 / \\ :": "Required. Cannot contain / \\ :",
    "须在 1-100 之间": "Must be 1-100", "须在 16-4096 之间": "Must be 16-4096",
    "每个值须在 [0, 0.5) 之间": "Each value must be in [0, 0.5)",
    "须在 [0, 0.5) 之间": "Must be in [0, 0.5)", "须在 1-65535 之间": "Must be 1-65535",
    "须 >= 0": "Must be >= 0", "须 > 0": "Must be > 0", "不能为空": "Required",
    "最小值须小于最大值": "Minimum must be less than maximum",
    "不能和 GelSight 1 是同一个设备": "Must differ from GelSight 1",

    # Episodes
    "刷新": "Refresh", "深度检查": "Verify", "移到回收站": "Move to trash",
    "项目": "Project", "开始时间": "Start time", "帧数": "Frames", "大小": "Size",
    "状态": "Status", "详情": "Details",
    "正在扫描 {} ...": "Scanning {} ...",
    "共 {} 条，{} 帧，{}": "Episodes: {}   Frames: {}   {}",
    "，{} 条有问题": "   With issues: {}",
    "（另有 {} 项）": " (+{} more)",
    "正常（已深度检查）": "OK (verified)", "正常": "OK",
    "没有 episode": "No episodes", "   帧号 {}..{}": "   Frame IDs: {}..{}",
    "正在检查 {} ...": "Checking {} ...", "发现问题": "Issues found",
    "这条 episode 正在录制": "This episode is being recorded.",
    "移动失败：{}": "Move failed: {}", "已移到 {}": "Moved to {}",
    "把 episode {}（{} 帧）移到\n{}？\n\n不会真正删除，把文件夹移回 collect_data 即可恢复。":
        "Move episode {} ({} frames) to\n{}?\n\nTo restore it, move the folder back to collect_data.",
    "空 episode": "Empty episode", "深度检查：": "Verification: ",
    "……（超过 20 个问题，停止检查）": "Stopped after more than 20 issues.",

    # Calibration
    "串口": "Ports",
    "插好主臂和夹爪后扫描。先探测主臂（Dynamixel，2M / 1M 波特率），再在剩下的串口里找夹爪。":
        "Connect the leader and gripper, then scan. The scan checks for the leader first "
        "(Dynamixel, 2M / 1M baud), then checks the remaining ports for the gripper.",
    "扫描串口": "Scan ports", "保存串口": "Save ports", "零位": "Offsets",
    "作用：把主臂读数和从臂关节零位对齐。标定后，主臂处于读取时的姿态，从臂就对应 start_joints（从臂初始位 -90,0,-90,0,90,90 度）。\n"
    "操作：可先点「从臂回初始位」让从臂作参照，再把主臂摆成和从臂相同的姿态，松开扳机，然后读取；读取和保存零位本身不会让臂动。":
        "Align the leader readings with the follower's zero offsets. The measured leader pose will "
        "correspond to the follower's start_joints (-90, 0, -90, 0, 90, 90 degrees).\n"
        "Use Home follower as a reference if needed. Match the leader to the follower, release the "
        "trigger, then read the offsets. Reading and saving offsets do not move either arm.",
    "从臂回初始位": "Home follower", "读取零位": "Read offsets", "保存零位": "Save offsets",
    "手柄检查": "Hand check",
    "短按主臂 A 键解锁（关闭力矩，可自由转动），再按一次锁定。用来调整手柄；显示的是标定后的角度。":
        "Tap A to unlock the leader (torque off) for adjustment. Tap again to lock. Angles shown are calibrated.",
    "开始": "Start", "相机": "Cameras",
    "检测已连接的 RealSense 相机（会重置相机，需要几秒）和 GelSight Mini，把 RealSense 序列号分配给 top / left，GelSight 分配给 gel1（gel2 预留，可不用）。检测前先关闭其他占用相机的程序。":
        "Close other camera apps before detection. Detecting RealSense and GelSight Mini resets the RealSense "
        "cameras and takes a few seconds. Assign RealSense serials to top / left and GelSight to gel1 (gel2 optional).",
    "检测": "Detect", "保存相机": "Save cameras", "（请先检测）": "Detect first",
    "（预留）": " (spare)", "日志": "Log", "  [模拟硬件：演示模式，不写 ini]": "  [Simulation: INI read-only]",
    "模拟硬件：{}未写入（演示模式）": "Simulation: {} not saved (demo mode)",
    "演示模式：{}未写入 ini": "Demo mode: {} not written to INI",
    "设备": "Device", "ini 当前值": "Current INI value", "扫描结果\n": "Scan result\n",
    "未找到": "Not found", "未分配的串口：{}\n": "Unassigned ports: {}\n",
    "主臂和夹爪都已找到。": "Leader and gripper found.",
    "正在扫描串口 ...": "Scanning ports ...", "串口扫描失败：{}": "Port scan failed: {}",
    "串口已写入 ini": "Ports written to INI", "串口已保存": "Ports saved",
    "没有找全所有设备。只保存找到的串口吗？（没找到的保持 ini 原值）":
        "Some devices were not found. Save detected ports only? Missing devices will keep their INI values.",
    "从臂将运动到初始位（-90,0,-90,0,90,90 度）。\n请确认从臂周围没有人和障碍物。":
        "The follower will move to its home pose (-90, 0, -90, 0, 90, 90 degrees).\n"
        "Confirm that there are no people or obstacles around the follower.",
    "当前界面无法启动从臂服务": "This screen cannot start the follower server.",
    "等待从臂服务就绪（最长 60 秒）...": "Waiting up to 60 seconds for the follower server...",
    "从臂服务启动失败：": "Follower server failed to start: ", "无输出": "No output",
    "从臂已到初始位，现在把主臂摆成相同姿态后读取零位": "Follower is home. Match the leader pose, then read offsets.",
    "从臂回初始位失败：{}": "Failed to home follower: {}",
    "正在读取主臂关节 ...": "Reading leader joints ...",
    "读取零位失败：{}（请先检查串口）": "Could not read offsets: {} (check ports first)",
    "  原始关节角（度） {}\n": "  Raw joints (degrees) {}\n",
    "  零位  当前 {}\n": "  Offsets  Current {}\n", "        新值 {}\n": "           New {}\n",
    "        最大变化 {:.2f} rad\n": "           Max change {:.2f} rad\n",
    "  夹爪  当前 {}  新值 {}\n": "  Gripper  Current {}  New {}\n",
    "\n有零位变化超过 {} rad：请确认主臂确实在初始姿态。": "\nOffset change exceeds {} rad. Check that the leader is in its home pose.",
    "零位和夹爪参数已写入 ini": "Offsets and gripper settings written to INI", "零位已保存": "Offsets saved",
    "有零位变化超过 {} rad，仍然保存吗？": "Offset change exceeds {} rad. Save anyway?",
    "无法打开主臂：{}": "Could not open leader: {}",
    "手柄检查已停止，主臂已锁定": "Hand check stopped. Leader locked.",
    "主臂  ": "Leader  ", " 已解锁 ": " Unlocked ", " 已锁定 ": " Locked ",
    "按下": "pressed", "松开": "released", "  关节角（度） ": "  Joints (deg) ", "   扳机 {:.2f}\n": "   Trigger {:.2f}\n",
    "正在检测 RealSense 相机和 GelSight ...": "Detecting RealSense cameras and GelSight ...",
    "相机检测失败：{}": "Camera detection failed: {}",
    "RealSense 找到 {} 个：{}\n": "RealSense found: {} ({})\n",
    "已连接\n": "Connected\n", "未连接\n": "Disconnected\n", "未分配：{}\n": "Unassigned: {}\n",
    "GelSight 找到 {} 个：": "GelSight found: {}: ", "{}（{}）": "{} ({})", "无": "None",
    "GelSight 检测失败：{}\n": "GelSight detection failed: {}\n",
    "  {:<6}（不使用）\n": "  {:<6}(unused)\n", "（未连接）": " (disconnected)", "（不使用）": "(unused)",
    "找到 {} 个 RealSense、{} 个 GelSight": "Found {} RealSense and {} GelSight devices",
    "请为 top / left 都分配相机": "Assign both top and left cameras.",
    "各相机必须是不同的序列号": "Camera serial numbers must be unique.",
    "两个 GelSight 槽位不能是同一个设备": "The GelSight slots must use different devices.",
    "没有改动": "No changes", "相机已写入 ini：{}，GelSight：{}": "Saved cameras to INI: {}, GelSight: {}",
    "相机已保存": "Cameras saved", "（未分配 GelSight）": " (no GelSight assigned)",
    "正在打开相机：{}": "Opening cameras: {}", "无法打开相机：{}": "Could not open cameras: {}",
    "关闭窗口": "Close preview", "相机窗口已打开（top | left | GelSight）": "Preview open (top | left | GelSight)",
    "相机窗口出错：{}": "Preview error: {}", "相机窗口已关闭": "Preview closed",

    # Session events and errors shared with the CLI
    "按 c 连接。": "Press c to connect.",
    "连接时会自动启动从臂服务（launch_nodes）。": "The follower server (launch_nodes) starts on connect.",
    "按 Shift+N 启动从臂服务，或在另一个终端运行 launch_nodes.py。": "Press Shift+N to start the follower server or run launch_nodes.py in another terminal.",
    "等待从臂服务就绪（连接从臂、使能，最长 60 秒）...": "Waiting for the follower server to connect and enable the arm (up to 60 seconds)...",
    "重启全部服务：停止会话 → 重启从臂服务并清除报警 → 重新连接": "Restarting: stop session → restart follower server and clear alarms → reconnect",
    "从臂服务是外部启动的，TUI 无法重启它；如有报警，请在那个终端重启 launch_nodes": "Cannot restart an external follower server. If there are alarms, restart launch_nodes in its terminal.",
    "设置已写入 ini": "Settings written to INI",
    "相机窗口已打开（按 v 关闭）": "Preview open (press v to close)",
    "没有图形显示（未设置 DISPLAY），相机窗口需要桌面会话或 ssh -X": "No DISPLAY. Preview requires a desktop session or ssh -X.",
    "[从臂服务] ": "[Follower server] ", "正在关闭...": "Shutting down...",
    "主臂 A 键：解锁": "Leader A: unlock", "主臂 A 键：锁定": "Leader A: lock",
    "主臂 A 键：开始同步": "Leader A: start sync", "主臂 A 键：停止同步": "Leader A: stop sync",
    "就绪：长按 A 开始同步，按 B 开始录制": "Ready. Hold A to start sync, then press B to record.",
    "已启用 GelSight 但没有配置设备：在标定页「相机」检测并保存，或在设置页「触觉」里关闭 GelSight":
        "GelSight is enabled but not configured. Detect and save it under Calibration > Cameras, or disable it under Settings > Tactile.",
    "正在打开相机...": "Opening cameras...", "正在打开主臂...": "Opening leader...",
    "会话已停止": "Session stopped", "主臂跌落传感器触发": "Leader drop sensor triggered",
    "从臂正在插值靠近主臂姿态": "Moving follower toward the leader pose using interpolation",
    "主臂与从臂姿态相差过大，请把主臂摆到接近从臂的姿态后重试": "Poses differ too much. Move the leader closer to the follower pose and retry.",
    "关节跳变过大（关节详情见终端输出）": "Joint step too large (see terminal for details)",
    "安全保护：": "Safety stop: ", "未配置 GelSight 设备": "No GelSight device configured",
    "手柄检查已开始：短按 A 解锁/锁定主臂": "Hand check started. Tap A to unlock or lock the leader.",
    "从臂正在回到初始位...": "Homing follower...", "从臂已到初始位": "Follower is home",
    "串口：无": "Ports: none",
}

# Only match full backend messages; never substitute words inside paths or arbitrary logs.
MESSAGES = [(re.compile(pattern), template) for pattern, template in (
    (r"需要 (\d+) 个逗号分隔的值，实际 (\d+) 个", "Expected {} comma-separated values, got {}"),
    (r"须为 (.+) 之一", "Must be one of: {}"),
    (r"缺少 (.+)/", "Missing {}/"),
    (r"帧号不连续（(.+) 中只有 (\d+) 帧）", "Nonconsecutive frame IDs ({} contains only {} frames)"),
    (r"(.+)：(\d+) 张图像，observation (\d+) 帧", "{}: {} images, {} observation frames"),
    (r"(\d+\.pkl) 缺少字段 (.+)", "{} missing fields: {}"),
    (r"(\d+\.pkl) 数组形状不对（应为 (\d+) 维）", "{}: invalid array shape (expected {} dimensions)"),
    (r"(\d+\.pkl) 无法读取（(.+)）", "Cannot read {} ({})"),
    (r"(.+\.jpg) 是空文件", "{} is empty"),
    (r"串口：(.+)", "Ports: {}"),
    (r"应至少有 (\d+) 个串口（主臂 \+ 夹爪），只找到 (\d+) 个", "Expected at least {} ports (leader + gripper), found {}"),
    (r"(\w+)：没有串口响应", "{}: no port responded"),
    (r"(\w+)：未找到", "{}: not found"),
    (r"(\w+)：(.+) 无响应（(.+)）", "{}: {} did not respond ({})"),
    (r"未分配的串口：(.+)", "Unassigned ports: {}"),
    (r"(\w+)：零位 (.+)，夹爪 (.+)", "{}: offsets {}, gripper {}"),
    (r"手柄检查中止：(.+)", "Hand check aborted: {}"),
    (r"已启动 launch_nodes.py（pid (\d+)）", "Started launch_nodes.py (PID {})"),
    (r"就绪：(.+)", "Ready: {}"),
    (r"已退出（代码 (.+)）", "Exited (code {})"),
    (r"异常退出（代码 (.+)）", "Unexpected exit (code {})"),
    (r"(\d+) 秒内未就绪", "Not ready after {} seconds"),
    (r"从臂服务无响应（(\d+) 秒超时），请检查 launch_nodes 是否在运行、从臂网络是否正常",
     "Follower server timed out after {} seconds. Check launch_nodes and the follower network."),
    (r"相机窗口出错：(.+)", "Preview error: {}"),
    (r"正在打开 GelSight (\w+)（(.+)）\.\.\.", "Opening GelSight {} ({})..."),
    (r"正在连接从臂服务 (.+)\.\.\.", "Connecting to follower server {}..."),
    (r"无法从 (.+) 获取机型", "Could not get robot model from {}"),
    (r"相机线程已启动：(.+)", "Camera threads started: {}"),
    (r"从臂服务报告 (\d+) 个自由度，单臂版需要 (\d+) 个（是否连到了双臂版的 launch_nodes？）",
     "Follower server reports {} DOF; single-arm mode requires {}. Check for a dual-arm launch_nodes server."),
    (r"机型：(.+)，从臂正在回到初始位\.\.\.", "Model: {}. Homing follower..."),
    (r"当前状态 (.+) 下无法启动", "Cannot start in state {}"),
    (r"开始录制 (.+)", "Recording started: {}"),
    (r"已停止录制 (.+)（(\d+) 帧）", "Recording stopped: {} ({} frames)"),
    (r"(\w+) 相机线程退出，请检查相机", "Camera thread stopped. Check {}."),
    (r"(\w+) 相机：(.+)", "{} camera: {}"),
    (r"找不到 GelSight 设备 (.+)（已连接：(.+)）", "GelSight device {} not found (connected: {})"),
    (r"无法打开 GelSight (.+)（(.+)）", "Could not open GelSight {} ({})"),
    (r"GelSight (.+) 读取失败（设备断开？）", "GelSight {} read failed (disconnected?)"),
    (r"末端下降过快（(.+) m/s）", "TCP descending too fast ({} m/s)"),
    (r"超出安全工作空间（夹爪尖 (.+) mm）", "Outside safe workspace (gripper tip {} mm)"),
    (r"J3 超出安全范围（(.+) rad，须 < 0）", "J3 outside safe range ({} rad, must be < 0)"),
)]
