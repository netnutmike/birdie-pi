import { useState, useEffect, useCallback } from 'react';
import { useAppStore } from '../store';
import apiClient from '../api/client';

interface Detection {
  id: string;
  listener_id: string;
  species_code: string;
  common_name: string;
  scientific_name: string;
  confidence: number;
  detected_at: string;
  audio_clip_path?: string;
}

interface Listener {
  id: string;
  location: string;
  status: string;
  last_seen: string;
}

interface DayStats {
  total_detections: number;
  unique_species: number;
}

type TimeRange = 'all' | '1h' | '6h' | '24h';

function formatTime(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function formatDate(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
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

function Dashboard() {
  const { listeners, setListeners, setDetections } = useAppStore();
  const [recentDetections, setRecentDetections] = useState<Detection[]>([]);
  const [stats, setStats] = useState<DayStats>({ total_detections: 0, unique_species: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Filters
  const [filterListener, setFilterListener] = useState('');
  const [filterSpecies, setFilterSpecies] = useState('');
  const [filterTime, setFilterTime] = useState<TimeRange>('all');

  const fetchData = useCallback(async () => {
    try {
      setError('');
      const [detectionsRes, listenersRes, statsRes] = await Promise.all([
        apiClient.get('/detections', { params: { limit: 50 } }),
        apiClient.get('/listeners'),
        apiClient.get('/stats/detections'),
      ]);
      const detections: Detection[] = detectionsRes.data.items ?? detectionsRes.data;
      setRecentDetections(detections);
      setDetections(detections);
      setListeners(listenersRes.data.items ?? listenersRes.data);
      setStats({
        total_detections: statsRes.data.total_detections ?? 0,
        unique_species: statsRes.data.unique_species ?? 0,
      });
    } catch {
      setError('Failed to load dashboard data');
    } finally {
      setLoading(false);
    }
  }, [setDetections, setListeners]);

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 30000);
    return () => clearInterval(interval);
  }, [fetchData]);

  // Derive unique species list from detections for the filter dropdown
  const speciesList = Array.from(
    new Map(recentDetections.map((d) => [d.species_code, d.common_name])),
  );

  // Apply filters
  const filtered = recentDetections.filter((d) => {
    if (filterListener && d.listener_id !== filterListener) return false;
    if (filterSpecies && d.species_code !== filterSpecies) return false;
    if (filterTime !== 'all') {
      const hoursMap: Record<TimeRange, number> = { '1h': 1, '6h': 6, '24h': 24, all: 0 };
      const cutoff = Date.now() - hoursMap[filterTime] * 3600000;
      if (new Date(d.detected_at).getTime() < cutoff) return false;
    }
    return true;
  });

  const activeListeners = listeners.filter((l) => l.status === 'active');

  if (loading) {
    return (
      <main className="p-6">
        <p className="text-gray-500 dark:text-gray-400">Loading dashboard…</p>
      </main>
    );
  }

  return (
    <main className="p-6 max-w-7xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">Dashboard</h1>

      {error && (
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
          {error}
        </div>
      )}

      {/* Today's Statistics */}
      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          <p className="text-sm text-gray-500 dark:text-gray-400">Total Detections Today</p>
          <p className="text-3xl font-bold mt-1">{stats.total_detections}</p>
        </div>
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          <p className="text-sm text-gray-500 dark:text-gray-400">Unique Species Today</p>
          <p className="text-3xl font-bold mt-1">{stats.unique_species}</p>
        </div>
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          <p className="text-sm text-gray-500 dark:text-gray-400">Active Listeners</p>
          <p className="text-3xl font-bold mt-1">{activeListeners.length}</p>
        </div>
      </section>

      {/* Listener Status Cards */}
      <section>
        <h2 className="text-lg font-semibold mb-3">Listeners</h2>
        {listeners.length === 0 ? (
          <p className="text-gray-500 dark:text-gray-400 text-sm">No listeners registered.</p>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {listeners.map((l) => (
              <div
                key={l.id}
                className="bg-white dark:bg-gray-800 rounded-lg shadow p-4 flex items-start gap-3"
              >
                <span
                  className={`mt-1 h-3 w-3 rounded-full flex-shrink-0 ${
                    l.status === 'active' ? 'bg-green-500' : 'bg-gray-400'
                  }`}
                  aria-label={l.status === 'active' ? 'Active' : 'Inactive'}
                />
                <div className="min-w-0">
                  <p className="font-medium truncate">{l.location}</p>
                  <p className="text-xs text-gray-500 dark:text-gray-400">{l.id}</p>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">
                    Last seen {timeAgo(l.last_seen)}
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Filters */}
      <section>
        <h2 className="text-lg font-semibold mb-3">Recent Detections</h2>
        <div className="flex flex-wrap gap-3 mb-4">
          <select
            aria-label="Filter by listener"
            value={filterListener}
            onChange={(e) => setFilterListener(e.target.value)}
            className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-1.5 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All listeners</option>
            {listeners.map((l) => (
              <option key={l.id} value={l.id}>
                {l.location}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by species"
            value={filterSpecies}
            onChange={(e) => setFilterSpecies(e.target.value)}
            className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-1.5 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All species</option>
            {speciesList.map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by time range"
            value={filterTime}
            onChange={(e) => setFilterTime(e.target.value as TimeRange)}
            className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-1.5 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="all">All time</option>
            <option value="1h">Last hour</option>
            <option value="6h">Last 6 hours</option>
            <option value="24h">Last 24 hours</option>
          </select>
        </div>

        {/* Detections Feed */}
        {filtered.length === 0 ? (
          <p className="text-gray-500 dark:text-gray-400 text-sm">No detections match the current filters.</p>
        ) : (
          <div className="space-y-2">
            {filtered.map((d) => (
              <div
                key={d.id}
                className="bg-white dark:bg-gray-800 rounded-lg shadow px-4 py-3 flex items-center justify-between gap-4"
              >
                <div className="min-w-0">
                  <p className="font-medium truncate">{d.common_name}</p>
                  <p className="text-xs text-gray-500 dark:text-gray-400 italic truncate">
                    {d.scientific_name}
                  </p>
                </div>
                <div className="text-right flex-shrink-0">
                  <p className="text-sm font-medium">{(d.confidence * 100).toFixed(0)}%</p>
                  <p className="text-xs text-gray-500 dark:text-gray-400">
                    {formatTime(d.detected_at)} · {formatDate(d.detected_at)}
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}

export default Dashboard;
