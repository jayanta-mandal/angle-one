import { useEffect, useRef } from "react";
import { CandlestickSeries, createChart } from "lightweight-charts";
import { WifiOff } from "lucide-react";

function toUnixTime(rawTime) {
  if (typeof rawTime === "number") return rawTime;
  const parsed = Date.parse(rawTime);
  if (!Number.isNaN(parsed)) {
    return Math.floor(parsed / 1000);
  }
  return null;
}

export default function IndexChart({ symbol, ltp, candles, interval, onIntervalChange, isLive }) {
  const containerRef = useRef(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !candles?.length) return;

    const chart = createChart(el, {
      layout: {
        background: { color: "#0b1220" },
        textColor: "#8ea0b8",
      },
      grid: {
        vertLines: { color: "#162135" },
        horzLines: { color: "#162135" },
      },
      width: el.clientWidth,
      height: 260,
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        borderColor: "#1f2e46",
      },
      rightPriceScale: {
        borderColor: "#1f2e46",
      },
    });

    const series = chart.addSeries(CandlestickSeries, {
      upColor: "#10b981",
      downColor: "#ef4444",
      borderVisible: false,
      wickUpColor: "#10b981",
      wickDownColor: "#ef4444",
    });

    const formatted = candles
      .map((c) => {
        const t = toUnixTime(c.time);
        if (!t) return null;
        return {
          time: t,
          open: Number(c.open),
          high: Number(c.high),
          low: Number(c.low),
          close: Number(c.close),
        };
      })
      .filter(Boolean);

    if (formatted.length > 0) {
      series.setData(formatted);
      chart.timeScale().fitContent();
    }

    const handleResize = () => {
      if (containerRef.current) {
        chart.applyOptions({ width: containerRef.current.clientWidth });
      }
    };
    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      chart.remove();
    };
  }, [candles]);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-slate-100">{symbol} Live Chart</h3>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                isLive
                  ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                  : "bg-slate-800 text-slate-400 border border-slate-700"
              }`}
            >
              {isLive ? "LIVE" : "FEED OFFLINE"}
            </span>
          </div>
          <div className="mono mt-0.5 text-lg font-semibold text-slate-100">
            {ltp != null ? `₹${Number(ltp).toLocaleString("en-IN", { minimumFractionDigits: 2 })}` : "—"}
          </div>
        </div>
        <div className="flex gap-1 rounded-lg border border-slate-800 bg-slate-950 p-1">
          {["1m", "5m", "15m"].map((tf) => (
            <button
              key={tf}
              onClick={() => onIntervalChange(tf)}
              className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                interval === tf
                  ? "bg-emerald-600 text-white"
                  : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              }`}
            >
              {tf}
            </button>
          ))}
        </div>
      </div>

      {candles?.length > 0 ? (
        <div ref={containerRef} className="w-full overflow-hidden rounded-lg border border-slate-800/80" />
      ) : (
        <div className="flex h-[260px] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-slate-700 bg-slate-950/60 text-center text-slate-400">
          <WifiOff className="h-6 w-6 text-slate-500" />
          <div className="text-sm font-semibold text-slate-300">FEED OFFLINE — No {symbol} Candles</div>
          <p className="max-w-xs text-xs text-slate-500">
            Connect and verify Angel One SmartAPI credentials to stream real historical and live OHLC candles.
          </p>
        </div>
      )}
    </div>
  );
}
