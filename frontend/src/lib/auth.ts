import { useEffect, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { supabase } from "./supabase";

// Single source of truth for "who is logged in": the Supabase session.
// supabase-js persists it and refreshes the access token automatically, so the
// user id never changes and the token never silently expires.

export interface User {
  id: string;
  email: string;
}

function toUser(session: Session | null): User | null {
  return session ? { id: session.user.id, email: session.user.email ?? "" } : null;
}

export function useAuth() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      setSession(data.session);
      setLoading(false);
    });
    const { data } = supabase.auth.onAuthStateChange((_e, s) => setSession(s));
    return () => data.subscription.unsubscribe();
  }, []);

  return { user: toUser(session), loading, token: session?.access_token ?? null };
}

/** Current (auto-refreshed) access token, or null when logged out. */
export async function getAccessToken(): Promise<string | null> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

export async function logout() {
  localStorage.removeItem("token");
  localStorage.removeItem("user");
  await supabase.auth.signOut();
}
