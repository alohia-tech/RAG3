from fastapi import Depends
from supabase import Client, create_client

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.db import user_client

# The user id comes ONLY from the verified Supabase JWT (get_current_user).
# There is deliberately no hardcoded/test user id anywhere in the API.


def get_db(
    user: CurrentUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> Client:
    """Supabase client acting as the logged-in user, so RLS policies apply."""
    return user_client(settings, user.token)


def get_db_no_auth(settings: Settings = Depends(get_settings)) -> Client:
    """Anon client for maintenance scripts only (e.g. cleanup_pending.py). Not for API routes."""
    return create_client(settings.supabase_url, settings.supabase_anon_key)
