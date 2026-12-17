'use client';
import React from 'react';
import { CheckCircle2, TrendingUp, AlertTriangle, Users } from 'lucide-react';
import ConfidenceChart from './ConfidenceChart';
import { useAllocation } from '@/lib/AllocationContext';

type KPICardData = {
  id: string;
  label: string;
  value: string;
  sub: string;
  icon: React.ElementType;
  iconColor: string;
  iconBg: string;
  trend: string;
  trendPositive: boolean;
  highlight: boolean;
  alert?: boolean;
};

function KPICard({ card, index }: { card: KPICardData; index: number }) {
  const Icon = card.icon;
  return (
    <div
      className="command-card p-5 flex flex-col justify-between transition-all duration-200 hover:border-slate-600"
      style={{
        background: card.alert
          ? 'linear-gradient(180deg, rgba(220, 38, 38, 0.08) 0%, #101218 100%)'
          : card.highlight
            ? 'linear-gradient(180deg, rgba(16, 185, 129, 0.06) 0%, #101218 100%)'
            : '#101218',
        borderColor: card.alert
          ? 'rgba(239, 68, 68, 0.35)'
          : card.highlight
            ? 'rgba(16, 185, 129, 0.3)'
            : '#222634',
        minHeight: '134px',
      }}
    >
      <div className="flex items-start justify-between mb-3">
        <div>
          <span className="text-[10px] font-mono font-semibold text-red-400 mr-1.5">
            0{index + 1}
          </span>
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            {card.label}
          </span>
        </div>
        <div className={`p-2 rounded-lg border border-white/5 ${card.iconBg}`}>
          <Icon size={15} className={card.iconColor} />
        </div>
      </div>
      <div>
        <p className="text-3xl font-bold tabular-nums text-white leading-none mb-1.5">
          {card.value}
        </p>
        <p className="text-xs mb-2 text-slate-400">{card.sub}</p>
        <span
          className={`inline-flex items-center text-[11px] font-medium px-2 py-0.5 rounded-full border ${
            card.trendPositive
              ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-400'
              : 'bg-red-500/10 border-red-500/25 text-red-400'
          }`}
        >
          {card.trend}
        </span>
      </div>
    </div>
  );
}

export default function KPIBentoGrid() {
  const { results, volunteers, tasks } = useAllocation();
  const data = results;
  const matchedResults = data.filter((r) => r.status !== 'unmatched');
  const matched = matchedResults.length;
  const unmatched = data.filter((r) => r.status === 'unmatched').length;
  const uniqueAssignedVolunteers = new Set(matchedResults.map((r) => r.assignedVolunteerId)).size;

  const avgConfidence =
    matched > 0
      ? (matchedResults.reduce((s, r) => s + r.confidenceScore, 0) / matched).toFixed(1)
      : '0.0';

  const utilization =
    volunteers.length > 0 ? Math.round((uniqueAssignedVolunteers / volunteers.length) * 100) : 0;

  const KPI_CARDS: KPICardData[] = [
    {
      id: 'kpi-matches',
      label: 'Total Matches Made',
      value: String(matched),
      sub: `of ${data.length || tasks.length} tasks`,
      icon: CheckCircle2,
      iconColor: 'text-emerald-400',
      iconBg: 'bg-emerald-950/60',
      trend: data.length === 0 ? 'Awaiting engine run' : `${unmatched} unmatched`,
      trendPositive: unmatched === 0,
      highlight: false,
    },
    {
      id: 'kpi-confidence',
      label: 'Avg Match Confidence',
      value: `${avgConfidence}%`,
      sub: `across ${matched} active matches`,
      icon: TrendingUp,
      iconColor: 'text-emerald-400',
      iconBg: 'bg-emerald-950/60',
      trend:
        matched === 0
          ? 'No active matches'
          : Number(avgConfidence) >= 80
            ? 'High confidence'
            : 'Moderate confidence',
      trendPositive: Number(avgConfidence) >= 80 || matched === 0,
      highlight: true,
    },
    {
      id: 'kpi-unassigned',
      label: 'Unassigned Tasks',
      value: String(unmatched),
      sub: 'require manual review',
      icon: AlertTriangle,
      iconColor: 'text-amber-400',
      iconBg: 'bg-amber-950/60',
      trend:
        data.length === 0
          ? 'Ready to optimize'
          : unmatched > 0
            ? 'Skill or availability gaps'
            : 'All tasks assigned',
      trendPositive: unmatched === 0,
      highlight: false,
      alert: unmatched > 0,
    },
    {
      id: 'kpi-utilization',
      label: 'Volunteer Utilization',
      value: `${utilization}%`,
      sub: `${uniqueAssignedVolunteers} of ${volunteers.length} volunteers`,
      icon: Users,
      iconColor: 'text-sky-400',
      iconBg: 'bg-sky-950/60',
      trend:
        volunteers.length === 0
          ? 'No roster loaded'
          : utilization >= 75
            ? 'Strong utilization'
            : 'Reserve capacity available',
      trendPositive: utilization >= 75 || volunteers.length === 0,
      highlight: false,
    },
  ];

  return (
    <div className="mb-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
        {KPI_CARDS.map((card, index) => (
          <KPICard key={card.id} card={card} index={index} />
        ))}
      </div>
      <ConfidenceChart />
    </div>
  );
}
