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
#include "rc_mini_v3_platform_stub.h"
#include "rc_hidden_cli_args.h"

namespace Dvvp {
namespace Collect {
namespace Platform {
constexpr char RC_MINI_V3_STUB_DEVICE_OSC_FREQ[] = "48";
constexpr char RC_MINI_V3_STUB_AIC_FREQ[] = "1250";

PLATFORM_REGISTER(static_cast<PlatformTypeEnum>(11), RcMiniV3PlatformStub);
RcMiniV3PlatformStub::RcMiniV3PlatformStub()
{
    const std::vector<PlatformFeature> unsupportFeature = {
        PLATFORM_TASK_AICPU,          PLATFORM_TASK_BLOCK,     PLATFORM_TASK_DYNAMIC,
        PLATFORM_TASK_DELAY_DURATION, PLATFORM_SYS_DEVICE_NIC, PLATFORM_TASK_AICORE_LPM,
    };
    for (PlatformFeature feature : unsupportFeature) {
        supportedFeature_.erase(feature);
    }
    // 扩展形态能力
    supportedFeature_.insert(PLATFORM_AICORE_EXCT_DEFAULT);
    supportedFeature_.insert(PLATFORM_SYS_DEVICE_LLC_EXT);
}

std::string RcMiniV3PlatformStub::GetDeviceOscDefaultFreq() { return RC_MINI_V3_STUB_DEVICE_OSC_FREQ; }

std::string RcMiniV3PlatformStub::GetAicDefaultFreq() { return RC_MINI_V3_STUB_AIC_FREQ; }

std::vector<std::string> RcMiniV3PlatformStub::GetHiddenCliArgs() const { return RcMiniV3HiddenCliArgs(); }
} // namespace Platform
} // namespace Collect
} // namespace Dvvp
