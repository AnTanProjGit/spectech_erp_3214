import { useEffect, useRef, useState } from 'react';
import { AuthSession, setOnUnauthorized } from '../services/apiClient';

export function useAuthSession() {
  const [authSession, setAuthSessionState] = useState<AuthSession | null>(null);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const authSessionRef = useRef<AuthSession | null>(null);

  useEffect(() => {
    authSessionRef.current = authSession;
  }, [authSession]);

  useEffect(() => {
    setOnUnauthorized(() => {
      setAuthSessionState(null);
      setBootstrapError('Сессия истекла или была сброшена. Войдите снова.');
    });
    return () => setOnUnauthorized(null);
  }, []);

  return {
    authSession,
    setAuthSessionState,
    authSessionRef,
    bootstrapError,
    setBootstrapError
  };
}
