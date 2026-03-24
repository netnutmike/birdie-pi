import { useState, useEffect, useCallback } from 'react';
import apiClient from '../api/client';

// --- Types ---

interface SpeciesDiversityItem {
  species_code: string;
  common_name: string;
  count: number;
}

interface HourlyActivityItem {
  hour: number;
  count: number;
}

interface DetectionStats {
  total_detections: number;
  unique_species: number;
  avg_confidence: number;
  detections_by_listener?: Record<string, number>;
}

type TimeRange = '7d' | '30d' | '90d';

// --- Helpers ---

function heatColor(value: number, max: number): string {
  if (max === 0 || value === 0) return 'bg-gray-100 dark:bg-gray-700';
  const ratio = value / max;
  if (ratio > 0.75) return 'bg-green-600 text-white';
  if (ratio > 0.5) return 'bg-green-400 dark:bg-green-500 text-white';
  if (ratio > 0.25) return 'bg-green-300 dark:bg-green-400 text-gray-800';
  return 'bg-green-100 dark:bg-green-900 text-gray-700 dark:text-gray-300';
}

function formatHour(hour: number): string {
  if (hour === 0) return '12am';
  if (hour < 12) return `${hour}am`;
  if (hour === 12) return '12pm';
  return `${hour - 12}pm`;
}

// --- Component ---

function Analytics() {
  const [timeRange, setTimeRange] = useState<TimeRange>('30d');
  const [speciesData, setSpeciesData] = useState<SpeciesDiversityItem[]>([]);
  const [hourlyData, setHourlyData] = useState<HourlyActivityItem[]>([]);
  const [stats, setStats] = useState<DetectionStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Filter for bar chart
  const [speciesFilter, setSpeciesFilter] = useState('');

  const fetchAnalytics = useCallback(async () => {
    try {
      setLoading(true);
      setError('');
      const params = { days: parseInt(timeRange) };
      const [diversityRes, hourlyRes, statsRes] = await Promise.all([
        apiClient.get('/stats/species-diversity', { params }),
        apiClient.get('/stats/hourly-activity', { params }),
        apiClient.get('/stats/detections', { params }),
      ]);

      const diversity: SpeciesDiversityItem[] = Array.isArray(diversityRes.data)
        ? diversityRes.data
        : diversityRes.data.items ?? [];
      setSpeciesData(diversity);

      const hourly: HourlyActivityItem[] = Array.isArray(hourlyRes.data)
        ? hourlyRes.data
        : hourlyRes.data.items ?? [];
      setHourlyData(hourly);

      setStats({
        total_detections: statsRes.data.total_detections ?? 0,
        unique_species: statsRes.data.unique_species ?? 0,
        avg_confidence: statsRes.data.avg_confidence ?? 0,
        detections_by_listener: statsRes.data.detections_by_listener ?? {},
      });
    } catch {
      setError('Failed to load analytics data.');
    } finally {
      setLoading(false);
    }
  }, [timeRange]);

  useEffect(() => {
    fetchAnalytics();
  }, [fetchAnalytics]);

  // Derived data
  const maxSpeciesCount = speciesData.length > 0
    ? Math.max(...speciesData.map((s: SpeciesDiversityItem) => s.count))
    : 1;
  const totalDetections = speciesData.reduce((sum: number, s: SpeciesDiversityItem) => sum + s.count, 0);

  const filteredSpecies = speciesFilter
    ? speciesData.filter((s: SpeciesDiversityItem) =>
        s.common_name.toLowerCase().includes(speciesFilter.toLowerCase()),
      )
    : speciesData;

  // Build full 24-hour array for heatmap
  const hourlyMap = new Map<number, number>(hourlyData.map((h: HourlyActivityItem) => [h.hour, h.count]));
  const fullHourly: HourlyActivityItem[] = Array.from({ length: 24 }, (_, i) => ({
    hour: i,
    count: hourlyMap.get(i) ?? 0,
  }));
  const maxHourlyCount = Math.max(...fullHourly.map((h: HourlyActivityItem) => h.count), 1);

  const listenerEntries: [string, number][] = stats?.detections_by_listener
    ? Object.entries(stats.detections_by_listener)
    : [];
  const maxListenerCount = listenerEntries.length > 0
    ? Math.max(...listenerEntries.map(([, c]: [string, number]) => c))
    : 1;

  if (loading) {
    return (
      <main className="p-6">
        <p className="text-gray-500 dark:text-gray-400">Loading analytics…</p>
      </main>
    );
  }

  return (
    <main className="p-6 max-w-7xl mx-auto space-y-8">
      <div className="flex items-center justify-between flex-wrap gap-4">
        <h1 className="text-2xl font-bold">Analytics</h1>

        {/* Time Range Filter */}
        <div className="flex gap-1 bg-gray-100 dark:bg-gray-800 rounded-lg p-1" role="group" aria-label="Time range">
          {(['7d', '30d', '90d'] as TimeRange[]).map((range) => (
            <button
              key={range}
              type="button"
              onClick={() => setTimeRange(range)}
              className={`px-3 py-1.5 text-sm rounded-md transition-colors ${
                timeRange === range
                  ? 'bg-white dark:bg-gray-700 shadow text-gray-900 dark:text-gray-100 font-medium'
                  : 'text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-200'
              }`}
            >
              {range === '7d' ? '7 Days' : range === '30d' ? '30 Days' : '90 Days'}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
          {error}
        </div>
      )}

      {/* Summary Statistics */}
      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          <p className="text-sm text-gray-500 dark:text-gray-400">Total Detections</p>
          <p className="text-3xl font-bold mt-1">{stats?.total_detections ?? 0}</p>
        </div>
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          <p className="text-sm text-gray-500 dark:text-gray-400">Unique Species</p>
          <p className="text-3xl font-bold mt-1">{stats?.unique_species ?? 0}</p>
        </div>
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow p-4">
          <p className="text-sm text-gray-500 dark:text-gray-400">Avg Confidence</p>
          <p className="text-3xl font-bold mt-1">
            {stats?.avg_confidence ? `${(stats.avg_confidence * 100).toFixed(0)}%` : '—'}
          </p>
        </div>
      </section>

      {/* Species Diversity - Horizontal Bar Chart */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5">
        <div className="flex items-center justify-between flex-wrap gap-3 mb-4">
          <h2 className="text-lg font-semibold">Species Diversity</h2>
          <input
            type="text"
            placeholder="Filter species…"
            value={speciesFilter}
            onChange={(e: { target: { value: string } }) => setSpeciesFilter(e.target.value)}
            aria-label="Filter species"
            className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-1.5 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 w-48"
          />
        </div>

        {filteredSpecies.length === 0 ? (
          <p className="text-gray-500 dark:text-gray-400 text-sm">No species data available.</p>
        ) : (
          <div className="space-y-2">
            {filteredSpecies.slice(0, 15).map((species: SpeciesDiversityItem) => {
              const pct = maxSpeciesCount > 0 ? (species.count / maxSpeciesCount) * 100 : 0;
              const sharePct = totalDetections > 0 ? ((species.count / totalDetections) * 100).toFixed(1) : '0';
              return (
                <div key={species.species_code} className="flex items-center gap-3">
                  <span className="text-sm w-36 truncate flex-shrink-0" title={species.common_name}>
                    {species.common_name}
                  </span>
                  <div className="flex-1 bg-gray-100 dark:bg-gray-700 rounded-full h-5 overflow-hidden">
                    <div
                      className="bg-blue-500 dark:bg-blue-400 h-full rounded-full transition-all duration-500"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                  <span className="text-sm text-gray-600 dark:text-gray-400 w-20 text-right flex-shrink-0">
                    {species.count} ({sharePct}%)
                  </span>
                </div>
              );
            })}
            {filteredSpecies.length > 15 && (
              <p className="text-xs text-gray-500 dark:text-gray-400 mt-2">
                Showing top 15 of {filteredSpecies.length} species
              </p>
            )}
          </div>
        )}
      </section>

      {/* Hourly Activity Heatmap */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5">
        <h2 className="text-lg font-semibold mb-4">Hourly Activity</h2>
        <div className="grid grid-cols-6 sm:grid-cols-8 md:grid-cols-12 gap-1.5">
          {fullHourly.map((h: HourlyActivityItem) => (
            <div
              key={h.hour}
              className={`rounded p-2 text-center text-xs font-medium ${heatColor(h.count, maxHourlyCount)}`}
              title={`${formatHour(h.hour)}: ${h.count} detections`}
            >
              <div className="text-[10px] opacity-70">{formatHour(h.hour)}</div>
              <div>{h.count}</div>
            </div>
          ))}
        </div>
        <div className="flex items-center gap-2 mt-3 text-xs text-gray-500 dark:text-gray-400">
          <span>Less</span>
          <span className="inline-block w-4 h-4 rounded bg-gray-100 dark:bg-gray-700" />
          <span className="inline-block w-4 h-4 rounded bg-green-100 dark:bg-green-900" />
          <span className="inline-block w-4 h-4 rounded bg-green-300 dark:bg-green-400" />
          <span className="inline-block w-4 h-4 rounded bg-green-400 dark:bg-green-500" />
          <span className="inline-block w-4 h-4 rounded bg-green-600" />
          <span>More</span>
        </div>
      </section>

      {/* Listener Comparison */}
      {listenerEntries.length > 0 && (
        <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-5">
          <h2 className="text-lg font-semibold mb-4">Detections by Listener</h2>
          <div className="space-y-2">
            {listenerEntries
              .sort(([, a]: [string, number], [, b]: [string, number]) => b - a)
              .map(([listenerId, count]: [string, number]) => {
                const pct = maxListenerCount > 0 ? (count / maxListenerCount) * 100 : 0;
                return (
                  <div key={listenerId} className="flex items-center gap-3">
                    <span className="text-sm w-36 truncate flex-shrink-0" title={listenerId}>
                      {listenerId}
                    </span>
                    <div className="flex-1 bg-gray-100 dark:bg-gray-700 rounded-full h-5 overflow-hidden">
                      <div
                        className="bg-purple-500 dark:bg-purple-400 h-full rounded-full transition-all duration-500"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <span className="text-sm text-gray-600 dark:text-gray-400 w-16 text-right flex-shrink-0">
                      {count}
                    </span>
                  </div>
                );
              })}
          </div>
        </section>
      )}
    </main>
  );
}

export default Analytics;
