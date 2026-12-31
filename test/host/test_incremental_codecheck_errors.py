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

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import incremental_codecheck as codecheck  # noqa: E402


def provide_git(monkeypatch, executable):
    monkeypatch.setattr(
        codecheck, "shutil", SimpleNamespace(which=lambda _: executable)
    )


def provide_results(monkeypatch, *results):
    responses = iter(results)

    def run(*args, **kwargs):
        return next(responses)

    monkeypatch.setattr(codecheck, "subprocess", SimpleNamespace(run=run))


def test_missing_git_is_an_error(monkeypatch):
    provide_git(monkeypatch, None)
    with pytest.raises(RuntimeError, match="git not found in PATH"):
        codecheck.staged_added_lines("example.py")


def test_failed_git_diff_is_an_error(monkeypatch):
    provide_git(monkeypatch, "/usr/bin/git")
    provide_results(
        monkeypatch, SimpleNamespace(returncode=128, stdout="", stderr="bad index")
    )
    with pytest.raises(RuntimeError, match="git diff failed for example.py: bad index"):
        codecheck.staged_added_lines("example.py")


def test_missing_git_identifies_the_failed_check(monkeypatch, caplog):
    provide_git(monkeypatch, None)
    assert codecheck.main(["example.py"]) == 1
    assert (
        "check staged lines failed for example.py: git not found in PATH" in caplog.text
    )


def test_ruff_error_identifies_the_failed_check(monkeypatch, caplog):
    provide_git(monkeypatch, "/usr/bin/git")
    provide_results(
        monkeypatch,
        SimpleNamespace(returncode=0, stdout="@@ -0,0 +1 @@\n+example", stderr=""),
        SimpleNamespace(returncode=2, stdout="", stderr="invalid config"),
    )
    assert codecheck.main(["example.py"]) == 1
    assert "check staged lines failed for example.py" in caplog.text
    assert "invalid config" in caplog.text


def test_no_added_lines_skips_ruff(monkeypatch):
    provide_git(monkeypatch, "/usr/bin/git")
    provide_results(monkeypatch, SimpleNamespace(returncode=0, stdout="", stderr=""))
    assert codecheck.main(["unchanged.py"]) == 0
