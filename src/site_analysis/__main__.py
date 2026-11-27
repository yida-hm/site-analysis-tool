import sys

from .server import main

main(open_browser="--no-browser" not in sys.argv)
