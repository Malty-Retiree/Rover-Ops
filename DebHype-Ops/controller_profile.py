#!/usr/bin/env python3
"""Read-only Linux joystick profiler; never opens a rover or motor connection."""
import argparse
import array
import fcntl
import json
import os
import select
import struct
import time


def identity(device):
    name = array.array('B', [0] * 128)
    axes, buttons = array.array('B', [0]), array.array('B', [0])
    axis_map, button_map = array.array('B', [0] * 64), array.array('H', [0] * 512)
    for request, buffer in [(0x80806a13, name), (0x80016a11, axes), (0x80016a12, buttons),
                            (0x80406a32, axis_map), (0x84006a34, button_map)]:
        fcntl.ioctl(device, request, buffer, True)
    return {'name': bytes(name).split(b'\0')[0].decode(), 'axis_count': axes[0],
            'button_count': buttons[0], 'axis_codes': list(axis_map[:axes[0]]),
            'button_codes': list(button_map[:buttons[0]])}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--device', default='/dev/input/js0')
    parser.add_argument('--duration', type=float, default=12)
    args = parser.parse_args()
    if not 1 <= args.duration <= 90:
        raise ValueError('Duration must be 1–90 seconds')
    with open(args.device, 'rb', buffering=0) as device:
        result = {'identity': identity(device), 'axes': {}, 'buttons': {}}
        os.set_blocking(device.fileno(), False)
        pending, deadline = b'', time.monotonic() + args.duration
        while time.monotonic() < deadline:
            readable, _, _ = select.select([device], [], [], .2)
            if not readable:
                continue
            pending += device.read(4096)
            while len(pending) >= 8:
                packet, pending = pending[:8], pending[8:]
                _, value, kind, index = struct.unpack('<IhBB', packet)
                kind &= 127
                if kind == 2:
                    record = result['axes'].setdefault(str(index), {'min': value, 'max': value, 'events': 0})
                    record.update(min=min(record['min'], value), max=max(record['max'], value), events=record['events'] + 1)
                elif kind == 1:
                    record = result['buttons'].setdefault(str(index), {'presses': 0, 'releases': 0})
                    if value:
                        record['presses'] += 1
                    else:
                        record['releases'] += 1
        print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
