"""一键启动 ROS 2 Jazzy + Franka Panda + 双视角 RGB-D + 安全感知 + RViz2。

示例：
  ros2 launch desk_safety_ros desk_safety.launch.py
  ros2 launch desk_safety_ros desk_safety.launch.py scene:=sharp_tool_safety confirm_sharp:=yes
  ros2 launch desk_safety_ros desk_safety.launch.py scene:=default_detour use_vlm:=true confirm_liquid:=yes
"""
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    pkg_share = Path(get_package_share_directory("desk_safety_ros"))
    panda_share = Path(get_package_share_directory("moveit_resources_panda_description"))
    urdf_text = (panda_share / "urdf" / "panda.urdf").read_text(encoding="utf-8")
    rviz_cfg = str(pkg_share / "config" / "desk_safety.rviz")
    pc_rviz_cfg = str(pkg_share / "config" / "pointcloud_sensor.rviz")

    scene = LaunchConfiguration("scene")
    command = LaunchConfiguration("command")
    use_vlm = LaunchConfiguration("use_vlm")
    confirm_liquid = LaunchConfiguration("confirm_liquid")
    confirm_sharp = LaunchConfiguration("confirm_sharp")
    use_rviz = LaunchConfiguration("use_rviz")

    return LaunchDescription([
        DeclareLaunchArgument("scene", default_value="default_detour"),
        DeclareLaunchArgument("command", default_value=""),
        DeclareLaunchArgument("use_vlm", default_value="false"),
        DeclareLaunchArgument("confirm_liquid", default_value=""),
        DeclareLaunchArgument("confirm_sharp", default_value=""),
        DeclareLaunchArgument("use_rviz", default_value="true"),

        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            name="robot_state_publisher",
            parameters=[{"robot_description": urdf_text}],
            output="screen",
        ),
        Node(
            package="desk_safety_ros",
            executable="mujoco_sim_node",
            name="mujoco_sim_node",
            parameters=[{"scene": scene}],
            output="screen",
        ),
        Node(
            package="desk_safety_ros",
            executable="safety_perception_node",
            name="safety_perception_node",
            parameters=[{
                "scene": ParameterValue(scene, value_type=str),
                "command": ParameterValue(command, value_type=str),
                "use_vlm": ParameterValue(use_vlm, value_type=bool),
                "confirm_liquid": ParameterValue(confirm_liquid, value_type=str),
                "confirm_sharp": ParameterValue(confirm_sharp, value_type=str),
            }],
            output="screen",
        ),
        Node(
            package="desk_safety_ros",
            executable="motion_planner_node",
            name="motion_planner_node",
            output="screen",
        ),
        Node(
            package="rviz2",
            executable="rviz2",
            name="rviz2",
            arguments=["-d", rviz_cfg],
            condition=IfCondition(use_rviz),
            output="screen",
        ),
    ])
