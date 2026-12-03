import { useState } from "react";
import { FlaskConical, Play } from "lucide-react";
import { runBacktest } from "../api";

export default function BacktestPanel({ backtestHistory, events, onRefresh }) {
  const [form, setForm] = useState({
    index_name: "NIFTY",
    regime: "mixed",
    premium_base: 55,
    enforce_strict_1pct_risk: false,
  });
  const [latest, setLatest] = useState(null);
  const [running, setRunning] = useState(false);

  async function handleRun(e) {
    e.preventDefault();
    setRunning(true);
    try {
      const res = await runBacktest({
        ...form,
        premium_base: Number(form.premium_base),
      });
      setLatest(res);
      onRefresh?.();
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold text-slate-100">
              <FlaskConical className="h-4 w-4 text-purple-400" />
              Causal Walk-Forward Backtester (No-Lookahead Simulation)
            </h3>
            <p className="text-xs text-slate-400">
              Stress-tests trending, sideways, volatile, and mixed regimes with brokerage, taxes, and slippage.
            </p>
          </div>
        </div>

        <form onSubmit={handleRun} className="grid gap-3 text-xs sm:grid-cols-5">
          <label>
            <span className="text-slate-400">Index</span>
            <select
              value={form.index_name}
              onChange={(e) => setForm({ ...form, index_name: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
            >
              <option value="NIFTY">NIFTY</option>
              <option value="SENSEX">SENSEX</option>
            </select>
          </label>
          <label>
            <span className="text-slate-400">Market Regime</span>
            <select
              value={form.regime}
              onChange={(e) => setForm({ ...form, regime: e.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
            >
              <option value="mixed">Mixed (All Regimes)</option>
              <option value="trending">Trending</option>
              <option value="sideways">Sideways / Choppy</option>
              <option value="volatile">High Volatility</option>
            </select>
          </label>
          <label>
            <span className="text-slate-400">Option Premium (₹)</span>
            <input
              type="number"
              value={form.premium_base}
              onChange={(e) => setForm({ ...form, premium_base: e.target.value })}
              className="mono mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-slate-100"
            />
          </label>
          <label className="flex items-end gap-2 pb-2">
            <input
              type="checkbox"
              checked={form.enforce_strict_1pct_risk}
              onChange={(e) => setForm({ ...form, enforce_strict_1pct_risk: e.target.checked })}
            />
            <span className="text-slate-300">Strict 1% (₹50) Cap</span>
          </label>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={running}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-purple-600 px-3 py-2 font-semibold text-white hover:bg-purple-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {running ? "Running..." : "Run Backtest"}
            </button>
          </div>
        </form>

        {latest && (
          <div className="mt-4 space-y-3 border-t border-slate-800 pt-4">
            <div className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-6">
              <div className="rounded-lg bg-slate-950 p-2.5">
                <div className="text-slate-400">Trades</div>
                <div className="mono text-sm font-bold">{latest.total_trades}</div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5">
                <div className="text-slate-400">Win Rate</div>
                <div className="mono text-sm font-bold text-emerald-300">{latest.win_rate_pct}%</div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5">
                <div className="text-slate-400">Profit Factor</div>
                <div className="mono text-sm font-bold">{latest.profit_factor}</div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5">
                <div className="text-slate-400">Expectancy</div>
                <div className="mono text-sm font-bold">₹{latest.expectancy}</div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5">
                <div className="text-slate-400">Max Drawdown</div>
                <div className="mono text-sm font-bold text-rose-300">
                  ₹{latest.max_drawdown} ({latest.max_drawdown_pct}%)
                </div>
              </div>
              <div className="rounded-lg bg-slate-950 p-2.5">
                <div className="text-slate-400">Net P&L</div>
                <div
                  className={`mono text-sm font-bold ${
                    latest.net_pnl >= 0 ? "text-emerald-300" : "text-rose-300"
                  }`}
                >
                  ₹{latest.net_pnl}
                </div>
              </div>
            </div>

            <div className="grid gap-3 text-xs sm:grid-cols-2">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="font-semibold text-slate-200">In-Sample (60%) vs Out-of-Sample (40%)</div>
                <div className="mono mt-1.5 text-slate-300">
                  In-Sample: {latest.in_sample?.total_trades} trades | WR {latest.in_sample?.win_rate_pct}% | Net ₹
                  {latest.in_sample?.net_pnl}
                </div>
                <div className="mono mt-1 text-slate-300">
                  Out-of-Sample: {latest.out_of_sample?.total_trades} trades | WR{" "}
                  {latest.out_of_sample?.win_rate_pct}% | Net ₹{latest.out_of_sample?.net_pnl}
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="font-semibold text-slate-200">Walk-Forward Folds</div>
                <div className="mono mt-1.5 space-y-1 text-slate-300">
                  {(latest.walk_forward_folds || []).map((f) => (
                    <div key={f.fold}>
                      Fold {f.fold} ({f.bars} bars): {f.trades} trades | WR {f.win_rate_pct}% | Net ₹{f.net_pnl}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* System Audit Logs */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-base font-semibold text-slate-100">System Reliability & Audit Log</h3>
        <div className="max-h-64 overflow-y-auto">
          <table className="mono w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-400">
                <th className="p-2">Timestamp</th>
                <th className="p-2">Level</th>
                <th className="p-2">Component</th>
                <th className="p-2">Message</th>
              </tr>
            </thead>
            <tbody>
              {(events || []).map((ev) => (
                <tr key={ev.id} className="border-b border-slate-800/60">
                  <td className="p-2 text-slate-400">{new Date(ev.created_at).toLocaleTimeString()}</td>
                  <td className="p-2">{ev.level}</td>
                  <td className="p-2 text-sky-300">{ev.component}</td>
                  <td className="p-2 font-sans text-slate-200">{ev.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {backtestHistory?.length > 0 && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-2 text-sm font-semibold text-slate-200">Recent Backtest Runs</h3>
          <div className="mono space-y-1 text-xs text-slate-300">
            {backtestHistory.slice(0, 5).map((r) => (
              <div key={r.id} className="flex flex-wrap justify-between border-b border-slate-800/60 py-1.5">
                <span>
                  #{r.id} {r.index_name} ({r.regime}) — {r.total_trades} trades
                </span>
                <span>
                  WR {r.win_rate_pct}% • PF {r.profit_factor} • Net ₹{r.net_pnl}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
