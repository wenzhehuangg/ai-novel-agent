"""Uvicorn worker with a shutdown pipe for the development supervisor."""

import sys
from threading import Thread

import uvicorn


def main():
    server = uvicorn.Server(uvicorn.Config('backend.main:app', host='127.0.0.1',
                                           port=int(sys.argv[1]), access_log=False,
                                           timeout_graceful_shutdown=3, use_colors=False))

    def wait_for_shutdown():
        # A signal from the supervisor (or a closed pipe) lets ASGI tasks shut down cleanly.
        sys.stdin.readline()
        server.should_exit = True

    Thread(target=wait_for_shutdown, daemon=True).start()
    server.run()
    return 0 if server.started else 1


if __name__ == '__main__':
    raise SystemExit(main())
