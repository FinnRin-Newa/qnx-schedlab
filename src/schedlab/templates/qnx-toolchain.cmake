# QNX SDP 8.0 toolchain file for CMake.
# Usage (after sourcing the SDP environment):
#   source ~/qnx800/qnxsdp-env.sh
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE=qnx-toolchain.cmake
#   cmake --build build
#
# Set QNX_TARGET_ARCH to aarch64le for a Raspberry Pi 5 target.
set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_VERSION 8.0.0)

if(NOT DEFINED QNX_TARGET_ARCH)
  set(QNX_TARGET_ARCH x86_64)
endif()

# qcc is the QNX compiler driver; -V selects the target.
set(CMAKE_C_COMPILER qcc)
set(CMAKE_C_COMPILER_ARG1 "-Vgcc_nto${QNX_TARGET_ARCH}")
set(CMAKE_CXX_COMPILER q++)
set(CMAKE_CXX_COMPILER_ARG1 "-Vgcc_nto${QNX_TARGET_ARCH}")

# QNX target root (headers + libs) comes from the SDP environment.
set(CMAKE_FIND_ROOT_PATH "$ENV{QNX_TARGET}")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
