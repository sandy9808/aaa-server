#!/bin/sh
set -eu
# Debian package uses /etc/freeradius/3.0; chart mounts use /etc/freeradius/
for item in mods-available mods-enabled mods-config sites-enabled sites-available clients.conf radiusd.conf; do
  if [ -e "/etc/freeradius/${item}" ] && [ ! -e "/etc/freeradius/3.0/${item}" ]; then
    case "${item}" in
      *.conf)
        cp "/etc/freeradius/${item}" "/etc/freeradius/3.0/${item}"
        ;;
      *)
        rm -rf "/etc/freeradius/3.0/${item}"
        cp -a "/etc/freeradius/${item}" "/etc/freeradius/3.0/${item}"
        ;;
    esac
  fi
done
if [ -e /etc/freeradius/sites-enabled/default ] && [ ! -e /etc/freeradius/3.0/sites-enabled/default ]; then
  cp /etc/freeradius/sites-enabled/default /etc/freeradius/3.0/sites-enabled/default
fi
if [ -e /etc/freeradius/mods-config/kafka/messages.conf ] && [ ! -e /etc/freeradius/3.0/mods-config/kafka/messages.conf ]; then
  mkdir -p /etc/freeradius/3.0/mods-config/kafka
  cp /etc/freeradius/mods-config/kafka/messages.conf /etc/freeradius/3.0/mods-config/kafka/messages.conf
fi
exec freeradius "$@"