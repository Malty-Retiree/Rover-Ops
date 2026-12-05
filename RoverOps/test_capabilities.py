import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import time

spec=importlib.util.spec_from_file_location('capability_ops',Path(__file__).with_name('capability_ops.py'))
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

class Capabilities(unittest.TestCase):
    def test_send_uses_socket_data_not_a_shell(self):
        text='$(touch /tmp/unwanted); "hello"\nnext'
        with patch.object(c,'capability_socket',return_value={'queued':True,'message_id':'id'}) as socket:
            result=c.capability_perform('ggwave_send',{'text':text,'mode':'fast'})
        self.assertTrue(result['queued']);socket.assert_called_once_with({'action':'send','text':text,'mode':'fast'})
    def test_invalid_requests_never_reach_service(self):
        with patch.object(c,'capability_socket') as send:
            for payload in [{},{'text':'','mode':'fast'},{'text':'é'*61,'mode':'fast'},{'text':'hi','mode':'other'},{'text':'hi','mode':'fast','extra':1}]:
                with self.assertRaises(ValueError):c.capability_perform('ggwave_send',payload)
            send.assert_not_called()
    def test_queue_ack_is_required(self):
        with patch.object(c,'capability_socket',return_value={}):
            with self.assertRaisesRegex(RuntimeError,'unconfirmed'):c.capability_perform('ggwave_send',{'text':'hi','mode':'fast'})
    def test_missing_services_are_unavailable(self):
        with tempfile.TemporaryDirectory() as path,patch.object(c.Path,'home',return_value=Path(path)),patch.object(c,'capability_socket',side_effect=RuntimeError('offline')):
            result=c.capability_status()
        self.assertFalse(result['audio']['available']);self.assertFalse(result['mesh']['connected'])
    def test_sensor_readings_require_live_local_source_and_gnss_provenance(self):
        now=time.time()
        d={'connected':True,'updated_at':now,'local_node_id':'one','node':{'fixed_position':False},'metrics':{
            'env':{'kind':'environmentMetrics','node_id':'one','is_local':True,'source_time':now,'values':{'temperature':22.,'relativeHumidity':55}},
            'pos':{'kind':'position','node_id':'one','is_local':True,'source_time':now,'values':{'latitude':46.,'longitude':-117.,'locationSource':'LOC_INTERNAL','satsInView':5}}}}
        import json
        with tempfile.TemporaryDirectory() as path,patch.object(c.Path,'home',return_value=Path(path)),patch.object(c,'capability_socket',side_effect=RuntimeError('offline')):
            file=Path(path)/'.local/state/rover-meshtastic/latest.json';file.parent.mkdir(parents=True);file.write_text(json.dumps(d))
            result=c.capability_status()['mesh'];self.assertEqual(result['temperature'],22);self.assertTrue(result['position_fresh'])
            d['node']['fixed_position']=True;d['metrics']['env']['source_time']=now-121;file.write_text(json.dumps(d))
            result=c.capability_status()['mesh'];self.assertNotIn('temperature',result);self.assertNotIn('latitude',result)
            d['updated_at']=now-21;file.write_text(json.dumps(d));self.assertFalse(c.capability_status()['mesh']['connected'])

if __name__=='__main__':unittest.main()
