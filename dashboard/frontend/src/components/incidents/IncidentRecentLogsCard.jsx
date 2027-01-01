import { Terminal } from 'lucide-react';

const levelColorMap = {
  ERROR: 'text-rose-400',
  WARN: 'text-amber-400',
  FATAL: 'text-red-500 font-bold',
  INFO: 'text-sky-400',
};

const IncidentRecentLogsCard = ({ logs = [] }) => {
  return (
    <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm">
      {/* Header */}
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div className="flex h-5 w-5 items-center justify-center rounded border border-sky-500/40 bg-sky-500/10 text-sky-400">
            <Terminal className="h-3.5 w-3.5" />
          </div>
          <h3 className="text-sm font-semibold text-white">Recent Activity</h3>
        </div>
        <span className="font-mono text-xs text-slate-500">last 5</span>
      </div>

      {/* Log lines */}
      <div className="space-y-3 font-mono text-xs leading-relaxed">
        {logs.length === 0 && (
          <p className="text-slate-500">No activity yet.</p>
        )}
        {logs.map((log) => (
          <div
            key={log.id ?? `${log.time}-${log.level}-${log.message}`}
            className="flex items-baseline gap-2"
          >
            <span className="text-slate-500 flex-shrink-0">{log.time}</span>
            <span
              className={`flex-shrink-0 font-medium ${
                levelColorMap[log.level] || 'text-slate-400'
              }`}
            >
              [{log.level}]
            </span>
            <span className="text-slate-300 break-words">{log.message}</span>
          </div>
        ))}
      </div>
    </div>
  );
};

export default IncidentRecentLogsCard;
