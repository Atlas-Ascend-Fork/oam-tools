/*
 * Copyright (c) Huawei Technologies Co., Ltd. 2025-2025. All rights reserved.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 * http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#ifndef __HCCL_BATCHSENDRECV_ROOTINFO_TEST_H_
#define __HCCL_BATCHSENDRECV_ROOTINFO_TEST_H_
#include "hccl_check_common.h"
#include "hccl_opbase_rootinfo_base.h"
#include "hccl_test_common.h"
#include "mpi.h"
namespace hccl {
class HcclOpBaseBatchsendrecvTest : public HcclOpBaseTest {
public:
    HcclOpBaseBatchsendrecvTest();
    virtual ~HcclOpBaseBatchsendrecvTest();

    virtual int hccl_op_base_test(); // 主函数
protected:
    size_t init_malloc_Ksize_by_data() override;
    void init_send_recv_size_by_data(size_t& send_bytes, size_t& recv_bytes) override;

private:
    virtual int init_buf_val(uint32_t expectedVal);
    virtual int check_buf_result();
    void cal_execution_time(float time);
    int do_batchsendrecv_iter(uint32_t sendPeer, uint32_t recvPeer);
};
} // namespace hccl
#endif
