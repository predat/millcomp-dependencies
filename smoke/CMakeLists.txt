# Built against an unpacked archive, wherever it is: what millComp asks of the dependencies (cmake/Dependencies.cmake),
# found the same way, and used once each by smoke.cpp and the Python module.
cmake_minimum_required(VERSION 4.0)
project(smoke LANGUAGES CXX C)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(OpenImageIO 3 REQUIRED CONFIG)
find_package(OpenColorIO 2 REQUIRED CONFIG)
find_package(OpenEXR 3 REQUIRED CONFIG)
find_package(TBB REQUIRED CONFIG)
find_package(pxr REQUIRED CONFIG)
find_package(Python 3.13 REQUIRED COMPONENTS Interpreter Development.Module Development.Embed)
find_package(Vulkan REQUIRED)
find_package(slang CONFIG REQUIRED)
find_package(GTest REQUIRED CONFIG)
find_package(nanobind CONFIG REQUIRED)
find_package(MaterialX 1.39 REQUIRED CONFIG)
# spz v2.1.0 calls its CMake project 1.1.0.
find_package(spz 1.1 REQUIRED CONFIG)
# OpenTimelineIO installs no version file: found without one, as millComp does.
find_package(OpenTimelineIO REQUIRED CONFIG)
# ONNX Runtime has no CMake package in its NuGet build: its header and library, as millComp finds them.
find_path(ONNXRUNTIME_INCLUDE_DIR onnxruntime_c_api.h PATH_SUFFIXES include/onnxruntime REQUIRED)
find_library(ONNXRUNTIME_LIBRARY onnxruntime REQUIRED)
# FFmpeg has no CMake package: its headers and libraries, found in CMAKE_PREFIX_PATH.
find_path(FFMPEG_INCLUDE_DIR libavcodec/avcodec.h REQUIRED)
find_library(FFMPEG_AVCODEC avcodec REQUIRED)
find_library(FFMPEG_AVUTIL avutil REQUIRED)
find_package(Qt6 6.12 REQUIRED COMPONENTS Widgets GuiPrivate ShaderTools ShaderToolsPrivate Svg Test)

add_executable(smoke smoke.cpp)
target_link_libraries(
    smoke
    PRIVATE
        OpenImageIO::OpenImageIO
        OpenColorIO::OpenColorIO
        OpenEXR::OpenEXRCore
        TBB::tbb
        usd
        sdf
        tf
        Vulkan::Vulkan
        slang::slang
        MaterialXCore
        MaterialXFormat
        MaterialXGenShader
        MaterialXGenSlang
        spz::spz
        OTIO::opentimelineio
        Qt6::Widgets
        Qt6::Svg
        Qt6::ShaderTools
        # rhi/*.h, Qt's semi-public RHI API, are in the private include directories.
        Qt6::GuiPrivate
        Qt6::ShaderToolsPrivate
)
target_include_directories(smoke PRIVATE ${FFMPEG_INCLUDE_DIR} ${ONNXRUNTIME_INCLUDE_DIR})
target_link_libraries(smoke PRIVATE ${ONNXRUNTIME_LIBRARY})
target_link_libraries(smoke PRIVATE ${FFMPEG_AVCODEC} ${FFMPEG_AVUTIL})
# Qt's `emit` macro breaks TBB's tbb::profiling event::emit().
target_compile_definitions(smoke PRIVATE QT_NO_EMIT)
nanobind_add_module(_smoke NB_STATIC module.cpp)
