"""Builds the turboimg wheel (PEP 517) from the standard library alone.

`pip wheel bindings/python` compiles the engine when it isn't there yet, then packs the package.
The library speaks plain C and the connector uses the stable ABI, so one wheel per platform
serves every Python from 3.11 on.
"""
from __future__ import annotations

import base64
import hashlib
import os
import platform
import re
import subprocess
import sys
import sysconfig
import tomllib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BINARIES = {
    "win32": ("turboimg.dll", "_connector.pyd"),
    "darwin": ("libturboimg.dylib", "_connector.abi3.so"),
}.get(sys.platform, ("libturboimg.so", "_connector.abi3.so"))


def _tag() -> str:
    tag = os.environ.get("TURBOIMG_PLATFORM_TAG")
    if not tag:
        tag = sysconfig.get_platform()
        if tag.startswith("linux") and platform.libc_ver()[0] == "glibc":
            # The newest symbol version either binary asks for is the oldest glibc it runs on.
            symbols = b"".join((HERE / "turboimg" / b).read_bytes() for b in BINARIES)
            needs = max(int(v) for v in re.findall(rb"GLIBC_2\.(\d+)", symbols))
            tag = f"manylinux_2_{needs}_{platform.machine()}"
    return "py3-none-" + tag.replace("-", "_").replace(".", "_")


def _build_engine() -> None:
    if sys.platform == "win32":
        cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools/windows/build.ps1")]
    else:
        cmd = ["bash", str(ROOT / "tools/dev.sh"), "build"]
    subprocess.check_call(cmd, cwd=ROOT)


# Whose licence texts go in the wheel: everyone THIRD_PARTY.md names, except for core/sharp, which this engine leaves out.
LICENCES = ("blood", "ijg", "libjpeg-turbo", "libtiff", "libwebp", "libwebp-patents", "mozjpeg", "openjpeg", "pillow", "zlib")


def _metadata() -> tuple[str, str, list]:
    project = tomllib.loads((HERE / "pyproject.toml").read_text("utf-8"))["project"]
    notices = [ROOT / "LICENSE", *(ROOT / f"licenses/{name}.txt" for name in LICENCES)]
    lines = [
        "Metadata-Version: 2.4", f"Name: {project['name']}", f"Version: {project['version']}",
        f"Summary: {project['description']}", f"Requires-Python: {project['requires-python']}",
        f"License-Expression: {project['license']}",
        f"Keywords: {','.join(project['keywords'])}", *(f"Project-URL: {k}, {u}" for k, u in project["urls"].items()),
        *(f"Classifier: {c}" for c in project["classifiers"]), *(f"License-File: {p.name}" for p in notices),
        "Description-Content-Type: text/markdown", "",
        (HERE / project["readme"]).read_text("utf-8"),
    ]
    return project["name"], project["version"], ["\n".join(lines), *notices]


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None) -> str:
    package = HERE / "turboimg"
    if os.environ.get("TURBOIMG_REBUILD") or not all((package / b).exists() for b in (*BINARIES, "_abi.py")):
        _build_engine()
    name, version, (metadata, *notices) = _metadata()
    info, tag = f"{name}-{version}.dist-info", _tag()
    files = {p.relative_to(HERE).as_posix(): p.read_bytes() for p in sorted(package.rglob("*"))
             if p.suffix in (".py", ".pyi", ".typed") or p.name in BINARIES}
    files |= {f"{info}/licenses/{p.name}": p.read_bytes() for p in notices}
    files[f"{info}/METADATA"] = metadata.encode()
    files[f"{info}/WHEEL"] = f"Wheel-Version: 1.0\nGenerator: turboimg\nRoot-Is-Purelib: false\nTag: {tag}\n".encode()
    rows = [f"{p},sha256={base64.urlsafe_b64encode(hashlib.sha256(d).digest()).rstrip(b'=').decode()},{len(d)}"
            for p, d in files.items()]
    files[f"{info}/RECORD"] = "\n".join([*rows, f"{info}/RECORD,,", ""]).encode()
    out = f"{name}-{version}-{tag}.whl"
    with zipfile.ZipFile(Path(wheel_directory) / out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path, data in files.items():
            entry = zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0))  # the same input gives the same wheel
            entry.external_attr = (0o755 if path.endswith((".so", ".dylib", ".dll", ".pyd")) else 0o644) << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(entry, data)
    return out


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build/dist")
    target.mkdir(parents=True, exist_ok=True)
    print(target / build_wheel(target))
