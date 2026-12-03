export default function OptionChainPanel({ symbol, onSymbolChange, chain }) {
  const rows = chain?.rows || [];

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-slate-100">Option Chain Analytics</h3>
          <p className="text-xs text-slate-400">
            Expiry: {chain?.expiry || "—"} • ATM: {chain?.atm_strike || "—"} • PCR:{" "}
            <span className="mono font-semibold text-slate-200">{chain?.pcr ?? "—"}</span> • OI Support:{" "}
            <span className="mono text-emerald-300">{chain?.oi_support_strike ?? "—"}</span> • OI Resistance:{" "}
            <span className="mono text-rose-300">{chain?.oi_resistance_strike ?? "—"}</span>
          </p>
        </div>
        <div className="flex gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1">
          {["NIFTY", "SENSEX"].map((idx) => (
            <button
              key={idx}
              onClick={() => onSymbolChange(idx)}
              className={`rounded-md px-3 py-1 text-xs font-semibold ${
                symbol === idx ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {idx}
            </button>
          ))}
        </div>
      </div>

      <div className="mb-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="text-slate-400">Total Call OI</div>
          <div className="mono mt-0.5 text-sm font-semibold text-rose-300">
            {chain?.total_call_oi?.toLocaleString("en-IN") ?? 0}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="text-slate-400">Total Put OI</div>
          <div className="mono mt-0.5 text-sm font-semibold text-emerald-300">
            {chain?.total_put_oi?.toLocaleString("en-IN") ?? 0}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="text-slate-400">Call ΔOI</div>
          <div className="mono mt-0.5 text-sm font-semibold text-slate-200">
            {chain?.total_call_oi_change?.toLocaleString("en-IN") ?? 0}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
          <div className="text-slate-400">Put ΔOI</div>
          <div className="mono mt-0.5 text-sm font-semibold text-slate-200">
            {chain?.total_put_oi_change?.toLocaleString("en-IN") ?? 0}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="mono w-full border-collapse text-right text-xs">
          <thead>
            <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-400">
              <th className="p-2 text-left">CE OI (Δ)</th>
              <th className="p-2">CE Vol</th>
              <th className="p-2">CE IV/Δ</th>
              <th className="p-2">CE Bid/Ask</th>
              <th className="p-2">CE LTP</th>
              <th className="bg-slate-800/70 p-2 text-center text-slate-200">STRIKE</th>
              <th className="p-2">PE LTP</th>
              <th className="p-2">PE Bid/Ask</th>
              <th className="p-2">PE IV/Δ</th>
              <th className="p-2">PE Vol</th>
              <th className="p-2">PE OI (Δ)</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={11} className="p-6 text-center text-slate-400">
                  {chain?.status === "FEED OFFLINE"
                    ? "FEED OFFLINE — Option chain populates once live Angel One feed is verified."
                    : "No option contracts loaded."}
                </td>
              </tr>
            ) : (
              rows.map((r) => {
                const ce = r.CE;
                const pe = r.PE;
                const isAtm = chain?.atm_strike === r.strike;
                return (
                  <tr
                    key={r.strike}
                    className={`border-b border-slate-800/60 ${
                      isAtm ? "bg-emerald-950/20" : "hover:bg-slate-800/30"
                    }`}
                  >
                    <td className="p-2 text-left text-slate-300">
                      {ce?.oi ?? "—"} {ce?.oi_change != null ? `(${ce.oi_change})` : ""}
                    </td>
                    <td className="p-2 text-slate-300">{ce?.volume ?? "—"}</td>
                    <td className="p-2 text-slate-400">
                      {ce?.iv != null ? `${ce.iv}%` : "—"} / {ce?.delta ?? "—"}
                    </td>
                    <td className="p-2 text-slate-400">
                      {ce?.bid ?? "—"} / {ce?.ask ?? "—"}
                    </td>
                    <td className="p-2 font-semibold text-emerald-300">{ce?.ltp ?? "—"}</td>
                    <td className="bg-slate-800/60 p-2 text-center font-bold text-slate-100">
                      {r.strike}
                    </td>
                    <td className="p-2 font-semibold text-rose-300">{pe?.ltp ?? "—"}</td>
                    <td className="p-2 text-slate-400">
                      {pe?.bid ?? "—"} / {pe?.ask ?? "—"}
                    </td>
                    <td className="p-2 text-slate-400">
                      {pe?.iv != null ? `${pe.iv}%` : "—"} / {pe?.delta ?? "—"}
                    </td>
                    <td className="p-2 text-slate-300">{pe?.volume ?? "—"}</td>
                    <td className="p-2 text-slate-300">
                      {pe?.oi ?? "—"} {pe?.oi_change != null ? `(${pe.oi_change})` : ""}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
