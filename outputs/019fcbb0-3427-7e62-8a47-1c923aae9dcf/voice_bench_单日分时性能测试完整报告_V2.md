# Voice Bench 单日分时性能测试完整报告 V2

- Campaign状态：**completed**
- 开始：2026-08-05T17:13:01.694214+08:00
- 结束：2026-08-06T15:45:56.206903+08:00
- 截止：2026-08-06T17:13:01.694214+08:00
- 模型：ASR / TTS / Omni
- 并发：1 / 2 / 4 / 8 / 16
- 计划时段：2100、0000、0300、0600、0900、1200、1500（共7个）
- 服务端负载证据：none

## 一、执行结论

1. **ASR稳定**：计划时段综合成功率99.8%，尾字P95大多处于270–310 ms，C16平均吞吐2.409 RPS。
2. **TTS存在明确配额瓶颈**：C1/C2成功率100%，C4/C8/C16分别约76.0%/38.7%/19.0%，错误为 `Requests rate limit exceeded`，吞吐在约0.9 RPS封顶。
3. **Omni高并发不稳定**：15:00前C1–C4稳定；C8固定出现约3.85%超时；C16成功率随时段剧烈波动。15:00另发生 `Access to model denied` 权限事件。
4. 12:00的ASR与Omni多档存在客户端帧漂移或启动偏差，相关延迟数据可信度降低。
5. 18:00启动全量扫描尚未结束，因此无独立18:00计划批次；本次包含startup全量和7个计划时段。

## 二、按模型与并发的计划时段平均

> 综合成功率按请求汇总；平均P95为各时段P95的算术平均，不是合并原始请求后的总体P95。

### ASR

| 并发 | 时段数 | 成功 | 失败 | 综合成功率 | 平均尾字延迟(ms) Mean | 平均尾字延迟(ms) P95 | P95范围 | 平均首字延迟(ms) Mean | 平均首字延迟(ms) P95 | 平均吞吐RPS | 平均质量值 | 有效/有数据时段 | 结论 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 7 | 700 | 5 | 99.3% | 253.342 | 289.991 | 268.4–307.6 | 485.482 | 550.745 | 0.232 | 9.6% | 5/7 | 稳定 |
| 2 | 7 | 701 | 1 | 99.9% | 233.089 | 295.297 | 268.9–345.4 | 485.350 | 548.755 | 0.402 | 9.6% | 6/7 | 稳定 |
| 4 | 7 | 703 | 1 | 99.9% | 245.208 | 290.417 | 271.7–313.0 | 485.479 | 553.618 | 0.719 | 9.5% | 7/7 | 稳定 |
| 8 | 7 | 728 | 0 | 100.0% | 249.972 | 296.657 | 262.5–364.9 | 486.757 | 558.207 | 1.303 | 9.4% | 6/7 | 稳定 |
| 16 | 7 | 783 | 1 | 99.9% | 227.969 | 282.350 | 272.4–288.6 | 482.082 | 535.171 | 2.409 | 9.4% | 6/7 | 吞吐最高，仍保持稳定 |

### TTS

| 并发 | 时段数 | 成功 | 失败 | 综合成功率 | 平均TTFT(ms) Mean | 平均TTFT(ms) P95 | P95范围 | 平均RTF Mean | 平均RTF P95 | 平均吞吐RPS | 平均质量值 | 有效/有数据时段 | 结论 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 7 | 700 | 0 | 100.0% | 304.801 | 353.529 | 340.6–367.1 | 0.350 | 0.421 | 0.466 | 0.350 | 7/7 | 稳定 |
| 2 | 7 | 700 | 0 | 100.0% | 298.220 | 340.107 | 319.0–362.7 | 0.348 | 0.420 | 0.868 | 0.348 | 7/7 | 稳定 |
| 4 | 7 | 705 | 223 | 76.0% | 298.545 | 333.976 | 326.1–349.3 | 0.348 | 0.418 | 0.911 | 0.348 | 7/7 | 服务端 Requests rate limit exceeded |
| 8 | 7 | 542 | 858 | 38.7% | 295.617 | 333.558 | 310.9–353.7 | 0.347 | 0.412 | 0.911 | 0.347 | 7/7 | 服务端 Requests rate limit exceeded |
| 16 | 7 | 277 | 1179 | 19.0% | 300.315 | 353.150 | 317.4–477.2 | 0.346 | 0.397 | 0.881 | 0.346 | 7/7 | 服务端 Requests rate limit exceeded |

### OMNI

| 并发 | 时段数 | 成功 | 失败 | 综合成功率 | 平均请求TTFT(ms) Mean | 平均请求TTFT(ms) P95 | P95范围 | 平均输入后TTFT(ms) Mean | 平均输入后TTFT(ms) P95 | 平均吞吐RPS | 平均质量值 | 有效/有数据时段 | 结论 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 7 | 657 | 143 | 82.1% | 3499.838 | 5638.484 | 5571.5–5730.9 | 338.916 | 448.711 | 0.191 | — | 5/7 | 15:00权限事件前稳定 |
| 2 | 7 | 600 | 200 | 75.0% | 3491.212 | 5646.603 | 5531.2–5823.3 | 327.212 | 455.216 | 0.343 | — | 5/6 | 15:00权限事件前稳定 |
| 4 | 7 | 600 | 200 | 75.0% | 3498.051 | 5666.237 | 5549.5–5795.1 | 334.051 | 509.315 | 0.620 | — | 5/6 | 15:00权限事件前稳定 |
| 8 | 7 | 600 | 224 | 72.8% | 3545.312 | 5803.110 | 5767.2–5846.5 | 346.912 | 497.661 | 0.986 | — | 5/6 | 高压临界，常见4次超时 |
| 16 | 7 | 552 | 616 | 47.3% | 3478.993 | 5641.526 | 5393.7–5814.2 | 342.462 | 483.777 | 0.973 | — | 5/6 | 明显超过稳定容量 |

## 三、分时分模型平均

| 日期 | 时段 | 模型 | 成功 | 失败 | 综合成功率 | 平均主指标Mean | 平均主指标P95 | 平均次指标Mean | 平均次指标P95 | 平均吞吐RPS | 平均质量值 | 客户端有效档 | 有指标档 |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-08-05 | 2100 | asr | 516 | 0 | 100.0% | 241.386 | 292.942 | 486.850 | 560.181 | 1.035 | 9.5% | 5 | 5 |
| 2026-08-05 | 2100 | tts | 417 | 327 | 56.0% | 297.720 | 337.578 | 0.352 | 0.419 | 0.806 | 0.352 | 5 | 5 |
| 2026-08-05 | 2100 | omni | 420 | 192 | 68.6% | 3507.434 | 5678.066 | 363.434 | 497.087 | 0.459 | — | 5 | 5 |
| 2026-08-06 | 0000 | asr | 517 | 6 | 98.9% | 250.282 | 285.718 | 484.977 | 546.480 | 1.020 | 9.8% | 5 | 5 |
| 2026-08-06 | 0000 | tts | 417 | 323 | 56.4% | 296.966 | 334.019 | 0.346 | 0.413 | 0.815 | 0.346 | 5 | 5 |
| 2026-08-06 | 0000 | omni | 512 | 52 | 90.8% | 3485.036 | 5673.249 | 307.208 | 431.013 | 0.661 | — | 5 | 5 |
| 2026-08-06 | 0300 | asr | 519 | 1 | 99.8% | 225.025 | 273.289 | 481.054 | 542.057 | 1.018 | 9.4% | 5 | 5 |
| 2026-08-06 | 0300 | tts | 416 | 324 | 56.2% | 295.852 | 334.954 | 0.346 | 0.408 | 0.812 | 0.346 | 5 | 5 |
| 2026-08-06 | 0300 | omni | 504 | 44 | 92.0% | 3487.245 | 5673.119 | 306.710 | 432.219 | 0.657 | — | 5 | 5 |
| 2026-08-06 | 0600 | asr | 516 | 0 | 100.0% | 221.505 | 270.667 | 480.311 | 535.945 | 1.037 | 9.5% | 5 | 5 |
| 2026-08-06 | 0600 | tts | 417 | 323 | 56.4% | 296.962 | 333.699 | 0.344 | 0.404 | 0.811 | 0.344 | 5 | 5 |
| 2026-08-06 | 0600 | omni | 504 | 60 | 89.4% | 3481.696 | 5611.318 | 314.311 | 443.742 | 0.648 | — | 5 | 5 |
| 2026-08-06 | 0900 | asr | 516 | 0 | 100.0% | 243.570 | 307.102 | 484.774 | 543.516 | 1.014 | 9.4% | 5 | 5 |
| 2026-08-06 | 0900 | tts | 414 | 326 | 55.9% | 307.892 | 376.567 | 0.351 | 0.421 | 0.794 | 0.351 | 5 | 5 |
| 2026-08-06 | 0900 | omni | 504 | 60 | 89.4% | 3521.156 | 5678.398 | 364.110 | 522.277 | 0.623 | — | 5 | 5 |
| 2026-08-06 | 1200 | asr | 516 | 0 | 100.0% | 252.055 | 302.432 | 490.152 | 555.577 | 0.994 | 9.5% | 1 | 5 |
| 2026-08-06 | 1200 | tts | 424 | 316 | 57.3% | 298.436 | 344.154 | 0.348 | 0.419 | 0.808 | 0.348 | 5 | 5 |
| 2026-08-06 | 1200 | omni | 508 | 24 | 95.5% | 3534.909 | 5774.396 | 369.386 | 541.535 | 0.704 | — | 0 | 5 |
| 2026-08-06 | 1500 | asr | 515 | 1 | 99.8% | 259.591 | 304.447 | 487.090 | 561.337 | 0.972 | 9.4% | 4 | 5 |
| 2026-08-06 | 1500 | tts | 419 | 321 | 56.6% | 302.669 | 339.078 | 0.349 | 0.412 | 0.806 | 0.349 | 5 | 5 |
| 2026-08-06 | 1500 | omni | 57 | 951 | 5.7% | 3492.894 | 5571.515 | 350.438 | 477.422 | 0.099 | — | 0 | 1 |

## 四、完整分时分并发性能数据

### ASR完整数据

| 日期 | 时段/阶段 | C | 成功 | 失败 | 成功率 | 尾字Mean | 尾字P95 | 首字Mean | 首字P95 | 确认首字P95 | 请求P95 | CER | RPS | Client valid |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| 2026-08-05 | 2100/scheduled | 1 | 100 | 0 | 100.0% | 282.537 | 307.606 | 492.575 | 587.555 | 4208.767 | 4932.698 | 9.6% | 0.233 | true |
| 2026-08-05 | 2100/scheduled | 2 | 100 | 0 | 100.0% | 233.377 | 295.962 | 490.795 | 571.497 | 4194.543 | 4769.373 | 9.5% | 0.408 | true |
| 2026-08-05 | 2100/scheduled | 4 | 100 | 0 | 100.0% | 243.459 | 306.354 | 484.409 | 546.921 | 4186.032 | 4834.527 | 9.5% | 0.735 | true |
| 2026-08-05 | 2100/scheduled | 8 | 104 | 0 | 100.0% | 223.161 | 274.573 | 479.143 | 556.073 | 4182.935 | 4786.357 | 9.4% | 1.331 | true |
| 2026-08-05 | 2100/scheduled | 16 | 112 | 0 | 100.0% | 224.393 | 280.213 | 487.329 | 538.861 | 4184.378 | 4759.368 | 9.3% | 2.472 | true |
| 2026-08-06 | 0000/scheduled | 1 | 100 | 5 | 95.2% | 275.905 | 276.948 | 484.058 | 556.178 | 4189.125 | 4935.599 | 10.1% | 0.217 | true |
| 2026-08-06 | 0000/scheduled | 2 | 101 | 1 | 99.0% | 231.206 | 284.741 | 481.227 | 518.204 | 4189.741 | 4783.674 | 10.2% | 0.377 | true |
| 2026-08-06 | 0000/scheduled | 4 | 100 | 0 | 100.0% | 271.583 | 293.579 | 481.958 | 537.919 | 4191.575 | 5149.705 | 9.5% | 0.724 | true |
| 2026-08-06 | 0000/scheduled | 8 | 104 | 0 | 100.0% | 241.051 | 285.169 | 486.941 | 536.856 | 4183.664 | 4860.130 | 9.7% | 1.312 | true |
| 2026-08-06 | 0000/scheduled | 16 | 112 | 0 | 100.0% | 231.664 | 288.153 | 490.703 | 583.245 | 4195.157 | 4766.265 | 9.4% | 2.467 | true |
| 2026-08-06 | 0300/scheduled | 1 | 100 | 0 | 100.0% | 220.649 | 268.445 | 476.991 | 527.144 | 4185.630 | 4760.122 | 9.4% | 0.236 | true |
| 2026-08-06 | 0300/scheduled | 2 | 100 | 0 | 100.0% | 232.415 | 278.594 | 490.922 | 568.954 | 4179.512 | 4847.300 | 9.4% | 0.408 | true |
| 2026-08-06 | 0300/scheduled | 4 | 103 | 1 | 99.0% | 220.264 | 272.069 | 476.272 | 553.179 | 4160.689 | 4747.773 | 9.4% | 0.650 | true |
| 2026-08-06 | 0300/scheduled | 8 | 104 | 0 | 100.0% | 227.064 | 271.700 | 482.189 | 539.245 | 4185.006 | 4803.302 | 9.2% | 1.329 | true |
| 2026-08-06 | 0300/scheduled | 16 | 112 | 0 | 100.0% | 224.733 | 275.636 | 478.894 | 521.764 | 4190.833 | 4754.108 | 9.7% | 2.465 | true |
| 2026-08-06 | 0600/scheduled | 1 | 100 | 0 | 100.0% | 225.222 | 277.930 | 477.702 | 508.840 | 4186.890 | 4756.255 | 9.5% | 0.236 | true |
| 2026-08-06 | 0600/scheduled | 2 | 100 | 0 | 100.0% | 172.474 | 268.857 | 478.028 | 545.554 | 4185.961 | 4792.934 | 9.7% | 0.409 | true |
| 2026-08-06 | 0600/scheduled | 4 | 100 | 0 | 100.0% | 271.162 | 271.698 | 479.634 | 566.338 | 4198.409 | 5117.452 | 9.5% | 0.735 | true |
| 2026-08-06 | 0600/scheduled | 8 | 104 | 0 | 100.0% | 216.938 | 262.496 | 490.478 | 549.929 | 4185.126 | 4756.099 | 9.4% | 1.331 | true |
| 2026-08-06 | 0600/scheduled | 16 | 112 | 0 | 100.0% | 221.727 | 272.354 | 475.712 | 509.066 | 4191.661 | 4742.722 | 9.4% | 2.475 | true |
| 2026-08-06 | 0900/scheduled | 1 | 100 | 0 | 100.0% | 234.540 | 298.387 | 476.995 | 529.936 | 4233.515 | 4869.762 | 9.3% | 0.235 | true |
| 2026-08-06 | 0900/scheduled | 2 | 100 | 0 | 100.0% | 243.838 | 303.390 | 487.831 | 539.753 | 4192.679 | 4918.352 | 9.5% | 0.406 | true |
| 2026-08-06 | 0900/scheduled | 4 | 100 | 0 | 100.0% | 223.829 | 283.778 | 494.171 | 580.453 | 4182.109 | 4768.920 | 9.5% | 0.734 | true |
| 2026-08-06 | 0900/scheduled | 8 | 104 | 0 | 100.0% | 292.753 | 364.862 | 486.192 | 562.881 | 4187.306 | 4899.482 | 9.3% | 1.239 | true |
| 2026-08-06 | 0900/scheduled | 16 | 112 | 0 | 100.0% | 222.892 | 285.095 | 478.682 | 504.556 | 4185.515 | 4750.165 | 9.5% | 2.458 | true |
| 2026-08-06 | 1200/scheduled | 1 | 100 | 0 | 100.0% | 269.453 | 298.526 | 491.257 | 561.396 | 4208.370 | 4940.250 | 9.5% | 0.232 | false |
| 2026-08-06 | 1200/scheduled | 2 | 100 | 0 | 100.0% | 264.321 | 345.358 | 488.595 | 560.375 | 4238.462 | 4802.485 | 9.8% | 0.402 | false |
| 2026-08-06 | 1200/scheduled | 4 | 100 | 0 | 100.0% | 249.774 | 292.398 | 498.080 | 564.143 | 4200.338 | 4932.073 | 9.6% | 0.722 | true |
| 2026-08-06 | 1200/scheduled | 8 | 104 | 0 | 100.0% | 233.652 | 289.461 | 489.304 | 568.817 | 4185.046 | 4763.083 | 9.4% | 1.307 | false |
| 2026-08-06 | 1200/scheduled | 16 | 112 | 0 | 100.0% | 243.074 | 286.415 | 483.525 | 523.157 | 4195.992 | 4740.629 | 9.4% | 2.309 | false |
| 2026-08-06 | 1500/scheduled | 1 | 100 | 0 | 100.0% | 265.089 | 302.095 | 498.793 | 584.166 | 4191.615 | 4903.045 | 9.4% | 0.232 | false |
| 2026-08-06 | 1500/scheduled | 2 | 100 | 0 | 100.0% | 253.995 | 290.177 | 480.052 | 536.950 | 4189.503 | 4886.833 | 9.4% | 0.403 | true |
| 2026-08-06 | 1500/scheduled | 4 | 100 | 0 | 100.0% | 236.388 | 313.040 | 483.826 | 526.372 | 4195.274 | 4794.643 | 9.5% | 0.734 | true |
| 2026-08-06 | 1500/scheduled | 8 | 104 | 0 | 100.0% | 315.183 | 328.340 | 493.049 | 593.647 | 4233.381 | 5085.656 | 9.2% | 1.275 | true |
| 2026-08-06 | 1500/scheduled | 16 | 111 | 1 | 99.1% | 227.298 | 288.585 | 479.731 | 565.549 | 4223.887 | 4777.607 | 9.4% | 2.214 | true |
| 2026-08-05 | startup/startup_full | 1 | 100 | 0 | 100.0% | 289.699 | 320.787 | 496.089 | 630.060 | 4207.370 | 4917.232 | 9.6% | 0.231 | true |
| 2026-08-05 | startup/startup_full | 2 | 100 | 0 | 100.0% | 233.126 | 304.894 | 485.058 | 548.913 | 4213.630 | 4799.931 | 9.4% | 0.407 | true |
| 2026-08-05 | startup/startup_full | 4 | 100 | 0 | 100.0% | 249.296 | 316.543 | 495.540 | 562.254 | 4181.041 | 4756.777 | 9.5% | 0.718 | true |
| 2026-08-05 | startup/startup_full | 8 | 104 | 0 | 100.0% | 239.385 | 309.806 | 490.800 | 551.644 | 4195.805 | 4837.558 | 9.3% | 1.323 | true |
| 2026-08-05 | startup/startup_full | 16 | 112 | 0 | 100.0% | 232.410 | 288.048 | 491.634 | 544.855 | 4197.717 | 4780.362 | 9.3% | 2.429 | true |

### TTS完整数据

| 日期 | 时段/阶段 | C | 成功 | 失败 | 成功率 | TTFT Mean | TTFT P95 | 请求P95 | RTF Mean | RTF P95 | 音频时长Mean | RPS | Client valid |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| 2026-08-05 | 2100/scheduled | 1 | 100 | 0 | 100.0% | 304.505 | 348.660 | 1289.048 | 0.355 | 0.434 | 2737.600 | 0.471 | true |
| 2026-08-05 | 2100/scheduled | 2 | 100 | 0 | 100.0% | 292.895 | 319.040 | 1368.033 | 0.347 | 0.420 | 2772.000 | 0.872 | true |
| 2026-08-05 | 2100/scheduled | 4 | 102 | 34 | 75.0% | 298.147 | 344.725 | 1284.195 | 0.352 | 0.417 | 2716.863 | 0.902 | true |
| 2026-08-05 | 2100/scheduled | 8 | 75 | 125 | 37.5% | 295.443 | 337.013 | 1352.804 | 0.347 | 0.406 | 2859.733 | 0.890 | true |
| 2026-08-05 | 2100/scheduled | 16 | 40 | 168 | 19.2% | 297.608 | 338.454 | 1414.577 | 0.356 | 0.418 | 2710.000 | 0.895 | true |
| 2026-08-06 | 0000/scheduled | 1 | 100 | 0 | 100.0% | 301.606 | 348.339 | 1292.423 | 0.349 | 0.428 | 2767.200 | 0.469 | true |
| 2026-08-06 | 0000/scheduled | 2 | 100 | 0 | 100.0% | 300.165 | 342.419 | 1278.181 | 0.346 | 0.407 | 2739.200 | 0.882 | true |
| 2026-08-06 | 0000/scheduled | 4 | 100 | 32 | 75.8% | 296.847 | 326.528 | 1274.262 | 0.346 | 0.408 | 2748.800 | 0.919 | true |
| 2026-08-06 | 0000/scheduled | 8 | 78 | 122 | 39.0% | 294.808 | 330.201 | 1295.895 | 0.342 | 0.398 | 2870.769 | 0.929 | true |
| 2026-08-06 | 0000/scheduled | 16 | 39 | 169 | 18.8% | 291.404 | 322.610 | 1361.180 | 0.345 | 0.423 | 2836.923 | 0.876 | true |
| 2026-08-06 | 0300/scheduled | 1 | 100 | 0 | 100.0% | 305.559 | 367.125 | 1369.349 | 0.350 | 0.416 | 2816.000 | 0.466 | true |
| 2026-08-06 | 0300/scheduled | 2 | 100 | 0 | 100.0% | 297.051 | 353.215 | 1347.831 | 0.350 | 0.418 | 2748.800 | 0.864 | true |
| 2026-08-06 | 0300/scheduled | 4 | 101 | 31 | 76.5% | 295.056 | 326.101 | 1361.124 | 0.345 | 0.406 | 2763.564 | 0.931 | true |
| 2026-08-06 | 0300/scheduled | 8 | 75 | 125 | 37.5% | 292.154 | 310.949 | 1281.208 | 0.346 | 0.427 | 2744.533 | 0.901 | true |
| 2026-08-06 | 0300/scheduled | 16 | 40 | 168 | 19.2% | 289.439 | 317.379 | 1305.230 | 0.336 | 0.371 | 2936.000 | 0.896 | true |
| 2026-08-06 | 0600/scheduled | 1 | 100 | 0 | 100.0% | 297.332 | 340.606 | 1300.652 | 0.347 | 0.404 | 2764.000 | 0.473 | true |
| 2026-08-06 | 0600/scheduled | 2 | 100 | 0 | 100.0% | 295.751 | 334.271 | 1295.479 | 0.346 | 0.417 | 2758.400 | 0.878 | true |
| 2026-08-06 | 0600/scheduled | 4 | 100 | 32 | 75.8% | 297.197 | 330.731 | 1426.532 | 0.348 | 0.425 | 2761.600 | 0.906 | true |
| 2026-08-06 | 0600/scheduled | 8 | 77 | 123 | 38.5% | 290.835 | 328.296 | 1374.686 | 0.339 | 0.396 | 2981.818 | 0.897 | true |
| 2026-08-06 | 0600/scheduled | 16 | 40 | 168 | 19.2% | 303.696 | 334.591 | 1294.338 | 0.342 | 0.380 | 2806.000 | 0.898 | true |
| 2026-08-06 | 0900/scheduled | 1 | 100 | 0 | 100.0% | 313.222 | 356.781 | 1334.199 | 0.352 | 0.437 | 2816.800 | 0.461 | true |
| 2026-08-06 | 0900/scheduled | 2 | 100 | 0 | 100.0% | 305.015 | 362.742 | 1401.890 | 0.350 | 0.426 | 2795.200 | 0.853 | true |
| 2026-08-06 | 0900/scheduled | 4 | 100 | 32 | 75.8% | 297.507 | 332.456 | 1318.435 | 0.343 | 0.407 | 2904.800 | 0.891 | true |
| 2026-08-06 | 0900/scheduled | 8 | 75 | 125 | 37.5% | 301.704 | 353.682 | 1330.816 | 0.349 | 0.410 | 2800.000 | 0.893 | true |
| 2026-08-06 | 0900/scheduled | 16 | 39 | 169 | 18.8% | 322.011 | 477.176 | 1288.161 | 0.359 | 0.427 | 2699.487 | 0.873 | true |
| 2026-08-06 | 1200/scheduled | 1 | 100 | 0 | 100.0% | 304.718 | 359.483 | 1489.472 | 0.349 | 0.413 | 2833.600 | 0.460 | true |
| 2026-08-06 | 1200/scheduled | 2 | 100 | 0 | 100.0% | 299.095 | 336.241 | 1345.226 | 0.348 | 0.448 | 2800.800 | 0.860 | true |
| 2026-08-06 | 1200/scheduled | 4 | 100 | 32 | 75.8% | 292.211 | 327.983 | 1311.532 | 0.346 | 0.418 | 2784.800 | 0.895 | true |
| 2026-08-06 | 1200/scheduled | 8 | 84 | 116 | 42.0% | 297.679 | 341.149 | 1310.316 | 0.352 | 0.434 | 2783.810 | 0.963 | true |
| 2026-08-06 | 1200/scheduled | 16 | 40 | 168 | 19.2% | 298.477 | 355.915 | 1317.573 | 0.343 | 0.381 | 2810.000 | 0.863 | true |
| 2026-08-06 | 1500/scheduled | 1 | 100 | 0 | 100.0% | 306.666 | 353.711 | 1376.838 | 0.349 | 0.416 | 2780.000 | 0.463 | true |
| 2026-08-06 | 1500/scheduled | 2 | 100 | 0 | 100.0% | 297.565 | 332.824 | 1354.784 | 0.345 | 0.404 | 2802.400 | 0.864 | true |
| 2026-08-06 | 1500/scheduled | 4 | 102 | 30 | 77.3% | 312.850 | 349.308 | 1367.326 | 0.355 | 0.443 | 2706.667 | 0.932 | true |
| 2026-08-06 | 1500/scheduled | 8 | 78 | 122 | 39.0% | 296.697 | 333.619 | 1333.614 | 0.351 | 0.415 | 2756.923 | 0.907 | true |
| 2026-08-06 | 1500/scheduled | 16 | 39 | 169 | 18.8% | 299.568 | 325.927 | 1310.872 | 0.344 | 0.381 | 2765.128 | 0.865 | true |
| 2026-08-05 | startup/startup_full | 1 | 100 | 0 | 100.0% | 305.015 | 377.143 | 1311.948 | 0.352 | 0.431 | 2783.200 | 0.466 | true |
| 2026-08-05 | startup/startup_full | 2 | 100 | 0 | 100.0% | 303.009 | 357.376 | 1360.508 | 0.352 | 0.430 | 2744.800 | 0.871 | true |
| 2026-08-05 | startup/startup_full | 4 | 102 | 34 | 75.0% | 298.762 | 333.702 | 1345.835 | 0.352 | 0.438 | 2768.627 | 0.887 | true |
| 2026-08-05 | startup/startup_full | 8 | 76 | 124 | 38.0% | 322.368 | 427.308 | 1303.311 | 0.358 | 0.445 | 2741.053 | 0.867 | true |
| 2026-08-05 | startup/startup_full | 16 | 40 | 168 | 19.2% | 331.017 | 412.525 | 1245.438 | 0.358 | 0.415 | 2628.000 | 0.890 | true |

### Omni完整数据

| 日期 | 时段/阶段 | C | 成功 | 失败 | 成功率 | 请求TTFT Mean | 请求TTFT P95 | 输入后TTFT Mean | 输入后TTFT P95 | 状态P95 | 超时率 | RPS | Client valid |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| 2026-08-05 | 2100/scheduled | 1 | 100 | 0 | 100.0% | 3510.237 | 5664.695 | 346.237 | 457.278 | 472.174 | 0.0% | 0.206 | true |
| 2026-08-05 | 2100/scheduled | 2 | 100 | 0 | 100.0% | 3501.695 | 5674.661 | 337.695 | 500.585 | 542.683 | 0.0% | 0.343 | true |
| 2026-08-05 | 2100/scheduled | 4 | 100 | 0 | 100.0% | 3516.234 | 5659.555 | 352.234 | 501.719 | 501.736 | 0.0% | 0.624 | true |
| 2026-08-05 | 2100/scheduled | 8 | 100 | 4 | 96.2% | 3605.336 | 5824.064 | 385.336 | 526.512 | 526.545 | 3.8% | 0.984 | true |
| 2026-08-05 | 2100/scheduled | 16 | 20 | 188 | 9.6% | 3403.667 | 5567.357 | 395.667 | 499.340 | 508.205 | 90.4% | 0.139 | true |
| 2026-08-06 | 0000/scheduled | 1 | 100 | 0 | 100.0% | 3480.679 | 5603.342 | 316.679 | 434.930 | 434.975 | 0.0% | 0.207 | true |
| 2026-08-06 | 0000/scheduled | 2 | 100 | 0 | 100.0% | 3474.902 | 5627.839 | 310.902 | 426.985 | 427.055 | 0.0% | 0.344 | true |
| 2026-08-06 | 0000/scheduled | 4 | 100 | 0 | 100.0% | 3452.585 | 5698.266 | 288.585 | 376.503 | 376.557 | 0.0% | 0.631 | true |
| 2026-08-06 | 0000/scheduled | 8 | 100 | 4 | 96.2% | 3477.140 | 5784.333 | 297.140 | 426.685 | 449.962 | 3.8% | 1.012 | true |
| 2026-08-06 | 0000/scheduled | 16 | 112 | 48 | 70.0% | 3539.876 | 5652.467 | 322.733 | 489.960 | 505.977 | 30.0% | 1.111 | true |
| 2026-08-06 | 0300/scheduled | 1 | 100 | 0 | 100.0% | 3459.578 | 5602.654 | 295.578 | 413.103 | 416.858 | 0.0% | 0.208 | true |
| 2026-08-06 | 0300/scheduled | 2 | 100 | 0 | 100.0% | 3471.085 | 5641.527 | 307.085 | 426.650 | 430.119 | 0.0% | 0.343 | true |
| 2026-08-06 | 0300/scheduled | 4 | 100 | 0 | 100.0% | 3451.272 | 5549.456 | 287.272 | 394.207 | 394.253 | 0.0% | 0.630 | true |
| 2026-08-06 | 0300/scheduled | 8 | 100 | 4 | 96.2% | 3558.838 | 5816.235 | 321.238 | 471.102 | 471.160 | 3.8% | 0.997 | true |
| 2026-08-06 | 0300/scheduled | 16 | 104 | 40 | 72.2% | 3495.455 | 5755.725 | 322.379 | 456.034 | 465.494 | 27.8% | 1.105 | true |
| 2026-08-06 | 0600/scheduled | 1 | 100 | 0 | 100.0% | 3468.944 | 5730.925 | 304.944 | 411.016 | 414.239 | 0.0% | 0.208 | true |
| 2026-08-06 | 0600/scheduled | 2 | 100 | 0 | 100.0% | 3472.153 | 5581.100 | 308.153 | 440.206 | 440.269 | 0.0% | 0.345 | true |
| 2026-08-06 | 0600/scheduled | 4 | 100 | 0 | 100.0% | 3476.563 | 5583.660 | 312.563 | 437.183 | 437.244 | 0.0% | 0.627 | true |
| 2026-08-06 | 0600/scheduled | 8 | 100 | 4 | 96.2% | 3518.462 | 5767.206 | 310.462 | 408.726 | 428.049 | 3.8% | 1.010 | true |
| 2026-08-06 | 0600/scheduled | 16 | 104 | 56 | 65.0% | 3472.357 | 5393.699 | 335.434 | 521.578 | 544.078 | 35.0% | 1.051 | true |
| 2026-08-06 | 0900/scheduled | 1 | 100 | 0 | 100.0% | 3567.845 | 5637.165 | 403.845 | 471.537 | 474.427 | 0.0% | 0.203 | true |
| 2026-08-06 | 0900/scheduled | 2 | 100 | 0 | 100.0% | 3472.175 | 5531.237 | 308.175 | 456.506 | 486.967 | 0.0% | 0.344 | true |
| 2026-08-06 | 0900/scheduled | 4 | 100 | 0 | 100.0% | 3497.673 | 5711.364 | 333.673 | 568.159 | 590.087 | 0.0% | 0.627 | true |
| 2026-08-06 | 0900/scheduled | 8 | 100 | 4 | 96.2% | 3599.714 | 5846.490 | 435.714 | 644.807 | 656.303 | 3.8% | 0.923 | true |
| 2026-08-06 | 0900/scheduled | 16 | 104 | 56 | 65.0% | 3468.372 | 5665.734 | 339.141 | 470.373 | 481.474 | 35.0% | 1.018 | true |
| 2026-08-06 | 1200/scheduled | 1 | 100 | 0 | 100.0% | 3518.691 | 5659.091 | 354.691 | 475.688 | 501.426 | 0.0% | 0.204 | false |
| 2026-08-06 | 1200/scheduled | 2 | 100 | 0 | 100.0% | 3555.264 | 5823.255 | 391.264 | 480.363 | 482.089 | 0.0% | 0.337 | false |
| 2026-08-06 | 1200/scheduled | 4 | 100 | 0 | 100.0% | 3593.975 | 5795.122 | 429.975 | 778.116 | 790.912 | 0.0% | 0.579 | false |
| 2026-08-06 | 1200/scheduled | 8 | 100 | 4 | 96.2% | 3512.383 | 5780.334 | 331.583 | 508.131 | 510.607 | 3.8% | 0.988 | false |
| 2026-08-06 | 1200/scheduled | 16 | 108 | 20 | 84.4% | 3494.232 | 5814.177 | 339.418 | 465.377 | 512.184 | 15.6% | 1.413 | false |
| 2026-08-06 | 1500/scheduled | 1 | 57 | 143 | 28.5% | 3492.894 | 5571.515 | 350.438 | 477.422 | 477.451 | 0.0% | 0.099 | false |
| 2026-08-06 | 1500/scheduled | 2 | 0 | 200 | 0.0% | — | — | — | — | — | 0.0% | — | N/A |
| 2026-08-06 | 1500/scheduled | 4 | 0 | 200 | 0.0% | — | — | — | — | — | 0.0% | — | N/A |
| 2026-08-06 | 1500/scheduled | 8 | 0 | 200 | 0.0% | — | — | — | — | — | 0.0% | — | N/A |
| 2026-08-06 | 1500/scheduled | 16 | 0 | 208 | 0.0% | — | — | — | — | — | 0.0% | — | N/A |
| 2026-08-05 | startup/startup_full | 1 | 100 | 0 | 100.0% | 3558.345 | 5696.868 | 394.345 | 633.012 | 687.119 | 0.0% | 0.200 | true |
| 2026-08-05 | startup/startup_full | 2 | 100 | 0 | 100.0% | 3528.465 | 5735.423 | 364.465 | 486.347 | 504.009 | 0.0% | 0.337 | true |
| 2026-08-05 | startup/startup_full | 4 | 100 | 0 | 100.0% | 3548.659 | 5684.274 | 384.659 | 508.999 | 528.899 | 0.0% | 0.616 | true |
| 2026-08-05 | startup/startup_full | 8 | 100 | 4 | 96.2% | 3645.737 | 6011.026 | 408.937 | 603.255 | 629.959 | 3.8% | 0.970 | true |
| 2026-08-05 | startup/startup_full | 16 | 8 | 200 | 3.8% | 3704.245 | 5391.918 | 414.245 | 547.728 | 547.771 | 96.2% | 0.058 | true |

## 五、异常汇总

| 日期 | 时段 | 阶段 | 模型 | C | 错误阶段 | 错误代码 | 次数 | 消息 |
|---|---|---|---|---:|---|---|---:|---|
| 2026-08-05 | startup | startup_full | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-05 | startup | startup_full | omni | 16 | timeout | timeout | 200 | timeout |
| 2026-08-05 | startup | startup_full | tts | 4 | internal | ConnectionClosedError | 34 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-05 | startup | startup_full | tts | 8 | internal | ConnectionClosedError | 124 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-05 | startup | startup_full | tts | 16 | internal | ConnectionClosedError | 168 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-05 | 2100 | scheduled | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-05 | 2100 | scheduled | omni | 16 | timeout | timeout | 188 | timeout |
| 2026-08-05 | 2100 | scheduled | tts | 4 | internal | ConnectionClosedError | 34 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-05 | 2100 | scheduled | tts | 8 | internal | ConnectionClosedError | 125 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-05 | 2100 | scheduled | tts | 16 | internal | ConnectionClosedError | 168 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0000 | scheduled | asr | 1 | internal | ConnectionResetError | 5 | timeout |
| 2026-08-06 | 0000 | scheduled | asr | 2 | internal | ConnectionClosedError | 1 | no close frame received or sent |
| 2026-08-06 | 0000 | scheduled | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-06 | 0000 | scheduled | omni | 16 | timeout | timeout | 48 | timeout |
| 2026-08-06 | 0000 | scheduled | tts | 4 | internal | ConnectionClosedError | 32 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0000 | scheduled | tts | 8 | internal | ConnectionClosedError | 122 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0000 | scheduled | tts | 16 | internal | ConnectionClosedError | 169 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0300 | scheduled | asr | 4 | internal | ConnectionClosedError | 1 | no close frame received or sent |
| 2026-08-06 | 0300 | scheduled | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-06 | 0300 | scheduled | omni | 16 | timeout | timeout | 40 | timeout |
| 2026-08-06 | 0300 | scheduled | tts | 4 | internal | ConnectionClosedError | 31 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0300 | scheduled | tts | 8 | internal | ConnectionClosedError | 125 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0300 | scheduled | tts | 16 | internal | ConnectionClosedError | 168 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0600 | scheduled | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-06 | 0600 | scheduled | omni | 16 | timeout | timeout | 56 | timeout |
| 2026-08-06 | 0600 | scheduled | tts | 4 | internal | ConnectionClosedError | 32 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0600 | scheduled | tts | 8 | internal | ConnectionClosedError | 123 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0600 | scheduled | tts | 16 | internal | ConnectionClosedError | 168 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0900 | scheduled | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-06 | 0900 | scheduled | omni | 16 | timeout | timeout | 56 | timeout |
| 2026-08-06 | 0900 | scheduled | tts | 4 | internal | ConnectionClosedError | 32 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0900 | scheduled | tts | 8 | internal | ConnectionClosedError | 125 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 0900 | scheduled | tts | 16 | internal | ConnectionClosedError | 169 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 1200 | scheduled | omni | 8 | timeout | timeout | 4 | timeout |
| 2026-08-06 | 1200 | scheduled | omni | 16 | timeout | timeout | 20 | timeout |
| 2026-08-06 | 1200 | scheduled | tts | 4 | internal | ConnectionClosedError | 32 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 1200 | scheduled | tts | 8 | internal | ConnectionClosedError | 116 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 1200 | scheduled | tts | 16 | internal | ConnectionClosedError | 168 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 1500 | scheduled | asr | 16 | internal | ConnectionResetError | 1 | timeout |
| 2026-08-06 | 1500 | scheduled | omni | 1 | internal | ConnectionClosedError | 143 | received 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model.; then sent 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model. |
| 2026-08-06 | 1500 | scheduled | omni | 2 | internal | ConnectionClosedError | 200 | received 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model.; then sent 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model. |
| 2026-08-06 | 1500 | scheduled | omni | 4 | internal | ConnectionClosedError | 200 | received 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model.; then sent 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model. |
| 2026-08-06 | 1500 | scheduled | omni | 8 | internal | ConnectionClosedError | 200 | received 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model.; then sent 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model. |
| 2026-08-06 | 1500 | scheduled | omni | 16 | internal | ConnectionClosedError | 208 | received 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model.; then sent 1007 (invalid frame payload data) Access to model denied. Please make sure you are eligible for using the model. |
| 2026-08-06 | 1500 | scheduled | tts | 4 | internal | ConnectionClosedError | 30 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 1500 | scheduled | tts | 8 | internal | ConnectionClosedError | 122 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |
| 2026-08-06 | 1500 | scheduled | tts | 16 | internal | ConnectionClosedError | 169 | received 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later.; then sent 1007 (invalid frame payload data) Requests rate limit exceeded, please try again later. |

## 六、指标口径与限制

- ASR尾字指标采用audio-end origin，是音频结束到最终识别结果的时间。
- 延迟P95仅基于成功请求；在TTS高并发、Omni C16及15:00权限异常下存在明显幸存者偏差。
- `client_valid=false` 表示客户端发送漂移或并发启动偏差超过阈值，数据保留但延迟可信度降低。
- `load_evidence=none`，本报告只描述不同时段观测结果，不声称已测得真实服务端CPU/GPU负载。
- Omni数据集未提供准确率标签，因此不输出Omni accuracy。
