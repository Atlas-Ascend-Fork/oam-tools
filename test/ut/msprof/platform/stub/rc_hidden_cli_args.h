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

#ifndef DVVP_TEST_STUB_PLATFORM_RC_HIDDEN_CLI_ARGS_H
#define DVVP_TEST_STUB_PLATFORM_RC_HIDDEN_CLI_ARGS_H
#include <string>
#include <vector>

namespace Dvvp {
namespace Collect {
namespace Platform {
// msprof long option names that each RC form hides from users. The names follow the msprofbin long
// option table, which maps them back to its own argument ids. Groups shared by several forms are
// declared once and composed per chip id, so no list repeats another one line by line.
inline void AppendRcCliArgs(std::vector<std::string>& args, const std::vector<std::string>& group)
{
    args.insert(args.end(), group.begin(), group.end());
}

inline const std::vector<std::string>& RcAivCliArgs()
{
    static const std::vector<std::string> args = {"ai-vector-core", "aiv-freq", "aiv-mode", "aiv-metrics"};
    return args;
}

inline const std::vector<std::string>& RcAnalysisCliArgs()
{
    static const std::vector<std::string> args = {"parse",    "query",       "export",  "iteration-id",
                                                  "model-id", "python-path", "analyze", "rule"};
    return args;
}

inline const std::vector<std::string>& RcDynProfCliArgs()
{
    static const std::vector<std::string> args = {"dynamic", "pid", "delay", "duration"};
    return args;
}

inline const std::vector<std::string>& RcCollectCliArgs()
{
    static const std::vector<std::string> args = [] {
        std::vector<std::string> list = {"sys-io-profiling",
                                         "sys-io-sampling-freq",
                                         "sys-interconnection-profiling",
                                         "sys-interconnection-freq",
                                         "aicpu",
                                         "task-block",
                                         "instr-profiling",
                                         "instr-profiling-freq"};
        AppendRcCliArgs(list, RcDynProfCliArgs());
        AppendRcCliArgs(list, {"sys-lp", "sys-lp-freq", "sys-mem-serviceflow"});
        return list;
    }();
    return args;
}

// chip id 2
inline const std::vector<std::string>& RcHiddenCliArgs()
{
    static const std::vector<std::string> args = [] {
        std::vector<std::string> list = RcCollectCliArgs();
        AppendRcCliArgs(list, RcAnalysisCliArgs());
        AppendRcCliArgs(list, {"optype"});
        return list;
    }();
    return args;
}

// chip id 12: chip id 2 list plus the aiv group
inline const std::vector<std::string>& RcLiteHiddenCliArgs()
{
    static const std::vector<std::string> args = [] {
        std::vector<std::string> list = RcHiddenCliArgs();
        AppendRcCliArgs(list, RcAivCliArgs());
        return list;
    }();
    return args;
}

// chip id 11: the collect and analysis groups with the aiv, host-sys and model-execution
// switches, and without the optype switch that only chip id 2 and chip id 12 hide
inline const std::vector<std::string>& RcMiniV3HiddenCliArgs()
{
    static const std::vector<std::string> args = [] {
        std::vector<std::string> list = RcCollectCliArgs();
        AppendRcCliArgs(list, RcAnalysisCliArgs());
        AppendRcCliArgs(list, RcAivCliArgs());
        AppendRcCliArgs(list, {"host-sys", "host-sys-pid", "model-execution"});
        return list;
    }();
    return args;
}

// chip id 17 and chip id 18 share one list: the aiv group plus the task, io, dynamic profiling and
// dvpp switches that the v2 form does not support
inline const std::vector<std::string>& RcV2HiddenCliArgs()
{
    static const std::vector<std::string> args = [] {
        std::vector<std::string> list = RcAivCliArgs();
        AppendRcCliArgs(list, {"aicpu", "sys-io-profiling"});
        AppendRcCliArgs(list, RcDynProfCliArgs());
        AppendRcCliArgs(list, {"dvpp-profiling", "dvpp-freq", "hccl", "model-execution", "instr-profiling-freq"});
        return list;
    }();
    return args;
}
} // namespace Platform
} // namespace Collect
} // namespace Dvvp
#endif
