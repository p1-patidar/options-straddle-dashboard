
import os
import sys
import logging
from datetime import date
from dotenv import load_dotenv

# Add current dir to path
sys.path.append(os.path.abspath("."))

from SmartApi import SmartConnect
from straddle_data_manager import StraddleDataManager
from straddle_data_fetcher import StraddleDataFetcher, RateLimiter
import pyotp

# Setup logging to console
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def test_fetch():
    print("\n🚀 STARTING SENSEX VERIFICATION...\n")
    load_dotenv()
    
    # Use Historical API for straddle data fetching (has separate rate limits)
    api_key = os.getenv("HISTORICAL_API_KEY") or os.getenv("ANGEL_API_KEY")
    client_id = os.getenv("ANGEL_CLIENT_ID")
    password = os.getenv("ANGEL_PASSWORD")
    totp_token = os.getenv("ANGEL_TOTP_TOKEN")
    
    # 1. Connect - Using Historical API
    print("1️⃣  Connecting to Angel Broking (Historical API)...")
    smart_api = SmartConnect(api_key=api_key)
    try:
        totp = pyotp.TOTP(totp_token).now()
        data = smart_api.generateSession(client_id, password, totp)
        if not data['status']:
            print(f"❌ Login failed: {data['message']}")
            return
        print("✅ Login Successful")
    except Exception as e:
        print(f"❌ Login Error: {e}")
        return

    # 2. Init Manager
    print("2️⃣  Initializing Data Manager...")
    rate_limiter = RateLimiter(max_calls=3, period=1.0)
    fetcher = StraddleDataFetcher(smart_api) # Rate limiter optional here for test
    manager = StraddleDataManager(smart_api, cache_dir="./cache", rate_limiter=rate_limiter)
    
    # 3. Test Date Logic
    last_trading_day = manager._get_last_trading_day()
    print(f"📅 Manager determined Last Trading Day: {last_trading_day}")
    
    today = date.today()
    if last_trading_day == today:
        print("⚠ Warning: Manager thinks Today is Last Trading Day (Market Open?)")
    else:
        print("✅ Date Logic Correct (Yesterday/Friday)")

    # 4. Fetch SENSEX Data (Yesterday)
    target_date = last_trading_day
    # Ensure we use yesterday if today is invalid
    if target_date == today:
         import datetime
         now = datetime.datetime.now()
         if now.hour < 9:
             target_date = today # Logic says today-1 but if function failed?
             pass 

    print(f"\n3️⃣  Fetching SENSEX Straddle for {target_date} (Force Fetch)...")
    
    # Use Friday expiry (Dec 12) or closest
    expiry = date(2025, 12, 12) 
    
    try:
        df = manager.calculate_rolling_straddle(
            symbol="SENSEX",
            expiry=expiry,
            timeframe="5min",
            trading_date=target_date, # Explicitly pass date
            cache_first=False # FORCE API CALL
        )
        
        if df is not None and not df.empty:
            print(f"\n✅ SUCCESS! Fetched {len(df)} candles for SENSEX")
            print(f"   First candle: {df.iloc[0]['timestamp']}")
            print(f"   Last candle:  {df.iloc[-1]['timestamp']}")
        else:
            print("\n❌ FAILED. No data returned.")
            
    except Exception as e:
        print(f"\n❌ CRITICAL ERROR during fetch: {e}")

if __name__ == "__main__":
    test_fetch()
