#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd.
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


import pytest

from ms_interface import utils
from ms_interface.aicore_error_parser import AicoreErrorParser


class TestSocVersionFallback:
    # 由 change_test_dir fixture 在运行时赋值
    temp = None
    debug_info = None

    @pytest.mark.usefixtures("change_test_dir")
    def test_platform_failure_is_not_reported_as_a_root_cause(self, mocker):
        # The platform query failure is recovered from by the cce fallback: it
        # must not be listed as a root cause of the AI Core error.
        dsmi = mocker.patch("ms_interface.aicore_error_parser.DSMIInterface")
        dsmi.return_value.get_chip_info.side_effect = OSError("dsmi unavailable")
        mocker.patch.object(
            AicoreErrorParser, "get_soc_version_from_cce", return_value="Ascend910B2"
        )
        root_cause = utils.ExceptionRootCause()
        saved_causes, saved_cache_error = root_cause.causes, root_cause.cache_error
        causes = root_cause.causes = []
        root_cause.cache_error = True
        try:
            assert AicoreErrorParser.get_soc_version("cce_file") == "Ascend910B2"
        finally:
            root_cause.causes, root_cause.cache_error = saved_causes, saved_cache_error

        assert causes == []
        # A warning is written to debug_info.txt instead of stdout.
        debug_info = self.debug_info.read_text(encoding="utf-8")
        assert "Failed to get soc_version from platform" in debug_info
