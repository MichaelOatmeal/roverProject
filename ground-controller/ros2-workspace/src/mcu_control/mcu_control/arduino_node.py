import time
import queue
import struct

import serial
import serial.tools.list_ports

import math

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Vector3, TwistStamped, Twist
from std_msgs.msg import Float32
from sensor_msgs.msg import Imu, MagneticField, Temperature, JointState
from control_msgs.msg import JointCommand
from nav_msgs.msg import Odometry


class ArduinoNode(Node):

  def __init__(self):
    super().__init__("arduino_node")
    self.declare_parameter('wheel_radius', 0.05)
    self.declare_parameter('track_width', 0.23)
    self.declare_parameter('max_rpm', 251.0)
    self.declare_parameter('cmd_vel_timeout', 0.5)  # timeout until
    self.declare_parameter('stamped', True)  # false on Humble

    self.radius = self.get_parameter('wheel_radius').value
    self.width = self.get_parameter('track_width').value
    self.max_rpm = self.get_parameter('max_rpm').value
    self.stamped = self.get_parameter('stamped').value
    self.timeout = self.get_parameter('cmd_vel_timeout').value

    self.last = self.last_cmd_vel = self.get_clock().now()
    self.cmd_vel_linear = self.cmd_vel_w = 0.0  # values from incoming /cmd_vel

    self.x = self.y = self.th = 0.0
    self.v = self.w = 0.0
    self.qz, self.qw = 0.0, 1.0

    self.sx = 0.0
    self.sx_1 = 0.0
    

    # standard msgs   ------------------------------
    
    # motor msg
    self.motor_rpm = JointState()
    self.motor_rpm.header.stamp = self.get_clock().now().to_msg()
    self.motor_rpm.name = ['motor0', 'motor1']

    # imu msg
    self.imu = Imu()
    self.imu.header.frame_id = 'imu_link'
    self.imu.orientation_covariance[0] = -1.0
    
    for i in (0, 4, 8):  # temporary values until i figure out how the hell to write a covariance matrix
      self.imu.linear_acceleration_covariance[i] = 0.05
      self.imu.angular_velocity_covariance[i] = 0.001

    # magnetometer msg
    self.mag = MagneticField()
    self.mag.header.frame_id = 'imu_link'

    # temperature msg
    self.temp = Temperature()
    self.temp.header.frame_id = 'imu_link'
    self.temp.variance = 3.0  # imu die temp

    # odometry msg
    self.odom = Odometry()
    self.odom.header.frame_id = 'odom'
    self.odom.child_frame_id = 'base_link'
    self.odom.pose.covariance[0] = 0.01
    self.odom.pose.covariance[7] = 0.01
    self.odom.pose.covariance[35] = 0.05
    self.odom.twist.covariance[0] = 0.01
    self.odom.twist.covariance[7] = 1e3  # vy not measurable
    self.odom.twist.covariance[35] = 0.05
    
    self.accel_data = Vector3()
    self.mag_data = Vector3()
    self.gyro_data = Vector3()
    self.temp_data = Float32()


    self.get_logger().info("Starting Arduino node")


    # serial configuration    ------------------------

    self.baudrate = 230400

    self.serial_port = self.find_arduino()


    # Packet state    --------------------------------

    # global bidirectional rolling packet number
    self.packet_sequence = 0

    # queue for outgoing serial data
    self.serial_queue = queue.Queue()

    # buffer for incoming serial data
    self.rx_buffer = bytearray()


    # ROS publishers    ------------------------------

    ''' don't publish raw data
    self.motor_rpm_publisher = self.create_publisher(
      MotorRPM,					# custom MotorRPM format
      "/motor_rpm",			# topic name
      10								# message backlog size
    )

    self.accel_raw_publisher = self.create_publisher(
      Vector3,
      "/raw/accel",			# topic name
      10								# message backlog size
    )

    self.gyro_raw_publisher = self.create_publisher(
      Vector3,
      "/raw/gyro",			# topic name
      10								# message backlog size
    )

    self.mag_raw_publisher = self.create_publisher(
      Vector3,
      "/raw/mag",				# topic name
      10								# message backlog size
    )

    self.temperature_raw_publisher = self.create_publisher(
      Float32,
      "/raw/temperature",   # topic name
      10								# message backlog size
    )
    '''

    self.imu_publisher = self.create_publisher(
      Imu,
      "/imu/data",		        # topic name
      10								# message backlog size
    )

    self.mag_publisher = self.create_publisher(
      MagneticField,
      "/imu/mag",		        # topic name
      10								# message backlog size
    )
  
    self.temperature_publisher = self.create_publisher(
      Temperature,
      "/temperature",		# topic name
      10								# message backlog size
    )

    self.odom_pub = self.create_publisher(
      Odometry, 
      '/wheel/odom', 
      10
    )

    self.motor_pub = self.create_publisher(  # only used to analyse what's actually being sent to motors
      JointCommand, 
      '/cmd_motors', 
      10)

    # ROS subscribers    ------------------------------

    self.motor_subscription = self.create_subscription(
      JointCommand,
      "/cmd_motors",
      self.motor_command_callback,		# function to run when when topic updated
      10
    )

    cmd_vel_type = TwistStamped if self.stamped else Twist
    self.sub = self.create_subscription(
      cmd_vel_type, 
      '/cmd_vel', 
      self.on_cmd_vel, 
      10)


    # timers (clocks)    ------------------------------

    self.serial_timer = self.create_timer(
      0.004,									# 250Hz clock
      self.serial_update			# function to run every tick
    )

    self.cmd_vel_timer = self.create_timer(
      0.02,                   # 50Hz clock
      self.cmd_vel_tick,      # function to run every tick
    )

    self.heartbeat_timer = self.create_timer(
      0.5,										# 2Hz clock
      self.heartbeat					# function to run every tick
    )

    self.get_logger().info("Arduino node started")


  # incoming ros2 motor command =======================

  def on_cmd_vel(self, msg):
    twist = msg.twist if self.stamped else msg
    self.cmd_vel_linear = twist.linear.x
    self.cmd_vel_w = twist.angular.z
    self.last_cmd_vel = self.get_clock().now()


  # convert Twist[Stamped] into MotorCommand ==========

  def cmd_vel_tick(self):
    cmd_vel_age = (self.get_clock().now() - self.last_cmd_vel).nanoseconds * 1e-9
    vel, w = (self.cmd_vel_linear, self.cmd_vel_w) if cmd_vel_age < self.timeout else (0.0, 0.0)

    vel_l = vel - w * self.width / 2.0
    vel_r = vel + w * self.width / 2.0
    conversion = 60.0 / (2.0 * math.pi * self.radius)  # m/s -> RPM
    
    rpm_l = vel_l * conversion 
    rpm_r = vel_r * conversion

    peak = max(abs(rpm_l), abs(rpm_r))
    
    if peak > self.max_rpm:
      rpm_l = rpm_l * self.max_rpm / peak 
      rpm_r = rpm_r * self.max_rpm / peak

    cmd_motors = JointCommand()
    cmd_motors.joint_names = ['motor0', 'motor1']
    cmd_motors.values = [int(round(rpm_l)), int(round(rpm_r))]
    self.motor_pub.publish(cmd_motors)


  # serial discovery    ===============================

  def find_arduino(self) -> serial.Serial:

    while rclpy.ok():		# if running

      ports = serial.tools.list_ports.comports()

      for port in ports:

        self.get_logger().debug(
          f"Found serial device: "
          f"{port.device} ({port.description})")

        if (
          "arduino" in port.description.lower()
          or port.device.startswith("/dev/ttyUSB")
          or port.device.startswith("/dev/ttyACM")):

          try:
            connection = serial.Serial(
              port=port.device,
              baudrate=self.baudrate,
              timeout=0.1,							# wait 100ms before moving on
              write_timeout=0.1)				# wait 100ms before moving on

            self.get_logger().info(f"Connected to {port.device}")

            time.sleep(2)		# in case Arduino resets on connection

            # clear garbage serial IO 
            connection.reset_input_buffer()
            connection.reset_output_buffer()

            #assert connection is not None
            return connection

          except serial.SerialException as error:
            self.get_logger().warning(f"Could not open {port.device}: {error}")

      self.get_logger().warning("No Arduino found. Retrying in 2 seconds...")

      time.sleep(2)

    raise RuntimeError("Shutdown was called before Arduino was found")


  # CRC    ============================================

  @staticmethod
  def crc8(data):

    crc = 0x00

    for byte in data:

      crc ^= byte

      for _ in range(8):

        if crc & 0x80:
          crc = ((crc << 1) ^ 0x07) & 0xFF
        else:
          crc = (crc << 1) & 0xFF

    return crc


  # CRC validation    =================================

  def validate_packet_crc(self, packet):

    if len(packet) != 19:
      return False

    received_crc = packet[18]

    calculated_crc = self.crc8(packet[:18])

    return received_crc == calculated_crc


  # motor packet    ===================================

  def make_motor_packet(self, motor0, motor1):

    sequence = self.packet_sequence

    self.packet_sequence = (self.packet_sequence + 1) & 0xFF

    data = struct.pack(
      "<hh",
      motor0,
      motor1)
    
    packet = (
      b"\x10"
      + bytes([sequence])
      + data
      + b"\x00" * 12)

    crc = self.crc8(packet)

    return packet + bytes([crc])


  # heartbeat packet    ===============================

  def make_heartbeat_packet(self):

    sequence = self.packet_sequence

    self.packet_sequence = (self.packet_sequence + 1) & 0xFF

    packet = (
      b"\xFE"
      + bytes([sequence])
      + b"\x00" * 16)

    crc = self.crc8(packet)
    return packet + bytes([crc])


  # ROS /cmd_motors callback    ======================

  def motor_command_callback(self, msg : JointCommand):

    self.get_logger().debug(f"Motor command: M0={msg.values[0]}, M1={msg.values[1]}")

    packet = self.make_motor_packet(
      msg.values[0],
      msg.values[1])

    self.get_logger().debug(packet.hex())

    self.serial_queue.put_nowait(packet)


  # Serial update    =================================

  def serial_update(self):

    # read incoming serial data    -------------------

    try:

      bytes_available = self.serial_port.in_waiting

      if bytes_available > 0:
        data = self.serial_port.read(bytes_available)

        self.rx_buffer.extend(data)

    except serial.SerialException as error:
      self.get_logger().warning(f"Serial read error: {error}")
      return


    # parse packets    -------------------------------

    while True:

      packet = self.incoming_read()

      if packet is None:
        break

      self.incoming_parse(packet)

    # send one queued packet    ----------------------

    try:
      packet = self.serial_queue.get_nowait()

    except queue.Empty:
      return

    frame = (
      b"\xAA"
      + packet
      + b"\x55")

    try:
      self.serial_port.write(frame)
      self.get_logger().debug(packet)


    except serial.SerialTimeoutException as error:
      self.get_logger().warning(f"Serial write timeout: {error}")

    except serial.SerialException as error:
      self.get_logger().warning(f"Serial write error: {error}")


  # incoming packet extraction    =====================

  def incoming_read(self):
    # find start delimiter
    try:
      start_index = self.rx_buffer.index(0xAA)

    except ValueError:
      # no start delimiter in the buffer
      self.rx_buffer.clear()
      return None

    # discard garbage before AA
    if start_index > 0:
      del self.rx_buffer[:start_index]

    # wait for complete frame
    if len(self.rx_buffer) < 21:
      return None

    # check end delimiter
    if self.rx_buffer[20] != 0x55:
      # invalid frame, drop the current AA and search for the next
      del self.rx_buffer[0]
      return None

    packet = bytes(self.rx_buffer[1:20])    # extract 19-byte packet

    del self.rx_buffer[:21]    # Remove complete frame from buffer

    return packet


  # incoming packet parser    ========================

  def incoming_parse(self, packet):

    if len(packet) != 19:
      self.get_logger().debug('Incoming packet malformed')
      return

    if not self.validate_packet_crc(packet):
      self.get_logger().debug('Received packet with invalid CRC')
      return

    packet_id = packet[0]


    # MOT_OUT    --------------------------------------
    
    if packet_id == 0x11:

      motor0, motor1 = struct.unpack(
        "<hh",
        packet[2:6])

      self.motor_rpm.velocity = [float(motor0), float(motor1)]

      self.publish_odom()

      #self.motor_rpm_publisher.publish(msg)


    # ACCEL    ----------------------------------------
    
    elif packet_id == 0x20:

      self.accel_data.x, self.accel_data.y, self.accel_data.z = struct.unpack(
        "<fff",
        packet[2:14])

      #self.accel_raw_publisher.publish(self.accel_msg)

   
    # MAG    -------------------------------------------

    elif packet_id == 0x21:

      self.mag_data.x, self.mag_data.y, self.mag_data.z = struct.unpack(
        "<fff",
        packet[2:14])

      # convert from uT to T
      self.mag_data.x *= 1e6
      self.mag_data.y *= 1e6
      self.mag_data.z *= 1e6

      #self.mag_raw_publisher.publish(self.mag_msg)

      self.publish_mag()


    # GYRO    -----------------------------------------

    elif packet_id == 0x22:

      self.gyro_data.x, self.gyro_data.y, self.gyro_data.z = struct.unpack(
        "<fff",
        packet[2:14])

      #self.gyro_raw_publisher.publish(gyro_msg)

      self.publish_imu()    # update all values on gyro update (gyro is most often)


    # TEMP    -----------------------------------------

    elif packet_id == 0x31:

      self.temp_data.data = struct.unpack(
        "<3sf",
        packet[2:9])[1]

      #self.temperature_raw_publisher.publish(self.temp_msg)

      self.publish_temp()


    # HEARTBEAT    ------------------------------------

    elif packet_id == 0xFE:
      
      self.get_logger().debug("Received heartbeat")


    # EMERGENCY    ------------------------------------

    elif packet_id == 0x01:
      
      self.get_logger().warning("Received EMG packet")


    # ERROR    ----------------------------------------

    elif packet_id == 0x02:

      self.get_logger().warning("Received ERR packet")


    # Unknown packet    -------------------------------

    else:

      self.get_logger().debug(f"Unknown packet ID: 0x{packet_id:02X}")


  # convert to conventional ros2 msgs    ===============

  def publish_imu(self):
    now = self.get_clock().now().to_msg()

    self.imu.header.stamp = now
    self.imu.linear_acceleration = self.accel_data
    self.imu.angular_velocity = self.gyro_data
    self.imu_publisher.publish(self.imu)


  def publish_mag(self):
    now = self.get_clock().now().to_msg()

    self.mag.header.stamp = now
    self.mag.magnetic_field = self.mag_data
    self.mag_publisher.publish(self.mag)


  def publish_temp(self):
    now = self.get_clock().now().to_msg()

    self.temp.header.stamp = now
    self.temp.temperature = self.temp_data.data
    self.temperature_publisher.publish(self.temp)


  def publish_odom(self):
    now = self.get_clock().now()
    dt = (now - self.last).nanoseconds * 1e-9
    self.last = now
    if dt <= 0.0 or dt > 1.0:  # skip the first or stale interval
      return

    k = 2.0 * math.pi / 60.0 * self.radius  # RPM -> m/s
    vl = k * self.motor_rpm.velocity[0]
    vr = k * self.motor_rpm.velocity[1]

    self.v = (vr + vl) / 2.0
    self.w = (vr - vl) / self.width

    th_mid = self.th + self.w * dt / 2.0  # midpoint integration
    self.x += self.v * math.cos(th_mid) * dt
    self.y += self.v * math.sin(th_mid) * dt
    self.th = math.atan2(math.sin(self.th + self.w * dt), math.cos(self.th + self.w * dt))  # keep in [-pi, pi]
    self.qz, self.qw = math.sin(self.th / 2.0), math.cos(self.th / 2.0)

    self.odom.header.stamp = now.to_msg()
    self.odom.pose.pose.position.x = self.x
    self.odom.pose.pose.position.y = self.y
    self.odom.pose.pose.orientation.z = self.qz
    self.odom.pose.pose.orientation.w = self.qw
    self.odom.twist.twist.linear.x = self.v
    self.odom.twist.twist.angular.z = self.w
    self.odom_pub.publish(self.odom)


  # =====================================================
  # Heartbeat
  # =====================================================

  def heartbeat(self):

    packet = self.make_heartbeat_packet()

    frame = (
      b"\xAA"
      + packet
      + b"\x55")

    try:
      self.serial_port.write(frame)

    except serial.SerialTimeoutException as error:
      self.get_logger().warning(f"Serial write timeout: {error}")

    except serial.SerialException as error:
      self.get_logger().warning(f"Serial write error: {error}")


  # =====================================================
  # Shutdown
  # =====================================================

  def close(self):

    if self.serial_port is not None:

      try:
        self.serial_port.close()

      except serial.SerialException:
        pass


# =========================================================
# Main
# =========================================================

def main():

  rclpy.init()

  node = ArduinoNode()

  try:
    rclpy.spin(node)

  except KeyboardInterrupt:
    node.get_logger().warning('Shutdown called, killing motors...')
    pass

  finally:
    if node.serial_port is not None:
      node.close()
      
    node.destroy_node()
    if rclpy.ok():
      rclpy.shutdown()


if __name__ == "__main__":
  main()
