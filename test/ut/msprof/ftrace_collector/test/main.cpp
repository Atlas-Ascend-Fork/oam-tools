/*
 * Copyright (c) Huawei Technologies Co., Ltd. 2025-2025. All rights reserved.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 * http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
#include <stdio.h>

#include <cstdlib>

#include "gtest/gtest.h"

int main(int argc, char** argv)
{
    // Existing output files are accepted only when their owner matches the invoking uid. A test
    // run under sudo must not inherit SUDO_UID/SUDO_GID from the outer command: all artifacts in
    // these tests are created by the test process itself.
    unsetenv("SUDO_UID");
    unsetenv("SUDO_GID");
    testing::InitGoogleTest(&argc, argv);

    return RUN_ALL_TESTS();
}
