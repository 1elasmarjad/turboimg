import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
if os.environ.get("TI_FALLBACK"):
    import devfallback

    devfallback.install()
