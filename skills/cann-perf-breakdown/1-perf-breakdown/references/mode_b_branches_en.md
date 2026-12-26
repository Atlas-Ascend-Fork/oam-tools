# Mode B: Structure Breakdown from Model Code Only

<!-- Synchronized with the latest Skill 1 implementation. -->

When the working directory contains model source code but no performance data, this skill enters Mode B and outputs `model_structure.json`.

## Conditions

- Model source exists (`*modeling*.py` or an equivalent entry point).
- `kernel_details.csv`, `raw_ops*.json`, and `ASCEND_PROFILER_OUTPUT/` are absent.

If both input classes exist, use Mode A. If only performance data exists, use Mode C (see `mode_c_delegate.md`).

## Output

`outputs/model_structure.json`, using the `analysis_config.json` schema (see section C of `structure_analysis_guide.md`) with these differences:

| Field | Mode A | Mode B |
|---|---|---|
| Top-level `mode` | absent | optional `"structure_only"` (declared as an optional schema field) |
| Leaf `op_indices` | required | must be `[]` |
| Node `kernels` | 11 operator classes require `shape_semantic` | omitted because no raw ops exist |
| Node `branches` | optional, schema-v2 edge form | optional: same schema-v2 edge form (`name`/`kind`/`inputs`/`output`) |
| `representative_step` | numeric step ID | `null` |

## The `branches` field

In schema v2, `children` expresses containment only; adjacency is not a dataflow edge. Residual merges, parallel paths, skips, gates and cross-invocation carries must be declared explicitly with `branches` (see section C.5 of `structure_analysis_guide.md` and the `branch` definition in `analysis_config_v2.schema.json`).

Mode B uses the same schema-v2 edge-form `branches` as Mode A; the old `condition`/`children` subtree form is not accepted by the schema:

```json
{
  "name": "attn_residual",
  "kind": "residual",
  "inputs": ["input_layernorm_next"],
  "output": "post_attention_layernorm",
  "semantic": "Residual from the previous invocation tail norm rejoins at post_attention_layernorm",
  "source_ref": "modeling.py:45"
}
```

| Field | Meaning |
|---|---|
| `name` | Edge identifier (required) |
| `kind` | `residual` (default) / `parallel` / `skip` / `gate` / `cross_invocation` |
| `inputs` | Fork point(s) (one or more, required): a bare child name of the declaring node, or a full node path (`structures/<group>/<path>` or the structure-local path); order is compared by L5 |
| `output` | Rejoin point (required), same forms as `inputs` |
| `semantic` | What the edge means in source |
| `source_ref` or `code_ref` | Source location (one is required; `file:line` or `file:start-end`) |
| `invocation_offset` | Only for `kind: cross_invocation`: how many invocations back the carried value comes from |

Siblings strictly between `inputs` and `output` are bypassed. When sibling nodes consume the same producer in parallel, also declare `parallel_siblings` on their parent alongside `kind: parallel` branches:

```json
{
  "parallel_siblings": [
    {"name": "experts", "members": ["shared_expert", "routed_experts"], "source_ref": "modeling.py:266"}
  ],
  "branches": [
    {"name": "shared_path", "kind": "parallel", "inputs": ["gate"], "output": "combine", "source_ref": "modeling.py:270"}
  ]
}
```

## Breakdown procedure

1. Read all model source files, including imported submodules.
2. Identify the top-level `ForCausalLM` class and its `forward` call chain.
3. Extract the tree using sections A.1 (node source), A.2 (naming), and A.3 (boundaries) of `structure_analysis_guide.md`.
4. For a conditional branch or non-chain dataflow, select it when configuration makes it statically decidable; otherwise keep the candidate nodes and declare connections with schema-v2 edge-form `branches` (see section C.5 of `structure_analysis_guide.md`). Do not use the schema-rejected `condition`/`children` subtree form.
5. Leave `op_indices` as empty arrays.
6. Omit `kernels` and `shape_semantic`, because no raw ops are available for verification.
7. Write `outputs/model_structure.json`.
8. Run the structure check; shape and op-coverage checks are skipped in Mode B:

```bash
python scripts/check_structure.py -c outputs/model_structure.json --mode B --json > outputs/issues.json
```

## Equivalence with a Mode A baseline

If the same model has a Mode A `analysis_config.json`, verify that the Mode B tree is a structural superset:

```bash
python scripts/regression_check.py --mode B \
  --baseline run_1/<model>/outputs/analysis_config.json \
  --new outputs/model_structure.json
```

On a v2 baseline, `--mode B` skips L6/L7/L8; L1 ignores the Mode B top-level `mode` field while still requiring the other top-level keys to match, and the L5 gate remains soft:
- Every Mode A `structures` template key, leaf node path, `branches` topology (`name`/`kind`/`inputs`/`output`; endpoints resolved as node paths, `inputs` order preserved) and `parallel_siblings` group must exist in Mode B.
- Because Mode B does not bind `op_indices`, L5 under `--mode B` does not compare Mode A intermediate-node paths that carry `op_indices`; intermediate nodes are still required as structural nodes.
- Extra `branches`/`parallel_siblings` or templates added by Mode B change the L5 Jaccard (threshold 0.95) and may be reported as an L5 soft failure; `--strict-soft` makes it blocking. Confirm such additions are source-backed, or add them to the baseline before comparing.
- Mode B must not omit Mode A leaf nodes, branches or parallel_siblings.

When run through the Step 9 entry point `run_validation.py --mode B --baseline <Mode A analysis_config.json>`, the `regression` check applies the same Mode B semantics (ignores the top-level `mode` field, skips L6/L7/L8), and the op-count sub-layer consistency check is skipped because it depends on `op_indices`; `mode: "structure_only"` is an optional schema field.

## Excluded outputs

Mode B does not enter review, report generation, or metric computation. Those stages require `op_indices` and raw performance data.
