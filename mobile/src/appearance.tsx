import * as SecureStore from "expo-secure-store";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { PropsWithChildren } from "react";

import { messages } from "../../frontend/src/translations";
import type { Language } from "../../frontend/src/translations";
import { useSession } from "./session";

const palettes = {
  dark: {
    background: "#0b1219", panel: "#151f29", input: "#101922", inputBorder: "#344250",
    border: "#2a3743", text: "#e6edf4", muted: "#9aa8b5", accent: "#ee6c2f",
    accentInk: "#ffffff", nav: "#080e14", navActive: "#172b3e", toolbar: "#0f171f",
    ghost: "#17232e", ghostText: "#bac5cf", chip: "#27343f", chipText: "#bdc6cf",
    authIcon: "#30231e", error: "#f2a39a", errorBg: "#2a1a1b", errorBorder: "#633b39",
    track: "#26333e", vehicle: ["#17232d", "#111a23"] as const,
  },
  light: {
    background: "#f4f6f8", panel: "#ffffff", input: "#fbfcfd", inputBorder: "#d8dde3",
    border: "#e4e8ed", text: "#182230", muted: "#6c7887", accent: "#ee6c2f",
    accentInk: "#ffffff", nav: "#142231", navActive: "#1f3144", toolbar: "#ffffff",
    ghost: "#ffffff", ghostText: "#55616f", chip: "#f0f2f4", chipText: "#687381",
    authIcon: "#fff0e9", error: "#a63e33", errorBg: "#fff0ed", errorBorder: "#f2c3bc",
    track: "#eef1f4", vehicle: ["#ffffff", "#fafbfc"] as const,
  },
};

type Theme = keyof typeof palettes;
type Appearance = {
  theme: Theme;
  color: typeof palettes[Theme];
  toggleTheme: () => void;
  language: Language;
  setLanguage: (language: Language) => void;
  t: (key: string, values?: Record<string, string | number>) => string;
};

const Context = createContext<Appearance | null>(null);

export function AppearanceProvider({ children }: PropsWithChildren) {
  const { account } = useSession();
  const preferredLanguage = account?.user.preferred_language;
  const [theme, setTheme] = useState<Theme>("dark");
  const [selectedLanguage, updateLanguage] = useState<Language>("tr");
  const language = preferredLanguage ?? selectedLanguage;

  useEffect(() => {
    let alive = true;
    void SecureStore.getItemAsync("autoservis.theme").then((saved) => {
      if (alive && (saved === "dark" || saved === "light")) setTheme(saved);
    }).catch(() => {});
    return () => { alive = false; };
  }, []);

  const t = useCallback((key: string, values: Record<string, string | number> = {}) => {
    let message = messages[language][key] ?? messages.tr[key] ?? key;
    for (const [name, replacement] of Object.entries(values)) {
      message = message.replaceAll(`{${name}}`, String(replacement));
    }
    return message;
  }, [language]);

  return <Context.Provider value={{
    theme, color: palettes[theme], language, setLanguage: updateLanguage, t,
    toggleTheme: () => {
      const next = theme === "dark" ? "light" : "dark";
      setTheme(next);
      void SecureStore.setItemAsync("autoservis.theme", next).catch(() => {});
    },
  }}>{children}</Context.Provider>;
}

export function useAppearance() {
  const appearance = useContext(Context);
  if (!appearance) throw new Error("AppearanceProvider gerekli.");
  return appearance;
}
