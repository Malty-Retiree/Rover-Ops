"""Safety regressions for host mode changes. No robot connection is used."""
import importlib.util, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, mock_open
from subprocess import CompletedProcess
spec=importlib.util.spec_from_file_location('control',Path(__file__).with_name('rover_control.py'))
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

class Changes(unittest.TestCase):
    def test_explore_checks_actual_node_before_arming(self):
        with patch.object(c,'ACTION','explore'),patch.object(c,'docker',return_value={}) as d:
            c.main()
            code=d.call_args.args[0]
        self.assertIn("'explore_node' not in n.get_node_names()",code)
        self.assertLess(code.index("'explore_node'"),code.index("call('/sensor_guard/arm'"))
    def test_gimbal_stop_does_not_wait_for_operation_lock(self):
        with patch.object(c,'ACTION','gimbal_stop'),patch.object(c,'PAYLOAD',{}),patch.object(c,'accessory_perform',return_value={'message':'stopped'}) as send,patch.object(c.fcntl,'flock') as lock:
            c.main()
            send.assert_called_once()
            lock.assert_not_called()
    def test_capabilities_do_not_acquire_motor_operation_lock(self):
        for action in ['capability_status','ggwave_send']:
            with patch.object(c,'ACTION',action),patch.object(c,'PAYLOAD',{}),patch.object(c,'capability_perform',return_value={}) as helper,patch.object(c.fcntl,'flock') as lock,patch.object(c,'docker') as motor:
                c.main();helper.assert_called_once_with(action,{})
                lock.assert_not_called();motor.assert_not_called()
    def test_unknown_action_has_no_side_effects(self):
        with patch.object(c,'ACTION','anything'),patch.object(c,'run') as r:
            with self.assertRaisesRegex(RuntimeError,'Unknown'): c.main()
            r.assert_not_called()
    def test_existing_mapping_is_preserved(self):
        with patch.object(c,'ACTION','prepare'),patch.object(c,'run',return_value=CompletedProcess([],0,'204','')) as r,patch.object(c.os,'kill') as kill:
            self.assertIn('already running',c.main()['message']);kill.assert_not_called();self.assertEqual(r.call_count,1)
    def test_save_failure_prevents_container_stop(self):
        with patch.object(c,'ACTION','control'),patch.object(c,'snapshot',side_effect=RuntimeError('Backup failed')),patch.object(c,'run') as r,patch.object(c.subprocess,'Popen') as p:
            with self.assertRaisesRegex(RuntimeError,'Backup failed'): c.main()
            r.assert_not_called();p.assert_not_called()
    def test_mapper_shutdown_failure_prevents_control_mode(self):
        with patch.object(c,'ACTION','control'),patch.object(c,'snapshot',return_value={'database':'safe.db'}),patch.object(c,'docker',side_effect=RuntimeError('Mapper refused')),patch.object(c,'run') as r,patch.object(c.subprocess,'Popen') as p:
            with self.assertRaisesRegex(RuntimeError,'Mapper refused'): c.main()
            r.assert_not_called();p.assert_not_called()
    def test_clean_shutdown_precedes_factory_app(self):
        order=[]
        def run(args,**kw):
            order.append(args)
            return CompletedProcess(args,1 if 'pgrep' in args else 0,'','')
        with patch.object(c,'ACTION','control'),patch.object(c,'snapshot',side_effect=lambda:order.append('save') or {'database':'safe.db'}),patch.object(c,'docker',side_effect=lambda code:order.append('mapper-sigint')),patch.object(c,'run',side_effect=run),patch.object(c.subprocess,'Popen',side_effect=lambda *a,**kw:order.append('factory-start')),patch('builtins.open',mock_open()),patch.object(c.fcntl,'flock'):
            result=c.main()
        self.assertEqual(order[0:2],['save','mapper-sigint']);self.assertEqual(order[-1],'factory-start')
        self.assertIn('stop',order[-2]);self.assertEqual(result['database'],'safe.db')
    def test_missing_configuration_does_not_kill_stock(self):
        with tempfile.TemporaryDirectory() as d,patch.object(c,'ROOT',Path(d)),patch.object(c,'ACTION','prepare'),patch.object(c,'run',return_value=CompletedProcess([],1,'','')),patch.object(c.os,'kill') as kill:
            with self.assertRaisesRegex(RuntimeError,'Missing commissioned'):c.main()
            kill.assert_not_called()

if __name__=='__main__':unittest.main()
