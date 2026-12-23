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
"""scripts/check_python_compat.py 的检测能力与全仓版本看护回归。

CANN 支持 Python 3.7.x~3.14.x，本仓以 3.7 为语法/API 基线。本用例：
- 逐类断言 3.8+ 用法会被检测器命中（含 math.prod 原始回归案例）；
- 断言既有兼容写法（try/except ImportError 回退、from __future__ import
  annotations、普通字符串中的相似文本）不会被误报；
- 全仓扫描必须零违规——这是 CI 侧版本看护的门禁本体，等价于
  pre-commit 的 python-version-guard 钩子在提交时的拦截。
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_python_compat.py"
sys.path.insert(0, str(ROOT / "scripts"))

import check_python_compat as cpc  # noqa: E402


def msgs(source):
    """check_source 的便捷封装，返回拼接后的违规文本列表。"""
    return [
        "line %d: %s" % (lineno, message)
        for lineno, message in cpc.check_source(source)
    ]


def hit(source, keyword):
    """source 的违规中是否有包含 keyword 的条目。"""
    return any(keyword in message for message in msgs(source))


SYNTAX_CASES = [
    ("walrus 3.8", "if (n := 10) > 5:\n    print(n)\n"),
    ("positional-only 3.8", "def f(a, /, b):\n    return a + b\n"),
    ("match 3.10", "match x:\n    case 1:\n        pass\n"),
    ("except-star 3.11", "try:\n    pass\nexcept* ValueError:\n    pass\n"),
    ("type-alias 3.12", "type X = int\n"),
    ("pep695 generics 3.12", "def f[T](x: T) -> T:\n    return x\n"),
    (
        "parenthesized with multi 3.9+",
        "with (\n    a() as x,\n    b() as y,\n):\n    pass\n",
    ),
    ("parenthesized with single as 3.9+", "with (a() as x):\n    pass\n"),
    (
        "parenthesized async with 3.9+",
        "async def f():\n    async with (\n        a() as x,\n        b() as y,\n    ):\n        pass\n",
    ),
]


def test_python37_valid_with_forms_pass():
    source = (
        "def ok():\n"
        "    with (a() or b()) as x:\n"
        "        pass\n"
        "    with (a if c else b) as x, d as y:\n"
        "        pass\n"
        "    with (open(f)) as x, open(g) as y:\n"
        "        pass\n"
        "    with (open(f)), open(g):\n"
        "        pass\n"
        "    with a() as x, b() as y:\n"
        "        pass\n"
    )
    assert msgs(source) == []


@pytest.mark.parametrize(
    "name,source", SYNTAX_CASES, ids=[case[0] for case in SYNTAX_CASES]
)
def test_syntax_gate_rejects_post_37_syntax(name, source):
    assert any("syntax beyond" in message for message in msgs(source)), name


def test_posonly_detected_via_explicit_node_check():
    # CI 宿主（3.9 等）的 feature_version 不拦截 positional-only 语法，
    # 须由显式节点检查兜底；3.7 宿主上该语法直接解析失败，已被语法门禁覆盖
    try:
        tree = ast.parse("def f(a, /, b):\n    return a + b\n")
    except SyntaxError:
        pytest.skip("host python cannot parse positional-only syntax")
    assert cpc._check_syntax_nodes(tree)


def test_plain_python37_source_passes():
    source = (
        "from typing import List, Dict, Optional\n"
        "def calc(items: List[int]) -> Optional[int]:\n"
        "    total = 0\n"
        "    for item in items:\n"
        "        total += item\n"
        "    return total or None\n"
    )
    assert msgs(source) == []


IMPORT_CASES = [
    ("from math import prod", "from math import prod", "from math import prod"),
    ("import importlib.metadata", "import importlib.metadata", "importlib.metadata"),
    ("import tomllib", "import tomllib", "tomllib"),
    ("cached_property", "from functools import cached_property", "cached_property"),
    ("typing Literal", "from typing import Literal", "Literal"),
    ("typing Self", "from typing import Self", "Self"),
    ("star import", "from math import *", "import *"),
    ("star import of 3.8+ module", "from tomllib import *", "tomllib"),
]


@pytest.mark.parametrize(
    "name,source,keyword", IMPORT_CASES, ids=[case[0] for case in IMPORT_CASES]
)
def test_import_table_hits(name, source, keyword):
    assert hit(source, keyword), name


def test_star_import_of_module_without_listed_members_is_clean():
    # 模块在版本表中没有 3.8+ 新增成员时，通配导入不报
    assert msgs("from os import *\ngetcwd()\n") == []


def test_star_import_not_exempt_by_try():
    # 通配导入本身不会 ImportError，try/except 也约束不了它暴露的 3.8+ 成员
    assert hit(
        "try:\n    from math import *\nexcept ImportError:\n    pass\n", "import *"
    )


def test_star_import_of_missing_module_is_exempt_when_guarded():
    # 模块本身在 3.7 不存在，导入语句会 ImportError，try/except 的保护是有效的
    source = "try:\n    from tomllib import *\nexcept ImportError:\n    pass\n"
    assert msgs(source) == []


def test_multi_alias_from_import_reports_each():
    violations = msgs("from typing import Literal, Self")
    assert any("Literal" in message for message in violations)
    assert any("Self" in message for message in violations)


def test_member_attribute_usage_hits():
    assert hit("import math\nprint(math.prod([1, 2]))", "math.prod")


def test_guarded_import_fallback_is_exempt():
    # shape_utils.py 的实际回退写法，不得误报
    source = (
        "try:\n"
        "    from math import prod\n"
        "except ImportError:\n"
        "    def prod(iterable, start=1):\n"
        "        result = start\n"
        "        for item in iterable:\n"
        "            result *= item\n"
        "        return result\n"
        "\n"
        "print(prod([2, 3]))\n"
    )
    assert msgs(source) == []


def test_guarded_module_import_is_exempt():
    source = (
        "try:\n    import tomllib\nexcept ModuleNotFoundError:\n    tomllib = None\n"
    )
    assert msgs(source) == []


def test_guarded_tuple_except_is_exempt():
    source = (
        "try:\n"
        "    from typing import Literal\n"
        "except (ImportError, ValueError):\n"
        "    Literal = None\n"
    )
    assert msgs(source) == []


def test_guard_does_not_cover_attribute_usage():
    # try/except 只保护 import 语句本身，math.prod 属性访问仍会被拦截
    source = "try:\n    import math\nexcept ImportError:\n    math = None\nprint(math.prod([1]))\n"
    assert hit(source, "math.prod")


UNGUARDED_BRANCH_CASES = [
    ("except", "try:\n    pass\nexcept ImportError:\n    from math import prod\n"),
    (
        "else",
        "try:\n    pass\nexcept ImportError:\n    pass\nelse:\n    from math import prod\n",
    ),
    (
        "finally",
        "try:\n    pass\nexcept ImportError:\n    pass\nfinally:\n    from math import prod\n",
    ),
]


@pytest.mark.parametrize(
    "name,source",
    UNGUARDED_BRANCH_CASES,
    ids=[case[0] for case in UNGUARDED_BRANCH_CASES],
)
def test_import_outside_try_body_is_not_exempt(name, source):
    # except/else/finally 分支里的导入不受同一个 try 保护，不能豁免
    assert hit(source, "from math import prod"), name


def test_import_nested_in_try_body_is_exempt():
    # try 主体内任意嵌套深度的导入都受保护
    source = "try:\n    if x:\n        from math import prod\nexcept ImportError:\n    prod = None\n"
    assert msgs(source) == []


ANNOTATION_CASES = [
    ("builtin generic", "x: list[int] = []", "list"),
    ("dict generic", "def f(a: dict[str, int]):\n    return a", "dict"),
    ("union or", "def f() -> int | None:\n    return None", "X | Y"),
]


@pytest.mark.parametrize(
    "name,source,keyword", ANNOTATION_CASES, ids=[case[0] for case in ANNOTATION_CASES]
)
def test_annotation_checks_hit(name, source, keyword):
    assert hit(source, keyword), name


def test_future_annotations_exempt():
    source = (
        "from __future__ import annotations\n"
        "def f(a: list[int]) -> int | None:\n"
        "    return a or None\n"
    )
    assert msgs(source) == []


def test_string_annotation_is_clean():
    assert msgs("x: 'list[int]' = []") == []


def test_typing_generic_is_clean():
    assert msgs("from typing import List\nx: List[int] = []") == []


FSTRING_CASES = [
    ("debug equals", 'v = f"{a=}"', True),
    ("debug equals spaced", 'v = f"{a = }"', True),
    # 调试 '=' 后可跟 !r/!s/!a 转换，再接格式说明
    ("debug equals repr", 'v = f"{a=!r}"', True),
    ("debug equals str", 'v = f"{a=!s}"', True),
    ("debug equals ascii", 'v = f"{a=!a}"', True),
    ("debug equals conversion and format", 'v = f"{a = !r:>{width}}"', True),
    # 同行 f-string 前有非 ASCII 字符：col_offset 是 UTF-8 字节偏移，按字符下标
    # 切片会截错窗口而漏报
    ("debug equals after non-ascii", 'v = "采集失败" + f"{a=}"', True),
    # \x0c 不是分词器认可的换行，str.splitlines() 会在此断行导致行号错位而漏报
    ("debug equals after form feed", 'x = 1\n\x0cv = f"{a=}"', True),
    # 跨行 f-string：首行同时含非 ASCII 字符，覆盖字节偏移与跨行截取的组合
    ("debug equals in multiline fstring", 'v = "采集失败" + f"""{a=}\n"""', True),
    ("normal interpolation", 'v = f"x={x}"', False),
    ("escaped literal braces", 'v = f"{{a=}}"', False),
    ("escaped literal braces before interpolation", 'v = f"{{a=}} {a}"', False),
    ("debug expression within literal braces", 'v = f"{{{a=}}}"', True),
    ("fill align format", 'v = f"{a:=5}"', False),
    ("eq comparison", 'v = f"{a == 3}"', False),
    ("ne comparison", 'v = f"{a != 3}"', False),
    ("ge comparison", 'v = f"{a >= 3}"', False),
    ("le comparison", 'v = f"{a <= 3}"', False),
    ("sign aware fill", 'v = f"{a:0=5d}"', False),
    ("nested format width", 'v = f"{a:>{w}}"', False),
]


@pytest.mark.parametrize(
    "name,source,expect_hit", FSTRING_CASES, ids=[case[0] for case in FSTRING_CASES]
)
def test_fstring_debug_detection(name, source, expect_hit):
    assert hit(source, "f-string") == expect_hit, name


def test_plain_string_lookalike_is_clean():
    # pc_corrector.py 的日志模板样式，不是 f-string
    source = 'plain = "Group[0] cores=[{id=12,type=0}]"\n'
    assert msgs(source) == []


def test_docstring_with_compat_words_is_clean():
    # file_operate.py 的 docstring 提及 copytree(dirs_exist_ok=True)，不能误报
    source = (
        "def copy_with_merge(src, dst):\n"
        '    """Mimics copytree(dirs_exist_ok=True) and str.removeprefix for old python."""\n'
        "    return dst\n"
    )
    assert msgs(source) == []


CALL_CASES = [
    ("zip strict", "z = zip([1], [2], strict=True)", "zip(strict=)"),
    (
        "copytree dirs_exist_ok",
        "import shutil\nshutil.copytree('a', 'b', dirs_exist_ok=True)",
        "dirs_exist_ok",
    ),
    ("removeprefix", 's = "abc".removeprefix("a")', "removeprefix"),
    ("bit_count", "n = (1).bit_count()", "bit_count"),
    (
        "aliased copytree",
        "from shutil import copytree as ct\nct('a', 'b', dirs_exist_ok=True)",
        "dirs_exist_ok",
    ),
]


@pytest.mark.parametrize(
    "name,source,keyword", CALL_CASES, ids=[case[0] for case in CALL_CASES]
)
def test_call_patterns_hit(name, source, keyword):
    assert hit(source, keyword), name


def test_aliased_import_without_new_keyword_is_clean():
    assert msgs("from shutil import copytree as ct\nct('a', 'b')") == []


def test_in_scope_rules():
    assert cpc._in_scope("test/host/x.py")
    assert cpc._in_scope("src/asys/x.py")
    assert not cpc._in_scope("src/third_party/x.py")
    assert not cpc._in_scope("src/msprof/x.py")
    assert not cpc._in_scope("test/ut/msaicerr/res/x.py")
    assert not cpc._in_scope("test/st/install/data/x.py")
    assert not cpc._in_scope("src/asys/x.py.in")
    assert not cpc._in_scope("experiment/x.py")


def test_checker_itself_meets_baseline():
    assert cpc.check_file(str(SCRIPT)) == []


def test_repo_scan_has_no_violations():
    # 版本看护门禁本体：被跟踪文件中的任何 3.8+ 用法都会使该断言失败
    assert cpc.scan_repo() == []


def test_repo_scan_only_covers_tracked_files(tmp_path, monkeypatch):
    # 门禁结论只对应提交内容：未跟踪的本地文件、被 .gitignore 忽略的生成物
    # 不参与扫描（曾因工作树里的临时文件把 host UT 带红），被跟踪文件照常检查
    root = tmp_path / "repo"
    (root / "src" / "asys" / "common").mkdir(parents=True)
    (root / ".gitignore").write_text("src/asys/common/chip_handler.py\n")
    (root / "src" / "asys" / "tracked_bad.py").write_text("from math import prod\n")
    (root / "src" / "asys" / "scratch.py").write_text("x: list[int] = []\n")
    (root / "src" / "asys" / "common" / "chip_handler.py").write_text(
        "y: list[int] = []\n"
    )
    subprocess.check_call(["git", "init", "-q", str(root)])
    subprocess.check_call(
        ["git", "-C", str(root), "add", ".gitignore", "src/asys/tracked_bad.py"]
    )
    monkeypatch.setattr(cpc, "_repo_root", lambda: str(root))
    assert cpc.scan_repo() == [
        (
            "src/asys/tracked_bad.py",
            1,
            "from math import prod requires python3.8+ (baseline 3.7)",
        )
    ]


FAIL_CLOSED = [
    ("<repo>", 1, "unable to list git-tracked files, treated as a violation")
]


def test_repo_scan_fails_closed_without_git(monkeypatch):
    # 取不到 git 跟踪文件列表时不能静默放行，按违规处理
    monkeypatch.setattr(cpc.shutil, "which", lambda name: None)
    assert cpc.scan_repo() == FAIL_CLOSED


def test_repo_scan_fails_closed_outside_git_repo(tmp_path, monkeypatch):
    # 阻止 git 向上发现外层仓库：临时目录即使落在某个检出目录内，也不算 git 仓库
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(cpc, "_repo_root", lambda: str(tmp_path))
    assert cpc.scan_repo() == FAIL_CLOSED


def test_repo_scan_fails_closed_without_tracked_files(tmp_path, monkeypatch):
    # git 可用、但看护范围内没有被跟踪的 .py 文件时同样不能静默放行
    root = tmp_path / "repo"
    (root / "src" / "asys").mkdir(parents=True)
    (root / "src" / "asys" / "untracked_bad.py").write_text("from math import prod\n")
    subprocess.check_call(["git", "init", "-q", str(root)])
    monkeypatch.setattr(cpc, "_repo_root", lambda: str(root))
    assert cpc.scan_repo() == [
        ("<repo>", 1, "no tracked .py files in scan scope, treated as a violation")
    ]


def test_main_skips_out_of_scope_file(tmp_path, capsys):
    outsider = tmp_path / "not_in_repo.py"
    outsider.write_text("from math import prod\n")
    assert cpc.main([str(outsider)]) == 0
    assert "out of scan scope" in capsys.readouterr().out


def test_main_returns_1_for_violation(tmp_path, monkeypatch, capsys):
    # math.prod 原始回归案例走完整 CLI 路径
    bad = tmp_path / "bad.py"
    bad.write_text("from math import prod\n")
    monkeypatch.setattr(cpc, "_in_scope", lambda rel: True)
    assert cpc.main([str(bad)]) == 1
    output = capsys.readouterr().out
    assert "from math import prod" in output
    assert "python3.8+" in output


def test_cli_repo_scan_exits_zero():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_cli_single_file_exits_zero():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
