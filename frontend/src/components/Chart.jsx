import React, { useEffect, useRef, useState } from 'react';
import { createChart, ColorType } from 'lightweight-charts';
import { SMA, EMA, BollingerBands } from 'technicalindicators';

const Chart = ({ straddleData, underlyingData, straddleType, underlyingType, indicators, panelId = '', panelRef = null, symbolInfo = null, timeframe = '1min' }) => {
    const chartContainerRef = useRef(null);
    const chartRef = useRef(null);

    // Countdown timer state
    const [countdown, setCountdown] = useState('');
    const [priceInfo, setPriceInfo] = useState({ price: 0, yPosition: 0, isUp: true });

    // Series Refs
    const straddleSeriesRef = useRef({}); // Map of expiry -> series instance
    const underlyingSeriesRef = useRef(null);

    // Indicator Series Refs
    const indicatorSeriesRef = useRef({
        sma: null,
        ema: null,
        bollingerUpper: null,
        bollingerLower: null,
        bollingerMiddle: null,
        supertrend: null
    });

    // Price Line Refs for intraday high/low
    const priceLinesRef = useRef({
        straddleHigh: null,
        straddleLow: null,
        underlyingHigh: null,
        underlyingLow: null
    });

    // Handle Resize
    useEffect(() => {
        const handleResize = () => {
            if (chartRef.current && chartContainerRef.current) {
                chartRef.current.applyOptions({
                    width: chartContainerRef.current.clientWidth,
                    height: chartContainerRef.current.clientHeight
                });
            }
        };

        window.addEventListener('resize', handleResize);
        return () => window.removeEventListener('resize', handleResize);
    }, []);

    // Countdown Timer - Calculate time until current candle closes
    useEffect(() => {
        // Parse timeframe to seconds
        const getTimeframeSeconds = (tf) => {
            const match = tf.match(/(\d+)(min|hour|day)/i);
            if (!match) return 60; // Default 1 minute
            const value = parseInt(match[1]);
            const unit = match[2].toLowerCase();
            if (unit === 'min') return value * 60;
            if (unit === 'hour') return value * 3600;
            if (unit === 'day') return value * 86400;
            return 60;
        };

        const tfSeconds = getTimeframeSeconds(timeframe);

        const updateCountdown = () => {
            const now = new Date();
            // Calculate current IST time
            const istOffset = 5.5 * 60 * 60 * 1000;
            const istNow = new Date(now.getTime() + istOffset);

            // Calculate seconds since start of day
            const secondsToday = istNow.getUTCHours() * 3600 + istNow.getUTCMinutes() * 60 + istNow.getUTCSeconds();

            // Market start time (9:15 AM IST = 9*3600 + 15*60 = 33300 seconds)
            const marketStart = 9 * 3600 + 15 * 60;

            // Calculate seconds since market open
            const secondsSinceMarketOpen = secondsToday - marketStart;

            if (secondsSinceMarketOpen < 0 || secondsSinceMarketOpen > 6.25 * 3600) {
                // Outside market hours
                setCountdown('');
                return;
            }

            // Calculate seconds remaining in current candle
            const candleNumber = Math.floor(secondsSinceMarketOpen / tfSeconds);
            const candleStart = marketStart + (candleNumber * tfSeconds);
            const candleEnd = candleStart + tfSeconds;
            const secondsRemaining = candleEnd - secondsToday;

            if (secondsRemaining <= 0 || secondsRemaining > tfSeconds) {
                setCountdown('');
                return;
            }

            // Format as MM:SS or HH:MM:SS
            const hours = Math.floor(secondsRemaining / 3600);
            const minutes = Math.floor((secondsRemaining % 3600) / 60);
            const seconds = secondsRemaining % 60;

            if (hours > 0) {
                setCountdown(`${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`);
            } else {
                setCountdown(`${minutes}:${String(seconds).padStart(2, '0')}`);
            }
        };

        updateCountdown();
        const interval = setInterval(updateCountdown, 1000);
        return () => clearInterval(interval);
    }, [timeframe]);

    // Update price position for timer display on price axis
    useEffect(() => {
        const updatePricePosition = () => {
            if (!chartRef.current) return;

            // Get the first straddle series
            const seriesRefs = Object.values(straddleSeriesRef.current);
            const series = seriesRefs.length > 0 ? seriesRefs[0] : null;

            // Get current price from straddleData or symbolInfo
            let currentPrice = null;
            let isUp = true;

            if (straddleData && straddleData.length > 0 && straddleData[0]?.data?.length > 0) {
                const lastCandle = straddleData[0].data[straddleData[0].data.length - 1];
                currentPrice = lastCandle.close;
                isUp = lastCandle.close >= lastCandle.open;
            } else if (symbolInfo?.latestCandle) {
                currentPrice = symbolInfo.latestCandle.close;
                isUp = symbolInfo.latestCandle.close >= symbolInfo.latestCandle.open;
            }

            if (!currentPrice || !series) return;

            // Convert price to Y coordinate
            try {
                const yCoord = series.priceToCoordinate(currentPrice);
                if (yCoord !== null && yCoord !== undefined && !isNaN(yCoord)) {
                    setPriceInfo({
                        price: currentPrice,
                        yPosition: yCoord,
                        isUp: isUp
                    });
                }
            } catch (e) {
                // Chart not ready yet
            }
        };

        updatePricePosition();
        // Update position every 100ms for smooth tracking
        const interval = setInterval(updatePricePosition, 100);
        return () => clearInterval(interval);
    }, [straddleData, symbolInfo]);

    // Event names - unique per panel if panelId is provided
    const eventSuffix = panelId ? `-${panelId}` : '';

    // Handle Toolbar Events (Screenshot, Reset Zoom)
    useEffect(() => {
        const handleScreenshot = () => {
            if (chartRef.current && chartContainerRef.current) {
                const canvas = chartContainerRef.current.querySelector('canvas');
                if (canvas) {
                    const url = canvas.toDataURL('image/png');
                    const link = document.createElement('a');
                    link.download = `chart-screenshot${eventSuffix}.png`;
                    link.href = url;
                    link.click();
                }
            }
        };

        const handleResetZoom = () => {
            if (chartRef.current) {
                chartRef.current.timeScale().fitContent();
            }
        };

        const handleZoomIn = () => {
            if (chartRef.current) {
                const timeScale = chartRef.current.timeScale();
                const range = timeScale.getVisibleLogicalRange();
                if (range) {
                    const span = range.to - range.from;
                    const center = (range.from + range.to) / 2;
                    const newSpan = span * 0.8; // Zoom in by 20%
                    timeScale.setVisibleLogicalRange({
                        from: center - newSpan / 2,
                        to: center + newSpan / 2,
                    });
                }
            }
        };

        const handleZoomOut = () => {
            if (chartRef.current) {
                const timeScale = chartRef.current.timeScale();
                const range = timeScale.getVisibleLogicalRange();
                if (range) {
                    const span = range.to - range.from;
                    const center = (range.from + range.to) / 2;
                    const newSpan = span * 1.25; // Zoom out by 25%
                    timeScale.setVisibleLogicalRange({
                        from: center - newSpan / 2,
                        to: center + newSpan / 2,
                    });
                }
            }
        };

        window.addEventListener(`chart-screenshot${eventSuffix}`, handleScreenshot);
        window.addEventListener(`chart-reset-zoom${eventSuffix}`, handleResetZoom);
        window.addEventListener(`chart-zoom-in${eventSuffix}`, handleZoomIn);
        window.addEventListener(`chart-zoom-out${eventSuffix}`, handleZoomOut);

        return () => {
            window.removeEventListener(`chart-screenshot${eventSuffix}`, handleScreenshot);
            window.removeEventListener(`chart-reset-zoom${eventSuffix}`, handleResetZoom);
            window.removeEventListener(`chart-zoom-in${eventSuffix}`, handleZoomIn);
            window.removeEventListener(`chart-zoom-out${eventSuffix}`, handleZoomOut);
        };
    }, [eventSuffix]);

    // Initialize Chart
    useEffect(() => {
        if (!chartContainerRef.current) return;

        // Create Chart
        const chart = createChart(chartContainerRef.current, {
            layout: {
                background: { type: ColorType.Solid, color: '#131722' },
                textColor: '#d1d5db',
            },
            grid: {
                vertLines: { color: '#1e222d' },
                horzLines: { color: '#1e222d' },
            },
            width: chartContainerRef.current.clientWidth,
            height: chartContainerRef.current.clientHeight || 600,
            timeScale: {
                timeVisible: true,
                secondsVisible: false,
                shiftVisibleRangeOnNewBar: true,
            },
            rightPriceScale: {
                visible: true,
                borderColor: '#2a2e39',
                autoScale: true,
            },
            leftPriceScale: {
                visible: true,
                borderColor: '#2a2e39',
                autoScale: true,
            },
            crosshair: {
                mode: 1, // CrosshairMode.Normal
            },
        });

        chartRef.current = chart;

        // ResizeObserver to handle container size changes (fullscreen, window resize)
        const resizeObserver = new ResizeObserver((entries) => {
            if (chartRef.current && entries[0]) {
                const { width, height } = entries[0].contentRect;
                chartRef.current.resize(width, height);
            }
        });
        resizeObserver.observe(chartContainerRef.current);

        return () => {
            resizeObserver.disconnect();
            chart.remove();
            chartRef.current = null;
            straddleSeriesRef.current = {};
            underlyingSeriesRef.current = null;
            indicatorSeriesRef.current = {};
            priceLinesRef.current = {};
        };
    }, []);

    // Helper: Calculate intraday high/low from today's data only
    const getIntradayHighLow = (data) => {
        if (!data || data.length === 0) return { high: null, low: null };

        const today = new Date();
        today.setHours(0, 0, 0, 0);

        const todayData = data.filter(d => {
            const ts = new Date(d.timestamp);
            ts.setHours(0, 0, 0, 0);
            return ts.getTime() === today.getTime();
        });

        if (todayData.length === 0) {
            // If no today's data, use all data
            const highs = data.map(d => d.high || d.close);
            const lows = data.map(d => d.low || d.close);
            return {
                high: Math.max(...highs),
                low: Math.min(...lows)
            };
        }

        const highs = todayData.map(d => d.high || d.close);
        const lows = todayData.map(d => d.low || d.close);

        return {
            high: Math.max(...highs),
            low: Math.min(...lows)
        };
    };

    // Helper: Create/Update price line
    const updatePriceLine = (series, existingLine, price, options) => {
        if (!series || price === null) return null;

        // Remove existing line
        if (existingLine) {
            try {
                series.removePriceLine(existingLine);
            } catch (e) {
                // Line may already be removed
            }
        }

        // Create new line
        return series.createPriceLine({
            price: price,
            color: options.color,
            lineWidth: 1,
            lineStyle: 2, // Dashed
            axisLabelVisible: true,
            title: options.title,
        });
    };

    // Update Data & Indicators
    useEffect(() => {
        if (!chartRef.current) return;

        // 1. Handle Straddle Series (Right Axis)
        let primaryData = [];
        let primarySeries = null;

        straddleData.forEach((seriesData, index) => {
            const seriesId = seriesData.label;

            // If it's the first series, use it for indicators and price lines
            if (index === 0) {
                primaryData = seriesData.data;
            }

            let existing = straddleSeriesRef.current[seriesId];

            // Recreate if type changed
            if (existing && existing.type !== straddleType) {
                chartRef.current.removeSeries(existing.series);
                existing = null;
            }

            if (!existing) {
                const color = seriesData.color || '#10b981';
                let newSeries;

                if (straddleType === 'candlestick') {
                    newSeries = chartRef.current.addCandlestickSeries({
                        upColor: '#4ade80',      // Light green
                        downColor: '#dc2626',    // Dark red
                        borderVisible: false,
                        wickUpColor: '#4ade80',
                        wickDownColor: '#dc2626',
                        priceScaleId: 'left',
                    });
                } else {
                    newSeries = chartRef.current.addLineSeries({
                        color: color,
                        lineWidth: 2,
                        priceScaleId: 'left',
                    });
                }

                straddleSeriesRef.current[seriesId] = {
                    series: newSeries,
                    type: straddleType
                };
                existing = straddleSeriesRef.current[seriesId];
            }

            if (index === 0) {
                primarySeries = existing.series;
            }

            // Update Data
            const formattedData = seriesData.data.map(d => {
                // Robust key handling (Backend might send 'time', 'timestamp', 'Time')
                // and handle both ISO string and Unix timestamp
                const rawTime = d.timestamp || d.time || d.Date;
                let unixTime;

                if (typeof rawTime === 'number') {
                    // Detect if ms or seconds
                    unixTime = rawTime > 10000000000 ? rawTime / 1000 : rawTime;
                } else {
                    unixTime = new Date(rawTime).getTime() / 1000;
                }

                // Add IST Shift (19800s) ONLY if it's not already UTC (simple heuristic)
                // If it's a naive ISO string "2023-XX-XXT09:15:00", browser treats as Local.
                // We want to force it to look like 09:15 on the chart (which usually uses UTC).
                // So we add offset.
                unixTime += 19800;

                // Robust value handling
                const o = d.open !== undefined ? d.open : (d.Open || 0);
                const h = d.high !== undefined ? d.high : (d.High || 0);
                const l = d.low !== undefined ? d.low : (d.Low || 0);
                const c = d.close !== undefined ? d.close : (d.Close || d.value || 0);

                return {
                    time: unixTime,
                    ...(straddleType === 'candlestick'
                        ? { open: o, high: h, low: l, close: c }
                        : { value: c }
                    )
                };
            }).sort((a, b) => a.time - b.time);

            existing.series.setData(formattedData);

            // Add session break markers (subtle indicators at 09:15)
            if (index === 0 && seriesData.data.some(d => d.session_start)) {
                const sessionMarkers = seriesData.data
                    .filter(d => d.session_start === true)
                    .map(d => ({
                        time: (new Date(d.timestamp).getTime() / 1000) + 19800,
                        position: 'aboveBar',
                        color: 'rgba(100, 100, 100, 0.5)',  // Semi-transparent gray
                        shape: 'square',
                        size: 0.3,
                        text: ''  // No text
                    }));

                if (sessionMarkers.length > 0) {
                    existing.series.setMarkers(sessionMarkers);
                }
            }
        });

        // Remove stale series
        Object.keys(straddleSeriesRef.current).forEach(key => {
            if (!straddleData.find(d => d.label === key)) {
                chartRef.current.removeSeries(straddleSeriesRef.current[key].series);
                delete straddleSeriesRef.current[key];
            }
        });



        // 2. Handle Underlying Series (Left Axis)
        if (underlyingData) {
            let existing = underlyingSeriesRef.current;

            if (existing && existing.type !== underlyingType) {
                chartRef.current.removeSeries(existing.series);
                existing = null;
            }

            if (!existing) {
                let newSeries;
                if (underlyingType === 'candlestick') {
                    newSeries = chartRef.current.addCandlestickSeries({
                        upColor: '#fbbf24', // Amber
                        downColor: '#d97706',
                        borderVisible: false,
                        wickUpColor: '#fbbf24',
                        wickDownColor: '#d97706',
                        priceScaleId: 'right',
                    });
                } else {
                    newSeries = chartRef.current.addLineSeries({
                        color: '#fbbf24',
                        lineWidth: 2,
                        priceScaleId: 'right',
                    });
                }
                underlyingSeriesRef.current = {
                    series: newSeries,
                    type: underlyingType
                };
                existing = underlyingSeriesRef.current;
            }

            const overlayChartData = underlyingData.data.map(d => ({
                time: (new Date(d.timestamp).getTime() / 1000) + 19800, // IST Shift
                ...(underlyingType === 'candlestick'
                    ? { open: d.open, high: d.high, low: d.low, close: d.close }
                    : { value: d.close }
                )
            })).sort((a, b) => a.time - b.time);

            existing.series.setData(overlayChartData);

            // Add session break markers for underlying
            const underlyingSessionMarkers = underlyingData.data
                .filter(d => d.session_start === true)
                .map(d => ({
                    time: (new Date(d.timestamp).getTime() / 1000) + 19800,
                    position: 'belowBar',
                    color: '#f59e0b',  // Amber session marker for underlying
                    shape: 'arrowUp',
                    text: ''  // No text to avoid clutter
                }));

            if (underlyingSessionMarkers.length > 0) {
                existing.series.setMarkers(underlyingSessionMarkers);
            }



        } else if (underlyingSeriesRef.current) {
            chartRef.current.removeSeries(underlyingSeriesRef.current.series);
            underlyingSeriesRef.current = null;
        }

        // 3. Handle Indicators (Based on Primary Straddle Data)
        if (primaryData.length > 0 && indicators) {
            const closePrices = primaryData.map(d => d.close);
            const timestamps = primaryData.map(d => (new Date(d.timestamp).getTime() / 1000) + 19800);

            // Helper to manage indicator series
            const updateIndicator = (key, enabled, data, color = '#2962FF', options = {}) => {
                let series = indicatorSeriesRef.current[key];

                if (enabled) {
                    if (!series) {
                        series = chartRef.current.addLineSeries({
                            color: color,
                            lineWidth: 1,
                            priceScaleId: 'left',
                            crosshairMarkerVisible: false,
                            lastValueVisible: false,
                            priceLineVisible: false,
                            ...options
                        });
                        indicatorSeriesRef.current[key] = series;
                    }

                    const diff = timestamps.length - data.length;
                    const seriesData = data.map((val, i) => ({
                        time: timestamps[i + diff],
                        value: val
                    }));

                    series.setData(seriesData);
                } else if (series) {
                    chartRef.current.removeSeries(series);
                    indicatorSeriesRef.current[key] = null;
                }
            };

            // SMA (20)
            const smaData = SMA.calculate({ period: 20, values: closePrices });
            updateIndicator('sma', indicators.sma, smaData, '#2962FF');

            // EMA (20)
            const emaData = EMA.calculate({ period: 20, values: closePrices });
            updateIndicator('ema', indicators.ema, emaData, '#FF6D00');

            // Bollinger Bands (20, 2)
            const bbData = BollingerBands.calculate({ period: 20, stdDev: 2, values: closePrices });
            // bbData is array of { middle, upper, lower }

            updateIndicator('bollingerMiddle', indicators.bollinger, bbData.map(d => d.middle), '#872341', { lineStyle: 2 }); // Dotted
            updateIndicator('bollingerUpper', indicators.bollinger, bbData.map(d => d.upper), '#2E7D32');
            updateIndicator('bollingerLower', indicators.bollinger, bbData.map(d => d.lower), '#2E7D32');

            // SuperTrend (Not implemented in simple library call, skipping for now)
            // updateIndicator('supertrend', indicators.supertrend, [], '#FF0000');
        }

    }, [straddleData, underlyingData, straddleType, underlyingType, indicators]);
    // Zoom handlers
    const handleZoomIn = () => {
        if (chartRef.current) {
            const timeScale = chartRef.current.timeScale();
            const range = timeScale.getVisibleLogicalRange();
            if (range) {
                const span = range.to - range.from;
                const center = (range.from + range.to) / 2;
                const newSpan = span * 0.8;
                timeScale.setVisibleLogicalRange({
                    from: center - newSpan / 2,
                    to: center + newSpan / 2,
                });
            }
        }
    };

    const handleZoomOut = () => {
        if (chartRef.current) {
            const timeScale = chartRef.current.timeScale();
            const range = timeScale.getVisibleLogicalRange();
            if (range) {
                const span = range.to - range.from;
                const center = (range.from + range.to) / 2;
                const newSpan = span * 1.25;
                timeScale.setVisibleLogicalRange({
                    from: center - newSpan / 2,
                    to: center + newSpan / 2,
                });
            }
        }
    };

    const handleResetZoom = () => {
        if (chartRef.current) {
            chartRef.current.timeScale().fitContent();
        }
    };

    const handleFullscreen = () => {
        // Use panelRef (entire panel with controls) if available, otherwise chartContainer
        const container = panelRef?.current || chartContainerRef.current?.parentElement;
        if (container) {
            if (document.fullscreenElement) {
                document.exitFullscreen();
            } else {
                container.requestFullscreen();
            }
        }
    };

    return (
        <div className="relative w-full h-full" style={{ minHeight: '500px' }}>
            <div ref={chartContainerRef} className="w-full h-full" />

            {/* TradingView-style Symbol Overlay (top-left, avoiding Y-axis) */}
            {symbolInfo && (
                <div className="absolute top-2 left-16 z-10 pointer-events-none">
                    <div className="flex items-center gap-3 text-xs">
                        {/* Symbol & Type */}
                        <div className="flex items-center gap-1">
                            <span className="text-white font-bold text-sm">{symbolInfo.symbol}</span>
                            <span className="text-gray-500">Straddle</span>
                        </div>

                        {/* Strike */}
                        <div className="flex items-center gap-1">
                            <span className="text-gray-500">ATM:</span>
                            <span className="text-yellow-400 font-medium">{symbolInfo.strike?.toLocaleString() || '--'}</span>
                        </div>

                        {/* OHLC */}
                        {symbolInfo.latestCandle && (
                            <>
                                <span className="text-gray-600">|</span>
                                <span className="text-gray-500">O</span>
                                <span className="text-gray-300">{symbolInfo.latestCandle.open?.toFixed(2)}</span>
                                <span className="text-gray-500">H</span>
                                <span className="text-green-400">{symbolInfo.latestCandle.high?.toFixed(2)}</span>
                                <span className="text-gray-500">L</span>
                                <span className="text-red-400">{symbolInfo.latestCandle.low?.toFixed(2)}</span>
                                <span className="text-gray-500">C</span>
                                <span className={symbolInfo.latestCandle.close >= symbolInfo.latestCandle.open ? 'text-green-400 font-medium' : 'text-red-400 font-medium'}>
                                    {symbolInfo.latestCandle.close?.toFixed(2)}
                                </span>
                            </>
                        )}

                        {/* Straddle Price */}
                        <span className="text-gray-600">|</span>
                        <span className="text-primary font-bold">₹{symbolInfo.straddlePrice?.toLocaleString() || '--'}</span>

                        {/* Underlying */}
                        <span className="text-gray-500">Spot:</span>
                        <span className="text-yellow-400">{symbolInfo.underlying?.toLocaleString() || '--'}</span>
                    </div>
                </div>
            )}

            {/* Zoom Controls - Center Bottom (above X-axis) */}
            <div className="absolute bottom-10 left-1/2 transform -translate-x-1/2 flex gap-1 z-10">
                <button
                    onClick={handleZoomIn}
                    className="w-8 h-8 bg-gray-800/90 hover:bg-gray-600 text-white rounded flex items-center justify-center text-lg font-bold border border-gray-500 transition-colors"
                    title="Zoom In"
                >
                    +
                </button>
                <button
                    onClick={handleZoomOut}
                    className="w-8 h-8 bg-gray-800/90 hover:bg-gray-600 text-white rounded flex items-center justify-center text-lg font-bold border border-gray-500 transition-colors"
                    title="Zoom Out"
                >
                    −
                </button>
                <button
                    onClick={handleResetZoom}
                    className="px-2 h-8 bg-gray-800/90 hover:bg-gray-600 text-white rounded flex items-center justify-center text-xs border border-gray-500 transition-colors"
                    title="Fit All"
                >
                    ⊡
                </button>
                <button
                    onClick={handleFullscreen}
                    className="px-2 h-8 bg-gray-800/90 hover:bg-gray-600 text-white rounded flex items-center justify-center text-xs border border-gray-500 transition-colors"
                    title="Fullscreen"
                >
                    ⛶
                </button>
            </div>

            {/* Candle Countdown Timer on Price Axis - TradingView style */}
            {countdown && priceInfo.yPosition > 0 && (
                <div
                    className="absolute right-0 z-20 pointer-events-none"
                    style={{
                        top: `${priceInfo.yPosition - 18}px`,
                        transition: 'top 0.1s ease-out'
                    }}
                >
                    <div className={`px-2 py-0.5 text-white font-mono text-xs flex flex-col items-end ${priceInfo.isUp ? 'bg-emerald-500' : 'bg-red-500'
                        }`}>
                        <span className="font-bold">{priceInfo.price?.toFixed(2)}</span>
                        <span className="text-[10px] opacity-90">{countdown}</span>
                    </div>
                </div>
            )}

            {/* Fallback: Show timer in fixed position when price axis position unavailable */}
            {countdown && priceInfo.yPosition <= 0 && (
                <div className="absolute top-2 right-2 z-20 pointer-events-none">
                    <div className="bg-gray-800/90 px-2 py-1 rounded border border-gray-600 flex items-center gap-2">
                        <span className="text-yellow-400 font-mono text-sm font-bold">{countdown}</span>
                    </div>
                </div>
            )}
        </div>
    );
};

export default Chart;

