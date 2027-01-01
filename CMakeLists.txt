# SPDX-License-Identifier: GPL-3.0-only

cmake_minimum_required(VERSION 3.22)

# manifest.json is the single source of truth for the mod version.
file(READ "${CMAKE_CURRENT_SOURCE_DIR}/manifest.json" LEVIDARKUI_MANIFEST_JSON)
string(JSON LEVIDARKUI_VERSION GET "${LEVIDARKUI_MANIFEST_JSON}" version)
project(LeviDarkUI VERSION "${LEVIDARKUI_VERSION}" LANGUAGES CXX)

if(NOT ANDROID)
  message(FATAL_ERROR
    "LeviDarkUI is an Android native mod. Configure with "
    "-DCMAKE_TOOLCHAIN_FILE=cmake/android-arm64.toolchain.cmake")
endif()

if(NOT ANDROID_ABI STREQUAL "arm64-v8a")
  message(FATAL_ERROR "Unsupported ANDROID_ABI '${ANDROID_ABI}': only arm64-v8a is supported")
endif()

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
# Emit build/compile_commands.json for editor IntelliSense (see .vscode/).
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

include(FetchContent)

# Preloader SDK headers, pinned to the commit used by LeviLauncher-Android.
# The SDK is only needed for its headers; SOURCE_SUBDIR points at a directory
# without CMakeLists.txt so FetchContent does not try to build the runtime.
set(PRELOADER_ANDROID_COMMIT "cc08b40a31471d3e2dedb267f5f17b28da2b0604")
FetchContent_Declare(preloader_android
  URL "https://github.com/LiteLDev/preloader-android/archive/${PRELOADER_ANDROID_COMMIT}.tar.gz"
  URL_HASH "SHA256=7cde0b815f91e1d428f8164f1bd5ea802dc96a07f1e0705140539eaf4838cb7a"
  SOURCE_SUBDIR "cmake-headers-only"
)

# fmt version must match preloader-android's CMakeLists.txt (11.2.0).
set(FMT_DOC OFF CACHE BOOL "" FORCE)
set(FMT_TEST OFF CACHE BOOL "" FORCE)
set(FMT_INSTALL OFF CACHE BOOL "" FORCE)
set(FMT_PEDANTIC OFF CACHE BOOL "" FORCE)
set(FMT_WERROR OFF CACHE BOOL "" FORCE)
FetchContent_Declare(fmt
  URL "https://github.com/fmtlib/fmt/archive/refs/tags/11.2.0.tar.gz"
  URL_HASH "SHA256=bc23066d87ab3168f27cef3e97d545fa63314f5c79df5ea444d41d56f962c6af"
)

FetchContent_MakeAvailable(preloader_android fmt)

find_library(ANDROID_LOG_LIBRARY log REQUIRED)

add_library(levidarkui SHARED
  src/Mod.cpp
)
add_library(LeviDarkUI::mod ALIAS levidarkui)

target_compile_features(levidarkui PRIVATE cxx_std_20)

target_include_directories(levidarkui
  PUBLIC
    "${CMAKE_CURRENT_SOURCE_DIR}/include"
)

# Treat the SDK headers as third-party code; Logger.hpp requires liblog.
target_include_directories(levidarkui SYSTEM PRIVATE
  "${preloader_android_SOURCE_DIR}/include"
)

target_compile_options(levidarkui PRIVATE
  -Wall
  -Wextra
  -Wpedantic
  -ffunction-sections
  -fdata-sections
)

target_link_libraries(levidarkui PRIVATE
  fmt::fmt
  "${ANDROID_LOG_LIBRARY}"
)

target_link_options(levidarkui PRIVATE
  "-Wl,--gc-sections"
  "-Wl,--hash-style=gnu"
  "-Wl,--exclude-libs,ALL"
  "-Wl,--no-undefined"
  "-Wl,-z,max-page-size=16384"
)

set_target_properties(levidarkui PROPERTIES
  OUTPUT_NAME "levidarkui"
  CXX_VISIBILITY_PRESET hidden
  VISIBILITY_INLINES_HIDDEN ON
)

install(TARGETS levidarkui LIBRARY DESTINATION lib)
