# 性能说明

## 数据量场景划分

HCCL Test工具按单次测试的数据量划分测试场景，具体如下：

| 数据量场景 | 数据量范围 |
| --- | --- |
| 大数据量 | 大于等于256MB |
| 中数据量 | 大于1MB且小于256MB |
| 小数据量 | 小于等于1MB |

本文所述数据量指单个NPU上参与集合通信的数据量，即执行结果中的`data_size`。

<!-- npu="960,950" id3 -->
## AlltoAllV/AlltoAllVC测试建议

测试AlltoAllV、AlltoAllVC算子（即执行`alltoallv_test`、`alltoallvc_test`命令）时，建议根据数据量场景选择加速模式：

- 大数据量场景：建议配置`-a aicpu_ts`，使用AI CPU加速模式。
- 中、小数据量场景：建议使用默认加速模式，即不配置`-a`参数（或配置为`-a default`）。

> [!NOTE]说明
> `-a`参数仅如下系列产品支持。其他产品使用默认加速模式，无需配置该参数。
>
> <!-- npu="960" id1 -->
> - Ascend 960DT系列产品
> <!-- end id1 -->
> <!-- npu="950" id2 -->
> - Ascend 950PR&950DT系列产品
> <!-- end id2 -->
<!-- end id3 -->
