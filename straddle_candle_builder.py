"""
Straddle Candle Builder
=======================
Builds straddle candles by combining:
1. Historical data from cache (completed candles)
2. Current forming candle from tick data (live updates)

Multi-Strike Support:
- Subscribes to ATM ± 3 strikes (7 strikes total)
- Dynamically picks current ATM based on spot price
- Seamless transitions when spot moves between strikes
"""

import threading
import json
import os
from datetime import datetime
from typing import Dict, Optional, List
from pathlib import Path
import pandas as pd

from candle_manager import candle_manager
from tick_listener import tick_listener

# Strike steps for each symbol
STRIKE_STEPS = {
    'NIFTY': 50,
    'BANKNIFTY': 100,
    'SENSEX': 100,
    'FINNIFTY': 50,
    'MIDCPNIFTY': 25
}


class StraddleCandleBuilder:
    """
    Builds live straddle candles from CE + PE tick data.
    
    Multi-strike support:
    - Tracks prices for ATM ± 3 strikes
    - Dynamically selects current ATM based on spot price
    - Provides seamless updates when ATM changes
    
    Usage:
        builder = StraddleCandleBuilder()
        builder.configure_symbol('NIFTY', expiry, spot_price, instrument_master)
        current_candle = builder.get_current_candle()
    """
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(StraddleCandleBuilder, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        # Multi-strike tracking per symbol
        # {symbol: {strike: {'ce_token': x, 'pe_token': y, 'ce_ltp': z, 'pe_ltp': w}}}
        self.symbol_strikes = {}
        
        # Token to (symbol, strike, option_type) mapping for fast lookup
        self.token_map = {}  # {token: (symbol, strike, 'ce'|'pe')}
        
        # Current spot prices per symbol
        self.current_spots = {}  # {symbol: spot_price}
        
        # Current straddle candles per symbol
        self.straddle_candles = {}  # {symbol: candle_dict}
        
        # Configuration
        self.strike_range = 3  # ATM ± 3 strikes
        
        self.lock = threading.Lock()
        
        # --- LAST KNOWN PRICE CACHE ---
        # Persisted to disk so we have data on restart
        self.cache_dir = Path('./cache')
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.price_cache_file = self.cache_dir / 'last_known_prices.json'
        self.last_known_prices = self._load_price_cache()
        
        # Register with tick_listener
        tick_listener.add_callback(self._on_tick)
        
        self._initialized = True
        print("📊 StraddleCandleBuilder initialized with multi-strike support + persistent price cache")
    
    def _load_price_cache(self) -> Dict:
        """Load last known prices from disk"""
        try:
            if self.price_cache_file.exists():
                with open(self.price_cache_file, 'r') as f:
                    cache = json.load(f)
                print(f"📂 Loaded price cache: {list(cache.keys())}")
                return cache
        except Exception as e:
            print(f"⚠ Could not load price cache: {e}")
        return {}
    
    def _save_price_cache(self):
        """Save current prices to disk for persistence"""
        try:
            with open(self.price_cache_file, 'w') as f:
                json.dump(self.last_known_prices, f, indent=2)
        except Exception as e:
            print(f"⚠ Could not save price cache: {e}")
    
    def _update_price_cache(self, symbol: str, spot: float = None, ce: float = None, pe: float = None):
        """Update cached prices and persist to disk"""
        if symbol not in self.last_known_prices:
            self.last_known_prices[symbol] = {'spot': None, 'ce': None, 'pe': None, 'updated': None}
        
        if spot is not None:
            self.last_known_prices[symbol]['spot'] = spot
        if ce is not None:
            self.last_known_prices[symbol]['ce'] = ce
        if pe is not None:
            self.last_known_prices[symbol]['pe'] = pe
        self.last_known_prices[symbol]['updated'] = datetime.now().isoformat()
        
        # Persist every update (could throttle if performance is an issue)
        self._save_price_cache()
    
    def get_cached_prices(self, symbol: str) -> Dict:
        """Get last known prices for a symbol (for fallback when WebSocket not ready)"""
        return self.last_known_prices.get(symbol, {'spot': None, 'ce': None, 'pe': None, 'updated': None})
    
    # Fixed map for Index Tokens
    INDEX_TOKEN_MAP = {
        'NIFTY': '99926000',
        'BANKNIFTY': '99926009',
        'SENSEX': '99919000',
        'FINNIFTY': '99926037', # Verify if needed
        'MIDCPNIFTY': '99926074' # Verify if needed
    }
    
    # Tokens to ignore as "Options"
    INDEX_TOKENS = set(INDEX_TOKEN_MAP.values())

    def configure_symbol(self, symbol: str, expiry, spot_price: float, instrument_master) -> List[str]:
        """
        Configure a symbol with nearby strikes subscription.
        
        Args:
            symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
            expiry: Options expiry date
            spot_price: Current spot price for ATM calculation
            instrument_master: InstrumentMaster instance for token lookup
            
        Returns:
            List of tokens to subscribe
        """
        with self.lock:
            strike_step = STRIKE_STEPS.get(symbol.upper(), 50)
            atm_strike = round(spot_price / strike_step) * strike_step
            
            # Calculate nearby strikes (ATM ± range)
            strikes = [atm_strike + i * strike_step for i in range(-self.strike_range, self.strike_range + 1)]
            
            # Initialize symbol tracking
            self.symbol_strikes[symbol] = {}
            self.current_spots[symbol] = spot_price
            
            tokens_to_subscribe = []
            
            # 1. Subscribe to Index Token (Spot Price)
            index_token = self.INDEX_TOKEN_MAP.get(symbol.upper())
            if index_token:
                self.token_map[str(index_token)] = (symbol, 0, 'spot')
                tokens_to_subscribe.append(str(index_token))
                print(f"📡 Subscribing to Spot Token for {symbol}: {index_token}")
            
            for strike in strikes:
                try:
                    ce_token = instrument_master.get_token(symbol.upper(), expiry, strike, 'CE')
                    pe_token = instrument_master.get_token(symbol.upper(), expiry, strike, 'PE')
                    
                    # SAFETY: Prevent subscribing to Index Token as Option
                    if str(ce_token) in self.INDEX_TOKENS or str(pe_token) in self.INDEX_TOKENS:
                         # print(f"⚠ CRITICAL: Attempted to use Index Token ({ce_token}/{pe_token}) as Option for {symbol} {strike}")
                         continue

                    # SAFETY: Ensure tokens are not None and not 'None' string
                    if ce_token and pe_token and str(ce_token) != 'None' and str(pe_token) != 'None':
                        self.symbol_strikes[symbol][strike] = {
                            'ce_token': str(ce_token),
                            'pe_token': str(pe_token),
                            'ce_ltp': None,
                            'pe_ltp': None
                        }
                        
                        # Add to token map for fast lookup
                        self.token_map[str(ce_token)] = (symbol, strike, 'ce')
                        self.token_map[str(pe_token)] = (symbol, strike, 'pe')
                        
                        tokens_to_subscribe.extend([str(ce_token), str(pe_token)])
                except Exception as e:
                    print(f"⚠ Could not get tokens for {symbol} {strike}: {e}")
            
            print(f"📊 {symbol}: Configured {len(strikes)} strikes, {len(tokens_to_subscribe)} tokens (Inc. Spot)")
            return tokens_to_subscribe

    def subscribe_to_indices(self) -> Dict[int, List[str]]:
        """
        Get all Index tokens for immediate subscription at startup.
        Registers them in token_map so _on_tick handles them.
        
        Returns:
            Dict mapping exchange_type (1=NSE, 3=BSE) -> List of tokens
        """
        subscriptions = {1: [], 3: []} # 1=NSE, 3=BSE
        
        with self.lock:
            # NIFTY (NSE)
            nifty = self.INDEX_TOKEN_MAP.get('NIFTY')
            if nifty:
                self.token_map[str(nifty)] = ('NIFTY', 0, 'spot')
                self.current_spots['NIFTY'] = 0 # Initialize
                subscriptions[1].append(str(nifty))
                
            # BANKNIFTY (NSE)
            bn = self.INDEX_TOKEN_MAP.get('BANKNIFTY')
            if bn:
                self.token_map[str(bn)] = ('BANKNIFTY', 0, 'spot')
                self.current_spots['BANKNIFTY'] = 0
                subscriptions[1].append(str(bn))
                
            # SENSEX (BSE)
            sx = self.INDEX_TOKEN_MAP.get('SENSEX')
            if sx:
                self.token_map[str(sx)] = ('SENSEX', 0, 'spot')
                self.current_spots['SENSEX'] = 0
                subscriptions[3].append(str(sx))
                
        print(f"📡 Prepared Startup Subscriptions: NSE={len(subscriptions[1])}, BSE={len(subscriptions[3])}")
        return subscriptions
    
    def update_spot(self, symbol: str, spot_price: float):
        """Update the current spot price for a symbol"""
        with self.lock:
            self.current_spots[symbol] = spot_price
    
    def set_atm_tokens(self, ce_token: str, pe_token: str):
        """Legacy method - kept for backward compatibility"""
        # This is called by api_server, we need to know which symbol
        # For now, just track these as the "primary" tokens
        pass  # Multi-strike mode handles this differently
    
    def _on_tick(self, tick):
        """Process incoming tick data for any subscribed token"""
        try:
            if 'token' not in tick or 'last_traded_price' not in tick:
                return
            
            token = str(tick['token'])
            ltp = tick['last_traded_price'] / 100.0  # Angel sends price * 100
            
            with self.lock:
                # Look up which symbol/strike this token belongs to
                if token not in self.token_map:
                    return
                
                symbol, strike, option_type = self.token_map[token]
                
                # Handle Spot Price Updates
                if option_type == 'spot':
                    self.current_spots[symbol] = ltp
                    # Persist to cache for restart resilience
                    self._update_price_cache(symbol, spot=ltp)
                    # print(f"⚡ Tick: {symbol} Spot = {ltp}")
                    return

                # Sanity Check: Option Price shouldn't act like Index Price (> 20000)
                # Unless it's SENSEX (70k) or BANKNIFTY (50k). 
                # But Option Price (LTP) is rarely > 10000 unless Deep ITM.
                # Spot Price check:
                spot = self.current_spots.get(symbol, 0)
                if spot > 0 and ltp > spot * 0.9: # If Option Price is > 90% of Spot
                     print(f"⚠ IGNORED SUSPICIOUS TICK: {symbol} {option_type} {strike} LTP={ltp} (Spot={spot})")
                     return

                # Update the LTP for this strike
                if symbol in self.symbol_strikes and strike in self.symbol_strikes[symbol]:
                    if option_type == 'ce':
                        self.symbol_strikes[symbol][strike]['ce_ltp'] = ltp
                        # Cache CE price if this is ATM
                        atm = self._get_current_atm(symbol)
                        if strike == atm:
                            self._update_price_cache(symbol, ce=ltp)
                    else:
                        self.symbol_strikes[symbol][strike]['pe_ltp'] = ltp
                        # Cache PE price if this is ATM
                        atm = self._get_current_atm(symbol)
                        if strike == atm:
                            self._update_price_cache(symbol, pe=ltp)
                    
                    # Check if we now have both CE and PE for current ATM
                    self._update_straddle_candle(symbol)
                    
        except Exception as e:
             # print(f"⚠ Error in StraddleCandleBuilder tick handler: {e}")
             pass

    def _get_current_atm(self, symbol: str) -> Optional[int]:
        """Get the current ATM strike based on spot price"""
        if symbol not in self.current_spots:
            return None
        
        spot = self.current_spots[symbol]
        strike_step = STRIKE_STEPS.get(symbol.upper(), 50)
        return round(spot / strike_step) * strike_step
    
    def _get_straddle_price(self, symbol: str) -> Optional[float]:
        """Get current straddle price using current ATM"""
        atm = self._get_current_atm(symbol)
        if atm is None or symbol not in self.symbol_strikes:
            return None
        
        if atm not in self.symbol_strikes[symbol]:
            # ATM moved outside our subscribed range
            return None
        
        data = self.symbol_strikes[symbol][atm]
        if data['ce_ltp'] is not None and data['pe_ltp'] is not None:
             # Final Sanity Check: Straddle Price logic
             # Straddle Price is roughly 1-2% of Spot usually.
             price = data['ce_ltp'] + data['pe_ltp']
             spot = self.current_spots.get(symbol, 0)
             if spot > 0 and price > spot * 0.2: # If Straddle > 20% of Spot (Extreme)
                 return None # Ignore insane value
                 
             return price
        
        return None
    
    def _update_straddle_candle(self, symbol: str):
        """Update the current forming straddle candle for a symbol"""
        straddle_price = self._get_straddle_price(symbol)
        if straddle_price is None:
            return
        
        # DEBUG: Print calculated price to identify spikes
        # Only print every 10 updates or if price is huge
        if hasattr(self, '_debug_counter'):
             self._debug_counter += 1
        else:
             self._debug_counter = 0
             
        if straddle_price > 20000 or self._debug_counter % 50 == 0:
             atm = self._get_current_atm(symbol)
             legs = self.get_leg_prices(symbol)
             print(f"🔍 {symbol} Straddle: {straddle_price:.2f} (ATM: {atm}, CE: {legs['ce']}, PE: {legs['pe']})")
        
        now = datetime.now()
        candle_start = now.replace(second=0, microsecond=0)
        
        if symbol not in self.straddle_candles or self.straddle_candles[symbol] is None:
            # Start new candle
            self.straddle_candles[symbol] = {
                'timestamp': candle_start,
                'open': straddle_price,
                'high': straddle_price,
                'low': straddle_price,
                'close': straddle_price,
                'volume': 1
            }
        elif self.straddle_candles[symbol]['timestamp'].minute != candle_start.minute:
            # New minute - start fresh candle
            self.straddle_candles[symbol] = {
                'timestamp': candle_start,
                'open': straddle_price,
                'high': straddle_price,
                'low': straddle_price,
                'close': straddle_price,
                'volume': 1
            }
        else:
            # Update existing candle
            candle = self.straddle_candles[symbol]
            
            # --- OUTLIER FILTER ---
            # If price deviates > 10% from last close, ignore it (tick spike)
            last_close = candle['close']
            if last_close > 0:
                deviation = abs(straddle_price - last_close) / last_close
                if deviation > 0.10: # 10% threshold
                    # print(f"⚠ Ignored outlier tick for {symbol}: {straddle_price} (Last: {last_close})")
                    return
            # ----------------------
            
            candle['high'] = max(candle['high'], straddle_price)
            candle['low'] = min(candle['low'], straddle_price)
            candle['close'] = straddle_price
            candle['volume'] += 1
    
    def get_current_candle(self, symbol: str = None) -> Optional[Dict]:
        """Get the current forming straddle candle for a symbol"""
        with self.lock:
            # If no symbol specified, try to get any available candle
            if symbol is None:
                for sym, candle in self.straddle_candles.items():
                    if candle:
                        return candle.copy()
                return None
            
            if symbol in self.straddle_candles and self.straddle_candles[symbol]:
                return self.straddle_candles[symbol].copy()
            return None

    def get_spot_price(self, symbol: str = "NIFTY") -> Optional[float]:
        """Get the current underlying spot price"""
        with self.lock:
            return self.current_spots.get(symbol)
    
    def get_current_price(self, symbol: str = None) -> Optional[float]:
        """Get the current straddle price (CE + PE) for a symbol"""
        with self.lock:
            if symbol is None:
                # Return first available
                for sym in self.symbol_strikes:
                    price = self._get_straddle_price(sym)
                    if price:
                        return price
                return None
            return self._get_straddle_price(symbol)
    
    def get_leg_prices(self, symbol: str = None) -> Dict[str, Optional[float]]:
        """Get individual CE and PE prices for current ATM"""
        with self.lock:
            if symbol is None:
                symbol = list(self.symbol_strikes.keys())[0] if self.symbol_strikes else None
            
            if symbol is None:
                return {'ce': None, 'pe': None}
            
            atm = self._get_current_atm(symbol)
            if atm and symbol in self.symbol_strikes and atm in self.symbol_strikes[symbol]:
                data = self.symbol_strikes[symbol][atm]
                return {'ce': data['ce_ltp'], 'pe': data['pe_ltp']}
            
            return {'ce': None, 'pe': None}
    
    def get_all_strike_prices(self, symbol: str) -> Dict[int, Dict]:
        """Get all tracked strike prices for a symbol (for debugging)"""
        with self.lock:
            if symbol in self.symbol_strikes:
                return {
                    strike: {
                        'ce': data['ce_ltp'],
                        'pe': data['pe_ltp'],
                        'straddle': (data['ce_ltp'] + data['pe_ltp']) if (data['ce_ltp'] and data['pe_ltp']) else None
                    }
                    for strike, data in self.symbol_strikes[symbol].items()
                }
            return {}
    
    def merge_with_historical(self, historical_df: pd.DataFrame, symbol: str = None) -> pd.DataFrame:
        """
        Merge historical data with current forming candle.
        
        Logic:
        1. If historical data covers current candle's minute, use historical (more accurate)
        2. Only append live candle if it's for a minute not in historical
        3. Always update the last candle's close with live price for real-time feel
        """
        current = self.get_current_candle(symbol)
        
        if historical_df is None or len(historical_df) == 0:
            if current is not None:
                # No history, but we have live data! Start the chart.
                return pd.DataFrame([current])
            return historical_df
        
        if current is None:
            # Try to update with live price at least
            live_price = self.get_current_price(symbol)
            if live_price is not None:
                result = historical_df.copy()
                if not pd.api.types.is_datetime64_any_dtype(result['timestamp']):
                    result['timestamp'] = pd.to_datetime(result['timestamp'])
                
                # Check bounds before accessing index[-1]
                if len(result) > 0:
                    result.loc[result.index[-1], 'close'] = live_price
                    result.loc[result.index[-1], 'high'] = max(result['high'].iloc[-1], live_price)
                    result.loc[result.index[-1], 'low'] = min(result['low'].iloc[-1], live_price)
                return result
            return historical_df
        
        # Ensure timestamp is datetime
        if not pd.api.types.is_datetime64_any_dtype(historical_df['timestamp']):
            historical_df = historical_df.copy()
            historical_df['timestamp'] = pd.to_datetime(historical_df['timestamp'])
        
        last_historical_time = historical_df['timestamp'].iloc[-1]
        current_time = current['timestamp']
        
        # Normalize timestamps to timezone-naive for comparison
        # last_historical_time may be tz-aware (from pandas), current_time is tz-naive (from datetime.now())
        if hasattr(last_historical_time, 'tzinfo') and last_historical_time.tzinfo is not None:
            last_historical_time = last_historical_time.tz_localize(None)
        if hasattr(current_time, 'tzinfo') and current_time.tzinfo is not None:
            current_time = current_time.replace(tzinfo=None)
        
        # Check if historical already covers current minute
        last_hist_minute = last_historical_time.replace(second=0, microsecond=0)
        current_minute = current_time.replace(second=0, microsecond=0)
        
        if current_minute <= last_hist_minute:
            # Historical covers this minute - update close price only
            live_price = self.get_current_price(symbol)
            if live_price is not None:
                result = historical_df.copy()
                result.loc[result.index[-1], 'close'] = live_price
                result.loc[result.index[-1], 'high'] = max(result['high'].iloc[-1], live_price)
                result.loc[result.index[-1], 'low'] = min(result['low'].iloc[-1], live_price)
                return result
            return historical_df
        
        # Current is a new minute not in historical - append live candle
        current_row = pd.DataFrame([{
            'timestamp': current_time,
            'open': current['open'],
            'high': current['high'],
            'low': current['low'],
            'close': current['close'],
            'volume': current['volume']
        }])
        return pd.concat([historical_df, current_row], ignore_index=True)


# Global instance
straddle_candle_builder = StraddleCandleBuilder()
