/** Session state, persisted so a refresh does not sign the user out. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

import { ApiError, api } from '../api/client'
import type { User } from '../types'

const TOKEN_KEY = 'rewear.token'

interface AuthState {
  token: string | null
  user: User | null
  /** True until the stored token has been checked against the server. */
  loading: boolean
  signIn: (email: string, password: string) => Promise<void>
  signUp: (input: {
    email: string
    password: string
    display_name: string
    roles: string[]
  }) => Promise<void>
  signOut: () => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY))
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  // A stored token may be expired or belong to a deleted account, so it is
  // verified against /me before the app treats the user as signed in.
  useEffect(() => {
    let cancelled = false
    if (!token) {
      setUser(null)
      setLoading(false)
      return
    }
    api
      .me(token)
      .then((found) => {
        if (!cancelled) setUser(found)
      })
      .catch(() => {
        if (cancelled) return
        localStorage.removeItem(TOKEN_KEY)
        setToken(null)
        setUser(null)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token])

  const adopt = useCallback((accessToken: string, found: User) => {
    localStorage.setItem(TOKEN_KEY, accessToken)
    setToken(accessToken)
    setUser(found)
    setLoading(false)
  }, [])

  const signIn = useCallback(
    async (email: string, password: string) => {
      const response = await api.login({ email, password })
      adopt(response.access_token, response.user)
    },
    [adopt],
  )

  const signUp = useCallback(
    async (input: { email: string; password: string; display_name: string; roles: string[] }) => {
      const response = await api.register(input)
      adopt(response.access_token, response.user)
    },
    [adopt],
  )

  const signOut = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY)
    setToken(null)
    setUser(null)
  }, [])

  const value = useMemo(
    () => ({ token, user, loading, signIn, signUp, signOut }),
    [token, user, loading, signIn, signUp, signOut],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}

/** Sign the user out when their session has expired mid-request. */
export function useSessionExpiryHandler() {
  const { signOut } = useAuth()
  return useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.isUnauthorized) signOut()
    },
    [signOut],
  )
}
