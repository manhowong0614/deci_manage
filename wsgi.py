import os

bind = os.getenv('DECI_BIND', '127.0.0.1:9004')
workers = int(os.getenv('WEB_CONCURRENCY', '2'))
worker_class = 'gthread'
threads = int(os.getenv('WEB_THREADS', '4'))
timeout = 60
accesslog = '-'
errorlog = '-'
access_log_format = '%(h)s %(m)s %(U)s %(s)s %(L)s'


def on_starting(server):
    from deci.teaching_release import check_startup
    from ext import db

    app = server.app.wsgi()
    check_startup(app)
    # Workers must not inherit a live MySQL connection across fork.
    with app.app_context():
        db.engine.dispose()
