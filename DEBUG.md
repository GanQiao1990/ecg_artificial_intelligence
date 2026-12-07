# DEBUG ledger — res 错误信息处理形式 fix (2026-11-20)

## Task
User: "帮我修我们的res错误信息处理形式" — fix the error-message handling format for the
diagnosis API response path, tested against a real measurement:
`ecg_measurement (1).csv` (23-year-old woman, 正常心脏/normal heart).

## Assumptions (pre-execution)
- "res" = the `resp`/`response` object in `LLMDiagnosisClient.diagnose_heart_condition`
  and the `{error: ...}` JSON returned by `/api/diagnosis/run` & `/api/setup`.
- Current behaviour: raw Python exception strings (`HTTPError: 401 Client Error...`,
  `KeyError: 'choices'`, `JSONDecodeError`, `ConnectionError`) bubble to the UI
  unchanged → unreadable for clinical staff.
- UI language: web app is English-labeled but AI reports are Chinese-primary;
  error text → Chinese primary (consistent with `primary_diagnosis`).

## Evidence consulted
- `ecg_receiver/core/llm_diagnosis.py` `diagnose_heart_condition` L164-175:
  no try/except; `requests.post`, `raise_for_status`, `resp.json()`,
  `result["choices"][0]` all propagate raw exceptions.
- `web_app.py` L384-388: `run_diagnosis` returns `{"error": str(e)}` 500.
  L315-325 `/api/setup` same raw `str(e)`; L331-338 serial connect has no message.
- `templates/index.html` L743-764: frontend renders `d.error` verbatim; L695-699
  renders `d.message`.
- `gui_tkinter/main_window_modern.py` L82-84: `error_callback(str(e))` — fixing
  `str(exception)` fixes the Tkinter path for free.
- `ecg_receiver/diagnosis.py` = legacy GeminiECGDiagnosisClient, imported only by
  dead `gui/main_window.py` path (`from ecg_diagnosis import ...` broken import).
- Test CSV fetched from Windows host via ego-lan → `data/ecg_measurement_woman23_normal.csv`:
  UTF-8 BOM, 5000 samples @500 Hz (10 s), `ecg_mV` column, COM3 capture,
  device-exported HR 110.29 bpm / "Irregular" / Excellent quality.

## Decision
Introduce `DiagnosisAPIError` (code + Chinese user_message + technical detail) in
`llm_diagnosis.py`; classify: timeout / connect / auth(401,403) / not_found(404)
/ rate_limited(429) / server(5xx) / http(other) / bad_response(non-JSON or
missing choices) / empty_response. `str(e)` = user_message so Tkinter GUI
inherits. Flask routes return `{error, error_code, detail, severity:"unknown"}`
with mapped HTTP status. Frontend shows code badge + detail line.

## Measured results (2026-11-21)
Mock OpenAI-compatible server (`/tmp/test_ecg_errors.py`), all branches pass:
- 401/403 → `auth_failed` "API 密钥无效或已过期…"; provider `error.message` preserved in `detail`
- 404 → `not_found`; 429 → `rate_limited`; 5xx → `server_error`; other → `http_error`
- 200 + non-JSON body → `bad_response` (non-JSON); 200 missing `choices` → `bad_response`;
  200 empty content → `empty_response`
- unreachable host → `connect_failed`; slow server → `timeout`
- happy path still parses diagnosis JSON correctly (severity=normal 窦性心律)

Live Flask run (`web_app.py --port 5055`):
- `/api/diagnosis/run` with empty buffer → HTTP 400 `{"error":"心电数据不足…","error_code":"bad_input"}`
- demo data + placeholder `.env.example` key against real api.gptnb.ai → HTTP 401
  `{"error":"API 密钥无效或已过期…","error_code":"auth_failed","detail":"HTTP 401 — (request id: 2026…)"}`
  (previously the UI showed raw `401 Client Error: Unauthorized for url: https://…`)

Real CSV check — `data/ecg_measurement_woman23_normal.csv` (23F, 正常心脏):
- 5000 samples @500 Hz = 10.0 s, `ecg_mV` column, UTF-8 BOM
- `preprocess_for_llm` → HR 108.5 bpm (computed; file's own column reads 110.29 — consistent),
  17 QRS, "Irregular" (CV 0.19), Excellent quality, 0.50 mV p-p

## Adversarial review
1. `str(DiagnosisAPIError)` = Chinese user message → Tkinter `error_callback(str(e))`
   inherits clean text automatically. `detail` retained for logs.
2. `requests.Timeout`/`ConnectionError`/`RequestException` top-level aliases verified live.
3. `resp.json()` failure → `ValueError` (JSONDecodeError subclasses it) → covered.
4. Backward compat: `error`, `severity:"unknown"`, `message` keys kept where old
   frontend reads them; new fields (`error_code`, `detail`) are additive.
5. Legacy `ecg_receiver/diagnosis.py` left untouched — only referenced by dead
   `gui/main_window.py` (`from ecg_diagnosis import …` broken import).
6. Open: `.env.example` auto-loads placeholder `your-api-key-here` as a real key —
   users hit `auth_failed` instead of "API 未配置". Pre-existing behaviour,
   message now explains the actual cause.

## .env write-rules (added 2026-11-21)
- `.env` (gitignored working file) and `.env.example` (committed template) now
  carry the same Chinese comment block: load order, KEY=VALUE format,
  restart requirement, variable priority chains (verified against
  `app_config.get_api_config`), URL auto-completion rules (verified against
  `LLMDiagnosisClient.__init__`), and model presets.
- `.env` ships with `OPENAI_API_KEY=` empty → verified `get_api_config()`
  returns `''` → UI honestly shows "API not configured" instead of the
  placeholder-auth_failed trap documented above.

## Heart-rate miscalculation investigation (2026-11-21, user: "心率计算有问题，正常人心跳应该在70左右")

### Evidence gathered
- Recomputed peaks on the woman-23 CSV: 17 peaks/10 s, median RR 0.553 s → 108.5 bpm
  (file's own column: 110.29, source=`computed` — same algorithm, NOT independent firmware).
- Waveform morphology: ~38 identical narrow biphasic spikes (~10 ms, ~0.17-0.20 mV
  excursion) quasi-uniformly spaced ~0.26 s, riding on a slower ~1 Hz wave.
  Slew events every ~0.26 s; detected "beats" are every-other spike → harmonic.
- FFT: strong 3.7-3.8 Hz line (artifact train) + 0.6-1.1 Hz cluster (cardiac).
- ACF: dominant long-lag peak 1.048 s (57 bpm); lowpass<2 Hz peaks median RR 0.98 s → 61 bpm.
- QT-consistency check: spike→T-drop 0.27 s fits QTc≈0.37 s ONLY at ~110 bpm —
  but that assumes spikes are QRS; rejected because 4 identical spikes/cycle is
  not physiological and no P/QRS/T structure exists at the 0.52 s scale.
- Conclusion: recording is artifact-dominated (tremor/electrode/motion class);
  true cardiac rate ≈ 51-61 bpm depending on estimator — consistent with user's
  "~70" expectation, NOT 110. The 110 was a harmonic of the 3.8 Hz artifact train.

### Root causes found in detect_r_peaks
1. |baseline-removed| envelope + amplitude-ranked NMS cannot distinguish QRS from
   artifact spikes → samples the 3.8 Hz train at ~half rate → ~2x HR.
2. T-wave double-count: T-wave lands just outside the 0.42 s refractory at
   ~50-70 bpm → counted as a beat → ~2x HR on clean synthetic ECGs (measured:
   synth50→100, synth60→120, synth70→140 pre-fix).
3. No quality penalty: artifact-dominated trace reported "Excellent".

### Fix implemented (ecg_signal.py)
- `filter_ecg_band`: FFT bandpass 0.5-40 Hz + optional mains notch,
  reflect-padded (no scipy dependency — numpy only).
- `detect_mains_interference`: auto 50/60 Hz narrowband detection (>6x neighbour median).
- `hf_noise_ratio`: spectral power >40 Hz share (QC metric).
- `detect_r_peaks` now runs on the filtered clean band.
- `_envelope_short_period` + `_broad_peak_fraction`: two overcount signatures —
  (a) harmonic: detected RR ≈ 1.7-2.5x a stronger fast envelope periodicity;
  (b) t_wave_alt: 25-75% of detected peaks are broad (>80 ms).
- `_slow_component_rate`: cardiac rate from <3 Hz component (P/T-wave repetition),
  numpy-only FFT lowpass + greedy peak pick.
- Override rule (all must hold): signature fires AND slow_bpm exists AND
  1.5 ≤ computed/slow ≤ 2.6 AND disagreement >25% → use slow rate, method=
  "slow_component", quality capped at Fair.
- `hr_zone`: clinical resting-HR zones (<50 severe brady / 50-60 relative /
  60-100 normal / 100-120 mild tachy / 120-150 tachy / >150 severe tachycardia).
- `preprocess_for_llm` now emits: heart_rate_method, heart_rate_zone(+label),
  heart_rate_abnormal, mains_interference_hz, hf_noise_ratio, and the waveform
  snippet is taken from the FILTERED band (was raw counts).
- `llm_diagnosis.py` summary line now shows method/zone/abnormal/mains/hf;
  full JSON dump carries all fields automatically.
- `web_app.py` /api/ecg/stream metrics + index.html overlay expose zone label.

### Measured results (all verified, 0 failures / 20 checks)
- woman23 CSV: 108.5 → **50.9 bpm** (slow_component), zone=心动过缓(偏低),
  abnormal=True, rhythm=Irregular, quality=Excellent→**Fair**, qrs 17→7.
- Synthetics 50-140 bpm: ALL correct post-fix (50.1/60.0/69.9/90.1/100/109.9/
  120/129.9/140.2) — T-wave double-count at 50-70 FIXED, no high-rate regression
  (slow estimator halves at RR<0.5 s but envACF ratio ~1.08 keeps guard closed).
- 50 Hz mains @30-300 µV: detected, notch applied, HR stays 70, quality→Fair.
- flat/short buffers: no crash, hr=None.

### Adversarial review (this change set)
1. envACF window widened 2.2→2.5 after filtered ratio measured 2.24 — synth90/100
   sit at ratio 2.00 but slow≈computed so the 1.5-2.6 slow-ratio guard blocks
   override. Verified.
2. Always-compare (no gates) REJECTED: synth120-140 would falsely halve because
   the slow estimator skips alternate T-waves at RR<0.5 s. Gates required.
3. wide-QRS rhythms: broad_frac→~1.0 outside [0.25,0.75] → t_wave_alt can't fire.
4. Real 150+ bpm: refractory 0.42 s already caps detection ~143 bpm (pre-existing,
   documented in code comment) — unchanged.
5. FFT brick-wall ringing: mitigated by reflect padding; QC metrics remain on raw.
6. Open: 10 s window at ~52 bpm = ~9 cycles — estimate uncertainty ±10-15%;
   honest "Irregular"/"Fair" labels carry that uncertainty to the LLM.

---

## 2026-11-21 — Frontend professional redesign + LLM robustness fixes

### Assumptions (pre-execution)
- A1: classmate test happens in a desktop browser on Windows → keep single-file
  vanilla HTML/CSS/JS, no build step, dark medical-monitor theme acceptable.
- A2: backend already exposes all needed metric fields; only additive changes.
- A3: alert()/native dialogs read as unprofessional → replace with toast system.

### Changes
- `templates/index.html` rewritten: sticky header w/ live clock + status pills
  (conn/demo/API), ECG monitor card (chips, scrollable canvas, signal-alert
  strip), 3-col band (Live Vitals hero HR + zone chip + 6 tiles / Patient form
  w/ localStorage persistence / AI Service card), full-width AI Diagnosis card
  (severity badge + confidence bar + 2x2 section grid + disclaimer), toasts,
  copy-report button, inline SVG favicon (kills 404).
- `web_app.py` /api/ecg/stream: added heart_rate_zone, *_color_token,
  rr_variability passthrough.
- `ecg_signal.py detect_mains_interference`: added MIN_MAINS_AMP_UV=18 floor —
  demo QRS harmonic splatter produced a narrow ~11.9µV line at 60 Hz that
  false-triggered mains detection (quality capped Fair on clean signal).
- `llm_diagnosis.py`: max_tokens 2048→8192 default + ECG_LLM_MAX_TOKENS env;
  auto-retry once at 2x budget (cap 32768) on finish_reason=length + empty
  content; new `truncated_response` error code; request block refactored into
  _build_payload/_post_chat/_extract_content.
- `app_config.py`: ECG_LLM_MAX_TOKENS + ECG_LLM_TIMEOUT_SEC env parsing.
- `web_app.py setup_api`: max_tokens/timeout_sec passthrough; auto-connect
  passes cfg values; truncated_response→502.
- `.env` / `.env.example`: documented both new vars; .env sets
  ECG_LLM_MAX_TOKENS=16384 + ECG_LLM_TIMEOUT_SEC=180 for glm-5.3-flash.

### Measured results
- Demo metrics: HR 72.0, zone 正常范围, Excellent, Regular, R-peaks — clean.
- Mains detection post-fix: demo+EMG40 → None (was 60.0 FP); 50Hz@20/50µV →
  50.0; 60Hz@50µV → 60.0; 15µV below floor → None (bandpass covers it anyway).
- Live UI verify (Playwright): conn pill "Demo Mode" on fresh load, Analyze
  enabled, vitals populate, alerts strip hidden on clean signal, API shows
  "Connected — glm-5.3-flash".
- Diagnosis run 1 (max_tokens 2048): empty_response — provider returned
  finish_reason=length, content="", reasoning_content truncated mid-sentence.
  UI rendered ERROR badge + empty_response code + friendly msg + raw detail.
- Diagnosis run 2 (8192 default): timeout @60s — reasoning model too slow.
- Fix: ECG_LLM_MAX_TOKENS=16384 + ECG_LLM_TIMEOUT_SEC=180 in .env.

### Adversarial review
1. Amplitude floor 18µV vs demo harmonic 11.9µV — margin 1.5x; real mains
   <18µV missed but 0.5-40Hz bandpass removes it regardless → flag-only loss.
2. hf_noise_ratio stays a displayed metric but UI alerts only >0.45 — clean
   demo measures 0.28 (QRS morphology splatter, not noise) so threshold avoids
   false alarms; pure-noise signals (~0.85) still trip quality=Poor upstream.
3. Token retry doubles cost only on actual truncation; non-reasoning models
   unaffected (finish_reason=stop → no retry).
4. connStatus now derived server-state each poll — watchdog error persists
   correctly; manual connect failure still toasts (serial_error only set by
   watchdog path).
5. analyzing flag prevents poll-driven re-enable of Analyze mid-request.

---

## 2026-11-21 (cont.) — Web sample-rate auto mode + principles docs

- web_app.py: SampleRateTracker wired in (was Tkinter-only). effective_sample_rate()
  returns configured rate in demo/disconnected, else tracker.effective_rate(
  prefer_auto) — auto is default via ECG_SAMPLE_RATE_MODE (auto|configured).
- _serial_loop now feeds tracker.on_sample(timestamp_ms) per line and captures
  parsed.device_hr_bpm → last_device_hr_bpm → passed to compute_ecg_metrics
  (enables device-HR fusion + 2x sample-rate cross-correction on serial too).
- connect_serial resets tracker + device HR; stream exposes sample_rate_mode,
  sample_rate_configured, device_hr_bpm, sample_rate_correction.
- Verified: tracker 20ms timestamps → 50.0 Hz; demo stream rate=500 mode=auto,
  device_hr=72 fused, quality Excellent.
- README.md + README_CN.md: new "Signal Acquisition & Heart-Rate Principles"
  section — ADS1292R chain, stream-vs-ADC rate, tracker/snap/cross-check,
  filter chain, R-peak/NMS/refractory, overcount guards, HR zones, LLM fields.

---

## 2026-11-28 — Full Windows measurement-set validation and possible revision

### Deeper-question check (Rule 1)
Recurring theme: the user repeatedly asks whether the code was revised from the
*latest data* and then whether GitHub reflects that revision. Candidate deeper
question: **is the ECG pipeline validated across the complete real measurement
set, and is the public repository state an accurate representation of that
validation — rather than merely being updated for one convenient CSV?**
This task is an instance of that deeper question, so execution must first
establish coverage across all user-identified measurement files before deciding
whether another code revision is justified.

### Assumptions (pre-execution)
- A1: The six Windows paths supplied by the user on host `10.110.3.80` are real
  measurement exports and are distinct from, or at least not fully represented
  by, the single existing local file `data/ecg_measurement_woman23_normal.csv`.
- A2: File names alone do not establish ordering or physiological condition;
  CSV metadata/content must be inspected before inferring anything.
- A3: Code changes are justified only if multiple real measurements expose a
  reproducible algorithmic discrepancy, or one measurement exposes a clear
  correctness bug with a mechanistic explanation.
- A4: Pulling files from the user's own Windows host is authorized by the user;
  access will be read-only on the source files.
- A5: Existing local code state is clean and equivalent to `origin/main` at
  commit `3bedcc6` before this task.

### Evidence consulted before execution
- User-supplied Windows paths:
  - `D:\腾讯电脑管家软件搬家\C盘清理文件搬家\xwechat_files\qiaoshizhishen_c075\msg\file\2026-11\ecg_measurement (1).csv`
  - `D:\腾讯电脑管家软件搬家\C盘清理文件搬家\xwechat_files\qiaoshizhishen_c075\msg\file\2026-11\ecg_measurement (2).csv`
  - `D:\腾讯电脑管家软件搬家\C盘清理文件搬家\xwechat_files\qiaoshizhishen_c075\msg\file\2026-11\ecg_measurement (3).csv`
  - `D:\腾讯电脑管家软件搬家\C盘清理文件搬家\xwechat_files\qiaoshizhishen_c075\msg\file\2026-11\ecg_measurement_1.csv`
  - `D:\腾讯电脑管家软件搬家\C盘清理文件搬家\xwechat_files\qiaoshizhishen_c075\msg\file\2026-11\ecg_measurement_2.csv`
  - `D:\腾讯电脑管家软件搬家\C盘清理文件搬家\xwechat_files\qiaoshizhishen_c075\msg\file\2026-11\ecg_measurement_3.csv`
- Existing ledger sections above: the 2026-11-20/21 fixes were validated mainly
  against `data/ecg_measurement_woman23_normal.csv` plus synthetic signals.
- Git evidence already measured this session: working tree clean; only local
  branch `main` at `3bedcc6`; no unpushed commits; PR #1 already merged.
- LAN access notes in `/home/qiao/skills_2026/ego-lan-skill/RECOVERY.md`:
  SSH to `dell@10.110.3.80` uses key auth; default shell is cmd.exe;
  PowerShell file execution is preferred over complex inline quoting.

### Planned execution decision
Use SSH/PowerShell, not browser automation, because this is Windows file access,
not a browser task. Copy source CSVs read-only into an ASCII-only temporary
Windows directory, transfer them to Linux under `data/imported_20261128/`,
verify SHA-256 on both sides, inspect schemas/metadata, then run the current
pipeline over all files before deciding whether code changes are warranted.

### In-loop evidence after transfer (2026-11-28)
- SHA-256 verification matched Windows staged copies exactly for all six files.
  `ecg_measurement_win_1.csv` is byte-identical to the pre-existing
  `data/ecg_measurement_woman23_normal.csv`; files 2-6 are new evidence.
- All six are real serial captures (`demo_mode=False`, `serial_connected=True`,
  COM3), 5000 rows each at 500 Hz (10 s). Files 4-6 were captured back-to-back
  within ~25 s, so their heart-rate estimates should be mutually consistent.
- Current pipeline outputs on files 4-6 are unstable: 56.8 / 65.1 / 63.8 bpm, all through `slow_component`, despite the near-contiguous
  acquisition. File 3 remains at 111.3 bpm because the existing slow-component
  peak picker fails (`slow=None`) and the overcount guard cannot engage.
- Exploratory autocorrelation of the <3 Hz component gives a stable physiological
  period across files 4-6: 58.6 / 58.7 / 58.6 bpm with autocorrelation 0.43-0.50.
  It also gives 55.7 bpm for file 1 and 56.2 bpm for file 3 (weak but nonzero).
- Decision point: replace/augment peak-picking in the slow-component fallback
  with autocorrelation as the primary rate estimator. Do not treat unstable
  artifact-corrupted slow peaks as evidence of clinical irregularity unless
  their count and median interval are consistent with the autocorrelation period.

### Revision implemented (2026-11-28)
- `_envelope_short_period` now selects the strongest autocorrelation peak inside
  the artifact-period search window rather than the first side lobe; the accepted
  harmonic ratio was widened to 1.7-3.2 because refractory NMS can undersample a
  periodic impulse train at either half or one-third rate.
- `_slow_component_rate` now uses a 0.5-3 Hz band and autocorrelation as the
  primary rate estimator (`heart_rate_method_detail=acf`). Low-frequency peak
  positions are retained only as supporting metadata; their intervals are not
  treated as clinical RR intervals because they may be P/T waves or artifact
  ringing. Rhythm therefore becomes `Undetermined` and `rr_variability` is null
  whenever this fallback is used.
- Fallback metadata added end-to-end: `heart_rate_method_detail`,
  `heart_rate_confidence` (high ≥0.25, medium ≥0.10, low otherwise),
  `heart_rate_acf_correlation`, and `artifact_period_sec`.
  Quality is capped at Fair for any corrected recording and Poor for
  low-confidence corrections.
- Agreement case added: when a periodic artifact is detected but QRS-based and
  low-frequency rates already agree within 20%, the low-frequency estimate still
  becomes the reported rate because the peak/rhythm evidence is contaminated.
- Firmware-HR interaction fixed: after artifact correction, a conflicting
  firmware HR cannot undo the corrected low-frequency estimate; fusion is used
  only when the two sources agree within 12%. Rationale: the firmware HR is
  derived from the same artifact-contaminated frontend signal.
- Autocorrelation implementation changed from direct `np.correlate` to FFT.
  Measured metric-computation time on `win_4`: mean 13.02 ms before, 6.04 ms
  after (50 iterations, 5000 samples).
- Web stream/API, frontend warning/method tile, LLM prompt, README.md and
  README_CN.md were updated to expose and explain the new fields.
- Permanent regression tests added in `tests/test_ecg_signal_artifact.py` using
  synthetic artifact-contaminated signals only; no patient waveform data are
  committed. `data/imported_20261128/manifest.json` is a sanitized hash/provenance
  manifest; raw CSVs remain untracked under the existing `data/**/*.csv` rule.

### Measured results after revision (2026-11-28)
Real measurement files, `ecg_mV*1000` → µV, 500 Hz:

| file | saved HR bpm | revised HR bpm | method/detail | confidence | ACF corr | artifact s | rhythm | quality |
|---|---:|---:|---|---|---:|---:|---|---|
| win_1 | 110.29 | 55.74 | slow_component/acf | medium | 0.1916 | 0.2678 | Undetermined | Fair |
| win_2 | 96.77 | 88.09 | slow_component/acf | high | 0.2997 | 0.2513 | Undetermined | Fair |
| win_3 | 110.70 | 55.49 | slow_component/acf | low | 0.0685 | 0.2423 | Undetermined | Poor |
| win_4 | 114.50 | 58.24 | slow_component/acf | high | 0.4719 | 0.2677 | Undetermined | Fair |
| win_5 | 111.11 | 59.66 | slow_component/acf | high | 0.4277 | 0.2676 | Undetermined | Fair |
| win_6 | 110.70 | 59.08 | slow_component/acf | high | 0.4974 | 0.2666 | Undetermined | Fair |

Interpretation boundary: the measurements consistently contain a narrow periodic
spike train near 3.7-4.1 Hz. The pipeline treats this as a non-QRS periodic
artifact and reports the lower-frequency cardiac repetition rate with explicit
confidence. There is **no independent ground truth** (simultaneous reference
pulse oximeter, clinician annotation, or clean lead) in these CSVs; therefore the
low-frequency rates are best-supported estimates, not proven diagnoses.

Verification:
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. pytest tests/ -x -q -p no:cacheprovider`
  → **7 passed in 0.14-0.15 s**.
- Clean synthetic 50-140 bpm remained `qrs_peaks` and accurate:
  50.0, 60.0, 69.93, 90.09, 100.0, 109.89, 120.0, 129.87, 140.19 bpm.
  Some synthetic high-rate quality labels are Fair because of morphology/QC, but
  the rate method is not incorrectly converted to the artifact fallback.
- Edge cases: flat and short inputs produce no HR and `No signal` without crash.
- 50 Hz mains test: HR remains 69.93 bpm, method `qrs_peaks`,
  `mains_interference_hz=50.0`, quality Fair.
- Device-conflict regression: synthetic artifact-contaminated 58 bpm recording
  with `device_hr_bpm=115` still reports ≈58 bpm and source `computed`.
- Flask smoke test on port 5056 after POST `/api/demo/start`:
  `/api/ecg/stream` exposed HR 72.0, method `qrs_peaks`, detail/confidence/ACF/
  artifact fields as null, rhythm Regular, quality Excellent, source fused;
  HTML contained the artifact fallback/confidence rendering strings.
- `git diff --check` passes.
- SHA-256 verification of all six local CSVs matches the sanitized committed
  manifest exactly.

### Adversarial review (2026-11-28)
1. **Ground truth remains absent.** The ~4 Hz spike train is mechanistically
   artifact-like, but the files do not prove the true cardiac rate. The new
   confidence/quality/rhythm fields are therefore essential and must not be
   stripped downstream.
2. **Autocorrelation can lock onto a non-cardiac low-frequency oscillation.**
   The 0.5-3 Hz band can include respiration, baseline motion, or artifact
   ringing. This is mitigated but not eliminated by confidence thresholds and
   quality caps.
3. **Partial overcounting remains possible.** If artifact spikes increase the
   measured rate by less than the harmonic gate (for example an occasional extra
   peak rather than 2x/3x undersampling), the correction may not trigger.
4. **Short 10 s windows limit precision.** At 55-60 bpm there are only ~9-10
   cardiac cycles; rate uncertainty of several bpm remains even when the ACF
   peak is strong.
5. **False-positive artifact gates are still possible on unusual real rhythms.**
   Clean synthetic 50-140 bpm regressions pass, but wide-QRS/ectopy-rich real
   recordings were not available in this measurement set.
6. **Sample-rate truth is not independently established by these CSVs.** They
   all state 500 Hz but contain no separate clock reference validating that
   value; all absolute rates scale with any sample-rate error.

---

## 2026-11-28 — QRST morphology screening and Chinese documentation

### Deeper-question check (Rule 1)
Recurring theme: the user asks the system to move from heart-rate numbers toward
clinically meaningful ECG interpretation while keeping Chinese documentation
accurate. Candidate deeper question: **can this single-lead acquisition pipeline
provide conservative morphology screening without pretending to be a diagnostic
12-lead ECG?** This task is an instance of that deeper question, so the safety
boundary must be designed before implementation: QRST output may be a screening
flag and measurement summary, not a diagnosis.

### User decision
Asked whether to provide documentation only, implementation only, or both; user
selected **Both** and then restated: check whether ECG QRST waves are abnormal
and add Chinese README documentation.

### Assumptions (pre-execution)
- A1: QRST screening must be conservative because the device is single-lead,
  electrode placement/polarity are variable, and the measured real recordings are
  artifact-dominated.
- A2: The screening layer should use existing filtered µV signals and R peaks;
  it must not run meaningful morphology interpretation when the artifact fallback
  is active or signal quality is inadequate.
- A3: Useful conservative measurements are median QRS duration, QRS amplitude,
  ST-segment deviation at a fixed post-J offset, and T-wave polarity relative to
  the dominant QRS direction. QT interval measurement is not yet reliable enough
  from the current peak-only pipeline and should remain unimplemented rather than
  overclaimed.
- A4: QRS duration ≥120 ms can be a wide-QRS screening warning; absolute ST
  deviation ≥100 µV can be a significant screening warning; 50–100 µV is a
  borderline/repeat-measurement warning. These are screening thresholds, not
  diagnostic criteria.
- A5: T-wave polarity opposite to a narrow dominant QRS may be a morphology
  warning only when signal quality is adequate; it is not sufficient evidence
  for ischemia or any specific diagnosis.
- A6: Chinese documentation must emphasize single-lead limitations, artifact
  dependence, and the need for clinician/12-lead confirmation.

### Evidence consulted before execution
- `ecg_receiver/core/ecg_signal.py`: current filtering, peak detection,
  artifact fallback, and structured metric emission.
- `ecg_receiver/core/ecg_demo.py`: synthetic P–QRS–T morphology used for tests.
- `ecg_receiver/core/llm_diagnosis.py`: existing Chinese instruction that ST/T
  interpretation must acknowledge single-lead limitations.
- `README_CN.md`: currently documents signal processing and HR logic but has no
  QRST morphology-screening section.
- `tests/test_ecg_signal_artifact.py`: current regression tests cover artifact
  fallback but no morphology screening.

### Planned execution decision
Implement a deterministic beat-template screening helper inside `ecg_signal.py`,
not an ML classifier. Emit machine-readable codes plus Chinese labels. Run it
only when QRS peak evidence is trustworthy; otherwise report `unavailable`.
Expose fields through `compute_ecg_metrics`, `preprocess_for_llm`, the web API,
and the LLM prompt. Add synthetic tests for normal morphology, wide QRS, ST
shift, discordant T waves, artifact fallback, and insufficient signal. Update
`README_CN.md` with a clinically cautious Chinese section.

### In-loop implementation decisions and negative results (2026-11-28)
- External reference check: adult QRS duration is method/lead dependent; AHA/ACCF/HRS
  standardization material describes >110 ms as abnormal in adults and ≥120 ms as
  complete bundle-branch-block territory. ST measurement is conventionally at the
  J point or 40-80 ms after it and is highly sensitive to filtering/reference
  baseline. Decision: use ≥120 ms as the strong warning and 110-120 ms as
  borderline; never label the single-lead ST sign as ischemia/infarction.
- Initial implementation used a 10% R-amplitude threshold for QRS width. Clean
  synthetic high-rate validation produced false morphology abnormalities:
  ST deviation at 90-100 bpm, apparent wide QRS at 120 bpm, and discordant T
  waves at 110/140 bpm. Root cause: T/P waves crowd the fixed measurement window
  at short RR intervals, and the low threshold connected QRS recovery to T-wave
  activity.
- Corrections after that negative result:
  - QRS active-region threshold raised to 15% of dominant R amplitude;
  - T search starts no earlier than 70 ms after the R peak;
  - ST values are accepted only when the T peak is at least 60 ms after the
    J+80 ms measurement point;
  - T polarity voting is disabled when median RR <0.60 s;
  - T polarity aggregation was corrected during self-review to count positive/negative
    vote fractions rather than their signed sum, so a 2/3 majority is not mislabeled mixed;
  - QRST confidence is capped at medium for short RR or incomplete scope.
- Added `qrst_scope` because a normal result is misleading if ST/T could not be
  assessed: `full` means ST and T were assessable; `limited` means only part of
  QRST was assessable. A limited normal label reads “未见明显异常（可评估部分）”.
- The six real artifact-dominated recordings all correctly produce
  `qrst_status=unavailable` / `qrst_scope=unavailable` because the artifact
  fallback means detected peaks are not trustworthy QRS evidence.

### Measured results after QRST implementation (2026-11-28)
Synthetic validation:
- Normal simple QRST synthetic: `normal`, full scope, high confidence,
  QRS width 50 ms, concordant T.
- Wide-QRS synthetic (`qrs_sigma=55 ms`): `abnormal`, `wide_qrs`,
  measured width 146 ms.
- ST-shift synthetic (+150 µV): `abnormal`, `st_positive_deviation`,
  measured +146.5 µV.
- Inverted-T synthetic: `borderline`, `t_wave_discordance` only — deliberately
  not a diagnostic abnormal finding by itself.
- Clean demo 50/70 bpm: normal, full scope, high confidence.
- Clean demo 90/100/110/120/140 bpm: no false positive findings; scope becomes
  limited when ST or T cannot be evaluated reliably.
- Real files win_1 through win_6: all `unavailable` for QRST because
  `heart_rate_method=slow_component`; this confirms artifact-contaminated data
  are not overinterpreted.

Verification:
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. pytest tests/ -x -q -p no:cacheprovider`
  → **13 passed in 0.16-0.25 s across repeated runs**.
- `python3 -m py_compile ecg_receiver/core/ecg_signal.py ecg_receiver/core/llm_diagnosis.py web_app.py`
  passes.
- Flask smoke test on port 5057: `/api/ecg/stream` exposed demo QRST
  `normal`, scope `full`, confidence `high`, QRS 66 ms, ST +1.0 µV,
  concordant T, 13 beats used; HTML contained the QRST tile/rendering logic.
- `git diff --check` passes.

### Adversarial review (QRST change set)
1. **QRS duration remains heuristic.** The 15% amplitude-connected-region method
   can underestimate true width when terminal forces are low-amplitude; a
   borderline/normal width does not exclude conduction disease.
2. **ST measurement is fundamentally limited by filtering.** The 0.5-40 Hz
   clinical monitor band and baseline removal distort slow ST levels. Output is
   a screening deviation, never a standalone ischemia/infarction marker.
3. **Single-lead axis/polarity is unknown.** ST sign is relative to displayed
   polarity; T-wave discordance can be positional or secondary to conduction
   rather than primary repolarization disease.
4. **High-rate coverage is intentionally incomplete.** At RR <0.60 s, T/P
   overlap makes T polarity uncertain and often removes ST measurement; this
   reduces sensitivity but avoids the false positives measured during development.
5. **No QT/QTc is reported.** T-wave end detection is not reliable enough in the
   current pipeline, so prolonged/short QT cannot be screened yet.
6. **Real validation is negative rather than positive.** The available real
   measurements are artifact-dominated and correctly yield unavailable QRST;
   abnormal-path validation is therefore synthetic, not clinical ground truth.

---

## 2026-12-07 — 实测大团波形、质量跳变与 QRST 不可评估诊断

### 目标与深层问题
- 用户报告：demo 波形正常，贴片未明显移动时实测仍常出现“一大团”异常波形；质量在
  Fair/Good/Excellent 间跳变；Fair 且基线漂移时会被提示警惕房颤/频发房性早搏。
- 直接任务：定位并修复项目内可复现的显示、质量判定、QRST 门控或单位传递缺陷。
- 深层问题：**当前界面是否把“采集伪差/显示缩放问题”与“真实节律异常”混在了一起，
  以及质量标签是否真的能阻止不可信波形进入形态学判读？**
- 不扩大范围：不实现房颤/房早诊断，不把单导联算法升级为临床确诊工具。

### 假设（执行前）
- H1：Web Canvas 用整个滚动窗口的 min/max 自动缩放；单个高幅伪差会把正常 QRS
  压成“一团”。若成立，固定临床增益或稳健分位缩放应消除该显示症状。
- H2：质量指标使用全窗 peak-to-peak 与端点基线漂移，可能被局部大伪差抬高或被
  窗口位置掩盖，无法反映局部坏段。若成立，分窗/局部指标应能稳定识别坏段。
- H3：QRST 门控允许 Fair 且 `qrs_peaks`，基线漂移或局部噪声下仍可能输出形态
  结果。若成立，增加质量原因/坏段门控后应返回 unavailable。
- H4：Web AI 路径可能未把 `uv_per_count` 传入 `preprocess_for_llm`，导致实测与
  demo 单位不一致。若成立，同一原始数据经 Web AI 与 live metrics 的质量/QRST
  会不同。
- H5：实测 CSV 的 ~4 Hz 窄脉冲串是采集伪差而非 QRS；软件只能标记不可评估，不能
  据此诊断房颤/房早。

### 证据来源与范围
- 代码：`ecg_signal.py`、`web_app.py`、`templates/index.html`、
  `ecg_receiver/gui_tkinter/components/optimized_plotter.py`、现有测试与 DEBUG 记录。
- 数据：`data/imported_20261128/ecg_measurement_win_1..6.csv`（既有、脱敏 manifest，
  原始 CSV 不提交）及现有 demo 合成信号。
- 仅修改显示/质量/QRST/单位传递中能被测试证实的部分；保留原始数据和临床安全边界。

### 成功标准
1. 至少一条命令可重复判出用户症状（局部伪差导致波形缩放塌缩、质量误判或 QRST 越门）。
2. 修复后同一回归测试由红转绿，既有 50–140 bpm 与伪差回退测试不退化。
3. Web live metrics 与 AI preprocessing 对同一实测单位一致；坏信号下 QRST 明确不可评估。
4. 输出能区分“显示伪差/采集质量差”和“真实节律异常”的操作建议。

### 风险与停止条件
- 风险：固定增益可能裁剪真正高幅 QRS；分窗阈值可能误伤真实心律；更改质量口径
  可能影响既有 synthetic 结果；单导联无法确诊房颤/房早。
- 停止条件：若真实数据与代码无法复现症状，则停止猜测，向用户索取带时间戳的实时
  录屏/CSV；若需要改硬件固件或贴片方案，明确列为未执行项。

### 执行观察与假设判定
- H1 已证实：`templates/index.html` 原来用全窗 min/max 计算增益；单个 5 mV 尖峰会把
  正常 QRS 压扁。新增 `static/ecg_display.js` 后，同一输入保持 10 mm/mV，只将尖峰
  裁剪并标记 `clipped=true`。Tkinter 同步改用 0.5/99.5 分位范围。
- H2 已证实：修复前，clean demo + 单个 5 mV 尖峰、600 µV/0.3 Hz 基线漂移、1 秒
  250 µV 噪声爆发均被评 Excellent。修复后分别因 `extreme_amplitude`、
  `baseline_drift`、`local_noise` 降为 Fair/Poor，QRST 全部 unavailable。
- H3 已证实：真实 win_1 的 2 秒子窗修复前可出现 `qrst_status=borderline`；现在
  2 秒周期伪差窗标记 `periodic_artifact`、`artifact_unresolved`、QRST unavailable。
- H4 已证实：win_4 原始计数直接送 AI 预处理时 `signal_quality=No signal`、
  `peak_to_peak=21.0`；live 为 Fair、256.2 µV。Web/Tkinter 现均传递
  `uv_per_count=12.2`，六个文件实测 `units=ok`。
- H5 保持开放：六个真实文件均含约 3.7–4.1 Hz 窄脉冲串，算法按伪差处理；没有同步
  血氧/监护仪或医师标注，不能把低频心率估计当作临床确诊。

### 实施决策
- 质量评级增加稳健幅值、1 秒分块基线漂移、最差/中位局部差分噪声与极端幅值计数；
  保留原 SNR 作为补充，不再让单一全窗指标决定 Good/Excellent。
- 伪差签名最早在 2 秒即可标记；若 3 秒低频回退不可用，心率报告
  `artifact_unresolved` / `null`，避免把候选峰或同源固件心率当可用值。
- QRST 仅允许 Good/Excellent、无伪差签名、≥6 秒、≥5 个候选 R 峰；Fair 不再进入
  形态学评估。
- LLM prompt 明确禁止把基线漂移/局部噪声/周期伪差下的 RR 不齐解释为房颤或房早。

### 验证结果（已执行）
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. /root/.local/bin/pytest tests/ -q -p no:cacheprovider`
  → **22 passed in 0.47s**。
- `node tests/test_ecg_display.js` → **4 checks passed**。
- `py_compile`（ecg_signal、llm_diagnosis、optimized_plotter、main_window_modern、
  web_app）与 `node --check`、`git diff --check` 全部通过。
- 六个真实 CSV：win_1/2/4/5/6 = Fair，win_3 = Poor；全部
  `qrst_status=unavailable`，质量标记含 `periodic_artifact`，live/AI 单位一致。
- Flask test client：demo stream = 72 bpm / Excellent / normal；真实 win_4 stream =
  Fair / periodic_artifact / slow_component / QRST unavailable。
- 浏览器验证：demo 正常；注入 5 mV 尖峰后增益不变且 clipped；手工注入
  `artifact_unresolved` 指标后显示 Artifact / HR unavailable / QRST N/A。
- 100 次 clean demo 指标计算平均 **6.52 ms/次**。
- 证据工件：`/root/.hermes/cache/scratch/ecg_quality_probe/probe.json`、
  `/root/.hermes/cache/scratch/ecg_verify.py`、`/root/.hermes/cache/scratch/ecg_web_smoke.py`。

### 对抗式审查
1. **非常短暂的噪声仍可能漏标。** 1 秒分块对 <0.1 秒低幅爆发不敏感；极端高幅尖峰
   可由幅值离群捕获，但低幅短爆发需依赖实际 CSV/录屏复核。当前阈值未做临床验证。
2. **市电检测存在保守误报。** clean demo 100/120 bpm 曾触发 mains 标记，QRST 因此
   不可用；这是安全性降低而非漏诊，但仍可能影响可用性，后续应独立改进窄带检测。
3. **稳健显示会裁剪真正高幅波形。** 若真实 QRS 本身超出显示范围，会显示 clipped；
   校准脉冲和提示可识别，但不能替代调整增益/医师判断。
4. **没有硬件金标准。** 真实数据支持“伪差主导”，不支持房颤/房早诊断，也不证明低频
   心率就是真实心率。
5. **更简单方案不足。** 仅提高 SNR 阈值或仅固定显示增益都无法同时解决局部坏段、
   单位错误和 QRST 越门，因此保留分层质量标记与显式门控。

### 执行结论
- 用户报告对应的软件缺陷已复现并修复；真实数据回放、回归测试和浏览器路径均通过。
- 合并前无未解决测试失败。剩余风险主要是硬件层伪差与算法阈值临床验证，不属于本次
  代码修复可消除范围。
- 下一步：用户重新贴片实测并保存 CSV；若仍出现周期尖峰，应检查电极/皮肤/导线/
  供电/地线，而非据此判断房颤或房早。
