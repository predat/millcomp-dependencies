#!/usr/bin/env python3
"""Builds millComp's dependencies and packs them into one archive per platform, as GafferHQ/dependencies does.

Each project is projects/<Name>/config.py, a dictionary (the format is in README.md). Sources are checked against
lock.json. A project is rebuilt only when its digest changed (its config, its sources, its dependencies'), so a
build that stopped goes on where it was. Standard library only: it has to run before anything is installed.
"""

import argparse
import fnmatch
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text().strip()
LOCK = ROOT / "lock.json"
PLATFORMS = ("linux", "windows", "macos")
PLATFORM = {"win32": "windows", "darwin": "macos"}.get(
    sys.platform, "linux" if sys.platform.startswith("linux") else None
)
# Bump to rebuild everything: what build.py passes to every project changed.
DRIVER_REVISION = 2  # 2: -ffp-contract=off on every CMake project (FP_FLAGS)

# No FMA contraction in what the CMake projects compile (gcc defaults to -ffp-contract=fast, clang to on): millComp's
# GPU kernels and its tests match OpenImageIO's warp and convolve and oiiotool bit for bit as computed without
# contraction. On Linux it only held because x86-64's baseline has no FMA (a -march=x86-64-v3 build, as CachyOS's OIIO,
# moved 44 of millComp's tests by an ulp); arm64 always has it, and OIIO turns contraction off only for USE_SIMD=fma.
# MSVC's /fp:precise contracts nothing since Visual Studio 2022 (17.0).
FP_FLAGS = "-ffp-contract=off"

# Left out of the archive: not needed to build against the dependencies or to run them.
EXCLUDED = [
    ".stamps",
    ".stamps/*",
    "share/doc/*",
    "share/man/*",
    "doc/*",
    "man/*",
    "*/__pycache__/*",
    "tests/*",  # USD installs a test library (tests/lib/libexecTest.so) with its tests off
    "*.pdb",
    "python/lib/python3.*/test/*",
    "python/Lib/test/*",
    "qt/sbom/*",
    "qt/doc/*",
]

# What a Linux library of the archive may need from the system: the C and C++ runtimes, X11, which Qt needs too
# (Slang's libgfx links it), and OpenGL with USD's imaging. Qt's own libraries are not checked (they need X11, xcb, GL, as any Qt application does).
SYSTEM_LIBRARIES = [
    "ld-linux*",
    "libc.so*",
    "libm.so*",
    "libdl.so*",
    "libpthread.so*",
    "librt.so*",
    "libutil.so*",
    "libstdc++.so*",
    "libgcc_s.so*",
    "libX11.so*",
    # USD's imaging on OpenGL (millComp's Storm viewport): libGL, the driver's, and garch's X11 window system libraries.
    "libGL.so*",
    "libXext.so*",
    "libSM.so*",
    "libICE.so*",
]
# macOS: what a library of the archive may need from the system, and what it targets. Qt 6.12's binaries need 14.4.
MACOS_SYSTEM_PREFIXES = ("/usr/lib/", "/System/Library/")
MACOS_DEPLOYMENT_TARGET = "14.4"
MACOS_ARCHITECTURE = "arm64"
# Homebrew's prefixes, which the runners fill: nothing of the archive may come from there.
MACOS_IGNORED_PREFIXES = "/opt/homebrew;/usr/local"


def loadProjects():
    projects = {}
    for config in sorted((ROOT / "projects").glob("*/config.py")):
        project = eval(compile(config.read_text(), str(config), "eval"), {"__builtins__": {}})
        projects[config.parent.name] = project
    for name, project in projects.items():
        for dependency in [d for platform in PLATFORMS for d in field(project, "dependencies", platform)]:
            if dependency not in projects:
                sys.exit(f"{name}: unknown dependency {dependency}")
    return projects


def ordered(projects, wanted):
    """`wanted` and what it needs, dependencies first."""
    result, visiting = [], set()

    def visit(name):
        if name in result:
            return
        if name in visiting:
            sys.exit(f"cycle through {name}")
        visiting.add(name)
        for dependency in field(projects[name], "dependencies"):
            visit(dependency)
        result.append(name)

    for name in wanted:
        if name not in projects:
            sys.exit(f"unknown project {name}")
        visit(name)
    return result


def field(project, key, platform=PLATFORM):
    """A list field and its platform's additions (`key:windows`)."""
    return list(project.get(key, [])) + list(project.get(f"{key}:{platform}", []))


def lockEntry(lock, url):
    if url not in lock:
        sys.exit(f"{url} is not in lock.json: run build.py --update-lock")
    return lock[url]


def fetch(url, archives):
    file = archives / url.split("/")[-1].replace("%2B", "+")
    # The same file name for two projects' tags (v3.2.1.tar.gz): the URL's hash keeps them apart.
    file = archives / f"{hashlib.sha256(url.encode()).hexdigest()[:12]}-{file.name}"
    if not file.exists():
        archives.mkdir(parents=True, exist_ok=True)
        print(f"  downloading {url}", flush=True)
        partial = file.with_name(file.name + ".part")
        request = urllib.request.Request(url, headers={"User-Agent": "millcomp-dependencies-build"})
        with urllib.request.urlopen(request, timeout=300) as response, open(partial, "wb") as out:
            shutil.copyfileobj(response, out)
        partial.rename(file)
    return file


def sha256(file):
    digest = hashlib.sha256()
    with open(file, "rb") as data:
        for block in iter(lambda: data.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def extract(archive, destination):
    """Unpacks `archive` into `destination`, without its single top-level directory when it has one."""
    temporary = destination.with_name(destination.name + ".extract")
    shutil.rmtree(temporary, ignore_errors=True)
    temporary.mkdir(parents=True)
    if archive.name.endswith((".zip", ".conda", ".nupkg")):  # a conda package and a NuGet package are zips
        with zipfile.ZipFile(archive) as data:
            data.extractall(temporary)
    else:
        with tarfile.open(archive) as data:
            data.extractall(temporary, filter="tar")
    entries = list(temporary.iterdir())
    source = entries[0] if len(entries) == 1 and entries[0].is_dir() else temporary
    destination.mkdir(parents=True, exist_ok=True)
    merge(source, destination)
    shutil.rmtree(temporary)


def merge(source, destination):
    """Moves what `source` holds into `destination`, replacing what is there: a project rebuilt over its previous
    install (python/bin/pydoc3, a symlink, already there)."""
    for entry in source.iterdir():
        target = destination / entry.name
        if entry.is_dir() and not entry.is_symlink() and target.is_dir() and not target.is_symlink():
            merge(entry, target)
            continue
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        shutil.move(str(entry), str(target))


def projectFiles(name):
    """The hashes of what a project's directory holds: config.py, and the scripts it runs. config.py's is its content's,
    without `updates` (updates.py's) and comments: what changes no build rebuilds nothing."""
    directory = ROOT / "projects" / name
    result = {}
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path == directory / "config.py":
            project = eval(compile(path.read_text(), str(path), "eval"), {"__builtins__": {}})
            project.pop("updates", None)
            result["config.py"] = hashlib.sha256(json.dumps(project, sort_keys=True).encode()).hexdigest()
        else:
            result[path.relative_to(directory).as_posix()] = sha256(path)
    return result


def digests(projects, names, lock):
    result = {}
    for name in names:
        project = projects[name]
        content = {
            "driver": DRIVER_REVISION,
            "files": projectFiles(name),
            "sources": {url: lockEntry(lock, url) for url in field(project, "downloads")},
            "dependencies": {dependency: result[dependency] for dependency in field(project, "dependencies")},
        }
        result[name] = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    return result


def substitute(text, variables):
    return text.format(**variables)


def run(command, cwd, environment):
    print("  $ " + " ".join(str(part) for part in command), flush=True)
    subprocess.run([str(part) for part in command], cwd=cwd, env=environment, check=True)


def buildProject(name, project, buildDir, workDir, archives, lock, jobs):
    work = workDir / name
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    source = work / "source"
    python = buildDir / "python" / ("python.exe" if PLATFORM == "windows" else "bin/python3")
    variables = {
        "buildDir": buildDir.as_posix(),
        "work": work.as_posix(),
        "source": source.as_posix(),
        "python": python.as_posix(),
        "projectDir": (ROOT / "projects" / name).as_posix(),
        "jobs": jobs,
    }

    for url in field(project, "downloads"):
        file = fetch(url, archives)
        if sha256(file) != lockEntry(lock, url):
            file.unlink()
            sys.exit(f"{url}: the file does not match lock.json")
        destination = project.get("extractTo")
        extract(file, pathlib.Path(substitute(destination, variables)) if destination else source)

    # Changes to the sources, before building: [file, old, new], `old` found once in the file, or the build stops.
    for file, old, new in field(project, "edits"):
        path = source / file
        with open(path, encoding="utf-8", newline="") as data:
            text = data.read()
        if text.count(old) != 1:
            sys.exit(f"{name}: {file} holds {old!r} {text.count(old)} times, not once")
        with open(path, "w", encoding="utf-8", newline="") as data:
            data.write(text.replace(old, new))

    environment = dict(os.environ)
    environment["CMAKE_PREFIX_PATH"] = buildDir.as_posix()
    if PLATFORM == "windows":
        environment["PATH"] = os.pathsep.join(
            [str(buildDir / "bin"), str(buildDir / "lib"), str(buildDir / "python"), environment["PATH"]]
        )
    else:
        environment["PATH"] = os.pathsep.join(
            [str(buildDir / "bin"), str(buildDir / "python/bin"), environment["PATH"]]
        )
        environment["LD_LIBRARY_PATH"] = os.pathsep.join(
            [str(buildDir / "lib"), environment.get("LD_LIBRARY_PATH", "")]
        )
    if PLATFORM == "macos":
        environment["MACOSX_DEPLOYMENT_TARGET"] = MACOS_DEPLOYMENT_TARGET
        # pkg-config finds the archive's packages only, not Homebrew's.
        environment["PKG_CONFIG_LIBDIR"] = os.pathsep.join(
            [str(buildDir / "lib/pkgconfig"), str(buildDir / "share/pkgconfig")]
        )
    for key, value in project.get("environment", {}).items():
        environment[key] = substitute(value, variables)

    if any(key == "cmake" or key.startswith("cmake:") for key in project):
        cmakeSource = source / project.get("cmakeSource", ".")
        arguments = [
            "cmake",
            "-S",
            cmakeSource,
            "-B",
            work / "build",
            "-G",
            "Ninja",
            "-Wno-dev",
            "-DCMAKE_BUILD_TYPE=Release",
            f"-DCMAKE_INSTALL_PREFIX={variables['buildDir']}",
            f"-DCMAKE_PREFIX_PATH={variables['buildDir']}",
            "-DCMAKE_INSTALL_LIBDIR=lib",
            "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
            "-DBUILD_SHARED_LIBS=ON",
            f"-DPython_ROOT_DIR={(buildDir / 'python').as_posix()}",
            f"-DPython3_ROOT_DIR={(buildDir / 'python').as_posix()}",
            "-DPython_FIND_STRATEGY=LOCATION",
            "-DPython3_FIND_STRATEGY=LOCATION",
        ]
        if PLATFORM == "linux":
            arguments += [
                "-DCMAKE_INSTALL_RPATH=$ORIGIN/../lib",
                f"-DCMAKE_C_FLAGS=-fPIC {FP_FLAGS}",
                f"-DCMAKE_CXX_FLAGS=-fPIC {FP_FLAGS}",
            ]
        elif PLATFORM == "macos":
            arguments += [
                f"-DCMAKE_C_FLAGS={FP_FLAGS}",
                f"-DCMAKE_CXX_FLAGS={FP_FLAGS}",
                "-DCMAKE_INSTALL_RPATH=@loader_path/../lib",
                "-DCMAKE_INSTALL_NAME_DIR=@rpath",
                f"-DCMAKE_OSX_DEPLOYMENT_TARGET={MACOS_DEPLOYMENT_TARGET}",
                f"-DCMAKE_OSX_ARCHITECTURES={MACOS_ARCHITECTURE}",
                f"-DCMAKE_IGNORE_PREFIX_PATH={MACOS_IGNORED_PREFIXES}",
                "-DCMAKE_FIND_FRAMEWORK=LAST",
            ]
        arguments += [substitute(argument, variables) for argument in field(project, "cmake")]
        run(arguments, work, environment)
        run(["cmake", "--build", work / "build", "-j", jobs], work, environment)
        run(["cmake", "--install", work / "build"], work, environment)

    for command in field(project, "commands"):
        run([substitute(part, variables) for part in command], work, environment)
    for source_, destination in field(project, "moves"):
        target = pathlib.Path(substitute(destination, variables))
        shutil.rmtree(target, ignore_errors=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(substitute(source_, variables), str(target))

    licenses = buildDir / "licenses" / name
    licenses.mkdir(parents=True, exist_ok=True)
    for pattern in field(project, "license"):
        root = pathlib.Path(substitute(project.get("extractTo", "{source}"), variables))
        found = list(root.glob(pattern))
        if not found:
            sys.exit(f"{name}: no license file {pattern} in {root}")
        for file in found:
            shutil.copy(file, licenses / file.name)
    shutil.rmtree(work, ignore_errors=True)


def installed(buildDir):
    """What the install prefix holds, files and symlinks, but .stamps."""
    return {
        path.relative_to(buildDir).as_posix()
        for path in buildDir.rglob("*")
        if (path.is_file() or path.is_symlink()) and path.relative_to(buildDir).parts[0] != ".stamps"
    }


def uninstall(buildDir, name):
    """Removes what project `name` installed last time (.stamps/<name>.files), and the directories it leaves empty: an
    update leaves no file of the previous version (libvulkan.so.1.4.363 next to libvulkan.so.1.4.368)."""
    record = buildDir / ".stamps" / f"{name}.files"
    if not record.exists():
        return
    directories = set()
    for relative in record.read_text().splitlines():
        path = buildDir / relative
        if path.is_symlink() or path.is_file():
            path.unlink()
            directories.update(path.parents)
    for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
        if (
            directory != buildDir
            and buildDir in directory.parents
            and directory.is_dir()
            and not any(directory.iterdir())
        ):
            directory.rmdir()
    record.unlink()


def writeManifest(projects, names, lock, buildDir):
    manifest = {
        "version": VERSION,
        "platform": PLATFORM,
        "projects": {
            name: {
                "version": projects[name].get("version", ""),
                "url": projects[name].get("url", ""),
                "sources": {url: lock[url] for url in field(projects[name], "downloads")},
            }
            for name in names
        },
    }
    (buildDir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def binaries(buildDir):
    """The programs and libraries the projects built: ELF on Linux, Mach-O on macOS (64-bit or universal), not object
    files nor symlinks. qt/ and python/ are left out: they come built and relocatable from their own releases."""
    for path in sorted(buildDir.rglob("*")):
        relative = path.relative_to(buildDir).as_posix()
        if path.is_symlink() or not path.is_file() or relative.startswith(("qt/", "python/")):
            continue
        with open(path, "rb") as data:
            header = data.read(18)
        if PLATFORM == "linux":
            if header[:4] == b"\x7fELF" and len(header) == 18 and header[16] in (2, 3):  # a program or a library
                yield path
        elif header[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
            yield path


def rpaths(path):
    """The run paths a binary searches its libraries in: its ELF RUNPATH (or RPATH), its Mach-O LC_RPATHs."""
    if PLATFORM == "linux":
        result = subprocess.run(["readelf", "-d", str(path)], capture_output=True, text=True, check=False)
        for line in result.stdout.splitlines():
            if "(RUNPATH)" in line or "(RPATH)" in line:
                return [entry for entry in line.split("[", 1)[1].rsplit("]", 1)[0].split(":") if entry]
        return []
    result = subprocess.run(["otool", "-l", str(path)], capture_output=True, text=True, check=False)
    found, entries = False, []
    for line in result.stdout.splitlines():
        words = line.split()
        if words[:2] == ["cmd", "LC_RPATH"]:
            found = True
        elif found and words[:1] == ["path"]:
            entries.append(line.split("path", 1)[1].rsplit(" (offset", 1)[0].strip())
            found = False
    return entries


ORIGIN = {"linux": "$ORIGIN", "macos": "@loader_path"}


def runTool(command):
    """Runs a binary tool quietly, and shows what it said when it fails: the exit status alone tells nothing."""
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        sys.exit(f"{' '.join(command)} failed ({result.returncode}):\n{result.stdout}{result.stderr}")


def relocateRpaths(buildDir, prefix=None):
    """Makes every run path of the binaries relative to the binary ($ORIGIN, @loader_path): projects add their install
    prefix's lib as an absolute path (OIIO, OpenEXR, MaterialX, libjpeg-turbo; USD every directory it links from), which
    exists on the build machine only, and a library that then finds nothing there falls back on whatever the user's
    machine has. A path inside `prefix` (default: buildDir, where the files are) becomes relative; one outside it (the
    build machine's) goes; duplicates go. Linux needs patchelf; macOS's install_name_tool voids the signature, which
    strip() signs again. Running it again changes nothing."""
    prefix = (prefix or buildDir).as_posix().rstrip("/")
    origin = ORIGIN[PLATFORM]
    changed = 0
    for path in binaries(buildDir):
        before = rpaths(path)
        after = []
        for entry in before:
            if entry.startswith(("$ORIGIN", "@loader_path", "@executable_path")):
                parts = entry.split("/", 1)
                kept = parts[0] + ("/" + os.path.normpath(parts[1]) if len(parts) > 1 else "")
            elif entry == prefix or entry.startswith(prefix + "/"):
                target = (buildDir / entry[len(prefix) :].lstrip("/")).as_posix()
                relative = os.path.relpath(target, path.parent.as_posix()).replace(os.sep, "/")
                kept = origin if relative == "." else f"{origin}/{relative}"
            else:
                continue  # the build machine's, outside the archive
            kept = kept.removesuffix("/.")
            if kept not in after:
                after.append(kept)
        if after == before:
            continue
        mode = path.stat().st_mode
        path.chmod(mode | 0o200)  # some install read-only
        if PLATFORM == "linux":
            runTool(
                ["patchelf", "--set-rpath", ":".join(after), str(path)]
                if after
                else ["patchelf", "--remove-rpath", str(path)]
            )
        else:
            # Every path deleted, then the new ones added, in two steps: install_name_tool checks -add_rpath against
            # the run paths the file has before its -delete_rpath, so deleting and adding the same path in one command
            # fails ("would duplicate path"). A path can be there twice: delete until it is gone.
            for entry in dict.fromkeys(before):
                while entry in rpaths(path):
                    runTool(["install_name_tool", "-delete_rpath", entry, str(path)])
            if after:
                runTool(["install_name_tool"] + [arg for entry in after for arg in ("-add_rpath", entry)] + [str(path)])
        path.chmod(mode)
        changed += 1
    print(f"rpaths: {changed} files made relative")


def nonRelativeRpaths(buildDir, files):
    """What the audits refuse: a run path of `files` (binaries()) that is not relative to the binary, so leads to the
    build machine."""
    return [
        f"{file.relative_to(buildDir)} searches {entry}"
        for file in files
        for entry in rpaths(file)
        if not entry.startswith(("$ORIGIN", "@loader_path", "@executable_path"))
    ]


def auditLinux(buildDir):
    """Fails on a library that needs something neither in the archive nor in SYSTEM_LIBRARIES: a dependency that a
    project found on the build machine, and that a user of the archive does not have."""
    shipped, failures = set(), []
    files = []
    for path in list(buildDir.rglob("*.so*")) + list((buildDir / "bin").glob("*")):
        if path.is_file() and not path.is_symlink() or path.is_symlink() and path.exists():
            shipped.add(path.name)
            if path.is_file() and "/qt/" not in path.as_posix() and "/python/" not in path.as_posix():
                files.append(path)
    for file in files:
        result = subprocess.run(["readelf", "-d", str(file)], capture_output=True, text=True)
        for line in result.stdout.splitlines():
            if "(NEEDED)" not in line:
                continue
            needed = line.split("[")[1].split("]")[0]
            if needed not in shipped and not any(fnmatch.fnmatch(needed, pattern) for pattern in SYSTEM_LIBRARIES):
                failures.append(f"{file.relative_to(buildDir)} needs {needed}")
    failures += nonRelativeRpaths(buildDir, binaries(buildDir))
    if failures:
        sys.exit("libraries found on the build machine:\n  " + "\n  ".join(sorted(set(failures))))
    print(f"audit: {len(files)} files, nothing from the build machine")


def auditMacos(buildDir):
    """auditLinux's macOS twin: fails on a library that needs something neither in the archive nor in the system (one
    of Homebrew's, or one with its absolute build path as install name)."""
    shipped, files, failures = set(), [], []
    for path in buildDir.rglob("*"):
        if not path.is_file():  # a broken symlink, a directory
            continue
        if path.suffix in (".dylib", ".so") or path.parent == buildDir / "bin" or ".framework/" in path.as_posix():
            shipped.add(path.name)
            if path.suffix in (".dylib", ".so") or path.parent == buildDir / "bin":
                if "/qt/" not in path.as_posix() and "/python/" not in path.as_posix() and not path.is_symlink():
                    files.append(path)
    for file in files:
        result = subprocess.run(["otool", "-L", str(file)], capture_output=True, text=True)
        if result.returncode != 0 or "is not an object file" in result.stdout:
            continue  # a script in bin/
        for line in result.stdout.splitlines()[1:]:
            if line.rstrip().endswith(":"):
                continue  # "(architecture arm64):" of a universal file
            needed = line.strip().split(" (compatibility")[0]
            if needed.startswith(MACOS_SYSTEM_PREFIXES):
                continue
            if (
                needed.startswith(("@rpath/", "@loader_path/", "@executable_path/"))
                and pathlib.PurePosixPath(needed).name in shipped
            ):
                continue
            failures.append(f"{file.relative_to(buildDir)} needs {needed}")
    failures += nonRelativeRpaths(buildDir, binaries(buildDir))
    if failures:
        sys.exit("libraries found on the build machine:\n  " + "\n  ".join(sorted(set(failures))))
    print(f"audit: {len(files)} files, nothing from the build machine")


def strip(buildDir):
    """Strips the debug symbols from the libraries and programs the projects built, which they leave in (Release
    without them is RelWithDebInfo's job). They are a third of the archive and serve only a debugger. qt/ and python/
    come from builds stripped already (and numpy's wheel libraries, edited by patchelf, are better left alone).
    Windows keeps them apart, in the .pdb files the archive leaves out."""
    before = after = 0
    for path in binaries(buildDir):
        if PLATFORM == "linux":
            command = [["strip", "--strip-unneeded", str(path)]]
        else:
            # arm64 runs signed code only, and stripping (and relocateRpaths()) drops the signature
            command = [["strip", "-x", str(path)], ["codesign", "--force", "--sign", "-", str(path)]]
        size = path.stat().st_size
        mode = path.stat().st_mode
        path.chmod(mode | 0o200)  # some install read-only
        for step in command:
            subprocess.run(step, check=True, capture_output=True)
        path.chmod(mode)
        before += size
        after += path.stat().st_size
    print(f"strip: {before >> 20} MB -> {after >> 20} MB")


def relocate(buildDir):
    """Makes the CMake and pkg-config files relative to where they are: some record the install prefix as an absolute
    path (pxrConfig.cmake records Python's), which exists on the build machine only. Running it again changes nothing."""
    prefix = re.compile(re.escape(buildDir.as_posix()), re.IGNORECASE if PLATFORM == "windows" else 0)
    changed = []
    for path in sorted(list(buildDir.rglob("*.cmake")) + list(buildDir.rglob("*.pc"))):
        if path.is_symlink() or not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", "surrogateescape")
        if not prefix.search(text):
            continue
        relative = os.path.relpath(buildDir, path.parent).replace(os.sep, "/")
        if path.suffix == ".pc":
            here = f"${{pcfiledir}}/{relative}"
        else:
            here = f"${{CMAKE_CURRENT_LIST_DIR}}/{relative}"
            # A bracket argument, [[...]], expands no variable: make those that hold the prefix quoted arguments.
            text = re.sub(
                r"\[\[([^\]\"]*)\]\]",
                lambda match: f'"{match.group(1)}"' if prefix.search(match.group(1)) else match.group(0),
                text,
            )
        text = prefix.sub(lambda match: here, text)
        path.write_bytes(text.encode("utf-8", "surrogateescape"))
        changed.append(path.relative_to(buildDir).as_posix())
    print(f"relocate: {len(changed)} files" + "".join(f"\n  {name}" for name in changed))


def package(buildDir, output):
    excluded = lambda relative: any(fnmatch.fnmatch(relative, pattern) for pattern in EXCLUDED)
    top = f"millcompDependencies-{VERSION}-{PLATFORM}"
    output.mkdir(parents=True, exist_ok=True)
    files = []
    for directory, subdirectories, names in os.walk(buildDir):
        for name in names + [d for d in subdirectories if (pathlib.Path(directory) / d).is_symlink()]:
            path = pathlib.Path(directory) / name
            relative = path.relative_to(buildDir).as_posix()
            if not excluded(relative):
                files.append((path, f"{top}/{relative}"))
    if PLATFORM == "windows":
        archive = output / f"{top}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as data:
            for path, name in files:
                data.write(path, name)
    else:
        # xz: a third smaller than gzip. Through xz's own program when there is one, which uses every core.
        archive = output / f"{top}.tar.xz"
        xz = shutil.which("xz")
        if xz:
            with open(archive, "wb") as target:
                process = subprocess.Popen([xz, "-6", "-T0", "-c"], stdin=subprocess.PIPE, stdout=target)
                with tarfile.open(fileobj=process.stdin, mode="w|") as data:
                    for path, name in files:
                        data.add(path, name, recursive=False)
                process.stdin.close()
                if process.wait():
                    sys.exit(f"xz failed: {process.returncode}")
        else:
            with tarfile.open(archive, "w:xz", preset=6) as data:
                for path, name in files:
                    data.add(path, name, recursive=False)
    (output / f"{archive.name}.sha256").write_text(f"{sha256(archive)}  {archive.name}\n")
    print(f"{archive}: {archive.stat().st_size >> 20} MB, {len(files)} files")
    return archive


def updateLock(projects, archives):
    lock = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    wanted = set()
    for project in projects.values():
        for platform in PLATFORMS:
            wanted.update(field(project, "downloads", platform))
    for url in sorted(wanted):
        if url not in lock:
            lock[url] = sha256(fetch(url, archives))
    lock = {url: lock[url] for url in sorted(wanted)}
    LOCK.write_text(json.dumps(lock, indent=2) + "\n")
    print(f"lock.json: {len(lock)} sources")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", nargs="*", help="only these projects and what they need; default: all")
    parser.add_argument("--build-dir", default="build/install", help="the install prefix, what gets packed")
    parser.add_argument("--work-dir", default="build/work", help="sources and objects; keep it short on Windows")
    parser.add_argument("--archives", default="build/archives", help="the downloaded sources")
    parser.add_argument("--output", default="build/package", help="where the archive goes")
    parser.add_argument("--jobs", type=int, default=os.cpu_count(), help="parallel compile jobs of a project")
    parser.add_argument("--package", action="store_true", help="pack the archive once built")
    parser.add_argument(
        "--update-lock", action="store_true", help="download what lock.json misses, record its hash, and stop"
    )
    arguments = parser.parse_args()

    if not PLATFORM:
        sys.exit(f"{sys.platform}: only {', '.join(PLATFORMS)} are supported")
    projects = loadProjects()
    archives = pathlib.Path(arguments.archives).resolve()
    if arguments.update_lock:
        updateLock(projects, archives)
        return
    lock = json.loads(LOCK.read_text())
    buildDir = pathlib.Path(arguments.build_dir).resolve()
    workDir = pathlib.Path(arguments.work_dir).resolve()
    stamps = buildDir / ".stamps"
    stamps.mkdir(parents=True, exist_ok=True)

    names = ordered(projects, arguments.projects or sorted(projects))
    # On this platform only: a `platforms` list leaves a project out, and those that need it must say so too.
    names = [name for name in names if PLATFORM in projects[name].get("platforms", [PLATFORM])]
    current = digests(projects, names, lock)
    # A project no longer built here (removed, or not for this platform): its files go.
    for record in stamps.glob("*.files"):
        if record.stem not in names:
            print(f"removing {record.stem}", flush=True)
            uninstall(buildDir, record.stem)
            (stamps / record.stem).unlink(missing_ok=True)
    for index, name in enumerate(names):
        stamp = stamps / name
        if stamp.exists() and stamp.read_text() == current[name]:
            print(f"[{index + 1}/{len(names)}] {name}: up to date", flush=True)
            continue
        print(f"[{index + 1}/{len(names)}] {name} {projects[name].get('version', '')}", flush=True)
        stamp.unlink(missing_ok=True)
        uninstall(buildDir, name)
        before = installed(buildDir)
        buildProject(name, projects[name], buildDir, workDir, archives, lock, arguments.jobs)
        (stamps / f"{name}.files").write_text("".join(f"{path}\n" for path in sorted(installed(buildDir) - before)))
        stamp.write_text(current[name])

    if arguments.package:
        writeManifest(projects, names, lock, buildDir)
        if PLATFORM != "windows":
            relocateRpaths(buildDir)
        if PLATFORM == "linux":
            auditLinux(buildDir)
        elif PLATFORM == "macos":
            auditMacos(buildDir)
        if PLATFORM != "windows":
            strip(buildDir)
        relocate(buildDir)
        package(buildDir, pathlib.Path(arguments.output).resolve())


if __name__ == "__main__":
    main()
