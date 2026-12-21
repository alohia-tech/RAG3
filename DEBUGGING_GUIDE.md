# 🐛 RAG3 Debugging & Monitoring Guide

## Problem: Chat Gets Stuck After 2-3 Messages

Your chat threads get stuck due to **port conflicts** and **backend connection failures**. This guide provides three solutions.

---

## ✅ Solution 1: Cleanup & Restart (Fastest)

### Quick Fix - Run This:
```bash
c:\Users\dell\OneDrive\Desktop\RAG3\cleanup.bat
```

**What it does:**
- ✓ Kills all Python processes (removes zombie processes)
- ✓ Kills all Node processes (clears old frontend instances)
- ✓ Waits 3 seconds for ports to release
- ✓ Starts backend on port 8002 (only port now!)
- ✓ Starts frontend on port 5173

**Two new windows will open:**
1. Backend window - should show: `Uvicorn running on http://0.0.0.0:8002`
2. Frontend window - should show: `VITE v... ready in ... ms`

**When to use:** Every time you get port errors or stuck connections

---

## ✅ Solution 2: Frontend Error Handling (Already Added!)

Your frontend now has **automatic error detection**:

### What Changed in `ChatPage.tsx`:
1. **Connection Timeout** - 30 second timeout on each message
2. **Clear Error Messages** - Shows exactly what went wrong
3. **Auto-Retry** - "Retry" button to reconnect
4. **Disabled Input** - Input disabled when backend disconnected

### What You'll See:
```
❌ Connection Error
Error: Connection timeout - Backend not responding. 
Please check if backend is running on port 8002.

[Retry] button
```

### Error Messages Explained:
- **"Connection timeout"** → Backend not responding (needs restart)
- **"CORS error"** → Backend on wrong port (run cleanup.bat)
- **"net::ERR_FAILED"** → Network issue (check localhost:8002)

---

## ✅ Solution 3: Memory Monitoring (Detect Leaks)

### Run Memory Monitor:
```bash
# Terminal 1 (Already running): Backend
cd c:\Users\dell\OneDrive\Desktop\RAG3\backend
venv\Scripts\activate
uvicorn app.main:app --port 8002

# Terminal 2: Memory Monitor
cd c:\Users\dell\OneDrive\Desktop\RAG3\backend
python monitor_memory.py
```

### Monitor Output Example:
```
============================================================
🔍 RAG3 Backend Memory Monitor
============================================================
Monitoring: Backend on port 8002
Check interval: 5s
Memory threshold: 500 MB
============================================================

[14:35:22] Status: ✓ | Memory: 125.3 MB | Uptime: 0m 5s
[14:35:27] Status: ✓ | Memory: 128.5 MB | Uptime: 0m 10s
[14:35:32] Status: ✓ | Memory: 130.2 MB | Uptime: 0m 15s
```

### Warning Signs:
```
⚠️ HIGH MEMORY USAGE: 525.3 MB > 500 MB
   Consider restarting backend with cleanup.bat

⚠️ POSSIBLE MEMORY LEAK: Memory grew 1.8x
   - Started at: 150.0 MB
   - Now at: 270.0 MB
   Consider restarting backend with cleanup.bat

❌ BACKEND NOT RESPONDING (3 errors)
   CRITICAL: Backend unresponsive for 15s
   Consider running: cleanup.bat
```

---

## 🔧 Troubleshooting Checklist

### Chat Still Stuck After Cleanup?

1. **Check port 8002 is free:**
   ```bash
   netstat -ano | findstr :8002
   # Should show nothing or your backend
   ```

2. **Manually kill any remaining Python:**
   ```bash
   taskkill /F /IM python.exe
   taskkill /F /IM node.exe
   ```

3. **Check backend logs for errors:**
   - Look at the backend terminal window
   - Errors about Supabase? Check `.env` file
   - Errors about API keys? Check `GOOGLE_API_KEY` in `.env`

4. **Verify frontend API config:**
   - File: `frontend/src/lib/api.ts`
   - Should show: `export const API_URL = 'http://localhost:8002'`

### Memory Leaks?

If monitor shows memory growing continuously:

1. **Document the leak pattern:**
   ```
   Initial: 120 MB
   After 1 min: 180 MB  
   After 5 min: 350 MB
   ```

2. **Check what's causing it:**
   - LLM API calls not closing?
   - Database connections not released?
   - Embedding service leaking memory?

3. **Restart backend regularly:**
   - Run `cleanup.bat` every 1-2 hours if leaks detected
   - Add this to Windows Task Scheduler (see PREFLIGHT_README.md)

---

## 📊 Performance Baselines

### Expected Memory Usage:
- **Idle:** 80-100 MB
- **After 5 messages:** 120-150 MB
- **After 20 messages:** 180-250 MB
- **Should NEVER exceed:** 500 MB

### Response Times:
- **Question asked:** Immediate
- **Documents searched:** 1-3 seconds
- **LLM response starts:** 2-5 seconds
- **Full response received:** 10-30 seconds

### Connection Health:
- **Backend health check:** < 100ms
- **Chat message round-trip:** < 60s (timeout at 30s)
- **Error recovery:** Automatic retry on "Retry" button

---

## 🔄 Complete Restart Procedure

If everything breaks:

```bash
# 1. Close all windows (VSCode, terminals, browsers)

# 2. Run cleanup script
c:\Users\dell\OneDrive\Desktop\RAG3\cleanup.bat

# 3. If cleanup.bat fails, manual restart:

# Terminal 1 - Backend
cd c:\Users\dell\OneDrive\Desktop\RAG3\backend
venv\Scripts\activate
uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload

# Terminal 2 - Frontend  
cd c:\Users\dell\OneDrive\Desktop\RAG3\frontend
npm run dev

# Terminal 3 (Optional) - Memory Monitor
cd c:\Users\dell\OneDrive\Desktop\RAG3\backend
python monitor_memory.py

# 4. Browser
http://localhost:5173
```

---

## 📝 What We Fixed

| Issue | Root Cause | Solution |
|-------|-----------|----------|
| Chat stuck after 2-3 messages | Port conflicts (multiple backends on 8000, 8001, 8002) | cleanup.bat kills all processes, starts fresh on 8002 only |
| "Connection timeout" errors | Backend unresponsive or crashed | Frontend now shows clear error message + retry button |
| Memory keeps growing | Backend or LLM service has memory leak | monitor_memory.py detects patterns and alerts |
| CORS errors from ports 8000/8001 | Frontend trying old ports | frontend API_URL locked to 8002 |
| Hidden connection failures | No error feedback to user | Added error UI with helpful hints |

---

## 🚀 Next Steps

1. **Run cleanup.bat** to fix current issues
2. **Monitor for 5 minutes** with `python monitor_memory.py`
3. **Test chat with 5-10 messages** to verify stability
4. **Set up automated monitoring** (see PREFLIGHT_README.md)

---

## 📞 Still Having Issues?

Create a summary:
```
1. What error message do you see?
2. When does it happen? (1st message? 5th message?)
3. What's the memory usage? (run monitor_memory.py)
4. Backend logs? (copy from terminal window)
5. Frontend console errors? (F12 → Console)
```

Then check:
- PREFLIGHT_README.md - System setup verification
- PROGRESS.md - What features are working
- backend/requirements.txt - All dependencies installed?
