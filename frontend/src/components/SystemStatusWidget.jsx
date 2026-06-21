import React, { useState, useEffect } from 'react';
import { apiService } from '../services/api';

const SystemStatusWidget = () => {
    const [status, setStatus] = useState({});
    const [visible, setVisible] = useState(false);

    useEffect(() => {
        const fetchStatus = async () => {
            try {
                const data = await apiService.getSystemStatus();

                // Extract username for Title/Status
                const { username, ...symbols } = data;
                setStatus(symbols);

                // Update Title
                if (data.error) {
                    document.title = `Error • ${data.message}`;
                    setStatus({ error: { status: 'Error', percent: 0, message: data.message } });
                    setVisible(true);
                    return;
                }

                if (username) {
                    document.title = `Live • ${username}`;
                } else {
                    document.title = 'Offline • Smart API';
                }

                // Show widget if any symbol is not at 100% or Idle
                const active = Object.values(symbols).some(s => s.percent < 100 && s.status !== 'Idle');
                setVisible(active);
            } catch (error) {
                console.error("Status fetch error", error);
                document.title = 'Offline • Connection Error';
            }
        };

        const interval = setInterval(fetchStatus, 2000); // Poll every 2s
        fetchStatus(); // Initial call

        return () => clearInterval(interval);
    }, []);

    if (!visible) return null;

    return (
        <div style={{
            position: 'fixed',
            bottom: '20px',
            right: '20px',
            background: '#1e1e1e',
            border: '1px solid #333',
            borderRadius: '8px',
            padding: '12px',
            zIndex: 9999,
            minWidth: '250px',
            boxShadow: '0 4px 12px rgba(0,0,0,0.5)'
        }}>
            <h4 style={{ margin: '0 0 10px 0', color: '#aaa', fontSize: '12px', textTransform: 'uppercase' }}>
                System Status
            </h4>
            {Object.entries(status).map(([symbol, s]) => (
                <div key={symbol} style={{ marginBottom: '8px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', marginBottom: '2px', color: s.status === 'Error' ? '#ff5252' : '#ddd' }}>
                        <span>{symbol}</span>
                        <span>{s.message || `${s.status} (${s.percent}%)`}</span>
                    </div>
                    <div style={{ width: '100%', height: '4px', background: '#333', borderRadius: '2px' }}>
                        <div style={{
                            width: `${s.status === 'Error' ? 100 : s.percent}%`,
                            height: '100%',
                            background: s.status === 'Error' ? '#ff5252' : (s.percent === 100 ? '#4caf50' : '#2196f3'),
                            borderRadius: '2px',
                            transition: 'width 0.5s ease'
                        }} />
                    </div>
                </div>
            ))}
        </div>
    );
};

export default SystemStatusWidget;
