#!/usr/bin/env python
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ----------------------------------------------------------------------------
from ms_interface.ascend_handler import AscendHandlerBase


class Ascend960prHandler(AscendHandlerBase):
    # 960PR 与 960DT 虽同属 960 家族，但不能合并用裸 "960" 前缀匹配：
    # 编译器要求的型号入参必须是 "960PR" / "960DT" 这样的完整型号，
    # 裸 "960" 不在编译器支持列表中（msopgen 会报 COMPUTE_UNIT 不支持），
    # 因此前缀只能取完整型号，否则还会把 960DT 一并命中。
    # 编译芯片即自身，与 960DT 一致，不像 Ascend350 那样复用母片。
    handle_chip_pre = "Ascend960PR"
