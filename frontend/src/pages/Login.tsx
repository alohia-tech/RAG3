import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card } from '@/components/ui/card'
import { useAuth } from '@/lib/auth'
import { supabase } from '@/lib/supabase'

export default function Login() {
  const { token } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [error, setError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (token) return <Navigate to="/" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    console.log('Submit clicked, mode:', mode)
    setBusy(true)
    setError(null)
    setInfo(null)
    try {
      console.log('Calling auth with:', { email, mode })
      const { data, error } =
        mode === 'login'
          ? await supabase.auth.signInWithPassword({ email, password })
          : await supabase.auth.signUp({ email, password })
      setBusy(false)
      console.log('Auth response:', { data, error })

      if (error) {
        setError(error.message)
        console.error('Auth error:', error)
      } else if (mode === 'signup') {
        setInfo('Account created! You can now log in.')
      } else if (mode === 'login') {
        console.log('Login response:', { data, error })
        if (data?.session) {
          // Save to localStorage for useAuth hook
          localStorage.setItem('token', data.session.access_token)
          localStorage.setItem('user', JSON.stringify({ id: data.user.id, email: data.user.email }))
          console.log('Redirecting to /')
          window.location.href = '/'
        } else {
          setError('Login failed: No session returned')
          console.error('No session in login response:', data)
        }
      }
    } catch (err) {
      setBusy(false)
      console.error('Submit error:', err)
      setError(err instanceof Error ? err.message : 'Unknown error')
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm p-6">
        <h1 className="mb-4 text-xl font-semibold">{mode === 'login' ? 'Log in' : 'Create account'}</h1>
        <form onSubmit={submit} className="flex flex-col gap-3">
          <Input type="email" placeholder="Email" value={email} required onChange={(e) => setEmail(e.target.value)} />
          <Input type="password" placeholder="Password" value={password} required minLength={6} onChange={(e) => setPassword(e.target.value)} />
          {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
          {info && <p className="text-sm text-green-700">{info}</p>}
          <Button type="submit" disabled={busy}>{mode === 'login' ? 'Log in' : 'Sign up'}</Button>
        </form>
        <button className="mt-3 text-sm underline" onClick={() => setMode(mode === 'login' ? 'signup' : 'login')}>
          {mode === 'login' ? 'Need an account? Sign up' : 'Have an account? Log in'}
        </button>
      </Card>
    </div>
  )
}
