# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ----------------------------------------------------------------------------

# ftrace_collector is shipped as a standalone executable, so its sources are compiled directly into
# this UT target instead of being linked from a library. main.cpp is included by
# test/ftrace_main_utest.cpp and compiled with __PROF_LLT: that renames the production entry point to
# FtraceLltMain (gtest owns main) and makes the helpers in its anonymous namespace reachable.
set(FTRACE_SOURCE_DIR ${TOP_DIR}/src/msprof/collector/dvvp/ftrace_collector/src)

add_executable(ftrace_collector_utest
    ${FTRACE_SOURCE_DIR}/cpu_reader.cpp
    ${FTRACE_SOURCE_DIR}/file_owner.cpp
    ${FTRACE_SOURCE_DIR}/ftrace_log.cpp
    ${FTRACE_SOURCE_DIR}/tracefs.cpp
    test/main.cpp
    test/ftrace_collector_utest.cpp
    test/ftrace_main_utest.cpp
)

target_include_directories(ftrace_collector_utest PRIVATE
    ${FTRACE_SOURCE_DIR}
    ${MSPROF_SOURCE_DIR}/dvvp/common/logger
    ${MSPROF_SOURCE_DIR}/dvvp
    ${MSPROF_SOURCE_DIR}
    ${TOP_DIR}/third_party/libc_sec/include
    ${TOP_DIR}/abl/libc_sec/include
    ${LLT_EXTEND_INCLUDE_DIR}
    ${ASCEND_CANN_PACKAGE_PATH}/include
    ${ASCEND_CANN_PACKAGE_PATH}/include/toolchain
    ${ASCEND_CANN_PACKAGE_PATH}/include/experiment/slog/toolchain
    ${ASCEND_CANN_PACKAGE_PATH}/include/experiment/runtime
    ${ASCEND_CANN_PACKAGE_PATH}/include/mmpa
    ${ASCEND_CANN_PACKAGE_PATH}/pkg_inc
    ${ASCEND_CANN_PACKAGE_PATH}/pkg_inc/base
)

target_compile_options(ftrace_collector_utest PRIVATE
    -g
    -pipe
    -Wall
    -Wextra
    -Wno-unused-parameter
    # Keep mockcpp interception effective for Release unit tests.
    -fno-inline
)

target_compile_definitions(ftrace_collector_utest PRIVATE
    C_SEC
    __PROF_LLT
)

target_link_libraries(ftrace_collector_utest PRIVATE
    error_manager_headers
    $<BUILD_INTERFACE:intf_llt_pub>
    alog
    pthread
    ${CMAKE_DL_LIBS}
)

set_target_properties(ftrace_collector_utest
    PROPERTIES
    OUTPUT_NAME ftrace_collector_utest
    LIBRARY_OUTPUT_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/
)
