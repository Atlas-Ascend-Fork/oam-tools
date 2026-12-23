#!/bin/bash
# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd.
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

curpath="$(dirname "$(readlink -f "$0")")"
SCENE_FILE="${curpath}""/../scene.info"
OPP_COMMON="${curpath}""/oam_common.sh"
common_func_path="${curpath}/common_func.inc"
. "${OPP_COMMON}"
. "${common_func_path}"

while true; do
    case "$1" in
    --install-path=*)
        install_path=$(echo "$1" | cut -d"=" -f2-)
        shift
        ;;
    --version-dir=*)
        version_dir=$(echo "$1" | cut -d"=" -f2)
        shift
        ;;
    --latest-dir=*)
        latest_dir=$(echo "$1" | cut -d"=" -f2)
        shift
        ;;
    -*)
        shift
        ;;
    *)
        break
        ;;
    esac
done

# All later deletions are built from these inputs, so fail fast when any
# of them is missing instead of operating on degenerate paths.
if [ -z "${install_path}" ]; then
    logandprint "[ERROR]: --install-path is required, refusing to continue."
    exit 1
fi
if [ -z "${version_dir}" ]; then
    logandprint "[ERROR]: --version-dir is required, refusing to continue."
    exit 1
fi
if [ -z "${latest_dir}" ]; then
    logandprint "[ERROR]: --latest-dir is required, refusing to continue."
    exit 1
fi

# Refuse values that would widen a deletion outside the install tree: the
# filesystem root, any "." or ".." path component, and (for --install-path)
# values that are not absolute. Normalization catches root spellings such
# as "//" or "/./" when realpath is available; the literal "."/".."
# component checks below keep the same guarantee when it is not, and also
# keep a relative "." (e.g. latest_dir=".") from degenerating the
# deletion target to the install root itself.
check_path_safety() {
    _var_name="$1"
    _var_value="$2"
    _require_absolute="$3"
    if [ -n "${_require_absolute}" ]; then
        case "${_var_value}" in
        /*) : ;;
        *)
            logandprint "[ERROR]: ${_var_name} must be an absolute path (${_var_value}), refusing to continue."
            exit 1
            ;;
        esac
    fi
    # Fold redundant separators and "." components; keep the raw value when
    # normalization is unavailable so the literal checks below still apply.
    # A result made of separators only (e.g. "/", "//") is the filesystem root.
    _var_norm=$(realpath -m -- "${_var_value}" 2>/dev/null || printf '%s' "${_var_value}")
    case "${_var_norm}" in
    *[!/]*) : ;;
    *)
        logandprint "[ERROR]: ${_var_name} must not be the filesystem root, refusing to continue."
        exit 1
        ;;
    esac
    case "/${_var_value}/" in
    *"/../"*|*"/./"*)
        logandprint "[ERROR]: ${_var_name} must not contain '.' or '..' components (${_var_value}), refusing to continue."
        exit 1
        ;;
    esac
}
check_path_safety "install_path" "${install_path}" yes
check_path_safety "version_dir" "${version_dir}"
check_path_safety "latest_dir" "${latest_dir}"

get_version_dir "opp_kernel_version_dir" "$install_path/$version_dir/opp_kernel/version.info"

if [ -z "$opp_kernel_version_dir" ]; then
    latestSoftlinksRemove "$install_path/$version_dir"
fi

# if opp exists, restore the softlink of the opp version
get_version_dir "kernel_latest_dir" "${install_path}/$latest_dir/opp_kernel/version.info"

if [ -n "$kernel_latest_dir" ]; then
    createOpapiLatestSoftlink "${install_path}/${kernel_latest_dir}" opp_kernel
fi

level2_dir="$install_path/$latest_dir/include/aclnnop/level2"
if [ -d "$level2_dir" ] && [ "$(ls -A "$level2_dir")" = "" ]; then
    rm -rf "$level2_dir"
fi

aclnnop_dir="$install_path/$latest_dir/include/aclnnop"
if [ -d "$aclnnop_dir" ] && [ "$(ls -A "$aclnnop_dir")" = "" ]; then
    rm -rf "$aclnnop_dir"
fi

rm -rf "${install_path}/$latest_dir/ops"
rm -rf "${install_path}/$latest_dir/opp"
