"""Speed limits at the guard boundary and installation failures; no robot motion."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import speed_ops as s
import new_map_ops as m
import rover_control as control
from rover_sensor_guard import Gate, LIMITS
from rover_speed import validate_speed, load_profile

BASE = Path(__file__).resolve().parent.parent
SOURCES = {name:(BASE/name).read_text() for name in ['rover_speed.py','rover_sensor_guard.py','rover_mapping.launch.py','rover_manual.py','rover_manual_relay.py','rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py']}

class SpeedTests(unittest.TestCase):
    def test_invalid_new_map_speed_cannot_stop_or_save(self):
        with patch.object(control,'ACTION','new_map'),patch.object(control,'PAYLOAD',{'forward_mps':2.0}),patch.object(control,'start_new_map') as start:
            with self.assertRaises(ValueError):control.operation()
            start.assert_not_called()

    def test_invalid_values_fail_before_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for value in [None, True, '0.5', float('nan'), float('inf'), -.1, 0, 1.31]:
                with self.subTest(value=value),self.assertRaises(ValueError):
                    s.configure_speed(root,value,sources=SOURCES)
            self.assertEqual(list(root.iterdir()),[])

    def test_install_and_restart_preserve_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);launch=root/'session.launch.py';database=root/'fresh.db'
            s.configure_speed(root,.5,launch,database,sources=SOURCES)
            self.assertEqual(load_profile(root),.5)
            self.assertIn(repr(database.name),launch.read_text())
            self.assertIn('max_vel_x=forward_speed',launch.read_text())
            self.assertIn('max_velocity=[forward_speed',launch.read_text())
            s.configure_speed(root,.35,launch,database,sources=SOURCES)
            self.assertEqual(load_profile(root),.35)
            self.assertTrue(all((root/name).read_text()==source for name,source in SOURCES.items()))
            (root/'rover-ops-speed.json').write_text('{"forward_mps":2.0}')
            with self.assertRaises(ValueError):load_profile(root)

    def test_custom_configuration_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'rover_mapping.launch.py';path.write_text('# custom')
            with self.assertRaisesRegex(RuntimeError,'configuration has changed'):
                s.configure_speed(root,.5,sources=SOURCES)
            self.assertEqual(path.read_text(),'# custom')
            self.assertEqual(list(root.iterdir()),[path])

    def test_guard_ceiling_changes_without_arming_or_changing_other_axes(self):
        for speed in [.1,.25,.5,1.3]:
            g=Gate(stable_seconds=0,forward_limit=speed)
            self.assertEqual(g.command(2,2,0),(0,0))
            for name in LIMITS:g.observe(name,0,0)
            self.assertTrue(g.arm(0)[0])
            self.assertEqual(g.command(2,2,0),(speed,.35))
            self.assertEqual(g.command(-2,-2,0),(-.1,-.35))
            self.assertEqual(g.command(2,2,0,True),(0,0))
            self.assertEqual(g.mode,'FAULT')

    def test_mismatch_or_invalid_live_limit_prevents_success(self):
        for limits in [[.5,.5,.5,.5],[.25,.5,.5,.5],[None,.5,.5,.5],[float('nan'),.5,.5,.5],[],[True,.5,.5,.5]]:
            docker=Mock(return_value={'speed_limits':limits})
            if limits==[.5,.5,.5,.5]:self.assertTrue(s.verify_speed(docker,'',.5)['speed_verified'])
            else:
                with self.assertRaises(RuntimeError):s.verify_speed(docker,'',.5)
            code=docker.call_args.args[0];compile(code,'live-speed-check','exec')
            self.assertNotIn('/sensor_guard/arm',code)
            self.assertIn("state.get('mode')!='DISARMED'",code)

    def test_configuration_failure_after_shutdown_does_not_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ['rover_bringup.launch.py','rover_sensor_guard.py','rover_manual.py','rover_manual_relay.py','rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py','rover_oak.yaml','rover_fastdds.xml']:
                (root/name).write_text('# config')
            (root/'rover_mapping.launch.py').write_text("database = workspace / f'rtabmap-autonomous_{stamp}.db'")
            run=Mock(return_value=type('Result',(),{'returncode':0,'stdout':'false'})())
            start=Mock();configure=Mock(side_effect=RuntimeError('Bad profile'))
            with patch.object(m,'mapper_running',return_value=False):
                with self.assertRaisesRegex(RuntimeError,'Bad profile'):
                    m.start_new_map(root,'container',run,Mock(),'',Mock(),start,configure=configure)
            start.assert_not_called()
            configure.assert_called_once()

if __name__=='__main__':unittest.main()
