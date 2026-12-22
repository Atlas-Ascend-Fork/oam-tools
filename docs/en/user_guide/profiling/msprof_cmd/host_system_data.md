# Collecting Host-Side System Data

<!-- md-trans-meta sourceCommit=df4c095b01557da045968d38d8daa462f0455a7e translatedAt=2026-12-08T02:53:55.768Z pushedAt=2026-12-21T08:21:31.849Z nl=2 -->

## Function Description

msprof supports collecting Host-side system data (CPU utilization, CPU frequency, memory utilization, disk I/O utilization, network I/O utilization, and so on) as well as Host-side scheduling and interrupt events (ftrace). After collection, it can automatically parse the performance data and write the files to disk. It also supports per-core collection of Host-side CPU PMU hardware events and kernel software event counts for analyzing IPC, cache hit rate, TLB pressure, page faults, and scheduling.

## Command Format

Host-side system data can be collected while collecting AI task runtime performance data:

```sh
msprof [options] <app>
```

Host-side system data can also be collected while collecting AI processor system data:

```sh
msprof --output=<path> --sys-devices=<ID> --sys-period=<period> [options]
```

## Parameters

**Table 1** Parameter description

|Parameter|**Optional/Required**| Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|--|-- |-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
|--host-sys|Either --host-sys or --host-sys-usage is required| Host-side system data collection switch. The value can be one or more of cpu, mem, disk, network, and osrt, separated by commas when multiple values are selected. When this parameter is configured, the `host-sys-pid` parameter must be configured or a user program must be passed in.<br>The values are described as follows:<br>- cpu: process-level CPU utilization and CPU frequency.<br>- mem: process-level memory utilization.<br>- disk: process-level disk I/O utilization.<br>- network: system-level network I/O utilization.<br>- osrt: process-level syscall and pthreadcall.<br>- numa: total read bandwidth, this-node read bandwidth, cross-node (remote) read bandwidth, and internal (self) read bandwidth; the ratio of cross-node read traffic to total read traffic; the ratio of this-node read traffic to total read traffic.<br>Configuration example: `--host-sys`=cpu,mem,disk,network.<br>**Note**:<br>- Collecting Host-side CPU frequency performance data depends on the kernel cpufreq driver. If the /sys/.../scaling_cur_freq file does not exist, install the related driver.<br>- Host-side disk performance data requires the third-party open-source tool iotop. Collecting osrt performance data requires the third-party open-source tools perf and ltrace. For the installation method, see [Installing the perf-iotop-ltrace Tool](../appendices/install_perf_iotop_ltrace.md). After installation, configure user permissions as described in [Configuring User Permissions](../appendices/config_user_permission.md). The permissions must be reconfigured each time the CANN software package is reinstalled.<br>- Using the open-source tool ltrace to collect osrt performance data causes high CPU usage, which is related to pthread locking and unlocking in the application project and affects the process running speed.<br>- The KylinV10SP1 OS on the x86_64 architecture supports the --host-sys=osrt parameter, while the KylinV10SP1 OS on the aarch64 architecture does not support the --host-sys=osrt parameter.<br>- The --host-sys=network parameter is not supported on the Euler2.9 system in a virtualized environment. |
|--host-sys-usage|Either --host-sys or --host-sys-usage is required| Collection switch for performance data of the Host-side system and all processes. The value can be one or more of cpu and mem, separated by commas when multiple values are selected. If the `host-sys-pid` parameter is configured together with this parameter, the CPU or memory utilization of the specified Host-side process is collected. The values are described as follows:<br>- cpu: CPU utilization of the system and all processes.<br>- mem: memory utilization of the system and all processes.<br>Configuration example: `--host-sys-usage=cpu,mem`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
|--host-sys-pid|Optional| Specifies the pid of the Host-side application to be collected. This parameter does not need to be configured when it depends on AI task runtime, and the configuration is invalid.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
|--host-sys-usage-freq|Optional| Collection frequency of CPU utilization and memory utilization. The value range is [1, 50], the default value is 50, and the unit is Hz.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
|--ftrace|Optional| Collection switch for Host-side ftrace events. The value is a string in the `subsystem/event` format, and multiple values are separated by commas, for example, `--ftrace=sched/sched_switch,irq/irq_handler_entry`. The collection result is used to associate and analyze Host-side scheduling and interrupt events with the performance data of AI tasks.<br>**Note**:<br>- Depends on the kernel tracefs and requires root permission or password-free sudo permission (`sudo -n`) to execute. If neither is available, or if tracefs is not mounted in the container, this parameter does not take effect, and the failure reason is provided in the collection log.<br>- Only one collector is allowed to work on the same node at the same time. When multiple tasks collect concurrently, only the first task can collect ftrace data. |
|--ftrace-period|Optional| Collection window of Host-side ftrace, in seconds. The value range is [0, 86400], and the default value is 0. When the value is 0, it follows the profiling lifecycle, that is, from the start to the end of collection. When the value is a positive integer, timing starts from the beginning of collection, and ftrace collection stops after the specified duration. A longer window produces more data. A 1-second window produces about 400 MB of raw data on a 256-core node. Set it as needed. |
|--ftrace-bufsize|Optional| Size of the ring buffer for each CPU of Host-side ftrace, in KB. The value range is [1024, 4194304], and the default value is 4096. A larger buffer is less likely to drop events but occupies more Host-side kernel memory. |
|--event-sample|Optional| Collection switch for CPU PMU counting. The value is `none` or `system-wide`, and the default value is `none`. When the value is `system-wide`, all online CPUs are counted core by core, and the total of all processes on each core is calculated. Configuring either `--cpu-core-events` or `--os-events` is regarded as enabling this parameter, and it does not need to be configured separately.<br>**Note**:<br>- This parameter only indicates whether to collect and does not change the collection scope. The collection scope is determined by the set of online CPUs and is independent of `--host-sys-pid`. Configuring `--host-sys-pid` does not narrow the scope to that process.<br>- Per-core counting requires `/proc/sys/kernel/perf_event_paranoid` to be 0 (or CAP_PERFMON permission). When the value is 1, opening each counter fails, and the collection log provides a prompt to lower the value or grant permission. For the value range of each level and three adjustment methods, see [Configuring User Permissions](../appendices/config_user_permission.md).<br>- The collection result is written to `data/pmu/host_pmu_cpu<N>.data` per core. The value is the cumulative value on that core, and it is used differentially by interval after analysis. |
|--cpu-core-events|Optional| List of hardware PMU counter event names. Multiple events are separated by commas, for example, `--cpu-core-events=cycles,instructions,l1d_cache`. When the value is `help`, the event names supported by the current node are printed and the process exits without starting collection.<br>**Note**:<br>- Only event names can be specified: neither numeric IDs by model number as in Nsight Systems (the same ID has different meanings on different architectures, and copying it directly collects incorrect data) nor raw encodings such as `raw:0x13` (the encoding depends on the specific CPU model, and the same command may count different events on different nodes) are supported. For available values, see `--cpu-core-events=help`.<br>- Event names can contain letters, digits, underscores, and hyphens (excluding colons). A single event name cannot exceed 64 characters.<br>- After deduplication with `--os-events`, the total cannot exceed 32. The two types of events are written to the same line of the same file and distinguished by source (see below).<br>- If an event name does not exist on the local machine or is not supported by the local PMU, the column is retained but the corresponding value is empty, and other events are collected normally. |
|--os-events|Optional| List of kernel software events. The value is one or more of the following nine values, separated by commas when multiple values are selected: `page-faults`, `minor-faults`, `major-faults`, `context-switches`, `cpu-migrations`, `alignment-faults`, `emulation-faults`, `task-clock`, `cpu-clock`. When the value is `help`, the supported values are printed and the process exits.<br>**Note**:<br>- Only the fixed values above can be used. Misspellings are rejected and the supported values are listed.<br>- The upper limit of 32 events is shared with `--cpu-core-events`. An event with the same name is not replaced by a hardware event. For example, `page-faults` is always parsed as a kernel counter rather than a PMU event with the same name.<br>- Software events do not depend on PMU hardware and can still be collected when no PMU is available on the node. |
|--event-sampling-interval|Optional| Counting sampling interval, in milliseconds. The value range is [1, 3600000], and the default value is 100.<br>**Note**: A smaller interval produces more data. Taking 256 cores, 4 events, and a 100 ms interval as an example, about 1.5 million sample rows are produced per minute (256 × 4 × 600). Check the available disk space before reducing the interval. |

## Resource and Permission Prerequisites

**Permission**: System-level counting requires `perf_event_paranoid <= 0` (or `CAP_PERFMON` for the binary). For the adjustment method, see the *Configuring User Permissions* section.

**File descriptor**: Each CPU requires "one fd per event + data file + timing bypass file" fds. For 256 cores and 5 events, about 1800 fds are required. It is recommended to increase the upper limit on the deployment side (choose one):

```bash
# Current session
ulimit -n 8192
# systemd service
LimitNOFILE=8192
# Container
docker run --ulimit nofile=8192 ...
```

If the limit cannot be increased, the tool **does not fail**: when fds are insufficient, it automatically rotates in batches, covering all CPUs in turn, except that the per-core sampling interval becomes "number of batches × interval". When the collection duration is insufficient to complete all rounds, cores that do not produce points in time appear in the database as "counter present, no sample" and do not disappear silently. The log prints a WARN message with the required number of fds, the current value, and three adjustment methods (`ulimit -n`, systemd `LimitNOFILE`, container `--ulimit nofile`). The same content is also written to the `#note` line of `host_pmu_status.txt`. When even one core cannot be accommodated, another WARN message indicates that PMU data is missing this time. The profiling process and the application under test are never affected. Log keywords: `RLIMIT_NOFILE`, `sampling in batches`.

## Typical Event Combinations

Selecting events based on "what to analyze" is more appropriate than enabling all events at once: the more events there are, the more likely the kernel is to rotate counters in batches, the sampled values become estimates, and the files become larger. The following table lists common combinations. Use `--cpu-core-events=help` to confirm whether the current node supports the event names.

**Table 2** Analysis objectives and event combinations

|Problem to Analyze|Suggested Events|Derived Metrics and Description|
|--|--|--|
|Overall computing efficiency|`--cpu-core-events=cycles,instructions`|IPC = instructions / cycles. Both are from generic aliases and can be divided directly.|
|Branch prediction efficiency|`--cpu-core-events=branch-instructions,branch-misses`|Failure rate = branch-misses / branch-instructions. The PMU events of this node can also be used instead (for example, `br_retired`; see `--cpu-core-events=help` for the full name).|
|L1 data cache pressure|`--cpu-core-events=l1d_cache,l1d_cache_refill`|Hit rate = 1 − refill / access.|
|Last-level cache (LLC) pressure|`--cpu-core-events=ll_cache,ll_cache_miss`|Hit rate = 1 − miss / access.|
|TLB and page table walk|`--cpu-core-events=l1d_tlb_refill,dtlb_walk`|A higher `dtlb_walk / l1d_tlb_refill` indicates a larger page table walk overhead.|
|Pipeline stall|`--cpu-core-events=stall_frontend,stall_backend`|A high stall ratio indicates that instruction fetch or backend execution is limited. It should be judged together with IPC.|
|Memory access and cross-die access|`--cpu-core-events=mem_access,remote_access`|When the cross-die access ratio is high, check data placement and NUMA binding first.|
|Page fault and memory pressure|`--os-events=page-faults,minor-faults,major-faults`|major-faults persistently greater than 0 usually indicates insufficient memory or paging.|
|Scheduling jitter|`--os-events=context-switches,cpu-migrations`|When collected together with `cycles`, the IPC drop during switch-intensive periods can be observed.|
|Effective computing time|`--os-events=task-clock`|The unit is **nanosecond**, not a count. Comparing it with the wall-clock duration shows the ratio of threads being swapped out.|

**Note:**

- Event names must come from the output of `--cpu-core-events=help` or `--os-events=help`. Numeric IDs by model number (such as `2`) and raw encodings such as `raw:0x13` are not supported.
- `--cpu-core-events` and `--os-events` can be configured at the same time. The two types of events are written to the same file and the same line, distinguished by source. After deduplication, the total of the two cannot exceed 32.
- Ratios can only be calculated within the same source: `cycles` (generic alias) cannot be mixed with a `sysfs` event of the same name, and `task-clock` (nanosecond) cannot be added to counting events.
- Options must be written before the application name, for example, `msprof --output=... --cpu-core-events=cycles,instructions /path/app`. Options written after the application name are not parsed.

## Usage Example

Log in to the running environment and execute the following commands in any path:

```sh
msprof --output=/home/projects/output --host-sys=cpu /home/projects/MyApp/out/main

Collect Host-side scheduling and interrupt events (ftrace) with a collection window of 5 seconds:

```sh
msprof --output=/home/projects/output --host-sys=cpu --ftrace=sched/sched_switch,sched/sched_wakeup,irq/irq_handler_entry --ftrace-period=5 /home/projects/MyApp/out/main
```

Collect Host-side CPU PMU counts (cycles, instructions, L1D access and refill per core, plus page faults and context switches) with a sampling interval of 100 ms:

```sh
msprof --output=/home/projects/output --cpu-core-events=cycles,instructions,l1d_cache,l1d_cache_refill --os-events=page-faults,context-switches --event-sampling-interval=100 /home/projects/MyApp/out/main
```

View the event names and software event values supported by the current node:

```sh
msprof --cpu-core-events=help
msprof --os-events=help
```

Or:

```sh
msprof --output=/home/projects/output --sys-devices=<ID> --sys-period=<period> --sys-hardware-mem=on --host-sys-pid=<pid> --host-sys=cpu
```

A PROF_XXX directory is generated in the directory specified by --output to store the automatically parsed performance data. For related result files, see Table 1. When CPU PMU counting is enabled, the raw data is located under PROF_XXX/data/pmu/ (one file per core). After parsing, three tables are generated in msprof_\<time>.db: PMU_EVENTS (event definitions), PMU_COUNTERS (combinations of events and cores), and PMU_COUNTER_SAMPLES (values at each sampling point).
