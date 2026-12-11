#!/usr/bin/env bash
set -o errexit

pip install -r requirements/prod.txt
python manage.py collectstatic --noinput
python manage.py migrate
python manage.py ensure_superuser
