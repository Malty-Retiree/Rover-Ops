import io
import json
import threading
import unittest
from unittest.mock import Mock,patch
from manual_link import ManualLink


class StationManualTests(unittest.TestCase):
    def setUp(self):
        self.link=ManualLink(threading.Event(),Mock())

    def test_default_is_standby_and_connect_cannot_enqueue_arm(self):
        self.assertFalse(self.link.wanted)
        self.assertEqual(self.link.snapshot()['link_state'],'STANDBY')
        self.link.action({'action':'connect'})
        self.assertTrue(self.link.wanted);self.assertTrue(self.link.actions.empty())

    def connected(self):
        self.link.action({'action':'connect'})
        self.link.publish({'guard_mode':'DISARMED','manual_armed':False},self.link.generation)

    def test_arm_requires_all_explicit_confirmations(self):
        self.connected()
        for request in ({'action':'arm'},{'action':'arm','confirm':True},{'action':'arm','confirm':True,'lead_clear':True}):
            with self.assertRaises(ValueError):self.link.action(request)
        self.assertTrue(self.link.actions.empty())
        self.link.action({'action':'arm','confirm':True,'lead_clear':True,'test_setup':'wheels-up'})
        self.assertEqual(self.link.actions.get_nowait()[1],'arm')

    def test_stale_and_disconnect_never_claim_known_disarmed_state(self):
        self.connected()
        self.link.updated-=1
        self.assertEqual(self.link.snapshot()['guard_mode'],'UNCONFIRMED')
        with self.assertRaises(ValueError):self.link.action({'action':'stop'})
        self.link.action({'action':'disconnect'})
        self.assertFalse(self.link.wanted)
        self.assertIsNone(self.link.snapshot()['manual_armed'])

    def test_old_connection_ack_cannot_override_disconnect(self):
        self.connected();generation=self.link.generation
        self.link.action({'action':'disconnect'})
        self.link.publish({'manual_armed':True,'guard_mode':'ARMED'},generation)
        self.assertFalse(self.link.snapshot()['connected'])

    def test_exchange_refuses_fake_transport_and_hides_session_from_status(self):
        self.link.action({'action':'connect'})
        process=Mock();process.stdin=io.BytesIO()
        process.stdout=io.BytesIO(json.dumps({'ok':True,'test_transport':True}).encode()+b'\n')
        with patch('manual_link.select.select',side_effect=lambda *args:([process.stdout],[],[])):
            with self.assertRaisesRegex(ValueError,'fake'):self.link.exchange(process,{'op':'hello'},self.link.generation)
        self.link.publish({'session':'secret','challenge':'secret','guard_mode':'DISARMED'},self.link.generation)
        self.assertNotIn('secret',json.dumps(self.link.snapshot()))
