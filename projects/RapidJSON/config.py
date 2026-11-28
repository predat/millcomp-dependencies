{
    # Header only: OpenTimelineIO's JSON reader and writer, built against it (OTIO_FIND_RAPIDJSON). The commit
    # OpenTimelineIO 0.18.1's submodule pins (RapidJSON has had no release since 1.1.0, 2016, which OTIO does not use).
    'version': '1.1.0-24b5e7a',
    'url': 'https://github.com/Tencent/rapidjson',
    'downloads': ['https://github.com/Tencent/rapidjson/archive/24b5e7a8b27f42fa16b96fc70aade9106cf7102f.tar.gz'],
    'license': ['license.txt'],
    'cmake': [
        '-DRAPIDJSON_BUILD_DOC=OFF',
        '-DRAPIDJSON_BUILD_EXAMPLES=OFF',
        '-DRAPIDJSON_BUILD_TESTS=OFF',
        '-DRAPIDJSON_BUILD_THIRDPARTY_GTEST=OFF',
    ],
}
