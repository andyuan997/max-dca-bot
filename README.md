# MAX 定投機器人

使用 Python 開發，可用 Docker 啟動，定時對 MAX 交易所送出市價買單。

## 功能

- 從 `.env` 讀取 API 金鑰與策略參數
- 依固定小時間隔自動執行
- 支援多個交易對
- 使用市價單買入
- 支援 `DRY_RUN` 試跑模式

## 設定

先建立 `.env`：

```bash
cp .env.example .env
```

範例：

```env
MAX_ACCESS_KEY=你的_ACCESS_KEY
MAX_SECRET_KEY=你的_SECRET_KEY
DCA_INTERVAL_HOURS=24
DCA_ORDERS=btc/twd:0.0001,eth/twd:0.0037
DRY_RUN=true
```

參數說明：

- `DCA_INTERVAL_HOURS`：每幾小時執行一次
- `DCA_ORDERS`：要買的交易對與數量，可多筆
- `DRY_RUN=true`：只模擬，不真的下單
- `DRY_RUN=false`：正式下單

`DCA_ORDERS` 也支援 JSON：

```env
DCA_ORDERS=[{"market":"btc/twd","volume":"0.0001"},{"market":"eth/twd","volume":"0.0037"}]
```

目前 `volume` 代表買入的幣量，例如 `btc/twd:0.0001` 表示買 `0.0001 BTC`。

## 啟動

```bash
docker compose up --build
```

背景執行：

```bash
docker compose up -d --build
```

停止：

```bash
docker compose down
```

## 注意

- 第一次建議先用 `DRY_RUN=true`
- 不要把 `.env` 提交到 git
- 如果 API 金鑰外流，請立即到 MAX 後台撤銷並重建
