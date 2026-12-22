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
#ifndef COLLECTOR_DVVP_COMMON_SOCKET_LOCAL_SOCKET_KEY_H
#define COLLECTOR_DVVP_COMMON_SOCKET_LOCAL_SOCKET_KEY_H

#include <sys/un.h>
#include <string>

// A UNIX domain path must be non-empty and fit in sockaddr_un::sun_path,
// including the terminating NUL. Oversized keys make strcpy_s fail, but
// Create/Connect still passed offsetof(sockaddr_un, sun_path) + 1 + key.size()
// to the kernel as addrlen.
namespace analysis {
namespace dvvp {
namespace common {
namespace socket {
inline bool IsLocalSocketKeyAllowed(const std::string& key)
{
    return !key.empty() && key.size() < sizeof(sockaddr_un::sun_path);
}
} // namespace socket
} // namespace common
} // namespace dvvp
} // namespace analysis

#endif
