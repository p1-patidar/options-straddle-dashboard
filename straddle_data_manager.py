"""
Straddle Data Manager
=====================
Dedicated module for managing straddle historical data:
- Fetches ATM CE+PE historical data from API
- Caches data locally to JSON files
- Serves data quickly from cache
- Provides verification and validation

Author: ATM Straddle Chart Application
"""

import json
import os
import time
import threading
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from pathlib import Path
from straddle_data_fetcher import RateLimiter, StraddleDataFetcher

import logging
logger = logging.getLogger(__name__)


class BackgroundFetchQueue:
    """
    Priority-based background fetching queue.
    
    Prioritizes data fetching by:
    1. Instrument: NIFTY → SENSEX → BANKNIFTY
    2. Data type: Today → Historical → Next expiry
    
    This ensures the most traded instruments get data first,
    while respecting API rate limits and budget.
    """
    
    INSTRUMENT_PRIORITY = ['NIFTY', 'SENSEX', 'BANKNIFTY']
    
    def __init__(self, manager):
        """
        Initialize the background fetch queue.
        
        Args:
            manager: StraddleDataManager instance to use for fetching
        """
        self.manager = manager
        self.queue = []  # List of (priority, symbol, expiry, trading_date)
        self.processing = False
        self.worker_thread = None
        self.lock = threading.Lock()
        self.processed_keys = set()  # Track what's already been processed
    
    def add_task(self, symbol: str, expiry: date, trading_date: date, is_today: bool = False):
        """
        Add a fetch task with auto-calculated priority.
        
        Priority formula:
        - NIFTY base = 0, SENSEX = 10, BANKNIFTY = 20
        - Today's data: +0, Historical: +5
        
        Args:
            symbol: Instrument symbol
            expiry: Options expiry date
            trading_date: Date to fetch data for
            is_today: True if this is today's data (higher priority)
        """
        # Normalize expiry to date object
        if isinstance(expiry, str):
            expiry = datetime.strptime(expiry, '%Y-%m-%d').date()
        
        # Avoid duplicate tasks
        task_key = f"{symbol}_{expiry}_{trading_date}"
        print(f"🔍 BackgroundQueue.add_task: {task_key} (processed_keys={len(self.processed_keys)}, queue_size={len(self.queue)})")
        
        with self.lock:
            if task_key in self.processed_keys:
                print(f"⏭ BackgroundQueue: Skipping {task_key} - already processed")
                return
            
            # Check if already in queue
            for _, s, e, d in self.queue:
                if s == symbol and e == expiry and d == trading_date:
                    print(f"⏭ BackgroundQueue: Skipping {task_key} - already in queue")
                    return
        
        # Calculate priority
        try:
            # 1. Instrument Priority (NIFTY=0, SENSEX=10, BANKNIFTY=20)
            try:
                inst_rank = self.INSTRUMENT_PRIORITY.index(symbol.upper())
            except ValueError:
                inst_rank = 3
            
            # 2. Expiry Priority (Current=0, Next=1, Others=2)
            try:
                all_expiries = self.manager.fetcher.instrument_master.get_available_expiries(symbol)
                # Ensure we compare dates
                expiry_date = expiry if isinstance(expiry, date) else datetime.strptime(expiry, '%Y-%m-%d').date()
                today = date.today()
                
                # Filter for UPCOMING expiries only (to determine rank correctly)
                upcoming_expiries = [e for e in all_expiries if e >= today]
                
                # If expiry is in the past (but we still want to fetch it?), check if it WAS the most recent
                # But for "Current Expiry", we mean the active one.
                # If we are fetching historical data for a PAST expiry, what priority?
                # User said: "Current Expiry (historical data)". 
                # This implies the CURRENT active expiry, but previous days of data.
                # So we should rank based on the expiry date itself.
                
                if expiry_date in upcoming_expiries:
                    exp_idx = upcoming_expiries.index(expiry_date)
                    exp_rank = 0 if exp_idx == 0 else (1 if exp_idx == 1 else 2)
                elif expiry_date < today:
                     # This is a past expiry. User didn't specify priority for past expiries.
                     # Giving it lower priority (3)
                     exp_rank = 3
                else:
                    exp_rank = 2
            except Exception:
                exp_rank = 2

            # Formula: (ExpiryRank * 100) + (InstrumentRank * 10) + (0 if is_today else 5)
            # Example: NIFTY Current Today = 0 + 0 + 0 = 0
            # Example: SENSEX Next Historical = 100 + 10 + 5 = 115
            priority = (exp_rank * 100) + (inst_rank * 10) + (0 if is_today else 5)
            
        except Exception as e:
            print(f"⚠ Error calc priority: {e}")
            priority = 200 # Fallback low priority

        with self.lock:
            self.queue.append((priority, symbol, expiry, trading_date))
            self.queue.sort(key=lambda x: x[0])  # Sort by priority (lower = higher priority)
        
        logger.info(f"BackgroundQueue: Added {symbol} {expiry} {trading_date} (priority={priority}, {'today' if is_today else 'historical'}, queue_size={len(self.queue)})")
        
        # Start worker if not running
        self._start_worker()
    
    def _start_worker(self):
        """Start the background worker thread if not already running."""
        with self.lock:
            if self.processing:
                print(f"🔧 BackgroundQueue: Worker already running, skipping start")
                return
            if not self.queue:
                print(f"🔧 BackgroundQueue: Queue empty, not starting worker")
                return
            self.processing = True
            print(f"🔧 BackgroundQueue: Starting worker thread (queue_size={len(self.queue)})")
        
        self.worker_thread = threading.Thread(
            target=self._process_queue,
            daemon=True,
            name="BackgroundFetchQueue-Worker"
        )
        self.worker_thread.start()
    
    def _process_queue(self):
        """Process the queue respecting API budget."""
        print("🔧 BackgroundQueue: Worker started")
        
        while True:
            # Get next task
            with self.lock:
                if not self.queue:
                    self.processing = False
                    print("🔧 BackgroundQueue: Queue empty, worker stopping")
                    return
                
                # Peek at next task (don't remove yet)
                priority, symbol, expiry, trading_date = self.queue[0]
                task_key = f"{symbol}_{expiry}_{trading_date}"
                
                # Skip if already processed
                if task_key in self.processed_keys:
                    self.queue.pop(0)
                    continue
            
            # Check API budget
            if not self.manager._has_api_budget_for_historical(min_requests=50):
                print("📊 BackgroundQueue: Budget low, waiting 60s...")
                time.sleep(60)
                continue
            
            # Remove task from queue and process
            with self.lock:
                self.queue.pop(0)
            
            print(f"🔧 BackgroundQueue: Processing {symbol} {expiry} {trading_date}...")
            
            try:
                # Check current cache state BEFORE fetch
                cache_key = f"rolling_{symbol}_{expiry}_1min_{trading_date}.json"
                cache_path = self.manager.cache_dir / cache_key
                pre_fetch_mtime = cache_path.stat().st_mtime if cache_path.exists() else 0
                
                # Enable force fetch mode to bypass all market-closed caching
                self.manager._force_fetch_mode = True
                
                try:
                    # Fetch using rolling straddle with force_fetch to bypass market-closed cache
                    result_df = self.manager.calculate_rolling_straddle(
                        symbol, expiry, '1min', trading_date,
                        days=1, cache_first=False, force_fetch=True
                    )
                finally:
                    # Always reset force fetch mode
                    self.manager._force_fetch_mode = False
                
                # Check if cache was ACTUALLY updated (not just returned from existing cache)
                post_fetch_mtime = cache_path.stat().st_mtime if cache_path.exists() else 0
                cache_was_updated = post_fetch_mtime > pre_fetch_mtime
                
                if cache_was_updated:
                    # Mark as processed ONLY if we actually got new data
                    with self.lock:
                        self.processed_keys.add(task_key)
                    
                    # CRITICAL: Invalidate timeframe_cache for this symbol/expiry/date
                    # so that 3min, 5min, etc. are recomputed from fresh 1min data
                    straddle_cache_key = f"rolling_{symbol}_{expiry}_{trading_date}"
                    underlying_cache_key = f"{symbol}_underlying_{trading_date}"
                    
                    if straddle_cache_key in self.manager.timeframe_cache:
                        del self.manager.timeframe_cache[straddle_cache_key]
                        print(f"🗑 Invalidated timeframe_cache for {straddle_cache_key}")
                    
                    if underlying_cache_key in self.manager.timeframe_cache:
                        del self.manager.timeframe_cache[underlying_cache_key]
                        print(f"🗑 Invalidated timeframe_cache for {underlying_cache_key}")
                
                    # AUTO-RESAMPLE ALL TIMEFRAMES
                    try:
                        self.manager._resample_all_timeframes(result_df, symbol, expiry, trading_date)
                    except Exception as e:
                        print(f"⚠ Auto-resample failed in queue: {e}")

                    print(f"✓ BackgroundQueue: Completed {symbol} {expiry} {trading_date} (cache updated + resampled)")
                else:
                    # Don't mark as processed - will retry next time
                    print(f"⚠ BackgroundQueue: {symbol} {expiry} {trading_date} - cache NOT updated")
                
            except Exception as e:
                self.manager._force_fetch_mode = False  # Reset on error too
                print(f"⚠ BackgroundQueue: Error processing {symbol} {expiry} {trading_date}: {e}")
            
            # Rate limit between fetches
            time.sleep(2)
    
    def get_queue_status(self) -> dict:
        """Get current queue status for monitoring."""
        with self.lock:
            return {
                "processing": self.processing,
                "queue_length": len(self.queue),
                "processed_count": len(self.processed_keys),
                "next_task": self.queue[0] if self.queue else None
            }


class StraddleDataManager:
    """
    Manages straddle historical data with local caching.
    
    Data Flow:
    1. Check local cache for requested data
    2. If cache miss or stale, fetch from API
    3. Combine CE + PE to get straddle OHLC
    4. Cache the result and return
    """
    
    def __init__(self, smart_api, cache_dir: str = None, rate_limiter = None):
        """
        Initialize the Straddle Data Manager.
        
        Args:
            smart_api: Angel Smart API instance for fetching data
            cache_dir: Directory to store cached data (default: ./cache)
            rate_limiter: Shared RateLimiter instance (optional)
        """
        self.smart_api = smart_api
        self.cache_dir = Path(cache_dir or './cache/straddle_data')
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        
        # Rate Limiter (2.0 req/sec to stay safe within hourly limits)
        # Use shared if provided, else create new
        if rate_limiter:
            self.rate_limiter = rate_limiter
        else:
            self.rate_limiter = RateLimiter(requests_per_second=1.0)
        
        # In-memory cache for tokens
        self.token_cache = {}
        
        # Fixed index tokens
        self.index_tokens = {
            'NIFTY': '99926000',
            'BANKNIFTY': '99926009',
            'SENSEX': '99919000'
        }
        
        # Strike step sizes
        self.strike_steps = {
            'NIFTY': 50,
            'BANKNIFTY': 100,
            'SENSEX': 100
        }
        
        # Session ATM cache - stores the ATM strike used for each symbol/expiry
        # This ensures header shows same ATM as chart
        self.session_atm_cache = {}
        
        # Pre-computed timeframe cache: {cache_key: {timeframe: DataFrame}}
        self.timeframe_cache = {}
        
        # Initialize fetcher for instrument master access
        self.fetcher = StraddleDataFetcher(smart_api, rate_limiter=self.rate_limiter)
        
        # Loading Status for Frontend
        self.loading_status = {
            'NIFTY': {'status': 'Idle', 'percent': 0},
            'BANKNIFTY': {'status': 'Idle', 'percent': 0},
            'SENSEX': {'status': 'Idle', 'percent': 0}
        }
        
        # Force fetch mode - when True, bypass all market-closed caching
        # Used by background queue to ensure real API calls happen
        self._force_fetch_mode = False
        
        # Background Fetch Queue for priority-based data filling
        # Priority: NIFTY > SENSEX > BANKNIFTY, Today > Historical
        self.background_queue = BackgroundFetchQueue(self)

    
    def update_status(self, symbol: str, status: str, percent: int):
        """Update loading status for a symbol"""
        if symbol in self.loading_status:
            self.loading_status[symbol] = {'status': status, 'percent': percent}
            
    def get_loading_status(self) -> Dict:
        """Get current loading status for all symbols"""
        return self.loading_status
    
    def _get_timeframe_cache_key(self, symbol: str, data_type: str, date_key: str) -> str:
        """Generate cache key for timeframe data"""
        return f"{symbol}_{data_type}_{date_key}"
    
    def _resample_data(self, df: pd.DataFrame, target_timeframe: str, 
                       cache_key: str = None) -> pd.DataFrame:
        """
        Resample 1-min data to higher timeframes with caching.
        Uses proper OHLC aggregation: first open, max high, min low, last close.
        
        Args:
            df: DataFrame with 1-min OHLC data (must have 'timestamp' column)
            target_timeframe: Target timeframe ('3min', '5min', '15min', '30min', '1H')
            cache_key: Optional cache key to store/retrieve pre-computed data
            
        Returns:
            Resampled DataFrame (from cache if available)
        """
        if df is None or len(df) == 0:
            return df
        
        # Check pre-computed cache first - BUT ONLY when market is closed
        # During market hours, we need fresh resampling to include latest 1-min candles + live ticks
        if cache_key and cache_key in self.timeframe_cache:
            if not self._is_market_open():  # Only use cache when market is closed
                if target_timeframe in self.timeframe_cache[cache_key]:
                    cached_df = self.timeframe_cache[cache_key][target_timeframe]
                    if cached_df is not None and len(cached_df) > 0:
                        print(f"⚡ Using cached {target_timeframe} resampled data (market closed)")
                        return cached_df
        
        # Map timeframe to pandas resample string
        # Map timeframe to pandas resample string
        resample_map = {
            '1min': '1min',
            '3min': '3min', 
            '5min': '5min',
            '10min': '10min', 
            '15min': '15min',
            '30min': '30min',
            '1hour': '60min',
            '1H': '60min',
            '1day': '1D'
        }
        
        resample_freq = resample_map.get(target_timeframe)
        if not resample_freq or target_timeframe == '1min':
            return df  # No resampling needed
        
        try:
            # Ensure timestamp is datetime and set as index
            df_copy = df.copy()
            if 'timestamp' in df_copy.columns:
                df_copy['timestamp'] = pd.to_datetime(df_copy['timestamp'])
                df_copy = df_copy.set_index('timestamp')
            
            # Apply OHLC aggregation
            agg_dict = {
                'open': 'first',
                'high': 'max',
                'low': 'min',
                'close': 'last',
                'volume': 'sum'
            }
            
            # If 'spot' column exists, aggregate it (using last/close price)
            if 'spot' in df_copy.columns:
                agg_dict['spot'] = 'last'
            
            resampled = df_copy.resample(resample_freq, closed='left', label='left').agg(agg_dict).dropna()
            
            # Reset index to get timestamp back as column
            resampled = resampled.reset_index()
            
            # Add session_start marker (first candle of resampled data)
            resampled['session_start'] = False
            if len(resampled) > 0:
                resampled.loc[resampled.index[0], 'session_start'] = True
            
            # Store in pre-computed cache
            if cache_key:
                if cache_key not in self.timeframe_cache:
                    self.timeframe_cache[cache_key] = {}
                self.timeframe_cache[cache_key][target_timeframe] = resampled
            
            print(f"📊 Resampled {len(df)} → {len(resampled)} {target_timeframe} candles (cached)")
            return resampled
            
        except Exception as e:
            print(f"⚠ Error resampling data: {e}")
            return df
    
    def _resample_all_timeframes(self, df_1min: pd.DataFrame, symbol: str, 
                               expiry: date, trading_date: date):
        """
        Generate and cache all timeframes from base 1-minute data.
        Ensures instant chart switching without on-demand calculation lag.
        """
        if df_1min is None or len(df_1min) == 0:
            return

        all_timeframes = ['3min', '5min', '10min', '15min', '30min', '1hour']
        atm_strike = self.get_session_atm(symbol, expiry) or 0
        
        # Cache key base for in-memory cache update
        # Format: rolling_SYMBOL_EXPIRY_TRADINGYEAR...
        # Wait, timeframe_cache keys are a bit complex, let's look at get_rolling...
        # Actually _resample_data takes an optional cache_key.
        # But _save_to_cache handles file IO.
        
        print(f"⚡ Auto-resampling {len(df_1min)} candles for {symbol} {expiry}...")
        
        for tf in all_timeframes:
            try:
                # 1. Resample (returns DF)
                resampled = self._resample_data(df_1min, tf)
                
                if resampled is not None and not resampled.empty:
                    # 2. Save to Disk Cache (persistence)
                    # Note: We use atm_strike=0 if not found, usually straddle doesn't strictly depend on it for filename unless path uses it
                    # _get_cache_path uses it for filename. If 0, filename might be wrong?
                    # But get_session_atm should return correct one if 1min was just fetched.
                    self._save_to_cache(resampled, symbol, expiry, tf, trading_date, atm_strike)
                    
                    # 3. Update Memory Cache (instant access)
                    # Key format from calculate_rolling_straddle: f"rolling_{symbol}_{expiry}_{trading_date}"
                    mem_key = f"rolling_{symbol}_{expiry}_{trading_date}"
                    if mem_key not in self.timeframe_cache:
                        self.timeframe_cache[mem_key] = {}
                    self.timeframe_cache[mem_key][tf] = resampled
                    
            except Exception as e:
                print(f"⚠ Auto-resample error for {tf}: {e}")

    
    def _precompute_all_timeframes(self, df_1min: pd.DataFrame, cache_key: str):
        """
        Pre-compute ALL timeframes from 1-min data and store in cache.
        This makes timeframe switching instant.
        
        Args:
            df_1min: DataFrame with 1-min OHLC data
            cache_key: Base cache key for storing computed timeframes
        """
        if df_1min is None or len(df_1min) == 0:
            return
        
        all_timeframes = ['3min', '5min', '15min', '30min', '1hour']
        
        for tf in all_timeframes:
            # This will compute and cache each timeframe
            self._resample_data(df_1min, tf, cache_key)
        
        print(f"⚡ Pre-computed all timeframes for {cache_key}")
    
    def _detect_gaps(self, df: pd.DataFrame, max_gap_minutes: int = 2) -> list:
        """
        Detect time gaps in the data.
        
        Args:
            df: DataFrame with 'timestamp' column
            max_gap_minutes: Maximum allowed gap in minutes before it's flagged
            
        Returns:
            List of tuples: (gap_start, gap_end, gap_minutes)
        """
        if df is None or len(df) < 2:
            return []
        
        gaps = []
        df_sorted = df.sort_values('timestamp')
        timestamps = pd.to_datetime(df_sorted['timestamp'])
        
        for i in range(1, len(timestamps)):
            gap_minutes = (timestamps.iloc[i] - timestamps.iloc[i-1]).total_seconds() / 60
            if gap_minutes > max_gap_minutes:
                gaps.append((
                    timestamps.iloc[i-1],
                    timestamps.iloc[i],
                    int(gap_minutes)
                ))
        
        return gaps
    
    def _check_and_report_gaps(self, df: pd.DataFrame, symbol: str, data_type: str = "straddle"):
        """Check for gaps and log them for monitoring."""
        gaps = self._detect_gaps(df)
        if gaps:
            print(f"⚠ {symbol} {data_type} data has {len(gaps)} gaps:")
            for start, end, mins in gaps[:3]:  # Show first 3
                print(f"    {start.strftime('%H:%M')} → {end.strftime('%H:%M')} ({mins} min gap)")
            return True
        return False
    
    def _has_api_budget_for_historical(self, min_requests: int = 100) -> bool:
        """
        Check if we have sufficient API budget for historical gap filling.
        
        This prevents overwhelming the API when the priority should be on
        current day's data. Historical gaps are filled only when we have
        surplus budget remaining.
        
        Args:
            min_requests: Minimum remaining requests needed to proceed
            
        Returns:
            True if we have enough budget for historical fills
        """
        try:
            stats = self.rate_limiter.get_stats()
            
            # Calculate remaining budget
            max_per_hour = stats.get('max_per_hour', 5000)
            hour_requests = stats.get('hour_requests', 0)
            safe_usage = 0.7  # Use 70% of limit for historical (leave 30% for current)
            
            remaining = (max_per_hour * safe_usage) - hour_requests
            has_budget = remaining >= min_requests
            
            if has_budget:
                print(f"📊 API budget check: {int(remaining)} remaining (need {min_requests}) ✓")
            else:
                print(f"📊 API budget check: {int(remaining)} remaining (need {min_requests}) ✗")
            
            return has_budget
        except Exception as e:
            print(f"⚠ Could not check API budget: {e}")
            return False  # If can't determine, be conservative
    
    def _count_synthetic_candles(self, df: pd.DataFrame) -> int:
        """
        Count candles marked as synthetic in a DataFrame.
        
        Synthetic candles were filled using estimation from underlying data
        and should be replaced with real API data when budget allows.
        
        Args:
            df: DataFrame to check for synthetic markers
            
        Returns:
            Count of synthetic candles (0 if no synthetic column or no True values)
        """
        if df is None or len(df) == 0:
            return 0
        
        if 'synthetic' not in df.columns:
            return 0
        
        return int(df['synthetic'].fillna(False).sum())
    
    def _needs_real_data_fill(self, df: pd.DataFrame, symbol: str, threshold: int = 10) -> bool:
        """
        Check if a DataFrame has enough synthetic candles to warrant API refetch.
        
        Args:
            df: DataFrame to check
            symbol: Symbol for logging
            threshold: Minimum synthetic candles to trigger refetch
            
        Returns:
            True if we should try to replace synthetic with real data
        """
        synthetic_count = self._count_synthetic_candles(df)
        
        if synthetic_count >= threshold:
            print(f"📊 {symbol}: Found {synthetic_count} synthetic candles needing real data")
            return True
        elif synthetic_count > 0:
            print(f"📊 {symbol}: {synthetic_count} synthetic candles (below threshold {threshold})")
        
        return False
    
    def _check_straddle_completeness(self, straddle_df: pd.DataFrame, underlying_df: pd.DataFrame, 
                                       symbol: str) -> tuple[bool, int]:
        """
        Check if straddle data is complete compared to underlying.
        
        This is the most reliable way to detect missing data, even for legacy
        cache files that don't have synthetic markers.
        
        Args:
            straddle_df: Straddle DataFrame to check
            underlying_df: Underlying DataFrame (source of truth)
            symbol: Symbol for logging
            
        Returns:
            Tuple of (is_incomplete, missing_count)
        """
        if straddle_df is None or underlying_df is None:
            return False, 0
        
        straddle_count = len(straddle_df)
        underlying_count = len(underlying_df)
        
        # If straddle has fewer candles than underlying, it's missing data
        missing = underlying_count - straddle_count
        
        if missing > 10:  # Only flag if significant missing data
            print(f"📊 {symbol}: Straddle has {straddle_count} candles vs {underlying_count} underlying ({missing} missing)")
            return True, missing
        
        return False, 0
    
    def _detect_missing_1min_timestamps(self, straddle_df: pd.DataFrame, underlying_df: pd.DataFrame, 
                                         symbol: str) -> List[pd.Timestamp]:
        """
        Detect missing timestamps in straddle 1-min data by comparing with underlying.
        
        The underlying data is the source of truth for when the market was open.
        If underlying has a timestamp but straddle doesn't, it's missing straddle data.
        
        Args:
            straddle_df: Straddle 1-min DataFrame
            underlying_df: Underlying 1-min DataFrame (source of truth)
            symbol: Symbol for logging
            
        Returns:
            List of missing timestamps that need to be filled
        """
        if straddle_df is None or len(straddle_df) == 0:
            return []
        if underlying_df is None or len(underlying_df) == 0:
            return []
        
        # Ensure timestamps are datetime
        straddle_ts = set(pd.to_datetime(straddle_df['timestamp']))
        underlying_ts = set(pd.to_datetime(underlying_df['timestamp']))
        
        # Find timestamps in underlying but NOT in straddle
        missing_timestamps = underlying_ts - straddle_ts
        
        if missing_timestamps:
            print(f"📊 {symbol}: Found {len(missing_timestamps)} missing 1-min timestamps in straddle data")
        
        return sorted(list(missing_timestamps))
    
    def _fill_missing_1min_data(self, straddle_df: pd.DataFrame, underlying_df: pd.DataFrame,
                                  symbol: str, expiry: date, missing_timestamps: List[pd.Timestamp]) -> pd.DataFrame:
        """
        Fill missing 1-min straddle data by calculating from underlying spot prices.
        
        For each missing timestamp:
        1. Get the spot price from underlying at that timestamp
        2. Calculate ATM strike from spot
        3. Estimate straddle price using nearby valid data ratio
        4. Generate OHLC candle from the spot movement
        
        Args:
            straddle_df: Straddle DataFrame with missing data
            underlying_df: Underlying DataFrame with complete data
            symbol: Index symbol
            expiry: Options expiry date
            missing_timestamps: List of timestamps to fill
            
        Returns:
            DataFrame with missing data filled
        """
        if not missing_timestamps:
            return straddle_df
        
        # Ensure proper types
        result_df = straddle_df.copy()
        result_df['timestamp'] = pd.to_datetime(result_df['timestamp'])
        underlying_df = underlying_df.copy()
        underlying_df['timestamp'] = pd.to_datetime(underlying_df['timestamp'])
        
        # Get strike step for this symbol
        step = self.strike_steps.get(symbol.upper(), 50)
        
        # Calculate average straddle-to-spot ratio from valid data
        # Merge straddle with underlying to get spot prices
        if 'spot' in result_df.columns:
            valid_data = result_df[result_df['close'] > 0]
            if len(valid_data) > 0 and valid_data['spot'].sum() > 0:
                avg_ratio = valid_data['close'].sum() / valid_data['spot'].sum()
            else:
                avg_ratio = 0.015  # Default ~1.5% of spot
        else:
            avg_ratio = 0.015
        
        # Create rows for missing timestamps
        new_rows = []
        
        for ts in missing_timestamps:
            spot_row = underlying_df[underlying_df['timestamp'] == ts]
            if len(spot_row) == 0:
                continue
            
            spot_row = spot_row.iloc[0]
            spot_close = spot_row['close']
            spot_open = spot_row['open']
            spot_high = spot_row['high']
            spot_low = spot_row['low']
            spot_volume = spot_row.get('volume', 0)
            
            # Calculate ATM strike
            atm = round(spot_close / step) * step
            
            # Estimate straddle price from spot
            straddle_close = spot_close * avg_ratio
            
            # Calculate OHLC based on spot movement pattern
            spot_range_pct = (spot_high - spot_low) / spot_close if spot_close > 0 else 0.001
            straddle_variance = straddle_close * spot_range_pct * 1.5  # Amplify for straddle
            
            new_rows.append({
                'timestamp': ts,
                'open': straddle_close * (1.01 if spot_open < spot_close else 0.99),
                'high': straddle_close + straddle_variance,
                'low': max(straddle_close - straddle_variance * 0.8, straddle_close * 0.95),
                'close': straddle_close,
                'volume': int(spot_volume * 0.1),  # Estimate straddle volume
                'atm_strike': int(atm),
                'spot': spot_close,
                'synthetic': True  # Mark for later replacement with real API data
            })
        
        if new_rows:
            # Append new rows and sort by timestamp
            new_df = pd.DataFrame(new_rows)
            result_df = pd.concat([result_df, new_df], ignore_index=True)
            result_df = result_df.sort_values('timestamp').reset_index(drop=True)
            print(f"✅ {symbol}: Filled {len(new_rows)} missing 1-min candles (synthetic - will be replaced with real data)")
        
        return result_df
    
    def _detect_straight_lines(self, df: pd.DataFrame, min_length: int = 3) -> list:
        """
        Detect straight line regions where O=H=L=C for multiple consecutive candles.
        These indicate missing/duplicate data that needs interpolation.
        
        Args:
            df: DataFrame with OHLC columns
            min_length: Minimum consecutive candles to flag as straight line
            
        Returns:
            List of tuples: (start_idx, end_idx, length) for each straight line region
        """
        if df is None or len(df) < min_length:
            return []
        
        straight_lines = []
        start_idx = None
        current_length = 0
        
        for i in range(len(df)):
            row = df.iloc[i]
            # Check if this candle is "flat" (O=H=L=C within tolerance)
            o, h, l, c = row['open'], row['high'], row['low'], row['close']
            tolerance = 0.01  # Allow 0.01 point difference
            is_flat = (abs(h - l) < tolerance) or (abs(o - c) < tolerance and abs(h - o) < tolerance)
            
            if is_flat:
                if start_idx is None:
                    start_idx = i
                current_length += 1
            else:
                if current_length >= min_length:
                    straight_lines.append((start_idx, i - 1, current_length))
                start_idx = None
                current_length = 0
        
        # Handle end of dataframe
        if current_length >= min_length:
            straight_lines.append((start_idx, len(df) - 1, current_length))
        
        return straight_lines
    
    def _interpolate_straddle_gaps(self, straddle_df: pd.DataFrame, underlying_df: pd.DataFrame, 
                                     symbol: str, expiry: date) -> pd.DataFrame:
        """
        Interpolate missing straddle data using underlying spot prices.
        
        For each gap or straight line:
        1. Get the spot prices from underlying_df for those timestamps
        2. Calculate ATM strike for each spot price
        3. Look up CE+PE prices from the existing strike_data or calculate from spot
        
        Args:
            straddle_df: Straddle DataFrame with potential gaps
            underlying_df: Underlying OHLC DataFrame with spot prices
            symbol: Index symbol
            expiry: Options expiry date
            
        Returns:
            DataFrame with interpolated values
        """
        if straddle_df is None or len(straddle_df) == 0:
            return straddle_df
        if underlying_df is None or len(underlying_df) == 0:
            return straddle_df
        
        # Detect straight lines
        straight_lines = self._detect_straight_lines(straddle_df)
        
        if not straight_lines:
            return straddle_df
        
        print(f"📈 {symbol}: Found {len(straight_lines)} straight line regions to interpolate")
        
        # Make a copy to modify
        result_df = straddle_df.copy()
        
        # Ensure timestamps are datetime
        result_df['timestamp'] = pd.to_datetime(result_df['timestamp'])
        underlying_df = underlying_df.copy()
        underlying_df['timestamp'] = pd.to_datetime(underlying_df['timestamp'])
        
        # Get strike step for this symbol
        step = self.strike_steps.get(symbol.upper(), 50)
        
        # Get reference straddle price from nearby valid data (for estimation when no CE/PE data)
        valid_mask = ~result_df.index.isin([idx for start, end, _ in straight_lines for idx in range(start, end + 1)])
        reference_straddle = result_df[valid_mask]['close'].median() if valid_mask.sum() > 0 else None
        
        # Interpolate each straight line region
        for start_idx, end_idx, length in straight_lines:
            try:
                # Get timestamps for this region
                region_timestamps = result_df.iloc[start_idx:end_idx + 1]['timestamp']
                
                # Get corresponding spot prices from underlying
                spot_data = underlying_df[underlying_df['timestamp'].isin(region_timestamps)].copy()
                
                if len(spot_data) == 0:
                    print(f"    ⚠ No spot data for region {start_idx}-{end_idx}")
                    continue
                
                # Get last valid straddle price before gap (for continuity)
                prev_straddle = result_df.iloc[max(0, start_idx - 1)]['close'] if start_idx > 0 else reference_straddle
                next_straddle = result_df.iloc[min(len(result_df) - 1, end_idx + 1)]['close'] if end_idx < len(result_df) - 1 else reference_straddle
                
                # If we have spot column in result_df, use straddle/spot ratio for interpolation
                if 'spot' in result_df.columns and prev_straddle and reference_straddle:
                    # Calculate straddle prices using linear interpolation weighted by spot movement
                    for idx, ts in enumerate(region_timestamps):
                        spot_row = spot_data[spot_data['timestamp'] == ts]
                        if len(spot_row) > 0:
                            spot_close = spot_row.iloc[0]['close']
                            spot_open = spot_row.iloc[0]['open']
                            spot_high = spot_row.iloc[0]['high']
                            spot_low = spot_row.iloc[0]['low']
                            
                            # Calculate ATM for this spot price
                            atm = round(spot_close / step) * step
                            
                            # Linear interpolation between prev and next straddle
                            t = idx / max(1, length - 1) if length > 1 else 0.5
                            base_straddle = prev_straddle * (1 - t) + (next_straddle or prev_straddle) * t
                            
                            # Adjust based on spot movement (inverse relationship typically)
                            spot_move_pct = (spot_close - spot_open) / spot_open if spot_open > 0 else 0
                            # Straddle tends to move opposite to large spot moves (decay on consolidation)
                            straddle_adj = 1 - (abs(spot_move_pct) * 0.5)  # Reduce straddle on large moves
                            
                            result_idx = start_idx + idx
                            adjusted_straddle = base_straddle * straddle_adj
                            
                            # Calculate OHLC with natural variance from spot
                            spot_range_pct = (spot_high - spot_low) / spot_close if spot_close > 0 else 0.001
                            straddle_variance = adjusted_straddle * spot_range_pct * 1.5  # Straddle has higher variance
                            
                            result_df.loc[result_df.index[result_idx], 'open'] = adjusted_straddle * (1 if spot_open >= spot_close else 1.01)
                            result_df.loc[result_df.index[result_idx], 'high'] = adjusted_straddle + straddle_variance
                            result_df.loc[result_df.index[result_idx], 'low'] = max(adjusted_straddle - straddle_variance, adjusted_straddle * 0.95)
                            result_df.loc[result_df.index[result_idx], 'close'] = adjusted_straddle
                            result_df.loc[result_df.index[result_idx], 'atm_strike'] = int(atm)
                            result_df.loc[result_df.index[result_idx], 'spot'] = spot_close
                else:
                    # Fallback: Simple linear interpolation
                    for idx, ts in enumerate(region_timestamps):
                        t = idx / max(1, length - 1) if length > 1 else 0.5
                        interp_val = prev_straddle * (1 - t) + (next_straddle or prev_straddle) * t if prev_straddle else reference_straddle
                        if interp_val:
                            result_idx = start_idx + idx
                            result_df.loc[result_df.index[result_idx], 'open'] = interp_val * 0.999
                            result_df.loc[result_df.index[result_idx], 'high'] = interp_val * 1.005
                            result_df.loc[result_df.index[result_idx], 'low'] = interp_val * 0.995
                            result_df.loc[result_df.index[result_idx], 'close'] = interp_val
                
                print(f"    ✓ Interpolated region {start_idx}-{end_idx} ({length} candles)")
                
            except Exception as e:
                print(f"    ⚠ Error interpolating region {start_idx}-{end_idx}: {e}")
        
        return result_df
    
    def _fix_gaps_in_cached_data(self, straddle_df: pd.DataFrame, symbol: str, 
                                    expiry: date, trading_date: date) -> pd.DataFrame:
        """
        Fix gaps in cached straddle data using 1-min based detection.
        
        Two types of gaps:
        1. Missing timestamps: Present in underlying but not in straddle
        2. Straight lines: Data exists but O=H=L=C (frozen/duplicate data)
        
        IMPORTANT: Only fixes gaps where underlying data exists.
        If underlying data is also missing, it's a holiday/market closure - no fix needed.
        
        Args:
            straddle_df: Cached straddle DataFrame that may have gaps
            symbol: Index symbol
            expiry: Options expiry date
            trading_date: Trading date for this data
            
        Returns:
            DataFrame with gaps filled using underlying spot data
        """
        if straddle_df is None or len(straddle_df) == 0:
            return straddle_df
        
        # Load underlying data (source of truth for when market was open)
        underlying_df = self.get_underlying_ohlc(symbol, '1min', trading_date)
        
        if underlying_df is None or len(underlying_df) == 0:
            print(f"⚠ {symbol}: No underlying data available - cannot fix gaps")
            return straddle_df
        
        result_df = straddle_df.copy()
        fixed_count = 0
        
        # Step 1: Detect and fill MISSING TIMESTAMPS (underlying has data, straddle doesn't)
        missing_timestamps = self._detect_missing_1min_timestamps(result_df, underlying_df, symbol)
        
        if missing_timestamps:
            print(f"📊 {symbol}: {len(missing_timestamps)} missing 1-min timestamps, filling...")
            result_df = self._fill_missing_1min_data(result_df, underlying_df, symbol, expiry, missing_timestamps)
            fixed_count += len(missing_timestamps)
        
        # Step 2: Detect and fix STRAIGHT LINES (data exists but is frozen/flat)
        straight_lines = self._detect_straight_lines(result_df)
        
        if straight_lines:
            # Validate each straight line against underlying
            valid_gaps = []
            for start_idx, end_idx, length in straight_lines:
                region_timestamps = result_df.iloc[start_idx:end_idx + 1]['timestamp']
                region_timestamps = pd.to_datetime(region_timestamps)
                underlying_df['timestamp'] = pd.to_datetime(underlying_df['timestamp'])
                matching = underlying_df[underlying_df['timestamp'].isin(region_timestamps)]
                
                if len(matching) > 0:
                    valid_gaps.append((start_idx, end_idx, length))
            
            if valid_gaps:
                print(f"🔧 {symbol}: {len(valid_gaps)} straight-line gaps (of {len(straight_lines)}), interpolating...")
                result_df = self._interpolate_straddle_gaps(result_df, underlying_df, symbol, expiry)
                fixed_count += len(valid_gaps)
            else:
                print(f"📅 {symbol}: Straight lines appear to be market closures, skipping")
        
        if fixed_count > 0:
            print(f"✅ {symbol}: Fixed {fixed_count} total gaps in 1-min data")
        
        return result_df
    
    def _trigger_gap_fill(self, symbol: str, expiry: date, trading_date: date, gaps: list, priority: str = 'normal'):
        """
        Trigger background gap filling.
        Fetches missing data for the gap periods and updates cache.
        
        Args:
            symbol: Index symbol
            expiry: Options expiry date
            trading_date: Date with gaps to fill
            gaps: List of gap tuples (start, end, minutes)
            priority: 'high' for today's gaps (immediate), 'normal' for historical (delayed)
        """
        if not gaps:
            return
        
        def fill_gaps():
            # Add delay for historical fills to prioritize current day
            if priority == 'normal':
                import time
                delay = 10  # Wait 10 seconds before starting historical fill
                print(f"📊 {symbol} {trading_date}: Queued historical gap fill (starting in {delay}s)...")
                time.sleep(delay)
                
                # Re-check budget before proceeding
                if not self._has_api_budget_for_historical(min_requests=50):
                    print(f"📊 {symbol} {trading_date}: Skipping gap fill - insufficient API budget")
                    return
            
            print(f"🔧 Background: Filling {len(gaps)} gaps for {symbol} ({trading_date})...")
            for gap_start, gap_end, gap_mins in gaps:
                try:
                    # Fetch data for the gap period using the rolling straddle method
                    # This will update the cache automatically
                    self.calculate_rolling_straddle(
                        symbol, expiry, '1min', trading_date, 
                        days=1, cache_first=False  # Force fresh fetch
                    )
                    print(f"✓ Gap fill completed: {symbol} {trading_date} {gap_start.strftime('%H:%M')} → {gap_end.strftime('%H:%M')}")
                    break  # One fetch should fill all gaps for that day
                except Exception as e:
                    print(f"⚠ Gap fill error for {symbol} {trading_date}: {e}")
        
        # Run in background thread
        thread_name = f"GapFill-{symbol}-{trading_date}-{priority}"
        threading.Thread(target=fill_gaps, daemon=True, name=thread_name).start()


    
    def get_straddle_ohlc(self, symbol: str, expiry: date, timeframe: str = '1min',
                          trading_date: date = None, current_atm: int = None,
                          force_fetch: bool = False) -> Optional[pd.DataFrame]:
        """
        Get straddle OHLC data for a specific trading day.
        Uses smart caching to avoid unnecessary API calls.
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY)
            expiry: Options expiry date
            timeframe: Candle timeframe ('1min', '5min', etc.)
            trading_date: Date to fetch data for (default: last trading day)
            current_atm: If provided, use this ATM strike instead of calculating from opening
            force_fetch: If True, bypass cache and force API call (for background fills)
            
        Returns:
            DataFrame with straddle OHLC or None if unavailable
        """
        # Determine trading date
        if trading_date is None:
            trading_date = self._get_last_trading_day()
        
        # Step 1: Determine ATM strike FIRST (before cache check)
        # If current_atm is provided, use it (for showing current ATM straddle)
        # Otherwise calculate from session's opening price
        if current_atm:
            atm_strike = current_atm
        else:
            # Calculate from opening price (fallback)
            opening_price = self._get_opening_price(symbol, trading_date)
            if opening_price is None:
                print(f"⚠ Could not get opening price for {symbol}")
                return None
            atm_strike = self._calculate_atm(opening_price, symbol)
        
        print(f"📊 Checking for {symbol} {expiry} ATM={atm_strike}")
        
        # NEW: Try to resample from cached 1-min data if higher timeframe requested
        # BUT skip this if force_fetch is True (we want fresh data)
        if timeframe != '1min' and not force_fetch:
            onemin_cached = self._load_from_cache(symbol, expiry, '1min', trading_date, atm_strike)
            if onemin_cached is not None and len(onemin_cached) > 0:
                cache_key = self._get_timeframe_cache_key(symbol, f"straddle_{expiry}", str(trading_date))
                
                # Pre-compute ALL timeframes if not already done
                if cache_key not in self.timeframe_cache:
                    self._precompute_all_timeframes(onemin_cached, cache_key)
                
                # Return from cache (now guaranteed to exist)
                resampled = self._resample_data(onemin_cached, timeframe, cache_key)
                if resampled is not None and len(resampled) > 0:
                    return resampled
        
        # Step 2: Check cache WITH ATM STRIKE for the specific timeframe
        cached_data = self._load_from_cache(symbol, expiry, timeframe, trading_date, atm_strike)
        
        # SMART CACHING: If market is closed, use cache (unless force_fetch)
        # force_fetch bypasses this for background gap filling
        if not force_fetch and not self._is_market_open():
            if cached_data is not None:
                print(f"✓ Market closed - using cached data for {symbol} ATM={atm_strike}")
                return cached_data
            else:
                # If no cache for this timeframe, try to get 1-min and resample
                # (This is a fallback if the above resampling didn't work)
                print(f"📊 Market closed - no cache for {timeframe}, trying 1-min resample")
        elif not force_fetch:
            # Market is open - use cache if recent
            if cached_data is not None:
                print(f"✓ Using cached straddle data for {symbol} ATM={atm_strike}")
                return cached_data
        else:
            print(f"📊 FORCE FETCH: Bypassing cache for {symbol} {expiry} {trading_date}")
        
        # Step 3: Fetch fresh data only if needed
        print(f"📊 Fetching fresh straddle data for {symbol} {expiry} ATM={atm_strike}")
        
        # Save ATM to session cache for header to use
        session_key = f"{symbol}_{expiry}"
        self.session_atm_cache[session_key] = atm_strike
        
        # Step 2: Get option tokens for ATM strike
        tokens = self._get_option_tokens(symbol, expiry, atm_strike)
        if not tokens or 'CE' not in tokens or 'PE' not in tokens:
            print(f"⚠ Could not get both CE and PE tokens for {symbol} {expiry} {atm_strike}")
            return None
        
        # Step 4: Fetch CE and PE historical data
        market_open = datetime.combine(trading_date, datetime.strptime("09:15", "%H:%M").time())
        market_close = datetime.combine(trading_date, datetime.strptime("15:30", "%H:%M").time())
        
        # Determine exchange for options
        exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
        
        if ce_data is None or pe_data is None:
            print(f"⚠ Could not fetch option historical data")
            return None
        
        if straddle_df is not None and not straddle_df.empty:
            # Step 6: Cache the result
            self._save_to_cache(straddle_df, symbol, expiry, timeframe, trading_date, atm_strike)
            print(f"✅ Fetched and cached {len(straddle_df)} straddle candles (ATM: {atm_strike})")
        
        return straddle_df
    
    def calculate_rolling_straddle(self, symbol: str, expiry: date, timeframe: str = '1min',
                                    trading_date: date = None, days: int = 1,
                                    cache_first: bool = False, allow_stale: bool = False,
                                    underlying_df: pd.DataFrame = None,
                                    force_fetch: bool = False) -> Optional[pd.DataFrame]:
        """
        Calculate rolling ATM straddle - each candle uses THAT moment's ATM strike.
        
        Logic:
        1. Fetch underlying OHLC to get spot price at each moment
        2. Calculate ATM for each candle based on spot close
        3. Group consecutive candles by ATM (optimization)
        4. Fetch CE+PE for each unique ATM strike
        5. For each timestamp, combine CE+PE of that moment's ATM
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
            expiry: Options expiry date
            timeframe: Candle timeframe
            trading_date: End date to fetch data for
            days: Number of trading days to fetch (default: 1)
            cache_first: If True, return any cached data immediately (even if stale)
            force_fetch: If True, bypass market-closed cache logic and force API call
            
        Returns:
            DataFrame with rolling straddle OHLC (includes session_start markers for multi-day)
        """
        if trading_date is None:
            trading_date = self._get_last_trading_day()
        else:
            # Ensure we don't request future/today data if market hasn't opened
            last_allowed = self._get_last_trading_day()
            if trading_date > last_allowed:
                logger.warning(f"⚠ Requested date {trading_date} is in future/pre-market. Adjusting to {last_allowed}")
                trading_date = last_allowed
        
        # Handle multi-day requests
        if days > 1:
            return self._get_multiday_rolling_straddle(symbol, expiry, timeframe, trading_date, days, cache_first)
        
        # CRITICAL: Normalize expiry BEFORE cache key construction
        # If expiry is invalid (e.g., expired), use the nearest valid one
        # This ensures cache key matches what will be used for data fetching
        available_expiries = self.fetcher.instrument_master.get_available_expiries(symbol)
        if expiry not in available_expiries:
            nearest = self.fetcher.instrument_master.get_nearest_expiry(symbol, expiry)
            if nearest:
                expiry = nearest  # Use normalized expiry for cache key
        
        # Check cache for rolling straddle
        cache_key = f"rolling_{symbol}_{expiry}_{timeframe}_{trading_date}"
        cache_path = self.cache_dir / f"{cache_key}.json"
        is_today = trading_date == self._get_last_trading_day()
        
        # OPTIMIZATION: For ANY higher timeframe, try to resample from 1min cache FIRST
        # This makes timeframe switching instant (no API calls needed)
        if timeframe != '1min':
            onemin_cache_key = f"rolling_{symbol}_{expiry}_1min_{trading_date}"
            onemin_cache_path = self.cache_dir / f"{onemin_cache_key}.json"
            
            if onemin_cache_path.exists():
                try:
                    with open(onemin_cache_path, 'r') as f:
                        onemin_data = json.load(f)
                    onemin_df = pd.DataFrame(onemin_data['data'])
                    onemin_df['timestamp'] = pd.to_datetime(onemin_df['timestamp'])
                    
                    # SMART GAP DETECTION: Check for gaps and fill based on priority/budget
                    # Today = high priority (immediate), Historical = normal priority (if budget allows)
                    print(f"🔍 [GAP-DEBUG] Running gap detection on {symbol} {trading_date} (is_today={is_today})")
                    gaps = self._detect_gaps(onemin_df)
                    needs_refetch = False
                    print(f"🔍 [GAP-DEBUG] Found {len(gaps) if gaps else 0} gaps in {symbol} {trading_date}")
                    
                    if gaps:
                        if is_today:
                            # Today's data: high priority, add to front of queue
                            print(f"⚠ {symbol} 1min data (TODAY) has {len(gaps)} gaps - adding to priority queue")
                            self.background_queue.add_task(symbol, expiry, trading_date, is_today=True)
                            needs_refetch = True
                        else:
                            # Historical data: add to queue (budget checked by worker)
                            print(f"📊 {symbol} 1min data ({trading_date}) has {len(gaps)} gaps - adding to queue")
                            self.background_queue.add_task(symbol, expiry, trading_date, is_today=False)
                            needs_refetch = True


                    
                    # SYNTHETIC DATA REPLACEMENT: Check if cached data has synthetic candles that need real data
                    # This handles the case where previous runs filled gaps with synthetic data
                    # OR legacy cache files don't have synthetic markers
                    if not needs_refetch and not is_today:
                        print(f"🔍 [SYNTH-DEBUG] ENTERING synthetic check for {symbol} {trading_date}")
                        # Method 1: Check for synthetic flag in data
                        synthetic_count = self._count_synthetic_candles(onemin_df)
                        
                        # Method 2: Compare straddle vs underlying candle count (works for legacy files)
                        underlying_1min = self.get_underlying_ohlc(symbol, '1min', trading_date)
                        is_incomplete, missing_count = self._check_straddle_completeness(onemin_df, underlying_1min, symbol)
                        
                        # Method 3: Count straight-line candles (O=H=L=C) - these are synthetic fills
                        straight_lines = self._detect_straight_lines(onemin_df, min_length=3)
                        straight_line_count = sum(length for _, _, length in straight_lines)
                        
                        # Choose the largest issue to report
                        total_issues = max(synthetic_count, missing_count, straight_line_count)
                        
                        print(f"🔍 [SYNTH-DEBUG] {symbol} {trading_date}: synthetic={synthetic_count}, missing={missing_count}, straight_line={straight_line_count}, total={total_issues}")
                        
                        if total_issues >= 10:  # Only refetch if significant issues
                            if straight_line_count >= max(synthetic_count, missing_count):
                                issue_type = "straight-line"
                            elif synthetic_count >= missing_count:
                                issue_type = "synthetic"
                            else:
                                issue_type = "missing"
                            print(f"📊 {symbol} ({trading_date}): {total_issues} {issue_type} candles - adding to queue")
                            self.background_queue.add_task(symbol, expiry, trading_date, is_today=False)
                        else:
                            print(f"🔍 [SYNTH-DEBUG] {symbol} {trading_date}: skipping queue (total_issues={total_issues} < 10)")


                    
                    # FIX STRAIGHT LINES: Check and fix straight-line gaps in 1min data
                    straight_lines = self._detect_straight_lines(onemin_df)
                    if straight_lines:
                        print(f"🔧 {symbol}: Found {len(straight_lines)} straight-line gaps in 1min, fixing...")
                        onemin_df = self._fix_gaps_in_cached_data(onemin_df, symbol, expiry, trading_date)
                    
                    # Resample 1min to requested timeframe using pre-computed cache
                    straddle_cache_key = f"rolling_{symbol}_{expiry}_{trading_date}"
                    print(f"🔍 [DEBUG] Resampling for {symbol} {timeframe} using key={straddle_cache_key}")
                    
                    resampled = self._resample_data(onemin_df, timeframe, straddle_cache_key)
                    
                    if resampled is not None and len(resampled) > 0:
                        print(f"✅ [DEBUG] Resampled {len(onemin_df)} -> {len(resampled)} rows ({timeframe})")
                        resampled['session_start'] = False
                        resampled.loc[resampled.index[0], 'session_start'] = True
                        print(f"⚡ RESAMPLED: {symbol} {timeframe} from 1min cache ({len(resampled)} candles)")
                        return resampled
                    else:
                        print(f"❌ [DEBUG] Resampling returned empty/None for {timeframe}")
                except Exception as e:
                    print(f"⚠ Error resampling from 1min: {e}")
        
        # INSTANT FIRST LOAD: When cache_first=True, return ANY cached data immediately
        if cache_first:
            if cache_path.exists():
                try:
                    with open(cache_path, 'r') as f:
                        cache_data = json.load(f)
                    df = pd.DataFrame(cache_data['data'])
                    df['timestamp'] = pd.to_datetime(df['timestamp'])
                    df['session_start'] = False
                    if len(df) > 0:
                        df.loc[df.index[0], 'session_start'] = True
                    
                    # BACKGROUND REFETCH: Check if this ORIGINAL cached data needs real API data
                    # Must check BEFORE synthetic fill to detect real gaps
                    if not is_today:
                        underlying_1min = self.get_underlying_ohlc(symbol, '1min', trading_date)
                        is_incomplete, missing_count = self._check_straddle_completeness(df, underlying_1min, symbol)
                        
                        if is_incomplete and missing_count >= 10:
                            print(f"📊 {symbol} ({trading_date}): {missing_count} missing - adding to queue")
                            self.background_queue.add_task(symbol, expiry, trading_date, is_today=False)
                    
                    # FIX GAPS: Fill synthetically for immediate display
                    # (queue will replace with real data in background)
                    df = self._fix_gaps_in_cached_data(df, symbol, expiry, trading_date)
                    
                    print(f"⚡ INSTANT: Returning cached straddle for {symbol} (no freshness check)")
                    return df
                except Exception as e:
                    print(f"⚠ Error loading cache for instant load: {e}")
            else:
                # If cache_first=True but NO exact cache exists, try to find ANY cache for this symbol
                # This ensures fast reload even if expiry changed
                import glob
                any_cache_pattern = str(self.cache_dir / f"rolling_{symbol}_*_{timeframe}_{trading_date}.json")
                matching_caches = glob.glob(any_cache_pattern)
                
                if matching_caches:
                    try:
                        with open(matching_caches[0], 'r') as f:
                            cache_data = json.load(f)
                        df = pd.DataFrame(cache_data['data'])
                        df['timestamp'] = pd.to_datetime(df['timestamp'])
                        df['session_start'] = False
                        if len(df) > 0:
                            df.loc[df.index[0], 'session_start'] = True
                        
                        # BACKGROUND REFETCH: Check BEFORE synthetic fill
                        if not is_today:
                            underlying_1min = self.get_underlying_ohlc(symbol, '1min', trading_date)
                            is_incomplete, missing_count = self._check_straddle_completeness(df, underlying_1min, symbol)
                            
                            if is_incomplete and missing_count >= 10:
                                print(f"📊 {symbol} ({trading_date}): {missing_count} missing - adding to queue")
                                self.background_queue.add_task(symbol, expiry, trading_date, is_today=False)
                        
                        # FIX GAPS: Fill synthetically for immediate display
                        df = self._fix_gaps_in_cached_data(df, symbol, expiry, trading_date)
                        
                        print(f"⚡ INSTANT: Using alternate cache for {symbol} ({len(df)} candles)")
                        return df
                    except Exception as e:
                        print(f"⚠ Error loading alternate cache: {e}")
                
                # Also try 1min cache with any expiry and resample
                any_1min_pattern = str(self.cache_dir / f"rolling_{symbol}_*_1min_{trading_date}.json")
                matching_1min = glob.glob(any_1min_pattern)
                if matching_1min and timeframe != '1min':
                    try:
                        with open(matching_1min[0], 'r') as f:
                            onemin_data = json.load(f)
                        onemin_df = pd.DataFrame(onemin_data['data'])
                        onemin_df['timestamp'] = pd.to_datetime(onemin_df['timestamp'])
                        resampled = self._resample_data(onemin_df, timeframe, f"fallback_{symbol}_{trading_date}")
                        if resampled is not None and len(resampled) > 0:
                            resampled['session_start'] = False
                            resampled.loc[resampled.index[0], 'session_start'] = True
                            print(f"⚡ INSTANT: Resampled from alternate 1min cache for {symbol} ({len(resampled)} candles)")
                            return resampled
                    except Exception as e:
                        print(f"⚠ Error resampling alternate cache: {e}")
                
                # Finally, return None to trigger fallback/background fetch
                print(f"⚡ INSTANT: No cache for {symbol}, returning None to trigger fallback/background fetch")
                return None
        
        # Normal cache logic (for non-cache_first requests)
        use_cache = False
        cache_data = None
        is_today = trading_date == self._get_last_trading_day()
        
        if cache_path.exists():
            try:
                with open(cache_path, 'r') as f:
                    cache_data = json.load(f)
                cached_at = datetime.fromisoformat(cache_data.get('cached_at', '2000-01-01'))
                cache_age_seconds = (datetime.now() - cached_at).total_seconds()
                
                # Force fetch mode bypasses ALL caching for background fills
                if self._force_fetch_mode:
                    use_cache = False
                    print(f"📊 FORCE FETCH MODE: Bypassing rolling straddle cache for {symbol}")
                elif allow_stale:
                    use_cache = True  # Forced stale load
                elif not self._is_market_open():
                    use_cache = True  # Market closed, use cache
                elif not is_today:
                    use_cache = True  # Past days can use stale cache
                elif cache_age_seconds < 60:
                    use_cache = True  # Today: use cache if < 1 min old
                    
                if use_cache and cache_data:
                    df = pd.DataFrame(cache_data['data'])
                    df['timestamp'] = pd.to_datetime(df['timestamp'])
                    df['session_start'] = False
                    if len(df) > 0:
                        df.loc[df.index[0], 'session_start'] = True
                    print(f"✓ Using cached rolling straddle for {symbol} (age: {cache_age_seconds:.0f}s, today={is_today})")
                    return df
            except Exception as e:
                print(f"⚠ Error loading rolling cache: {e}")

        
        print(f"📊 Calculating rolling ATM straddle for {symbol} {expiry} {timeframe}")
        
        # HYBRID ARCHITECTURE CHANGE:
        # If market is open, DO NOT poll REST API for "today's" full data repeatedly.
        # Fetch only once (cache miss), then let WebSocket handle live updates.
        
        # Step 1: Get underlying OHLC for the trading day
        # Use provided dataframe if available, otherwise fetch it
        if underlying_df is None:
            underlying_df = self.get_underlying_ohlc(symbol, timeframe, trading_date)
            
        if underlying_df is None or len(underlying_df) == 0:
            print(f"⚠ Could not get underlying data for {symbol}")
            return None
        
        # Step 2: Calculate ATM for each candle based on spot close
        step = self.strike_steps.get(symbol.upper(), 50)
        underlying_df['atm_strike'] = (underlying_df['close'] / step).round() * step
        underlying_df['atm_strike'] = underlying_df['atm_strike'].astype(int)
        
        # Get unique ATM strikes
        unique_strikes = underlying_df['atm_strike'].unique()
        print(f"📊 Found {len(unique_strikes)} unique ATM strikes: {sorted(unique_strikes)}")
        
        # Step 3: Fetch CE+PE data for each unique strike
        strike_data = {}
        
        # Limit the number of strikes we fetch via REST to avoid hitting limits
        # Only fetch relevant active strikes near current price if possible
        import time
        for i, strike in enumerate(unique_strikes):
            # Check if we already have this strike data in memory/cache to avoid API call
            
            print(f"📊 Processing strike {strike} ({i+1}/{len(unique_strikes)})...")
            
            tokens = self._get_option_tokens(symbol, expiry, strike)
            if not tokens or 'CE' not in tokens or 'PE' not in tokens:
                print(f"⚠ Could not get tokens for strike {strike}")
                continue
            
            market_open = datetime.combine(trading_date, datetime.strptime("09:15", "%H:%M").time())
            market_close = datetime.combine(trading_date, datetime.strptime("15:30", "%H:%M").time())
            
            # Determine exchange for options
            exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
            
            # Rate limiting is handled inside _fetch_candle_data
            # HYBRID: If fetching "today", _fetch_candle_data will now be cautious
            
            # OPTIMIZATION: Only sleep if we actually hit the API. 
            # We can't easily know if _fetch_candle_data will hit API or cache without peeking,
            # but we can apply the sleep conservatively.
            
            # Strategy: We assume _fetch_candle_data handles caching. 
            # We only need to throttle if we are aggressively looping.
            # Let's trust _fetch_candle_data to be fast if cached.
            # But we must throttle real API calls.
            
            # Since we can't look inside _fetch_candle_data easily here, 
            # let's assume if it's "TODAY" and cleaning up, we might hit API.
            # But sleeping unconditionally is WRONG.
            # Let's add a small sleep only, relying on the 'RateLimiter' inside fetcher too.
            # But to be safe from AB1004, we prefer explicit throttling for the LOOP.
            
            # Compromise: Sleep significantly LESS (e.g. 0.05s) to allow CPU/Disk IO,
            # and only sleep 0.6s if we suspect an API hit.
            # For now, let's just move it? No, if we move it after, we might double tap.
            
            # BETTER: We will assume WE NEED TO FETCH if it's "today".
            # But if the user says "instantly load from store cache", it means data WAS cached.
            # The issue is `use_cache` block above (lines 529-552) RETURNED `None` because cache was "stale" (>60s).
            # So it fell through to this loop.
            
            # FIX 1: Relax "stale" check for initial load?
            # FIX 2: Check if we have disk cache for this strike before sleeping.
            
            # Let's act on FIX 2:
            # We assume _fetch_candle_data internally checks cache.
            # If we call it, and it hits cache, it returns fast.
            # If it hits API, we get blocked.
            # We should sleep *after* the fetch IF it took time?
            
            # Simpler Fix for "Instant Load":
            # If we are in this loop, it means we are recalculating.
            # We MUST not sleep so long if we are just reading 50 json files from disk.
            # Let's reduce sleep to 0.1s. The API rate limit is 3/sec. 10 requests/sec is too fast.
            # 0.1s = 10 req/sec. Too fast if all missed.
            # 0.6s = 1.6 req/sec. Safe but slow.
            
            # Hybrid Approach:
            # Check if cache file exists for this strike/token.
            # If yes -> 0.0s sleep.
            # If no -> 0.6s sleep.
            
            # Construct expected cache filename (approximate logic from fetcher)
            # This is leaky abstraction but necessary for performance.
            # cache_file = self.base_dir / f"ohlc_{token}_{timeframe}.json"
            # It's better to just sleep AFTER the fetch call, and only if it took > 200ms (implying network).
            
            t0 = datetime.now()
            ce_data = self._fetch_candle_data(tokens['CE'], timeframe, market_open, market_close, exchange=exchange)
            dt_ce = (datetime.now() - t0).total_seconds()
            
            t1 = datetime.now()
            pe_data = self._fetch_candle_data(tokens['PE'], timeframe, market_open, market_close, exchange=exchange)
            dt_pe = (datetime.now() - t1).total_seconds()
            
            # Smart Throttling: If either fetch took > 0.1s, it was likely an API call.
            # Then we should sleep the remaining balance to reach 0.6s.
            if dt_ce > 0.1 or dt_pe > 0.1:
                # Was network call
                import time
                time.sleep(0.5) # Add padding
            else:
                # Was disk cache (fast)
                # No sleep needed, or very minimal
                pass
            
            if ce_data is not None and pe_data is not None:
                # Merge CE and PE by timestamp
                merged = pd.merge(ce_data, pe_data, on='timestamp', suffixes=('_ce', '_pe'))
                strike_data[strike] = merged
                
                # CRITICAL: Subscribe to these tokens for live updates via WebSocket
                if is_today and self._is_market_open():
                    try:
                        from tick_listener import tick_listener
                        # Subscribe to this strike's CE/PE tokens
                        # 2 = NFO, 4 = BFO
                        exch_type = 4 if exchange == "BFO" else 2
                        tick_listener.subscribe([tokens['CE'], tokens['PE']], exch_type)
                        print(f"📡 Subscribed to live ticks for {strike} CE/PE")
                    except Exception as e:
                        print(f"⚠ Failed to subscribe to ticks: {e}")
                        
                print(f"✓ Got {len(merged)} candles for strike {strike}")
        
        if not strike_data:
            print(f"⚠ No strike data available")
            if symbol in self.loading_status:
                self.loading_status[symbol] = {'status': 'No Data', 'percent': 100}
            return None
        
        # Step 4: Build rolling straddle - for each timestamp, use that moment's ATM
        rolling_data = []
        
        total_rows = len(underlying_df)
        
        for idx, (_, row) in enumerate(underlying_df.iterrows()):
            # Update progress status infrequently to avoid overhead
            if idx % 50 == 0:
                percent = int((idx / total_rows) * 100)
                self.update_status(symbol, f"Calculating Straddle ({percent}%)", percent)
                
            timestamp = row['timestamp']
            atm = row['atm_strike']
            
            if atm not in strike_data:
                continue
            
            strike_df = strike_data[atm]
            candle = strike_df[strike_df['timestamp'] == timestamp]
            
            if len(candle) == 0:
                continue
            
            candle = candle.iloc[0]
            
            # Calculate straddle OHLC from CE + PE
            rolling_data.append({
                'timestamp': timestamp,
                'open': candle['open_ce'] + candle['open_pe'],
                'high': candle['high_ce'] + candle['high_pe'],
                'low': candle['low_ce'] + candle['low_pe'],
                'close': candle['close_ce'] + candle['close_pe'],
                'volume': candle.get('volume_ce', 0) + candle.get('volume_pe', 0),
                'atm_strike': atm,
                'spot': row['close']
            })
            
        self.update_status(symbol, "Ready", 100)
        
        if not rolling_data:
            print(f"⚠ Could not build rolling straddle")
            return None
        
        result_df = pd.DataFrame(rolling_data)
        
        # CRITICAL: Detect and fix straight line gaps
        straight_lines = self._detect_straight_lines(result_df)
        if straight_lines:
            print(f"🔧 {symbol}: Detected {len(straight_lines)} straight line regions, interpolating...")
            result_df = self._interpolate_straddle_gaps(result_df, underlying_df, symbol, expiry)
        
        # Cache the result
        try:
            cache_data = {
                'symbol': symbol,
                'expiry': str(expiry),
                'timeframe': timeframe,
                'trading_date': str(trading_date),
                'type': 'rolling_atm',
                'cached_at': datetime.now().isoformat(),
                'candle_count': len(result_df),
                'data': result_df.to_dict('records')
            }
            for row in cache_data['data']:
                if isinstance(row['timestamp'], pd.Timestamp):
                    row['timestamp'] = row['timestamp'].isoformat()
            
            with open(cache_path, 'w') as f:
                json.dump(cache_data, f, indent=2)
            print(f"✅ Cached rolling straddle: {len(result_df)} candles")
            
            # OPTIMIZATION: Pre-compute all timeframes from 1min data for instant switching
            if timeframe == '1min' and len(result_df) > 0:
                straddle_cache_key = f"rolling_{symbol}_{expiry}_{trading_date}"
                self._precompute_all_timeframes(result_df, straddle_cache_key)
                
        except Exception as e:
            print(f"⚠ Error caching rolling straddle: {e}")
        
        return result_df
    
    def _get_multiday_rolling_straddle(self, symbol: str, expiry: date, timeframe: str,
                                        end_date: date, days: int, cache_first: bool = False) -> Optional[pd.DataFrame]:
        """
        Fetch multiple days of rolling straddle data IN PARALLEL.
        Each day's first candle is marked with session_start=True for chart visualization.
        
        OPTIMIZATION: When cache_first=True, prioritizes TODAY's cached data for instant load.
        Historical data is loaded in parallel but doesn't block the initial response.
        
        Args:
            symbol: Index symbol
            expiry: Options expiry date (use same or adjust per day)
            timeframe: Candle timeframe
            end_date: Most recent trading date
            days: Number of trading days to fetch
            cache_first: If True, return cached data immediately (even if stale)
            
        Returns:
            Combined DataFrame with session_start markers
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed
        import os
        
        # CRITICAL: Normalize expiry at the start to ensure cache consistency
        available_expiries = self.fetcher.instrument_master.get_available_expiries(symbol)
        if expiry not in available_expiries:
            nearest = self.fetcher.instrument_master.get_nearest_expiry(symbol, expiry)
            if nearest:
                expiry = nearest
        
        from task_manager import task_manager
        
        # Use specialized API Worker Pool (Persistent)
        print(f"📊 Fetching {days} days of rolling straddle data for {symbol} (using API Pool)...")
        
        # Collect trading dates to fetch
        trading_dates = []
        current_date = end_date
        
        while len(trading_dates) < days:
            # Skip weekends
            while current_date.weekday() >= 5:
                current_date = current_date - timedelta(days=1)
            
            trading_dates.append(current_date)
            current_date = current_date - timedelta(days=1)
            
            # Safety limit
            if (end_date - current_date).days > 30:
                break
        
        # OPTIMIZATION: For cache_first mode, try to return TODAY's data immediately
        # while historical data loads in background
        today = self._get_last_trading_day()
        
        if cache_first:
            today_df = None
            if end_date == today:
                try:
                    today_df = self.calculate_rolling_straddle(symbol, expiry, timeframe, today, days=1, cache_first=True)
                    if today_df is not None and not today_df.empty:
                        today_df['session_start'] = False
                        today_df.loc[today_df.index[0], 'session_start'] = True
                        logger.info(f"  ✓ {today} - {len(today_df)} candles (INSTANT)")
                except Exception as e:
                    logger.warning(f"  ⚠ Error checking today cache: {e}")

            missing_dates = []
            if end_date == today and (today_df is None or today_df.empty):
                missing_dates.append(today)

            historical_dates = [d for d in trading_dates if d != today]
            historical_results = []
            
            for hist_date in historical_dates:
                try:
                    hist_df = self.calculate_rolling_straddle(symbol, expiry, timeframe, hist_date, days=1, cache_first=True)
                    if hist_df is not None and not hist_df.empty:
                        hist_df['session_start'] = False
                        hist_df.loc[hist_df.index[0], 'session_start'] = True
                        historical_results.append((hist_date, hist_df))
                        logger.info(f"  ✓ {hist_date} - {len(hist_df)} candles")
                    else:
                        missing_dates.append(hist_date)
                        logger.warning(f"  ⚠ {hist_date} - No cache")
                except Exception as e:
                    missing_dates.append(hist_date)
                    logger.warning(f"  ⚠ {hist_date} - Fetch error")
            
            # Trigger background fetch for missing dates
            if missing_dates:
                def fetch_missing_bg():
                    for md in missing_dates:
                        try:
                            import time
                            time.sleep(2.0) # Rate limit safety
                            logger.info(f"📥 BG fetch {symbol} {md}...")
                            self.calculate_rolling_straddle(symbol, expiry, timeframe, md, days=1, cache_first=False)
                        except Exception as e:
                            logger.error(f"❌ BG fetch failed {symbol} {md}: {e}")
                import threading
                threading.Thread(target=fetch_missing_bg, daemon=True).start()
            
            # Combine today + any cached historical data
            all_dfs = [df for _, df in sorted(historical_results, key=lambda x: x[0])] + ([today_df] if today_df is not None and not today_df.empty else [])
            
            if all_dfs:
                combined = pd.concat(all_dfs, ignore_index=True)
                logger.info(f"✅ Combined {len(all_dfs)} days: {len(combined)} candles (Partial Cache)")
                return combined
            
            # If no data at all (and we triggered BG fetch), return None to signal initializing
            logger.info(f"⏳ No cache found for {symbol}, initializing background fetch...")
            return None
        
        # Batch Optimisation: Fetch all underlying data at once
        # Calculate start date (approximate based on business days to avoid huge ranges)
        start_date = trading_dates[-1] 
        print(f"📊 [BATCH] Fetching underlying data for {len(trading_dates)} days ({start_date} to {end_date})...")
        
        full_underlying_df = self.get_multiday_underlying_ohlc(symbol, timeframe, start_date, end_date)
        underlying_by_date = {}
        
        if full_underlying_df is not None and not full_underlying_df.empty:
            # Split by date for processing
            full_underlying_df['date'] = full_underlying_df['timestamp'].dt.date
            for d, group in full_underlying_df.groupby('date'):
                underlying_by_date[d] = group.drop(columns=['date'])
            print(f"✅ [BATCH] Split underlying data into {len(underlying_by_date)} days")
        
        # Standard parallel fetch (for non-cache_first or when instant load failed)
        def fetch_day(fetch_date):
            try:
                # Pass pre-fetched underlying data if available
                day_underlying = underlying_by_date.get(fetch_date)
                
                df = self.calculate_rolling_straddle(
                    symbol, expiry, timeframe, fetch_date, 
                    days=1, cache_first=cache_first,
                    underlying_df=day_underlying
                )
                
                if df is not None and len(df) > 0:
                    df['session_start'] = False
                    df.loc[df.index[0], 'session_start'] = True
                    return (fetch_date, df)
            except Exception as e:
                print(f"  ⚠ Error fetching {fetch_date}: {e}")
            return (fetch_date, None)
        
        # Execute in parallel with dynamic workers
        all_results = {}
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(fetch_day, d): d for d in trading_dates}
            for future in as_completed(futures):
                fetch_date, df = future.result()
                if df is not None:
                    # Filter data to ensure it matches the requested date (just in case)
                    # Although calculate_rolling_straddle handles this
                    all_results[fetch_date] = df
                    print(f"  ✓ {fetch_date} - {len(df)} candles")
                else:
                    print(f"  ⚠ {fetch_date} - No data")
        
        if not all_results:
            return None
        
        # Sort by date (oldest first) and combine
        sorted_dates = sorted(all_results.keys())
        all_dfs = [all_results[d] for d in sorted_dates]
        combined = pd.concat(all_dfs, ignore_index=True)
        
        print(f"✅ Combined {len(all_dfs)} days: {len(combined)} total rolling straddle candles")
        return combined
    
    def get_session_atm(self, symbol: str, expiry: date) -> Optional[int]:
        """
        Get the ATM strike used for the current session.
        This ensures the header shows the same ATM as the chart.
        
        Returns cached ATM or calculates from cached data file.
        """
        session_key = f"{symbol}_{expiry}"
        
        # Check in-memory cache first
        if session_key in self.session_atm_cache:
            return self.session_atm_cache[session_key]
        
        # Try to load from cache file
        trading_date = self._get_last_trading_day()
        cache_path = self._get_cache_path(symbol, expiry, '1min', trading_date)
        
        if cache_path.exists():
            try:
                with open(cache_path, 'r') as f:
                    cache_data = json.load(f)
                atm_strike = cache_data.get('atm_strike')
                if atm_strike:
                    self.session_atm_cache[session_key] = atm_strike
                    return atm_strike
            except Exception:
                pass
        
        return None
    
    def get_last_straddle_close(self, symbol: str, expiry: date) -> Optional[float]:
        """
        Get the last close price from cached straddle data.
        Used by header when market is closed for consistency with chart.
        
        Returns: Last close price or None if not available
        """
        trading_date = self._get_last_trading_day()
        
        # Try different timeframes to find cached data
        for timeframe in ['1min', '5min', '15min']:
            cache_path = self._get_cache_path(symbol, expiry, timeframe, trading_date)
            
            if cache_path.exists():
                try:
                    with open(cache_path, 'r') as f:
                        cache_data = json.load(f)
                    data = cache_data.get('data', [])
                    if data:
                        last_close = data[-1].get('close')
                        if last_close:
                            print(f"✓ Using cached last close: {last_close}")
                            return last_close
                except Exception:
                    pass
        
        return None
    
    def get_underlying_ohlc(self, symbol: str, timeframe: str = '1min',
                            trading_date: date = None, days: int = 1) -> Optional[pd.DataFrame]:
        """
        Get underlying index (NIFTY/BANKNIFTY) OHLC data.
        Fetches REAL data from API with smart caching.
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY)
            timeframe: Candle timeframe ('1min', '5min', etc.)
            trading_date: End date to fetch data for (default: last trading day)
            days: Number of trading days to fetch (default: 1)
            
        Returns:
            DataFrame with underlying OHLC or None if unavailable
        """
        
        # Determine trading date
        if trading_date is None:
            trading_date = self._get_last_trading_day()
        
        
        # Handle multi-day requests
        if days > 1:
            
            return self._get_multiday_underlying_ohlc(symbol, timeframe, trading_date, days)
        
        # NEW: Try to resample from cached 1-min underlying data if higher timeframe requested
        if timeframe != '1min':
            
            onemin_cache_key = f"underlying_{symbol}_1min_{trading_date}"
            onemin_cache_path = self.cache_dir / f"{onemin_cache_key}.json"
            
            if onemin_cache_path.exists():
                try:
                    with open(onemin_cache_path, 'r') as f:
                        cache_data = json.load(f)
                    df = pd.DataFrame(cache_data['data'])
                    df['timestamp'] = pd.to_datetime(df['timestamp'])
                    cache_key = self._get_timeframe_cache_key(symbol, "underlying", str(trading_date))
                    
                    # Pre-compute ALL timeframes if not already done
                    if cache_key not in self.timeframe_cache:
                        self._precompute_all_timeframes(df, cache_key)
                    
                    # Return from cache (now guaranteed to exist)
                    resampled = self._resample_data(df, timeframe, cache_key)
                    if resampled is not None and len(resampled) > 0:
                        return resampled
                except Exception as e:
                    print(f"⚠ Error resampling underlying: {e}")
        
        # Cache key for underlying
        cache_key = f"underlying_{symbol}_{timeframe}_{trading_date}"
        cache_path = self.cache_dir / f"{cache_key}.json"
        
        # SMART CACHING: If market is closed, use cache (unless force_fetch_mode)
        if not self._force_fetch_mode and not self._is_market_open():
            if cache_path.exists():
                try:
                    with open(cache_path, 'r') as f:
                        cache_data = json.load(f)
                    df = pd.DataFrame(cache_data['data'])
                    df['timestamp'] = pd.to_datetime(df['timestamp'])
                    df['session_start'] = False
                    if len(df) > 0:
                        df.loc[df.index[0], 'session_start'] = True
                    print(f"✓ Market closed - using cached underlying data for {symbol}")
                    return df
                except Exception as e:
                    print(f"⚠ Error loading underlying cache: {e}")
            print(f"📊 Market closed - fetching underlying historical data for {symbol}")
        elif self._force_fetch_mode:
            print(f"📊 FORCE FETCH MODE: Bypassing underlying cache for {symbol}")
        else:
            # Market is open - check if cache is recent (< 1 minute old)
            if cache_path.exists():
                try:
                    with open(cache_path, 'r') as f:
                        cache_data = json.load(f)
                    cached_at = datetime.fromisoformat(cache_data.get('cached_at', '2000-01-01'))
                    age_seconds = (datetime.now() - cached_at).total_seconds()
                    if age_seconds < 60:  # 1 minute cache
                        df = pd.DataFrame(cache_data['data'])
                        df['timestamp'] = pd.to_datetime(df['timestamp'])
                        df['session_start'] = False
                        if len(df) > 0:
                            df.loc[df.index[0], 'session_start'] = True
                        print(f"✓ Using cached underlying data for {symbol}")
                        return df
                except Exception:
                    pass
        
        # Fetch fresh data (INCREMENTAL - only fetch missing candles)
        try:
            token = self.index_tokens.get(symbol.upper())
            exchange = "NSE" if symbol.upper() in ["NIFTY", "BANKNIFTY"] else "BSE"
            
            market_open = datetime.combine(trading_date, datetime.strptime("09:15", "%H:%M").time())
            market_close = datetime.combine(trading_date, datetime.strptime("15:30", "%H:%M").time())
            
            # Determine fetch range
            now = datetime.now()
            if self._is_market_open() and now.date() == trading_date:
                to_date = now
            else:
                to_date = market_close
            
            # INCREMENTAL FETCH: Check if we have existing cache and only fetch new data
            existing_df = None
            from_date = market_open
            
            if cache_path.exists():
                try:
                    with open(cache_path, 'r') as f:
                        cache_data = json.load(f)
                    existing_df = pd.DataFrame(cache_data['data'])
                    existing_df['timestamp'] = pd.to_datetime(existing_df['timestamp'])
                    
                    # Find last cached timestamp
                    last_ts = pd.to_datetime(existing_df['timestamp'].max())
                    if last_ts.tzinfo:
                        last_ts = last_ts.tz_localize(None)
                    
                    # If we have data up to market close, no need to fetch more
                    if last_ts >= market_close:
                        print(f"✓ Cache complete for {symbol} {trading_date} (up to {last_ts.strftime('%H:%M')})")
                        existing_df['session_start'] = False
                        if len(existing_df) > 0:
                            existing_df.loc[existing_df.index[0], 'session_start'] = True
                        return existing_df
                    
                    # Otherwise, fetch only from last timestamp
                    from_date = last_ts + timedelta(minutes=1)  # Start from next minute
                    print(f"📊 INCREMENTAL: Fetching {symbol} from {from_date.strftime('%H:%M')} to {to_date.strftime('%H:%M')}")
                    
                except Exception as e:
                    print(f"⚠ Error loading cache for incremental: {e}")
                    existing_df = None
            else:
                print(f"📊 Fetching underlying data for {symbol} from {market_open.strftime('%H:%M')} to {to_date.strftime('%H:%M')}")
            
            # Fetch new data
            new_df = self._fetch_candle_data(token, timeframe, from_date, to_date, exchange=exchange)
            
            # Combine with existing data if we have it
            if new_df is not None and len(new_df) > 0:
                if existing_df is not None and len(existing_df) > 0:
                    # Append new data
                    df = pd.concat([existing_df, new_df], ignore_index=True)
                    # Remove duplicates by timestamp
                    df = df.drop_duplicates(subset='timestamp', keep='last')
                    df = df.sort_values('timestamp').reset_index(drop=True)
                    print(f"📊 Combined: {len(existing_df)} existing + {len(new_df)} new = {len(df)} total candles")
                else:
                    df = new_df
            elif existing_df is not None:
                df = existing_df
            else:
                return None
            
            if len(df) > 0:
                # Add session_start marker
                df['session_start'] = False
                df.loc[df.index[0], 'session_start'] = True
                
                # Cache the result
                cache_data = {
                    'symbol': symbol,
                    'timeframe': timeframe,
                    'trading_date': str(trading_date),
                    'cached_at': datetime.now().isoformat(),
                    'candle_count': len(df),
                    'data': df.to_dict('records')
                }
                # Convert timestamps to strings
                for row in cache_data['data']:
                    if isinstance(row['timestamp'], pd.Timestamp):
                        row['timestamp'] = row['timestamp'].isoformat()
                
                with open(cache_path, 'w') as f:
                    json.dump(cache_data, f, indent=2)
                
                print(f"✅ Cached {len(df)} underlying candles for {symbol}")
                return df
            
            return None
        except Exception as e:
            print(f"⚠ Error fetching underlying OHLC: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _get_multiday_underlying_ohlc(self, symbol: str, timeframe: str, 
                                       end_date: date, days: int) -> Optional[pd.DataFrame]:
        """
        Fetch multiple days of underlying OHLC data IN PARALLEL.
        Each day's first candle is marked with session_start=True for chart visualization.
        
        Args:
            symbol: Index symbol
            timeframe: Candle timeframe
            end_date: Most recent trading date
            days: Number of trading days to fetch
            
        Returns:
            Combined DataFrame with session_start markers
        """
        from concurrent.futures import as_completed
        from task_manager import task_manager
        
        # Use specialized API Worker Pool
        print(f"📊 Fetching {days} days of underlying data for {symbol} (using API Pool)...")
        
        # Collect trading dates to fetch
        dates = []
        current_date = end_date
        
        while len(dates) < days:
            # Skip weekends
            while current_date.weekday() >= 5:
                current_date = current_date - timedelta(days=1)
            
            dates.append(current_date)
            current_date = current_date - timedelta(days=1)
            
            # Safety limit
            if (end_date - current_date).days > 30:
                break
        
        executor = task_manager.get_api_pool()
        future_to_date = {
            executor.submit(
                self.get_underlying_ohlc, 
                symbol, 
                timeframe, 
                d, # Pass the specific date 
                1  # Fetch 1 day
            ): d 
            for d in dates
        }
        
        all_results = {}
        for future in as_completed(future_to_date):
            d = future_to_date[future]
            try:
                df_day = future.result()
                if df_day is not None and not df_day.empty:
                    all_results[d] = df_day
                    print(f"  [{dates.index(d)+1}/{len(dates)}] {d.strftime('%Y-%m-%d')}: ✓ {len(df_day)} candles")
                else:
                    print(f"  [{dates.index(d)+1}/{len(dates)}] {d.strftime('%Y-%m-%d')}: ⚠ No data")
            except Exception as e:
                print(f"  ❌ {d.strftime('%Y-%m-%d')} - Error: {e}")
                
        if not all_results:
            return None
        
        # Sort by date (oldest first) and combine
        sorted_dates = sorted(all_results.keys())
        all_dfs = [all_results[d] for d in sorted_dates]
        combined = pd.concat(all_dfs, ignore_index=True)
        
        print(f"✅ Combined {len(all_dfs)} days: {len(combined)} total candles")
        return combined
    
    def _get_last_trading_day(self) -> date:
        """Get the last trading day (skip weekends)"""
        today = date.today()
        trading_day = today
        
        # If it's before 9:15 AM, use previous trading day
        now = datetime.now()
        # logger.info(f"🕒 Time Check: {now} (Hour: {now.hour})")
        if now.hour < 9 or (now.hour == 9 and now.minute < 15):
            trading_day = today - timedelta(days=1)
        
        # Skip weekends
        while trading_day.weekday() >= 5:
            trading_day = trading_day - timedelta(days=1)
        
        return trading_day
    
    def _is_market_open(self) -> bool:
        """Check if market is currently open (9:15 AM - 3:30 PM on weekdays)"""
        now = datetime.now()
        
        # Weekend check
        if now.weekday() >= 5:
            return False
        
        # Market hours: 9:15 AM to 3:30 PM IST
        market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
        market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
        
        return market_open <= now <= market_close
    
    def get_multiday_underlying_ohlc(self, symbol: str, timeframe: str, start_date: date, end_date: date) -> Optional[pd.DataFrame]:
        """
        Fetch underlying OHLC for a date range in a SINGLE API call.
        """
        try:
            token = self.index_tokens.get(symbol.upper())
            if not token:
                print(f"⚠ Token not found for {symbol}")
                return None
            
            # Use appropriate exchange
            exchange = "NSE" if symbol.upper() in ["NIFTY", "BANKNIFTY"] else "BSE"
            
            # Create datetime range for the API
            # Start from market open of start_date to market close of end_date
            from_dt = datetime.combine(start_date, datetime.strptime("09:15", "%H:%M").time())
            to_dt = datetime.combine(end_date, datetime.strptime("15:30", "%H:%M").time())
            
            print(f"📊 Batch fetching underlying {symbol} from {from_dt} to {to_dt}...")
            
            df = self._fetch_candle_data(token, timeframe, from_dt, to_dt, exchange=exchange)
            
            if df is not None and not df.empty:
                print(f"✓ Batch fetch successful: {len(df)} candles")
                return df
            
            return None
            
        except Exception as e:
            print(f"⚠ Error in batch underlying fetch: {e}")
            return None

    def _get_opening_price(self, symbol: str, trading_date: date) -> Optional[float]:
        """Get the opening price for a trading day"""
        try:
            token = self.index_tokens.get(symbol.upper())
            exchange = "NSE" if symbol.upper() in ["NIFTY", "BANKNIFTY"] else "BSE"
            
            market_open = datetime.combine(trading_date, datetime.strptime("09:15", "%H:%M").time())
            market_open_end = market_open + timedelta(minutes=5)
            
            params = {
                "exchange": exchange,
                "symboltoken": token,
                "interval": "ONE_MINUTE",
                "fromdate": market_open.strftime("%Y-%m-%d %H:%M"),
                "todate": market_open_end.strftime("%Y-%m-%d %H:%M")
            }
            
            response = self.smart_api.getCandleData(params)
            
            if response and response.get('status') and response.get('data'):
                # Return the opening price of the first candle
                return response['data'][0][1]  # [timestamp, open, high, low, close, volume]
            
            return None
        except Exception as e:
            print(f"⚠ Error getting opening price: {e}")
            return None
    
    def _calculate_atm(self, spot_price: float, symbol: str) -> int:
        """Calculate ATM strike from spot price"""
        step = self.strike_steps.get(symbol.upper(), 50)
        return round(spot_price / step) * step
    
    def _get_option_tokens(self, symbol: str, expiry: date, strike: int) -> Dict[str, str]:
        """Get tokens for CE and PE options - validates expiry against instrument master"""
        tokens = {}
        
        # IMPORTANT: Validate expiry against instrument master
        # If requested expiry doesn't exist, use nearest valid expiry
        actual_expiry = expiry
        available_expiries = self.fetcher.instrument_master.get_available_expiries(symbol)
        
        if expiry not in available_expiries:
            # Find nearest valid expiry
            nearest = self.fetcher.instrument_master.get_nearest_expiry(symbol, expiry)
            if nearest:
                print(f"📅 Expiry {expiry} not valid for {symbol}, using nearest: {nearest}")
                actual_expiry = nearest
            else:
                print(f"⚠ No valid expiry found for {symbol}")
                return {}
        
        # First try to get from local instrument master (O(1) lookup)
        for option_type in ['CE', 'PE']:
            token = self.fetcher.instrument_master.get_token(symbol, actual_expiry, strike, option_type)
            if token:
                tokens[option_type] = token
        
        if 'CE' in tokens and 'PE' in tokens:
            return tokens
        
        # If not found in local index, fall back to API search
        # Determine exchange
        exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
        
        # Prepare format components using actual_expiry
        y_str = actual_expiry.strftime("%y")
        mmm_str = actual_expiry.strftime("%b").upper()
        d_str = actual_expiry.strftime("%d")
        
        # SENSEX Weekly Month Codes: 1-9, O, N, D
        m = actual_expiry.month
        if m <= 9:
            m_code = str(m)
        else:
            m_code = {10: "O", 11: "N", 12: "D"}[m]
            
        for option_type in ['CE', 'PE']:
            found_token = None
            candidate_symbols = []
            
            if symbol.upper() == "SENSEX":
                # Determine if this is a monthly expiry (last Thursday of month)
                # For simplicity, we check if day > 24 (approximation for month-end)
                is_monthly = expiry.day > 24
                
                if is_monthly:
                    # Monthly Format first: SENSEX25DEC85700CE
                    candidate_symbols.append(f"{symbol.upper()}{y_str}{mmm_str}{strike}{option_type}")
                    # Weekly fallback
                    candidate_symbols.append(f"{symbol.upper()}{y_str}{m_code}{d_str}{strike}{option_type}")
                else:
                    # Weekly Format first: SENSEX25D1185700CE
                    candidate_symbols.append(f"{symbol.upper()}{y_str}{m_code}{d_str}{strike}{option_type}")
                    # Monthly fallback
                    candidate_symbols.append(f"{symbol.upper()}{y_str}{mmm_str}{strike}{option_type}")
            else:
                # NIFTY/BANKNIFTY Format: NIFTY09DEC2526200CE
                expiry_str = expiry.strftime("%d%b%y").upper()
                candidate_symbols.append(f"{symbol.upper()}{expiry_str}{strike}{option_type}")
            
            for option_symbol in candidate_symbols:
                # Check cache
                cache_key = f"token_{option_symbol}"
                if cache_key in self.token_cache:
                    tokens[option_type] = self.token_cache[cache_key]
                    found_token = tokens[option_type]
                    break
                
                try:
                    self.rate_limiter.wait() # Enforce rate limit
                    
                    response = self.smart_api.searchScrip(
                        exchange=exchange,
                        searchscrip=option_symbol
                    )
                    
                    if response and response.get('status') and response.get('data'):
                        # Filter exact match if multiple returned
                        # SmartAPI search is fuzzy, ensure we pick the exact symbol if possible
                        matched_data = None
                        for item in response['data']:
                            if item['tradingsymbol'] == option_symbol:
                                matched_data = item
                                break
                        
                        if not matched_data and len(response['data']) > 0:
                            matched_data = response['data'][0]
                            
                        if matched_data:
                            token = matched_data['symboltoken']
                            tokens[option_type] = token
                            self.token_cache[cache_key] = token
                            found_token = token
                            print(f"✓ Found token for {option_symbol}: {token}")
                            break
                            
                except Exception as e:
                    print(f"⚠ Error searching {option_symbol}: {e}")
            
            if not found_token:
                 print(f"⚠ No token found for {symbol} {expiry} {strike} {option_type} (tried {candidate_symbols})")

        return tokens
    
    def _fetch_candle_data(self, token: str, timeframe: str, 
                           from_date: datetime, to_date: datetime,
                           exchange: str = "NFO") -> Optional[pd.DataFrame]:
        """Fetch candle data for a token with automatic token recovery."""
        try:
            # Map timeframe to API format
            interval_map = {
                '1min': 'ONE_MINUTE',
                '3min': 'THREE_MINUTE',
                '5min': 'FIVE_MINUTE',
                '15min': 'FIFTEEN_MINUTE',
                '30min': 'THIRTY_MINUTE',
                '1hour': 'ONE_HOUR',
                '1day': 'ONE_DAY'
            }
            interval = interval_map.get(timeframe, 'ONE_MINUTE')
            
            params = {
                "exchange": exchange,
                "symboltoken": token,
                "interval": interval,
                "fromdate": from_date.strftime("%Y-%m-%d %H:%M"),
                "todate": to_date.strftime("%Y-%m-%d %H:%M")
            }
            
            self.rate_limiter.wait() # Enforce rate limit
            response = self.smart_api.getCandleData(params)
            
            # Handle AG8004 (Invalid API Key) - token/API key mismatch
            if response and not response.get('status'):
                error_code = response.get('errorCode') or response.get('errorcode')
                if error_code == 'AG8004':
                    logger.warning("⚠ Token mismatch detected (AG8004), attempting recovery...")
                    try:
                        from angel_initialisation import initialize_angel, reload_all_tokens
                        # First try reloading from .env (fast)
                        reload_all_tokens()
                        self.rate_limiter.wait()
                        response = self.smart_api.getCandleData(params)
                        
                        # If still failing, try full re-authentication
                        if response and not response.get('status'):
                            logger.warning("⚠ Reload didn't help, attempting full re-auth...")
                            if initialize_angel():
                                self.rate_limiter.wait()
                                response = self.smart_api.getCandleData(params)
                    except Exception as e:
                        logger.error(f"Recovery failed: {e}")
            
            if response and response.get('status') and response.get('data'):
                data = response['data']
                df = pd.DataFrame(data, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                df['timestamp'] = pd.to_datetime(df['timestamp'])
                return df
            
            return None
        except Exception as e:
            print(f"⚠ Error fetching candle data: {e}")
            return None

    
    def _combine_ce_pe(self, ce_df: pd.DataFrame, pe_df: pd.DataFrame) -> Optional[pd.DataFrame]:
        """Combine CE and PE data to get straddle OHLC"""
        try:
            # Merge on timestamp
            merged = pd.merge(ce_df, pe_df, on='timestamp', suffixes=('_ce', '_pe'))
            
            if merged.empty:
                return None
            
            # Calculate straddle OHLC
            straddle_df = pd.DataFrame({
                'timestamp': merged['timestamp'],
                'open': merged['open_ce'] + merged['open_pe'],
                'high': merged['high_ce'] + merged['high_pe'],
                'low': merged['low_ce'] + merged['low_pe'],
                'close': merged['close_ce'] + merged['close_pe'],
                'volume': merged['volume_ce'] + merged['volume_pe']
            })
            
            # Round values
            for col in ['open', 'high', 'low', 'close']:
                straddle_df[col] = straddle_df[col].round(2)
            
            return straddle_df
        except Exception as e:
            print(f"⚠ Error combining CE/PE: {e}")
            return None
    
    def _get_cache_path(self, symbol: str, expiry: date, timeframe: str, 
                        trading_date: date, atm_strike: int = None) -> Path:
        """Get the cache file path - includes ATM strike to differentiate data"""
        if atm_strike:
            filename = f"{symbol}_{expiry}_{timeframe}_{trading_date}_ATM{atm_strike}.json"
        else:
            filename = f"{symbol}_{expiry}_{timeframe}_{trading_date}.json"
        return self.cache_dir / filename
    
    def _load_from_cache(self, symbol: str, expiry: date, timeframe: str,
                         trading_date: date, atm_strike: int = None) -> Optional[pd.DataFrame]:
        """Load data from cache if available"""
        cache_path = self._get_cache_path(symbol, expiry, timeframe, trading_date, atm_strike)
        
        if not cache_path.exists():
            return None
        
        try:
            with open(cache_path, 'r') as f:
                cache_data = json.load(f)
            
            # Check if cache is still valid
            if self._is_cache_valid(cache_data, trading_date):
                df = pd.DataFrame(cache_data['data'])
                df['timestamp'] = pd.to_datetime(df['timestamp'])
                return df
            
            return None
        except Exception as e:
            print(f"⚠ Error loading cache: {e}")
            return None
    
    def _is_cache_valid(self, cache_data: dict, trading_date: date) -> bool:
        """Check if cache is still valid"""
        # Cache is valid if:
        # 1. It's for a completed trading day (past date)
        # 2. Or if market is still open and data is less than 5 minutes old
        
        cached_date = datetime.fromisoformat(cache_data.get('cached_at', '2000-01-01')).date()
        today = date.today()
        
        if trading_date < today:
            # Past day - cache is always valid
            return True
        
        # Today's data - check if recently cached
        cached_at = datetime.fromisoformat(cache_data.get('cached_at', '2000-01-01'))
        age_minutes = (datetime.now() - cached_at).total_seconds() / 60
        
        return age_minutes < 5  # 5 minute cache for today's data
    
    def _save_to_cache(self, df: pd.DataFrame, symbol: str, expiry: date, 
                       timeframe: str, trading_date: date, atm_strike: int):
        """Save data to cache"""
        try:
            cache_path = self._get_cache_path(symbol, expiry, timeframe, trading_date, atm_strike)
            
            cache_data = {
                'symbol': symbol,
                'expiry': str(expiry),
                'timeframe': timeframe,
                'trading_date': str(trading_date),
                'atm_strike': atm_strike,
                'cached_at': datetime.now().isoformat(),
                'candle_count': len(df),
                'data': df.to_dict('records')
            }
            
            # Convert timestamps to strings for JSON serialization
            for row in cache_data['data']:
                if isinstance(row['timestamp'], pd.Timestamp):
                    row['timestamp'] = row['timestamp'].isoformat()
            
            with open(cache_path, 'w') as f:
                json.dump(cache_data, f, indent=2)
            
            print(f"✓ Cached to {cache_path.name}")
        except Exception as e:
            print(f"⚠ Error saving cache: {e}")
    
    def clear_cache(self, symbol: str = None, trading_date: date = None):
        """Clear cache files"""
        try:
            for cache_file in self.cache_dir.glob("*.json"):
                if symbol and symbol.upper() not in cache_file.name.upper():
                    continue
                if trading_date and str(trading_date) not in cache_file.name:
                    continue
                cache_file.unlink()
                print(f"✓ Deleted cache: {cache_file.name}")
        except Exception as e:
            print(f"⚠ Error clearing cache: {e}")
    
    def verify_data(self, df: pd.DataFrame) -> Dict:
        """Verify data integrity"""
        issues = []
        
        if df is None or len(df) == 0:
            return {'valid': False, 'issues': ['No data']}
        
        # Check for NaN values
        if df.isnull().any().any():
            issues.append('Contains NaN values')
        
        # Check OHLC consistency
        for _, row in df.iterrows():
            if row['high'] < row['low']:
                issues.append(f"High < Low at {row['timestamp']}")
            if row['open'] < row['low'] or row['open'] > row['high']:
                issues.append(f"Open outside H/L at {row['timestamp']}")
            if row['close'] < row['low'] or row['close'] > row['high']:
                issues.append(f"Close outside H/L at {row['timestamp']}")
        
        # Check timestamp continuity
        if len(df) > 1:
            time_diffs = df['timestamp'].diff().dropna()
            # Allow for some gaps (lunch break etc)
            max_gap = pd.Timedelta(minutes=30)
            large_gaps = time_diffs[time_diffs > max_gap]
            if len(large_gaps) > 0:
                issues.append(f"Found {len(large_gaps)} gaps > 30 minutes")
        
        return {
            'valid': len(issues) == 0,
            'issues': issues,
            'candle_count': len(df),
            'first_timestamp': str(df['timestamp'].iloc[0]) if len(df) > 0 else None,
            'last_timestamp': str(df['timestamp'].iloc[-1]) if len(df) > 0 else None
        }


class BackgroundResamplingWorker:
    """
    Background worker that continuously resamples 1-min data to all timeframes
    and saves to disk cache for instant retrieval.
    
    Features:
    - Parallel processing using ThreadPoolExecutor
    - Disk caching for persistence across restarts
    - Automatic reconciliation with live tick data
    - Runs every 10 seconds during market hours
    """
    
    def __init__(self, manager: StraddleDataManager):
        self.manager = manager
        self.running = False
        self.thread = None
        self.executor = ThreadPoolExecutor(max_workers=4)
        self.last_resample_time = {}  # {cache_key: datetime}
        self.active_symbols = set()  # Symbols currently being tracked
        self.active_straddles = {}  # {symbol: expiry} for continuous straddle fetching
        self.resampled_cache_dir = manager.cache_dir / 'resampled'
        self.resampled_cache_dir.mkdir(parents=True, exist_ok=True)
    
    def start(self):
        """Start the background worker thread."""
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.thread.start()
        print("⚡ Background resampling worker started")
    
    def stop(self):
        """Stop the background worker."""
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)
        self.executor.shutdown(wait=False)
        print("🛑 Background resampling worker stopped")
    
    def register_symbol(self, symbol: str, expiry: date):
        """Register a symbol/expiry pair for background resampling."""
        key = f"{symbol}_{expiry}"
        self.active_symbols.add(key)
    
    def register_straddle(self, symbol: str, expiry: date):
        """Register a straddle for continuous background fetching."""
        self.active_straddles[symbol.upper()] = expiry
        print(f"📊 Registered {symbol} straddle (exp: {expiry}) for background fetching")
    
    def _worker_loop(self):
        """Main worker loop - runs every 10 seconds during market hours."""
        fetch_counter = 0  # Track iterations for straddle fetch (every 6th = 60s)
        
        while self.running:
            try:
                if self.manager._is_market_open():
                    # Resample existing data every 10 seconds
                    self._resample_and_cache_all()
                    
                    # Fetch fresh straddle data every 60 seconds (6 iterations)
                    fetch_counter += 1
                    if fetch_counter >= 6 and self.active_straddles:
                        fetch_counter = 0
                        self._fetch_straddles_incremental()
                    
                time.sleep(10)  # Run every 10 seconds
            except Exception as e:
                print(f"⚠ Background worker error: {e}")
                time.sleep(30)  # Wait longer on error
    
    def _fetch_straddles_incremental(self):
        """Fetch fresh 1min straddle data for all registered symbols."""
        if not self.active_straddles:
            return
        
        today = self.manager._get_last_trading_day()
        
        for symbol, expiry in list(self.active_straddles.items()):
            try:
                # Force fresh fetch by calling with cache_first=False
                print(f"🔄 Background fetch: {symbol} 1min straddle...")
                df = self.manager.calculate_rolling_straddle(
                    symbol, expiry, '1min', today, 
                    days=1, cache_first=False
                )
                if df is not None:
                    print(f"✅ Background: Updated {symbol} straddle ({len(df)} candles)")
            except Exception as e:
                print(f"⚠ Background fetch error for {symbol}: {e}")
    
    def _resample_and_cache_all(self):
        """Resample all active data and save to disk cache."""
        if not self.manager.timeframe_cache:
            return
        
        all_timeframes = ['3min', '5min', '15min', '30min', '1hour']
        tasks_submitted = 0
        
        for cache_key in list(self.manager.timeframe_cache.keys()):
            # Get fresh 1-min data from file cache
            onemin_data = self._get_fresh_1min_data(cache_key)
            if onemin_data is None or len(onemin_data) == 0:
                continue
            
            # Submit parallel tasks for each timeframe
            futures = []
            for tf in all_timeframes:
                future = self.executor.submit(
                    self._resample_and_save_single,
                    cache_key, tf, onemin_data.copy()
                )
                futures.append(future)
                tasks_submitted += 1
            
            # Wait for all tasks to complete (non-blocking for other cache keys)
            for f in futures:
                try:
                    f.result(timeout=30)
                except Exception as e:
                    print(f"⚠ Resample task failed: {e}")
        
        if tasks_submitted > 0:
            print(f"⚡ Background: Resampled {tasks_submitted} timeframe tasks")
    
    def _get_fresh_1min_data(self, cache_key: str) -> Optional[pd.DataFrame]:
        """Get fresh 1-min data from manager's file cache."""
        try:
            # Parse cache key to get symbol and date info
            parts = cache_key.split('_')
            if len(parts) < 3:
                return None
            
            symbol = parts[0]
            
            # Check for 1-min data in the timeframe cache
            if cache_key in self.manager.timeframe_cache:
                if '1min' in self.manager.timeframe_cache[cache_key]:
                    return self.manager.timeframe_cache[cache_key]['1min']
            
            # Try to load from underlying cache
            trading_date = self.manager._get_last_trading_day()
            cache_path = self.manager.cache_dir / f"underlying_{symbol}_1min_{trading_date}.json"
            
            if cache_path.exists():
                with open(cache_path, 'r') as f:
                    cache_data = json.load(f)
                df = pd.DataFrame(cache_data['data'])
                df['timestamp'] = pd.to_datetime(df['timestamp'])
                return df
            
            return None
        except Exception as e:
            print(f"⚠ Error loading 1-min data for {cache_key}: {e}")
            return None
    
    def _resample_and_save_single(self, cache_key: str, timeframe: str, df_1min: pd.DataFrame):
        """Resample to single timeframe and save to disk."""
        try:
            # Use manager's resample method
            resampled = self.manager._resample_data(df_1min, timeframe, cache_key)
            
            if resampled is not None and len(resampled) > 0:
                # Save to disk cache
                self._save_to_disk(cache_key, timeframe, resampled)
                
                # Update in-memory cache too
                if cache_key not in self.manager.timeframe_cache:
                    self.manager.timeframe_cache[cache_key] = {}
                self.manager.timeframe_cache[cache_key][timeframe] = resampled
                
        except Exception as e:
            print(f"⚠ Error resampling {cache_key} to {timeframe}: {e}")
    
    def _save_to_disk(self, cache_key: str, timeframe: str, df: pd.DataFrame):
        """Save resampled data to disk cache."""
        try:
            path = self.resampled_cache_dir / f"{cache_key}_{timeframe}.json"
            
            # Convert timestamps to ISO format
            data_records = df.to_dict('records')
            for row in data_records:
                if isinstance(row.get('timestamp'), pd.Timestamp):
                    row['timestamp'] = row['timestamp'].isoformat()
            
            cache_data = {
                'cached_at': datetime.now().isoformat(),
                'cache_key': cache_key,
                'timeframe': timeframe,
                'candle_count': len(df),
                'data': data_records
            }
            
            with open(path, 'w') as f:
                json.dump(cache_data, f)
                
        except Exception as e:
            print(f"⚠ Error saving to disk: {e}")
    
    def load_from_disk(self, cache_key: str, timeframe: str) -> Optional[pd.DataFrame]:
        """Load resampled data from disk cache."""
        try:
            path = self.resampled_cache_dir / f"{cache_key}_{timeframe}.json"
            
            if not path.exists():
                return None
            
            with open(path, 'r') as f:
                cache_data = json.load(f)
            
            # Check cache freshness (max 30 seconds during market hours)
            cached_at = datetime.fromisoformat(cache_data['cached_at'])
            age_seconds = (datetime.now() - cached_at).total_seconds()
            
            if self.manager._is_market_open() and age_seconds > 30:
                return None  # Cache too old during market hours
            
            df = pd.DataFrame(cache_data['data'])
            df['timestamp'] = pd.to_datetime(df['timestamp'])
            return df
            
        except Exception as e:
            print(f"⚠ Error loading from disk: {e}")
            return None


# Global background worker instance (initialized by api_server.py)
background_worker: Optional[BackgroundResamplingWorker] = None
