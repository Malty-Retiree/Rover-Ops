"""Rover-specific bringup with a guarded serial sender and stable LD19 identity."""
import os
from pathlib import Path
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription, RegisterEventHandler, EmitEvent
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.substitutions import LaunchConfiguration
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory


def include(package, name, **args):
    return IncludeLaunchDescription(PythonLaunchDescriptionSource(
        str(Path(get_package_share_directory(package))/'launch'/name)),
        launch_arguments=args.items())


def generate_launch_description():
    if os.environ.get('LDLIDAR_MODEL') != 'ld19':
        raise RuntimeError('This commissioned bringup requires LDLIDAR_MODEL=ld19')
    port=os.environ.get('LDLIDAR_PORT','/dev/serial/by-id/usb-1a86_USB_Single_Serial_585A088074-if00')
    if not Path(port).exists():
        raise RuntimeError('LiDAR stable device path is missing: '+port)
    guard=ExecuteProcess(cmd=['python3','/home/ws/ugv_ws/rover_sensor_guard.py'],
                         name='guarded_ugv_driver',output='screen')
    return LaunchDescription([
        DeclareLaunchArgument('pub_odom_tf',default_value='true'),
        DeclareLaunchArgument('use_rviz',default_value='false'),
        DeclareLaunchArgument('rviz_config',default_value='bringup'),
        include('ugv_description','display.launch.py',use_rviz=LaunchConfiguration('use_rviz'),
                rviz_config=LaunchConfiguration('rviz_config')),
        Node(package='ugv_bringup',executable='ugv_bringup'),
        guard,
        RegisterEventHandler(OnProcessExit(target_action=guard,on_exit=[
            EmitEvent(event=Shutdown(reason='Guarded chassis driver exited'))])),
        Node(package='ldlidar',executable='ldlidar_node',name='LD19',output='screen',parameters=[{
            'product_name':'LDLiDAR_LD19','topic_name':'scan','frame_id':'base_lidar_link',
            'port_name':port,'port_baudrate':230400,'laser_scan_dir':True,
            'enable_angle_crop_func':True,'angle_crop_min':225.0,'angle_crop_max':315.0}]),
        include('rf2o_laser_odometry','rf2o_laser_odometry.launch.py'),
        Node(package='ugv_base_node',executable='base_node',parameters=[{
            'pub_odom_tf':LaunchConfiguration('pub_odom_tf')}]),
    ])
