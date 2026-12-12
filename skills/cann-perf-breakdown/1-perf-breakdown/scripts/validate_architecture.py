#!/usr/bin/env python3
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
#
"""
validate_architecture.py — validate a schema-v2 analysis_config's architecture
block, optionally against an extracted model_manifest.json.

Checks (A1..A9):
  A1 main layer count == manifest.num_main_layers (if manifest given)
  A2 layer_groups complete + disjoint + within [0, num_main_layers-1]
  A3 dense/moe classification matches manifest predicates (if manifest given)
  A4 learned prediction-module (MTP) count == manifest.prediction count / config key
  A5 trace instances never introduce a model_layer_index outside declared architecture
     (i.e. MTP invocations are NOT counted as new learned layers)
  A6 every claimed model layer has a source-backed type (source_ref present, not unknown)
  A7 a partial trace (trace_scope.kind != full_model) cannot claim full coverage of
     all main layers unless scope==full_model
  A8 trace_scope.kind==full_model requires evidence for full ownership
  A9 unsupported/ambiguous topology (num_main_layers unknown, empty layer_groups) -> block

--json prints one JSON object. Exit nonzero on any error.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import breakdown_common as bc  # noqa: E402


class Issue(dict):
    def __init__(self, code, severity, path, message):
        super().__init__(id=code, severity=severity, node_path=path, message=message)


def validate(config: dict, manifest: dict, base_dirs):
    issues = []
    arch = config.get('architecture') or {}
    num_main = arch.get('num_main_layers')

    # A9 topology sanity
    if num_main == 'unknown' or num_main is None:
        issues.append(Issue('A9', 'error', 'architecture.num_main_layers',
                            'num_main_layers is unknown or missing, so topology cannot be verified (blocking)'))
    if not arch.get('layer_groups'):
        issues.append(Issue('A9', 'error', 'architecture.layer_groups',
                            'layer_groups is empty, so layer classification cannot be verified (blocking)'))

    main_indices, dup, groups_by_idx = bc.collect_main_layer_indices(arch)

    # A2 disjoint
    for idx in sorted(set(dup)):
        issues.append(Issue('A2', 'error', f'architecture.layer_groups[idx={idx}]',
                            f'model layer {idx} appears in more than one layer_group (not mutually exclusive)'))

    # A2 completeness + range bounds
    if isinstance(num_main, int) and num_main > 0:
        expected = set(range(num_main))
        got = set(main_indices)
        missing = sorted(expected - got)
        extra = sorted(got - expected)
        if missing:
            issues.append(Issue('A2', 'error', 'architecture.layer_groups',
                                f'layer_groups do not cover the main model layers: missing {missing[:20]}'
                                f'{"..." if len(missing) > 20 else ""}'))
        if extra:
            issues.append(Issue('A2', 'error', 'architecture.layer_groups',
                                f'layer_groups contain out-of-range layer indices {extra[:20]} (valid range 0-{num_main-1})'))

    # A6 source-backed types
    for i, g in enumerate(arch.get('layer_groups', [])):
        ref = g.get('source_ref')
        if not ref or ref == 'unknown':
            issues.append(Issue('A6', 'warning', f'architecture.layer_groups[{i}]',
                                f'layer_group {g.get("type")} is missing source_ref (no source evidence for the type)'))
        elif base_dirs:
            ok, reason = bc.validate_source_ref(ref, base_dirs)
            if not ok:
                issues.append(Issue('A6', 'error', f'architecture.layer_groups[{i}]', reason))

    # ---- manifest cross-checks ----
    if manifest:
        m_num = manifest.get('num_main_layers')
        # A manifest whose numbers came from Python default args is a guess about the
        # family, not a fact about the deployed checkpoint, so it must not block on its
        # own authority — it downgrades to a warning. That does not promote the trace to
        # authority either: a trace may cover one step and only witnesses paths that step
        # ran, so it is corroboration, never the source of truth. The value stays unproven
        # until the checkpoint config.json resolves it.
        m_conf = _manifest_confidence(manifest, 'num_main_layers',
                                      ('num_layers', 'num_hidden_layers', 'n_layer'))
        # `info`, not `warning`, when the manifest number is a low-confidence fallback. A
        # formal pass is now exactly `passed`, so a blocking warning here would make every
        # run with an unreachable checkpoint unscoreable — while the finding itself says only
        # that the inputs cannot confirm the number, which is not a defect in the
        # decomposition. The unconfirmed count is charged as a score deduction instead
        # (score_breakdown.py, §5.7.1 guardrail), so it still cannot reach full marks.
        severity = 'error' if m_conf != 'low' else 'info'
        hint = ('' if severity == 'error' else
                ' (the manifest is a low-confidence fallback and cannot overrule the config; '
                'the layer count is not confirmed by checkpoint config.json and the trace is corroborating evidence only; '
                'this finding is info only, and the unconfirmed count is handled as a score deduction)')
        # A1
        if isinstance(num_main, int) and isinstance(m_num, int) and num_main != m_num:
            issues.append(Issue('A1', severity, 'architecture.num_main_layers',
                                f'main layer count {num_main} != manifest {m_num}{hint}'))
        # A3 classification match
        m_class = {}
        for g in manifest.get('layer_groups', []):
            for idx in bc.expand_layer_group_indices(g):
                m_class[idx] = g.get('classification')
        for g in arch.get('layer_groups', []):
            for idx in bc.expand_layer_group_indices(g):
                mc = m_class.get(idx)
                gc = g.get('classification')
                if mc and gc and mc != gc:
                    issues.append(Issue('A3', 'error', f'architecture.layer_groups (layer {idx})',
                                        f'layer {idx} classification {gc} does not match the manifest {mc}'))
        # A4 prediction count
        m_pred = sum(_as_int(p.get('learned_module_count')) for p in manifest.get('prediction_modules', []))
        c_pred = sum(_as_int(p.get('learned_module_count')) for p in arch.get('prediction_modules', []))
        if m_pred != c_pred:
            # An MTP module inferred from a config key with source_ref=unknown may not
            # exist in the modeling source at all; that cannot outrank the trace.
            unresolved = any(p.get('source_ref') in (None, '', 'unknown')
                             for p in manifest.get('prediction_modules', []))
            pred_conf = _manifest_confidence(manifest, 'prediction_modules',
                                            ('num_nextn_predict_layers',))
            pred_sev = 'warning' if (unresolved or pred_conf == 'low') else 'error'
            pred_hint = ('' if pred_sev == 'error' else
                         ' (the manifest prediction module lacks a resolved source_ref or has low confidence; '
                         'confirm that the module really exists in the modeling source)')
            issues.append(Issue('A4', pred_sev, 'architecture.prediction_modules',
                                f'learned prediction module count {c_pred} != manifest {m_pred}'
                                f'{pred_hint}'))

    # A4b prediction module indices must be >= num_main (appended, not renumbered into main range)
    if isinstance(num_main, int):
        for i, p in enumerate(arch.get('prediction_modules', [])):
            for idx in p.get('model_layer_indices', []):
                if idx < num_main:
                    issues.append(Issue('A4', 'error', f'architecture.prediction_modules[{i}]',
                                        f'prediction module layer index {idx} falls inside the main model layer range [0,{num_main-1}]; '
                                        f'MTP layers must be appended after the main layers'))

    # A5 trace instances refer only to declared model layers (MTP invocations reuse layer id)
    owner_by_index = dict(groups_by_idx)
    owner_by_index.update(bc.collect_prediction_layer_indices(arch))
    declared = set(owner_by_index)
    declared_types = {
        group.get('type')
        for group in (list(arch.get('layer_groups') or [])
                      + list(arch.get('prediction_modules') or []))
        if group.get('type')
    }
    structures = config.get('structures') or {}
    for key, structure in structures.items():
        owner_type = structure.get('architecture_group_type')
        runtime_pattern = structure.get('runtime_pattern')
        if runtime_pattern and not owner_type:
            issues.append(Issue(
                'A10', 'error', f'structures.{key}.architecture_group_type',
                f'runtime pattern {runtime_pattern!r} declares no learned architecture owner'))
        elif owner_type and owner_type not in declared_types:
            issues.append(Issue(
                'A10', 'error', f'structures.{key}.architecture_group_type',
                f'the learned owner {owner_type!r} of runtime template {key!r} '
                f'is not declared in architecture (declared: {sorted(declared_types)})'))
    for inst in config.get('trace_instances', []):
        mli = inst.get('model_layer_index')
        if mli == 'unknown':
            continue
        if not isinstance(mli, int) or not declared:
            continue
        if mli not in declared:
            issues.append(Issue('A5', 'error', f'trace_instances/{inst.get("instance_id")}',
                                f'trace instance model_layer_index={mli} is not in the declared model layer set'
                                f' (a run-time invocation must not be treated as a new learned layer)'))
            continue
        # Membership in the UNION is not attribution. An MTP invocation parked on a layer id
        # that belongs to a MoE group passes the check above while being filed under the wrong
        # module: downstream joins architecture to trace on this index, so the prediction
        # module reports 0 invocations and its whole cost disappears from the report.
        template_type = inst.get('layer_group_type')
        declared_type = ((structures.get(template_type) or {})
                         .get('architecture_group_type') or template_type)
        owner = owner_by_index.get(mli)
        if declared_type and owner and declared_type != owner:
            issues.append(Issue('A5', 'error', f'trace_instances/{inst.get("instance_id")}',
                                f'trace instance declares layer_group_type={declared_type}, '
                                f'but model_layer_index={mli} belongs to {owner} in architecture; '
                                f'MTP/prediction modules must use their architecture layer index (appended after the main layers) '
                                f'and must not borrow a main-layer index'))

    # A7/A8 trace scope vs coverage
    scope = config.get('trace_scope') or {}
    kind = scope.get('kind', 'unknown')
    if kind == 'full_model':
        ev = scope.get('evidence') or []
        if not ev:
            issues.append(Issue('A8', 'error', 'trace_scope',
                                'trace_scope.kind=full_model but there is no evidence, so full-model ownership cannot be proven (blocking)'))
        # if partial layer coverage observed but claims full_model
        if isinstance(num_main, int):
            observed_layers = {inst.get('model_layer_index') for inst in config.get('trace_instances', [])
                               if isinstance(inst.get('model_layer_index'), int)
                               and inst.get('model_layer_index') < num_main}
            if observed_layers and len(observed_layers) < num_main:
                issues.append(Issue('A7', 'error', 'trace_scope',
                                    f'trace_scope.kind=full_model, but only {len(observed_layers)}/{num_main} '
                                    f'main model layer invocations, so it cannot be declared a full model'))

    return issues


def _as_int(v):
    return v if isinstance(v, int) else 0


def _manifest_confidence(manifest, field, fact_keys):
    """Lowest confidence among the manifest facts backing `field`.

    Thin wrapper over the shared rule so A1/A4, MT1 and MA1 cannot drift apart.
    """
    return bc.manifest_fact_confidence(manifest, fact_keys)


def run(config_path, manifest_path, base_dirs):
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)
    version = bc.detect_schema_version(config)
    manifest = None
    if manifest_path:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)

    if version != 2:
        issues = [Issue('A0', 'error', '<global>',
                        f'architecture validation requires schema v2; detected v{version}. '
                        f'Run migrate_config.py first (it will mark the result legacy_unverified).')]
        return issues, version
    return validate(config, manifest, base_dirs), version


def main():
    parser = argparse.ArgumentParser(description='Architecture validator (schema v2)')
    parser.add_argument('-c', '--config', required=True)
    parser.add_argument('-m', '--manifest', help='model_manifest.json (optional, used for cross-validation)')
    parser.add_argument('--source-dir', action='append', default=[],
                        help='source root directory used to check that source_ref exists (repeatable)')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    if not os.path.exists(args.config):
        sys.stderr.write(f'error: file not found: {args.config}\n')
        sys.exit(2)

    base_dirs = args.source_dir or [os.getcwd()]
    issues, version = run(args.config, args.manifest, base_dirs)
    errors = [i for i in issues if i['severity'] == 'error']
    warnings = [i for i in issues if i['severity'] == 'warning']

    if args.json:
        print(json.dumps({
            'script': 'validate_architecture.py',
            'config': args.config,
            'manifest': args.manifest,
            'schema_version': version,
            'error_count': len(errors),
            'warning_count': len(warnings),
            'issues': issues,
        }, indent=2, ensure_ascii=False))
    else:
        for it in issues:
            print(f'[{it["severity"].upper()}] {it["id"]} @ {it["node_path"]}: {it["message"]}')
        print(f'\nsummary: errors={len(errors)}, warnings={len(warnings)}')

    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
