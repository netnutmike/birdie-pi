import type { ConnectionStatus as Status } from '../hooks/useWebSocket';

const config: Record<Status, { color: string; label: string }> = {
  connected: { color: 'bg-green-500', label: 'Live' },
  disconnected: { color: 'bg-red-500', label: 'Disconnected' },
  reconnecting: { color: 'bg-yellow-500 animate-pulse', label: 'Reconnecting' },
};

export default function ConnectionStatus({ status }: { status: Status }) {
  const { color, label } = config[status];
  return (
    <div className="fixed bottom-4 right-4 flex items-center gap-2 rounded-full bg-white dark:bg-gray-800 px-3 py-1.5 shadow text-sm">
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${color}`} />
      <span>{label}</span>
    </div>
  );
}
