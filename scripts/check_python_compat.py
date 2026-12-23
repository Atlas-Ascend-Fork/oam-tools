#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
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
"""Python 3.7 基线版本看护（version guard）。

CANN 官方支持的 Python 范围为 3.7.x~3.14.x，本仓以 3.7 为最低语法/API 基线
（既有先例：src/asys/common/file_operate.py 为 copytree(dirs_exist_ok=)
手写了 3.7 兼容实现；src/msaicerr 的 shape_utils.py 用 try/except
ImportError 为 math.prod 提供回退）。本脚本在两个层面拦截引入 3.8+ 用法：
- 提交时：.pre-commit-config.yaml 的 local 钩子 python-version-guard；
- 测试时：test/host/test_check_python_compat.py（build.sh -u
  --component host）扫描看护范围内 git 跟踪的 .py 文件并断言零违规。

检测维度（纯标准库实现，零外部依赖；本脚本自身也是 3.7 兼容代码并被
自身扫描）：
1. 语法：ast.parse(feature_version=(3,7))（宿主为 3.7 时用原生语法），
   拦截 walrus/positional-only 参数(3.8)、match(3.10)、except*(3.11)、
   type 语句/PEP695 泛型(3.12)等一切 3.8+ 语法；其中 positional-only
   等在 3.8~3.11 宿主上不被 feature_version 门禁（CI 实测），由显式的
   节点检查兜底；
2. 导入/成员：下方 MODULES/MEMBERS 版本表（按需扩展）覆盖
   from-import 与 import 语句，并对 math.prod 这类"模块存在、成员后增"
   的属性调用做检测；from X import * 无法约束导出的成员，X 存在 3.8+
   新增成员时直接按违规处理；
3. 注解：list[int] 等 builtin 泛型下标(3.9)、X | Y 联合(3.10)——模块含
   from __future__ import annotations 时豁免（3.7 下注解不求值）；
4. 调用形态：f-string 调试 '='(3.8)、str.removeprefix/removesuffix(3.9)、
   zip(strict=)(3.10)、copytree(dirs_exist_ok=)(3.8)、int.bit_count(3.10)。
   全部基于 AST 节点/JoinedStr 源文本段匹配，注释与普通字符串中的同名
   文本不误报。

豁免：try/except ImportError（含 ModuleNotFoundError）保护的导入不算违规
（shape_utils.py 的 math.prod 回退即此写法）；仅限 try 主体内的导入，
except/else/finally 分支里的导入不豁免。

已知局限（不覆盖）：运行时赋值 x = list[int] 这类表达式、3.12 f-string
同引号嵌套在 3.12+ 宿主上的检测、自定义同名方法（如自实现 removeprefix）
会被按名字拦截、导入别名只按名字解析不追踪后续重新绑定。

用法：
  python3 scripts/check_python_compat.py [files...]   # 查指定文件（增量）
  python3 scripts/check_python_compat.py              # 扫描 git 跟踪的 .py 文件
无参数模式依赖 git（git ls-files）：取不到被跟踪文件列表、或看护范围内没有
被跟踪的 .py 文件时按违规处理。
退出码：0 = 无违规；1 = 存在违规（逐条打印 file:lineno: 描述）。
对外提示（违规描述、统计行）统一使用英文，中文说明仅保留在注释与 docstring。
"""

import ast
import io
import os
import re
import shutil
import subprocess
import sys
import tokenize

BASELINE = (3, 7)

# 3.8 起新增的 stdlib 模块（import 即失败）：模块名 -> 最低版本
MODULES = {
    "importlib.metadata": (3, 8),
    "graphlib": (3, 9),
    "zoneinfo": (3, 9),
    "tomllib": (3, 11),
}

# 模块存在但成员后增：("模块", "成员") -> 最低版本（按需扩展）
MEMBERS = {
    ("math", "prod"): (3, 8),
    ("math", "isqrt"): (3, 8),
    ("math", "dist"): (3, 8),
    ("math", "comb"): (3, 8),
    ("math", "perm"): (3, 8),
    ("math", "lcm"): (3, 9),
    ("functools", "cached_property"): (3, 8),
    ("functools", "singledispatchmethod"): (3, 8),
    ("functools", "cache"): (3, 9),
    ("typing", "Literal"): (3, 8),
    ("typing", "Protocol"): (3, 8),
    ("typing", "Final"): (3, 8),
    ("typing", "get_origin"): (3, 8),
    ("typing", "get_args"): (3, 8),
    ("typing", "ParamSpec"): (3, 10),
    ("typing", "Self"): (3, 11),
    ("typing", "TypeVarTuple"): (3, 11),
    ("typing", "assert_type"): (3, 11),
    ("typing", "reveal_type"): (3, 11),
    ("typing", "override"): (3, 12),
    ("asyncio", "to_thread"): (3, 9),
    ("asyncio", "TaskGroup"): (3, 11),
    ("asyncio", "timeout"): (3, 11),
    ("enum", "StrEnum"): (3, 11),
    ("datetime", "UTC"): (3, 11),
    ("argparse", "BooleanOptionalAction"): (3, 9),
    ("itertools", "pairwise"): (3, 10),
    ("itertools", "batched"): (3, 12),
    ("shlex", "join"): (3, 8),
    ("statistics", "fmean"): (3, 8),
}

# 属性调用按名字拦截：属性名 -> (最低版本, 描述)
ATTRIBUTES = {
    "removeprefix": ((3, 9), "str.removeprefix"),
    "removesuffix": ((3, 9), "str.removesuffix"),
    "bit_count": ((3, 10), "int.bit_count"),
}

# 关键字实参形态：函数名 -> {关键字: (最低版本, 描述)}
KEYWORD_CALLS = {
    "zip": {"strict": ((3, 10), "zip(strict=)")},
    "copytree": {"dirs_exist_ok": ((3, 8), "copytree(dirs_exist_ok=)")},
}

# f-string 调试 '=' 语法（3.8+）。'=' 前排除 =!<>:（==/!=/>=/<= 比较与
# '{a:=5}' 填充对齐格式），'=' 后只允许空白、可选的 !r/!s/!a 转换，再接 }
# 或 :（格式说明），避免普通格式误报。
# 连续左花括号中，每一对是字面量，剩余一个才是字段起点。
FSTRING_DEBUG = r"(?<!\{)(?:\{\{)*\{[^{}\n]*[^={}!<>:]=\s*(?:![rsa])?\s*[}:]"

# 注解中 3.9+ 的 builtin 泛型下标
BUILTIN_GENERICS = frozenset(("list", "dict", "tuple", "set", "frozenset", "type"))

# 全仓扫描根（相对仓库根）；argv 模式仅检查这些根之内的文件
SCAN_ROOTS = (
    "src/asys",
    "src/msaicerr",
    "src/operator_cmp",
    "scripts",
    "cmake",
    "test",
)
# 扫描根内需要排除的路径前缀（设备样本/桩包/基线数据，均非维护代码）
SCAN_EXCLUDES = (
    "test/ut/msaicerr/res",
    "test/st/msaicerr/res",
    "test/ut/asys/data",
    "test/st/asys/data",
    "test/st/install/data",
)


def _ver_str(version):
    return "%d.%d" % version


def _need(version, what):
    return "%s requires python%s+ (baseline %s)" % (
        what,
        _ver_str(version),
        _ver_str(BASELINE),
    )


def _is_import_error(handler):
    """handler 是否捕获 ImportError/ModuleNotFoundError（含元组形式）。"""
    exc = handler.type
    names = []
    if isinstance(exc, ast.Name):
        names = [exc.id]
    elif isinstance(exc, ast.Tuple):
        names = [elt.id for elt in exc.elts if isinstance(elt, ast.Name)]
    return any(name in ("ImportError", "ModuleNotFoundError") for name in names)


def _collect_guarded(tree):
    """收集 try/except ImportError 块内导入的名字（豁免集合）。

    from math import prod -> ("from", "math", "prod")
    import importlib.metadata -> ("import", "importlib.metadata")

    只看 try 主体：except/else/finally 分支里的导入抛出的 ImportError 不会被
    该 try 捕获，不豁免。
    """
    guarded = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        if not any(_is_import_error(h) for h in node.handlers):
            continue
        for stmt in node.body:
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.ImportFrom):
                    for alias in sub.names:
                        guarded.add(("from", sub.module, alias.name))
                elif isinstance(sub, ast.Import):
                    for alias in sub.names:
                        guarded.add(("import", alias.name))
    return guarded


def _has_future_annotations(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                return True
    return False


def _import_bindings(tree):
    """导入语句绑定的本地名 -> 原始名字的完整路径。

    import math as m -> m: math
    from shutil import copytree as ct -> ct: shutil.copytree
    """
    bindings = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bindings[alias.asname or alias.name.split(".")[0]] = alias.name
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    target = alias.asname or alias.name
                    bindings[target] = "%s.%s" % (node.module or "", alias.name)
    return bindings


def _check_imports(tree, guarded):
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                # 通配导入无法约束导出的成员（也不受 try/except 豁免）：模块在 3.7
                # 已存在、但有 3.8+ 新增成员时直接按违规处理，要求显式导入。模块
                # 本身是 3.8+ 的通配导入走下方通用检查，照常受 try/except 豁免
                if alias.name == "*" and module not in MODULES:
                    later = [
                        "%s python%s+" % (member, _ver_str(version))
                        for (mod, member), version in sorted(MEMBERS.items())
                        if mod == module
                    ]
                    if later:
                        violations.append(
                            (
                                node.lineno,
                                "from %s import * (may expose %s); import the names "
                                "explicitly" % (module, ", ".join(later)),
                            )
                        )
                elif ("from", module, alias.name) in guarded:
                    continue
                elif module in MODULES:
                    violations.append(
                        (node.lineno, _need(MODULES[module], "import %s" % module))
                    )
                elif (module, alias.name) in MEMBERS:
                    key = (module, alias.name)
                    violations.append(
                        (node.lineno, _need(MEMBERS[key], "from %s import %s" % key))
                    )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if ("import", alias.name) in guarded:
                    continue
                target = alias.name
                while target:
                    if target in MODULES:
                        violations.append(
                            (node.lineno, _need(MODULES[target], "import %s" % target))
                        )
                        break
                    target = target.rpartition(".")[0]
    return violations


def _check_member_attributes(tree, bindings):
    """math.prod 这类"模块在 3.7 存在、成员 3.8 新增"的属性用法。

    豁免不适用：try/except 只保护 import 语句本身，属性访问不受保护
    （math.prod 回退的标准写法是 from-import，见 shape_utils.py）。
    """
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        if not isinstance(node.value, ast.Name):
            continue
        module = bindings.get(node.value.id)
        if module is None:
            continue
        key = (module, node.attr)
        if key in MEMBERS:
            violations.append((node.lineno, _need(MEMBERS[key], "%s.%s" % key)))
    return violations


def _check_annotation(node, violations, has_future, lineno):
    """检查单个注解节点树：builtin 泛型下标(3.9)与 | 联合(3.10)。"""
    if has_future or node is None:
        return
    for sub in ast.walk(node):
        if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name):
            if sub.value.id in BUILTIN_GENERICS:
                violations.append(
                    (lineno, _need((3, 9), "annotation %s[...]" % sub.value.id))
                )
        elif isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr):
            violations.append((lineno, _need((3, 10), "annotation X | Y union type")))


def _check_annotations(tree, has_future):
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign):
            _check_annotation(node.annotation, violations, has_future, node.lineno)
        elif isinstance(node, ast.arg):
            _check_annotation(node.annotation, violations, has_future, node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _check_annotation(node.returns, violations, has_future, node.lineno)
    return violations


def _fstring_segment(source, node):
    """按 AST 位置截取 f-string 的源文本段，3.7 宿主（无此 API）返回 None。

    col_offset/end_col_offset 是 UTF-8 字节偏移而非字符下标（同行前面有中文
    等非 ASCII 字符时，按字符下标切片会截错窗口）；分行规则还须与分词器一致
    （str.splitlines() 会在换页符、U+2028 等字符处断行，导致与 lineno 错位）。
    ast.get_source_segment 已同时处理这两点。
    """
    get_segment = getattr(ast, "get_source_segment", None)
    if get_segment is None:
        return None
    return get_segment(source, node)


def _check_fstring_debug(tree, source):
    """f-string 调试 '=' 仅在 JoinedStr 源文本段内做正则，普通字符串不误报。"""
    pattern = re.compile(FSTRING_DEBUG)
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.JoinedStr):
            continue
        segment = _fstring_segment(source, node)
        if segment and pattern.search(segment):
            violations.append((node.lineno, _need((3, 8), "f-string debugging '='")))
    return violations


def _check_call_patterns(tree, bindings):
    """zip(strict=)/copytree(dirs_exist_ok=) 关键字与 removeprefix 等属性调用。

    调用名先按导入绑定表还原别名（from shutil import copytree as ct -> copytree）。
    """
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                name = bindings.get(func.id, func.id).rpartition(".")[2]
            else:
                name = func.attr if isinstance(func, ast.Attribute) else None
            if name in KEYWORD_CALLS:
                for kw in node.keywords:
                    spec = KEYWORD_CALLS[name].get(kw.arg)
                    if spec:
                        violations.append((node.lineno, _need(spec[0], spec[1])))
        if isinstance(node, ast.Attribute) and node.attr in ATTRIBUTES:
            spec = ATTRIBUTES[node.attr]
            violations.append((node.lineno, _need(spec[0], spec[1])))
    return violations


def _syntax_violation(lineno, what):
    return (
        lineno,
        "syntax beyond python%s baseline (3.8+ syntax): %s"
        % (_ver_str(BASELINE), what),
    )


def _check_syntax_nodes(tree):
    """显式检查 3.8+ 语法节点，兜底 feature_version 门禁的宿主差异。

    ast.parse(feature_version=(3,7)) 在较新宿主（3.12 实测）拦截全部
    3.8+ 语法，但 3.8~3.11 宿主对 positional-only 参数等不做门禁（CI
    实测 3.9 放行）。新语法节点类在旧宿主上不存在，须用 getattr 防御；
    在那些宿主上此类源码本就解析失败，不会走到这里。
    """
    named_expr = getattr(ast, "NamedExpr", None)
    match_cls = getattr(ast, "Match", None)
    try_star = getattr(ast, "TryStar", None)
    type_alias = getattr(ast, "TypeAlias", None)
    violations = []
    for node in ast.walk(tree):
        args = getattr(node, "args", None)
        if isinstance(args, ast.arguments) and getattr(args, "posonlyargs", None):
            violations.append(
                _syntax_violation(node.lineno, "positional-only parameter '/'")
            )
        if named_expr is not None and isinstance(node, named_expr):
            violations.append(
                _syntax_violation(node.lineno, "assignment expression ':='")
            )
        if match_cls is not None and isinstance(node, match_cls):
            violations.append(_syntax_violation(node.lineno, "match statement"))
        if try_star is not None and isinstance(node, try_star):
            violations.append(_syntax_violation(node.lineno, "except* statement"))
        if type_alias is not None and isinstance(node, type_alias):
            violations.append(_syntax_violation(node.lineno, "type statement"))
        if getattr(node, "type_params", None):
            violations.append(_syntax_violation(node.lineno, "PEP 695 type parameters"))
    return violations


def _paren_with_uses_39_syntax(tokens, start_idx, item_count):
    """检查从 '(' 开始的 with 头部是否为 3.9+ 括号上下文管理器语法。"""
    depth = 0
    for idx in range(start_idx, len(tokens)):
        tok = tokens[idx]
        if tok.type == tokenize.OP and tok.string == "(":
            depth += 1
        elif tok.type == tokenize.OP and tok.string == ")":
            depth -= 1
            if depth == 0:
                after_idx = _next_code_token_index(tokens, idx + 1)
                if after_idx is None:
                    return False
                after = tokens[after_idx]
                return (
                    item_count > 1
                    and after.type == tokenize.OP
                    and after.string == ":"
                )
        elif depth == 1 and tok.type == tokenize.NAME and tok.string == "as":
            return True
    return False


def _next_code_token_index(tokens, start_idx):
    skip = (tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT)
    for idx in range(start_idx, len(tokens)):
        if tokens[idx].type not in skip:
            return idx
    return None


def _check_parenthesized_with(tree, source):
    """显式检查 3.9/3.10+ 带括号的多上下文管理器 with (...) 语法。"""
    with_headers = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            with_headers[(node.lineno, node.col_offset)] = len(node.items)
    if not with_headers:
        return []
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    violations = []
    for idx, tok in enumerate(tokens):
        if tok.type != tokenize.NAME or tok.string not in ("with", "async"):
            continue
        item_count = with_headers.get(tok.start)
        if item_count is None:
            continue
        with_idx = (
            _next_code_token_index(tokens, idx + 1) if tok.string == "async" else idx
        )
        if with_idx is None:
            continue
        next_idx = _next_code_token_index(tokens, with_idx + 1)
        if next_idx is None:
            continue
        nxt = tokens[next_idx]
        if nxt.type == tokenize.OP and nxt.string == "(":
            if _paren_with_uses_39_syntax(tokens, next_idx, item_count):
                violations.append(
                    _syntax_violation(
                        tok.start[0],
                        "parenthesized context managers in 'with' statement",
                    )
                )
    return violations


def check_source(source):
    """检查一段 Python 源码，返回 [(lineno, message)]。"""
    parse_kwargs = {}
    if sys.version_info >= (3, 8):
        parse_kwargs["feature_version"] = BASELINE
    try:
        tree = ast.parse(source, **parse_kwargs)
    except SyntaxError as exc:
        return [_syntax_violation(exc.lineno or 1, exc.msg)]
    guarded = _collect_guarded(tree)
    bindings = _import_bindings(tree)
    violations = []
    violations.extend(_check_syntax_nodes(tree))
    violations.extend(_check_parenthesized_with(tree, source))
    violations.extend(_check_imports(tree, guarded))
    violations.extend(_check_member_attributes(tree, bindings))
    violations.extend(_check_annotations(tree, _has_future_annotations(tree)))
    violations.extend(_check_fstring_debug(tree, source))
    violations.extend(_check_call_patterns(tree, bindings))
    return violations


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _relpath(path):
    """相对仓库根的 posix 风格路径（不在仓库内时返回原路径）。"""
    root = _repo_root()
    abs_path = os.path.abspath(path)
    rel = os.path.relpath(abs_path, root).replace(os.sep, "/")
    return path if rel.startswith("..") else rel


def _in_scope(rel):
    """文件是否在看护范围内（SCAN_ROOTS 之内且不在排除前缀之下）。"""
    if rel.endswith(".py.in"):
        return False
    if not any(rel == root or rel.startswith(root + "/") for root in SCAN_ROOTS):
        return False
    return not any(rel.startswith(prefix + "/") for prefix in SCAN_EXCLUDES)


def check_file(path):
    """检查单个文件（须在看护范围内），返回 [(lineno, message)]。"""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        return [(1, "unreadable, treated as a violation: %r" % exc)]
    return check_source(source)


def _tracked_files():
    """被 git 跟踪文件的相对路径列表（posix 风格），取不到时返回 None。

    门禁结论只对应提交内容：未跟踪的本地文件、被 .gitignore 忽略的构建生成物
    （如 src/asys/common/chip_handler.py）都不在其中。
    """
    git_path = shutil.which("git")
    if not git_path:
        return None
    listed = subprocess.run(
        [git_path, "ls-files", "-z"],
        cwd=_repo_root(),
        stdout=subprocess.PIPE,
        check=False,
    )
    if listed.returncode != 0:
        return None
    return [name.decode("utf-8") for name in listed.stdout.split(b"\0") if name]


def scan_repo():
    """扫描 git 跟踪的 .py 文件（SCAN_ROOTS 减 SCAN_EXCLUDES），返回 [(relpath, lineno, msg)]。

    取不到跟踪文件列表、或看护范围内没有被跟踪的 .py 文件时按违规处理，
    不静默放行。
    """
    tracked = _tracked_files()
    if tracked is None:
        return [
            ("<repo>", 1, "unable to list git-tracked files, treated as a violation")
        ]
    root = _repo_root()
    targets = [rel for rel in tracked if rel.endswith(".py") and _in_scope(rel)]
    if not targets:
        return [
            ("<repo>", 1, "no tracked .py files in scan scope, treated as a violation")
        ]
    found = []
    for rel in targets:
        for lineno, message in check_file(os.path.join(root, rel)):
            found.append((rel, lineno, message))
    return sorted(found)


def main(argv):
    if argv:
        targets = []
        for path in argv:
            rel = _relpath(path)
            if _in_scope(rel) and os.path.isfile(path):
                targets.append((path, rel))
            elif os.path.isfile(path):
                print("skip (out of scan scope): %s" % rel)
        found = []
        for path, rel in targets:
            for lineno, message in check_file(path):
                found.append((rel, lineno, message))
        found.sort()
    else:
        found = scan_repo()

    for rel, lineno, message in found:
        print("%s:%d: %s" % (rel, lineno, message))
    if found:
        print(
            "python version guard: %d violation(s) found (baseline python%s, aligned "
            "with the CANN-supported range 3.7.x~3.14.x); rules and exemptions: "
            "scripts/check_python_compat.py" % (len(found), _ver_str(BASELINE)),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
