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
"""Cross-check a manifest's layer count against per-layer kernel repetition in the trace.

The manifest is static: it reports what the source says. The trace is empirical: it
records what actually ran. When they disagree the manifest is usually the wrong one,
because Python default args describe a model family while the trace describes the
deployed checkpoint.

This check needs no source reading and no AI judgement. If a kernel type appears once
per layer, its count IS the layer count; 61 layers cannot produce 28 attention kernels.
That single arithmetic fact is what makes a confidently-wrong manifest visible.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import breakdown_common as bc  # noqa: E402  (needs HERE on sys.path)

#: Kernels that occur a small fixed number of times per decoder layer. Each is a strong
#: layer-count witness because no runtime fuses or splits them away: attention cores and
#: MoE gates are emitted once per attention / once per MoE block, always.
#: Matched as name prefixes, not exact keys: vendors version and suffix these kernels
#: (`MlaPrologV3`, `MoeGatingTopKHash`, `MoeInitRoutingV3`), so an exact lookup silently
#: matches nothing and the check reports `passed` having tested no witness at all.
LAYER_WITNESS_KERNELS = (
    'FusedInferAttentionScore',
    'PromptFlashAttention',
    'IncreFlashAttention',
    'FlashAttentionScore',
    'MoeGatingTopK',
    'MoeInitRoutingV3',
    'KvRmsNormRopeCache',
    # One MLA prolog per attention block; the DS-family per-layer anchor the mapping
    # protocol already names as the attention entry point.
    'MlaProlog',
    'KvQuantSparseFlashAttention',
)

#: Witnesses that only occur in MoE layers. Dividing these by the *main* layer count reports
#: every partially-MoE model as inconsistent: a stack with 1 dense + 1 MoE layer emits one gate,
#: and 1 % 2 != 0. The divisor for these is the MoE layer count, which the manifest declares via
#: `layer_groups[].classification`. Attention witnesses keep spanning the whole stack.
MOE_ONLY_WITNESSES = ('MoeGatingTopK', 'MoeInitRoutingV3')

#: A witness count must divide evenly by the layer count to be consistent. Allow the
#: usual small per-layer multiplicities (dual sub-layer, separate q/k, MTP tail).
PLAUSIBLE_PER_LAYER = (1, 2, 3, 4, 6, 8)


def _moe_layer_count(manifest):
    """Number of MoE-classified main layers, or None when the manifest does not say.

    A prediction module counts only when it is explicitly classified `moe`. An unclassified
    module is unknown, not assumed MoE: guessing inflates the divisor and turns a consistent
    trace into a reported mismatch. The extra invocations a prediction module contributes are
    already absorbed by the per-layer tail tolerance below.
    """
    groups = manifest.get('layer_groups') or []
    if not groups:
        return None
    counted = list(groups) + list(manifest.get('prediction_modules') or [])
    total = sum(len(bc.expand_layer_group_indices(group)) for group in counted
                if str(group.get('classification') or '').lower() == 'moe')
    return total or None


def _implied_layers(witnesses):
    """Largest N for which every witness count is a plausible per-layer multiple of N.

    This is reported for the reader, never used to overrule the manifest: witnesses cover
    different subsets of the stack, so N is a hypothesis the checkpoint config must confirm.
    Returns None when no single N fits.
    """
    if not witnesses:
        return None
    counts = sorted(witnesses.values())
    for candidate in range(counts[0], 0, -1):
        if all(c % candidate == 0 and (c // candidate) in PLAUSIBLE_PER_LAYER
               for c in counts):
            return candidate
    return None


def _counts(raw_ops):
    counts = {}
    for op in raw_ops.get('operators', []):
        name = op.get('normalized_name') or op.get('name') or ''
        repeat = op.get('repeat') or op.get('count') or 1
        if not isinstance(repeat, int) or repeat < 1:
            repeat = 1
        counts[name] = counts.get(name, 0) + repeat
    return counts


#: Kernels that only an executed MoE path emits. Their presence is qualitative evidence:
#: it does not tell you how many experts or layers, only that expert routing ran at all.
MOE_WITNESS_PREFIXES = ('MoeGatingTopK', 'MoeInitRouting', 'MoeComputeExpertTokens',
                        'GroupedMatmul', 'MoeFinalizeRouting', 'MoeDistribute')


def _check_classification(manifest, counts, issues, detail):
    """MT2 — qualitative: does the declared classification admit what the trace ran?

    MT1 is arithmetic (a per-layer kernel count must divide by the layer count) and so it
    passes whenever the counts happen to divide, no matter what the layers are called. A
    manifest that says every layer is dense while the trace is full of expert-routing
    kernels satisfies MT1 and still describes a different model than the one that ran.
    """
    groups = manifest.get('layer_groups') or []
    if not groups:
        return
    classes = {str(g.get('classification') or '').lower() for g in groups}
    moe_hits = {name: n for name, n in counts.items()
                if any(name.startswith(p) for p in MOE_WITNESS_PREFIXES) and n}
    detail['trace_moe_witnesses'] = moe_hits

    if moe_hits and classes and classes <= {'dense'}:
        witness_text = ', '.join(f'{k}={v}' for k, v in sorted(moe_hits.items())[:5])
        confidence = bc.manifest_fact_confidence(manifest)
        # Unlike MT1, no scalar is in dispute here and the trace cannot be wrong about a
        # kernel it recorded: expert routing either ran or it did not. A low-confidence
        # manifest (unbound MoE key, unreachable checkpoint) has no authority to override
        # that, so this is an error rather than a note.
        issues.append({
            'id': 'MT2', 'severity': 'error',
            'node_path': 'model_manifest.layer_groups',
            'repair_policy': {
                'owner_artifact': 'model_manifest',
                'repair_class': 'evidence_reconciliation',
                'allowed_targets': {
                    'analysis_config': ['$.architecture.layer_groups'],
                    'manifest_hypothesis': ['$.layer_groups'],
                },
                'trace_selectors': [{
                    'field': 'normalized_name',
                    'match': 'prefix',
                    'values': list(MOE_WITNESS_PREFIXES),
                }],
            },
            'message': (f'the manifest declares every layer dense, but the trace contains MoE operators ({witness_text}). '
                        f'; the deployed model does not match the manifest architecture classification'
                        f' (manifest confidence {confidence}). '
                        f'Correct classification using checkpoint config.json or trace evidence')})
    elif not moe_hits and classes and 'moe' in classes:
        issues.append({
            'id': 'MT2', 'severity': 'warning',
            'node_path': 'model_manifest.layer_groups',
            'message': ('the manifest declares MoE layers, but the trace contains no MoE operators: '
                        'this may be a dense deployment with enable_moe_block=False, or the step did not exercise the expert path')})


def check_manifest_trace(manifest, raw_ops):
    """Return (issues, detail). Never raises on odd input; absent evidence -> no issue."""
    issues = []
    num_main = manifest.get('num_main_layers')
    counts = _counts(raw_ops)
    witnesses = {}
    for prefix in LAYER_WITNESS_KERNELS:
        total = sum(c for name, c in counts.items() if name.startswith(prefix))
        if total:
            witnesses[prefix] = total

    moe_layers = _moe_layer_count(manifest)
    _check_classification(manifest, counts, issues, detail_sink := {})
    detail = {'manifest_num_main_layers': num_main,
              'witness_counts': witnesses,
              'moe_layer_count': moe_layers,
              **detail_sink,
              # The layer count the trace alone would support, for the reader. Never authoritative:
              # see the MT1 message and the comment at the issue site.
              'trace_implied_layers': _implied_layers(witnesses),
              'implied_layer_counts': {}}

    if not witnesses:
        detail['note'] = 'no witness kernel in the trace can be used to infer layer count; skipped'
        return issues, detail
    if not isinstance(num_main, int) or num_main <= 0:
        detail['note'] = 'manifest num_main_layers is not a positive integer; skipped'
        return issues, detail

    # Divisibility: with N layers, a per-layer kernel must appear a whole multiple of N
    # times. MTP adds at most a couple of extra invocations, so allow a small remainder.
    inconsistent = {}
    for kernel, count in sorted(witnesses.items()):
        # A MoE-only witness spans the MoE subset, not the whole stack. Use that divisor when
        # the manifest declares it; fall back to num_main only when classification is absent,
        # where over-reporting is preferable to silently skipping the witness.
        is_moe_only = any(kernel.startswith(p) for p in MOE_ONLY_WITNESSES)
        divisor = moe_layers if (is_moe_only and moe_layers) else num_main
        implied = count / divisor
        detail['implied_layer_counts'][kernel] = count
        if count % divisor == 0 and (count // divisor) in PLAUSIBLE_PER_LAYER:
            continue
        # tolerate a small MTP/warmup tail on top of a clean multiple
        salvaged = False
        for per_layer in PLAUSIBLE_PER_LAYER:
            excess = count - per_layer * divisor
            if 0 < excess <= 2 * per_layer:
                salvaged = True
                break
        if not salvaged:
            inconsistent[kernel] = {'count': count, 'per_layer_if_manifest': round(implied, 3),
                                    'divisor': divisor,
                                    'scope': 'moe_layers' if divisor == moe_layers else 'main_layers'}

    if inconsistent:
        # Report the counts, not a derived layer number. Witnesses cover different subsets
        # of the stack -- an attention anchor spans dense+MoE+MTP, a MoE gate only spans
        # MoE+MTP -- so a single N dividing all of them (their gcd) is an artefact, not a
        # layer count. Only when every witness agrees exactly is one invocation count
        # observable, and even that is invocations, not layers: one learned module called
        # N times is indistinguishable here from N modules called once.
        witness_text = ', '.join(f'{k}={v["count"]}' for k, v in sorted(inconsistent.items()))
        message = (f'manifest declares {num_main} layers, but the per-layer kernel counts in the trace are not divisible by it'
                   f' ({witness_text})')
        distinct = set(witnesses.values())
        if len(distinct) == 1:
            observed = distinct.pop()
            message += (f'; each witness appears {observed} times, meaning this capture observed {observed} '
                        f'per-layer invocations (invocation count, not layer count)')
            detail['observed_invocations'] = observed
        else:
            message += ('; witness counts disagree, meaning they cover different layer subsets'
                        ' (for example an attention anchor spans dense+MoE+MTP while a MoE gate spans MoE+MTP only), '
                        'so no single layer count can be inferred')
            detail['witness_scopes_differ'] = True
        message += '. Verify checkpoint config.json against the actually loaded weights'
        # Never an error, at any manifest confidence — bc.TRACE_CAN_ONLY_FALSIFY_COVERAGE.
        # The layer count is a scalar the source owns, and this check is not the coverage
        # direction: a trace covering one step witnesses only the paths that step executed
        # and its kernel counts are post-sharding, so it cannot arbitrate the count either
        # way. A divisibility mismatch is a report to the reader, not a verdict on either
        # side — the checkpoint config.json is what resolves it. The one direction the trace
        # CAN settle is coverage, and that is C1's job, not MT1's.
        confidence = bc.manifest_fact_confidence(manifest)
        severity = 'warning'
        message += (f' (manifest confidence {confidence}; the trace is corroborating evidence only and does not arbitrate layer count, '
                    f'confirm it from checkpoint config.json. The only thing the trace can falsify is coverage; see C1)')
        detail['manifest_confidence'] = confidence
        issues.append({'id': 'MT1', 'severity': severity,
                       'node_path': 'model_manifest.num_main_layers',
                       'message': message})
        detail['inconsistent_witnesses'] = inconsistent

    return issues, detail


def main():
    parser = argparse.ArgumentParser(
        description='Cross-check model_manifest layer count against trace kernel counts')
    parser.add_argument('-m', '--manifest', required=True)
    parser.add_argument('-r', '--raw-ops', required=True)
    parser.add_argument('-o', '--output')
    args = parser.parse_args()

    with open(args.manifest, 'r', encoding='utf-8') as f:
        manifest = json.load(f)
    with open(args.raw_ops, 'r', encoding='utf-8') as f:
        raw_ops = json.load(f)

    issues, detail = check_manifest_trace(manifest, raw_ops)
    errors = [i for i in issues if i['severity'] == 'error']
    report = {'script': 'check_manifest_trace.py',
              'status': 'failed' if errors else
                        ('passed_with_warnings' if issues else 'passed'),
              'error_count': len(errors),
              'warning_count': len(issues) - len(errors),
              'issues': issues, 'detail': detail}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(text + '\n')
        print(f'manifest/trace cross-check written: {args.output}  status={report["status"]}')
    else:
        print(text)
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
