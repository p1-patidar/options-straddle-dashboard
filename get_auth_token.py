import asyncio
from playwright.async_api import async_playwright
import time

async def run():
    async with async_playwright() as p:
        # Launch browser in headful mode so user can interact
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        # Variable to store the token
        auth_token = None

        # Define network handler to capture the token
        async def handle_request(route, request):
            nonlocal auth_token
            # Check headers for Authorization
            headers = request.headers
            if "authorization" in headers:
                token = headers["authorization"]
                if token.startswith("Bearer "):
                    print(f"Found Authorization Token in request to: {request.url}")
                    auth_token = token
            
            # Continue the request
            await route.continue_()

        async def handle_response(response):
            nonlocal auth_token
            # Sometimes token is in response, but usually for Angel One it's in the request header
            # after login. We can also check response bodies if needed, but let's stick to headers first.
            pass

        # Enable request interception
        # We'll use page.on("request") instead of route for passive listening if possible, 
        # but to inspect headers reliably, route is good or just request listener.
        # Let's use a simple event listener for requests to avoid blocking.
        
        def on_request(request):
            nonlocal auth_token
            headers = request.headers
            if "authorization" in headers and auth_token is None:
                token = headers["authorization"]
                if token.startswith("Bearer "):
                    print(f"\n[SUCCESS] Captured Auth Token!")
                    auth_token = token
                    
                    # Save to file
                    with open("auth_token.txt", "w") as f:
                        f.write(token)
                    print("Token saved to auth_token.txt")

        page.on("request", on_request)

        print("Navigating to Angel One Login...")
        await page.goto("https://www.angelone.in/login/")

        print("Please log in manually in the browser window.")
        print("Waiting for Authorization header to appear in network traffic...")

        # Wait until token is found or timeout
        start_time = time.time()
        while auth_token is None:
            if time.time() - start_time > 300: # 5 minute timeout
                print("Timeout waiting for login.")
                break
            await asyncio.sleep(1)

        if auth_token:
            print("\nToken successfully retrieved.")
            # Give a little time for the user to see the success
            await asyncio.sleep(2)
        else:
            print("\nFailed to retrieve token.")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
