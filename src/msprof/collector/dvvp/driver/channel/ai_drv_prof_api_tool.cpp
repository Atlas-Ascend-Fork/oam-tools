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
#include "ai_drv_prof_api.h"
#include <cerrno>
#include "errno/error_code_tool.h"
#include "securec.h"
#include "ai_drv_dev_api.h"
#include "ascend_inpackage_hal.h"
#include "json_parser.h"
#include "platform/platform_tool.h"
namespace analysis {
namespace dvvp {
namespace driver {
using namespace analysis::dvvp::common::error;
using namespace Msprofiler::Parser;
using namespace Analysis::Dvvp::Common::Platform;
constexpr int32_t DRV_NOT_ENOUGH_SUB_CHANNEL_RESOURCE = -10; // PROF_NOT_ENOUGH_SUB_CHANNEL_RESOURCE
constexpr int32_t DRV_VF_SUB_RESOURCE_FULL = -11;            // PROF_VF_SUB_RESOURCE_FULL
constexpr int32_t DRV_TS_NOT_BIND_CP_PROCESS = 115;          // 0x73
constexpr int32_t DRV_SAMPLE_AND_TASK_PMU_MUTEX = 0x917;
constexpr int32_t DRV_TASK_PMU_RESOURCE_NOT_RESET = 0x918;
constexpr int32_t DRV_PROF_DATA_LOSS = 0x916; // status code reported by driver on profiling data loss
constexpr int32_t STRING_TO_LONG_WEIGHT = 16;

int32_t DrvGetChannels(struct DrvProfChannelsInfo& channels)
{
    MSPROF_EVENT("Begin to get channels, deviceId=%d", channels.deviceId);
    if (channels.deviceId < 0) {
        MSPROF_LOGE("DrvGetChannels, devId is invalid, deviceId=%d", channels.deviceId);
        return PROFILING_FAILED;
    }

    channel_list_t channelList;
    (void)memset_s(&channelList, sizeof(channel_list_t), 0, sizeof(channel_list_t));
    int32_t ret = prof_drv_get_channels(static_cast<uint32_t>(channels.deviceId), &channelList);
    if (ret != PROF_OK) {
        MSPROF_LOGE("DrvGetChannels get channels failed, deviceId=%d", channels.deviceId);
        return PROFILING_FAILED;
    }
    if (channelList.channel_num > PROF_CHANNEL_NUM_MAX || channelList.channel_num == 0) {
        MSPROF_LOGE(
            "DrvGetChannels channel num is invalid, channelNum=%u, valid range: (0, %u]", channelList.channel_num,
            static_cast<uint32_t>(PROF_CHANNEL_NUM_MAX));
        return PROFILING_FAILED;
    }
    channels.chipType = channelList.chip_type;
    std::string channelIdStr = "";
    for (uint32_t i = 0; i < channelList.channel_num; i++) {
        struct DrvProfChannelInfo channel;
        if (channelList.channel[i].channel_id == 0 ||
            channelList.channel[i].channel_id > AI_DRV_CHANNEL::PROF_CHANNEL_MAX) {
            MSPROF_LOGE(
                "Channel id is invalid, channelId=%u, i=%u, valid range: (0, %u]", channelList.channel[i].channel_id, i,
                static_cast<uint32_t>(AI_DRV_CHANNEL::PROF_CHANNEL_MAX));
            continue;
        }
        channel.channelId = static_cast<analysis::dvvp::driver::AI_DRV_CHANNEL>(channelList.channel[i].channel_id);
        channel.channelType = channelList.channel[i].channel_type;
        channel.channelName = std::string(channelList.channel[i].channel_name, PROF_CHANNEL_NAME_LEN);
        channelIdStr += std::to_string(channelList.channel[i].channel_id) + ",";
        channels.channels.push_back(channel);
    }
    channelIdStr.pop_back();
    MSPROF_EVENT(
        "End to get channels, deviceId=%d, channelNum=%zu, channelId=%s", channels.deviceId, channels.channels.size(),
        channelIdStr.c_str());
    return PROFILING_SUCCESS;
}

AiDrvProfApi::AiDrvProfApi() {}

AiDrvProfApi::~AiDrvProfApi() {}

DrvChannelsMgr::DrvChannelsMgr() {}

DrvChannelsMgr::~DrvChannelsMgr() {}

int32_t DrvChannelsMgr::GetAllChannels(int32_t indexId)
{
    std::lock_guard<std::mutex> lk(mtxChannel_);
    MSPROF_LOGI("Begin to GetAllChannels, devIndexId %d", indexId);
    struct DrvProfChannelsInfo channels;
    channels.deviceId = indexId;
    if (DrvGetChannels(channels) != PROFILING_SUCCESS) {
        MSPROF_LOGE("DrvGetChannels failed, devId:%d", channels.deviceId);
        return PROFILING_FAILED;
    }
    MSPROF_LOGI("GetAllChannels, devId:%d", channels.deviceId);
    devIdChannelsMap_[channels.deviceId] = channels;
    return PROFILING_SUCCESS;
}

bool DrvChannelsMgr::ChannelIsValid(int32_t devId, AI_DRV_CHANNEL channelId)
{
    std::lock_guard<std::mutex> lk(mtxChannel_);
    auto iter = devIdChannelsMap_.find(devId);
    if (iter == devIdChannelsMap_.end()) {
        MSPROF_LOGI("ChannelIsValid did not find channel map, devId:%d", devId);
        return false;
    }
    if (!JsonParser::instance()->GetJsonChannelProfSwitch(static_cast<uint32_t>(channelId))) {
        MSPROF_LOGI("devId:%d, channelId:%d in Json file is configured to off", devId, static_cast<int32_t>(channelId));
        return false;
    }
    for (auto channel : iter->second.channels) {
        if (channel.channelId == channelId) {
            MSPROF_LOGI(
                "ChannelIsValid find channel map, devId:%d, channelId:%d", devId, static_cast<int32_t>(channelId));
            return true;
        }
    }
    MSPROF_LOGI(
        "ChannelIsValid did not find channelId:%d in the channel map of devId:%d", static_cast<int32_t>(channelId),
        devId);
    return false;
}

int32_t DrvPeripheralStart(DrvPeripheralProfileCfg& peripheralCfg)
{
    MSPROF_EVENT(
        "Begin to start profiling DrvPeripheralStart, profDeviceId=%d,"
        " profChannel=%d, profSamplePeriod=%dms",
        peripheralCfg.profDeviceId, static_cast<int32_t>(peripheralCfg.profChannel), peripheralCfg.profSamplePeriod);
    struct prof_start_para profStartPara;
    profStartPara.channel_type = PROF_PERIPHERAL_TYPE;
    profStartPara.sample_period = (unsigned int)peripheralCfg.profSamplePeriod;
    profStartPara.real_time = PROFILE_REAL_TIME;
    profStartPara.user_data = peripheralCfg.configP;
    profStartPara.user_data_size = peripheralCfg.configSize;
    const int32_t ret =
        DrvStart(static_cast<uint32_t>(peripheralCfg.profDeviceId), peripheralCfg.profChannel, &profStartPara);
    if (ret != PROF_OK) {
        MSPROF_LOGE(
            "Failed to start profiling DrvPeripheralStart, profDeviceId=%d,"
            " profChannel=%d, profSamplePeriod=%dms, ret=%d",
            peripheralCfg.profDeviceId, static_cast<int32_t>(peripheralCfg.profChannel), peripheralCfg.profSamplePeriod,
            ret);
        return PROFILING_FAILED;
    }
    peripheralCfg.startSuccess = true;
    MSPROF_EVENT(
        "Succeeded to start profiling DrvPeripheralStart, profDeviceId=%d,"
        " profChannel=%d, profSamplePeriod=%dms",
        peripheralCfg.profDeviceId, static_cast<int32_t>(peripheralCfg.profChannel), peripheralCfg.profSamplePeriod);

    return PROFILING_SUCCESS;
}

int32_t DrvStarsSocLogStart(
    const DrvPeripheralProfileCfg& peripheralCfg,
    const SHARED_PTR_ALIA<analysis::dvvp::message::ProfileParams> profileParams)
{
    if (profileParams == nullptr) {
        return PROFILING_FAILED;
    }
    uint32_t profDeviceId = static_cast<uint32_t>(peripheralCfg.profDeviceId);
    AI_DRV_CHANNEL profChannel = peripheralCfg.profChannel;
    StarsSocLogConfigT configP;
    (void)memset_s(&configP, sizeof(StarsSocLogConfigT), 0, sizeof(StarsSocLogConfigT));
    configP.tag = static_cast<uint32_t>(Utils::IsDynProfMode());
    if (profileParams->stars_acsq_task.compare(analysis::dvvp::common::config::MSVP_PROF_ON) == 0) {
        configP.acsq_task = TS_PROFILE_COMMAND_TYPE_PROFILING_ENABLE;
        configP.ffts_context_task = TS_PROFILE_COMMAND_TYPE_PROFILING_ENABLE;
    }
    if (profileParams->taskBlock.compare(analysis::dvvp::common::config::MSVP_PROF_ON) == 0) {
        if (profChannel == PROF_CHANNEL_HWTS_LOG) {
            // F die channel (45): task-block maps to dvpp_vpc_block.
            configP.dvpp_vpc_block = TS_PROFILE_COMMAND_TYPE_PROFILING_ENABLE;
        } else {
            // P die channel (50): task-block maps to ffts_block.
            configP.ffts_block = TS_PROFILE_COMMAND_TYPE_PROFILING_ENABLE;
        }
    }

    if (profileParams->taskBlockShink.compare(analysis::dvvp::common::config::MSVP_PROF_ON) == 0) {
        configP.blockShinkFlag = TS_PROFILE_COMMAND_TYPE_PROFILING_ENABLE;
    }
    MSPROF_LOGI(
        "DrvStarsSocLogStart profDeviceId=%u, profChannel=%d, acsq_task=%u, accPmu=%u, cdqm_reg=%u, "
        "dvpp_vpc_block=%u, dvpp_jpegd_block=%u, dvpp_jpede_block=%u, "
        "ffts_context_task=%u, ffts_block=%u, sdma_dmu=%u, tag=%u, block shink=%u.",
        profDeviceId, static_cast<int32_t>(profChannel), configP.acsq_task, configP.accPmu, configP.cdqm_reg,
        configP.dvpp_vpc_block, configP.dvpp_jpegd_block, configP.dvpp_jpede_block, configP.ffts_context_task,
        configP.ffts_block, configP.sdma_dmu, configP.tag, configP.blockShinkFlag);

    struct prof_start_para profStartPara;
    profStartPara.channel_type = PROF_TS_TYPE;
    profStartPara.sample_period = static_cast<uint32_t>(peripheralCfg.profSamplePeriod);
    profStartPara.real_time = PROFILE_REAL_TIME;
    profStartPara.user_data = &configP;
    profStartPara.user_data_size = sizeof(StarsSocLogConfigT);
    const int32_t ret = DrvStart(profDeviceId, profChannel, &profStartPara);
    if (ret != PROF_OK) {
        MSPROF_LOGE(
            "Failed to start profiling DrvStarsSocLogStart, profDeviceId=%u, profChannel=%d, ret=%d", profDeviceId,
            static_cast<int32_t>(profChannel), ret);
        return PROFILING_FAILED;
    }
    MSPROF_EVENT(
        "Succeeded to start profiling DrvStarsSocLogStart, profDeviceId=%u, profChannel=%d", profDeviceId,
        static_cast<int32_t>(profChannel));
    return PROFILING_SUCCESS;
}

template <class T>
void DrvPackPmuParam(
    int32_t mode, T& configP, const DrvPeripheralProfileCfg& peripheralCfg, const std::vector<int32_t>& aiCores,
    const std::vector<std::string>& aiEvents)
{
    configP.aiEventCfg[mode].type = peripheralCfg.aicMode;
    configP.aiEventCfg[mode].period = static_cast<uint32_t>(
        (mode == static_cast<int32_t>(FFTS_PROF_MODE_AIC)) ? peripheralCfg.profSamplePeriod :
                                                             peripheralCfg.profSamplePeriodHi);

    if (peripheralCfg.fixedCoreMask != 0) {
        configP.aiEventCfg[mode].coreMask = peripheralCfg.fixedCoreMask;
    } else {
        for (uint32_t i = 0; i < aiCores.size(); i++) {
            configP.aiEventCfg[mode].coreMask |= (static_cast<uint32_t>(1) << static_cast<uint32_t>(aiCores[i]));
        }
    }

    std::string eventStr;
    configP.aiEventCfg[mode].eventNum = static_cast<uint32_t>(aiEvents.size());
    for (uint32_t i = 0; i < aiEvents.size(); i++) {
        configP.aiEventCfg[mode].event[i] =
            static_cast<uint16_t>(strtol(aiEvents[i].c_str(), nullptr, STRING_TO_LONG_WEIGHT));
        eventStr.append(aiEvents[i]);
        if (i < aiEvents.size() - 1) {
            eventStr.append(",");
        }
    }
    MSPROF_EVENT(
        "DrvPackPmuParam, mode:%d, period=%u, event_num=%u, events=%s", mode, configP.aiEventCfg[mode].period,
        configP.aiEventCfg[mode].eventNum, eventStr.c_str());
}

int32_t DrvFftsProfileStart(
    const DrvPeripheralProfileCfg& peripheralCfg, const std::vector<int32_t>& aicCores,
    const std::vector<std::string>& aicEvents, const std::vector<int32_t>& aivCores,
    const std::vector<std::string>& aivEvents)
{
    StarsAccProfileConfigT* inCfg = static_cast<StarsAccProfileConfigT*>(peripheralCfg.configP);
    const int32_t profDeviceId = peripheralCfg.profDeviceId;
    AI_DRV_CHANNEL profChannel = peripheralCfg.profChannel;
    const uint32_t configSize = sizeof(FftsProfileConfigT);
    FftsProfileConfigT configP;
    (void)memset_s(&configP, configSize, 0, configSize);
    configP.tag = static_cast<uint16_t>(Utils::IsDynProfMode());
    configP.cfgMode = peripheralCfg.cfgMode; // 0-none,1-aic,2-aiv,3-aic&aiv
    configP.aicScale = static_cast<uint16_t>(inCfg->aicScale);
    DrvPackPmuParam(static_cast<int32_t>(FFTS_PROF_MODE_AIC), configP, peripheralCfg, aicCores, aicEvents);
    DrvPackPmuParam(static_cast<int32_t>(FFTS_PROF_MODE_AIV), configP, peripheralCfg, aivCores, aivEvents);

    MSPROF_EVENT(
        "DrvFftsProfileStart : cfgMode=%u, aicScale=%hu, tag=%hu", configP.cfgMode, configP.aicScale, configP.tag);
    struct prof_start_para profStartPara;
    profStartPara.channel_type = PROF_TS_TYPE;
    profStartPara.sample_period = 0;
    profStartPara.real_time = PROFILE_REAL_TIME;
    profStartPara.user_data = &configP;
    profStartPara.user_data_size = configSize;
    int32_t ret = DrvStart(static_cast<uint32_t>(profDeviceId), profChannel, &profStartPara);
    if (ret != PROF_OK) {
        MSPROF_LOGE(
            "Failed to start profiling DrvFftsProfileStart, profDeviceId=%d, profChannel=%d, ret=%d", profDeviceId,
            static_cast<int32_t>(profChannel), ret);
        return PROFILING_FAILED;
    }
    MSPROF_EVENT(
        "Succeeded to start profiling DrvFftsProfileStart, profDeviceId=%d, profChannel=%d", profDeviceId,
        static_cast<int32_t>(profChannel));
    return PROFILING_SUCCESS;
}

int32_t DrvAccProfileStart(
    DrvPeripheralProfileCfg& peripheralCfg, const std::vector<int32_t>& aicCores,
    const std::vector<std::string>& aicEvents, const std::vector<int32_t>& aivCores,
    const std::vector<std::string>& aivEvents)
{
    StarsAccProfileConfigT* inCfg = static_cast<StarsAccProfileConfigT*>(peripheralCfg.configP);
    const int32_t profDeviceId = peripheralCfg.profDeviceId;
    AI_DRV_CHANNEL profChannel = peripheralCfg.profChannel;
    uint32_t configSize = sizeof(StarsAccProfileConfigT);
    StarsAccProfileConfigT configP;
    (void)memset_s(&configP, configSize, 0, configSize);
    configP.tag = static_cast<uint32_t>(Utils::IsDynProfMode());
    configP.cfgMode = peripheralCfg.cfgMode; // 0-none,1-aic,2-aiv,3-aic&aiv
    configP.aicScale = inCfg->aicScale;
    DrvPackPmuParam(static_cast<int32_t>(FFTS_PROF_MODE_AIC), configP, peripheralCfg, aicCores, aicEvents);
    DrvPackPmuParam(static_cast<int32_t>(FFTS_PROF_MODE_AIV), configP, peripheralCfg, aivCores, aivEvents);
    MSPROF_EVENT(
        "DrvAccProfileStart : cfgMode=%u, tag=%d, scale=%u, aicCoreMask=0x%x, aivCoreMask=0x%x.", configP.cfgMode,
        configP.tag, configP.aicScale, configP.aiEventCfg[FFTS_PROF_MODE_AIC].coreMask,
        configP.aiEventCfg[FFTS_PROF_MODE_AIV].coreMask);
    struct prof_start_para profStartPara;
    profStartPara.channel_type = PROF_TS_TYPE;
    profStartPara.sample_period = peripheralCfg.profSamplePeriod;
    profStartPara.real_time = PROFILE_REAL_TIME;
    profStartPara.user_data = &configP;
    profStartPara.user_data_size = configSize;
    int32_t ret = DrvStart(static_cast<uint32_t>(profDeviceId), profChannel, &profStartPara);
    if (ret != PROF_OK) {
        MSPROF_LOGE(
            "Failed to start profiling DrvAccProfileStart, profDeviceId=%d, profChannel=%d, ret=%d", profDeviceId,
            static_cast<int32_t>(profChannel), ret);
        return PROFILING_FAILED;
    }
    MSPROF_EVENT(
        "Succeeded to start profiling DrvAccProfileStart, profDeviceId=%d, profChannel=%d", profDeviceId,
        static_cast<int32_t>(profChannel));
    return PROFILING_SUCCESS;
}

int32_t DrvInstrProfileStart(const uint32_t devId, const AI_DRV_CHANNEL channelId, void* userData, size_t dataSize)
{
    MSPROF_EVENT(
        "Begin to start profiling DrvInstrProfileStart: profDeviceId=%u, profChannel=%u.", devId,
        static_cast<uint32_t>(channelId));

    prof_start_para profStartPara;
    profStartPara.channel_type = PROF_TS_TYPE;
    profStartPara.sample_period = 0;
    profStartPara.real_time = PROFILE_REAL_TIME;
    profStartPara.user_data = userData;
    profStartPara.user_data_size = dataSize;
    int32_t ret = DrvStart(devId, channelId, &profStartPara);
    if (ret != PROF_OK) {
        MSPROF_LOGE(
            "Failed to start profiling DrvInstrProfileStart, ret=%d, profDeviceId=%u, profChannel=%u, ", ret, devId,
            static_cast<uint32_t>(channelId));
        return PROFILING_FAILED;
    }
    MSPROF_EVENT(
        "Succeeded to start profiling DrvInstrProfileStart, profDeviceId=%u, profChannel=%u.", devId,
        static_cast<uint32_t>(channelId));
    return PROFILING_SUCCESS;
}

int32_t DrvStart(uint32_t profDeviceId, AI_DRV_CHANNEL profChannel, prof_start_para* data)
{
    const int32_t ret = prof_drv_start(profDeviceId, static_cast<uint32_t>(profChannel), data);
    if (ret == PROF_OK) {
        return PROF_OK;
    }
    if (ret == DRV_NOT_ENOUGH_SUB_CHANNEL_RESOURCE) {
        MSPROF_LOGE(
            "Prof channel[%u] of device[%u] is occupied, which may be caused by multi-process. "
            "Please shut down previous process and retry.",
            static_cast<uint32_t>(profChannel), profDeviceId);
    }
    if (ret == DRV_VF_SUB_RESOURCE_FULL) {
        MSPROF_LOGE(
            "Prof channel[%u] of device[%u] has not enough resource, which may be caused by multi-process. "
            "Please shut down previous process and retry.",
            static_cast<uint32_t>(profChannel), profDeviceId);
    }
    if (ret == DRV_TS_NOT_BIND_CP_PROCESS) {
        MSPROF_LOGE(
            "Prof channel[%u] of device[%u] start failed, which may be caused by cp process not bound. "
            "Please set device and retry.",
            static_cast<uint32_t>(profChannel), profDeviceId);
    }
    if ((profChannel == PROF_CHANNEL_FFTS_PROFILE_TASK) && (ret == DRV_TASK_PMU_RESOURCE_NOT_RESET) &&
        Platform::instance()->CheckIfSupport(PLATFORM_TASK_PMU_RESOURCE_NOT_RESET)) {
        MSPROF_LOGE(
            "Prof channel[%u] of device[%u] start failed with ret=0x%x because PMU resources were not reset after "
            "sample-based profiling. Exit all processes before starting task-based PMU collection.",
            static_cast<uint32_t>(profChannel), profDeviceId, ret);
    }
    if (((profChannel == PROF_CHANNEL_FFTS_PROFILE_TASK) || (profChannel == PROF_CHANNEL_FFTS_PROFILE_SAMPLE)) &&
        (ret == DRV_SAMPLE_AND_TASK_PMU_MUTEX) &&
        Platform::instance()->CheckIfSupport(PLATFORM_TASK_PMU_RESOURCE_NOT_RESET)) {
        MSPROF_LOGE(
            "Prof channel[%u] of device[%u] start failed with ret=0x%x because sample-based and task-based profiling "
            "are mutually exclusive. Exit all processes before restarting profiling.",
            static_cast<uint32_t>(profChannel), profDeviceId, ret);
    }
    return ret;
}

int32_t DrvStop(int32_t profDeviceId, AI_DRV_CHANNEL profChannel)
{
    MSPROF_EVENT(
        "Begin to stop profiling prof_stop DrvStop, profDeviceId=%d, profChannel=%d", profDeviceId,
        static_cast<int32_t>(profChannel));
    int ret = prof_stop((uint32_t)profDeviceId, profChannel);
    if (ret != PROF_OK) {
        MSPROF_LOGE(
            "Failed to stop profiling prof_stop DrvStop, profDeviceId=%d, profChannel=%d, ret=%d", profDeviceId,
            static_cast<int32_t>(profChannel), ret);
        return PROFILING_FAILED;
    }
    MSPROF_EVENT(
        "Succeeded to stop profiling prof_stop DrvStop, profDeviceId=%d, profChannel=%d", profDeviceId,
        static_cast<int32_t>(profChannel));

    return PROFILING_SUCCESS;
}

int32_t DrvBiuPerfStop(int32_t profDeviceId, AI_DRV_CHANNEL profChannel)
{
    MSPROF_EVENT(
        "Begin to stop profiling DrvBiuPerfStop, profDeviceId=%d, profChannel=%d", profDeviceId,
        static_cast<int32_t>(profChannel));
    int32_t ret = prof_stop(static_cast<uint32_t>(profDeviceId), profChannel);
    if (ret == PROF_OK) {
        MSPROF_EVENT(
            "Succeeded to stop profiling DrvBiuPerfStop, profDeviceId=%d, profChannel=%d", profDeviceId,
            static_cast<int32_t>(profChannel));
        return PROFILING_SUCCESS;
    }
    // Data loss is an acceptable collection result: only log the error and still return success, so
    // that the biu perf job can finish its teardown normally.
    if (ret == DRV_PROF_DATA_LOSS) {
        MSPROF_EVENT(
            "Biu perf data loss detected during data collection, please retry profiling. "
            "ProfDeviceId=%d, profChannel=%d, ret=0x%x",
            profDeviceId, static_cast<int32_t>(profChannel), ret);
        return PROFILING_SUCCESS;
    }
    MSPROF_LOGE(
        "Failed to stop profiling DrvBiuPerfStop, profDeviceId=%d, profChannel=%d, ret=%d", profDeviceId,
        static_cast<int32_t>(profChannel), ret);
    return PROFILING_FAILED;
}

int32_t DrvChannelRead(int32_t profDeviceId, AI_DRV_CHANNEL profChannel, UNSIGNED_CHAR_PTR outBuf, uint32_t bufSize)
{
    if (outBuf == nullptr) {
        MSPROF_LOGE("outBuf is nullptr");
        return PROFILING_FAILED;
    }
    int ret = prof_channel_read((uint32_t)profDeviceId, profChannel, reinterpret_cast<CHAR_PTR>(outBuf), bufSize);
    if (ret < 0) {
        if (ret == PROF_STOPPED_ALREADY) {
            MSPROF_LOGW(
                "profChannel has stopped already, profDeviceId=%d, profChannel=%d, bufSize=%dbytes", profDeviceId,
                static_cast<int32_t>(profChannel), bufSize);
            return 0; // data len is 0
        }
        MSPROF_LOGE(
            "Failed to prof_channel_read, profDeviceId=%d, profChannel=%d, bufSize=%dbytes, ret=%d", profDeviceId,
            static_cast<int32_t>(profChannel), bufSize, ret);
        return PROFILING_FAILED;
    }

    return ret;
}

int32_t DrvChannelPoll(PROF_POLL_INFO_PTR outBuf, int32_t num, int32_t timeout)
{
    if (outBuf == nullptr) {
        MSPROF_LOGE("outBuf is nullptr");
        return PROFILING_FAILED;
    }
    const int32_t ret = prof_channel_poll(outBuf, num, timeout);
    if (ret == PROF_ERROR || ret > num) {
        MSPROF_LOGE("Failed to prof_channel_poll, num=%d, timeout=%ds, ret=%d", num, timeout, ret);
        return PROFILING_FAILED;
    }

    return ret;
}

int32_t DrvProfFlush(uint32_t deviceId, uint32_t channelId, uint32_t& bufSize)
{
#if (defined(linux) || defined(__linux__))
    MSPROF_LOGI("Begin to flush drv buff. deviceId=%u, channelId=%u", deviceId, channelId);
    int32_t ret = halProfDataFlush(deviceId, channelId, &bufSize);
    // The ret value should be consistent with the interface return of halProfDataFlush.
    if (ret == DRV_ERROR_NONE) {
        MSPROF_LOGI("End to flush drv buff. deviceId=%u, channelId=%u, bufSize=%ubytes", deviceId, channelId, bufSize);
        return PROFILING_SUCCESS;
    } else if (ret != DRV_ERROR_NOT_SUPPORT) {
        MSPROF_LOGE("Failed to halProfDataFlush.deviceId=%u, channelId=%u, ret=%d", deviceId, channelId, ret);
        MSPROF_CALL_ERROR(
            "EK9999", "Failed to halProfDataFlush.deviceId=%u, channelId=%u, ret=%d", deviceId, channelId, ret);
        return PROFILING_FAILED;
    }
#endif
    // If ret is DRV_ERROR_NOT_SUPPORT, should record warning logs, return success
    MSPROF_LOGW("Function halProfDataFlush not supported, deviceId=%u, channelId=%u", deviceId, channelId);
    return PROFILING_SUCCESS;
}
} // namespace driver
} // namespace dvvp
} // namespace analysis
