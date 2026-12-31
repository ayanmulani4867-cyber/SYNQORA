"""Production Gunicorn WSGI configuration for CodeZero Flask API."""

bind = "127.0.0.1:5000"
workers = 2
threads = 4
worker_class = "gthread"
timeout = 30
graceful_timeout = 20
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = "info"
# Never enable debug or reload in production.
reload = False
