import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
  pkg_share = os.path.join(get_package_share_directory('mcu_control'))
  default_model_path = os.path.join(pkg_share, 'models', 'robot.urdf')

  with open(default_model_path, 'r') as infp:
    robot_desc = infp.read()

  stamped = LaunchConfiguration('stamped')
  use_sim_time = False

  arduino_node = Node(
    package='mcu_control',
    executable='arduino_node',
    name='arduino_node',
    output='screen',
    parameters=[{'use_sim_time': use_sim_time}, {'stamped': stamped}]
  )

  meshtastic_node = Node(
    package='meshtastic_control',
    executable='meshtastic_node',
    name='meshtastic_node',
    output='screen',
    parameters=[{'use_sim_time': use_sim_time}]
	)

  ekf = Node(
    package='robot_localization',
    executable='ekf_node',
    name='ekf_filter_node',
    output='screen',
    parameters=[os.path.join(pkg_share, 'ekf.yaml'), {'use_sim_time': use_sim_time}]
  )

  robot_state_publisher_node = Node(
    package='robot_state_publisher',
    executable='robot_state_publisher',
    parameters=[{
      'robot_description': robot_desc,
      'robot_description_type': 'urdf',
      'use_sim_time': use_sim_time
    }],
  )

  joint_state_publisher = Node(
    package='joint_state_publisher',
    executable='joint_state_publisher',
    parameters=[{'use_sim_time': use_sim_time}]
  )

  return LaunchDescription([
    DeclareLaunchArgument('stamped', default_value='true'),
    arduino_node,
    meshtastic_node,
    ekf,
    robot_state_publisher_node,
    joint_state_publisher,
  ])