# Collecting AI Processor System Data

<!-- md-trans-meta sourceCommit=199ee4bb71fcfd91d54f979771e8bd9b3e5600b5 translatedAt=2026-12-08T02:52:17.081Z pushedAt=2026-12-21T08:21:31.846Z nl=2 -->

## Function Description

msprof supports collection of AI processor system data, and after collection, it can automatically perform performance data parsing and write files to disk.

<!-- npu="950,A3,910b,910,310p,310b" id1 -->
## Command Format

Log in to the operating environment and execute the following command.

```sh
msprof --output=<path> --sys-devices=<ID> --sys-period=<period> [options]
```

System data can also be collected simultaneously when collecting AI task runtime performance data. In this case, the user program or execution script needs to be passed, and `--output`, `--sys-devices`, and `--sys-period` are optional:

```sh
msprof [options] <app>
```

- For the app parameter description, see [app Parameters](general_collect_commands.md#app-parameters). For the options parameter description, see [Parameters](#parameters).
- In the Ascend EP scenario, when using the msprof command line to collect inference profiling data for the entire network, if the `--llc-profiling`, `--sys-cpu-profiling`, `--sys-profiling`, and `--sys-pid-profiling` collection items are configured to collect the corresponding data, after collection is complete, except for the `--sys-cpu-profiling` collection item, which generates only TS CPU data, the other collection items do not generate data. However, when no user program is passed, configuring the preceding collection items generates data.
- System-level collection (such as `--sys-lp`) does not support simultaneous enabling by multiple processes on the same Device. To start a new system-level collection task on the Device, wait until the existing collection task ends before executing it.
<!-- end id1 -->

<!-- npu="950,A3" id2 -->
- For the following models, the `--sys-profiling`, `--sys-pid-profiling`, and `--sys-cpu-profiling` parameters do not support simultaneous collection from two Devices that share the same OS. For example, if the Device is \[0,7\], but 0 and 1, 2 and 3, 4 and 5, and 6 and 7 share the same OS respectively, then `--sys-devices` cannot be configured with 0 and 1, 2 and 3, 4 and 5, or 6 and 7 simultaneously. It can be configured with 0, 2, 4, 6 or 1, 3, 5, 7.

  <!-- npu="A3" id56 -->
  - Atlas A3 products
  <!-- end id56 -->

  <!-- npu="950" id3 -->
  - Ascend 950PR&950DT products
  <!-- end id3 -->
<!-- end id2 -->
<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id00001 -->

## Parameters

### sys-period

--sys-period=<sys-period-value\>: When no user program is passed, this parameter is required. The system sampling duration. The value range is greater than 0, with an upper limit of 30\*24\*3600, in seconds. When a user program is passed, this parameter does not take effect.

### sys-devices

--sys-devices=<sys-devices-value\>: When no user program is passed, this parameter is required. Device ID. The value can be all or multiple device IDs (separated by commas). When a user program is passed, this parameter does not take effect.

### ai-core

--ai-core=<aicore-value\>: Optional. AI Core data collection switch.

### aic-mode

--aic-mode=<aic-mode-value\>: Optional. AI Core hardware collection type. The value can be task-based or sample-based. The prerequisite for configuring this parameter is that the `--ai-core` parameter is set to on. task-based collects performance data at the task granularity, and sample-based collects performance data at a fixed time period.

When collecting AI processor system data, sample-based is recommended. If not configured, the default is sample-based.

### aic-freq

--aic-freq=<aic-freq-value\>: Optional. Sampling frequency in the sample-based scenario. The default value is 100, the range is 1\~100, and the unit is Hz. The prerequisite for configuring this parameter is that the `--ai-core` parameter is set to on.

### aic-metrics

--aic-metrics=<aic-metrics-value\>: Optional. AI Core performance metric collection item. The prerequisite for configuring this parameter is that the `--ai-core` parameter is set to on. The values include:

- ArithmeticUtilization: proportion of compute instruction time consumption
- PipeUtilization: time consumption and proportion of compute and memory-transfer instructions. This value needs to be used when collecting `*_icache_miss_rate` statistics.
- Memory: memory read/write bandwidth rate
- MemoryL0: L0 read/write bandwidth rate
- MemoryUB: UB read/write bandwidth rate
- ResourceConflictRatio: resource conflict proportion
- L2Cache: L2 Cache hit rate

    <!-- npu="310p" id5 -->
  - Atlas inference products: Not supported
    <!-- end id5 -->
- PipelineExecuteUtilization: time consumption and proportion of compute and memory-transfer instructions. This value needs to be used when collecting `fixpipe_exe_ratio` statistics.

    <!-- npu="310p" id6 -->
  - Atlas inference products: Not supported
    <!-- end id6 -->
    <!-- npu="910" id7 -->
  - Atlas training products: Not supported
    <!-- end id7 -->
    <!-- npu="910b" id8 -->
  - Atlas A2 products: Not supported
    <!-- end id8 -->
    <!-- npu="A3" id9 -->
  - Atlas A3 products: Not supported
    <!-- end id9 -->
    <!-- npu="950" id10 -->
  - Ascend 950PR&950DT products: Not supported
    <!-- end id10 -->

- MemoryAccess:

    <!-- npu="310b" id11 -->
  - Atlas 200I/500 A2 inference products: Not supported
    <!-- end id11 -->
    <!-- npu="310p" id12 -->
  - Atlas inference products: Not supported
    <!-- end id12 -->
    <!-- npu="910" id13 -->
  - Atlas training products: Not supported
    <!-- end id13 -->
    <!-- npu="950" id14 -->
  - Ascend 950PR&950DT products: Not supported
    <!-- end id14 -->

- **Custom**: supports customizing the registers to be collected, for example: **--aic-metrics=Custom:0x49,0x8,0x15,0x1b,0x64,0x10**. The **Custom** field indicates a custom type, configured as specific register values, with a range of [0x1, 0x7FFFFFFF]. Not all possible values have corresponding PMU registers. If a configured value has no corresponding PMU register, the collection result may be 0. The number of configured registers must not exceed 8, and registers are separated by commas. Register values support hexadecimal or decimal.

  <!-- npu="950" id66 -->
  > [!NOTE] Note
  >For Ascend 950PR&950DT products, the number of configured registers must not exceed 10, and the value range is [0x0, 0x7FFFFFFF].
  <!-- end id66 -->

Default value:

<!-- npu="310b" id15 -->
- Atlas 200I/500 A2 inference products: PipelineExecuteUtilization
<!-- end id15 -->
<!-- npu="310p" id16 -->
- Atlas inference products: PipeUtilization
<!-- end id16 -->
<!-- npu="910" id17 -->
- Atlas training products: PipeUtilization
<!-- end id17 -->
<!-- npu="910b" id18 -->
- Atlas A2 products: PipeUtilization
<!-- end id18 -->
<!-- npu="A3" id19 -->
- Atlas A3 products: PipeUtilization
<!-- end id19 -->
<!-- npu="950" id20 -->
- Ascend 950PR&950DT products: PipeUtilization
<!-- end id20 -->

<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id00002 -->

<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id00003 -->

### sys-hardware-mem

--sys-hardware-mem=<sys-hardware-mem-value\>: Optional. Collection switch for on-chip memory read/write rate, QoS transmission bandwidth, LLC L3 cache bandwidth, accelerator bandwidth, SoC transmission bandwidth, and component memory usage. The value can be on or off, and the default is off. The collection content varies slightly by model. Refer to the actual results. Collecting component memory data requires collecting AI task performance data (that is, passed to the user program) to collect specific performance data.

It is known that collecting memory data in an environment with glibc earlier than 2.34 may trigger a known glibc [Bug 19329](https://sourceware.org/bugzilla/show_bug.cgi?id=19329). This issue can be resolved by upgrading the glibc version of the environment.

<!-- npu="950,A3,910b,910,310p,310b" id60 -->
### sys-hardware-mem-freq

--sys-hardware-mem-freq=<sys-hardware-mem-freq-value\>: Optional. Collection frequency of `--sys-hardware-mem`. The range is \[1,100\], the default value is 50, and the unit is Hz.

<!-- npu="950" id21 -->
For Ascend 950PR&950DT products, the maximum collection frequency supported by QoS and SoC can be configured to 10000, while the maximum collection frequency supported by other collection items remains 100. If the configured value exceeds the range, other collection items are collected at the maximum collection frequency of 100.
<!-- end id21 -->
Setting this parameter requires the `--sys-hardware-mem` parameter to be set to on.
<!-- npu="A3,910b,310b" id22 -->
For the following models, after the collection task ends, users are advised not to change the collection frequency. Otherwise, data may be lost.
<!-- end id22 -->
<!-- npu="310b" id23 -->
- Atlas 200I/500 A2 inference products
<!-- end id23 -->
<!-- npu="910b" id24 -->
- Atlas A2 products
<!-- end id24 -->
<!-- npu="A3" id25 -->
- Atlas A3 products
<!-- end id25 -->
<!-- end id60 -->
<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id3 -->
### llc-profiling

--llc-profiling=<llc-profiling-value\>: Optional. LLC Profiling collection event. Requires `--sys-hardware-mem` to be set to on. The values include:

- **read**: read event, L3 cache read rate. The default value is **read**.
- **write**: write event, L3 cache write rate.

### sys-cpu-profiling

--sys-cpu-profiling=<sys-cpu-profiling-value\>: Optional. Collection switch for CPUs (AI CPU, Ctrl CPU, etc.). The value can be on or off, and the default value is off.

### sys-cpu-freq

--sys-cpu-freq=<sys-cpu-freq-value\>: Optional. CPU collection frequency. The range is \[1,50\], the default value is 50, and the unit is Hz. Setting this parameter requires the `--sys-cpu-profiling` parameter to be set to on.

### sys-profiling

--sys-profiling=<sys-profiling-value\>: Optional. Collection switch for system CPU usage and system memory. The value can be on or off, and the default value is off.

After this command is used, the Profiling tool calls the Perf tool on the Device side. Perf only performs related performance data collection and cannot obtain other runtime information, so the actual risk is low.

### sys-sampling-freq

--sys-sampling-freq=<sys-sampling-freq-value\>: Optional. Collection frequency of system CPU usage and system memory. The range is \[1,10\], the default value is 10, and the unit is Hz. Setting this parameter requires the `--sys-profiling` parameter to be set to on.

### sys-pid-profiling

--sys-pid-profiling=<sys-pid-profiling-value\>: Optional. Collection switch for CPU usage of all processes and memory of all processes. The value can be on or off, and the default value is off.

### sys-pid-sampling-freq

--sys-pid-sampling-freq=<sys-pid-sampling-freq-value\>: Optional. Collection frequency of CPU usage of all processes and memory of all processes. The range is \[1,10\], the default value is 10, and the unit is Hz. Setting this parameter requires the `--sys-pid-profiling` parameter to be set to on.

<!-- npu="950,A3,910b,910,310p,310b" id26 -->
### sys-io-profiling
<!-- end id26 -->

<!-- npu="950,A3,910b,910,310p,310b" id27 -->
--sys-io-profiling=<sys-io-profiling-value\>: Optional. Collection switch for NIC, ROCE, MAC, and UB bandwidth data. The value can be on or off, and the default value is off.
<!-- end id27 -->

<!-- npu="310b" id28 -->
- Atlas 200I/500 A2 inference products: NIC collection is supported only in the RC scenario. In the container scenario, the parameter does not take effect.
<!-- end id28 -->
<!-- npu="310p" id29 -->
- Atlas inference products: This parameter is not supported.
<!-- end id29 -->
<!-- npu="910" id30 -->
- Atlas training products: Collection of NIC and ROCE is supported.
<!-- end id30 -->
<!-- npu="910b" id31 -->
- Atlas A2 products: Collection of NIC, ROCE, and MAC is supported.
<!-- end id31 -->
<!-- npu="A3" id32 -->
- Atlas A3 products: Collection of NIC, ROCE, and MAC is supported.
<!-- end id32 -->
<!-- npu="950" id33 -->
- Ascend 950PR&950DT products: Collection of UB bandwidth data is supported.
<!-- end id33 -->

<!-- npu="950,A3,910b,910,310p,310b" id34 -->
### sys-io-sampling-freq
<!-- end id34 -->

<!-- npu="950,A3,910b,910,310p,310b" id35 -->
--sys-io-sampling-freq=<sys-io-sampling-freq-value\>: Optional. Collection frequency of NIC, ROCE, MAC, and UB bandwidth data. The range is \[1,100\], the default value is 100, and the unit is Hz. Setting this parameter requires the `--sys-io-profiling` parameter to be set to on.
<!-- end id35 -->

<!-- npu="310b" id36 -->
Atlas 200I/500 A2 inference products do not support this parameter.
<!-- end id36 -->

<!-- npu="950,A3,910b,910,310p,310b" id37 -->
### sys-interconnection-profiling

--sys-interconnection-profiling=<sys-interconnection-profiling-value\>: Optional. Collection switch for collective communication bandwidth data (HCCS), collective communication hardware acceleration unit (CCU) bandwidth data, PCIe data, inter-chip transmission bandwidth information, SIO data, and UB bandwidth data. The collection content varies slightly by model. Refer to the actual results. The value can be on or off, and the default value is off.
<!-- end id37 -->

<!-- npu="310b" id38 -->
- Atlas 200I/500 A2 inference products do not support this parameter.
<!-- end id38 -->
<!-- npu="310p" id39 -->
- Atlas inference products: Collection of PCIe data is supported.
<!-- end id39 -->
<!-- npu="910" id40 -->
- Atlas training products: Collection of HCCS and PCIe data is supported.
<!-- end id40 -->
<!-- npu="910b" id41 -->
- Atlas A2 products: Collection of HCCS, PCIe data, and inter-chip transmission bandwidth information is supported.
<!-- end id41 -->
<!-- npu="A3" id42 -->
- Atlas A3 products: Collection of HCCS, PCIe data, inter-chip transmission bandwidth information, and SIO data is supported.
<!-- end id42 -->
<!-- npu="950" id43 -->
- Ascend 950PR&950DT products: Collection of CCU bandwidth data, PCIe data, inter-chip transmission bandwidth information, SIO data, and UB bandwidth data is supported.
<!-- end id43 -->

<!-- npu="950,A3,910b,910,310p,310b" id44 -->
### sys-interconnection-freq

--sys-interconnection-freq=<sys-interconnection-freq-value\>: Optional. Collection frequency of collective communication bandwidth data (HCCS), collective communication hardware acceleration unit (CCU) bandwidth data, PCIe data, inter-chip transmission bandwidth information, SIO data, and UB bandwidth data. The range is \[1,50\], the default value is 50, and the unit is Hz.

<!-- npu="A3,910b" id57 -->
For the following models, after the collection task ends, users are advised not to change the collection frequency. Otherwise, data may be lost.

<!-- npu="910b" id58 -->
- Atlas A2 products
<!-- end id58 -->
<!-- npu="A3" id59 -->
- Atlas A3 products
<!-- end id59 -->
<!-- end id57 -->

Setting this parameter requires the `--sys-interconnection-profiling` parameter to be set to on.

<!-- npu="310b" id45 -->
Atlas 200I/500 A2 inference products do not support this parameter.
<!-- end id45 -->

<!-- end id44 -->

### dvpp-profiling

--dvpp-profiling=<dvpp-profiling-value\>: Optional. DVPP collection switch. The value can be on or off, and the default value is off.

<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id1 -->

### dvpp-freq

--dvpp-freq=<dvpp-freq-value\>: Optional. DVPP collection frequency. The range is \[1,100\], the default value is 50, and the unit is Hz. Setting this parameter requires the `--dvpp-profiling` parameter to be set to on.

<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id2 -->

<!-- npu="950,A3,910b" id46 -->
### instr-profiling

--instr-profiling=<instr-profiling-value\>: Optional. Collection switch for the bandwidth and latency of AI Core (including AIC and AIV cores). The value can be on or off, and the default value is off.

Only the following models support this parameter:

<!-- end id46 -->
<!-- npu="910b" id47 -->
- Atlas A2 products
<!-- end id47 -->
<!-- npu="A3" id48 -->
- Atlas A3 products
<!-- end id48 -->
<!-- npu="950" id49 -->
- Ascend 950PR&950DT products
<!-- end id49 -->

<!-- npu="950,A3,910b" id50 -->
Specific performance data can be collected only when AI task performance data is collected in the single-operator scenario (that is, passed to the user program).
<!-- end id50 -->
<!-- npu="950" id51 -->
For Ascend 950PR&950DT products, the statistics may be inaccurate because the statistics time of the last instruction segment is excessively long. It is recommended to use the msprof op method for collection.
<!-- end id51 -->

<!-- npu="A3,910b" id53 -->
### instr-profiling-freq

--instr-profiling-freq=<instr-profiling-freq-value\>: Optional. Sampling interval for the bandwidth and latency of AI Core (including AIC and AIV cores). The range is \[300,30000\], the default value is 1000, and the unit is cycle. The actual collection frequency of AI Core bandwidth and latency by the system = the processor operating frequency / the value of this parameter. For example, if the AI Core operating frequency is 5000 Hz and the value of this parameter is 1000, the final collection frequency is 5 Hz, that is, collection is performed 5 times per second.

Before this parameter is used, `--instr-profiling` needs to be set to on.

Only the following models support this parameter:
<!-- end id53 -->

<!-- npu="910b" id54 -->
- Atlas A2 products
<!-- end id54 -->
<!-- npu="A3" id55 -->
- Atlas A3 products
<!-- end id55 -->

<!-- npu="950,A3,910b,910,310p,310b" id4 -->

<!-- npu="950" id61 -->
### sys-lp

--sys-lp=<sys-lp-value\>: Optional. Collects low-power data. The default value is on, which indicates enabled. It can be manually configured as off, which indicates disabled. Only the following models support this parameter:

Ascend 950PR&950DT products

### sys-lp-freq

--sys-lp-freq=<sys-lp-freq-value\>: Optional. Low-power data collection frequency. Value range: [1,100]. Default value: 100. Unit: Hz. Only the following models support this parameter:

Ascend 950PR&950DT products
<!-- end id61 -->

<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id4 -->
## Usage Example

Log in to the operating environment and execute the following command in any path:

```sh
msprof --output=/home/projects/output --sys-devices=<ID> --sys-period=<period> --ai-core=on --sys-hardware-mem=on --sys-cpu-profiling=on --sys-profiling=on --sys-pid-profiling=on --dvpp-profiling=on
```

In the Ascend EP scenario, a **PROF_*XXX*** directory is generated in the directory specified by `--output` to store the automatically parsed performance data. For the related result files, see [Performance Data File Reference](https://gitcode.com/Ascend/msprof/blob/26.3.0/docs/en/user_guide/profile_data_file_references.md).

In the Ascend RC scenario, a **PROF_*XXX*** directory is generated in the directory specified by `--output`. The files in this directory cannot be viewed without parsing. You need to upload the **PROF_*XXX*** directory to the development environment for data parsing. For details, see [Using the msprof Command to Parse, Query, and Export Performance Data](https://gitcode.com/Ascend/msprof/blob/26.3.0/docs/en/user_guide/msprof_parsing_instruct.md).
<!-- end id4 -->

<!-- @ref: oam-tools/res/docs/zh/profiling/msprof_cmd/processorai_accelerator_system_data_res.md#id00004 -->
