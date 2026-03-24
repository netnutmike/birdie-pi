import { useState, useEffect, useCallback } from 'react';
import { useAppStore } from '../store';
import apiClient from '../api/client';
import LanguageSelector from '../components/LanguageSelector';
import { useI18n } from '../i18n/I18nContext';

// --- Types ---

interface SystemConfig {
  [key: string]: unknown;
}

// --- Component ---

function Settings() {
  const { t } = useI18n();
  const theme = useAppStore((s) => s.theme);
  const toggleTheme = useAppStore((s) => s.toggleTheme);

  const [notificationsEnabled, setNotificationsEnabled] = useState(() => {
    return localStorage.getItem('notifications_enabled') !== 'false';
  });

  // System config (admin)
  const [, setSystemConfig] = useState<SystemConfig | null>(null);
  const [configDraft, setConfigDraft] = useState('');
  const [configLoading, setConfigLoading] = useState(true);
  const [configError, setConfigError] = useState('');
  const [configSaving, setConfigSaving] = useState(false);
  const [configSaved, setConfigSaved] = useState(false);

  const fetchConfig = useCallback(async () => {
    try {
      setConfigError('');
      const res = await apiClient.get('/system/config');
      setSystemConfig(res.data);
      setConfigDraft(JSON.stringify(res.data, null, 2));
    } catch {
      setConfigError(t('settings.configLoadError'));
    } finally {
      setConfigLoading(false);
    }
  }, [t]);

  useEffect(() => {
    fetchConfig();
  }, [fetchConfig]);

  const handleToggleNotifications = () => {
    const next = !notificationsEnabled;
    setNotificationsEnabled(next);
    localStorage.setItem('notifications_enabled', String(next));
  };

  const handleSaveConfig = async () => {
    try {
      setConfigSaving(true);
      setConfigError('');
      setConfigSaved(false);
      const parsed = JSON.parse(configDraft);
      await apiClient.put('/system/config', parsed);
      setSystemConfig(parsed);
      setConfigSaved(true);
      setTimeout(() => setConfigSaved(false), 3000);
    } catch (err: unknown) {
      if (err instanceof SyntaxError) {
        setConfigError(t('settings.invalidJson'));
      } else {
        setConfigError(t('settings.configSaveError'));
      }
    } finally {
      setConfigSaving(false);
    }
  };

  return (
    <main className="p-6 max-w-4xl mx-auto space-y-8">
      <h1 className="text-2xl font-bold">{t('settings.title')}</h1>

      {/* User Preferences */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5 space-y-5">
        <h2 className="text-lg font-semibold">{t('settings.userPreferences')}</h2>

        {/* Theme Toggle */}
        <div className="flex items-center justify-between">
          <div>
            <p className="font-medium">{t('settings.theme')}</p>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {t('settings.themeDescription')}
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={theme === 'dark'}
            aria-label="Toggle dark mode"
            onClick={toggleTheme}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors focus:outline-none focus:ring-2 focus:ring-blue-500 ${
              theme === 'dark' ? 'bg-blue-600' : 'bg-gray-300'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                theme === 'dark' ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>

        {/* Language Selector */}
        <div className="flex items-center justify-between">
          <div>
            <p className="font-medium">{t('settings.language')}</p>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {t('settings.languageDescription')}
            </p>
          </div>
          <LanguageSelector />
        </div>

        {/* Notification Preferences Toggle */}
        <div className="flex items-center justify-between">
          <div>
            <p className="font-medium">{t('settings.notifications')}</p>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {t('settings.notificationsDescription')}
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={notificationsEnabled}
            aria-label="Toggle notifications"
            onClick={handleToggleNotifications}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors focus:outline-none focus:ring-2 focus:ring-blue-500 ${
              notificationsEnabled ? 'bg-blue-600' : 'bg-gray-300'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                notificationsEnabled ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>
      </section>

      {/* System Configuration (Admin) */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5 space-y-4">
        <h2 className="text-lg font-semibold">{t('settings.systemConfig')}</h2>
        <p className="text-sm text-gray-500 dark:text-gray-400">
          {t('settings.systemConfigDescription')}
        </p>

        {configError && (
          <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
            {configError}
          </div>
        )}

        {configSaved && (
          <div className="text-sm text-green-600 dark:text-green-400 bg-green-50 dark:bg-green-900/20 rounded p-3">
            {t('settings.configSaved')}
          </div>
        )}

        {configLoading ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">{t('settings.loadingConfig')}</p>
        ) : (
          <>
            <textarea
              value={configDraft}
              onChange={(e) => setConfigDraft(e.target.value)}
              rows={10}
              aria-label="System configuration JSON"
              className="w-full rounded border border-gray-300 dark:border-gray-600 bg-gray-50 dark:bg-gray-900 text-sm font-mono p-3 text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 resize-y"
            />
            <button
              type="button"
              onClick={handleSaveConfig}
              disabled={configSaving}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-medium rounded transition-colors focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {configSaving ? t('settings.saving') : t('settings.saveConfig')}
            </button>
          </>
        )}
      </section>

      {/* Notification Rules */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5">
        <h2 className="text-lg font-semibold mb-2">{t('settings.notificationRules')}</h2>
        <p className="text-sm text-gray-500 dark:text-gray-400">{t('settings.comingSoon')}</p>
      </section>

      {/* Species List Configuration */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5">
        <h2 className="text-lg font-semibold mb-2">{t('settings.speciesList')}</h2>
        <p className="text-sm text-gray-500 dark:text-gray-400">{t('settings.comingSoon')}</p>
      </section>
    </main>
  );
}

export default Settings;
