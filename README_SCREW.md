# Screw-task collector (axis lock)

Branch `feat/screw-experiment` of `X-Trainer-Data-tui` (from feat/i18n-zh-en 6455402) (working tree, incl. the local `dobot_settings.ini`), plus a J1–J5 axis lock for the E07 screw task. 

```
python experiments/launch_nodes.py      # or let the TUI start it
python experiments/run_tui_screw.py --project-name Screw
```

## Flow

1. `c` connect. Long-press **A** to servo.
2. Move the master arm until the J6 axis is aligned with the screw and the open gripper straddles two flats of the grip.
3. Press **a**: J1–J5 are locked at the follower's current command. From now on only J6 and the gripper follow the master arm. The pose is written to `<save_root>/<project>/axis_lock.json` (every lock is also appended to `axis_lock_history.jsonl`).
4. **B** starts / stops recording. Recording is refused while the axis is not locked.
5. To re-align: long-press **A** to stop servoing, press **a** to unlock, long-press **A** again (the follower interpolates back to the master arm).

6. **n** (after a y/n confirmation, servo off) drives the follower back to the start pose. This clears the lock: align and press **a** again.

7. **p** opens the preset dialog:
   - *Save current pose* stores the follower's current J1–J6 under a name (same name overwrites) in `scripts/dobot_config/axis_presets.json`.
   - *Move to selected* (axis locked first, then servo and recording off, after a y/n confirmation) drives the follower slowly to the saved J1–J6 by joint interpolation and locks J1–J5 there. The leader's J6 must be within 0.6 rad of the preset J6 for the next servo start.
   - To go back to a preset after `n`, a reconnect or an unlock: long `A` → `a` (lock) → long `A` (stop) → `p` → move. The move is refused while unlocked: otherwise the next servo start lets J1–J5 follow the leader and the follower jumps.
   - *Delete selected* removes a preset.
   The file ships with `screw-2026-12-16`: the pose aligned and locked on 16 Dec (J1–J6 = -77.8, -39.7, -25.5, -26.8, 88.4, 91.6°).

A lock lasts one session: every new connection starts unlocked and must be aligned again.

## What changes in the data

- `observation/*.pkl`: `control[0:5]` and `joint_positions[0:5]` equal the locked values in every frame.
- `meta.json`: `"task": "screw"` and `"axis_lock": {joints, joints_deg, names, locked_at}`.

## Files added

- `dobot_control/axis_lock.py` — `AxisLock` (`apply(action)` replaces J1–J5; reuse it to mask VLA outputs at inference), save / load, `LockedAgent`.
- `dobot_control/screw_collector.py` — `ScrewCollectorSession` (lock / unlock requests, recording guard, meta).
- `dobot_control/tui/screw_app.py` — `ScrewCollectorApp` (keys `a` and `p`, axis panel, EN strings).
- `dobot_control/tui/preset_screen.py` — preset dialog.
- `scripts/dobot_config/axis_presets.json` — saved presets.
- `experiments/run_tui_screw.py` — entry point.

No existing file was changed.
