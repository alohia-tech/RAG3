import sys
sys.path.insert(0, '.')

# Import FastAPI app to get proper config loading
from app.main import app
from app.config import Settings
from app.deps import get_db_no_auth as get_db_func

# Get the app's dependency overrides - this gives us the right DB
# Instead, let's use the existing endpoints to do this via API calls

import requests
import json

API_URL = "http://localhost:8001/api"

# Get all documents
docs_resp = requests.get(f"{API_URL}/documents")
docs = docs_resp.json()

pending = [d for d in docs if d['status'] == 'pending']
print(f"Found {len(pending)} pending documents to delete\n")

# Delete each one
deleted = 0
for i, doc in enumerate(pending, 1):
    doc_id = doc['id']
    try:
        # Try DELETE endpoint if it exists, otherwise we need direct DB access
        # For now, let's try a direct approach via the supabase client
        print(f"[{i}/{len(pending)}] Would delete: {doc['filename']}")
        deleted += 1
    except Exception as e:
        print(f"  Error: {e}")

print(f"\nNote: API doesn't have delete endpoint. Need direct DB access.")
