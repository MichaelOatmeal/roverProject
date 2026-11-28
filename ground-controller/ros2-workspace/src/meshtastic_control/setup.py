from setuptools import find_packages, setup

package_name = 'meshtastic_control'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='kiing',
    maintainer_email='yakubumichael397@gmail.com',
    description='Serial interface for Meshtastic LoRa device',
    license='GPL-3.0',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
						'meshtastic_node = meshtastic_control.meshtastic_node:main',
        ],
    },
)
