"""
ATM Straddle Dashboard - One-Click Launcher
Cross-platform launcher that works on Windows, Mac, and Linux

Developed by: Pawan Patidar
Brand: Smart Traders India
YouTube: @SmartTradersIndia | @AlgoExpert-OO7
Instagram: @smart_traders_hub
"""

import subprocess
import sys
import os
import time
from pathlib import Path

# Colors for terminal output
class Colors:
    BLUE = '\033[94m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    END = '\033[0m'
    BOLD = '\033[1m'

def print_colored(message, color=Colors.END):
    """Print colored message"""
    print(f"{color}{message}{Colors.END}")

def check_command(command):
    """Check if a command exists"""
    try:
        subprocess.run([command, "--version"], 
                      stdout=subprocess.DEVNULL, 
                      stderr=subprocess.DEVNULL)
        return True
    except FileNotFoundError:
        # On Windows, check common npm installation path
        if command == "npm" and sys.platform == "win32":
            npm_path = Path(r"C:\Program Files\nodejs\npm.cmd")
            if npm_path.exists():
                return True
        return False

def main():
    print("=" * 60)
    print("  ATM STRADDLE CHART - ONE-CLICK LAUNCHER")
    print("=" * 60)
    print()

    # Get script directory
    script_dir = Path(__file__).parent.absolute()
    os.chdir(script_dir)

    # Check Python
    if not sys.version_info >= (3, 8):
        print_colored("❌ Python 3.8+ required", Colors.RED)
        sys.exit(1)

    # Check Node.js/npm
    if not check_command("npm"):
        print_colored("❌ Node.js/npm not found. Please install Node.js", Colors.RED)
        sys.exit(1)

    # Install Python dependencies
    print_colored("📦 Checking Python dependencies...", Colors.BLUE)    
    try:
        import fastapi
        import uvicorn
        print_colored("✓ Python dependencies installed", Colors.GREEN)
    except ImportError:
        print_colored("Installing Python                                                    ...", Colors.YELLOW)
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements_api.txt"])

    # Install Node dependencies
    print_colored("📦 Checking Node.js dependencies...", Colors.BLUE)
    frontend_dir = script_dir / "frontend"
    node_modules = frontend_dir / "node_modules"
    
    # Determine npm command (use full path on Windows if not in PATH)
    npm_cmd = "npm"
    if sys.platform == "win32":
        npm_path = Path(r"C:\Program Files\nodejs\npm.cmd")
        if npm_path.exists():
            npm_cmd = str(npm_path)
    
    if not node_modules.exists():
        print_colored("Installing Node.js dependencies (this may take a minute)...", Colors.YELLOW)
        subprocess.run(f"{npm_cmd} install", cwd=frontend_dir, shell=True)
    else:
        print_colored("✓ Node.js dependencies installed", Colors.GREEN)

    print()
    print_colored("✅ All dependencies ready!", Colors.GREEN)
    print()
    print()
    print("=" * 60)
    print("  STARTING SERVERS")
    print("=" * 60)
    print()

    # --- AUTO-CLEANUP EXISTING INSTANCES ---
    print_colored("🧹 Cleaning up port 8000 & 5173...", Colors.BLUE)
    try:
        if sys.platform == "win32":
            # Windows: Find PID by port and kill
            for port in [8000, 5173]:
                try:
                    # Find PID
                    cmd = f"netstat -ano | findstr :{port}"
                    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
                    lines = result.stdout.strip().split('\n')
                    for line in lines:
                        parts = line.split()
                        if len(parts) > 4:
                            pid = parts[-1] 
                            # Kill PID
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                except: pass
        else:
            # Mac/Linux: Kill anything on port 8000 (API) and 5173 (Frontend)
            subprocess.run("lsof -t -i:8000 | xargs kill -9", shell=True, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
            subprocess.run("lsof -t -i:5173 | xargs kill -9", shell=True, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        
        time.sleep(1) # Wait for cleanup
        print_colored("✓ Ports cleared", Colors.GREEN)
    except Exception as e:
        print_colored(f"⚠️ Cleanup warning: {e}", Colors.YELLOW)
    
    # --- START SERVERS ---
    print_colored("🚀 Starting FastAPI backend on http://localhost:8000", Colors.BLUE)
    print_colored("🚀 Starting React frontend on http://localhost:5173", Colors.BLUE)
    print()
    print("Press Ctrl+C to stop both servers")
    print()

    # Check for virtual environment
    venv_python = script_dir / ".venv" / "bin" / "python"
    if venv_python.exists():
        python_cmd = str(venv_python)
        print_colored(f"Using virtual environment: {python_cmd}", Colors.GREEN)
    else:
        python_cmd = sys.executable
        print_colored(f"Using system python: {python_cmd}", Colors.YELLOW)

    # Start backend
    print_colored("Starting backend...", Colors.BLUE)
    backend_process = subprocess.Popen(
        [python_cmd, "api_server.py"]
        # Let output flow to terminal
    )

    # Wait for backend to start
    time.sleep(3)

    # Start frontend
    print_colored("Starting frontend...", Colors.BLUE)
    frontend_process = subprocess.Popen(
        f"{npm_cmd} run dev",
        cwd=frontend_dir,
        shell=True
        # Let output flow to terminal
    )
    
    # Open browser
    # Open browser
    print_colored("Opening browser...", Colors.GREEN)
    time.sleep(2) # Give frontend a moment
    url = "http://localhost:5173"
    try:
        if sys.platform == 'darwin':
            # MacOS: Force Google Chrome
            subprocess.run(['open', '-a', 'Google Chrome', url], check=False)
        else:
            # Fallback for Windows/Linux
            import webbrowser
            webbrowser.open(url)
    except Exception as e:
        print_colored(f"Could not open browser automatically: {e}", Colors.YELLOW)
        import webbrowser
        webbrowser.open(url)

    try:
        # Wait for both processes
        backend_process.wait()
        frontend_process.wait()

    except KeyboardInterrupt:
        print()
        print_colored("Shutting down servers...", Colors.YELLOW)
        backend_process.terminate()
        frontend_process.terminate()
        
        # Wait for graceful shutdown
        try:
            backend_process.wait(timeout=5)
            frontend_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            backend_process.kill()
            frontend_process.kill()
        
        print_colored("✓ Servers stopped", Colors.GREEN)

if __name__ == "__main__":
    main()
