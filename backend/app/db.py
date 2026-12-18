from supabase import Client, create_client

from app.config import Settings


def user_client(settings: Settings, token: str) -> Client:
    """Supabase client acting as the user, so RLS policies apply."""
    client = create_client(settings.supabase_url, settings.supabase_anon_key)
    client.postgrest.auth(token)
    return client
