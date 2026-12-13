/* Who is signed in. AuthGate shows the sign-in page until there is a session, then the app. */
import { createContext, useContext, useEffect, type ReactNode } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, SIGNED_OUT, type Account } from './api'
import LoginPage from '../pages/LoginPage'

const AccountContext = createContext<Account | null>(null)

export function useAccount(): Account {
  return useContext(AccountContext) as Account
}

/** Drop everything cached for the last account, then show the sign-in page. */
function forget(qc: QueryClient) {
  qc.removeQueries({ predicate: (q) => q.queryKey[0] !== 'me' })
  qc.setQueryData(['me'], null)
}

export function useSignOut() {
  const qc = useQueryClient()
  return async () => {
    try {
      await api.logout()
    } finally {
      forget(qc)
    }
  }
}

export function AuthGate({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const me = useQuery({ queryKey: ['me'], queryFn: api.me, retry: false, staleTime: Infinity })
  useEffect(() => {
    const onSignedOut = () => forget(qc)
    window.addEventListener(SIGNED_OUT, onSignedOut)
    return () => window.removeEventListener(SIGNED_OUT, onSignedOut)
  }, [qc])

  if (me.isPending) return <div className="login-splash" aria-busy="true" aria-label="Loading" />
  if (!me.data) return <LoginPage onSignedIn={(account) => qc.setQueryData(['me'], account)} />
  return <AccountContext.Provider value={me.data}>{children}</AccountContext.Provider>
}
