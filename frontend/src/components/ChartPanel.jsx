import { useState, useEffect, useCallback, useRef } from 'react';
import html2canvas from 'html2canvas';
import * as XLSX from 'xlsx';
import TradingViewChart from './Chart';
import SymbolInfoBar from './SymbolInfoBar';
import ChartToolbar from './ChartToolbar';
import InterpretationPanel from './InterpretationPanel';
import LiveTradeWidget from './LiveTradeWidget';
import { apiService } from '../services/api';

/**
 * Self-contained Chart Panel for a single instrument.
 * Each panel has its own state for expiry, timeframe, chart types, etc.
 */
const ChartPanel = ({ symbol, instruments, initialExpiry = null, onPaperTradeClick }) => {
    // Ref for fullscreen
    const panelRef = useRef(null);

    // State - All local to this panel
    const [expiries, setExpiries] = useState([]);
    const [selectedExpiries, setSelectedExpiries] = useState([]);

    // Timeframe with localStorage persistence
    const [timeframe, setTimeframe] = useState(() => {
        const saved = localStorage.getItem(`${symbol}_timeframe`);
        return saved || '1min';
    });

    // Save timeframe to localStorage when changed
    useEffect(() => {
        localStorage.setItem(`${symbol}_timeframe`, timeframe);
    }, [symbol, timeframe]);

    // Chart Types
    const [straddleType, setStraddleType] = useState('line');
    const [underlyingType, setUnderlyingType] = useState('line');

    // Visibility toggles with localStorage persistence
    const [showStraddle, setShowStraddle] = useState(() => {
        const saved = localStorage.getItem(`${symbol}_showStraddle`);
        return saved !== null ? JSON.parse(saved) : true;
    });
    const [showUnderlying, setShowUnderlying] = useState(() => {
        const saved = localStorage.getItem(`${symbol}_showUnderlying`);
        return saved !== null ? JSON.parse(saved) : true;
    });
    const [showOverlay, setShowOverlay] = useState(true);
    const [isPaused, setIsPaused] = useState(false);

    // Trading Signals Panel - collapse state (panel always visible, just minimized)
    const [signalsCollapsed, setSignalsCollapsed] = useState(() => {
        const saved = localStorage.getItem(`${symbol}_signalsCollapsed`);
        return saved !== null ? JSON.parse(saved) : false;
    });

    useEffect(() => {
        localStorage.setItem(`${symbol}_signalsCollapsed`, JSON.stringify(signalsCollapsed));
    }, [symbol, signalsCollapsed]);

    // Save visibility preferences to localStorage
    useEffect(() => {
        localStorage.setItem(`${symbol}_showStraddle`, JSON.stringify(showStraddle));
    }, [symbol, showStraddle]);

    useEffect(() => {
        localStorage.setItem(`${symbol}_showUnderlying`, JSON.stringify(showUnderlying));
    }, [symbol, showUnderlying]);

    const [straddleData, setStraddleData] = useState([]);
    const [underlyingData, setUnderlyingData] = useState(null);
    const [currentPrice, setCurrentPrice] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);

    // Indicators State
    const [indicators, setIndicators] = useState({
        sma: false,
        ema: false,
        bollinger: false,
        supertrend: false
    });

    // Load expiries when component mounts
    useEffect(() => {
        console.log(`[${symbol}] ChartPanel mounted, loading expiries...`);

        // Fallback: if expiries don't load in 3 seconds, hide loading spinner anyway
        const timeoutId = setTimeout(() => setLoading(false), 3000);

        const loadExpiries = async () => {
            try {
                console.log(`[${symbol}] Calling getExpiries API...`);
                const data = await apiService.getExpiries(symbol);
                console.log(`[${symbol}] Got expiries:`, data.expiries?.length, 'default:', data.default);
                setExpiries(data.expiries);

                // Priority: 1. Cached localStorage, 2. API default
                const cached = localStorage.getItem(`${symbol}_selectedExpiry`);
                console.log(`[${symbol}] Cached expiry from localStorage:`, cached);

                if (cached && data.expiries.some(e => e.value === cached)) {
                    console.log(`[${symbol}] Using cached expiry:`, cached);
                    setSelectedExpiries([cached]);
                } else if (data.default) {
                    console.log(`[${symbol}] Using API default:`, data.default);
                    setSelectedExpiries([data.default]);
                } else {
                    console.log(`[${symbol}] No expiry found - charts won't load!`);
                }
            } catch (err) {
                console.error(`[${symbol}] Failed to load expiries:`, err);
            }
        };
        loadExpiries();

        return () => clearTimeout(timeoutId);
    }, [symbol]);

    // Save selected expiry to localStorage when changed
    useEffect(() => {
        if (selectedExpiries.length > 0) {
            localStorage.setItem(`${symbol}_selectedExpiry`, selectedExpiries[0]);
        }
    }, [symbol, selectedExpiries]);

    // Handle Expiry Toggle
    const handleExpiryToggle = (expiryValue) => {
        setSelectedExpiries(prev => {
            if (prev.includes(expiryValue)) {
                if (prev.length === 1) return prev;
                return prev.filter(e => e !== expiryValue);
            } else {
                return [expiryValue];
            }
        });
    };

    // Toggle Indicator
    const toggleIndicator = (id) => {
        setIndicators(prev => ({ ...prev, [id]: !prev[id] }));
    };

    // Unique event names per panel
    const panelId = symbol.toLowerCase();

    const handleScreenshot = async () => {
        if (!panelRef.current) return;

        try {
            const canvas = await html2canvas(panelRef.current, {
                backgroundColor: '#131722',
                scale: 2, // Higher quality
                useCORS: true
            });

            // Download the image
            const link = document.createElement('a');
            link.download = `${symbol}-chart-${new Date().toISOString().slice(0, 19).replace(/:/g, '-')}.png`;
            link.href = canvas.toDataURL('image/png');
            link.click();
        } catch (err) {
            console.error('Failed to take screenshot:', err);
        }
    };

    const handleResetZoom = () => {
        window.dispatchEvent(new CustomEvent(`chart-reset-zoom-${panelId}`));
    };

    const handleZoomIn = () => {
        window.dispatchEvent(new CustomEvent(`chart-zoom-in-${panelId}`));
    };

    const handleZoomOut = () => {
        window.dispatchEvent(new CustomEvent(`chart-zoom-out-${panelId}`));
    };

    const handleCopyToClipboard = async () => {
        if (!panelRef.current) return;

        try {
            const canvas = await html2canvas(panelRef.current, {
                backgroundColor: '#131722',
                scale: 2,
                useCORS: true
            });

            // Convert canvas to blob and copy to clipboard
            canvas.toBlob(async (blob) => {
                if (blob) {
                    try {
                        await navigator.clipboard.write([
                            new ClipboardItem({ 'image/png': blob })
                        ]);
                        console.log('✅ Chart copied to clipboard!');
                    } catch (clipErr) {
                        console.error('Clipboard write failed:', clipErr);
                    }
                }
            }, 'image/png');
        } catch (err) {
            console.error('Failed to copy to clipboard:', err);
        }
    };

    const handleDownloadData = async () => {
        // Show lightweight indication (could use a toast in future)
        console.log("Starting batch download...");
        const timeframes = ['1min', '3min', '5min', '10min', '15min', '30min', '1hour'];

        try {
            // Defensive loading of XLSX to handle different build environments
            const X = XLSX.default || XLSX;
            const utils = X.utils;
            const writeFile = X.writeFile;

            if (!utils || !writeFile) {
                console.error("XLSX Lib Debug:", X);
                throw new Error(`XLSX library not loaded correctly. utils=${!!utils}, writeFile=${!!writeFile}`);
            }

            const wb = utils.book_new();

            // Helper to formatting timestamp safely
            const formatTime = (val) => {
                if (!val) return '';
                try {
                    // If number and small (< 10^11), assume seconds -> ms
                    // TradingView uses seconds (e.g. 1700000000)
                    // JS Date uses ms (e.g. 1700000000000)
                    const d = new Date(typeof val === 'number' && val < 100000000000 ? val * 1000 : val);
                    if (isNaN(d.getTime())) return String(val);
                    return d.toLocaleString().replace(',', '');
                } catch {
                    return String(val);
                }
            };
            const summary = { success: [], failed: [] };

            for (const tf of timeframes) {
                console.log(`Processing ${tf}...`);
                let straddleSuccess = false;
                let underlyingSuccess = false;

                // 1. Fetch & Process Straddle
                try {
                    const straddleRes = await apiService.getStraddleData(symbol, tf, selectedExpiries[0] || expiries[0]?.value);
                    const sData = (straddleRes && (Array.isArray(straddleRes) ? straddleRes : straddleRes.data)) || [];

                    if (Array.isArray(sData) && sData.length > 0) {
                        const sRows = sData.map(row => ({
                            Time: formatTime(row.time || row.timestamp),
                            Open: row.open, High: row.high, Low: row.low, Close: row.close,
                            CE_Close: row.ce_close || '', PE_Close: row.pe_close || '',
                            CE_LTP: row.ce_ltp || '', PE_LTP: row.pe_ltp || '',
                            Spot: row.spot || ''
                        }));
                        const ws = utils.json_to_sheet(sRows);
                        utils.book_append_sheet(wb, ws, `Straddle ${tf}`);
                        straddleSuccess = true;
                    }
                } catch (err) {
                    console.error(`Failed to fetch Straddle ${tf}:`, err);
                    summary.failed.push(`Straddle ${tf}: ${err.message}`);
                }

                // 2. Fetch & Process Underlying (Independently)
                try {
                    const underlyingRes = await apiService.getUnderlyingData(symbol, tf, 500, 3);
                    const uData = (underlyingRes && (Array.isArray(underlyingRes) ? underlyingRes : underlyingRes.data)) || [];

                    if (Array.isArray(uData) && uData.length > 0) {
                        const uRows = uData.map(row => ({
                            Time: formatTime(row.time || row.timestamp),
                            Open: row.open, High: row.high, Low: row.low, Close: row.close
                        }));
                        const ws = utils.json_to_sheet(uRows);
                        utils.book_append_sheet(wb, ws, `Spot ${tf}`);
                        underlyingSuccess = true;
                    }
                } catch (err) {
                    console.error(`Failed to fetch Underlying ${tf}:`, err);
                    summary.failed.push(`Spot ${tf}: ${err.message}`);
                }

                if (straddleSuccess || underlyingSuccess) {
                    summary.success.push(tf);
                }
            }

            // Save file
            if (wb.SheetNames.length === 0) {
                throw new Error("No data found to download for any timeframe.");
            }
            writeFile(wb, `${symbol}_Data_Batch_${new Date().toISOString().slice(0, 10)}.xlsx`);

            // Show Report
            let msg = `Download Complete!\n\nCaptured: ${summary.success.join(', ')}`;
            if (summary.failed.length > 0) {
                msg += `\n\n⚠️ Missing Data:\n${summary.failed.join('\n')}`;
            }
            alert(msg);

        } catch (e) {
            console.error("Batch download failed:", e);
            alert(`Download Failed: ${e.message}`);
        }
    };

    // Fetch chart data
    const fetchData = useCallback(async () => {
        if (selectedExpiries.length === 0) {
            // Don't leave loading=true if we have no expiries yet
            setLoading(false);
            return;
        }

        try {
            setLoading(true);

            const straddlePromises = selectedExpiries.map(async (expiry) => {
                const response = await apiService.getStraddleData(symbol, timeframe, expiry);

                const expiryObj = expiries.find(e => e.value === expiry);
                const label = expiryObj ? expiryObj.label : expiry;
                const colors = ['#10b981', '#8b5cf6', '#ec4899'];
                const index = selectedExpiries.indexOf(expiry);

                return {
                    label: `Straddle (${label})`,
                    data: response.data,
                    color: colors[index % colors.length]
                };
            });

            const newStraddleData = await Promise.all(straddlePromises);
            setStraddleData(newStraddleData);

            if (showOverlay) {
                // Fetch REAL underlying OHLC data from API (supports candlestick rendering)
                try {
                    const underlyingResponse = await apiService.getUnderlyingData(symbol, timeframe, 500, 3);
                    if (underlyingResponse?.data && underlyingResponse.data.length > 0) {
                        setUnderlyingData({
                            label: `${symbol} Underlying`,
                            data: underlyingResponse.data
                        });
                    } else {
                        // Fallback: Extract spot from straddle data (line only)
                        const firstStraddleData = newStraddleData[0]?.data || [];
                        if (firstStraddleData.length > 0 && firstStraddleData[0].spot !== undefined) {
                            const spotData = firstStraddleData.map(candle => ({
                                timestamp: candle.timestamp,
                                open: candle.spot,
                                high: candle.spot,
                                low: candle.spot,
                                close: candle.spot
                            }));
                            setUnderlyingData({
                                label: `${symbol} Underlying`,
                                data: spotData
                            });
                        }
                    }
                } catch (underlyingErr) {
                    console.warn('Could not fetch underlying OHLC, using spot fallback:', underlyingErr);
                    // Fallback: Extract spot from straddle data
                    const firstStraddleData = newStraddleData[0]?.data || [];
                    if (firstStraddleData.length > 0 && firstStraddleData[0].spot !== undefined) {
                        const spotData = firstStraddleData.map(candle => ({
                            timestamp: candle.timestamp,
                            open: candle.spot,
                            high: candle.spot,
                            low: candle.spot,
                            close: candle.spot
                        }));
                        setUnderlyingData({
                            label: `${symbol} Underlying`,
                            data: spotData
                        });
                    } else {
                        setUnderlyingData(null);
                    }
                }
            } else {
                setUnderlyingData(null);
            }

            if (selectedExpiries.length > 0) {
                try {
                    const priceResponse = await apiService.getCurrentPrice(symbol, selectedExpiries[0]);
                    setCurrentPrice(priceResponse);
                } catch (e) {
                    console.warn(`[Non-Fatal] Could not fetch live price for ${symbol}:`, e);
                    // Don't fail the whole chart load
                }
            }

            setError(null);
        } catch (err) {
            console.error(`Failed to fetch data for ${symbol}:`, err);
            setError(err.message);
        } finally {
            setLoading(false);
        }
    }, [symbol, selectedExpiries, timeframe, showOverlay, expiries]);

    // Initial data fetch - triggers when expiries load AND when expiry selection changes
    useEffect(() => {
        if (selectedExpiries.length > 0) {
            fetchData();
        }
    }, [fetchData, selectedExpiries, timeframe, expiries]); // Added expiries to trigger on first load

    // Auto-refresh every 10 seconds (reduced from 3s to reduce server load)
    useEffect(() => {
        if (isPaused || selectedExpiries.length === 0) return;

        const interval = setInterval(() => {
            fetchData();
        }, 10000);  // 10 seconds instead of 3 - prevents server overload

        return () => clearInterval(interval);
    }, [fetchData, isPaused, selectedExpiries]);

    // Paper Trading Status polling removed - LiveTradeWidget handles its own data


    const formatLastUpdated = () => {
        if (!currentPrice || !currentPrice.last_updated) return '--';
        const date = new Date(currentPrice.last_updated);
        return date.toLocaleTimeString('en-IN', {
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit'
        });
    };

    const getLatestCandle = () => {
        if (straddleData.length === 0 || !straddleData[0].data || straddleData[0].data.length === 0) {
            return null;
        }
        return straddleData[0].data[straddleData[0].data.length - 1];
    };


    return (
        <div ref={panelRef} className="border border-gray-700 rounded-lg overflow-hidden mb-4 bg-[#131722] flex flex-col h-full">
            {/* Error Banner */}
            {error && (
                <div className="bg-red-900/50 border-b border-red-500 px-4 py-2">
                    <p className="text-red-300 text-sm">⚠️ {error}</p>
                </div>
            )}

            {/* Chart Toolbar */}
            <ChartToolbar
                timeframe={timeframe}
                onTimeframeChange={setTimeframe}
                chartType={straddleType}
                onChartTypeChange={setStraddleType}
                onScreenshot={handleScreenshot}
                onCopyToClipboard={handleCopyToClipboard}
                onResetZoom={handleResetZoom}
                onZoomIn={handleZoomIn}
                onZoomOut={handleZoomOut}
                indicators={indicators}
                onToggleIndicator={toggleIndicator}
                showOverlay={showOverlay}
                onOverlayChange={setShowOverlay}
                underlyingType={underlyingType}
                onUnderlyingTypeChange={setUnderlyingType}
                isPaused={isPaused}
                onPauseToggle={() => setIsPaused(!isPaused)}
                expiries={expiries}
                selectedExpiries={selectedExpiries}
                onExpiryToggle={handleExpiryToggle}
                showStraddle={showStraddle}
                onShowStraddleChange={setShowStraddle}
                showUnderlying={showUnderlying}
                onShowUnderlyingChange={setShowUnderlying}
                signalsCollapsed={signalsCollapsed}
                onToggleSignalsCollapse={() => setSignalsCollapsed(!signalsCollapsed)}
                onDownloadData={handleDownloadData} // New prop for OHLC download
            />

            {/* Main Content Area with optional signals panel */}
            <div className="flex flex-1">
                {/* Chart Area - flex-grow to fill space */}
                <div className="flex-1 h-[500px] fullscreen:h-full bg-[#131722] relative" style={{ minHeight: '500px' }}>
                    {loading && straddleData.length === 0 ? (
                        <div className="flex items-center justify-center h-full">
                            <div className="text-center">
                                <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary mx-auto mb-2"></div>
                                <p className="text-gray-500 text-sm">Loading {symbol}...</p>
                            </div>
                        </div>
                    ) : (
                        <TradingViewChart
                            straddleData={showStraddle ? straddleData : []}
                            underlyingData={showUnderlying ? underlyingData : null}
                            straddleType={straddleType}
                            underlyingType={underlyingType}
                            indicators={indicators}
                            panelId={panelId}
                            panelRef={panelRef}
                            timeframe={timeframe}
                            symbolInfo={{
                                symbol: symbol,
                                strike: currentPrice?.strike,
                                expiry: expiries.find(e => e.value === selectedExpiries[0])?.label,
                                latestCandle: getLatestCandle(),
                                underlying: currentPrice?.underlying_price,
                                straddlePrice: currentPrice?.straddle_price,
                                callPremium: currentPrice?.call_premium,
                                putPremium: currentPrice?.put_premium
                            }}
                        />
                    )}
                </div>

                {/* Right Sidebar Column - Always show widget, collapsible signals panel */}
                <div className={`border-l border-gray-700 flex-shrink-0 flex flex-col bg-[#1e222d] transition-all duration-200 ${signalsCollapsed ? 'w-48' : 'w-64'}`}>
                    {/* 1. Interpretation Panel (Signal Card) - Always visible, collapsible */}
                    <InterpretationPanel
                        symbol={symbol}
                        timeframe={timeframe}
                        expiry={selectedExpiries[0]}
                        collapsed={signalsCollapsed}
                        onToggleCollapse={() => setSignalsCollapsed(!signalsCollapsed)}
                    />

                    {/* 2. Live Trade Widget (Always visible) */}
                    <div className="p-2 border-t border-gray-700">
                        <LiveTradeWidget
                            onClick={onPaperTradeClick}
                            inline={true}
                            symbol={symbol}
                        />
                    </div>
                </div>
            </div>

            {/* LiveTradeWidget removed from absolute overlay since it is now in sidebar */}
        </div>
    );
};

export default ChartPanel;
