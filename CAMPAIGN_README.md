# Voice Bench 单日 Campaign

## 1. 安装

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. 准备数据

原始 ZIP 保持不变，导入后生成 ASR 100、TTS 100、Omni 100 条：

```powershell
.venv\Scripts\python.exe -m voice_bench.campaign prepare-data --plan campaign.yaml
.venv\Scripts\python.exe -m voice_bench validate-corpus --manifest datasets\audio_latency_eval\manifest.jsonl
```

ASR 保持原始音频，报告中的 `tail_latency_ms` 标为 `audio-end origin`。Omni 没有权威标签，因此只测性能，不输出准确率。

## 3. 设置凭证

不要在 YAML、脚本或命令行中保存凭证。暴露过的 Key 必须先撤销并更换：

```powershell
$env:DASHSCOPE_API_KEY = "<新API Key>"
$env:DASHSCOPE_WORKSPACE_ID = "<Workspace ID>"
```

## 4. 启动

```powershell
.\start_campaign.ps1
```

程序先执行三个 smoke 和一轮完整扫描，随后运行 24 小时。计划时刻为 00、03、06、09、12、15、18、21 点。

限流、超时、请求失败、`frame drift` 和 `start skew` 都作为被测性能现象记录，不会中断长时间 campaign。只有配置或凭证缺失、数据损坏、子进程崩溃、输出无法解析等基础设施错误才会终止，并在 `results` 下写入 `fatal_error.json`。

所有异常会保留在原始 `summary.csv`、`requests.csv`，并汇总到 `orchestration.json`/`slot_metadata.json` 的 `observations`。`client_valid=false` 表示客户端计时质量不足，限流和超时表示该并发下的容量表现。

手动执行单个时段：

```powershell
.venv\Scripts\python.exe -m voice_bench.campaign run-slot --plan campaign.yaml --slot 1500
```

重新汇总某一天：

```powershell
.venv\Scripts\python.exe -m voice_bench.campaign aggregate --results results --date 2026-08-05
```
