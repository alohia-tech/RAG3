from fastapi import Depends
from supabase import Client, create_client

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.db import user_client


def get_db(
    user: CurrentUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> Client:
    return user_client(settings, user.token)


def get_db_no_auth(
    settings: Settings = Depends(get_settings),
) -> Client:
    """Get Supabase client for testing without user auth.

    For Module 2 development: RLS policies require disabling via SQL.
    Use: ALTER TABLE documents DISABLE ROW LEVEL SECURITY;
    """
    return create_client(settings.supabase_url, settings.supabase_anon_key)
