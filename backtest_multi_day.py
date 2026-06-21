"""
Multi-Day Backtest
==================
Backtests NIFTY & SENSEX for multiple days (Wed-Fri) and outputs day-wise results.
"""
import json
import os
import glob
import shutil
from datetime import datetime
from dataclasses import dataclass
from typing import List, Dict, Optional
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from interpretation_engine import TradingSignal, SignalType
from strategy_manager import ShortStraddleStrategy, TradeAction
from paper_trading_engine import PaperTradingEngine

# =============================================================================
# Configuration
# =============================================================================
DATA_DIR = r"c:\Users\patid\Desktop\smart_api_app\cache\straddle_data"

# Days to backtest (Wed Dec 11, Thu Dec 12)
# Fri Dec 13 is today - no historical data yet
TARGET_DATES = ["2025-12-11", "2025-12-12"]
SYMBOLS = ["NIFTY", "SENSEX", "BANKNIFTY"]

# Results storage
RESULTS: Dict[str, Dict[str, dict]] = {}

# =============================================================================
# Data Loading
# =============================================================================
def load_json_data(filepath):
    with open(filepath, 'r') as f:
        return json.load(f)

def load_data(symbol: str, date: str):
    """Load underlying and straddle data for a symbol/date."""
    # Underlying
    u_pattern = os.path.join(DATA_DIR, f"underlying_{symbol}_1min_{date}.json")
    u_files = glob.glob(u_pattern)
    if not u_files:
        return None, None
    
    u_data = load_json_data(u_files[0])
    underlying = u_data.get('data', [])
    
    # Straddle
    s_pattern = os.path.join(DATA_DIR, f"rolling_{symbol}_*_1min_{date}.json")
    s_files = glob.glob(s_pattern)
    if not s_files:
        return underlying, None
    
    s_data = load_json_data(s_files[0])
    straddle = s_data.get('data', [])
    
    return underlying, straddle

# =============================================================================
# Backtest Engine
# =============================================================================
class DayBacktester:
    def __init__(self, symbol: str, date: str):
        self.symbol = symbol
        self.date = date
        
        # Isolated data directory
        self.data_dir = f"backtest_{symbol}_{date}"
        if os.path.exists(self.data_dir):
            shutil.rmtree(self.data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        
        self.engine = PaperTradingEngine(initial_capital=1000000.0, data_dir=self.data_dir)
        self.strategy = ShortStraddleStrategy()
        self.trade_log = []
        self.signals_log = []
    
    def run(self, underlying: List[dict], straddle: List[dict]) -> dict:
        """Run backtest and return results summary."""
        if not underlying or not straddle:
            return {"status": "NO_DATA", "pnl": 0, "entries": 0, "exits": 0}
        
        straddle_map = {c['timestamp']: c for c in straddle}
        u_history, s_history = [], []
        
        for u_candle in underlying:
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
                self.signals_log.append(signal.signal_type.name)
            
            market_state = {
                'symbol': self.symbol,
                'underlying_price': s_candle.get('spot', u_candle['close']),
                'ce_ltp': s_candle['close'] / 2,
                'pe_ltp': s_candle['close'] / 2
            }
            
            actions = self.strategy.evaluate(market_state, signal, self.engine.open_positions)
            for action in actions:
                self._execute_action(action, ts, market_state)
        
        # Close EOD
        if straddle:
            self._close_all(straddle[-1]['close'])
        
        # Calculate results
        entries = len([t for t in self.trade_log if t['action'] == 'ENTRY'])
        exits = len([t for t in self.trade_log if t['action'] == 'EXIT'])
        pnl = sum(t.pnl for t in self.engine.trade_history)
        
        signal_counts = {}
        for s in self.signals_log:
            signal_counts[s] = signal_counts.get(s, 0) + 1
        
        return {
            "status": "OK",
            "pnl": round(pnl, 2),
            "entries": entries,
            "exits": exits,
            "balance": round(self.engine.current_balance, 2),
            "signals": signal_counts,
            "trades": [
                {
                    "strike": t.strike_price,
                    "type": t.option_type,
                    "entry": t.entry_price,
                    "exit": t.exit_price,
                    "pnl": t.pnl
                }
                for t in self.engine.trade_history
            ]
        }
    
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
                self.trade_log.append({'action': 'ENTRY'})
        elif action.action_type == "EXIT":
            for i, pos in enumerate(self.engine.open_positions):
                if pos.strike_price == action.strike and pos.option_type == action.option_type:
                    exit_price = market_state['ce_ltp'] if action.option_type == "CE" else market_state['pe_ltp']
                    self.engine.execute_exit(i, exit_price, action.reason)
                    self.trade_log.append({'action': 'EXIT'})
                    break
    
    def _close_all(self, final_price):
        while self.engine.open_positions:
            pos = self.engine.open_positions[0]
            self.engine.execute_exit(0, final_price / 2, "EOD Close")
            self.trade_log.append({'action': 'EXIT'})

# =============================================================================
# Main
# =============================================================================
def run_all_backtests():
    print("="*70)
    print("📊 MULTI-DAY BACKTEST REPORT")
    print("="*70)
    print(f"Dates: {', '.join(TARGET_DATES)}")
    print(f"Symbols: {', '.join(SYMBOLS)}")
    print("="*70)
    
    all_results = {}
    
    for date in TARGET_DATES:
        all_results[date] = {}
        day_name = datetime.strptime(date, "%Y-%m-%d").strftime("%A")
        
        print(f"\n📅 {day_name} ({date})")
        print("-"*50)
        
        for symbol in SYMBOLS:
            underlying, straddle = load_data(symbol, date)
            
            if underlying is None:
                print(f"   {symbol}: ❌ No underlying data")
                all_results[date][symbol] = {"status": "NO_UNDERLYING"}
                continue
            
            if straddle is None:
                print(f"   {symbol}: ❌ No straddle data")
                all_results[date][symbol] = {"status": "NO_STRADDLE"}
                continue
            
            bt = DayBacktester(symbol, date)
            result = bt.run(underlying, straddle)
            all_results[date][symbol] = result
            
            pnl_str = f"₹{result['pnl']:+,.0f}" if result['pnl'] != 0 else "₹0"
            entries = result['entries']
            bullish = result.get('signals', {}).get('ULTRA_BULLISH_SELLERS', 0)
            iv_burst = result.get('signals', {}).get('IV_BURST', 0)
            
            status_icon = "✅" if result['pnl'] >= 0 else "❌"
            print(f"   {symbol}: {status_icon} P&L: {pnl_str} | Entries: {entries} | Signals: {bullish} Entry, {iv_burst} IV Burst")
    
    # Summary Table
    print("\n" + "="*70)
    print("📈 SUMMARY TABLE")
    print("="*70)
    print(f"{'Date':<12} {'Symbol':<10} {'P&L':>12} {'Entries':>8} {'Exits':>8} {'Entry Sig':>10} {'IV Burst':>10}")
    print("-"*70)
    
    total_pnl = 0
    for date in TARGET_DATES:
        for symbol in SYMBOLS:
            r = all_results[date].get(symbol, {})
            if r.get('status') == 'OK':
                pnl = r['pnl']
                total_pnl += pnl
                pnl_str = f"₹{pnl:+,.0f}"
                print(f"{date:<12} {symbol:<10} {pnl_str:>12} {r['entries']:>8} {r['exits']:>8} {r.get('signals',{}).get('ULTRA_BULLISH_SELLERS',0):>10} {r.get('signals',{}).get('IV_BURST',0):>10}")
            else:
                print(f"{date:<12} {symbol:<10} {'N/A':>12} {'N/A':>8} {'N/A':>8} {'N/A':>10} {'N/A':>10}")
    
    print("-"*70)
    print(f"{'TOTAL':<12} {'':<10} {'₹'+f'{total_pnl:+,.0f}':>12}")
    print("="*70)
    
    return all_results

if __name__ == "__main__":
    results = run_all_backtests()
