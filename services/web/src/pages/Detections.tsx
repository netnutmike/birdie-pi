import { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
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

interface DetectionsResponse {
  items: Detection[];
  total: number;
}

const PAGE_SIZE = 20;

function formatDateTime(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function buildAudioUrl(clipPath: string): string {
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1';
  return `${base}/detections/${clipPath}/audio`;
}

function escapeCsvField(value: string): string {
  if (value.includes(',') || value.includes('"') || value.includes('\n')) {
    return `"${value.replace(/"/g, '""')}"`;
  }
  return value;
}

function downloadCsv(detections: Detection[]): void {
  const headers = ['ID', 'Species', 'Scientific Name', 'Confidence', 'Listener', 'Detected At', 'Has Audio'];
  const rows = detections.map((d) => [
    escapeCsvField(d.id),
    escapeCsvField(d.common_name),
    escapeCsvField(d.scientific_name),
    d.confidence.toFixed(3),
    escapeCsvField(d.listener_id),
    d.detected_at,
    d.audio_clip_path ? 'Yes' : 'No',
  ]);

  const csv = [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `detections-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

function Detections() {
  const [detections, setDetections] = useState<Detection[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Filters
  const [speciesSearch, setSpeciesSearch] = useState('');
  const [minConfidence, setMinConfidence] = useState('');

  // Pagination
  const [page, setPage] = useState(0);

  // Audio playback
  const [playingId, setPlayingId] = useState<string | null>(null);

  const fetchDetections = useCallback(async () => {
    try {
      setLoading(true);
      setError('');
      const params: Record<string, string | number> = {
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      };
      if (speciesSearch.trim()) {
        params.species = speciesSearch.trim();
      }
      if (minConfidence && !isNaN(Number(minConfidence))) {
        params.min_confidence = Number(minConfidence);
      }
      const res = await apiClient.get<DetectionsResponse | Detection[]>('/detections', { params });
      const data = res.data;
      if (Array.isArray(data)) {
        setDetections(data);
        setTotal(data.length);
      } else {
        setDetections(data.items ?? []);
        setTotal(data.total ?? 0);
      }
    } catch {
      setError('Failed to load detections.');
    } finally {
      setLoading(false);
    }
  }, [page, speciesSearch, minConfidence]);

  useEffect(() => {
    fetchDetections();
  }, [fetchDetections]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setPage(0);
    fetchDetections();
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <main className="p-6 max-w-7xl mx-auto space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-4">
        <h1 className="text-2xl font-bold">Detections</h1>
        <button
          type="button"
          onClick={() => downloadCsv(detections)}
          disabled={detections.length === 0}
          className="px-4 py-2 text-sm rounded bg-green-600 text-white hover:bg-green-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          Export CSV
        </button>
      </div>

      {error && (
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
          {error}
        </div>
      )}

      {/* Filters */}
      <form onSubmit={handleSearch} className="flex flex-wrap gap-3 items-end">
        <div>
          <label htmlFor="species-search" className="block text-sm text-gray-600 dark:text-gray-400 mb-1">
            Species
          </label>
          <input
            id="species-search"
            type="text"
            placeholder="Search species…"
            value={speciesSearch}
            onChange={(e) => setSpeciesSearch(e.target.value)}
            className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-1.5 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 w-56"
          />
        </div>
        <div>
          <label htmlFor="min-confidence" className="block text-sm text-gray-600 dark:text-gray-400 mb-1">
            Min Confidence
          </label>
          <input
            id="min-confidence"
            type="number"
            step="0.05"
            min="0"
            max="1"
            placeholder="0.0 – 1.0"
            value={minConfidence}
            onChange={(e) => setMinConfidence(e.target.value)}
            className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-3 py-1.5 text-sm text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 w-32"
          />
        </div>
        <button
          type="submit"
          className="px-4 py-1.5 text-sm rounded bg-blue-600 text-white hover:bg-blue-700"
        >
          Search
        </button>
      </form>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="text-xs uppercase bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-400">
            <tr>
              <th scope="col" className="px-4 py-3">Species</th>
              <th scope="col" className="px-4 py-3">Confidence</th>
              <th scope="col" className="px-4 py-3">Listener</th>
              <th scope="col" className="px-4 py-3">Time</th>
              <th scope="col" className="px-4 py-3">Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-gray-500 dark:text-gray-400">
                  Loading…
                </td>
              </tr>
            )}
            {!loading && detections.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-gray-500 dark:text-gray-400">
                  No detections found.
                </td>
              </tr>
            )}
            {!loading &&
              detections.map((d) => (
                <tr
                  key={d.id}
                  className="border-b border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-800/50"
                >
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-3">
                      <img
                        src={`/api/v1/species/${d.species_code}/images?thumb=true`}
                        alt={d.common_name}
                        className="w-10 h-10 rounded-full object-cover bg-gray-200 dark:bg-gray-700"
                        onError={(e) => {
                          (e.target as HTMLImageElement).src =
                            'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><rect width="40" height="40" fill="%23e5e7eb"/><text x="50%" y="55%" dominant-baseline="middle" text-anchor="middle" font-size="18">🐦</text></svg>';
                        }}
                      />
                      <div>
                        <Link
                          to={`/detections/${d.id}`}
                          className="font-medium text-blue-600 dark:text-blue-400 hover:underline"
                        >
                          {d.common_name}
                        </Link>
                        <p className="text-xs text-gray-500 dark:text-gray-400 italic">
                          {d.scientific_name}
                        </p>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${
                        d.confidence >= 0.8
                          ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400'
                          : d.confidence >= 0.5
                            ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                            : 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                      }`}
                    >
                      {(d.confidence * 100).toFixed(0)}%
                    </span>
                  </td>
                  <td className="px-4 py-3 text-gray-700 dark:text-gray-300">{d.listener_id}</td>
                  <td className="px-4 py-3 text-gray-700 dark:text-gray-300 whitespace-nowrap">
                    {formatDateTime(d.detected_at)}
                  </td>
                  <td className="px-4 py-3">
                    {d.audio_clip_path ? (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          aria-label={playingId === d.id ? 'Pause audio' : 'Play audio'}
                          onClick={() => setPlayingId(playingId === d.id ? null : d.id)}
                          className="text-blue-600 dark:text-blue-400 hover:text-blue-800 dark:hover:text-blue-300 text-lg"
                        >
                          {playingId === d.id ? '⏸' : '▶'}
                        </button>
                        {playingId === d.id && (
                          <audio
                            src={buildAudioUrl(d.id)}
                            autoPlay
                            controls
                            onEnded={() => setPlayingId(null)}
                            className="h-8 w-40"
                          />
                        )}
                      </div>
                    ) : (
                      <span className="text-gray-400 text-xs">No audio</span>
                    )}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      <div className="flex items-center justify-between text-sm">
        <p className="text-gray-600 dark:text-gray-400">
          Showing {detections.length === 0 ? 0 : page * PAGE_SIZE + 1}–
          {Math.min((page + 1) * PAGE_SIZE, total)} of {total}
        </p>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={page === 0}
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            className="px-3 py-1 rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Previous
          </button>
          <span className="px-3 py-1 text-gray-600 dark:text-gray-400">
            Page {page + 1} of {totalPages}
          </span>
          <button
            type="button"
            disabled={page >= totalPages - 1}
            onClick={() => setPage((p) => p + 1)}
            className="px-3 py-1 rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Next
          </button>
        </div>
      </div>
    </main>
  );
}

export default Detections;
