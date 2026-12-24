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
#include <cstdint>
#include <limits>
#include <string>
#include <unordered_map>
#include <vector>

#include "gtest/gtest.h"
#include "json_tool.h"

namespace {
constexpr int32_t JSON_INT_VALUE = 7;
constexpr double JSON_DOUBLE_VALUE = 1.5;
constexpr size_t JSON_ARRAY_SIZE = 2;

std::string MakeMixedJson()
{
    return "{\"name\":\"msprof\",\"id\":7,\"score\":1.5,\"active\":true,"
           "\"missing\":null,\"tags\":[1,2],\"child\":{\"key\":\"value\"}}";
}
} // namespace

class NANO_JSON_UTEST : public testing::Test {
protected:
    void SetUp() override {}
    void TearDown() override {}
};

TEST_F(NANO_JSON_UTEST, ParseObjectAndReadTypedValues)
{
    NanoJson::Json json(MakeMixedJson());
    EXPECT_TRUE(json.Contains("name"));
    EXPECT_EQ("msprof", json["name"].GetValue<std::string>());
    EXPECT_EQ(JSON_INT_VALUE, json["id"].GetValue<int64_t>());
    EXPECT_DOUBLE_EQ(JSON_DOUBLE_VALUE, json["score"].GetValue<double>());
    EXPECT_TRUE(json["active"].GetValue<bool>());
    EXPECT_EQ(nullptr, json["missing"].GetValue<void*>());
    EXPECT_EQ(JSON_ARRAY_SIZE, json["tags"].GetValue<NanoJson::JsonArray>().size());
    EXPECT_EQ(1, json["tags"][0].GetValue<int64_t>());
    EXPECT_EQ(1U, json["child"].GetValue<NanoJson::JsonObj>().size());
    EXPECT_TRUE(json.Begin() != json.End());
    EXPECT_FALSE(json.GetJsonValue().Contains("not-exist"));
}

TEST_F(NANO_JSON_UTEST, RemoveKeyAndSerializeValues)
{
    NanoJson::Json json(MakeMixedJson());
    json.RemoveByKey("child");
    EXPECT_FALSE(json.Contains("child"));
    EXPECT_FALSE(json.ToString().empty());

    json["text"] = "value";
    json["number"] = static_cast<int32_t>(JSON_INT_VALUE);
    json["count"] = static_cast<uint32_t>(JSON_ARRAY_SIZE);
    json["ratio"] = JSON_DOUBLE_VALUE;
    json["valid"] = true;
    EXPECT_EQ("value", json["text"].GetValue<std::string>());
    EXPECT_EQ(JSON_INT_VALUE, json["number"].GetValue<int32_t>());
    EXPECT_EQ(JSON_ARRAY_SIZE, json["count"].GetValue<uint32_t>());
    EXPECT_DOUBLE_EQ(JSON_DOUBLE_VALUE, json["ratio"].GetValue<double>());
    EXPECT_TRUE(json["valid"].GetValue<bool>());
}

TEST_F(NANO_JSON_UTEST, BuildArrayAndObjectValues)
{
    std::vector<int32_t> nums = {1, 2};
    NanoJson::JsonValue array;
    array = nums;
    EXPECT_EQ(JSON_ARRAY_SIZE, array.GetValue<NanoJson::JsonArray>().size());
    array.PushBack(array[0]);
    EXPECT_EQ(JSON_ARRAY_SIZE + 1, array.GetValue<NanoJson::JsonArray>().size());

    std::unordered_map<std::string, int32_t> values = {{"x", 1}};
    NanoJson::JsonValue object;
    object = values;
    EXPECT_EQ(1U, object.GetValue<NanoJson::JsonObj>().size());
    EXPECT_TRUE(object.Contains("x"));

    NanoJson::Json json;
    json = object;
    EXPECT_TRUE(json.Contains("x"));
}

TEST_F(NANO_JSON_UTEST, JsonValueAccessors)
{
    NanoJson::JsonValue object(NanoJson::JsonValueType::OBJECT);
    object["name"] = "msprof";
    EXPECT_EQ("msprof", object["name"].GetValue<std::string>());

    NanoJson::JsonValue array;
    array.SetArraySize(1);
    array[0] = JSON_INT_VALUE;
    EXPECT_EQ(JSON_INT_VALUE, array[0].GetValue<int32_t>());

    const std::string jsonText = object();
    EXPECT_NE(std::string::npos, jsonText.find("msprof"));
    EXPECT_TRUE(jsonText.find('{') != std::string::npos);
}

TEST_F(NANO_JSON_UTEST, InvalidJsonThrowsRuntimeError)
{
    EXPECT_THROW(NanoJson::Json json("{\"key\":bad}"), std::runtime_error);
    EXPECT_THROW(NanoJson::Json json("[1,2]"), std::runtime_error);
    EXPECT_THROW(NanoJson::JsonValue value(NanoJson::JsonValueType::INVALID);
                 NanoJson::Json json(value), std::runtime_error);
}

TEST_F(NANO_JSON_UTEST, InvalidNumberThrowsRuntimeErrorInsteadOfCrashing)
{
    // std::stod throws std::invalid_argument / std::out_of_range, both derived from std::logic_error.
    // Json::Parse must convert them to std::runtime_error instead of letting them escape.
    EXPECT_THROW(NanoJson::Json json("{\"key\":1e400}"), std::runtime_error);
    EXPECT_THROW(NanoJson::Json json("{\"key\":-1e400}"), std::runtime_error);
    EXPECT_THROW(NanoJson::Json json("{\"key\":1abc}"), std::runtime_error);
}

TEST_F(NANO_JSON_UTEST, UintValueAboveInt32MaxIsParsed)
{
    const std::string text = "{\"key\":4294967295}";
    NanoJson::Json json(text);
    EXPECT_EQ(4294967295ULL, json["key"].GetValue<uint64_t>());

    const std::string textInt64 = "{\"key\":9223372036854775807}";
    NanoJson::Json jsonInt64(textInt64);
    EXPECT_EQ(std::numeric_limits<int64_t>::max(), jsonInt64["key"].GetValue<int64_t>());
}

TEST_F(NANO_JSON_UTEST, NegativeIntBelowInt32MinIsParsed)
{
    const std::string text = "{\"key\":-2147483649}";
    NanoJson::Json json(text);
    EXPECT_EQ(-2147483649LL, json["key"].GetValue<int64_t>());

    const std::string textMin = "{\"key\":-9223372036854775808}";
    NanoJson::Json jsonMin(textMin);
    EXPECT_EQ(std::numeric_limits<int64_t>::min(), jsonMin["key"].GetValue<int64_t>());
}

TEST_F(NANO_JSON_UTEST, NumberFollowedByGarbageIsStillRejected)
{
    // Regression guard: the integer branches must parse exactly the token std::stod recognised,
    // so a numeric prefix followed by garbage never becomes a silently accepted value.
    EXPECT_THROW(NanoJson::Json json("{\"key\":12abc}"), std::runtime_error);
    EXPECT_THROW(NanoJson::Json json("{\"key\":1.5abc}"), std::runtime_error);
}

TEST_F(NANO_JSON_UTEST, ExponentWithoutFractionIsDouble)
{
    // 1e3 contains no '.', so it must not fall into the integer branch where stoull would
    // consume only the "1" prefix and drop "e3".
    const std::string positive = "{\"key\":1e3}";
    NanoJson::Json jsonPositive(positive);
    EXPECT_DOUBLE_EQ(1000.0, jsonPositive["key"].GetValue<double>());

    const std::string negative = "{\"key\":-1e3}";
    NanoJson::Json jsonNegative(negative);
    EXPECT_DOUBLE_EQ(-1000.0, jsonNegative["key"].GetValue<double>());

    const std::string upperCase = "{\"key\":1E3}";
    NanoJson::Json jsonUpperCase(upperCase);
    EXPECT_DOUBLE_EQ(1000.0, jsonUpperCase["key"].GetValue<double>());
}

TEST_F(NANO_JSON_UTEST, Uint64BoundaryIsParsed)
{
    const std::string maxValue = "{\"key\":18446744073709551615}";
    NanoJson::Json jsonMax(maxValue);
    EXPECT_EQ(std::numeric_limits<uint64_t>::max(), jsonMax["key"].GetValue<uint64_t>());

    // One above UINT64_MAX: stoull throws std::out_of_range, which the integer branch
    // catches and converts to a parse failure, so the exception must not escape.
    const std::string overflow = "{\"key\":18446744073709551616}";
    EXPECT_THROW(NanoJson::Json jsonOverflow(overflow), std::runtime_error);
}
