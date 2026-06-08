import { useEffect, useRef, useState } from "react";

import CandlestickChart from "./CandlestickChart";

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";
const WS_URL = import.meta.env.VITE_WS_URL || "ws://localhost:8000/ws";

const PARAMETER_LABELS = {
  rsi_period: "RSI Period",
  buy_threshold: "Buy Threshold",
  sell_threshold: "Sell Threshold",
  fast_period: "Fast Period",
  slow_period: "Slow Period",
  cooldown_seconds: "Cooldown (seconds)",
};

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

function IndicatorPanel({ indicators, runningInstance }) {
  const values = Object.entries(indicators?.values || {});
  return (
    <section className="panel indicator-panel">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Live Calculation</p>
          <h2>Latest Indicators</h2>
        </div>
        <span className={indicators?.ready ? "ready" : "waiting"}>
          {runningInstance
            ? indicators?.ready
              ? "Ready"
              : "Building history"
            : "Strategy stopped"}
        </span>
      </div>
      <div className="indicator-values">
        {values.length === 0 ? (
          <p className="empty-state">No indicator values yet.</p>
        ) : (
          values.map(([name, value]) => (
            <div className="indicator-value" key={name}>
              <span>{name.replaceAll("_", " ")}</span>
              <strong>{Number(value).toFixed(2)}</strong>
            </div>
          ))
        )}
      </div>
    </section>
  );
}

function SignalLog({ signals }) {
  return (
    <section className="panel signal-panel">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">PostgreSQL + WebSocket</p>
          <h2>Signal Log</h2>
        </div>
        <span>{signals.length} signals</span>
      </div>
      <div className="signal-list">
        {signals.length === 0 ? (
          <p className="empty-state">Crossing signals will appear here.</p>
        ) : (
          signals.map((signal) => (
            <article className="signal-row" key={signal.signal_id}>
              <span className={`side ${signal.side.toLowerCase()}`}>
                {signal.side}
              </span>
              <div>
                <strong>
                  {signal.symbol} - {signal.strategy_name}
                </strong>
                <p>{signal.reason}</p>
              </div>
              <div className="signal-meta">
                <span>
                  {Object.entries(signal.indicator_snapshot)
                    .map(([name, value]) => `${name}: ${Number(value).toFixed(2)}`)
                    .join(" | ")}
                </span>
                <time>{new Date(signal.created_at).toLocaleTimeString()}</time>
              </div>
            </article>
          ))
        )}
      </div>
    </section>
  );
}

function OrderTable({ orders }) {
  return (
    <section className="panel order-panel">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Paper Execution</p>
          <h2>Orders</h2>
        </div>
        <span>{orders.length} orders</span>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Status</th>
              <th>Symbol</th>
              <th>Strategy</th>
              <th>Side</th>
              <th>Quantity</th>
              <th>Type</th>
              <th>Fill Price</th>
              <th>Message</th>
            </tr>
          </thead>
          <tbody>
            {orders.length === 0 ? (
              <tr>
                <td className="empty-cell" colSpan="8">
                  Strategy orders will appear here.
                </td>
              </tr>
            ) : (
              orders.map((order) => (
                <tr key={order.order_id}>
                  <td>
                    <span className={`order-status ${order.status.toLowerCase()}`}>
                      {order.status.replaceAll("_", " ")}
                    </span>
                  </td>
                  <td>{order.symbol}</td>
                  <td>{order.strategy_name}</td>
                  <td>
                    <span className={`side ${order.side.toLowerCase()}`}>
                      {order.side}
                    </span>
                  </td>
                  <td>{order.quantity}</td>
                  <td>{order.order_type}</td>
                  <td>
                    {order.fill_price == null
                      ? "--"
                      : Number(order.fill_price).toFixed(4)}
                  </td>
                  <td className="order-message">{order.message}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function App() {
  const [symbols, setSymbols] = useState([]);
  const [strategies, setStrategies] = useState([]);
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const [selectedStrategy, setSelectedStrategy] = useState("");
  const [timeframe, setTimeframe] = useState("1m");
  const [quantity, setQuantity] = useState(1);
  const [parameters, setParameters] = useState({});
  const [runningInstance, setRunningInstance] = useState(null);
  const [indicators, setIndicators] = useState(null);
  const [signals, setSignals] = useState([]);
  const [orders, setOrders] = useState([]);
  const [candles, setCandles] = useState([]);
  const [latest, setLatest] = useState(null);
  const [connectionStatus, setConnectionStatus] = useState("connecting");
  const [error, setError] = useState("");
  const [controlBusy, setControlBusy] = useState(false);
  const selectedSymbolRef = useRef("");

  useEffect(() => {
    Promise.all([
      fetch(`${API_URL}/api/symbols`).then((response) => response.json()),
      fetch(`${API_URL}/api/strategies`).then((response) => response.json()),
      fetch(`${API_URL}/api/strategy-instances`).then((response) =>
        response.json(),
      ),
      fetch(`${API_URL}/api/signals?limit=100`).then((response) =>
        response.json(),
      ),
      fetch(`${API_URL}/api/orders?limit=100`).then((response) =>
        response.json(),
      ),
    ])
      .then(([symbolData, strategyData, instanceData, signalData, orderData]) => {
        setSymbols(symbolData);
        setStrategies(strategyData);
        setSignals(signalData);
        setOrders(orderData);
        const active = instanceData.find((item) => item.status === "RUNNING");
        if (active) {
          setRunningInstance(active);
          setSelectedSymbol(active.symbol);
          setSelectedStrategy(active.strategy_key);
          setTimeframe(active.timeframe);
          setQuantity(active.quantity);
          setParameters(active.parameters);
        } else {
          if (symbolData.length > 0) setSelectedSymbol(symbolData[0].symbol);
          if (strategyData.length > 0) {
            setSelectedStrategy(strategyData[0].key);
            setParameters(strategyData[0].default_parameters);
          }
        }
      })
      .catch(() => setError("Could not load application data"));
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
    if (!runningInstance) {
      setIndicators(null);
      return undefined;
    }

    let stopped = false;
    async function refreshIndicators() {
      const response = await fetch(
        `${API_URL}/api/strategy-instances/${runningInstance.id}/indicators`,
      );
      if (response.ok && !stopped) setIndicators(await response.json());
    }

    refreshIndicators();
    const timer = window.setInterval(refreshIndicators, 1500);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [runningInstance]);

  async function refreshOrders() {
    const response = await fetch(`${API_URL}/api/orders?limit=100`);
    if (response.ok) setOrders(await response.json());
  }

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
        if (message.type === "signal") {
          setSignals((current) => {
            if (
              current.some(
                (signal) => signal.signal_id === message.data.signal_id,
              )
            ) {
              return current;
            }
            return [message.data, ...current].slice(0, 100);
          });
        }
        if (message.type === "order") refreshOrders();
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

  function changeStrategy(strategyKey) {
    const strategy = strategies.find((item) => item.key === strategyKey);
    setSelectedStrategy(strategyKey);
    setParameters(strategy?.default_parameters || {});
  }

  async function startStrategy() {
    setControlBusy(true);
    setError("");
    try {
      const response = await fetch(`${API_URL}/api/strategy-instances`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          symbol: selectedSymbol,
          strategy_key: selectedStrategy,
          timeframe,
          quantity: Number(quantity),
          parameters,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not start strategy");
      setRunningInstance(data);
      setIndicators(null);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setControlBusy(false);
    }
  }

  async function stopStrategy() {
    if (!runningInstance) return;
    setControlBusy(true);
    setError("");
    try {
      const response = await fetch(
        `${API_URL}/api/strategy-instances/${runningInstance.id}`,
        { method: "DELETE" },
      );
      if (!response.ok) throw new Error("Could not stop strategy");
      setRunningInstance(null);
      setIndicators(null);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setControlBusy(false);
    }
  }

  return (
    <main>
      <header>
        <div>
          <p className="eyebrow">Phase 3</p>
          <h1>Paper Strategy Execution</h1>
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
            disabled={Boolean(runningInstance)}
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

      <section className="workspace-grid">
        <section className="panel strategy-panel">
          <div className="panel-heading">
            <div>
              <p className="panel-kicker">Configuration</p>
              <h2>Strategy</h2>
            </div>
            <span className={runningInstance ? "running" : "stopped"}>
              {runningInstance ? "Running" : "Stopped"}
            </span>
          </div>

          <div className="strategy-form">
            <label>
              Strategy
              <select
                value={selectedStrategy}
                disabled={Boolean(runningInstance)}
                onChange={(event) => changeStrategy(event.target.value)}
              >
                {strategies.map((strategy) => (
                  <option key={strategy.key} value={strategy.key}>
                    {strategy.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Timeframe
              <select
                value={timeframe}
                disabled={Boolean(runningInstance)}
                onChange={(event) => setTimeframe(event.target.value)}
              >
                <option value="1m">1 minute</option>
              </select>
            </label>
            <label>
              Quantity
              <input
                type="number"
                min="1"
                value={quantity}
                disabled={Boolean(runningInstance)}
                onChange={(event) => setQuantity(event.target.value)}
              />
            </label>
            {Object.entries(parameters).map(([name, value]) => (
              <label key={name}>
                {PARAMETER_LABELS[name] || name}
                <input
                  type="number"
                  value={value}
                  min={name.includes("threshold") ? "0" : "0"}
                  max={name.includes("threshold") ? "100" : undefined}
                  disabled={Boolean(runningInstance)}
                  onChange={(event) =>
                    setParameters((current) => ({
                      ...current,
                      [name]: Number(event.target.value),
                    }))
                  }
                />
              </label>
            ))}
          </div>

          <button
            className={runningInstance ? "stop-button" : "start-button"}
            type="button"
            disabled={
              controlBusy ||
              !selectedSymbol ||
              !selectedStrategy ||
              Number(quantity) < 1
            }
            onClick={runningInstance ? stopStrategy : startStrategy}
          >
            {controlBusy
              ? "Working..."
              : runningInstance
                ? "Stop Strategy"
                : "Start Strategy"}
          </button>
          <p className="form-note">
            Indicator crossings create market orders through the configured
            mock or IBKR paper broker.
          </p>
        </section>

        <IndicatorPanel
          indicators={indicators}
          runningInstance={runningInstance}
        />
      </section>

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

      <OrderTable orders={orders} />
      <SignalLog signals={signals} />
    </main>
  );
}
