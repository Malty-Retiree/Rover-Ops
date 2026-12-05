import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('station_cli',Path(__file__).with_name('cli.py'));c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
class Response(io.BytesIO):
    def __init__(self,value):super().__init__(json.dumps(value).encode())
class TerminalClient(unittest.TestCase):
    def test_manual_arm_requires_operator_flags_before_any_request(self):
        for args in [['joystick','arm'],['joystick','arm','--confirm'],['joystick','arm','--confirm','--lead-clear']]:
            with patch.object(sys,'argv',['rover-ops',*args]),patch.object(c,'manual_action') as request,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):c.main()
                request.assert_not_called()
    def test_joystick_snapshot_uses_read_only_endpoint_without_robot_action(self):
        output=io.StringIO()
        snapshot={'preview_only':True,'motor_output_enabled':False,'state':'LOCKED'}
        with patch.object(sys,'argv',['rover-ops','joystick','--json']),patch.object(c,'joystick_state',return_value=snapshot),patch.object(c,'robot') as operation,contextlib.redirect_stdout(output):c.main()
        operation.assert_not_called()
        self.assertEqual(json.loads(output.getvalue()),snapshot)
    def test_untrusted_terminal_controls_are_not_emitted(self):
        d={'station':{'recent_messages':[{'text':'\x1b]52;clipboard\x07','updated_at':1,'direction':'RX','status':'received'}]},'rover':{}}
        text='\n'.join(c.message_lines(d));self.assertNotIn('\x1b',text);self.assertIn('unverified',text)
    def test_send_validates_utf8_byte_length_before_network(self):
        with patch.object(c,'state') as network:
            for value in ['', 'é'*61]:
                with self.assertRaises(ValueError):c.send(value)
            network.assert_not_called()
    def test_send_uses_one_same_origin_request_and_never_retries_uncertain_posts(self):
        with patch.object(c,'state',return_value={'csrf_token':'test-token'}),patch.object(c.urllib.request,'urlopen',side_effect=OSError('lost response')) as request:
            with self.assertRaisesRegex(RuntimeError,'unconfirmed'):c.send('hello')
            self.assertEqual(request.call_count,1)
            r=request.call_args.args[0];self.assertEqual(r.get_header('Origin'),c.BASE)
            self.assertEqual(json.loads(r.data)['text'],'hello')
    def test_wait_matches_message_id_and_reports_failure(self):
        d={'station':{'recent_messages':[{'id':'other','status':'sent','updated_at':1},{'id':'target','status':'failed','error':'speaker unavailable','updated_at':2}]},'rover':{}}
        with patch.object(c,'state',return_value=d):
            with self.assertRaisesRegex(RuntimeError,'speaker unavailable'):c.wait_sent('target','station',2)
    def test_motion_commands_require_explicit_confirmation_and_lead_clearance(self):
        for args in [['robot','explore'],['robot','explore','--confirm'],['robot','new-map','--lead-clear']]:
            with patch.object(sys,'argv',['rover-ops',*args]),patch.object(c,'robot') as operation,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):c.main()
                operation.assert_not_called()
    def test_status_does_not_expose_local_request_token(self):
        output=io.StringIO()
        with patch.object(sys,'argv',['rover-ops','status','--json']),patch.object(c,'state',return_value={'csrf_token':'hidden','station':{},'rover':{}}),contextlib.redirect_stdout(output):c.main()
        self.assertNotIn('hidden',output.getvalue());self.assertNotIn('csrf_token',json.loads(output.getvalue()))
if __name__=='__main__':unittest.main()
