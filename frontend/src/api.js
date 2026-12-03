import axios from "axios";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || "http://127.0.0.1:8000",
  timeout: 15000,
});

export const getHealth = () => api.get("/api/health").then((r) => r.data);
export const getMarket = () => api.get("/api/market").then((r) => r.data);
export const getFeedStatus = () => api.get("/api/feed/status").then((r) => r.data);
export const getCandles = (symbol, interval = "5m") =>
  api.get(`/api/candles/${symbol}`, { params: { interval } }).then((r) => r.data);
export const getIndicatorsMtf = (symbol) =>
  api.get(`/api/indicators/${symbol}/mtf`).then((r) => r.data);
export const getOptionChain = (symbol) =>
  api.get(`/api/option-chain/${symbol}`).then((r) => r.data);
export const connectAngel = () => api.post("/api/angel/connect").then((r) => r.data);
export const disconnectAngel = () => api.post("/api/angel/disconnect").then((r) => r.data);
export const refreshInstruments = (force = false) =>
  api.post("/api/instruments/refresh", null, { params: { force } }).then((r) => r.data);
export const getCurrentSignals = () => api.get("/api/signals/current").then((r) => r.data);
export const getSignalHistory = (limit = 50) =>
  api.get("/api/signals/history", { params: { limit } }).then((r) => r.data);
export const getRiskStatus = () => api.get("/api/risk/status").then((r) => r.data);
export const calculateCharges = (payload) =>
  api.post("/api/charges/calculate", payload).then((r) => r.data);
export const getTrades = () => api.get("/api/trades").then((r) => r.data);
export const openPaperTrade = (payload) =>
  api.post("/api/trades/paper-open", payload).then((r) => r.data);
export const closePaperTrade = (tradeId, payload) =>
  api.post(`/api/trades/${tradeId}/close`, payload).then((r) => r.data);
export const runBacktest = (payload) => api.post("/api/backtest/run", payload).then((r) => r.data);
export const getBacktestHistory = () => api.get("/api/backtest/history").then((r) => r.data);
export const getSystemEvents = () => api.get("/api/logs/events").then((r) => r.data);
export const analyzeMarket = (symbol, snapshot) =>
  api.post("/api/ai/analyze", { symbol, snapshot }).then((r) => r.data);
