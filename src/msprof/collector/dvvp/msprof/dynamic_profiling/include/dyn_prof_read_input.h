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
#ifndef DYN_PROF_READ_INPUT_H
#define DYN_PROF_READ_INPUT_H

#include <sys/select.h>
#include <sys/time.h>
#include <unistd.h>
#include <cerrno>
#include <array>
#include <chrono>
#include <cstdint>
#include <string>

// Results of DynProfClient::TryReadInputCmd other than the length of the line
// it read (0 for an empty line).
// Nothing arrived within the wait window, or the bytes read so far do not
// contain a newline. stdin is still usable and the caller should keep waiting.
// An unfinished line stays in the caller-owned buffer passed to
// ReadReadyInputLine; select being readable does not mean a full line is in.
constexpr int DYN_PROF_READ_INPUT_TIMEOUT = -1;
// stdin reached EOF. The fd stays readable, so waiting again would return at
// once and spin: the caller must stop reading. A trailing partial line is
// delivered once before this code, the same way getline does. A non-EOF read
// error is DYN_PROF_READ_INPUT_READ_FAIL, not this code.
constexpr int DYN_PROF_READ_INPUT_EOF = -2;
// select() failed with an error that does not heal by itself (such as EBADF),
// or the fd cannot be used with select() at all. Same consequence as EOF: the
// caller must stop reading instead of spinning on the failing call.
// errno at the return is the failure's errno (EBADF if select() was not
// called). Copy it before any later call; do not read errno again at the log.
constexpr int DYN_PROF_READ_INPUT_ERROR = -3;
// read() failed and the fd is not at EOF. Distinct from
// DYN_PROF_READ_INPUT_ERROR so a read failure is not described as select()
// failing. Same consequence: stop reading. EOF stays DYN_PROF_READ_INPUT_EOF.
// ReadErrorToCode copies errno into the caller's readErrno before returning.
// Later calls may change errno. The log must use that copy, not errno.
constexpr int DYN_PROF_READ_INPUT_READ_FAIL = -4;
// WaitForInputFd gave up because select() kept returning EINTR before the
// deadline. Distinct from DYN_PROF_READ_INPUT_ERROR: the fd is not known to be
// broken, but retrying the wait immediately would spin and Run() would not
// get to leave the input loop. errno at the WaitForInputFd return is EINTR.
constexpr int DYN_PROF_READ_INPUT_EINTR = -5;
// Pending bytes with no newline, or one finished line, grew past
// DYN_PROF_READ_PENDING_MAX. read() succeeded, so this is not
// DYN_PROF_READ_INPUT_READ_FAIL. The buffer is dropped. The caller must stop:
// waiting again would keep reading a line that will not be accepted.
// -6 stays DYN_PROF_WAIT_EINTR_LIMIT, which is not a TryReadInputCmd code.
constexpr int DYN_PROF_READ_INPUT_TOO_LONG = -7;

// WaitForInputFd return when EINTR retries exceed the cap. Not a select()
// result, and not one of the TryReadInputCmd codes. MapWaitResult turns it
// into DYN_PROF_READ_INPUT_EINTR.
constexpr int DYN_PROF_WAIT_EINTR_LIMIT = -6;
// One command wait must not absorb a signal storm. Past this many EINTRs the
// wait returns DYN_PROF_WAIT_EINTR_LIMIT even if the deadline is still ahead.
constexpr int DYN_PROF_WAIT_EINTR_MAX = 32;
// Unfinished line kept across waits. No newline after this many bytes, or a
// finished line longer than this, returns DYN_PROF_READ_INPUT_TOO_LONG.
// The buffer is cleared and cannot grow without bound.
constexpr size_t DYN_PROF_READ_PENDING_MAX = 4096;

namespace DynProfInputDetail {
constexpr int WAIT_RETRY = -3;
constexpr size_t READ_CHUNK = 512;
constexpr int64_t US_PER_SEC = 1000000;

inline int64_t MonotonicUs()
{
    const auto now = std::chrono::steady_clock::now().time_since_epoch();
    return std::chrono::duration_cast<std::chrono::microseconds>(now).count();
}

inline int64_t TimeoutDeadlineUs(timeval timeout)
{
    const int64_t startUs = MonotonicUs();
    if (timeout.tv_sec < 0 || timeout.tv_usec < 0) {
        return startUs;
    }
    return startUs + static_cast<int64_t>(timeout.tv_sec) * US_PER_SEC + static_cast<int64_t>(timeout.tv_usec);
}

// A zero remain still has to be handed to select(). Skipping that call would
// hide EBADF and would also miss data that is already readable.
inline void FillRemain(int64_t deadlineUs, timeval& remain)
{
    const int64_t nowUs = MonotonicUs();
    if (nowUs >= deadlineUs) {
        remain.tv_sec = 0;
        remain.tv_usec = 0;
        return;
    }
    const int64_t remainUs = deadlineUs - nowUs;
    remain.tv_sec = static_cast<time_t>(remainUs / US_PER_SEC);
    remain.tv_usec = static_cast<suseconds_t>(remainUs % US_PER_SEC);
}

inline int SelectInputFd(int fd, timeval& remain)
{
    fd_set fdSet;
    FD_ZERO(&fdSet);
    FD_SET(fd, &fdSet);
    return select(fd + 1, &fdSet, nullptr, nullptr, &remain);
}

inline int SelectFailed(int& eintrCount)
{
    if (errno != EINTR) {
        return -1;
    }
    ++eintrCount;
    if (eintrCount > DYN_PROF_WAIT_EINTR_MAX) {
        errno = EINTR;
        return DYN_PROF_WAIT_EINTR_LIMIT;
    }
    return WAIT_RETRY;
}

inline int OneWaitStep(int fd, int64_t deadlineUs, int& eintrCount)
{
    timeval remain = {};
    FillRemain(deadlineUs, remain);
    const int ret = SelectInputFd(fd, remain);
    if (ret < 0) {
        return SelectFailed(eintrCount);
    }
    return ret;
}

inline int WaitLoop(int fd, int64_t deadlineUs, int& eintrCount)
{
    eintrCount = 0;
    int ret = WAIT_RETRY;
    while (ret == WAIT_RETRY) {
        ret = OneWaitStep(fd, deadlineUs, eintrCount);
    }
    return ret;
}

inline void StripTrailingCr(std::string& line)
{
    if (!line.empty() && line.back() == '\r') {
        line.pop_back();
    }
}

inline bool PopInputLine(std::string& pending, std::string& inputCmd)
{
    const std::string::size_type pos = pending.find('\n');
    if (pos == std::string::npos) {
        return false;
    }
    inputCmd.assign(pending, 0, pos);
    StripTrailingCr(inputCmd);
    pending.erase(0, pos + 1);
    return true;
}

inline int AcceptInputLine(std::string& pending, std::string& inputCmd, size_t* lineLength)
{
    if (inputCmd.size() <= DYN_PROF_READ_PENDING_MAX) {
        return 0;
    }
    // Caller logs this after the buffers are cleared, so copy it first.
    if (lineLength != nullptr) {
        *lineLength = inputCmd.size();
    }
    inputCmd.clear();
    pending.clear();
    return DYN_PROF_READ_INPUT_TOO_LONG;
}

inline int TakeInputLine(std::string& pending, std::string& inputCmd, size_t* lineLength)
{
    if (PopInputLine(pending, inputCmd)) {
        return AcceptInputLine(pending, inputCmd, lineLength);
    }
    inputCmd.clear();
    if (pending.size() > DYN_PROF_READ_PENDING_MAX) {
        // Unfinished: the length is pending before it is dropped.
        if (lineLength != nullptr) {
            *lineLength = pending.size();
        }
        pending.clear();
        return DYN_PROF_READ_INPUT_TOO_LONG;
    }
    return DYN_PROF_READ_INPUT_TIMEOUT;
}

// EINTR and EAGAIN transfer no bytes, so a partial line already buffered stays.
// Returning timeout lets Run() notice Stop() between waits. Any other errno is
// a real read failure: copy it into readErrno here, before any later call.
// Retryable errno values are not read failures and must not be published.
inline int ReadErrorToCode(int& readErrno)
{
    const int savedErrno = errno;
    if (savedErrno == EINTR || savedErrno == EAGAIN || savedErrno == EWOULDBLOCK) {
        return DYN_PROF_READ_INPUT_TIMEOUT;
    }
    readErrno = savedErrno;
    return DYN_PROF_READ_INPUT_READ_FAIL;
}

inline int FinishAtEof(std::string& pending, std::string& inputCmd)
{
    if (pending.empty()) {
        inputCmd.clear();
        return DYN_PROF_READ_INPUT_EOF;
    }
    inputCmd.swap(pending);
    pending.clear();
    StripTrailingCr(inputCmd);
    return 0;
}

inline int ReadInputFdOnce(int fd, std::string& pending, std::string& inputCmd, size_t* lineLength, int* readErrno)
{
    std::array<char, READ_CHUNK> chunk{};
    const ssize_t nread = ::read(fd, chunk.data(), chunk.size());
    if (nread < 0) {
        // Snapshot errno before clear(). A later call must not replace the value the log prints.
        int discarded = 0;
        int* slot = readErrno != nullptr ? readErrno : &discarded;
        const int code = ReadErrorToCode(*slot);
        inputCmd.clear();
        return code;
    }
    if (nread == 0) {
        return FinishAtEof(pending, inputCmd);
    }
    pending.append(chunk.data(), static_cast<size_t>(nread));
    return TakeInputLine(pending, inputCmd, lineLength);
}

inline int MapWaitFailure(int waitRet, int& waitErrno)
{
    waitErrno = errno;
    if (waitRet == DYN_PROF_WAIT_EINTR_LIMIT) {
        return DYN_PROF_READ_INPUT_EINTR;
    }
    return DYN_PROF_READ_INPUT_ERROR;
}
} // namespace DynProfInputDetail

// Wait until fd is readable, or the timeout expires.
// Returns >0 if ready, 0 on timeout, -1 if fd is negative or >= FD_SETSIZE
// (FD_SET would write past the fd_set) or select() failed for good.
// EINTR does not use the timeout value select() may write back: the deadline
// is an absolute monotonic time, recomputed after every interrupt. After
// DYN_PROF_WAIT_EINTR_MAX interrupts the wait returns DYN_PROF_WAIT_EINTR_LIMIT
// and errno is EINTR, so the caller can leave the input loop instead of
// spinning. On any other failure errno is already the value to log.
// When eintrCountOut is not null, it receives the EINTR count for this wait,
// including the interrupt that crossed the cap.
inline int WaitForInputFd(int fd, timeval timeout, int* eintrCountOut)
{
    if (fd < 0 || fd >= FD_SETSIZE) {
        errno = EBADF;
        return -1;
    }
    int eintrCount = 0;
    const int ret = DynProfInputDetail::WaitLoop(fd, DynProfInputDetail::TimeoutDeadlineUs(timeout), eintrCount);
    if (eintrCountOut != nullptr) {
        *eintrCountOut = eintrCount;
    }
    return ret;
}

inline int WaitForInputFd(int fd, timeval timeout) { return WaitForInputFd(fd, timeout, nullptr); }

// True when pending already holds a full line, including one left over from a
// previous read that carried more than one newline. The caller must not block
// in select or read while this is true.
inline bool HasBufferedInputLine(const std::string& pending) { return pending.find('\n') != std::string::npos; }

// Read whatever the fd has ready, or pop a line already buffered.
// Call this only after WaitForInputFd reported the fd readable, unless
// HasBufferedInputLine is true (then no read is done). Returns 0 and the line
// without the newline. A short read that does not finish a line leaves those
// bytes in pending and returns DYN_PROF_READ_INPUT_TIMEOUT; it does not block
// waiting for the rest. EOF with an unfinished line returns that line once.
// The next call then returns DYN_PROF_READ_INPUT_EOF. Input longer than
// DYN_PROF_READ_PENDING_MAX returns DYN_PROF_READ_INPUT_TOO_LONG. When
// lineLength is not null, it receives the length copied before the buffers
// are cleared: pending.size() if the line is unfinished, inputCmd.size() if
// the line is finished. A failed read() returns DYN_PROF_READ_INPUT_READ_FAIL.
// When readErrno is not null, a real read() failure stores the errno copied in
// ReadErrorToCode. EOF, timeout, and an overlong line do not write it.
inline int ReadReadyInputLine(int fd, std::string& pending, std::string& inputCmd, size_t* lineLength, int* readErrno)
{
    if (DynProfInputDetail::PopInputLine(pending, inputCmd)) {
        return DynProfInputDetail::AcceptInputLine(pending, inputCmd, lineLength);
    }
    return DynProfInputDetail::ReadInputFdOnce(fd, pending, inputCmd, lineLength, readErrno);
}

inline int ReadReadyInputLine(int fd, std::string& pending, std::string& inputCmd, size_t* lineLength)
{
    return ReadReadyInputLine(fd, pending, inputCmd, lineLength, nullptr);
}

inline int ReadReadyInputLine(int fd, std::string& pending, std::string& inputCmd)
{
    return ReadReadyInputLine(fd, pending, inputCmd, nullptr);
}

// Map a WaitForInputFd result onto a TryReadInputCmd code.
// Returns 0 when the fd is readable and the caller should read. Timeout and
// failures are negative. errno is copied into waitErrno only for failures,
// and only here, immediately after the wait.
inline int MapWaitResult(int waitRet, int& waitErrno)
{
    if (waitRet > 0) {
        return 0;
    }
    if (waitRet == 0) {
        return DYN_PROF_READ_INPUT_TIMEOUT;
    }
    return DynProfInputDetail::MapWaitFailure(waitRet, waitErrno);
}

// Loop policy for the caller of TryReadInputCmd (DynProfClient::Run). Returns
// true only for "nothing complete arrived within the wait window", the one
// result that is worth waiting again. Every other negative result means
// reading cannot make progress anymore, and waiting again would spin.
inline bool ShouldRetryReadInput(int ret) { return ret == DYN_PROF_READ_INPUT_TIMEOUT; }

#endif
