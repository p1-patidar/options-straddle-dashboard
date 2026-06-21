"""
FastAPI Backend for Straddle Chart Application
Provides REST API endpoints for the React frontend
"""

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional, List
from datetime import datetime, date, timedelta
import uvicorn
import threading
import time
import logging

from straddle_data_fetcher import StraddleDataFetcher, RateLimiter
from straddle_data_manager import StraddleDataManager
from options_utils import (
    get_upcoming_expiries,
    get_default_expiry,
    get_atm_strike,
    SYMBOL_CONFIG
)
from angel_initialisation import initialize_angel, obj, get_current_username

from paper_trading_engine import PaperTradingEngine
from strategy_manager import StrategyManager
from task_manager import task_manager

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Create a dedicated executor for heavy operations
from concurrent.futures import ThreadPoolExecutor
heavy_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="Heavy_")

# Semaphore to limit concurrent heavy operations (prevents thread pool exhaustion)
import asyncio
heavy_operation_semaphore = asyncio.Semaphore(2)  # Only 2 concurrent heavy operations

# Initialize FastAPI app
app = FastAPI(
    title="ATM Straddle Chart API",
    description="REST API for professional options straddle charting",
    version="1.0.0"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174", "http://localhost:3000", "http://127.0.0.1:5173", "http://127.0.0.1:5174", "http://127.0.0.1:3000"],  # Vite and Create React App
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Request timing middleware - helps identify if requests are being blocked
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
import time as time_module

class RequestTimingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start_time = time_module.time()
        path = request.url.path
        logger.info(f"📥 Request RECEIVED: {path}")
        
        try:
            response = await call_next(request)
            duration = (time_module.time() - start_time) * 1000
            logger.info(f"📤 Request COMPLETED: {path} ({duration:.0f}ms)")
            return response
        except Exception as e:
            duration = (time_module.time() - start_time) * 1000
            logger.error(f"❌ Request FAILED: {path} ({duration:.0f}ms) - {e}")
            raise

app.add_middleware(RequestTimingMiddleware)

# Global data fetcher and straddle manager
data_fetcher: Optional[StraddleDataFetcher] = None
straddle_manager: Optional[StraddleDataManager] = None
global_rate_limiter: Optional[RateLimiter] = None
background_worker = None
paper_engine: Optional[PaperTradingEngine] = None
strategy_manager: Optional[StrategyManager] = None
auto_trading_worker: Optional['AutoTradingWorker'] = None


from tick_listener import tick_listener
from candle_manager import candle_manager
from straddle_candle_builder import straddle_candle_builder
from straddle_data_manager import BackgroundResamplingWorker # Import here for startup_event

initialization_error = None

@app.get("/api/system/status")
def get_system_status():
    """Get detailed loading status of backend services including WebSocket health"""
    status = {}
    
    # Check for initialization error first
    if initialization_error:
        return {
            "error": True,
            "message": initialization_error,
            "status": "error"
        }

    if straddle_manager:
        status = straddle_manager.get_loading_status()
    else:
        status = {
            "NIFTY": {"status": "Initializing...", "percent": 0},
            "BANKNIFTY": {"status": "Initializing...", "percent": 0},
            "SENSEX": {"status": "Initializing...", "percent": 0}
        }
    
    # Inject connection info
    status["username"] = get_current_username()
    
    # Add WebSocket connection status (critical for monitoring)
    try:
        ws_status = tick_listener.get_connection_status()
        status["websocket"] = {
            "connected": ws_status.get("is_connected", False),
            "uptime_seconds": ws_status.get("uptime_seconds"),
            "total_ticks": ws_status.get("total_ticks", 0),
            "last_tick_age": ws_status.get("last_tick_age_seconds"),
            "reconnect_count": ws_status.get("reconnect_count", 0),
            "subscribed_tokens": ws_status.get("subscribed_tokens_count", 0)
        }
    except Exception as e:
        status["websocket"] = {"connected": False, "error": str(e)}
    
    return status

@app.on_event("startup")
async def startup_event():
    """Initialize application - FAST startup, heavy work in background"""
    global data_fetcher, straddle_manager, global_rate_limiter, background_worker
    global paper_engine, strategy_manager, auto_trading_worker

    # CRITICAL: Increase thread pool size for sync endpoints
    # This prevents thread pool exhaustion when many requests come in simultaneously
    try:
        import anyio
        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = 200  # Increase from default 40
        logger.info(f"✅ Thread limiter set to {limiter.total_tokens} tokens")
    except Exception as e:
        logger.warning(f"⚠ Could not configure thread limiter: {e}")

    logger.info("Starting up application services (non-blocking)...")
    
    # --- FAST STARTUP: Start in background thread to not block server ---
    def background_init():
        global data_fetcher, straddle_manager, global_rate_limiter, background_worker
        global paper_engine, strategy_manager, auto_trading_worker
        
        try:
            # Initialize Angel Broking API connection
            logger.info("🔐 Initializing Angel Broking connection (background)...")
            
            # Reset error state
            global initialization_error
            initialization_error = None
            
            try:
                if not initialize_angel():
                    logger.error("❌ Failed to initialize Angel Broking API.")
                    initialization_error = "Broker Login Failed (Check logs)"
                    return
            except Exception as e:
                logger.error(f"❌ Initialization Crashed: {e}")
                initialization_error = str(e)
                return

            logger.info("✅ Angel Broking connected successfully")

            # Initialize Shared Rate Limiter with conservative settings
            global_rate_limiter = RateLimiter(
                requests_per_second=1.0,
                max_requests_per_minute=50,
                cooldown_seconds=30
            )
            # Initialize data fetcher (uses Historical API for candles, Market for LTP)
            logger.info("Initializing Data Services...")
            data_fetcher = StraddleDataFetcher(smart_api=obj, rate_limiter=global_rate_limiter)

            # Configure StraddleCandleBuilder for All Instruments (Critical for Live Data)
            logger.info("⚡ Configuring StraddleCandleBuilder for live updates...")
            
            for symbol in list(SYMBOL_CONFIG.keys()):
                 try:
                     logger.info(f"Setting up live tracking for {symbol}...")
                     expiry = get_default_expiry(symbol)
                     
                     # We need spot price to configure the ATM strike
                     spot_price = data_fetcher.get_underlying_price(symbol)
                     
                     if spot_price and spot_price > 0:
                         straddle_candle_builder.configure_symbol(
                             symbol, 
                             expiry, 
                             spot_price, 
                             data_fetcher.instrument_master
                         )
                         logger.info(f"✅ Configured {symbol} live tracking at spot {spot_price}")
                     else:
                         logger.warning(f"⚠ Could not get initial spot for {symbol}, live tracking skipped")
                 except Exception as e:
                     logger.error(f"❌ Failed to configure {symbol} live tracking: {e}")
            straddle_manager = StraddleDataManager(obj, rate_limiter=global_rate_limiter)
            
            # Start WebSocket Listener
            logger.info("📡 Starting WebSocket Tick Listener...")
            tick_listener.start()
            tick_listener.add_callback(candle_manager.on_tick)
            
            # OPTIMIZATION: Subscribe to Indices immediately (Spot Prices)
            try:
                indices_subs = straddle_candle_builder.subscribe_to_indices()
                if indices_subs.get(1): # NSE
                    tick_listener.subscribe(indices_subs[1], exchange_type=1)
                    logger.info(f"📡 Subscribed to NSE Indices: {indices_subs[1]}")
                if indices_subs.get(3): # BSE
                    tick_listener.subscribe(indices_subs[3], exchange_type=3)
                    logger.info(f"📡 Subscribed to BSE Indices: {indices_subs[3]}")
            except Exception as e:
                logger.error(f"⚠ Index Subscription Error: {e}")

            logger.info("✅ Real-time data services started")
            
            # Start Background Resampling Worker
            background_worker = BackgroundResamplingWorker(straddle_manager)
            background_worker.start()

            # Paper Trading Init
            paper_engine = PaperTradingEngine()
            strategy_manager = StrategyManager(paper_engine)
            
            auto_trading_worker = AutoTradingWorker(strategy_manager, straddle_manager)
            auto_trading_worker.start()

            logger.info("✅ Application services initialized successfully")
            
            # Start background backfill AFTER core services are ready
            time.sleep(10)  # Small delay before starting heavy backfill
            logger.info("🔄 Starting background data backfill (Lite Mode)...")
            try:
                from backfill_data import backfill_underlying, queue_straddle_backfill, cleanup_expired_data
                from backfill_data import INSTRUMENTS
                
                cleanup_expired_data()
                STARTUP_DAYS = 2
                
                for symbol in INSTRUMENTS:
                    try:
                        backfill_underlying(straddle_manager, symbol, STARTUP_DAYS)
                    except Exception as e:
                        logger.warning(f"⚠ Backfill error for {symbol}: {e}")
                
                for symbol in INSTRUMENTS:
                    try:
                        # Queue Current AND Next expiry for background processing
                        queue_straddle_backfill(straddle_manager, symbol, STARTUP_DAYS)
                    except Exception as e:
                        logger.warning(f"⚠ Straddle queue error for {symbol}: {e}")
                
                logger.info("✅ Startup backfill complete (Queued)!")

            except Exception as e:
                logger.error(f"⚠ Background backfill error: {e}")
                
        except Exception as e:
            logger.error(f"❌ Background initialization failed: {e}")
    
    # Start the heavy initialization in a background thread
    init_thread = threading.Thread(target=background_init, daemon=True, name="BackgroundInit")
    init_thread.start()
    
    logger.info("🚀 Server ready (background initialization in progress...)")

            



@app.get("/")
def root():
    """Health check endpoint"""
    return {
        "status": "online",
        "message": "ATM Straddle Chart API",
        "version": "2.0.0"
    }


@app.get("/api/instruments")
def get_instruments():
    """Get list of available instruments"""
    return {
        "instruments": [
            {"value": "NIFTY", "label": "NIFTY 50", "strike_interval": 50},
            {"value": "BANKNIFTY", "label": "BANK NIFTY", "strike_interval": 100},
            {"value": "SENSEX", "label": "SENSEX", "strike_interval": 100}
        ]
    }

# --- Resource-Aware System Monitor ---
import psutil

class SystemMonitor:
    @staticmethod
    def get_status():
        cpu_percent = psutil.cpu_percent(interval=None) # Non-blocking
        memory = psutil.virtual_memory()
        
        # Determine strictness based on load
        load_level = "NORMAL"
        poll_interval = 2000 # Default 2s (Fast)
        
        if cpu_percent > 80 or memory.percent > 90:
            load_level = "CRITICAL"
            poll_interval = 15000 # 15s (Very Slow)
        elif cpu_percent > 50 or memory.percent > 80:
            load_level = "HIGH"
            poll_interval = 5000  # 5s (Moderate)
            
        return {
            "status": "ok",
            "system": {
                "cpu_percent": cpu_percent,
                "memory_percent": memory.percent,
                "load_level": load_level
            },
            "config": {
                "suggested_poll_interval": poll_interval
            }
        }

@app.get("/api/health")
def health_check():
    """Smart health check that returns system load and suggested polling rate"""
    import datetime
    status = SystemMonitor.get_status()
    
    # Check if core services are initialized
    services_ready = straddle_manager is not None and data_fetcher is not None
    
    return {
        **status,
        "timestamp": datetime.datetime.now().isoformat(),
        "server": "ATM Straddle API v2.1 (Adaptive)",
        "ready": services_ready,
        "initializing": not services_ready
    }


@app.get("/api/expiries/{symbol}")
def get_expiries(symbol: str):
    """Get available expiries for a symbol - FAST: uses fallback if InstrumentMaster not ready"""
    try:
        expiries = []
        
        # FAST PATH: Check if InstrumentMaster is ALREADY loaded (don't trigger blocking download)
        # The symbol_index being populated means data is ready for instant lookup
        if (data_fetcher 
            and data_fetcher.instrument_master 
            and data_fetcher.instrument_master.symbol_index):  # Only use if already loaded!
            try:
                expiry_dates = data_fetcher.instrument_master.get_available_expiries(symbol.upper())
                # Filter to only upcoming expiries (today and future)
                from datetime import date
                today = date.today()
                expiries = [exp for exp in expiry_dates if exp >= today][:8]  # Next 8 expiries
            except Exception as e:
                logger.warning(f"⚠ InstrumentMaster lookup failed for {symbol}: {e}")
        else:
            # InstrumentMaster not loaded yet - use fallback immediately
            logger.info(f"ℹ InstrumentMaster not ready, using calculated expiries for {symbol}")
        
        # Fallback to calculated expiries if InstrumentMaster returns nothing or isn't ready
        if not expiries:
            logger.info(f"📅 Using calculated expiries for {symbol}")
            expiries = get_upcoming_expiries(symbol.upper(), count=5)
        
        # Default is the first (nearest) expiry
        default_expiry = expiries[0] if expiries else get_default_expiry(symbol.upper())
        
        return {
            "expiries": [
                {
                    "value": exp.strftime('%Y-%m-%d'),
                    "label": exp.strftime('%d %b %Y')
                }
                for exp in expiries
            ],
            "default": default_expiry.strftime('%Y-%m-%d')
        }
    except Exception as e:
        logger.error(f"❌ Expiries endpoint error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/straddle-data")
async def get_straddle_data(
    symbol: str = Query(..., description="Index symbol"),
    timeframe: str = Query("5min", description="Timeframe"),
    expiry: str = Query(..., description="Expiry date (YYYY-MM-DD)"),
    periods: int = Query(100, description="Number of candles"),
    rolling: bool = Query(True, description="Use rolling ATM (changes with spot price)"),
    days: int = Query(1, description="Number of trading days to fetch")
):
    """Get straddle OHLC - TRULY NON-BLOCKING: returns cached data or 'initializing' instantly"""
    # FAST FAIL: Return empty data if services not ready
    if not straddle_manager:
        return {"data": [], "initializing": True}
    
    try:
        # Parse expiry date
        expiry_date = datetime.strptime(expiry, '%Y-%m-%d').date()
        
        if rolling:
            logger.info(f"📊 [FAST] Checking cache for {symbol} {timeframe} (days={days})")
            
            # For multi-day requests, use straddle_manager which handles multi-day properly
            # For single-day requests, use fast direct file check
            if days > 1:
                # MULTI-DAY: Use straddle_manager.calculate_rolling_straddle with cache_first=True
                # This properly calls _get_multiday_rolling_straddle which combines multiple days
                try:
                    df = straddle_manager.calculate_rolling_straddle(
                        symbol.upper(),
                        expiry_date,
                        timeframe,
                        days=days,
                        cache_first=True  # Return cached data immediately, fetch fresh in background if needed
                    )
                    if df is not None and not df.empty:
                        if background_worker:
                            background_worker.register_straddle(symbol.upper(), expiry_date)
                        
                        import numpy as np
                        import json
                        df = df.replace([np.inf, -np.inf], None)
                        df = df.fillna(0)
                        
                        json_str = df.to_json(orient='records', date_format='iso')
                        parsed_data = json.loads(json_str)
                        
                        logger.info(f"📊 [MULTI-DAY] {symbol}: Returning {len(parsed_data)} records ({days} days)")
                        return {"data": parsed_data}
                    else:
                        # No cache - trigger background fetch and return initializing
                        logger.info(f"⏳ [MULTI-DAY] No cache for {symbol} {days} days, fetching in background")
                        
                        import asyncio
                        def background_fetch_multiday():
                            try:
                                straddle_manager.calculate_rolling_straddle(
                                    symbol.upper(),
                                    expiry_date,
                                    timeframe,
                                    days=days,
                                    cache_first=False
                                )
                                logger.info(f"✅ Multi-day fetch completed for {symbol} ({days} days)")
                            except Exception as e:
                                logger.error(f"Multi-day fetch failed for {symbol}: {e}")
                        
                        loop = asyncio.get_event_loop()
                        loop.run_in_executor(heavy_executor, background_fetch_multiday)
                        
                        return {"data": [], "initializing": True, "message": f"{symbol} loading {days} days of data..."}
                except Exception as e:
                    logger.error(f"Multi-day fetch error for {symbol}: {e}")
                    return {"data": [], "error": str(e)}
            
            # SINGLE-DAY: Use DIRECT FILE CHECK - bypass straddle_manager for speed
            import glob
            from pathlib import Path
            
            cache_dir = Path('./cache/straddle_data')
            today = datetime.now().date()
            
            # Try exact cache path first
            exact_cache = cache_dir / f"rolling_{symbol.upper()}_{expiry_date}_{timeframe}_{today}.json"
            
            # Fallback: any cache for this symbol/timeframe today
            df = None
            cache_file = None
            
            if exact_cache.exists():
                cache_file = exact_cache
            else:
                # Try glob for any expiry
                pattern = str(cache_dir / f"rolling_{symbol.upper()}_*_{timeframe}_{today}.json")
                matches = glob.glob(pattern)
                if matches:
                    cache_file = Path(matches[0])
                elif timeframe != '1min':
                    # Try to find 1min cache to resample from
                    onemin_pattern = str(cache_dir / f"rolling_{symbol.upper()}_*_1min_{today}.json")
                    onemin_matches = glob.glob(onemin_pattern)
                    if onemin_matches:
                        cache_file = Path(onemin_matches[0])
            
            if cache_file and cache_file.exists():
                try:
                    with open(cache_file, 'r') as f:
                        cache_data = json.load(f)
                    
                    import pandas as pd
                    df = pd.DataFrame(cache_data.get('data', []))
                    if 'timestamp' in df.columns:
                        df['timestamp'] = pd.to_datetime(df['timestamp'])
                    
                    # Handle resampling if we loaded 1min for a different timeframe
                    cached_tf = cache_data.get('timeframe', timeframe)
                    if cached_tf == '1min' and timeframe != '1min':
                        df = straddle_manager._resample_data(df, timeframe)
                    
                    logger.info(f"✅ [FAST] Cache HIT for {symbol}: {len(df)} candles")
                except Exception as e:
                    logger.error(f"Cache read error for {symbol}: {e}")
                    df = None
            
            if df is not None and not df.empty:
                # Cache HIT (single-day) - return immediately
                if background_worker:
                    background_worker.register_straddle(symbol.upper(), expiry_date)
                
                # INSTANT RETURN: Convert to JSON and return immediately
                try:
                    import numpy as np
                    df = df.replace([np.inf, -np.inf], None)
                    df = df.fillna(0)
                    
                    json_str = df.to_json(orient='records', date_format='iso')
                    parsed_data = json.loads(json_str)
                    
                    logger.info(f"📊 [FAST] {symbol}: Returning {len(parsed_data)} records (instant)")
                    return {"data": parsed_data}
                except Exception as e:
                    logger.error(f"JSON error for {symbol}: {e}")
                    return {"data": []}
            else:
                # Cache MISS - return 'initializing' IMMEDIATELY
                logger.info(f"⏳ [FAST] Cache MISS for {symbol}, returning initializing")
                
                # Fire-and-forget background task
                import asyncio
                def background_fetch():
                    try:
                        straddle_manager.calculate_rolling_straddle(
                            symbol.upper(),
                            expiry_date,
                            timeframe,
                            days=days,
                            cache_first=False
                        )
                        logger.info(f"✅ Background fetch completed for {symbol}")
                    except Exception as e:
                        logger.error(f"Background fetch failed for {symbol}: {e}")
                
                loop = asyncio.get_event_loop()
                loop.run_in_executor(heavy_executor, background_fetch)
                
                return {"data": [], "initializing": True, "message": f"{symbol} data loading..."}
        else:
            # Fixed ATM (non-rolling) - still needs full processing
            # This path is rarely used
            underlying_price = data_fetcher.get_underlying_price(symbol.upper())
            current_atm = get_atm_strike(underlying_price, symbol.upper())
            df = straddle_manager.get_straddle_ohlc(
                symbol.upper(),
                expiry_date,
                timeframe,
                current_atm=current_atm
            )
            
            if df is not None and not df.empty:
                import numpy as np
                df = df.replace([np.inf, -np.inf], None)
                df = df.fillna(0)
                json_str = df.to_json(orient='records', date_format='iso')
                parsed_data = json.loads(json_str)
                return {"data": parsed_data}
            else:
                return {"data": []}
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        logger.error(f"Straddle data error for {symbol}: {e}")
        return {"data": [], "error": str(e)}


@app.get("/api/underlying-data")
async def get_underlying_data(
    symbol: str = Query(..., description="Index symbol"),
    timeframe: str = Query("5min", description="Timeframe"),
    periods: int = Query(100, description="Number of candles"),
    days: int = Query(1, description="Number of trading days to fetch")
):
    """Get underlying index OHLC data using REAL API data with smart caching"""
    # FAST FAIL: Return empty data if services not ready (don't block)
    if not straddle_manager:
        return {"data": [], "initializing": True}
    
    try:
        # Use new StraddleDataManager for REAL underlying data
        df = straddle_manager.get_underlying_ohlc(
            symbol.upper(),
            timeframe,
            days=days
        )
        
        # Fall back to old simulated method only if real fetch fails
        if df is None or len(df) == 0:
            logger.warning("⚠ Falling back to simulated underlying data")
            df = data_fetcher.generate_underlying_ohlc(
                symbol.upper(),
                timeframe,
                periods
            )
        
        # Convert to list of dicts
        # Replace NaN/Infinity with None for JSON compliance
        df = df.replace([float('inf'), float('-inf')], None)
        df = df.fillna(0)  # Replace NaN with 0 for OHLC data
        data = df.to_dict('records')
        
        # Format timestamps and session_start
        for row in data:
            if hasattr(row['timestamp'], 'isoformat'):
                row['timestamp'] = row['timestamp'].isoformat()
        
        return {"data": data}
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/current-price")
def get_current_price(
    symbol: str = Query(..., description="Index symbol"),
    expiry: str = Query(..., description="Expiry date (YYYY-MM-DD)")
):
    """
    Get current straddle price - INSTANT WebSocket-only response.
    
    Priority:
    1. Live WebSocket data (if available)
    2. Cached last-known prices (persisted to disk)
    3. Static fallback prices (cold start only)
    
    NEVER makes blocking API calls - always returns in <10ms.
    """
    # Static fallbacks for cold start
    FALLBACK_PRICES = {
        'NIFTY': {'spot': 24500, 'ce': 200, 'pe': 180},
        'BANKNIFTY': {'spot': 52000, 'ce': 350, 'pe': 320},
        'SENSEX': {'spot': 81000, 'ce': 280, 'pe': 250}
    }
    
    try:
        symbol_upper = symbol.upper()
        source = "initializing"
        underlying_price = None
        call_premium = None
        put_premium = None
        atm_strike = None
        
        # --- PRIORITY 1: Live WebSocket Data ---
        if straddle_candle_builder:
            # Try to get live spot price
            spot = straddle_candle_builder.get_spot_price(symbol_upper)
            if spot and spot > 0:
                underlying_price = spot
                source = "live"
            
            # Try to get live CE/PE prices
            legs = straddle_candle_builder.get_leg_prices(symbol_upper)
            if legs.get('ce') is not None:
                call_premium = legs['ce']
            if legs.get('pe') is not None:
                put_premium = legs['pe']
        
        # --- PRIORITY 2: Cached Last-Known Prices ---
        if straddle_candle_builder and (underlying_price is None or call_premium is None or put_premium is None):
            cached = straddle_candle_builder.get_cached_prices(symbol_upper)
            if cached:
                if underlying_price is None and cached.get('spot'):
                    underlying_price = cached['spot']
                    source = "cached"
                if call_premium is None and cached.get('ce'):
                    call_premium = cached['ce']
                    if source != "live":
                        source = "cached"
                if put_premium is None and cached.get('pe'):
                    put_premium = cached['pe']
                    if source != "live":
                        source = "cached"
        
        # --- PRIORITY 3: Static Fallback ---
        fallback = FALLBACK_PRICES.get(symbol_upper, FALLBACK_PRICES['NIFTY'])
        if underlying_price is None:
            underlying_price = fallback['spot']
            source = "fallback"
        if call_premium is None:
            call_premium = fallback['ce']
        if put_premium is None:
            put_premium = fallback['pe']
        
        # Calculate ATM strike
        atm_strike = get_atm_strike(underlying_price, symbol_upper)
        
        # Calculate straddle price
        from options_utils import calculate_straddle_price
        straddle_price = calculate_straddle_price(call_premium, put_premium)
        
        return {
            "straddle_price": round(straddle_price, 2),
            "strike": atm_strike,
            "underlying_price": round(underlying_price, 2),
            "call_premium": round(call_premium, 2),
            "put_premium": round(put_premium, 2),
            "source": source,
            "last_updated": datetime.now().isoformat()
        }
    
    except Exception as e:
        logger.error(f"❌ Error in current-price for {symbol}: {e}")
        # Even on error, return fallback to keep UI working
        fallback = FALLBACK_PRICES.get(symbol.upper(), FALLBACK_PRICES['NIFTY'])
        return {
            "straddle_price": fallback['ce'] + fallback['pe'],
            "strike": round(fallback['spot'] / 50) * 50,
            "underlying_price": fallback['spot'],
            "call_premium": fallback['ce'],
            "put_premium": fallback['pe'],
            "source": "error_fallback",
            "error": str(e),
            "last_updated": datetime.now().isoformat()
        }


@app.get("/api/live-price")
async def get_live_price(symbol: str = Query("NIFTY", description="Symbol")):
    """
    Get current straddle price from tick data ONLY.
    No API calls - instant response from WebSocket data.
    
    Returns None values if tick data is not available.
    """
    global data_fetcher
    if data_fetcher is None:
        raise HTTPException(status_code=503, detail="System Initializing or Login Failed")
        
    try:
        # Check cache validation (legacy check, can be simplified)
        # Pass symbol to builder methods
        straddle_price = straddle_candle_builder.get_current_price(symbol.upper())
        leg_prices = straddle_candle_builder.get_leg_prices(symbol.upper())
        current_candle = straddle_candle_builder.get_current_candle(symbol.upper())
        spot_price = straddle_candle_builder.get_spot_price(symbol.upper())
        
        return {
            "symbol": symbol.upper(),
            "straddle_price": round(straddle_price, 2) if straddle_price else None,
            "underlying_price": round(spot_price, 2) if spot_price else None,
            "ce_price": round(leg_prices['ce'], 2) if leg_prices['ce'] else None,
            "pe_price": round(leg_prices['pe'], 2) if leg_prices['pe'] else None,
            "current_candle": {
                "open": current_candle['open'],
                "high": current_candle['high'],
                "low": current_candle['low'],
                "close": current_candle['close'],
                "timestamp": current_candle['timestamp'].isoformat()
            } if current_candle else None,
            "source": "tick_data",
            "last_updated": datetime.now().isoformat()
        }
    except Exception as e:
        return {
            "straddle_price": None,
            "ce_price": None,
            "pe_price": None,
            "current_candle": None,
            "source": "no_data",
            "error": str(e),
            "last_updated": datetime.now().isoformat()
        }

class AutoTradingWorker(threading.Thread):
    def __init__(self, strategy_manager, straddle_manager):
        super().__init__()
        self.strategy_manager = strategy_manager
        self.straddle_manager = straddle_manager
        self.daemon = True
        self.running = True

    def run(self):
        logger.info("AutoTradingWorker started")
        while self.running:
            try:
                if not self.strategy_manager.is_active:
                    time.sleep(1)
                    continue

                # Run for NIFTY (Primary for now)
                symbol = "NIFTY"
                expiry = get_default_expiry(symbol)
                
                # 1. Fetch Multi-Timeframe Data (Live Decision Model)
                # Primary: 3min, Confirmation: 1min, Regime: 15min
                # cached=True is used but we MUST merge live ticks
                
                # Fetch 3-min (Primary)
                straddle_3m = self.straddle_manager.calculate_rolling_straddle(symbol, expiry, "3min", days=1, cache_first=True)
                underlying_3m = self.straddle_manager.get_underlying_ohlc(symbol, "3min", days=1)

                # Fetch 1-min (Micro/Confirmation)
                straddle_1m = self.straddle_manager.calculate_rolling_straddle(symbol, expiry, "1min", days=1, cache_first=True)
                underlying_1m = self.straddle_manager.get_underlying_ohlc(symbol, "1min", days=1)

                # Fetch 15-min (Regime)
                straddle_15m = self.straddle_manager.calculate_rolling_straddle(symbol, expiry, "15min", days=1, cache_first=True)

                if straddle_3m is not None and underlying_3m is not None:
                     # CRITICAL: Merge with live tick data for ALL timeframes
                     from straddle_candle_builder import straddle_candle_builder
                     
                     # Update all dataframes with the single source of truth (Live Forming Candle)
                     # Note: merge_with_historical handles resampling logic internally if needed, 
                     # but here we rely on the builder holding the raw high-res candle which might need adjustment for timeframe?
                     # Actually, straddle_candle_builder maintains the CURRENT forming candle (since last minute?).
                     # Timeframe merging logic is complex. For now, we use the standard merge which adds the *current* forming candle to the end.
                     
                     straddle_3m = straddle_candle_builder.merge_with_historical(straddle_3m, symbol)
                     straddle_1m = straddle_candle_builder.merge_with_historical(straddle_1m, symbol)
                     straddle_15m = straddle_candle_builder.merge_with_historical(straddle_15m, symbol)

                     # Convert to records
                     u_3m = underlying_3m.tail(10).to_dict('records')
                     s_3m = straddle_3m.tail(10).to_dict('records')
                     u_1m = underlying_1m.tail(10).to_dict('records') if underlying_1m is not None else []
                     s_1m = straddle_1m.tail(10).to_dict('records') if straddle_1m is not None else []
                     s_15m_recs = straddle_15m.tail(20).to_dict('records') if straddle_15m is not None else []
                     
                     # 2. Analyze using Multi-Timeframe Logic
                     from interpretation_engine import interpretation_engine 
                     signal = interpretation_engine.analyze(
                        u_3m=u_3m, s_3m=s_3m,
                        u_1m=u_1m, s_1m=s_1m,
                        s_15m=s_15m_recs,
                        symbol=symbol
                     )
                     
                     if signal:
                         # INJECT LIVE PRICES: Ensure signal has valid leg prices for execution
                         live_legs = straddle_candle_builder.get_leg_prices(symbol)
                         if live_legs['ce'] and live_legs['pe']:
                            signal.ce_price = live_legs['ce']
                            signal.pe_price = live_legs['pe']
                            # Also update straddle price to match sum of legs for consistency
                            signal.straddle_price = live_legs['ce'] + live_legs['pe']
                            logger.info(f"⚡ Injected Live Prices into Signal: CE={signal.ce_price}, PE={signal.pe_price}")
                         else:
                            logger.warning("⚠ Could not fetch live leg prices for signal injection")

                         logger.info(f"🔎 ANALYSIS: Signal={signal.signal_type}, Action={signal.action}")
                     
                     # 3. Process Strategy
                     market_updates = {}
                     
                     if signal:
                         market_updates['underlying'] = signal.underlying_price
                         market_updates['straddle'] = signal.straddle_price
                         market_updates['ce_ltp'] = signal.ce_price
                         market_updates['pe_ltp'] = signal.pe_price
                     
                     self.strategy_manager.process_tick(market_updates=market_updates, latest_signal=signal)

                time.sleep(3) # Run every 3 seconds
            except Exception as e:
                logger.error(f"AutoTradingWorker error: {e}")
                time.sleep(5)

# =============================================================================
# PAPER TRADING ENDPOINTS
# =============================================================================

@app.get("/api/paper-trade/status")
def get_paper_trade_status():
    # FAST FAIL: Return graceful response if services not ready (don't block)
    if not paper_engine:
        return {
            "is_active": False,
            "active_strategy": "Initializing...",
            "portfolio": {
                "total_pnl": 0,
                "open_positions": [],
                "realized_pnl": 0,
                "unrealized_pnl": 0
            },
            "initializing": True
        }
    
    # Get current prices for P&L update
    # Ideally fetch live prices for all open positions
    current_prices = {}
    for pos in paper_engine.open_positions:
        # distinct active tokens?
        # For now, just return status, P&L might be stale if not updated in loop
        pass
        
    return {
        "is_active": strategy_manager.is_active if strategy_manager else False,
        "active_strategy": strategy_manager.active_strategy.name if strategy_manager and strategy_manager.active_strategy else "Dynamic (Auto)",
        "portfolio": paper_engine.get_portfolio_status(),
        "initializing": False
    }

@app.post("/api/paper-trade/start")
def start_paper_trading(strategy: str = Query("Short Straddle")):
    if not strategy_manager:
        raise HTTPException(status_code=503, detail="Strategy manager not initialized")
    strategy_manager.set_strategy(strategy)
    strategy_manager.start_trading()
    return {"status": "started", "strategy": strategy}

@app.post("/api/paper-trade/stop")
def stop_paper_trading():
    if not strategy_manager:
        raise HTTPException(status_code=503, detail="Strategy manager not initialized")
    strategy_manager.stop_trading()
    return {"status": "stopped"}

@app.get("/api/paper-trade/history")
def get_trade_history():
    if not paper_engine:
        return {"history": [], "initializing": True}
    return {"history": [t.to_dict() for t in paper_engine.trade_history]}

@app.post("/api/paper-trade/settings")
def update_paper_settings(settings: dict):
    if not paper_engine:
        raise HTTPException(status_code=503, detail="Paper engine not initialized")
    paper_engine.save_settings(settings)
    return {"status": "updated", "settings": paper_engine.settings}

# =============================================================================
# TRADING INTERPRETATION ENDPOINTS
# =============================================================================

from interpretation_engine import (
    interpretation_engine, 
    get_interpretation, 
    is_feature_enabled,
    load_config
)

@app.get("/api/interpretations")
async def get_trading_interpretation(
    symbol: str = Query("NIFTY", description="Trading symbol"),
    timeframe: str = Query("3min", description="Timeframe for analysis"),
    expiry: str = Query(None, description="Expiry date (YYYY-MM-DD)")
):
    """
    Get current trading interpretation based on straddle vs underlying relationship.
    
    Returns signal type, interpretation, and suggested action.
    """
    if not is_feature_enabled():
        return {"enabled": False, "message": "Trading interpretations feature is disabled"}
    
    # FAST FAIL: Return graceful response if services not ready (don't block)
    if straddle_manager is None:
        return {
            "enabled": True,
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "signal": {
                "signal_type": "INITIALIZING",
                "action": "WAIT",
                "confidence": 0,
                "reason": "Backend services starting up..."
            },
            "regime": "INITIALIZING",
            "timestamp": datetime.now().isoformat()
        }
    
    try:
        # Get expiry
        if expiry:
            expiry_date = datetime.strptime(expiry, '%Y-%m-%d').date()
        else:
            expiry_date = get_default_expiry(symbol.upper())
        
        # TRULY NON-BLOCKING: Check cache synchronously, return immediately
        # No executor, no waiting - just check what's in cache
        try:
            # Only try cache - if not found, return initializing
            s_3m = straddle_manager.calculate_rolling_straddle(
                symbol.upper(), expiry_date, '3min', days=1, cache_first=True
            )
            
            # Quick check - if 3m data not cached, just return initializing
            if s_3m is None or s_3m.empty:
                logger.info(f"⏳ Interpretation cache miss for {symbol}, returning initializing")
                return {
                    "enabled": True,
                    "symbol": symbol.upper(),
                    "timeframe": timeframe,
                    "signal": {
                        "signal_type": "INITIALIZING",
                        "action": "WAIT",
                        "confidence": 0,
                        "reason": "Loading data, will refresh automatically..."
                    },
                    "regime": "NEUTRAL",
                    "timestamp": datetime.now().isoformat()
                }
            
            # Get other timeframes (should also be cached if 3m is)
            u_3m = straddle_manager.get_underlying_ohlc(symbol.upper(), '3min', days=1)
            s_1m = straddle_manager.calculate_rolling_straddle(
                symbol.upper(), expiry_date, '1min', days=1, cache_first=True
            )
            u_1m = straddle_manager.get_underlying_ohlc(symbol.upper(), '1min', days=1)
            s_15m = straddle_manager.calculate_rolling_straddle(
                symbol.upper(), expiry_date, '15min', days=1, cache_first=True
            )
            
        except Exception as e:
            logger.error(f"Error checking interpretation cache: {e}")
            return {
                "enabled": True,
                "symbol": symbol.upper(),
                "timeframe": timeframe,
                "signal": {
                    "signal_type": "INITIALIZING",
                    "action": "WAIT",
                    "confidence": 0,
                    "reason": "Data loading..."
                },
                "regime": "NEUTRAL",
                "timestamp": datetime.now().isoformat()
            }
        
        if s_3m is None or u_3m is None or s_1m is None or s_15m is None:
            # Return a placeholder signal state so frontend shows "Initializing" instead of nothing
            return {
                "enabled": True,
                "symbol": symbol.upper(),
                "timeframe": timeframe,
                "signal": {
                    "signal_type": "INITIALIZING",
                    "action": "WAIT",
                    "confidence": 0,
                    "reason": "Gathering sufficient market data for multi-timeframe analysis..."
                },
                "regime": "NEUTRAL",
                "timestamp": datetime.now().isoformat()
            }
        
        # Convert to list of dicts (need enough history for calculations)
        # 3m needs ~10, 1m needs ~10, 15m needs ~4
        u_3m_candles = u_3m.tail(20).to_dict('records')
        s_3m_candles = s_3m.tail(20).to_dict('records')
        u_1m_candles = u_1m.tail(20).to_dict('records')
        s_1m_candles = s_1m.tail(20).to_dict('records')
        s_15m_candles = s_15m.tail(10).to_dict('records')
        
        # Get interpretation
        signal = interpretation_engine.analyze(
            u_3m=u_3m_candles, s_3m=s_3m_candles,
            u_1m=u_1m_candles, s_1m=s_1m_candles,
            s_15m=s_15m_candles,
            symbol=symbol.upper()
        )
        
        # Get IV regime from 15m data (for display)
        regime = interpretation_engine.get_current_regime(s_15m_candles)
        
        return {
            "enabled": True,
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "signal": signal.to_dict() if signal else None,
            "regime": regime,
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"❌ Interpretation Engine Error for {symbol}: {e}", exc_info=True)
        # Return Neutral/Safe response instead of 500 Crash
        return {
            "enabled": True,
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "signal": {
                "signal_type": "NEUTRAL",
                "action": "WAIT", 
                "confidence": 0,
                "reason": f"System Error: {str(e)}"
            },
            "regime": "NEUTRAL",
            "timestamp": datetime.now().isoformat()
        }


@app.get("/api/daily-report")
async def get_daily_report(
    symbol: str = Query("NIFTY", description="Trading symbol"),
    date_str: str = Query(None, description="Date (YYYY-MM-DD), defaults to today")
):
    """
    Generate daily trading report with all signals and interpretations.
    """
    if not is_feature_enabled():
        return {"enabled": False, "message": "Trading interpretations feature is disabled"}
    
    try:
        if date_str:
            report_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        else:
            report_date = date.today()
        
        report = interpretation_engine.generate_daily_report(symbol.upper(), report_date)
        return report
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/feature-config")
async def get_feature_config():
    """Get current feature configuration"""
    return load_config()


# =============================================================================
# WEBSOCKET ENDPOINT FOR REAL-TIME DATA
# =============================================================================

class WebSocketConnectionManager:
    """Manages active WebSocket connections for broadcasting real-time data"""
    
    def __init__(self):
        self.active_connections: list[WebSocket] = []
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"📡 WebSocket client connected. Total: {len(self.active_connections)}")
    
    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"📡 WebSocket client disconnected. Total: {len(self.active_connections)}")
    
    async def broadcast(self, message: dict):
        """Send message to all connected clients"""
        dead_connections = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except:
                dead_connections.append(connection)
        
        # Clean up dead connections
        for conn in dead_connections:
            self.disconnect(conn)

ws_manager = WebSocketConnectionManager()

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket endpoint for real-time data streaming to frontend.
    
    Sends periodic heartbeat with system status.
    Can be extended to broadcast tick data in real-time.
    """
    await ws_manager.connect(websocket)
    try:
        while True:
            # Send heartbeat every 5 seconds with current status
            ws_connected = False
            tick_count = 0
            
            try:
                if tick_listener:
                    ws_status = tick_listener.get_connection_status()
                    ws_connected = ws_status.get("is_connected", False)
                    tick_count = ws_status.get("total_ticks", 0)
            except:
                pass
            
            status = {
                "type": "heartbeat",
                "timestamp": datetime.now().isoformat(),
                "angel_websocket_connected": ws_connected,
                "tick_count": tick_count,
                "services_ready": straddle_manager is not None
            }
            await websocket.send_json(status)
            await asyncio.sleep(5)
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        ws_manager.disconnect(websocket)


if __name__ == "__main__":
    print("=" * 60)
    print("  ATM STRADDLE CHART API SERVER")
    print("=" * 60)
    print()
    print("🚀 Starting FastAPI server...")
    print("📱 API docs: http://localhost:8000/docs")
    print("📱 React app: http://localhost:5173")
    print()
    
    # Use increased timeout and limit settings for better concurrency handling
    try:
        uvicorn.run(
            app, 
            host="0.0.0.0", 
            port=8000,
            timeout_keep_alive=5,  # Reduce keepalive to free connections faster
            limit_concurrency=100,  # Allow more concurrent connections
            limit_max_requests=None,  # No limit on max requests
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"CRITICAL SERVER CRASH: {e}")
        input("Press Enter to exit...") # Keep window open to see error

