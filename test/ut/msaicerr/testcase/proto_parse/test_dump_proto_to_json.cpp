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

#include <gtest/gtest.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

extern "C" {
int32_t ParseDumpProtoToJson(const char* data, size_t dataLength, const char* path);
const char* GetLastParseErrorMsg(void);
}

class TestDumpProtoToJson : public ::testing::Test {
protected:
    void SetUp() override {}
    void TearDown() override {}
};

TEST_F(TestDumpProtoToJson, NullDataReturnsMinusOne)
{
    int32_t result = ParseDumpProtoToJson(nullptr, 10, "/tmp/out.json");
    EXPECT_EQ(result, -1);
}

TEST_F(TestDumpProtoToJson, NullPathReturnsMinusOne)
{
    const char data[] = "test data";
    int32_t result = ParseDumpProtoToJson(data, sizeof(data), nullptr);
    EXPECT_EQ(result, -1);
}

TEST_F(TestDumpProtoToJson, DataLengthLessThanUint64ReturnsMinusOne)
{
    const char data[] = "abc";
    int32_t result = ParseDumpProtoToJson(data, 1, "/tmp/out.json");
    EXPECT_EQ(result, -1);
}

TEST_F(TestDumpProtoToJson, DataLengthLessThanHeadLengthPlusUint64ReturnsMinusOne)
{
    uint64_t headLength = 100;
    char data[sizeof(uint64_t) + 1];
    (void)memcpy_s(data, sizeof(data), &headLength, sizeof(uint64_t));
    int32_t result = ParseDumpProtoToJson(data, sizeof(uint64_t) + 1, "/tmp/out.json");
    EXPECT_EQ(result, -1);
}

TEST_F(TestDumpProtoToJson, HeadLengthUint64MaxReturnsMinusOne)
{
    char data[sizeof(uint64_t) + 8];
    (void)memset(data, 0xFF, sizeof(data));
    int32_t result = ParseDumpProtoToJson(data, sizeof(data), "/tmp/out.json");
    EXPECT_EQ(result, -1);
}

TEST_F(TestDumpProtoToJson, NullPathWithBinaryDataReturnsMinusOne)
{
    char data[64];
    (void)memset(data, 0xAB, sizeof(data));
    int32_t result = ParseDumpProtoToJson(data, sizeof(data), nullptr);
    EXPECT_EQ(result, -1);
}

TEST_F(TestDumpProtoToJson, UnalignedDataReturnsMinusOne)
{
    uint64_t headLength = 100;
    char data[sizeof(uint64_t) + 2];
    (void)memset(data, 0, sizeof(data));
    (void)memcpy_s(data + 1, sizeof(data) - 1, &headLength, sizeof(uint64_t));
    int32_t result = ParseDumpProtoToJson(data + 1, sizeof(data) - 1, "/tmp/out.json");
    EXPECT_EQ(result, -1);
}

// The parser does not print by itself: the reason of the last failure is
// reported through GetLastParseErrorMsg and logged by the caller.
TEST_F(TestDumpProtoToJson, ErrorMsgDescribesTheLastFailure)
{
    const char data[] = "test data";

    (void)ParseDumpProtoToJson(nullptr, 10, "/tmp/out.json");
    EXPECT_STREQ(GetLastParseErrorMsg(), "Input param check failed, data:null, dataLength:10, path:/tmp/out.json");

    (void)ParseDumpProtoToJson(data, 1, "/tmp/out.json");
    EXPECT_STREQ(
        GetLastParseErrorMsg(),
        "Input param check failed, dataLength must be greater than or equal to 8 bytes, get dataLength: 1 bytes");

    // The legal condition is dataLength >= headLength + 8: the boundary itself is valid.
    uint64_t headLength = 100;
    char small[sizeof(uint64_t) + 1] = {0};
    (void)memcpy_s(small, sizeof(small), &headLength, sizeof(headLength));
    (void)ParseDumpProtoToJson(small, sizeof(small), "/tmp/out.json");
    EXPECT_STREQ(
        GetLastParseErrorMsg(),
        "Input param check failed, dataLength needs to be greater than or equal to headLength(100) + 8 bytes, "
        "get dataLength: 9 bytes");
}

TEST_F(TestDumpProtoToJson, ErrorMsgContainsTheDirectoryOfTheJsonFile)
{
    // A valid (empty) message is needed so that the json file is written.
    const char data[sizeof(uint64_t)] = {0};

    (void)ParseDumpProtoToJson(data, sizeof(data), "/tmp/oam_tools_no_such_dir/out.json");

    // The text of strerror(errno) depends on the system, so only the prefix is checked.
    EXPECT_NE(
        std::string(GetLastParseErrorMsg())
            .find("Failed to get canonical path, directory: /tmp/oam_tools_no_such_dir, "),
        std::string::npos);
}

TEST_F(TestDumpProtoToJson, ErrorMsgIsEmptyWhenNoFailureWasReported)
{
    // An empty proto3 message is valid: 8 bytes of header with headLength 0.
    const char data[sizeof(uint64_t)] = {0};
    const std::string jsonFile = "/tmp/oam_tools_dump_parser_out.json";

    EXPECT_EQ(ParseDumpProtoToJson(data, sizeof(data), jsonFile.c_str()), 0);
    EXPECT_STREQ(GetLastParseErrorMsg(), "");
    (void)remove(jsonFile.c_str());
}
