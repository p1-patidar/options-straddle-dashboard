import { useState, useEffect } from 'react';
import ChartPanel from './components/ChartPanel';
import PaperTradingPage from './pages/PaperTradingPage';
import { apiService } from './services/api';

import SystemStatusWidget from './components/SystemStatusWidget';

/**
 * Multi-Chart Dashboard
 * Displays NIFTY, BANKNIFTY, and SENSEX straddle charts simultaneously
 * Each chart has its own independent configuration
 */
function App() {
    const [instruments, setInstruments] = useState([]);
    const [loading, setLoading] = useState(true);
    const [currentTime, setCurrentTime] = useState(new Date());
    const [currentView, setCurrentView] = useState('dashboard'); // 'dashboard' | 'paper-trading'

    // Staggered rendering - prevents all charts from hitting backend at once
    const [visibleSymbols, setVisibleSymbols] = useState([]);
    const [systemStatus, setSystemStatus] = useState({ status: 'connecting' });

    // Update clock every second
    useEffect(() => {
        const timer = setInterval(() => setCurrentTime(new Date()), 1000);
        return () => clearInterval(timer);
    }, []);

    // Load instruments on mount with fallback timeout
    useEffect(() => {
        // Fallback: show dashboard after 2 seconds even if API is slow
        const timeoutId = setTimeout(() => setLoading(false), 2000);

        const loadInstruments = async () => {
            try {
                const data = await apiService.getInstruments();
                setInstruments(data.instruments);
                setLoading(false);
                clearTimeout(timeoutId);
            } catch (err) {
                console.error('Failed to load instruments:', err);
                setLoading(false);
                clearTimeout(timeoutId);
            }
        };
        loadInstruments();

        return () => clearTimeout(timeoutId);
    }, []);

    // Poll System Status
    useEffect(() => {
        const fetchStatus = async () => {
            try {
                const status = await apiService.getSystemStatus();
                setSystemStatus(status);
            } catch (err) {
                setSystemStatus({ status: 'offline', error: true });
            }
        };
        const timer = setInterval(fetchStatus, 5000);
        fetchStatus();
        return () => clearInterval(timer);
    }, []);

    // Fixed list of symbols to display
    const symbols = ['NIFTY', 'BANKNIFTY', 'SENSEX'];

    // Chart panels now render immediately - the sequential queue in api.js
    // handles request ordering (one at a time, wait for completion)
    useEffect(() => {
        if (loading) return;

        // All symbols render at once - API layer queues requests sequentially
        setVisibleSymbols(symbols);
    }, [loading]);

    if (loading) {
        return (
            <div className="min-h-screen bg-[#131722] flex items-center justify-center">
                <div className="text-center">
                    <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary mx-auto mb-4"></div>
                    <p className="text-gray-500">Loading Dashboard...</p>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-[#131722] overflow-y-auto">
            {/* Header */}
            <div className="bg-[#1e222d] border-b border-gray-800 px-4 py-3 sticky top-0 z-50 flex items-center justify-between">
                <div className="flex items-center space-x-3">
                    <div className="w-10 h-10 bg-gradient-to-br from-primary via-cyan-500 to-blue-600 rounded-xl flex items-center justify-center shadow-lg">
                        <span className="text-white font-bold text-sm">STI</span>
                    </div>
                    <div>
                        <h1 className="text-white font-semibold text-lg">ATM Straddle Dashboard</h1>
                        <p className="text-gray-500 text-xs">by Smart Traders India</p>
                    </div>

                    {/* Global P&L Summary in Header */}
                    <div className="ml-8 hidden md:flex items-center space-x-4">
                        <GlobalPnLBadge />
                    </div>
                </div>

                {/* Global Live Clock & Status */}
                <div className="flex items-center space-x-2 px-4 py-1 bg-gray-800/50 rounded-lg">
                    {systemStatus.error || systemStatus.status === 'error' ? (
                        <>
                            <div className="w-2 h-2 rounded-full bg-red-500 animate-pulse" />
                            <span className="text-red-400 text-xs font-medium">
                                {systemStatus.message ? 'Error' : 'Offline'}
                            </span>
                        </>
                    ) : (
                        <>
                            <div className="w-2 h-2 rounded-full bg-green-500 animate-pulse" />
                            <span className="text-green-400 text-xs font-medium">Live</span>
                        </>
                    )}
                    <span className="text-gray-300 text-sm font-mono">
                        {currentTime.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true })}
                    </span>
                </div>

                {/* Social Links - Header */}
                <div className="flex items-center space-x-3">
                    <a
                        href="https://www.youtube.com/@SmartTradersIndia"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-gray-400 hover:text-red-500 transition-colors"
                        title="Smart Traders India - YouTube"
                    >
                        <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
                            <path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z" />
                        </svg>
                    </a>
                    <a
                        href="https://www.youtube.com/@AlgoExpert-OO7"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-gray-400 hover:text-red-500 transition-colors"
                        title="AlgoExpert-OO7 - YouTube"
                    >
                        <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
                            <path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z" />
                        </svg>
                    </a>
                    <a
                        href="https://www.instagram.com/smart_traders_hub/"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-gray-400 hover:text-pink-500 transition-colors"
                        title="@smart_traders_hub - Instagram"
                    >
                        <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24">
                            <path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948 0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98-1.281-.059-1.69-.073-4.949-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.163 6.162 6.163 6.162-2.759 6.162-6.163c0-3.403-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.79-4-4 0-2.209 1.791-4 4-4s4 1.791 4 4c0 2.21-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44c.795 0 1.439-.645 1.439-1.44s-.644-1.44-1.439-1.44z" />
                        </svg>
                    </a>
                </div>
            </div>

            {/* Main Content Area */}
            <div className={currentView === 'paper-trading' ? 'block' : 'hidden'}>
                <PaperTradingPage onBack={() => setCurrentView('dashboard')} />
            </div>

            {/* Scrollable Chart Container */}
            <div className={`p-4 space-y-4 ${currentView === 'paper-trading' ? 'hidden' : 'block'}`}>
                {/* Staggered rendering - each chart loads 300ms after the previous */}
                {visibleSymbols.map(symbol => (
                    <ChartPanel
                        key={symbol}
                        symbol={symbol}
                        instruments={instruments}
                        onPaperTradeClick={() => setCurrentView('paper-trading')}
                    />
                ))}
                {/* Placeholder for loading charts */}
                {visibleSymbols.length < symbols.length && (
                    <div className="border border-gray-700 rounded-lg overflow-hidden mb-4 bg-[#131722] h-[300px] flex items-center justify-center">
                        <div className="text-center">
                            <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-primary mx-auto mb-2"></div>
                            <p className="text-gray-500 text-sm">Loading more charts...</p>
                        </div>
                    </div>
                )}
            </div>

            {/* System Status Widget (Always loaded, handles its own visibility) */}
            <SystemStatusWidget />

            {/* Footer with Branding */}
            <div className="bg-[#1e222d] border-t border-gray-800 px-4 py-3">
                <div className="flex items-center justify-between">
                    {/* Left - Developer Credit */}
                    <div className="flex items-center space-x-2 text-xs">
                        <span className="text-gray-500">Developed by</span>
                        <span className="text-primary font-medium">Pawan Patidar</span>
                    </div>

                    {/* Center - Social Links */}
                    <div className="flex items-center space-x-4">
                        <a
                            href="https://www.youtube.com/@SmartTradersIndia"
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center space-x-1 text-xs text-gray-400 hover:text-red-400 transition-colors"
                        >
                            <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24">
                                <path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z" />
                            </svg>
                            <span>Smart Traders India</span>
                        </a>
                        <a
                            href="https://www.youtube.com/@AlgoExpert-OO7"
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center space-x-1 text-xs text-gray-400 hover:text-red-400 transition-colors"
                        >
                            <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24">
                                <path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z" />
                            </svg>
                            <span>AlgoExpert-OO7</span>
                        </a>
                        <a
                            href="https://www.instagram.com/smart_traders_hub/"
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center space-x-1 text-xs text-gray-400 hover:text-pink-400 transition-colors"
                        >
                            <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 24 24">
                                <path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948 0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98-1.281-.059-1.69-.073-4.949-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.163 6.162 6.163 6.162-2.759 6.162-6.163c0-3.403-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.79-4-4 0-2.209 1.791-4 4-4s4 1.791 4 4c0 2.21-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44c.795 0 1.439-.645 1.439-1.44s-.644-1.44-1.439-1.44z" />
                            </svg>
                            <span>@smart_traders_hub</span>
                        </a>
                    </div>

                    {/* Right - Tech Stack */}
                    <div className="text-xs text-gray-600">
                        UTC+5:30
                    </div>
                </div>
            </div>
        </div>
    );
}

const GlobalPnLBadge = () => {
    const [status, setStatus] = useState(null);

    useEffect(() => {
        const fetch = async () => {
            try {
                const data = await apiService.getPaperTradeStatus();
                setStatus(data);
            } catch (e) { }
        };
        const interval = setInterval(fetch, 2000);
        fetch();
        return () => clearInterval(interval);
    }, []);

    if (!status || !status.portfolio) return null;

    const { total_pnl, realized_pnl, unrealized_pnl, balance, open_positions } = status.portfolio;
    const current_balance = balance || 1000000.0;
    const isProfitable = total_pnl >= 0;

    // Helper for compact stats
    const StatItem = ({ label, value, colorClass = "text-white", subValue = null }) => (
        <div className="flex flex-col mx-3 first:ml-0">
            <span className="text-[9px] text-gray-500 uppercase font-semibold tracking-wider">{label}</span>
            <div className="flex items-baseline space-x-1">
                <span className={`text-sm font-bold font-mono ${colorClass}`}>{value}</span>
                {subValue && <span className="text-[10px] text-gray-400 font-mono">{subValue}</span>}
            </div>
        </div>
    );

    return (
        <div className="flex items-center bg-[#131722] border border-gray-700 rounded-lg px-4 py-1 shadow-sm">
            {/* Strategy & Status */}
            <div className="flex flex-col mr-4 pr-4 border-r border-gray-700">
                <span className="text-[9px] text-gray-500 uppercase font-semibold">Mode</span>
                <span className="text-xs font-bold text-cyan-400">{status.active_strategy || 'Auto'}</span>
            </div>

            {/* Capital */}
            <StatItem
                label="Capital"
                value={`₹${(current_balance / 1000).toFixed(1)}k`}
                colorClass="text-gray-300"
            />

            {/* Realized */}
            <StatItem
                label="Realized"
                value={realized_pnl.toFixed(0)}
                colorClass={realized_pnl >= 0 ? "text-green-400" : "text-red-400"}
            />

            {/* Unrealized */}
            <StatItem
                label="Unrealized"
                value={unrealized_pnl.toFixed(0)}
                colorClass={unrealized_pnl >= 0 ? "text-green-400" : "text-red-400"}
            />

            {/* Total P&L (Highlight) */}
            <div className="flex flex-col ml-2 pl-4 border-l border-gray-700">
                <span className="text-[9px] text-gray-400 uppercase font-semibold">Total P&L</span>
                <span className={`text-lg font-bold font-mono ${isProfitable ? 'text-green-400' : 'text-red-400'}`}>
                    {total_pnl > 0 ? '+' : ''}{total_pnl.toFixed(2)}
                </span>
            </div>
        </div>
    );
};

export default App;
