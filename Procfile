release: DEBUG=False python manage.py migrate --noinput
web: gunicorn Bloodseream.wsgi --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-3} --access-logfile -
