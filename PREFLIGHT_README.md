# 🚀 RAG3 Preflight Checklist System

## Quick Start

### Manual Check (Before Each Session)
```bash
# Run from project root
bash preflight.sh

# If all checks pass ✓, start development:
cd backend && uvicorn app.main:app --reload
cd frontend && npm run dev
```

### Automatic Check (Every 3 Hours)

**Windows Only - Setup Once:**

1. **Run as Administrator** (Important!)
2. Double-click: `setup_scheduler.bat`
3. Task created - will run automatically every 3 hours

**Verify it's running:**
- Open Task Scheduler (taskschd.msc)
- Search for: `RAG3-Preflight-Check`
- Status should show: `Ready` or `Running`

---

## What Gets Checked

✅ **10 Critical Checks:**
1. Old processes killed (no port conflicts)
2. Ports 8000-8003 and 5173 free
3. .env files exist
4. All required environment variables set
5. User UUID is real (not hardcoded)
6. Database connectivity works
7. Python packages installed (fastapi, uvicorn, supabase, openai)
8. npm packages installed (react, vite, tailwindcss)
9. Frontend API_URL configured correctly
10. LLM client can initialize

---

## If Checks Fail ❌

**The script will tell you exactly what to fix:**

| Failure | Fix |
|---------|-----|
| Ports in use | Auto-killed, restart if error |
| .env missing | Create from `.env.example` |
| Env vars missing | Update `.env` with real values |
| User UUID test | `python backend/get_user_uuid.py` |
| Database fails | Check SUPABASE_ANON_KEY |
| Packages missing | `pip install -r requirements.txt` |
| npm missing | `npm install` |
| API URL wrong | Update `frontend/src/lib/api.ts` |
| LLM fails | Check LLM_API_KEY in .env |

---

## Files Created

| File | Purpose |
|------|---------|
| `preflight.sh` | Main 10-step verification script |
| `setup_scheduler.bat` | Setup automatic 3-hour checks |
| `run_preflight.bat` | Wrapper script (auto-created) |
| `PREFLIGHT_README.md` | This file |

---

## How the Automatic System Works

**When you run `setup_scheduler.bat`:**

1. ✓ Creates wrapper batch file: `run_preflight.bat`
2. ✓ Creates Windows Scheduled Task: `RAG3-Preflight-Check`
3. ✓ Task runs `run_preflight.bat` every 3 hours
4. ✓ Wrapper runs `preflight.sh` and shows results in a window

**Every 3 hours:**
- Preflight checks run automatically
- If PASS: Closes quietly (system is healthy)
- If FAIL: Shows error window with fixes needed
- No action needed from you unless there's a failure

---

## Commands Reference

### Check Now (Manual)
```bash
bash preflight.sh
```

### Setup Auto-Scheduler (One-time)
```bash
# As Administrator!
setup_scheduler.bat
```

### View All Scheduled Tasks
```bash
# PowerShell
Get-ScheduledTask -TaskName "*RAG3*"

# Or open: taskschd.msc
```

### Disable Auto-Check
```bash
# PowerShell
Disable-ScheduledTask -TaskName "RAG3-Preflight-Check"

# Or in Task Scheduler: Right-click task > Disable
```

### Remove Auto-Check
```bash
# PowerShell
Unregister-ScheduledTask -TaskName "RAG3-Preflight-Check" -Confirm:$false

# Or: schtasks /delete /tn "RAG3-Preflight-Check" /f
```

---

## Success Indicators

### ✅ All Checks Passed
```
╔════════════════════════════════════════╗
║          PREFLIGHT SUMMARY             ║
╚════════════════════════════════════════╝

Passed: 10 checks
Failed: 0 checks

✓ ALL CHECKS PASSED - READY TO DEVELOP

Start development:
  Terminal 1: cd backend && uvicorn app.main:app --reload
  Terminal 2: cd frontend && npm run dev
  Terminal 3: Open http://localhost:5173 in browser
```

### ❌ Some Checks Failed
```
Passed: 7 checks
Failed: 3 checks

✗ SOME CHECKS FAILED - FIX BEFORE DEVELOPING

Common fixes:
  - .env missing: Create from .env.example
  - Env vars: Update .env with real values
  - User UUID: Run python backend/get_user_uuid.py
```

---

## Troubleshooting

### "Ports still in use" Error
```bash
# Manual port kill (if auto-kill didn't work)
netstat -ano | findstr :8000
taskkill /PID <PID> /F
```

### "SUPABASE_ANON_KEY missing"
Check `backend/.env` has the line:
```
SUPABASE_ANON_KEY=sb_publishable_...
```

### "Using hardcoded test UUID"
```bash
cd backend
python get_user_uuid.py
# Copy UUID and update backend/app/deps.py line 34
```

### Database Connection Error
```bash
# In Supabase SQL Editor, run:
ALTER TABLE public.threads DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents DISABLE ROW LEVEL SECURITY;
```

### npm Packages Missing
```bash
cd frontend
npm install
```

---

## Integration with Development Workflow

### Before Every Coding Session
```bash
# 1. Run preflight
bash preflight.sh

# 2. If all ✓, start coding
# (auto-scheduler keeps everything healthy in background)
```

### Why Every 3 Hours?
- Catches zombie processes that consume memory
- Verifies env vars haven't changed
- Ensures database still accessible
- Detects missing dependencies early
- Prevents "it worked 3 hours ago" surprises

### What Happens If Check Fails at 3 AM?
- Error window pops up showing the issue
- System ready for you when you wake up
- Clear fix instructions in the error message

---

## Best Practices

### ✅ DO
- Run `bash preflight.sh` before starting each day
- Let the auto-scheduler run in background
- Check Task Scheduler regularly to verify it's active
- Fix any failed checks immediately

### ❌ DON'T
- Ignore failed preflight checks
- Disable Task Scheduler without understanding why
- Change .env without running preflight after
- Update dependencies without running preflight

---

## Next Steps

1. **Now:** Run `bash preflight.sh` to verify everything works
2. **Then:** Run `setup_scheduler.bat` as Administrator to enable auto-checks
3. **Daily:** Trust the auto-scheduler, run preflight before coding

---

## Support

**If preflight fails:**
1. Read the error message carefully
2. Check fixes in the table above
3. Run `bash preflight.sh` again
4. If still fails, check memory notes:
   - `preflight_checklist.md` - Detailed 10-step guide
   - `when_issues_recur.md` - Scenario-specific fixes

---

**Happy coding! 🚀**
