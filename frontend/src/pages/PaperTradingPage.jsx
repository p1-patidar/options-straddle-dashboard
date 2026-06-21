import React, { useState, useEffect } from 'react';
import { apiService } from '../services/api';

const PaperTradingPage = ({ onBack }) => {
    const [status, setStatus] = useState(null);
    const [history, setHistory] = useState([]);
    const [loading, setLoading] = useState(true);
    const [selectedStrategy, setSelectedStrategy] = useState("Short Straddle");

    const strategies = [
        "Short Straddle",
        "Short Strangle",
        "Ratio Spread",
        "Long Straddle"
    ];

    const fetchData = async () => {
        try {
            const s = await apiService.getPaperTradeStatus();
            const h = await apiService.getTradeHistory();
            setStatus(s);
            setHistory(h.history || []);
            setLoading(false);
        } catch (e) {
            console.error("Failed to load paper trade data", e);
        }
    };

    useEffect(() => {
        fetchData();
        const interval = setInterval(fetchData, 5000);
        return () => clearInterval(interval);
    }, []);

    const toggleTrading = async () => {
        if (status?.is_active) {
            await apiService.stopPaperTrading();
        } else {
            await apiService.startPaperTrading(selectedStrategy);
        }
        fetchData();
    };

    // Default structure to avoid null checks everywhere
    const defaultPortfolio = {
        total_pnl: 0,
        realized_pnl: 0,
        unrealized_pnl: 0,
        open_positions: []
    };

    const portfolio = status?.portfolio || defaultPortfolio;

    return (
        <div className="min-h-screen bg-[#131722] text-gray-200 p-6">
            {/* Header - Always Visible */}
            <div className="flex justify-between items-center mb-6 border-b border-gray-700 pb-4">
                <div className="flex items-center gap-4">
                    <button
                        onClick={onBack}
                        className="px-4 py-2 bg-gray-800 hover:bg-gray-700 rounded text-gray-300 hover:text-white flex items-center transition-colors border border-gray-600"
                    >
                        ← Back to Charts
                    </button>
                    <h1 className="text-2xl font-bold text-white">Auto Paper Trading</h1>
                </div>

                {/* Controls - Only show if not loading or we have status */}
                {!loading && status && (
                    <div className="flex items-center gap-4">
                        <select
                            value={selectedStrategy}
                            onChange={(e) => setSelectedStrategy(e.target.value)}
                            className="bg-gray-800 border border-gray-600 rounded px-3 py-1 text-sm text-white focus:outline-none focus:border-blue-500"
                            disabled={status.is_active}
                        >
                            {strategies.map(s => <option key={s} value={s}>{s}</option>)}
                        </select>

                        <button
                            onClick={toggleTrading}
                            className={`px-6 py-2 rounded font-bold text-white transition-all shadow-lg ${status.is_active
                                ? 'bg-red-600 hover:bg-red-700 shadow-red-900/20'
                                : 'bg-green-600 hover:bg-green-700 shadow-green-900/20'
                                }`}
                        >
                            {status.is_active ? 'STOP TRADING' : 'START TRADING'}
                        </button>
                    </div>
                )}
            </div>

            {loading ? (
                <div className="flex flex-col items-center justify-center h-64 space-y-4">
                    <div className="w-12 h-12 border-4 border-blue-500 border-t-transparent rounded-full animate-spin"></div>
                    <span className="text-gray-400 animate-pulse">Loading Dashboard Data...</span>
                </div>
            ) : (
                <>
                    {/* Metrics Grid */}
                    <div className="grid grid-cols-4 gap-6 mb-8">
                        <MetricCard title="Total P&L" value={portfolio.total_pnl} isCurrency />
                        <MetricCard title="Realized P&L" value={portfolio.realized_pnl} isCurrency />
                        <MetricCard title="Unrealized P&L" value={portfolio.unrealized_pnl} isCurrency />
                        <MetricCard title="Open Positions" value={portfolio.open_positions.length} />
                    </div>

                    {/* Open Positions */}
                    <div className="mb-8">
                        <h2 className="text-xl font-semibold mb-4 text-white flex items-center gap-2">
                            <span className="w-2 h-2 rounded-full bg-blue-500"></span> Open Positions
                        </h2>
                        <div className="bg-[#1e222d] rounded-lg overflow-hidden border border-gray-800">
                            <table className="w-full text-left text-sm">
                                <thead className="bg-[#2a2e39] text-gray-400">
                                    <tr>
                                        <th className="p-3">Time</th>
                                        <th className="p-3">Symbol</th>
                                        <th className="p-3">Type</th>
                                        <th className="p-3">Qty</th>
                                        <th className="p-3">Entry</th>
                                        <th className="p-3">LTP</th>
                                        <th className="p-3">P&L</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {portfolio.open_positions.length === 0 ? (
                                        <tr><td colSpan="7" className="p-6 text-center text-gray-500 italic">No active positions currently</td></tr>
                                    ) : (
                                        portfolio.open_positions.map((pos, i) => (
                                            <tr key={i} className="border-t border-gray-800 hover:bg-[#2a2e39] transition-colors">
                                                <td className="p-3 text-gray-400">{new Date(pos.entry_time).toLocaleTimeString()}</td>
                                                <td className="p-3 font-medium text-white">{pos.symbol}</td>
                                                <td className={`p-3 font-bold ${pos.option_type === 'CE' ? 'text-green-400' : 'text-red-400'}`}>
                                                    {pos.strike_price} {pos.option_type}
                                                </td>
                                                <td className="p-3">{pos.quantity}</td>
                                                <td className="p-3 font-mono">{pos.entry_price}</td>
                                                <td className="p-3 font-mono">{pos.current_price || '-'}</td>
                                                <td className={`p-3 font-bold font-mono ${pos.unrealized_pnl >= 0 ? 'text-green-500' : 'text-red-500'}`}>
                                                    {pos.unrealized_pnl?.toFixed(2)}
                                                </td>
                                            </tr>
                                        ))
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>

                    {/* Trade History */}
                    <div>
                        <h2 className="text-xl font-semibold mb-4 text-white flex items-center gap-2">
                            <span className="w-2 h-2 rounded-full bg-purple-500"></span> Recent Trade History
                        </h2>
                        <div className="bg-[#1e222d] rounded-lg overflow-hidden border border-gray-800 max-h-96 overflow-y-auto">
                            <table className="w-full text-left text-sm">
                                <thead className="bg-[#2a2e39] text-gray-400 sticky top-0">
                                    <tr>
                                        <th className="p-3">Entry Time</th>
                                        <th className="p-3">Exit Time</th>
                                        <th className="p-3">Symbol</th>
                                        <th className="p-3">Strat</th>
                                        <th className="p-3">Reason</th>
                                        <th className="p-3">P&L</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {history.length === 0 ? (
                                        <tr><td colSpan="6" className="p-6 text-center text-gray-500 italic">No trade history found</td></tr>
                                    ) : (
                                        history.slice().reverse().map((trade, i) => (
                                            <tr key={i} className="border-t border-gray-800 hover:bg-[#2a2e39] transition-colors">
                                                <td className="p-3 text-gray-400 whitespace-nowrap">{new Date(trade.entry_time).toLocaleString()}</td>
                                                <td className="p-3 text-gray-400 whitespace-nowrap">{trade.exit_time ? new Date(trade.exit_time).toLocaleTimeString() : '-'}</td>
                                                <td className="p-3 font-medium text-white">{trade.symbol} {trade.strike_price} {trade.option_type}</td>
                                                <td className="p-3 text-xs text-gray-400">{trade.strategy_name}</td>
                                                <td className="p-3 text-xs text-gray-300 max-w-xs truncate" title={trade.reason}>{trade.reason}</td>
                                                <td className={`p-3 font-bold font-mono ${trade.pnl >= 0 ? 'text-green-500' : 'text-red-500'}`}>
                                                    {trade.pnl.toFixed(2)}
                                                </td>
                                            </tr>
                                        ))
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                </>
            )}
        </div>
    );
};

const MetricCard = ({ title, value, isCurrency }) => {
    const isPositive = value >= 0;
    const colorClass = title.includes("Positions")
        ? "text-white"
        : (isPositive ? 'text-green-500' : 'text-red-500');

    return (
        <div className="bg-[#1e222d] p-4 rounded-lg border border-gray-800">
            <div className="text-gray-500 text-sm mb-1">{title}</div>
            <div className={`text-2xl font-bold ${colorClass}`}>
                {isCurrency ? '₹' : ''}{typeof value === 'number' ? value.toFixed(2) : value}
            </div>
        </div>
    );
};

export default PaperTradingPage;
