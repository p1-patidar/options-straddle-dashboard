import axios from 'axios';

const API_BASE_URL = 'http://localhost:8000';

// Global AbortController to cancel all pending requests on page reload
let globalAbortController = new AbortController();

// ============================================================================
// REQUEST DEDUPLICATION & QUEUING SYSTEM
// Prevents overwhelming the backend with duplicate/simultaneous requests
// ============================================================================

// Cache for in-flight requests (deduplication)
const pendingRequests = new Map();

// Backend readiness state
let backendReady = false;
let backendCheckPromise = null;

// Request queue for when backend is initializing
const requestQueue = [];
let isProcessingQueue = false;

// Generate a cache key for request deduplication
const getRequestKey = (url, params) => {
    return `${url}:${JSON.stringify(params || {})}`;
};

// Check if backend is ready (fast health check)
const checkBackendReady = async () => {
    if (backendReady) return true;

    // If already checking, wait for that check
    if (backendCheckPromise) {
        return backendCheckPromise;
    }

    backendCheckPromise = (async () => {
        try {
            // Use a very short timeout for the health check
            const response = await axios.get(`${API_BASE_URL}/api/health`, {
                timeout: 2000,
                signal: globalAbortController.signal
            });
            backendReady = response.data?.ready === true;
            console.log(`[API] Backend ready: ${backendReady}`);
            return backendReady;
        } catch (e) {
            console.log('[API] Backend not ready yet');
            backendReady = false;
            return false;
        } finally {
            backendCheckPromise = null;
        }
    })();

    return backendCheckPromise;
};

// ============================================================================
// SEQUENTIAL REQUEST QUEUE FOR HEAVY ENDPOINTS
// Only one heavy request runs at a time - when it completes, the next one starts
// This prevents overwhelming the backend during page load
// ============================================================================

// Queue for heavy requests (straddle-data, interpretations)
const heavyRequestQueue = [];
let isProcessingHeavyQueue = false;

// Add a request to the sequential queue and wait for its turn
const sequentialRequest = async (requestFn, label) => {
    return new Promise((resolve, reject) => {
        heavyRequestQueue.push({ requestFn, resolve, reject, label });

        // Start processing if not already running
        if (!isProcessingHeavyQueue) {
            processHeavyQueue();
        }
    });
};

// Process heavy requests one at a time
const processHeavyQueue = async () => {
    if (isProcessingHeavyQueue || heavyRequestQueue.length === 0) return;

    isProcessingHeavyQueue = true;
    console.log(`[API] Starting sequential queue processing (${heavyRequestQueue.length} pending)`);

    while (heavyRequestQueue.length > 0) {
        const { requestFn, resolve, reject, label } = heavyRequestQueue.shift();

        try {
            console.log(`[API] ▶ Processing: ${label} (${heavyRequestQueue.length} in queue)`);
            const result = await requestFn();
            console.log(`[API] ✓ Completed: ${label}`);
            resolve(result);
        } catch (e) {
            console.log(`[API] ✗ Failed: ${label}`);
            reject(e);
        }

        // Small delay between requests for server breathing room
        if (heavyRequestQueue.length > 0) {
            await new Promise(r => setTimeout(r, 200));
        }
    }

    isProcessingHeavyQueue = false;
    console.log('[API] Sequential queue empty');
};

// Process queued requests (legacy - for backend readiness)
const processQueue = async () => {
    if (isProcessingQueue || requestQueue.length === 0) return;

    isProcessingQueue = true;

    while (requestQueue.length > 0) {
        const { resolve, reject, requestFn } = requestQueue.shift();
        try {
            const result = await requestFn();
            resolve(result);
        } catch (e) {
            reject(e);
        }
        await new Promise(r => setTimeout(r, 100));
    }

    isProcessingQueue = false;
};

// ============================================================================
// ABORT CONTROLLER MANAGEMENT
// ============================================================================

if (typeof window !== 'undefined') {
    // Reset on DOMContentLoaded (initial load / reload)
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => {
            console.log('[API] Page loaded - creating fresh AbortController');
            globalAbortController = new AbortController();
            // Reset state on page load
            pendingRequests.clear();
            backendReady = false;
            backendCheckPromise = null;
        });
    } else {
        console.log('[API] Creating fresh AbortController (already loaded)');
        globalAbortController = new AbortController();
    }

    // Cancel pending requests on unload
    window.addEventListener('beforeunload', () => {
        console.log('[API] Cancelling all pending requests on page unload...');
        globalAbortController.abort();
        pendingRequests.clear();
    });
}

// ============================================================================
// AXIOS INSTANCE & INTERCEPTORS
// ============================================================================

const api = axios.create({
    baseURL: API_BASE_URL,
    headers: {
        'Content-Type': 'application/json',
    },
    timeout: 30000,  // 30 seconds - enough for historical data
});

// Request interceptor
api.interceptors.request.use(
    (config) => {
        config.metadata = { startTime: Date.now() };
        config.signal = globalAbortController.signal;
        return config;
    },
    (error) => {
        console.error('[API REQUEST ERROR]', error);
        return Promise.reject(error);
    }
);

// Response interceptor
api.interceptors.response.use(
    (response) => {
        // Mark backend as ready on successful response
        if (!backendReady && !response.data?.initializing) {
            backendReady = true;
        }
        return response;
    },
    (error) => {
        const duration = Date.now() - (error.config?.metadata?.startTime || Date.now());
        if (error.code !== "ERR_CANCELED") {
            console.error(`[API ERROR] ❌ ${error.config?.url || 'unknown'} (${duration}ms) - ${error.message}`);
        }
        return Promise.reject(error);
    }
);

// ============================================================================
// DEDUPLICATED REQUEST WRAPPER
// ============================================================================

// Make a request with deduplication (same URL+params = reuse in-flight request)
const deduplicatedRequest = async (requestFn, cacheKey) => {
    // Check if this exact request is already in-flight
    if (pendingRequests.has(cacheKey)) {
        console.log(`[API] Dedup: reusing in-flight request for ${cacheKey}`);
        return pendingRequests.get(cacheKey);
    }

    // Create the request promise
    const requestPromise = requestFn().finally(() => {
        // Remove from pending after completion
        pendingRequests.delete(cacheKey);
    });

    // Store for deduplication
    pendingRequests.set(cacheKey, requestPromise);

    return requestPromise;
};

export const apiService = {
    // Get available instruments (deduplicated - called by multiple components)
    getInstruments: async () => {
        const cacheKey = getRequestKey('/api/instruments', {});
        return deduplicatedRequest(async () => {
            const response = await api.get('/api/instruments');
            return response.data;
        }, cacheKey);
    },

    // Get expiries for a symbol (deduplicated per symbol)
    getExpiries: async (symbol) => {
        const cacheKey = getRequestKey(`/api/expiries/${symbol}`, {});
        return deduplicatedRequest(async () => {
            const response = await api.get(`/api/expiries/${symbol}`);
            return response.data;
        }, cacheKey);
    },

    // Get straddle OHLC data - USES SEQUENTIAL QUEUE (one at a time)
    getStraddleData: async (symbol, timeframe, expiry, periods = 500, days = 3) => {
        const params = { symbol, timeframe, expiry, periods, days };
        const cacheKey = getRequestKey('/api/straddle-data', params);
        const label = `straddle-data:${symbol}`;

        // Use sequential queue to prevent overwhelming backend
        return sequentialRequest(async () => {
            // Still use deduplication within sequential queue
            return deduplicatedRequest(async () => {
                const response = await api.get('/api/straddle-data', { params });
                return response.data;
            }, cacheKey);
        }, label);
    },

    // Get underlying OHLC data (with timeout to prevent hanging)
    getUnderlyingData: async (symbol, timeframe, periods = 500, days = 3) => {
        const params = { symbol, timeframe, periods, days };
        const cacheKey = getRequestKey('/api/underlying-data', params);
        return deduplicatedRequest(async () => {
            const response = await api.get('/api/underlying-data', {
                params,
                timeout: 10000  // 10 second timeout - allow time for Angel API calls
            });
            return response.data;
        }, cacheKey);
    },

    // Get current price info (short timeout - should not block chart loading)
    getCurrentPrice: async (symbol, expiry) => {
        const response = await api.get('/api/current-price', {
            params: { symbol, expiry },
            timeout: 10000  // 10 second timeout - Angel API can be slow during market hours
        });
        return response.data;
    },

    // Get trading interpretations (signals) - USES SEQUENTIAL QUEUE
    getInterpretations: async (symbol, timeframe, expiry) => {
        const params = { symbol, timeframe, expiry };
        const cacheKey = getRequestKey('/api/interpretations', params);
        const label = `interpretations:${symbol}`;

        // Use sequential queue to prevent overwhelming backend
        return sequentialRequest(async () => {
            return deduplicatedRequest(async () => {
                const response = await api.get('/api/interpretations', { params });
                return response.data;
            }, cacheKey);
        }, label);
    },

    // Get daily trading report
    async getDailyReport(symbol, date) {
        const response = await api.get(`/api/daily-report?symbol=${symbol}${date ? `&date_str=${date}` : ''}`);
        return response.data;
    },

    // Paper Trading (deduplicated - called by multiple widgets)
    async getPaperTradeStatus() {
        const cacheKey = getRequestKey('/api/paper-trade/status', {});
        return deduplicatedRequest(async () => {
            const response = await api.get('/api/paper-trade/status');
            return response.data;
        }, cacheKey);
    },
    async startPaperTrading(strategy) {
        const response = await api.post(`/api/paper-trade/start?strategy=${strategy}`);
        return response.data;
    },

    // System Health (deduplicated)
    async getSystemHealth() {
        const cacheKey = getRequestKey('/api/health', {});
        return deduplicatedRequest(async () => {
            const response = await api.get('/api/health');
            return response.data;
        }, cacheKey);
    },
    async stopPaperTrading() {
        const response = await api.post('/api/paper-trade/stop');
        return response.data;
    },
    async getTradeHistory() {
        const response = await api.get('/api/paper-trade/history');
        return response.data;
    },
    // System Status (deduplicated)
    async getSystemStatus() {
        const cacheKey = getRequestKey('/api/system/status', {});
        return deduplicatedRequest(async () => {
            const response = await api.get('/api/system/status');
            return response.data;
        }, cacheKey);
    },
    async updatePaperSettings(settings) {
        const response = await api.post('/api/paper-trade/settings', settings);
        return response.data;
    },

    // Get feature configuration
    getFeatureConfig: async () => {
        const response = await api.get('/api/feature-config');
        return response.data;
    },
};

export default api;

