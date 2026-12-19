import rclpy
from rclpy.node import Node

from control_msgs.msg import JointCommand

# Deprecated but can still be used
class MotorTest(Node):

  def __init__(self):
    super().__init__("motor_test")

    self.publisher = self.create_publisher(
      JointCommand,
      "/cmd_motors",
      10
    )

    self.timer = self.create_timer(
      1.0,
      self.publish_command
    )

  def publish_command(self):
    msg = JointCommand()

    msg.joint_names = ['motor0', 'motor1']
    msg.values = [128, 128]

    self.publisher.publish(msg)

    self.get_logger().info(
      f"Motors: {msg.values}"
    )
    
  def kill(self):
    msg = JointCommand()

    msg.joint_names = ['motor0', 'motor1']
    msg.values = [0, 0]

    self.publisher.publish(msg)

    self.get_logger().info(
      f"Motors: {msg.values}"
    )


def main():
  rclpy.init()

  node = MotorTest()

  try:
    rclpy.spin(node)
  except KeyboardInterrupt:
    node.kill()
  finally:
    node.destroy_node()
    if rclpy.ok():
      rclpy.shutdown()


if __name__ == "__main__":
  main()
