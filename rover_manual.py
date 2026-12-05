"""Single-owner manual lease at the existing motor guard; authenticated local IPC.

No serial imports. Only the guard's ROS executor may call the supplied effects.
The SSH relay reaches this Unix socket; no TCP listener or ROS velocity publisher.
"""
import json
import math
import os
from pathlib import Path
import secrets
import selectors
import socket
import stat
import fcntl

LEASE_SECONDS = 0.40
# The motor lease remains 0.40 s. This only accommodates a delayed authenticated
# round trip on the persistent DebHype SSH relay without turning a stale frame
# into a valid motor command.
CHALLENGE_SECONDS = 0.75
INPUT_SECONDS = 0.15
FORWARD_LIMIT = 0.10
YAW_LIMIT = 0.25
SOCKET_PATH = '/home/ws/ugv_ws/.rover-manual.sock'


def axis(value):
    value = value / 32767
    return 0.0 if abs(value) <= .08 else math.copysign((abs(value) - .08) / .92, value)


class ManualLease:
    def __init__(self, on_stop, on_arm, health=lambda: {}):
        self.on_stop, self.on_arm, self.health = on_stop, on_arm, health
        self.holder = self.session = None
        self.armed = False
        self.expires = 0.0
        self.seq = 0
        self.challenges = {}
        self.sample = None
        self.neutral_since = None
        self.reason = 'No manual owner; explicit connection and arm required'
        self.reader = None
        self.epoch = None

    def halt(self, reason):
        self.armed = False
        self.reason = reason
        self.on_stop(reason)

    def revoke(self, reason):
        self.halt(reason)
        self.holder = self.session = None
        self.sample = None
        self.neutral_since = None

    def tick(self, now):
        if self.holder is not None and now >= self.expires:
            self.revoke('Manual connection timed out; reconnect and explicitly arm again')

    def lost(self, peer):
        self.challenges.pop(peer, None)
        if peer == self.holder:
            self.revoke('Manual connection closed; explicit arm required')

    def status(self, now):
        self.tick(now)
        return {'owner': 'DEBHYPE_MANUAL' if self.holder is not None else 'NONE',
                'manual_armed': self.armed, 'manual_reason': self.reason,
                'lease_remaining_seconds': max(0, self.expires-now) if self.holder is not None else 0,
                'lease_timeout_seconds': LEASE_SECONDS,
                'manual_forward_limit_mps': FORWARD_LIMIT,
                'manual_yaw_limit_rad_s': YAW_LIMIT,
                **self.health()}

    def output(self, now):
        self.tick(now)
        if not self.armed or not self.sample:
            return 0.0, 0.0
        axes, buttons, mode, state = self.sample
        if mode != 'Drive' or state != 'READY' or buttons[4]:
            return 0.0, 0.0
        return -axis(axes[1])*FORWARD_LIMIT, -axis(axes[3])*YAW_LIMIT

    def handle(self, peer, request, now):
        self.tick(now)
        result = {}
        try:
            if not isinstance(request, dict):
                raise ValueError('Object request required')
            op = request.get('op')
            if op not in ('hello', 'claim', 'frame', 'arm', 'stop', 'release'):
                raise ValueError('Unknown manual operation')
            if op == 'stop':
                self.halt('Operator manual Stop; explicit arm required')
                self.neutral_since = None
            elif op != 'hello':
                token, sent = self.challenges.get(peer, (None, -math.inf))
                if token is None or request.get('challenge') != token or not 0 <= now-sent <= CHALLENGE_SECONDS:
                    raise ValueError('Expired or invalid round-trip challenge')
                if op == 'claim':
                    if self.holder is not None:
                        raise ValueError('Manual control already owned; release or wait for expiry')
                    self.halt('Manual connected DISARMED; center, Ready and explicit arm required')
                    self.holder, self.session = peer, secrets.token_hex(24)
                    self.seq, self.expires = 0, now+LEASE_SECONDS
                    self.sample, self.neutral_since = None, None
                    self.reader, self.epoch = None, None
                    result['session'] = self.session
                else:
                    if peer != self.holder or request.get('session') != self.session:
                        raise ValueError('Not the current manual owner')
                    seq = request.get('seq')
                    if type(seq) is not int or seq <= self.seq:
                        raise ValueError('Duplicate or reordered request')
                    self.seq = seq
                    if op == 'release':
                        self.revoke('Manual owner released; explicit arm required')
                    elif op == 'frame':
                        self.receive_frame(request, now)
                    elif op == 'arm':
                        if request.get('operator_confirm') is not True or request.get('lead_clear') is not True or request.get('test_setup') not in ('wheels-up', 'floor-clear'):
                            raise ValueError('Explicit operator setup confirmation required')
                        if (self.sample is None or self.neutral_since is None or now-self.neutral_since < 1 or
                                self.sample[2:] != ('Drive', 'READY') or any(self.sample[1]) or
                                self.expires-now <= 0):
                            raise ValueError('Release buttons, center controls for one second and press/release Ready first')
                        ok, message = self.on_arm()
                        if not ok:
                            raise ValueError(message)
                        self.armed, self.reason = True, 'Operator armed manual control; hold trigger to drive'
            result.update(ok=True, **self.status(now))
        except (ValueError, TypeError, KeyError) as error:
            if peer == self.holder:
                self.revoke('Invalid manual request: '+str(error))
            result = {'ok': False, 'error': str(error), **self.status(now)}
        token = secrets.token_hex(16)
        self.challenges[peer] = (token, now)
        result['challenge'] = token
        return result

    def receive_frame(self, request, now):
        axes, buttons = request.get('axes'), request.get('buttons')
        age, mode, state = request.get('input_age_seconds'), request.get('mode'), request.get('state')
        reader, epoch = request.get('reader_session'), request.get('safety_epoch')
        if (type(axes) is not list or len(axes) != 6 or
                any(type(v) is not int or not -32767 <= v <= 32767 for v in axes) or
                type(buttons) is not list or len(buttons) != 6 or any(type(v) is not int or v not in (0,1) for v in buttons) or
                type(age) not in (int,float) or not math.isfinite(age) or not 0 <= age <= INPUT_SECONDS or
                mode not in ('Drive','Camera') or state not in ('LOCKED','READY','ACTIVE','STOPPED') or
                type(reader) is not str or len(reader) != 16 or any(c not in '0123456789abcdef' for c in reader) or
                type(epoch) is not int or not 0 <= epoch <= 2**53):
            raise ValueError('Invalid or stale controller frame')
        if self.reader is not None and (reader != self.reader or epoch < self.epoch):
            raise ValueError('Controller restarted or safety sequence went backwards')
        if self.armed and self.epoch is not None and epoch != self.epoch:
            self.halt('Controller Stop, enable release or mode transition; explicit arm required')
        self.reader, self.epoch = reader, epoch
        old_mode = self.sample[2] if self.sample else mode
        neutral = all(axis(axes[i]) == 0 for i in (0,1,3,4,5))
        if neutral and not any(buttons) and mode == 'Drive' and state == 'READY':
            if self.neutral_since is None:
                self.neutral_since = now
        else:
            self.neutral_since = None
        if buttons[4] or state == 'STOPPED':
            self.halt('Operator manual Stop; explicit arm required')
        elif self.armed and (mode != 'Drive' or old_mode != mode or state not in ('READY','ACTIVE')):
            self.halt('Input mode changed; explicit arm required')
        self.sample = (list(axes), list(buttons), mode, state)
        self.expires = now+LEASE_SECONDS


class LocalEndpoint:
    """Bounded nonblocking IPC, polled only by the guard executor."""
    def __init__(self, lease, path=SOCKET_PATH):
        self.lease, self.path = lease, Path(path)
        self.selector = selectors.DefaultSelector()
        self.lock = open(str(self.path)+'.lock', 'a')
        os.chmod(self.lock.name, 0o600)
        fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if self.path.is_symlink():
            raise RuntimeError('Refusing symlink at manual socket')
        if self.path.exists():
            info = self.path.stat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise RuntimeError('Unexpected file at manual socket')
            self.path.unlink()
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(self.path))
        os.chmod(self.path, 0o600)
        self.server.listen(4)
        self.server.setblocking(False)
        self.selector.register(self.server, selectors.EVENT_READ, None)
        self.peers = {}

    def drop(self, connection):
        peer = self.peers.pop(connection, None)
        if peer:
            self.lease.lost(peer['id'])
            self.selector.unregister(connection)
        connection.close()

    def poll(self, now):
        self.lease.tick(now)
        for key, mask in self.selector.select(0)[:8]:
            connection, peer = key.fileobj, key.data
            if peer is None:
                client, _ = self.server.accept()
                if len(self.peers) >= 4:
                    client.close();continue
                client.setblocking(False)
                peer = {'id': secrets.token_hex(16), 'in': b'', 'out': b'', 'seen': now}
                self.peers[client] = peer
                self.selector.register(client, selectors.EVENT_READ, peer)
                continue
            try:
                if mask & selectors.EVENT_WRITE:
                    sent = connection.send(peer['out'])
                    peer['out'] = peer['out'][sent:]
                    if not peer['out']:
                        self.selector.modify(connection, selectors.EVENT_READ, peer)
                elif mask & selectors.EVENT_READ:
                    raw = connection.recv(4097)
                    if not raw:
                        self.drop(connection);continue
                    peer['in'] += raw
                    if len(peer['in']) > 4096:
                        raise ValueError('Oversize request')
                    if b'\n' in peer['in']:
                        line, remaining = peer['in'].split(b'\n', 1)
                        if remaining:
                            raise ValueError('Only one outstanding request allowed')
                        request = json.loads(line)
                        response = self.lease.handle(peer['id'], request, now)
                        peer.update({'in': b'', 'out': json.dumps(response,allow_nan=False).encode()+b'\n', 'seen': now})
                        self.selector.modify(connection, selectors.EVENT_WRITE, peer)
            except (OSError, ValueError, TypeError):
                self.drop(connection)
        for connection, peer in list(self.peers.items()):
            if now-peer['seen'] > 1:
                self.drop(connection)

    def close(self):
        for connection in list(self.peers):
            self.drop(connection)
        self.selector.close()
        self.server.close()
        self.path.unlink(missing_ok=True)
        self.lock.close()
