#!/bin/bash

#################################
# RAG3 PRE-FLIGHT CHECKLIST v1.0
# MANDATORY before any development
#################################

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

PASSED=0
FAILED=0

check_pass() {
    echo -e "${GREEN}✓${NC} $1"
    ((PASSED++))
}

check_fail() {
    echo -e "${RED}✗${NC} $1"
    ((FAILED++))
}

check_warn() {
    echo -e "${YELLOW}⚠${NC} $1"
}

echo ""
echo "╔════════════════════════════════════════╗"
echo "║   RAG3 PRE-FLIGHT CHECKLIST v1.0       ║"
echo "║   Running security & sanity checks...  ║"
echo "╚════════════════════════════════════════╝"
echo ""

# STEP 1: Kill old processes
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 1: Killing old processes..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

pkill -9 python 2>/dev/null || true
pkill -9 node 2>/dev/null || true
sleep 5

check_pass "Old processes killed"
echo ""

# STEP 2: Check ports
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 2: Checking ports (8000-8003, 5173)..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

PORTS_IN_USE=$(netstat -ano 2>/dev/null | grep -E "800[0-3]|5173" | wc -l || echo 0)

if [ "$PORTS_IN_USE" -eq 0 ]; then
    check_pass "All ports free (8000-8003, 5173)"
else
    check_fail "Some ports still in use"
    netstat -ano 2>/dev/null | grep -E "800[0-3]|5173" || true
    FAILED=999  # Force exit
fi
echo ""

# STEP 3: Check .env files
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 3: Checking .env files..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

if [ -f backend/.env ]; then
    check_pass "backend/.env exists"
else
    check_fail "backend/.env MISSING"
fi

if [ -f frontend/.env ]; then
    check_warn "frontend/.env exists (optional)"
else
    check_warn "frontend/.env missing (optional)"
fi
echo ""

# STEP 4: Verify environment variables
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 4: Verifying environment variables..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

cd backend

python << 'PYTHON_EOF'
import sys
sys.path.insert(0, '.')

try:
    from app.config import get_settings
    settings = get_settings()

    checks = {
        "SUPABASE_URL": settings.supabase_url,
        "SUPABASE_ANON_KEY": settings.supabase_anon_key,
        "LLM_API_KEY": settings.llm_api_key,
        "EMBEDDING_API_KEY": settings.embedding_api_key,
        "LLM_MODEL": settings.llm_model,
    }

    all_ok = True
    for key, value in checks.items():
        if value:
            print(f"✓ {key}")
        else:
            print(f"✗ {key} MISSING")
            all_ok = False

    if not all_ok:
        sys.exit(1)

except Exception as e:
    print(f"✗ Error loading config: {e}")
    sys.exit(1)
PYTHON_EOF

if [ $? -eq 0 ]; then
    check_pass "All environment variables OK"
else
    check_fail "Environment variables missing or invalid"
    FAILED=999
fi
echo ""

# STEP 5: Verify user UUID
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 5: Verifying user UUID..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python << 'PYTHON_EOF'
import sys
sys.path.insert(0, '.')

from app.deps import get_test_user

user = get_test_user()

if user.id == "00000000-0000-0000-0000-000000000001":
    print("✗ Using hardcoded test UUID")
    sys.exit(1)
else:
    print(f"✓ User UUID: {user.id}")
PYTHON_EOF

if [ $? -eq 0 ]; then
    check_pass "User UUID is real Supabase user"
else
    check_fail "User UUID is hardcoded test UUID - run: python get_user_uuid.py"
    FAILED=999
fi
echo ""

# STEP 6: Test database connection
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 6: Testing database connection..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python << 'PYTHON_EOF'
import sys
sys.path.insert(0, '.')

try:
    from app.config import get_settings
    from app.deps import create_client, get_test_user

    settings = get_settings()
    db = create_client(settings.supabase_url, settings.supabase_anon_key)
    user = get_test_user()

    # Test 1: Can read threads
    db.table("threads").select("*").limit(1).execute()
    print("✓ Can read threads table")

    # Test 2: Can read messages
    db.table("messages").select("*").limit(1).execute()
    print("✓ Can read messages table")

except Exception as e:
    print(f"✗ Database error: {e}")
    sys.exit(1)
PYTHON_EOF

if [ $? -eq 0 ]; then
    check_pass "Database connection OK"
else
    check_fail "Database connection failed"
fi
echo ""

# STEP 7: Check dependencies
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 7: Checking Python dependencies..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

python << 'PYTHON_EOF'
import sys

packages = {
    'fastapi': 'FastAPI',
    'uvicorn': 'Uvicorn',
    'supabase': 'Supabase',
    'openai': 'OpenAI',
}

all_ok = True
for pkg, name in packages.items():
    try:
        __import__(pkg)
        print(f"✓ {name}")
    except ImportError:
        print(f"✗ {name} not installed")
        all_ok = False

if not all_ok:
    sys.exit(1)
PYTHON_EOF

if [ $? -eq 0 ]; then
    check_pass "All Python packages installed"
else
    check_fail "Some packages missing - run: pip install -r requirements.txt"
fi
echo ""

# STEP 8: Check npm dependencies
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 8: Checking npm dependencies..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

cd ../frontend

if npm list react > /dev/null 2>&1; then
    check_pass "npm packages installed"
else
    check_warn "npm packages may be missing - run: npm install"
fi
echo ""

# STEP 9: Check API URL
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 9: Checking frontend API URL..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

API_URL=$(grep -o "API_URL = '[^']*'" src/lib/api.ts 2>/dev/null | cut -d"'" -f2 || echo "not found")

if [[ $API_URL == *"localhost"* ]]; then
    check_pass "API URL configured: $API_URL"
else
    check_fail "API URL not properly configured"
fi
echo ""

# STEP 10: LLM verification
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "STEP 10: Verifying LLM configuration..."
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

cd ../backend

python << 'PYTHON_EOF'
import sys
sys.path.insert(0, '.')

try:
    from app.services import llm as svc
    from app.config import get_settings

    settings = get_settings()
    client = svc.make_client(settings)
    print(f"✓ LLM client OK (model: {settings.llm_model})")

except Exception as e:
    print(f"✗ LLM error: {e}")
    sys.exit(1)
PYTHON_EOF

if [ $? -eq 0 ]; then
    check_pass "LLM configuration OK"
else
    check_fail "LLM configuration failed"
fi
echo ""

# FINAL SUMMARY
echo "╔════════════════════════════════════════╗"
echo "║          PREFLIGHT SUMMARY             ║"
echo "╚════════════════════════════════════════╝"
echo ""
echo -e "Passed: ${GREEN}${PASSED}${NC} checks"
echo -e "Failed: ${RED}${FAILED}${NC} checks"
echo ""

if [ $FAILED -eq 0 ]; then
    echo -e "${GREEN}✓ ALL CHECKS PASSED - READY TO DEVELOP${NC}"
    echo ""
    echo "Start development:"
    echo "  Terminal 1: cd backend && uvicorn app.main:app --reload"
    echo "  Terminal 2: cd frontend && npm run dev"
    echo "  Terminal 3: Open http://localhost:5173 in browser"
    echo ""
    exit 0
else
    echo -e "${RED}✗ SOME CHECKS FAILED - FIX BEFORE DEVELOPING${NC}"
    echo ""
    echo "Common fixes:"
    echo "  - .env missing: Create from .env.example"
    echo "  - Env vars: Update .env with real values"
    echo "  - User UUID: Run python backend/get_user_uuid.py"
    echo "  - Database: Check SUPABASE_ANON_KEY"
    echo "  - Packages: pip install -r backend/requirements.txt"
    echo ""
    exit 1
fi
