from SmartApi import SmartConnect
# from logzero import logger # Removed
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
import pandas as pd
from datetime import datetime, timedelta
import os
from dotenv import load_dotenv
from angel_initialisation import initialize_angel

# Load environment variables
load_dotenv()

def get_historical_data():
    # 1. Get Credentials from Env - Use Historical API (has separate rate limits)
    api_key = os.getenv("HISTORICAL_API_KEY") or os.getenv("ANGEL_KEY_SECRET")
    
    if not api_key:
        logger.error("HISTORICAL_API_KEY or ANGEL_KEY_SECRET not found in .env")
        return

    # 2. Initialize SmartConnect
    smartApi = SmartConnect(api_key=api_key)

    # 3. Check Token Validity & Refresh if needed
    # Use Historical API tokens with fallback to legacy
    access_token = os.getenv("HISTORICAL_ACCESS_TOKEN") or os.getenv("ANGEL_ACCESS_TOKEN")
    refresh_token = os.getenv("HISTORICAL_REFRESH_TOKEN") or os.getenv("ANGEL_REFRESH_TOKEN")
    
    session_valid = False
    
    if access_token and refresh_token:
        smartApi.setAccessToken(access_token)
        smartApi.setRefreshToken(refresh_token)
        
        # Verify with a lightweight call (e.g. getProfile)
        try:
            res = smartApi.getProfile(refresh_token)
            if res and res.get('status'):
                session_valid = True
                print(f"Session valid. User: {res['data']['name']}")
            else:
                print("Session invalid or expired.")
        except Exception as e:
            print(f"Error checking session: {e}")
    
    # 4. If session is invalid, run initialization
    if not session_valid:
        print("Running Angel Initialization to get fresh tokens...")
        success = initialize_angel()
        
        if success:
            # Reload env vars to get the new tokens
            load_dotenv(override=True)
            access_token = os.getenv("HISTORICAL_ACCESS_TOKEN") or os.getenv("ANGEL_ACCESS_TOKEN")
            refresh_token = os.getenv("HISTORICAL_REFRESH_TOKEN") or os.getenv("ANGEL_REFRESH_TOKEN")
            
            if access_token and refresh_token:
                smartApi.setAccessToken(access_token)
                smartApi.setRefreshToken(refresh_token)
                session_valid = True
                print("Initialization successful. Tokens updated.")
            else:
                logger.error("Initialization reported success but tokens are missing.")
                return
        else:
            logger.error("Angel Initialization failed.")
            return

    if not session_valid:
        logger.error("Could not establish a valid session.")
        return

    # 5. Define Parameters for Nifty 50
    # Exchange: NSE
    # Symbol Token: 99926000 (Nifty 50 Index)
    
    token = "99926000" 
    exchange = "NSE"
    interval = "ONE_DAY" 
    
    # Calculate date range (e.g., last 30 days)
    to_date = datetime.now()
    from_date = to_date - timedelta(days=30)
    
    from_date_str = from_date.strftime("%Y-%m-%d %H:%M")
    to_date_str = to_date.strftime("%Y-%m-%d %H:%M")

    historicParam = {
        "exchange": exchange,
        "symboltoken": token,
        "interval": interval,
        "fromdate": from_date_str, 
        "todate": to_date_str
    }

    print(f"Fetching data for {token} from {from_date_str} to {to_date_str}...")

    # 6. Fetch Data
    try:
        candle_data = smartApi.getCandleData(historicParam)
        
        if candle_data and candle_data.get('status'):
             candles = candle_data['data']
             if not candles:
                 print("No data returned.")
                 return

             # Create DataFrame
             columns = ["Timestamp", "Open", "High", "Low", "Close", "Volume"]
             df = pd.DataFrame(candles, columns=columns)
             
             # Convert Timestamp
             df['Timestamp'] = pd.to_datetime(df['Timestamp'])
             
             print("\n--- Nifty 50 Historical Data ---")
             print(df.head())
             print(f"\nTotal Records: {len(df)}")
             
             # Save to CSV
             filename = "nifty_50_history.csv"
             df.to_csv(filename, index=False)
             print(f"Data saved to {filename}")
             
        else:
             logger.error(f"Data Fetch Failed: {candle_data}")
             return

    except Exception as e:
        logger.error(f"Error fetching data: {e}")

if __name__ == "__main__":
    get_historical_data()
