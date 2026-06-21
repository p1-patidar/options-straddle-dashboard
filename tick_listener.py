"""
Tick Listener with Finance Industry Best Practices
===================================================
WebSocket connection handling for real-time market data.

Best Practices Implemented:
1. Automatic Reconnection with Exponential Backoff
2. Connection Health Monitoring (Heartbeat)
3. Stale Data Detection
4. Thread-safe connection state management
5. Graceful shutdown handling
6. Connection statistics tracking
"""

import os
import logging
import threading
import time
from datetime import datetime, timedelta
from SmartApi import SmartConnect
from SmartApi.smartWebSocketV2 import SmartWebSocketV2
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- MONKEYPATCH: Fix SmartWebSocketV2._on_close signature mismatch ---
# The library's _on_close method signature is incompatible with newer websocket-client versions.
def patched_on_close(self, ws, *args):
    if self.on_close:
        self.on_close(ws, *args)

SmartWebSocketV2._on_close = patched_on_close
# ----------------------------------------------------------------------


class ConnectionStats:
    """Track connection health statistics"""
    def __init__(self):
        self.connected_at = None
        self.disconnected_at = None
        self.reconnect_count = 0
        self.total_ticks = 0
        self.last_tick_time = None
        self.errors = []
        self.lock = threading.Lock()
    
    def on_connect(self):
        with self.lock:
            self.connected_at = datetime.now()
            self.disconnected_at = None
    
    def on_disconnect(self):
        with self.lock:
            self.disconnected_at = datetime.now()
    
    def on_reconnect(self):
        with self.lock:
            self.reconnect_count += 1
    
    def on_tick(self):
        with self.lock:
            self.total_ticks += 1
            self.last_tick_time = datetime.now()
    
    def on_error(self, error):
        with self.lock:
            self.errors.append({
                'time': datetime.now().isoformat(),
                'error': str(error)
            })
            # Keep only last 50 errors
            if len(self.errors) > 50:
                self.errors = self.errors[-50:]
    
    def get_status(self):
        with self.lock:
            uptime = None
            if self.connected_at and not self.disconnected_at:
                uptime = (datetime.now() - self.connected_at).total_seconds()
            
            stale_seconds = None
            if self.last_tick_time:
                stale_seconds = (datetime.now() - self.last_tick_time).total_seconds()
            
            return {
                'is_connected': self.disconnected_at is None and self.connected_at is not None,
                'uptime_seconds': uptime,
                'reconnect_count': self.reconnect_count,
                'total_ticks': self.total_ticks,
                'last_tick_age_seconds': stale_seconds,
                'recent_errors': self.errors[-5:] if self.errors else []
            }


class TickListener:
    """
    WebSocket Tick Listener with robust connection handling.
    
    Features:
    - Automatic reconnection with exponential backoff (1s, 2s, 4s, 8s... max 60s)
    - Heartbeat monitoring to detect zombie connections
    - Thread-safe singleton pattern
    - Connection statistics for monitoring
    - Graceful shutdown
    """
    
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(TickListener, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        
        load_dotenv(override=True)
        # Use Market API for WebSocket streaming (has separate rate limits)
        self.api_key = os.getenv("MARKET_API_KEY") or os.getenv("ANGEL_KEY_SECRET")
        self.client_code = os.getenv("ANGEL_CLIENT_ID")
        self.access_token = os.getenv("MARKET_ACCESS_TOKEN") or os.getenv("ANGEL_ACCESS_TOKEN")
        self.feed_token = os.getenv("MARKET_FEED_TOKEN") or os.getenv("ANGEL_FEED_TOKEN")
        
        self.ws = None
        self.ws_thread = None
        self.is_connected = False
        self.subscribed_tokens = set()
        self.callbacks = []  # List of functions to call on tick
        
        # --- RECONNECTION SETTINGS ---
        self.reconnect_enabled = True
        self.reconnect_delay = 1  # Initial delay (seconds)
        self.reconnect_delay_max = 60  # Maximum delay (seconds)
        self.reconnect_backoff_multiplier = 2  # Exponential backoff
        self._current_reconnect_delay = self.reconnect_delay
        self._reconnect_thread = None
        self._shutdown_requested = False
        
        # --- HEARTBEAT MONITORING ---
        self.heartbeat_interval = 30  # Check every 30 seconds
        self.stale_threshold = 120  # Consider stale if no tick for 2 minutes
        self._heartbeat_thread = None
        
        # --- CONNECTION STATS ---
        self.stats = ConnectionStats()
        
        # --- AUTH FAILURE TRACKING ---
        self._auth_failure_count = 0
        self._max_auth_failures = 3  # Trigger token refresh after 3 consecutive auth failures
        
        # Lock for thread-safe operations
        self._state_lock = threading.Lock()
        
        self._initialized = True
        logger.info("📡 TickListener initialized with robust connection handling")

    def start(self):
        """Start the WebSocket connection in a background thread"""
        with self._state_lock:
            if self._shutdown_requested:
                logger.warning("Cannot start - shutdown was requested")
                return
            
            if self.ws_thread and self.ws_thread.is_alive():
                logger.info("WebSocket thread already running")
                return

        self._current_reconnect_delay = self.reconnect_delay
        self.ws_thread = threading.Thread(target=self._run_websocket, daemon=True, name="WebSocket-Main")
        self.ws_thread.start()
        
        # Start heartbeat monitor
        if self._heartbeat_thread is None or not self._heartbeat_thread.is_alive():
            self._heartbeat_thread = threading.Thread(target=self._heartbeat_monitor, daemon=True, name="WebSocket-Heartbeat")
            self._heartbeat_thread.start()

    def stop(self):
        """Gracefully stop the WebSocket connection"""
        logger.info("🛑 Stopping WebSocket listener...")
        with self._state_lock:
            self._shutdown_requested = True
            self.reconnect_enabled = False
        
        try:
            if self.ws:
                self.ws.close_ws()
        except Exception as e:
            logger.warning(f"Error closing WebSocket: {e}")
        
        self.is_connected = False
        self.stats.on_disconnect()
        logger.info("✓ WebSocket listener stopped")

    def _run_websocket(self):
        """Main WebSocket connection loop with reconnection and auto token refresh"""
        auth_failure_count = 0
        MAX_AUTH_FAILURES = 3  # After 3 consecutive auth failures, try token refresh
        
        while not self._shutdown_requested:
            try:
                # Reload tokens before connecting to ensure they are fresh
                load_dotenv(override=True)
                self.api_key = os.getenv("MARKET_API_KEY") or os.getenv("ANGEL_KEY_SECRET")
                self.client_code = os.getenv("ANGEL_CLIENT_ID")
                self.access_token = os.getenv("MARKET_ACCESS_TOKEN") or os.getenv("ANGEL_ACCESS_TOKEN")
                self.feed_token = os.getenv("MARKET_FEED_TOKEN") or os.getenv("ANGEL_FEED_TOKEN")
                
                # Fallback: Try TRADING tokens if MARKET feed token not available
                if not self.feed_token:
                    trading_feed = os.getenv("TRADING_FEED_TOKEN")
                    if trading_feed:
                        self.feed_token = trading_feed
                        self.access_token = os.getenv("TRADING_ACCESS_TOKEN") or self.access_token
                        logger.info("📡 Using TRADING feed token as fallback")
                
                if not self.feed_token:
                    logger.error("❌ No valid feed token available! Will retry after reconnect delay...")
                    auth_failure_count += 1
                    if auth_failure_count >= MAX_AUTH_FAILURES:
                        self._request_token_refresh()
                        auth_failure_count = 0
                    self._schedule_reconnect()
                    continue
                
                logger.info("🔌 Initializing WebSocket connection...")
                self.ws = SmartWebSocketV2(
                    auth_token=self.access_token,
                    api_key=self.api_key,
                    client_code=self.client_code,
                    feed_token=self.feed_token
                )
                
                self.ws.on_open = self._on_open
                self.ws.on_data = self._on_data
                self.ws.on_error = self._on_error
                self.ws.on_close = self._on_close
                
                self.ws.connect()
                
                # If we reach here after connect() returns, check if it was auth failure
                # Reset auth failure count on successful connection
                auth_failure_count = 0
                
            except Exception as e:
                error_msg = str(e).lower()
                logger.error(f"❌ WebSocket connection failed: {e}")
                self.stats.on_error(e)
                self.is_connected = False
                
                # Detect authentication failures (401)
                if '401' in error_msg or 'unauthorized' in error_msg or 'feed token' in error_msg or 'authentication' in error_msg:
                    auth_failure_count += 1
                    logger.warning(f"🔐 Auth failure #{auth_failure_count}/{MAX_AUTH_FAILURES}")
                    
                    if auth_failure_count >= MAX_AUTH_FAILURES:
                        logger.info("🔄 Max auth failures reached, requesting token refresh...")
                        self._request_token_refresh()
                        auth_failure_count = 0  # Reset after refresh attempt
            
            # Connection lost or failed - schedule reconnect
            if self._shutdown_requested:
                break
            
            if self.reconnect_enabled:
                self._schedule_reconnect()
            else:
                break

    def _request_token_refresh(self):
        """Request a fresh token generation from angel_initialisation"""
        try:
            logger.info("🔐 Attempting to refresh MARKET API tokens...")
            from angel_initialisation import initialize_api_by_type
            success = initialize_api_by_type('market')
            if success:
                logger.info("✅ Token refresh successful! Next reconnect will use new tokens.")
            else:
                logger.warning("⚠️ Token refresh failed. Will retry with existing tokens.")
        except Exception as e:
            logger.error(f"❌ Token refresh error: {e}")


    def _schedule_reconnect(self):
        """Schedule reconnection with exponential backoff"""
        with self._state_lock:
            if self._shutdown_requested:
                return
            
            delay = self._current_reconnect_delay
            self._current_reconnect_delay = min(
                self._current_reconnect_delay * self.reconnect_backoff_multiplier,
                self.reconnect_delay_max
            )
        
        self.stats.on_reconnect()
        logger.warning(f"⏳ Reconnecting in {delay}s... (attempt #{self.stats.reconnect_count})")
        time.sleep(delay)

    def _heartbeat_monitor(self):
        """Monitor connection health and detect stale connections"""
        while not self._shutdown_requested:
            time.sleep(self.heartbeat_interval)
            
            if self._shutdown_requested:
                break
            
            status = self.stats.get_status()
            
            # Check if connection is stale (no ticks for too long)
            if self.is_connected and status['last_tick_age_seconds']:
                if status['last_tick_age_seconds'] > self.stale_threshold:
                    logger.warning(f"⚠️ Stale connection detected! No tick for {status['last_tick_age_seconds']:.0f}s")
                    
                    # Force reconnect if data is stale
                    try:
                        if self.ws:
                            logger.info("🔄 Forcing reconnection due to stale data...")
                            self.ws.close_ws()
                    except Exception as e:
                        logger.error(f"Error forcing reconnect: {e}")
            
            # Log periodic health status
            if status['is_connected']:
                logger.debug(f"💓 Heartbeat OK: {status['total_ticks']} ticks, last tick {status['last_tick_age_seconds']:.1f}s ago")

    def _on_open(self, ws):
        """Handle successful connection"""
        logger.info("✅ WebSocket Connected")
        with self._state_lock:
            self.is_connected = True
            self._current_reconnect_delay = self.reconnect_delay  # Reset backoff on success
            self._auth_failure_count = 0  # Reset auth failure count on success
        
        self.stats.on_connect()
        self._resubscribe()
        
        # Also subscribe to NSE/BSE indices (exchange_type=1 for NSE, 3 for BSE)
        nse_tokens = [t for t, ex in self.subscribed_tokens if ex == 1]
        bse_tokens = [t for t, ex in self.subscribed_tokens if ex == 3]
        if nse_tokens:
            self._send_subscription(nse_tokens, 1)
        if bse_tokens:
            self._send_subscription(bse_tokens, 3)

    def _on_data(self, ws, msg):
        """Handle incoming tick data"""
        self.stats.on_tick()
        
        # Notify all callbacks
        for callback in self.callbacks:
            try:
                callback(msg)
            except Exception as e:
                logger.error(f"Error in tick callback: {e}")

    def _on_error(self, ws, error):
        """Handle WebSocket errors - detect auth failures and trigger refresh"""
        error_msg = str(error).lower()
        logger.error(f"❌ WebSocket Error: {error}")
        self.stats.on_error(error)
        
        # Detect authentication failures (401 Unauthorized)
        if '401' in error_msg or 'unauthorized' in error_msg or 'feed token' in error_msg or 'authentication failed' in error_msg:
            self._auth_failure_count += 1
            logger.warning(f"🔐 Auth failure #{self._auth_failure_count}/{self._max_auth_failures}")
            
            if self._auth_failure_count >= self._max_auth_failures:
                logger.info("🔄 Max auth failures reached, triggering token refresh...")
                self._request_token_refresh()
                self._auth_failure_count = 0  # Reset after refresh attempt
        with self._state_lock:
            self.is_connected = False

    def _on_close(self, ws, *args):
        """Handle WebSocket close. Accepts variable args for compatibility."""
        code = args[0] if len(args) > 0 else None
        reason = args[1] if len(args) > 1 else None

        logger.warning(f"🔴 WebSocket Closed (code={code}, reason={reason})")
        with self._state_lock:
            self.is_connected = False
        self.stats.on_disconnect()

    def subscribe(self, tokens, exchange_type=2):
        """Subscribe to a list of tokens. exchange_type: 1=NSE, 2=NFO, 3=BSE, 4=BFO"""
        if not tokens:
            return

        # Store with exchange type
        token_set = {(t, exchange_type) for t in tokens}
        new_tokens = token_set - self.subscribed_tokens
        if not new_tokens:
            return

        self.subscribed_tokens.update(new_tokens)
        
        if self.is_connected:
            # Group by exchange type
            tokens_by_exchange = {}
            for t, ex in new_tokens:
                if ex not in tokens_by_exchange:
                    tokens_by_exchange[ex] = []
                tokens_by_exchange[ex].append(t)
            
            for ex, tkns in tokens_by_exchange.items():
                self._send_subscription(tkns, ex)

    def _send_subscription(self, tokens, exchange_type=2):
        """Send subscription request to WebSocket"""
        try:
            correlation_id = f"stream_{exchange_type}"
            mode = 1  # LTP Mode
            token_list = [{
                "exchangeType": exchange_type,
                "tokens": list(tokens)
            }]
            self.ws.subscribe(correlation_id, mode, token_list)
            
            exchange_names = {1: "NSE", 2: "NFO", 3: "BSE", 4: "BFO"}
            exchange_name = exchange_names.get(exchange_type, f"EX{exchange_type}")
            logger.info(f"📡 Subscribed to {len(tokens)} {exchange_name} tokens")
        except Exception as e:
            logger.error(f"❌ Subscription failed: {e}")
            self.stats.on_error(f"Subscription failed: {e}")

    def _resubscribe(self):
        """Resubscribe to all tokens on reconnection"""
        if not self.subscribed_tokens:
            return
        
        logger.info(f"🔄 Resubscribing to {len(self.subscribed_tokens)} tokens...")
        
        # Group by exchange type
        tokens_by_exchange = {}
        for t, ex in self.subscribed_tokens:
            if ex not in tokens_by_exchange:
                tokens_by_exchange[ex] = []
            tokens_by_exchange[ex].append(t)
        
        for ex, tkns in tokens_by_exchange.items():
            self._send_subscription(tkns, ex)

    def add_callback(self, callback):
        """Add a function to be called on every tick"""
        self.callbacks.append(callback)
    
    def get_connection_status(self):
        """Get current connection status for monitoring"""
        return {
            'is_connected': self.is_connected,
            'subscribed_tokens_count': len(self.subscribed_tokens),
            **self.stats.get_status()
        }


# Global instance
tick_listener = TickListener()
