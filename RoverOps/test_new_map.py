"""Save-first map rotation tests; no robot connections or motion."""
import json
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock, patch
import new_map_ops as m


class NewMap(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for name in ['rover_bringup.launch.py','rover_sensor_guard.py','rover_manual.py','rover_manual_relay.py','rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py','rover_oak.yaml','rover_fastdds.xml']:
            (self.root/name).write_text('# commissioned')
        self.launch=self.root/'rover_mapping.launch.py'
        self.launch.write_text("def generate_launch_description():\n    database = workspace / f'rtabmap-autonomous_{stamp}.db'\n    # preserve camera and guarded driver settings\n")
        self.source=self.root/'rtabmap-autonomous_previous.db'
        with closing(sqlite3.connect(self.source)) as db, db:
            db.execute('create table observations(value text)')
            db.execute("insert into observations values('previous map data')")

    def verified_stub(self,database,*args):
        return {'new_database':str(database),'new_map_ready':True,'guard':'DISARMED'}

    def run_stub(self,args,**kw):
        return CompletedProcess(args,0,'true','')

    def test_offline_copy_preserves_data_and_is_unique(self):
        first=m.save_stopped_database(self.root)
        second=m.save_stopped_database(self.root)
        self.assertNotEqual(first['database'],second['database'])
        for result in (first,second):
            with closing(sqlite3.connect(result['database'])) as db:
                self.assertEqual(db.execute('select value from observations').fetchall(),[('previous map data',)])
                self.assertEqual(db.execute('pragma quick_check').fetchone()[0],'ok')
        self.assertTrue(self.source.exists())
        self.assertEqual(json.loads((self.root/'rover-ops-last-save.json').read_text())['database'],second['database'])

    def test_unique_launcher_preserves_commissioned_source(self):
        original=self.launch.read_text()
        database,launch=m.create_session(self.root)
        second,other=m.create_session(self.root)
        self.assertNotEqual(database,second)
        self.assertNotEqual(launch,other)
        self.assertEqual(self.launch.read_text(),original)
        self.assertIn(repr(database.name),launch.read_text())
        self.assertIn('preserve camera and guarded driver settings',launch.read_text())
        self.assertFalse(database.exists())

    def test_charging_hold_prevents_launch(self):
        (self.root/'rover_charging.lock').write_text('charging')
        start=Mock()
        with patch.object(m,'mapper_running',return_value=False):
            with self.assertRaisesRegex(RuntimeError,'Charging hold'):
                m.start_new_map(self.root,'container',Mock(),Mock(),'',Mock(),start)
        start.assert_not_called()
        self.assertFalse((self.root/'rover-ops-last-save.json').exists())

    def test_save_failure_keeps_old_stack_and_prevents_launch(self):
        snapshot=Mock(side_effect=RuntimeError('Disk full'));start=Mock();run=Mock();close=Mock()
        with patch.object(m,'mapper_running',return_value=True),patch.object(m,'close_mapper',close):
            with self.assertRaisesRegex(RuntimeError,'Disk full'):
                m.start_new_map(self.root,'container',run,Mock(),'',snapshot,start)
        close.assert_not_called();start.assert_not_called();run.assert_not_called()
        self.assertTrue(self.source.exists())

    def test_corrupt_offline_database_does_not_launch(self):
        self.source.write_bytes(b'invalid sqlite')
        start=Mock();run=Mock()
        with patch.object(m,'mapper_running',return_value=False):
            with self.assertRaises(RuntimeError):
                m.start_new_map(self.root,'container',run,Mock(),'',Mock(),start)
        start.assert_not_called();run.assert_not_called()

    def test_unverified_snapshot_does_not_stop_container(self):
        start=Mock();run=Mock()
        with patch.object(m,'mapper_running',return_value=True),patch.object(m,'close_mapper') as close:
            with self.assertRaisesRegex(RuntimeError,'not verified'):
                m.start_new_map(self.root,'container',run,Mock(),'',Mock(return_value={'integrity':'bad'}),start)
        close.assert_not_called();start.assert_not_called();run.assert_not_called()

    def test_shutdown_failure_keeps_verified_save_and_does_not_launch(self):
        saved=m.save_stopped_database(self.root);start=Mock();run=Mock()
        with patch.object(m,'mapper_running',return_value=True),patch.object(m,'close_mapper',side_effect=RuntimeError('Mapper still running')):
            with self.assertRaisesRegex(RuntimeError,saved['database']):
                m.start_new_map(self.root,'container',run,Mock(),'',Mock(return_value=saved),start)
        run.assert_not_called();start.assert_not_called()
        self.assertTrue(Path(saved['database']).exists())

    def test_active_rotation_order_and_disarmed_confirmation(self):
        saved=m.save_stopped_database(self.root);order=[]
        def run(args,**kw):
            order.append('container-stop' if 'stop' in args else 'inspect')
            return self.run_stub(args,**kw)
        def verify(database,*args):
            order.append('verify')
            self.assertNotEqual(str(database),str(self.source))
            return {'new_database':str(database),'new_map_ready':True,'guard':'DISARMED'}
        with patch.object(m,'mapper_running',return_value=True),patch.object(m,'close_mapper',side_effect=lambda *args:order.append('close')),patch.object(m,'verify_session',side_effect=verify):
            result=m.start_new_map(self.root,'container',run,Mock(side_effect=lambda code:order.append('disarm')),'',lambda:order.append('save') or saved,lambda launch:order.append('start'))
        self.assertEqual(order,['disarm','save','close','inspect','container-stop','start','verify'])
        self.assertEqual(result['database'],saved['database'])
        self.assertTrue(result['new_map_ready'])
        self.assertIn('explicitly arm manual drive',result['message'])
        self.assertNotIn('Explore',result['message'])
        self.assertEqual(result['guard'],'DISARMED')

    def test_stopped_rotation_saves_before_launch(self):
        order=[]
        def start(launch):
            order.append('start')
            self.assertTrue((self.root/'rover-ops-last-save.json').is_file())
        with patch.object(m,'mapper_running',return_value=False),patch.object(m,'verify_session',side_effect=self.verified_stub),patch.object(m,'close_mapper') as close:
            result=m.start_new_map(self.root,'container',lambda *a,**k:CompletedProcess([],0,'false',''),Mock(),'',Mock(),start)
        close.assert_not_called();self.assertEqual(order,['start'])
        self.assertEqual(result['integrity'],'ok')

    def test_factory_is_stopped_before_offline_backup(self):
        order=[]
        original=m.save_stopped_database
        def backup(root):
            self.assertEqual(order,['factory-stop'])
            order.append('save')
            return original(root)
        with patch.object(m,'mapper_running',return_value=False),patch.object(m,'save_stopped_database',side_effect=backup),patch.object(m,'verify_session',side_effect=self.verified_stub):
            m.start_new_map(self.root,'container',lambda *a,**k:CompletedProcess([],0,'false',''),Mock(),'',Mock(),lambda *a:order.append('start'),lambda:order.append('factory-stop'))
        self.assertEqual(order,['factory-stop','save','start'])

    def test_factory_stop_failure_prevents_backup_and_launch(self):
        start=Mock()
        with patch.object(m,'mapper_running',return_value=False),patch.object(m,'save_stopped_database') as backup:
            with self.assertRaisesRegex(RuntimeError,'Stop unavailable'):
                m.start_new_map(self.root,'container',Mock(),Mock(),'',Mock(),start,Mock(side_effect=RuntimeError('Stop unavailable')))
        backup.assert_not_called();start.assert_not_called()

    def test_launch_failure_reports_recovery_copy(self):
        with patch.object(m,'mapper_running',return_value=False):
            with self.assertRaisesRegex(RuntimeError,'Previous verified map:'):
                m.start_new_map(self.root,'container',lambda *a,**k:CompletedProcess([],0,'false',''),Mock(),'',Mock(),Mock(side_effect=RuntimeError('Launch failed')))
        self.assertTrue(self.source.exists())
        self.assertEqual(json.loads((self.root/'rover-ops-last-save.json').read_text())['integrity'],'ok')

    def test_missing_start_confirmation_is_not_success(self):
        with patch.object(m,'mapper_running',return_value=False),patch.object(m,'verify_session',return_value={}):
            with self.assertRaisesRegex(RuntimeError,'DISARMED state'):
                m.start_new_map(self.root,'container',lambda *a,**k:CompletedProcess([],0,'false',''),Mock(),'',Mock(),Mock())
        self.assertTrue((self.root/'rover-ops-last-save.json').is_file())

    def test_unknown_container_state_does_not_count_as_stopped(self):
        with self.assertRaisesRegex(RuntimeError,'Cannot establish'):
            m.mapper_running(lambda *a,**k:CompletedProcess([],1,'','denied'),'container')

    def test_changed_launcher_refuses_without_destroying_map(self):
        self.launch.write_text('database = custom_configuration()')
        start=Mock();run=Mock()
        with patch.object(m,'mapper_running',return_value=False):
            with self.assertRaisesRegex(RuntimeError,'launcher has changed'):
                m.start_new_map(self.root,'container',run,Mock(),'',Mock(),start)
        run.assert_not_called();start.assert_not_called();self.assertTrue(self.source.exists())

    def test_verification_never_arms_or_requests_exploration(self):
        docker=Mock(return_value={})
        m.verify_session(self.source,docker,'')
        code=docker.call_args.args[0]
        compile(code,'new-map-verification','exec')
        self.assertIn("state.get('mode')=='DISARMED'",code)
        self.assertIn('actual !=',code)
        self.assertNotIn("/sensor_guard/arm",code)
        self.assertNotIn('/explore/resume',code)

    def test_active_test_map_skips_both_backups_and_stays_disarmed(self):
        order=[];snapshot=Mock()
        original=self.source.read_bytes()
        def docker(code):
            self.assertIn('/sensor_guard/disarm',code)
            order.append('disarm')
        with patch.object(m,'mapper_running',return_value=True),patch.object(m,'save_stopped_database') as backup,patch.object(m,'close_mapper',side_effect=lambda *a:order.append('close')),patch.object(m,'verify_session',side_effect=self.verified_stub):
            result=m.start_new_map(self.root,'container',self.run_stub,docker,'',snapshot,lambda launch:order.append('start'),test_mode=True)
        snapshot.assert_not_called();backup.assert_not_called()
        self.assertEqual(order,['disarm','close','start'])
        self.assertTrue(result['test_mapping'])
        self.assertTrue(Path(result['new_database']).name.startswith('rtabmap-test_'))
        self.assertNotIn('database',result)
        self.assertEqual(result['guard'],'DISARMED')
        self.assertEqual(self.source.read_bytes(),original)
        self.assertFalse((self.root/'rover-ops-last-save.json').exists())

    def test_test_mode_close_failure_never_launches(self):
        start=Mock();snapshot=Mock();run=Mock()
        with patch.object(m,'mapper_running',return_value=True),patch.object(m,'close_mapper',side_effect=RuntimeError('Mapper still running')):
            with self.assertRaisesRegex(RuntimeError,'Mapper still running'):
                m.start_new_map(self.root,'container',run,Mock(),'',snapshot,start,test_mode=True)
        snapshot.assert_not_called();start.assert_not_called();run.assert_not_called()

    def test_offline_test_mode_skips_even_corrupt_old_map(self):
        self.source.write_bytes(b'disposable corrupt database')
        with patch.object(m,'mapper_running',return_value=False),patch.object(m,'verify_session',side_effect=self.verified_stub),patch.object(m,'save_stopped_database') as backup:
            result=m.start_new_map(self.root,'container',self.run_stub,Mock(),'',Mock(),Mock(),test_mode=True)
        backup.assert_not_called();self.assertTrue(result['new_map_ready'])

    def test_test_mode_still_requires_disarmed_confirmation(self):
        with patch.object(m,'mapper_running',return_value=False),patch.object(m,'verify_session',return_value={'guard':'ARMED'}):
            with self.assertRaisesRegex(RuntimeError,'DISARMED state'):
                m.start_new_map(self.root,'container',self.run_stub,Mock(),'',Mock(),Mock(),test_mode=True)

if __name__=='__main__':unittest.main()
