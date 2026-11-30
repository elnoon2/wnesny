#!/bin/sh
# Creates or updates the database, loads the interest catalogue and the Cairo/Giza zones, optionally the demo data
# (WNESNY_DEMO=1), then runs the given command. Every step is safe to repeat on each start.
set -e
flask --app run db upgrade
flask --app run seed-interests
flask --app run load-zones
if [ "${WNESNY_DEMO:-0}" = "1" ]; then
    flask --app run seed-demo
fi
exec "$@"
