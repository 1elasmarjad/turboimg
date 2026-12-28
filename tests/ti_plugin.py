"""Loaded by every pytest process, xdist workers included, before any test imports PIL."""
import os
import sys

if not os.environ.get("TI_REAL") and "PIL" not in sys.modules:
    from run_pillow_suite import alias_pil

    alias_pil()
    if os.environ.get("TI_FALLBACK"):
        import devfallback

        devfallback.install()
