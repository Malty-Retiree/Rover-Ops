"""SSH entry point: refuse Standard-mode conflicts, then reach the existing guard."""
import os
import subprocess
import sys


def main():
    stock = subprocess.run(['pgrep','-f','^/home/ws/ugv_rpi/ugv-env/bin/python /home/ws/ugv_rpi/app[.]py$'],capture_output=True)
    if stock.returncode != 1:
        raise RuntimeError('Standard controller active or unknown; prepare a disarmed ROS session first')
    container = subprocess.run(['sudo','-n','docker','inspect','--format','{{.State.Running}}','ugv_rpi_ros_humble'],text=True,capture_output=True)
    if container.returncode or container.stdout.strip() != 'true':
        raise RuntimeError('ROS session is not running; nothing started or armed')
    os.execvp('sudo',['sudo','-n','docker','exec','-i','ugv_rpi_ros_humble',
                      'python3','/home/ws/ugv_ws/rover_manual_relay.py'])


if __name__=='__main__':
    try:main()
    except RuntimeError as error:
        print(str(error),file=sys.stderr)
        raise SystemExit(1)
