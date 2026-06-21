
import os
import shutil
import time
from datetime import datetime
from paper_trading_engine import PaperTradingEngine
from strategy_manager import StrategyManager
from interpretation_engine import TradingSignal, SignalType

# --- CONFIG ---
SIM_DATA_DIR = "sim_data"

def setup_fresh_engine():
    """Create a fresh engine for simulation"""
    if os.path.exists(SIM_DATA_DIR):
        shutil.rmtree(SIM_DATA_DIR)
    
    engine = PaperTradingEngine(initial_capital=1000000.0, data_dir=SIM_DATA_DIR)
    manager = StrategyManager(engine)
    manager.start_trading()
    return engine, manager

def print_separator(title):
    print(f"\n{'='*20} {title} {'='*20}")

def print_portfolio(engine):
    status = engine.get_portfolio_status()
    print(f"💰 Balance: {status['balance']}")
    print(f"📊 Open Positions: {len(status['open_positions'])}")
    for pos in status['open_positions']:
        print(f"   - {pos['symbol']} {pos['strike_price']} {pos['option_type']} @ {pos['entry_price']} (LTP: {pos.get('current_price', 0)}) PnL: {pos['unrealized_pnl']}")

def run_simulation():
    print("🚀 Starting Logic Simulation...")
    engine, manager = setup_fresh_engine()
    
    # --- SCENARIO 1: MARKET OPEN (Neutral) ---
    print_separator("SCENARIO 1: Neutral Market (Wait)")
    
    # Simulate Tick: Spot 25000, No Signal
    market_updates = {'underlying_price': 25000}
    signal = None # No signal
    
    manager.process_tick(market_updates, signal)
    print_portfolio(engine)
    assert len(engine.open_positions) == 0, "Should NOT enter trade yet"
    
    # --- SCENARIO 2: ENTRY TRIGGER ---
    print_separator("SCENARIO 2: ULTRA_BULLISH_SELLERS (Aggressive Entry)")
    
    # Trigger Signal
    signal_entry = TradingSignal(
        timestamp=datetime.now(),
        signal_type=SignalType.ULTRA_BULLISH_SELLERS,
        severity="low",
        title="Entry Signal",
        interpretation="Simulated Entry",
        action="SELL",
        underlying_direction="down", straddle_direction="down",
        underlying_price=25000, straddle_price=200,
        ce_price=100, pe_price=100
    )
    
    # Tick with prices matching signal
    market_updates = {
        'underlying_price': 25000,
        'ce_ltp': 100,
        'pe_ltp': 100
    }
    
    manager.process_tick(market_updates, signal_entry)
    print_portfolio(engine)
    
    assert len(engine.open_positions) == 2, "Should have 2 positions (CE + PE)"
    pos_ce = engine.open_positions[0]
    pos_pe = engine.open_positions[1]
    
    print(f"✅ Entered Straddle: {pos_ce.symbol} {pos_ce.strike_price} CE/PE")

    # --- SCENARIO 3: FAVORABLE DECAY ---
    print_separator("SCENARIO 3: Time Decay (Profit)")
    
    # Prices drop to 90 (Profit of 10 points each)
    market_updates = {
        'underlying_price': 25000,
        'ce_ltp': 90, # Entry 100 -> 90. Sell High, Buy Low -> Profit
        'pe_ltp': 90
    }
    
    manager.process_tick(market_updates, None) # No signal needed for update
    
    # We need to manually inject "current_prices" into get_portfolio_status for verify?
    # StrategyManager doesn't update engine with live prices automatically for view,
    # it only does it for trailing SL logic?
    # Wait, StrategyManager logic:
    # 1. Update Paper Engine with latest prices (Commented out in code?)
    # Lets check current get_portfolio_status usage in print_portfolio
    
    # Update engine internal state if needed? 
    # Actually StrategyManager calculates PnL for trailing SL logic.
    # But PaperTradingEngine.get_portfolio_status takes a `current_prices` dict argument.
    
    price_map = {
        f"{pos_ce.symbol}_{pos_ce.strike_price}_{pos_ce.option_type}": 90,
        f"{pos_pe.symbol}_{pos_pe.strike_price}_{pos_pe.option_type}": 90
    }
    status = engine.get_portfolio_status(price_map)
    print(f"📈 Unrealized PnL: {status['unrealized_pnl']}")
    print_portfolio(engine) # Print status to see updated PnL
    assert status['unrealized_pnl'] > 0, f"Should be profitable (Entered 100, Now 90). PnL: {status['unrealized_pnl']}"

    # --- SCENARIO 4: STOP LOSS HIT (Price Spike) ---
    print_separator("SCENARIO 4: Stop Loss Hit (CE Spike)")
    
    # CE Spikes to 120 (Entry 100). SL is 15% (115). Should Exit CE.
    # PE Drops to 80 (Profit). Should Stay?
    market_updates = {
        'underlying_price': 25100,
        'ce_ltp': 120, 
        'pe_ltp': 80
    }
    
    manager.process_tick(market_updates, None) # Evaluate Logic
    
    print_portfolio(engine)
    
    # Check if CE is closed
    open_ops_types = [p.option_type for p in engine.open_positions]
    print(f"Remaining Positions: {open_ops_types}")
    
    assert "CE" not in open_ops_types, "CE should have STOPPED OUT"
    assert "PE" in open_ops_types, "PE should still be OPEN"
    print("✅ Stop Loss Logic Verified")

    # --- SCENARIO 5: IV BURST (Emergency Exit) ---
    print_separator("SCENARIO 5: IV BURST (Emergency Exit)")
    
    # Re-Enter CE manually for testing? Or just test PE exit.
    # Let's test PE exit on IV Burst.
    
    signal_burst = TradingSignal(
        timestamp=datetime.now(),
        signal_type=SignalType.IV_BURST,
        severity="high",
        title="IV BURST",
        interpretation="Panic",
        action="EXIT",
        underlying_direction="down", straddle_direction="up",
        underlying_price=25000, straddle_price=250,
        ce_price=125, pe_price=125
    )
    
    # Tick data
    market_updates = {
        'underlying_price': 25000,
        'ce_ltp': 125,
        'pe_ltp': 125
    }
    
    manager.process_tick(market_updates, signal_burst)
    print_portfolio(engine)
    
    assert len(engine.open_positions) == 0, "ALL positions should be CLOSED on IV Burst"
    print("✅ Emergency Exit Verified")

    print("\n🎉 simulation Completed Successfully!")

if __name__ == "__main__":
    run_simulation()
