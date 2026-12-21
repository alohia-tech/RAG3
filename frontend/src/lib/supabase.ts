import { createClient } from '@supabase/supabase-js'

// Set these in frontend/.env (gitignored) — see frontend/.env.example.
const url = import.meta.env.VITE_SUPABASE_URL as string | undefined
const key = import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined

if (!url || !key) {
  throw new Error(
    'Missing VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY. Add them to frontend/.env and restart `npm run dev`.',
  )
}

export const supabase = createClient(url, key)
