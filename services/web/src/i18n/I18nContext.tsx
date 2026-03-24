import { createContext, useContext, useState, useEffect, useCallback, useMemo, ReactNode } from 'react';
import en from './locales/en.json';

type TranslationMap = Record<string, unknown>;

const locales: Record<string, TranslationMap> = { en };

const STORAGE_KEY = 'preferred_language';
const DEFAULT_LANG = 'en';

export const supportedLanguages = [
  { code: 'en', label: 'English' },
] as const;

function getNestedValue(obj: unknown, path: string): string {
  const keys = path.split('.');
  let current: unknown = obj;
  for (const key of keys) {
    if (current == null || typeof current !== 'object') return path;
    current = (current as Record<string, unknown>)[key];
  }
  return typeof current === 'string' ? current : path;
}

interface I18nContextValue {
  language: string;
  setLanguage: (lang: string) => void;
  t: (key: string) => string;
}

const I18nContext = createContext<I18nContextValue>({
  language: DEFAULT_LANG,
  setLanguage: () => {},
  t: (key: string) => key,
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<string>(() => {
    return localStorage.getItem(STORAGE_KEY) || DEFAULT_LANG;
  });

  const setLanguage = useCallback((lang: string) => {
    if (locales[lang]) {
      setLanguageState(lang);
      localStorage.setItem(STORAGE_KEY, lang);
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  const t = useCallback(
    (key: string): string => {
      const translations = locales[language] || locales[DEFAULT_LANG];
      return getNestedValue(translations, key);
    },
    [language],
  );

  const value = useMemo(() => ({ language, setLanguage, t }), [language, setLanguage, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  return useContext(I18nContext);
}
