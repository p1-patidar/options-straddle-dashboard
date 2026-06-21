import logging
import threading
from datetime import datetime
import pandas as pd

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class CandleManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(CandleManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        
        self.candles = {} # Map of token -> current_candle dict
        self.lock = threading.Lock()
        self._initialized = True

    def on_tick(self, tick):
        """Process incoming tick"""
        try:
            if 'token' not in tick or 'last_traded_price' not in tick:
                return

            token = tick['token']
            ltp = tick['last_traded_price'] / 100.0 # Angel sends price * 100
            timestamp = datetime.now() # Use server time for candle formation

            with self.lock:
                if token not in self.candles:
                    self._start_new_candle(token, timestamp, ltp)
                else:
                    candle = self.candles[token]
                    # Check if minute changed
                    if timestamp.minute != candle['timestamp'].minute:
                        # Finalize old candle (conceptually, we just overwrite it with new one for now)
                        # In a full system, we'd save the old one to a DB or list
                        self._start_new_candle(token, timestamp, ltp)
                    else:
                        # Update existing
                        candle['high'] = max(candle['high'], ltp)
                        candle['low'] = min(candle['low'], ltp)
                        candle['close'] = ltp
                        candle['volume'] += 1 # Tick count for now
                        # Open remains same
        except Exception as e:
            logger.error(f"Error processing tick in CandleManager: {e}")

    def _start_new_candle(self, token, timestamp, price):
        # Align to minute start
        candle_start = timestamp.replace(second=0, microsecond=0)
        self.candles[token] = {
            'timestamp': candle_start,
            'open': price,
            'high': price,
            'low': price,
            'close': price,
            'volume': 1
        }

    def get_latest_candle(self, token):
        with self.lock:
            return self.candles.get(token)

    def reconcile_token(self, token: str, fetch_history_func):
        """
        Reconcile local candles with official history
        """
        try:
            # Fetch last 15 minutes of history
            history = fetch_history_func(token)
            if not history:
                return
            
            # Log reconciliation check
            print(f"Reconciling token {token}: Fetched {len(history)} candles.")
            if history:
                last_hist = history[-1]
                print(f"  Official Last: {last_hist['time']} C={last_hist['close']}")
                
                with self.lock:
                    if token in self.candles:
                        curr = self.candles[token]
                        print(f"  Local Current: {curr['timestamp']} C={curr['close']}")
                        
                        # Logic to correct local state would go here
                        # For example, if local candle is 'closed' (time passed) but differs from history,
                        # we could update it. But we only store the *current* candle.
                        # So we can only validate the current candle's 'open' against previous close?
                        # Or if the current candle timestamp < last history timestamp, we are lagging!
                        
                        # Check lag
                        # History time is usually start of minute.
                        # Local time is start of minute.
                        # If history has 12:45 and local is 12:45, we are in sync.
                        pass
                    
        except Exception as e:
            print(f"Reconciliation failed for {token}: {e}")

# Global instance
candle_manager = CandleManager()
