import * as SecureStore from "expo-secure-store";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { PropsWithChildren } from "react";

import { api, ApiError, isSessionCookie, sessionStorageKey } from "./api";
import type { AuthUser } from "./api";

type Account = { user: Pick<AuthUser, "id" | "workshop_id" | "role" | "preferred_language">; session: string };
const offlineAccountKey = `${sessionStorageKey}.offline`;
const offlineAccountLifetime = 7 * 24 * 60 * 60 * 1000;

function cacheAccount({ session, user: { id, workshop_id, role, preferred_language } }: Account) {
  return SecureStore.setItemAsync(offlineAccountKey, JSON.stringify({
    session, user: { id, workshop_id, role, preferred_language }, savedAt: Date.now(),
  }));
}

async function cachedAccount(session: string): Promise<Account | null> {
  const raw = await SecureStore.getItemAsync(offlineAccountKey);
  if (!raw) return null;
  const cached = JSON.parse(raw) as Account & { savedAt: number };
  const age = Date.now() - cached.savedAt;
  return cached.session === session && cached.user?.id && age >= 0 && age < offlineAccountLifetime ? cached : null;
}

async function clearAccount() {
  await SecureStore.deleteItemAsync(sessionStorageKey);
  await SecureStore.deleteItemAsync(offlineAccountKey).catch(() => {});
}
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
        try {
          const { user } = await api.me(session, 5_000);
          if (!active) return;
          await cacheAccount({ user, session }).catch(() => {});
          if (active) setAccount({ user, session });
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 0)) throw error;
          const cached = await cachedAccount(session);
          if (!cached) throw error;
          if (active) setAccount(cached);
        }
      } catch (error) {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) {
          await clearAccount().catch(() => {});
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
    await clearAccount();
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
        await cacheAccount(next).catch(() => {});
        setAccount(next);
      },
      signOut,
      invalidate,
      updateUser(user) {
        if (account?.user.id !== user.id) return;
        const next = { ...account, user };
        setAccount(next);
        void cacheAccount(next).catch(() => {});
      },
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
