#!/bin/sh
# docker compose exec broker broker-check
#
# Does the running broker do what broker/acl says? It logs in as every user, and tries only things
# the broker must refuse, so it never disturbs the running twin. Takes about 10 seconds.
# Needs MQTT_PASSWORD_<USER> for every user (the broker's container has them). MQTT_HOST and
# MQTT_PORT say where the broker is (default localhost:1883).
set -u
export XDG_CONFIG_HOME=/nonexistent          # only the logins given below, not this container's defaults
host=${MQTT_HOST:-localhost}
port=${MQTT_PORT:-1883}
acl=${BROKER_ACL:-/mosquitto/config/acl}
passed=0
failed=0

result() {                                    # result STATUS TEXT: STATUS 0 = as it should be
    if [ "$1" -eq 0 ]; then passed=$((passed + 1)); echo "  ok    $2"
    else failed=$((failed + 1)); echo "  FAIL  $2"; fi
}
password() { eval "printf '%s' \"\${MQTT_PASSWORD_$(echo "$1" | tr 'a-z' 'A-Z'):-}\""; }
sub() {                                       # sub USER mosquitto_sub-options...
    user=$1; shift
    mosquitto_sub -h "$host" -p "$port" -V 5 -u "$user" -P "$(password "$user")" "$@" 2>&1
}
refused() {                                   # refused USER TOPIC: the broker drops the message
    out=$(mosquitto_pub -h "$host" -p "$port" -V 5 -q 1 -u "$1" -P "$(password "$1")" -t "$2" \
        -m '{"check": "broker-check: the broker must refuse this message"}' 2>&1)
    case $out in *"Not authorized"*) return 0 ;; *) return 1 ;; esac
}

echo "broker $host:$port"

out=$(mosquitto_sub -h "$host" -p "$port" -V 5 -t home/replay/clock -E 2>&1)
case $out in *"Not authorized"*) s=0 ;; *) s=1 ;; esac
result $s "a client without a login is refused"
out=$(mosquitto_sub -h "$host" -p "$port" -V 5 -u ml -P "wrong-$(password ml)" -t home/replay/clock -E 2>&1)
case $out in *"Not authorized"*) s=0 ;; *) s=1 ;; esac
result $s "a wrong password is refused"

users=$(sed -n 's/^user[[:space:]][[:space:]]*//p' "$acl" 2>/dev/null)
for user in ${users:-replay ml backend operator viewer}; do
    sub "$user" -t home/replay/clock -E > /dev/null
    result $? "$user logs in"
done

# The labels: the viewer gets the retained ones at once, the model none, not even on "#"
label=$(sub viewer -v -t 'home/residents/+/true_activity' -C 1 -W 5 | grep '/true_activity ' | cut -d' ' -f1)
if [ -n "$label" ]; then
    sub ml -v -t '#' -W 3 | grep -q '/true_activity '
    [ $? -ne 0 ]; result $? "ml gets no labels, not even on # (viewer got $label)"
else
    echo "  skip  ml and the labels: no label on the broker yet (is the replay running?)"
fi

refused viewer home/replay/control;               result $? "viewer may not steer the replay"
refused ml home/replay/control;                   result $? "ml may not steer the replay"
refused ml home/residents/user1/true_activity;    result $? "ml may not publish labels"
refused replay home/residents/user1/activity;     result $? "replay may not publish estimates"
refused backend home/sensors/contact/c6;          result $? "backend may not publish sensor events"
refused operator home/twin/health;                result $? "operator may not publish the twin's topics"

dropped=$(sub viewer -t '$SYS/broker/publish/messages/dropped' -C 1 -W 12)
case $dropped in
    ''|*[!0-9]*) echo "  info  no message counter from \$SYS: $dropped" ;;
    0) echo "  info  no message dropped since the broker started" ;;
    *) echo "  WARN  $dropped messages dropped since the broker started (a subscriber fell behind)" ;;
esac

echo "$passed of $((passed + failed)) checks passed"
[ "$failed" -eq 0 ]
