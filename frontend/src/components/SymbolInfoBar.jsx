import React from 'react';
import { ChevronDown, TrendingUp, TrendingDown, Circle } from 'lucide-react';

/**
 * TradingView-style Symbol Info Bar
 * Displays trading symbol, OHLC data, premiums, and status in a compact format
 */
const SymbolInfoBar = ({
    instrument,
    instruments,
    onInstrumentChange,
    expiries,
    selectedExpiries,
    onExpiryToggle,
    currentPrice,
    latestCandle,
    lastUpdated,
    isPaused,
    pnl = null, // Optional P&L prop
    isFixed = false // New prop - when true, symbol cannot be changed
}) => {
    const [showInstrumentDropdown, setShowInstrumentDropdown] = React.useState(false);
    const [showExpiryDropdown, setShowExpiryDropdown] = React.useState(false);

    // Get selected expiry label
    const getSelectedExpiryLabel = () => {
        if (selectedExpiries.length === 0) return 'Select Expiry';
        const exp = expiries.find(e => e.value === selectedExpiries[0]);
        return exp ? exp.label : selectedExpiries[0];
    };

    // Format price with color
    const formatPriceChange = (price, prevPrice) => {
        if (!price || !prevPrice) return { value: price, isUp: null };
        return {
            value: price,
            isUp: price >= prevPrice
        };
    };

    return (
        <div className="bg-[#1e222d] border-b border-gray-800">
            {/* Main Symbol Row */}
            <div className="flex items-center justify-between px-4 py-2">
                {/* Left Section: Symbol Info */}
                <div className="flex items-center space-x-4">
                    {/* Instrument Selector - Only show dropdown if not fixed */}
                    <div className="relative">
                        {isFixed ? (
                            <div className="flex items-center space-x-2 px-3 py-1.5">
                                <Circle className="w-3 h-3 text-primary fill-primary" />
                                <span className="text-white font-semibold text-lg">{instrument}</span>
                                <span className="text-gray-400 text-sm">Straddle</span>
                            </div>
                        ) : (
                            <>
                                <button
                                    onClick={() => setShowInstrumentDropdown(!showInstrumentDropdown)}
                                    className="flex items-center space-x-2 hover:bg-gray-800 px-3 py-1.5 rounded transition-colors"
                                >
                                    <Circle className="w-3 h-3 text-primary fill-primary" />
                                    <span className="text-white font-semibold text-lg">{instrument}</span>
                                    <span className="text-gray-400 text-sm">Straddle</span>
                                    <ChevronDown className="w-4 h-4 text-gray-400" />
                                </button>

                                {showInstrumentDropdown && (
                                    <div className="absolute top-full left-0 mt-1 bg-[#1e222d] border border-gray-700 rounded-lg shadow-xl z-50 min-w-[180px]">
                                        {instruments.map(inst => (
                                            <button
                                                key={inst.value}
                                                onClick={() => {
                                                    onInstrumentChange(inst.value);
                                                    setShowInstrumentDropdown(false);
                                                }}
                                                className={`w-full text-left px-4 py-2 hover:bg-gray-700 transition-colors first:rounded-t-lg last:rounded-b-lg ${instrument === inst.value ? 'text-primary' : 'text-gray-300'}`}
                                            >
                                                {inst.label}
                                            </button>
                                        ))}
                                    </div>
                                )}
                            </>
                        )}
                    </div>

                    {/* Strike Price */}
                    <div className="flex items-center space-x-1 text-sm border-l border-gray-700 pl-4">
                        <span className="text-gray-400">Strike:</span>
                        <span className="text-yellow-400 font-medium">
                            {currentPrice?.strike?.toLocaleString() || '--'}
                        </span>
                    </div>

                    {/* Expiry Selector */}
                    <div className="relative border-l border-gray-700 pl-4">
                        <button
                            onClick={() => setShowExpiryDropdown(!showExpiryDropdown)}
                            className="flex items-center space-x-2 hover:bg-gray-800 px-2 py-1 rounded transition-colors text-sm"
                        >
                            <span className="text-gray-400">Exp:</span>
                            <span className="text-cyan-400 font-medium">{getSelectedExpiryLabel()}</span>
                            <ChevronDown className="w-3 h-3 text-gray-400" />
                        </button>

                        {showExpiryDropdown && (
                            <div className="absolute top-full left-0 mt-1 bg-[#1e222d] border border-gray-700 rounded-lg shadow-xl z-50 min-w-[150px] max-h-[200px] overflow-y-auto">
                                {expiries.map(exp => (
                                    <button
                                        key={exp.value}
                                        onClick={() => {
                                            onExpiryToggle(exp.value);
                                            setShowExpiryDropdown(false);
                                        }}
                                        className={`w-full text-left px-4 py-2 hover:bg-gray-700 transition-colors text-sm first:rounded-t-lg last:rounded-b-lg ${selectedExpiries.includes(exp.value) ? 'text-cyan-400 bg-cyan-900/20' : 'text-gray-300'}`}
                                    >
                                        {exp.label}
                                    </button>
                                ))}
                            </div>
                        )}
                    </div>
                </div>

                {/* Center Section: OHLC Data */}
                <div className="flex items-center space-x-4 text-sm">
                    {latestCandle ? (
                        <>
                            <div className="flex items-center space-x-1">
                                <span className="text-gray-500">O</span>
                                <span className="text-gray-300">{latestCandle.open?.toFixed(2)}</span>
                            </div>
                            <div className="flex items-center space-x-1">
                                <span className="text-gray-500">H</span>
                                <span className="text-green-400">{latestCandle.high?.toFixed(2)}</span>
                            </div>
                            <div className="flex items-center space-x-1">
                                <span className="text-gray-500">L</span>
                                <span className="text-red-400">{latestCandle.low?.toFixed(2)}</span>
                            </div>
                            <div className="flex items-center space-x-1">
                                <span className="text-gray-500">C</span>
                                <span className={`font-medium ${latestCandle.close >= latestCandle.open ? 'text-green-400' : 'text-red-400'}`}>
                                    {latestCandle.close?.toFixed(2)}
                                </span>
                            </div>
                        </>
                    ) : (
                        <span className="text-gray-500">Loading OHLC...</span>
                    )}
                </div>

                {/* Right Section: Price & P&L Display */}
                <div className="flex items-center space-x-6">
                    {/* P&L Display - Only if available */}
                    {pnl !== null && pnl !== undefined && (
                        <div className="flex flex-col items-end mr-2">
                            <span className="text-[10px] text-gray-500 uppercase tracking-wider">Live P&L</span>
                            <span className={`text-xl font-bold font-mono ${pnl >= 0 ? 'text-green-500' : 'text-red-500'}`}>
                                {pnl > 0 ? '+' : ''}{pnl.toFixed(2)}
                            </span>
                        </div>
                    )}

                    {/* Straddle Price */}
                    <div className="flex items-center space-x-3">
                        <div className="text-right">
                            <div className="text-2xl font-bold text-primary">
                                ₹{currentPrice?.straddle_price?.toLocaleString() || '--'}
                            </div>
                        </div>

                        {/* Premium Breakdown */}
                        <div className="flex flex-col text-xs border-l border-gray-700 pl-3">
                            <div className="flex items-center space-x-2">
                                <TrendingUp className="w-3 h-3 text-green-400" />
                                <span className="text-gray-400">CE:</span>
                                <span className="text-green-400 font-medium">
                                    {currentPrice?.call_premium?.toFixed(2) || '--'}
                                </span>
                            </div>
                            <div className="flex items-center space-x-2">
                                <TrendingDown className="w-3 h-3 text-red-400" />
                                <span className="text-gray-400">PE:</span>
                                <span className="text-red-400 font-medium">
                                    {currentPrice?.put_premium?.toFixed(2) || '--'}
                                </span>
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            {/* Underlying Price Row */}
            <div className="flex items-center px-4 py-1 bg-[#181b26] text-xs border-t border-gray-800">
                <span className="text-gray-500 mr-2">Underlying:</span>
                <span className="text-yellow-400 font-medium mr-4">
                    ₹{currentPrice?.underlying_price?.toLocaleString() || '--'}
                </span>
                <span className="text-gray-600">|</span>
                <span className="text-gray-500 ml-4">
                    {instrument === 'NIFTY' ? 'Nifty 50 Index - NSE' :
                        instrument === 'BANKNIFTY' ? 'Bank Nifty Index - NSE' :
                            instrument === 'SENSEX' ? 'Sensex Index - BSE' : instrument}
                </span>
            </div>
        </div>
    );
};

export default SymbolInfoBar;
