# 板端應用 / Board application

板端有兩個服務入口：[`interaction_actions.py`](interaction_actions.py) 將姿態、荷重與事件整合至網頁，[`interaction_sensors.py`](interaction_sensors.py) 擷取感測資料。這裡的程式以開機驗證版本為基準；操作提示與診斷文字採用目前的介面用語。

The web service starts at `interaction_actions.py`, and the sensor service starts at `interaction_sensors.py`. Sources are based on the boot-validated version; operator prompts and diagnostic messages use the current interface wording.

`support/c71_pose_selftest.py` 提供 C71 用戶端使用的 RPMsg／remoteproc 輔助。其直接執行模式屬於早期固定影像自我測試，需要當時的資產與報告；目前即時服務僅匯入所需支援函式。

The support script provides RPMsg/remoteproc helpers. Its standalone entry point is an earlier fixed-image test requiring its own historical assets; the live client reuses helper functions.

服務使用 `/home/debian/interaction_demo` 與 `/home/debian/pose_demo` 路徑，以及已驗證的硬體識別。操作方式與可重建範圍請看[操作文件](../docs/operations.md)。

The current code retains deployment-specific paths and hardware identity. See the operations document before adapting it to another workspace or camera.
