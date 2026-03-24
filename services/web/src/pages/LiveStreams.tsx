import { useState, useEffect, useCallback } from 'react';
import apiClient from '../api/client';

interface Listener {
  id: string;
  location: string;
  status: string;
  last_seen: string;
}

function timeAgo(dateStr: string): string {
  const now = Date.now();
  const then = new Date(dateStr).getTime();
  const diffMs = now - then;
  const diffMin = Math.floor(diffMs / 60000);
  if (diffMin < 1) return 'just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  return `${Math.floor(diffHr / 24)}d ago`;
}

function getStreamUrl(listener: Listener): string {
  return `ws://${listener.id}/stream`;
}

function LiveStreams() {
  const [listeners, setListeners] = useState<Listener[]>([]);
  const [volumes, setVolumes] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const fetchListeners = useCallback(async () => {
    try {
      setError('');
      const res = await apiClient.get('/listeners');
      const data: Listener[] = res.data.items ?? res.data;
      setListeners(data);
      setVolumes((prev) => {
        const next: Record<string, number> = { ...prev };
        for (const l of data) {
          if (!(l.id in next)) next[l.id] = 0.5;
        }
        return next;
      });
    } catch {
      setError('Failed to load listeners');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchListeners();
    const interval = setInterval(fetchListeners, 30000);
    return () => clearInterval(interval);
  }, [fetchListeners]);

  const handleVolumeChange = (listenerId: string, value: number) => {
    setVolumes((prev) => ({ ...prev, [listenerId]: value }));
  };

  if (loading) {
    return (
      <main className="p-6">
        <p className="text-gray-500 dark:text-gray-400">Loading live streams…</p>
      </main>
    );
  }

  return (
    <main className="p-6 max-w-7xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">Live Streams</h1>
      <p className="text-gray-600 dark:text-gray-400">Live audio from active listeners.</p>

      {error && (
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
          {error}
        </div>
      )}

      {listeners.length === 0 ? (
        <p className="text-gray-500 dark:text-gray-400 text-sm">No listeners registered.</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {listeners.map((listener) => {
            const isActive = listener.status === 'active';
            const volume = volumes[listener.id] ?? 0.5;

            return (
              <div
                key={listener.id}
                className={`bg-white dark:bg-gray-800 rounded-lg shadow overflow-hidden ${
                  !isActive ? 'opacity-50' : ''
                }`}
              >
                {/* Header */}
                <div className="px-4 pt-4 pb-2 flex items-start gap-3">
                  <span
                    className={`mt-1 h-3 w-3 rounded-full flex-shrink-0 ${
                      isActive ? 'bg-green-500' : 'bg-gray-400'
                    }`}
                    aria-label={isActive ? 'Active' : 'Offline'}
                  />
                  <div className="min-w-0 flex-1">
                    <p className="font-medium truncate">{listener.location}</p>
                    <p className="text-xs text-gray-500 dark:text-gray-400">{listener.id}</p>
                    <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                      {isActive ? 'Streaming' : `Offline · last seen ${timeAgo(listener.last_seen)}`}
                    </p>
                  </div>
                </div>

                {/* Spectrogram placeholder */}
                <div className="mx-4 my-2 h-24 rounded bg-gray-100 dark:bg-gray-700 flex items-center justify-center">
                  <span className="text-xs text-gray-400 dark:text-gray-500">
                    {isActive ? 'Live spectrogram' : 'No signal'}
                  </span>
                </div>

                {/* Audio + Volume */}
                <div className="px-4 pb-4 space-y-2">
                  {isActive ? (
                    <>
                      <audio
                        src={getStreamUrl(listener)}
                        controls
                        className="w-full h-8"
                        aria-label={`Live stream from ${listener.location}`}
                      />
                      <div className="flex items-center gap-2">
                        <label
                          htmlFor={`vol-${listener.id}`}
                          className="text-xs text-gray-500 dark:text-gray-400 flex-shrink-0"
                        >
                          Vol
                        </label>
                        <input
                          id={`vol-${listener.id}`}
                          type="range"
                          min={0}
                          max={1}
                          step={0.01}
                          value={volume}
                          onChange={(e) => handleVolumeChange(listener.id, parseFloat(e.target.value))}
                          className="flex-1 h-1 accent-blue-500"
                          aria-label={`Volume for ${listener.location}`}
                        />
                        <span className="text-xs text-gray-500 dark:text-gray-400 w-8 text-right">
                          {Math.round(volume * 100)}%
                        </span>
                      </div>
                    </>
                  ) : (
                    <p className="text-xs text-gray-400 dark:text-gray-500 text-center py-2">
                      Stream unavailable
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </main>
  );
}

export default LiveStreams;
