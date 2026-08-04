# MAX 定投機器人＋Telegram 每日資金日報

使用 Python 開發。每天台北時間 09:00 先執行 MAX 定投，確認訂單結果並通知 Telegram，最後發送買入後的資金日報。

## 功能

- 從 `.env` 讀取 API 金鑰與策略參數
- 每天台北時間 09:00 固定執行
- 支援多個交易對
- 使用市價單買入
- 支援 `DRY_RUN` 試跑模式
- 每筆訂單確認成交後，立即將成交數量、均價與成交金額送到 Telegram
- 全部定投處理完成後，再將 MAX 資金狀態送到 Telegram 群組
- 資金日報只顯示現貨幣種數量、台幣估值，以及有鎖定或理財部位時的明細
- 買後資金日報讀取或 Telegram 發送失敗時，預設間隔 5 分鐘重試，最多 3 次；購買本身不會自動重送

## 設定

先建立 `.env`：

```bash
cp .env.example .env
```

範例：

```env
MAX_ACCESS_KEY=你的_ACCESS_KEY
MAX_SECRET_KEY=你的_SECRET_KEY
DCA_ORDERS=btc/twd:0.0001,eth/twd:0.0037
DRY_RUN=true

TELEGRAM_BOT_TOKEN=你的_BOT_TOKEN
TELEGRAM_CHAT_ID=你的_群組_CHAT_ID
DAILY_REPORT_TIME=09:00
DAILY_REPORT_TIMEZONE=Asia/Taipei
REPORT_QUOTE_CURRENCY=twd
```

參數說明：

- `DCA_ORDERS`：要買的交易對與數量，可多筆
- `DRY_RUN=true`：只模擬，不真的下單
- `DRY_RUN=false`：正式下單
- `TELEGRAM_BOT_TOKEN`：Telegram BotFather 產生的 token
- `TELEGRAM_CHAT_ID`：要接收日報的群組 ID
- `DAILY_REPORT_TIME`：每日「購買後發日報」時間，24 小時制 `HH:MM`
- `DAILY_REPORT_TIMEZONE`：排程時區，預設 `Asia/Taipei`
- `REPORT_QUOTE_CURRENCY`：總資產估值幣別，目前預設 `twd`
- `DAILY_REPORT_MAX_ATTEMPTS`：單次排程最多嘗試次數，預設 `3`
- `DAILY_REPORT_RETRY_MINUTES`：失敗後重試間隔，預設 `5`
- `ORDER_CONFIRM_TIMEOUT_SECONDS`：等待 MAX 確認訂單成交的秒數，預設 `30`
- `ORDER_CONFIRM_POLL_SECONDS`：查詢訂單狀態的間隔秒數，預設 `1`
- `POST_TRADE_REPORT_DELAY_SECONDS`：交易完成後等待帳戶餘額更新的秒數，預設 `2`

舊的 `DCA_INTERVAL_HOURS` 只為相容既有 `.env` 保留，現在不再控制排程。

`DCA_ORDERS` 也支援 JSON：

```env
DCA_ORDERS=[{"market":"btc/twd","volume":"0.0001"},{"market":"eth/twd","volume":"0.0037"}]
```

目前 `volume` 代表買入的幣量，例如 `btc/twd:0.0001` 表示買 `0.0001 BTC`。

## Telegram 設定來源

目前 `docker-compose.yml` 會將這兩份設定合併給定投與日報服務：

1. 專案內的 `.env`：MAX API 與定投設定。
2. `/Users/yuanweiqian/Desktop/加密貨幣研究/fwdi_monitor/.env`：現有的 Telegram bot token 與 chat ID。

若要移到其他主機，可以將 Telegram 兩個變數放進新主機的 `.env`，並把 `docker-compose.yml` 中第二個 `env_file` 路徑改成新位置或移除。

## 每日執行順序

每天 09:00 依序執行：

1. 依 `DCA_ORDERS` 逐筆送出市價買單。
2. 最多等待 30 秒，向 MAX 查詢每筆訂單的最終狀態。
3. 只有 `state=done` 且 `executed_volume>0` 才發送 Telegram「購買成功」通知；其他狀態只記錄於服務日誌。
4. 每筆訂單使用當天唯一的 `client_oid`，網路回應不明或服務重啟時會先查詢原訂單，避免重複購買。
5. 所有訂單處理完畢後重新讀取餘額，發送買入後的資金日報。

日報發送失敗只會重試日報，不會重新執行購買。

## 日報顯示方式

- 每個幣種的現貨總量為 `balance + locked + staked`
- 每個幣種使用 MAX 最新成交價換算成 TWD
- 有 `locked` 或 `staked` 時，額外顯示可用、鎖定與放貸／理財數量
- 不再顯示總淨值、百分比、槓桿錢包或估值提醒段落

MAX 官方 API 的欄位名稱是 `staked`，日報將它標示為「放貸／理財質押」；這個數字代表 MAX 歸類為 staked 的資產，不一定等同於傳統的個人間放貸。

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

`bot` 服務會同時負責每日定投、成交通知與買後資金日報。

只預覽當前日報，不發送 Telegram：

```bash
docker compose run --rm bot python -m app.daily_report --preview
```

立即發送一次資金日報（不購買），不等到 09:00：

```bash
docker compose run --rm bot python -m app.daily_report --once
```

重建並安全切換新版排程：

```bash
docker compose up -d --build --no-deps bot
```

## 注意

- 第一次建議先用 `DRY_RUN=true`
- `bot` 容器啟動後只會等待下一個排程時間，不會因重啟而立即下單
- 不要把 `.env` 提交到 git
- `.dockerignore` 會排除 `.env`，避免 API 金鑰被包進 Docker image
- 如果 API 金鑰外流，請立即到 MAX 後台撤銷並重建
