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

import errno
import subprocess

import pytest

from collect.stackcore import stackcore_collect as sc

DYN = (True, "  Type: DYN (Shared object file)")
EXEC = (True, "  Type: EXEC (Executable file)")
APP = "#9 0x400050 0x400000 app\n"
SINGLE = b"main\napp.c:1\n"
PAIR = b"0x0010\naddr2line_helper\na.c:1\ncaller\nb.c:2\n0x20\n??\n??:0\n"
SLOW = subprocess.TimeoutExpired("addr2line", 60)
MISSING = OSError(errno.ENOENT, "missing")
BUSY = OSError(errno.EAGAIN, "busy")


@pytest.fixture
def stack(tmp_path, mocker):
    for name in ("lib.so", "app"):
        (tmp_path / name).touch()
    parser = sc.ParseStackCore([str(tmp_path)])
    mocker.patch.object(parser, "check_tool_exists", return_value=True)
    probe = mocker.patch.object(sc, "run_cmd_output", return_value=DYN)
    query = mocker.patch.object(sc.subprocess, "check_output", return_value=SINGLE)

    def dump(offsets, extra="", name="a"):
        path = tmp_path / f"stackcore_{name}.txt"
        frames = (f"#{i} 0x10{x}0 0x1000 lib.so\n" for i, x in enumerate(offsets))
        path.write_text("[stack]\n" + "".join(frames) + extra, encoding="utf-8")
        return path

    return parser, dump, probe, query


def test_batch(stack):
    parser, dump, probe, query = stack
    parser.ADDR2LINE_BATCH_SIZE = 2
    probe.side_effect = [DYN, EXEC]
    query.side_effect = [PAIR, SINGLE, SINGLE]
    path = dump("1213", APP)
    assert parser.start_parse_file(str(path))
    batch, tail, app = [args[0] for args, _ in query.call_args_list]
    assert batch[-3:] == ["-a", "0x10", "0x20"]
    assert tail[-1] == "0x30" and app[-1] == "0x400050"
    text = path.read_text()
    assert text.count("0x1010 addr2line_helper in a.c:1 from lib.so") == 2
    assert "#01        caller in b.c:2" in text
    assert "#06 0x400050 main in app.c:1" in text


@pytest.mark.parametrize(
    "bad",
    [
        b"0x10\na\na.c:1\n",
        b"0x10\na\na.c:1\n0x20\nb\n",
        PAIR.replace(b"0x20", b"0x30"),
        subprocess.CalledProcessError(1, "addr2line"),
        OSError(errno.E2BIG, "too long"),
        SLOW,
    ],
)
def test_fallback(stack, bad):
    parser, dump, _, query = stack
    query.side_effect = [bad, SINGLE, b"other\nb.c:2\n"]
    path = dump("12")
    assert parser.start_parse_file(str(path))
    assert [args[0][-1] for args, _ in query.call_args_list[1:]] == ["0x10", "0x20"]
    assert "main in app.c:1 from lib.so\n#01 0x1020 other" in path.read_text()


@pytest.mark.parametrize(
    "replies", [[BUSY, BUSY, SLOW, SLOW], [SLOW, SINGLE, SLOW, SLOW], [MISSING] * 2]
)
def test_recovery(stack, replies):
    parser, dump, _, query = stack
    first, second = dump("1234"), dump("24", name="b")
    query.side_effect = replies + [b"0x20\nmain\na:1\n0x40\nmain\na:2\n"]
    assert parser.start_parse_file(str(first))
    assert query.call_count == len(replies)
    assert "#01 0x1020 0x1000 lib.so" in first.read_text()
    assert parser.start_parse_file(str(second))
    assert second.read_text().count("main in") == 2


@pytest.mark.parametrize(
    "offsets, size, replies",
    [
        ("1234", 4, [BUSY, SLOW, SINGLE, SLOW, SINGLE]),
        ("341256", 2, [BUSY, SINGLE, SLOW, PAIR, BUSY, SLOW, SINGLE]),
    ],
)
def test_timeout_budget_resets_on_success(stack, offsets, size, replies):
    parser, dump, _, query = stack
    parser.ADDR2LINE_BATCH_SIZE = size
    query.side_effect = replies
    path = dump(offsets)
    assert parser.start_parse_file(str(path))
    assert query.call_count == len(replies)
    assert f"0x10{offsets[-1]}0 main in app.c:1" in path.read_text()


def test_invalid_path_preserves_frame(stack):
    parser, dump, _, query = stack
    path = dump("", "#0 0x1010 0x1000 bad\x00.so\n" + APP)
    assert parser.start_parse_file(str(path))
    assert (
        "#00 0x1010 0x1000 bad\x00.so\n#01 0x400050 main in app.c:1" in path.read_text()
    )
    assert query.call_count == 1


@pytest.mark.parametrize("use_symbols", [False, True])
@pytest.mark.parametrize("code", [errno.EIO, errno.EMFILE, errno.EAGAIN, errno.EACCES])
def test_stat_retry(stack, tmp_path, mocker, use_symbols, code):
    parser, dump, _, _ = stack
    if not use_symbols:
        parser.symbol_path = ()
    first, second = dump("1"), dump("1", name="b")
    stat = mocker.patch.object(sc, "os", wraps=sc.os).stat
    stat.side_effect = [OSError(code, "unavailable"), (tmp_path / "lib.so").stat()]
    assert parser.start_parse_file(str(first))
    assert "#00 0x1010 0x1000 lib.so" in first.read_text()
    assert parser.start_parse_file(str(second))
    assert "#00 0x1010 main in app.c:1" in second.read_text()


def test_shared(stack, tmp_path):
    parser, dump, probe, query = stack
    paths = [dump("12", name=name) for name in "ab"]
    query.return_value = PAIR
    assert parser.run(str(tmp_path), count=2)
    assert probe.call_count == query.call_count == 1
    assert all("0x1020 ?? in ??:0" in path.read_text() for path in paths)


def test_worker_exception(stack, tmp_path, caplog):
    parser, dump, _, _ = stack
    dump("1")
    dump("2", name="b").write_bytes(b"\xff")
    assert parser.run(str(tmp_path), count=2)
    assert "stackcore_b.txt" in caplog.text and "decode" in caplog.text


@pytest.mark.parametrize("bad", [(False, ""), (True, "Type: ?"), BUSY])
def test_probe_retry(stack, bad):
    parser, dump, probe, query = stack
    probe.side_effect = [bad, DYN, EXEC]
    first, second = dump("1", APP), dump("1", name="b")
    assert parser.start_parse_file(str(first))
    assert "#00 0x1010 0x1000 lib.so" in first.read_text()
    assert "#01 0x400050 main" in first.read_text()
    assert parser.start_parse_file(str(second))
    assert query.call_args[0][0][-1] == "0x1010"
