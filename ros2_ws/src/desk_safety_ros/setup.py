from glob import glob
import os
from setuptools import find_packages, setup

package_name = 'desk_safety_ros'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.py')),
        (os.path.join('share', package_name, 'config'), glob('config/*.rviz')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='hj',
    maintainer_email='hj@example.com',
    description='ROS 2 Jazzy refactored desk-safety Panda RGB-D + VLM + RViz2 stack',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'mujoco_sim_node = desk_safety_ros.mujoco_sim_node:main',
            'safety_perception_node = desk_safety_ros.safety_perception_node:main',
            'motion_planner_node = desk_safety_ros.motion_planner_node:main',
        ],
    },
)
