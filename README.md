# Dobot Xtrainer — 数据采集精简版（单臂 + GelSight 分支）

基于越疆 Xtrainer 官方程序（源自 GELLO / ACT，见 THIRD-PARTY-LICENSES）裁剪，只保留**主臂遥操作 + 相机录制**，产出 `collect_data/`。训练、推理、HDF5 转换等已移除。

**本分支是单臂 + 触觉版**：只用左主臂和左从臂（关节/动作都是 7 维：6 关节 + 夹爪），录 top、left 两个 RealSense 和 GelSight Mini 触觉图像（`gel1`，另预留 `gel2` 一个槽位）。右主臂、右从臂、右夹爪、right 相机都不再使用。双臂版在 `main` 分支。

## 目录

```
dobot_control/   主臂(Dynamixel)、从臂(Dobot TCP)、夹爪(Feetech)、RealSense、GelSight Mini 驱动与 ZMQ 节点
  cameras/gelsight_camera.py  GelSight Mini（USB UVC，OpenCV 读取，裁边 + 缩放）
  collector.py   采集核心 CollectorSession（按键状态机、控制循环、录制），CLI/TUI/GUI 共用
  settings.py    [COLLECT] [NETWORK] [SAFETY] [GELSIGHT] 运行设置（读写 ini）
  config.py      硬件标定段 [HAND_LEFT] [GRIPPER_LEFT] [CAMERA] 读写
  safety.py      正运动学 + 工作空间/速度/J3 安全检查
  motion.py      回零、插值靠近、关节跳变检查、指示灯
  fake.py        假主臂/从臂/相机/GelSight，无硬件调试用
  calibration.py 找串口、读零位、手柄检查、相机序列号（标定脚本的可复用版本）
  episodes.py    episode 列表、完整性检查、移入回收站
  tui/           Textual 终端界面：采集仪表盘、设置页、episode 管理、标定工具
  format_obs.py  存 pkl；utils.py 串口扫描/授权、mk_dir、wait_period
  robots/controller_info.py  固件版本、机型查询（HTTP 22000）
experiments/     launch_nodes.py（从臂服务，只连左臂）  run_control.py（命令行采集）  run_tui.py（终端界面采集）
scripts/         1_find_port / 2_get_offset / 3_just_buttonA / 5_camera_read
scripts/dobot_config/dobot_settings.ini   串口、标定、相机序列号
third_party/     DynamixelSDK、feetech scservo_sdk（随仓库内置）
```

## 安装

```bash
pip install -r requirements.txt
```

用 `opencv-python`，不要装 `opencv-python-headless`，后者不能弹出相机窗口。

串口权限（只需配置一次，之后程序不再需要 sudo 密码）：

```bash
sudo cp scripts/99-xtrainer-serial.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
```

规则让 `/dev/ttyUSB*`、`/dev/ttyACM*` 对普通用户可读写，并把 FTDI 串口的 USB 延迟设为 1 ms。没装规则时，程序只会尝试免密码的 `sudo -n`，失败就打印提示，不会询问或保存密码。

## 使用流程（均在仓库根目录执行）

```bash
python -m scripts.1_find_port      # 识别主臂/夹爪串口，写入 ini
python scripts/3_just_buttonA.py   # 只测 A 键锁定/解锁，用来调整手柄姿态
python -m scripts.2_get_offset     # 主臂摆成从臂初始位的姿态，把主臂读数与从臂零位对齐
python -m scripts.5_camera_read    # （可选）检查 top/left 相机和 GelSight 的画面（Esc 退出）
python experiments/launch_nodes.py # 终端 1：连接从臂（左臂），ZMQ 服务
python experiments/run_control.py  # 终端 2：遥操作与录制
python experiments/run_control.py --fake --show-img False  # 无硬件模拟运行
```

也可以只开一个终端，用终端界面代替上面两个终端：

```bash
python experiments/run_tui.py            # 按 c 连接；--connect 启动即连接
python experiments/run_tui.py --fake     # 无硬件：数字键 1-3 模拟主臂按键
```

在 TUI 主界面按 **`i`** 切换到英文，再按一次切回中文（也可用 `F2`）。录制中可以直接切换，不会中断当前 episode。首次启动默认中文，之后自动记住上次选择（`$XDG_CONFIG_HOME/xtrainer-tui/language`，默认 `~/.config/xtrainer-tui/language`）。

Press **`i`** or `F2` on the dashboard to switch between Chinese and English, even while recording. The TUI remembers your choice across restarts.

TUI 按 `c` 连接时，如果本机还没有从臂服务在运行，会自动在后台启动 `launch_nodes.py`，等它连上从臂并就绪（最长 60 秒）后再开始采集；它的输出显示在事件日志里（去掉了空闲时每毫秒一行的超时打印）。按 `Shift+N` 可以单独启动/关闭从臂服务（会话运行时不能关闭），退出 TUI 时一并关闭。如果已经在别的终端手动运行了 `launch_nodes.py`，TUI 会识别为"外部启动"并直接使用，不会重复启动，退出时也不会关闭它。设置里的 `[NETWORK] auto_start_node = False` 可以关掉自动启动；`zmq_host` 不是本机地址时也不会自动启动。

从臂服务如果中途退出，控制循环在 10 秒无响应后报错停止，不会再像原来那样一直卡住。

录制只用主臂 B 键（键盘不再能开始/停止录制）。遇到报错（从臂报警、关节跳变、安全保护、相机掉线、从臂服务无响应等）时按 `r` 重启全部服务：停止当前会话并释放主臂串口和相机 → 重启从臂服务，并在使能前对从臂执行 `ClearError()` 清除控制器报警 → 重新连接，从臂回到初始位。录制中按 `r` 需连按两次，正在录的那条会正常结束保存。从臂服务如果是在别的终端手动启动的，TUI 无法重启它，只会重新连接。注意 `ClearError()` 只清除报警状态，碰撞等报警请先确认现场安全再按 `r`。

TUI 显示会话状态、主臂的锁定/同步、录制中的 episode 和帧数、指示灯、控制频率和相机帧率，以及事件日志。键位：`c` 连接/重连，`n` 从臂回初始位（需先停止同步和录制，会先确认），`Shift+N` 启动/关闭从臂服务，`e` 设置，`l` episode 管理，`k` 标定工具，`v` 打开/关闭相机窗口，`r` 重启全部服务（见下），`s` 停止会话，`q` 退出（录制中需连按两次）。模拟模式额外有 `1`/`2` A 短按/长按，`3` B（模拟模式下即使没配置 GelSight 也会模拟一个 gel1）。相机窗口（窗口名 `0`）把 top | left | gel1 (| gel2) 并排显示，每格 640x480，`[COLLECT] show_img = True` 时连接后自动弹出，点窗口的关闭按钮或按 `v` 关闭。窗口需要图形桌面，在没有 `DISPLAY` 的 SSH 终端里会提示不可用，不影响采集。

按键：长按 A 开/关同步（黄灯）；短按 A 锁定/解锁；B 开始/停止录制（绿灯），仅在同步时才能开始。出错（关节跳变、安全保护、相机或 GelSight 掉线）时亮红灯并停止会话。

## GelSight Mini

GelSight Mini 在 Linux 上是一个免驱 USB 摄像头（V4L2 名称形如 `GelSight Mini R0B 2BNK-CE1Q`，最后一段是序列号）。程序用 OpenCV 打开它，每帧先按 `border`（默认 1/7，同 gsrobotics 的 `resize_crop_mini`）裁掉四边，再缩放到 `width`x`height`（默认 320x240），按 `jpeg_quality` 存成 jpg。

配置在 `[GELSIGHT]` 段：

| 键 | 说明 |
|---|---|
| `enabled` | 是否录制触觉图像。启用但 `gel1`/`gel2` 都为空时，连接会报错提示去标定 |
| `gel1` | 第一个传感器：序列号（推荐，如 `2BNK-CE1Q`，不随 USB 口变化）、`/dev/videoN` / `/dev/v4l/by-id/...` 或 OpenCV 编号 |
| `gel2` | 预留的第二个传感器，留空 = 不使用 |
| `width` `height` `border` `jpeg_quality` | 输出尺寸、裁边比例、JPEG 质量 |

最简单的配置方法：TUI 按 `k` → 「相机」→「检测」，在 GelSight gel1 下拉框选中检测到的传感器 → 「保存相机」。也可以在设置页（`e`）的「触觉」标签里手动填写或关闭。单独看画面：`python -m dobot_control.cameras.gelsight_camera [序列号]`。

GelSight 和相机一样在独立线程里持续读取，控制循环录制时取最新一帧，所以触觉帧与关节数据按控制循环对齐（Mini 自身约 25 fps，频率面板里可以看到）。

## 输出

```
<仓库上一级>/datasets/<project_name>/collect_data/<YYYYmmddHHMMSS>/
    topImg/ leftImg/   {idx}.jpg   640x480 BGR
    gel1Img/           {idx}.jpg   GelSight，默认 320x240 BGR（启用时；配置了 gel2 还有 gel2Img/）
    observation/       {idx}.pkl   joint_positions(7) joint_velocities(7) ee_pos_quat(7) gripper_position(1) control(7)
    meta.json                      各路图像的目录/尺寸/类型、机型、GelSight 设置
```

每条 episode 的帧号从 1 开始。

## 设置

`scripts/dobot_config/dobot_settings.ini` 中：

| 段 | 内容 |
|---|---|
| `[COLLECT]` | `save_root`（空 = `<仓库上一级>/datasets`）、`project_name`、`show_img`、`jpeg_quality`、`top_crop`（上,下,左,右 比例）、`control_hz`（0 = 不限速） |
| `[NETWORK]` | `left_ip`（从臂）`zmq_host` `zmq_port` `check_firmware` `robot_type`（auto / Nova 2 / Nova 5）、`auto_start_node`（TUI 自动启动从臂服务） |
| `[SAFETY]` | `enabled`、工作空间 `x_range` `y_range` `z_min`（mm）、`max_z_down_speed`（m/s）、`servo_step_limit`（rad）、`check_j3` |
| `[GELSIGHT]` | 见上文 GelSight Mini 一节 |

缺省值与原脚本写死的值一致。`run_control.py` 的命令行参数可临时覆盖（`--help` 查看）。

也可以在 TUI 里按 `e` 打开设置页编辑这四段：保存（`ctrl+s`）前会检查取值范围，有错的字段标红并在底部列出原因；"恢复本页默认值" 把当前页恢复为缺省值（保存后才生效）。保存只写这四段，不动标定段；会话进行中保存的设置在下次连接时生效。注意命令行覆盖的值（如 `--project-name`）在设置页里保存后会写入 ini。

## Episode 管理（TUI 按 `l`）

列出当前项目的所有 episode（可在顶部切换项目），显示开始时间、帧数、大小和状态。打开时自动做结构检查：图像目录（meta.json 里列出的，或 topImg/leftImg 及所有 `*Img`）和 observation 都在、图像和 pkl 帧号一致、帧号连续。`v` 对选中的 episode 做深度检查（逐个读取 pkl 并检查字段和形状、检查 jpg 非空）。`d` 把选中的 episode 移到 `<项目>/trash/`，不会真正删除，把目录移回 `collect_data/` 即可恢复；正在录制的 episode 不能移走。

## 标定工具（TUI 按 `k`）

四个标签页对应四个标定脚本，结果先显示，确认后再点保存写入 ini：

| 标签页 | 对应脚本 | 说明 |
|---|---|---|
| 串口 | `1_find_port` | 依次探测主臂（2M / 1M 波特率）和夹爪，显示 ini 当前值和扫描结果；没找全时保存前会确认，只写找到的 |
| 零位 | `2_get_offset` | 把主臂读数与从臂关节零位对齐：可先点「从臂回初始位」让从臂走到初始位作参照（会先确认，必要时自动启动从臂服务），再把主臂摆成相同姿态后读取，标定后主臂在该姿态时从臂即对应 start_joints；显示新旧零位，变化超过 0.5 rad 时提示并在保存前确认 |
| 手柄检查 | `3_just_buttonA` | 短按 A 解锁/锁定，实时显示关节角度和按键，用来调整手柄；离开时主臂会重新锁定 |
| 相机 | `5_camera_read` | 检测已连接的 RealSense 序列号（分配给 top / left）和 GelSight Mini（分配给 gel1，gel2 预留）；"相机窗口"按钮按当前分配弹出窗口，用来确认方向和位置 |

会话运行时不能进入标定（会占用主臂、相机和 GelSight），先按 `s` 停止。`--fake` 下标定是演示模式，不会写 ini。原来的四个脚本仍然可以单独使用。
