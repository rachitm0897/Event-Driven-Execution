import { useEffect, useRef, useState } from "react";

import CandlestickChart from "./CandlestickChart";

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";
const WS_URL = import.meta.env.VITE_WS_URL || "ws://localhost:8000/ws";

function mergeCandle(existing, incoming) {
  const index = existing.findIndex(
    (candle) =>
      new Date(candle.candle_start_time).getTime() ===
      new Date(incoming.candle_start_time).getTime(),
  );
  if (index === -1) {
    return [...existing, incoming].slice(-200);
  }
  const next = [...existing];
  next[index] = incoming;
  return next;
}

function PriceCard({ label, value }) {
  return (
    <div className="price-card">
      <span>{label}</span>
      <strong>{value == null ? "--" : Number(value).toFixed(2)}</strong>
    </div>
  );
}

export default function App() {
  const [symbols, setSymbols] = useState([]);
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const [candles, setCandles] = useState([]);
  const [latest, setLatest] = useState(null);
  const [connectionStatus, setConnectionStatus] = useState("connecting");
  const [error, setError] = useState("");
  const selectedSymbolRef = useRef("");

  useEffect(() => {
    fetch(`${API_URL}/api/symbols`)
      .then((response) => {
        if (!response.ok) throw new Error("Could not load symbols");
        return response.json();
      })
      .then((data) => {
        setSymbols(data);
        if (data.length > 0) setSelectedSymbol(data[0].symbol);
      })
      .catch((requestError) => setError(requestError.message));
  }, []);

  useEffect(() => {
    selectedSymbolRef.current = selectedSymbol;
    if (!selectedSymbol) return;

    setCandles([]);
    setLatest(null);
    setError("");

    async function activate() {
      const response = await fetch(`${API_URL}/api/subscriptions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ symbol: selectedSymbol }),
      });
      if (!response.ok) throw new Error("Could not activate market subscription");

      const historyResponse = await fetch(
        `${API_URL}/api/candles/${selectedSymbol}?limit=200`,
      );
      if (!historyResponse.ok) throw new Error("Could not load candle history");
      const history = await historyResponse.json();
      setCandles(history);
      if (history.length > 0) setLatest(history[history.length - 1]);
    }

    activate().catch((requestError) => setError(requestError.message));
  }, [selectedSymbol]);

  useEffect(() => {
    let socket;
    let reconnectTimer;
    let stopped = false;

    function connect() {
      setConnectionStatus("connecting");
      socket = new WebSocket(WS_URL);
      socket.onopen = () => setConnectionStatus("connected");
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (
          message.type === "candle" &&
          message.data.symbol === selectedSymbolRef.current
        ) {
          setLatest(message.data);
          setCandles((current) => mergeCandle(current, message.data));
        }
      };
      socket.onerror = () => socket.close();
      socket.onclose = () => {
        setConnectionStatus("disconnected");
        if (!stopped) reconnectTimer = window.setTimeout(connect, 2000);
      };
    }

    connect();
    return () => {
      stopped = true;
      window.clearTimeout(reconnectTimer);
      socket?.close();
    };
  }, []);

  return (
    <main>
      <header>
        <div>
          <p className="eyebrow">Phase 1</p>
          <h1>Live Market Candles</h1>
        </div>
        <div className={`status ${connectionStatus}`}>
          <span />
          WebSocket {connectionStatus}
        </div>
      </header>

      <section className="toolbar">
        <label>
          Symbol
          <select
            value={selectedSymbol}
            onChange={(event) => setSelectedSymbol(event.target.value)}
          >
            {symbols.map((item) => (
              <option key={item.symbol} value={item.symbol}>
                {item.symbol} - {item.name}
              </option>
            ))}
          </select>
        </label>
        <div className="prices">
          <PriceCard label="Bid" value={latest?.bid} />
          <PriceCard label="Ask" value={latest?.ask} />
          <PriceCard label="Last" value={latest?.last_price} />
        </div>
      </section>

      {error && <div className="error">{error}</div>}

      <section className="chart-panel">
        <div className="chart-heading">
          <div>
            <strong>{selectedSymbol || "Select a symbol"}</strong>
            <span>1 minute</span>
          </div>
          <span className={latest?.is_final ? "final" : "forming"}>
            {latest ? (latest.is_final ? "Final" : "Forming") : "Waiting for data"}
          </span>
        </div>
        <CandlestickChart candles={candles} />
      </section>
    </main>
  );
}
