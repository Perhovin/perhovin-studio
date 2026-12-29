"""The thin layer over LeRobot, the motors and the cameras."""
import ctypes
import os
import re
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path

from .safety import JOINTS

BOARD = (0x1A86, 0x55D3)                  # the motor board of the arm (CH343)
CAMERA_MODEL = "vid_1e45&pid_8022"        # both cameras of the arm; the camera of the laptop is never touched
ANSWER_MS = 20                            # a healthy arm answers in 1–3 ms, 8 ms at most
FFMPEG = Path(sys.prefix) / "Library/bin/ffmpeg.exe"


# The settings LeRobot gives to the follower, so the arm behaves as in the recordings.
SETTINGS = {"Return_Delay_Time": 0, "Maximum_Acceleration": 254, "Acceleration": 254, "Operating_Mode": 0, "P_Coefficient": 16, "I_Coefficient": 0, "D_Coefficient": 32}
GRIPPER_SETTINGS = {"Max_Torque_Limit": 500, "Protection_Current": 250, "Overload_Torque": 25}
OUTSIDE = 23                              # steps, 2°: a joint further outside its limits would jerk back when it is switched on. In the 30 episodes none was outside
_PORT_GONE = re.compile(r"denied|cannot find|not functioning|not recognize|aborted|handle is invalid|does not exist", re.I)


class Busy(Exception):
    """Another program holds the port or the camera."""


class Unplugged(ConnectionError):
    """The port itself does not work any more, so the motors were not even asked."""


class Outside(Exception):
    """Some joints stand beyond the limits of the calibration."""

    def __init__(self, joints):
        super().__init__(joints)
        self.joints = joints


class Moved(Exception):
    """The number of this camera now belongs to another one, so it has to be opened again."""


class Motors:
    """One arm on LeRobot's motor bus."""

    def __init__(self, port, calibration):
        from lerobot.motors import Motor, MotorCalibration, MotorNormMode, SerialMotorsBus
        modes = [MotorNormMode.DEGREES] * 5 + [MotorNormMode.RANGE_0_100]
        self._bus = SerialMotorsBus(
            port=port,
            motors={name: Motor(i, "sts3215", mode) for i, (name, mode) in enumerate(zip(JOINTS, modes), 1)},
            calibration={name: MotorCalibration(**calibration[name]) for name in JOINTS},
        )
        self._bus.default_timeout = ANSWER_MS
        try:
            self._bus.connect(handshake=False)
        except ConnectionError as error:
            if "denied" in str(error.__cause__).lower():
                raise Busy(f"{error.__cause__}") from error
            raise

    def _read(self, name, normalize=False):
        try:
            return list(self._bus.sync_read(name, normalize=normalize).values())
        except ConnectionError as error:
            raise Unplugged(str(error)) if _PORT_GONE.search(str(error)) else error

    def positions(self):
        return [float(v) for v in self._read("Present_Position", True)]

    def raw(self):
        """Positions in steps of the motors, 4096 per turn."""
        return [int(v) for v in self._read("Present_Position")]

    def health(self):
        return {"volts": [v / 10 for v in self._read("Present_Voltage")], "heat": self._read("Present_Temperature"),
                "alarms": self._read("Status"), "torque": self._read("Torque_Enable")}

    def heat_limits(self):
        return self._read("Max_Temperature_Limit")

    def calibration(self):
        return {name: vars(value) for name, value in self._bus.read_calibration().items()}

    def write(self, goal):
        self._bus.sync_write("Goal_Position", dict(zip(JOINTS, goal)))

    def hold(self):
        """Switches the motors on in the pose they have now. Their old goal would make the arm jump, so it is replaced first and read back."""
        if not any(self._read("Torque_Enable")):
            self._prepare()
        present, lows, highs = self.raw(), self._read("Min_Position_Limit"), self._read("Max_Position_Limit")
        goals = [max(low, min(high, now)) for now, low, high in zip(present, lows, highs)]
        if outside := [name for name, now, goal in zip(JOINTS, present, goals) if abs(now - goal) > OUTSIDE]:
            raise Outside(outside)
        for name, goal in zip(JOINTS, goals):
            self._bus.write("Goal_Position", name, goal, normalize=False, num_retry=2)
        if (written := self._read("Goal_Position")) != goals:
            raise RuntimeError(f"the motors have the goals {written} instead of {goals}")
        self._bus.enable_torque(num_retry=2)

    def release(self):
        self._bus.disable_torque(num_retry=5)

    def _prepare(self):
        """Only what differs is written, because the memory of the motors wears out."""
        wanted = {name: [value] * 6 for name, value in SETTINGS.items()}
        different = [(motor, name, value) for name, values in wanted.items() for motor, now, value in zip(JOINTS, self._read(name), values) if now != value]
        different += [("gripper", name, value) for name, value in GRIPPER_SETTINGS.items() if self._read(name)[5] != value]
        if different:
            self._bus.disable_torque(num_retry=2)      # this also unlocks the memory
        for motor, name, value in different:
            self._bus.write(name, motor, value, normalize=False, num_retry=2)

    def set_middle(self):
        """The present pose becomes the middle of every joint. Until apply() only raw() works."""
        self._bus.disable_torque(num_retry=2)
        self._bus.set_half_turn_homings()

    def apply(self, calibration):
        from lerobot.motors import MotorCalibration
        self._bus.disable_torque(num_retry=2)
        self._bus.write_calibration({name: MotorCalibration(**calibration[name]) for name in JOINTS})

    def silent(self):
        """Motors that do not answer. When neither the first nor the last one does, the others are not asked."""
        ends = [name for name in (JOINTS[0], JOINTS[-1]) if self._bus.ping(name) is None]
        if len(ends) == 2:
            return list(JOINTS)
        return [name for name in JOINTS if name in ends or (name not in (JOINTS[0], JOINTS[-1]) and self._bus.ping(name) is None)]

    def close(self):
        self._bus.disconnect(disable_torque=False)


class Camera:
    """LeRobot's camera with the settings of the first recordings."""

    # OpenCV keeps all cameras of a process in one table by their number, and it is not made for several threads.
    # When a camera is plugged in, the numbers of the others move. So cameras are opened one after another,
    # and a camera whose number is needed by another one gives it up.
    table, numbers = threading.RLock(), {}

    def __init__(self, index):
        with Camera.table:
            if index in Camera.numbers:
                Camera.numbers[index].leave()
            self._index, self._left = index, False
            self._open(index)
            Camera.numbers[index] = self

    def _open(self, index):
        from lerobot.cameras.configs import Cv2Backends
        from lerobot.cameras.opencv import OpenCVCamera, OpenCVCameraConfig
        self._camera = OpenCVCamera(OpenCVCameraConfig(
            index_or_path=index, fps=30, width=640, height=480, fourcc="MJPG", backend=Cv2Backends.DSHOW))
        try:
            self._camera.connect()
        except (ConnectionError, RuntimeError, TimeoutError) as error:
            raise Busy(str(error)) from error

    def read(self):
        """The newest picture as RGB. An unplugged camera keeps giving its last picture, so the caller compares them."""
        try:
            return self._camera.async_read(timeout_ms=1500)
        except Exception as error:
            raise Moved from error if self._left else error

    def leave(self):
        self._left = True
        self.close()

    def close(self):
        with Camera.table:
            if Camera.numbers.get(self._index) is self:
                del Camera.numbers[self._index]
                self._camera.disconnect()


class RealDevices:
    kind = "real"

    def ports(self):
        """{serial number: port} of the arm boards."""
        if os.environ.get("STUDIO_NO_DEVICES"):      # tests must never move the real arm
            return {}
        from serial.tools import list_ports
        return {p.serial_number: p.device for p in list_ports.comports() if (p.vid, p.pid) == BOARD and p.serial_number}

    def open_motors(self, port, calibration):
        return Motors(port, calibration)

    def cameras(self):
        """Windows names of the arm cameras that are plugged in. Nothing is opened."""
        return set() if os.environ.get("STUDIO_NO_DEVICES") else {p for p in _capture_devices() if CAMERA_MODEL in p}

    def open_camera(self, path):
        with Camera.table:
            index = _camera_order().index(path)
            camera = Camera(index)
            # The numbers move when a camera is pulled out meanwhile. Then this could be somebody else's camera.
            if _camera_order()[index:index + 1] != [path]:
                camera.close()
                raise Busy("the order of the cameras changed while opening")
            return camera


class _Guid(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


_CAPTURE = _Guid(0x65E8773D, 0x8F56, 0x11D0, (ctypes.c_ubyte * 8)(0xA3, 0xB9, 0x00, 0xA0, 0xC9, 0x22, 0x31, 0x96))
_config = ctypes.WinDLL("cfgmgr32")


def _capture_devices():
    size = wintypes.ULONG()
    _config.CM_Get_Device_Interface_List_SizeW(ctypes.byref(size), ctypes.byref(_CAPTURE), None, 0)
    names = ctypes.create_unicode_buffer(max(size.value, 1))
    if _config.CM_Get_Device_Interface_ListW(ctypes.byref(_CAPTURE), None, names, size, 0):
        return []
    return [name.lower() for name in names[:size.value].split("\0") if name]


def _camera_order():
    """Windows names in the order in which OpenCV numbers the cameras."""
    text = subprocess.run([FFMPEG, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stderr
    found = re.findall(r'"[^"\n]+" \((video|none|audio)[^)]*\)\s*\n[^\n]*Alternative name "([^"]+)"', text)
    return [path.removeprefix("@device_pnp_").lower() for kind, path in found if kind != "audio"]
