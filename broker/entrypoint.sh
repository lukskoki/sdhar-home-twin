#!/bin/sh
# Starts the broker. First it writes the password file from the environment: every user in the ACL
# file gets the password in MQTT_PASSWORD_<USER> (MQTT_PASSWORD_REPLAY for the user replay, ...).
# A user without one can't log in. Then the image's own entrypoint starts Mosquitto.
set -eu
conf=/mosquitto/config
umask 077                                            # the passwords stay readable by the broker only

: > "$conf/passwd"
for user in $(sed -n 's/^user[[:space:]][[:space:]]*//p' "$conf/acl"); do
    var="MQTT_PASSWORD_$(echo "$user" | tr 'a-z' 'A-Z')"
    eval "password=\${$var:-}"
    if [ -z "$password" ]; then
        echo "broker: $var is not set, so the user $user can't log in" >&2
        continue
    fi
    printf '%s:%s\n' "$user" "$password" >> "$conf/passwd"
done
mosquitto_passwd -U "$conf/passwd"                  # plain text to hashes
chown mosquitto:mosquitto "$conf/passwd" "$conf/acl"
chmod 0700 "$conf/passwd" "$conf/acl"                # Mosquitto wants them readable by itself only

# mosquitto_sub and mosquitto_pub in this container log in by themselves (docker compose exec
# broker mosquitto_sub ...): sub as viewer (read only), pub as operator (may steer the replay)
mkdir -p "$XDG_CONFIG_HOME"
printf '%s\n' "-u viewer" "-P ${MQTT_PASSWORD_VIEWER:-}" > "$XDG_CONFIG_HOME/mosquitto_sub"
printf '%s\n' "-u operator" "-P ${MQTT_PASSWORD_OPERATOR:-}" > "$XDG_CONFIG_HOME/mosquitto_pub"
chmod 0600 "$XDG_CONFIG_HOME/mosquitto_sub" "$XDG_CONFIG_HOME/mosquitto_pub"

exec /docker-entrypoint.sh "$@"
