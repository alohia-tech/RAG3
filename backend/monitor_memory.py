#!/usr/bin/env python3
"""
Backend Memory Monitor - Detects memory leaks and connection issues
Run alongside the backend: python monitor_memory.py
"""

import sys
import os

# Fix Unicode encoding on Windows
if sys.platform == 'win32':
    import subprocess
    subprocess.run(['chcp', '65001'], shell=True, capture_output=True)

import psutil
import time
import requests
from datetime import datetime
from collections import deque

# Configuration
CHECK_INTERVAL = 5  # Check every 5 seconds
HISTORY_LIMIT = 60  # Keep last 60 readings (5 minutes)
MEMORY_THRESHOLD = 500  # Alert if memory > 500 MB
HEALTH_CHECK_URL = "http://localhost:8002/health"

class MemoryMonitor:
    def __init__(self):
        self.process = None
        self.memory_history = deque(maxlen=HISTORY_LIMIT)
        self.start_time = datetime.now()
        self.message_count = 0
        self.error_count = 0

    def find_backend_process(self):
        """Find the backend uvicorn process"""
        try:
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    cmdline = ' '.join(proc.info['cmdline'] or [])
                    if 'uvicorn' in cmdline and '8002' in cmdline:
                        self.process = proc
                        return True
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
        except Exception as e:
            print(f"[!] Error finding process: {e}")
        return False

    def get_memory_info(self):
        """Get current memory usage"""
        if not self.process:
            return None

        try:
            memory_mb = self.process.memory_info().rss / 1024 / 1024
            return memory_mb
        except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
            self.process = None
            return None

    def check_backend_health(self):
        """Check if backend is responding"""
        try:
            response = requests.get(HEALTH_CHECK_URL, timeout=5)
            return response.status_code == 200
        except Exception:
            return False

    def print_status(self, memory_mb, is_healthy):
        """Print formatted status"""
        status_icon = "[OK]" if is_healthy else "[ERR]"
        memory_status = f"{memory_mb:.1f} MB"

        if memory_mb > MEMORY_THRESHOLD:
            memory_status += " [HIGH!]"

        uptime = datetime.now() - self.start_time
        uptime_str = f"{int(uptime.total_seconds() // 60)}m {int(uptime.total_seconds() % 60)}s"

        print(
            f"[{datetime.now().strftime('%H:%M:%S')}] "
            f"Status: {status_icon} | "
            f"Memory: {memory_status} | "
            f"Uptime: {uptime_str}"
        )

    def print_header(self):
        """Print header"""
        print("\n" + "="*60)
        print("[*] RAG3 Backend Memory Monitor")
        print("="*60)
        print(f"Monitoring: Backend on port 8002")
        print(f"Check interval: {CHECK_INTERVAL}s")
        print(f"Memory threshold: {MEMORY_THRESHOLD} MB")
        print("="*60 + "\n")

    def run(self):
        """Main monitoring loop"""
        self.print_header()

        if not self.find_backend_process():
            print("[X] Could not find backend process (uvicorn on port 8002)")
            print("[!] Please start the backend with: uvicorn app.main:app --port 8002")
            return

        print(f"[+] Found backend process (PID: {self.process.pid})\n")

        try:
            while True:
                memory_mb = self.get_memory_info()
                is_healthy = self.check_backend_health()

                if memory_mb is None:
                    print("[!] Backend process died. Exiting monitor.")
                    break

                self.memory_history.append(memory_mb)
                self.print_status(memory_mb, is_healthy)

                # Check for memory leak pattern
                if len(self.memory_history) >= 20:
                    avg_last_10 = sum(list(self.memory_history)[-10:]) / 10
                    avg_first_10 = sum(list(self.memory_history)[:10]) / 10

                    if avg_last_10 > avg_first_10 * 1.5:
                        print(f"   [!] POSSIBLE MEMORY LEAK: Memory grew {(avg_last_10/avg_first_10):.1f}x")
                        print(f"   [-] Started at: {avg_first_10:.1f} MB")
                        print(f"   [-] Now at: {avg_last_10:.1f} MB")

                # Alert on high memory
                if memory_mb > MEMORY_THRESHOLD:
                    print(f"   [!!!] HIGH MEMORY USAGE: {memory_mb:.1f} MB > {MEMORY_THRESHOLD} MB")
                    print(f"   [!] Consider restarting backend with cleanup.bat")

                # Alert on unhealthy backend
                if not is_healthy:
                    self.error_count += 1
                    print(f"   [X] BACKEND NOT RESPONDING ({self.error_count} errors)")
                    if self.error_count > 3:
                        print(f"   [!!!] CRITICAL: Backend unresponsive for {self.error_count * CHECK_INTERVAL}s")
                        print(f"   [!] Consider running: cleanup.bat")

                time.sleep(CHECK_INTERVAL)

        except KeyboardInterrupt:
            print("\n\n[+] Monitor stopped")
            uptime = datetime.now() - self.start_time
            print(f"Monitored for: {int(uptime.total_seconds() // 60)}m {int(uptime.total_seconds() % 60)}s")

if __name__ == "__main__":
    monitor = MemoryMonitor()
    monitor.run()
