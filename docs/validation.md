# 實測結果與證據 / Measurements and evidence

[首頁 / Home](../README.md)

## 證據類型 / Evidence types

- **原始報告 / Original reports**：`evidence/` 內從開發環境收錄的 JSON；`provenance/source-manifest.json` 保留原文雜湊。
- **終端紀錄摘要 / Terminal record summary**：下列 Hailo 串流與 C71 外部影像數據摘自板端終端輸出；與原始 JSON 報告分列。
- **倉庫檢查 / Repository checks**：本倉庫提供來源校驗、語法／連結檢查及主機邏輯測試。它們不取代板端測試。

Original JSON reports are preserved verbatim. Hardware figures summarized from supplied terminal output are identified as such; repository checks are separate and do not imply a new board run.

## Hailo

| 測試 / Test | 結果 / Result |
|---|---|
| PyTorch 與 ONNX／bus | 框最大差 0.00396729 像素；分數最大差 0.00000472 |
| PyTorch 與 ONNX／zidane | 框最大差 0.00317383 像素；分數最大差 0.00000748 |
| 編譯 / Compilation | HAILO8L、3 contexts、9,403,484 bytes、221.6 s |
| 板端串流 / Board streaming | 702 frames，139.45 frames/s，約 5 s |

來源 / Sources：[匯出報告](../evidence/hailo/export-report.json)、[編譯報告](../evidence/hailo/compile-report.json)；串流數字來自 `hailortcli run --time-to-run 5 --batch-size 1` 的提供紀錄。

128 張分離影像的轉換比較，浮點與量化顯示門檻皆 0.35、同類框 IoU 至少 0.5 / Comparison on 128 held-out images, score 0.35 on both models and same-class IoU ≥ 0.5:

| 類別 / Class | 浮點框 / FP | 量化框 / Quantized | 配對 / Matched | 浮點框保留率 / FP retention |
|---|---:|---:|---:|---:|
| 人 / Person | 121 | 122 | 117 | 96.7% |
| 瓶子 / Bottle | 6 | 6 | 6 | 100.0% |
| 杯子 / Cup | 9 | 8 | 6 | 66.7% |
| 手機 / Phone | 33 | 24 | 23 | 69.7% |

在分析中把量化分數門檻降至 0.25，手機配對數增至 32/33。**板端偵測器使用 0.35 初篩；融合分類使用 0.45。** 表中保留率的分母是浮點模型的框數，而非人工標註的物品數。瓶子與杯子樣本較少，這些比例只反映此批影像的轉換差異。

At a quantized threshold of 0.25, 32/33 phone boxes matched in the analysis. The deployed detector uses 0.35 and event fusion uses 0.45. Retention is the fraction of floating-point boxes that matched, not accuracy against human labels. Bottle and cup counts are small.

## TI 與 C71 / TI and C71

浮點 ONNX 與 TI 主機模擬的三組數值比對最大差小於 8 × 10⁻⁷；灰階及隨機輸入用來查核算子／數值相容性，不衡量真實姿態品質。

Three grey/random-input comparisons show maximum FP32 differences below 8 × 10⁻⁷. These test numerical compatibility, not pose semantics.

量化後實拍裁切的報告保留以下結果 / Quantized real-crop report:

| 範圍 / Group | 浮點可信點 / FP confident | 量化可信點 / Quantized confident | 位移 ≤ 8 px / Within 8 px | 平均位移 / Mean shift |
|---|---:|---:|---:|---:|
| 全部關節 / All | 365 | 316 | 280 | 6.923 px |
| 肩肘腕 / Upper-limb | 162 | 147 | 122 | 7.389 px |
| 手腕 / Wrists | 56 | 48 | 44 | 6.603 px |

產生[量化驗證報告](../evidence/pose/pose-validation-report.json)的[主機比較程式](../model-pipelines/pose/evaluate_tidl_pose.py)固定寫入 `quality_accepted=false` 與 `ti_hardware_verified=false`。這兩個欄位不依表中的數值自動判定品質，也不代表板端測試結果。下列板端紀錄另行驗證傳圖、推論及讀回；姿態平滑改善顯示穩定性，不改變表中的定位誤差。

The host comparison script writes both flags as false; neither is calculated from the localization metrics or from a board run. The board records below test transport, inference and readback separately. Display smoothing does not change the localization errors reported in the table.

板端輸入與量測結果 / Board inputs and measurements:

- 單張參考：讀回全部 52,224 個 INT8，反量化最大差 `5.960464477539063e-08`，17 個熱圖峰值座標皆相同。
- 依序送入原圖、左右翻轉圖及同一張原圖；再次輸入原圖時，C71 輸出與 TI 參考結果一致。
- 傳圖 37.7～38.0 毫秒；推論請求往返 7.6～7.7 毫秒。
- 即時整合時觀察傳圖約 42～57 毫秒、請求往返約 7.8～10 毫秒；受整體工作負載影響。

The full reference output and original/flip/original tests validate transport and repeatability. Reported request latency includes protocol/service overhead. The records do not isolate MMA kernel time or measure energy use.

## 感測與開機 / Sensing and boot

HX711 早期三段測試中，空秤中位數 -186722、載入 -142206、卸載 -186679；載入差 44516、卸載偏移 43。這是原始計數的存在感測測試，不是重量校正。R5F 回報時脈脈衝最大計時 5 微秒。

The initial load test measured raw-count separation and return-to-zero, not calibrated mass. Firmware-reported pulse timing reached 5 µs in the supplied run.

[開機健康報告](../evidence/board/boot-validation.json)確認感測／影像服務 active、R5F／C71 running、溫度與有無資料有效，以及兩次讀取之間影格有前進。顯示速度為 9.7 張／秒；其他操作紀錄約 9.9～10.1 張／秒。

The collected boot report verifies both services, both remote cores, valid sensor data and frame advancement. It reports 9.7 frames/s; other demonstration observations were approximately 9.9–10.1 frames/s.

## 適用範圍與量測邊界 / Operating and measurement scope

| 項目 / Area | 本頁數據的適用範圍 / What the measurements cover |
|---|---|
| 影像與姿態 / Vision and pose | 單人、單一秤台物品；比較浮點與量化輸出。資料沒有人工標註，不提供 COCO AP／mAP 或多人追蹤評估。 / One person and one platform object; conversion comparisons without ground-truth annotations, COCO AP/mAP or multi-person tracking evaluation. |
| 互動與感測 / Interaction and sensing | 荷重表示秤台有無物品；手腕接近是影像線索，沒有接觸真值。紅外線讀值是視野內表面溫度。測試不涵蓋精密秤重或溫度與影像的空間配準。 / Load indicates occupancy; wrist proximity is a visual cue without contact ground truth. Infrared readings describe surface temperature in the sensor's field of view. Precision mass and image-to-temperature registration are outside these tests. |
| 部署與耐久性 / Deployment and endurance | 開機紀錄對應文件列出的板子、核心與套件版本；量測不涵蓋長時間耐久性或跨版本相容性。 / Boot records apply to the documented board, kernel and SDK versions. Long-duration endurance and compatibility across SDK versions are outside the measured scope. |
