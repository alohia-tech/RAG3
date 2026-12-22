import type { ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import Login from '@/pages/Login'
import Chat from '@/pages/Chat'
import { DocumentsPage } from '@/pages/Documents'
import EvalsPage from '@/pages/Evals'

function Protected({ children }: { children: ReactNode }) {
  const { token, loading } = useAuth()
  if (loading) return <div className="p-8 text-sm text-neutral-500">Loading…</div>
  if (!token) return <Navigate to="/login" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={<Protected><Chat /></Protected>} />
      <Route path="/documents" element={<Protected><DocumentsPage /></Protected>} />
      <Route path="/evals" element={<Protected><EvalsPage /></Protected>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
