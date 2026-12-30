# FAQ

## 业务复跑报错FAQ

- **问题现象**

  先使用Ctrl+Z中止业务复跑task，接着再次拉起业务复跑task，屏显日志显示业务复跑task错误，如下所示。

  ```bash
  [INFO]: launch task start, running:
  [WARNING]: task occurred error, output:
  Segmentation fault (core dumped)
  Process ForkServerPoolWorker-7:
  Traceback (most recent call last):
    File "/usr/local/python3.7.5/lib/python3.7/multiprocessing/pool.py", line 127, in worker
      put((job, i, result))
  ......
  BrokenPipeError: [Errno 32] Broken pipe
  ```

- **可能原因**

  执行Ctrl+Z操作等导致任务异常终止，但还存在任务进程残留（且仍在进行重定向写文件等操作），与后面新启动的asys复跑任务相互冲突，导致复跑异常。

- **处理方法**

  在asys复跑前查询是否存在运行中的推理/训练进程id，手工kill相关进程后，重新执行asys复跑。

## asys工具导出实时堆栈超时报错FAQ

- **问题现象**

    使用asys工具导出实时堆栈时，部分场景下会出现导出超时报错，报错信息如下：

    ```bash
    [ASYS] [ERROR]: Generating the stackcore bin file timeout. For details, see the related description in the document.
    ```

- **可能原因&解决方法**
    1. 实时堆栈导出功能还未初始化完成。

        这时，需等待初始化完成后，可根据plog日志（默认路径为$HOME/ascend/log/run|debug/plog/plog-_pid_\_\*.log）中的**attr init success**关键字判断初始化已完成，再尝试导出实时堆栈信息。

    2. ASCEND\_COREDUMP\_SIGNAL环境变量被设置为none，关闭了部分信号集，导致实时堆栈导出功能不可用。

        这时，可根据plog日志（默认路径为$HOME/ascend/log/run|debug/plog/plog-_pid_\_\*.log）中的**close the signal capture function**关键字判断信号集被关闭了，需设置ASCEND\_COREDUMP\_SIGNAL环境变量，打开信号集。关于ASCEND\_COREDUMP\_SIGNAL环境变量及trace处理的信号集的详细说明请参见[《环境变量参考》](https://hiascend.com/document/redirect/CannCommunityEnvRef)。

    3. 用户业务执行完成，实时堆栈导出功能相关的资源已释放。

        这时，可根据plog日志（默认路径为$HOME/ascend/log/run|debug/plog/plog-_pid_\_\*.log）中的**unregister all signal handlers, can not capture signal**关键字判断实时堆栈导出功能相关的资源已释放，需再次执行用户业务，才可以导出实时堆栈信息。

    4. 实时堆栈导出功能异常。

        这时，可在plog日志（默认路径为$HOME/ascend/log/run|debug/plog/plog-_pid_\_\*.log）中搜索**ERROR**关键字，查看具体报错信息；如需帮助，请单击[Link](https://www.hiascend.com/support)反馈问题。
