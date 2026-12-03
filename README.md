# Angel One AI NIFTY & SENSEX Options Signal System (Read-Only)

Windows-first algorithmic options signal, risk-management, paper-trading, and backtesting system for **NIFTY 50** and **BSE SENSEX** using **Angel One SmartAPI**, **FastAPI**, **SQLite**, **React**, **Tailwind CSS**, and **TradingView Lightweight Charts**.

> **IMPORTANT SAFETY NOTICE**
> - **Read-only & manual-execution only**: Zero order placement, modification, cancellation, or funds-transfer routes exist.
> - **No profit guarantees**: Option buyers can lose 100% of the premium. The ₹700 daily profit target is strictly aspirational and never drives signal generation.
> - **Live signal gating**: When Angel One SmartAPI is unauthenticated, disconnected, or stale, the terminal displays `FEED OFFLINE` and emits `NO TRADE`.

---

## Architecture

### Backend (`backend/app/`)
- `config.py` — Typed settings from `backend/.env` (credentials stay server-side only).
- `smartapi_auth.py` — Phase 1: TOTP + `SmartConnect` authentication, token refresh, masked profile status.
- `instrument_master.py` — Phase 2/3: Downloads, caches, and validates `OpenAPIScripMaster.json` (no hardcoded tokens, expiries, strikes, or lot sizes).
- `websocket_manager.py` — Phase 2: `SmartWebSocketV2` streaming, automatic exponential reconnection, heartbeat & stale-data detection, binary paise normalization.
- `market_data.py` — Phase 2: Rate-limited historical OHLCV (`1m`, `5m`, `15m`), REST quote backup, IST market session & exchange holiday validation.
- `option_chain.py` — Phase 3: CE/PE strike ladder, OI, ΔOI, PCR, strike S/R, bid/ask spread, liquidity filter, Angel One `optionGreek` + Black-Scholes fallback.
- `indicators.py` — Phase 4: Multi-timeframe (`1m`, `5m`, `15m`) EMA 9/21, VWAP, RSI 14, MACD, Supertrend, ADX, ATR, ORB, PDH/PDL, HH/HL/LH/LL, candle patterns, false breakout & sideways detection.
- `signal_engine.py` — Phase 4/9: Transparent weighted scoring (`BUY CE` / `BUY PE` / `NO TRADE`), contract selector, duplicate signal cooldown, full Signal Output payload.
- `risk_manager.py` — Phase 5: Hard ₹5,000 capital limits (1% max risk/trade, 2% max daily loss, max 1 open position, max 2 trades/day, R:R >= 1:2, full Indian brokerage + STT + exchange + SEBI + IPFT + stamp duty + GST + slippage).
- `backtester.py` — Phase 7: Causal no-lookahead simulator across trending, sideways, volatile, and mixed regimes with 60/40 out-of-sample and 3-fold walk-forward validation.
- `database.py` — SQLite WAL persistence for candles, signals, paper trades, daily risk state, backtest runs, and system audit events.
- `main.py` — FastAPI loopback server (`127.0.0.1:8000`).

### Frontend (`frontend/src/`)
- React + Vite + Tailwind CSS + TradingView Lightweight Charts (`App.jsx`, `components/IndexChart.jsx`, `SignalCard.jsx`, `OptionChainPanel.jsx`, `RiskJournalPanel.jsx`, `BacktestPanel.jsx`).

---

## Windows Setup Instructions (PowerShell)

### 1. Backend setup
```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env   # if .env does not exist yet
```
If script execution is blocked in PowerShell:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 2. Configure Angel One SmartAPI credentials (`backend/.env`)
Open `backend/.env` locally in an editor (never paste credentials into chat, frontend code, or git):
```ini
ANGEL_API_KEY=your_api_key
ANGEL_CLIENT_CODE=your_client_code
ANGEL_PIN=your_4_digit_pin
ANGEL_TOTP_SECRET=your_base32_totp_secret
```
Optional: set `OPENAI_API_KEY` for AI snapshot commentary.

### 3. Start the Backend
```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
Verify health at `http://127.0.0.1:8000/api/health` and OpenAPI docs at `http://127.0.0.1:8000/docs`.

### 4. Frontend setup & launch (new PowerShell)
```powershell
cd frontend
npm install
Copy-Item .env.example .env   # if .env does not exist yet
npm run dev
```
Open `http://localhost:5173`.

---

## Phased Connection & Validation Workflow
1. **Phase 1 (Auth)**: Click **Connect Angel One** in the dashboard (or `POST /api/angel/connect`). Confirm `authenticated: true` and `client_code_masked`.
2. **Phase 2 (Live Feed)**: Confirm `feed_status` switches from `FEED OFFLINE` to `LIVE`, and NIFTY/SENSEX spot LTP + `1m`/`5m`/`15m` candles appear.
3. **Phase 3 (Option Chain)**: Open the **Option Chain** tab and verify CE/PE LTP, OI, ΔOI, bid/ask spread, and lot sizes match NSE/BSE specs.
4. **Phases 4–6 (Signals & Risk)**: Observe live `BUY CE` / `BUY PE` / `NO TRADE` cards. Note: with ₹5,000 capital and a strict 1% (₹50) per-trade loss cap, single-lot options whose stop-loss + statutory round-trip charges exceed ₹50 will be safely rejected as `NO TRADE`.
5. **Phases 7–8 (Backtest & Paper Trade)**: Run walk-forward backtests in **Backtester & System Logs**, then complete at least **20 paper-trading sessions** in the **Trade Journal** before considering manual live deployment.

---

## Running Automated Tests
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
And for the frontend production build:
```powershell
cd frontend
npm run build
```
