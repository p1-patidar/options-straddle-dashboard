import React, { useState, useEffect } from 'react';
import { apiService } from '../services/api';

const LiveTradeWidget = ({ onClick, inline = false, symbol = null }) => {
    const [status, setStatus] = useState(null);

    useEffect(() => {
        let intervalId;
        let healthCheckId;
        let currentInterval = 5000; // Default start

        const fetchStatus = async () => {
            if (document.hidden) return; // Skip if tab is backgrounded
            try {
                const data = await apiService.getPaperTradeStatus();
                setStatus(data);
            } catch (e) {
                console.error("Failed to fetch trade status", e);
            }
        };

        const updatePollingRate = async () => {
            if (document.hidden) return;
            try {
                // Check server load
                const health = await apiService.getSystemHealth();
                const suggested = health?.config?.suggested_poll_interval || 5000;

                // Only restart interval if changed significantly
                if (suggested !== currentInterval) {
                    console.log(`[Adaptive Polling] Changing interval from ${currentInterval}ms to ${suggested}ms due to system load`);
                    currentInterval = suggested;
                    clearInterval(intervalId);
                    intervalId = setInterval(fetchStatus, currentInterval);
                }
            } catch (e) { }
        };

        const startPolling = () => {
            // 5s interval when active (FAST enough for trading, SLOW enough for server)
            intervalId = setInterval(fetchStatus, currentInterval);
            // Check health every 30s to adapt
            healthCheckId = setInterval(updatePollingRate, 30000);
        };

        // Handle visibility change
        const handleVisibilityChange = () => {
            clearInterval(intervalId);
            clearInterval(healthCheckId);

            if (!document.hidden) {
                fetchStatus(); // Fetch immediately on becoming visible
                updatePollingRate(); // Check load immediately upon return
                startPolling();
            } else {
                // Slower polling in background (30s)
                intervalId = setInterval(fetchStatus, 30000);
            }
        };

        document.addEventListener('visibilitychange', handleVisibilityChange);

        // Initial start
        setTimeout(() => {
            fetchStatus();
            updatePollingRate().then(startPolling); // Init with correct rate
        }, Math.random() * 2000); // Slight jitter

        return () => {
            clearInterval(intervalId);
            clearInterval(healthCheckId);
            document.removeEventListener('visibilitychange', handleVisibilityChange);
        };
    }, []);

    // Safe default if status not yet loaded or failed
    const portfolio = status?.portfolio || { total_pnl: 0, open_positions: [] };
    const isActive = status?.is_active || false;

    let { total_pnl, open_positions } = portfolio;

    // Filter by symbol if provided
    if (symbol) {
        // Robust matching: Check if position symbol STARTS with chart symbol (e.g. NIFTY matches NIFTY25DEC...)
        open_positions = open_positions.filter(pos =>
            pos.symbol === symbol ||
            (pos.symbol && pos.symbol.startsWith(symbol))
        );

        // Recalculate P&L for this symbol only
        if (open_positions.length > 0) {
            total_pnl = open_positions.reduce((sum, pos) => sum + (pos.unrealized_pnl || 0), 0);
        } else {
            total_pnl = 0;
        }
    }

    const isProfitable = total_pnl >= 0;

    const baseStyle = {
        background: 'rgba(20, 20, 30, 0.9)',
        backdropFilter: 'blur(5px)',
        color: 'white',
        padding: '10px 15px',
        borderRadius: '8px',
        cursor: 'pointer',
        border: isActive ? '1px solid #4caf50' : '1px solid #555',
        boxShadow: '0 4px 6px rgba(0,0,0,0.3)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        minWidth: '120px'
    };

    const fixedStyle = {
        position: 'fixed',
        top: '70px',
        right: '250px',
        zIndex: 1000,
    };

    const finalStyle = inline ? { ...baseStyle, width: '100%' } : { ...baseStyle, ...fixedStyle };

    return (
        <div onClick={onClick} style={finalStyle}>
            <div style={{
                fontSize: '10px',
                textTransform: 'uppercase',
                letterSpacing: '1px',
                color: isActive ? '#4caf50' : '#888',
                marginBottom: '4px'
            }}>
                {isActive ? '● AUTO TRADING' : '○ PAUSED'}
            </div>

            <div style={{
                fontSize: '18px',
                fontWeight: 'bold',
                color: isProfitable ? '#4caf50' : '#f44336',
                fontFamily: 'monospace'
            }}>
                {total_pnl > 0 ? '+' : ''}{total_pnl.toFixed(2)}
            </div>

            <div style={{ fontSize: '11px', color: '#aaa', marginTop: '2px' }}>
                Pos: {open_positions.length} | {status?.active_strategy || 'Dynamic (Auto)'}
            </div>
        </div>
    );
};

export default LiveTradeWidget;
