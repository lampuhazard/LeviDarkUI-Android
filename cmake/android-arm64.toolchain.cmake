# SPDX-License-Identifier: GPL-3.0-only
#
# Convenience wrapper around the Android NDK toolchain for LeviDarkUI's only
# target ABI (arm64-v8a).
#
# Usage:
#   $env:ANDROID_NDK_HOME = "C:\path\to\ndk"    # or export ANDROID_NDK_HOME=...
#   cmake -S . -B build -G Ninja \
#     -DCMAKE_BUILD_TYPE=Release \
#     -DCMAKE_TOOLCHAIN_FILE=cmake/android-arm64.toolchain.cmake
#
# The NDK path comes from ANDROID_NDK_HOME or ANDROID_NDK_ROOT because CMake
# re-runs toolchain files in try_compile sub-projects, which do not inherit
# arbitrary -D cache variables.

if(DEFINED ENV{ANDROID_NDK_HOME} AND NOT "$ENV{ANDROID_NDK_HOME}" STREQUAL "")
  set(ANDROID_NDK "$ENV{ANDROID_NDK_HOME}")
elseif(DEFINED ENV{ANDROID_NDK_ROOT} AND NOT "$ENV{ANDROID_NDK_ROOT}" STREQUAL "")
  set(ANDROID_NDK "$ENV{ANDROID_NDK_ROOT}")
else()
  message(FATAL_ERROR
    "Android NDK not found. Set ANDROID_NDK_HOME (or ANDROID_NDK_ROOT) to the NDK path.")
endif()

get_filename_component(ANDROID_NDK "${ANDROID_NDK}" ABSOLUTE)
set(_levidarkui_ndk_toolchain "${ANDROID_NDK}/build/cmake/android.toolchain.cmake")
if(NOT EXISTS "${_levidarkui_ndk_toolchain}")
  message(FATAL_ERROR "Not a valid Android NDK (missing ${_levidarkui_ndk_toolchain})")
endif()

set(ANDROID_ABI "arm64-v8a" CACHE STRING "" FORCE)
if(NOT DEFINED ANDROID_PLATFORM OR ANDROID_PLATFORM STREQUAL "")
  set(ANDROID_PLATFORM "android-26" CACHE STRING "" FORCE)
endif()
set(ANDROID_STL "c++_shared" CACHE STRING "" FORCE)

include("${_levidarkui_ndk_toolchain}")
unset(_levidarkui_ndk_toolchain)
