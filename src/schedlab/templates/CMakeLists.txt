cmake_minimum_required(VERSION 3.16)
project(schedprobe C)

# Cross-compile for QNX 8.0. Uses the toolchain file next to this one:
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE=qnx-toolchain.cmake
#   cmake --build build
# Or build directly with the SDP compiler:
#   qcc -Vgcc_ntox86_64 -o schedprobe schedprobe.c
add_executable(schedprobe schedprobe.c)
