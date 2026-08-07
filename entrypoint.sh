#!/bin/sh
set -e

# docker-compose bind-mounts the source tree over /app at runtime, which
# hides anything collectstatic wrote during the image build — so it has to
# run here, against the live mounted filesystem, not just in the Dockerfile.
python manage.py collectstatic --noinput

exec "$@"
