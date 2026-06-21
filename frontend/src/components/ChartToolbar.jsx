import React, { useState } from 'react';
import {
    BarChart2,
    LineChart,
    Activity,
    Camera,
    ChevronDown,
    TrendingUp,
    Play,
    Pause
} from 'lucide-react';

const ChartToolbar = ({
    timeframe,
    onTimeframeChange,
    chartType,
    onChartTypeChange,
    onScreenshot,
    onCopyToClipboard,
    onResetZoom,
    onZoomIn,
    onZoomOut,
    indicators,
    onToggleIndicator,
    showOverlay,
    onOverlayChange,
    underlyingType,
    onUnderlyingTypeChange,
    isPaused,
    onPauseToggle,
    expiries = [],
    selectedExpiries = [],
    onExpiryToggle,
    showStraddle = true,
    onShowStraddleChange,
    showUnderlying = true,
    onShowUnderlyingChange,
    signalsCollapsed = false,
    onToggleSignalsCollapse,
    onDownloadData // New prop
}) => {
    const [showIndicators, setShowIndicators] = useState(false);
    const [showTypes, setShowTypes] = useState(false);
    const [showExpiryDropdown, setShowExpiryDropdown] = useState(false);
    const [showCameraMenu, setShowCameraMenu] = useState(false);

    const timeframes = [
        { label: '1m', value: '1min' },
        { label: '3m', value: '3min' },
        { label: '5m', value: '5min' },
        { label: '15m', value: '15min' },
        { label: '30m', value: '30min' },
        { label: '1H', value: '1hour' },
        { label: '1D', value: '1day' },
    ];

    const chartTypes = [
        { label: 'Candles', value: 'candlestick', icon: BarChart2 },
        { label: 'Line', value: 'line', icon: LineChart },
        { label: 'Area', value: 'area', icon: Activity },
        { label: 'Heikin Ashi', value: 'heikin', icon: TrendingUp },
    ];

    const availableIndicators = [
        { id: 'sma', label: 'SMA (20)' },
        { id: 'ema', label: 'EMA (20)' },
        { id: 'bollinger', label: 'Bollinger Bands' },
        { id: 'supertrend', label: 'SuperTrend' },
    ];

    return (
        <div className="flex items-center space-x-2 bg-dark-card border-b border-gray-700 px-2 py-1">
            {/* Timeframes */}
            <div className="flex items-center space-x-1 border-r border-gray-700 pr-2">
                {timeframes.map((tf) => (
                    <button
                        key={tf.value}
                        onClick={() => onTimeframeChange(tf.value)}
                        className={`px-2 py-1 text-xs font-medium rounded hover:bg-gray-700 transition-colors ${timeframe === tf.value ? 'text-primary bg-gray-800' : 'text-gray-400'
                            }`}
                    >
                        {tf.label}
                    </button>
                ))}
            </div>

            {/* Expiry Selector */}
            {expiries.length > 0 && (
                <div className="relative border-r border-gray-700 pr-2">
                    <button
                        onClick={() => setShowExpiryDropdown(!showExpiryDropdown)}
                        className="flex items-center space-x-1 px-2 py-1 text-gray-400 hover:text-white hover:bg-gray-700 rounded transition-colors text-xs"
                        title="Select Expiry"
                    >
                        <span className="text-gray-500">Exp:</span>
                        <span className="text-cyan-400 font-medium">
                            {expiries.find(e => e.value === selectedExpiries[0])?.label || 'Select'}
                        </span>
                        <ChevronDown size={12} />
                    </button>

                    {showExpiryDropdown && (
                        <div className="absolute top-full left-0 mt-1 bg-dark-card border border-gray-700 rounded shadow-xl z-50 min-w-[120px] max-h-[200px] overflow-y-auto">
                            {expiries.map(exp => (
                                <button
                                    key={exp.value}
                                    onClick={() => {
                                        onExpiryToggle(exp.value);
                                        setShowExpiryDropdown(false);
                                    }}
                                    className={`w-full text-left px-3 py-2 text-xs hover:bg-gray-700 transition-colors ${selectedExpiries.includes(exp.value) ? 'text-cyan-400 bg-cyan-900/20' : 'text-gray-300'
                                        }`}
                                >
                                    {exp.label}
                                </button>
                            ))}
                        </div>
                    )}
                </div>
            )}

            {/* Chart Type (Straddle) */}
            <div className="relative border-r border-gray-700 pr-2">
                <span className="text-[10px] text-gray-500 block -mb-0.5 ml-2">Straddle</span>
                <button
                    onClick={() => setShowTypes(!showTypes)}
                    className="flex items-center space-x-1 px-2 py-1 text-gray-400 hover:text-white hover:bg-gray-700 rounded transition-colors"
                    title="Straddle Chart Type"
                >
                    <BarChart2 size={16} />
                    <span className="text-xs">{chartTypes.find(t => t.value === chartType)?.label || 'Candles'}</span>
                    <ChevronDown size={12} />
                </button>

                {showTypes && (
                    <div className="absolute top-full left-0 mt-1 w-32 bg-dark-card border border-gray-700 rounded shadow-xl z-50 py-1">
                        {chartTypes.map((type) => (
                            <button
                                key={type.value}
                                onClick={() => {
                                    onChartTypeChange(type.value);
                                    setShowTypes(false);
                                }}
                                className={`w-full text-left px-3 py-2 text-sm flex items-center space-x-2 hover:bg-gray-700 ${chartType === type.value ? 'text-primary' : 'text-gray-300'
                                    }`}
                            >
                                <type.icon size={14} />
                                <span>{type.label}</span>
                            </button>
                        ))}
                    </div>
                )}
            </div>
            {/* Chart Type (Underlying) */}
            <div className="relative border-r border-gray-700 pr-2">
                <span className="text-[10px] text-gray-500 block -mb-0.5 ml-2">Underlying</span>
                <div className="flex items-center">
                    <button
                        onClick={() => onUnderlyingTypeChange('line')}
                        className={`px-2 py-1 text-xs rounded-l transition-colors ${underlyingType === 'line' ? 'bg-gray-700 text-primary' : 'text-gray-400 hover:text-white'}`}
                        title="Underlying as Line"
                    >
                        <LineChart size={14} />
                    </button>
                    <button
                        onClick={() => onUnderlyingTypeChange('candlestick')}
                        className={`px-2 py-1 text-xs rounded-r transition-colors ${underlyingType === 'candlestick' ? 'bg-gray-700 text-primary' : 'text-gray-400 hover:text-white'}`}
                        title="Underlying as Candles"
                    >
                        <BarChart2 size={14} />
                    </button>
                </div>
            </div>

            {/* Visibility Toggles */}
            <div className="flex items-center gap-2 border-r border-gray-700 pr-2">
                <button
                    onClick={() => onShowStraddleChange && onShowStraddleChange(!showStraddle)}
                    className={`flex items-center gap-1 px-2 py-1 text-xs rounded transition-colors ${showStraddle ? 'bg-primary/20 text-primary' : 'bg-gray-700 text-gray-500'}`}
                    title="Toggle Straddle"
                >
                    <div className={`w-3 h-3 rounded-sm border ${showStraddle ? 'bg-primary border-primary' : 'border-gray-500'} flex items-center justify-center`}>
                        {showStraddle && <span className="text-[8px] text-white">✓</span>}
                    </div>
                    <span>Straddle</span>
                </button>
                <button
                    onClick={() => onShowUnderlyingChange && onShowUnderlyingChange(!showUnderlying)}
                    className={`flex items-center gap-1 px-2 py-1 text-xs rounded transition-colors ${showUnderlying ? 'bg-yellow-500/20 text-yellow-400' : 'bg-gray-700 text-gray-500'}`}
                    title="Toggle Underlying"
                >
                    <div className={`w-3 h-3 rounded-sm border ${showUnderlying ? 'bg-yellow-500 border-yellow-500' : 'border-gray-500'} flex items-center justify-center`}>
                        {showUnderlying && <span className="text-[8px] text-white">✓</span>}
                    </div>
                    <span>Spot</span>
                </button>
                <button
                    onClick={() => onToggleSignalsCollapse && onToggleSignalsCollapse()}
                    className={`flex items-center gap-1 px-2 py-1 text-xs rounded transition-colors ${!signalsCollapsed ? 'bg-cyan-500/20 text-cyan-400' : 'bg-gray-700 text-gray-500'}`}
                    title={signalsCollapsed ? "Expand Signals Panel" : "Collapse Signals Panel"}
                >
                    <div className={`w-3 h-3 rounded-sm border ${!signalsCollapsed ? 'bg-cyan-500 border-cyan-500' : 'border-gray-500'} flex items-center justify-center`}>
                        {!signalsCollapsed && <span className="text-[8px] text-white">✓</span>}
                    </div>
                    <span>Signals</span>
                </button>
            </div>

            {/* Indicators */}
            <div className="relative">
                <button
                    onClick={() => setShowIndicators(!showIndicators)}
                    className="flex items-center space-x-1 px-2 py-1 text-gray-400 hover:text-white hover:bg-gray-700 rounded transition-colors"
                    title="Indicators"
                >
                    <Activity size={16} />
                    <span className="text-xs">Indicators</span>
                    <ChevronDown size={12} />
                </button>

                {showIndicators && (
                    <div className="absolute top-full left-0 mt-1 w-48 bg-dark-card border border-gray-700 rounded shadow-xl z-50 py-1">
                        {availableIndicators.map((ind) => (
                            <button
                                key={ind.id}
                                onClick={() => onToggleIndicator(ind.id)}
                                className="w-full text-left px-3 py-2 text-sm flex items-center justify-between hover:bg-gray-700 text-gray-300"
                            >
                                <span>{ind.label}</span>
                                {indicators[ind.id] && <span className="text-primary">✓</span>}
                            </button>
                        ))}
                    </div>
                )}
            </div>

            <div className="flex-grow"></div>

            {/* Tools */}
            <div className="flex items-center space-x-1 border-l border-gray-700 pl-2">
                <button
                    onClick={onPauseToggle}
                    className={`p-1.5 rounded transition-colors ${isPaused ? 'text-red-400 hover:bg-red-900/30' : 'text-green-400 hover:bg-green-900/30'}`}
                    title={isPaused ? "Resume Updates" : "Pause Updates"}
                >
                    {isPaused ? <Play size={16} fill="currentColor" /> : <Pause size={16} fill="currentColor" />}
                </button>

                {/* Camera/Screenshot Dropdown */}
                <div className="relative">
                    <button
                        onClick={() => setShowCameraMenu(!showCameraMenu)}
                        className="p-1.5 text-gray-400 hover:text-white hover:bg-gray-700 rounded transition-colors"
                        title="Screenshot Options"
                    >
                        <Camera size={16} />
                    </button>

                    {showCameraMenu && (
                        <div className="absolute top-full right-0 mt-1 w-40 bg-dark-card border border-gray-700 rounded shadow-xl z-50 py-1">
                            <button
                                onClick={() => {
                                    onScreenshot && onScreenshot();
                                    setShowCameraMenu(false);
                                }}
                                className="w-full text-left px-3 py-2 text-sm flex items-center gap-2 hover:bg-gray-700 text-gray-300"
                            >
                                <span>📸</span>
                                <span>Screenshot</span>
                            </button>
                            <button
                                onClick={() => {
                                    onDownloadData && onDownloadData(); // Trigger OHLC download
                                    setShowCameraMenu(false);
                                }}
                                className="w-full text-left px-3 py-2 text-sm flex items-center gap-2 hover:bg-gray-700 text-gray-300"
                            >
                                <span>📥</span>
                                <span>Download Excel Data</span>
                            </button>
                            <button
                                onClick={() => {
                                    onCopyToClipboard && onCopyToClipboard();
                                    setShowCameraMenu(false);
                                }}
                                className="w-full text-left px-3 py-2 text-sm flex items-center gap-2 hover:bg-gray-700 text-gray-300"
                            >
                                <span>📋</span>
                                <span>Copy to Clipboard</span>
                            </button>
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};

export default ChartToolbar;
