# Voice Benchmark Daily Report - 2026-08-05

> Server-side load evidence is unavailable. Time-slot labels are expectations, not measured cluster load.
> Rate limits, timeouts, request failures, frame drift, and start skew are retained as observations and do not stop the campaign.

| Slot | Task | C | Metric | Mean | P95 | Errors | Client valid |
|---|---|---:|---|---:|---:|---:|:---:|
| 2100 | asr | 1 | tail_latency_ms (audio-end origin) | 282.537 | 307.606 | 0.00% | True |
| 2100 | asr | 1 | ttft_ms | 492.575 | 587.555 | 0.00% | True |
| 2100 | asr | 2 | tail_latency_ms (audio-end origin) | 233.377 | 295.962 | 0.00% | True |
| 2100 | asr | 2 | ttft_ms | 490.795 | 571.497 | 0.00% | True |
| 2100 | asr | 4 | tail_latency_ms (audio-end origin) | 243.459 | 306.354 | 0.00% | True |
| 2100 | asr | 4 | ttft_ms | 484.409 | 546.921 | 0.00% | True |
| 2100 | asr | 8 | tail_latency_ms (audio-end origin) | 223.161 | 274.573 | 0.00% | True |
| 2100 | asr | 8 | ttft_ms | 479.143 | 556.073 | 0.00% | True |
| 2100 | asr | 16 | tail_latency_ms (audio-end origin) | 224.393 | 280.213 | 0.00% | True |
| 2100 | asr | 16 | ttft_ms | 487.329 | 538.861 | 0.00% | True |
| 2100 | omni | 1 | state_latency_ms | 350.055 | 472.174 | 0.00% | True |
| 2100 | omni | 1 | ttft_ms | 3510.237 | 5664.695 | 0.00% | True |
| 2100 | omni | 2 | state_latency_ms | 344.469 | 542.683 | 0.00% | True |
| 2100 | omni | 2 | ttft_ms | 3501.695 | 5674.661 | 0.00% | True |
| 2100 | omni | 4 | state_latency_ms | 355.903 | 501.736 | 0.00% | True |
| 2100 | omni | 4 | ttft_ms | 3516.234 | 5659.555 | 0.00% | True |
| 2100 | omni | 8 | state_latency_ms | 390.100 | 526.545 | 3.85% | True |
| 2100 | omni | 8 | ttft_ms | 3605.336 | 5824.064 | 3.85% | True |
| 2100 | omni | 16 | state_latency_ms | 407.138 | 508.205 | 90.38% | True |
| 2100 | omni | 16 | ttft_ms | 3403.667 | 5567.357 | 90.38% | True |
| 2100 | tts | 1 | rtf | 0.355 | 0.434 | 0.00% | True |
| 2100 | tts | 1 | ttft_ms | 304.505 | 348.660 | 0.00% | True |
| 2100 | tts | 2 | rtf | 0.347 | 0.420 | 0.00% | True |
| 2100 | tts | 2 | ttft_ms | 292.895 | 319.040 | 0.00% | True |
| 2100 | tts | 4 | rtf | 0.352 | 0.417 | 25.00% | True |
| 2100 | tts | 4 | ttft_ms | 298.147 | 344.725 | 25.00% | True |
| 2100 | tts | 8 | rtf | 0.347 | 0.406 | 62.50% | True |
| 2100 | tts | 8 | ttft_ms | 295.443 | 337.013 | 62.50% | True |
| 2100 | tts | 16 | rtf | 0.356 | 0.418 | 80.77% | True |
| 2100 | tts | 16 | ttft_ms | 297.608 | 338.454 | 80.77% | True |
| startup | asr | 1 | tail_latency_ms (audio-end origin) | 289.699 | 320.787 | 0.00% | True |
| startup | asr | 1 | ttft_ms | 496.089 | 630.060 | 0.00% | True |
| startup | asr | 2 | tail_latency_ms (audio-end origin) | 233.126 | 304.894 | 0.00% | True |
| startup | asr | 2 | ttft_ms | 485.058 | 548.913 | 0.00% | True |
| startup | asr | 4 | tail_latency_ms (audio-end origin) | 249.296 | 316.543 | 0.00% | True |
| startup | asr | 4 | ttft_ms | 495.540 | 562.254 | 0.00% | True |
| startup | asr | 8 | tail_latency_ms (audio-end origin) | 239.385 | 309.806 | 0.00% | True |
| startup | asr | 8 | ttft_ms | 490.800 | 551.644 | 0.00% | True |
| startup | asr | 16 | tail_latency_ms (audio-end origin) | 232.410 | 288.048 | 0.00% | True |
| startup | asr | 16 | ttft_ms | 491.634 | 544.855 | 0.00% | True |
| startup | omni | 1 | state_latency_ms | 398.095 | 687.119 | 0.00% | True |
| startup | omni | 1 | ttft_ms | 3558.345 | 5696.868 | 0.00% | True |
| startup | omni | 2 | state_latency_ms | 367.589 | 504.009 | 0.00% | True |
| startup | omni | 2 | ttft_ms | 3528.465 | 5735.423 | 0.00% | True |
| startup | omni | 4 | state_latency_ms | 388.572 | 528.899 | 0.00% | True |
| startup | omni | 4 | ttft_ms | 3548.659 | 5684.274 | 0.00% | True |
| startup | omni | 8 | state_latency_ms | 415.686 | 629.959 | 3.85% | True |
| startup | omni | 8 | ttft_ms | 3645.737 | 6011.026 | 3.85% | True |
| startup | omni | 16 | state_latency_ms | 419.754 | 547.771 | 96.15% | True |
| startup | omni | 16 | ttft_ms | 3704.245 | 5391.918 | 96.15% | True |
| startup | tts | 1 | rtf | 0.352 | 0.431 | 0.00% | True |
| startup | tts | 1 | ttft_ms | 305.015 | 377.143 | 0.00% | True |
| startup | tts | 2 | rtf | 0.352 | 0.430 | 0.00% | True |
| startup | tts | 2 | ttft_ms | 303.009 | 357.376 | 0.00% | True |
| startup | tts | 4 | rtf | 0.352 | 0.438 | 25.00% | True |
| startup | tts | 4 | ttft_ms | 298.762 | 333.702 | 25.00% | True |
| startup | tts | 8 | rtf | 0.358 | 0.445 | 62.00% | True |
| startup | tts | 8 | ttft_ms | 322.368 | 427.308 | 62.00% | True |
| startup | tts | 16 | rtf | 0.358 | 0.415 | 80.77% | True |
| startup | tts | 16 | ttft_ms | 331.017 | 412.525 | 80.77% | True |
