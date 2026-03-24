import { useEffect, useRef, useCallback, useState } from 'react';
import { useAppStore } from '../store';
import type { Toast } from '../components/ToastNotification';

const MAX_TOASTS = 5;

export function useNotifications() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const prevCountRef = useRef(0);
  const detections = useAppStore((s) => s.detections);

  // Request browser notification permission on mount
  useEffect(() => {
    if ('Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission();
    }
  }, []);

  // Watch for new detections added to the store
  useEffect(() => {
    const currentCount = detections.length;
    if (currentCount > prevCountRef.current && prevCountRef.current > 0) {
      const newDetections = detections.slice(0, currentCount - prevCountRef.current);

      for (const d of newDetections) {
        const toast: Toast = {
          id: d.id + '-' + Date.now(),
          speciesName: d.common_name,
          confidence: d.confidence,
          timestamp: d.detected_at,
        };

        setToasts((prev) => [toast, ...prev].slice(0, MAX_TOASTS));

        // Browser notification
        if ('Notification' in window && Notification.permission === 'granted') {
          new Notification('New Bird Detection', {
            body: `${d.common_name} (${Math.round(d.confidence * 100)}% confidence)`,
            icon: '/favicon.ico',
          });
        }
      }
    }
    prevCountRef.current = currentCount;
  }, [detections]);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  return { toasts, dismissToast };
}
