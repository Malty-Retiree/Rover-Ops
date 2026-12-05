"""Framed stdin/stdout relay to the guard's private socket. No serial/motor APIs."""
import argparse
import json
import os
import select
import socket
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-socket', action='store_true')
    args = parser.parse_args()
    path = '/tmp/rover_guard_test.manual.sock' if args.test_socket else '/home/ws/ugv_ws/.rover-manual.sock'
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(.6)
        client.connect(path)
        os.set_blocking(sys.stdin.fileno(), False)
        pending = b''
        deadline = time.monotonic()+1
        while time.monotonic() < deadline:
            readable, _, _ = select.select([sys.stdin], [], [], .1)
            if not readable:
                continue
            raw = os.read(sys.stdin.fileno(), 4097)
            if not raw:
                return
            pending += raw
            if len(pending) > 4096:
                raise ValueError('Oversize relay request')
            if b'\n' not in pending:
                continue
            line, rest = pending.split(b'\n', 1)
            if rest:
                raise ValueError('Only one outstanding request allowed')
            json.loads(line)
            client.sendall(line+b'\n')
            reply = b''
            while b'\n' not in reply:
                part = client.recv(4097-len(reply))
                if not part:
                    raise OSError('Guard connection closed')
                reply += part
                if len(reply) > 4096:
                    raise ValueError('Oversize guard response')
            if not reply.endswith(b'\n') or reply.count(b'\n') != 1:
                raise ValueError('Invalid guard response framing')
            sys.stdout.buffer.write(reply);sys.stdout.buffer.flush()
            pending = b''
            deadline = time.monotonic()+1


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        print('Manual connection unavailable: '+str(error), file=sys.stderr)
        raise SystemExit(1)
