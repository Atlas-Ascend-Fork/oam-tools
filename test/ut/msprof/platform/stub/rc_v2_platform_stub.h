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

#ifndef DVVP_TEST_STUB_PLATFORM_RC_V2_PLATFORM_STUB_H
#define DVVP_TEST_STUB_PLATFORM_RC_V2_PLATFORM_STUB_H
#include "platform_interface.h"

namespace Dvvp {
namespace Collect {
namespace Platform {
// RC v2形态桩平台类：能力与扩展仓v2平台实现对齐，数值注册chip id 17
class RcV2PlatformStub : public PlatformInterface {
public:
    RcV2PlatformStub();
    ~RcV2PlatformStub() override {}
    std::string GetDeviceOscDefaultFreq() override;
    std::string GetAicDefaultFreq() override;
    uint16_t GetMaxMonitorNumber() const override;
    uint16_t GetQosMonitorNumber() const override;
    std::vector<BiuPerfChannelInfo> GetBiuPerfChannelInfos(
        const std::vector<uint32_t>& groupVector, uint32_t groupNum) const override;
    std::vector<std::string> GetHiddenCliArgs() const override;

protected:
    std::string GetPipeUtilizationMetrics() override;
    std::string GetMemoryMetrics() override;
    std::string GetMemoryL0Metrics() override;
    std::string GetMemoryUBMetrics() override;
    std::string GetArithmeticUtilizationMetrics() override;
    std::string GetResourceConflictRatioMetrics() override;
    std::string GetL2CacheMetrics() override;
    std::string GetL2CacheEvents() override;
    std::string GetNtsPipeUtilizationMetrics() override;
};
} // namespace Platform
} // namespace Collect
} // namespace Dvvp
#endif
