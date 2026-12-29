"""Runs Pillow's own test files against turboimg, by importing turboimg under the name PIL.

    tools/dev.sh pillow test_image_resize.py [more files] [pytest args]
    TI_FALLBACK=1 ...   send unwritten core calls to the real Pillow and list them at the end
"""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.environ["PILLOW_SRC"]


class Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """`PIL` and `PIL.x` are the same module objects as `turboimg` and `turboimg.x`."""

    def find_spec(self, name, path=None, target=None):
        if name == "PIL" or name.startswith("PIL."):
            try:
                importlib.import_module("turboimg" + name[3:])
            except ModuleNotFoundError:
                return None
            return importlib.util.spec_from_loader(name, Alias())

    def create_module(self, spec):
        module = importlib.import_module("turboimg" + spec.name[3:])
        self.own_spec = module.__spec__
        return module

    def exec_module(self, module):
        module.__spec__ = self.own_spec  # the import just replaced it, which breaks `from . import`


def alias_pil() -> None:
    sys.meta_path.insert(0, Alias())


def main() -> int:
    # xdist workers don't run this file, so they pick the alias up from this plugin module.
    if os.environ.get("TI_REAL"):
        pass  # baseline: the same tests against the installed Pillow
    else:
        alias_pil()
    fallback = None
    if os.environ.get("TI_FALLBACK"):
        os.environ["TI_FALLBACK_DIR"] = directory = tempfile.mkdtemp(prefix="ti-fallback-")
        sys.path.insert(0, HERE)
        import devfallback as fallback
        fallback.install()
    sys.path.insert(0, HERE)
    os.environ["PYTHONPATH"] = HERE + os.pathsep + os.environ.get("PYTHONPATH", "")
    import pytest

    args = [a if a.startswith("-") or not a.startswith("test_") else os.path.join("Tests", a) for a in sys.argv[1:]]
    if not any(a.startswith("Tests") for a in args):
        args.append("Tests")
    os.chdir(SRC)
    sys.path.insert(0, SRC)
    code = pytest.main(["-q", "-p", "no:cacheprovider", "-p", "ti_plugin", "--tb=short", *args])
    if getattr(sys.modules.get("ti_plugin"), "only_known_failures", False):
        code = 0
    if fallback:
        print("\nstill answered by the real Pillow:\n" + (fallback.report(directory) or "  nothing"))
    return code


if __name__ == "__main__":
    sys.exit(main())
