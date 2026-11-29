"""What the replay and the activity model share, so that each has it once:

  schema       where the data lives, the residents, rooms and sensors, the one time format on the bus
  data         the recorded SDHAR-HOME days -> clean tables (python -m common.data)
  bus          the MQTT side: broker settings, topics, message formats (docs/mqtt.md), a connection
  sensors.yaml the 33 ambient sensors: type, room, object

The replay plays the clean tables that `data` makes, and the model was trained on the same
tables, so the replayed events are exactly the events the model learned from.
"""
