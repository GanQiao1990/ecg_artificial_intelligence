# ECG AI 智能心电诊断平台

面向 **ESP32 + ADS1292R** 医疗级心电采集的实时监护与 AI 辅助判读系统。适用于临床演示、科研验证与院前筛查场景。

> **重要声明**：本软件为可视化与决策支持工具，不能替代执业医师的临床判断，更不能替代急救医疗。

## 项目仓库

源码：[GitHub 仓库](https://github.com/GanQiao1990/ecg_receiver_standalone-)

## 核心能力

| 模块 | 说明 |
|------|------|
| 实时心电条带 | 10 秒滚动窗口，临床纸格风格网格 |
| 心率与节律 | 采样率校准 + R 峰检测 + 固件心率融合 |
| 信号质量 | 信噪比与基线漂移综合评估 |
| AI 判读 | 多模型 OpenAI 兼容 API，结构化中文报告 |
| 数据录制 | CSV 导出，便于复盘与科研 |

## v3.0 重要修复：心率计数偏差

早期版本默认 **250 Hz** 采样率，而 ADS1292R 固件常见输出为 **500 Hz**，会导致：

- 计算出的 RR 间期减半 → **心率显示约为真实值的 2 倍**
- 或 R 波与 T 波被重复计数 → 同样出现 2 倍偏差

**v3.0 已统一修复：**

1. 默认采样率改为 **500 Hz**（可在 Settings → Display 调整）
2. 根据串口时间戳与到达速率 **自动估算** 实际采样率
3. R 峰检测采用 **0.42 s 不应期 + 幅值优先 NMS**，抑制 T 波误检
4. CSV 格式中的 **固件心率字段** 与算法结果智能融合
5. 界面显示 **「心率来源」**（固件 / R 峰 / 融合），便于医生核查

## 信号采集与心率计算原理

### 芯片与硬件链路

| 环节 | 说明 |
|------|------|
| 前端芯片 | Texas Instruments **ADS1292R**：24-bit ΔΣ ADC，双通道，片上 PGA 增益 6，VREF = 2.4 V |
| ADC 采样率 | CONFIG1 寄存器 DR 位可选 125 / 250 / 500 / 1000 / 2000 / 4000 / 8000 SPS；本项目固件典型 **500 SPS** |
| 串口流率 | UART 输出速率可能与 ADC 速率不同（固件可抽取，如 500 SPS ADC → 50 Hz CSV）；**心率计算必须使用串口流率而非 ADC 速率** |
| 数值格式 | ProtoCentral 固件输出 `int16 = 24-bit 码字 >> 8`；每计数 ≈ **12.2 µV**（gain=6, VREF=2.4 V）；物理换算 `µV = Code × 2·VREF / (Gain·2²⁴) × 10⁶` |
| 串口协议 | `DATA,<timestamp_ms>,<ecg>,<resp>,<hr>,<status>`，波特率 57600；也兼容纯数值逐行格式 |

### 采样率确认与自动调整

1. **配置值**：默认 500 Hz（`DEFAULT_SAMPLE_RATE`），可被固件档案（`FIRMWARE_PROFILES`）覆盖。
2. **自动估计**（`SampleRateTracker`，Web 端默认 `auto` 模式，`ECG_SAMPLE_RATE_MODE=configured` 可关闭）：
   - **时间戳法**：取 `DATA` 行 timestamp_ms 的中位数间隔 → `F_s = 1000/Δt`，再对齐到 {50, 125, 250, 500, 1000} Hz；
   - **到达速率法**：统计串口行到达速率（需 ≥200 样本、≥2 s 窗口）；
   - 优先级：时间戳估计 > 到达估计 > 配置值；估计值统一 snap 到最近的标准档位，抑制抖动误判。
3. **心率交叉校正**（`correct_sample_rate_from_hr`）：当固件心率与 R 峰计算心率相差约 2×/½× 时，判定采样率配置错误，自动取 `rate×2` 或 `rate÷2` 并 snap，重新检测——这是"心率约 2 倍/一半"问题的兜底修复。

### 信号处理链（`ecg_signal.py`）

1. **原始码值 → µV**：按固件档案 `uv_per_count`（ProtoCentral int16 路径 ≈12.2 µV/计数）。
2. **基线去除**：约 0.6 s 滑动平均作基线并相减，消除漂移。
3. **FFT 带通滤波**（`filter_ecg_band`）：0.5–40 Hz 保留 ECG 能量带，反射填充抑制边缘伪影。
4. **市电干扰检测与陷波**（`detect_mains_interference`）：50/60 Hz 频点需同时满足 ① 谱峰/邻域中位数 > 6×；② 峰值幅度 ≥ **18 µV**（防止 QRS 谐波梳在 ~60 Hz 形成的 ~12 µV 细线被误判为市电）。命中后记录 `mains_interference_hz`，质量评级封顶 Fair。
5. **高频噪声占比**（`hf_noise_ratio`）：>40 Hz 谱功率占比，供 LLM 评估信号可信度。
6. **稳健质量标记**：用 1 秒分块中位数检测基线漂移，用最差分块/中位差分噪声检测局部噪声爆发，用 0.5/99.5 分位稳健幅值检测孤立极端跳变。只靠全窗信噪比会把“单个大幅运动伪差”误判为 Excellent。输出 `quality_flags` 与 `quality_reasons_cn`，并据此限制质量等级。
7. **稳健显示缩放**：Web 与 Tkinter 均按稳健分位范围显示并保留 1 mV 校准脉冲；孤立尖峰被裁剪并明确标注，不再把整段 QRS 压成“一大团”。

### 心率检测与计算

1. **R 峰检测**（`detect_r_peaks`，作用于滤波后信号）：去基线 → 包络（绝对值+滑动平滑）→ 幅值排序非极大值抑制，**0.42 s 不应期**抑制 T/P 波重复计数；自动处理正负极性。
2. **心率计算**（`heart_rate_from_peaks`）：`HR = 60 / median(RR)`；RR 变异系数 CV → 节律分级（<0.08 规则 / <0.16 轻度不齐 / ≥0.16 不齐）。
3. **伪差/过计数防护**（双签名门控）：
   - **谐波伪迹**：包络中存在比检测 RR 更快的周期成分（比值 1.7–3.2），典型为肌颤/电极运动伪差梳状脉冲，R 峰不应期可能按二分之一或三分之一间隔欠采样；
   - **T 波双计**：被检峰中约 25–75% 为宽峰（T 波落在不应期外被计为心搏）；
   - 命中后回退到 **0.5–3 Hz 心脏成分自相关估计**（`slow_component`，`heart_rate_method_detail` 通常为 `acf`）。此时低频率峰可能是 P/T 波或伪差振铃，不能作为 RR 节律证据，因此节律报告为 **Undetermined**，`rr_variability` 置空。
   - 若已检测到伪差签名但窗口太短或低频估计不可用，心率报告为 `artifact_unresolved`、`heart_rate_bpm=null`，不再把伪差峰或同源固件心率当作可用值。
4. **回退置信度**：归一化自相关峰输出为 `heart_rate_acf_correlation`，并映射为 `heart_rate_confidence`（≥0.25 高 / ≥0.10 中 / 更低为低）；低置信度时质量降为 Poor，所有回退修正信号质量最高仅 Fair。`artifact_period_sec` 输出检测到的周期伪差间隔。
5. **心率分区**（`hr_zone`，成人静息参考）：<50 严重心动过缓 / 50–60 心动过缓(偏低) / 60–100 正常 / 100–120 窦性心动过速可能 / 120–150 心动过速 / >150 严重心动过速；输出 `heart_rate_zone`、中文标签与异常标志。
6. **来源融合**（`resolve_heart_rate`）：固件 `hr` 字段与算法心率一致时融合；一般情况下大幅不一致优先相信固件心率作为采样率兜底，**但伪差修正触发时例外**——固件心率同样来自受污染前端信号，不能推翻已修正的低频心率。`heart_rate_source` 记录实际取值来源。


### QRST 形态筛查（保守规则，非诊断）

系统可对 QRS–ST–T 形态做**单导联筛查**，回答“有没有异常线索”，而不是给出疾病诊断。该功能只使用确定性规则，不使用黑箱分类器。

#### 何时可以评估

同时满足以下条件才输出 QRST 结果：

- 心率方法为 `qrs_peaks`，即 R 峰序列可信；
- 未触发周期性伪差或 T 波双计签名；
- 信号质量为 Good 或 Excellent（Fair 也不再进入形态学评估）；
- 至少采集 **6 秒**，以便覆盖足够心搏并避免启动阶段误判；
- 至少有 5 个候选 R 峰、3 个完整心搏可用于中位数统计。

如果触发了 `slow_component` 伪差回退，检测到的峰不再是可靠 QRS 证据，因此输出固定为：`qrst_status=unavailable`、`qrst_reason=artifact_or_non_qrs_rate_method`。这是刻意设计的安全行为：宁可不评估，也不把伪差解释成心室复极异常。

#### 测量与筛查规则

1. **QRS 时限**：以 R 峰对齐心搏，使用 PQ/PR 段作局部基线，估计单个导联上的 QRS 宽度并取中位数。
   - `qrs_duration_ms ≥ 120 ms` → `wide_qrs`，总状态为 `abnormal`；
   - `110–120 ms` → `borderline_qrs_width`；
   - 该测量是单导联启发式宽度，不能替代 12 导联全局 QRS 时限。
2. **ST 段偏移**：在 J 点后约 80 ms 测量，若 T 波峰值距离测量点小于 60 ms（常见于较快心率），该心搏 ST 值会被丢弃而不是误读为 ST 偏移。
   - 绝对偏移 `≥100 µV` → 强异常线索；
   - `50–100 µV` → 边界/需复查线索；
   - 输出仅为相对显示极性的 `st_deviation_uv`。由于电极方向、单导联位置、0.5 Hz 高通滤波和基线处理都会影响 ST 电平，**不能直接等同于 ST 抬高/压低、心肌缺血或心梗诊断**。
3. **T 波极性**：比较 T 波主方向与主 QRS 方向。仅当 RR 间期 ≥0.60 s 且 T 波振幅足够时才投票；否则输出 `uncertain`。窄 QRS 时的 `t_wave_discordance` 只作为边界线索，因为宽 QRS 中的继发性 T 波改变、导联方向和电极位置都会造成类似表现。
4. **QRS 振幅**：`qrs_amplitude_uv` 作为测量值输出；显著偏低只提示需同时确认电极接触和增益，不单独诊断低电压。

#### 输出字段与含义

| 字段 | 含义 |
|------|------|
| `qrst_status` | `normal` / `borderline` / `abnormal` / `unavailable` |
| `qrst_status_label` | 中文筛查结论 |
| `qrst_confidence` | `high` / `medium` / `low`，受信号质量、心搏数、心率和可评估范围影响 |
| `qrst_scope` | `full` 表示 ST 与 T 波均可评估；`limited` 表示仅部分成分可评估；`unavailable` 表示无法评估 |
| `qrst_findings` | 机器可读线索代码 |
| `qrst_findings_cn` | 中文线索说明 |
| `qrs_duration_ms` | 中位 QRS 宽度（启发式） |
| `qrs_amplitude_uv` | 中位 QRS 振幅 |
| `st_deviation_uv` | J+80 ms 的中位 ST 偏移；无法可靠测量时为 `null` |
| `t_wave_polarity` | `concordant` / `discordant` / `mixed` / `uncertain` |
| `qrst_beats_used` | 参与中位数统计的心搏数 |

#### 必须遵守的边界

- 这是**单导联形态筛查**，不是 12 导联心电图、不是心肌梗死/缺血/束支传导阻滞诊断。
- 当前版本**不输出 QT/QTc**；仅依靠峰值位置的流程尚不能可靠识别 T 波终点。
- 胸痛、晕厥、严重心悸、呼吸困难或持续不适时，应按急症流程处理，不能等待或依赖本筛查结果。
- 任何 `abnormal`、`borderline` 或 `limited` 结果都应以电极复查、重复测量、12 导联 ECG 和医师判读确认；`limited` 下的 `normal` 只表示**可评估部分**未见明显异常，不代表完整 QRST 正常。

### 送入 LLM 的结构化指标

`preprocess_for_llm` 将全部计算字段（心率/方法/分区/节律 CV/质量/质量原因/市电/高频噪声/QRS 数/QRST 筛查/滤波后波形片段）序列化进 prompt。Web AI 路径与实时界面使用同一 `uv_per_count`，避免把原始计数直接当成 µV。LLM 被要求直接采用系统心率、勿自行重算；QRST 只能按单导联筛查证据使用，并在信号质量差或 `unavailable` 时降低 confidence、禁止臆测形态。若 `quality_flags` 含基线漂移、局部噪声、极端幅值或周期性伪差，不得把 RR 不齐解释为房颤/房早，应建议重复测量和 12 导联/Holter 确认。

## 推荐界面

新用户请使用 **现代 Tkinter 诊断界面**（临床向布局）：

```bash
python launch_modern_gui.py
```

传统 PyQt 界面（兼容保留）：

```bash
python -m ecg_receiver.main
```

## 环境准备

### 1. Python 环境

建议 Python 3.8+，使用虚拟环境：

```bash
python -m venv .venv
source .venv/bin/activate   # Linux / macOS
# Windows: .venv\Scripts\activate
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 启动

在仓库根目录（含 `launch_modern_gui.py`）执行：

```bash
python launch_modern_gui.py
```

Windows 若默认 Python 路径不对，请显式指定：

```powershell
& "D:\Users\dell\anaconda3\python.exe" launch_modern_gui.py
```

## 标准操作流程

### 第一步：连接硬件

1. ESP32 + ADS1292R 通过 USB 连接电脑  
2. 启动 `launch_modern_gui.py`  
3. 在 **Device Control** 选择串口 → **Connect**  
4. 等待实时波形出现  

### 第二步：确认采样与心率

1. 观察 **采样率** 指标（默认 500 Hz）  
2. 若心率仍异常，打开 **Settings → Display**，将 Sample Rate 改为固件实际值（125 / 250 / 500 / 1000）  
3. 查看 **心率来源**：  
   - **固件心率**：来自 `DATA,...,hr,...` 字段，最可靠  
   - **R 峰检测**：纯算法估计  
   - **融合**：两者一致时取平均  

### 第三步：配置 AI 判读（可选）

1. 在 **大模型与 API** 选择模型预设  
2. 填写 **API Key**、**API URL**、**Model ID**  
3. 点击 **Setup API**，等待状态变为已连接  
4. 填写患者年龄、性别、症状（可选，提升判读针对性）  

### 第四步：执行分析

1. 采集至少 **10 秒** 稳定波形  
2. 点击 **分析心电图**  
3. 在 **Current** 标签查看：严重程度、置信度、关键发现、即时建议、随访与临床备注  
4. 需要周期性分析时，开启 **Auto Mode**（默认每 30 秒）  

### 第五步：录制与导出

- **Start Recording**：保存原始心电 CSV  
- **Export Report**：导出单次 JSON/CSV/TXT 报告  
- **Export All History**：导出历史判读记录  

## 硬件与串口

| 项目 | 默认值 |
|------|--------|
| 主控 | ESP32 |
| 前端 | ADS1292R |
| 波特率 | 57600 |
| 推荐采样率 | 500 Hz |

## 支持的数据格式

### 标准 CSV（推荐）

```text
DATA,timestamp_ms,ecg_value,resp_value,heart_rate,status
```

示例：

```text
DATA,1234567890,1024,512,75,OK
```

字段说明：

- `timestamp_ms`：用于自动估算采样率  
- `ecg_value`：心电采样值  
- `heart_rate`：固件计算心率（30–220 范围内自动采用）  

### 简单数值格式

每行一个采样值：

```text
-7
1024
1050
```

## 界面布局说明

```
┌─────────────────────────────────────────────────────────────┐
│  ECG AI 智能心电诊断 · 实时监护 · 采样率校准 · 大模型判读    │
├──────────────────────────────┬──────────────────────────────┤
│  实时心电条带（10s 滚动）      │  大模型与 API / 患者信息      │
│  心率 | 节律 | 质量 | 采样率   │  判读控制 / 结构化报告        │
│  设备连接 / 录制              │  历史记录 / 心电统计          │
└──────────────────────────────┴──────────────────────────────┘
```

## 设置项说明（Settings）

| 标签 | 关键参数 | 建议 |
|------|----------|------|
| Serial | 波特率、数据位 | 与固件一致 |
| Display | Sample Rate (Hz) | ADS1292R 通常 500 |
| Display | Time Window | 默认 10 秒 |
| Diagnosis | Auto Interval | 自动判读间隔（秒） |
| Data | Recording Directory | CSV 保存路径 |

## 常见问题

### 心率约为真实值 2 倍

1. 打开 Settings，将 Sample Rate 设为固件实际值（优先试 **500**）  
2. 若固件输出 `heart_rate` 字段，确认 CSV 格式正确  
3. 查看「心率来源」是否为 R 峰误检，必要时改善电极接触  

### 心率约为真实值 1/2

将 Sample Rate **调高**（例如 250 → 500）  

### 无串口

- 检查 USB 数据线是否支持数据传输  
- 安装 CH340 / CP210x 等驱动  
- Linux：`sudo usermod -aG dialout $USER` 后重新登录  

### 无波形

- 确认波特率 57600  
- 确认固件输出格式  
- 重新 Connect 并等待 5–10 秒  

### 实测波形变成“一大团”，demo 却正常

这通常不是 QRS 真正变成一团，而是孤立运动/电极伪差把整个滚动窗口的自动缩放拉得很小。当前版本已改为稳健缩放：正常 QRS 保持临床增益，极端尖峰被裁剪并显示 `Amplitude clipped`。若仍出现，请：

1. 暂停测量，检查贴片是否翘起、皮肤是否干燥、导线是否拉扯；
2. 用酒精清洁皮肤并待干后重新贴片，避免跨肌肉/关节位置；
3. 静止 10 秒以上，确认质量达到 Good/Excellent 后再分析；
4. 若周期性尖峰持续存在，保存 CSV 并检查供电、地线、USB 屏蔽与采样率。

### 质量为 Fair 且基线漂移，是否提示房颤或房早

不能据此诊断。Fair + `baseline_drift` / `local_noise` / `periodic_artifact` 表示 RR 证据不可信；当前 QRST 会固定返回 `unavailable`，AI 也被要求不得把伪差性 RR 不齐解释为房颤/房早。应重新测量，并由 12 导联心电图或 Holter 确认。

### AI 判读失败

- 检查 API Key 与 URL  
- 确认网络可达  
- 确保已采集足够数据（建议 ≥10 s）  

### 界面无法启动

```bash
pip install -r requirements.txt
python -m py_compile launch_modern_gui.py
```

Linux 需安装 Tk：`sudo apt install python3-tk`

## 项目结构

```
ecg_artificial_intelligence/
├── launch_modern_gui.py          # 现代诊断界面入口
├── ecg_receiver/
│   ├── core/
│   │   ├── ecg_signal.py         # 采样率校准、R峰、心率、质量门控（核心）
│   │   ├── llm_diagnosis.py      # 多模型 AI 判读
│   │   ├── serial_handler.py     # 串口通信
│   │   └── circular_buffer.py    # 环形缓冲
│   └── gui_tkinter/              # 临床诊断 UI
├── static/ecg_display.js         # Web 稳健显示缩放
└── README_CN.md                  # 本说明
```

## 验证命令

```bash
python -m pytest tests/ -q
node tests/test_ecg_display.js
python -m py_compile ecg_receiver/core/ecg_signal.py
python -m py_compile ecg_receiver/gui_tkinter/components/optimized_plotter.py
python -m py_compile ecg_receiver/core/llm_diagnosis.py
python -m py_compile ecg_receiver/gui_tkinter/main_window_modern.py
```

## Windows EXE 打包

在 Windows 10/11 电脑上双击运行：

```bat
build_exe.bat
```

成功后分发 `dist\ECG_AI_Diagnosis_Windows.zip`，或分发整个 `dist\ECG_AI_Diagnosis\` 文件夹。发布包内已包含运行依赖、`.env` 配置、数据目录和医护人员说明文档。

更多细节见 [PACKAGING_WINDOWS_CN.md](PACKAGING_WINDOWS_CN.md)。

## 安全与合规

- 本系统为 **II 类软件概念演示**，未声明医疗器械注册  
- 所有 AI 输出须由持证医师审核  
- 出现胸痛、晕厥、呼吸困难等请立即拨打急救电话  

## 建议下一步

1. 连接设备，确认波形与心率来源稳定  
2. 与指夹式血氧仪或监护仪心率比对一次  
3. 再启用 AI 判读作为辅助参考  

---

*ECG AI v3.0 Clinical · 采样率校准版*
