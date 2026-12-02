# The MQTT broker (docs/broker.md): Mosquitto 2.1, a login per service, the rights of each in acl.
#   docker build -t dte-broker broker
FROM eclipse-mosquitto:2.1.4-alpine
COPY mosquitto.conf acl /mosquitto/config/
COPY entrypoint.sh /broker-entrypoint.sh
COPY check.sh /usr/local/bin/broker-check
RUN chmod 0755 /broker-entrypoint.sh /usr/local/bin/broker-check
# where mosquitto_sub and mosquitto_pub in this container find their login (entrypoint.sh)
ENV XDG_CONFIG_HOME=/mosquitto/clients
EXPOSE 1883 9001
ENTRYPOINT ["/broker-entrypoint.sh"]
CMD ["/usr/sbin/mosquitto", "-c", "/mosquitto/config/mosquitto.conf"]
