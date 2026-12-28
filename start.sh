#!/bin/sh
# A host's disk usually belongs to root. Hand it to the app's own user, then run as that user.
set -e
if [ -n "$RAILWAY_PROJECT_ID" ]; then  # Railway sets this. Anything set by hand on the Variables tab wins over these
  [ -n "$RAILWAY_VOLUME_MOUNT_PATH" ] || echo "WARNING: no volume is attached, so all data is lost at every deploy. Attach one with the mount path /data."
  export REQUIRE_LOGIN="${REQUIRE_LOGIN:-true}" TRAIN_THREADS="${TRAIN_THREADS:-1}" MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
  export DATA_DIR="${DATA_DIR:-${RAILWAY_VOLUME_MOUNT_PATH:-/srv/data}}"
  export DATABASE_URL="${DATABASE_URL:-sqlite:///$DATA_DIR/fieldhouse.db}"
fi
D="${DATA_DIR:-/srv/data}"
mkdir -p "$D"
if [ "$(id -u)" = 0 ]; then
  chown -R app:app "$D"
  export HOME=/home/app
  exec setpriv --reuid=app --regid=app --init-groups "$@"
fi
exec "$@"
