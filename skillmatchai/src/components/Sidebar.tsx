'use client';
import React from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import AppLogo from '@/components/ui/AppLogo';
import { useAllocation } from '@/lib/AllocationContext';
import {
  LayoutDashboard,
  Users,
  ClipboardList,
  PhoneCall,
  History,
  Settings,
  ChevronLeft,
  ChevronRight,
  Zap,
  ShieldCheck,
} from 'lucide-react';

interface SidebarProps {
  collapsed: boolean;
  onToggle: () => void;
}

export default function Sidebar({ collapsed, onToggle }: SidebarProps) {
  const pathname = usePathname();
  const {
    volunteers,
    tasks,
    callLogs,
    sessionHistory,
    scoringSettings,
    backendConnected,
    providerStatus,
  } = useAllocation();

  const navItems = [
    {
      key: 'nav-dashboard',
      href: '/dashboard',
      icon: LayoutDashboard,
      label: 'Dashboard',
      badge: null,
    },
    {
      key: 'nav-volunteers',
      href: '/volunteers',
      icon: Users,
      label: 'Volunteers',
      badge: volunteers.length > 0 ? String(volunteers.length) : null,
    },
    {
      key: 'nav-tasks',
      href: '/tasks',
      icon: ClipboardList,
      label: 'Tasks',
      badge: tasks.length > 0 ? String(tasks.length) : null,
    },
    {
      key: 'nav-calling-agent',
      href: '/calling-agent',
      icon: PhoneCall,
      label: 'Calling Agent',
      badge: callLogs.length > 0 ? String(callLogs.length) : null,
    },
    {
      key: 'nav-history',
      href: '/history',
      icon: History,
      label: 'History',
      badge: sessionHistory.length > 0 ? String(sessionHistory.length) : null,
    },
  ];

  const bottomItems = [
    { key: 'nav-settings', href: '/settings', icon: Settings, label: 'Settings' },
  ];

  return (
    <aside
      className="relative flex flex-col h-full shrink-0 transition-all duration-300 ease-in-out bg-navy-950 border-r border-navy-600"
      style={{
        width: collapsed ? '64px' : '244px',
      }}
    >
      {/* Logo */}
      <div className="flex items-center gap-3 px-4 py-5 border-b border-navy-600">
        <div className="shrink-0 w-8 h-8 rounded-lg bg-red-600/15 border border-red-500/30 flex items-center justify-center">
          <AppLogo size={24} />
        </div>
        {!collapsed && (
          <div className="flex flex-col min-w-0">
            <span className="text-sm font-bold text-white tracking-tight truncate">
              SkillMatch<span className="text-red-500">.Dispatch</span>
            </span>
            <span className="text-[10px] font-mono uppercase tracking-widest text-slate-400">
              Emergency Command
            </span>
          </div>
        )}
      </div>

      {/* Collapse toggle */}
      <button
        onClick={onToggle}
        className="absolute -right-3 top-16 z-10 flex items-center justify-center w-6 h-6 rounded-full bg-navy-950 border border-navy-600 text-slate-300 hover:border-red-500/50 hover:text-red-400 transition-colors duration-150"
        aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      >
        {collapsed ? <ChevronRight size={12} /> : <ChevronLeft size={12} />}
      </button>

      {/* Campaign pill */}
      {!collapsed && (
        <div className="mx-3 mt-4 mb-2 px-3 py-2 rounded-lg flex items-center gap-2 bg-navy-800 border border-navy-600">
          <div
            className={`w-2 h-2 rounded-full ${
              backendConnected ? 'bg-red-500 animate-pulse' : 'bg-amber-400'
            }`}
          />
          <span className="text-xs font-medium truncate text-slate-300">
            {scoringSettings.campaign_name}
          </span>
        </div>
      )}

      {/* Nav items */}
      <nav className="flex-1 px-2.5 pt-2 space-y-1">
        {navItems.map((item) => {
          const isActive = pathname === item.href || pathname.startsWith(item.href + '/');
          const NavIcon = item.icon;
          return (
            <Link
              key={item.key}
              href={item.href}
              className={`group flex items-center gap-3 px-3 py-2.5 rounded-lg transition-all duration-150 relative ${
                isActive
                  ? 'bg-red-500/10 text-white border border-red-500/25'
                  : 'text-slate-400 hover:bg-navy-800 hover:text-slate-100 border border-transparent'
              }`}
              title={collapsed ? item.label : undefined}
            >
              {isActive && (
                <span className="absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-5 rounded-r-full bg-red-500" />
              )}
              <NavIcon size={17} className={`shrink-0 ${isActive ? 'text-red-400' : ''}`} />
              {!collapsed && (
                <span className="text-sm font-medium flex-1 truncate">{item.label}</span>
              )}
              {!collapsed && item.badge && (
                <span
                  className={`text-[11px] font-mono font-semibold px-1.5 py-0.5 rounded-md ${
                    isActive ? 'bg-red-500/20 text-red-300' : 'bg-navy-700 text-slate-300'
                  }`}
                >
                  {item.badge}
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      {/* AI Engine status */}
      {!collapsed && (
        <div className="mx-3 mb-3">
          <div
            className="px-3 py-3 rounded-lg border"
            style={{
              background: backendConnected
                ? 'rgba(16, 185, 129, 0.06)'
                : 'rgba(245, 158, 11, 0.07)',
              borderColor: backendConnected
                ? 'rgba(16, 185, 129, 0.24)'
                : 'rgba(245, 158, 11, 0.24)',
            }}
          >
            <div className="flex items-center gap-2 mb-1.5">
              <Zap size={13} className={backendConnected ? 'text-emerald-400' : 'text-amber-400'} />
              <span
                className={`text-xs font-semibold ${
                  backendConnected ? 'text-emerald-400' : 'text-amber-400'
                }`}
              >
                {backendConnected ? 'LIVE · Solver Ready' : 'API Disconnected'}
              </span>
            </div>
            <p className="text-[11px] leading-relaxed text-slate-400">
              {backendConnected
                ? providerStatus?.gemini_configured
                  ? `Embeddings + Linear Solver + ${providerStatus.primary_llm}`
                  : 'Local 768-dim Embeddings + Linear Solver'
                : 'Start backend on port 8000 to run optimization'}
            </p>
          </div>
        </div>
      )}

      {/* Bottom items */}
      <div className="px-2.5 pb-3 pt-2 border-t border-navy-600 space-y-1">
        {bottomItems.map((item) => {
          const isActive = pathname === item.href || pathname.startsWith(item.href + '/');
          const BottomIcon = item.icon;
          return (
            <Link
              key={item.key}
              href={item.href}
              className={`relative flex items-center gap-3 px-3 py-2.5 rounded-lg transition-all duration-150 ${
                isActive
                  ? 'bg-red-500/10 text-white border border-red-500/25'
                  : 'text-slate-400 hover:bg-navy-800 hover:text-slate-100 border border-transparent'
              }`}
              title={collapsed ? item.label : undefined}
            >
              {isActive && (
                <span className="absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-5 rounded-r-full bg-red-500" />
              )}
              <BottomIcon size={17} className={`shrink-0 ${isActive ? 'text-red-400' : ''}`} />
              {!collapsed && <span className="text-sm font-medium">{item.label}</span>}
            </Link>
          );
        })}

        {/* Coordinator indicator */}
        <div
          className={`flex items-center gap-3 px-3 py-2.5 rounded-lg ${
            collapsed ? 'justify-center' : ''
          }`}
        >
          <div className="w-7 h-7 rounded-full bg-red-500/15 border border-red-500/30 flex items-center justify-center shrink-0">
            <ShieldCheck size={14} className="text-red-400" />
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-200 truncate">Incident Commander</p>
              <p className="text-[11px] text-slate-500 truncate">
                {backendConnected ? 'Command Online' : 'Local Session'}
              </p>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
