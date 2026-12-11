"""Cross-platform foreground WSGI entry point (Windows/Linux: Waitress)."""
import argparse
import os


def daily_worker(app, stop):
    """Run the same idempotent settlement as the Linux timer on this local process."""
    from datetime import timedelta
    from deci import daily_rules
    from deci.daily_settlement import finalize
    from ext import db

    while not stop.is_set():
        with app.app_context():
            try:
                yesterday = daily_rules.day_at(daily_rules.now_ms()) - timedelta(days=1)
                finalize(yesterday)
            except Exception as error:
                db.session.rollback()
                app.logger.error("Daily settlement retry pending: %s", type(error).__name__)
        stop.wait(60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9004)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--settle-daily", action="store_true",
                        help="Run daily contest settlement every minute on this server.")
    args = parser.parse_args()
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    from app import create_app
    from threading import Event, Thread
    from waitress import serve
    app = create_app()
    stop = Event()
    worker = None
    if args.settle_daily:
        worker = Thread(target=daily_worker, args=(app, stop), name="deci-daily-worker", daemon=True)
        worker.start()
    try:
        serve(app, host=args.host, port=args.port, threads=args.threads,
              max_request_body_size=16 * 1024 * 1024, channel_timeout=60)
    finally:
        stop.set()
        if worker:
            worker.join(timeout=5)


if __name__ == "__main__":
    main()
