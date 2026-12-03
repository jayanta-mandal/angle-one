import { ArrowUpRight, ArrowDownRight, MinusCircle, ClipboardCheck } from "lucide-react";

export default function SignalCard({ signal, onLogPaperTrade, busy }) {
  if (!signal) return null;

  const decision = signal.decision || "NO TRADE";
  const isBull = decision === "BUY CE";
  const isBear = decision === "BUY PE";

  const theme = isBull
    ? {
        border: "border-emerald-500/50 bg-emerald-950/20",
        badge: "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40",
        Icon: ArrowUpRight,
      }
    : isBear
    ? {
        border: "border-rose-500/50 bg-rose-950/20",
        badge: "bg-rose-500/20 text-rose-300 border border-rose-500/40",
        Icon: ArrowDownRight,
      }
    : {
        border: "border-slate-700 bg-slate-900/70",
        badge: "bg-slate-800 text-slate-300 border border-slate-600",
        Icon: MinusCircle,
      };

  const Icon = theme.Icon;
  const fmt = (v, prefix = "₹") => (v != null ? `${prefix}${v}` : "—");

  return (
    <div className={`rounded-xl border p-4 ${theme.border}`}>
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-800/80 pb-3">
        <div>
          <div className="text-xs font-bold uppercase tracking-wider text-slate-400">
            Index: {signal.index}
          </div>
          <div className="mt-1 flex items-center gap-2">
            <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm font-bold ${theme.badge}`}>
              <Icon className="h-4 w-4" />
              {decision}
            </span>
            <span className="mono text-xs text-slate-400">
              Score: {signal.signal_confidence_score ?? 0}/100
            </span>
          </div>
        </div>
        <div className="text-right text-[11px] text-slate-400">
          <div>Signal: {signal.signal_timestamp ? new Date(signal.signal_timestamp).toLocaleTimeString() : "—"}</div>
          <div>Expires: {signal.signal_expiry_time ? new Date(signal.signal_expiry_time).toLocaleTimeString() : "—"}</div>
        </div>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-3">
        <div>
          <span className="text-slate-400">Option Symbol</span>
          <div className="mono font-semibold text-slate-100">{signal.option_symbol || "—"}</div>
        </div>
        <div>
          <span className="text-slate-400">Strike / Expiry</span>
          <div className="mono font-semibold text-slate-100">
            {signal.strike_price ? `${signal.strike_price} • ${signal.expiry}` : "—"}
          </div>
        </div>
        <div>
          <span className="text-slate-400">Current Premium</span>
          <div className="mono font-semibold text-slate-100">{fmt(signal.current_premium)}</div>
        </div>

        <div>
          <span className="text-slate-400">Suggested Entry</span>
          <div className="mono font-semibold text-slate-100">{fmt(signal.suggested_entry)}</div>
        </div>
        <div>
          <span className="text-slate-400">Stop Loss</span>
          <div className="mono font-semibold text-rose-300">{fmt(signal.stop_loss)}</div>
        </div>
        <div>
          <span className="text-slate-400">Target 1 / Target 2</span>
          <div className="mono font-semibold text-emerald-300">
            {signal.target_1 != null ? `₹${signal.target_1} / ₹${signal.target_2}` : "—"}
          </div>
        </div>

        <div>
          <span className="text-slate-400">Lot Size / Investment</span>
          <div className="mono font-semibold text-slate-100">
            {signal.lot_size ? `${signal.lot_size} • ₹${signal.total_investment}` : "—"}
          </div>
        </div>
        <div>
          <span className="text-slate-400">Max Est. Loss</span>
          <div className="mono font-semibold text-rose-300">{fmt(signal.max_estimated_loss)}</div>
        </div>
        <div>
          <span className="text-slate-400">Gross / Net Profit (T1)</span>
          <div className="mono font-semibold text-emerald-300">
            {signal.potential_gross_profit != null
              ? `₹${signal.potential_gross_profit} / ₹${signal.estimated_net_profit}`
              : "—"}
          </div>
        </div>
      </div>

      <div className="mt-3 space-y-1.5 border-t border-slate-800/80 pt-3 text-xs">
        <div className="flex flex-wrap gap-3 text-slate-300">
          <span>
            <strong className="text-slate-400">R:R:</strong> {signal.risk_reward_ratio || "—"}
          </span>
          <span>
            <strong className="text-slate-400">Technicals:</strong> {signal.technical_confirmation}
          </span>
        </div>
        <div className="text-slate-300">
          <strong className="text-slate-400">Sentiment:</strong> {signal.market_sentiment}
        </div>
        <div className="rounded-lg bg-slate-950/70 p-2.5 text-slate-300">
          <strong className="text-slate-400">Reason:</strong> {signal.reason_for_signal}
        </div>
        <div className="text-[11px] text-amber-300/80">{signal.disclaimer}</div>
      </div>

      {(isBull || isBear) && (
        <div className="mt-3 flex justify-end">
          <button
            onClick={() => onLogPaperTrade(signal)}
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-100 hover:bg-slate-700 disabled:opacity-50"
          >
            <ClipboardCheck className="h-3.5 w-3.5 text-emerald-400" />
            Log Paper Trade (Manual Review)
          </button>
        </div>
      )}
    </div>
  );
}
