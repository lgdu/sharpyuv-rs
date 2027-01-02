# SPDX-License-Identifier: BSD-3-Clause
cmake_minimum_required(VERSION 3.16)
project(acceptance C)
find_package(WebP 1.6.0 CONFIG REQUIRED)
add_executable(imported sdk.c)
target_link_libraries(imported PRIVATE WebP::sharpyuv ${CMAKE_DL_LIBS})
