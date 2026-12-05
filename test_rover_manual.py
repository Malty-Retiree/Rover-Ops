import math
import tempfile
import time
import threading
import socket
import json
import unittest
from pathlib import Path
from rover_manual import ManualLease, LocalEndpoint, LEASE_SECONDS


class ManualOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.stops=[];self.arms=[];self.t=10.;self.seq=0
        self.lease=ManualLease(self.stops.append,lambda: self.arms.append(True) or (True,'ok'))
        self.token=None;self.session=None
        self.axes=[0]*6;self.buttons=[0]*6
        self.request('hello')
        self.request('claim')

    def request(self, op, **kw):
        self.t+=.05
        req={'op':op,'challenge':self.token,'reader_session':'0123456789abcdef','safety_epoch':0}
        if op not in ('hello','claim','stop'):
            self.seq+=1;req.update(session=self.session,seq=self.seq)
        r=self.lease.handle('one',{**req,**kw},self.t)
        self.token=r['challenge']
        self.session=r.get('session',self.session)
        return r

    def frame(self, **kw):
        return self.request('frame',axes=self.axes.copy(),buttons=self.buttons.copy(),input_age_seconds=.01,mode='Drive',state='READY',**kw)

    def arm(self):
        for _ in range(23):self.frame()
        r=self.request('arm',operator_confirm=True,lead_clear=True,test_setup='wheels-up')
        self.assertTrue(r['ok'],r);self.assertTrue(self.lease.armed)

    def test_claim_disarms_and_alone_never_allows_motion(self):
        self.assertTrue(self.stops)
        self.assertEqual(self.lease.output(self.t),(0,0))
        self.buttons[0]=1;self.axes[1]=-32767
        self.frame()
        self.assertEqual(self.lease.output(self.t),(0,0))

    def test_arm_needs_explicit_confirmation_ready_and_stable_neutral(self):
        r=self.request('arm',operator_confirm=True,lead_clear=True,test_setup='wheels-up')
        self.assertFalse(r['ok']);self.assertFalse(self.arms)
        self.assertIsNone(self.lease.holder)

    def test_manual_output_sign_caps_and_ignored_throttle(self):
        self.arm()
        self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=0,mode='Drive',state='READY')
        self.axes[1]=-32767;self.axes[3]=32767;self.axes[2]=-22072
        self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=0,mode='Drive',state='READY')
        self.assertEqual(self.lease.output(self.t),(.1,-.25))

    def test_expiry_revokes_ownership_and_old_session_cannot_resume(self):
        self.arm();self.t+=LEASE_SECONDS+.01
        self.assertEqual(self.lease.output(self.t),(0,0));self.assertIsNone(self.lease.holder)
        self.assertFalse(self.frame()['ok']);self.assertFalse(self.lease.armed)

    def test_deadman_release_zeros_but_preserves_arm(self):
        self.arm();self.buttons[0]=1;self.frame()
        self.buttons[0]=0;self.frame()
        self.assertTrue(self.lease.armed)
        self.assertEqual(self.lease.output(self.t),(0,0))
        self.buttons[0]=1;self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=0,mode='Drive',state='ACTIVE')
        self.assertTrue(self.lease.armed)

    def test_late_challenge_replay_and_out_of_order_fail_closed(self):
        for kind in ('late','replay','seq'):
            self.setUp();self.arm()
            if kind=='late':self.t+=.76;r=self.frame()
            elif kind=='replay':
                old=self.token;self.frame()
                r=self.request('frame',challenge=old)
            else:r=self.request('frame',seq=0)
            self.assertFalse(r['ok']);self.assertIsNone(self.lease.holder)

    def test_second_client_cannot_steal_owner_but_can_stop(self):
        self.arm()
        h=self.lease.handle('two',{'op':'hello'},self.t)
        r=self.lease.handle('two',{'op':'claim','challenge':h['challenge']},self.t+.01)
        self.assertFalse(r['ok']);self.assertEqual(self.lease.holder,'one')
        self.lease.handle('two',{'op':'stop'},self.t+.02)
        self.assertFalse(self.lease.armed);self.assertEqual(self.lease.output(self.t+.02),(0,0))

    def test_disconnect_restart_and_release_are_disarmed(self):
        self.arm();self.lease.lost('one')
        self.assertIsNone(self.lease.holder);self.assertFalse(self.lease.armed)
        fresh=ManualLease(self.stops.append,lambda:(True,'ok'))
        self.assertFalse(fresh.armed);self.assertIsNone(fresh.holder)

    def test_stale_bad_input_and_camera_cannot_move(self):
        for bad in (.16,math.nan,-1):
            self.setUp();self.arm()
            r=self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=bad,mode='Drive',state='ACTIVE')
            self.assertFalse(r['ok']);self.assertIsNone(self.lease.holder)
        self.setUp();self.arm()
        self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=0,mode='Camera',state='READY')
        self.assertFalse(self.lease.armed)

    def test_health_refusal_never_sets_armed(self):
        self.lease.on_arm=lambda:(False,'Camera stale or charging hold')
        for _ in range(23):self.frame()
        r=self.request('arm',operator_confirm=True,lead_clear=True,test_setup='wheels-up')
        self.assertFalse(r['ok']);self.assertFalse(self.lease.armed)

    def test_stop_epoch_and_reader_restart_are_not_missed(self):
        self.arm()
        self.frame()
        self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=0,mode='Drive',state='READY',safety_epoch=1)
        self.assertFalse(self.lease.armed)
        r=self.request('frame',axes=self.axes,buttons=self.buttons,input_age_seconds=0,mode='Drive',state='READY',reader_session='ffffffffffffffff',safety_epoch=0)
        self.assertFalse(r['ok']);self.assertIsNone(self.lease.holder)


class SocketTests(unittest.TestCase):
    def test_real_socket_framing_ownership_eof_and_oversize(self):
        with tempfile.TemporaryDirectory() as directory:
            stops=[];lease=ManualLease(stops.append,lambda:(True,'ok'))
            endpoint=LocalEndpoint(lease,Path(directory)/'manual.sock')
            done=threading.Event()
            def poll():
                while not done.wait(.001):endpoint.poll(time.monotonic())
            thread=threading.Thread(target=poll);thread.start()
            try:
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(1);client.connect(str(endpoint.path));stream=client.makefile('rwb',buffering=0)
                    stream.write(b'{"op":"hello"}\n');reply=json.loads(stream.readline())
                    stream.write(json.dumps({'op':'claim','challenge':reply['challenge']}).encode()+b'\n')
                    reply=json.loads(stream.readline());self.assertTrue(reply['ok']);self.assertFalse(reply['manual_armed'])
                    stream.write(b'x'*4097);self.assertEqual(stream.readline(),b'');stream.close()
                end=time.monotonic()+1
                while lease.holder is not None and time.monotonic()<end:time.sleep(.005)
                self.assertIsNone(lease.holder)
            finally:
                done.set();thread.join();endpoint.close()


if __name__=='__main__':unittest.main()
