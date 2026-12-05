"""Headless controller safety gate. It supplies validated input to the manual link."""
import array
import fcntl
import os
from pathlib import Path
import select
import secrets
import struct
import threading
import time

DEADZONE = 0.08
DUALSENSE_TRIGGER_THRESHOLD = 16384

SAITEK = {'name': b'Saitek ST290 Pro', 'axes': 6, 'buttons': 6,
          'axis_map': [0, 1, 2, 5, 16, 17], 'button_map': [288, 289, 290, 291, 292, 293]}
DUALSENSE = {'name': b'Wireless Controller', 'axes': 8, 'buttons': 13,
             'axis_map': [0, 1, 2, 3, 4, 5, 16, 17],
             'button_map': [304, 305, 307, 308, 310, 311, 312, 313, 314, 315, 316, 317, 318]}


def scaled(value):
    value = max(-1.0, min(1.0, value / 32767))
    if abs(value) <= DEADZONE:
        return 0.0
    return (1 if value > 0 else -1) * (abs(value) - DEADZONE) / (1 - DEADZONE)


class Rehearsal:
    """Input state machine; outputs describe simulated requests only."""
    def __init__(self, profile=SAITEK):
        self.device = profile['name'].decode()
        self.ready_button = 'Options' if profile is DUALSENSE else 'center-thumb'
        self.stop_button = 'Cross/X' if profile is DUALSENSE else 'top-left'
        self.mode = 'Drive'
        self.state = 'LOCKED'
        self.reason = 'Center controls, then press ' + self.ready_button + ' Ready'
        self.previous = [0] * 6
        self.neutral_since = None
        self.reader_session = secrets.token_hex(8)
        self.safety_epoch = 0

    def step(self, axes, buttons, now):
        if (len(axes) != 6 or len(buttons) != 6 or
                any(type(v) is not int or not -32767 <= v <= 32767 for v in axes) or
                any(type(v) is not int or v not in (0, 1) for v in buttons)):
            raise ValueError('Incomplete or invalid joystick sample')
        rising = [bool(v and not p) for v, p in zip(buttons, self.previous)]
        if rising[4] or rising[5]:
            self.safety_epoch += 1
        self.previous = list(buttons)
        neutral = all(scaled(axes[i]) == 0 for i in (0, 1, 3, 4, 5))
        if neutral:
            if self.neutral_since is None:
                self.neutral_since = now
        else:
            self.neutral_since = None
        settled = self.neutral_since is not None and now - self.neutral_since >= 1
        if buttons[4]:
            self.state, self.reason = 'STOPPED', self.stop_button + ' Stop pressed; release, center, then Ready'
        elif rising[5]:
            self.state = 'LOCKED'
            if settled and not any(buttons[i] for i in (0, 1, 2, 3, 4)):
                self.mode = 'Camera' if self.mode == 'Drive' else 'Drive'
                self.reason = 'Mode changed; center sticks, then press Ready'
            else:
                self.reason = 'Mode change refused: center controls for one second'
        elif rising[1]:
            if settled and not any(buttons[i] for i in (0, 2, 3, 4, 5)):
                self.state, self.reason = 'READY', 'Controller ready; arm from the dashboard to enable drive'
            else:
                self.state, self.reason = 'LOCKED', 'Ready refused: release trigger and center controls for one second'
        elif self.state == 'READY':
            if not neutral:
                self.reason = 'Controller ready; center sticks before dashboard arm'
            else:
                self.reason = 'Controller ready; dashboard arm enables continuous stick drive'
        forward = yaw = pan = tilt = 0.0
        if self.state == 'READY':
            if self.mode == 'Drive':
                forward, yaw = -scaled(axes[1]) * 0.10, -scaled(axes[3]) * 0.25
            else:
                pan, tilt = scaled(axes[0]), -scaled(axes[1])
        return {
            'preview_only': True, 'motor_output_enabled': False,
            'connected': True, 'device': self.device, 'state': self.state,
            'mode': self.mode, 'reason': self.reason, 'neutral': neutral,
            'neutral_settled': settled, 'axes': list(axes), 'buttons': list(buttons),
            'forward_preview_mps': round(forward, 4), 'yaw_preview_rad_s': round(yaw, 4),
            'camera_right_preview': round(pan, 4), 'camera_up_preview': round(tilt, 4),
            'throttle_assigned': False,
            'reader_session': self.reader_session, 'safety_epoch': self.safety_epoch,
        }


def identity(device):
    name = array.array('B', [0] * 128)
    axes, buttons = array.array('B', [0]), array.array('B', [0])
    axis_map, button_map = array.array('B', [0] * 64), array.array('H', [0] * 512)
    for request, buffer in [(0x80806a13, name), (0x80016a11, axes),
                            (0x80016a12, buttons), (0x80406a32, axis_map),
                            (0x84006a34, button_map)]:
        fcntl.ioctl(device, request, buffer, True)
    observed = {'name': bytes(name).split(b'\0')[0], 'axes': axes[0], 'buttons': buttons[0],
                'axis_map': list(axis_map[:axes[0]]), 'button_map': list(button_map[:buttons[0]])}
    for profile in (SAITEK, DUALSENSE):
        if observed == profile:
            return profile
    raise ValueError('Controller identity is not an approved Saitek or DualSense profile')


def device_paths():
    paths = []
    saitek = Path('/dev/input/by-id/usb-06a3_Saitek_ST290_Pro-joystick')
    if saitek.exists():
        paths.append(saitek)
    paths.extend(sorted(Path('/dev/input').glob('js[0-9]*')))
    return list(dict.fromkeys(paths))


def normalized(profile, axes, buttons):
    if profile is SAITEK:
        return list(axes), list(buttons)
    # DualSense: left stick Y drives, right stick X turns; Options selects
    # controller readiness and Cross/X is the latched Stop input. R2 is unused.
    return [axes[0], axes[1], axes[2], axes[3], axes[6], axes[7]], [
        0, buttons[9], 0, 0, buttons[0], buttons[10]]


class JoystickService:
    def __init__(self, stop):
        self.stop = stop
        self.lock = threading.Lock()
        self.value = self.unavailable('Waiting for identified controller')
        self.checked = 0

    @staticmethod
    def unavailable(reason):
        return {'preview_only': True, 'motor_output_enabled': False, 'connected': False,
                'state': 'UNAVAILABLE', 'reason': reason, 'forward_preview_mps': 0,
                'yaw_preview_rad_s': 0, 'camera_right_preview': 0, 'camera_up_preview': 0,
                'throttle_assigned': False}

    def publish(self, value):
        with self.lock:
            self.value, self.checked = value, time.monotonic()

    def snapshot(self):
        with self.lock:
            age = time.monotonic() - self.checked
            if age > 0.5:
                return {**self.unavailable('Input reader unavailable or stale'), 'input_age_seconds': age}
            return {**self.value, 'input_age_seconds': age}

    def run(self):
        while not self.stop.is_set():
            try:
                device = None
                profile = None
                last_error = 'Waiting for approved Saitek or DualSense controller'
                for path in device_paths():
                    try:
                        candidate = open(path, 'rb', buffering=0)
                        profile = identity(candidate)
                        device = candidate
                        break
                    except (OSError, ValueError) as error:
                        last_error = str(error)
                        try: candidate.close()
                        except (OSError, UnboundLocalError): pass
                if device is None:
                    raise OSError(last_error)
                with device:
                    opened = os.fstat(device.fileno())
                    device_path = Path(device.name)
                    os.set_blocking(device.fileno(), False)
                    axes, buttons = [None] * profile['axes'], [None] * profile['buttons']
                    engine, pending = Rehearsal(profile), b''
                    last_cycle = time.monotonic()
                    # A fresh engine on every reconnect prevents automatic readiness.
                    while not self.stop.is_set():
                        now = time.monotonic()
                        if now - last_cycle > 0.5:
                            engine = Rehearsal(profile)
                            engine.reason = 'Input reader stalled; center, then press ' + engine.ready_button + ' Ready again'
                        last_cycle = now
                        if os.stat(device_path).st_rdev != opened.st_rdev:
                            raise OSError('Controller device changed')
                        readers, _, _ = select.select([device], [], [], 0.05)
                        if readers:
                            raw = device.read(4096)
                            if not raw:
                                raise OSError('Controller disconnected')
                            pending += raw
                            while len(pending) >= 8:
                                event, pending = pending[:8], pending[8:]
                                _, value, kind, index = struct.unpack('<IhBB', event)
                                kind &= 127
                                if index >= len(axes if kind == 2 else buttons) or kind not in (1, 2):
                                    raise ValueError('Unexpected joystick event')
                                (axes if kind == 2 else buttons)[index] = value
                                # Process every edge, including press/release in one read.
                                if None not in axes and None not in buttons:
                                    self.publish(engine.step(*normalized(profile, axes, buttons), time.monotonic()))
                        if None not in axes and None not in buttons:
                            self.publish(engine.step(*normalized(profile, axes, buttons), time.monotonic()))
                        else:
                            self.publish(self.unavailable('Waiting for complete controller initialization'))
            except (OSError, ValueError) as error:
                self.publish(self.unavailable(str(error)))
                self.stop.wait(1)
        self.publish(self.unavailable('Input reader stopped'))
