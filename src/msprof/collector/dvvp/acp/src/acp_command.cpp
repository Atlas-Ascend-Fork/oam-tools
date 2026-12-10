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
#include "acp_command.h"
#include <unistd.h>
#include <algorithm>
#include <sys/wait.h>
#include "argparser_tool.h"
#include "acp_pipe_transfer_tool.h"
#include "app/application_tool.h"
#include "app/env_manager_tool.h"
#include "utils/utils_tool.h"
#include "cmd_log/cmd_log_tool.h"
#include "platform/platform_tool.h"
#include "ascend_hal.h"
#include "config/config.h"
#include "param_validation_tool.h"

namespace Collector {
namespace Dvvp {
namespace Acp {
using namespace analysis::dvvp::common::error;
using namespace analysis::dvvp::common::utils;
using namespace analysis::dvvp::common::cmdlog;
using namespace analysis::dvvp::common::config;
using namespace analysis::dvvp::common::argparse;
using namespace analysis::dvvp::common::validation;
using namespace Analysis::Dvvp::Common::Platform;
using namespace analysis::dvvp::message;

const std::string LIBASCEND_PROFINJ_LIB_NAME = "libascend_profinj.so";
constexpr size_t MAX_GROUP_METRICS_LEN = 7;
constexpr size_t MAX_CUSTOM_METRICS_LEN = 30;

static std::string GetProfinjLibPath()
{
    std::string selfPath = Utils::GetSelfPath();
    if (selfPath.empty()) {
        return LIBASCEND_PROFINJ_LIB_NAME;
    }
    std::string::size_type pos = selfPath.find("/bin/");
    if (pos == std::string::npos) {
        return LIBASCEND_PROFINJ_LIB_NAME;
    }
    return selfPath.substr(0, pos) + "/lib64/" + LIBASCEND_PROFINJ_LIB_NAME;
}

/**
 * @brief validation function to check value of option "--output"
 * @param [in] output: value of "--output" option
 * @return: ARGPARSE_OK
            ARGPARSE_ERROR
 */
int32_t CheckOutputValid(std::string& output)
{
    std::string path = Utils::RelativePathToAbsolutePath(output);
    if (path.empty()) {
        CmdLog::CmdErrorLog("Argument --output: expected one argument");
        return ARGPARSE_ERROR;
    }
    if (path.size() > MAX_PATH_LENGTH) {
        CmdLog::CmdErrorLog(
            "Argument --output is invalid because it exceeds"
            " the maximum length of %d, current length: %zu",
            MAX_PATH_LENGTH, path.size());
        return ARGPARSE_ERROR;
    }
    if (Utils::CreateDir(path) != PROFILING_SUCCESS) {
        char errBuf[MAX_ERR_STRING_LEN + 1] = {0};
        CmdLog::CmdErrorLog(
            "Create output dir %s failed. ErrorCode: %d, ErrorInfo: %s.", path.c_str(), OsalGetErrorCode(),
            OsalGetErrorFormatMessage(OsalGetErrorCode(), errBuf, MAX_ERR_STRING_LEN));
        return ARGPARSE_ERROR;
    }
    if (!Utils::IsDir(path)) {
        CmdLog::CmdErrorLog("Argument --output %s is not a dir.", output.c_str());
        return ARGPARSE_ERROR;
    }
    if (OsalAccess2(path.c_str(), OSAL_W_OK) != OSAL_EN_OK) {
        CmdLog::CmdErrorLog("Argument --output %s permission denied.", output.c_str());
        return ARGPARSE_ERROR;
    }
    output = Utils::CanonicalizePath(path);
    if (output.empty()) {
        CmdLog::CmdErrorLog("Argument --output is invalid because getting the"
                            " canonicalized absolute pathname failed");
        return ARGPARSE_ERROR;
    }
    return ARGPARSE_OK;
}

/**
 * @brief validation function to check value of option "--aic-metrics"
 * @param [in] metrics: value of "--aic-metrics" option
 * @return: ARGPARSE_OK
            ARGPARSE_ERROR
 */
int32_t CheckAcpMetricsIsValid(std::string& metrics)
{
    if (metrics.empty()) {
        CmdLog::CmdErrorLog("Argument --aic-metrics input is empty.");
        return ARGPARSE_ERROR;
    }

    std::vector<std::string> metricsVec = {};
    std::string::size_type pos = metrics.find(CUSTOM_METRICS, 0);
    if (pos != std::string::npos) { // custom events
        if (CheckCustomEventIsValid(pos, metrics, metricsVec) != ARGPARSE_OK) {
            return ARGPARSE_ERROR;
        };
    } else { // metrics group
        if (CheckGroupMetricsIsValid(metrics, metricsVec) != ARGPARSE_OK) {
            return ARGPARSE_ERROR;
        };
    }

    DeduplicateAcpMetrics(pos, metrics, metricsVec); // deduplicate metrics
    return ARGPARSE_OK;
}

/**
 * @brief validation function to check custom event
 * @param [in] metrics: value of "--aic-metrics" option
 * @param [in] metricsVec: vector of "--aic-metrics" option
 * @return: ARGPARSE_OK
            ARGPARSE_ERROR
 */
int32_t CheckCustomEventIsValid(std::string::size_type pos, std::string& metrics, std::vector<std::string>& metricsVec)
{
    if (pos > 0) {
        CmdLog::CmdErrorLog(
            "Argument --aic-metrics %s is invalid because of invalid value before custom events. "
            "Please note that custom function can not be used with metrics groups.",
            metrics.c_str());
        return ARGPARSE_ERROR;
    }

    std::string eventStr = metrics.substr(CUSTOM_METRICS.length());
    std::transform(eventStr.begin(), eventStr.end(), eventStr.begin(), ::tolower);
    metricsVec = Utils::Split(eventStr, false, "", ",");
    if (metricsVec.empty() || metricsVec.size() > MAX_CUSTOM_METRICS_LEN) {
        CmdLog::CmdErrorLog(
            "Argument --aic-metrics %s is invalid, which input %zu custom events, and the number "
            "of custom events should be in range of [1,%zu].",
            metrics.c_str(), metricsVec.size(), MAX_CUSTOM_METRICS_LEN);
        return ARGPARSE_ERROR;
    }

    for (size_t i = 0; i < metricsVec.size(); ++i) {
        // 原地归一化写回：event 绑定 metricsVec[i]，CheckHexOrDec 会把元素归一化为
        // 0x 前缀形式（十进制转十六进制）并直接写回容器元素。本循环体不增删
        // metricsVec 元素（无 push_back/erase，元素引用不因扩容搬移而悬空），
        // 容器结构修改仅发生在其后的 DeduplicateAcpMetrics。
        std::string& event = metricsVec[i];
        // 错误日志须输出改写前的原始输入：CheckHexOrDec 失败时可能已对入参做
        // trim/去 0x 前缀等改写，直接打印 event 会丢失用户原始输入。
        const std::string originalEvent = event;
        if (!ParamValidation::instance()->CheckHexOrDec(event, HEX_MODE) &&
            !ParamValidation::instance()->CheckHexOrDec(event, DEC_MODE)) {
            CmdLog::CmdErrorLog(
                "Argument --aic-metrics %s (lower) is invalid, hexadecimal or decimal "
                "parameters are allowed in custom mode.",
                originalEvent.c_str());
            return ARGPARSE_ERROR;
        }
    }

    return ARGPARSE_OK;
}

/**
 * @brief validation function to check group metrics
 * @param [in] metrics: value of "--aic-metrics" option
 * @param [in] metricsVec: vector of "--aic-metrics" option
 * @return: ARGPARSE_OK
            ARGPARSE_ERROR
 */
int32_t CheckGroupMetricsIsValid(std::string& metrics, std::vector<std::string>& metricsVec)
{
    metricsVec = Utils::Split(metrics, false, "", ",");
    if (metricsVec.size() > MAX_GROUP_METRICS_LEN) {
        CmdLog::CmdErrorLog(
            "Argument --aic-metrics %s is invalid, which inputs %zu group metrics, and the maximum "
            "number of group metrics is %zu.",
            metrics.c_str(), metricsVec.size(), MAX_GROUP_METRICS_LEN);
        return ARGPARSE_ERROR;
    }

    for (size_t i = 0; i < metricsVec.size(); ++i) {
        std::string metricsVal = metricsVec[i];
        auto featureMetrics = Platform::instance()->PmuToFeature(metricsVal);
        if (!Platform::instance()->CheckIfSupport(featureMetrics)) {
            CmdLog::CmdErrorLog(
                "Argument --aic-metrics %s is invalid in this platform, please check input range "
                "in help message.",
                metricsVal.c_str());
            return ARGPARSE_ERROR;
        }
    }

    return ARGPARSE_OK;
}

/**
 * @brief deduplicate value of "--aic-metrics" option
 * @param [in] metrics: value of "--aic-metrics" option
 * @param [in] metricsVec: vector of "--aic-metrics" option
 * @return: ARGPARSE_OK
            ARGPARSE_ERROR
 */
void DeduplicateAcpMetrics(std::string::size_type pos, std::string& metrics, std::vector<std::string>& metricsVec)
{
    // 空向量保护：metricsVec 为空时重建得到空 metrics，其后的 pop_back() 对空串
    // 是未定义行为（当前调用链 CheckAcpMetricsIsValid 经校验后非空，此处防御
    // 未来新增调用点传入空向量）。
    // 单元素提前返回仅限 group 路径（pos==npos）：单元素无重复、重建结果不变；
    // custom 路径（pos 有效）的单元素仍需走重建完成十进制到 0x 的归一化写回。
    // 去重双重循环对 size==1 空转（内层 j=i+1 越过 size），不访问 metricsVec[1]。
    if (metricsVec.empty() || (metricsVec.size() == 1 && pos == std::string::npos)) {
        return;
    }

    for (uint32_t i = 0; i < metricsVec.size(); i++) {
        for (uint32_t j = i + 1; j < metricsVec.size(); j++) {
            if (metricsVec[i] == metricsVec[j]) {
                metricsVec.erase(metricsVec.begin() + j);
                j--;
            }
        }
    }

    metrics = "";
    if (pos != std::string::npos) {
        metrics += CUSTOM_METRICS;
    }

    for (auto& iter : metricsVec) {
        metrics += iter + ",";
    }

    metrics.pop_back();
    MSPROF_LOGI("Acp deduplicate metrics: %s.", metrics.c_str());
}

/**
 * @brief pre-check function to check platform if support acp
 * @return: ARGPARSE_OK
            ARGPARSE_ERROR
 */
int32_t PreCheckPlatform()
{
    if (Platform::instance()->CheckIfPlatformExist()) {
        return ARGPARSE_OK;
    }
    CmdLog::CmdErrorLog("Acp is not supported on the current platform type.");
    return ARGPARSE_ERROR;
}

int32_t WaitRunningProcess(std::string processUsage, int32_t& taskPid)
{
    if (taskPid == MSVP_PROCESS) {
        MSPROF_LOGE("[WaitRunningProcess] Invalid task pid.");
        return PROFILING_FAILED;
    }
    bool isExited = false;
    int32_t exitCode = 0;
    int32_t ret = PROFILING_SUCCESS;
    static const int32_t SLEEP_INTERVAL_US = 100000; // 0.1s

    for (;;) {
        ret = analysis::dvvp::common::utils::Utils::WaitProcess(taskPid, isExited, exitCode, false);
        if (ret != PROFILING_SUCCESS) {
            MSPROF_LOGE("Failed to wait %s process %d to exit, ret=%d", processUsage.c_str(), taskPid, ret);
            return ret;
        }
        if (isExited) {
            const int32_t waitStatus = exitCode;
            const bool terminatedBySignal = WIFSIGNALED(waitStatus);
            if (WIFEXITED(waitStatus)) {
                exitCode = WEXITSTATUS(waitStatus);
            } else if (terminatedBySignal) {
                exitCode = WTERMSIG(waitStatus);
            }
            MSPROF_EVENT(
                "%s process %d exited, wait status:%d, exit code:%d", processUsage.c_str(), taskPid, waitStatus,
                exitCode);
            if (exitCode != 0) {
                if (terminatedBySignal) {
                    MSPROF_LOGW(
                        "An exception has occurred in process %s, terminated by signal: %d.", processUsage.c_str(),
                        exitCode);
                    CmdLog::CmdWarningLog(
                        "An exception has occurred in process %s, terminated by signal: %d.", processUsage.c_str(),
                        exitCode);
                } else {
                    MSPROF_LOGW(
                        "An exception has occurred in process %s, exit code: %d.", processUsage.c_str(), exitCode);
                    CmdLog::CmdWarningLog(
                        "An exception has occurred in process %s, exit code: %d.", processUsage.c_str(), exitCode);
                }
                return PROFILING_FAILED;
            }
            return PROFILING_SUCCESS;
        }
        analysis::dvvp::common::utils::Utils::UsleepInterupt(SLEEP_INTERVAL_US);
    }
}

/**
 * @brief subcommand "profile" execution function
 * @param [in] profCommand: instance of Argparser
 * @return: PROFILING_SUCCESS
            PROFILING_FAILED
 */
int32_t ProfileCommandRun(Argparser& profCommand)
{
    std::string path = profCommand.GetOption("output");
    SHARED_PTR_ALIA<analysis::dvvp::message::ProfileParams> params;
    MSVP_MAKE_SHARED0(params, analysis::dvvp::message::ProfileParams, return PROFILING_FAILED);
    params->ai_core_metrics = profCommand.GetOption("aic-metrics");
    params->aicScale = profCommand.GetOption("aic-scale");
    params->instrProfiling = profCommand.GetOption("instr-profiling");
    params->pcSampling = profCommand.GetOption("pc-sampling");
    params->result_dir = path;
    if (params->result_dir.empty()) {
        params->result_dir = Utils::CanonicalizePath("./");
    }
    params->application = profCommand.appArgs;
    if (params->instrProfiling.compare("on") == 0 && params->pcSampling.compare("on") == 0) {
        CmdLog::CmdErrorLog("Start profiling failed because instr-profiling and pc-sampling switches"
                            " have been enabled together.");
        return PROFILING_FAILED;
    }
    int32_t taskPid = MSVP_PROCESS;
    int32_t fdPipe = -1;
    int32_t ret = AcpPipeWrite(params, fdPipe);
    if (ret != PROFILING_SUCCESS) {
        MSPROF_LOGE("Failed to write pipe");
        return PROFILING_FAILED;
    }
    params->app_env += ";ACL_API_INJECTION=" + GetProfinjLibPath();
    params->app_env += ";ACP_PIPE_FD=" + std::to_string(fdPipe);
    MM_SYS_SET_ENV(MM_ENV_ACP_PIPE_FD, std::to_string(fdPipe).c_str(), 1, ret);
    FUNRET_CHECK_EXPR_ACTION(ret != EOK, return PROFILING_FAILED, "Failed to set environment variable ACP_PIPE_FD.");
    CmdLog::CmdInfoLog("Start profiling....");
    ret = analysis::dvvp::app::Application::LaunchApp(params, taskPid);
    if (ret != PROFILING_SUCCESS) {
        MSPROF_LOGE("Failed to launch app");
        return PROFILING_FAILED;
    }
    ret = WaitRunningProcess("App", taskPid);
    if (ret != PROFILING_SUCCESS) {
        MSPROF_LOGE("Failed to wait process %d to exit, ret=%d", taskPid, ret);
        return PROFILING_FAILED;
    }
    return PROFILING_SUCCESS;
}

/**
 * @brief building the acp command-line app with argparse
 * @param [in] commandName: acp name
 * @return: Argparser
 */
Argparser AcpCommandBuild(const std::string commandName)
{
    if (Platform::instance()->Init() != PROFILING_SUCCESS) {
        MSPROF_LOGE("Failed to init platform.");
    }
    const std::string profileName = "profile";
    const std::string subcmdName = commandName + " " + profileName;
    const std::string profUsageMsg = "./" + subcmdName + " [--options] [app]";
    std::vector<std::string> aicMetricsRange = {"ArithmeticUtilization", "PipeUtilization", "Memory", "MemoryL0",
                                                "ResourceConflictRatio", "MemoryUB",        "L2Cache"};
    UtilsStringBuilder<std::string> builder;
    std::string aicMetricsHelpMsg = "The aic metrics groups, include " + builder.Join(aicMetricsRange, ", ") + ".\n" +
                                    "\t\t\t\t\t\t   the default value is PipeUtilization. " +
                                    "Additionally, if need customize metrics events, input format of Custom:"
                                    "<event id>,<event id>.";
    std::string aicScaleHelpMsg = "Control if need collect partial op, input all or partial, "
                                  "the default value is all.";
    std::vector<std::string> aicScaleRange = {"all", "partial"};
    std::vector<std::string> onOffRange = {"on", "off"};
    auto profileCommand = Argparser("Profile single operator.")
                              .SetProgramName(subcmdName)
                              .SetUsage(profUsageMsg)
                              .AddOption("help", "Show this help message.", "")
                              .AddOption("aic-metrics", aicMetricsHelpMsg, "PipeUtilization", CheckAcpMetricsIsValid);

    if (Platform::instance()->CheckIfSupport(PLATFORM_AICSCALE_ACP)) {
        profileCommand.AddOption("aic-scale", aicScaleHelpMsg, "all", aicScaleRange);
    }
    if (Platform::instance()->CheckIfSupport(PLATFORM_TASK_INSTR_PROFILING)) {
        profileCommand.AddOption(
            "instr-profiling", "Show instr profiling data, the default value is off.", "off", onOffRange);
    }
    if (Platform::instance()->CheckIfSupport(PLATFORM_TASK_PC_SAMPLING)) {
        profileCommand.AddOption("pc-sampling", "Show pc sampling data, the default value is off.", "off", onOffRange);
    }
    profileCommand
        .AddOption("output", "Specify the directory that is used for storing data results.", "", CheckOutputValid)
        .AddRearAppSupport()
        .BindExecute(ProfileCommandRun);

    const std::string usageMsg = "./" + commandName + " [subcommand] [--options]";
    auto acpCommand = Argparser("acp cmd.")
                          .SetProgramName(commandName)
                          .SetUsage(usageMsg)
                          .AddOption("help", "Show this help message.", "")
                          .BindPreCheck(PreCheckPlatform)
                          .AddSubCommand(profileName, profileCommand);
    return acpCommand;
}
} // namespace Acp
} // namespace Dvvp
} // namespace Collector
