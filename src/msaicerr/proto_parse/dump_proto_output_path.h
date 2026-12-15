/*
 * Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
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
#ifndef DUMP_PROTO_OUTPUT_PATH_H
#define DUMP_PROTO_OUTPUT_PATH_H

#include <string>

// Split an output path into a directory for realpath() and a file name.
// A bare file name (no '/') uses the current directory. A path under the
// root directory keeps directory "/". Empty paths and trailing slashes fail.
inline bool SplitDumpOutputPath(const std::string& path, std::string& directory, std::string& filename)
{
    if (path.empty()) {
        return false;
    }
    const auto index = path.find_last_of('/');
    if (index == std::string::npos) {
        directory = ".";
        filename = path;
        return true;
    }
    if (index == 0) {
        directory = "/";
        filename = path.substr(1);
        return !filename.empty();
    }
    directory = path.substr(0, index);
    filename = path.substr(index + 1);
    return !filename.empty();
}

inline std::string JoinCanonicalOutputPath(const char* canonicalDir, const std::string& filename)
{
    std::string jsonPath = (canonicalDir != nullptr) ? canonicalDir : "";
    if (jsonPath.empty() || jsonPath.back() != '/') {
        jsonPath += '/';
    }
    jsonPath += filename;
    return jsonPath;
}

#endif
