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

#include "dump_proto_to_json.h"
#include "dump_proto_output_path.h"
#include <stdlib.h>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <google/protobuf/util/json_util.h>
#include "securec.h"
#include "proto/proto_parse/dump_data.pb.h"

namespace {
// The parser does not print by itself. The reason of a failure is kept here and the
// caller logs it through its own log interface.
thread_local std::string g_lastErrorMsg;

template <typename... Args>
int32_t ReportError(Args&&... args)
{
    std::ostringstream msg;
    (msg << ... << args);
    g_lastErrorMsg = msg.str();
    return -1;
}
} // namespace

const char* GetLastParseErrorMsg(void) { return g_lastErrorMsg.c_str(); }

static int32_t SaveToFile(std::string& jsonData, std::string path)
{
    std::string directory;
    std::string filename;
    if (!SplitDumpOutputPath(path, directory, filename)) {
        return ReportError("Failed to split output path, path: ", path);
    }
    char* canonicalPath = realpath(directory.c_str(), nullptr);
    if (canonicalPath == nullptr) {
        return ReportError("Failed to get canonical path, directory: ", directory, ", ", strerror(errno));
    }
    std::string jsonPath = JoinCanonicalOutputPath(canonicalPath, filename);
    free(canonicalPath);
    std::ofstream jsonFile(jsonPath);
    if (!jsonFile.is_open()) {
        return ReportError("Failed to open json file, path:", path, ", ", strerror(errno));
    }
    jsonFile << jsonData;
    jsonFile.close();
    return 0;
}

int32_t ParseDumpProtoToJson(const char* data, size_t dataLength, const char* path)
{
    g_lastErrorMsg.clear();
    if (data == nullptr || path == nullptr) {
        return ReportError(
            "Input param check failed, data:", data != nullptr ? "non-null" : "null", ", dataLength:", dataLength,
            ", path:", path != nullptr ? path : "null");
    }
    if (dataLength < sizeof(uint64_t)) {
        return ReportError(
            "Input param check failed, dataLength must be greater than or equal to ", sizeof(uint64_t),
            " bytes, get dataLength: ", dataLength, " bytes");
    }
    uint64_t headLength = 0;
    errno_t copyRet = memcpy_s(&headLength, sizeof(headLength), data, sizeof(headLength));
    if (copyRet != EOK) {
        return ReportError("Failed to copy head length, error:", copyRet);
    }
    if (headLength > dataLength - sizeof(uint64_t)) {
        return ReportError(
            "Input param check failed, dataLength needs to be greater than or equal to headLength(", headLength, ") + ",
            sizeof(uint64_t), " bytes, get dataLength: ", dataLength, " bytes");
    }
    std::string protoData(data + sizeof(uint64_t), headLength);

    toolkit::dumpdata::DumpData dumpData;
    bool ret = dumpData.ParseFromString(protoData);
    if (!ret) {
        return ReportError("Failed to parse proto data, headLength: ", headLength, ", json file: ", path);
    }
    google::protobuf::util::JsonPrintOptions options;
    options.always_print_primitive_fields = true;
    options.always_print_enums_as_ints = true;
    options.preserve_proto_field_names = true;
    std::string jsonData;
    auto status = google::protobuf::util::MessageToJsonString(dumpData, &jsonData, options);
    if (!status.ok()) {
        return ReportError("Failed to convert proto data to json, json file: ", path);
    }

    return SaveToFile(jsonData, path);
}
