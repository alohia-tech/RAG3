/**
 * Main application component.
 * Routes and pages will be built incrementally per modules.
 * - Module 1: Chat interface (authenticated)
 * - Module 2+: Documents/ingestion page, chat enhancements
 * - Module 7+: Tools UI (web search, text-to-SQL)
 * - Module 8+: Sub-agent reasoning display
 */

export default function App() {
  return (
    <div className="min-h-screen bg-white">
      <header className="border-b">
        <div className="max-w-7xl mx-auto px-4 py-4">
          <h1 className="text-2xl font-bold">RAG Masterclass</h1>
          <p className="text-gray-600">Building in progress...</p>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 py-8">
        <p>Scaffold ready. Modules will be built here.</p>
      </main>
    </div>
  )
}
