import { useState } from 'react';
import { LanguageContext } from './LanguageContext';
import { translations } from '../i18n/translations';

export function LanguageProvider({ children }) {
  const [lang, setLangState] = useState(
    () => localStorage.getItem('kisan_lang') || 'ne'
  );

  const setLang = (l) => {
    setLangState(l);
    localStorage.setItem('kisan_lang', l);
  };

  const t = (key, vars = {}) => {
    let str = translations[lang]?.[key] ?? translations.ne?.[key] ?? key;
    Object.entries(vars).forEach(([k, v]) => {
      str = str.replace(new RegExp(`\\{${k}\\}`, 'g'), String(v));
    });
    return str;
  };

  return (
    <LanguageContext.Provider value={{ lang, setLang, t }}>
      {children}
    </LanguageContext.Provider>
  );
}
