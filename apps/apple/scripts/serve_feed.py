#!/usr/bin/env python3
"""Serve one folder (an appcast and its zips) on 127.0.0.1 for the hands-on update test. serve-test-feed.sh runs this.

    serve_feed.py DIR [--port N]      N=0 (the default) picks a free port; the first line printed is the address.

It listens on 127.0.0.1 only, answers GET and HEAD only, never lists a folder, and refuses any path that leaves DIR (including
through a link). Standard library only."""

import argparse
import http.server
import os
import sys
from pathlib import Path


def make_handler(root: Path):
    root = root.resolve()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(root), **kw)

        def translate_path(self, path):
            target = super().translate_path(path)
            real = os.path.realpath(target)
            if real != str(root) and not real.startswith(str(root) + os.sep):
                return os.path.join(str(root), ".midstory-no-such-file")  # a name that is not there: the base class answers 404
            return target

        def list_directory(self, path):
            self.send_error(404, "No listing")
            return None

        def log_message(self, fmt, *args):
            sys.stderr.write("serve-test-feed: " + fmt % args + "\n")

    return Handler


def make_server(root: Path, port: int = 0) -> http.server.ThreadingHTTPServer:
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), make_handler(root))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dir", type=Path)
    p.add_argument("--port", type=int, default=0)
    args = p.parse_args(argv)
    if not args.dir.is_dir():
        print("serve-test-feed: %s is not a folder" % args.dir, file=sys.stderr)
        return 1
    if not 0 <= args.port <= 65535:
        print("serve-test-feed: the port must be 0 to 65535", file=sys.stderr)
        return 1
    server = make_server(args.dir, args.port)
    print("http://127.0.0.1:%d/" % server.server_address[1], flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
