"""RTAB-Map + Nav2 + Vizanti for the Waveshare Pi rover.

Launch stationary by default. Start explore_lite separately after checking
the browser map. Vendor files are read, never changed.
"""
from datetime import datetime
from pathlib import Path
import yaml

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, GroupAction, SetEnvironmentVariable, ExecuteProcess
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node


def include(package, relative, **arguments):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            str(Path(get_package_share_directory(package)) / relative)
        ),
        launch_arguments=arguments.items(),
    )


def generate_launch_description():
    workspace = Path('/home/ws/ugv_ws')
    import sys
    if str(workspace) not in sys.path: sys.path.insert(0, str(workspace))
    from rover_speed import load_profile
    forward_speed = load_profile(workspace)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    database = workspace / f'rtabmap-autonomous_{stamp}.db'
    config_path = workspace / 'rover_navigation.yaml'
    vendor_config = Path(get_package_share_directory('ugv_nav')) / 'param/slam_nav.yaml'
    config = yaml.safe_load(vendor_config.read_text())

    controller = config['controller_server']['ros__parameters']
    controller.pop('ontroller_frequency', None)
    controller['controller_frequency'] = 10.0
    controller.pop('goal_checker_plugin', None)
    controller['goal_checker_plugins'] = ['goal_checker']
    controller['progress_checker'].update(
        required_movement_radius=0.2, movement_time_allowance=30.0
    )
    controller['FollowPath'].update(
        max_vel_x=forward_speed, max_speed_xy=forward_speed, max_vel_theta=0.35,
        rotate_to_heading_angular_vel=0.35, max_angular_accel=0.5,
        acc_lim_x=0.3, decel_lim_x=-0.3,
        acc_lim_theta=0.5, decel_lim_theta=-0.5,
        trans_stopped_velocity=0.02, debug_trajectory_details=False,
    )
    for name in ('local_costmap', 'global_costmap'):
        costmap = config[name][name]['ros__parameters']
        costmap['robot_base_frame'] = 'base_footprint'
        # Conservative circular clearance around the standard 253 x 231 mm rover.
        costmap['robot_radius'] = 0.20
        costmap.pop('footprint', None)
        costmap['static_layer']['map_topic'] = '/map'
        costmap['inflation_layer']['inflation_radius'] = 0.30
    config['velocity_smoother']['ros__parameters'].update(
        max_velocity=[forward_speed, 0.0, 0.35],
        min_velocity=[-0.10, 0.0, -0.35],
        max_accel=[0.3, 0.0, 0.5],
        max_decel=[-0.3, 0.0, -0.5],
        velocity_timeout=0.5,
    )
    config['behavior_server']['ros__parameters'].update(
        max_rotational_vel=0.35, min_rotational_vel=0.10,
        rotational_acc_lim=0.5,
    )
    config_path.write_text(yaml.safe_dump(config, sort_keys=False))

    mapping = Node(
        package='rtabmap_slam', executable='rtabmap', name='rtabmap',
        output='screen', sigterm_timeout='30', sigkill_timeout='30',
        parameters=[{
            'use_sim_time': False,
            'frame_id': 'base_footprint', 'map_frame_id': 'map',
            'database_path': str(database),
            'subscribe_rgb': True, 'subscribe_depth': True,
            'subscribe_scan': True, 'subscribe_odom_info': False,
            'approx_sync': True, 'sync_queue_size': 30,
            'topic_queue_size': 10,
            'qos_image': 2, 'qos_camera_info': 2,
            'qos_scan': 2, 'qos_odom': 2,
            'Rtabmap/DetectionRate': '2.0',
            'Reg/Force3DoF': 'true',
            'Grid/Sensor': '0', 'Grid/RangeMax': '8.0',
            'Mem/IncrementalMemory': 'true',
            'DbSqlite3/InMemory': 'false',
            'DbSqlite3/Synchronous': '2',
        }],
        remappings=[
            ('odom', '/odom'), ('scan', '/scan'),
            ('rgb/image', '/oak/rgb/image_rect'),
            ('rgb/camera_info', '/oak/rgb/camera_info'),
            ('depth/image', '/oak/stereo/image_raw'),
            ('map', '/map'), ('grid_map', '/map'),
        ],
    )
    return LaunchDescription([
        DeclareLaunchArgument('use_rviz', default_value='false'),
        LogInfo(msg=f'Database for this run: {database}'),
        LogInfo(msg='Browser map: configure the rover hostname or address; websocket port 5001'),
        LogInfo(msg='Exploration is NOT started. No navigation goals are sent by this launcher.'),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(str(workspace / 'rover_bringup.launch.py')),
            launch_arguments={'use_rviz':'false'}.items()),
        GroupAction([
            SetEnvironmentVariable('FASTRTPS_DEFAULT_PROFILES_FILE', str(workspace / 'rover_fastdds.xml')),
            include('ugv_vision', 'launch/oak_d_lite.launch.py', params_file=str(workspace / 'rover_oak.yaml')),
        ]),
        ExecuteProcess(cmd=['python3', str(workspace / 'rover_preview.py')], name='rover_preview', output='screen'),
        ExecuteProcess(cmd=['python3', str(workspace / 'rover_navigation_feedback.py')], name='rover_navigation_feedback', output='screen'),
        mapping,
        include('nav2_bringup', 'launch/navigation_launch.py',
                use_sim_time='False', autostart='True',
                use_composition='False', use_respawn='False',
                params_file=str(config_path)),
        include('vizanti_server', 'launch/vizanti_server.launch.py',
                host='0.0.0.0', port='5100', port_rosbridge='5001',
                flask_debug='false'),
    ])
