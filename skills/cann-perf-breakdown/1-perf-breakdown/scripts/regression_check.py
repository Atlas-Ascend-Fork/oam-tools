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
Step 3 / P8: 与 baseline 做结构等价性回归 (L1–L8)。

L1: top-level keys 集合相等（--mode B 忽略 Mode B 顶层 mode 字段）；baseline 与 new
    的 schema 版本不一致时直接失败
L2: layer_types 集合 + layer_indices 列表相等（v2 分别比较 architecture.layer_groups 与
    architecture.prediction_modules，以及 num_main_layers、layer_groups 的 classification
    与 prediction_modules 的 learned_module_count：按 type 分别比较各模块计数，并保留总和；
    同一 type 混合整数与 "unknown" 时按 "unknown" 计且与顺序无关；
    类型跨命名空间迁移会失败）
L3: stages keys 与 stage_indices 集合相等
L4: runtime_auxiliary 名字集合相等
L5: 每个 layer_type 的路径集合 Jaccard ≥ 0.95（v1 按带 op_indices 的节点路径；v2 按
    structures 模板 key 比较终端叶路径、中间节点 op_indices 路径、branches 拓扑
    （inputs/output 按结构内节点路径解析且 inputs 保序）与 parallel_siblings 分组；
    --mode B 不绑定 op_indices，不比较中间节点 op_indices 路径）
L6: 每个节点的 op_indices 集合 Jaccard ≥ 0.90（v2 比较 structures 代表模板中所有带
    op_indices 的节点，包括中间节点；路径集合取两侧并集，单侧缺失按空集计）
L7: op 总覆盖相等；v2 使用 collect_ownership()['per_owner']，包括每次实际调用的
    trace_instances、stages、runtime_auxiliary、excluded_profiler_ops、unmapped_ops，
    不计 structures 代表模板
L8: 11 类算子的 shape_semantic 字段存在性 100%
"""
import argparse
import json
import os
import sys

SHAPE_SEMANTIC_ALWAYS_REQUIRED = {
    'MatMul', 'MatMulV2', 'QuantBatchMatmulV3', 'GroupedMatmul', 'GemmEx', 'BatchMatMul',
    'FlashAttentionScore', 'FusedInferAttentionScore', 'KvQuantSparseFlashAttention',
    'HcomAllGather', 'HcomReduceScatter', 'HcomAllToAll', 'hcom_allReduce', 'HcomAllReduce',
    'RmsNorm', 'LayerNormV3', 'InplaceAddRmsNorm', 'AddRmsNormDynamicQuant',
    'MlaPrologV3', 'DequantSwigluQuant', 'LightningIndexerQuant', 'MoeGatingTopKHash',
    'RotaryMul',
    'GatherV2', 'GatherV3',
    'MoeDistributeDispatchV2', 'MoeDistributeCombineV2',
}


def is_shape_required(name: str) -> bool:
    return name in SHAPE_SEMANTIC_ALWAYS_REQUIRED or name.startswith('AddRmsNorm')


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / max(len(a | b), 1)


def collect_leaves(layer_struct):
    """返回 {leaf_path: set(op_indices)}"""
    if not isinstance(layer_struct, dict):
        return {}
    out = {}

    def walk(node, path):
        if not isinstance(node, dict):
            return
        op_indices = node.get('op_indices')
        if isinstance(op_indices, list):
            out[path] = {idx for idx in op_indices if type(idx) is int}
        children = node.get('children')
        if not isinstance(children, list):
            return
        for child in children:
            if not isinstance(child, dict):
                continue
            cname = child.get('name', '?')
            walk(child, f'{path}/{cname}')

    walk(layer_struct, layer_struct.get('name', 'root'))
    return out


def _load_breakdown_common():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import breakdown_common as bc
    return bc


def _v2_entry_indices(entries, bc):
    """Return {type: sorted indices} for one schema-v2 architecture namespace."""
    groups = {}
    for entry in entries or []:
        if not isinstance(entry, dict) or not isinstance(entry.get('type'), str):
            continue
        indices = bc.expand_layer_group_indices(entry)
        groups.setdefault(entry['type'], set()).update(
            idx for idx in indices if type(idx) is int)
    return {name: sorted(indices) for name, indices in groups.items()}


def _v2_architecture_indices(config, bc):
    """Return layer_groups and prediction_modules maps separately (no namespace merge)."""
    arch = config.get('architecture')
    if not isinstance(arch, dict):
        arch = {}
    return {
        'layer_groups': _v2_entry_indices(arch.get('layer_groups'), bc),
        'prediction_modules': _v2_entry_indices(arch.get('prediction_modules'), bc),
    }


def _v2_structures(config):
    structures = config.get('structures')
    return structures if isinstance(structures, dict) else {}


def _v2_leaf_paths(structure, include_intermediate=True):
    """Return leaf paths plus, in Mode A, intermediate paths carrying op_indices."""
    if not isinstance(structure, dict) or not structure:
        return set()
    paths = set()

    def walk(node, path):
        if not isinstance(node, dict):
            return
        if include_intermediate and isinstance(node.get('op_indices'), list):
            paths.add(path)
        children = node.get('children')
        if not isinstance(children, list) or not children:
            paths.add(path)
            return
        for child in children:
            if isinstance(child, dict):
                walk(child, f'{path}/{child.get("name", "?")}')

    walk(structure, structure.get('name', 'root'))
    return paths


def _v2_node_index(structure, group_key=None):
    """Index a v2 structure tree so branch endpoints resolve to full node paths."""
    root = str(structure.get('name', 'root'))
    paths = set()
    children_by_path = {}

    def walk(node, path):
        if not isinstance(node, dict):
            return
        paths.add(path)
        children = node.get('children')
        names = {}
        if isinstance(children, list):
            for child in children:
                if not isinstance(child, dict):
                    continue
                cname = str(child.get('name', '?'))
                cpath = f'{path}/{cname}'
                names.setdefault(cname, cpath)
                walk(child, cpath)
        children_by_path[path] = names

    walk(structure, root)
    return {
        'root': root,
        'group_key': group_key or root,
        'paths': paths,
        'children_by_path': children_by_path,
    }


def _resolve_branch_endpoint(index, declaring_path, endpoint):
    """Resolve a schema-v2 branch endpoint to a canonical node path.

    Endpoints may be a bare child name (of the declaring node), a full node path
    within the structure, or a ``structures/<group>/<relpath>`` reference.  Never
    collapse a qualified reference to its last segment: same-named nodes under
    different parents (or structures) must stay distinguishable.
    """
    ep = str(endpoint)
    paths = index['paths']
    root = index['root']
    if ep in paths or ep == root:
        return ep
    if ep.startswith('structures/'):
        group, _, rel = ep[len('structures/'):].partition('/')
        if group in (index['group_key'], root) and rel:
            candidate = f'{root}/{rel}'
            if candidate in paths:
                return candidate
        return ep
    child = index['children_by_path'].get(declaring_path, {}).get(ep)
    if child is not None:
        return child
    if '/' not in ep:
        # A bare name that is unique within this structure still addresses one node;
        # ambiguous bare names stay unresolved rather than collapsing onto each other.
        matches = [p for p in paths if p.rsplit('/', 1)[-1] == ep]
        if len(matches) == 1:
            return matches[0]
    return ep


def _v2_branch_paths(structure, group_key=None):
    """Return canonical branch topology signatures for a schema-v2 structure tree."""
    if not isinstance(structure, dict) or not structure:
        return set()
    index = _v2_node_index(structure, group_key)
    paths = set()

    def walk(node, path):
        if not isinstance(node, dict):
            return
        branches = node.get('branches')
        if isinstance(branches, list):
            for branch in branches:
                if not isinstance(branch, dict):
                    continue
                inputs = branch.get('inputs')
                if not isinstance(inputs, list):
                    inputs = []
                source = ','.join(
                    _resolve_branch_endpoint(index, path, item) for item in inputs)
                output = _resolve_branch_endpoint(
                    index, path, branch.get('output', '?'))
                kind = branch.get('kind') or 'residual'
                signature = (
                    f'{path}/@branch:{branch.get("name", "?")}:{kind}:'
                    f'{source}->{output}')
                offset = branch.get('invocation_offset')
                if offset is not None:
                    signature += f'@{offset}'
                paths.add(signature)
        children = node.get('children')
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    walk(child, f'{path}/{child.get("name", "?")}')

    walk(structure, index['root'])
    return paths


def _v2_parallel_sibling_paths(structure):
    """Return canonical parallel_siblings topology signatures (declared siblings only)."""
    if not isinstance(structure, dict) or not structure:
        return set()
    paths = set()

    def walk(node, path):
        if not isinstance(node, dict):
            return
        groups = node.get('parallel_siblings')
        if isinstance(groups, list):
            for group in groups:
                if not isinstance(group, dict):
                    continue
                members = group.get('members')
                if not isinstance(members, list):
                    members = []
                names = ','.join(sorted(str(member) for member in members))
                paths.add(
                    f'{path}/@parallel_siblings:{group.get("name", "?")}:{names}')
        children = node.get('children')
        if isinstance(children, list):
            for child in children:
                if isinstance(child, dict):
                    walk(child, f'{path}/{child.get("name", "?")}')

    walk(structure, structure.get('name', 'root'))
    return paths


def _v2_architecture_facts(config, bc):
    """Return schema-v2 architecture facts mirroring MA1-MA3."""
    arch = config.get('architecture')
    if not isinstance(arch, dict):
        arch = {}
    classifications = {}
    for group in arch.get('layer_groups') or []:
        if not isinstance(group, dict):
            continue
        for idx in bc.expand_layer_group_indices(group):
            if type(idx) is int:
                classifications[str(idx)] = group.get('classification')
    learned = 0
    learned_unknown = False
    learned_counts = {}
    for module in arch.get('prediction_modules') or []:
        if not isinstance(module, dict):
            continue
        count = module.get('learned_module_count')
        mtype = module.get('type')
        if isinstance(count, int) and not isinstance(count, bool):
            learned += count
            if isinstance(mtype, str) and learned_counts.get(mtype) != 'unknown':
                learned_counts[mtype] = learned_counts.get(mtype, 0) + count
        elif count == 'unknown':
            learned_unknown = True
            if isinstance(mtype, str):
                learned_counts[mtype] = 'unknown'
    return {
        'num_main_layers': arch.get('num_main_layers'),
        'layer_group_classifications': classifications,
        'learned_module_count': 'unknown' if learned_unknown else learned,
        'learned_module_counts': learned_counts,
    }


def _v2_l5_paths(structure, include_intermediate=True, group_key=None):
    return (_v2_leaf_paths(structure, include_intermediate)
            | _v2_branch_paths(structure, group_key)
            | _v2_parallel_sibling_paths(structure))


def collect_all_op_indices(config):
    bc = _load_breakdown_common()

    if bc.detect_schema_version(config) == 2:
        # Templates only describe representative calls; ownership includes every
        # observed invocation and the existing runtime/excluded/unmapped categories.
        return set(bc.collect_ownership(config)['per_owner'])
    out = set()

    def walk(node):
        if not isinstance(node, dict):
            return
        for idx in node.get('op_indices', []) or []:
            out.add(idx)
        for child in node.get('children', []) or []:
            walk(child)

    for s in (config.get('stages') or {}).values():
        walk(s)
    for ls in (config.get('layer_structure') or {}).values():
        walk(ls)
    for aux in (config.get('runtime_auxiliary') or []):
        walk(aux)
    return out


def _walk_kernels_with_shape(node, path, out):
    if not isinstance(node, dict):
        return
    kernels = node.get('kernels')
    if isinstance(kernels, list):
        for ks in kernels:
            if not isinstance(ks, dict):
                continue
            kn = ks.get('name', '') or ''
            kn = kn.split('/')[-1] if '/' in kn else kn
            idx = ks.get('index')
            if idx is not None:
                out[(path, idx)] = (kn, bool(ks.get('shape_semantic')))
    children = node.get('children')
    if isinstance(children, list):
        for child in children:
            if isinstance(child, dict):
                _walk_kernels_with_shape(
                    child, f'{path}/{child.get("name", "?")}', out)


def collect_kernels_with_shape(config):
    """返回 {(path, op_index): (kernel_name, has_shape_semantic)}"""
    out = {}
    bc = _load_breakdown_common()
    stages = config.get('stages')
    if isinstance(stages, dict):
        for sname, s in stages.items():
            _walk_kernels_with_shape(s, f'stages/{sname}', out)
    if bc.detect_schema_version(config) == 2:
        for ltype, ls in _v2_structures(config).items():
            _walk_kernels_with_shape(ls, f'structures/{ltype}', out)
    else:
        layer_structure = config.get('layer_structure')
        if isinstance(layer_structure, dict):
            for ltype, ls in layer_structure.items():
                _walk_kernels_with_shape(ls, f'layer_structure/{ltype}', out)
    runtime_aux = config.get('runtime_auxiliary')
    if isinstance(runtime_aux, list):
        for i, aux in enumerate(runtime_aux):
            _walk_kernels_with_shape(aux, f'runtime_auxiliary[{i}]', out)
    return out

def check_regression(baseline, new, l5_threshold=0.95, l6_threshold=0.90, mode='A'):
    findings = []
    bc = _load_breakdown_common()
    bl_version = bc.detect_schema_version(baseline)
    new_version = bc.detect_schema_version(new)
    is_v2 = bl_version == 2 and new_version == 2
    schema_mismatch = bl_version != new_version
    skip_note = (f'skipped: schema version mismatch '
                 f'(baseline=v{bl_version}, new=v{new_version})')

    # L1
    bl_keys = set(baseline.keys())
    new_keys = set(new.keys())
    if mode == 'B':
        bl_keys.discard('mode')
        new_keys.discard('mode')
    if bl_keys == new_keys and not schema_mismatch:
        l1_detail = f'top-level keys match: {sorted(bl_keys)}'
        if mode == 'B':
            l1_detail += ' (ignored Mode B top-level "mode")'
        findings.append({'id': 'L1', 'pass': True, 'detail': l1_detail})
    else:
        l1_detail = (f'baseline only: {sorted(bl_keys - new_keys)}, '
                     f'new only: {sorted(new_keys - bl_keys)}')
        if schema_mismatch:
            l1_detail += (f'; schema version mismatch: '
                          f'baseline=v{bl_version}, new=v{new_version}')
        findings.append({'id': 'L1', 'pass': False, 'detail': l1_detail})

    # L2
    if is_v2:
        bl_arch = {**_v2_architecture_indices(baseline, bc),
                   **_v2_architecture_facts(baseline, bc)}
        new_arch = {**_v2_architecture_indices(new, bc),
                    **_v2_architecture_facts(new, bc)}
        l2_pass = bl_arch == new_arch
        l2_detail = {'baseline': bl_arch, 'new': new_arch}
    else:
        bl_lt = baseline.get('layer_types') or {}
        new_lt = new.get('layer_types') or {}
        bl_set = set(bl_lt.keys())
        new_set = set(new_lt.keys())
        l2_pass = (bl_set == new_set) and all(
            sorted(bl_lt[k].get('layer_indices', [])) == sorted(new_lt[k].get('layer_indices', []))
            for k in bl_set
        )
        l2_detail = f'baseline layer_types={sorted(bl_set)}, new={sorted(new_set)}'
    findings.append({
        'id': 'L2',
        'pass': l2_pass,
        'detail': l2_detail,
    })

    # L3
    bl_stages = baseline.get('stages') or {}
    new_stages = new.get('stages') or {}
    bl_st = set(bl_stages)
    new_st = set(new_stages)
    stage_mismatches = []
    for name in sorted(bl_st & new_st):
        # Match the single-instance default used by compute_metrics/report.
        bl_indices = set(bl_stages[name].get('stage_indices') or [0])
        new_indices = set(new_stages[name].get('stage_indices') or [0])
        if bl_indices != new_indices:
            stage_mismatches.append({'stage': name,
                                     'baseline': sorted(bl_indices),
                                     'new': sorted(new_indices)})
    findings.append({
        'id': 'L3',
        'pass': bl_st == new_st and not stage_mismatches,
        'detail': {'baseline_stages': sorted(bl_st), 'new_stages': sorted(new_st),
                   'stage_indices_mismatches': stage_mismatches},
    })

    # L4
    def names(aux_list):
        return {a.get('name') for a in (aux_list or []) if isinstance(a, dict) and a.get('name')}

    bl_aux = names(baseline.get('runtime_auxiliary'))
    new_aux = names(new.get('runtime_auxiliary'))
    findings.append({
        'id': 'L4',
        'pass': bl_aux == new_aux,
        'detail': f'baseline aux={sorted(bl_aux)}, new={sorted(new_aux)}',
    })

    # L5: per-layer_type leaf path Jaccard
    l5_pass = True
    if schema_mismatch:
        findings.append({'id': 'L5', 'pass': False, 'threshold': l5_threshold,
                         'detail': {'skipped': True, 'reason': skip_note}})
    else:
        l5_results = []
        if is_v2:
            bl_structures = _v2_structures(baseline)
            new_structures = _v2_structures(new)
            include_intermediate = mode != 'B'
            l5_pairs = [
                (k,
                 _v2_l5_paths(bl_structures.get(k), include_intermediate, k),
                 _v2_l5_paths(new_structures.get(k), include_intermediate, k))
                for k in sorted(set(bl_structures) | set(new_structures))
            ]
        else:
            l5_pairs = [
                (k, set(collect_leaves(baseline['layer_structure'].get(k, {}))),
                 set(collect_leaves(new['layer_structure'].get(k, {}))))
                for k in sorted(bl_set & new_set)
            ]
        for k, bl_paths, new_paths in l5_pairs:
            j = jaccard(bl_paths, new_paths)
            l5_pass = l5_pass and j >= l5_threshold
            l5_results.append({
                'layer_type': k,
                'jaccard': round(j, 3),
                'baseline_only': sorted(list(bl_paths - new_paths))[:10],
                'new_only': sorted(list(new_paths - bl_paths))[:10],
            })
        findings.append({'id': 'L5', 'pass': l5_pass, 'threshold': l5_threshold,
                         'detail': l5_results})

    # L6: per-leaf op_indices Jaccard
    l6_results = []
    if schema_mismatch:
        findings.append({
            'id': 'L6', 'pass': False, 'threshold': l6_threshold,
            'detail': {'skipped': True, 'reason': skip_note},
            'mismatches': [], 'mismatch_count': 0,
        })
    else:
        if is_v2:
            bl_structures = _v2_structures(baseline)
            new_structures = _v2_structures(new)
            l6_pairs = [
                (k, bl_structures.get(k, {}), new_structures.get(k, {}))
                for k in sorted(set(bl_structures) & set(new_structures))
            ]
        else:
            l6_pairs = [
                (k, baseline['layer_structure'].get(k, {}), new['layer_structure'].get(k, {}))
                for k in sorted(bl_set & new_set)
            ]
        for k, bl_tree, new_tree in l6_pairs:
            bl_leaves = collect_leaves(bl_tree)
            new_leaves = collect_leaves(new_tree)
            if is_v2:
                # v2: compare the union of paths. A path present on only one side
                # (e.g. a leaf whose op_indices key was deleted or set to null) has
                # an empty op set on the missing side and must not be skipped as
                # if it were absent. v1 keeps the common-path semantics.
                candidate_paths = set(bl_leaves) | set(new_leaves)
            else:
                candidate_paths = set(bl_leaves) & set(new_leaves)
            for path in sorted(candidate_paths):
                bl_ops = bl_leaves.get(path, set())
                new_ops = new_leaves.get(path, set())
                j = jaccard(bl_ops, new_ops)
                if j < l6_threshold:
                    l6_results.append({
                        'layer_type': k,
                        'leaf': path,
                        'jaccard': round(j, 3),
                        'baseline_only': sorted(list(bl_ops - new_ops))[:5],
                        'new_only': sorted(list(new_ops - bl_ops))[:5],
                    })
        findings.append({
            'id': 'L6',
            'pass': not l6_results,
            'threshold': l6_threshold,
            'mismatches': l6_results[:30],
            'mismatch_count': len(l6_results),
        })

    # L7: total op coverage
    bl_ops = collect_all_op_indices(baseline)
    new_ops = collect_all_op_indices(new)
    findings.append({
        'id': 'L7',
        'pass': bl_ops == new_ops,
        'detail': {
            'baseline_count': len(bl_ops),
            'new_count': len(new_ops),
            'missing_in_new': sorted(list(bl_ops - new_ops))[:20],
            'extra_in_new': sorted(list(new_ops - bl_ops))[:20],
        },
    })

    # L8: shape_semantic 字段存在性
    new_kernels = collect_kernels_with_shape(new)
    missing = [(p, idx, kn) for (p, idx), (kn, ok) in new_kernels.items()
               if is_shape_required(kn) and not ok]
    findings.append({
        'id': 'L8',
        'pass': not missing,
        'missing_count': len(missing),
        'missing_examples': missing[:10],
    })

    return findings


def check_architecture_regression(config, manifest):
    """Semantic architecture comparison of a v2 config against an extracted manifest.

    Blocking (hard) findings when the config's declared architecture contradicts the
    statically-extracted ground truth.
    """
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import breakdown_common as _bc
    findings = []
    arch = config.get('architecture') or {}

    # A layer-count disagreement only blocks when the manifest is actually credible.
    # With an unreachable checkpoint config the manifest number is a Python default-arg
    # fallback describing the model family, so blocking here would reject a config that
    # correctly matched the trace. `severity` is carried on the finding so every consumer
    # honours the same decision instead of hardcoding MA1 as always-hard.
    layer_confidence = _bc.manifest_fact_confidence(manifest)
    findings.append({
        'id': 'MA1',
        'pass': arch.get('num_main_layers') == manifest.get('num_main_layers'),
        # `info` when the manifest number is a low-confidence fallback, matching A1: a formal
        # pass is exactly `passed`, and "the inputs cannot confirm this" must not be the thing
        # that blocks. The unconfirmed count is charged in the score instead (§5.7.1).
        'severity': 'info' if layer_confidence == 'low' else 'error',
        'detail': {'config': arch.get('num_main_layers'),
                   'manifest': manifest.get('num_main_layers'),
                   'manifest_confidence': layer_confidence},
    })

    m_class = {}
    for g in manifest.get('layer_groups', []):
        for idx in _bc.expand_layer_group_indices(g):
            m_class[idx] = g.get('classification')
    c_class = {}
    for g in arch.get('layer_groups', []):
        for idx in _bc.expand_layer_group_indices(g):
            c_class[idx] = g.get('classification')
    mismatched = sorted([i for i in set(m_class) & set(c_class)
                         if m_class[i] != c_class[i]])
    findings.append({'id': 'MA2', 'pass': not mismatched,
                     'detail': {'mismatched_layers': mismatched[:20]}})

    m_pred = sum(p.get('learned_module_count', 0) for p in manifest.get('prediction_modules', [])
                 if isinstance(p.get('learned_module_count'), int))
    c_pred = sum(p.get('learned_module_count', 0) for p in arch.get('prediction_modules', [])
                 if isinstance(p.get('learned_module_count'), int))
    # Same reasoning as MA1, plus: a prediction module with an unresolved source_ref was
    # inferred from a config key rather than found in the modeling source, so it cannot
    # outrank a config that reports none.
    unproven_mtp = any(p.get('source_ref', 'unknown') == 'unknown'
                       for p in manifest.get('prediction_modules') or [])
    mtp_blocking = layer_confidence != 'low' and not unproven_mtp
    findings.append({'id': 'MA3', 'pass': m_pred == c_pred,
                     'severity': 'error' if mtp_blocking else 'warning',
                     'detail': {'config_learned_mtp': c_pred, 'manifest_learned_mtp': m_pred,
                                'manifest_mtp_source_unresolved': unproven_mtp}})
    return findings


def main():
    parser = argparse.ArgumentParser(description='Regression check L1–L8 vs baseline (+ MA1–MA3 vs manifest)')
    parser.add_argument('--baseline', help='baseline analysis_config.json')
    parser.add_argument('--new', required=True, help='new analysis_config.json')
    parser.add_argument('--manifest', help='model_manifest.json for semantic architecture regression (MA1-MA3)')
    parser.add_argument('--strict-soft', action='store_true',
                        help='treat soft failures (L5/L6/L8) as blocking (for CI)')
    parser.add_argument('--mode', default='A', choices=['A', 'B'],
                        help='Mode B skips L6/L7/L8 (no op_indices/kernels)')
    parser.add_argument('--report', help='output path for the Markdown report')
    parser.add_argument('--json', action='store_true', help='emit JSON to stdout')
    parser.add_argument('--l5', type=float, default=0.95, help='L5 Jaccard threshold')
    parser.add_argument('--l6', type=float, default=0.90, help='L6 Jaccard threshold')
    args = parser.parse_args()
    for name, threshold in (('--l5', args.l5), ('--l6', args.l6)):
        if not 0.0 <= threshold <= 1.0:
            parser.error(f'{name} must be a finite Jaccard threshold in [0, 1], got {threshold!r}')

    if not args.baseline and not args.manifest:
        sys.stderr.write('error: one of --baseline or --manifest is required\n')
        sys.exit(2)
    for p in (args.baseline, args.new, args.manifest):
        if p and not os.path.exists(p):
            sys.stderr.write(f'error: file not found: {p}\n')
            sys.exit(1)

    with open(args.new, 'r', encoding='utf-8') as f:
        new = json.load(f)

    findings = []
    if args.baseline:
        with open(args.baseline, 'r', encoding='utf-8') as f:
            baseline = json.load(f)
        findings = check_regression(baseline, new, args.l5, args.l6, mode=args.mode)
        if args.mode == 'B':
            findings = [f for f in findings if f['id'] not in ('L6', 'L7', 'L8')]

    if args.manifest:
        with open(args.manifest, 'r', encoding='utf-8') as f:
            manifest = json.load(f)
        findings.extend(check_architecture_regression(new, manifest))

    hard_ids = {'L1', 'L2', 'L3', 'L4', 'L7', 'MA1', 'MA2', 'MA3'}
    soft_ids = {'L5', 'L6', 'L8'}
    if args.strict_soft:
        hard_ids |= soft_ids
        soft_ids = set()
    def _is_hard(f):
        """Honour a finding's own severity when it carries one (see MA1/MA3)."""
        sev = f.get('severity')
        if sev:
            return sev == 'error' or (args.strict_soft and f['id'] in soft_ids)
        return f['id'] in hard_ids

    hard_fails = [f for f in findings if not f['pass'] and _is_hard(f)]
    soft_fails = [f for f in findings if not f['pass'] and not _is_hard(f)
                  and f['id'] in soft_ids | hard_ids]

    if args.json:
        print(json.dumps({
            'script': 'regression_check.py',
            'baseline': args.baseline,
            'new': args.new,
            'mode': args.mode,
            'hard_fails': len(hard_fails),
            'soft_fails': len(soft_fails),
            'findings': findings,
        }, indent=2, ensure_ascii=False))
    else:
        for f in findings:
            mark = '✓' if f['pass'] else '✗'
            print(f'[{mark}] {f["id"]}')
            if not f['pass']:
                print(f'    detail: {json.dumps(f.get("detail", f), ensure_ascii=False)[:500]}')
        print(f'\nsummary: hard_fails={len(hard_fails)}, soft_fails={len(soft_fails)}')

    if args.report:
        lines = [f'# Regression Check: {os.path.basename(args.new)} vs baseline\n']
        lines.append(f'- Baseline: `{args.baseline}`')
        lines.append(f'- New:      `{args.new}`')
        lines.append(f'- Mode:     {args.mode}\n')
        lines.append('| item | pass | details |')
        lines.append('|---|---|---|')
        for f in findings:
            mark = '✓' if f['pass'] else '✗'
            detail = json.dumps(f.get('detail', f), ensure_ascii=False)[:200]
            lines.append(f'| {f["id"]} | {mark} | `{detail}` |')
        with open(args.report, 'w', encoding='utf-8') as fp:
            fp.write('\n'.join(lines) + '\n')
        print(f'\nReport saved to: {args.report}')

    sys.exit(1 if hard_fails else 0)


if __name__ == '__main__':
    main()
