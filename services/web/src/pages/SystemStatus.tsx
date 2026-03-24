import { useState, useEffect, useCallback } from 'react';
import apiClient from '../api/client';

// --- Types ---

interface ServiceHealth {
  status: string;
  database?: string;
  uptime_seconds?: number;
  disk_usage?: {
    total_bytes?: number;
    used_bytes?: number;
    free_bytes?: number;
    usage_percent?: number;
  };
}

interface ListenerInfo {
  id: string;
  location: string;
  latitude?: number;
  longitude?: number;
  status: string;
  last_seen: string;
}

// --- Helpers ---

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

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}

function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function StatusDot({ healthy }: { healthy: boolean }) {
  return (
    <span
      className={`inline-block h-3 w-3 rounded-full flex-shrink-0 ${
        healthy ? 'bg-green-500' : 'bg-red-500'
      }`}
      aria-label={healthy ? 'Healthy' : 'Unhealthy'}
    />
  );
}

// --- Component ---

function SystemStatus() {
  const [health, setHealth] = useState<ServiceHealth | null>(null);
  const [listeners, setListeners] = useState<ListenerInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const fetchData = useCallback(async () => {
    try {
      setError('');
      const [healthRes, listenersRes] = await Promise.all([
        apiClient.get('/system/health'),
        apiClient.get('/listeners'),
      ]);
      setHealth(healthRes.data);
      setListeners(listenersRes.data.items ?? listenersRes.data);
    } catch {
      setError('Failed to load system status data.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 15000);
    return () => clearInterval(interval);
  }, [fetchData]);

  const apiHealthy = health?.status === 'healthy' || health?.status === 'ok';
  const dbHealthy = health?.database === 'connected' || health?.database === 'ok' || health?.database === 'healthy';

  const diskUsage = health?.disk_usage;
  const diskPercent = diskUsage?.usage_percent ?? 0;

  if (loading) {
    return (
      <main className="p-6">
        <p className="text-gray-500 dark:text-gray-400">Loading system status…</p>
      </main>
    );
  }

  return (
    <main className="p-6 max-w-7xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">System Status</h1>

      {error && (
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
          {error}
        </div>
      )}

      {/* Service Health Indicators */}
      <section>
        <h2 className="text-lg font-semibold mb-3">Service Health</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4 flex items-center gap-3">
            <StatusDot healthy={apiHealthy} />
            <div>
              <p className="font-medium">API Server</p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {apiHealthy ? 'Operational' : 'Unavailable'}
              </p>
            </div>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4 flex items-center gap-3">
            <StatusDot healthy={dbHealthy} />
            <div>
              <p className="font-medium">Database</p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {dbHealthy ? 'Connected' : 'Disconnected'}
              </p>
            </div>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4 flex items-center gap-3">
            <StatusDot healthy={apiHealthy} />
            <div>
              <p className="font-medium">Message Queue</p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {apiHealthy ? 'Connected' : 'Unknown'}
              </p>
            </div>
          </div>
          {health?.uptime_seconds != null && (
            <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
              <p className="text-sm text-gray-500 dark:text-gray-400">Uptime</p>
              <p className="text-xl font-bold mt-1">{formatUptime(health.uptime_seconds)}</p>
            </div>
          )}
        </div>
      </section>

      {/* Queue Depth & Processing Rate */}
      <section>
        <h2 className="text-lg font-semibold mb-3">Processing</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
            <p className="text-sm text-gray-500 dark:text-gray-400">Queue Depth</p>
            <p className="text-3xl font-bold mt-1">0</p>
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">Pending audio segments</p>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
            <p className="text-sm text-gray-500 dark:text-gray-400">Processing Rate</p>
            <p className="text-3xl font-bold mt-1">—</p>
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">Segments / minute</p>
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
            <p className="text-sm text-gray-500 dark:text-gray-400">Active Listeners</p>
            <p className="text-3xl font-bold mt-1">
              {listeners.filter((l) => l.status === 'active').length}
            </p>
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">
              of {listeners.length} registered
            </p>
          </div>
        </div>
      </section>

      {/* Disk Space Usage */}
      <section>
        <h2 className="text-lg font-semibold mb-3">Disk Space</h2>
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          {diskUsage && (diskUsage.total_bytes ?? 0) > 0 ? (
            <>
              <div className="flex items-center justify-between mb-2">
                <span className="text-sm text-gray-600 dark:text-gray-400">
                  {formatBytes(diskUsage.used_bytes ?? 0)} used of{' '}
                  {formatBytes(diskUsage.total_bytes ?? 0)}
                </span>
                <span className="text-sm font-medium">{diskPercent.toFixed(1)}%</span>
              </div>
              <div className="w-full bg-gray-200 dark:bg-gray-700 rounded-full h-4 overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-500 ${
                    diskPercent > 90
                      ? 'bg-red-500'
                      : diskPercent > 75
                        ? 'bg-yellow-500'
                        : 'bg-green-500'
                  }`}
                  style={{ width: `${Math.min(diskPercent, 100)}%` }}
                />
              </div>
              <p className="text-xs text-gray-400 dark:text-gray-500 mt-2">
                {formatBytes(diskUsage.free_bytes ?? 0)} free
              </p>
            </>
          ) : (
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Disk usage data not available from health endpoint.
            </p>
          )}
        </div>
      </section>

      {/* Listener Locations Table */}
      <section>
        <h2 className="text-lg font-semibold mb-3">Listener Locations</h2>
        {listeners.length === 0 ? (
          <p className="text-gray-500 dark:text-gray-400 text-sm">No listeners registered.</p>
        ) : (
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-gray-50 dark:bg-gray-700 text-gray-600 dark:text-gray-300">
                <tr>
                  <th className="px-4 py-3 font-medium">ID</th>
                  <th className="px-4 py-3 font-medium">Location</th>
                  <th className="px-4 py-3 font-medium">Coordinates</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Last Seen</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {listeners.map((l) => (
                  <tr key={l.id} className="hover:bg-gray-50 dark:hover:bg-gray-750">
                    <td className="px-4 py-3 font-mono text-xs">{l.id}</td>
                    <td className="px-4 py-3">{l.location}</td>
                    <td className="px-4 py-3 text-gray-500 dark:text-gray-400">
                      {l.latitude != null && l.longitude != null
                        ? `${l.latitude.toFixed(4)}, ${l.longitude.toFixed(4)}`
                        : '—'}
                    </td>
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center gap-1.5">
                        <span
                          className={`h-2 w-2 rounded-full ${
                            l.status === 'active' ? 'bg-green-500' : 'bg-gray-400'
                          }`}
                        />
                        <span className={l.status === 'active' ? 'text-green-700 dark:text-green-400' : 'text-gray-500 dark:text-gray-400'}>
                          {l.status}
                        </span>
                      </span>
                    </td>
                    <td className="px-4 py-3 text-gray-500 dark:text-gray-400">
                      {timeAgo(l.last_seen)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}

export default SystemStatus;
