#!/bin/sh
# Cree les comptes du broker (mot de passe demande a chaque compte).
# Usage : sudo sh creer_comptes.sh
set -e
mosquitto_passwd -c /etc/mosquitto/passwd python_app
mosquitto_passwd /etc/mosquitto/passwd wokwi
for t in T001 T002 T003 T004; do
  mosquitto_passwd /etc/mosquitto/passwd "$t"
done
