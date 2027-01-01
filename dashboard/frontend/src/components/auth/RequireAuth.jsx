import { useEffect, useState } from 'react'
import { Navigate, Outlet } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { supabase } from '../../lib/supabase'

export default function RequireAuth() {
  const [session, setSession] = useState(undefined)
  const qc = useQueryClient()

  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((event, s) => {
      if (event === 'SIGNED_OUT') qc.clear()
      setSession(s)
    })
    return () => data.subscription.unsubscribe()
  }, [qc])

  if (session === undefined) return null
  return session ? <Outlet /> : <Navigate to="/signin" replace />
}