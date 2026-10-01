"""Explicit browser client for the read-only loopback camera service."""
import argparse
import webbrowser


def viewer_url(port=8081):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('viewer port must be 1..65535')
    return f'http://127.0.0.1:{port}/'


def main(argv=None, *, open_browser=webbrowser.open):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8081)
    args = parser.parse_args(argv)
    try:
        url = viewer_url(args.port)
    except ValueError:
        parser.error('viewer port must be 1..65535')
    return 0 if open_browser(url) else 1
