"""Loaded by every pytest process, xdist workers included, before any test imports PIL."""
import os
import sys

if not os.environ.get("TI_REAL") and "PIL" not in sys.modules:
    from run_pillow_suite import alias_pil

    alias_pil()
    if os.environ.get("TI_FALLBACK"):
        import devfallback

        devfallback.install()


only_known_failures = False


def pytest_terminal_summary(terminalreporter, exitstatus):
    global only_known_failures
    failed = {r.nodeid for kind in ("failed", "error") for r in terminalreporter.stats.get(kind, [])}
    if not failed or os.environ.get("TI_REAL"):
        return
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pillow_known_failures.txt")) as f:
        known = {line.strip() for line in f if line.startswith("Tests/")}
    new = sorted(failed - known)
    terminalreporter.write_line(f"{len(failed) - len(new)} known failures" + "".join(f"\nNEW: {n}" for n in new))
    only_known_failures = exitstatus == 1 and not new
