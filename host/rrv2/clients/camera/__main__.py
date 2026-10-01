"""Run explicitly with python -m rrv2.clients.camera; imports open no browser."""
from .viewer import main

if __name__ == '__main__':
    raise SystemExit(main())
