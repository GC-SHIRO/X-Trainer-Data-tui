"""Show the top / left RealSense cameras and the configured GelSight Minis side by side.

    python -m scripts.5_camera_read
"""
import cv2

from dobot_control import calibration as cal
from dobot_control.cameras.gelsight_camera import list_gelsight_devices
from dobot_control.cameras.realsense_camera import get_device_ids
from dobot_control.config import load_ini_data_camera
from dobot_control.preview import compose

device_ids = get_device_ids()
print(f"Found {len(device_ids)} RealSense devices: ", device_ids)
print("GelSight devices: ", [f"{d.serial} ({d.path})" for d in list_gelsight_devices()])

assigned = load_ini_data_camera()
assigned.update(cal.gel_assigned())
print("Opening: ", assigned)
cams = cal.open_cameras(assigned)
canvas = None
try:
    while True:
        canvas = compose(cal.camera_frames(cams), canvas)
        cv2.imshow("0", canvas)
        if cv2.waitKey(1) == 27:   # Esc
            break
finally:
    cal.close_cameras(cams)
