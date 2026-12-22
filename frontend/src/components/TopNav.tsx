import { NavLink } from 'react-router-dom'

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded px-3 py-1 text-sm ${isActive ? 'bg-neutral-900 text-white' : 'text-neutral-700 hover:bg-neutral-100'}`

export default function TopNav() {
  return (
    <header className="flex items-center gap-2 border-b px-4 py-2">
      <span className="mr-2 font-semibold">Agentic RAG</span>
      <NavLink to="/" end className={link}>Chat</NavLink>
      <NavLink to="/documents" className={link}>Documents</NavLink>
      <NavLink to="/evals" className={link}>Evals</NavLink>
    </header>
  )
}
