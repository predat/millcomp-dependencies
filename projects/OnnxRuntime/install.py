"""Copies ONNX Runtime's NuGet package into the prefix: the C headers into include/onnxruntime (millComp's find_path
looks there), this platform's libraries into lib (bin for Windows' DLLs, lib for their import libraries). Standard
library only."""

import argparse
import os
import pathlib
import platform
import shutil
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--source", required=True)
parser.add_argument("--prefix", required=True)
arguments = parser.parse_args()
source = pathlib.Path(arguments.source)
prefix = pathlib.Path(arguments.prefix)

runtime = {"linux": "linux-x64", "win32": "win-x64", "darwin": "osx-arm64"}[sys.platform]
native = source / "runtimes" / runtime / "native"
if sys.platform == "darwin" and platform.machine() != "arm64":
    sys.exit("OnnxRuntime: the package has macOS arm64 only")

include = prefix / "include" / "onnxruntime"
include.mkdir(parents=True, exist_ok=True)
for header in (source / "build" / "native" / "include").iterdir():
    shutil.copy(header, include / header.name)

lib = prefix / "lib"
lib.mkdir(parents=True, exist_ok=True)
if sys.platform == "win32":
    (prefix / "bin").mkdir(parents=True, exist_ok=True)
    for name in ("onnxruntime.dll", "onnxruntime_providers_shared.dll"):
        shutil.copy(native / name, prefix / "bin" / name)
    for name in ("onnxruntime.lib", "onnxruntime_providers_shared.lib"):
        shutil.copy(native / name, lib / name)
else:
    # The file under the name it calls itself (Linux's SONAME libonnxruntime.so.1, macOS's install name
    # @rpath/libonnxruntime.1.dylib), the unversioned name a link to it (what -lonnxruntime finds).
    library, versioned = (
        ("libonnxruntime.dylib", "libonnxruntime.1.dylib")
        if sys.platform == "darwin"
        else ("libonnxruntime.so", "libonnxruntime.so.1")
    )
    shutil.copy(native / library, lib / versioned)
    link = lib / library
    if link.is_symlink() or link.exists():
        link.unlink()
    os.symlink(versioned, link)
    if sys.platform == "linux":
        shutil.copy(native / "libonnxruntime_providers_shared.so", lib / "libonnxruntime_providers_shared.so")
