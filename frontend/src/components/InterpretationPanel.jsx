import { useState, useEffect } from 'react';
import { apiService } from '../services/api';
import { AlertTriangle, TrendingUp, TrendingDown, Minus, Download, ChevronRight, ChevronDown } from 'lucide-react';

/**
 * Trading Interpretation Panel
 * Shows live trading signals and interpretations
 * Collapsible - minimizes to a small header bar instead of closing
 */
const InterpretationPanel = ({ symbol, timeframe, expiry, collapsed = false, onToggleCollapse }) => {
    const [interpretation, setInterpretation] = useState(null);
    const [loading, setLoading] = useState(true);
    const [enabled, setEnabled] = useState(true);

    // Fetch interpretation
    useEffect(() => {
        const fetchInterpretation = async () => {
            try {
                const data = await apiService.getInterpretations(symbol, timeframe, expiry);
                if (data.enabled === false) {
                    setEnabled(false);
                } else {
                    setInterpretation(data);
                }
            } catch (err) {
                console.error('Failed to fetch interpretation:', err);
            } finally {
                setLoading(false);
            }
        };

        fetchInterpretation();
        // Refresh every 30 seconds
        const interval = setInterval(fetchInterpretation, 30000);
        return () => clearInterval(interval);
    }, [symbol, timeframe, expiry]);

    const convertToCSV = (report) => {
        // 1. Summary Section
        let csv = 'Daily Trading Report\n';
        csv += `Symbol,${report.symbol}\n`;
        csv += `Date,${report.date}\n`;
        csv += `Day Type,${report.day_type}\n`;
        csv += `Total Signals,${report.total_signals}\n\n`;

        // 2. Signal Counts
        csv += 'Signal Counts\n';
        Object.entries(report.signal_counts || {}).forEach(([type, count]) => {
            csv += `${type},${count}\n`;
        });
        csv += '\n';

        // 3. Detailed Signals Header
        const headers = [
            'Time', 'Signal Type', 'Severity', 'Title', 'Action',
            'Underlying Price', 'Straddle Price', 'CE Price', 'PE Price',
            'Underlying Dir', 'Straddle Dir', 'Interpretation'
        ];
        csv += headers.join(',') + '\n';

        // 4. Signal Rows
        if (report.signals && Array.isArray(report.signals)) {
            report.signals.forEach(sig => {
                const time = new Date(sig.timestamp).toLocaleTimeString();
                const row = [
                    time,
                    sig.signal_type,
                    sig.severity,
                    `"${sig.title}"`, // Quote to handle commas
                    `"${sig.action}"`,
                    sig.underlying_price,
                    sig.straddle_price,
                    sig.ce_price,
                    sig.pe_price,
                    sig.underlying_direction,
                    sig.straddle_direction,
                    `"${sig.interpretation}"`
                ];
                csv += row.join(',') + '\n';
            });
        }

        return csv;
    };

    const handleDownloadReport = async () => {
        try {
            const report = await apiService.getDailyReport(symbol);

            // Convert to CSV
            const csvContent = convertToCSV(report);

            const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = `${symbol}-trading-report-${new Date().toISOString().slice(0, 10)}.csv`;
            link.click();
            URL.revokeObjectURL(url);
        } catch (err) {
            console.error('Failed to download report:', err);
        }
    };

    if (!enabled) {
        return null; // Feature disabled
    }

    const getSignalIcon = (signalType) => {
        switch (signalType) {
            case 'ultra_bullish_sellers':
            case 'strong_trend':
                return <TrendingUp className="text-green-400" size={20} />;
            case 'risky_trend':
            case 'iv_burst':
                return <AlertTriangle className="text-red-400" size={20} />;
            case 'choppy':
                return <Minus className="text-yellow-400" size={20} />;
            default:
                return <TrendingDown className="text-gray-400" size={20} />;
        }
    };

    const getSeverityColor = (severity) => {
        switch (severity) {
            case 'high': return 'border-red-500 bg-red-900/20';
            case 'medium': return 'border-yellow-500 bg-yellow-900/20';
            case 'low': return 'border-green-500 bg-green-900/20';
            default: return 'border-gray-500 bg-gray-900/20';
        }
    };

    const getDirectionArrow = (direction) => {
        switch (direction) {
            case 'up': return '↑';
            case 'down': return '↓';
            default: return '→';
        }
    };

    if (loading) {
        return (
            <div className="bg-dark-card border border-gray-700 rounded-lg p-4 animate-pulse">
                <div className="h-4 bg-gray-700 rounded w-3/4 mb-2"></div>
                <div className="h-3 bg-gray-700 rounded w-1/2"></div>
            </div>
        );
    }

    const signal = interpretation?.signal;
    const regime = interpretation?.regime;

    return (
        <div className="bg-dark-card border border-gray-700 rounded-lg overflow-hidden">
            {/* Header - Always visible, clickable to expand when collapsed */}
            <div
                className={`flex items-center justify-between px-3 py-2 bg-gray-800 border-b border-gray-700 ${collapsed ? 'cursor-pointer hover:bg-gray-700' : ''}`}
                onClick={collapsed ? onToggleCollapse : undefined}
            >
                <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-white">📊 Trading Signals</span>
                    <span className="text-xs text-gray-500">{symbol}</span>
                </div>
                <div className="flex items-center gap-2">
                    {!collapsed && (
                        <button
                            onClick={handleDownloadReport}
                            className="p-1 text-gray-400 hover:text-white transition-colors"
                            title="Download Daily Report"
                        >
                            <Download size={14} />
                        </button>
                    )}
                    {onToggleCollapse && (
                        <button
                            onClick={(e) => { e.stopPropagation(); onToggleCollapse(); }}
                            className="p-1 text-gray-400 hover:text-white transition-colors"
                            title={collapsed ? "Expand Panel" : "Collapse Panel"}
                        >
                            {collapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
                        </button>
                    )}
                </div>
            </div>

            {/* Content - Only visible when not collapsed */}
            {!collapsed && (
                <div className="p-3 space-y-3">
                    {/* Current Signal */}
                    {signal ? (
                        <div className={`border rounded-lg p-3 ${getSeverityColor(signal.severity)}`}>
                            <div className="flex items-center gap-2 mb-2">
                                {getSignalIcon(signal.signal_type)}
                                <span className="font-medium text-white text-sm">{signal.title}</span>
                            </div>

                            <p className="text-xs text-gray-300 mb-2">{signal.interpretation}</p>

                            <div className="flex items-center gap-4 text-xs text-gray-400 mb-2">
                                <span>
                                    Underlying: <span className={signal.underlying_direction === 'up' ? 'text-green-400' : signal.underlying_direction === 'down' ? 'text-red-400' : 'text-gray-400'}>
                                        {getDirectionArrow(signal.underlying_direction)}
                                    </span>
                                </span>
                                <span>
                                    Straddle: <span className={signal.straddle_direction === 'up' ? 'text-red-400' : signal.straddle_direction === 'down' ? 'text-green-400' : 'text-gray-400'}>
                                        {getDirectionArrow(signal.straddle_direction)}
                                    </span>
                                </span>
                            </div>

                            <div className="bg-gray-800/50 rounded px-2 py-1 text-xs">
                                <span className="text-gray-500">Action: </span>
                                <span className="text-cyan-400">{signal.action}</span>
                            </div>
                        </div>
                    ) : (
                        <div className="text-center py-4 text-gray-500 text-sm">
                            No signal detected. Market neutral.
                        </div>
                    )}

                    {/* IV Regime */}
                    {regime && (
                        <div className="bg-gray-800/50 rounded-lg p-2">
                            <div className="text-xs text-gray-500 mb-1">IV Regime (15m)</div>
                            <div className="flex items-center justify-between">
                                <span className={`text-sm font-medium ${regime.regime === 'low_iv' ? 'text-green-400' :
                                    regime.regime === 'high_iv' ? 'text-red-400' : 'text-yellow-400'
                                    }`}>
                                    {regime.description}
                                </span>
                            </div>
                        </div>
                    )}

                    {/* Quick Reference */}
                    <div className="text-[10px] text-gray-600 border-t border-gray-700 pt-2">
                        <div className="flex justify-between">
                            <span>↓U + ↓S = Sell</span>
                            <span>↓U + ↑S = Wait</span>
                            <span>Flat = Choppy</span>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};

export default InterpretationPanel;
