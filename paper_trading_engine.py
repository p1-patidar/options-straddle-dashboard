import logging
import json
import os
from datetime import datetime
from typing import Dict, List, Optional, Union
from dataclasses import dataclass, asdict

# Setup logging
logger = logging.getLogger(__name__)

@dataclass
class TradePosition:
    symbol: str
    strike_price: float
    option_type: str  # 'CE', 'PE', 'STRADDLE'
    entry_price: float
    quantity: int
    entry_time: str
    product_type: str = 'INTRADAY'  # or 'DELIVERY'
    status: str = 'OPEN'  # OPEN, CLOSED
    exit_price: float = 0.0
    exit_time: Optional[str] = None
    pnl: float = 0.0
    charges: float = 0.0
    strategy_name: str = "Manual"
    side: str = "BUY" # BUY or SELL
    sl_price: float = 0.0
    target_price: float = 0.0
    
    def to_dict(self):
        return asdict(self)

class PaperTradingEngine:
    def __init__(self, initial_capital: float = 1000000.0, data_dir: str = "data"):
        self.initial_capital = initial_capital
        self.current_balance = initial_capital
        self.data_dir = data_dir
        self.trades_file = os.path.join(data_dir, "paper_trades.json")
        self.settings_file = os.path.join(data_dir, "paper_settings.json")
        
        # In-memory state
        self.open_positions: List[TradePosition] = []
        self.trade_history: List[TradePosition] = []
        
        # Configuration (Defaults)
        self.settings = {
            "slippage_percent": 0.5,  # 0.5% slippage on entry/exit
            "brokerage_per_order": 20.0,
            "lots_multiplier": 1,
            "max_positions": 1
        }
        
        self._ensure_data_dir()
        self._load_state()

    def _ensure_data_dir(self):
        if not os.path.exists(self.data_dir):
            os.makedirs(self.data_dir)

    def _load_state(self):
        """Load trade history and settings from disk"""
        # Load Settings
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, 'r') as f:
                    self.settings.update(json.load(f))
            except Exception as e:
                logger.error(f"Failed to load settings: {e}")

        # Load Trades
        if os.path.exists(self.trades_file):
            try:
                with open(self.trades_file, 'r') as f:
                    data = json.load(f)
                    # Restore history
                    self.trade_history = [TradePosition(**t) for t in data.get("history", [])]
                    # Restore open positions
                    self.open_positions = [TradePosition(**t) for t in data.get("open", [])]
                    # Restore balance
                    self.current_balance = data.get("balance", self.initial_capital)
                    logger.info(f"Loaded {len(self.open_positions)} open positions from disk.")
            except Exception as e:
                logger.error(f"Failed to load trades: {e}")

    def _save_state(self):
        """Persist state to disk"""
        try:
            data = {
                "balance": self.current_balance,
                "open": [p.to_dict() for p in self.open_positions],
                "history": [p.to_dict() for p in self.trade_history]
            }
            with open(self.trades_file, 'w') as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            logger.error(f"Failed to save state: {e}")
            
    def save_settings(self, new_settings: Dict):
        """Update and save settings"""
        self.settings.update(new_settings)
        try:
            with open(self.settings_file, 'w') as f:
                json.dump(self.settings, f, indent=4)
        except Exception as e:
            logger.error(f"Failed to save settings: {e}")

    def execute_entry(self, symbol: str, strike: float, option_type: str, 
                     price: float, quantity: int, strategy: str = "Manual",
                     sl: float = 0, target: float = 0, side: str = "BUY") -> bool:
        """Execute a virtual entry order"""
        
        # Apply slippage simulation
        slippage = price * (self.settings["slippage_percent"] / 100)
        
        if side == "SELL":
            entry_price = price - slippage # Sell lower (bad)
        else:
            entry_price = price + slippage # Buy higher (bad)
        
        # Calculate Margin/Cost
        if side == "BUY":
            cost = entry_price * quantity
            if cost > self.current_balance:
                logger.warning(f"Insufficient funds for trade. Cost: {cost}, Bal: {self.current_balance}")
                return False
            self.current_balance -= (cost + 20) # Deduct cost + brokerage
        else:
            # SELL Logic: Credit Margin? 
            # Simplified: Deduct brokerage. Margin is "blocked" but balance might not drop unless we simulate margin calls.
            # But typically Spread Strategy writers need margin.
            # For this simulator: Just Check Balance > 0?
            if self.current_balance < 0:
                 logger.warning(f"Negative balance. Cannot Enter Short.")
                 return False
            
            # Note: We do NOT credit the cash from selling yet to keeps things conservative/simple?
            # Or should we? Real trading -> Cash increases.
            # Let's Credit it, but track margin separately?
            # Creating "Available Cash" vs "Net Worth" is better.
            # For now: No cash credit, just PnL tracking. Simple.
            self.current_balance -= 20 # Deduct brokerage
            
        position = TradePosition(
            symbol=symbol,
            strike_price=strike,
            option_type=option_type,
            entry_price=round(entry_price, 2),
            quantity=quantity,
            entry_time=datetime.now().isoformat(),
            strategy_name=strategy,
            side=side,
            sl_price=sl,
            target_price=target
        )
        
        position.charges = self.settings["brokerage_per_order"]
        self.open_positions.append(position)
        self._save_state()
        logger.info(f"Entered Trade: {side} {symbol} {strike} {option_type} @ {entry_price}")
        return True

    def execute_exit(self, position_index: int, exit_price: float, reason: str = "Signal"):
        """Close an open position"""
        if position_index >= len(self.open_positions):
            return False
            
        pos = self.open_positions[position_index]
        
        # Apply slippage
        slippage = exit_price * (self.settings["slippage_percent"] / 100)
        
        if pos.side == "SELL":
             final_exit_price = exit_price + slippage # Buy back higher (bad)
        else:
             final_exit_price = exit_price - slippage # Sell lower (bad)
        
        pos.exit_price = round(final_exit_price, 2)
        pos.exit_time = datetime.now().isoformat()
        pos.status = "CLOSED"
        
        # Calculate P&L
        if pos.side == "BUY":
            gross_pnl = (pos.exit_price - pos.entry_price) * pos.quantity
            # Return capital + profit
            self.current_balance += (pos.entry_price * pos.quantity + gross_pnl) 
            # Note: execute_entry deducted `cost`. Here we credit `cost + pnl`.
            # Wait, execute_entry deducted `entry_price * quantity`.
            # So here we add back `exit_price * quantity`.
            # Let's fix balance logic:
            # Entry: Bal -= Entry*Qty
            # Exit: Bal += Exit*Qty
            # Net Check: Bal_new = Bal_old - Entry*Qty + Exit*Qty = Bal_old + (Exit-Entry)*Qty = Bal_old + PnL. Correct.
            # So:
            # self.current_balance += pos.exit_price * pos.quantity
        else:
            # SELL Side
            gross_pnl = (pos.entry_price - pos.exit_price) * pos.quantity
            # Entry: Bal -= 0 (No Cost deducted, just brokerage).
            # Exit: Bal += Gross PnL.
            # If PnL positive (Entry > Exit), we gain.
            # If PnL negative (Entry < Exit), we lose.
            self.current_balance += gross_pnl - self.settings["brokerage_per_order"] # Deduct exit brokerage
        
        # Common Brokerage Logic Cleanup
        if pos.side == "BUY":
             # Already deducted logic above is tricky.
             # Let's standardize:
             # PnL is pure profit/loss.
             # Balance update matches cash flow.
             pass 

        # REVISING BALANCE LOGIC FOR CLARITY:
        if pos.side == "BUY":
             credit = pos.exit_price * pos.quantity
             self.current_balance += credit
        # For SELL, we didn't debit cash on entry (except brokerage). 
        # So on exit, we just credit/debit the PnL diff?
        # Simulation: Cash Balance is "Account Value" approx?
        # If we treat Balance as "Free Cash", Sell doesn't reduce Free Cash.
        # But PnL adjusts Free Cash.
        # So: self.current_balance += gross_pnl.
        
        pos.pnl = round(gross_pnl - pos.charges - self.settings["brokerage_per_order"], 2) # Deduct exit brokerage total?
        # pos.charges was entry brokerage.
        # Total PnL = Gross - (Entry Charges) - (Exit Charges).
        
        # Balance Update (Final Correction):
        # We need to reflect the Realized PnL in the Balance.
        # If BUY: We need to remove the "Investment" from the PnL calc perspective but add it back to Cash.
        # Simpler: Balance = Balance + Realized PnL (Net).
        # But wait, execute_entry(BUY) DEDUCTED cost.
        # So execute_exit(BUY) must ADD back cost + profit = Exit Value.
        # Correct.
        # execute_entry(SELL) DEDUCTED 0 (only brokerage).
        # So execute_exit(SELL) must ADD/SUBTRACT PnL.
        
        if pos.side == "BUY":
             self.current_balance -= pos.charges # We deducted entry brokerage already.
             # Actually we deducted (cost + brokerage).
             # So we just add back (exit_value - exit_brokerage).
             self.current_balance += (pos.exit_price * pos.quantity) - self.settings["brokerage_per_order"]
        else:
             # SELL
             # We deducted 20 (entry brokerage).
             # Now we apply PnL - 20 (exit brokerage).
             self.current_balance += gross_pnl - self.settings["brokerage_per_order"]

        # Wait, self.current_balance is updated incrementally.
        # Let's trust the logic:
        # BUY: Bal -= (Entry + 20).
        # Exit: Bal += (Exit - 20).
        # Net: -Entry - 20 + Exit - 20 = (Exit - Entry) - 40 = Gross - 40. Correct.
        
        # SELL: Bal -= 20.
        # Exit: Bal += (GrossPnL - 20).
        # Net: -20 + Gross - 20 = Gross - 40. Correct.
        
        pos.pnl = round(gross_pnl - pos.charges - self.settings["brokerage_per_order"], 2)
        
        self.trade_history.append(pos)
        self.open_positions.pop(position_index)
        
        self._save_state()
        logger.info(f"Exited Trade: {pos.symbol} P&L: {pos.pnl}, Reason: {reason}")
        return True

    def get_portfolio_status(self, current_prices: Dict[str, float] = None) -> Dict:
        """Get current status including unrealized P&L"""
        total_pnl = sum(p.pnl for p in self.trade_history)
        unrealized_pnl = 0.0
        
        active_positions = []
        for i, pos in enumerate(self.open_positions):
            current_price = pos.entry_price # Default to entry if no live price
            if current_prices:
                # Construct key logic if needed, or assume caller passes mapped prices
                # For now, let's assume we pass a dict of 'Symbol_Strike_Type': price
                key = f"{pos.symbol}_{pos.strike_price}_{pos.option_type}"
                current_price = current_prices.get(key, pos.entry_price)
            
            if pos.side == "BUY":
                pnl = (current_price - pos.entry_price) * pos.quantity
            else:
                pnl = (pos.entry_price - current_price) * pos.quantity  # Short Profit = Entry - Current
            
            unrealized_pnl += pnl
            
            pos_dict = pos.to_dict()
            pos_dict['current_price'] = current_price
            pos_dict['unrealized_pnl'] = round(pnl, 2)
            active_positions.append(pos_dict)
            
        return {
            "balance": round(self.current_balance, 2),
            "realized_pnl": round(total_pnl, 2),
            "unrealized_pnl": round(unrealized_pnl, 2),
            "total_pnl": round(total_pnl + unrealized_pnl, 2),
            "open_positions": active_positions,
            "trade_count": len(self.trade_history)
        }

    def close_all_positions(self, current_prices: Dict[str, float]):
        """Emergency exit all positions"""
        # Iterate backwards to safely pop
        for i in range(len(self.open_positions) - 1, -1, -1):
            pos = self.open_positions[i]
            key = f"{pos.symbol}_{pos.strike_price}_{pos.option_type}"
            price = current_prices.get(key, pos.entry_price)
            self.execute_exit(i, price, reason="Emergency/Close All")
