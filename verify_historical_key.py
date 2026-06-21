"""
Standalone test script to verify HISTORICAL_API_KEY works.
This creates a FRESH session and tests getCandleData independently.
"""

from dotenv import load_dotenv
import os
import pyotp
from SmartApi.smartConnect import SmartConnect

load_dotenv()

# --- GET CREDENTIALS ---
# Test with TRADING_API_KEY to see if it works for historical data
HISTORICAL_API_KEY = os.getenv("TRADING_API_KEY")  # Using TRADING key to test

CLIENT_CODE = os.getenv("ANGEL_CLIENT_ID")
PIN = os.getenv("ANGEL_PASSWORD")
TOTP_SECRET = os.getenv("ANGEL_TOTP_TOKEN")


print("=" * 60)
print("HISTORICAL API KEY TEST")
print("=" * 60)
print(f"API Key: {HISTORICAL_API_KEY}")
print(f"Client ID: {CLIENT_CODE}")
print()

if not all([HISTORICAL_API_KEY, CLIENT_CODE, PIN, TOTP_SECRET]):
    print("❌ Missing credentials in .env file!")
    exit(1)

# --- CREATE FRESH SESSION ---
print("1️⃣  Creating SmartConnect with HISTORICAL_API_KEY...")
smart_api = SmartConnect(api_key=HISTORICAL_API_KEY)

print("2️⃣  Generating TOTP...")
try:
    totp = pyotp.TOTP(TOTP_SECRET).now()
    print(f"   TOTP: {totp}")
except Exception as e:
    print(f"❌ TOTP generation failed: {e}")
    exit(1)

print("3️⃣  Generating NEW session (fresh login)...")
try:
    data = smart_api.generateSession(CLIENT_CODE, PIN, totp)
    
    if data and data.get('status'):
        print(f"   ✅ Login SUCCESS! User: {data['data'].get('name')}")
        access_token = data['data']['jwtToken']
        refresh_token = data['data']['refreshToken']
    else:
        print(f"   ❌ Login FAILED: {data.get('message', data)}")
        exit(1)
except Exception as e:
    print(f"   ❌ Login exception: {e}")
    exit(1)

# --- TEST getCandleData ---
print()
print("4️⃣  Testing getCandleData (NIFTY index - 99926000)...")

test_params = {
    "exchange": "NSE",
    "symboltoken": "99926000",  # NIFTY 50 index
    "interval": "ONE_DAY",
    "fromdate": "2025-12-01 09:15",
    "todate": "2025-12-11 15:30"
}

print(f"   Request: {test_params}")

try:
    response = smart_api.getCandleData(test_params)
    
    if response and response.get('status') and response.get('data'):
        print(f"   ✅ getCandleData SUCCESS!")
        print(f"   Records: {len(response['data'])}")
        print(f"   Sample: {response['data'][0]}")
    else:
        print(f"   ❌ getCandleData FAILED!")
        print(f"   Error: {response}")
        print()
        print("   This means the HISTORICAL_API_KEY is INVALID or DEACTIVATED.")
        print("   Please check your Angel One SmartAPI dashboard.")
except Exception as e:
    print(f"   ❌ Exception: {e}")

print()
print("=" * 60)
print("TEST COMPLETE")
print("=" * 60)
