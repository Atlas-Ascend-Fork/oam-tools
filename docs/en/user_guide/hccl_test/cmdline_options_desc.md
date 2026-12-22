# Parameters

<!-- md-trans-meta sourceCommit=199ee4bb71fcfd91d54f979771e8bd9b3e5600b5 translatedAt=2026-12-08T02:44:15.005Z pushedAt=2026-12-21T08:21:31.839Z nl=2 -->

This section describes the related parameters of the HCCL Test performance test tool during execution.

## Command Format

- Scenario where MPICH is installed

    ```bash
    mpirun [-f <hostfile>] -n <number> ./bin/<executable_file> [-p <npus>] [-b <minbytes>] [-e <maxbytes>] [-f <incfactor>] [-o <operator>] [-r <root>] [-R <nroot>] [-d <datatype>] [-z <0/1>] [-n <iters_count>] [-w <warmup_iters_count>] [-c <0/1>]
    ```

- Scenario where Open MPI is installed

    ```bash
    mpirun [--prefix <mpi_install_path>] [-hostfile <hostfile>] -n <number> -x <env> [--allow-run-as-root] [--mca <key value>] ./bin/<executable_file> [-p <npus>] [-b <minbytes>] [-e <maxbytes>] [-f <incfactor>] [-o <operator>] [-r <root>] [-R <nroot>] [-d <datatype>] [-z <0/1>] [-n <iters_count>] [-w <warmup_iters_count>] [-c <0/1>]
    ```

- What follows `mpirun` are MPI command-related parameters. For details about MPI command-related parameters, see [MPICH Command Parameters](#mpich-command-parameters) and [Open MPI Command Parameters](#open-mpi-command-parameters).
- What follows ./bin/&lt;executable_file\> are HCCL Test tool-related parameters. For details about HCCL Test tool-related parameters, see [HCCL Test Tool-Related Parameters](#hccl-test-tool-related-parameters).

## MPICH Command Parameters

Only the common parameters of the MPICH tool are provided here. For more parameters, see the [MPICH official documentation](https://www.mpich.org/).

- **-f \<hostfile\>**: optional, the Hostfile node list file.

  In the single-machine scenario, there is no need to configure this file. In the multi-machine scenario, this file needs to be configured. It can be configured as the absolute path of the Hostfile file, or a relative path relative to the current execute command.
- **-n \<number\>**: required, the total number of NPUs that need to be started, that is, the number of nodes * the number of NPUs participating in training on each node.

## Open MPI Command Parameters

Only the common parameters of the Open MPI tool are provided here. For more parameters, see the [open-mpi official documentation](https://www.open-mpi.org/doc/v4.1/man1/mpirun.1.php).

- **--prefix \<mpi_install_path\>**: optional, configures the installation path of Open MPI.

  Generally, in the single-machine scenario, there is no need to configure this parameter. In the multi-machine scenario, it needs to be configured; otherwise, the issue of being unable to obtain the MPI library file may occur.
- **-hostfile \<hostfile\>**: optional, specifies the Hostfile node list file.

  In the single-machine scenario, there is no need to configure this file. In the multi-machine scenario, this file needs to be configured. It can be configured as the absolute path of the Hostfile file, or a relative path relative to the current execute command.
- **-n \<number\>**: required, sets the total number of NPUs that need to be started, that is, the number of nodes * the number of NPUs participating in training on each node.
- **-x \<env\>**: required, specifies the name of the environment variable that needs to be passed to the remote node.
- **--allow-run-as-root**: optional, allows mpirun to be executed by the root user.
- **--mca \<key value\>**: optional, sets the mca parameter. The design of Open MPI is centered on the component architecture (MPI Component Architecture, MCA). At runtime, the mca parameter can be set in the mpirun command to load various component modules of openmpi to implement specific features.

  The commonly used commands are as follows:
  - --mca btl_tcp_if_include *<nic_name>*

    Uses the specified NIC for inter-node communication. For example:

    ```text
    --mca btl_tcp_if_include eth0
    ```

  - --mca opal_set_max_sys_limits 1

    Sets the system limits (such as the number of file descriptors) of the Open MPI runtime to follow the system's ulimit configuration, ensuring that no issue occurs due to resource limits when the Open MPI process is executed. When the number of devices in the cluster is large, it is recommended to add this configuration to avoid insufficient resources.

## HCCL Test Tool-Related Parameters

- **./bin/\<executable_file\>**: required, the execute command of the collective communication performance test tool.

  \<executable_file\> is the executable file of the collective communication performance test tool, that is, the supported test command.

  The test commands supported by the HCCL Test tool include: broadcast_test, all_gather_test, all_gatherv_test, reduce_test, all_reduce_test, scatter_test, reduce_scatter_test, reduce_scatterv_test, alltoall_test, alltoallv_test, alltoallvc_test.

  > [!NOTE] Note
  > The support of each test command on different products is subject to the actual support capability of the corresponding communication operator API. For details, see [communication operator API](https://gitcode.com/cann/hccl/blob/9.3.0/docs/en/api_ref/comm_op_interface/README.md).

- **-p \<npus\> or --npus \<npus\>**: optional, the number of NPUs participating in training on a single compute node.

  The default value is the total number of NPUs of the current node. If the number of NPUs participating in training on a single compute node is less than the total number of NPUs of the current node, this parameter is required.

  The collective communication test tool starts the corresponding Device based on the number of NPUs participating in training configured by the user. For the configuration constraints of this parameter, see [Specifications and Constraints](./restrictions.md).

- **-b \<minbytes\> or --minbytes \<minbytes\>**: optional, the start value of the test data size, that is, the minimum value. Default value: 64M. Unit: K, M, G.

- **-e \<maxbytes\> or --maxbytes \<maxbytes\>**: optional, the end value of the test data size, that is, the maximum value. Default value: 64M. Unit: K, M, G.

  - When the value of "-e" is equal to "-b", each iteration is tested with a fixed data size.
  - When the value of "-e" is greater than "-b", the data increment type needs to be set. Configure either "-i" or "-f".

- **-i \<incsize\> or --stepbytes \<incsize\>**: optional, the data increment type is the step size mode, in Bytes. For example, if it is configured as 100, it means that the increment step size of each time is 100 Bytes (note that the configuration value is only a number, without the unit Bytes).

  - The "-i" increment step size mode is enabled by default. The default step size is calculated as follows: (end value of test data size - start value of test data size) / 10.
  - When the value of "-i" is 0, continuous testing is performed starting from the test data size (that is, the data size defined by "-b").

    > [!NOTE] Note
    > When the HCCL Test tool is executed, the data sizes input by the -b, -e, and -i parameters of some operators are fine-tuned for address alignment or rank size multiples to achieve better performance.

- **-f \<incfactor\> or --stepfactor \<incfactor\>**: optional, the data increment type is the multiplication factor mode.

  **Configuration example:**

  - **-b 100M -e 400M -i 0**: represents continuous testing starting from the test data size of 100MB.
  - **-b 100M -e 400M -i 500**: represents that the test data starts from 100MB and is tested with a step size of 500 Bytes per step until the end.
  - **-b 100M -e 400M -f 2**: represents that the start value of the test data size is 100MB, the end value is 400MB, and the data increment multiplication factor is 2. Therefore, each iteration tests data of sizes 100MB, 200MB, and 400MB respectively.

- **-o \<operator\> or --op \<operator\>**: optional, the operation type of the Reduce-related execute command, including: sum, prod, max, min. The default value is sum.

  The Reduce-related execute commands are: all_reduce_test, reduce_scatter_test, reduce_scatterv_test, reduce_test.

  > [!NOTE] Note
  > The support of each test command on different products is subject to the actual support capability of the corresponding communication operator API. For details, see [communication operator API](https://gitcode.com/cann/hccl/blob/9.3.0/docs/en/api_ref/comm_op_interface/README.md).

- **-r \<root\> or --root \<root\>**: optional. When the execute command is broadcast_test, reduce_test, or scatter_test, this parameter is used to specify the Device ID of the root node.

  Value range: [0, actual number of Devices - 1]. Default value: 0.

- **-R \<nroot\> or --nroot \<nroot\>**: optional, specifies the number of root groups in the scalable multi-root initialization process.

  When this parameter is not specified, the original single-root initialization process is retained.

  After this parameter is specified, HCCL Test evenly groups the ranks participating in the test by `nroot` (the total number of ranks is divided by the number of roots, and the remainder is assigned to the first several groups in sequence). The first rank of each group calls `HcclGetRootInfoScalable` to generate the rootInfo of the group, and then calls `HcclCommInitRootInfoScalable` to establish the communication domain after gathering through `MPI_Allgatherv`.

  Value range: `(0, rank_size]`, where `rank_size` is the total number of ranks participating in the test.

  **Usage constraint**: `-R/--nroot` must be consistent across all ranks, that is, all ranks must specify the same value at the same time or not specify it at the same time; otherwise, the collective communication sequence of each rank may be inconsistent, causing the test to hang.

- **-d \<datatype\> or --datatype \<datatype\>**: optional, the data types supported by HCCL Test. The default value is fp32.

  The data types supported by HCCL Test include: int8, uint8, int16, uint16, int32, uint32, int64, uint64, fp16, fp32, fp64, bfp16, fp8e5m2, fp8e4m3, fp8e8m0, hif8.

  > [!NOTE] Note
  > The data types supported by each test command on different products are subject to the actual support capability of the corresponding communication operator API. For details, see [communication operator API](https://gitcode.com/cann/hccl/blob/9.3.0/docs/en/api_ref/comm_op_interface/README.md).

  <!-- npu="A3" id1 -->
- **-z \<0/1\> or --zero_copy \<0/1\>**: optional, whether to enable the zero-copy feature.

  In single operator mode, due to the dynamic change of input and output buffers, HCCL uses an intermediate buffer to perform relay to complete collective communication, but this introduces additional memory copy overhead. The zero-copy feature reduces the memory copy overhead by directly operating on the memory passed in by the business, thereby improving performance.

  > [!NOTE] Note
  > "Zero-copy" is a trial feature and may change in the future. It cannot be used in production environments.

  This parameter supports the following values:
  - 0 (default value): disables the zero-copy feature.
  - **1**: Enables zero-copy.

  **The zero-copy feature takes effect under the following constraints:**

  - Only Atlas A3 products are supported.
  - Only supports executing the reduce_scatter_test, all_gather_test, all_reduce_test, and broadcast_test commands.
  - Only supports the scenario where the orchestration expansion position of the communication algorithm is on the AI CPU.
  <!-- end id1 -->

  <!-- npu="950,A3" id2 -->
- **-m \<0/1> or --symmetric_memory \<0/1>**: optional, whether to enable the symmetric memory feature.

  In single operator mode, due to the dynamic change of input and output buffers, HCCL uses an intermediate buffer to perform relay to complete collective communication, but this introduces additional memory copy overhead. The symmetric memory feature can reduce the memory copy overhead by directly operating on the memory passed in by the business, thereby improving performance.

  This parameter supports the following values:
  - 0 (default value): disables the symmetric memory feature.
  - 1: enables the symmetric memory feature.

  **The symmetric memory feature takes effect under the following constraints:**
  - Only supports the Ascend 950PR&950DT products and the Atlas A3 products.
  - Only the scenario where the communication operator expansion mode is AI CPU is supported.
  - For Ascend 950PR&950DT products:
    - Only supports intra-node communication within the SuperPoD.
    - Only supports executing the **reduce_scatter_test**, **reduce_scatterv_test**, **all_gather_test**, **all_gatherv_test**, **all_reduce_test**, **alltoall_test**, **alltoallvc_test**, **broadcast_test**, **scatter_test**, and **reduce_test** commands.
      For details about the communication operator expansion mode, see the HCCL_OP_EXPANSION_MODE environment variable.
    - Only supports the URMA communication scenario.
  - For Atlas A3 products:
    - Only supports intra-node communication within the SuperPoD.
    - Only supports executing the reduce_scatter_test, all_gather_test, all_reduce_test, and alltoall_test commands.
      For details about the communication operator expansion mode, see the HCCL_OP_EXPANSION_MODE environment variable.
    - Only the scenario where AI servers within a SuperPoD use HCCS links for SDMA communication is supported. The scenario where RoCE is used for RDMA communication is not supported (that is, setting the environment variable HCCL_INTER_HCCS_DISABLE to "TRUE" is not supported; this environment variable is invalid in the single-machine scenario).
    - Only symmetric networking is supported, that is, the scenario where each server has the same number of devices.

  **Note: Enabling the zero-copy and symmetric memory features at the same time is not supported.**
  <!-- end id2 -->

  <!-- npu="950" id3 -->
- **-a \<HcclAccelerator\> or --accelerator \<HcclAccelerator\>**: optional. This parameter only supports the Ascend 950PR&950DT products and is used to set the acceleration mode.
  - default: uses the default adaptive acceleration mode, which automatically selects an appropriate mode based on the networking, data size, and other conditions.
  - aicpu_ts: uses the AI CPU compute unit on the Device side for acceleration.
  - aiv: uses the Vector Core compute unit on the Device side for acceleration. In the case of a large data size, it may fall back to other acceleration modes.
  - ccu_ms: uses the CCU MS (Memory Slice) mode for acceleration. Ascend 950PR does not support this configuration.
  - ccu_ms_only: uses the CCU MS (Memory Slice) mode for acceleration. Compared with the ccu_ms acceleration mode, no fallback will occur. Ascend 950PR does not support this configuration.
  - ccu_sched: uses the CCU scheduling mode for acceleration.
  - ccu_sched_only: uses the CCU scheduling mode for acceleration. Compared with the ccu_sched acceleration mode, no fallback will occur.
  - host_ts: does not support this configuration.
  - aiv_only: uses the AI Core compute unit on the Device side for acceleration. Compared with the aiv acceleration mode, no fallback will occur.

  **Note: The priority of this configuration is higher than that of the environment variable HCCL_OP_EXPANSION_MODE.**
  <!-- end id3 -->

  <!-- npu="A3,910b,910,310p" id4 -->
- **-s \<0/1\> or --nslb \<0/1\>**: optional, whether to enable the NSLB-DP (Network Scale Load Balance-Data Plane) feature.
  - 0 (default value): disables it.
  - 1: enables it.
  - This parameter only supports the following products:
    - Atlas A3 products
    - Atlas A2 products
    - Atlas training products
    - Atlas inference products
  <!-- end id4 -->

- **-n \<iters_count\> or --iters \<iters_count\>**: optional, the number of iterations. The default value is 20.

- **-w \<warmup_iters_count\> or --warmup_iters \<warmup_iters_count\>**: optional, the number of warm-up iterations. This parameter does not participate in performance statistics and only affects the execution time of the HCCL Test tool. Default value: 10.

    > [!NOTE] Note
    > Because the first several iterations may contain operations that affect the performance test (for example, the socket connection establishment operation in the first iteration), it is recommended to set the first several iterations as warm-up iterations so that they are not included in performance statistics.

- **-t or --onlydevicetime**: optional, excludes the software time consumption of the communication operator on the Host side and the kernel load time from the communication execution time, and only counts the execution time on the Device side (that is, the key part that affects the HCCL Test execution time).

  - 0 (default value): disables this feature and counts the total time consumption of the communication operator execution.
  - 1: enables this feature and only counts the execution time on the Device side.

      When this feature is enabled, note the following points:
    - Only supports the scenario where the orchestration expansion position of the communication algorithm is the Vector Core or CCU on the Device side.
    - The configuration value of HCCL_BUFFSIZE must be greater than 100MB; otherwise, it does not take effect.
    - The values of the "-w" and "-n" parameters cannot be greater than "100".

- **-c \<0/1\> or --check \<0/1\>**: optional, whether to enable the correctness verification of the collective communication operation result.

  - 0: disables verification.
  - 1 (default value): enables verification without outputting detailed error information.
  - 2: enables verification and outputs detailed error information.

    > [!NOTE] Note
    > In the large-scale cluster scenario, enabling result verification increases the execution time of the HCCL Test tool.
