"""Borrows a compiled extension from an installed Pillow.

FreeType and LittleCMS are C libraries and we ship no C. Pillow's wrappers for them only need the
image struct in `cstruct`, so when Pillow 13 is installed next to us its wrappers run on our
images as they are. Without it they are missing, just as in a Pillow built without the library.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import re
import sys


def _find(name: str) -> str | None:
    # By path, never `import PIL`: that name may be an alias of this package.
    for entry in sys.path:
        folder = os.path.join(entry or os.getcwd(), "PIL")
        try:
            with open(os.path.join(folder, "_version.py"), encoding="utf-8") as f:
                version = re.search(r"""^__version__ = ["'](\d+)\.""", f.read(), re.M)
        except OSError:
            continue
        if version is None or version[1] != "13":
            continue  # The struct layout differs between major versions.
        for suffix in importlib.machinery.EXTENSION_SUFFIXES:
            path = os.path.join(folder, name + suffix)
            if os.path.isfile(path):
                return path
    return None


def borrow(module: str) -> None:
    """Put Pillow's extension in the place of `module`, one of our stand-ins, while it imports."""
    path = _find(module.rpartition(".")[2])
    if path is None:
        # With this name set, `from . import x` reports what it does for a file that isn't there.
        raise ModuleNotFoundError(f"No module named {module!r}", name=module)
    loader = importlib.machinery.ExtensionFileLoader(module, path)
    spec = importlib.util.spec_from_file_location(module, path, loader=loader)
    ext = importlib.util.module_from_spec(spec)
    loader.exec_module(ext)
    sys.modules[module] = ext
