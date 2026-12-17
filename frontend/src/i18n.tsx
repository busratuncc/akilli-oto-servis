import { createContext, ReactNode, useCallback, useContext, useMemo, useState } from "react";

import { messages } from "./translations";
import type { Language } from "./translations";
export type { Language } from "./translations";

type I18nValue = {
  language: Language;
  setLanguage: (language: Language) => void;
  t: (key: string, values?: Record<string, string | number>) => string;
};

const I18nContext = createContext<I18nValue | null>(null);

function initialLanguage(): Language {
  const stored = localStorage.getItem("autoservis-language");
  if (stored === "tr" || stored === "en") return stored;
  return navigator.language.toLowerCase().startsWith("tr") ? "tr" : "en";
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<Language>(initialLanguage);

  const setLanguage = useCallback((next: Language) => {
    localStorage.setItem("autoservis-language", next);
    document.documentElement.lang = next;
    setLanguageState(next);
  }, []);

  const t = useCallback((key: string, values: Record<string, string | number> = {}) => {
    let result = messages[language][key] ?? messages.tr[key] ?? key;
    Object.entries(values).forEach(([name, replacement]) => {
      result = result.replaceAll(`{${name}}`, String(replacement));
    });
    return result;
  }, [language]);

  const value = useMemo<I18nValue>(() => ({
    language,
    setLanguage,
    t,
  }), [language, setLanguage, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const context = useContext(I18nContext);
  if (!context) throw new Error("useI18n must be used inside I18nProvider");
  return context;
}
