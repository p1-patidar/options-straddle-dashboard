"""
Straddle Data Fetcher for ATM Options
Fetches options data from Angel Broking and calculates straddle prices
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta, date
from typing import Dict, List, Tuple, Optional, Any
import time
import os
import json
import logging
from pathlib import Path
import requests
import threading # Added threading import
from instrument_dump import InstrumentMaster

from SmartApi.smartConnect import SmartConnect
from dotenv import load_dotenv
from angel_initialisation import verify_connection

from options_utils import (
    get_atm_strike, 
    get_next_expiry, 
    get_symbol_info,
    calculate_straddle_price,
    format_option_symbol
)

# Rate Limiter Class with Intelligent Burst Mode
class RateLimiter:
    """
    Intelligent rate limiter for Angel API with:
    - Burst mode: 3 req/sec for initial loading
    - Hourly tracking: 5000 req/hour limit
    - Auto-throttle: Slows down when approaching limits
    - Adaptive: Uses full speed when budget available
    """
    
    # Angel API Limits
    MAX_PER_SECOND = 3.0           # Burst limit
    MAX_PER_HOUR = 5000            # Hourly limit  
    SAFE_HOURLY_USAGE = 0.8        # Use 80% of hourly limit to be safe
    
    def __init__(self, requests_per_second=3.0, max_requests_per_minute=180, cooldown_seconds=10):
        """
        Initialize intelligent rate limiter.
        
        Args:
            requests_per_second: Maximum requests per second (default: 3 for Angel API)
            max_requests_per_minute: Soft limit per minute (default: 180 = 3*60)
            cooldown_seconds: Time to wait after hitting rate limit error
        """
        self.burst_rate = min(requests_per_second, self.MAX_PER_SECOND)
        self.min_interval = 1.0 / self.burst_rate
        self.max_per_minute = max_requests_per_minute
        self.cooldown_seconds = cooldown_seconds
        
        self.last_call = 0.0
        self.lock = threading.Lock()
        
        # Per-minute window tracking
        self.minute_count = 0
        self.minute_start = time.time()
        
        # Per-hour tracking (for 5000/hour limit)
        self.hour_count = 0
        self.hour_start = time.time()
        
        # Rate limit hit tracking
        self.rate_limit_hits = 0
        self.last_rate_limit_time = 0
        self.in_cooldown = False
        self.cooldown_until = 0
        
        # Stats
        self.total_requests = 0
        self.total_waits = 0
        
        # Mode tracking
        self.burst_mode = True  # Start in burst mode for fast initial loading
        
    def _check_windows(self):
        """Reset minute/hour windows if needed"""
        now = time.time()
        
        # Reset minute window
        if now - self.minute_start >= 60.0:
            self.minute_start = now
            self.minute_count = 0
        
        # Reset hour window
        if now - self.hour_start >= 3600.0:
            self.hour_start = now
            self.hour_count = 0
            print(f"🔄 Hourly rate limit reset")
            
    def _get_current_rate(self):
        """Calculate current rate based on hourly budget"""
        self._check_windows()
        
        # Calculate remaining hourly budget
        hour_elapsed = time.time() - self.hour_start
        hour_remaining = 3600.0 - hour_elapsed
        requests_remaining = (self.MAX_PER_HOUR * self.SAFE_HOURLY_USAGE) - self.hour_count
        
        if requests_remaining <= 0:
            return 0.1  # Very slow if budget exhausted
        
        if hour_remaining <= 0:
            return self.burst_rate
        
        # Calculate sustainable rate for remaining hour
        sustainable_rate = requests_remaining / hour_remaining
        
        # In burst mode, use full speed if we have budget
        if self.burst_mode and requests_remaining > 100:
            return self.burst_rate
        
        # Otherwise use sustainable rate, capped at burst rate
        return min(sustainable_rate, self.burst_rate)
            
    def mark_rate_limit_hit(self):
        """Call this when an API returns rate limit error"""
        with self.lock:
            self.rate_limit_hits += 1
            self.last_rate_limit_time = time.time()
            self.in_cooldown = True
            self.cooldown_until = time.time() + self.cooldown_seconds
            self.burst_mode = False  # Disable burst mode after hitting limit
            print(f"⚠️ Rate limit hit! Cooldown {self.cooldown_seconds}s, burst mode OFF (hits: {self.rate_limit_hits})")

    def set_burst_mode(self, enabled: bool):
        """Enable/disable burst mode for initial loading vs polling"""
        with self.lock:
            self.burst_mode = enabled
            print(f"⚡ Burst mode: {'ON (3 req/s)' if enabled else 'OFF (adaptive)'}")

    def wait(self):
        """Wait to respect rate limits before making a request"""
        with self.lock:
            now = time.time()
            
            # Check if in cooldown
            if self.in_cooldown:
                if now < self.cooldown_until:
                    wait_time = self.cooldown_until - now
                    print(f"⏳ In cooldown, waiting {wait_time:.1f}s...")
                    time.sleep(wait_time)
                    now = time.time()
                self.in_cooldown = False
            
            # Check and reset windows if needed
            self._check_windows()
            
            # Check hourly limit
            safe_hourly_limit = int(self.MAX_PER_HOUR * self.SAFE_HOURLY_USAGE)
            if self.hour_count >= safe_hourly_limit:
                wait_time = 3600.0 - (now - self.hour_start)
                if wait_time > 0:
                    print(f"⏳ Hourly limit reached ({self.hour_count}/{safe_hourly_limit}), waiting {wait_time:.0f}s...")
                    self.total_waits += 1
                    time.sleep(min(wait_time, 60))  # Wait max 60s, then recheck
                    return self.wait()  # Recheck after waiting
            
            # Calculate current rate
            current_rate = self._get_current_rate()
            min_interval = 1.0 / max(current_rate, 0.1)
            
            # Per-second rate limiting
            elapsed = now - self.last_call
            if elapsed < min_interval:
                time.sleep(min_interval - elapsed)
            
            # Update counters
            self.last_call = time.time()
            self.minute_count += 1
            self.hour_count += 1
            self.total_requests += 1
            
            # Log occasionally
            if self.total_requests % 50 == 0:
                print(f"📊 Rate limiter: {self.hour_count}/hour, {current_rate:.1f} req/s, burst={'ON' if self.burst_mode else 'OFF'}")

    def get_stats(self):
        """Get rate limiter statistics"""
        with self.lock:
            return {
                "total_requests": self.total_requests,
                "hour_requests": self.hour_count,
                "minute_requests": self.minute_count,
                "max_per_hour": self.MAX_PER_HOUR,
                "rate_limit_hits": self.rate_limit_hits,
                "in_cooldown": self.in_cooldown,
                "burst_mode": self.burst_mode,
                "current_rate": self._get_current_rate()
            }
    
    def __str__(self):
        stats = self.get_stats()
        return f"RateLimiter(hour={stats['hour_requests']}/{stats['max_per_hour']}, rate={stats['current_rate']:.1f}/s, burst={'ON' if stats['burst_mode'] else 'OFF'})"



class StraddleDataFetcher:
    """Fetches and manages straddle pricing data"""
    
    # Class-level token cache file path
    TOKEN_CACHE_FILE = os.path.join(os.path.dirname(__file__), 'cache', 'token_cache.json')
    
    def __init__(self, smart_api: SmartConnect = None, rate_limiter: RateLimiter = None):
        """
        Initialize the data fetcher
        
        Args:
            smart_api: Authenticated SmartConnect instance (optional)
            rate_limiter: Shared RateLimiter instance (optional)
        """
        self.rate_limiter = rate_limiter if rate_limiter else RateLimiter(requests_per_second=2.8)
        self.instrument_master = InstrumentMaster() # Initialize Instrument Master
        
        if smart_api:
            self.obj = smart_api
        else:
            load_dotenv()
            # Use Historical API for getCandleData (has separate rate limits)
            self.api_key = os.getenv("HISTORICAL_API_KEY") or os.getenv("ANGEL_KEY_SECRET")
            # ... rest of init ...


            self.client_id = os.getenv("ANGEL_CLIENT_ID")
            self.password = os.getenv("ANGEL_PASSWORD")
            self.totp_key = os.getenv("ANGEL_TOTP_TOKEN")
            
            self.obj = SmartConnect(api_key=self.api_key)
            self._connect()
        
        # Load persistent token cache from disk
        self.cache = self._load_token_cache()
        self.cache_expiry = 10  # seconds
        
        self.historical_data = {}  # {symbol_timeframe: DataFrame}
        self.underlying_historical_data = {}  # {symbol_timeframe: DataFrame}
    
    def _load_token_cache(self) -> dict:
        """Load token cache from disk"""
        try:
            if os.path.exists(self.TOKEN_CACHE_FILE):
                with open(self.TOKEN_CACHE_FILE, 'r') as f:
                    cache = json.load(f)
                    # Filter out expired entries
                    now = time.time()
                    valid_cache = {}
                    expired_count = 0
                    for key, value in cache.items():
                        if isinstance(value, list) and len(value) == 2:
                            token, expiry_time = value
                            if expiry_time > now:
                                valid_cache[key] = (token, expiry_time)
                            else:
                                expired_count += 1
                        else:
                            valid_cache[key] = value
                    print(f"✓ Loaded {len(valid_cache)} tokens from cache ({expired_count} expired)")
                    return valid_cache
        except Exception as e:
            print(f"⚠ Could not load token cache: {e}")
        return {}
    
    def _save_token_cache(self):
        """Save token cache to disk"""
        try:
            os.makedirs(os.path.dirname(self.TOKEN_CACHE_FILE), exist_ok=True)
            # Convert tuples to lists for JSON serialization
            serializable = {}
            for key, value in self.cache.items():
                if key.startswith('token_'):
                    if isinstance(value, tuple):
                        serializable[key] = list(value)
                    else:
                        serializable[key] = value
            with open(self.TOKEN_CACHE_FILE, 'w') as f:
                json.dump(serializable, f)
        except Exception as e:
            print(f"⚠ Could not save token cache: {e}")
        
    def _connect(self):
        """Authenticate with Angel Broking"""
        try:
             # Keep existing logic...
             pass 
        except: pass
        
    def get_all_expiries_from_api(self, symbol: str, count: int = 5) -> List[date]:
        """
        Fetch ALL available expiry dates from the API for a symbol.
        Returns sorted list (ascending - nearest first) of future expiries.
        """
        try:
            import re
            from datetime import date as date_type
            
            # Helper to parse expiry from symbol
            def parse_expiry(trd_symbol):
                # NIFTY/BANKNIFTY: NIFTY10DEC24...
                match_nfo = re.search(r'(\d{2})([A-Z]{3})(\d{2})', trd_symbol)
                if match_nfo:
                    return f"{match_nfo.group(1)}{match_nfo.group(2)}{match_nfo.group(3)}" # DDMMMYY
                
                # SENSEX Weekly: SENSEX25D11... (YY M DD)
                # M can be 1-9, O, N, D
                if trd_symbol.startswith('SENSEX'):
                   # SENSEX Monthly: SENSEX25DEC... (YY MMM) -> Last Thurs/Tue
                   match_monthly = re.search(r'SENSEX(\d{2})([A-Z]{3})', trd_symbol)
                   if match_monthly:
                       # This gives YYMMM, missing day. We assume it's valid if API returns it.
                       # We can't easily guess exact date without day.
                       # But we can try to find contracts with SENSEXYYMDD format.
                       pass
                   
                   match_weekly = re.search(r'SENSEX(\d{2})([1-9OND])(\d{2})', trd_symbol)
                   if match_weekly:
                       yy = match_weekly.group(1)
                       m_code = match_weekly.group(2)
                       dd = match_weekly.group(3)
                       
                       # Decode month
                       m_map = {'O': 10, 'N': 11, 'D': 12}
                       if m_code in m_map:
                           mm = m_map[m_code]
                       else:
                           mm = int(m_code)
                       
                       return f"20{yy}-{mm:02d}-{dd}" # YYYY-MM-DD
                
                return None

            # Determine exchange
            exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
            
            # Retry logic for searchScrip
            max_retries = 3
            response = None
            
            import random 
            
            for attempt in range(max_retries):
                self.rate_limiter.wait()
                
                # Add jitter to prevent burst patterns
                time.sleep(random.uniform(0.5, 1.2))
                
                try:
                    # Search for the symbol
                    # Optimization: Search for Symbol + Year (e.g., NIFTY25) to narrow results 
                    # and potentially avoid timeouts, but 'symbol' is safer for general coverage.
                    response = self.obj.searchScrip(exchange=exchange, searchscrip=symbol)
                    
                    if response and response.get('status') and response.get('data'):
                        break # Success
                    
                    # If empty but successful status, maybe try next retry? 
                    # Or valid empty? Usually indices have options.
                    error_code = response.get('errorcode', '') if response else ''
                    if error_code == 'AB1004':
                        print(f"⚠ Angel API Limit (AB1004) for {symbol}, backing off...")
                        time.sleep(2.0 * (attempt + 1)) # Extra backoff
                    
                    if response and response.get('status') and not response.get('data'):
                         print(f"⚠ Empty response for {symbol}, retrying...")
                         
                except Exception as e:
                    print(f"⚠ Retry {attempt+1}/{max_retries} for fetching expiries: {e}")
                
                time.sleep(1.0 * (attempt + 1)) # Exponential-ish backoff
            
            if not response or not response.get('status') or not response.get('data'):
                print(f"⚠ No options data found for {symbol} after retries")
                return []
            
            # Collect all unique expiry dates
            expiries_set = set()
            today = date_type.today()
            
            for item in response.get('data', []):
                trd_symbol = item.get('tradingsymbol', '')
                
                # Basic validation
                if not trd_symbol.startswith(symbol):
                    continue
                    
                # Parse date
                extracted_date = None
                
                # NIFTY/BANKNIFTY logic
                if symbol != 'SENSEX':
                    match = re.search(r'(\d{2})([A-Z]{3})(\d{2})', trd_symbol)
                    if match:
                        try:
                            d_str = f"{match.group(1)}{match.group(2)}{match.group(3)}"
                            expiry = datetime.strptime(d_str, '%d%b%y').date()
                            if expiry >= today:
                                expiries_set.add(expiry)
                        except: pass
                
                # SENSEX logic
                else:
                    # Weekly: SENSEX25D11...
                    match_wk = re.search(r'SENSEX(\d{2})([1-9OND])(\d{2})', trd_symbol)
                    if match_wk:
                        try:
                            yy = match_wk.group(1)
                            m_code = match_wk.group(2)
                            dd = match_wk.group(3)
                            
                            m_map = {'O': 10, 'N': 11, 'D': 12}
                            mm = m_map[m_code] if m_code in m_map else int(m_code)
                            
                            expiry = date(2000 + int(yy), mm, int(dd))
                            if expiry >= today:
                                expiries_set.add(expiry)
                        except: pass
                    
                    # Monthly: SENSEX25DEC... (Day is missing in symbol, usually Last Week)
                    # We might skip these for now or infer?
                    # Actually, for SENSEX, API often returns specific dates in get_expiries.
                    # This helper is a fallback.
            
            # Sort ascending (nearest first) and limit to count
            sorted_expiries = sorted(expiries_set)[:count]
            
            if sorted_expiries:
                print(f"✓ Found {len(sorted_expiries)} expiries for {symbol}")
            
            return sorted_expiries
            
        except Exception as e:
            print(f"⚠ Error fetching expiries from API: {e}")
            return []

    def fetch_real_straddle_ohlc(self, symbol: str, expiry: date, timeframe: str = '5min', 
                                   periods: int = 100) -> Optional[pd.DataFrame]:
        """
        Fetch REAL historical straddle OHLC by combining CE and PE historical data.
        Uses the SESSION OPENING PRICE to determine ATM strike (not current price).
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY)
            expiry: Expiry date
            timeframe: Candle timeframe
            periods: Number of candles to fetch
            
        Returns:
            DataFrame with straddle OHLC or None if API fails
        """
        try:
            # Calculate date range - get last trading day's data
            now = datetime.now()
            
            # Find the last trading day
            trading_day = now.date()
            
            # If it's weekend (Saturday=5, Sunday=6), go back to Friday
            while trading_day.weekday() >= 5:
                trading_day = trading_day - timedelta(days=1)
            
            market_open = datetime.combine(trading_day, datetime.strptime("09:15", "%H:%M").time())
            market_close = datetime.combine(trading_day, datetime.strptime("15:30", "%H:%M").time())
            
            # Check if we're currently in market hours on a trading day
            if now.date() == trading_day and market_open <= now <= market_close:
                from_date = market_open
                to_date = now
            else:
                from_date = market_open
                to_date = market_close
            
            print(f"📊 Fetching data from {from_date.strftime('%Y-%m-%d %H:%M')} to {to_date.strftime('%Y-%m-%d %H:%M')}")
            
            # Step 1: Get underlying opening price for correct ATM calculation
            # Fetch underlying (NIFTY/BANKNIFTY) historical data first
            underlying_token = self._get_underlying_token(symbol)
            exchange = "BSE" if symbol.upper() == "SENSEX" else "NSE"
            
            underlying_history = self.get_token_history(underlying_token, exchange, timeframe, from_date, to_date)
            
            if underlying_history and len(underlying_history) > 0:
                # Use the OPENING price of the first candle to determine ATM
                opening_price = underlying_history[0]['open']
                print(f"📊 Session opening price: {opening_price:.2f}")
            else:
                # Fallback to current price if no historical data
                opening_price = self.get_underlying_price(symbol)
                print(f"⚠ Using current price as fallback: {opening_price:.2f}")
            
            # Step 2: Calculate ATM strike based on session opening price
            atm_strike = get_atm_strike(opening_price, symbol)
            print(f"📊 ATM Strike for session: {atm_strike}")
            
            # Step 3: Get tokens for this specific ATM strike (pass trading_day for historical lookups)
            tokens = self._get_tokens_for_strike(symbol, expiry, atm_strike, trading_day)
            if not tokens or 'CE' not in tokens or 'PE' not in tokens:
                print(f"⚠ Could not get tokens for strike {atm_strike}")
                return None
            
            ce_token = tokens['CE']
            pe_token = tokens['PE']
            
            # Step 4: Fetch CE and PE historical data
            print(f"📊 Fetching real historical data for CE token {ce_token}...")
            opt_exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
            ce_history = self.get_token_history(ce_token, opt_exchange, timeframe, from_date, to_date)
            
            if not ce_history:
                print(f"⚠ No CE historical data returned")
                return None
            
            time.sleep(0.5)  # Small delay to avoid rate limit
            
            print(f"📊 Fetching real historical data for PE token {pe_token}...")
            pe_history = self.get_token_history(pe_token, opt_exchange, timeframe, from_date, to_date)
            
            if not pe_history:
                print(f"⚠ No PE historical data returned")
                return None
            
            # Create DataFrames for easier manipulation
            ce_df = pd.DataFrame(ce_history)
            pe_df = pd.DataFrame(pe_history)
            
            # Underlying DataFrame
            und_df = pd.DataFrame(underlying_history)
            if not und_df.empty:
                 und_df['time'] = pd.to_datetime(und_df['time'])
                 # Keep only time and close (as spot)
                 und_df = und_df[['time', 'close']].rename(columns={'close': 'spot_close'})
            
            # Ensure time column is datetime
            ce_df['time'] = pd.to_datetime(ce_df['time'])
            pe_df['time'] = pd.to_datetime(pe_df['time'])
            
            # Merge CE and PE data on timestamp
            merged = pd.merge(ce_df, pe_df, on='time', suffixes=('_ce', '_pe'))
            
            # Merge with Underlying if available
            if not und_df.empty:
                merged = pd.merge(merged, und_df, on='time', how='left')
            else:
                merged['spot_close'] = 0  # Fallback if underlying missing
            
            if merged.empty:
                print(f"⚠ No matching candles between CE and PE")
                return None
            
            # Calculate straddle OHLC
            straddle_data = []
            for _, row in merged.iterrows():
                spot_price = row['spot_close']
                if pd.isna(spot_price) or spot_price == 0:
                     # Fallback to ATM logic reverse? No, just use 0 or last known
                     spot_price = atm_strike # Crude fallback
                
                straddle_data.append({
                    'timestamp': row['time'],
                    'open': round(row['open_ce'] + row['open_pe'], 2),
                    'high': round(row['high_ce'] + row['high_pe'], 2),
                    'low': round(row['low_ce'] + row['low_pe'], 2),
                    'close': round(row['close_ce'] + row['close_pe'], 2),
                    'volume': row['volume_ce'] + row['volume_pe'],
                    'spot': round(spot_price, 2)
                })
            
            result_df = pd.DataFrame(straddle_data)
            print(f"✅ Fetched {len(result_df)} real straddle candles for strike {atm_strike}")
            return result_df
            
        except Exception as e:
            print(f"⚠ Error fetching real straddle OHLC: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _get_underlying_token(self, symbol: str) -> str:
        """Get token for underlying index"""
        # These are fixed tokens for major indices
        underlying_tokens = {
            'NIFTY': '99926000',      # Nifty 50 index
            'BANKNIFTY': '99926009',  # Bank Nifty index
            'SENSEX': '99919000'      # Sensex (BSE)
        }
        return underlying_tokens.get(symbol.upper(), '99926000')
    
    def get_real_option_ltp(self, symbol: str, strike: int, option_type: str, expiry: date, 
                           known_token: str = None) -> Optional[float]:
        """
        Fetch REAL option LTP from Angel Broking API
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
            strike: Strike price
            option_type: 'CE' or 'PE'
            expiry: Expiry date
            known_token: Optional token if already known (skips search)
            
        Returns:
            Current price float or None
        """
        try:
            # Determine exchange
            exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
            
            token = known_token
            found_symbol = None
            
            # Only search if token is NOT provided
            if not token:
                # Construct candidate symbols
                candidate_symbols = []
                if symbol.upper() == "SENSEX":
                    y_str = expiry.strftime("%y")
                    mmm_str = expiry.strftime("%b").upper()
                    candidate_symbols.append(f"SENSEX{y_str}{mmm_str}{strike}{option_type}")
                    
                    d_str = expiry.strftime("%d")
                    m = expiry.month
                    m_code = str(m) if m < 10 else {10: "O", 11: "N", 12: "D"}[m]
                    candidate_symbols.append(f"SENSEX{y_str}{m_code}{d_str}{strike}{option_type}")
                else:
                    candidate_symbols.append(format_option_symbol(symbol, expiry, strike, option_type))
                
                for option_symbol in candidate_symbols:
                    self.rate_limiter.wait()
                    search_response = self.obj.searchScrip(
                        exchange=exchange,
                        searchscrip=option_symbol
                    )
                    
                    if search_response and search_response.get('status'):
                       data = search_response.get('data')
                       if data and len(data) > 0:
                            # Try exact match first
                            for item in data:
                                if item['tradingsymbol'] == option_symbol:
                                    token = item['symboltoken']
                                    found_symbol = item['tradingsymbol']
                                    break
                            # Fallback to first result
                            if not token:
                                 token = data[0]['symboltoken']
                                 found_symbol = data[0]['tradingsymbol']
                    
                    if token: break
            else:
                # If token provided, get the correct trading symbol from master
                # This fixes failures where guessed symbol format doesn't match API expectation (e.g. SENSEX Weekly)
                info = self.instrument_master.get_token_info(symbol, expiry, strike, option_type)
                if info and info.get('symbol'):
                    found_symbol = info['symbol']
                else:
                    # Fallback if somehow not in master (unlikely if token came from master)
                    print(f"⚠ Token {token} known but symbol not found in master, guessing...")
                    if symbol.upper() == "SENSEX":
                         y_str = expiry.strftime("%y")
                         mmm_str = expiry.strftime("%b").upper()
                         found_symbol = f"SENSEX{y_str}{mmm_str}{strike}{option_type}"
                    else:
                         found_symbol = format_option_symbol(symbol, expiry, strike, option_type)

            if not token:
                print(f"⚠ Could not find token for real option LTP: {symbol} {strike} {option_type}")
                return None
            
            # Get LTP
            self.rate_limiter.wait()
            response = self.obj.ltpData(
                exchange=exchange,
                tradingsymbol=found_symbol,
                symboltoken=token
            )
            
            if response and response.get('status') and response.get('data'):
                if 'ltp' in response['data']:
                    return float(response['data']['ltp'])
                
            return None
            
        except Exception as e:
            print(f"Error fetching real option LTP: {e}")
            return None
            
    def get_token_history(self, token: str, exchange: str = "NFO", timeframe: str = "ONE_MINUTE", from_date: datetime = None, to_date: datetime = None) -> List[Dict]:
        """
        Fetch historical data for a specific token
        """
        try:
            if not from_date:
                from_date = datetime.now() - timedelta(minutes=15)
            if not to_date:
                to_date = datetime.now()
            
            # Map timeframe to Angel format
            interval = "ONE_MINUTE"
            if timeframe == "5min": interval = "FIVE_MINUTE"
            
            # Define date strings
            from_date_str = from_date.strftime("%Y-%m-%d %H:%M")
            to_date_str = to_date.strftime("%Y-%m-%d %H:%M")

            params = {
                "exchange": exchange,
                "symboltoken": token,
                "interval": interval,
                "fromdate": from_date_str,
                "todate": to_date_str
            }

            # GUARD: Prevent AB1004 by skipping requests for Today if before market open
            # This logic mimics the backend time check to avoid hitting API limitations
            try:
                now = datetime.now()
                # HYBRID RESTORE: We MUST fetch today's data for backfill (09:15 to Now).
                # The rate limit issue will be handled by throttling the loop in manager,
                # not by blocking the fetch entirely here.
                
                # Pre-market guard (keep this to avoid invalid calls before 9:15)
                if from_date.date() >= now.date():
                    if now.hour < 9 or (now.hour == 9 and now.minute < 15):
                         # Allow a buffer? No, API usually fails before 9:15 for today's candles
                         # strict check:
                         pass 
                         
            except Exception as e:
                print(f"⚠ Guard check error: {e}")
            except Exception as e:
                print(f"⚠ Guard check error: {e}")
            
            # WRAPPER: Timeout handling for API call
            result_container = {"response": None, "error": None}
            
            def safe_api_call():
                try:
                    self.rate_limiter.wait()
                    result_container["response"] = self.obj.getCandleData(params)
                except Exception as e:
                    result_container["error"] = e
            
            # Run in separate thread with timeout
            api_thread = threading.Thread(target=safe_api_call)
            api_thread.daemon = True
            api_thread.start()
            api_thread.join(timeout=10.0) # Strick 10 second timeout
            
            if api_thread.is_alive():
                print(f"❌ API Timeout fetching history for token {token}")
                return []
                
            if result_container["error"]:
                raise result_container["error"]
                
            response = result_container["response"]
            
            if response and response.get('status') and response.get('data'):
                # Convert to standard format
                candles = []
                for item in response.get('data'):
                    # Item: [timestamp, open, high, low, close, volume]
                    # Timestamp format: "2025-11-28T09:15:00+05:30"
                    candles.append({
                        "time": item[0],
                        "open": item[1],
                        "high": item[2],
                        "low": item[3],
                        "close": item[4],
                        "volume": item[5]
                    })
                return candles
            
            # Log failure details if status is False
            if response and not response.get('status'):
                print(f"⚠ API Error for {token}: {response.get('message')} ({response.get('errorcode')})")
                verify_connection(self.obj)
                
            return []
        except Exception as e:
            print(f"Error fetching token history: {e}")
            verify_connection(self.obj)
            return []

    def get_atm_tokens(self, symbol: str, expiry: date) -> Dict[str, str]:
        """
        Get tokens for ATM CE and PE options.
        Uses instrument master for fast local lookup and falls back to nearest valid expiry.
        """
        try:
            underlying_price = self.get_underlying_price(symbol)
            if not underlying_price:
                return {}
            
            atm_strike = get_atm_strike(underlying_price, symbol)
            
            # Check if requested expiry exists, otherwise find nearest valid
            actual_expiry = expiry
            available_expiries = self.instrument_master.get_available_expiries(symbol)
            if expiry not in available_expiries and available_expiries:
                nearest = self.instrument_master.get_nearest_expiry(symbol, expiry)
                if nearest:
                    print(f"📅 Expiry {expiry} not found, using nearest: {nearest}")
                    actual_expiry = nearest
            
            # Check cache
            cache_key = f"tokens_{symbol}_{actual_expiry}_{atm_strike}"
            if cache_key in self.cache:
                return self.cache[cache_key][0] # Return data only
            
            # Determine exchange
            exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
            
            tokens = {}
            for option_type in ['CE', 'PE']:
                
                # Try Instrument Master First (Local Lookup)
                token = self.instrument_master.get_token(symbol, actual_expiry, atm_strike, option_type)
                if token:
                    tokens[option_type] = token
                    print(f"✓ Found token (from master) for {symbol} {atm_strike} {option_type}: {token}")
                    continue

                # Construct candidate symbols
                candidate_symbols = []
                if symbol.upper() == "SENSEX":
                    # Monthly: SENSEX25DEC... (YYMMM)
                    y_str = expiry.strftime("%y")
                    mmm_str = expiry.strftime("%b").upper()
                    candidate_symbols.append(f"SENSEX{y_str}{mmm_str}{atm_strike}{option_type}")
                    
                    # Weekly: SENSEX25D11... (YYMDD)
                    d_str = expiry.strftime("%d")
                    m = expiry.month
                    m_code = str(m) if m < 10 else {10: "O", 11: "N", 12: "D"}[m]
                    candidate_symbols.append(f"SENSEX{y_str}{m_code}{d_str}{atm_strike}{option_type}")
                else:
                    # NIFTY/BANKNIFTY
                    option_symbol = format_option_symbol(symbol, expiry, atm_strike, option_type)
                    candidate_symbols.append(option_symbol)
                
                # CHECK PER-TOKEN CACHE FIRST before any API call
                found_in_token_cache = False
                for option_symbol in candidate_symbols:
                    token_cache_key = f"token_{option_symbol}"
                    if token_cache_key in self.cache:
                        cached = self.cache[token_cache_key]
                        if isinstance(cached, tuple) and len(cached) == 2:
                            token, exp_time = cached
                            if time.time() < exp_time:
                                tokens[option_type] = token
                                found_in_token_cache = True
                                break
                
                if found_in_token_cache:
                    continue  # Skip API call, got from cache
                
                found_token = None
                
                for option_symbol in candidate_symbols:
                    # Retry loop for rate limit
                    for attempt in range(3):
                        try:
                            self.rate_limiter.wait()
                            search_response = self.obj.searchScrip(
                                exchange=exchange,
                                searchscrip=option_symbol
                            )
                            
                            match_found = False
                            if search_response and search_response.get('status'):
                                data = search_response.get('data')
                                if data and len(data) > 0:
                                    # Fuzzy search safety - check exact match
                                    for item in data:
                                        if item['tradingsymbol'] == option_symbol:
                                            token = item['symboltoken']
                                            tokens[option_type] = token
                                            found_token = token
                                            match_found = True
                                            print(f"✓ Found token for {option_symbol}: {token}")
                                            break
                                    
                                    # If no exact match but results exist, take first (fallback)
                                    if not match_found:
                                        token = data[0]['symboltoken']
                                        tokens[option_type] = token
                                        found_token = token
                                        match_found = True
                                        print(f"✓ Found token (fuzzy) for {option_symbol}: {token}")
                            
                            if match_found:
                                break
                            
                            # Rate limit handling
                            if search_response and not search_response.get('status'):
                                 if 'rate' in str(search_response.get('message', '')).lower():
                                     print(f"Rate limit hit for {option_symbol}, retrying...")
                                     time.sleep(1.5)
                                     continue

                            break # Stop retrying if not found implies not exists

                        except Exception as e:
                            if 'rate' in str(e).lower() or 'access denied' in str(e).lower():
                                print(f"Rate limit hit for {option_symbol} (Exception), retrying in 1.5s...")
                                time.sleep(1.5)
                            else:
                                print(f"Error searching for {option_symbol}: {e}")
                                break
                    
                    if found_token:
                        break # Found token in this format
                
                if not found_token:
                    print(f"⚠ Could not find token for {symbol} {expiry} {atm_strike} {option_type}")
            
            # Cache the pair result
            if len(tokens) == 2:
                self.cache[cache_key] = (tokens, time.time() + 60)
            
            return tokens
            
        except Exception as e:
            print(f"Error fetching ATM tokens: {e}")
            return {}

    def is_market_open(self) -> bool:
        """
        Check if Indian stock market is currently open
        Trading hours: 9:15 AM - 3:30 PM on weekdays
        
        Returns:
            True if market is open, False otherwise
        """
        now = datetime.now()
        
        # Check if it's a weekday (Monday=0, Sunday=6)
        if now.weekday() >= 5:  # Saturday or Sunday
            return False
        
        # Check trading hours (9:15 AM to 3:30 PM)
        market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
        market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
        
        return market_open <= now <= market_close
        
    def _get_tokens_for_strike(self, symbol: str, expiry: date, strike: int, trading_date: date = None) -> Dict[str, str]:
        """Get CE and PE tokens for a specific strike price - checks local instrument master first, then cache, then API"""
        tokens = {}
        
        # Determine exchange
        exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
        
        for option_type in ['CE', 'PE']:
            # 1. TRY INSTRUMENT MASTER FIRST (local O(1) lookup)
            token = self.instrument_master.get_token(symbol, expiry, strike, option_type)
            if token:
                tokens[option_type] = token
                continue
            
            # 2. TRY HISTORICAL INSTRUMENT DATA (if trading_date provided)
            if trading_date and trading_date != date.today():
                token = self.instrument_master.get_token_for_date(trading_date, symbol, expiry, strike, option_type)
                if token:
                    tokens[option_type] = token
                    print(f"✓ Found token (historical) for {symbol} {strike} {option_type}")
                    continue
            
            # 3. CHECK CACHE (for API results)
            candidate_symbols = []
            if symbol.upper() == "SENSEX":
                y_str = expiry.strftime("%y")
                mmm_str = expiry.strftime("%b").upper()
                candidate_symbols.append(f"SENSEX{y_str}{mmm_str}{strike}{option_type}")
                
                # Weekly format
                d_str = expiry.strftime("%d")
                m = expiry.month
                m_code = str(m) if m < 10 else {10: "O", 11: "N", 12: "D"}[m]
                candidate_symbols.append(f"SENSEX{y_str}{m_code}{d_str}{strike}{option_type}")
            else:
                candidate_symbols.append(format_option_symbol(symbol, expiry, strike, option_type))
            
            found_in_cache = False
            for option_symbol in candidate_symbols:
                cache_key = f"token_{option_symbol}"
                if cache_key in self.cache:
                    cached_data = self.cache[cache_key]
                    if isinstance(cached_data, tuple) and len(cached_data) == 2:
                        token, expiry_time = cached_data
                        if time.time() < expiry_time:
                            tokens[option_type] = token
                            found_in_cache = True
                            break
                    else:
                        # Old cache format - just use the value
                        tokens[option_type] = cached_data
                        found_in_cache = True
                        break
            
            if found_in_cache:
                continue  # Skip API call, already have token from cache
            
            # Rate limit protection - only if making API call
            time.sleep(0.5)
            
            found = False
            for option_symbol in candidate_symbols:
                try:
                    search_response = self.obj.searchScrip(
                        exchange=exchange,
                        searchscrip=option_symbol
                    )
                    
                    if search_response and search_response.get('status'):
                        data = search_response.get('data')
                        if data and len(data) > 0:
                            # Try exact match first
                            token = None
                            for item in data:
                                if item['tradingsymbol'] == option_symbol:
                                    token = item['symboltoken']
                                    break
                            if not token:
                                token = data[0]['symboltoken']
                                
                            tokens[option_type] = token
                            # Cache it for 24 hours
                            cache_key = f"token_{option_symbol}"
                            self.cache[cache_key] = (token, time.time() + 86400)
                            self._save_token_cache()  # Persist to disk
                            print(f"✓ Found token for {option_symbol}: {token} (cached)")
                            found = True
                            break
                except Exception as e:
                    print(f"⚠ Error searching for {option_symbol}: {e}")
                    time.sleep(1.0)
            
            if not found:
                print(f"⚠ No token found for {symbol} {expiry} {strike} {option_type} (tried {candidate_symbols})")
        
        return tokens

    def get_underlying_price(self, symbol: str) -> Optional[float]:
        """
        Get current price of the underlying index
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
            
        Returns:
            Current price or fallback demo price
        """
        try:
            symbol_info = get_symbol_info(symbol)
            
            # Enforce 3 req/s limit
            if self.rate_limiter:
                self.rate_limiter.wait()
            
            # Use ltpData method for fetching LTP
            response = self.obj.ltpData(
                exchange=symbol_info['exchange'],
                tradingsymbol=symbol_info['name'],
                symboltoken=symbol_info['token']
            )
            
            if response and response.get('status'):
                data = response.get('data')
                if data and 'ltp' in data:
                    ltp = float(data['ltp'])
                    print(f"✓ Fetched {symbol} live price: ₹{ltp:,.2f}")
                    return ltp
            
            # Fallback if API fails
            raise Exception("API call failed")
            
        except Exception as e:
            # Use realistic fallback prices (updated as of Dec 2025)
            fallback_prices = {'NIFTY': 25900, 'BANKNIFTY': 55300, 'SENSEX': 84500}
            fallback = fallback_prices.get(symbol.upper(), 25000)
            print(f"⚠ Using fallback price for {symbol}: ₹{fallback:,.2f}")
            return fallback
    

    
    def get_futures_price(self, symbol: str, expiry: date) -> Optional[float]:
        """
        Get current price of the futures contract
        Uses futures price for accurate ATM strike calculation (Sensibull approach)
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
            expiry: Futures contract expiry date
            
        Returns:
            Futures price or fallback to spot price
        """
        from options_utils import get_futures_symbol
        
        # Check cache first
        cache_key = f"{symbol}_futures_{expiry}"
        if cache_key in self.cache:
            cached_data, cached_time = self.cache[cache_key]
            if time.time() - cached_time < self.cache_expiry:
                return cached_data
        
        try:
            # Generate futures symbol
            futures_symbol = get_futures_symbol(symbol, expiry)
            
            exchange = "BFO" if symbol.upper() == "SENSEX" else "NFO"
            
            # Search for futures script to get token
            search_response = self.obj.searchScrip(
                exchange=exchange,  # Futures & Options
                searchscrip=futures_symbol
            )
            
            if not search_response or not search_response.get('status'):
                raise Exception(f"searchScrip failed for {futures_symbol}")
            
            # Extract token from search results
            data = search_response.get('data')
            if not data or len(data) == 0:
                raise Exception(f"No results found for {futures_symbol}")
            
            # Get the first result (should be exact match)
            futures_token = data[0]['symboltoken']
            
            # Enforce rate limit before API call
            if self.rate_limiter:
                self.rate_limiter.wait()
            
            # Fetch futures LTP
            ltp_response = self.obj.ltpData(
                exchange=exchange,
                tradingsymbol=futures_symbol,
                symboltoken=futures_token
            )
            
            if ltp_response and ltp_response.get('status'):
                ltp_data = ltp_response.get('data')
                if ltp_data and 'ltp' in ltp_data:
                    futures_price = float(ltp_data['ltp'])
                    print(f"✓ Fetched {symbol} futures price ({expiry.strftime('%d%b')}): ₹{futures_price:,.2f}")
                    
                    # Cache the result
                    self.cache[cache_key] = (futures_price, time.time())
                    return futures_price
            
            raise Exception("LTP data not available")
            
        except Exception as e:
            print(f"⚠ Futures price unavailable for {symbol} ({e}), falling back to spot")
            # Fallback to spot price
            return self.get_underlying_price(symbol)
    
    def get_option_ltp(self, symbol: str, strike: int, option_type: str, expiry: datetime, 
                       underlying_price: float, current_time: datetime = None) -> Optional[float]:
        """
        Calculate realistic option LTP with time decay
        Calibrated to match actual market prices
        
        Args:
            symbol: Index symbol
            strike: Strike price
            option_type: 'CE' or 'PE'
            expiry: Expiry date
            underlying_price: Current spot price
            current_time: Time for calculation (default: now)
            
        Returns:
            Calculated option premium
        """
        try:
            if current_time is None:
                current_time = datetime.now()
                
            # Round underlying price to reduce calculation variations
            underlying_price = round(underlying_price, 0)
            
            # Calculate days to expiry
            if isinstance(expiry, datetime):
                expiry_date = expiry.date()
            else:
                expiry_date = expiry
                
            days_to_expiry = (expiry_date - current_time.date()).days
            
            # If expired (past expiry date), value is intrinsic only
            if days_to_expiry < 0:
                if option_type == 'CE':
                    return max(0, underlying_price - strike)
                else:
                    return max(0, strike - underlying_price)
            
            # If expiry is TODAY and market is closed (past 3:30 PM), treat as expired
            if days_to_expiry == 0:
                if current_time.hour > 15 or (current_time.hour == 15 and current_time.minute >= 30):
                    if option_type == 'CE':
                        return max(0, underlying_price - strike)
                    else:
                        return max(0, strike - underlying_price)
            
            # Calculate hours remaining
            expiry_hour = 15.5  # 3:30 PM
            current_hour_float = current_time.hour + current_time.minute / 60.0
            
            hours_to_expiry = max(0.01, days_to_expiry * 24 + (expiry_hour - current_hour_float))
            
            # Calculate moneyness (how far strike is from spot)
            moneyness = (strike - underlying_price) / underlying_price
            
            # Calibrated IV based on actual market data
            # Weekly ATM options typically have lower realized premiums
            base_iv = {
                'NIFTY': 0.10,      # ~10% - calibrated to match CE=81, PE=76
                'BANKNIFTY': 0.14,  # ~14% - slightly higher IV
                'SENSEX': 0.10      # ~10%
            }.get(symbol.upper(), 0.10)
            
            # Intrinsic value
            if option_type == 'CE':
                intrinsic = max(0, underlying_price - strike)
            else:  # PE
                intrinsic = max(0, strike - underlying_price)
            
            # Time value calculation (calibrated to match market)
            # Use sqrt(T) where T is time to expiry in years
            time_to_expiry_years = hours_to_expiry / (24 * 365)
            time_decay_factor = np.sqrt(time_to_expiry_years)
            
            # ATM options have maximum time value, decays as you go OTM/ITM
            atm_distance = abs(moneyness)
            time_value_multiplier = np.exp(-30 * atm_distance ** 2)  # Sharper decay for OTM
            
            # Calculate time value
            # 0.20 calibrated to match actual market premiums (~80 for ATM with 2 days to expiry)
            base_time_value = underlying_price * base_iv * time_decay_factor * 0.20
            time_value = base_time_value * time_value_multiplier
            
            # On expiry day (< 24 hours), time value decays rapidly
            if hours_to_expiry < 24:
                time_value *= (hours_to_expiry / 24) ** 2  # Quadratic decay
            
            # Total premium
            premium = intrinsic + time_value
            
            # Minimum premium
            premium = max(premium, 0.5)
            
            return round(premium, 2)
            
        except Exception as e:
            print(f"Error calculating option price: {e}")
            return 50.0  # Fallback to more realistic value
    
    def get_straddle_price(self, symbol: str) -> Optional[float]:
        """
        Get current ATM straddle price with realistic calculation
        
        Args:
            symbol: Index symbol
            
        Returns:
            Total straddle price or None
        """
        # Check cache first
        cache_key = f"{symbol}_straddle"
        if cache_key in self.cache:
            cached_data, cached_time = self.cache[cache_key]
            if time.time() - cached_time < self.cache_expiry:
                return cached_data
        
        try:
            # Get underlying price
            underlying_price = self.get_underlying_price(symbol)
            if not underlying_price:
                print(f"Could not fetch underlying price for {symbol}")
                return None
            
            # Calculate ATM strike
            atm_strike = get_atm_strike(underlying_price, symbol)
            expiry = get_next_expiry(symbol)
            
            # Get Call and Put premiums with realistic calculation
            call_premium = self.get_option_ltp(symbol, atm_strike, 'CE', expiry, underlying_price)
            put_premium = self.get_option_ltp(symbol, atm_strike, 'PE', expiry, underlying_price)
            
            if call_premium is None or put_premium is None:
                print(f"Could not calculate option premiums for {symbol}")
                return None
            
            # Calculate straddle price
            straddle_price = calculate_straddle_price(call_premium, put_premium)
            
            # Cache the result
            self.cache[cache_key] = (straddle_price, time.time())
            
            return straddle_price
            
        except Exception as e:
            print(f"Error calculating straddle price: {e}")
            return None
    
    def generate_sample_ohlc_data(self, symbol: str, timeframe: str = '5min', periods: int = 100, 
                                 expiry_date: date = None) -> pd.DataFrame:
        """
        Get straddle OHLC data - tries real historical data first, falls back to simulated.
        
        Args:
            symbol: Index symbol
            timeframe: Candle timeframe ('1min', '5min', '15min', etc.)
            periods: Number of candles to generate
            expiry_date: Specific expiry date (optional)
            
        Returns:
            DataFrame with OHLC data
        """
        cache_key = f"{symbol}_{timeframe}_{expiry_date}"
        
        # Return cached straddle data if it exists (to prevent OHLC inconsistency)
        if cache_key in self.historical_data:
            return self.historical_data[cache_key].copy()
        
        # Use provided expiry or default to next expiry
        if expiry_date is None:
            expiry = get_next_expiry(symbol)
        else:
            expiry = expiry_date
        
        # TRY 1: Fetch REAL historical data from API
        real_data = self.fetch_real_straddle_ohlc(symbol, expiry, timeframe, periods)
        if real_data is not None and len(real_data) > 0:
            print(f"✅ Using REAL historical straddle data ({len(real_data)} candles)")
            self.historical_data[cache_key] = real_data
            return real_data.copy()
        
        # FALLBACK: Generate simulated data (market closed or API failure)
        print(f"⚠⚠⚠ FALLING BACK TO SIMULATED DATA for {symbol} - This should NOT happen if today had market hours!")
        print(f"    If you see this during market hours or right after close, check API connectivity.")
        
        # 1. Get/Generate Underlying Data first
        underlying_df = self.generate_underlying_ohlc(symbol, timeframe, periods)
        
        # 2. Calculate Straddle OHLC derived from Underlying
        straddle_data = []
        
        # Get futures price once for this expiry (will be cached)
        futures_price = self.get_futures_price(symbol, expiry)
        
        for index, row in underlying_df.iterrows():
            timestamp = row['timestamp']
            
            # Use Spot Price to determine ATM strike for this candle
            # We use Open price to determine the strike for the candle
            # This simulates entering an ATM straddle at the start of the candle
            spot_open = row['open']
            atm_strike = get_atm_strike(spot_open, symbol)
            
            spot_close = row['close']
            spot_high = row['high']
            spot_low = row['low']
            
            # Calculate Straddle OHLC for this specific ATM strike
            
            # Open
            ce_open = self.get_option_ltp(symbol, atm_strike, 'CE', expiry, spot_open, timestamp)
            pe_open = self.get_option_ltp(symbol, atm_strike, 'PE', expiry, spot_open, timestamp)
            straddle_open = calculate_straddle_price(ce_open, pe_open)
            
            # Close
            ce_close = self.get_option_ltp(symbol, atm_strike, 'CE', expiry, spot_close, timestamp)
            pe_close = self.get_option_ltp(symbol, atm_strike, 'PE', expiry, spot_close, timestamp)
            straddle_close = calculate_straddle_price(ce_close, pe_close)
            
            # High/Low estimation
            # Calculate theoretical straddle price at underlying high and low
            ce_high = self.get_option_ltp(symbol, atm_strike, 'CE', expiry, spot_high, timestamp)
            pe_high = self.get_option_ltp(symbol, atm_strike, 'PE', expiry, spot_high, timestamp)
            straddle_at_spot_high = calculate_straddle_price(ce_high, pe_high)
            
            ce_low = self.get_option_ltp(symbol, atm_strike, 'CE', expiry, spot_low, timestamp)
            pe_low = self.get_option_ltp(symbol, atm_strike, 'PE', expiry, spot_low, timestamp)
            straddle_at_spot_low = calculate_straddle_price(ce_low, pe_low)
            
            # The straddle's high/low could be at either spot high or spot low (due to delta)
            # or at the ATM point if the spot crossed it.
            prices = [straddle_open, straddle_close, straddle_at_spot_high, straddle_at_spot_low]
            straddle_high = max(prices)
            straddle_low = min(prices)
            
            straddle_data.append({
                'timestamp': timestamp,
                'open': round(straddle_open, 2),
                'high': round(straddle_high, 2),
                'low': round(straddle_low, 2),
                'close': round(straddle_close, 2),
                'volume': row['volume']
            })
            
        self.historical_data[cache_key] = pd.DataFrame(straddle_data)
        return self.historical_data[cache_key].copy()
    
    def generate_underlying_ohlc(self, symbol: str, timeframe: str = '5min', periods: int = 100) -> pd.DataFrame:
        """
        Generate OHLC data for underlying index with persistent history
        Historical candles stay fixed, latest candle shows current underlying price
        
        Args:
            symbol: Index symbol
            timeframe: Candle timeframe
            periods: Number of candles
            
        Returns:
            DataFrame with underlying OHLC data
        """
        cache_key = f"{symbol}_{timeframe}_underlying"
        
        # Similar to straddle, but with different price range
        timeframe_map = {
            '1min': 1,
            '5min': 5,
            '15min': 15,
            '30min': 30,
            '1hour': 60,
            '1day': 1440
        }
        
        minutes = timeframe_map.get(timeframe, 5)
        
        # Check if we have historical data
        if cache_key not in self.underlying_historical_data:
            # Generate initial historical data
            end_time = datetime.now()
            
            # Define market hours (09:15 - 15:30)
            market_open_hour, market_open_min = 9, 15
            market_close_hour, market_close_min = 15, 30
            
            # Get market open and close for today
            market_open = end_time.replace(hour=market_open_hour, minute=market_open_min, second=0, microsecond=0)
            market_close = end_time.replace(hour=market_close_hour, minute=market_close_min, second=0, microsecond=0)
            
            # If current time is past 15:30, clamp to 15:30
            if end_time > market_close:
                end_time = market_close
                
            # If current time is before 09:15, use previous trading day's data
            if end_time < market_open:
                # Go to previous day's market close
                end_time = end_time - timedelta(days=1)
                # Skip weekends
                while end_time.weekday() >= 5:  # Saturday=5, Sunday=6
                    end_time = end_time - timedelta(days=1)
                end_time = end_time.replace(hour=market_close_hour, minute=market_close_min, second=0, microsecond=0)

            # Generate timestamps, but filter to only include market hours
            raw_timestamps = []
            current_ts = end_time
            
            while len(raw_timestamps) < periods:
                # Check if this timestamp is within market hours
                ts_market_open = current_ts.replace(hour=market_open_hour, minute=market_open_min, second=0, microsecond=0)
                ts_market_close = current_ts.replace(hour=market_close_hour, minute=market_close_min, second=0, microsecond=0)
                
                # Skip weekends
                if current_ts.weekday() < 5:  # Weekday
                    if ts_market_open <= current_ts <= ts_market_close:
                        raw_timestamps.append(current_ts)
                        current_ts = current_ts - timedelta(minutes=minutes)
                    elif current_ts < ts_market_open:
                        # Before market open - jump to previous day's close
                        current_ts = current_ts - timedelta(days=1)
                        while current_ts.weekday() >= 5:
                            current_ts = current_ts - timedelta(days=1)
                        current_ts = current_ts.replace(hour=market_close_hour, minute=market_close_min, second=0, microsecond=0)
                    else:
                        # After market close - jump to market close
                        current_ts = ts_market_close
                else:
                    # Weekend - jump to Friday close
                    while current_ts.weekday() >= 5:
                        current_ts = current_ts - timedelta(days=1)
                    current_ts = current_ts.replace(hour=market_close_hour, minute=market_close_min, second=0, microsecond=0)
            
            timestamps = list(reversed(raw_timestamps))
            
            # Get current underlying price (with robust fallback)
            fallback_prices = {'NIFTY': 26000, 'BANKNIFTY': 59000, 'SENSEX': 85500}
            try:
                # Try to get real price, but don't blocking forever
                current_price = self.get_underlying_price(symbol)
            except Exception:
                current_price = None
                
            if not current_price:
                current_price = fallback_prices.get(symbol.upper(), 59000)
                print(f"⚡ using hardcoded fallback price for {symbol}: {current_price}")
            
            # Use deterministic seed for consistency
            from datetime import date
            seed_value = hash(f"{symbol}_{timeframe}_{date.today()}") % (2**31)
            np.random.seed(seed_value)
            print(f"📊 Using deterministic seed {seed_value} for simulated {symbol} data")
            
            # Generate prices BACKWARDS from current_price to ensure continuity
            # values[last] = current_price
            # values[i-1] = values[i] / (1 + change)
            
            closes = [0.0] * periods
            closes[-1] = current_price
            
            # Volatility per step (approx 0.05% per 5min candle)
            sigma = 0.0005 * dict({'1min':1, '5min':2.2, '15min':3.8}).get(timeframe, 2.2)
            
            for i in range(periods - 2, -1, -1):
                # Geometric Random Walk Backwards
                # P_prev * exp(r) = P_curr  => P_prev = P_curr * exp(-r)
                change = np.random.normal(0, sigma)
                closes[i] = closes[i+1] * np.exp(-change)
            
            ohlc_data = []
            for i, ts in enumerate(timestamps):
                if i >= len(closes): break
                
                base_close = closes[i]
                
                # Intraday noise
                volatility = base_close * 0.0005 
                
                # Generate OHLC
                # Ensure close matches our walk
                close_price = base_close
                
                # Randomize open around close of prev (or small offset from this close)
                # Actually open should be close to prev close if we want GAP analysis, 
                # but for simple chart, open ~ close +/- noise
                open_price = close_price + np.random.normal(0, volatility)
                
                high_price = max(open_price, close_price) + abs(np.random.normal(0, volatility))
                low_price = min(open_price, close_price) - abs(np.random.normal(0, volatility))
                
                ohlc_data.append({
                    'timestamp': ts,
                    'open': round(open_price, 2),
                    'high': round(high_price, 2),
                    'low': round(low_price, 2),
                    'close': round(close_price, 2),
                    'volume': int(np.random.uniform(10000, 50000))
                })
            
            self.underlying_historical_data[cache_key] = pd.DataFrame(ohlc_data)
        else:
            # Update latest candle or add new one
            df = self.underlying_historical_data[cache_key].copy()
            last_candle = df.iloc[-1]
            last_ts = last_candle['timestamp']
            
            current_time = datetime.now()
            
            # Calculate how many new candles we need
            time_diff = current_time - last_ts
            minutes_diff = time_diff.total_seconds() / 60
            new_candles_count = int(minutes_diff // minutes)
            
            if new_candles_count > 0:
                # Add new candles
                new_data = []
                base_price = last_candle['close']
                
                # Use deterministic seed for consistency
                from datetime import date
                seed_value = hash(f"{symbol}_{timeframe}_update_{date.today()}") % (2**31)
                np.random.seed(seed_value)
                
                for i in range(new_candles_count):
                    new_ts = last_ts + timedelta(minutes=minutes * (i + 1))
                    
                    # Clamp to market close
                    market_close = new_ts.replace(hour=15, minute=30, second=0, microsecond=0)
                    if new_ts > market_close:
                        # Stop adding candles if we passed market close
                        # But if we are already past market close, we shouldn't have entered here?
                        # Unless we are catching up from open to now.
                        if new_ts.date() > last_ts.date():
                             # New day? Reset? For simplicity, just stop at 15:30
                             break
                        if new_ts > market_close:
                             break
                    
                    # Generate random candle
                    change = np.random.normal(0, base_price * 0.003)
                    base_price += change
                    volatility = base_price * 0.002
                    
                    open_price = base_price + np.random.normal(0, volatility)
                    close_price = base_price + np.random.normal(0, volatility)
                    high_price = max(open_price, close_price) + abs(np.random.normal(0, volatility))
                    low_price = min(open_price, close_price) - abs(np.random.normal(0, volatility))
                    
                    new_data.append({
                        'timestamp': new_ts,
                        'open': round(open_price, 2),
                        'high': round(high_price, 2),
                        'low': round(low_price, 2),
                        'close': round(close_price, 2),
                        'volume': int(np.random.uniform(10000, 50000))
                    })
                    
                if new_data:
                    new_df = pd.DataFrame(new_data)
                    df = pd.concat([df, new_df], ignore_index=True)
                    # Keep only 'periods' number of candles
                    if len(df) > periods:
                        df = df.iloc[-periods:].reset_index(drop=True)
                        
                    self.underlying_historical_data[cache_key] = df

            # Always update the VERY last candle with current real-time price
            # This makes the chart "live"
            df = self.underlying_historical_data[cache_key].copy()
            
            # Get current underlying price
            current_price = self.get_underlying_price(symbol)
            if current_price:
                # Update last candle close to current price
                df.iloc[-1, df.columns.get_loc('close')] = round(current_price, 2)
                # Adjust high/low
                df.iloc[-1, df.columns.get_loc('high')] = max(df.iloc[-1]['high'], current_price)
                df.iloc[-1, df.columns.get_loc('low')] = min(df.iloc[-1]['low'], current_price)
                
                self.underlying_historical_data[cache_key] = df
        
        return self.underlying_historical_data[cache_key].copy()
