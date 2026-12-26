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
#ifndef MSPROF_FTRACE_COLLECTOR_FTRACE_OUTPUT_H
#define MSPROF_FTRACE_COLLECTOR_FTRACE_OUTPUT_H

#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include <cerrno>
#include <cstdint>
#include <string>

#include "file_owner.h"

namespace Ftrace {
// The collector runs as root while -o is supplied by the invoking user. Every path component of
// the output directory is opened relative to a held dirfd with O_NOFOLLOW, so replacing any
// component with a symlink between two opens fails instead of redirecting the write.
// The leaf is opened with openat() from that dirfd; a new leaf is created with O_EXCL, and an
// existing leaf must be a single-link regular file owned by the invoking user.
inline bool NextPathComponent(const std::string& path, size_t& pos, std::string& component)
{
    pos = path.find_first_not_of('/', pos);
    if (pos >= path.size()) {
        return false;
    }
    const size_t end = path.find('/', pos);
    const bool found = end != std::string::npos;
    component = path.substr(pos, found ? end - pos : std::string::npos);
    pos = found ? pos + component.size() + 1 : path.size();
    return true;
}

inline int32_t OpenStartDirectory(const std::string& dirPath)
{
    if (!dirPath.empty() && dirPath[0] == '/') {
        return open("/", O_PATH | O_DIRECTORY | O_CLOEXEC);
    }
    return open(".", O_PATH | O_DIRECTORY | O_CLOEXEC);
}

inline int32_t OpenDirectoryNoFollow(const std::string& dirPath)
{
    int32_t dirFd = OpenStartDirectory(dirPath);
    if (dirFd < 0) {
        return -1;
    }
    size_t pos = 0;
    std::string component;
    while (NextPathComponent(dirPath, pos, component)) {
        const int32_t nextFd = openat(dirFd, component.c_str(), O_PATH | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        const int32_t errorNumber = errno;
        close(dirFd);
        if (nextFd < 0) {
            errno = errorNumber;
            return -1;
        }
        dirFd = nextFd;
    }
    return dirFd;
}

inline bool SplitOutputPath(const std::string& path, std::string& dirPath, std::string& leaf)
{
    const size_t slash = path.find_last_of('/');
    if (slash == std::string::npos) {
        dirPath = ".";
        leaf = path;
        return !leaf.empty();
    }
    if (slash + 1 >= path.size()) {
        return false;
    }
    dirPath = (slash == 0) ? "/" : path.substr(0, slash);
    leaf = path.substr(slash + 1);
    return true;
}

inline int32_t OpenLeafNoFollow(int32_t dirFd, const std::string& leaf, bool append, mode_t createMode, bool& created)
{
    int32_t flags = O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK;
    if (append) {
        flags |= O_APPEND;
    }
    created = true;
    const int32_t newFd = openat(dirFd, leaf.c_str(), flags | O_CREAT | O_EXCL, createMode);
    if (newFd >= 0) {
        return newFd;
    }
    if (errno != EEXIST) {
        created = false;
        return -1;
    }
    created = false;
    return openat(dirFd, leaf.c_str(), flags, createMode);
}

inline bool ReadOutputStat(int32_t fd, struct stat& st) { return fstat(fd, &st) == 0; }

inline bool IsOutputFileTypeOk(const struct stat& st)
{
    if (!S_ISREG(st.st_mode)) {
        errno = EINVAL;
        return false;
    }
    if (st.st_nlink != 1) {
        errno = EMLINK;
        return false;
    }
    return true;
}

inline bool IsOwnedByCaller(const struct stat& st, bool created, uid_t expectedUid)
{
    return created || st.st_uid == expectedUid;
}

inline bool ValidateOutputFile(int32_t fd, bool created, uid_t expectedUid)
{
    struct stat st {};
    if (!ReadOutputStat(fd, st)) {
        return false;
    }
    if (!IsOutputFileTypeOk(st)) {
        return false;
    }
    if (!IsOwnedByCaller(st, created, expectedUid)) {
        errno = EPERM;
        return false;
    }
    return true;
}

inline int32_t OpenVerifiedLeaf(int32_t dirFd, const std::string& leaf, bool append, mode_t createMode)
{
    bool created = false;
    const int32_t fd = OpenLeafNoFollow(dirFd, leaf, append, createMode, created);
    const int32_t openError = errno;
    close(dirFd);
    if (fd < 0) {
        errno = openError;
        return -1;
    }
    if (!ValidateOutputFile(fd, created, InvokingUid())) {
        const int32_t errorNumber = errno;
        close(fd);
        errno = errorNumber;
        return -1;
    }
    return fd;
}

inline int32_t OpenVerifiedOutputFile(const std::string& path, bool append, mode_t createMode)
{
    std::string dirPath;
    std::string leaf;
    if (!SplitOutputPath(path, dirPath, leaf)) {
        errno = EINVAL;
        return -1;
    }
    const int32_t dirFd = OpenDirectoryNoFollow(dirPath);
    if (dirFd < 0) {
        return -1;
    }
    return OpenVerifiedLeaf(dirFd, leaf, append, createMode);
}

inline int32_t TruncateOutputFile(int32_t fd)
{
    if (ftruncate(fd, 0) == 0) {
        return fd;
    }
    const int32_t errorNumber = errno;
    close(fd);
    errno = errorNumber;
    return -1;
}

inline int32_t OpenOutputFile(const std::string& path, bool append, mode_t createMode)
{
    const int32_t fd = OpenVerifiedOutputFile(path, append, createMode);
    if (fd < 0) {
        return -1;
    }
    if (append) {
        return fd;
    }
    return TruncateOutputFile(fd);
}

inline ssize_t WriteOnce(int32_t fd, const char* data, size_t length)
{
    ssize_t ret = 0;
    do {
        ret = write(fd, data, length);
    } while (ret < 0 && errno == EINTR);
    if (ret == 0) {
        errno = EIO;
    }
    return ret;
}

inline bool WriteAll(int32_t fd, const std::string& content)
{
    size_t written = 0;
    while (written < content.size()) {
        const ssize_t ret = WriteOnce(fd, content.data() + written, content.size() - written);
        if (ret <= 0) {
            return false;
        }
        written += static_cast<size_t>(ret);
    }
    return true;
}

inline bool FinishOutputFile(int32_t fd, bool ok)
{
    GiveBackOwnership(fd);
    if (close(fd) != 0) {
        return false;
    }
    return ok;
}
} // namespace Ftrace

#endif // MSPROF_FTRACE_COLLECTOR_FTRACE_OUTPUT_H
