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
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "gtest/gtest.h"

#include "cpu_reader.h"
#include "file_owner.h"
#include "ftrace_log.h"
#include "ftrace_output.h"
#include "tracefs.h"

// Compiled from main.cpp with __PROF_LLT (see the CMakeLists in this directory).
int FtraceLltMain(int argc, char* argv[]);

namespace {
namespace fs = std::filesystem;

constexpr size_t kPageSize = 4096;
constexpr size_t kPageDataOffset = 16;
constexpr size_t kRawPageSize = 4096;

// One scratch directory per test; removed in the destructor.
class TempDir {
public:
    TempDir()
    {
        char tmpl[] = "/tmp/ftrace_ut_XXXXXX";
        char* dir = mkdtemp(tmpl);
        if (dir != nullptr) {
            path_ = dir;
        }
    }
    ~TempDir()
    {
        std::error_code ec;
        if (!path_.empty()) {
            fs::remove_all(path_, ec);
        }
    }
    TempDir(const TempDir&) = delete;
    TempDir& operator=(const TempDir&) = delete;

    const std::string& Path() const { return path_; }
    std::string At(const std::string& relative) const { return path_ + "/" + relative; }

private:
    std::string path_;
};

bool WriteFile(const std::string& path, const std::string& content)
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

std::string ReadBack(const std::string& path)
{
    std::ifstream in(path, std::ios::binary);
    return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
}

// Minimal tracefs tree: one event with a format, the global switches and one cpu stats file.
void BuildTraceTree(const std::string& root)
{
    ASSERT_TRUE(WriteFile(root + "/events/sched/sched_switch/id", "123\n"));
    ASSERT_TRUE(WriteFile(
        root + "/events/sched/sched_switch/format",
        "name: sched_switch\n"
        "ID: 123\n"
        "format:\n"
        "\tfield:unsigned short common_type;\toffset:0;\tsize:2;\tsigned:0;\n"
        "\tfield:unsigned char common_flags;\toffset:2;\tsize:1;\tsigned:0;\n"
        "\tfield:char prev_comm[16];\toffset:8;\tsize:16;\tsigned:1;\n"));
    ASSERT_TRUE(WriteFile(root + "/events/sched/sched_switch/enable", "0\n"));
    ASSERT_TRUE(WriteFile(root + "/events/enable", "0\n"));
    ASSERT_TRUE(WriteFile(root + "/set_event", ""));
    ASSERT_TRUE(WriteFile(root + "/trace_clock", "mono_raw\n"));
    ASSERT_TRUE(WriteFile(root + "/buffer_size_kb", "4096\n"));
    ASSERT_TRUE(WriteFile(root + "/tracing_cpumask", "0\n"));
    ASSERT_TRUE(WriteFile(root + "/tracing_on", "0\n"));
    ASSERT_TRUE(WriteFile(root + "/trace", ""));
    ASSERT_TRUE(WriteFile(root + "/per_cpu/cpu0/stats", "overrun: 3\ncommit overrun: 2\ndropped events: 1\n"));
}

// A ring buffer page with two data events and one padding entry.
std::string BuildRawPage()
{
    std::string page(kRawPageSize, '\0');
    const uint64_t commit = 40;
    std::memcpy(&page[8], &commit, sizeof(commit));
    const uint32_t firstEvent = 2; // type_len = 2 -> 2 * 4 + 4 = 12 bytes
    std::memcpy(&page[16], &firstEvent, sizeof(firstEvent));
    const uint32_t secondEvent = 1; // type_len = 1 -> 8 bytes
    std::memcpy(&page[28], &secondEvent, sizeof(secondEvent));
    const uint32_t padding = 29; // RB_TYPE_PADDING, payload length follows the header
    std::memcpy(&page[36], &padding, sizeof(padding));
    const uint32_t paddingLen = 16; // 16 + 4 = 20 bytes, ends exactly at offset 56
    std::memcpy(&page[40], &paddingLen, sizeof(paddingLen));
    return page;
}

Ftrace::Options MakeOptions(const std::string& outputDir)
{
    Ftrace::Options options;
    options.outputDir = outputDir;
    options.eventList = "sched/sched_switch";
    options.bufferSizeKb = 1024;
    return options;
}
} // namespace

TEST(FtraceFileOwnerTest, KeepsWorkingForNonRootCaller)
{
    TempDir dir;
    const std::string file = dir.At("out.bin");
    ASSERT_TRUE(WriteFile(file, "x"));

    // CI runs as a regular user: GiveBackOwnership returns before chmod/chown, and an invalid fd
    // must stay a no-op instead of aborting.
    const int32_t fd = open(file.c_str(), O_WRONLY | O_CLOEXEC);
    ASSERT_GE(fd, 0);
    Ftrace::GiveBackOwnership(fd);
    close(fd);
    Ftrace::GiveBackOwnership(-1);

    EXPECT_TRUE(fs::exists(file));
}

TEST(FtraceOutputFileTest, RejectsSymlinkLeaf)
{
    TempDir dir;
    const std::string victim = dir.At("victim.conf");
    const std::string link = dir.At("trace.cpu0.bin");
    ASSERT_TRUE(WriteFile(victim, "IMPORTANT"));
    std::error_code ec;
    fs::create_symlink(victim, link, ec);
    ASSERT_FALSE(ec);

    errno = 0;
    const int32_t fd = Ftrace::OpenOutputFile(link, false, 0644);
    EXPECT_LT(fd, 0);
    EXPECT_EQ(ELOOP, errno);
    if (fd >= 0) {
        close(fd);
    }
    EXPECT_EQ("IMPORTANT", ReadBack(victim));
    EXPECT_TRUE(fs::is_symlink(link));
}

TEST(FtraceOutputFileTest, RejectsHardlinkLeaf)
{
    TempDir dir;
    const std::string victim = dir.At("victim.conf");
    const std::string link = dir.At("trace.cpu0.bin");
    ASSERT_TRUE(WriteFile(victim, "IMPORTANT"));
    std::error_code ec;
    fs::create_hard_link(victim, link, ec);
    ASSERT_FALSE(ec);

    errno = 0;
    const int32_t fd = Ftrace::OpenOutputFile(link, false, 0644);
    EXPECT_LT(fd, 0);
    EXPECT_EQ(EMLINK, errno);
    if (fd >= 0) {
        close(fd);
    }
    EXPECT_EQ("IMPORTANT", ReadBack(victim));
}

TEST(FtraceOutputFileTest, RejectsExistingFileOwnedByUnexpectedUser)
{
    TempDir dir;
    const std::string path = dir.At("trace.cpu0.bin");
    ASSERT_TRUE(WriteFile(path, "IMPORTANT"));
    const int32_t fd = open(path.c_str(), O_RDWR | O_CLOEXEC);
    ASSERT_GE(fd, 0);

    errno = 0;
    EXPECT_FALSE(Ftrace::ValidateOutputFile(fd, false, static_cast<uid_t>(getuid() + 1)));
    EXPECT_EQ(EPERM, errno);
    close(fd);
    EXPECT_EQ("IMPORTANT", ReadBack(path));
}

TEST(FtraceOutputFileTest, RejectsSymlinkParentDirectory)
{
    TempDir dir;
    const std::string realDir = dir.At("real");
    const std::string linkDir = dir.At("link");
    std::error_code ec;
    fs::create_directory(realDir, ec);
    ASSERT_FALSE(ec);
    fs::create_directory_symlink(realDir, linkDir, ec);
    ASSERT_FALSE(ec);

    errno = 0;
    const int32_t fd = Ftrace::OpenOutputFile(linkDir + "/trace.cpu0.bin", false, 0644);
    EXPECT_LT(fd, 0);
    EXPECT_TRUE(errno == ELOOP || errno == ENOTDIR);
    if (fd >= 0) {
        close(fd);
    }
    EXPECT_FALSE(fs::exists(realDir + "/trace.cpu0.bin"));
}

TEST(FtraceOutputFileTest, RejectsFifoWithoutBlocking)
{
    TempDir dir;
    const std::string path = dir.At("trace.cpu0.bin");
    ASSERT_EQ(0, mkfifo(path.c_str(), 0644));

    errno = 0;
    const int32_t fd = Ftrace::OpenOutputFile(path, false, 0644);
    EXPECT_LT(fd, 0);
    if (fd >= 0) {
        close(fd);
    }
    EXPECT_TRUE(errno == ENXIO || errno == EINVAL);
}

TEST(FtraceOutputFileTest, OpensFileInWriteOnlyDirectory)
{
    TempDir dir;
    const std::string writeOnly = dir.At("writeonly");
    std::error_code ec;
    fs::create_directory(writeOnly, ec);
    ASSERT_FALSE(ec);
    ASSERT_EQ(0, chmod(writeOnly.c_str(), 0300));

    errno = 0;
    const int32_t fd = Ftrace::OpenOutputFile(writeOnly + "/trace.cpu0.bin", false, 0644);
    EXPECT_GE(fd, 0);
    if (fd >= 0) {
        EXPECT_TRUE(Ftrace::WriteAll(fd, "ok"));
        close(fd);
    }
    EXPECT_EQ(0, chmod(writeOnly.c_str(), 0700));
    EXPECT_TRUE(fs::exists(writeOnly + "/trace.cpu0.bin"));
}

TEST(FtraceOutputFileTest, TruncatesRegularFileAndAppendsOnRequest)
{
    TempDir dir;
    const std::string path = dir.At("trace.cpu0.bin");
    ASSERT_TRUE(WriteFile(path, "stale"));

    const int32_t fd = Ftrace::OpenOutputFile(path, false, 0644);
    ASSERT_GE(fd, 0);
    EXPECT_TRUE(Ftrace::WriteAll(fd, "fresh"));
    close(fd);
    EXPECT_EQ("fresh", ReadBack(path));

    const int32_t appendFd = Ftrace::OpenOutputFile(path, true, 0644);
    ASSERT_GE(appendFd, 0);
    EXPECT_TRUE(Ftrace::WriteAll(appendFd, "-tail"));
    close(appendFd);
    EXPECT_EQ("fresh-tail", ReadBack(path));
}

TEST(FtraceLogTest, WritesEveryChannel)
{
    auto& log = Ftrace::FtraceLog::Instance();
    log.Write("info", "unit test");
    log.Write("warn", "unit test");
    log.Write("error", "unit test");
    log.Event("start", "output=/tmp");
    log.KeyValues("start", "output=/tmp");
    log.Heartbeat(1, 2, 3, 4, 5, 0.5);
}

TEST(FtraceTraceFsTest, TextIoAndHash)
{
    TempDir dir;
    std::string content;
    EXPECT_FALSE(Ftrace::TraceFs::ReadText(dir.Path(), "missing", content));
    ASSERT_TRUE(Ftrace::TraceFs::WriteText(dir.Path(), "trace_clock", "mono_raw"));
    ASSERT_TRUE(Ftrace::TraceFs::ReadText(dir.Path(), "trace_clock", content));
    EXPECT_EQ("mono_raw", content);

    std::string root;
    (void)Ftrace::TraceFs::DetectRoot(root); // false on a host without mounted tracefs
    const std::string hash = Ftrace::TraceFs::HashOf(content);
    EXPECT_EQ(hash, Ftrace::TraceFs::HashOf(content));
    EXPECT_EQ(16U, hash.size());
}

TEST(FtraceTraceFsTest, ParsesFormatAndCountsDrops)
{
    TempDir dir;
    BuildTraceTree(dir.Path());
    const Ftrace::EventSpec spec{"sched", "sched_switch"};
    EXPECT_TRUE(Ftrace::TraceFs::CheckEvent(dir.Path(), spec));

    Ftrace::TraceEvent event;
    ASSERT_TRUE(Ftrace::TraceFs::ParseFormat(dir.Path(), spec, event));
    EXPECT_EQ("sched", event.system);
    EXPECT_EQ("sched_switch", event.name);
    EXPECT_EQ(123, event.kernelId);
    EXPECT_EQ(3U, event.fields.size());
    EXPECT_FALSE(event.formatHash.empty());

    uint64_t drops = 0;
    ASSERT_TRUE(Ftrace::TraceFs::ReadCpuDrops(dir.Path(), 0, drops));
    EXPECT_EQ(6U, drops);
}

TEST(FtraceTraceFsTest, PrepareStartStopAndClear)
{
    TempDir dir;
    BuildTraceTree(dir.Path());
    Ftrace::Options options = MakeOptions(dir.At("out"));
    const std::vector<Ftrace::EventSpec> specs{{"sched", "sched_switch"}};
    const std::vector<int32_t> cpus{0, 1};

    ASSERT_TRUE(Ftrace::TraceFs::Prepare(dir.Path(), options, specs, cpus));
    EXPECT_TRUE(Ftrace::TraceFs::Start(dir.Path()));
    EXPECT_TRUE(Ftrace::TraceFs::Stop(dir.Path()));
    EXPECT_TRUE(Ftrace::TraceFs::Clear(dir.Path()));

    EXPECT_EQ("0", ReadBack(dir.Path() + "/tracing_on"));
    EXPECT_EQ("00000003", ReadBack(dir.Path() + "/tracing_cpumask")); // cpus 0 and 1
}

TEST(FtraceTraceFsTest, PrepareFailsWithoutWritableRoot)
{
    TempDir dir;
    Ftrace::Options options = MakeOptions(dir.At("out"));
    const std::vector<Ftrace::EventSpec> specs{{"sched", "sched_switch"}};
    const std::vector<int32_t> cpus{0};

    // No tracefs tree under this root: the trace_clock write fails and Prepare reports it.
    EXPECT_FALSE(Ftrace::TraceFs::Prepare(dir.At("no_such_root"), options, specs, cpus));
}

TEST(FtraceTraceFsTest, WritesEventMetaAndThreadMap)
{
    TempDir dir;
    BuildTraceTree(dir.Path());
    const std::vector<Ftrace::EventSpec> specs{{"sched", "sched_switch"}};

    const std::string meta = dir.At("trace_event_meta.json");
    ASSERT_TRUE(Ftrace::TraceFs::WriteEventMetaJson(dir.Path(), specs, kPageSize, kPageDataOffset, meta));
    const std::string metaText = ReadBack(meta);
    EXPECT_NE(std::string::npos, metaText.find("clock"));
    EXPECT_NE(std::string::npos, metaText.find("sched_switch"));

    const std::string threads = dir.At("thread_map.json");
    ASSERT_TRUE(Ftrace::TraceFs::WriteThreadMapJson(threads, 1, 2));
    EXPECT_FALSE(ReadBack(threads).empty());
}

TEST(FtraceCpuReaderTest, MissingRawFileReportsError)
{
    TempDir dir;
    Ftrace::CpuReader reader(1, dir.Path(), dir.At("cpu1.bin"), kPageSize, kPageDataOffset);
    reader.Start();
    reader.Join();

    EXPECT_TRUE(reader.Finished());
    EXPECT_EQ(0U, reader.Bytes());
    EXPECT_FALSE(reader.Error().empty());
    EXPECT_FALSE(reader.Snapshot().ok);
}

TEST(FtraceCpuReaderTest, ReadsPagesAndCountsEvents)
{
    TempDir dir;
    ASSERT_TRUE(WriteFile(dir.At("per_cpu/cpu0/trace_pipe_raw"), BuildRawPage()));

    Ftrace::CpuReader reader(0, dir.Path(), dir.At("cpu0.bin"), kPageSize, kPageDataOffset);
    reader.Start();
    reader.RequestStop();
    reader.Join();

    EXPECT_TRUE(reader.Finished());
    EXPECT_EQ(static_cast<uint64_t>(kPageSize), reader.Bytes());
    EXPECT_EQ(2U, reader.Events()); // two data events, the padding entry is not counted
    EXPECT_TRUE(reader.Error().empty());
    EXPECT_EQ(static_cast<uintmax_t>(kPageSize), fs::file_size(dir.At("cpu0.bin")));
}

TEST(FtraceMainTest, HelpExitsOk)
{
    char arg0[] = "ftrace_collector";
    char arg1[] = "--help";
    char* argv[] = {arg0, arg1, nullptr};
    optind = 1;

    EXPECT_EQ(Ftrace::EXIT_OK, FtraceLltMain(2, argv));
}

TEST(FtraceMainTest, UnknownOptionIsBadArgs)
{
    char arg0[] = "ftrace_collector";
    char arg1[] = "--no-such-option";
    char* argv[] = {arg0, arg1, nullptr};
    optind = 1;

    EXPECT_EQ(Ftrace::EXIT_BAD_ARGS, FtraceLltMain(2, argv));
}

TEST(FtraceMainTest, InvalidBufferSizeIsBadArgs)
{
    char arg0[] = "ftrace_collector";
    char arg1[] = "-b";
    char arg2[] = "abc";
    char* argv[] = {arg0, arg1, arg2, nullptr};
    optind = 1;

    EXPECT_EQ(Ftrace::EXIT_BAD_ARGS, FtraceLltMain(3, argv));
}

TEST(FtraceMainTest, MissingMandatoryOptionsIsBadArgs)
{
    char arg0[] = "ftrace_collector";
    char arg1[] = "-o";
    char arg2[] = "/tmp/ftrace_ut_out";
    char* argv[] = {arg0, arg1, arg2, nullptr};
    optind = 1;

    EXPECT_EQ(Ftrace::EXIT_BAD_ARGS, FtraceLltMain(3, argv));
}

TEST(FtraceTraceFsTest, RejectsMissingEventAndStats)
{
    TempDir dir;
    const Ftrace::EventSpec spec{"sched", "sched_switch"};
    EXPECT_FALSE(Ftrace::TraceFs::CheckEvent(dir.Path(), spec));

    Ftrace::TraceEvent event;
    EXPECT_FALSE(Ftrace::TraceFs::ParseFormat(dir.Path(), spec, event));

    uint64_t drops = 1;
    EXPECT_FALSE(Ftrace::TraceFs::ReadCpuDrops(dir.Path(), 0, drops));
    EXPECT_EQ(0U, drops);
}

TEST(FtraceTraceFsTest, FormatWithoutFieldsIsRejected)
{
    TempDir dir;
    ASSERT_TRUE(WriteFile(dir.Path() + "/events/sched/sched_switch/format", "format:\n\tnot-a-field\n"));
    ASSERT_TRUE(WriteFile(dir.Path() + "/events/sched/sched_switch/id", "1\n"));

    Ftrace::TraceEvent event;
    EXPECT_FALSE(Ftrace::TraceFs::ParseFormat(dir.Path(), Ftrace::EventSpec{"sched", "sched_switch"}, event));
}

TEST(FtraceTraceFsTest, PrepareHonoursMaskAndCpuList)
{
    TempDir dir;
    BuildTraceTree(dir.Path());
    Ftrace::Options options = MakeOptions(dir.At("out"));
    const std::vector<Ftrace::EventSpec> specs{{"sched", "sched_switch"}};

    // Two 32 bit words: cpu 40 sits in the high word, cpu 0 in the low one.
    ASSERT_TRUE(Ftrace::TraceFs::Prepare(dir.Path(), options, specs, std::vector<int32_t>{0, 40}));
    EXPECT_EQ("00000100,00000001", ReadBack(dir.Path() + "/tracing_cpumask"));

    // -M wins over the cpu list.
    options.cpuMask = "0000000f";
    ASSERT_TRUE(Ftrace::TraceFs::Prepare(dir.Path(), options, specs, std::vector<int32_t>{0}));
    EXPECT_EQ("0000000f", ReadBack(dir.Path() + "/tracing_cpumask"));

    // Empty mask and no cpus: the mask write is skipped, the remaining steps still run.
    ASSERT_TRUE(Ftrace::TraceFs::Prepare(dir.Path(), Ftrace::Options{}, specs, std::vector<int32_t>{}));
}

TEST(FtraceTraceFsTest, WritersFailOnUnwritablePaths)
{
    TempDir dir;
    BuildTraceTree(dir.Path());
    const std::vector<Ftrace::EventSpec> specs{{"sched", "sched_switch"}};
    EXPECT_FALSE(Ftrace::TraceFs::WriteEventMetaJson(
        dir.Path(), specs, kPageSize, kPageDataOffset, dir.At("missing/meta.json")));
    EXPECT_FALSE(Ftrace::TraceFs::WriteThreadMapJson(dir.At("missing/threads.json"), 1, 2));
    EXPECT_EQ(16U, Ftrace::TraceFs::HashOf("").size());
}

TEST(FtraceCpuReaderTest, OutputPathFailureReportsError)
{
    TempDir dir;
    ASSERT_TRUE(WriteFile(dir.At("per_cpu/cpu0/trace_pipe_raw"), ""));

    Ftrace::CpuReader reader(0, dir.Path(), dir.At("missing/cpu0.bin"), kPageSize, kPageDataOffset);
    reader.Start();
    reader.Join();

    EXPECT_TRUE(reader.Finished());
    EXPECT_FALSE(reader.Error().empty());
}

TEST(FtraceCpuReaderTest, SymlinkOutputIsRejected)
{
    TempDir dir;
    ASSERT_TRUE(WriteFile(dir.At("per_cpu/cpu0/trace_pipe_raw"), BuildRawPage()));
    const std::string victim = dir.At("victim.conf");
    ASSERT_TRUE(WriteFile(victim, "IMPORTANT"));
    std::error_code ec;
    fs::create_symlink(victim, dir.At("cpu0.bin"), ec);
    ASSERT_FALSE(ec);

    Ftrace::CpuReader reader(0, dir.Path(), dir.At("cpu0.bin"), kPageSize, kPageDataOffset);
    reader.Start();
    reader.Join();

    EXPECT_TRUE(reader.Finished());
    EXPECT_FALSE(reader.Error().empty());
    EXPECT_EQ(0U, reader.Bytes());
    EXPECT_EQ("IMPORTANT", ReadBack(victim));
}

TEST(FtraceTraceFsTest, WritersRejectSymlinkOutput)
{
    TempDir dir;
    BuildTraceTree(dir.Path());
    const std::vector<Ftrace::EventSpec> specs{{"sched", "sched_switch"}};

    const std::string metaVictim = dir.At("meta_victim");
    ASSERT_TRUE(WriteFile(metaVictim, "IMPORTANT"));
    const std::string meta = dir.At("trace_event_meta.json");
    std::error_code ec;
    fs::create_symlink(metaVictim, meta, ec);
    ASSERT_FALSE(ec);
    EXPECT_FALSE(Ftrace::TraceFs::WriteEventMetaJson(dir.Path(), specs, kPageSize, kPageDataOffset, meta));
    EXPECT_EQ("IMPORTANT", ReadBack(metaVictim));

    const std::string threadVictim = dir.At("thread_victim");
    ASSERT_TRUE(WriteFile(threadVictim, "IMPORTANT"));
    const std::string threads = dir.At("thread_map.json");
    ec.clear();
    fs::create_symlink(threadVictim, threads, ec);
    ASSERT_FALSE(ec);
    EXPECT_FALSE(Ftrace::TraceFs::WriteThreadMapJson(threads, 1, 2));
    EXPECT_EQ("IMPORTANT", ReadBack(threadVictim));
}
