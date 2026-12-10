#!/usr/bin/env bash
set -e

echo "Applying database migrations..."
flask db upgrade

echo "Starting Gunicorn server..."
exec gunicorn --bind 0.0.0.0:8080 --workers 2 --threads 4 views:app
