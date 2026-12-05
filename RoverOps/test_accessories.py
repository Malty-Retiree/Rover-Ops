import json
import unittest
from unittest.mock import patch, Mock
from subprocess import CompletedProcess
import accessory_ops as a

class Accessories(unittest.TestCase):
    def test_invalid_inputs_cannot_reach_hardware(self):
        invalid=[('lights',{'chassis':float('nan'),'head':0}),('lights',{'chassis':256,'head':0}),
                 ('lights',{'chassis':True,'head':0}),('lights',{'chassis':1.5,'head':0}),
                 ('gimbal',{'pan':91,'tilt':0}),('gimbal',{'pan':0,'tilt':-31}),
                 ('gimbal',{'pan':0,'tilt':0,'T':13}),('gimbal_stop',{'T':13}),('drive',{})]
        for action,payload in invalid:
            with self.subTest(action=action,payload=payload):
                run=Mock();docker=Mock()
                with self.assertRaises(ValueError):a.perform(action,payload,run,docker,'')
                run.assert_not_called();docker.assert_not_called()
    def test_ros_gimbal_refuses_without_publishing(self):
        run=Mock(return_value=CompletedProcess([],1,'',''));docker=Mock()
        with self.assertRaisesRegex(RuntimeError,'locked'):
            a.perform('gimbal',{'pan':0,'tilt':0},run,docker,'')
        docker.assert_not_called()
    def test_conflicting_owners_refuse_factory_commands(self):
        run=Mock(side_effect=[CompletedProcess([],0,'123',''),CompletedProcess([],0,'456','')])
        with patch.object(a,'factory_command') as send:
            with self.assertRaisesRegex(RuntimeError,'Conflicting'):
                a.perform('lights',{'chassis':0,'head':0},run,Mock(),'')
            send.assert_not_called()
    def test_factory_only_sends_bounded_accessory_commands(self):
        import sys,types
        yaml=types.SimpleNamespace(safe_load=lambda text:{'base_config':{'module_type':2}})
        def run(*args,**kw):return CompletedProcess([],1,'','')
        with patch.object(a,'stock_running',return_value=True),patch.object(a.Path,'read_text',return_value='config'),patch.dict(sys.modules,{'yaml':yaml}),patch.object(a,'factory_command') as send:
            a.perform('gimbal',{'pan':10,'tilt':5},run,Mock(),'')
            self.assertEqual(send.call_args.args[0],{'T':133,'X':10,'Y':5,'SPD':100,'ACC':10})
            a.perform('gimbal_stop',{},run,Mock(),'')
            self.assertEqual(send.call_args.args[0],{'T':135})
    def test_unconfigured_gimbal_does_not_move(self):
        import sys,types
        yaml=types.SimpleNamespace(safe_load=lambda text:{'base_config':{'module_type':0}})
        with patch.object(a,'stock_running',return_value=True),patch.object(a.Path,'read_text',return_value='config'),patch.dict(sys.modules,{'yaml':yaml}),patch.object(a,'factory_command') as send:
            with self.assertRaisesRegex(RuntimeError,'not enabled'):
                a.perform('gimbal',{'pan':0,'tilt':0},Mock(return_value=CompletedProcess([],1,'','')),Mock(),'')
            send.assert_not_called()
    def test_ros_lights_use_existing_driver_without_motor_arm(self):
        docker=Mock(return_value={'message':'sent'})
        with patch.object(a,'stock_running',return_value=False):
            a.perform('lights',{'chassis':64,'head':0},Mock(),docker,'')
        code=docker.call_args.args[0]
        compile(code,'ros-lights','exec')
        self.assertIn("'/ugv/led_ctrl'",code)
        self.assertNotIn("'/sensor_guard/arm'",code)
        self.assertNotIn('serial.Serial',code)

if __name__=='__main__':unittest.main()
