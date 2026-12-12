/*
 * Copyright (c) 2025 Huawei Technologies Co., Ltd.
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

#ifndef DVVP_TEST_STUB_PLATFORM_RC_MINI_V3_PLATFORM_STUB_H
#define DVVP_TEST_STUB_PLATFORM_RC_MINI_V3_PLATFORM_STUB_H
#include "mini_v3_platform.h"

namespace Dvvp {
namespace Collect {
namespace Platform {
// RC mini v3形态桩平台类：基于MiniV3平台裁剪，数值注册chip id 11
class RcMiniV3PlatformStub : public MiniV3Platform {
public:
    RcMiniV3PlatformStub();
    ~RcMiniV3PlatformStub() override {}
    std::string GetDeviceOscDefaultFreq() override;
    std::string GetAicDefaultFreq() override;
    std::vector<std::string> GetHiddenCliArgs() const override;
};
} // namespace Platform
} // namespace Collect
} // namespace Dvvp
#endif
