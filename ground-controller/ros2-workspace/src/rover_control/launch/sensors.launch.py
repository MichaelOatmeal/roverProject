import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
  pkg_share = os.path.join(get_package_share_directory('rover_control'))
  camera_rgb_params = os.path.join(pkg_share, 'config', 'camera.yaml')
  use_sim_time = False

  # TODO: lidar
  
	# TODO: gps

  camera_rgb = Node(
    package='camera_ros',
    executable='camera_node',
    namespace='camera_rgb',
    name='camera',
    output='screen',
    parameters=[camera_rgb_params, {'use_sim_time': use_sim_time}])

  return LaunchDescription([
    camera_rgb,
  ])