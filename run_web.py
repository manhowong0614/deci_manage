"""Cross-platform foreground WSGI entry point (Windows/Linux: Waitress)."""
import argparse
import os


def daily_worker(app, stop, prepare=False, settle=True):
    """Local, opt-in counterparts to the two independent Linux timers."""
    from datetime import timedelta
    from deci import daily_rules
    from deci.daily_content import prepare_issue
    from deci.daily_settlement import finalize
    from ext import db

    prepared = None
    while not stop.is_set():
        with app.app_context():
            today = daily_rules.day_at(daily_rules.now_ms())
            if prepare and prepared != today:
                try:
                    issue = prepare_issue()
                    prepared = daily_rules.parse_day(issue["day"])
                    app.logger.info("Daily contest prepared %s", issue)
                except Exception as error:
                    db.session.rollback()
                    app.logger.error("Daily preparation retry pending: %s", type(error).__name__)
            if settle and not stop.is_set():
                try:
                    finalize(today - timedelta(days=1))
                except Exception as error:
                    db.session.rollback()
                    app.logger.error("Daily settlement retry pending: %s", type(error).__name__)
        midnight = daily_rules.midnight(today + timedelta(days=1))
        stop.wait(max(0, min(60, (midnight - daily_rules.now_ms()) / 1000)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9004)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--prepare-daily", action="store_true",
                        help="Prepare only today's daily contest at startup and at Shanghai midnight.")
    parser.add_argument("--settle-daily", action="store_true",
                        help="Run daily contest settlement every minute on this server.")
    args = parser.parse_args()
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    from app import create_app
    from threading import Event, Thread
    from waitress import serve
    from deci.teaching_release import check_startup
    app = create_app()
    check_startup(app)
    stop = Event()
    worker = None
    if args.settle_daily or args.prepare_daily:
        worker = Thread(target=daily_worker, args=(app, stop, args.prepare_daily, args.settle_daily),
                        name="deci-daily-worker", daemon=True)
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
