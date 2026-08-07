#!/bin/sh
set -e

# docker-compose bind-mounts the source tree over /app at runtime, which
# hides anything collectstatic wrote during the image build — so it has to
# run here, against the live mounted filesystem, not just in the Dockerfile.
python manage.py collectstatic --noinput

# Restarting the container was previously assumed to pick up new migrations
# too, but it doesn't — a merge that added a migration (accounts.0002) left
# the live DB schema stale until someone ran `migrate` by hand. Run it here
# so every container start is guaranteed consistent with the checked-out code.
python manage.py migrate --noinput

exec "$@"
