{
    # Microsoft's ONNX Runtime, prebuilt: millComp's Inference node (src/onnx). NuGet's Microsoft.ML.OnnxRuntime holds
    # the three platforms' libraries (linux-x64, win-x64, osx-arm64) and the C headers. The CPU build: the GPU package's
    # CUDA provider links CUDA's libraries, which the audit refuses (a studio sets its own GPU build: onnxruntime_ROOT).
    'version': '1.32.0',
    'url': 'https://onnxruntime.ai',
    'downloads': [
        'https://api.nuget.org/v3-flatcontainer/microsoft.ml.onnxruntime/1.32.0/microsoft.ml.onnxruntime.1.32.0.nupkg'
    ],
    'license': ['LICENSE', 'ThirdPartyNotices.txt'],
    'dependencies': ['Python'],
    'commands': [['{python}', '{projectDir}/install.py', '--source', '{source}', '--prefix', '{buildDir}']],
}
