"""Cross-platform foreground WSGI entry point (Windows/Linux: Waitress)."""
import argparse
import os


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9004)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    from app import create_app
    from waitress import serve
    serve(create_app(), host=args.host, port=args.port, threads=args.threads,
          max_request_body_size=16 * 1024 * 1024, channel_timeout=60)


if __name__ == "__main__":
    main()
