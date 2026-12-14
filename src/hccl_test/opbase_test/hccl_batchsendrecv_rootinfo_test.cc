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

#include "hccl_batchsendrecv_rootinfo_test.h"
#include "hccl_check_buf_init.h"
#include "hccl_opbase_rootinfo_base.h"
#include <chrono>
#include <cmath>
#include <cstdint>
#include <hccl/hccl_types.h>
#include <math.h>
#include <stdio.h>
#include <string>
#include <unistd.h>
#include <vector>
using namespace hccl;

HcclTest* hccl::init_opbase_ptr(HcclTest* opbase)
{
    opbase = new hccl::HcclOpBaseBatchsendrecvTest();
    opbase->need_ranksize_alignment = false;

    return opbase;
}

void hccl::delete_opbase_ptr(HcclTest*& opbase)
{
    delete opbase;
    opbase = nullptr;
    return;
}

namespace hccl {
HcclOpBaseBatchsendrecvTest::HcclOpBaseBatchsendrecvTest() : HcclOpBaseTest()
{
    host_buf = nullptr;
    recv_buff_temp = nullptr;
    check_buf = nullptr;
    send_buff = nullptr;
    recv_buff = nullptr;
}

HcclOpBaseBatchsendrecvTest::~HcclOpBaseBatchsendrecvTest() {}

int HcclOpBaseBatchsendrecvTest::init_buf_val(uint32_t expectedVal)
{
    ACLCHECK(aclrtMallocHost((void**)&check_buf, malloc_kSize));
    hccl_host_buf_init((char*)check_buf, data->count, dtype, static_cast<int>(expectedVal));

    return 0;
}

int HcclOpBaseBatchsendrecvTest::check_buf_result()
{
    // 获取输出内存
    ACLCHECK(aclrtMallocHost((void**)&recv_buff_temp, malloc_kSize));
    ACLCHECK(
        aclrtMemcpy((void*)recv_buff_temp, malloc_kSize, (void*)recv_buff, malloc_kSize, ACL_MEMCPY_DEVICE_TO_HOST));
    int ret = 0;
    switch (dtype) {
        case HCCL_DATA_TYPE_FP32:
            ret = check_buf_result_float((char*)recv_buff_temp, (char*)check_buf, data->count, check);
            break;
        case HCCL_DATA_TYPE_INT8:
        case HCCL_DATA_TYPE_UINT8:
        case HCCL_DATA_TYPE_HIF8:
        case HCCL_DATA_TYPE_FP8E4M3:
        case HCCL_DATA_TYPE_FP8E5M2:
        case HCCL_DATA_TYPE_FP8E8M0:
            ret = check_buf_result_int8((char*)recv_buff_temp, (char*)check_buf, data->count, check);
            break;
        case HCCL_DATA_TYPE_INT32:
        case HCCL_DATA_TYPE_UINT32:
            ret = check_buf_result_int32((char*)recv_buff_temp, (char*)check_buf, data->count, check);
            break;
        case HCCL_DATA_TYPE_FP16:
        case HCCL_DATA_TYPE_INT16:
        case HCCL_DATA_TYPE_UINT16:
        case HCCL_DATA_TYPE_BFP16:
            ret = check_buf_result_half((char*)recv_buff_temp, (char*)check_buf, data->count, check);
            break;
        case HCCL_DATA_TYPE_INT64:
        case HCCL_DATA_TYPE_FP64:
            ret = check_buf_result_int64((char*)recv_buff_temp, (char*)check_buf, data->count, check);
            break;
        case HCCL_DATA_TYPE_UINT64:
            ret = check_buf_result_u64((char*)recv_buff_temp, (char*)check_buf, data->count, check);
            break;
        default:
            ret++;
            printf("no match datatype\n");
            break;
    }
    if (ret != 0) {
        check_err++;
    }
    return 0;
}

void HcclOpBaseBatchsendrecvTest::cal_execution_time(float time)
{
    double total_time_us = time * 1000;
    double average_time_us = total_time_us / iters;
    double algorithm_bandwith_GBytes_s = malloc_kSize / average_time_us * B_US_TO_GB_S;

    print_execution_time(average_time_us, algorithm_bandwith_GBytes_s);
    return;
}

size_t HcclOpBaseBatchsendrecvTest::init_malloc_Ksize_by_data() { return data->count * data->type_size; }

void HcclOpBaseBatchsendrecvTest::init_send_recv_size_by_data(size_t& send_bytes, size_t& recv_bytes)
{
    send_bytes = malloc_kSize;
    recv_bytes = malloc_kSize;
}

int HcclOpBaseBatchsendrecvTest::do_batchsendrecv_iter(uint32_t sendPeer, uint32_t recvPeer)
{
    HCCLCHECK(HcclGroupStart());
    HCCLCHECK(HcclSend(send_buff, data->count, (HcclDataType)dtype, sendPeer, hccl_comm, stream));
    HCCLCHECK(HcclRecv(recv_buff, data->count, (HcclDataType)dtype, recvPeer, hccl_comm, stream));
    HCCLCHECK(HcclGroupEnd());
    return 0;
}

int HcclOpBaseBatchsendrecvTest::hccl_op_base_test() // 主函数
{
    if (rank_size < 2) {
        printf("batchsendrecv requires rank_size >= 2, but got %d\n", rank_size);
        return -1;
    }

    uint32_t sendPeer = (rank_id + 1) % rank_size;
    uint32_t recvPeer = (rank_id - 1 + rank_size) % rank_size;

    is_initdata_overflow();
    ACLCHECK(aclrtMallocHost((void**)&host_buf, malloc_kSize));
    hccl_host_buf_init((char*)host_buf, data->count, dtype, rank_id + 1);
    ACLCHECK(aclrtMemcpy((void*)send_buff, malloc_kSize, (void*)host_buf, malloc_kSize, ACL_MEMCPY_HOST_TO_DEVICE));

    if (check >= 1) {
        ACLCHECK(init_buf_val(recvPeer + 1));
    }
    ACLCHECK(start_profile_device_time_if_needed(16 * 1024 * 1024));

    for (int j = 0; j < warmup_iters; ++j) {
        int ret = do_batchsendrecv_iter(sendPeer, recvPeer);
        if (ret != 0) {
            printf(
                "rank_id %d, do_batchsendrecv_iter failed at warmup iter %d, retcode: "
                "%d\n",
                rank_id, j, ret);
            return ret;
        }
    }

    ACLCHECK(aclrtRecordEvent(start_event, stream));

    for (int i = 0; i < iters; ++i) {
        int ret = do_batchsendrecv_iter(sendPeer, recvPeer);
        if (ret != 0) {
            printf("rank_id %d, do_batchsendrecv_iter failed at iter %d, retcode: %d\n", rank_id, i, ret);
            return ret;
        }
    }
    ACLCHECK(aclrtRecordEvent(end_event, stream));

    ACLCHECK(end_profile_device_time_if_needed(16 * 1024 * 1024));

    ACLCHECK(aclrtSynchronizeStream(stream));

    float time;
    ACLCHECK(aclrtEventElapsedTime(&time, start_event, end_event));

    if (check >= 1) {
        if (iters || warmup_iters) {
            ACLCHECK(
                aclrtMemcpy((void*)send_buff, malloc_kSize, (void*)host_buf, malloc_kSize, ACL_MEMCPY_HOST_TO_DEVICE));
            int ret = do_batchsendrecv_iter(sendPeer, recvPeer);
            if (ret != 0) {
                printf(
                    "rank_id %d, do_batchsendrecv_iter failed at verification round, "
                    "retcode: %d\n",
                    rank_id, ret);
                return ret;
            }
            ACLCHECK(aclrtSynchronizeStream(stream));
        }
        ACLCHECK(check_buf_result());
    }

    cal_execution_time(time);
    return 0;
}
} // namespace hccl
