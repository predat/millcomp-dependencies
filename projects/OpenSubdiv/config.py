{
    # Pixar's subdivision library: what USD's imaging (hd, hdSt) requires (find_package(OpenSubdiv 3.6...<4)), for
    # millComp's Storm viewport (V3D 4). Linux only for now: USD's imaging is built there only (projects/USD).
    'version': '3.6.1',
    'url': 'https://github.com/PixarAnimationStudios/OpenSubdiv',
    'downloads': ['https://github.com/PixarAnimationStudios/OpenSubdiv/archive/refs/tags/v3_6_1.tar.gz'],
    'license': ['LICENSE.txt'],
    'platforms': ['linux'],
    'cmake': [
        # osdCPU and osdGPU (its GL evaluators: USD links osdGPU with its GPU support), nothing else: no examples,
        # tutorials, tests, docs; no OpenMP, TBB, CUDA, OpenCL, Ptex, GLFW, DirectX or Metal back ends.
        '-DNO_EXAMPLES=ON',
        '-DNO_TUTORIALS=ON',
        '-DNO_REGRESSION=ON',
        '-DNO_TESTS=ON',
        '-DNO_GLTESTS=ON',
        '-DNO_DOC=ON',
        '-DNO_OMP=ON',
        '-DNO_TBB=ON',
        '-DNO_CUDA=ON',
        '-DNO_OPENCL=ON',
        '-DNO_CLEW=ON',
        '-DNO_PTEX=ON',
        '-DNO_GLFW=ON',
        '-DNO_DX=ON',
        '-DNO_METAL=ON',
        '-DNO_MACOS_FRAMEWORK=ON',
    ],
    # New versions, within the series (updates.py). what USD 26.11 asks for
    'updates': [
        {
            'kind': 'git-tags',
            'repo': 'https://github.com/PixarAnimationStudios/OpenSubdiv',
            'tag': r'v(\d+)_(\d+)_(\d+)',
            'series': '3.6',
        }
    ],
}
