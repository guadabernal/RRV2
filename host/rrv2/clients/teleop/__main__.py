"""Launch: python -m rrv2.clients.teleop --port 8765."""
import argparse
import os
from rrv2.api.remote import Endpoint


def main(argv=None):
    parser = argparse.ArgumentParser(description='Standalone authenticated RRV2 arrow-key teleop')
    parser.add_argument('--port', type=int, default=8765, help='loopback fleet API port (default: 8765)')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('port must be 1..65535')
    credential = os.environ.get('RRV2_CLIENT_TOKEN', '')
    if not 32 <= len(credential) <= 256 or not credential.isascii():
        parser.error('set RRV2_CLIENT_TOKEN to the separately provisioned API credential')
    from .window import launch
    try:
        launch(Endpoint('rrv2-json', f'127.0.0.1:{args.port}'), credential)
    except ImportError:
        parser.exit(1, 'Teleop requires Python 3.12 with Tk 8.6 or later.\n')


if __name__ == '__main__':
    main()
