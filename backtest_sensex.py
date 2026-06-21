"""
Backtest SENSEX (Standalone)
============================
Standalone script to backtest SENSEX without import issues.
"""
import json
import os
import glob
import shutil
from datetime import datetime
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from interpretation_engine import TradingSignal, SignalType
from strategy_manager import ShortStraddleStrategy, TradeAction
from paper_trading_engine import PaperTradingEngine

# =============================================================================
# Configuration
# =============================================================================
DATA_DIR = r"c:\Users\patid\Desktop\smart_api_app\cache\straddle_data"
SYMBOL = "SENSEX"
TARGET_DATE = "2025-12-12"

# Backtest Data Dir (Isolated)
BACKTEST_DIR = "backtest_sensex_data"
if os.path.exists(BACKTEST_DIR):
    shutil.rmtree(BACKTEST_DIR)
os.makedirs(BACKTEST_DIR, exist_ok=True)

# =============================================================================
# Data Loading
# =============================================================================
def load_json_data(filepath):
    with open(filepath, 'r') as f:
        return json.load(f)

def load_data():
    """Load underlying and straddle data."""
    # Underlying
    u_pattern = os.path.join(DATA_DIR, f"underlying_{SYMBOL}_1min_{TARGET_DATE}.json")
    u_files = glob.glob(u_pattern)
    if not u_files:
        print(f"❌ No underlying data for {SYMBOL} on {TARGET_DATE}")
        return None, None
    
    u_data = load_json_data(u_files[0])
    underlying = u_data.get('data', [])
    print(f"✅ Loaded {len(underlying)} underlying candles from {os.path.basename(u_files[0])}")
    
    # Straddle
    s_pattern = os.path.join(DATA_DIR, f"rolling_{SYMBOL}_*_1min_{TARGET_DATE}.json")
    s_files = glob.glob(s_pattern)
    if not s_files:
        print(f"❌ No straddle data for {SYMBOL} on {TARGET_DATE}")
        print(f"   Pattern used: {s_pattern}")
        return underlying, None
    
    s_data = load_json_data(s_files[0])
    straddle = s_data.get('data', [])
    print(f"✅ Loaded {len(straddle)} straddle candles from {os.path.basename(s_files[0])}")
    
    return underlying, straddle

# =============================================================================
# Backtest Engine
# =============================================================================
class BacktestEngine:
    def __init__(self):
        self.engine = PaperTradingEngine(initial_capital=1000000.0, data_dir=BACKTEST_DIR)
        self.strategy = ShortStraddleStrategy()
        self.trade_log = []
        self.signals_log = []
    
    def run(self, underlying_candles, straddle_candles):
        print("\n" + "="*60)
        print(f"🚀 Starting {SYMBOL} Backtest ({TARGET_DATE})...")
        print("="*60)
        
        straddle_map = {c['timestamp']: c for c in straddle_candles}
        u_history, s_history = [], []
        
        for u_candle in underlying_candles:
            ts = u_candle['timestamp']
            s_candle = straddle_map.get(ts)
            if not s_candle:
                continue
            
            u_history.append(u_candle)
            s_history.append(s_candle)
            
            if len(u_history) < 5:
                continue
            
            signal = self._generate_signal(u_history[-15:], s_history[-15:])
            
            if signal:
                self.signals_log.append({'timestamp': ts, 'signal': signal.signal_type.name})
            
            market_state = {
                'symbol': SYMBOL,
                'underlying_price': s_candle.get('spot', u_candle['close']),
                'ce_ltp': s_candle['close'] / 2,
                'pe_ltp': s_candle['close'] / 2
            }
            
            actions = self.strategy.evaluate(market_state, signal, self.engine.open_positions)
            for action in actions:
                self._execute_action(action, ts, market_state)
        
        # Close at EOD
        if straddle_candles:
            self._close_all(underlying_candles[-1]['timestamp'], straddle_candles[-1]['close'])
        
        self._print_results()
    
    def _generate_signal(self, u_candles, s_candles):
        if len(s_candles) < 5:
            return None
        
        s_change = (s_candles[-1]['close'] - s_candles[-5]['close']) / s_candles[-5]['close']
        u_change = (u_candles[-1]['close'] - u_candles[-5]['close']) / u_candles[-5]['close']
        
        if s_change > 0.03 and abs(u_change) < 0.002:
            return TradingSignal(datetime.now(), SignalType.IV_BURST, "high", "IV Burst", "", "EXIT", "flat", "up", u_candles[-1]['close'], s_candles[-1]['close'], s_candles[-1]['close']/2, s_candles[-1]['close']/2)
        
        if s_change < -0.02 and u_change < -0.001:
            return TradingSignal(datetime.now(), SignalType.ULTRA_BULLISH_SELLERS, "high", "Bullish Sellers", "", "SELL", "down", "down", u_candles[-1]['close'], s_candles[-1]['close'], s_candles[-1]['close']/2, s_candles[-1]['close']/2)
        
        return TradingSignal(datetime.now(), SignalType.NEUTRAL, "low", "Neutral", "", "WAIT", "flat", "flat", u_candles[-1]['close'], s_candles[-1]['close'], s_candles[-1]['close']/2, s_candles[-1]['close']/2)
    
    def _execute_action(self, action: TradeAction, ts, market_state):
        if action.action_type == "ENTRY":
            price = market_state['ce_ltp'] if action.option_type == "CE" else market_state['pe_ltp']
            if self.engine.execute_entry(action.symbol, action.strike, action.option_type, price, action.quantity, "BacktestShortStraddle", side=action.side):
                self.trade_log.append({'ts': ts, 'action': 'ENTRY', 'strike': action.strike, 'type': action.option_type, 'price': price, 'side': action.side})
                print(f"📥 [{ts}] ENTRY: {action.side} {action.strike} {action.option_type} @ {price:.2f}")
        
        elif action.action_type == "EXIT":
            for i, pos in enumerate(self.engine.open_positions):
                if pos.strike_price == action.strike and pos.option_type == action.option_type:
                    exit_price = market_state['ce_ltp'] if action.option_type == "CE" else market_state['pe_ltp']
                    self.engine.execute_exit(i, exit_price, action.reason)
                    self.trade_log.append({'ts': ts, 'action': 'EXIT', 'strike': action.strike, 'type': action.option_type, 'price': exit_price, 'reason': action.reason})
                    print(f"📤 [{ts}] EXIT: {action.strike} {action.option_type} @ {exit_price:.2f} - {action.reason}")
                    break
    
    def _close_all(self, ts, final_price):
        while self.engine.open_positions:
            pos = self.engine.open_positions[0]
            exit_price = final_price / 2
            self.engine.execute_exit(0, exit_price, "EOD Close")
            print(f"🔴 [{ts}] EOD: {pos.strike_price} {pos.option_type} @ {exit_price:.2f}")
    
    def _print_results(self):
        print("\n" + "="*60)
        print(f"📊 {SYMBOL} BACKTEST RESULTS")
        print("="*60)
        
        entries = [t for t in self.trade_log if t['action'] == 'ENTRY']
        exits = [t for t in self.trade_log if t['action'] == 'EXIT']
        print(f"\n📈 Entries: {len(entries)}")
        print(f"📉 Exits: {len(exits)}")
        
        total_pnl = sum(t.pnl for t in self.engine.trade_history)
        print(f"\n💰 P&L: ₹{total_pnl:,.2f}")
        print(f"💼 Balance: ₹{self.engine.current_balance:,.2f}")
        
        signal_counts = {}
        for s in self.signals_log:
            signal_counts[s['signal']] = signal_counts.get(s['signal'], 0) + 1
        print("\n🔔 Signals:")
        for sig, count in signal_counts.items():
            print(f"   - {sig}: {count}")
        
        if self.engine.trade_history:
            print("\n📜 Trades:")
            for t in self.engine.trade_history:
                print(f"   {t.strike_price} {t.option_type}: Entry={t.entry_price:.2f}, Exit={t.exit_price:.2f}, P&L=₹{t.pnl:,.2f}")

# =============================================================================
# Main
# =============================================================================
if __name__ == "__main__":
    underlying, straddle = load_data()
    
    if underlying is None or straddle is None:
        print("❌ Data loading failed.")
        exit(1)
    
    bt = BacktestEngine()
    bt.run(underlying, straddle)
