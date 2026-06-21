from SmartApi.smartConnect import SmartConnect
try:
    obj = SmartConnect(api_key="test")
    print("ATTRIBUTES:", dir(obj))
    # Check specifically for session objects
    import requests
    for attr in dir(obj):
        try:
            val = getattr(obj, attr)
            if isinstance(val, requests.Session):
                print(f"FOUND SESSION: {attr}")
        except: pass
except Exception as e:
    print(e)
