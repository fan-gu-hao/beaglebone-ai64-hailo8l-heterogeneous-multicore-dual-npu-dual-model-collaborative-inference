# 開發紀錄 / Development notes

[首頁 / Home](../README.md)

| 現場觀察 / Observation | 設計決策 / Design decision |
|---|---|
| 舊 I2C 列舉路徑不存在 / Old sysfs path absent | 從實際裝置樹找 `i2c@2020000`，再映射匯流排；避免寫死編號 / Resolve the controller through the live device tree. |
| GPIO 名稱與核心編號不固定 / Enumeration is unstable | 以控制器名稱、偏移與 pinmux 查核；Linux 保留 GPIO，R5F 控制時序 / Validate ownership and offsets rather than assuming enumeration order. |
| HX711 精密重量校正不穩 / Mass calibration drift | 秤台以原始計數、遲滯與去抖判斷有無物品；不輸出公克讀值 / Use raw-count thresholds, hysteresis and debouncing for occupancy; do not report grams. |
| R5F 暖重啟後 RPMsg 消失或 -19 / Warm restart failures | 單次 sysfs 寫入、明確狀態處理；感測服務不盲目重試，必要時重啟板子 / Avoid restart loops; preserve failure visibility. |
| Hailo Python 模組未安裝 / Missing Python runtime binding | 使用既有 HailoRT C++ 標頭與程式庫，經管線與 Python 應用通訊 / Use a native worker with a narrow IPC contract. |
| 量化後杯子／手機分數降低 / Quantized score shifts | 按類別比較浮點與量化框，分開記錄分析門檻與板端門檻；保留率以浮點框為基準 / Compare boxes by class and distinguish analysis from deployment thresholds; retention uses floating-point boxes as its reference. |
| TI 浮點模型只有主機模擬可用 / FP32 target allocation warning | 主機用浮點模擬核對算子；板端使用 INT8 目標圖，啟動前核對資料流與記憶體保留區 / Check operators in host FP32 emulation; use the INT8 target graph on the board and verify its dataflow and memory reservations. |
| C71 編譯找不到標準標頭 / Missing standard headers | 修正 C7000 工具鏈 include 路徑，先驗證介面再連結 / Verify the include path and interface object before linking. |
| C71 向量表與程式區配置 / Vector placement | 獨立 16 KiB 向量槽，維持區域終點與對齊，逐段檢查 ELF / Validate segment ownership and alignment. |
| 模型需要額外 DDR／MSMC / Runtime memory demand | 裝置樹、連結器、快取及配置一致；重開機後驗證 Linux 已讓出記憶體 / Validate live reservations before loading firmware. |
| 固定測試圖不能證明動態傳圖 / Fixed-image-only test | 增加 V2 分塊輸入、CRC32、原圖／翻轉／恢復比較 / Validate externally supplied input and repeatability. |
| 骨架閃爍與換人 / Joint jitter and identity switching | 人物框追蹤、One Euro、門檻遲滯、短暫保留及重新取得 / Temporal stability with explicit freshness. |
| 物品先放上，影像類別稍晚才可靠 / Sensor/vision timing gap | 放置事件等待穩定類別；逾時保留未確認事件 / Preserve sensor truth while waiting briefly for naming. |
| 手腕保留點會形成假線索 / Held joints can mislead | 顯示保留與當次有效觀察分開，只有新鮮點進入時間窗 / Separate visual continuity from event evidence. |
| 手動開終端才能展示 / Interactive launch dependency | 版本化服務副本、裝置就緒、開機空秤歸零、紀錄輪替、重啟後驗證 / Convert the validated workflow into boot services. |

遇到問題時，先辨認發生層級：編譯與連結看建置紀錄，遠端核心啟動看板端紀錄，關節定位看量化比較，整合服務看開機健康報告。各項結果涵蓋的輸入與條件見[實測結果與證據](validation.md)。

Use build logs for compile or link errors, board records for remote-core startup, quantization comparisons for joint localization, and the boot health report for service behavior. See [measurements and evidence](validation.md) for the inputs and conditions of each test.
