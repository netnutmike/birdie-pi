import { useState, useEffect, useCallback } from 'react';
import { useParams, Link } from 'react-router-dom';
import apiClient from '../api/client';

interface Detection {
  id: string;
  listener_id: string;
  species_code: string;
  common_name: string;
  scientific_name: string;
  confidence: number;
  detected_at: string;
  start_time: number;
  end_time: number;
  audio_clip_path?: string;
  spectrogram_path?: string;
}

interface SpeciesImage {
  id: string;
  image_url: string;
  photographer?: string;
  license?: string;
  source: string;
}

function formatDateTime(dateStr: string): string {
  const d = new Date(dateStr);
  return d.toLocaleString([], {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatDuration(start: number, end: number): string {
  const dur = end - start;
  return `${dur.toFixed(1)}s`;
}

function confidenceColor(c: number): string {
  if (c >= 0.8) return 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400';
  if (c >= 0.5) return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400';
  return 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400';
}

function buildApiUrl(path: string): string {
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1';
  return `${base}${path}`;
}

function DetectionDetail() {
  const { id } = useParams<{ id: string }>();
  const [detection, setDetection] = useState<Detection | null>(null);
  const [images, setImages] = useState<SpeciesImage[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);

  const fetchDetection = useCallback(async () => {
    if (!id) return;
    try {
      setLoading(true);
      setError('');
      const res = await apiClient.get<Detection>(`/detections/${id}`);
      setDetection(res.data);

      // Fetch species images
      try {
        const imgRes = await apiClient.get<SpeciesImage[] | { items: SpeciesImage[] }>(
          `/species/${res.data.species_code}/images`,
        );
        const imgData = imgRes.data;
        setImages(Array.isArray(imgData) ? imgData : imgData.items ?? []);
      } catch {
        // Images are optional — don't block the page
        setImages([]);
      }
    } catch {
      setError('Failed to load detection details.');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    fetchDetection();
  }, [fetchDetection]);

  const handleShare = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback for older browsers
      const input = document.createElement('input');
      input.value = window.location.href;
      document.body.appendChild(input);
      input.select();
      document.execCommand('copy');
      document.body.removeChild(input);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  if (loading) {
    return (
      <main className="p-6 max-w-4xl mx-auto">
        <p className="text-gray-500 dark:text-gray-400">Loading detection…</p>
      </main>
    );
  }

  if (error || !detection) {
    return (
      <main className="p-6 max-w-4xl mx-auto space-y-4">
        <Link to="/detections" className="text-blue-600 dark:text-blue-400 hover:underline text-sm">
          ← Back to detections
        </Link>
        <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/20 rounded p-3">
          {error || 'Detection not found.'}
        </div>
      </main>
    );
  }

  const audioUrl = buildApiUrl(`/detections/${detection.id}/audio`);
  const spectrogramUrl = buildApiUrl(`/detections/${detection.id}/spectrogram`);

  return (
    <main className="p-6 max-w-4xl mx-auto space-y-6">
      {/* Back link */}
      <Link to="/detections" className="text-blue-600 dark:text-blue-400 hover:underline text-sm">
        ← Back to detections
      </Link>

      {/* Species header */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
        <div className="flex items-start gap-4">
          {/* Species thumbnail */}
          <img
            src={images.length > 0 ? images[0].image_url : ''}
            alt={detection.common_name}
            className="w-20 h-20 rounded-lg object-cover bg-gray-200 dark:bg-gray-700 flex-shrink-0"
            onError={(e) => {
              (e.target as HTMLImageElement).src =
                'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="%23e5e7eb"/><text x="50%" y="55%" dominant-baseline="middle" text-anchor="middle" font-size="32">🐦</text></svg>';
            }}
          />
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-bold">{detection.common_name}</h1>
            <p className="text-gray-500 dark:text-gray-400 italic">{detection.scientific_name}</p>
            <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">
              Species code: {detection.species_code}
            </p>
          </div>
          <span className={`px-3 py-1 rounded text-sm font-medium flex-shrink-0 ${confidenceColor(detection.confidence)}`}>
            {(detection.confidence * 100).toFixed(0)}% confidence
          </span>
        </div>
      </section>

      {/* Species images gallery */}
      {images.length > 0 && (
        <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
          <h2 className="text-lg font-semibold mb-3">Species Images</h2>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {images.map((img) => (
              <div key={img.id} className="flex-shrink-0">
                <img
                  src={img.image_url}
                  alt={`${detection.common_name} by ${img.photographer || 'unknown'}`}
                  className="w-40 h-28 rounded-lg object-cover bg-gray-200 dark:bg-gray-700"
                  onError={(e) => {
                    (e.target as HTMLImageElement).style.display = 'none';
                  }}
                />
                {img.photographer && (
                  <p className="text-xs text-gray-400 dark:text-gray-500 mt-1 truncate w-40">
                    © {img.photographer}
                  </p>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Audio player */}
      {detection.audio_clip_path && (
        <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
          <h2 className="text-lg font-semibold mb-3">Audio Clip</h2>
          <audio controls className="w-full" preload="metadata">
            <source src={audioUrl} />
            Your browser does not support the audio element.
          </audio>
        </section>
      )}

      {/* Spectrogram */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
        <h2 className="text-lg font-semibold mb-3">Spectrogram</h2>
        <img
          src={spectrogramUrl}
          alt={`Spectrogram for ${detection.common_name} detection`}
          className="w-full rounded bg-gray-100 dark:bg-gray-700"
          onError={(e) => {
            (e.target as HTMLImageElement).alt = 'Spectrogram unavailable';
            (e.target as HTMLImageElement).src =
              'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 200"><rect width="600" height="200" fill="%23f3f4f6"/><text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" fill="%239ca3af" font-size="16">Spectrogram unavailable</text></svg>';
          }}
        />
      </section>

      {/* Detection metadata */}
      <section className="bg-white dark:bg-gray-800 rounded-lg shadow p-6">
        <h2 className="text-lg font-semibold mb-3">Detection Metadata</h2>
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3 text-sm">
          <div>
            <dt className="text-gray-500 dark:text-gray-400">Detection ID</dt>
            <dd className="font-mono text-xs mt-0.5 break-all">{detection.id}</dd>
          </div>
          <div>
            <dt className="text-gray-500 dark:text-gray-400">Confidence</dt>
            <dd className="mt-0.5">{(detection.confidence * 100).toFixed(1)}%</dd>
          </div>
          <div>
            <dt className="text-gray-500 dark:text-gray-400">Listener</dt>
            <dd className="mt-0.5">{detection.listener_id}</dd>
          </div>
          <div>
            <dt className="text-gray-500 dark:text-gray-400">Detected At</dt>
            <dd className="mt-0.5">{formatDateTime(detection.detected_at)}</dd>
          </div>
          <div>
            <dt className="text-gray-500 dark:text-gray-400">Start Time</dt>
            <dd className="mt-0.5">{detection.start_time.toFixed(2)}s</dd>
          </div>
          <div>
            <dt className="text-gray-500 dark:text-gray-400">End Time</dt>
            <dd className="mt-0.5">{detection.end_time.toFixed(2)}s</dd>
          </div>
          <div>
            <dt className="text-gray-500 dark:text-gray-400">Duration</dt>
            <dd className="mt-0.5">{formatDuration(detection.start_time, detection.end_time)}</dd>
          </div>
        </dl>
      </section>

      {/* Actions: share + download */}
      <section className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={handleShare}
          className="px-4 py-2 text-sm rounded bg-gray-200 dark:bg-gray-700 text-gray-800 dark:text-gray-200 hover:bg-gray-300 dark:hover:bg-gray-600"
        >
          {copied ? '✓ Link copied!' : '🔗 Share'}
        </button>
        {detection.audio_clip_path && (
          <a
            href={audioUrl}
            download
            className="px-4 py-2 text-sm rounded bg-blue-600 text-white hover:bg-blue-700 inline-block"
          >
            ⬇ Download Audio
          </a>
        )}
      </section>
    </main>
  );
}

export default DetectionDetail;
