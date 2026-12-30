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

"""Check L2/L5/L6 structure regressions on native schema-v2 configs."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    ROOT / "skills/cann-perf-breakdown/1-perf-breakdown/scripts/regression_check.py"
)
FIXTURE = (
    ROOT
    / "skills/cann-perf-breakdown/2-adapt-breakdown-to-ui-json/tests/fixtures/synthetic/analysis_config_v2.json"
)


def _run(tmp_path, baseline, new, *arguments):
    baseline_path, new_path = tmp_path / "baseline.json", tmp_path / "new.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    new_path.write_text(json.dumps(new), encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--baseline",
            str(baseline_path),
            "--new",
            str(new_path),
            "--json",
            *arguments,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.stderr == "", result.stderr
    return result, json.loads(result.stdout)


def _findings(data):
    return {item["id"]: item for item in data["findings"]}


@pytest.fixture
def config():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_v2_layer_group_index_change_fails_l2(tmp_path, config):
    updated = deepcopy(config)
    updated["architecture"]["layer_groups"][0]["model_layer_indices"] = [5]
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert data["hard_fails"] == 1
    assert findings["L2"]["pass"] is False
    assert findings["L2"]["detail"]["new"]["layer_groups"]["SynDecoderLayer_dense"] == [
        5
    ]
    assert all(item["pass"] for key, item in findings.items() if key != "L2")


def test_v2_prediction_module_index_change_fails_l2(tmp_path, config):
    updated = deepcopy(config)
    updated["architecture"]["prediction_modules"][0]["model_layer_indices"] = [3]
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert findings["L2"]["pass"] is False
    assert findings["L2"]["detail"]["new"]["prediction_modules"][
        "SynDecoderLayer_mtp"
    ] == [3]


def test_v2_layer_group_range_is_compared(tmp_path, config):
    baseline = deepcopy(config)
    group = baseline["architecture"]["layer_groups"][0]
    group.pop("model_layer_indices")
    group["model_layer_range"] = [0, 0]
    equivalent = deepcopy(baseline)
    equivalent_group = equivalent["architecture"]["layer_groups"][0]
    equivalent_group.pop("model_layer_range")
    equivalent_group["model_layer_indices"] = [0]
    result, data = _run(tmp_path, baseline, equivalent)
    assert result.returncode == 0
    assert _findings(data)["L2"]["pass"] is True

    changed = deepcopy(baseline)
    changed["architecture"]["layer_groups"][0]["model_layer_range"] = [0, 1]
    result, data = _run(tmp_path, baseline, changed)
    findings = _findings(data)
    assert result.returncode == 1
    assert findings["L2"]["pass"] is False
    assert findings["L2"]["detail"]["baseline"]["layer_groups"][
        "SynDecoderLayer_dense"
    ] == [0]
    assert findings["L2"]["detail"]["new"]["layer_groups"]["SynDecoderLayer_dense"] == [
        0,
        1,
    ]


def test_v2_type_migration_between_namespaces_fails_l2(tmp_path, config):
    updated = deepcopy(config)
    module = updated["architecture"]["prediction_modules"].pop(0)
    module.pop("learned_module_count")
    module["classification"] = "other"
    updated["architecture"]["layer_groups"].append(module)
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert data["hard_fails"] == 1
    assert findings["L2"]["pass"] is False
    assert findings["L2"]["detail"]["baseline"]["prediction_modules"][
        "SynDecoderLayer_mtp"
    ] == [2]
    assert (
        "SynDecoderLayer_mtp"
        not in findings["L2"]["detail"]["new"]["prediction_modules"]
    )
    assert findings["L2"]["detail"]["new"]["layer_groups"]["SynDecoderLayer_mtp"] == [2]


def test_v2_structure_leaf_rename_fails_l5(tmp_path, config):
    updated = deepcopy(config)
    updated["structures"]["SynDecoderLayer_dense"]["children"][0]["name"] = (
        "renamed_attn"
    )
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert data["hard_fails"] == 0
    assert findings["L5"]["pass"] is False
    # The old and renamed paths are each one-sided in L6 (missing side = empty set).
    assert findings["L6"]["pass"] is False
    assert all(
        item["pass"] for key, item in findings.items() if key not in ("L5", "L6")
    )

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 2


def test_v2_removed_structure_template_fails_l5(tmp_path, config):
    updated = deepcopy(config)
    updated["structures"].pop("SynDecoderLayer_mtp")
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False
    assert any(
        item["layer_type"] == "SynDecoderLayer_mtp" and item["jaccard"] == 0.0
        for item in findings["L5"]["detail"]
    )


def test_v2_leaf_op_indices_change_fails_l6(tmp_path, config):
    updated = deepcopy(config)
    leaf = updated["structures"]["SynDecoderLayer_dense"]["children"][1]
    leaf["op_indices"] = [999]
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L6"]["pass"] is False
    assert findings["L6"]["mismatch_count"] == 1
    assert findings["L7"]["pass"] is True

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 1


@pytest.mark.parametrize(
    "bad_structures",
    [
        [],
        {"SynDecoderLayer_dense": []},
        {"SynDecoderLayer_dense": {"name": "broken", "children": "bad"}},
    ],
)
def test_v2_malformed_structures_report_l5_without_crashing(
    tmp_path, config, bad_structures
):
    updated = deepcopy(config)
    updated["structures"] = bad_structures
    result, data = _run(tmp_path, config, updated)
    assert result.returncode == 0
    assert _findings(data)["L5"]["pass"] is False


def test_v2_intermediate_node_op_indices_added_fails_l5(tmp_path, config):
    updated = deepcopy(config)
    updated["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False
    # The intermediate path exists on only one side, so L6 scores it jaccard 0.
    assert findings["L6"]["pass"] is False

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 2


def test_v2_intermediate_node_op_indices_removed_fails_l5(tmp_path, config):
    baseline = deepcopy(config)
    baseline["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    result, data = _run(tmp_path, baseline, config)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False
    assert findings["L6"]["pass"] is False


def test_v2_intermediate_node_op_indices_change_fails_l6(tmp_path, config):
    baseline = deepcopy(config)
    baseline["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    updated = deepcopy(baseline)
    updated["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [98]
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is True
    assert findings["L6"]["pass"] is False


def test_v2_leaf_op_indices_deleted_fails_l6(tmp_path, config):
    updated = deepcopy(config)
    leaf = updated["structures"]["SynDecoderLayer_dense"]["children"][1]
    assert leaf["name"] == "post_attention_layernorm"
    expected_ops = sorted(leaf["op_indices"])
    leaf.pop("op_indices")
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is True
    assert findings["L6"]["pass"] is False
    assert findings["L6"]["mismatch_count"] == 1
    mismatch = findings["L6"]["mismatches"][0]
    assert mismatch["leaf"] == "SynDecoderLayer_dense/post_attention_layernorm"
    assert mismatch["jaccard"] == 0.0
    assert mismatch["baseline_only"] == expected_ops
    assert mismatch["new_only"] == []

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 1


def test_v2_leaf_op_indices_null_fails_l6(tmp_path, config):
    updated = deepcopy(config)
    leaf = updated["structures"]["SynDecoderLayer_dense"]["children"][1]
    leaf["op_indices"] = None
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L6"]["pass"] is False
    assert findings["L6"]["mismatch_count"] == 1
    assert findings["L6"]["mismatches"][0]["jaccard"] == 0.0


def test_v2_leaf_op_indices_added_fails_l6(tmp_path, config):
    baseline = deepcopy(config)
    leaf = baseline["structures"]["SynDecoderLayer_dense"]["children"][1]
    expected_ops = sorted(leaf["op_indices"])
    leaf.pop("op_indices")
    result, data = _run(tmp_path, baseline, config)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L6"]["pass"] is False
    assert findings["L6"]["mismatch_count"] == 1
    mismatch = findings["L6"]["mismatches"][0]
    assert mismatch["leaf"] == "SynDecoderLayer_dense/post_attention_layernorm"
    assert mismatch["new_only"] == expected_ops
    assert mismatch["baseline_only"] == []


def _with_parallel_siblings(config):
    updated = deepcopy(config)
    updated["structures"]["SynDecoderLayer_dense"]["children"][0][
        "parallel_siblings"
    ] = [
        {
            "name": "attn_paths",
            "members": ["mla_prolog", "sparse_attention"],
            "source_ref": "tests/fixtures/synthetic/modeling_synthetic.py:30",
        }
    ]
    return updated


def test_v2_parallel_siblings_removed_fails_l5(tmp_path, config):
    baseline = _with_parallel_siblings(config)
    result, data = _run(tmp_path, baseline, config)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False
    dense = next(
        item
        for item in findings["L5"]["detail"]
        if item["layer_type"] == "SynDecoderLayer_dense"
    )
    assert (
        "SynDecoderLayer_dense/self_attn/@parallel_siblings:attn_paths:"
        "mla_prolog,sparse_attention" in dense["baseline_only"]
    )

    strict, strict_data = _run(tmp_path, baseline, config, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 1


def test_v2_parallel_siblings_members_change_fails_l5(tmp_path, config):
    baseline = _with_parallel_siblings(config)
    updated = deepcopy(baseline)
    updated["structures"]["SynDecoderLayer_dense"]["children"][0]["parallel_siblings"][
        0
    ]["members"] = ["mla_prolog", "output_proj"]
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False


def test_v2_prediction_module_count_redistribution_fails_l2(tmp_path, config):
    baseline = deepcopy(config)
    baseline["architecture"]["prediction_modules"].append(
        {
            "type": "SynDecoderLayer_mtp_alt",
            "model_layer_indices": [3],
            "learned_module_count": 2,
            "source_ref": "tests/fixtures/synthetic/modeling_synthetic.py:60",
        }
    )
    updated = deepcopy(baseline)
    updated["architecture"]["prediction_modules"][0]["learned_module_count"] = 2
    updated["architecture"]["prediction_modules"][1]["learned_module_count"] = 1
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert findings["L2"]["pass"] is False
    assert findings["L2"]["detail"]["baseline"]["learned_module_count"] == 3
    assert findings["L2"]["detail"]["new"]["learned_module_count"] == 3
    assert findings["L2"]["detail"]["baseline"]["learned_module_counts"] == {
        "SynDecoderLayer_mtp": 1,
        "SynDecoderLayer_mtp_alt": 2,
    }
    assert findings["L2"]["detail"]["new"]["learned_module_counts"] == {
        "SynDecoderLayer_mtp": 2,
        "SynDecoderLayer_mtp_alt": 1,
    }


def test_v2_same_type_mixed_unknown_count_is_order_independent(tmp_path, config):
    baseline = deepcopy(config)
    unknown_module = deepcopy(baseline["architecture"]["prediction_modules"][0])
    unknown_module["learned_module_count"] = "unknown"
    unknown_module["model_layer_indices"] = [2]
    numeric_module = deepcopy(unknown_module)
    numeric_module["learned_module_count"] = 2
    numeric_module["model_layer_indices"] = [3]
    baseline["architecture"]["prediction_modules"] = [unknown_module, numeric_module]
    reordered = deepcopy(baseline)
    reordered["architecture"]["prediction_modules"] = [numeric_module, unknown_module]
    result, data = _run(tmp_path, baseline, reordered)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L2"]["pass"] is True
    for side in ("baseline", "new"):
        detail = findings["L2"]["detail"][side]
        assert detail["learned_module_count"] == "unknown"
        assert detail["learned_module_counts"] == {"SynDecoderLayer_mtp": "unknown"}


def test_v2_removed_branches_fail_l5(tmp_path, config):
    updated = deepcopy(config)
    updated["structures"]["SynDecoderLayer_dense"].pop("branches")
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 1


def test_v2_branch_topology_change_fails_l5(tmp_path, config):
    updated = deepcopy(config)
    branch = updated["structures"]["SynDecoderLayer_dense"]["branches"][0]
    branch["output"] = "dense_mlp"
    branch["kind"] = "jump"
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 1


def test_v2_branch_endpoint_qualified_same_name_fails_l5(tmp_path, config):
    updated = deepcopy(config)
    branch = updated["structures"]["SynDecoderLayer_moe"]["branches"][0]
    branch["inputs"] = ["SynDecoderLayer_dense/mlp"]
    branch["output"] = "SynDecoderLayer_dense/post_attention_layernorm"
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False
    moe = next(
        item
        for item in findings["L5"]["detail"]
        if item["layer_type"] == "SynDecoderLayer_moe"
    )
    assert moe["baseline_only"] == [
        "SynDecoderLayer_moe/@branch:attn_residual:residual:"
        "SynDecoderLayer_moe/mlp->SynDecoderLayer_moe/post_attention_layernorm"
    ]
    assert moe["new_only"] == [
        "SynDecoderLayer_moe/@branch:attn_residual:residual:"
        "SynDecoderLayer_dense/mlp->SynDecoderLayer_dense/post_attention_layernorm"
    ]


def test_v2_branch_endpoint_full_path_equivalent_passes(tmp_path, config):
    updated = deepcopy(config)
    branch = updated["structures"]["SynDecoderLayer_moe"]["branches"][0]
    branch["inputs"] = ["SynDecoderLayer_moe/mlp"]
    branch["output"] = "structures/SynDecoderLayer_moe/post_attention_layernorm"
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is True
    assert all(item["jaccard"] == 1.0 for item in findings["L5"]["detail"])
    assert findings["L6"]["pass"] is True


def test_v2_branch_input_order_change_fails_l5(tmp_path, config):
    baseline = deepcopy(config)
    branch = baseline["structures"]["SynDecoderLayer_dense"]["branches"][0]
    branch["inputs"] = ["input_layernorm_next", "post_attention_layernorm"]
    updated = deepcopy(baseline)
    updated["structures"]["SynDecoderLayer_dense"]["branches"][0]["inputs"] = [
        "post_attention_layernorm",
        "input_layernorm_next",
    ]
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False


def test_v2_default_residual_kind_is_equivalent(tmp_path, config):
    updated = deepcopy(config)
    for branch in updated["structures"]["SynDecoderLayer_dense"]["branches"]:
        branch.pop("kind")
    result, data = _run(tmp_path, config, updated)
    assert result.returncode == 0
    assert _findings(data)["L5"]["pass"] is True


def _legacy_config():
    return {
        "layer_types": {"A": {"layer_indices": [0]}},
        "layer_structure": {
            "A": {
                "name": "A",
                "children": [{"name": "leaf", "op_indices": [1, 2]}],
            }
        },
    }


def test_legacy_l2_and_l6_structure_checks_still_work(tmp_path):
    baseline = _legacy_config()
    updated = deepcopy(baseline)
    updated["layer_types"]["A"]["layer_indices"] = [1]
    updated["layer_structure"]["A"]["children"][0]["op_indices"] = [1]
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert findings["L2"]["pass"] is False
    assert findings["L5"]["pass"] is True
    assert findings["L6"]["pass"] is False


def test_legacy_l5_structure_check_still_works(tmp_path):
    baseline = _legacy_config()
    updated = deepcopy(baseline)
    updated["layer_structure"]["A"]["children"][0]["name"] = "renamed"
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L5"]["pass"] is False


def _mode_b_config(config):
    """Build a Mode B structure-only config from a Mode A v2 fixture."""
    mode_b = deepcopy(config)
    mode_b["mode"] = "structure_only"

    def convert(node):
        children = node.get("children")
        if isinstance(children, list) and children:
            node.pop("op_indices", None)
            for child in children:
                if isinstance(child, dict):
                    convert(child)
        else:
            node["op_indices"] = []

    for structure in mode_b.get("structures", {}).values():
        if isinstance(structure, dict):
            convert(structure)
    return mode_b


def test_v2_mode_b_ignores_mode_key_and_intermediate_op_indices(tmp_path, config):
    baseline = deepcopy(config)
    baseline["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    mode_b = _mode_b_config(baseline)
    result, data = _run(tmp_path, baseline, mode_b, "--mode", "B")
    findings = _findings(data)
    assert result.returncode == 0
    assert data["hard_fails"] == 0
    assert findings["L1"]["pass"] is True
    assert findings["L5"]["pass"] is True
    assert all(item["jaccard"] == 1.0 for item in findings["L5"]["detail"])
    assert set(findings) == {"L1", "L2", "L3", "L4", "L5"}

    extra_key = _mode_b_config(baseline)
    extra_key["unexpected"] = 1
    result, data = _run(tmp_path, baseline, extra_key, "--mode", "B")
    assert result.returncode == 1
    assert _findings(data)["L1"]["pass"] is False


def test_v2_mode_b_missing_branch_still_fails_l5(tmp_path, config):
    baseline = deepcopy(config)
    baseline["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    mode_b = _mode_b_config(baseline)
    mode_b["structures"]["SynDecoderLayer_dense"].pop("branches")
    result, data = _run(tmp_path, baseline, mode_b, "--mode", "B")
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L1"]["pass"] is True
    assert findings["L5"]["pass"] is False


def _run_validation(tmp_path, baseline, new):
    baseline_path, new_path = tmp_path / "baseline.json", tmp_path / "new.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    new_path.write_text(json.dumps(new), encoding="utf-8")
    source_root = tmp_path / "source"
    folder = source_root / "tests/fixtures/synthetic"
    folder.mkdir(parents=True)
    (folder / "configuration_synthetic.py").write_text(
        "num_main_layers = 2\n", encoding="utf-8"
    )
    (folder / "modeling_synthetic.py").write_text(
        "# Synthetic source reference for this host CLI fixture.\n" * 29
        + "class SynDecoderLayer: pass\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            sys.executable,
            str(
                ROOT
                / "skills/cann-perf-breakdown/1-perf-breakdown/scripts/run_validation.py"
            ),
            "--mode",
            "B",
            "-c",
            str(new_path),
            "--baseline",
            str(baseline_path),
            "--source-dir",
            str(source_root),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.stderr == "", result.stderr
    return result, json.loads(result.stdout)


def test_v2_run_validation_mode_b_applies_mode_b_regression(tmp_path, config):
    baseline = deepcopy(config)
    baseline["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    mode_b = _mode_b_config(baseline)
    result, data = _run_validation(tmp_path, baseline, mode_b)
    assert result.returncode == 0
    assert data["status"] == "passed"
    assert data["error_count"] == 0
    assert data["warning_count"] == 0
    assert "sublayers" not in [item["name"] for item in data["checks"]]
    regression = next(item for item in data["checks"] if item["name"] == "regression")
    assert regression["status"] == "passed"
    assert regression["detail"]["findings"] == 5
    assert data["issues"] == []


def test_v2_run_validation_mode_b_reports_mode_b_l5_failure(tmp_path, config):
    baseline = deepcopy(config)
    baseline["structures"]["SynDecoderLayer_dense"]["children"][0]["op_indices"] = [99]
    mode_b = _mode_b_config(baseline)
    mode_b["structures"]["SynDecoderLayer_dense"].pop("branches")
    result, data = _run_validation(tmp_path, baseline, mode_b)
    assert result.returncode == 1
    assert data["status"] == "failed"
    regression = next(item for item in data["checks"] if item["name"] == "regression")
    assert regression["status"] == "warning"
    assert [item["id"] for item in data["issues"]] == ["L5"]


def test_mixed_schema_versions_fail_l1_without_crashing(tmp_path, config):
    baseline = _legacy_config()
    updated = deepcopy(config)
    updated["layer_types"] = {"A": {"layer_indices": [0]}}
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert findings["L1"]["pass"] is False
    assert "schema version mismatch: baseline=v1, new=v2" in findings["L1"]["detail"]
    assert findings["L5"]["pass"] is False
    assert findings["L5"]["detail"]["skipped"] is True
    assert findings["L6"]["pass"] is False
    assert findings["L6"]["detail"]["skipped"] is True


def test_mixed_schema_versions_reverse_direction_without_crashing(tmp_path, config):
    baseline = deepcopy(config)
    baseline["layer_types"] = {"A": {"layer_indices": [0]}}
    updated = _legacy_config()
    result, data = _run(tmp_path, baseline, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert findings["L1"]["pass"] is False
    assert "schema version mismatch: baseline=v2, new=v1" in findings["L1"]["detail"]
    assert findings["L5"]["detail"]["skipped"] is True
    assert findings["L6"]["detail"]["skipped"] is True


@pytest.mark.parametrize(
    ("field", "value", "detail_key", "expected"),
    [
        (
            "classification",
            "moe",
            "layer_group_classifications",
            {"0": "moe", "1": "moe"},
        ),
        ("learned_module_count", 2, "learned_module_count", 2),
        ("num_main_layers", 3, "num_main_layers", 3),
    ],
)
def test_v2_architecture_fact_change_fails_l2(
    tmp_path, config, field, value, detail_key, expected
):
    updated = deepcopy(config)
    if field == "classification":
        updated["architecture"]["layer_groups"][0][field] = value
    elif field == "learned_module_count":
        updated["architecture"]["prediction_modules"][0][field] = value
    else:
        updated["architecture"][field] = value
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 1
    assert data["hard_fails"] == 1
    assert findings["L2"]["pass"] is False
    assert findings["L2"]["detail"]["new"][detail_key] == expected
    assert all(item["pass"] for key, item in findings.items() if key != "L2")


def test_v2_structure_missing_shape_semantic_fails_l8(tmp_path, config):
    updated = deepcopy(config)
    updated["structures"]["SynDecoderLayer_dense"]["children"][2]["kernels"] = [
        {"index": 8, "name": "MatMul", "semantic": "dense mlp projection"}
    ]
    result, data = _run(tmp_path, config, updated)
    findings = _findings(data)
    assert result.returncode == 0
    assert data["soft_fails"] == 1
    assert findings["L8"]["pass"] is False
    assert findings["L8"]["missing_count"] == 1
    assert findings["L8"]["missing_examples"] == [
        ["structures/SynDecoderLayer_dense/dense_mlp", 8, "MatMul"]
    ]

    strict, strict_data = _run(tmp_path, config, updated, "--strict-soft")
    assert strict.returncode == 1
    assert strict_data["hard_fails"] == 1


def test_v2_structure_present_shape_semantic_passes_l8(tmp_path, config):
    updated = deepcopy(config)
    updated["structures"]["SynDecoderLayer_dense"]["children"][2]["kernels"] = [
        {
            "index": 8,
            "name": "MatMul",
            "semantic": "dense mlp projection",
            "shape_semantic": "[1, 4096] x [4096, 4096]",
        }
    ]
    result, data = _run(tmp_path, config, updated, "--strict-soft")
    findings = _findings(data)
    assert result.returncode == 0
    assert findings["L8"]["pass"] is True
    assert findings["L8"]["missing_count"] == 0
