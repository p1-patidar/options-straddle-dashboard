
import os
import json
import requests
import pandas as pd
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict

class InstrumentMaster:
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(InstrumentMaster, cls).__new__(cls)
            cls._instance.initialized = False
        return cls._instance

    def __init__(self):
        if self.initialized:
            return
            
        self.url = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
        self.cache_dir = Path("./cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.file_path = self.cache_dir / "OpenAPIScripMaster.json"
        self.equity_map = {} # For underlying prices etc
        self.option_map = {} # For option tokens (flat key lookup)
        
        # HIERARCHICAL INDEX for fast filtered access:
        # symbol_index[symbol][expiry][strike][option_type] = {token, symbol}
        self.symbol_index = {}  # e.g. {'NIFTY': {date(2025,12,9): {26000: {'CE': {...}, 'PE': {...}}}}}
        
        self.initialized = True
        self.last_loaded_date = None

    def _is_file_fresh(self) -> bool:
        """Check if file exists and is from today"""
        if not self.file_path.exists():
            return False
            
        file_time = datetime.fromtimestamp(self.file_path.stat().st_mtime)
        return file_time.date() == datetime.now().date()

    def download_and_load(self):
        """Download (if needed) and load the instrument dump. Also saves dated copies for historical lookups."""
        try:
            if not self._is_file_fresh():
                print("⬇ Downloading fresh Instrument Master dump...")
                response = requests.get(self.url, timeout=30)
                if response.status_code == 200:
                    with open(self.file_path, 'wb') as f:
                        f.write(response.content)
                    print("✅ Download complete.")
                    
                    # Save dated copy for historical lookups
                    self._save_dated_copy()
                else:
                    print(f"⚠ Failed to download instrument dump: {response.status_code}")
                    # If file exists (even old), try to use it
                    if not self.file_path.exists():
                        return
            
            self._load_data()
            
        except Exception as e:
            print(f"Error in InstrumentMaster: {e}")

    def _save_dated_copy(self):
        """Save a dated copy of filtered instruments for historical backfill"""
        try:
            today = datetime.now().date()
            history_dir = self.cache_dir / "instrument_history"
            history_dir.mkdir(parents=True, exist_ok=True)
            
            dated_file = history_dir / f"instruments_{today.isoformat()}.json"
            
            # Don't overwrite if already saved today
            if dated_file.exists():
                return
            
            # Load and filter current data, then save as dated copy
            if self.file_path.exists():
                with open(self.file_path, 'r') as f:
                    data = json.load(f)
                
                # Filter to only NIFTY, BANKNIFTY, SENSEX options
                filtered = []
                for item in data:
                    name = item.get('name', '').upper()
                    if name not in ['NIFTY', 'BANKNIFTY', 'SENSEX']:
                        continue
                    exch_seg = item.get('exch_seg')
                    if exch_seg not in ['NFO', 'BFO']:
                        continue
                    instrument_type = item.get('instrumenttype')
                    if instrument_type not in ['OPTIDX', 'OPTSTK']:
                        continue
                    
                    # Store minimal data
                    filtered.append({
                        'name': name,
                        'symbol': item.get('symbol'),
                        'token': item.get('token'),
                        'expiry': item.get('expiry'),
                        'strike': item.get('strike')
                    })
                
                with open(dated_file, 'w') as f:
                    json.dump(filtered, f)
                
                print(f"💾 Saved dated instrument copy: {dated_file.name} ({len(filtered)} records)")
                
        except Exception as e:
            print(f"⚠ Error saving dated copy: {e}")

    def _load_data(self):
        """Load and filter data into memory with persistent filtered cache"""
        filtered_file_path = self.cache_dir / "filtered_instruments.json"
        
        # Check if filtered file exists and matches OpenAPIScripMaster date
        if filtered_file_path.exists() and self._is_file_fresh():
            print("📂 Loading pre-filtered instruments (fast)...")
            try:
                with open(filtered_file_path, 'r') as f:
                    serialized_data = json.load(f)
                    # Convert list of lists back to dict keys
                    # serialized format: [[symbol, expiry_str, strike, type, token, trading_symbol], ...]
                    count = 0
                    for item in serialized_data:
                        try:
                            name = item[0]
                            exp_dt = datetime.strptime(item[1], '%Y-%m-%d').date()
                            strike = item[2]
                            opt_type = item[3]
                            token = item[4]
                            trading_symbol = item[5]
                            
                            # Flat lookup
                            key = (name, exp_dt, strike, opt_type)
                            self.option_map[key] = {'token': token, 'symbol': trading_symbol}
                            
                            # Hierarchical index: symbol → expiry → strike → type
                            if name not in self.symbol_index:
                                self.symbol_index[name] = {}
                            if exp_dt not in self.symbol_index[name]:
                                self.symbol_index[name][exp_dt] = {}
                            if strike not in self.symbol_index[name][exp_dt]:
                                self.symbol_index[name][exp_dt][strike] = {}
                            self.symbol_index[name][exp_dt][strike][opt_type] = {'token': token, 'symbol': trading_symbol}
                            
                            count += 1
                        except: pass
                    
                    print(f"✅ Loaded {count} tokens into hierarchical index.")
                    self.last_loaded_date = datetime.now().date()
                    return
            except Exception as e:
                print(f"⚠ Error loading filtered cache: {e}. Falling back to source master.")

        print("📂 Loading full Instrument Master into memory (this may take a moment)...")
        try:
            with open(self.file_path, 'r') as f:
                data = json.load(f)
                
            count = 0
            filtered_list = [] # List to save to filtered file
            
            for item in data:
                # We only care about NIFTY, BANKNIFTY, SENSEX
                name = item.get('name', '').upper()
                if name not in ['NIFTY', 'BANKNIFTY', 'SENSEX']:
                    continue
                
                # Exclude future modifications if needed, but keeping simple for now
                exch_seg = item.get('exch_seg')
                if exch_seg not in ['NFO', 'BFO']:
                    continue
                
                instrument_type = item.get('instrumenttype')
                
                # Key creation
                # OPTIDX: Symbol + Expiry + Strike + OptionType
                if instrument_type in ['OPTIDX', 'OPTSTK']: # SENSEX might be OPTIDX
                    expiry = item.get('expiry')
                    strike_val = int(float(item.get('strike', 0)) / 100) # Angel strike usually multiplied by 100 for NFO, let's verify
                    # Wait, earlier I trusted float conversion. 
                    # NFO: strike 2400000 -> 24000. SENSEX: check 
                    # Actually standard Angel practice is strike has 2 decimal (24000.00) -> 2400000 in 'strike' field sometimes?
                    # Let's inspect 'strike' format. Actually standard dump has "strike": "24500.000000"
                    # So int(float(...)) is correct for values like 24500.
                    # NFO/BFO usually returns strike as is.
                    strike_val = int(float(item.get('strike', 0)))
                    if strike_val > 1000000: # If it IS scaled
                         strike_val = int(strike_val / 100)

                    # Option Type
                    if item.get('symbol', '').endswith('CE'):
                        opt_type = 'CE'
                    elif item.get('symbol', '').endswith('PE'):
                        opt_type = 'PE'
                    else:
                        continue
                        
                    try:
                        exp_dt = datetime.strptime(item.get('expiry', ''), '%d%b%Y').date()
                        trading_symbol = item['symbol']
                        token = item['token']
                        
                        # Flat Lookup Key: (Symbol, ExpiryDate, Strike, OptionType)
                        key = (name, exp_dt, strike_val, opt_type)
                        self.option_map[key] = {'token': token, 'symbol': trading_symbol}
                        
                        # Hierarchical index: symbol → expiry → strike → type
                        if name not in self.symbol_index:
                            self.symbol_index[name] = {}
                        if exp_dt not in self.symbol_index[name]:
                            self.symbol_index[name][exp_dt] = {}
                        if strike_val not in self.symbol_index[name][exp_dt]:
                            self.symbol_index[name][exp_dt][strike_val] = {}
                        self.symbol_index[name][exp_dt][strike_val][opt_type] = {'token': token, 'symbol': trading_symbol}
                        
                        # Add to list for saving (store date as string)
                        # Format: [name, expiry_str, strike, type, token, symbol]
                        filtered_list.append([name, exp_dt.isoformat(), strike_val, opt_type, token, trading_symbol])
                        count += 1
                    except:
                        pass
            
            print(f"✅ Loaded {count} relevant option tokens from dump.")
            
            # Save filtered cache
            try:
                with open(filtered_file_path, 'w') as f:
                    json.dump(filtered_list, f)
                print(f"💾 Saved filtered cache to {filtered_file_path}")
            except Exception as e:
                print(f"⚠ Could not save filtered hash: {e}")
                
            self.last_loaded_date = datetime.now().date()
            
        except Exception as e:
            print(f"Error parse instrument dump: {e}")

    def get_token(self, symbol: str, expiry_date: datetime.date, strike: int, option_type: str) -> Optional[str]:
        """Fast lookup method currently returning just token"""
        val = self.get_token_info(symbol, expiry_date, strike, option_type)
        return val['token'] if val else None

    def get_token_info(self, symbol: str, expiry_date: datetime.date, strike: int, option_type: str) -> Optional[Dict]:
        """Lookup returning full info including symbol"""
        if not self.symbol_index:
            # Try loading if empty
             self.download_and_load()
        
        # Use hierarchical index for O(1) lookup
        sym = symbol.upper()
        opt = option_type.upper()
        
        if sym in self.symbol_index:
            if expiry_date in self.symbol_index[sym]:
                if strike in self.symbol_index[sym][expiry_date]:
                    if opt in self.symbol_index[sym][expiry_date][strike]:
                        return self.symbol_index[sym][expiry_date][strike][opt]
        return None

    def get_available_expiries(self, symbol: str) -> list:
        """Get all available expiry dates for a symbol - O(1) lookup"""
        if not self.symbol_index:
            self.download_and_load()
        
        sym = symbol.upper()
        if sym in self.symbol_index:
            return sorted(self.symbol_index[sym].keys())
        return []

    def get_nearest_expiry(self, symbol: str, target_date: datetime.date) -> Optional[datetime.date]:
        """Find the nearest valid expiry date on or after target_date"""
        expiries = self.get_available_expiries(symbol)
        
        # Find first expiry >= target_date
        for exp in expiries:
            if exp >= target_date:
                return exp
        
        # If no future expiry, return the last available
        return expiries[-1] if expiries else None

    def get_available_strikes(self, symbol: str, expiry_date: datetime.date) -> list:
        """Get all available strikes for a symbol and expiry - O(1) lookup"""
        if not self.symbol_index:
            self.download_and_load()
        
        sym = symbol.upper()
        if sym in self.symbol_index:
            if expiry_date in self.symbol_index[sym]:
                return sorted(self.symbol_index[sym][expiry_date].keys())
        return []

    def get_token_fast(self, symbol: str, expiry_date: datetime.date, strike: int, option_type: str) -> Optional[str]:
        """Ultra-fast O(1) token lookup using hierarchical index"""
        info = self.get_token_info(symbol, expiry_date, strike, option_type)
        return info['token'] if info else None

    def load_for_date(self, target_date: datetime.date) -> dict:
        """
        Load historical instrument data for a specific date.
        Returns a hierarchical index for that date's instruments.
        """
        history_dir = self.cache_dir / "instrument_history"
        dated_file = history_dir / f"instruments_{target_date.isoformat()}.json"
        
        if not dated_file.exists():
            # Try to find nearest available date
            if history_dir.exists():
                available = sorted([f.stem.replace('instruments_', '') for f in history_dir.glob('instruments_*.json')])
                nearest = None
                for d in reversed(available):
                    if d <= target_date.isoformat():
                        nearest = d
                        break
                if nearest:
                    dated_file = history_dir / f"instruments_{nearest}.json"
                    print(f"📅 No data for {target_date}, using nearest: {nearest}")
                else:
                    print(f"⚠ No historical instrument data available for {target_date}")
                    return {}
            else:
                print(f"⚠ No historical instrument data directory exists")
                return {}
        
        try:
            with open(dated_file, 'r') as f:
                data = json.load(f)
            
            # Build hierarchical index from historical data
            historical_index = {}
            for item in data:
                name = item.get('name', '').upper()
                symbol = item.get('symbol', '')
                token = item.get('token')
                expiry_str = item.get('expiry', '')
                strike_raw = item.get('strike', 0)
                
                # Parse expiry
                try:
                    exp_dt = datetime.strptime(expiry_str, '%d%b%Y').date()
                except:
                    continue
                
                # Parse strike
                strike_val = int(float(strike_raw))
                if strike_val > 1000000:
                    strike_val = int(strike_val / 100)
                
                # Determine option type
                if symbol.endswith('CE'):
                    opt_type = 'CE'
                elif symbol.endswith('PE'):
                    opt_type = 'PE'
                else:
                    continue
                
                # Build hierarchical index
                if name not in historical_index:
                    historical_index[name] = {}
                if exp_dt not in historical_index[name]:
                    historical_index[name][exp_dt] = {}
                if strike_val not in historical_index[name][exp_dt]:
                    historical_index[name][exp_dt][strike_val] = {}
                historical_index[name][exp_dt][strike_val][opt_type] = {'token': token, 'symbol': symbol}
            
            print(f"📂 Loaded historical instruments for {dated_file.stem}: {len(data)} records")
            return historical_index
            
        except Exception as e:
            print(f"⚠ Error loading historical data: {e}")
            return {}

    def get_token_for_date(self, target_date: datetime.date, symbol: str, expiry_date: datetime.date, 
                           strike: int, option_type: str) -> Optional[str]:
        """
        Get token from historical instrument data for a specific date.
        Useful for backfilling historical straddle data.
        """
        # First try current index
        current_token = self.get_token_fast(symbol, expiry_date, strike, option_type)
        if current_token:
            return current_token
        
        # Load historical data for target date
        historical_index = self.load_for_date(target_date)
        
        sym = symbol.upper()
        opt = option_type.upper()
        
        if sym in historical_index:
            if expiry_date in historical_index[sym]:
                if strike in historical_index[sym][expiry_date]:
                    if opt in historical_index[sym][expiry_date][strike]:
                        return historical_index[sym][expiry_date][strike][opt]['token']
        
        return None

    def get_available_history_dates(self) -> list:
        """Get list of dates for which we have historical instrument data"""
        history_dir = self.cache_dir / "instrument_history"
        if not history_dir.exists():
            return []
        
        dates = []
        for f in history_dir.glob('instruments_*.json'):
            date_str = f.stem.replace('instruments_', '')
            try:
                dates.append(datetime.strptime(date_str, '%Y-%m-%d').date())
            except:
                pass
        return sorted(dates)
