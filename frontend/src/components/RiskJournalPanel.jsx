import { useState } from "react";
import { ShieldAlert, Calculator, BookOpen } from "lucide-react";
import { calculateCharges } from "../api";

export default function RiskJournalPanel({
  riskStatus,
  tradesData,
  signalsHistory,
  onCloseTrade,
  busy,
}) {
  const [calcForm, setCalcForm] = useState({
    entry_price: 55,
    exit_price: 75,
    lot_size: 75,
    exchange: "NFO",
  });
  const [calcResult, setCalcResult] = useState(null);
  const [exitPrices, setExitPrices] = useState({});

  async function runCalc(e) {
    e.preventDefault();
    const res = await calculateCharges({
      entry_price: Number(calcForm.entry_price),
      exit_price: Number(calcForm.exit_price),
      lot_size: Number(calcForm.lot_size),
      exchange: calcForm.exchange,
    });
    setCalcResult(res);
  }

  const trades = tradesData?.trades || [];
  const paper = tradesData?.paper_summary || {};

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        {/* Hard Risk Management Panel */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-base font-semibold text-slate-100">
              <ShieldAlert className="h-4 w-4 text-amber-400" />
              Hard Capital & Risk Rules
            </h3>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                riskStatus?.can_open_new_trade
                  ? "bg-emerald-500/20 text-emerald-300"
                  : "bg-rose-500/20 text-rose-300"
              }`}
            >
              {riskStatus?.can_open_new_trade ? "TRADING ALLOWED" : "HARD LOCKED"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
              <div className="text-slate-400">Max Risk / Trade (1%)</div>
              <div className="mono mt-0.5 text-sm font-semibold text-slate-100">
                ₹{riskStatus?.max_risk_per_trade_inr ?? 50}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
              <div className="text-slate-400">Max Daily Loss (2%)</div>
              <div className="mono mt-0.5 text-sm font-semibold text-rose-300">
                ₹{riskStatus?.max_daily_loss_inr ?? 100}
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
              <div className="text-slate-400">Trades Today</div>
              <div className="mono mt-0.5 text-sm font-semibold text-slate-100">
                {riskStatus?.trades_taken_today ?? 0} / {riskStatus?.max_trades_per_day ?? 2}
              </div>
            </div>
          </div>

          <ul className="mt-3 grid grid-cols-2 gap-1.5 text-xs text-slate-300">
            <li>• Max 1 open position</li>
            <li>• No averaging down</li>
            <li>• No martingale sizing</li>
            <li>• No revenge trading</li>
            <li>• No overnight carry</li>
            <li>• Read-only manual execution</li>
          </ul>

          {riskStatus?.lock_reasons?.length > 0 && (
            <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-950/30 p-2.5 text-xs text-rose-200">
              {riskStatus.lock_reasons.join(" | ")}
            </div>
          )}
        </div>

        {/* Brokerage & Statutory Charges Calculator */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 flex items-center gap-2 text-base font-semibold text-slate-100">
            <Calculator className="h-4 w-4 text-emerald-400" />
            Brokerage, Taxes & Slippage Calculator
          </h3>
          <form onSubmit={runCalc} className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-4">
            <label className="block">
              <span className="text-slate-400">Entry (₹)</span>
              <input
                type="number"
                step="0.05"
                value={calcForm.entry_price}
                onChange={(e) => setCalcForm({ ...calcForm, entry_price: e.target.value })}
                className="mono mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </label>
            <label className="block">
              <span className="text-slate-400">Exit (₹)</span>
              <input
                type="number"
                step="0.05"
                value={calcForm.exit_price}
                onChange={(e) => setCalcForm({ ...calcForm, exit_price: e.target.value })}
                className="mono mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </label>
            <label className="block">
              <span className="text-slate-400">Qty (Lot Size)</span>
              <input
                type="number"
                value={calcForm.lot_size}
                onChange={(e) => setCalcForm({ ...calcForm, lot_size: e.target.value })}
                className="mono mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </label>
            <label className="block">
              <span className="text-slate-400">Segment</span>
              <select
                value={calcForm.exchange}
                onChange={(e) => setCalcForm({ ...calcForm, exchange: e.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              >
                <option value="NFO">NFO (NIFTY)</option>
                <option value="BFO">BFO (SENSEX)</option>
              </select>
            </label>
            <button
              type="submit"
              className="col-span-2 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-500 sm:col-span-4"
            >
              Calculate Net P&L After Charges
            </button>
          </form>

          {calcResult && (
            <div className="mono mt-3 grid grid-cols-3 gap-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
              <div>
                <span className="text-slate-400">Brokerage:</span> ₹{calcResult.brokerage}
              </div>
              <div>
                <span className="text-slate-400">STT + Stamp:</span> ₹
                {(calcResult.stt + calcResult.stamp_duty).toFixed(2)}
              </div>
              <div>
                <span className="text-slate-400">Exch + GST:</span> ₹
                {(calcResult.exchange_charges + calcResult.gst + calcResult.ipft).toFixed(2)}
              </div>
              <div>
                <span className="text-slate-400">Est. Slippage:</span> ₹{calcResult.estimated_slippage}
              </div>
              <div>
                <span className="text-slate-400">Gross P&L:</span> ₹{calcResult.gross_pnl}
              </div>
              <div className={calcResult.estimated_net_pnl >= 0 ? "text-emerald-300" : "text-rose-300"}>
                <strong>Net P&L:</strong> ₹{calcResult.estimated_net_pnl}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 20-Session Paper Trading Progress & Trade Journal */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-base font-semibold text-slate-100">
            <BookOpen className="h-4 w-4 text-sky-400" />
            Trade Journal & 20-Session Paper Validation
          </h3>
          <div className="mono text-xs text-slate-300">
            Sessions: {paper.completed_sessions ?? 0} / {paper.target_sessions ?? 20} • Win Rate:{" "}
            {paper.win_rate_pct ?? 0}% • Net P&L: ₹{paper.total_net_pnl ?? 0}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="mono w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-400">
                <th className="p-2">ID</th>
                <th className="p-2">Date</th>
                <th className="p-2">Symbol</th>
                <th className="p-2">Side</th>
                <th className="p-2 text-right">Qty</th>
                <th className="p-2 text-right">Entry</th>
                <th className="p-2 text-right">SL / T1</th>
                <th className="p-2 text-right">Exit</th>
                <th className="p-2 text-right">Net P&L</th>
                <th className="p-2">Status / Action</th>
              </tr>
            </thead>
            <tbody>
              {trades.length === 0 ? (
                <tr>
                  <td colSpan={10} className="p-5 text-center text-slate-400">
                    No paper or journal trades recorded yet.
                  </td>
                </tr>
              ) : (
                trades.map((t) => (
                  <tr key={t.id} className="border-b border-slate-800/60">
                    <td className="p-2">#{t.id}</td>
                    <td className="p-2">{t.session_date}</td>
                    <td className="p-2 text-slate-200">{t.option_symbol}</td>
                    <td className="p-2">{t.decision}</td>
                    <td className="p-2 text-right">{t.lot_size}</td>
                    <td className="p-2 text-right">₹{t.entry_price}</td>
                    <td className="p-2 text-right">
                      {t.stop_loss} / {t.target_1}
                    </td>
                    <td className="p-2 text-right">{t.exit_price ? `₹${t.exit_price}` : "—"}</td>
                    <td
                      className={`p-2 text-right font-semibold ${
                        t.net_pnl > 0 ? "text-emerald-300" : t.net_pnl < 0 ? "text-rose-300" : "text-slate-300"
                      }`}
                    >
                      ₹{t.net_pnl}
                    </td>
                    <td className="p-2">
                      {t.status === "OPEN" ? (
                        <div className="flex items-center gap-1">
                          <input
                            type="number"
                            step="0.05"
                            placeholder="Exit ₹"
                            value={exitPrices[t.id] ?? ""}
                            onChange={(e) => setExitPrices({ ...exitPrices, [t.id]: e.target.value })}
                            className="w-20 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-xs"
                          />
                          <button
                            disabled={busy || !exitPrices[t.id]}
                            onClick={() => onCloseTrade(t.id, Number(exitPrices[t.id]))}
                            className="rounded bg-amber-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-amber-500 disabled:opacity-40"
                          >
                            Close
                          </button>
                        </div>
                      ) : (
                        <span className="text-slate-400">{t.status}</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Signal History */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-base font-semibold text-slate-100">Persisted Signal History</h3>
        <div className="overflow-x-auto">
          <table className="mono w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-400">
                <th className="p-2">Time</th>
                <th className="p-2">Index</th>
                <th className="p-2">Decision</th>
                <th className="p-2">Symbol</th>
                <th className="p-2 text-right">Entry</th>
                <th className="p-2 text-right">SL / T1</th>
                <th className="p-2 text-right">Score</th>
                <th className="p-2">Reason</th>
              </tr>
            </thead>
            <tbody>
              {(signalsHistory || []).length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-5 text-center text-slate-400">
                    No persisted BUY CE / BUY PE signals yet.
                  </td>
                </tr>
              ) : (
                signalsHistory.map((s) => (
                  <tr key={s.signal_uid} className="border-b border-slate-800/60">
                    <td className="p-2">{new Date(s.signal_timestamp).toLocaleString()}</td>
                    <td className="p-2">{s.index}</td>
                    <td
                      className={`p-2 font-bold ${
                        s.decision === "BUY CE"
                          ? "text-emerald-300"
                          : s.decision === "BUY PE"
                          ? "text-rose-300"
                          : "text-slate-400"
                      }`}
                    >
                      {s.decision}
                    </td>
                    <td className="p-2">{s.option_symbol || "—"}</td>
                    <td className="p-2 text-right">{s.suggested_entry ?? "—"}</td>
                    <td className="p-2 text-right">
                      {s.stop_loss ?? "—"} / {s.target_1 ?? "—"}
                    </td>
                    <td className="p-2 text-right">{s.signal_confidence_score}</td>
                    <td className="max-w-xs truncate p-2 font-sans text-slate-300">{s.reason_for_signal}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
