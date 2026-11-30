"""Single-arm (left) motion helpers: home pose, leader/follower approach, joint-jump check, light.

Joint vectors are 7 long: 6 arm joints (rad) + gripper (0..1).
"""
import time

import numpy as np

from dobot_control.utils import wait_period

GRIPPER = 6   # index of the gripper value in a 7-dof joint vector

HOME_VIA = np.deg2rad([-90, 30, -110, 20, 90, 90, 0])
HOME = np.deg2rad([-90, 0, -90, 0, 90, 90, 0])


def set_light(env, which_color, which_status):
    print("light change")
    if which_color == "red":
        env.set_do_status([3, 0])
        env.set_do_status([2, 0])
        env.set_do_status([1, which_status])
    elif which_color == "yellow":
        env.set_do_status([3, 0])
        env.set_do_status([2, which_status])
        env.set_do_status([1, 0])
    elif which_color == "green":
        env.set_do_status([3, which_status])
        env.set_do_status([2, 0])
        env.set_do_status([1, 0])
    return which_color


MOVE_STEP_RAD = 0.01    # max joint change per interpolation step
MOVE_STEP_MS = 30       # one step per ServoJ period (ServoJ t=0.03 s) -> ~0.33 rad/s


def _move_to(env, target):
    """Interpolate to target at a fixed pace. The dual-arm build had no explicit pacing: each
    step commanded two arms (+ two grippers), which slowed it down enough. With one arm the
    steps went out twice as fast and ServoJ jumped, so pace every step explicitly."""
    curr_joints = env.get_obs()["joint_positions"]
    max_delta = (np.abs(curr_joints[:GRIPPER] - target[:GRIPPER])).max()
    steps = max(int(np.ceil(max_delta / MOVE_STEP_RAD)), 1)
    for jnt in np.linspace(curr_joints, target, steps + 1)[1:]:
        tic = time.time()
        env.step(jnt)
        wait_period(MOVE_STEP_MS, tic)


def robot_pose_init(env):
    """Drive the follower to the home pose through a raised via point (as the original)."""
    _move_to(env, HOME_VIA)
    _move_to(env, HOME)


def servo_action_check(action, last_action, step_len=0.9):
    """Reject a leader command whose joints jumped more than step_len (a +-2pi wrap is unwrapped).
    Returns (ok, action)."""
    if (np.abs(action - last_action) > step_len).any():
        joint_index = np.where(np.abs(action - last_action) > step_len)
        print("action: ", action)
        print("last_action: ", last_action)
        for j in joint_index[0]:
            if j == GRIPPER:
                continue
            pi_2_cal = (action[j] - last_action[j]) / np.pi
            if 1.85 < abs(pi_2_cal) < 2.15:
                action[j] = action[j] - 2 * np.pi * (pi_2_cal / abs(pi_2_cal))
            else:
                print("Servo action dev is too big")
                print(f"Joint [{j}], leader: {action[j]}, follower: {last_action[j]}, "
                      f"diff: {(action[j] - last_action[j]) / np.pi}")
                return 0, action
    return 1, action


def pose_check(env, agent):
    """Leader pose close enough (0.6 rad) to the follower to start servoing?"""
    start_pos = agent.act(env.get_obs())
    joints = env.get_obs()["joint_positions"]
    return servo_action_check(start_pos, joints, 0.6)


def dynamic_approach(env, agent):
    """Interpolate the follower to the current leader pose; returns the leader action."""
    ok, action1 = pose_check(env, agent)
    assert ok, set_light(env, "red", 1)
    joints = env.get_obs()["joint_positions"]
    joints[GRIPPER] = action1[GRIPPER]
    steps = int(max(np.abs(action1[:GRIPPER] - joints[:GRIPPER])) / 0.01)
    for jnt in np.linspace(joints, action1, steps):
        env.step(jnt)
        wait_period(50, time.time())
    ok, action1 = pose_check(env, agent)
    assert ok, set_light(env, "red", 1)
    return action1
