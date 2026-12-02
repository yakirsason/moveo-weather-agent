import { ChatView } from './components/ChatView'

export default function App() {
  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-4xl px-6 py-10">
        <header className="mb-8">
          <h1 className="text-2xl font-semibold tracking-tight">AI Weather Risk Analyst</h1>
          <p className="mt-1 text-slate-600">
            Conversational analysis of weather risk across your distribution network.
          </p>
        </header>
        <ChatView />
      </div>
    </main>
  )
}
