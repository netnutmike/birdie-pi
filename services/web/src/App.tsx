import { useEffect } from 'react';
import { Routes, Route } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import Detections from './pages/Detections';
import DetectionDetail from './pages/DetectionDetail';
import LiveStreams from './pages/LiveStreams';
import Analytics from './pages/Analytics';
import SystemStatus from './pages/SystemStatus';
import Settings from './pages/Settings';
import Login from './pages/Login';
import ProtectedRoute from './components/ProtectedRoute';
import ConnectionStatus from './components/ConnectionStatus';
import ToastNotification from './components/ToastNotification';
import { useWebSocket } from './hooks/useWebSocket';
import { useNotifications } from './hooks/useNotifications';
import { useAppStore } from './store';
import { I18nProvider } from './i18n/I18nContext';

function AppContent() {
  const wsStatus = useWebSocket();
  const { toasts, dismissToast } = useNotifications();
  const theme = useAppStore((s) => s.theme);

  useEffect(() => {
    if (theme === 'dark') {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
  }, [theme]);

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-900 text-gray-900 dark:text-gray-100">
      <ToastNotification toasts={toasts} onDismiss={dismissToast} />
      <ConnectionStatus status={wsStatus} />
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/" element={<ProtectedRoute><Dashboard /></ProtectedRoute>} />
        <Route path="/detections" element={<ProtectedRoute><Detections /></ProtectedRoute>} />
        <Route path="/detections/:id" element={<ProtectedRoute><DetectionDetail /></ProtectedRoute>} />
        <Route path="/live" element={<ProtectedRoute><LiveStreams /></ProtectedRoute>} />
        <Route path="/analytics" element={<ProtectedRoute><Analytics /></ProtectedRoute>} />
        <Route path="/system" element={<ProtectedRoute><SystemStatus /></ProtectedRoute>} />
        <Route path="/settings" element={<ProtectedRoute><Settings /></ProtectedRoute>} />
      </Routes>
    </div>
  );
}

function App() {
  return (
    <I18nProvider>
      <AppContent />
    </I18nProvider>
  );
}

export default App;
