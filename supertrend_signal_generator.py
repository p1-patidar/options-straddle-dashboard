"""
SuperTrend Signal Generator
Combines historical API data with real-time WebSocket data to generate trading signals
"""

import os
import sys
import time
import logging
from datetime import datetime, timedelta
from collections import deque
from threading import Thread, Lock
import pandas as pd
import numpy as np
from dotenv import load_dotenv

from SmartApi import SmartConnect
from SmartApi.smartWebSocketV2 import SmartWebSocketV2
from angel_initialisation import initialize_angel

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class SuperTrendSignalGenerator:
    """
    Real-time signal generator using SuperTrend indicator
    """
    
    def __init__(self, 
                 symbol_token="99926000",  # Nifty 50
                 exchange="NSE",
                 symbol_name="NIFTY50",
                 timeframe_minutes=5,
                 atr_period=10,
                 supertrend_multiplier=3,
                 lookback_days=7):
        """
        Initialize the signal generator
        
        Args:
            symbol_token: Token for the symbol to track
            exchange: Exchange name (NSE, BSE, etc.)
            symbol_name: Human-readable symbol name
            timeframe_minutes: Candle timeframe in minutes
            atr_period: Period for ATR calculation
            supertrend_multiplier: Multiplier for SuperTrend bands
            lookback_days: Days of historical data to fetch
        """
        load_dotenv(override=True)
        
        self.symbol_token = symbol_token
        self.exchange = exchange
        self.symbol_name = symbol_name
        self.timeframe_minutes = timeframe_minutes
        self.atr_period = atr_period
        self.supertrend_multiplier = supertrend_multiplier
        self.lookback_days = lookback_days
        
        # API credentials - Use Historical API for getCandleData (has separate rate limits)
        self.api_key = os.getenv("HISTORICAL_API_KEY") or os.getenv("ANGEL_KEY_SECRET")
        self.access_token = None
        self.refresh_token = None
        self.feed_token = None
        self.client_code = os.getenv("ANGEL_CLIENT_ID")
        
        # SmartAPI objects
        self.smart_api = None
        self.ws = None
        
        # Data storage
        self.candles_df = None  # Historical + formed candles
        self.current_candle = None  # Current incomplete candle from websocket
        self.candle_lock = Lock()
        
        # SuperTrend calculation results
        self.supertrend_data = None
        self.current_trend = None  # 'up' or 'down'
        self.last_signal = None  # 'BUY' or 'SELL'
        
        # WebSocket state
        self.ws_connected = False
        self.ws_thread = None
        
        # Reconciliation tracking
        self.last_reconciliation = None
        self.reconciliation_interval = 300  # 5 minutes
        
    def initialize_api(self):
        """Initialize SmartAPI connection and validate tokens"""
        logger.info("Initializing Angel Broking API...")
        
        # Run initialization to ensure valid tokens
        if not initialize_angel():
            logger.error("Failed to initialize Angel API")
            return False
        
        # Reload environment variables
        load_dotenv(override=True)
        # Use Historical API tokens (with fallback to legacy tokens)
        self.access_token = os.getenv("HISTORICAL_ACCESS_TOKEN") or os.getenv("ANGEL_ACCESS_TOKEN")
        self.refresh_token = os.getenv("HISTORICAL_REFRESH_TOKEN") or os.getenv("ANGEL_REFRESH_TOKEN")
        self.feed_token = os.getenv("HISTORICAL_FEED_TOKEN") or os.getenv("ANGEL_FEED_TOKEN")
        
        if not all([self.api_key, self.access_token, self.refresh_token, self.feed_token]):
            logger.error("Missing required tokens")
            return False
        
        # Initialize SmartConnect
        self.smart_api = SmartConnect(api_key=self.api_key)
        self.smart_api.setAccessToken(self.access_token)
        self.smart_api.setRefreshToken(self.refresh_token)
        
        logger.info("API initialized successfully")
        return True
    
    def fetch_historical_data(self):
        """Fetch historical candle data from API"""
        logger.info(f"Fetching {self.lookback_days} days of historical data...")
        
        to_date = datetime.now()
        from_date = to_date - timedelta(days=self.lookback_days)
        
        # Map timeframe to API interval
        interval_map = {
            1: "ONE_MINUTE",
            3: "THREE_MINUTE",
            5: "FIVE_MINUTE",
            15: "FIFTEEN_MINUTE",
            30: "THIRTY_MINUTE",
            60: "ONE_HOUR"
        }
        
        interval = interval_map.get(self.timeframe_minutes, "FIVE_MINUTE")
        
        historicParam = {
            "exchange": self.exchange,
            "symboltoken": self.symbol_token,
            "interval": interval,
            "fromdate": from_date.strftime("%Y-%m-%d %H:%M"),
            "todate": to_date.strftime("%Y-%m-%d %H:%M")
        }
        
        try:
            candle_data = self.smart_api.getCandleData(historicParam)
            
            if candle_data and candle_data.get('status'):
                candles = candle_data['data']
                if not candles:
                    logger.warning("No historical data returned")
                    return pd.DataFrame()
                
                # Create DataFrame
                columns = ["timestamp", "open", "high", "low", "close", "volume"]
                df = pd.DataFrame(candles, columns=columns)
                df['timestamp'] = pd.to_datetime(df['timestamp']).dt.tz_localize(None)
                
                # Ensure numeric types
                for col in ['open', 'high', 'low', 'close', 'volume']:
                    df[col] = pd.to_numeric(df[col], errors='coerce')
                
                logger.info(f"Fetched {len(df)} historical candles")
                return df
            else:
                logger.error(f"Failed to fetch historical data: {candle_data}")
                return pd.DataFrame()
                
        except Exception as e:
            logger.error(f"Error fetching historical data: {e}")
            return pd.DataFrame()
    
    def calculate_supertrend(self, df):
        """
        Calculate SuperTrend indicator
        
        Args:
            df: DataFrame with OHLC data
            
        Returns:
            DataFrame with added SuperTrend columns
        """
        if df is None or len(df) < self.atr_period:
            return df
        
        df = df.copy()
        
        # Calculate True Range
        df['prev_close'] = df['close'].shift(1)
        df['tr'] = df[['high', 'low', 'prev_close']].apply(
            lambda row: max(
                row['high'] - row['low'],
                abs(row['high'] - row['prev_close']) if pd.notna(row['prev_close']) else 0,
                abs(row['low'] - row['prev_close']) if pd.notna(row['prev_close']) else 0
            ),
            axis=1
        )
        
        # Calculate ATR using EMA
        df['atr'] = df['tr'].ewm(span=self.atr_period, adjust=False).mean()
        
        # Calculate basic bands
        df['hl_avg'] = (df['high'] + df['low']) / 2
        df['upper_band'] = df['hl_avg'] + (self.supertrend_multiplier * df['atr'])
        df['lower_band'] = df['hl_avg'] - (self.supertrend_multiplier * df['atr'])
        
        # Initialize SuperTrend columns
        df['supertrend'] = 0.0
        df['trend'] = 1  # 1 = uptrend, -1 = downtrend
        
        # Calculate SuperTrend
        for i in range(1, len(df)):
            # Adjust bands based on previous values
            if df.loc[i, 'close'] > df.loc[i-1, 'upper_band']:
                df.loc[i, 'lower_band'] = max(df.loc[i, 'lower_band'], df.loc[i-1, 'lower_band'])
            
            if df.loc[i, 'close'] < df.loc[i-1, 'lower_band']:
                df.loc[i, 'upper_band'] = min(df.loc[i, 'upper_band'], df.loc[i-1, 'upper_band'])
            
            # Determine trend
            if df.loc[i, 'close'] <= df.loc[i, 'upper_band']:
                df.loc[i, 'trend'] = -1
            elif df.loc[i, 'close'] >= df.loc[i, 'lower_band']:
                df.loc[i, 'trend'] = 1
            else:
                df.loc[i, 'trend'] = df.loc[i-1, 'trend']
            
            # Set SuperTrend line
            if df.loc[i, 'trend'] == 1:
                df.loc[i, 'supertrend'] = df.loc[i, 'lower_band']
            else:
                df.loc[i, 'supertrend'] = df.loc[i, 'upper_band']
        
        return df
    
    def detect_signals(self, df):
        """
        Detect BUY/SELL signals from SuperTrend
        
        Args:
            df: DataFrame with SuperTrend data
            
        Returns:
            Latest signal if any ('BUY', 'SELL', or None)
        """
        if df is None or len(df) < 2:
            return None
        
        # Check for trend change in last candle
        last_trend = df.iloc[-1]['trend']
        prev_trend = df.iloc[-2]['trend']
        
        signal = None
        if last_trend == 1 and prev_trend == -1:
            signal = 'BUY'
        elif last_trend == -1 and prev_trend == 1:
            signal = 'SELL'
        
        return signal
    
    def on_tick(self, ws, tick):
        """WebSocket tick callback"""
        try:
            # Extract LTP (Last Traded Price)
            if 'last_traded_price' in tick:
                ltp = tick['last_traded_price'] / 100.0  # Angel sends price * 100
                timestamp = datetime.now()
                
                self.update_current_candle(timestamp, ltp)
                
        except Exception as e:
            logger.error(f"Error processing tick: {e}")
    
    def on_open(self, ws):
        """WebSocket open callback"""
        logger.info("WebSocket connection opened")
        self.ws_connected = True
        
        # Subscribe to symbol using WebSocket V2 API
        correlation_id = "stream_1"
        mode = 1  # LTP mode
        token_list = [{
            "exchangeType": 1,  # NSE
            "tokens": [self.symbol_token]
        }]
        
        # Subscribe using WebSocket V2 API
        try:
            # Mode 1 = LTP, Mode 2 = Quote, Mode 3 = Snap Quote
            self.ws.subscribe(correlation_id, mode, token_list)
            logger.info(f"Subscribed to {self.symbol_name} ({self.symbol_token})")
        except Exception as e:
            logger.error(f"Subscription error: {e}")
    
    def on_error(self, ws, error):
        """WebSocket error callback"""
        logger.error(f"WebSocket error: {error}")
        self.ws_connected = False
    
    def on_close(self, ws, close_status_code=None, close_msg=None):
        """WebSocket close callback"""
        logger.info(f"WebSocket connection closed: {close_msg}")
        self.ws_connected = False
    
    def update_current_candle(self, timestamp, price):
        """Update the current candle with new tick data"""
        with self.candle_lock:
            # Determine current candle period
            candle_start = timestamp.replace(
                minute=(timestamp.minute // self.timeframe_minutes) * self.timeframe_minutes,
                second=0,
                microsecond=0
            )
            
            # Initialize new candle if needed
            if self.current_candle is None or self.current_candle['timestamp'] != candle_start:
                # If we have a previous candle, add it to the main dataframe
                if self.current_candle is not None:
                    self.finalize_current_candle()
                
                # Start new candle
                self.current_candle = {
                    'timestamp': candle_start,
                    'open': price,
                    'high': price,
                    'low': price,
                    'close': price,
                    'volume': 0
                }
                logger.debug(f"Started new candle at {candle_start}")
            else:
                # Update existing candle
                self.current_candle['high'] = max(self.current_candle['high'], price)
                self.current_candle['low'] = min(self.current_candle['low'], price)
                self.current_candle['close'] = price
    
    def finalize_current_candle(self):
        """Add the completed current candle to the main dataframe"""
        if self.current_candle is None:
            return
        
        new_candle = pd.DataFrame([self.current_candle])
        
        if self.candles_df is None or len(self.candles_df) == 0:
            self.candles_df = new_candle
        else:
            # Check if this candle already exists (from historical data)
            existing = self.candles_df[
                self.candles_df['timestamp'] == self.current_candle['timestamp']
            ]
            
            if len(existing) == 0:
                # New candle, add it
                self.candles_df = pd.concat([self.candles_df, new_candle], ignore_index=True)
                self.candles_df = self.candles_df.sort_values('timestamp').reset_index(drop=True)
                
                # Recalculate SuperTrend
                self.candles_df = self.calculate_supertrend(self.candles_df)
                
                # Check for signals
                signal = self.detect_signals(self.candles_df)
                if signal:
                    self.emit_signal(signal)
                
                logger.info(f"Finalized candle: {self.current_candle}")
    
    def emit_signal(self, signal):
        """Emit a trading signal"""
        if signal == self.last_signal:
            return  # Don't repeat the same signal
        
        self.last_signal = signal
        latest = self.candles_df.iloc[-1]
        
        logger.info("=" * 60)
        logger.info(f"🚨 SIGNAL: {signal} 🚨")
        logger.info(f"Time: {latest['timestamp']}")
        logger.info(f"Price: {latest['close']:.2f}")
        logger.info(f"SuperTrend: {latest['supertrend']:.2f}")
        logger.info(f"Trend: {'UP ⬆️' if latest['trend'] == 1 else 'DOWN ⬇️'}")
        logger.info("=" * 60)
    
    def reconcile_data(self):
        """Reconcile WebSocket data with historical API data"""
        logger.info("Reconciling data with API...")
        
        try:
            # Fetch latest historical data
            recent_data = self.fetch_historical_data()
            
            if recent_data is None or len(recent_data) == 0:
                logger.warning("No data received during reconciliation")
                return
            
            with self.candle_lock:
                # Replace candles with API data where available
                if self.candles_df is not None and len(self.candles_df) > 0:
                    # Merge on timestamp, preferring API data
                    self.candles_df = recent_data.copy()
                    
                    # Recalculate SuperTrend with fresh data
                    self.candles_df = self.calculate_supertrend(self.candles_df)
                    
                    logger.info(f"Reconciliation complete. Total candles: {len(self.candles_df)}")
                else:
                    self.candles_df = recent_data
                    self.candles_df = self.calculate_supertrend(self.candles_df)
            
            self.last_reconciliation = datetime.now()
            
        except Exception as e:
            logger.error(f"Error during reconciliation: {e}")
    
    def start_websocket(self):
        """Start WebSocket connection in a separate thread"""
        try:
            # Initialize WebSocket V2
            self.ws = SmartWebSocketV2(
                auth_token=self.access_token,
                api_key=self.api_key,
                client_code=self.client_code,
                feed_token=self.feed_token
            )
            
            # Set callbacks
            self.ws.on_open = self.on_open
            self.ws.on_data = self.on_tick
            self.ws.on_error = self.on_error
            self.ws.on_close = self.on_close
            
            # Connect (this is blocking)
            logger.info("Connecting to WebSocket...")
            self.ws.connect()
            
        except Exception as e:
            logger.error(f"WebSocket error: {e}")
            self.ws_connected = False
    
    def run(self):
        """Main execution loop"""
        logger.info("Starting SuperTrend Signal Generator...")
        logger.info(f"Symbol: {self.symbol_name} ({self.symbol_token})")
        logger.info(f"Timeframe: {self.timeframe_minutes} minutes")
        logger.info(f"ATR Period: {self.atr_period}")
        logger.info(f"Multiplier: {self.supertrend_multiplier}")
        
        # Initialize API
        if not self.initialize_api():
            logger.error("Failed to initialize API. Exiting.")
            return
        
        # Fetch initial historical data
        self.candles_df = self.fetch_historical_data()
        
        if self.candles_df is None or len(self.candles_df) == 0:
            logger.error("Failed to fetch historical data. Exiting.")
            return
        
        # Calculate initial SuperTrend
        self.candles_df = self.calculate_supertrend(self.candles_df)
        logger.info(f"Calculated SuperTrend on {len(self.candles_df)} candles")
        
        # Display latest data
        if len(self.candles_df) > 0:
            latest = self.candles_df.iloc[-1]
            logger.info(f"Latest candle: {latest['timestamp']} | Close: {latest['close']:.2f} | Trend: {'UP' if latest['trend'] == 1 else 'DOWN'}")
        
        # Start WebSocket in separate thread
        self.ws_thread = Thread(target=self.start_websocket, daemon=True)
        self.ws_thread.start()
        
        # Wait for WebSocket to connect
        time.sleep(3)
        
        # Main loop
        logger.info("Entering main monitoring loop...")
        self.last_reconciliation = datetime.now()
        
        try:
            while True:
                # Check if reconciliation is needed
                if (datetime.now() - self.last_reconciliation).seconds >= self.reconciliation_interval:
                    self.reconcile_data()
                
                # Print status every minute
                with self.candle_lock:
                    if self.current_candle:
                        logger.info(
                            f"Current: {self.current_candle['timestamp'].strftime('%H:%M')} | "
                            f"O:{self.current_candle['open']:.2f} "
                            f"H:{self.current_candle['high']:.2f} "
                            f"L:{self.current_candle['low']:.2f} "
                            f"C:{self.current_candle['close']:.2f}"
                        )
                
                time.sleep(60)  # Status update every minute
                
        except KeyboardInterrupt:
            logger.info("Shutting down...")
            if self.ws:
                self.ws.close()


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description='SuperTrend Signal Generator')
    parser.add_argument('--symbol-token', default='99926000', help='Symbol token')
    parser.add_argument('--exchange', default='NSE', help='Exchange')
    parser.add_argument('--symbol-name', default='NIFTY50', help='Symbol name')
    parser.add_argument('--timeframe', type=int, default=5, help='Timeframe in minutes')
    parser.add_argument('--atr-period', type=int, default=10, help='ATR period')
    parser.add_argument('--multiplier', type=float, default=3, help='SuperTrend multiplier')
    parser.add_argument('--lookback-days', type=int, default=7, help='Days of historical data')
    
    args = parser.parse_args()
    
    generator = SuperTrendSignalGenerator(
        symbol_token=args.symbol_token,
        exchange=args.exchange,
        symbol_name=args.symbol_name,
        timeframe_minutes=args.timeframe,
        atr_period=args.atr_period,
        supertrend_multiplier=args.multiplier,
        lookback_days=args.lookback_days
    )
    
    generator.run()


if __name__ == "__main__":
    main()
