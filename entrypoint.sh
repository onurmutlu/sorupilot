#!/bin/sh
# Volumes are mounted owned by root (e.g. on Railway). Hand the data folder to the app user, then drop root.
set -e
if [ "$(id -u)" = "0" ]; then
    chown -R pilot:pilot /srv/data
    export HOME=/home/pilot
    exec setpriv --reuid=pilot --regid=pilot --init-groups "$@"
fi
exec "$@"
