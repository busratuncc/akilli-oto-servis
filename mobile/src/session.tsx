import * as SecureStore from "expo-secure-store";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { PropsWithChildren } from "react";

import { api, ApiError, isSessionCookie, sessionStorageKey } from "./api";
import type { AuthUser } from "./api";

type Account = { user: AuthUser; session: string };
type SessionContext = {
  account: Account | null;
  loading: boolean;
  restoreError: string;
  retryRestore: () => void;
  signIn: (account: Account) => Promise<void>;
  signOut: () => Promise<void>;
  invalidate: () => Promise<void>;
  updateUser: (user: AuthUser) => void;
};

const Context = createContext<SessionContext | null>(null);

export function SessionProvider({ children }: PropsWithChildren) {
  const [account, setAccount] = useState<Account | null>(null);
  const [loading, setLoading] = useState(true);
  const [restoreError, setRestoreError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;

    async function restore() {
      try {
        const session = await SecureStore.getItemAsync(sessionStorageKey);
        if (!isSessionCookie(session)) return;
        const { user } = await api.me(session);
        if (active) setAccount({ user, session });
      } catch (error) {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) {
          await SecureStore.deleteItemAsync(sessionStorageKey).catch(() => {});
        } else {
          setRestoreError("Oturum kontrol edilemedi. Bağlantını kontrol edip tekrar dene.");
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    void restore();
    return () => { active = false; };
  }, [attempt]);

  const invalidate = useCallback(async () => {
    await SecureStore.deleteItemAsync(sessionStorageKey);
    setAccount(null);
    setRestoreError("");
  }, []);

  async function signOut() {
    if (account) {
      try {
        await api.logout(account.session);
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 401)) throw error;
      }
    }
    await invalidate();
  }

  return (
    <Context.Provider value={{
      account,
      loading,
      restoreError,
      retryRestore: () => { setRestoreError(""); setLoading(true); setAttempt((current) => current + 1); },
      async signIn(next) {
        await SecureStore.setItemAsync(sessionStorageKey, next.session);
        setAccount(next);
      },
      signOut,
      invalidate,
      updateUser: (user) => setAccount((current) => current?.user.id === user.id ? { ...current, user } : current),
    }}>
      {children}
    </Context.Provider>
  );
}

export function useSession() {
  const context = useContext(Context);
  if (!context) throw new Error("SessionProvider gerekli.");
  return context;
}
