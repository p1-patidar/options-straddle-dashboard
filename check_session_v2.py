from SmartApi.smartConnect import SmartConnect
import requests
import inspect

try:
    obj = SmartConnect(api_key="test")
    # print("ATTRIBUTES:", dir(obj))
    found = False
    for attr in dir(obj):
        try:
            val = getattr(obj, attr)
            if isinstance(val, requests.Session):
                print(f"FOUND_SESSION_ATTR: {attr}")
                found = True
        except: pass
    if not found:
        print("NO SESSION ATTRIBUTE FOUND. Checking hidden...")
        for attr in dir(obj):
             if 'session' in attr.lower() or 'client' in attr.lower():
                 print(f"Candidate: {attr} (Type: {type(getattr(obj, attr))})")

except Exception as e:
    print(f"ERROR: {e}")
