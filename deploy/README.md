# 開機服務 / Boot services

`validated-units/` 記錄感測服務、影像服務及兩者共用的啟動目標。三份設定指向板端版本 `service-v1.5m70koqx`；部署到另一塊板時，由安裝器依該板的版本目錄產生設定。

The two services and their shared target reference the recorded deployment directory. On another board, the installer generates units for that board's service directory.

安裝器在 [`bringup/board/install_interaction_boot.py`](../bringup/board/install_interaction_boot.py)，輸入程式在 [`manual-baseline/`](../bringup/board/manual-baseline/)。安裝器以手動基準檔產生服務副本，套用操作提示與診斷訊息，並核對模型與韌體版本。舊設定保留供對照。

The installer creates a versioned service copy and checks the expected model/firmware identities.

感測服務：自動空秤歸零、裝置就緒、SIGUSR1 重新歸零、不自動重啟。影像服務：等待感測服務、檢查 Hailo／攝影機、有限次數的失敗重試。應用紀錄每檔 8 MiB、保留三份輪替備份，服務輸出送至系統日誌。

Sensing performs startup tare and signal-driven re-tare without automatic restarts. Vision uses device readiness and bounded retries. Application log files rotate at 8 MiB with three backups; service output goes to the journal.
