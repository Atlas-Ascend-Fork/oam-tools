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
#include <fcntl.h>
#include <getopt.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "gtest/gtest.h"

// main.cpp is compiled into this TU (and not into the target directly) so the tests can call the
// helpers that live in its anonymous namespace; __PROF_LLT renames the production entry point.
#include "../../../../../src/msprof/collector/dvvp/ftrace_collector/src/main.cpp"

using namespace Ftrace;

namespace {
namespace fs = std::filesystem;

class MainUtTempDir {
public:
    MainUtTempDir()
    {
        char tmpl[] = "/tmp/ftrace_main_ut_XXXXXX";
        char* dir = mkdtemp(tmpl);
        if (dir != nullptr) {
            path_ = dir;
        }
    }
    ~MainUtTempDir()
    {
        std::error_code ec;
        if (!path_.empty()) {
            fs::remove_all(path_, ec);
        }
    }
    MainUtTempDir(const MainUtTempDir&) = delete;
    MainUtTempDir& operator=(const MainUtTempDir&) = delete;

    const std::string& Path() const { return path_; }
    std::string At(const std::string& relative) const { return path_ + "/" + relative; }

private:
    std::string path_;
};

bool MainUtWriteFile(const std::string& path, const std::string& content)
{
    std::error_code ec;
    fs::create_directories(fs::path(path).parent_path(), ec);
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out.is_open()) {
        return false;
    }
    out << content;
    return out.good();
}

std::string MainUtReadAll(const std::string& path)
{
    std::ifstream in(path, std::ios::binary);
    return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

// Minimal tracefs tree plus one empty raw file, enough for Prepare/StartReaders/FinishCollection.
void BuildMainTraceTree(const std::string& root)
{
    ASSERT_TRUE(MainUtWriteFile(root + "/events/sched/sched_switch/id", "123\n"));
    ASSERT_TRUE(MainUtWriteFile(
        root + "/events/sched/sched_switch/format",
        "format:\n"
        "\tfield:unsigned short common_type;\toffset:0;\tsize:2;\tsigned:0;\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/events/sched/sched_switch/enable", "0\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/events/enable", "0\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/set_event", ""));
    ASSERT_TRUE(MainUtWriteFile(root + "/trace_clock", "mono_raw\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/buffer_size_kb", "4096\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/tracing_cpumask", "0\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/tracing_on", "0\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/trace", ""));
    ASSERT_TRUE(MainUtWriteFile(root + "/per_cpu/cpu0/stats", "overrun: 0\n"));
    ASSERT_TRUE(MainUtWriteFile(root + "/per_cpu/cpu0/trace_pipe_raw", ""));
}

void ResetMainGlobals()
{
    gStopRequested.store(false);
    gHeartbeatRequested.store(false);
    gEndReason.store(static_cast<uint32_t>(EndReason::NORMAL));
    gWindowStartNs = 0;
}
} // namespace

TEST(FtraceMainParseTest, TrimAndNumbers)
{
    EXPECT_EQ("abc", TrimWhitespace(" \tabc\r\n"));
    EXPECT_EQ("", TrimWhitespace("   "));

    int32_t value = 0;
    EXPECT_TRUE(ParseInt32("42", value));
    EXPECT_EQ(42, value);
    EXPECT_FALSE(ParseInt32("", value));
    EXPECT_FALSE(ParseInt32("4x", value));
    EXPECT_FALSE(ParseInt32("2147483648", value));
    EXPECT_TRUE(ParseInt32("-7", value));
    EXPECT_EQ(-7, value);

    uint64_t wide = 0;
    EXPECT_TRUE(ParseUint64("18446744073709551615", wide));
    EXPECT_FALSE(ParseUint64("-1", wide));
    EXPECT_FALSE(ParseUint64("1x", wide));
    EXPECT_FALSE(ParseUint64("", wide));

    uint32_t word = 0;
    EXPECT_TRUE(ParseHexWord("ff", word));
    EXPECT_EQ(0xffU, word);
    EXPECT_FALSE(ParseHexWord("", word));
    EXPECT_FALSE(ParseHexWord("xx", word));
}

TEST(FtraceMainParseTest, CpuList)
{
    std::vector<int32_t> cpus;
    EXPECT_TRUE(ParseCpuList("0-2,4", cpus));
    EXPECT_EQ((std::vector<int32_t>{0, 1, 2, 4}), cpus);

    cpus.clear();
    EXPECT_TRUE(ParseCpuList("3,3,3", cpus));
    EXPECT_EQ((std::vector<int32_t>{3}), cpus);

    cpus.clear();
    EXPECT_FALSE(ParseCpuList("3-1", cpus));
    EXPECT_FALSE(ParseCpuList("a", cpus));
    EXPECT_FALSE(ParseCpuList("", cpus));
    EXPECT_FALSE(ParseCpuList("-1", cpus));
}

TEST(FtraceMainParseTest, HexMask)
{
    std::vector<int32_t> cpus;
    EXPECT_TRUE(ParseHexMask("00000003", cpus));
    EXPECT_EQ((std::vector<int32_t>{0, 1}), cpus);

    cpus.clear();
    EXPECT_TRUE(ParseHexMask("00000001,00000000", cpus));
    EXPECT_EQ((std::vector<int32_t>{32}), cpus);

    cpus.clear();
    EXPECT_FALSE(ParseHexMask("0", cpus));
    EXPECT_FALSE(ParseHexMask("zz", cpus));
    EXPECT_FALSE(ParseHexMask("", cpus));
}

TEST(FtraceMainParseTest, EventSpecs)
{
    std::vector<EventSpec> specs;
    EXPECT_TRUE(ParseEventSpecs("sched/sched_switch,irq/irq_handler_entry", specs));
    ASSERT_EQ(2U, specs.size());
    EXPECT_EQ("sched", specs[0].system);
    EXPECT_EQ("sched_switch", specs[0].event);
    EXPECT_EQ("sched/sched_switch", specs[0].FullName());

    specs.clear();
    EXPECT_FALSE(ParseEventSpecs("sched", specs));
    EXPECT_FALSE(ParseEventSpecs("/sched_switch", specs));
    EXPECT_FALSE(ParseEventSpecs("sched/", specs));
}

TEST(FtraceMainIoTest, FilesAndDirs)
{
    MainUtTempDir dir;
    const std::string file = dir.At("a/b/one.txt");
    ASSERT_TRUE(MainUtWriteFile(file, "hello world\nsecond\n"));
    EXPECT_EQ("hello world", ReadFirstLine(file));
    EXPECT_EQ("", ReadFirstLine(dir.At("missing.txt")));

    std::string content;
    EXPECT_TRUE(ReadWholeFile(file, content));
    EXPECT_EQ("hello world\nsecond\n", content);
    EXPECT_FALSE(ReadWholeFile(dir.At("missing.txt"), content));

    EXPECT_TRUE(EnsureDirTree(dir.At("x/y/z")));
    EXPECT_TRUE(fs::is_directory(dir.At("x/y/z")));
    EXPECT_FALSE(EnsureDirTree(""));
}

TEST(FtraceMainIoTest, DiskAndSubbuf)
{
    MainUtTempDir dir;
    uint64_t freeMb = 0;
    EXPECT_TRUE(CheckDisk(dir.Path(), 0, freeMb));
    EXPECT_GT(NowDiskFreeMb(dir.Path()), 0U);
    EXPECT_FALSE(CheckDisk(dir.At("missing"), 0, freeMb));
    EXPECT_FALSE(CheckDisk(dir.Path(), ~static_cast<uint64_t>(0), freeMb));

    ASSERT_TRUE(MainUtWriteFile(dir.At("buffer_subbuf_size_kb"), "1024\n"));
    EXPECT_EQ(static_cast<size_t>(1024) * 1024U, DetectSubbufSize(dir.Path()));
    EXPECT_GT(DetectSubbufSize(dir.At("empty_root")), 0U); // falls back to the page size
}

TEST(FtraceMainMiscTest, CrcAndBootAndHolder)
{
    const char* text = "123456789";
    EXPECT_EQ(0xCBF43926U, Crc32(reinterpret_cast<const uint8_t*>(text), std::strlen(text)));
    EXPECT_FALSE(ReadBootId().empty());
    EXPECT_GE(LoadAverage1(), 0.0);
    EXPECT_GT(MonoRawNs(), 0U);

    const std::string record = BuildHolderRecord(MonoRawNs());
    EXPECT_NE(std::string::npos, record.find("pid="));
    EXPECT_NE(std::string::npos, record.find("comm="));
    EXPECT_NE(std::string::npos, record.find("hb="));

    std::string value;
    EXPECT_TRUE(ParseHolderField(record, "pid", value));
    EXPECT_EQ(std::to_string(getpid()), value);
    EXPECT_TRUE(ParseHolderField("comm=x", "comm", value));
    EXPECT_EQ("x", value);
    EXPECT_FALSE(ParseHolderField("comm=", "comm", value));
    EXPECT_FALSE(ParseHolderField("pid=1", "hb", value));
}

TEST(FtraceMainMiscTest, PidAndLockHolder)
{
    EXPECT_TRUE(IsPidAlive(getpid()));
    EXPECT_FALSE(IsPidAlive(0));
    EXPECT_FALSE(IsPidAlive(-1));
    EXPECT_FALSE(IsPidAlive(99999999));

    MainUtTempDir dir;
    EXPECT_NE(std::string::npos, DescribeLockHolder(dir.At("missing")).find("unknown"));
    EXPECT_FALSE(TakeOverStaleLock(dir.At("missing")));

    ASSERT_TRUE(MainUtWriteFile(dir.At("lock"), "pid=" + std::to_string(getpid()) + " comm=other hb=0\n"));
    EXPECT_NE(std::string::npos, DescribeLockHolder(dir.At("lock")).find("[alive]"));
    EXPECT_FALSE(TakeOverStaleLock(dir.At("lock"))); // comm mismatch

    ASSERT_TRUE(MainUtWriteFile(dir.At("lock"), "pid=99999999 comm=other\n"));
    EXPECT_NE(std::string::npos, DescribeLockHolder(dir.At("lock")).find("[gone]"));
}

TEST(FtraceMainMiscTest, AppendFooter)
{
    MainUtTempDir dir;
    CpuStats stats;
    stats.cpu = 3;
    stats.bytes = 4096;
    stats.events = 7;
    stats.drops = 1;

    const std::string path = dir.At("trace.cpu3.bin");
    ASSERT_TRUE(AppendFooter(path, stats, EndReason::NORMAL));
    ASSERT_EQ(static_cast<uintmax_t>(FOOTER_SIZE), fs::file_size(path));
    EXPECT_EQ(std::string(FOOTER_MAGIC), MainUtReadAll(path).substr(0, 8));

    EXPECT_FALSE(AppendFooter(dir.At("missing/x.bin"), stats, EndReason::NORMAL));
}

TEST(FtraceMainOptionTest, ParseOneOption)
{
    Options options;
    std::string cpuList;
    std::string cpuMask;
    EXPECT_EQ(EXIT_OK, ParseOneOption('o', "dir", options, cpuList, cpuMask));
    EXPECT_EQ("dir", options.outputDir);
    EXPECT_EQ(EXIT_OK, ParseOneOption('e', "sched/sched_switch", options, cpuList, cpuMask));
    EXPECT_EQ(EXIT_OK, ParseOneOption('b', "1024", options, cpuList, cpuMask));
    EXPECT_EQ(1024, options.bufferSizeKb);
    EXPECT_EQ(EXIT_OK, ParseOneOption('p', "5", options, cpuList, cpuMask));
    EXPECT_EQ(5, options.periodSec);
    EXPECT_EQ(EXIT_OK, ParseOneOption('c', "0-1", options, cpuList, cpuMask));
    EXPECT_EQ("0-1", cpuList);
    EXPECT_EQ(EXIT_OK, ParseOneOption('M', "ff", options, cpuList, cpuMask));
    EXPECT_EQ("ff", cpuMask);
    EXPECT_EQ(EXIT_OK, ParseOneOption('L', "/tmp/lock", options, cpuList, cpuMask));
    EXPECT_EQ("/tmp/lock", options.lockPath);
    EXPECT_EQ(EXIT_OK, ParseOneOption('m', "1048576", options, cpuList, cpuMask));
    EXPECT_EQ(1048576U, options.maxBytes);
    EXPECT_EQ(EXIT_OK, ParseOneOption('h', "", options, cpuList, cpuMask));
}

TEST(FtraceMainOptionTest, ParseOneOptionRejectsBadValues)
{
    Options options;
    std::string cpuList;
    std::string cpuMask;
    EXPECT_EQ(EXIT_BAD_ARGS, ParseOneOption('b', "x", options, cpuList, cpuMask));
    EXPECT_EQ(EXIT_BAD_ARGS, ParseOneOption('p', "x", options, cpuList, cpuMask));
    EXPECT_EQ(EXIT_BAD_ARGS, ParseOneOption('m', "-1", options, cpuList, cpuMask));
    EXPECT_EQ(EXIT_BAD_ARGS, ParseOneOption(999, "", options, cpuList, cpuMask));
}

TEST(FtraceMainOptionTest, FinishCommandLineAndKvs)
{
    Options options;
    EXPECT_EQ(EXIT_BAD_ARGS, FinishCommandLine(options, ""));
    options.outputDir = "/tmp";
    options.eventList = "sched/sched_switch";
    options.bufferSizeKb = 0;
    options.periodSec = -1;
    EXPECT_EQ(EXIT_OK, FinishCommandLine(options, "ff"));
    EXPECT_EQ(4096, options.bufferSizeKb);
    EXPECT_EQ(0, options.periodSec);
    EXPECT_EQ("ff", options.cpuMask);
    EXPECT_NE(std::string::npos, BuildStartKvs(options, "0", "ff").find("output=/tmp"));
}

TEST(FtraceMainOptionTest, ResolveCpusAndDiskSpace)
{
    Options options;
    std::vector<int32_t> cpus;
    EXPECT_TRUE(ResolveCpus(options, "0-1", cpus));
    EXPECT_EQ(2U, cpus.size());

    cpus.clear();
    options.cpuMask = "00000003";
    EXPECT_TRUE(ResolveCpus(options, "", cpus));
    EXPECT_EQ(2U, cpus.size());

    cpus.clear();
    EXPECT_FALSE(ResolveCpus(options, "bad", cpus));

    cpus.clear();
    options.cpuMask = "zz";
    EXPECT_FALSE(ResolveCpus(options, "", cpus));

    MainUtTempDir dir;
    options.cpuMask.clear();
    options.outputDir = dir.Path();
    options.bufferSizeKb = 1;
    uint64_t freeMb = 0;
    EXPECT_TRUE(CheckDiskSpace(options, std::vector<int32_t>{0}, freeMb));
}

TEST(FtraceMainStepTest, SelfCheckFailsOnMissingTracefsOrEvent)
{
    Options options;
    options.outputDir = "/tmp";
    options.eventList = "no/such_event";
    std::string traceRoot;
    std::vector<EventSpec> specs;
    std::vector<int32_t> cpus;
    EXPECT_EQ(EXIT_ENV_CHECK, RunSelfCheck(options, "", traceRoot, specs, cpus));
}

TEST(FtraceMainStepTest, NodeLockSingleInstance)
{
    MainUtTempDir dir;
    Options options;
    options.lockPath = dir.At("node.lock");
    int32_t firstFd = -1;
    EXPECT_EQ(EXIT_OK, AcquireNodeLock(options, firstFd));
    ASSERT_GE(firstFd, 0);

    int32_t secondFd = -1;
    EXPECT_EQ(EXIT_LOCK_BUSY, AcquireNodeLock(options, secondFd));
    EXPECT_EQ(-1, secondFd);
    close(firstFd);

    Options noLock;
    int32_t noLockFd = -1;
    EXPECT_EQ(EXIT_OK, AcquireNodeLock(noLock, noLockFd));
    EXPECT_EQ(-1, noLockFd);
}

TEST(FtraceMainStepTest, ArtifactMetaAndReaders)
{
    MainUtTempDir dir;
    ASSERT_FALSE(dir.Path().empty());
    BuildMainTraceTree(dir.Path());

    Options options;
    options.outputDir = dir.At("out");
    ASSERT_TRUE(fs::create_directories(options.outputDir));
    options.eventList = "sched/sched_switch";
    options.bufferSizeKb = 1024;
    options.pageSize = 64;
    options.pageDataOffset = 16;
    const std::vector<EventSpec> specs{{"sched", "sched_switch"}};
    const std::vector<int32_t> cpus{0};
    const std::string threadMapPath = options.outputDir + "/thread_map.json";

    EXPECT_EQ(EXIT_OK, WriteArtifactMeta(options, dir.Path(), specs, threadMapPath));
    EXPECT_TRUE(fs::exists(options.outputDir + "/trace_event_meta.json"));

    std::vector<std::unique_ptr<CpuReader>> readers;
    EXPECT_EQ(EXIT_OK, StartReaders(options, dir.Path(), specs, cpus, readers));
    EXPECT_EQ(1U, readers.size());
    EXPECT_EQ(0U, SumReaderBytes(readers));
    EXPECT_EQ(0U, SumReaderEvents(readers));
    EXPECT_EQ(0U, ReadTotalDrops(dir.Path(), cpus));

    ResetMainGlobals();
    gEndReason.store(static_cast<uint32_t>(EndReason::NORMAL));
    EXPECT_EQ(EXIT_OK, FinishCollection(options, dir.Path(), threadMapPath, readers, 0));
}

TEST(FtraceMainStepTest, MonitorStopsOnPeriod)
{
    MainUtTempDir dir;
    BuildMainTraceTree(dir.Path());
    Options options;
    options.outputDir = dir.Path();
    options.periodSec = 1;
    options.bufferSizeKb = 1;
    const std::vector<int32_t> cpus{0};
    const std::vector<std::unique_ptr<CpuReader>> readers;

    ResetMainGlobals();
    gWindowStartNs = 0; // already past the period, so the first loop iteration stops
    EXPECT_EQ(0U, RunMonitor(options, dir.Path(), cpus, readers, -1));
    EXPECT_TRUE(gStopRequested.load());
    EXPECT_EQ(static_cast<uint32_t>(EndReason::PERIOD), gEndReason.load());
}

TEST(FtraceMainStepTest, WatchdogAndSignals)
{
    Options options;
    options.periodSec = 0;
    StartLifetimeWatchdog(options, "/tmp"); // unbounded lifetime: logs and returns

    ResetMainGlobals();
    SignalHandler(SIGUSR1);
    EXPECT_TRUE(gHeartbeatRequested.load());
    SignalHandler(SIGTERM);
    EXPECT_TRUE(gStopRequested.load());
    EXPECT_EQ(static_cast<uint32_t>(EndReason::SIGNAL), gEndReason.load());
    SignalHandler(SIGINT);
    ResetMainGlobals();
}

TEST(FtraceMainMiscTest, TakeOverStaleLockRejectsMismatches)
{
    MainUtTempDir dir;
    const std::string comm = ReadFirstLine("/proc/self/comm");
    const std::string boot = ReadBootId();
    const std::string lock = dir.At("lock");

    ASSERT_TRUE(MainUtWriteFile(lock, "pid=99999999 comm=" + comm + " boot=" + boot + " hb=0\n"));
    EXPECT_FALSE(TakeOverStaleLock(lock)); // holder is gone

    ASSERT_TRUE(MainUtWriteFile(lock, "pid=99999999 comm=" + comm + " boot=other hb=0\n"));
    EXPECT_FALSE(TakeOverStaleLock(lock)); // different boot

    ASSERT_TRUE(MainUtWriteFile(lock, "pid=99999999 comm=" + comm + "\n"));
    EXPECT_FALSE(TakeOverStaleLock(lock)); // heartbeat missing
}

TEST(FtraceMainStepTest, NodeLockOpenFailure)
{
    MainUtTempDir dir;
    Options options;
    options.lockPath = dir.At("no_such_dir/node.lock");
    int32_t lockFd = -1;
    EXPECT_EQ(EXIT_ENV_CHECK, AcquireNodeLock(options, lockFd));
    EXPECT_EQ(-1, lockFd);
}

TEST(FtraceMainStepTest, StartReadersFailsWhenTracingOnUnavailable)
{
    MainUtTempDir dir;
    BuildMainTraceTree(dir.Path());
    ASSERT_TRUE(fs::remove(dir.Path() + "/tracing_on"));
    ASSERT_TRUE(fs::create_directories(dir.Path() + "/tracing_on")); // cannot be written

    Options options;
    options.outputDir = dir.At("out");
    ASSERT_TRUE(fs::create_directories(options.outputDir));
    options.pageSize = 64;
    options.pageDataOffset = 16;
    const std::vector<EventSpec> specs{{"sched", "sched_switch"}};
    const std::vector<int32_t> cpus{0};

    std::vector<std::unique_ptr<CpuReader>> readers;
    EXPECT_EQ(EXIT_TRACEFS, StartReaders(options, dir.Path(), specs, cpus, readers));
}

TEST(FtraceMainStepTest, FinishCollectionReportsReaderError)
{
    MainUtTempDir dir;
    BuildMainTraceTree(dir.Path());
    ASSERT_TRUE(fs::remove(dir.Path() + "/per_cpu/cpu0/trace_pipe_raw"));

    Options options;
    options.outputDir = dir.At("out");
    ASSERT_TRUE(fs::create_directories(options.outputDir));
    options.pageSize = 64;
    options.pageDataOffset = 16;
    const std::vector<EventSpec> specs{{"sched", "sched_switch"}};
    const std::vector<int32_t> cpus{0};
    const std::string threadMapPath = options.outputDir + "/thread_map.json";

    std::vector<std::unique_ptr<CpuReader>> readers;
    ASSERT_EQ(EXIT_OK, StartReaders(options, dir.Path(), specs, cpus, readers));
    ResetMainGlobals();
    EXPECT_EQ(EXIT_COLLECT_FAILED, FinishCollection(options, dir.Path(), threadMapPath, readers, 0));
}
