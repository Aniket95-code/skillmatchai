'use client';
import React from 'react';
import Link from 'next/link';
import { Zap, RefreshCw, Lock, History } from 'lucide-react';
import { useAllocation } from '@/lib/AllocationContext';

function formatRelativeOrIso(ts: string | null): string {
  if (!ts) return 'No runs yet';
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return 'Recent run';
  return `Last run: ${date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })}`;
}

export default function DashboardHeader() {
  const {
    scoringSettings,
    lastRunTimestamp,
    backendConnected,
    diagnostics,
    lockedAssignments,
    sessionHistory,
  } = useAllocation();

  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6 pb-5 border-b border-navy-600">
      <div>
        <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-navy-800 border border-navy-600 mb-2.5">
          <span
            className={`w-2 h-2 rounded-full ${
              backendConnected ? 'bg-red-500 animate-pulse' : 'bg-amber-400'
            }`}
          />
          <span className="text-[11px] font-mono font-semibold uppercase tracking-wider text-slate-300">
            {scoringSettings.campaign_name}
          </span>
        </div>
        <h1 className="text-2xl sm:text-3xl font-bold text-white tracking-tight">
          Instant<span className="text-red-500">.Dispatch</span> Command
        </h1>
        <p className="text-sm mt-1 text-slate-400">
          Real-time disaster responder matching · Bipartite optimal assignment · Priority alerting
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Link
          href="/history"
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-navy-800 border border-navy-600 text-slate-300 hover:border-slate-500 hover:text-white transition-colors"
        >
          <History size={12} className="text-red-400" />
          <span>History ({sessionHistory.length})</span>
        </Link>
        {lockedAssignments.length > 0 && (
          <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-blue-500/10 border border-blue-500/30 text-blue-300">
            <Lock size={12} />
            <span>{lockedAssignments.length} locked</span>
          </div>
        )}
        <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-navy-800 border border-navy-600 text-slate-400">
          <RefreshCw size={12} />
          <span>{formatRelativeOrIso(lastRunTimestamp)}</span>
        </div>
        <div
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border ${
            backendConnected
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
              : 'bg-amber-500/10 border-amber-500/30 text-amber-400'
          }`}
        >
          <Zap size={12} />
          <span>
            {diagnostics
              ? `${diagnostics.elapsed_ms}ms · ${diagnostics.reasoning_provider}`
              : backendConnected
                ? 'LIVE · Engine Ready'
                : 'Backend Offline'}
          </span>
        </div>
      </div>
    </div>
  );
}
