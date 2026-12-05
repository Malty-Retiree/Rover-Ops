"""Bundle shared rover helpers for the station, matching the native app build."""
from pathlib import Path


def bundle():
    root=Path(__file__).resolve().parent.parent
    app=root/'RoverOps'
    source=(app/'rover_control.py').read_text()
    helper=(app/'accessory_ops.py').read_text()
    source=source.replace('from accessory_ops import perform as accessory_perform',helper+'\naccessory_perform=perform')
    source=source.replace('from capability_ops import capability_perform',(app/'capability_ops.py').read_text())
    source=source.replace('from new_map_ops import start_new_map',(app/'new_map_ops.py').read_text())
    speed=(root/'rover_speed.py').read_text()
    helper=(app/'speed_ops.py').read_text().replace('from rover_speed import validate_speed',speed)
    resources={name:(root/name).read_text() for name in ['rover_speed.py','rover_sensor_guard.py','rover_mapping.launch.py','rover_manual.py','rover_manual_relay.py','rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py']}
    helper=helper.replace('BUNDLED_SPEED_FILES = {}','BUNDLED_SPEED_FILES = '+repr(resources))
    source=source.replace('from speed_ops import configure_speed, verify_speed',helper)
    source=source.replace('        from rover_speed import validate_speed\n','').replace('            from rover_speed import load_profile\n','')
    compile(source,'rover_control.py','exec')
    return source


if __name__=='__main__':
    Path(__file__).with_name('rover_control.py').write_text(bundle())
