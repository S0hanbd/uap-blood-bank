FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    DEBUG=False

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# collectstatic needs a key at build time only; the real one comes from the runtime environment.
RUN DEBUG=False SECRET_KEY=build-only SQLITE_PATH=/tmp/build.sqlite3 EMAIL_HOST=build-only CONTACT_EMAIL=build@example.com python manage.py collectstatic --noinput

RUN useradd --create-home app && mkdir -p /app/data && chown -R app /app
USER app

EXPOSE 8000
CMD python manage.py migrate --noinput && \
    python manage.py clearsessions && \
    gunicorn Bloodseream.wsgi --bind 0.0.0.0:${PORT} --workers ${WEB_CONCURRENCY:-3} --access-logfile -
