import { StrictMode, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import AppShell from './components/AppShell'
import { AuthGate } from './lib/account'
import ChatPage from './pages/ChatPage'
import './index.css'

export const GraphPage = lazy(() => import('./pages/GraphPage'))
const queryClient = new QueryClient()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthGate>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/" element={<ChatPage />} />
              <Route path="/c/:chatId" element={<ChatPage />} />
              <Route
                path="/graph"
                element={
                  <Suspense fallback={<div className="p-8 text-muted">Loading…</div>}>
                    <GraphPage />
                  </Suspense>
                }
              />
            </Route>
          </Routes>
        </AuthGate>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
