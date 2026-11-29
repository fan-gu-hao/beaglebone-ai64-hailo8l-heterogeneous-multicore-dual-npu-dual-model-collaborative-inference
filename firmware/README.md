# 遠端核心韌體 / Remote-core firmware

- [`r5f/pdk-overrides/`](r5f/pdk-overrides/)：HX711 mcu2_0，FreeRTOS，建置目標 `ipc_echo_test_freertos`。
- [`c71/pdk-overrides/`](c71/pdk-overrides/)：TIDL c7x_1，SYS/BIOS，建置目標 `ipc_echo_test_tirtos`。
- [`c71/tools/`](c71/tools/)：TIDL 介面與模型描述檢查工具。

兩份覆寫目錄屬於不同工作樹，不能合併後同時覆寫同一份 PDK。請保留完整 SDK，將相對 `ti/` 路徑套用到對應 `pdk/packages/`；此處只收錄本次目標需要的來源，非完整 PDK。

The R5F and C71 overrides belong to separate worktrees. Do not merge both into one PDK tree. Apply relative `ti/` paths to the respective `pdk/packages/` copy of the complete SDK.

C71 的外部影像傳輸使用第二版協定（V2），收發邏輯在 `bb_pose_transport_v2.inc`。`bb_pose_assets.h` 宣告模型與測試資產；建置時需從本機模型封裝和測試資料產生對應的 `.c` 陣列。請在指定的 PDK 工作樹中執行[主機建置腳本](../model-pipelines/pose/)；腳本依前一階段的報告及產物雜湊選取輸入。

C71 receives external frames through the V2 transport. Generate the C asset arrays from the local model package and test data. Run the host scripts in their specified PDK worktrees; each stage checks the previous stage's report and artifacts.

本目錄只提供上述 R5F 與 C71 目標的配置。A72、C66 及其他 R5F／作業系統配置不隨庫散布，排除清單與 SHA256 位於 [`source-manifest.json`](../provenance/source-manifest.json)。

Unused processor/OS variants are excluded and listed with hashes in the provenance manifest.
