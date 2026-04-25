import ctypes
import os
import multiprocessing
import time

DLL_PATHS = [
    os.path.join(os.environ.get("PROGRAMFILES", ""), "Ultraleap", "LeapSDK", "lib", "x64", "LeapC.dll"),
    os.path.join(os.environ.get("PROGRAMFILES", ""), "Ultraleap", "LeapSDK", "leapc_cffi", "LeapC.dll"),
    "LeapC.dll",
]

eLeapRS_Success = 0x00000000
eLeapRS_Timeout = 0xE2010004
eLeapEventType_Tracking = 0x100

class MSG(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32), ("type", ctypes.c_uint32),
        ("pointer", ctypes.c_void_p), ("device_id", ctypes.c_uint32),
    ]

TRACKING_NHANDS_OFF = 32
TRACKING_PHANDS_OFF = 36

HAND_GRAB_OFF = 36
HAND_PALM_X_OFF = 40
HAND_PALM_Y_OFF = 44
HAND_PALM_Z_OFF = 48

# fingertip = distal.next_joint, offset within LEAP_HAND
# digits start at +120, each 184 bytes, tip at +148 within digit
FINGERTIP_OFFSETS = [120 + i * 184 + 148 for i in range(5)]

# shared memory layout (21 doubles):
# [0]  palm_x (mm)
# [1]  palm_y (mm)
# [2]  palm_z (mm)
# [3]  grab_strength
# [4]  has_hand (0 or 1)
# [5..7]   thumb tip x,y,z
# [8..10]  index tip x,y,z
# [11..13] middle tip x,y,z
# [14..16] ring tip x,y,z
# [17..19] pinky tip x,y,z
SHARED_SIZE = 20


def _rf(addr):
    return ctypes.c_float.from_address(addr).value

def _ru(addr):
    return ctypes.c_uint32.from_address(addr).value

def _rp(addr):
    return ctypes.c_void_p.from_address(addr).value


def _leap_worker(shared, status_val):
    dll = None
    for path in DLL_PATHS:
        try:
            dll = ctypes.CDLL(path)
            break
        except OSError:
            continue
    if dll is None:
        status_val.value = -1
        return

    dll.LeapCreateConnection.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    dll.LeapCreateConnection.restype = ctypes.c_uint32
    dll.LeapOpenConnection.argtypes = [ctypes.c_void_p]
    dll.LeapOpenConnection.restype = ctypes.c_uint32
    dll.LeapPollConnection.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(MSG)]
    dll.LeapPollConnection.restype = ctypes.c_uint32
    dll.LeapDestroyConnection.argtypes = [ctypes.c_void_p]
    dll.LeapDestroyConnection.restype = None

    conn = ctypes.c_void_p()
    if dll.LeapCreateConnection(None, ctypes.byref(conn)) != eLeapRS_Success:
        status_val.value = -2
        return
    if dll.LeapOpenConnection(conn) != eLeapRS_Success:
        status_val.value = -3
        return

    status_val.value = 1
    msg = MSG()

    while True:
        try:
            result = dll.LeapPollConnection(conn, 500, ctypes.byref(msg))
        except Exception:
            time.sleep(0.05)
            continue

        if result == eLeapRS_Timeout:
            continue
        if result != eLeapRS_Success:
            time.sleep(0.05)
            continue
        if msg.type != eLeapEventType_Tracking or not msg.pointer:
            continue

        base = msg.pointer
        nHands = _ru(base + TRACKING_NHANDS_OFF)
        if nHands == 0 or nHands > 10:
            shared[4] = 0.0
            if status_val.value < 2:
                status_val.value = 1
            continue

        pHands = _rp(base + TRACKING_PHANDS_OFF)
        if not pHands:
            shared[4] = 0.0
            continue

        shared[0] = _rf(pHands + HAND_PALM_X_OFF)
        shared[1] = _rf(pHands + HAND_PALM_Y_OFF)
        shared[2] = _rf(pHands + HAND_PALM_Z_OFF)
        shared[3] = _rf(pHands + HAND_GRAB_OFF)
        shared[4] = 1.0

        for i, off in enumerate(FINGERTIP_OFFSETS):
            idx = 5 + i * 3
            shared[idx] = _rf(pHands + off)
            shared[idx + 1] = _rf(pHands + off + 4)
            shared[idx + 2] = _rf(pHands + off + 8)

        status_val.value = 2


class LeapNativeClient:
    def __init__(self):
        self._shared = multiprocessing.Array('d', [0.0] * SHARED_SIZE)
        self._status = multiprocessing.Value('i', 0)
        self._process = None

    def start(self):
        self._process = multiprocessing.Process(
            target=_leap_worker, args=(self._shared, self._status), daemon=True,
        )
        self._process.start()

    @property
    def connected(self):
        return self._status.value >= 1

    @property
    def has_hand(self):
        return self._shared[4] > 0.5

    @property
    def status(self):
        v = self._status.value
        if self._process and not self._process.is_alive():
            return "worker crashed"
        return {0: "starting...", -1: "DLL not found", -2: "create failed",
                -3: "open failed", 1: "connected (no hands)", 2: "TRACKING"}.get(v, f"?({v})")

    def get_palm(self):
        return self._shared[0], self._shared[1], self._shared[2]

    def get_grab(self):
        return self._shared[3]

    def get_fingertips(self):
        tips = []
        for i in range(5):
            idx = 5 + i * 3
            tips.append((self._shared[idx], self._shared[idx + 1], self._shared[idx + 2]))
        return tips

    def ensure_alive(self):
        if self._process and not self._process.is_alive():
            self.start()

    def stop(self):
        if self._process and self._process.is_alive():
            self._process.terminate()
            self._process.join(timeout=2)
