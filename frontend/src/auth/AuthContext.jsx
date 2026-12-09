import { createContext, useContext, useMemo } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'

const AuthContext = createContext(null)
const ME_KEY = ['auth', 'me']

async function fetchCurrentUser({ signal }) {
  try {
    return await api.me(signal)
  } catch (error) {
    if (error.status === 401) return null
    throw error
  }
}

export function AuthProvider({ children }) {
  const queryClient = useQueryClient()
  const me = useQuery({ queryKey: ME_KEY, queryFn: fetchCurrentUser, retry: false, staleTime: 60_000 })

  const login = useMutation({
    mutationFn: ({ username, password }) => api.login(username, password),
    onSuccess: (user) => queryClient.setQueryData(ME_KEY, user),
  })

  const logout = useMutation({
    mutationFn: () => api.logout(),
    onSettled: () => {
      login.reset()
      queryClient.setQueryData(ME_KEY, null)
      // Drop everything fetched as this user, but keep the (now empty) session query
      // so mounted observers see the logout instead of a removed query.
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== 'auth' })
    },
  })

  const value = useMemo(() => ({
    user: me.data ?? null,
    isLoading: me.isPending,
    error: me.error,
    retry: me.refetch,
    login,
    logout,
  }), [me.data, me.isPending, me.error, me.refetch, login, logout])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
