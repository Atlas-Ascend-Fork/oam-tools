#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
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

# ruff: noqa: E501, S607, PLR0915, PLR6301, PLR1722  # test mock methods, partial paths, long lines

# pylint: disable=protected-access,redefined-outer-name,attribute-defined-outside-init,unused-argument,broad-exception-caught,unused-import,unused-variable,redefined-builtin,reimported,no-member,function-redefined,possibly-used-before-assignment,no-self-argument,too-many-function-args,unexpected-keyword-arg,no-value-for-parameter  # pytest fixture/mock/cleanup patterns

import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest


GETOPT_STUB = textwrap.dedent(
    """\
    #!__PYTHON__
    import sys

    argv = sys.argv[1:]
    idx = argv.index("--")
    short_spec = ""
    long_spec = []
    i = 0
    while i < idx:
        if argv[i] == "-o":
            short_spec = argv[i + 1]
            i += 2
        elif argv[i] == "-l":
            long_spec = [x for x in argv[i + 1].split(",") if x]
            i += 2
        else:
            i += 1
    short_val = set()
    for ch_i, ch in enumerate(short_spec):
        if ch != ":" and ch_i + 1 < len(short_spec) and short_spec[ch_i + 1] == ":":
            short_val.add(ch)
    long_val = {x[:-1] for x in long_spec if x.endswith(":")}

    def q(s):
        return "'" + s.replace("'", "'\\\\''") + "'"

    out = []
    user = argv[idx + 1 :]
    j = 0
    while j < len(user):
        a = user[j]
        if a == "--":
            out.append("--")
            out.extend(q(x) for x in user[j + 1 :])
            break
        if a.startswith("--"):
            name, eq, val = a[2:].partition("=")
            if name in long_val:
                if eq:
                    out.extend([f"--{name}", q(val)])
                elif j + 1 < len(user):
                    out.extend([f"--{name}", q(user[j + 1])])
                    j += 1
                else:
                    sys.exit(1)
            elif eq:
                sys.exit(1)
            else:
                out.append(f"--{name}")
        elif a.startswith("-") and len(a) > 1:
            ch = a[1]
            if ch in short_val:
                if len(a) > 2:
                    out.extend([f"-{ch}", q(a[2:])])
                elif j + 1 < len(user):
                    out.extend([f"-{ch}", q(user[j + 1])])
                    j += 1
                else:
                    sys.exit(1)
            else:
                out.append(a)
        else:
            out.append(q(a))
        j += 1
    if "--" not in out:
        out.append("--")
    print(" ".join(out))
    """
)


REPO_ROOT = Path(__file__).resolve().parents[5]


def get_build_script_content():
    return (REPO_ROOT / "build.sh").read_text(encoding="utf-8")


def test_valid_components_match_test_runner():
    def components(script):
        match = re.search(r"^VALID_COMPONENTS=\(([^)]*)\)", script, re.M)
        assert match is not None, "VALID_COMPONENTS 未定义"
        return shlex.split(match.group(1))

    run_tests = (REPO_ROOT / "scripts/run_tests.sh").read_text(encoding="utf-8")
    assert components(get_build_script_content()) == components(run_tests)


def test_safe_rm_dir_defined():
    build_content = get_build_script_content()
    match = re.search(r"\nsafe_rm_dir\(\) \{(?P<body>.*?)\n\}", build_content, re.S)
    assert match is not None, "safe_rm_dir 函数未定义"

    function_body = match.group("body")
    assert '[ -z "${dir_path}" ] || [ ! -d "${dir_path}" ]' in function_body
    assert 'chmod -R u+w "${dir_path}" 2>/dev/null' in function_body
    assert 'rm -r -- "${dir_path}"' in function_body


def test_clean_cpack_staging_uses_safe_rm_dir():
    build_content = get_build_script_content()
    match = re.search(
        r"\nclean_cpack_staging\(\) \{(?P<body>.*?)\n\}", build_content, re.S
    )
    assert match is not None

    function_body = match.group("body")
    assert 'safe_rm_dir "${cpack_path}"' in function_body


def test_package_cleans_cpack_staging_before_make_package():
    build_content = get_build_script_content()
    assert (
        'make ${VERBOSE} -j${THREAD_NUM} && clean_cpack_staging "${BUILD_PATH}" && make package'
        in build_content
    )


def test_stale_artifacts_cleaned_before_make_package():
    # make package 前清理 build 目录下历史 cann*.run/rpm/deb，避免旧产物污染本次结果
    # （残留旧后缀被误当本次产物搬走）。清理须在 make package 之前。
    build_content = get_build_script_content()
    rm_idx = build_content.find("rm -f cann*.run cann*.rpm cann*.deb")
    pkg_idx = build_content.find("&& make package")
    assert rm_idx != -1, "make package 前应清理历史 cann*.run/rpm/deb 产物"
    assert rm_idx < pkg_idx, "清理历史产物必须在 make package 之前"


def test_artifact_moved_by_package_type():
    # 只搬本次 PACKAGE_TYPE 对应后缀的产物，不按固定顺序扫描 run/rpm/deb，
    # 避免残留旧后缀先命中导致搬错包类型。
    # PACKAGE_TYPE 取值含 deb,rpm 与 all（一次产出多个包），故先展开成后缀列表再逐个搬，
    # 不能直接用 cann*.${PACKAGE_TYPE}（cann*.all / cann*.deb,rpm 匹配不到任何产物）。
    build_content = get_build_script_content()
    assert 'compgen -G "cann*.${sfx}"' in build_content, "产物应按展开后的单个后缀查找"
    assert 'mv cann*.${sfx} "$BUILD_OUT_PATH"' in build_content, (
        "应搬运展开后各后缀的全部产物"
    )
    # 后缀列表必须覆盖多包取值，否则 all / deb,rpm 会漏搬。
    assert 'all)     PKG_SUFFIXES="deb rpm run"' in build_content, (
        "all 应展开为 deb rpm run 三种后缀"
    )
    assert 'deb,rpm) PKG_SUFFIXES="deb rpm"' in build_content, (
        "deb,rpm 应展开为 deb rpm 两种后缀"
    )
    # 不应再按固定顺序 for ext in run rpm deb 扫描（旧写法会先命中残留 run）。
    assert "for ext in run rpm deb" not in build_content, (
        "不应按固定顺序扫描 run/rpm/deb（会先命中残留旧产物）"
    )


def test_pkg_type_accepts_all_cann_cmake_values():
    # --pkg-type 取值集合须与 cann-cmake function/prepare.cmake 的 CPACK_GENERATOR
    # 分支一致：run / rpm / deb / deb,rpm / all。少一个会让流水线无法从 build.sh
    # 产出对应包类型。
    build_content = get_build_script_content()
    assert "run|rpm|deb|deb,rpm|all)" in build_content, (
        "--pkg-type 应接受 run/rpm/deb/deb,rpm/all 全部取值"
    )


def test_extra_cmake_args_are_appended_and_validated():
    build_content = get_build_script_content()
    assert "extra-cmake-args:" in build_content
    assert (
        'EXTRA_CMAKE_ARGS="${EXTRA_CMAKE_ARGS:+${EXTRA_CMAKE_ARGS} }-D$2"'
        in build_content
    )
    assert "^[A-Za-z0-9_]+=[A-Za-z0-9._/-]*$" in build_content
    assert "without spaces or shell metacharacters" in build_content


def test_extra_cmake_args_help_declares_scope_and_format():
    build_content = get_build_script_content()
    assert (
        "May be specified multiple times; applies to the main OAM tools build."
        in build_content
    )
    assert (
        "NAME=VALUE may contain only letters, digits, '_', '.', '/', and '-'."
        in build_content
    )


def test_profiling_target_option_and_packaging_precedence_are_defined():
    build_content = get_build_script_content()
    assert "--target=<TARGET>" in build_content
    assert 'BUILD_TARGET=""' in build_content
    assert 'PACKAGE_OPTION_SPECIFIED="off"' in build_content
    assert 'EFFECTIVE_BUILD_TARGET=""' in build_content
    assert "msprofbin|acp" in build_content
    assert "WARNING: --target is ignored when packaging is enabled" in build_content
    assert "WARNING: --ut/--cov are ignored in target build mode" in build_content


def test_profiling_target_builds_expected_cmake_targets():
    build_content = get_build_script_content()
    assert "-DOAM_BUILD_TARGET=${EFFECTIVE_BUILD_TARGET}" in build_content
    assert 'cmake --build "${BUILD_PATH}" --target ${BUILD_TARGETS}' in build_content


def test_build_type_and_path_option_validation_structure():
    build_content = get_build_script_content()
    assert "validate_positive_int()" in build_content
    assert "resolve_option_path()" in build_content
    assert (
        'ASCEND_HOME_PATH="$(resolve_option_path "$1" "$2" "false" "false")" || exit 1'
        in build_content
    )
    assert (
        'CANN_3RD_LIB_PATH="$(resolve_option_path "$1" "$2" "true" "true")" || exit 1'
        in build_content
    )
    build_type_branch = re.search(
        r"--build-type\)\n(?P<body>.*?)\n        ;;", build_content, re.S
    )
    assert build_type_branch is not None
    assert "&& exit 1" not in build_type_branch.group("body")
    assert "usage >&2" in build_type_branch.group("body")


@pytest.mark.parametrize(
    "args,expected_msg",
    [
        (["-j", "0"], "expected integer in 1..2147483647"),
        (["-j", "-1"], "expected a positive integer"),
        (["-j", "abc"], "expected a positive integer"),
        (["-j", "2147483648"], "expected integer in 1..2147483647"),
        (["--build-type=Foo"], "Invalid value 'Foo' for option '--build-type'"),
        (["--ascend_install_path="], "requires a non-empty path"),
        (["--cann_3rd_lib_path="], "requires a non-empty path"),
        (["--cann_3rd_lib_path=/tmp/has space/3rd"], "spaces are not supported"),
    ],
)
def test_checkopts_rejects_invalid_option_values(args, expected_msg):
    res = _run_build_checkopts(args)
    assert res.returncode != 0
    assert expected_msg in res.stderr
    if "spaces are not supported" not in expected_msg:
        assert "Usage:" in res.stderr
        assert "Usage:" not in res.stdout


def test_checkopts_accepts_valid_options_and_spaces_in_ascend_install_path():
    with tempfile.TemporaryDirectory() as tmpdir:
        spaced_dir = Path(tmpdir) / "ascend space"
        spaced_dir.mkdir()
        new_3rd_dir = Path(tmpdir) / "new_3rd"
        args = [
            "-j",
            "08",
            "--build-type=Debug",
            f"--ascend_install_path={spaced_dir}",
            f"--cann_3rd_lib_path={new_3rd_dir}",
        ]
        res = _run_build_checkopts(args)
        assert res.returncode == 0, res.stderr
        assert "THREAD_NUM=8" in res.stdout
        assert "BUILD_TYPE=Debug" in res.stdout
        assert f"ASCEND_HOME_PATH={spaced_dir.resolve()}" in res.stdout


def _run_build_checkopts(args):
    build_content = get_build_script_content()
    body = build_content.split("\nmain() {", 1)[0]
    bash_bin = shutil.which("bash") or "/bin/bash"
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        env = os.environ.copy()
        gnu_check = subprocess.run(
            ["getopt", "-T"],
            capture_output=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
        if gnu_check.returncode != 4:
            stub = tmp / "getopt"
            stub.write_text(
                GETOPT_STUB.replace("__PYTHON__", sys.executable),
                encoding="utf-8",
            )
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
            base_path = env.get("PATH", "")
            env["PATH"] = f"{tmp}:{base_path}"
        runner = tmp / "run_checkopts.sh"
        runner_script = "\n".join(
            [
                body,
                'checkopts "$@"',
                'printf "THREAD_NUM=%s\\nBUILD_TYPE=%s\\nASCEND_HOME_PATH=%s\\n" \\',
                '  "${THREAD_NUM}" "${BUILD_TYPE}" "${ASCEND_HOME_PATH}"',
                "",
            ]
        )
        runner.write_text(runner_script, encoding="utf-8")
        return subprocess.run(
            [bash_bin, str(runner), *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
