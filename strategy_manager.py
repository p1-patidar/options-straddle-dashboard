from abc import ABC, abstractmethod
from typing import Dict, List, Optional
from datetime import datetime
import logging
from dataclasses import dataclass

from interpretation_engine import InterpretationEngine, SignalType, TradingSignal
from paper_trading_engine import PaperTradingEngine, TradePosition

logger = logging.getLogger(__name__)

@dataclass
class TradeAction:
    action_type: str  # ENTRY, EXIT, ADJUST
    symbol: str
    strike: float
    option_type: str
    quantity: int
    reason: str
    side: str = 'BUY' # BUY or SELL
    sl_price: float = 0.0
    strategy_name: Optional[str] = None

class TradingStrategy(ABC):
    def __init__(self, name: str):
        self.name = name

    @abstractmethod
    def evaluate(self, 
                 market_state: Dict, 
                 latest_signal: Optional[TradingSignal],
                 open_positions: List[TradePosition]) -> List[TradeAction]:
        """
        Evaluate market state and return list of actions to take.
        """
        pass

class ShortStraddleStrategy(TradingStrategy):
    def __init__(self):
        super().__init__("Short Straddle")
        self.sl_percentage = 0.15  # Default 15% SL
        self.trailing_sl_enabled = True

    def evaluate(self, market_state, latest_signal, open_positions) -> List[TradeAction]:
        actions = []
        # Removed global check for latest_signal to allow SL checks

        # --- ENTRY LOGIC ---
        if not open_positions and latest_signal:
            # 1. ULTRA BULLISH FOR SELLERS (Aggressive Entry)
            if latest_signal.signal_type == SignalType.ULTRA_BULLISH_SELLERS:
                atm_strike = self._get_atm_strike(market_state['underlying_price'])
                
                # Full Quantity for "King" Strategy
                base_qty = 50 # TODO: Get from config
                qty = base_qty  
                
                actions.append(TradeAction("ENTRY", market_state['symbol'], atm_strike, "CE", qty, "Ultra Bullish Sellers (Aggressive)", "SELL", 0, self.name))
                actions.append(TradeAction("ENTRY", market_state['symbol'], atm_strike, "PE", qty, "Ultra Bullish Sellers (Aggressive)", "SELL", 0, self.name))
            
            # 2. STRONG TREND + DEAD IV (Standard Entry - "Sell Every Bounce")
            elif latest_signal.signal_type == SignalType.STRONG_TREND:
                 atm_strike = self._get_atm_strike(market_state['underlying_price'])
                 qty = 50 
                 actions.append(TradeAction("ENTRY", market_state['symbol'], atm_strike, "CE", qty, "Strong Trend + Dead IV", "SELL", 0, self.name))
                 actions.append(TradeAction("ENTRY", market_state['symbol'], atm_strike, "PE", qty, "Strong Trend + Dead IV", "SELL", 0, self.name))

            # 3. CHOPPY (Reduced Quantity)
            elif latest_signal.signal_type == SignalType.CHOPPY:
                 # "Reduce quantity"
                 # Ideally use Calendars as per prompt, but if Straddle forced -> Half Qty
                 pass # For now, skip entry in Choppy to be safe/selective.
        
        # --- EXIT / RISK MANAGEMENT ---
        elif open_positions:
            # Signal Based Exits
            if latest_signal:
                # 1. IV BURST (Tight SL / Emergency Exit)
                if latest_signal.signal_type == SignalType.IV_BURST:
                     # User says: "Tight SL if short. No fresh trades."
                     # For simplicity in auto-mode: EXIT immediately to protect capital from gamma explosion.
                     for pos in open_positions:
                         actions.append(TradeAction("EXIT", pos.symbol, pos.strike_price, pos.option_type, pos.quantity, "🚨 IV BURST EMERGENGY EXIT"))
                
                # 2. RISKY TREND (Panic / Short Covering)
                elif latest_signal.signal_type == SignalType.RISKY_TREND:
                     # "Wait / Hedge / Cut"
                     # We choose to CUT (Exit) to avoid fighting a short covering rally.
                     for pos in open_positions:
                         actions.append(TradeAction("EXIT", pos.symbol, pos.strike_price, pos.option_type, pos.quantity, "⚠ Risky Trend (Panic) Exit"))
    
                # 3. SHORT COVERING TRAP
                elif latest_signal.signal_type == SignalType.SHORT_COVERING_TRAP:
                     # "Half Quantity"
                     # Since we can't easily partial close in this simple engine yet, we HOLD but could tighten SL.
                     # Implementation: Log warning, maybe tighter trailing SL if valid.
                     pass

            # 4. Standard Stop Loss (15%)
            ce_ltp = market_state.get('ce_ltp', 0)
            pe_ltp = market_state.get('pe_ltp', 0)
            
            for pos in open_positions:
                current_price = ce_ltp if pos.option_type == 'CE' else pe_ltp
                if current_price > 0:
                    sl_price = pos.entry_price * (1 + self.sl_percentage)
                    if current_price >= sl_price:
                        actions.append(TradeAction("EXIT", pos.symbol, pos.strike_price, pos.option_type, pos.quantity, f"Stop Loss Hit (-{int(self.sl_percentage*100)}%)"))
        
        return actions

    def _get_atm_strike(self, price):
        # Round to nearest 50 for NIFTY (Simplification, should use instrument master)
        return round(price / 50) * 50

class StrategyManager:
    def __init__(self, paper_engine: PaperTradingEngine):
        self.engine = paper_engine
        self.active_strategy: Optional[TradingStrategy] = None # Default to AUTO (Dynamic)
        self.strategies = {
            "Short Straddle": ShortStraddleStrategy()
        }
        self.is_active = True # Default Auto Trading ON

    def set_strategy(self, strategy_name: str):
        if strategy_name == "AUTO":
            self.active_strategy = None # None implies AUTO mode
            logger.info("Switched strategy to AUTO (Dynamic Selection)")
        elif strategy_name in self.strategies:
            self.active_strategy = self.strategies[strategy_name]
            logger.info(f"Switched strategy to {strategy_name}")

    def start_trading(self):
        self.is_active = True
        logger.info("Auto Trading STARTED")

    def stop_trading(self):
        self.is_active = False
        logger.info("Auto Trading STOPPED")

    def process_tick(self, market_updates: Dict, latest_signal: Optional[TradingSignal]):
        """
        Main loop called by API Server on new data
        """
        if not self.is_active:
            return

        # 1. Update Paper Engine with latest prices (for P&L tracking)
        # self.engine.update_prices(market_updates) # TODO: Implement this in Engine?
        
        # 2. Prepare common market state
        market_state = {
            "symbol": "NIFTY", # Todo: derived from data
            "underlying_price": latest_signal.underlying_price if latest_signal else 0
        }
        # Merge live prices
        if market_updates:
            market_state.update(market_updates)
        
        all_actions = []

        # --- A. HANDLE EXITS / MANAGEMENT (For existing positions) ---
        # Group positions by strategy
        strategies_active = {}
        for pos in self.engine.open_positions:
            s_name = pos.strategy_name
            if s_name not in strategies_active:
                 # Find strategy instance
                 if s_name in self.strategies:
                     strategies_active[s_name] = []
                 else:
                     logger.warning(f"Unknown strategy {s_name} for position. Using default.")
                     # Fallback or skip? Skipping for now implies manual close needed.
                     continue
            strategies_active[s_name].append(pos)
        
        for s_name, positions in strategies_active.items():
            strategy = self.strategies[s_name]
            # Evaluate only for these positions
            actions = strategy.evaluate(market_state, latest_signal, positions)
            all_actions.extend(actions)

        # --- B. HANDLE ENTRIES (If capital available) ---
        # Only if we are not maxed out (simple check: max 1 trade for now)
        if len(self.engine.open_positions) < self.engine.settings["max_positions"]:
            # 1. Determine which strategies to check
            candidate_strategies = []
            if self.active_strategy:
                candidate_strategies = [self.active_strategy]
            else:
                # AUTO Mode: Check all strategies
                # Priority order could be defined. For now, random/dict order.
                candidate_strategies = list(self.strategies.values())
            
            # 2. Evaluate each for ENTRY only
            for strategy in candidate_strategies:
                # Pass generic empty list for open_positions to force Entry check logic
                # (Assuming strategies check 'if not open_positions' for entry)
                # We need to be careful: we don't want to double enter if we have a position from Strategy A
                # but Strategy B also wants to enter. 
                # Current logic: max_positions check above prevents this. 
                # But to be safe, pass empty list creates "New Entry" context.
                
                entry_actions = strategy.evaluate(market_state, latest_signal, [])
                
                # Filter for ENTRY actions only
                valid_entries = [a for a in entry_actions if a.action_type == "ENTRY"]
                
                if valid_entries:
                    all_actions.extend(valid_entries)
                    break # Take first matching strategy (Priority to first in list)
        
        
        # 3. Execute Actions
        for action in all_actions:
            if action.action_type == "ENTRY":
                # Use price from signal if available
                price = 0.0
                if latest_signal:
                    if action.option_type == "CE":
                        price = latest_signal.ce_price
                    elif action.option_type == "PE":
                        price = latest_signal.pe_price
                
                # If price is 0 (e.g. from signal missing data), Engine might reject or we log error
                if price <= 0:
                    logger.warning(f"Skipping trade for {action.symbol} {action.option_type}, price not available in signal.")
                    continue

                self.engine.execute_entry(
                    symbol=action.symbol,
                    strike=action.strike,
                    option_type=action.option_type,
                    price=price,
                    quantity=action.quantity,
                    # IMPORTANT: Use the strategy name that generated the action
                    strategy=action.strategy_name if action.strategy_name else (self.active_strategy.name if self.active_strategy else "Unknown"),
                    side=action.side
                )
            elif action.action_type == "EXIT":
                # Find matching position index
                # Logic to find correct position to close
                for i, pos in enumerate(self.engine.open_positions):
                    if (pos.symbol == action.symbol and 
                        pos.strike_price == action.strike and 
                        pos.option_type == action.option_type):
                        
                        # Use price from signal
                        price = 0.0
                        if latest_signal:
                             if action.option_type == "CE":
                                 price = latest_signal.ce_price
                             elif action.option_type == "PE":
                                 price = latest_signal.pe_price
                        
                        self.engine.execute_exit(i, price, reason=action.reason)
                        break # Exit loop after closing specific position, handle multiple later if needed
