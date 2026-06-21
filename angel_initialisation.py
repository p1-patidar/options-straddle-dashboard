from dotenv import load_dotenv, set_key
import os
import pyotp

from SmartApi.smartConnect import SmartConnect
from SmartApi import SmartWebSocket

import pandas as pd
import requests
import datetime

load_dotenv()

# Account Credentials (shared across all APIs)
ANGEL_CLIENT_ID = os.getenv("ANGEL_CLIENT_ID")
ANGEL_PASSWORD = os.getenv("ANGEL_PASSWORD")
ANGEL_TOTP_TOKEN = os.getenv("ANGEL_TOTP_TOKEN")

# API Configuration for Different Purposes
# Historical API - for getCandleData, historical data fetching
HISTORICAL_API_KEY = os.getenv("HISTORICAL_API_KEY")
HISTORICAL_SECRET_KEY = os.getenv("HISTORICAL_SECRET_KEY")

# Trading API - for placeOrder, cancelOrder, order management
TRADING_API_KEY = os.getenv("TRADING_API_KEY")
TRADING_SECRET_KEY = os.getenv("TRADING_SECRET_KEY")

# Market API - for ltpData, market feeds, WebSocket streaming
MARKET_API_KEY = os.getenv("MARKET_API_KEY")
MARKET_SECRET_KEY = os.getenv("MARKET_SECRET_KEY")

# Legacy support - fallback to old env vars if new ones not set
if not HISTORICAL_API_KEY:
    HISTORICAL_API_KEY = os.getenv("ANGEL_KEY_SECRET")
    HISTORICAL_SECRET_KEY = os.getenv("ANGEL_SECRET_KEY")
if not MARKET_API_KEY:
    MARKET_API_KEY = os.getenv("ANGEL_KEY_SECRET")
    MARKET_SECRET_KEY = os.getenv("ANGEL_SECRET_KEY")
if not TRADING_API_KEY:
    TRADING_API_KEY = os.getenv("ANGEL_KEY_SECRET")
    TRADING_SECRET_KEY = os.getenv("ANGEL_SECRET_KEY")


# Global variable to store current username
CURRENT_USER = None

def get_current_username():
    return CURRENT_USER


# Initialize SmartConnect instances for each API type
historical_api = SmartConnect(api_key=HISTORICAL_API_KEY) if HISTORICAL_API_KEY else None
trading_api = SmartConnect(api_key=TRADING_API_KEY) if TRADING_API_KEY else None
market_api = SmartConnect(api_key=MARKET_API_KEY) if MARKET_API_KEY else None

# TOTP generator (shared for all APIs - same account)
totp_token = pyotp.TOTP(ANGEL_TOTP_TOKEN) if ANGEL_TOTP_TOKEN else None

# Legacy alias for backward compatibility
obj = historical_api


def _get_api_instance(api_type: str) -> SmartConnect:
    """Get SmartConnect instance by type"""
    api_map = {
        'historical': historical_api,
        'trading': trading_api,
        'market': market_api
    }
    return api_map.get(api_type.lower(), historical_api)


def _get_env_prefix(api_type: str) -> str:
    """Get environment variable prefix for API type"""
    prefix_map = {
        'historical': 'HISTORICAL',
        'trading': 'TRADING',
        'market': 'MARKET'
    }
    return prefix_map.get(api_type.lower(), 'HISTORICAL')


def update_tokens(access_token, refresh_token, feed_token=None):
    """Legacy function - updates historical API tokens"""
    update_tokens_by_type('historical', access_token, refresh_token, feed_token)


def update_tokens_by_type(api_type: str, access_token, refresh_token, feed_token=None):
    """Update tokens for a specific API type and save to .env file"""
    api_obj = _get_api_instance(api_type)
    prefix = _get_env_prefix(api_type)
    
    if api_obj is None:
        print(f"⚠ {api_type.title()} API not configured")
        return
    
    if access_token:
        api_obj.setAccessToken(access_token)
        set_key(".env", f"{prefix}_ACCESS_TOKEN", access_token)
    if refresh_token:
        api_obj.setRefreshToken(refresh_token)
        set_key(".env", f"{prefix}_REFRESH_TOKEN", refresh_token)
    if feed_token:
        api_obj.setFeedToken(feed_token)
        set_key(".env", f"{prefix}_FEED_TOKEN", feed_token)


def reload_all_tokens():
    """
    Reload tokens from .env into all SmartConnect instances.
    
    Use this when tokens in .env have been updated externally and the 
    in-memory SmartConnect instances need to be synchronized.
    
    Useful for recovering from AG8004 (Invalid API Key) errors.
    """
    load_dotenv(override=True)
    
    for api_type in ['historical', 'trading', 'market']:
        api_obj = _get_api_instance(api_type)
        if api_obj:
            prefix = _get_env_prefix(api_type)
            access = os.getenv(f"{prefix}_ACCESS_TOKEN")
            refresh = os.getenv(f"{prefix}_REFRESH_TOKEN")
            feed = os.getenv(f"{prefix}_FEED_TOKEN")
            
            if access:
                api_obj.setAccessToken(access)
            if refresh:
                api_obj.setRefreshToken(refresh)
            if feed:
                api_obj.setFeedToken(feed)
            
            print(f"[{api_type.upper()}] Tokens reloaded from .env")


def _test_token_validity(api_obj, refresh_token: str, api_type: str) -> bool:
    """
    Quick test to check if existing tokens are still valid.
    Returns True if valid, False if expired.
    """
    try:
        if not refresh_token:
            print(f"[{api_type.upper()}] No refresh token available for validation")
            return False
        
        # Try getProfile - lightweight call that validates the session
        profile = api_obj.getProfile(refresh_token)
        
        if profile and profile.get('status'):
            global CURRENT_USER
            CURRENT_USER = profile['data'].get('name')
            print(f"[{api_type.upper()}] ✓ Token valid. User: {CURRENT_USER}")
            return True
        
        print(f"[{api_type.upper()}] Token validation failed: {profile.get('message') if profile else 'No response'}")
        return False
    except Exception as e:
        print(f"[{api_type.upper()}] Token validation error: {e}")
        return False


def _generate_new_session(api_type: str, api_obj, prefix: str) -> bool:
    """Generate a completely new session with fresh tokens."""
    try:
        print(f"[{api_type.upper()}] Generating new session...")
        totp = totp_token.now()
        data = api_obj.generateSession(ANGEL_CLIENT_ID, ANGEL_PASSWORD, totp)
        
        if data and data.get('status') and data.get('data'):
            newAccessToken = data['data']['jwtToken']
            newRefreshToken = data['data']['refreshToken']
            newFeedToken = api_obj.getfeedToken()
            
            # Strip "Bearer " prefix if present
            if newAccessToken.startswith("Bearer "):
                newAccessToken = newAccessToken.split(" ")[1]
            
            update_tokens_by_type(api_type, newAccessToken, newRefreshToken, newFeedToken)
            
            global CURRENT_USER
            CURRENT_USER = data['data']['name']
            print(f"[{api_type.upper()}] ✓ New session generated. User: {CURRENT_USER}")
            return True
        else:
            msg = data.get('message', 'Unknown error') if data else 'No response'
            print(f"[{api_type.upper()}] ✗ Login failed: {msg}")
            return False
            
    except Exception as e:
        print(f"[{api_type.upper()}] ✗ Session generation error: {e}")
        return False


def initialize_api_by_type(api_type: str) -> bool:
    """
    Initialize a specific API type with SMART token validation.
    
    Flow:
    1. Load existing tokens from .env
    2. TEST if tokens are valid (quick API call)
    3. If valid → use them, skip login
    4. If invalid → generate new session
    5. If new session fails and this is 'market' → try fallback tokens from TRADING
    
    Args:
        api_type: One of 'historical', 'trading', or 'market'
        
    Returns:
        bool: True if initialization successful, False otherwise
    """
    try:
        load_dotenv(override=True)
        global CURRENT_USER
        
        api_obj = _get_api_instance(api_type)
        prefix = _get_env_prefix(api_type)
        
        if api_obj is None:
            print(f"⚠ {api_type.title()} API not configured (no API key)")
            return False
        
        accessToken = os.getenv(f"{prefix}_ACCESS_TOKEN")
        refreshToken = os.getenv(f"{prefix}_REFRESH_TOKEN")
        feedToken = os.getenv(f"{prefix}_FEED_TOKEN")
        
        # --- STEP 1: TEST EXISTING TOKENS (if they exist) ---
        if accessToken and refreshToken and feedToken:
            print(f"[{api_type.upper()}] Testing existing tokens...")
            api_obj.setAccessToken(accessToken)
            api_obj.setRefreshToken(refreshToken)
            api_obj.setFeedToken(feedToken)
            
            if _test_token_validity(api_obj, refreshToken, api_type):
                print(f"[{api_type.upper()}] ✓ Existing tokens are valid, skipping login!")
                return True
            else:
                print(f"[{api_type.upper()}] Existing tokens expired, will generate new session...")
        else:
            print(f"[{api_type.upper()}] No existing tokens found, generating new session...")
        
        # --- STEP 2: GENERATE NEW SESSION ---
        success = _generate_new_session(api_type, api_obj, prefix)
        
        # --- STEP 3: FALLBACK FOR MARKET API ---
        # If MARKET token generation fails, try using TRADING tokens for WebSocket
        if not success and api_type == 'market':
            print(f"[MARKET] Primary token generation failed, trying TRADING token fallback...")
            
            trading_access = os.getenv("TRADING_ACCESS_TOKEN")
            trading_refresh = os.getenv("TRADING_REFRESH_TOKEN")
            trading_feed = os.getenv("TRADING_FEED_TOKEN")
            
            if trading_feed and trading_access:
                print("[MARKET] Found TRADING tokens, testing validity...")
                api_obj.setAccessToken(trading_access)
                if trading_refresh:
                    api_obj.setRefreshToken(trading_refresh)
                api_obj.setFeedToken(trading_feed)
                
                # Copy TRADING tokens to MARKET for consistency
                set_key(".env", "MARKET_ACCESS_TOKEN", trading_access)
                if trading_refresh:
                    set_key(".env", "MARKET_REFRESH_TOKEN", trading_refresh)
                set_key(".env", "MARKET_FEED_TOKEN", trading_feed)
                
                print("[MARKET] ✓ Using TRADING tokens as fallback for WebSocket")
                return True
            else:
                print("[MARKET] No TRADING fallback tokens available")
        
        return success

    except Exception as e:
        print(f"[{api_type.upper()}] ✗ Critical error occurred: {e}")
        return False


def initialize_angel():
    """
    Legacy function - initializes the Historical API for backward compatibility.
    Use initialize_api_by_type() for specific API initialization.
    """
    return initialize_api_by_type('historical')


def initialize_all_apis():
    """
    Initialize all configured APIs (Historical, Trading, Market).
    
    NOTE: Adds delays between each API initialization to avoid triggering
    Angel One's rate limiter on generateSession() calls.
    
    Returns:
        dict: Results for each API type {'historical': bool, 'trading': bool, 'market': bool}
    """
    import time
    results = {}
    api_types = ['historical', 'trading', 'market']
    
    for i, api_type in enumerate(api_types):
        api_obj = _get_api_instance(api_type)
        if api_obj:
            # Add delay between API initializations to avoid rate limit on login
            if i > 0:
                print(f"\n⏳ Waiting 3 seconds before next API initialization (rate limit protection)...")
                time.sleep(3)
            
            print(f"\n{'='*50}")
            print(f"Initializing {api_type.upper()} API...")
            print(f"{'='*50}")
            results[api_type] = initialize_api_by_type(api_type)
        else:
            print(f"⚠ {api_type.title()} API not configured, skipping...")
            results[api_type] = False
    
    return results


if __name__ == "__main__":
    # When run directly, initialize all APIs
    results = initialize_all_apis()
    print(f"\n{'='*50}")
    print("Initialization Results:")
    for api_type, success in results.items():
        status = "✓ Success" if success else "✗ Failed"
        print(f"  {api_type.title()}: {status}")


def verify_connection(api_obj):
    """
    Diagnostic: Check connection and print Username to terminal (stdout).
    Useful for verifying if API is truly down or just hitting a temporary error.
    """
    try:
        # Try to get refresh token from object or env
        refresh_token = getattr(api_obj, "refreshToken", None)
        if not refresh_token:
            # Try to determine which API this is and get the right token
            if api_obj == historical_api:
                refresh_token = os.getenv("HISTORICAL_REFRESH_TOKEN") or os.getenv("ANGEL_REFRESH_TOKEN")
            elif api_obj == market_api:
                refresh_token = os.getenv("MARKET_REFRESH_TOKEN") or os.getenv("ANGEL_REFRESH_TOKEN")
            elif api_obj == trading_api:
                refresh_token = os.getenv("TRADING_REFRESH_TOKEN") or os.getenv("ANGEL_REFRESH_TOKEN")
            else:
                refresh_token = os.getenv("ANGEL_REFRESH_TOKEN")

        if not refresh_token:
             print(f"❌ Connection Check: No refresh token available to verify profile.")
             return False

        userProfile = api_obj.getProfile(refresh_token)
        if userProfile and userProfile.get('status'):
            name = userProfile['data']['name']
            global CURRENT_USER
            CURRENT_USER = name
            print(f"✓ Connection Verified. User: {name}")
            return True
        else:
            msg = userProfile.get('message', 'Unknown Error') if userProfile else 'No Response'
            print(f"❌ Connection Check Failed: {msg}")
            return False
    except Exception as e:
        print(f"❌ Connection Check Exception: {e}")
        return False
