# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Host-side coverage for DynProfClient::TryReadInputCmd I/O policy.

TryReadInputCmd must tell "nothing complete arrived yet" (a select timeout, or
a read that did not finish a line) apart from "stdin is gone" (EOF, a
wait/select error, a read failure, an overlong line, or too many EINTR):
waiting again on the latter only spins. Partial lines stay in a buffer and are
split with read, not getline. Wait failures, EINTR limits, read failures, and
overlong lines are different logs. The EINTR and overlong logs include the
measured count or length and the cap. A read() failure also logs the errno
copied in ReadErrorToCode; other results do not invent one. EOF stays an INFO
event. This test compiles the production header with g++ and drives pipes and
/dev/null, without the full msprof collector build.
Log wording is checked against dyn_prof_client_tool.cpp because that file
needs the collector log library. ReportInputFault is compiled from that file
with MSPROF_LOG* stubbed, so the exit reasons can be checked on stdout.
"""

from __future__ import annotations

import errno
import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HEADER = (
    ROOT
    / "src/msprof/collector/dvvp/msprof/dynamic_profiling/include/dyn_prof_read_input.h"
)
INCLUDE = ROOT / "src/msprof/collector/dvvp/msprof/dynamic_profiling/include"
CLIENT = (
    ROOT
    / "src/msprof/collector/dvvp/msprof/dynamic_profiling/src/dyn_prof_client_tool.cpp"
)
WAIT_FAIL_LOG = "wait for stdin input failed, errno:%d, exit dynamic profiler client."
READ_FAIL_LOG = (
    "read stdin line failed, ret:%d, errno:%d, exit dynamic profiler client."
)
READ_FAIL_BARE_LOG = "read stdin line failed, ret:%d, exit dynamic profiler client."
TOO_LONG_LOG = (
    "stdin line length %zu exceeds max %zu bytes, exit dynamic profiler client."
)
EOF_LOG = "stdin is closed, exit dynamic profiler client."
EINTR_LOG = "stdin wait interrupted %d times, exceeds max %d, errno:%d, exit dynamic profiler client."

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("g++"),
    reason="Linux g++ is required",
)

_DRIVER = textwrap.dedent(
    r"""
    #include "dyn_prof_def_tool.h"
    #include "dyn_prof_read_input.h"
    #include <signal.h>
    #include <sys/time.h>
    #include <unistd.h>
    #include <chrono>
    #include <cstdlib>
    #include <iostream>
    #include <string>

    // 只为防止回归成忙等时把测试挂死；正常路径一两圈就会结束。
    constexpr int MAX_ROUNDS = 100000;
    volatile sig_atomic_t g_alarmCount = 0;

    void OnAlarm(int)
    {
        g_alarmCount = g_alarmCount + 1;
    }

    std::string g_pending;

    // 与 DynProfClient::TryReadInputCmd 相同的等待和读取流程（省掉 Trim），返回值含义一致。
    int TryReadInput(std::string& line)
    {
        if (!HasBufferedInputLine(g_pending)) {
            timeval timeout = {Collector::Dvvp::DynProf::DYN_PROF_READ_INPUT_CMD_WAIT_TIME, 0};
            const int waitRet = WaitForInputFd(STDIN_FILENO, timeout);
            int waitErrno = 0;
            const int mapped = MapWaitResult(waitRet, waitErrno);
            if (mapped != 0) {
                return mapped;
            }
        }
        const int readRet = ReadReadyInputLine(STDIN_FILENO, g_pending, line);
        if (readRet < 0) {
            return readRet;
        }
        return static_cast<int>(line.size());
    }

    int main(int argc, char* argv[])
    {
        if (argc < 2) {
            return 2;
        }
        const std::string cmd = argv[1];
        if (cmd == "consts") {
            std::cout << DYN_PROF_READ_INPUT_TIMEOUT << "\t" << DYN_PROF_READ_INPUT_EOF << "\t"
                      << DYN_PROF_READ_INPUT_ERROR << "\t" << DYN_PROF_READ_INPUT_READ_FAIL << "\t"
                      << DYN_PROF_READ_INPUT_EINTR << "\t" << FD_SETSIZE << "\t"
                      << Collector::Dvvp::DynProf::DYN_PROF_READ_INPUT_CMD_WAIT_TIME << "\t"
                      << DYN_PROF_WAIT_EINTR_MAX << "\t" << DYN_PROF_WAIT_EINTR_LIMIT << "\t"
                      << DYN_PROF_READ_PENDING_MAX << "\t" << DYN_PROF_READ_INPUT_TOO_LONG
                      << std::endl;
            return 0;
        }
        if (cmd == "retry") {
            std::cout << (ShouldRetryReadInput(std::atoi(argv[2])) ? 1 : 0) << std::endl;
            return 0;
        }
        if (cmd == "wait-timeout") {
            timeval timeout = {0, 200000};
            const int ret = WaitForInputFd(0, timeout);
            std::cout << ret << std::endl;
            return ret == 0 ? 0 : 1;
        }
        if (cmd == "wait-fd") {
            const int fd = std::atoi(argv[2]);
            timeval timeout = {0, 0};
            const int ret = WaitForInputFd(fd, timeout);
            std::cout << ret << std::endl;
            return ret == -1 ? 0 : 1;
        }
        if (cmd == "wait-interrupted") {
            // 不带 SA_RESTART，SIGALRM 才会让 select 返回 EINTR；每 50ms 一次，覆盖整个等待期
            struct sigaction action {};
            action.sa_handler = OnAlarm;
            sigemptyset(&action.sa_mask);
            action.sa_flags = 0;
            sigaction(SIGALRM, &action, nullptr);
            struct itimerval timer {};
            timer.it_interval.tv_usec = 50000;
            timer.it_value.tv_usec = 50000;
            setitimer(ITIMER_REAL, &timer, nullptr);
            const auto start = std::chrono::steady_clock::now();
            timeval timeout = {0, 300000};
            const int ret = WaitForInputFd(0, timeout);
            const auto elapsed = std::chrono::steady_clock::now() - start;
            const auto elapsedMs = std::chrono::duration_cast<std::chrono::milliseconds>(elapsed).count();
            std::cout << ret << "\t" << elapsedMs << "\t" << g_alarmCount << std::endl;
            return ret == 0 ? 0 : 1;
        }
        if (cmd == "read-line") {
            std::string pending;
            std::string line;
            const int ret = ReadReadyInputLine(STDIN_FILENO, pending, line);
            std::cout << ret << "\t" << line.size() << "\t" << line << std::endl;
            return ret == 0 ? 0 : 1;
        }
        if (cmd == "read-eof") {
            std::string pending;
            std::string line = "stale";
            // EOF 不是 read() 失败。哨兵必须原样留下，不能被写成某次 read 的 errno。
            int readErrno = 77;
            errno = 12345;
            const int ret = ReadReadyInputLine(STDIN_FILENO, pending, line, nullptr, &readErrno);
            errno = 0;
            std::cout << ret << "\t" << line.size() << "\t[" << line << "]\t" << readErrno << "\t" << errno
                      << std::endl;
            return ret == DYN_PROF_READ_INPUT_EOF && line.empty() && readErrno == 77 ? 0 : 1;
        }
        if (cmd == "select-then-read") {
            timeval timeout = {1, 0};
            const int waitRet = WaitForInputFd(STDIN_FILENO, timeout);
            if (waitRet <= 0) {
                std::cout << "wait " << waitRet << std::endl;
                return 1;
            }
            std::string pending;
            std::string line;
            const int readRet = ReadReadyInputLine(STDIN_FILENO, pending, line);
            std::cout << waitRet << "\t" << readRet << "\t" << line << std::endl;
            return readRet == 0 ? 0 : 1;
        }
        if (cmd == "map-wait") {
            const int waitRet = std::atoi(argv[2]);
            errno = std::atoi(argv[3]);
            int waitErrno = 0;
            const int mapped = MapWaitResult(waitRet, waitErrno);
            std::cout << mapped << "\t" << waitErrno << std::endl;
            return 0;
        }
        if (cmd == "partial") {
            alarm(2);
            int fds[2] = {-1, -1};
            if (pipe(fds) != 0) {
                return 1;
            }
            const char first[] = "sta";
            if (write(fds[1], first, sizeof(first) - 1) != static_cast<ssize_t>(sizeof(first) - 1)) {
                return 1;
            }
            timeval timeout = {1, 0};
            const int waitRet = WaitForInputFd(fds[0], timeout);
            std::string pending;
            std::string line = "stale";
            const auto start = std::chrono::steady_clock::now();
            const int readRet = ReadReadyInputLine(fds[0], pending, line);
            const auto elapsedMs =
                std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start)
                    .count();
            const auto pendingLen = pending.size();
            const auto lineLen = line.size();
            timeval again = {0, 100000};
            const int idle = WaitForInputFd(fds[0], again);
            const char rest[] = "rt\n";
            if (write(fds[1], rest, sizeof(rest) - 1) != static_cast<ssize_t>(sizeof(rest) - 1)) {
                return 1;
            }
            const int wait2 = WaitForInputFd(fds[0], timeout);
            const int read2 = ReadReadyInputLine(fds[0], pending, line);
            std::cout << waitRet << "\t" << readRet << "\t" << elapsedMs << "\t" << idle << "\t" << pendingLen
                      << "\t" << lineLen << "\t" << wait2 << "\t" << read2 << "\t" << line << std::endl;
            close(fds[0]);
            close(fds[1]);
            return 0;
        }
        if (cmd == "two-lines") {
            alarm(2);
            int fds[2] = {-1, -1};
            if (pipe(fds) != 0) {
                return 1;
            }
            const char data[] = "start\nstop\n";
            if (write(fds[1], data, sizeof(data) - 1) != static_cast<ssize_t>(sizeof(data) - 1)) {
                return 1;
            }
            close(fds[1]);
            fds[1] = -1;
            timeval timeout = {1, 0};
            const int waitRet = WaitForInputFd(fds[0], timeout);
            std::string pending;
            std::string line;
            const int firstRet = ReadReadyInputLine(fds[0], pending, line);
            const std::string firstLine = line;
            const auto start = std::chrono::steady_clock::now();
            const int secondRet = ReadReadyInputLine(fds[0], pending, line);
            const auto elapsedMs =
                std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start)
                    .count();
            std::cout << waitRet << "\t" << firstRet << "\t" << firstLine << "\t" << secondRet << "\t" << line
                      << "\t" << elapsedMs << std::endl;
            close(fds[0]);
            return 0;
        }
        if (cmd == "eof-partial") {
            alarm(2);
            std::string pending;
            std::string line;
            int rounds = 0;
            int ret = DYN_PROF_READ_INPUT_TIMEOUT;
            while (rounds < 5 && ret == DYN_PROF_READ_INPUT_TIMEOUT) {
                ++rounds;
                timeval timeout = {1, 0};
                const int waitRet = WaitForInputFd(STDIN_FILENO, timeout);
                if (waitRet <= 0) {
                    std::cout << "wait " << waitRet << std::endl;
                    return 1;
                }
                ret = ReadReadyInputLine(STDIN_FILENO, pending, line);
            }
            const std::string got = line;
            const int after = ReadReadyInputLine(STDIN_FILENO, pending, line);
            std::cout << ret << "\t" << got << "\t" << rounds << "\t" << after << std::endl;
            return 0;
        }
        if (cmd == "oversize") {
            alarm(2);
            int fds[2] = {-1, -1};
            if (pipe(fds) != 0) {
                return 1;
            }
            // "line" puts the newline in the read that crosses the cap, so the
            // finished line is rejected by AcceptInputLine. The default has no
            // newline: TakeInputLine rejects once pending grows past the cap.
            const bool withLine = argc > 2 && std::string(argv[2]) == "line";
            const std::string::size_type extra = withLine ? 1 : 512;
            std::string blob(DYN_PROF_READ_PENDING_MAX + extra, 'a');
            if (withLine) {
                blob.push_back('\n');
            }
            std::string::size_type off = 0;
            while (off < blob.size()) {
                const ssize_t nwrite = write(fds[1], blob.data() + off, blob.size() - off);
                if (nwrite < 0) {
                    return 1;
                }
                off += static_cast<std::string::size_type>(nwrite);
            }
            close(fds[1]);
            std::string pending;
            std::string line;
            size_t lineLength = 0;
            // 超长不是 read() 失败，不能顺手写下 errno。
            int readErrno = 77;
            int ret = DYN_PROF_READ_INPUT_TIMEOUT;
            int rounds = 0;
            while (rounds < 30 && ret == DYN_PROF_READ_INPUT_TIMEOUT) {
                ++rounds;
                timeval timeout = {1, 0};
                if (WaitForInputFd(fds[0], timeout) <= 0) {
                    ret = -100;
                    break;
                }
                ret = ReadReadyInputLine(fds[0], pending, line, &lineLength, &readErrno);
            }
            std::cout << ret << "\t" << rounds << "\t" << pending.size() << "\t" << lineLength << "\t"
                      << readErrno << std::endl;
            close(fds[0]);
            return 0;
        }
        if (cmd == "wait-eintr-limit") {
            struct sigaction action {};
            action.sa_handler = OnAlarm;
            sigemptyset(&action.sa_mask);
            action.sa_flags = 0;
            sigaction(SIGALRM, &action, nullptr);
            struct itimerval timer {};
            timer.it_interval.tv_usec = 1000;
            timer.it_value.tv_usec = 1000;
            setitimer(ITIMER_REAL, &timer, nullptr);
            const auto start = std::chrono::steady_clock::now();
            timeval timeout = {3, 0};
            errno = 0;
            int eintrCount = -1;
            const int ret = WaitForInputFd(STDIN_FILENO, timeout, &eintrCount);
            const int saved = errno;
            const auto elapsedMs =
                std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start)
                    .count();
            std::cout << ret << "\t" << elapsedMs << "\t" << g_alarmCount << "\t" << saved << "\t"
                      << eintrCount << std::endl;
            return 0;
        }
        if (cmd == "wait-errno") {
            // 失败点当场留下 errno。调用方必须马上拷走：后面再改 errno 不能影响已保存的值。
            const int fd = std::atoi(argv[2]);
            if (argc > 3 && std::string(argv[3]) == "close") {
                close(fd);
            }
            errno = 12345;
            timeval timeout = {0, 0};
            const int ret = WaitForInputFd(fd, timeout);
            const int saved = errno;
            errno = 0;
            std::cout << ret << "\t" << saved << "\t" << errno << "\t" << EBADF << std::endl;
            return 0;
        }
        if (cmd == "read-bad") {
            // 已关闭的 fd：read 失败，不是 select 失败，也不该记成 EOF。
            // errno 在失败现场拷走。后面再改 errno 不能影响已保存的值。
            const int fd = std::atoi(argv[2]);
            if (argc > 3 && std::string(argv[3]) == "close") {
                close(fd);
            }
            errno = 12345;
            std::string pending;
            std::string line = "stale";
            int readErrno = 0;
            const int ret = ReadReadyInputLine(fd, pending, line, nullptr, &readErrno);
            errno = 0;
            std::cout << ret << "\t" << line.size() << "\t" << readErrno << "\t" << errno << "\t" << EBADF
                      << std::endl;
            return 0;
        }
        if (cmd == "read-error-code") {
            // 只在真正的 read 失败时写下 errno。EINTR/EAGAIN 保持调用方原来的哨兵。
            errno = std::atoi(argv[2]);
            int readErrno = 77;
            const int code = DynProfInputDetail::ReadErrorToCode(readErrno);
            const int saved = readErrno;
            errno = 0;
            std::cout << code << "\t" << saved << "\t" << errno << std::endl;
            return 0;
        }
        if (cmd == "run-eintr") {
            // 与 Run() 相同：EINTR 超过上限必须在第一圈离开，不能把这一轮等待耗完。
            struct sigaction action {};
            action.sa_handler = OnAlarm;
            sigemptyset(&action.sa_mask);
            action.sa_flags = 0;
            sigaction(SIGALRM, &action, nullptr);
            struct itimerval timer {};
            timer.it_interval.tv_usec = 1000;
            timer.it_value.tv_usec = 1000;
            setitimer(ITIMER_REAL, &timer, nullptr);
            const auto start = std::chrono::steady_clock::now();
            int rounds = 0;
            int timeouts = 0;
            int ret = 0;
            std::string line;
            while (true) {
                if (++rounds > MAX_ROUNDS) {
                    std::cout << "spin\t" << rounds << std::endl;
                    return 3;
                }
                ret = TryReadInput(line);
                if (!ShouldRetryReadInput(ret)) {
                    break;
                }
                ++timeouts;
            }
            const auto elapsedMs =
                std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start)
                    .count();
            std::cout << ret << "\t" << rounds << "\t" << timeouts << "\t" << elapsedMs << "\t" << g_alarmCount
                      << std::endl;
            return 0;
        }
        if (cmd == "run-loop") {
            if (argc > 2 && std::string(argv[2]) == "ebadf") {
                close(0);
            }
            std::cout << "ready" << std::endl;
            // 与 DynProfClient::Run() 相同的循环策略：只有“本轮没有输入”才继续等，其余结果都离开循环。
            int rounds = 0;
            int timeouts = 0;
            int ret = 0;
            std::string line;
            while (true) {
                if (++rounds > MAX_ROUNDS) {
                    std::cout << "spin\t" << rounds << std::endl;
                    return 3;
                }
                ret = TryReadInput(line);
                if (!ShouldRetryReadInput(ret)) {
                    break;
                }
                ++timeouts;
            }
            std::cout << ret << "\t" << rounds << "\t" << timeouts << "\t" << line << std::endl;
            return 0;
        }
        return 2;
    }
    """
).lstrip()


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    assert HEADER.is_file(), HEADER
    work = tmp_path_factory.mktemp("dyn-prof-input")
    src = work / "driver.cpp"
    bin_path = work / "driver"
    src.write_text(_DRIVER, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O2",
            # _FORTIFY_SOURCE 让 FD_SET 在 fd 越界时直接 abort，而不是悄悄写坏栈内存
            "-D_FORTIFY_SOURCE=2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{INCLUDE}",
            str(src),
            "-o",
            str(bin_path),
        ],
        check=True,
        cwd=work,
    )
    return bin_path


@pytest.fixture(scope="module")
def consts(driver):
    out = subprocess.run(
        [str(driver), "consts"], check=True, capture_output=True, text=True
    ).stdout
    (
        timeout,
        eof,
        error,
        read_fail,
        eintr,
        fd_setsize,
        wait_time,
        eintr_max,
        wait_limit,
        pending_max,
        too_long,
    ) = (int(part) for part in out.split())
    return {
        "timeout": timeout,
        "eof": eof,
        "error": error,
        "read_fail": read_fail,
        "eintr": eintr,
        "fd_setsize": fd_setsize,
        "wait_time": wait_time,
        "eintr_max": eintr_max,
        "wait_limit": wait_limit,
        "pending_max": pending_max,
        "too_long": too_long,
    }


def run_driver(driver, *args, timeout=10, **kwargs):
    return subprocess.run(
        [str(driver), *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        **kwargs,
    )


def run_loop(driver, *args, **kwargs):
    proc = run_driver(driver, "run-loop", *args, **kwargs)
    # 第一行是驱动就绪信号，第二行才是结果；只能去掉结尾换行，否则读到空行时最后一个字段会被一起删掉
    lines = proc.stdout.rstrip("\n").split("\n")
    assert len(lines) == 2 and lines[0] == "ready", proc.stdout
    return proc, lines[1].split("\t")


def test_wait_times_out_when_pipe_has_no_data(driver):
    # Keep the write end open so the read end is not at EOF; select must time out.
    r_fd, w_fd = os.pipe()
    try:
        with os.fdopen(r_fd, "rb", closefd=False) as reader:
            proc = run_driver(driver, "wait-timeout", stdin=reader)
    finally:
        os.close(r_fd)
        os.close(w_fd)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "0"


@pytest.mark.parametrize("fd_kind", ["negative", "fd_setsize", "above_fd_setsize"])
def test_wait_rejects_fd_outside_fd_set_range(driver, consts, fd_kind):
    fd = {
        "negative": -1,
        "fd_setsize": consts["fd_setsize"],
        "above_fd_setsize": consts["fd_setsize"] + 7,
    }[fd_kind]
    proc = run_driver(driver, "wait-fd", str(fd), stdin=subprocess.DEVNULL)
    # 越界的 fd 必须被拒绝；不拒绝时 FD_SET 会在 _FORTIFY_SOURCE 下 abort（returncode 为 -6）
    assert proc.returncode == 0, (proc.returncode, proc.stderr)
    assert proc.stdout.strip() == "-1"


def test_wait_resumes_after_signal_interrupt(driver):
    # 信号打断 select（EINTR）不等于 stdin 关闭：必须用剩余时间继续等到超时，不能把 -1 当错误返回
    r_fd, w_fd = os.pipe()
    try:
        with os.fdopen(r_fd, "rb", closefd=False) as reader:
            proc = run_driver(driver, "wait-interrupted", stdin=reader)
    finally:
        os.close(r_fd)
        os.close(w_fd)
    assert proc.returncode == 0, proc.stderr
    ret, elapsed_ms, alarms = (int(part) for part in proc.stdout.split())
    assert alarms >= 1
    assert ret == 0
    # 等满 300ms 才返回，说明每次被打断后都是接着等而不是重新等满一轮
    assert 250 <= elapsed_ms < 1000


def test_closed_stdin_is_ready_then_eof(driver, consts):
    proc = run_driver(driver, "select-then-read", stdin=subprocess.DEVNULL)
    # /dev/null is readable (EOF). select must not hang; getline must report the
    # EOF code rather than something that looks like a timeout.
    assert proc.returncode == 1, proc.stderr
    parts = proc.stdout.strip().split("\t")
    if parts[0] == "wait":
        raise AssertionError(proc.stdout)
    wait_ret, read_ret = parts[0], parts[1]
    assert int(wait_ret) > 0
    assert int(read_ret) == consts["eof"]
    assert int(read_ret) != consts["timeout"]


def test_read_ready_line_returns_the_line(driver):
    proc = run_driver(driver, "read-line", input="start\n")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "0\t5\tstart"


def test_read_ready_line_clears_input_on_eof(driver, consts):
    proc = run_driver(driver, "read-eof", stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    # EOF 不是 read() 失败。哨兵 77 必须原样留下，随后清掉的 errno 也不能变成它。
    assert proc.stdout.strip() == f"{consts['eof']}\t0\t[]\t77\t0"


def test_select_then_read_line_from_pipe(driver):
    proc = run_driver(driver, "select-then-read", input="quit\n")
    assert proc.returncode == 0, proc.stderr
    wait_ret, read_ret, line = proc.stdout.strip().split("\t", 2)
    assert int(wait_ret) > 0
    assert read_ret == "0"
    assert line == "quit"


def test_read_ready_line_strips_cr(driver):
    proc = run_driver(driver, "read-line", input="quit\r\n")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "0\t4\tquit"


def test_partial_line_returns_without_blocking_and_keeps_the_buffer(driver, consts):
    # select 可读只有 "sta"。read 必须马上返回，不能等换行；补上 "rt\n" 后才是一整行。
    proc = run_driver(driver, "partial")
    assert proc.returncode == 0, proc.stderr
    wait_ret, read_ret, elapsed_ms, idle, pending_len, line_len, wait2, read2, line = (
        proc.stdout.strip().split("\t")
    )
    assert int(wait_ret) > 0
    assert int(read_ret) == consts["timeout"]
    assert int(elapsed_ms) < 200
    assert int(idle) == 0
    assert int(pending_len) == len("sta")
    assert int(line_len) == 0
    assert int(wait2) > 0
    assert int(read2) == 0
    assert line == "start"


def test_one_read_keeps_the_following_line(driver):
    proc = run_driver(driver, "two-lines")
    assert proc.returncode == 0, proc.stderr
    wait_ret, first_ret, first_line, second_ret, second_line, elapsed_ms = (
        proc.stdout.strip().split("\t")
    )
    assert int(wait_ret) > 0
    assert first_ret == "0"
    assert first_line == "start"
    assert second_ret == "0"
    assert second_line == "stop"
    assert int(elapsed_ms) < 200


def test_eof_delivers_a_trailing_partial_line_once(driver, consts):
    proc = run_driver(driver, "eof-partial", input="quit")
    assert proc.returncode == 0, proc.stderr
    ret, line, rounds, after = proc.stdout.strip().split("\t")
    assert int(ret) == 0
    assert line == "quit"
    assert int(rounds) == 2
    assert int(after) == consts["eof"]


def test_unfinished_line_stops_growing(driver, consts):
    proc = run_driver(driver, "oversize")
    assert proc.returncode == 0, proc.stderr
    ret, rounds, pending, line_length, read_errno = (
        int(part) for part in proc.stdout.split()
    )
    assert ret == consts["too_long"]
    assert ret != consts["read_fail"]
    assert 1 < rounds < 30
    assert pending == 0
    # 拒绝发生在读满 4096 后再读入一个 512 字节块，长度是清空前的 pending。
    assert line_length == consts["pending_max"] + 512
    assert read_errno == 77


def test_finished_line_over_the_limit_is_too_long(driver, consts):
    # 换行已经在越过上限的那一次 read 里。行本身超长，仍然不是 read() 失败。
    proc = run_driver(driver, "oversize", "line")
    assert proc.returncode == 0, proc.stderr
    ret, rounds, pending, line_length, read_errno = (
        int(part) for part in proc.stdout.split()
    )
    assert ret == consts["too_long"]
    assert ret != consts["read_fail"]
    assert 1 < rounds < 30
    assert pending == 0
    # 取出的行是上限加 1 个字符，不含换行。长度在清空 inputCmd 之前量到。
    assert line_length == consts["pending_max"] + 1
    assert read_errno == 77


def test_map_wait_result_keeps_eintr_limit_distinct(driver, consts):
    cases = [
        (1, 9, 0, 0),
        (0, 9, consts["timeout"], 0),
        (-1, errno.EBADF, consts["error"], errno.EBADF),
        (consts["wait_limit"], errno.EINTR, consts["eintr"], errno.EINTR),
    ]
    for wait_ret, err, mapped, saved in cases:
        proc = run_driver(driver, "map-wait", str(wait_ret), str(err))
        assert proc.returncode == 0, proc.stderr
        got_mapped, got_saved = (int(part) for part in proc.stdout.split())
        assert got_mapped == mapped
        assert got_saved == saved


def test_wait_eintr_limit_returns_before_the_deadline(driver, consts):
    # 信号比上限更密时必须返回独立错误码，不能把 3s 等满，也不能当成普通 select 失败。
    r_fd, w_fd = os.pipe()
    try:
        with os.fdopen(r_fd, "rb", closefd=False) as reader:
            proc = run_driver(driver, "wait-eintr-limit", stdin=reader, timeout=10)
    finally:
        os.close(r_fd)
        os.close(w_fd)
    assert proc.returncode == 0, proc.stderr
    ret, elapsed_ms, alarms, saved, eintr_count = (
        int(part) for part in proc.stdout.split()
    )
    assert ret == consts["wait_limit"]
    assert ret != -1
    assert saved == errno.EINTR
    assert alarms >= consts["eintr_max"]
    assert elapsed_ms < 1500
    # 计数先加一再和上限比较，失败时的真实次数是上限加一。
    assert eintr_count == consts["eintr_max"] + 1


def test_run_loop_exits_when_signals_keep_interrupting(driver, consts):
    # WaitForInputFd 的 EINTR 上限要穿过 MapWaitResult，让 Run() 同款循环立刻退出。
    r_fd, w_fd = os.pipe()
    try:
        with os.fdopen(r_fd, "rb", closefd=False) as reader:
            proc = run_driver(driver, "run-eintr", stdin=reader, timeout=10)
    finally:
        os.close(r_fd)
        os.close(w_fd)
    assert proc.returncode == 0, proc.stderr
    ret, rounds, timeouts, elapsed_ms, alarms = (
        int(part) for part in proc.stdout.split()
    )
    assert ret == consts["eintr"]
    assert ret != consts["error"]
    assert ret != consts["timeout"]
    assert rounds == 1
    assert timeouts == 0
    assert elapsed_ms < 1500
    assert alarms >= consts["eintr_max"]


def test_run_loop_assembles_a_line_split_across_waits(driver, consts):
    r_fd, w_fd = os.pipe()
    try:
        proc = subprocess.Popen(
            [str(driver), "run-loop"],
            stdin=r_fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout.readline().strip() == "ready"
            os.write(w_fd, b"qu")
            time.sleep(consts["wait_time"] + 0.3)
            assert proc.poll() is None
            os.write(w_fd, b"it\n")
            out, err = proc.communicate(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    finally:
        os.close(r_fd)
        os.close(w_fd)
    assert proc.returncode == 0, (proc.returncode, out, err)
    ret, rounds, timeouts, line = out.strip().split("\t")
    assert line == "quit"
    assert int(ret) == len("quit")
    assert int(timeouts) >= 1


def test_read_codes_are_distinct(consts):
    # 超时、EOF、等待失败、读失败、EINTR、行超长必须互相可区分，也不能和“读到一行”撞车
    values = [
        consts["timeout"],
        consts["eof"],
        consts["error"],
        consts["read_fail"],
        consts["eintr"],
        consts["too_long"],
    ]
    assert all(value < 0 for value in values)
    assert len(set(values)) == 6
    assert consts["too_long"] != consts["read_fail"]
    assert consts["wait_limit"] not in values
    assert consts["eintr_max"] > 0
    assert consts["pending_max"] > 0


def test_should_retry_only_after_timeout(driver, consts):
    def should_retry(ret):
        proc = run_driver(driver, "retry", str(ret))
        assert proc.returncode == 0, proc.stderr
        return proc.stdout.strip() == "1"

    assert should_retry(consts["timeout"])
    # EOF、等待失败、读行失败以及其它任何负值都不能再等；读到一行（空行是 0）同样不该重试
    assert not should_retry(consts["eof"])
    assert not should_retry(consts["error"])
    assert not should_retry(consts["read_fail"])
    assert not should_retry(consts["too_long"])
    assert not should_retry(consts["eintr"])
    assert not should_retry(consts["timeout"] - 10)
    assert not should_retry(0)
    assert not should_retry(5)


@pytest.mark.parametrize("stdin_kind", ["devnull", "closed-pipe"])
def test_run_loop_exits_at_once_on_eof(driver, consts, stdin_kind):
    # stdin 处于 EOF 时 select 会一直报告“可读”：按 Run() 的策略必须在第一圈就退出，不能空转
    if stdin_kind == "devnull":
        stdin, cleanup = subprocess.DEVNULL, lambda: None
    else:
        # 写端在子进程启动前就已关闭，子进程看到的是一条已关闭的管道
        r_fd, w_fd = os.pipe()
        os.close(w_fd)
        stdin, cleanup = r_fd, lambda: os.close(r_fd)
    try:
        proc, parts = run_loop(driver, stdin=stdin)
    finally:
        cleanup()
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    ret, rounds, timeouts, line = parts
    assert int(ret) == consts["eof"]
    assert int(rounds) == 1
    assert int(timeouts) == 0
    assert line == ""


def test_run_loop_exits_at_once_when_stdin_fd_is_invalid(driver, consts):
    # fd 0 已关闭时 select 立刻返回 EBADF，这是不会自愈的错误：必须退出，而不是当成“本轮没有输入”继续等
    proc, parts = run_loop(driver, "ebadf", stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    ret, rounds, timeouts, _ = parts
    assert int(ret) == consts["error"]
    assert int(rounds) == 1
    assert int(timeouts) == 0


def test_run_loop_keeps_waiting_after_timeout(driver, consts):
    # 超时是“本轮没有输入”，必须继续等：超过一个等待周期后再写入命令，循环仍应读到它
    r_fd, w_fd = os.pipe()
    try:
        proc = subprocess.Popen(
            [str(driver), "run-loop"],
            stdin=r_fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout.readline().strip() == "ready"
            time.sleep(consts["wait_time"] + 0.3)
            os.write(w_fd, b"quit\n")
            out, err = proc.communicate(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    finally:
        os.close(r_fd)
        os.close(w_fd)
    assert proc.returncode == 0, (proc.returncode, out, err)
    ret, rounds, timeouts, line = out.strip().split("\t")
    assert line == "quit"
    assert int(ret) == len("quit")
    assert int(timeouts) >= 1
    assert int(rounds) == int(timeouts) + 1


def _wait_errno(driver, fd, action):
    proc = run_driver(driver, "wait-errno", str(fd), action, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    ret, saved, after, ebadf = (int(part) for part in proc.stdout.split())
    return ret, saved, after, ebadf


@pytest.mark.parametrize("fd,action", [(-1, "keep"), (0, "close")])
def test_wait_failure_captures_errno_at_the_failure(driver, fd, action):
    # 进入等待前 errno 是无关残留值。失败返回后必须已换成这次失败的 errno，
    # 并且这份值在随后 errno 被清掉之后仍然还在。
    ret, saved, after, ebadf = _wait_errno(driver, fd, action)
    assert ret == -1
    assert saved == ebadf
    assert saved != 12345
    assert after == 0


@pytest.mark.parametrize("fd,action", [(-1, "keep"), (0, "close")])
def test_read_line_failure_is_not_eof_or_a_select_error(driver, consts, fd, action):
    proc = run_driver(driver, "read-bad", str(fd), action, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    ret, size, saved, after, ebadf = (int(part) for part in proc.stdout.split())
    assert ret == consts["read_fail"]
    assert ret != consts["too_long"]
    assert ret != consts["eof"]
    assert ret != consts["error"]
    assert ret != consts["eintr"]
    assert ret != consts["timeout"]
    assert size == 0
    # 进入前的 12345 必须换成这次 read 的 errno，而且随后清掉 errno 也不能改掉它。
    assert saved == ebadf
    assert saved != 12345
    assert after == 0


def test_read_error_to_code_saves_errno_only_for_a_real_failure(driver, consts):
    # 失败现场立刻拷走 errno。调用方随后把 errno 清掉，保存值还在。
    # EINTR/EAGAIN 不是 read 失败，不能改掉调用方原来的哨兵。
    def classify(err):
        proc = run_driver(driver, "read-error-code", str(err))
        assert proc.returncode == 0, proc.stderr
        code, saved, after = (int(part) for part in proc.stdout.split())
        assert after == 0
        return code, saved

    code, saved = classify(errno.EBADF)
    assert code == consts["read_fail"]
    assert saved == errno.EBADF
    assert saved != 77

    retryable = [errno.EINTR, errno.EAGAIN]
    if errno.EWOULDBLOCK != errno.EAGAIN:
        retryable.append(errno.EWOULDBLOCK)
    for err in retryable:
        code, saved = classify(err)
        assert code == consts["timeout"]
        assert saved == 77


def _endl_before_cmdlog(fault):
    # 提示符 "> " 不换行。退出原因要先换行，单独成行，不能接在 "> " 后面。
    assert "std::cout << std::endl;" in fault
    assert fault.index("std::endl") < fault.index("CmdLog::")


def _norm_ws(text):
    return " ".join(text.split()).replace("( ", "(")


def test_input_fault_logs_name_the_failing_operation():
    source = CLIENT.read_text(encoding="utf-8")
    header = HEADER.read_text(encoding="utf-8")
    norm_source = _norm_ws(source)
    assert "select failed on stdin" not in source
    assert "std::getline" not in header
    assert 'MSPROF_LOGI("%s")' % EOF_LOG in source
    assert 'MSPROF_LOGE("%s", waitErrno)' % WAIT_FAIL_LOG in source
    eintr_loge = 'MSPROF_LOGE("%s", eintrCount, DYN_PROF_WAIT_EINTR_MAX, waitErrno)'
    assert _norm_ws(eintr_loge % EINTR_LOG) in norm_source
    read_loge = 'MSPROF_LOGE("%s", readRet, readErrno)'
    assert _norm_ws(read_loge % READ_FAIL_LOG) in norm_source
    assert 'MSPROF_LOGE("%s", readRet)' % READ_FAIL_BARE_LOG in source
    too_long_loge = 'MSPROF_LOGE("%s", lineLength, DYN_PROF_READ_PENDING_MAX)'
    assert _norm_ws(too_long_loge % TOO_LONG_LOG) in norm_source
    assert TOO_LONG_LOG != READ_FAIL_LOG
    assert TOO_LONG_LOG != READ_FAIL_BARE_LOG
    assert "read stdin line failed" not in TOO_LONG_LOG
    assert "DYN_PROF_WAIT_EINTR_MAX + 1" not in source

    try_read = source.split("DynProfClient::TryReadInputCmd", 1)[1]
    try_read = try_read.split("DynProfClient::CheckServerPidsIfValid", 1)[0]
    assert "HasBufferedInputLine" in try_read
    assert "MapWaitResult" in try_read
    assert "FinishReadLine" in try_read
    assert try_read.index("MapWaitResult") < try_read.index("FinishReadLine")
    assert "std::cin" not in try_read
    assert "WaitForInputFd(STDIN_FILENO, timeout, &eintrCount)" in try_read
    assert "readErrno = 0" in try_read
    assert "FinishReadLine(inputCmd, lineLength, readErrno)" in try_read
    finish = source.split("DynProfClient::FinishReadLine", 1)[1]
    finish = finish.split("DynProfClient::TryReadInputCmd", 1)[0]
    read_call = "ReadReadyInputLine(STDIN_FILENO, inputPending_, inputCmd, &lineLength, &readErrno)"
    assert read_call in finish
    run_fn = source.split("void DynProfClient::Run", 1)[1]
    fault_call = (
        "ReportInputFault(readRet, waitErrno, lineLength, eintrCount, readErrno)"
    )
    assert fault_call in run_fn
    failure = header.split("MapWaitFailure", 1)[1].split("} // namespace", 1)[0]
    assert failure.index("waitErrno = errno") < failure.index(
        "DYN_PROF_READ_INPUT_EINTR"
    )
    accept = header.split("inline int AcceptInputLine", 1)[1]
    accept = accept.split("inline int TakeInputLine", 1)[0]
    assert accept.index("*lineLength = inputCmd.size()") < accept.index(
        "inputCmd.clear()"
    )
    take = header.split("inline int TakeInputLine", 1)[1]
    take = take.split("inline int ReadErrorToCode", 1)[0]
    assert take.index("*lineLength = pending.size()") < take.index("pending.clear()")
    select_failed = header.split("inline int SelectFailed", 1)[1]
    select_failed = select_failed.split("inline int OneWaitStep", 1)[0]
    assert select_failed.index("++eintrCount") < select_failed.index(
        "DYN_PROF_WAIT_EINTR_MAX"
    )
    assert "*eintrCountOut = eintrCount" in header
    classify = header.split("inline int ReadErrorToCode", 1)[1]
    classify = classify.split("inline int FinishAtEof", 1)[0]
    assert classify.index("savedErrno = errno") < classify.index(
        "readErrno = savedErrno"
    )
    assert classify.index("DYN_PROF_READ_INPUT_TIMEOUT") < classify.index(
        "readErrno = savedErrno"
    )
    assert classify.index("readErrno = savedErrno") < classify.index(
        "DYN_PROF_READ_INPUT_READ_FAIL"
    )
    once = header.split("inline int ReadInputFdOnce", 1)[1]
    once = once.split("inline int MapWaitFailure", 1)[0]
    fail_arm = once.split("nread < 0", 1)[1].split("nread == 0", 1)[0]
    assert fail_arm.index("ReadErrorToCode") < fail_arm.index("inputCmd.clear()")

    report = source.split("bool ReportInputFault", 1)[1].split("} // namespace", 1)[0]
    eof_at = report.index("DYN_PROF_READ_INPUT_EOF")
    wait_at = report.index("DYN_PROF_READ_INPUT_ERROR")
    eintr_at = report.index("DYN_PROF_READ_INPUT_EINTR")
    too_long_at = report.index("DYN_PROF_READ_INPUT_TOO_LONG")
    assert eof_at < wait_at < eintr_at < too_long_at
    eof_fault = report[eof_at:wait_at]
    wait_fault = report[wait_at:eintr_at]
    eintr_fault = report[eintr_at:too_long_at]
    too_long_fault = report[too_long_at:]
    assert 'CmdLog::CmdLogNoLevel("%s")' % EOF_LOG in eof_fault
    assert 'CmdLog::CmdErrorLog("%s", waitErrno)' % WAIT_FAIL_LOG in wait_fault
    eintr_cmd = (
        'CmdLog::CmdErrorLog("%s", eintrCount, DYN_PROF_WAIT_EINTR_MAX, waitErrno)'
    )
    assert _norm_ws(eintr_cmd % EINTR_LOG) in _norm_ws(eintr_fault)
    too_long_cmd = 'CmdLog::CmdErrorLog("%s", lineLength, DYN_PROF_READ_PENDING_MAX)'
    assert _norm_ws(too_long_cmd % TOO_LONG_LOG) in _norm_ws(too_long_fault)
    read_fault = source.split("bool ReportReadFailure", 1)[1].split(
        "bool ReportInputFault", 1
    )[0]
    fail_at = read_fault.index("DYN_PROF_READ_INPUT_READ_FAIL")
    bare_at = read_fault.index(READ_FAIL_BARE_LOG)
    assert fail_at < bare_at
    read_fail_branch = read_fault[fail_at:bare_at]
    bare_branch = read_fault[bare_at:]
    read_cmd = 'CmdLog::CmdErrorLog("%s", readRet, readErrno)'
    assert _norm_ws(read_cmd % READ_FAIL_LOG) in _norm_ws(read_fail_branch)
    assert 'CmdLog::CmdErrorLog("%s", readRet)' % READ_FAIL_BARE_LOG in bare_branch
    assert "readErrno" not in bare_branch
    assert "errno:%d" not in bare_branch
    assert READ_FAIL_LOG not in too_long_fault
    assert READ_FAIL_BARE_LOG not in too_long_fault
    assert TOO_LONG_LOG not in read_fault
    for fault in (
        eof_fault,
        wait_fault,
        eintr_fault,
        too_long_fault,
        read_fail_branch,
        bare_branch,
    ):
        _endl_before_cmdlog(fault)


# CmdLog 桩只复现 cmd_log_tool.cpp 打到 std::cout 的那一层：无级别原样输出，
# 错误级别加 "[ERROR] "。MSPROF_LOG* 只进内存，不能出现在 stdout。
_FAULT_DRIVER = textwrap.dedent(
    r"""
    #include "dyn_prof_read_input.h"

    #include <cstdarg>
    #include <cstdio>
    #include <cstdlib>
    #include <iostream>
    #include <string>
    #include <unistd.h>
    #include <vector>

    namespace analysis {
    namespace dvvp {
    namespace common {
    namespace cmdlog {

    class CmdLog {
    public:
        static void CmdLogNoLevel(const char* format, ...)
        {
            va_list args;
            va_start(args, format);
            char buffer[1024] = {};
            const int ret = std::vsnprintf(buffer, sizeof(buffer), format, args);
            va_end(args);
            if (ret > 0) {
                std::cout << buffer << std::endl;
            }
        }

        static void CmdErrorLog(const char* format, ...)
        {
            va_list args;
            va_start(args, format);
            char buffer[1024] = {};
            const int ret = std::vsnprintf(buffer, sizeof(buffer), format, args);
            va_end(args);
            if (ret > 0) {
                std::cout << "[ERROR] " << buffer << std::endl;
            }
        }
    };

    }  // namespace cmdlog
    }  // namespace common
    }  // namespace dvvp
    }  // namespace analysis

    std::vector<std::string> g_plog;

    void RecordPlog(const char* format, ...)
    {
        va_list args;
        va_start(args, format);
        char buffer[1024] = {};
        const int ret = std::vsnprintf(buffer, sizeof(buffer), format, args);
        va_end(args);
        if (ret > 0) {
            g_plog.emplace_back(buffer);
        }
    }

    #define MSPROF_LOGI(...) RecordPlog(__VA_ARGS__)
    #define MSPROF_LOGE(...) RecordPlog(__VA_ARGS__)

    using namespace analysis::dvvp::common::cmdlog;

    namespace {
    REPORT_INPUT_FAULT_BODY
    }  // namespace

    int main(int argc, char** argv)
    {
        if (argc != 7) {
            return 2;
        }
        const std::string cmd = argv[1];
        const int readRet = std::atoi(argv[2]);
        const int waitErrno = std::atoi(argv[3]);
        const size_t lineLength = static_cast<size_t>(std::strtoull(argv[4], nullptr, 10));
        const int eintrCount = std::atoi(argv[5]);
        const int readErrno = std::atoi(argv[6]);
        if (cmd == "closed") {
            if (close(STDOUT_FILENO) != 0) {
                return 3;
            }
            bool stop = false;
            try {
                stop = ReportInputFault(readRet, waitErrno, lineLength, eintrCount, readErrno);
            } catch (...) {
                std::cerr << "threw\n";
                return 4;
            }
            std::cerr << (stop ? "stop" : "go") << " bad=" << (std::cout.bad() ? 1 : 0)
                      << " plog=" << g_plog.size() << "\n";
            return 0;
        }
        if (cmd != "show") {
            return 2;
        }
        std::cout << "> " << std::flush;
        const bool stop = ReportInputFault(readRet, waitErrno, lineLength, eintrCount, readErrno);
        std::cerr << (stop ? "stop" : "go") << "\n";
        std::cerr << g_plog.size() << "\n";
        for (const auto& line : g_plog) {
            std::cerr << line << "\n";
        }
        return 0;
    }
    """
).lstrip()


def _report_input_fault_source():
    source = CLIENT.read_text(encoding="utf-8")
    start = source.index("bool ReportReadFailure")
    end = source.index("} // namespace", start)
    return source[start:end].strip() + "\n"


@pytest.fixture(scope="module")
def fault_printer(tmp_path_factory):
    work = tmp_path_factory.mktemp("dyn-prof-fault")
    src = work / "fault.cpp"
    driver = _FAULT_DRIVER.replace(
        "REPORT_INPUT_FAULT_BODY\n", _report_input_fault_source()
    )
    src.write_text(driver, encoding="utf-8")
    bin_path = work / "fault"
    compiled = subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{INCLUDE}",
            str(src),
            "-o",
            str(bin_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert compiled.returncode == 0, compiled.stderr
    return bin_path


def _run_fault(
    fault_printer, mode, read_ret, detail, line_length=0, eintr_count=0, read_errno=0
):
    return subprocess.run(
        [
            str(fault_printer),
            mode,
            str(read_ret),
            str(detail),
            str(line_length),
            str(eintr_count),
            str(read_errno),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_report_input_fault_prints_exit_reason_on_stdout(fault_printer, consts):
    # 屏幕上要能看到退出原因。MSPROF 桩只写 stderr，stdout 只剩提示符和打屏。
    # 超长带实际长度和上限；EINTR 带实际次数和上限。两者都不是 read() 失败文案。
    # read() 失败带返回码和失败现场的 errno。其它负值即使带了哨兵也不打印 errno。
    line_length = consts["pending_max"] + 1
    too_long_text = TOO_LONG_LOG.replace("%zu", "%s") % (
        line_length,
        consts["pending_max"],
    )
    eintr_count = consts["eintr_max"] + 1
    eintr_text = EINTR_LOG % (eintr_count, consts["eintr_max"], errno.EINTR)
    read_fail_text = READ_FAIL_LOG % (consts["read_fail"], errno.EBADF)
    other = consts["timeout"] - 10
    plain = READ_FAIL_BARE_LOG % other
    unused_errno = 99
    assert too_long_text != read_fail_text
    assert "read stdin line failed" not in too_long_text
    assert str(line_length) in too_long_text
    assert str(consts["pending_max"]) in too_long_text
    assert str(eintr_count) in eintr_text
    assert str(consts["eintr_max"]) in eintr_text
    assert str(errno.EBADF) in read_fail_text
    assert "123" not in read_fail_text
    assert "errno" not in plain
    assert str(unused_errno) not in plain
    assert str(unused_errno) not in too_long_text
    assert str(unused_errno) not in eintr_text
    assert str(unused_errno) not in (WAIT_FAIL_LOG % 9)
    cases = [
        (consts["eof"], 0, EOF_LOG, EOF_LOG, True, 0, 0, unused_errno),
        (
            consts["error"],
            9,
            "[ERROR] " + (WAIT_FAIL_LOG % 9),
            WAIT_FAIL_LOG % 9,
            True,
            0,
            0,
            unused_errno,
        ),
        (
            consts["read_fail"],
            123,
            "[ERROR] " + read_fail_text,
            read_fail_text,
            True,
            0,
            0,
            errno.EBADF,
        ),
        (
            consts["too_long"],
            123,
            "[ERROR] " + too_long_text,
            too_long_text,
            True,
            line_length,
            0,
            unused_errno,
        ),
        (
            consts["eintr"],
            errno.EINTR,
            "[ERROR] " + eintr_text,
            eintr_text,
            True,
            0,
            eintr_count,
            unused_errno,
        ),
        (0, 77, "", "", False, 0, 0, unused_errno),
        (other, 0, "[ERROR] " + plain, plain, True, 0, 0, unused_errno),
    ]
    for (
        read_ret,
        detail,
        screen,
        plog,
        stop,
        measured_len,
        measured_eintr,
        read_errno,
    ) in cases:
        proc = _run_fault(
            fault_printer,
            "show",
            read_ret,
            detail,
            line_length=measured_len,
            eintr_count=measured_eintr,
            read_errno=read_errno,
        )
        assert proc.returncode == 0, proc.stderr
        if screen:
            assert proc.stdout == "> \n" + screen + "\n"
        else:
            assert proc.stdout == "> "
        err_lines = proc.stderr.splitlines()
        assert err_lines[0] == ("stop" if stop else "go")
        assert err_lines[1] == ("1" if plog else "0")
        if plog:
            assert err_lines[2] == plog


@pytest.mark.parametrize("kind", ["eof", "error", "read_fail", "too_long", "eintr"])
def test_report_input_fault_survives_closed_stdout(fault_printer, consts, kind):
    # stdout 已关闭时写 cout 只会置 badbit，不能抛异常，也不能改掉“必须退出”。
    proc = _run_fault(fault_printer, "closed", consts[kind], 9)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""
    assert proc.stderr.strip() == "stop bad=1 plog=1"
