"""
Utility functions for options trading with Angel Broking API
Handles strike calculations, expiry dates, and symbol mappings
"""

import datetime
from typing import Dict, Tuple

# Symbol configurations
SYMBOL_CONFIG = {
    'NIFTY': {
        'name': 'NIFTY',
        'token': '99926000',  # Nifty 50 index token
        'exchange': 'NSE',
        'options_exchange': 'NFO',  # Options trade on NFO
        'strike_interval': 50,
        'lot_size': 50
    },
    'BANKNIFTY': {
        'name': 'BANKNIFTY',
        'token': '99926009',  # Bank Nifty index token
        'exchange': 'NSE',
        'options_exchange': 'NFO',  # Options trade on NFO
        'strike_interval': 100,
        'lot_size': 15
    },
    'SENSEX': {
        'name': 'SENSEX',
        'options_name': 'SENSEX',  # SENSEX50 for options
        'token': '99919000',  # Sensex index token
        'exchange': 'BSE',
        'options_exchange': 'BFO',  # Options trade on BFO (BSE F&O)
        'strike_interval': 100,
        'lot_size': 10
    }
}

def get_strike_interval(symbol: str) -> int:
    """
    Get the strike price interval for a given symbol
    
    Args:
        symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
        
    Returns:
        Strike interval (50 for Nifty, 100 for BankNifty and Sensex)
    """
    symbol = symbol.upper()
    if symbol in SYMBOL_CONFIG:
        return SYMBOL_CONFIG[symbol]['strike_interval']
    return 50  # Default fallback


# Cache for dynamically detected strike gaps
_detected_strike_gaps = {}


def detect_strike_gap_from_instruments(symbol: str, expiry, smart_api=None) -> int:
    """
    Dynamically detect the strike gap by analyzing actual instrument data.
    Fetches options contracts for the given symbol/expiry and calculates
    the actual difference between adjacent strikes.
    
    Args:
        symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
        expiry: Expiry date
        smart_api: Angel SmartAPI instance
        
    Returns:
        Detected strike interval, or config default if detection fails
    """
    global _detected_strike_gaps
    symbol = symbol.upper()
    
    # Check cache first
    cache_key = f"{symbol}_{expiry}"
    if cache_key in _detected_strike_gaps:
        return _detected_strike_gaps[cache_key]
    
    try:
        if smart_api is None:
            return get_strike_interval(symbol)
        
        # Import here to avoid circular imports
        from datetime import datetime as dt
        
        # Format expiry for search
        if isinstance(expiry, str):
            expiry_str = expiry
        else:
            expiry_str = expiry.strftime('%d%b%y').upper()
        
        # Search for CE options to get strike list
        search_pattern = f"{symbol}{expiry_str}"
        
        try:
            result = smart_api.searchScrip("NFO", search_pattern)
            if result and result.get('data'):
                instruments = result['data']
                
                # Extract strikes from CE options
                strikes = set()
                for inst in instruments:
                    if 'CE' in inst.get('tradingsymbol', ''):
                        # Extract strike from symbol like NIFTY09DEC2526000CE
                        tsym = inst['tradingsymbol']
                        try:
                            # Remove symbol and expiry prefix
                            strike_str = tsym.replace(search_pattern, '').replace('CE', '').replace('PE', '')
                            if strike_str.isdigit():
                                strikes.add(int(strike_str))
                        except:
                            continue
                
                if len(strikes) >= 2:
                    # Sort strikes and find the most common gap
                    sorted_strikes = sorted(strikes)
                    gaps = [sorted_strikes[i+1] - sorted_strikes[i] for i in range(len(sorted_strikes)-1)]
                    
                    if gaps:
                        # Get most common gap (mode)
                        from collections import Counter
                        gap_counts = Counter(gaps)
                        detected_gap = gap_counts.most_common(1)[0][0]
                        
                        print(f"✓ Detected strike gap for {symbol}: {detected_gap}")
                        _detected_strike_gaps[cache_key] = detected_gap
                        return detected_gap
                        
        except Exception as e:
            print(f"⚠ Error searching instruments: {e}")
            
    except Exception as e:
        print(f"⚠ Error detecting strike gap: {e}")
    
    # Fallback to config
    return get_strike_interval(symbol)


def get_atm_strike_dynamic(current_price: float, symbol: str, expiry=None, smart_api=None) -> int:
    """
    Calculate the At-The-Money (ATM) strike price using dynamically detected strike gap.
    
    Args:
        current_price: Current price of the underlying index
        symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
        expiry: Expiry date (optional, for dynamic detection)
        smart_api: Angel SmartAPI instance (optional, for dynamic detection)
        
    Returns:
        Nearest ATM strike price
    """
    if expiry and smart_api:
        interval = detect_strike_gap_from_instruments(symbol, expiry, smart_api)
    else:
        interval = get_strike_interval(symbol)
    
    # Round to nearest strike interval
    atm_strike = round(current_price / interval) * interval
    return int(atm_strike)


def get_atm_strike(current_price: float, symbol: str) -> int:
    """
    Calculate the At-The-Money (ATM) strike price
    
    Args:
        current_price: Current price of the underlying index
        symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
        
    Returns:
        Nearest ATM strike price
    """
    interval = get_strike_interval(symbol)
    # Round to nearest strike interval
    atm_strike = round(current_price / interval) * interval
    return int(atm_strike)


def get_next_thursday() -> datetime.date:
    """
    Get the next Thursday (weekly expiry for Nifty/BankNifty)
    
    Returns:
        Next Thursday's date
    """
    today = datetime.date.today()
    days_ahead = 3 - today.weekday()  # Thursday is 3 (0=Monday)
    
    if days_ahead < 0:  # If today is Friday/Saturday/Sunday, get next week's Thursday
        days_ahead += 7
    
    return today + datetime.timedelta(days=days_ahead)


def get_next_expiry(symbol: str = 'NIFTY') -> datetime.date:
    """
    Get the next expiry date for the given symbol
    
    Args:
        symbol: Index symbol (NIFTY, BANKNIFTY have weekly; SENSEX may vary)
        
    Returns:
        Next expiry date
    """
    # For now, using weekly expiry (Thursday) for all
    # In production, you'd fetch actual expiry dates from API
    return get_next_thursday()


def get_default_expiry(symbol: str = 'NIFTY') -> datetime.date:
    """
    Get the default expiry date to select.
    If today is expiry day and market is closed (> 15:30), return next expiry.
    Otherwise return the upcoming expiry.
    
    Args:
        symbol: Index symbol
        
    Returns:
        Default expiry date
    """
    next_expiry = get_next_expiry(symbol)
    today = datetime.date.today()
    
    # If today is the expiry day
    if next_expiry == today:
        now = datetime.datetime.now()
        # Check if market is closed (after 3:30 PM)
        if now.hour > 15 or (now.hour == 15 and now.minute >= 30):
            # Return the following expiry (next week)
            return next_expiry + datetime.timedelta(days=7)
            
    return next_expiry


def get_upcoming_expiries(symbol: str = 'NIFTY', count: int = 5) -> list:
    """
    Get a list of upcoming expiry dates
    
    Args:
        symbol: Index symbol
        count: Number of expiries to return
        
    Returns:
        List of expiry dates
    """
    next_expiry = get_next_expiry(symbol)
    expiries = []
    
    for i in range(count):
        expiry = next_expiry + datetime.timedelta(weeks=i)
        expiries.append(expiry)
        
    return expiries


def format_option_symbol(symbol: str, expiry: datetime.date, strike: int, option_type: str) -> str:
    """
    Format option symbol for Angel Broking API
    
    Args:
        symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
        expiry: Expiry date
        strike: Strike price
        option_type: 'CE' for Call or 'PE' for Put
        
    Returns:
        Formatted option symbol (e.g., NIFTY27NOV2522000CE)
    """
    symbol = symbol.upper()
    expiry_str = expiry.strftime('%d%b%y').upper()
    return f"{symbol}{expiry_str}{strike}{option_type}"


def get_futures_symbol(symbol: str, expiry: datetime.date) -> str:
    """
    Format futures symbol for Angel Broking API
    
    Args:
        symbol: Index symbol (NIFTY, BANKNIFTY, SENSEX)
        expiry: Expiry date
        
    Returns:
        Formatted futures symbol (e.g., NIFTY28NOV24FUT)
    """
    symbol = symbol.upper()
    expiry_str = expiry.strftime('%d%b%y').upper()
    return f"{symbol}{expiry_str}FUT"


def get_symbol_info(symbol: str) -> Dict:
    """
    Get complete configuration for a symbol
    
    Args:
        symbol: Index symbol
        
    Returns:
        Dictionary with symbol configuration
    """
    symbol = symbol.upper()
    return SYMBOL_CONFIG.get(symbol, SYMBOL_CONFIG['NIFTY'])


def calculate_straddle_price(call_premium: float, put_premium: float) -> float:
    """
    Calculate total straddle price
    
    Args:
        call_premium: Premium of ATM Call option
        put_premium: Premium of ATM Put option
        
    Returns:
        Total straddle price (sum of both premiums)
    """
    return call_premium + put_premium


def round_to_tick_size(price: float, tick_size: float = 0.05) -> float:
    """
    Round price to nearest tick size
    
    Args:
        price: Raw price value
        tick_size: Minimum price movement (default 0.05 for options)
        
    Returns:
        Price rounded to nearest tick
    """
    return round(price / tick_size) * tick_size
