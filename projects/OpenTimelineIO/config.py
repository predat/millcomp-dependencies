{
    # OpenTimelineIO's C++ core (opentime, opentimelineio): millComp's .otio import and export (src/otio, its
    # docs/otio.md D11). No Python, no command-line tools.
    'version': '0.18.1',
    'url': 'https://github.com/AcademySoftwareFoundation/OpenTimelineIO',
    'downloads': ['https://github.com/AcademySoftwareFoundation/OpenTimelineIO/archive/refs/tags/v0.18.1.tar.gz'],
    'license': ['LICENSE.txt'],
    'dependencies': ['Imath', 'RapidJSON'],
    # Its submodule check wants pybind11 non-empty even without Python; a release tarball has the submodules empty.
    'edits': [['src/deps/CMakeLists.txt', 'set(DEPS_SUBMODULES pybind11)', 'set(DEPS_SUBMODULES)']],
    'cmake': [
        # Static and position-independent: it goes into libmillcomp, so no run path and no second copy of its symbols.
        '-DOTIO_SHARED_LIBS=OFF',
        '-DCMAKE_POSITION_INDEPENDENT_CODE=ON',
        # The archive's Imath and RapidJSON, never its own copies (OTIO_DEPENDENCIES_INSTALL would install Imath again).
        '-DOTIO_FIND_IMATH=ON',
        '-DOTIO_FIND_RAPIDJSON=ON',
        '-DOTIO_DEPENDENCIES_INSTALL=OFF',
        '-DOTIO_PYTHON_INSTALL=OFF',
        '-DOTIO_INSTALL_PYTHON_MODULES=OFF',
        '-DOTIO_INSTALL_COMMANDLINE_TOOLS=OFF',
        '-DOTIO_AUTOMATIC_SUBMODULES=OFF',
        '-DBUILD_TESTING=OFF',
    ],
    # New versions, within the series (updates.py)
    'updates': [
        {
            'kind': 'git-tags',
            'repo': 'https://github.com/AcademySoftwareFoundation/OpenTimelineIO',
            'tag': r'v(\d+)\.(\d+)\.(\d+)',
            'series': '0.18',
        }
    ],
}
