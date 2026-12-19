import rclpy
from rclpy.node import Node

import time

from std_msgs.msg import String
from rover_interfaces.msg import MeshtasticPacket
from sensor_msgs.msg import BatteryState, Temperature, NavSatFix, NavSatStatus

from serial.tools import list_ports

import meshtastic
import meshtastic.serial_interface

from pubsub import pub


class MeshtasticNode(Node):

  TARGET_SER = "E072A1D77B48"    # SER ID of meshtastic device over USB (via 'lsusb' command)


  def __init__(self):
    super().__init__('meshtastic_node')    # begin node


    # python pubsub subscribers --------------------------------

    pub.subscribe(self.local_node_connected, "meshtastic.connection.established")
    pub.subscribe(self.local_node_lost, "meshtastic.connection.lost")
    pub.subscribe(self.text_recv, "meshtastic.receive.text")


    # initialise telemetry values ------------------------------
  
    self.coordinates = NavSatFix()
    self.gps_time = 0
    self.temperature = Temperature()
    self.status = 0
    self.battery_main = BatteryState()
    self.battery_compute = BatteryState()


    # initialise Meshtastic node -------------------------------

    self.find_meshtastic()		
    self.local_node = self.interface.getNode('^local')
    self.get_logger().debug(f'Current node config:\n{self.local_node.localConfig}\n')


    # ROS timers  ----------------------------------------------

    self.mesh_telemetry_timer = self.create_timer(
      60,    # send telemetry every minute
      self.send_telemetry_all
    )


    # ROS publishers -------------------------------------------

    self.text_publisher = self.create_publisher(
      MeshtasticPacket,
      "/mesh/incoming",
      10
    )

    self.telemetry_publisher = self.create_publisher(
      String,
      "/mesh/telemetry",
      10
    )


    # ROS subscribers ------------------------------------------

    self.status_subscriber = self.create_subscription(
      String,
      "/status",
      self.update_status,
      10
    )

    self.battery_main_subscriber = self.create_subscription(
      BatteryState,
      "/battery/main",
      self.update_battery_main,
      10
    )

    self.battery_compute_subscriber = self.create_subscription(
      BatteryState,
      "/battery/compute",
      self.update_battery_compute,
      10
    )

    self.text_subscriber = self.create_subscription(
      MeshtasticPacket,
      "/mesh/outgoing",
      self.send_text,
      10
    )

    self.gps_subscriber = self.create_subscription(
      NavSatFix,
      "/position",    # use GPS topic for this part
      self.update_gps,
      10
    )

    self.temperature_subscriber = self.create_subscription(
      Temperature,
      "/temperature",
      self.update_temp,
      10
    )


  # serial discovery ===========================================

  def find_meshtastic(self):

    while rclpy.ok():		# if running
      for port in list_ports.comports():
        if (port.serial_number == self.TARGET_SER):

          try:
            self.interface = meshtastic.serial_interface.SerialInterface(devPath=port.device)
            self.get_logger().info(f"Connected to {port.product} @ {port.device}")

            return

          except Exception as error:
            self.get_logger().warning(f"Could not open {port.device}: {error}")

      self.get_logger().warning("No Meshtastic device found. Retrying in 2 seconds...")

      time.sleep(2)


  # python pubsub callbacks ====================================

  # on serial connection ---------------------------------------

  def local_node_connected(self, interface, topic=pub.AUTO_TOPIC):
    pass

  # on connection lost -----------------------------------------

  def local_node_lost(self, interface, topic=pub.AUTO_TOPIC):
    self.get_logger().warning('Serial connection lost!')
    self.find_meshtastic()

  # on text recieved -------------------------------------------

  def text_recv(self, packet, interface):

    msg = MeshtasticPacket()

    # extract key data
    msg.text = packet.get("decoded", {}).get("text")
    msg.sender = packet.get("fromId", "unknown")
    msg.channel = packet.get("channel", "unknown")
    #msg.snr = packet.get("rx_snr", "unknown")

    # set known aliases
    if str(msg.sender) == '!a1d75c24': msg.sender = 'wayfinderGround'
    if str(msg.channel) == '1': msg.channel = 'wayfinder'

    self.get_logger().debug(f"From {msg.sender} on channel {msg.channel}: {msg.text}")

    self.text_publisher.publish(msg)


  # ROS callbacks ==============================================

  # send string text messages ----------------------------------

  def send_text(self, msg):
    packet = self.interface.sendText(text=msg.text, channelIndex=1)
    self.get_logger().debug(f'Sent this: {msg.text} \nVia this: {packet.channel}')


  # send all telemetry ----------------------------------------

  def send_telemetry_all(self):
    try:
      # TODO: add gps staleness check
      if self.coordinates.status.status == NavSatStatus.STATUS_FIX:    # send position
        self.get_logger().debug(f'Updated location: {self.coordinates.status}, {self.coordinates.longitude}, {self.coordinates.altitude}')
        self.interface.sendPosition(
          self.coordinates.latitude, 
          self.coordinates.longitude, 
          int(self.coordinates.altitude), 
          channelIndex=1,
          hopLimit=3)
      else: 
        self.get_logger().debug("No new GPS data")
    except Exception as exc:
      self.get_logger().debug(f'Failed to send position: {exc}')

    gps_status = 'A' if self.coordinates and self.coordinates.status.status >= NavSatStatus.STATUS_FIX else 'V'  # nmea compliant A/V status

    try:
      self.interface.sendText(
        text=(f'Stat {self.status} | GPS {gps_status} | {self.temperature.temperature:.1f}C | Batt {self.battery_main.voltage:.1f}, {self.battery_compute.voltage:.1f}'),
        channelIndex=1
      )
      self.get_logger().info(f'Sent update:\nStat {self.status} | GPS {self.coordinates.status.status} | {self.temperature.temperature:.1f}C | Batt {self.battery_main.voltage:.1f}, {self.battery_compute.voltage:.1f}')
    except Exception as exc:
      self.get_logger().warning(f"Failed to send update: {exc}")
      

    #self.telemetry_publisher.publish(local_metrics)    # TODO: find structure of local_metrics to publish it


  # update telemetry from rover values ========================

  def update_gps(self, msg):
    self.coordinates = msg

  def update_temp(self, msg):
    self.temperature = msg

  def update_status(self, msg):
    self.status = msg

  def update_battery_main(self, msg):
    self.battery_main = msg

  def update_battery_compute(self, msg):
    self.battery_compute = msg

   
def main():

  rclpy.init()

  node = MeshtasticNode()

  try:
    rclpy.spin(node)

  except KeyboardInterrupt:
    pass

  finally:
    node.interface.close()
    node.destroy_node()
    if rclpy.ok():
      rclpy.shutdown()


if __name__ == '__main__':
  main()