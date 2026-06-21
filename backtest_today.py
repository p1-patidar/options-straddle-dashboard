"""
Backtest Today's Trading Data
=============================
Replays today's historical underlying + straddle data and simulates
trading decisions using the InterpretationEngine and StrategyManager.

Output: Trade log with Entry, Exit, and P&L.
"""
import json
import os
import glob
from datetime import datetime
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from interpretation_engine import InterpretationEngine, TradingSignal, SignalType
from strategy_manager import StrategyManager, ShortStraddleStrategy, TradeAction
from paper_trading_engine import PaperTradingEngine, TradePosition

# =============================================================================
# Configuration
# =============================================================================
DATA_DIR = r"c:\Users\patid\Desktop\smart_api_app\cache\straddle_data"
SYMBOL = "NIFTY"
TARGET_DATE = "2025-12-12"  # Change to desired date

# Stop Loss Threshold (for Short Straddle)
SL_PERCENT = 0.15  # 15%

# =============================================================================
# Data Loading
# =============================================================================
def load_json_data(filepath):
    """Load JSON data from file."""
    with open(filepath, 'r') as f:
        return json.load(f)

def find_files(pattern):
    """Find files matching pattern, sorted by modification time."""
    files = glob.glob(pattern)
    files.sort(key=os.path.getmtime, reverse=True)
    return files

def load_today_data():
    """Load underlying and straddle data for the target date."""
    # Underlying
    u_pattern = os.path.join(DATA_DIR, f"underlying_{SYMBOL}_1min_{TARGET_DATE}.json")
    u_files = glob.glob(u_pattern)
    if not u_files:
        print(f"❌ No underlying data found for {SYMBOL} on {TARGET_DATE}")
        return None, None
    
    u_data = load_json_data(u_files[0])
    underlying_candles = u_data.get('data', [])
    print(f"✅ Loaded {len(underlying_candles)} underlying candles")
    
    # Straddle (Rolling)
    s_pattern = os.path.join(DATA_DIR, f"rolling_{SYMBOL}_*_1min_{TARGET_DATE}.json")
    s_files = glob.glob(s_pattern)
    if not s_files:
        print(f"❌ No straddle data found for {SYMBOL} on {TARGET_DATE}")
        return underlying_candles, None
    
    s_data = load_json_data(s_files[0])
    straddle_candles = s_data.get('data', [])
    print(f"✅ Loaded {len(straddle_candles)} straddle candles")
    
    return underlying_candles, straddle_candles

# =============================================================================
# Simulation Engine
# =============================================================================
class BacktestEngine:
    def __init__(self):
        # Paper Trading Engine (Isolated for Backtest)
        self.engine = PaperTradingEngine(initial_capital=1000000.0, data_dir="backtest_data")
        self.strategy = ShortStraddleStrategy()
        self.interpretation_engine = InterpretationEngine()
        
        # Trade Log
        self.trade_log = []
        self.signals_log = []
    
    def run(self, underlying_candles, straddle_candles):
        """Replay candle data and execute strategy."""
        print("\n" + "="*60)
        print("🚀 Starting Backtest...")
        print("="*60)
        
        # Align candles by timestamp
        straddle_map = {c['timestamp']: c for c in straddle_candles}
        
        # Build Candle History Windows
        u_history = []
        s_history = []
        
        for i, u_candle in enumerate(underlying_candles):
            ts = u_candle['timestamp']
            s_candle = straddle_map.get(ts)
            
            if not s_candle:
                continue  # Skip if no matching straddle data
            
            # Add to history
            u_history.append(u_candle)
            s_history.append(s_candle)
            
            # Need at least 5 candles for analysis
            if len(u_history) < 5:
                continue
            
            # --- Generate Signal ---
            # Prepare data for InterpretationEngine
            # It expects candle dicts with 'open', 'high', 'low', 'close'
            signal = self._generate_signal(u_history[-15:], s_history[-15:], s_candle)
            
            if signal:
                self.signals_log.append({
                    'timestamp': ts,
                    'signal': signal.signal_type.name,
                    'title': signal.title
                })
            
            # --- Evaluate Strategy ---
            market_state = {
                'symbol': SYMBOL,
                'underlying_price': s_candle.get('spot', u_candle['close']),
                'ce_ltp': s_candle['close'] / 2,  # Approximation (half of straddle)
                'pe_ltp': s_candle['close'] / 2
            }
            
            actions = self.strategy.evaluate(market_state, signal, self.engine.open_positions)
            
            # --- Execute Actions ---
            for action in actions:
                self._execute_action(action, ts, market_state)
        
        # --- End of Day: Close All Positions ---
        self._close_all_positions(underlying_candles[-1]['timestamp'], straddle_candles[-1]['close'])
        
        # --- Print Results ---
        self._print_results()
    
    def _generate_signal(self, u_candles, s_candles, current_s):
        """Generate a signal based on recent candle history."""
        if len(u_candles) < 5 or len(s_candles) < 5:
            return None
        
        # Simple Signal Logic (Mirroring InterpretationEngine concepts)
        # Check Straddle Direction
        s_change = (s_candles[-1]['close'] - s_candles[-5]['close']) / s_candles[-5]['close']
        u_change = (u_candles[-1]['close'] - u_candles[-5]['close']) / u_candles[-5]['close']
        
        # IV Burst: Straddle UP > 3% while Underlying Flat
        if s_change > 0.03 and abs(u_change) < 0.002:
            return TradingSignal(
                timestamp=datetime.now(),
                signal_type=SignalType.IV_BURST,
                severity="high",
                title="⚠️ IV Burst Detected",
                interpretation="Premiums spiking without underlying move",
                action="EXIT ALL",
                underlying_direction="flat",
                straddle_direction="up",
                underlying_price=u_candles[-1]['close'],
                straddle_price=s_candles[-1]['close'],
                ce_price=s_candles[-1]['close'] / 2,
                pe_price=s_candles[-1]['close'] / 2
            )
        
        # Ultra Bullish Sellers: Both Falling
        if s_change < -0.02 and u_change < -0.001:
            return TradingSignal(
                timestamp=datetime.now(),
                signal_type=SignalType.ULTRA_BULLISH_SELLERS,
                severity="high",
                title="🟢 Ultra Bullish for Sellers",
                interpretation="Premiums melting with falling/flat market",
                action="SELL STRADDLE",
                underlying_direction="down",
                straddle_direction="down",
                underlying_price=u_candles[-1]['close'],
                straddle_price=s_candles[-1]['close'],
                ce_price=s_candles[-1]['close'] / 2,
                pe_price=s_candles[-1]['close'] / 2
            )
        
        # Neutral
        return TradingSignal(
            timestamp=datetime.now(),
            signal_type=SignalType.NEUTRAL,
            severity="low",
            title="😐 Neutral",
            interpretation="No clear signal",
            action="WAIT",
            underlying_direction="flat",
            straddle_direction="flat",
            underlying_price=u_candles[-1]['close'],
            straddle_price=s_candles[-1]['close'],
            ce_price=s_candles[-1]['close'] / 2,
            pe_price=s_candles[-1]['close'] / 2
        )
    
    def _execute_action(self, action: TradeAction, timestamp, market_state):
        """Execute a trade action."""
        if action.action_type == "ENTRY":
            price = market_state['ce_ltp'] if action.option_type == "CE" else market_state['pe_ltp']
            success = self.engine.execute_entry(
                symbol=action.symbol,
                strike=action.strike,
                option_type=action.option_type,
                price=price,
                quantity=action.quantity,
                strategy=action.strategy_name or "BacktestShortStraddle",
                side=action.side
            )
            if success:
                self.trade_log.append({
                    'timestamp': timestamp,
                    'action': 'ENTRY',
                    'symbol': action.symbol,
                    'strike': action.strike,
                    'option_type': action.option_type,
                    'price': price,
                    'quantity': action.quantity,
                    'side': action.side,
                    'reason': action.reason
                })
                print(f"📥 [{timestamp}] ENTRY: {action.side} {action.symbol} {action.strike} {action.option_type} @ {price:.2f}")
        
        elif action.action_type == "EXIT":
            # Find position and exit
            for i, pos in enumerate(self.engine.open_positions):
                if pos.symbol == action.symbol and pos.strike_price == action.strike and pos.option_type == action.option_type:
                    exit_price = market_state['ce_ltp'] if action.option_type == "CE" else market_state['pe_ltp']
                    self.engine.execute_exit(i, exit_price, action.reason)
                    self.trade_log.append({
                        'timestamp': timestamp,
                        'action': 'EXIT',
                        'symbol': action.symbol,
                        'strike': action.strike,
                        'option_type': action.option_type,
                        'price': exit_price,
                        'quantity': action.quantity,
                        'reason': action.reason
                    })
                    print(f"📤 [{timestamp}] EXIT: {action.symbol} {action.strike} {action.option_type} @ {exit_price:.2f} - {action.reason}")
                    break
    
    def _close_all_positions(self, timestamp, final_straddle_price):
        """Close all open positions at end of day."""
        while self.engine.open_positions:
            pos = self.engine.open_positions[0]
            exit_price = final_straddle_price / 2  # Approximate
            self.engine.execute_exit(0, exit_price, "End of Day Close")
            self.trade_log.append({
                'timestamp': timestamp,
                'action': 'EXIT',
                'symbol': pos.symbol,
                'strike': pos.strike_price,
                'option_type': pos.option_type,
                'price': exit_price,
                'quantity': pos.quantity,
                'reason': "End of Day Close"
            })
            print(f"🔴 [{timestamp}] EOD EXIT: {pos.symbol} {pos.strike_price} {pos.option_type} @ {exit_price:.2f}")
    
    def _print_results(self):
        """Print backtest results summary."""
        print("\n" + "="*60)
        print("📊 BACKTEST RESULTS")
        print("="*60)
        
        # Trade Summary
        entries = [t for t in self.trade_log if t['action'] == 'ENTRY']
        exits = [t for t in self.trade_log if t['action'] == 'EXIT']
        
        print(f"\n📈 Total Entries: {len(entries)}")
        print(f"📉 Total Exits: {len(exits)}")
        
        # P&L Summary
        total_pnl = sum(t.pnl for t in self.engine.trade_history)
        print(f"\n💰 Total Realized P&L: ₹{total_pnl:,.2f}")
        print(f"💼 Final Balance: ₹{self.engine.current_balance:,.2f}")
        
        # Signal Summary
        signal_counts = {}
        for s in self.signals_log:
            sig = s['signal']
            signal_counts[sig] = signal_counts.get(sig, 0) + 1
        
        print("\n🔔 Signals Detected:")
        for sig, count in signal_counts.items():
            print(f"   - {sig}: {count}")
        
        # Trade Details
        if self.engine.trade_history:
            print("\n📜 Trade History:")
            for t in self.engine.trade_history:
                print(f"   {t.symbol} {t.strike_price} {t.option_type}: Entry={t.entry_price:.2f}, Exit={t.exit_price:.2f}, P&L=₹{t.pnl:,.2f}")

# =============================================================================
# Main
# =============================================================================
if __name__ == "__main__":
    # Ensure backtest data dir exists
    os.makedirs("backtest_data", exist_ok=True)
    
    # Load Data
    underlying, straddle = load_today_data()
    
    if underlying is None or straddle is None:
        print("❌ Failed to load data. Exiting.")
        exit(1)
    
    # Run Backtest
    bt = BacktestEngine()
    bt.run(underlying, straddle)
