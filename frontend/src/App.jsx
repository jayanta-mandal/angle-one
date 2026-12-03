import { useEffect, useState } from "react";
import {
  Activity,
  BrainCircuit,
  CandlestickChart,
  RefreshCw,
  ShieldCheck,
  Wifi,
  WifiOff,
  AlertTriangle,
} from "lucide-react";
import {
  analyzeMarket,
  closePaperTrade,
  connectAngel,
  disconnectAngel,
  getBacktestHistory,
  getCandles,
  getCurrentSignals,
  getFeedStatus,
  getHealth,
  getIndicatorsMtf,
  getMarket,
  getOptionChain,
  getRiskStatus,
  getSignalHistory,
  getSystemEvents,
  getTrades,
  openPaperTrade,
} from "./api";
import IndexChart from "./components/IndexChart";
import SignalCard from "./components/SignalCard";
import OptionChainPanel from "./components/OptionChainPanel";
import RiskJournalPanel from "./components/RiskJournalPanel";
import BacktestPanel from "./components/BacktestPanel";

function KpiCard({ label, value, sub, tone = "neutral" }) {
  const color =
    tone === "good"
      ? "text-emerald-300"
      : tone === "bad"
      ? "text-rose-300"
      : tone === "warn"
      ? "text-amber-300"
      : "text-slate-100";
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4">
      <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{label}</div>
      <div className={`mono mt-1.5 text-xl font-semibold ${color}`}>{value ?? "—"}</div>
      <div className="mt-1 text-[11px] text-slate-400">{sub}</div>
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("overview");
  const [health, setHealth] = useState(null);
  const [market, setMarket] = useState(null);
  const [feedState, setFeedState] = useState(null);
  const [riskStatus, setRiskStatus] = useState(null);
  const [signalsResp, setSignalsResp] = useState(null);
  const [signalsHistory, setSignalsHistory] = useState([]);
  const [tradesData, setTradesData] = useState(null);
  const [backtestHistory, setBacktestHistory] = useState([]);
  const [events, setEvents] = useState([]);

  const [niftyInterval, setNiftyInterval] = useState("5m");
  const [sensexInterval, setSensexInterval] = useState("5m");
  const [niftyCandles, setNiftyCandles] = useState([]);
  const [sensexCandles, setSensexCandles] = useState([]);
  const [niftyMtf, setNiftyMtf] = useState(null);
  const [sensexMtf, setSensexMtf] = useState(null);

  const [ocSymbol, setOcSymbol] = useState("NIFTY");
  const [optionChain, setOptionChain] = useState(null);

  const [message, setMessage] = useState("");
  const [analysis, setAnalysis] = useState("");
  const [busy, setBusy] = useState(false);

  async function refreshAll() {
    try {
      const [h, m, fs, rs, sig, sh, tr, nc, sc, nmtf, smtf, oc, bth, ev] = await Promise.all([
        getHealth(),
        getMarket(),
        getFeedStatus(),
        getRiskStatus(),
        getCurrentSignals(),
        getSignalHistory(),
        getTrades(),
        getCandles("NIFTY", niftyInterval),
        getCandles("SENSEX", sensexInterval),
        getIndicatorsMtf("NIFTY"),
        getIndicatorsMtf("SENSEX"),
        getOptionChain(ocSymbol),
        getBacktestHistory(),
        getSystemEvents(),
      ]);
      setHealth(h);
      setMarket(m);
      setFeedState(fs);
      setRiskStatus(rs);
      setSignalsResp(sig);
      setSignalsHistory(sh.signals || []);
      setTradesData(tr);
      setNiftyCandles(nc.candles || []);
      setSensexCandles(sc.candles || []);
      setNiftyMtf(nmtf);
      setSensexMtf(smtf);
      setOptionChain(oc);
      setBacktestHistory(bth.runs || []);
      setEvents(ev.events || []);
    } catch {
      setMessage("Backend unavailable. Start FastAPI on 127.0.0.1:8000.");
    }
  }

  useEffect(() => {
    refreshAll();
    const timer = setInterval(refreshAll, 5000);
    return () => clearInterval(timer);
  }, [niftyInterval, sensexInterval, ocSymbol]);

  async function handleConnect() {
    setBusy(true);
    setMessage("");
    try {
      const res = await connectAngel();
      setMessage(res.message || "SmartAPI connected.");
      await refreshAll();
    } catch (e) {
      setMessage(e?.response?.data?.detail || "Connection failed. Check backend .env credentials.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDisconnect() {
    setBusy(true);
    try {
      await disconnectAngel();
      setMessage("Feed disconnected (FEED OFFLINE).");
      await refreshAll();
    } finally {
      setBusy(false);
    }
  }

  async function handleLogPaperTrade(sig) {
    setBusy(true);
    setMessage("");
    try {
      await openPaperTrade({
        signal_uid: sig.signal_uid,
        mode: "paper",
        index_name: sig.index,
        decision: sig.decision,
        option_symbol: sig.option_symbol,
        instrument_token: sig.instrument_token,
        strike_price: sig.strike_price,
        option_type: sig.decision === "BUY CE" ? "CE" : "PE",
        expiry: sig.expiry,
        lot_size: sig.lot_size,
        entry_price: sig.suggested_entry,
        stop_loss: sig.stop_loss,
        target_1: sig.target_1,
        target_2: sig.target_2,
        notes: "Logged from signal card for paper validation",
      });
      setMessage(`Paper trade logged for ${sig.option_symbol}.`);
      await refreshAll();
    } catch (e) {
      setMessage(e?.response?.data?.detail || "Could not log paper trade.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCloseTrade(tradeId, exitPrice) {
    setBusy(true);
    try {
      await closePaperTrade(tradeId, { exit_price: exitPrice, exit_reason: "MANUAL_CLOSE" });
      setMessage(`Closed trade #${tradeId} at ₹${exitPrice}.`);
      await refreshAll();
    } catch (e) {
      setMessage(e?.response?.data?.detail || "Failed to close trade.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunAI() {
    setBusy(true);
    setAnalysis("");
    try {
      const r = await analyzeMarket("NIFTY", market || {});
      setAnalysis(r.analysis || r.message || "No analysis returned.");
    } catch {
      setAnalysis("AI request failed. Check OpenAI configuration.");
    } finally {
      setBusy(false);
    }
  }

  const isLive = Boolean(feedState?.is_live);
  const niftySignal = signalsResp?.signals?.NIFTY;
  const sensexSignal = signalsResp?.signals?.SENSEX;
  const tf5Nifty = niftyMtf?.timeframes?.["5m"];
  const tf5Sensex = sensexMtf?.timeframes?.["5m"];

  return (
    <div className="min-h-screen px-4 py-5 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl space-y-5">
        {/* Top Bar */}
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800/80 pb-4">
          <div className="flex items-center gap-3">
            <div className="grid h-11 w-11 place-items-center rounded-xl bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
              <CandlestickChart className="h-6 w-6" />
            </div>
            <div>
              <div className="text-base font-extrabold tracking-wide text-slate-100">
                MARKETPULSE <span className="text-emerald-400">AI</span>
              </div>
              <div className="text-[11px] font-medium tracking-wider text-slate-400">
                NIFTY & SENSEX OPTIONS • READ-ONLY MANUAL EXECUTION TERMINAL
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-bold ${
                isLive
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : "border-rose-500/40 bg-rose-500/15 text-rose-300"
              }`}
            >
              {isLive ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
              {feedState?.feed_status || "FEED OFFLINE"}
            </span>
            <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1 text-xs font-semibold text-slate-300">
              <ShieldCheck className="mr-1 inline h-3.5 w-3.5 text-emerald-400" />
              READ-ONLY
            </span>
            <span className="mono text-xs text-slate-400">
              Updated: {market?.updated_at ? new Date(market.updated_at).toLocaleTimeString() : "—"}
            </span>
            {!isLive ? (
              <button
                onClick={handleConnect}
                disabled={busy}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {busy ? "Connecting..." : "Connect Angel One"}
              </button>
            ) : (
              <button
                onClick={handleDisconnect}
                disabled={busy}
                className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
              >
                Disconnect
              </button>
            )}
            <button
              onClick={refreshAll}
              className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:bg-slate-800"
              title="Refresh"
            >
              <RefreshCw className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Risk Disclaimer & Status Banner */}
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/30 bg-amber-950/20 px-4 py-2.5 text-xs text-amber-200">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
            <span>
              Profits are uncertain and option buyers can lose 100% of premium. Daily ₹700 target is{" "}
              <strong>aspirational only</strong>. No automatic order execution exists.
            </span>
          </div>
          <span className="mono text-[11px] text-amber-300/90">
            Session: {feedState?.market_session?.status || "CHECKING"} ({feedState?.market_session?.ist_time || "—"})
          </span>
        </div>

        {message && (
          <div className="rounded-lg border border-sky-500/40 bg-sky-950/30 px-4 py-2.5 text-xs text-sky-200">
            {message}
          </div>
        )}

        {/* Account Capital & P&L KPIs */}
        <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <KpiCard
            label="Account Capital"
            value={`₹${riskStatus?.initial_capital ?? 5000}`}
            sub="Initial capital"
          />
          <KpiCard
            label="Available Balance"
            value={`₹${riskStatus?.available_balance ?? 5000}`}
            sub="After open margin"
          />
          <KpiCard
            label="Today Realised P&L"
            value={`₹${riskStatus?.realised_pnl ?? 0}`}
            tone={(riskStatus?.realised_pnl ?? 0) >= 0 ? "good" : "bad"}
            sub="Net of charges"
          />
          <KpiCard
            label="Today Unrealised P&L"
            value={`₹${riskStatus?.unrealised_pnl ?? 0}`}
            sub={`Open pos: ${riskStatus?.open_positions_count ?? 0}/${riskStatus?.max_simultaneous_positions ?? 1}`}
          />
          <KpiCard
            label="Profit Aspiration"
            value={`₹${riskStatus?.daily_profit_aspiration ?? 700}`}
            tone="warn"
            sub="Aspirational • Not guaranteed"
          />
          <KpiCard
            label="Daily Max Loss Limit"
            value={`-₹${riskStatus?.max_daily_loss_inr ?? 100}`}
            tone="bad"
            sub={`${riskStatus?.max_daily_loss_pct ?? 2}% hard stop`}
          />
        </section>

        {/* Navigation Tabs */}
        <nav className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
          {[
            { id: "overview", label: "Live Charts & Signals" },
            { id: "option-chain", label: "Option Chain" },
            { id: "risk-journal", label: "Risk, Journal & Charges" },
            { id: "backtest", label: "Backtester & System Logs" },
          ].map((item) => (
            <button
              key={item.id}
              onClick={() => setTab(item.id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                tab === item.id
                  ? "bg-emerald-600 text-white"
                  : "bg-slate-900 text-slate-300 hover:bg-slate-800"
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>

        {tab === "overview" && (
          <div className="space-y-5">
            {/* Live NIFTY & SENSEX Charts */}
            <section className="grid gap-4 lg:grid-cols-2">
              <IndexChart
                symbol="NIFTY"
                ltp={market?.indices?.NIFTY?.ltp}
                candles={niftyCandles}
                interval={niftyInterval}
                onIntervalChange={setNiftyInterval}
                isLive={isLive}
              />
              <IndexChart
                symbol="SENSEX"
                ltp={market?.indices?.SENSEX?.ltp}
                candles={sensexCandles}
                interval={sensexInterval}
                onIntervalChange={setSensexInterval}
                isLive={isLive}
              />
            </section>

            {/* CE/PE Signal Cards */}
            <section className="grid gap-4 lg:grid-cols-2">
              <SignalCard signal={niftySignal} onLogPaperTrade={handleLogPaperTrade} busy={busy} />
              <SignalCard signal={sensexSignal} onLogPaperTrade={handleLogPaperTrade} busy={busy} />
            </section>

            {/* Technical Indicator Panel & AI Analyst */}
            <section className="grid gap-4 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-100">
                  <Activity className="h-4 w-4 text-emerald-400" />
                  Technical Indicator Matrix (5m Primary + MTF Alignment)
                </h3>
                <div className="grid gap-3 text-xs sm:grid-cols-2">
                  {[
                    { name: "NIFTY", ind: tf5Nifty, mtf: niftyMtf },
                    { name: "SENSEX", ind: tf5Sensex, mtf: sensexMtf },
                  ].map((item) => (
                    <div key={item.name} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                      <div className="font-bold text-slate-200">
                        {item.name} ({item.mtf?.alignment || "NO_DATA"})
                      </div>
                      {item.ind?.status === "ok" ? (
                        <div className="mono mt-2 space-y-1 text-slate-300">
                          <div>EMA 9 / 21: {item.ind.ema9} / {item.ind.ema21} ({item.ind.ema_trend})</div>
                          <div>VWAP: {item.ind.vwap} ({item.ind.vwap_source})</div>
                          <div>RSI 14: {item.ind.rsi14 ?? "—"} | ADX 14: {item.ind.adx14 ?? "—"}</div>
                          <div>MACD Hist: {item.ind.macd_histogram} | ST: {item.ind.supertrend_direction}</div>
                          <div>Structure: {item.ind.swing_structure} | ORB: {item.ind.orb_status}</div>
                          <div>Pattern: {item.ind.candle_pattern} | Sideways: {String(item.ind.is_sideways)}</div>
                        </div>
                      ) : (
                        <div className="mt-2 text-slate-500">Awaiting live candles ({item.ind?.status || "offline"}).</div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <div className="mb-2 flex items-center justify-between">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                    <BrainCircuit className="h-4 w-4 text-sky-400" />
                    AI Snapshot Analyst (Gated to Live Data)
                  </h3>
                  <span className="rounded-full border border-slate-700 px-2 py-0.5 text-[10px] text-slate-400">
                    OPENAI_API_KEY {health?.config?.openai_configured ? "SET" : "UNSET"}
                  </span>
                </div>
                <p className="mb-3 text-xs text-slate-400">
                  Blocked whenever the live feed is offline or unverified. Never executes trades.
                </p>
                <button
                  onClick={handleRunAI}
                  disabled={busy || !isLive}
                  className="rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  Analyse Validated Snapshot
                </button>
                {analysis && (
                  <pre className="mt-3 max-h-48 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-slate-200">
                    {analysis}
                  </pre>
                )}
              </div>
            </section>
          </div>
        )}

        {tab === "option-chain" && (
          <OptionChainPanel symbol={ocSymbol} onSymbolChange={setOcSymbol} chain={optionChain} />
        )}

        {tab === "risk-journal" && (
          <RiskJournalPanel
            riskStatus={riskStatus}
            tradesData={tradesData}
            signalsHistory={signalsHistory}
            onCloseTrade={handleCloseTrade}
            busy={busy}
          />
        )}

        {tab === "backtest" && (
          <BacktestPanel backtestHistory={backtestHistory} events={events} onRefresh={refreshAll} />
        )}

        <footer className="border-t border-slate-800/80 pt-3 text-[11px] text-slate-500">
          Research, monitoring & manual signal generation only. Not SEBI-registered investment advice.
          Options buying can lose 100% of premium. Verify all live data and charges independently before manual execution in Angel One.
        </footer>
      </div>
    </div>
  );
}
