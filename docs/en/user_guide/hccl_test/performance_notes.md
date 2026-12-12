# Performance Notes

## Data Volume Scenarios

HCCL Test divides test scenarios based on the data volume of a single test as follows:

| Data Volume Scenario | Data Volume Range |
| --- | --- |
| Large data volume | Greater than or equal to 256 MB |
| Medium data volume | Greater than 1 MB and less than 256 MB |
| Small data volume | Less than or equal to 1 MB |

The data volume in this section refers to the data volume involved in collective communication on a single NPU, that is, the `data_size` in the execution result.

## AlltoAllV/AlltoAllVC Test Recommendations

When testing the AlltoAllV or AlltoAllVC operator (that is, running the `alltoallv_test` or `alltoallvc_test` command), you are advised to select the acceleration mode based on the data volume scenario:

- Large data volume: Specify `-a aicpu_ts` to use the AI CPU acceleration mode.
- Medium and small data volumes: Use the default acceleration mode, that is, do not specify the `-a` parameter (or set it to `-a default`).

> [!NOTE] Note
> The `-a` parameter is supported only by Ascend 950PR&950DT products. For other products, use the default acceleration mode and do not configure this parameter.
