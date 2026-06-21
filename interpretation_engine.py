"""
Trading Interpretation Engine

Analyzes straddle vs underlying relationship and provides real-time trading signals.
Based on the interpretation framework for option sellers.
"""

import json
import os
from datetime import datetime, date, timedelta
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass, asdict
from enum import Enum

# Load feature config
CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config', 'features.json')

def load_config() -> dict:
    """Load feature configuration"""
    try:
        with open(CONFIG_PATH, 'r') as f:
            return json.load(f)
    except:
        return {"trading_interpretations": {"enabled": False}}

def is_feature_enabled() -> bool:
    """Check if trading interpretations feature is enabled"""
    config = load_config()
    return config.get("trading_interpretations", {}).get("enabled", False)


class SignalType(Enum):
    ULTRA_BULLISH_SELLERS = "ultra_bullish_sellers"
    RISKY_TREND = "risky_trend"
    IV_BURST = "iv_burst"
    STRONG_TREND = "strong_trend"
    CHOPPY = "choppy"
    SHORT_COVERING_TRAP = "short_covering_trap"
    NEUTRAL = "neutral"


@dataclass
class TradingSignal:
    """Represents a trading interpretation signal"""
    timestamp: datetime
    signal_type: SignalType
    severity: str  # "high", "medium", "low"
    title: str
    interpretation: str
    action: str
    underlying_direction: str  # "up", "down", "flat"
    straddle_direction: str  # "up", "down", "flat"
    underlying_price: float
    straddle_price: float
    ce_price: float = 0.0
    pe_price: float = 0.0
    
    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp.isoformat(),
            "signal_type": self.signal_type.value,
            "severity": self.severity,
            "title": self.title,
            "interpretation": self.interpretation,
            "action": self.action,
            "underlying_direction": self.underlying_direction,
            "straddle_direction": self.straddle_direction,
            "underlying_price": self.underlying_price,
            "underlying_price": self.underlying_price,
            "straddle_price": self.straddle_price,
            "ce_price": self.ce_price,
            "pe_price": self.pe_price
        }


class InterpretationEngine:
    """
    Analyzes straddle vs underlying relationship to generate trading signals.
    
    Core patterns detected:
    1. ULTRA_BULLISH_SELLERS: Underlying ↓ + Straddle ↓ = Aggressive sell opportunity
    2. RISKY_TREND: Underlying ↓ + Straddle ↑ = Panic building, wait/hedge
    3. IV_BURST: Sudden 10-15pt spike in straddle = Tight SL, no new trades
    4. STRONG_TREND: Underlying trending + Straddle flat = Sell on bounces
    5. CHOPPY: Both flat = Reduce quantity, calendars better
    6. SHORT_COVERING_TRAP: Straddle ↓ but sudden reversals = Half quantity
    """
    
    def __init__(self, lookback_candles: int = 3):
        self.lookback = lookback_candles
        self.signals: List[TradingSignal] = []
        self.last_signal_time: Optional[datetime] = None
        
        # Load Strategy Config
        self.strategy_config = {}
        try:
            config_path = os.path.join(os.path.dirname(__file__), 'config', 'strategy_config.json')
            if os.path.exists(config_path):
                with open(config_path, 'r') as f:
                    self.strategy_config = json.load(f)
                    
            # Set thresholds from config if available
            thresholds = self.strategy_config.get('rules', {}).get('thresholds', {})
            self.trend_threshold = thresholds.get('trend_percentage', 0.3)
            self.spike_threshold = thresholds.get('iv_burst_percentage', 3.0)
            self.flat_threshold = thresholds.get('flat_percentage', 0.1)
            
            allowed_sources = self.strategy_config.get('data_sources', {}).get('allowed', [])
            print(f"✅ Interpretation Engine Loaded. Allowed Sources: {allowed_sources}")
            
        except Exception as e:
            print(f"⚠ Failed to load strategy config: {e}")
            # Defauts
            self.trend_threshold = 0.3  # 0.3% for trend detection
            self.spike_threshold = 3.0  # 3% for IV burst
            self.flat_threshold = 0.1   # 0.1% for flat detection
    
    def calculate_direction(self, candles: List[dict]) -> Tuple[str, float]:
        """
        Calculate direction and slope from candles.
        Returns: (direction, slope_percent)
        """
        if not candles or len(candles) < 2:
            return ("flat", 0.0)
        
        # Use close prices
        start_price = candles[0].get('close', candles[0].get('value', 0))
        end_price = candles[-1].get('close', candles[-1].get('value', 0))
        
        if start_price == 0:
            return ("flat", 0.0)
        
        change_pct = ((end_price - start_price) / start_price) * 100
        
        if change_pct > self.trend_threshold:
            return ("up", change_pct)
        elif change_pct < -self.trend_threshold:
            return ("down", change_pct)
        else:
            return ("flat", change_pct)
    
    def detect_spike(self, candles: List[dict]) -> bool:
        """Detect sudden large spike in last candle"""
        if len(candles) < 2:
            return False
        
        prev_close = candles[-2].get('close', 0)
        curr_close = candles[-1].get('close', 0)
        
        if prev_close == 0:
            return False
        
        change_pct = abs((curr_close - prev_close) / prev_close) * 100
        return change_pct > self.spike_threshold
    
    def analyze(self, 
                u_3m: List[dict], s_3m: List[dict],
                u_1m: List[dict], s_1m: List[dict],
                s_15m: List[dict],
                symbol: str = "NIFTY") -> Optional[TradingSignal]:
        """
        Multi-timeframe analysis based on 'Live Decision Model'
        
        Args:
            u_3m, s_3m: 3-minute candles (Primary Trend)
            u_1m, s_1m: 1-minute candles (Entry/Micro-shifts)
            s_15m: 15-minute straddle candles (Regime)
        """
        if not is_feature_enabled() or not u_3m or not s_3m:
            return None
        
        # 1. Regime Check (15m) - "Weather Report"
        regime = self.get_current_regime(s_15m)
        
        # 2. Primary Trend (3m)
        u3_dir, u3_slope = self.calculate_direction(u_3m)
        s3_dir, s3_slope = self.calculate_direction(s_3m)
        
        # 3. Micro Validation (1m)
        u1_dir, u1_slope = self.calculate_direction(u_1m)
        s1_dir, s1_slope = self.calculate_direction(s_1m)
        
        # Current Prices
        timestamp = datetime.now()
        u_price = u_3m[-1].get('close', 0)
        s_price = s_3m[-1].get('close', 0)
        ce_price = s_3m[-1].get('ce_close', 0) or s_3m[-1].get('ce_ltp', 0)
        pe_price = s_3m[-1].get('pe_close', 0) or s_3m[-1].get('pe_ltp', 0)
        
        signal = None
        
        # --- IV BURST CHECK (Highest Priority - Safety) ---
        # "Straddle suddenly spikes 10–15 points in 1 candle"
        # Check last 1m or 3m candle range/change
        iv_burst_threshold = self.strategy_config.get('rules', {}).get('thresholds', {}).get('iv_burst_points', 15.0)
        
        # Check 1m spike
        s1_change = 0
        if len(s_1m) >= 2:
            s1_change = s_1m[-1]['close'] - s_1m[-2]['close']
            
        if s1_change > iv_burst_threshold:
             signal = TradingSignal(
                timestamp=timestamp,
                signal_type=SignalType.IV_BURST,
                severity="high",
                title="🔴 IV BURST ALERT (>15pts)",
                interpretation=f"Sudden +{s1_change:.1f}pt spike in Straddle. Trapped shorts covering.",
                action="TIGHTEN SL IMMEDIATELY. NO FRESH TRADES.",
                underlying_direction=u3_dir, straddle_direction=s3_dir,
                underlying_price=u_price, straddle_price=s_price, ce_price=ce_price, pe_price=pe_price
            )
             
        # --- PATTERN 1: ULTRA BULLISH FOR SELLERS ---
        # "Underlying ↓ (Trending) AND Straddle ↓ (Melting)"
        elif u3_dir == "down" and s3_dir == "down":
             # Strong confirmation
             signal = TradingSignal(
                timestamp=timestamp,
                signal_type=SignalType.ULTRA_BULLISH_SELLERS,
                severity="low", # Low risk
                title="🟢 ULTRA BULLISH FOR SELLERS",
                interpretation="Trend controlled. No panic. Fast decay.",
                action="AGGRESSIVE SELL (Straddle/Strangle)",
                underlying_direction=u3_dir, straddle_direction=s3_dir,
                underlying_price=u_price, straddle_price=s_price, ce_price=ce_price, pe_price=pe_price
            )
             
        # --- PATTERN 2: RISKY TREND ---
        # "Underlying ↓ BUT Straddle ↑ (Panic)"
        elif u3_dir == "down" and s3_dir == "up":
             signal = TradingSignal(
                timestamp=timestamp,
                signal_type=SignalType.RISKY_TREND,
                severity="high",
                title="🟡 RISKY TREND (Panic)",
                interpretation="Underlying falling but Premiums spiking. Short covering active.",
                action="WAIT / HEDGE. DO NOT SELL NAKED.",
                underlying_direction=u3_dir, straddle_direction=s3_dir,
                underlying_price=u_price, straddle_price=s_price, ce_price=ce_price, pe_price=pe_price
            )
             
        # --- PATTERN 3: STRONG TREND + DEAD IV ---
        # "Underlying TREND (Up/Down) + Straddle FLAT"
        elif u3_dir in ["up", "down"] and s3_dir == "flat":
             signal = TradingSignal(
                timestamp=timestamp,
                signal_type=SignalType.STRONG_TREND,
                severity="low",
                title="🟢 STRONG TREND + DEAD IV",
                interpretation="Direction strong, IV compressed. Premium melt unstoppable.",
                action="SELL EVERY BOUNCE.",
                underlying_direction=u3_dir, straddle_direction=s3_dir,
                underlying_price=u_price, straddle_price=s_price, ce_price=ce_price, pe_price=pe_price
            )

        # --- PATTERN 4: CHOPPY ---
        # "Underlying Flat + Straddle Flat"
        elif u3_dir == "flat" and s3_dir == "flat":
             signal = TradingSignal(
                timestamp=timestamp,
                signal_type=SignalType.CHOPPY,
                severity="medium",
                title="⚪ CHOPPY MARKET",
                interpretation="Slow decay. Whipsaw risk.",
                action="REDUCE QUANTITY. Use Calendars.",
                underlying_direction=u3_dir, straddle_direction=s3_dir,
                underlying_price=u_price, straddle_price=s_price, ce_price=ce_price, pe_price=pe_price
            )

        # --- PATTERN 5: TRAP / REVERSAL ---
        # "Straddle ↓ but Underlying Whipsawing/Reversing"
        elif s3_dir == "down" and u3_dir == "up" and u3_slope > 0.1: # Small up move
             # Reversal detection using 1m for earlier signal?
             signal = TradingSignal(
                timestamp=timestamp,
                signal_type=SignalType.SHORT_COVERING_TRAP,
                severity="medium",
                title="🟡 POSSIBLE REVERSAL / TRAP",
                interpretation="Straddle still decaying but Underlying reversing up.",
                action="HALF QUANTITY or BOOK PROFITS.",
                underlying_direction=u3_dir, straddle_direction=s3_dir,
                underlying_price=u_price, straddle_price=s_price, ce_price=ce_price, pe_price=pe_price
            )

        if signal:
            self.signals.append(signal)
            self.last_signal_time = timestamp
            
        return signal
    
    def get_current_regime(self, straddle_15m_candles: List[dict]) -> dict:
        """
        Analyze 15-minute candles to determine IV regime.
        This is the "weather report" for the day.
        """
        if not straddle_15m_candles or len(straddle_15m_candles) < 2:
            return {"regime": "unknown", "description": "Insufficient data"}
        
        direction, slope = self.calculate_direction(straddle_15m_candles[-4:])  # Last hour
        
        if direction == "down":
            return {
                "regime": "low_iv",
                "description": "Low IV day - Short straddle safe",
                "action": "Aggressive selling environment"
            }
        elif direction == "up":
            return {
                "regime": "high_iv",
                "description": "High IV day - Market unstable",
                "action": "Be cautious, use hedges"
            }
        else:
            return {
                "regime": "range",
                "description": "Range day - IV flat",
                "action": "Iron condors/butterflies preferred"
            }
    
    def get_signals_for_period(self, start: datetime, end: datetime) -> List[TradingSignal]:
        """Get all signals within a time period"""
        return [s for s in self.signals if start <= s.timestamp <= end]
    
    def generate_daily_report(self, symbol: str, trading_date: date = None) -> dict:
        """
        Generate comprehensive daily trading report.
        """
        if trading_date is None:
            trading_date = date.today()
        
        # Filter signals for the day
        day_start = datetime.combine(trading_date, datetime.min.time())
        day_end = datetime.combine(trading_date, datetime.max.time())
        day_signals = self.get_signals_for_period(day_start, day_end)
        
        # Count by type
        signal_counts = {}
        for s in day_signals:
            key = s.signal_type.value
            signal_counts[key] = signal_counts.get(key, 0) + 1
        
        # Determine overall day type
        if signal_counts.get("ultra_bullish_sellers", 0) > signal_counts.get("risky_trend", 0):
            day_type = "Seller's Day"
        elif signal_counts.get("risky_trend", 0) > 2:
            day_type = "Volatile Day"
        elif signal_counts.get("choppy", 0) > 3:
            day_type = "Choppy Day"
        else:
            day_type = "Mixed Day"
        
        return {
            "symbol": symbol,
            "date": trading_date.isoformat(),
            "day_type": day_type,
            "total_signals": len(day_signals),
            "signal_counts": signal_counts,
            "signals": [s.to_dict() for s in day_signals],
            "generated_at": datetime.now().isoformat()
        }
    
    def clear_old_signals(self, keep_hours: int = 24):
        """Remove signals older than specified hours"""
        cutoff = datetime.now() - timedelta(hours=keep_hours)
        self.signals = [s for s in self.signals if s.timestamp > cutoff]


# Global instance
interpretation_engine = InterpretationEngine()


def get_interpretation(underlying_candles: List[dict], 
                       straddle_candles: List[dict],
                       symbol: str = "NIFTY") -> Optional[dict]:
    """
    Convenience function to get current interpretation.
    Returns dict format suitable for API response.
    """
    signal = interpretation_engine.analyze(underlying_candles, straddle_candles, symbol)
    if signal:
        return signal.to_dict()
    return None
