import { createChart } from "lightweight-charts";
import { useEffect, useRef } from "react";

function toChartCandle(candle) {
  return {
    time: Math.floor(new Date(candle.candle_start_time).getTime() / 1000),
    open: Number(candle.open),
    high: Number(candle.high),
    low: Number(candle.low),
    close: Number(candle.close),
  };
}

export default function CandlestickChart({ candles }) {
  const containerRef = useRef(null);
  const seriesRef = useRef(null);

  useEffect(() => {
    const container = containerRef.current;
    const chart = createChart(container, {
      width: container.clientWidth,
      height: 520,
      layout: {
        background: { color: "#111827" },
        textColor: "#94a3b8",
      },
      grid: {
        vertLines: { color: "#1f2937" },
        horzLines: { color: "#1f2937" },
      },
      rightPriceScale: { borderColor: "#334155" },
      timeScale: {
        borderColor: "#334155",
        timeVisible: true,
        secondsVisible: false,
      },
    });
    seriesRef.current = chart.addCandlestickSeries({
      upColor: "#22c55e",
      downColor: "#ef4444",
      borderVisible: false,
      wickUpColor: "#22c55e",
      wickDownColor: "#ef4444",
    });

    const resizeObserver = new ResizeObserver(() => {
      chart.applyOptions({ width: container.clientWidth });
    });
    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!seriesRef.current) {
      return;
    }
    const byTime = new Map();
    for (const candle of candles) {
      const chartCandle = toChartCandle(candle);
      byTime.set(chartCandle.time, chartCandle);
    }
    const data = [...byTime.values()].sort((a, b) => a.time - b.time);
    seriesRef.current.setData(data);
  }, [candles]);

  return <div className="chart" ref={containerRef} />;
}

