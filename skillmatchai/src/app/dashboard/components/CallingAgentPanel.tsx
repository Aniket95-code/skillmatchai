'use client';
import React, { useEffect, useState } from 'react';
import {
  PhoneCall,
  Siren,
  Volume2,
  VolumeX,
  CheckCircle2,
  XCircle,
  Loader2,
  Trash2,
  PhoneOff,
  Play,
  Send,
  MessageSquare,
  ExternalLink,
  RefreshCw,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAllocation } from '@/lib/AllocationContext';
import {
  CallLogItem,
  CallingProviderOption,
  DisasterSeverity,
  TelegramStatus,
  fetchTelegramStatusApi,
} from '@/lib/api';

const SEVERITY_OPTIONS: {
  value: DisasterSeverity;
  label: string;
  rule: string;
  color: string;
}[] = [
  {
    value: 'Catastrophic',
    label: 'Catastrophic (Level 4)',
    rule: 'Calls all matched volunteers across Critical, High, Medium & Low tasks',
    color: '#ef4444',
  },
  {
    value: 'Severe',
    label: 'Severe (Level 3)',
    rule: 'Calls Critical, High & Medium urgency assignments by priority rank',
    color: '#f97316',
  },
  {
    value: 'Moderate',
    label: 'Moderate (Level 2)',
    rule: 'Calls Critical & High urgency assignments',
    color: '#f59e0b',
  },
  {
    value: 'Minor',
    label: 'Minor (Level 1)',
    rule: 'Calls Critical urgency assignments only',
    color: '#3b82f6',
  },
];

const STATUS_BADGES: Record<string, { bg: string; text: string; label: string }> = {
  queued: { bg: 'hsl(215 20% 20%)', text: '#94a3b8', label: 'Queued' },
  dialing: { bg: 'hsl(217 91% 60% / 0.15)', text: '#60a5fa', label: 'Dialing' },
  ringing: { bg: 'hsl(38 92% 50% / 0.15)', text: '#fbbf24', label: 'Ringing' },
  answered: { bg: 'hsl(217 91% 60% / 0.15)', text: '#93c5fd', label: 'Answered' },
  confirmed: { bg: 'hsl(160 84% 39% / 0.15)', text: '#34d399', label: 'Confirmed (1)' },
  declined: { bg: 'hsl(0 72% 51% / 0.15)', text: '#f87171', label: 'Declined (2)' },
  failed: { bg: 'hsl(0 72% 51% / 0.15)', text: '#f87171', label: 'Failed' },
  skipped_no_phone: { bg: 'hsl(215 20% 18%)', text: '#94a3b8', label: 'No Phone' },
  skipped_threshold: { bg: 'hsl(215 20% 18%)', text: '#64748b', label: 'Below Severity' },
};

function speakScript(text: string) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
    toast.info('Speech preview unavailable in this browser.');
    return;
  }
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.rate = 1.02;
  utter.pitch = 1.0;
  window.speechSynthesis.speak(utter);
}

export default function CallingAgentPanel({ compact = false }: { compact?: boolean }) {
  const {
    results,
    scoringSettings,
    updateScoringSettings,
    callLogs,
    isCalling,
    callingProgress,
    dispatchPriorityCalls,
    acknowledgeCallById,
    clearCallHistory,
    providerStatus,
    syncTelegramAndRefresh,
  } = useAllocation();

  const [severity, setSeverity] = useState<DisasterSeverity>(
    scoringSettings.disaster_severity ?? 'Severe'
  );
  const [disasterName, setDisasterName] = useState<string>(
    scoringSettings.disaster_name ?? 'Regional Emergency Response'
  );
  const [channel, setChannel] = useState<CallingProviderOption>('auto');
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [tgStatus, setTgStatus] = useState<TelegramStatus | null>(null);
  const [checkingTg, setCheckingTg] = useState(false);

  const checkTelegram = async () => {
    setCheckingTg(true);
    const syncRes = await syncTelegramAndRefresh();
    const status = await fetchTelegramStatusApi();
    setTgStatus(status);
    setCheckingTg(false);
    if (status) {
      if (status.chat_ready) {
        const extra =
          syncRes.confirmed > 0 || syncRes.declined > 0
            ? ` · Synced ${syncRes.confirmed} confirmed, ${syncRes.declined} declined`
            : '';
        toast.success(`Telegram bot ready (@${status.bot_username ?? 'Skill_matchh_bot'})`, {
          description: `${status.message}${extra}`,
        });
      } else {
        toast.warning('Telegram chat not connected yet', { description: status.message });
      }
    }
  };

  useEffect(() => {
    if (providerStatus?.telegram_configured) {
      void fetchTelegramStatusApi().then((s) => {
        if (s) setTgStatus(s);
      });
    }
  }, [providerStatus?.telegram_configured]);

  useEffect(() => {
    setSeverity(scoringSettings.disaster_severity ?? 'Severe');
    setDisasterName(scoringSettings.disaster_name ?? 'Regional Emergency Response');
  }, [scoringSettings.disaster_severity, scoringSettings.disaster_name]);

  const selectedMeta = SEVERITY_OPTIONS.find((s) => s.value === severity) ?? SEVERITY_OPTIONS[1];

  const handleDispatch = async () => {
    const res = await dispatchPriorityCalls({
      disaster_severity: severity,
      disaster_name: disasterName.trim() || 'Emergency Response',
      provider: channel,
    });
    if ('error' in res) {
      toast.error('Calling Agent failed', { description: res.message });
      return;
    }
    if (res.dispatched_count > 0) {
      toast.success('Priority alerts dispatched', {
        description: `${res.dispatched_count} sent (${res.skipped_count} skipped) via ${res.provider}`,
      });
    } else {
      const firstErr = res.calls.find((c) => c.error_detail)?.error_detail;
      toast.error('Dispatch failed', {
        description: firstErr ?? `0 sent via ${res.provider}`,
        duration: 8000,
      });
    }
    if (voiceEnabled && res.calls.length > 0) {
      const topCall = res.calls.find(
        (c) => c.status !== 'skipped_no_phone' && c.status !== 'skipped_threshold'
      );
      if (topCall) {
        speakScript(topCall.script);
      }
    }
  };

  const handleToggleAutoCall = async (checked: boolean) => {
    await updateScoringSettings({
      ...scoringSettings,
      auto_call_on_match: checked,
      disaster_severity: severity,
      disaster_name: disasterName,
    });
    toast.info(checked ? 'Auto-Call enabled on Matchmaking' : 'Auto-Call disabled');
  };

  const displayedLogs: CallLogItem[] = compact ? callLogs.slice(0, 6) : callLogs;

  return (
    <div className="command-card p-5 mb-6">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2.5">
          <div className="p-2 rounded-lg bg-red-500/10 border border-red-500/25">
            <Siren size={16} className="text-red-400" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-[10px] font-mono font-semibold uppercase tracking-wider px-2 py-0.5 rounded bg-red-500/10 text-red-400 border border-red-500/20">
                02 · Alerting &amp; Dispatch
              </span>
              <h2 className="text-sm font-semibold text-white">
                AI Disaster Calling &amp; Alert Agent
              </h2>
              <span
                className="text-[10px] font-mono px-2 py-0.5 rounded-full border"
                style={{
                  background:
                    providerStatus?.twilio_configured ||
                    providerStatus?.bland_configured ||
                    providerStatus?.telegram_configured
                      ? 'rgba(16, 185, 129, 0.12)'
                      : 'rgba(245, 158, 11, 0.12)',
                  borderColor:
                    providerStatus?.twilio_configured ||
                    providerStatus?.bland_configured ||
                    providerStatus?.telegram_configured
                      ? 'rgba(16, 185, 129, 0.28)'
                      : 'rgba(245, 158, 11, 0.28)',
                  color:
                    providerStatus?.twilio_configured ||
                    providerStatus?.bland_configured ||
                    providerStatus?.telegram_configured
                      ? '#34d399'
                      : '#fbbf24',
                }}
              >
                {providerStatus?.twilio_configured
                  ? 'Twilio Voice Live'
                  : providerStatus?.bland_configured
                    ? 'Bland AI Live'
                    : providerStatus?.telegram_configured
                      ? 'Telegram Bot Live'
                      : 'Voice Simulator + TTS'}
              </span>
            </div>
            <p className="text-xs mt-1 text-slate-400">{selectedMeta.rule}</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-xs text-slate-300 px-3 py-1.5 rounded-lg bg-navy-900 border border-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(scoringSettings.auto_call_on_match)}
              onChange={(e) => void handleToggleAutoCall(e.target.checked)}
              className="rounded accent-emerald-500"
            />
            <span>Auto-Call on Match</span>
          </label>

          <button
            type="button"
            onClick={() => {
              if (voiceEnabled && typeof window !== 'undefined' && 'speechSynthesis' in window) {
                window.speechSynthesis.cancel();
              }
              setVoiceEnabled((v) => !v);
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
            title="Toggle browser voice readout"
          >
            {voiceEnabled ? (
              <Volume2 size={13} className="text-emerald-400" />
            ) : (
              <VolumeX size={13} />
            )}
            <span>{voiceEnabled ? 'Voice On' : 'Muted'}</span>
          </button>

          {callLogs.length > 0 && !compact && (
            <button
              type="button"
              onClick={() => void clearCallHistory()}
              className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs text-slate-400 hover:text-red-300 hover:bg-red-950/40"
            >
              <Trash2 size={12} />
              Clear Logs
            </button>
          )}
        </div>
      </div>

      {/* Controls */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-3 mb-4">
        <div className="md:col-span-4">
          <label className="block text-[11px] uppercase tracking-wider text-slate-400 mb-1">
            Disaster / Incident Name
          </label>
          <input
            type="text"
            value={disasterName ?? ''}
            onChange={(e) => setDisasterName(e.target.value)}
            placeholder="Regional Emergency Response"
            className="w-full px-3 py-2 rounded-lg text-xs bg-navy-950 border border-slate-700 text-white outline-none focus:border-rose-500"
          />
        </div>
        <div className="md:col-span-3">
          <label className="block text-[11px] uppercase tracking-wider text-slate-400 mb-1">
            Disaster Severity Level
          </label>
          <select
            aria-label="Disaster Severity Level"
            value={severity ?? 'Severe'}
            onChange={(e) => setSeverity(e.target.value as DisasterSeverity)}
            className="w-full px-3 py-2 rounded-lg text-xs bg-navy-950 border border-slate-700 text-white outline-none focus:border-rose-500"
          >
            {SEVERITY_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
        <div className="md:col-span-2">
          <label className="block text-[11px] uppercase tracking-wider text-slate-400 mb-1">
            Alert Channel
          </label>
          <select
            aria-label="Alert Channel"
            value={channel}
            onChange={(e) => setChannel(e.target.value as CallingProviderOption)}
            className="w-full px-3 py-2 rounded-lg text-xs bg-navy-950 border border-slate-700 text-white outline-none focus:border-rose-500"
          >
            <option value="auto">Auto (Best Live)</option>
            {providerStatus?.telegram_configured && (
              <option value="telegram-bot">Telegram Bot</option>
            )}
            {providerStatus?.twilio_configured && (
              <option value="twilio-voice">Twilio Voice</option>
            )}
            {providerStatus?.bland_configured && <option value="bland-ai">Bland AI</option>}
            <option value="ai-voice-simulator">Voice Simulator</option>
          </select>
        </div>
        <div className="md:col-span-3 flex items-end">
          <button
            type="button"
            disabled={isCalling || results.length === 0}
            onClick={() => void handleDispatch()}
            className={`w-full flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold transition-all active:scale-95 ${
              isCalling || results.length === 0
                ? 'bg-navy-700 border border-navy-600 text-slate-500 cursor-not-allowed'
                : 'btn-emergency'
            }`}
          >
            {isCalling ? <Loader2 size={14} className="animate-spin" /> : <PhoneCall size={14} />}
            {isCalling ? `Dispatching (${callingProgress}%)` : 'Dispatch Priority Alerts'}
          </button>
        </div>
      </div>

      {isCalling && (
        <div className="w-full h-1.5 rounded-full mb-4 bg-slate-800 overflow-hidden">
          <div
            className="h-1.5 rounded-full bg-rose-500 transition-all duration-300"
            style={{ width: `${callingProgress}%` }}
          />
        </div>
      )}

      {providerStatus?.telegram_configured && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 rounded-lg mb-4 border text-xs ${
            tgStatus?.chat_ready
              ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
              : 'bg-amber-500/10 border-amber-500/25 text-amber-200'
          }`}
        >
          <div className="flex items-center gap-2 min-w-0">
            <Send size={13} className="shrink-0" />
            <span className="truncate">
              {tgStatus?.chat_ready
                ? `Telegram connected (@${tgStatus.bot_username ?? 'Skill_matchh_bot'} · ${tgStatus.linked_count ?? 1} linked · default ${tgStatus.chat_id})`
                : (tgStatus?.message ??
                  'Telegram Bot active: open t.me/Skill_matchh_bot and tap Start (/start) before dispatching.')}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <a
              href={`https://t.me/${tgStatus?.bot_username ?? 'Skill_matchh_bot'}`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-navy-900 border border-navy-600 text-slate-200 hover:text-white"
            >
              Open Bot <ExternalLink size={11} />
            </a>
            <button
              type="button"
              onClick={() => void checkTelegram()}
              disabled={checkingTg}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-navy-900 border border-navy-600 text-slate-200 hover:text-white disabled:opacity-50"
            >
              <RefreshCw size={11} className={checkingTg ? 'animate-spin' : ''} />
              Sync &amp; Verify Chat
            </button>
          </div>
        </div>
      )}

      {/* Priority Call Queue */}
      {displayedLogs.length === 0 ? (
        <div className="rounded-lg p-5 text-center border border-navy-600 bg-navy-900">
          <PhoneOff size={20} className="mx-auto mb-2 text-slate-600" />
          <p className="text-xs font-medium text-slate-300">No alert dispatches sent yet</p>
          <p className="text-[11px] text-slate-500 mt-0.5">
            Run matchmaking first, select disaster severity, and click &ldquo;Dispatch Priority
            Alerts&rdquo;
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr style={{ borderBottom: '1px solid hsl(217 25% 18%)' }}>
                {[
                  'Priority',
                  'Volunteer & Phone',
                  'Task & Urgency',
                  'Status',
                  'AI Alert Script',
                  'Response / Audio',
                ].map((h) => (
                  <th
                    key={h}
                    className="text-left px-3 py-2.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {displayedLogs.map((call) => {
                const badge = STATUS_BADGES[call.status] ?? STATUS_BADGES.queued;
                const canRespond =
                  call.status === 'ringing' ||
                  call.status === 'dialing' ||
                  call.status === 'answered';
                return (
                  <tr
                    key={call.call_id}
                    style={{ borderBottom: '1px solid hsl(217 25% 15%)' }}
                    className="hover:bg-white/[0.02]"
                  >
                    <td className="px-3 py-3 font-mono whitespace-nowrap">
                      <span className="font-bold text-white">#{call.priority_rank}</span>
                      <p className="text-[10px] text-slate-500">
                        score {Math.round(call.priority_score)}
                      </p>
                    </td>
                    <td className="px-3 py-3">
                      <p className="font-semibold text-slate-200">{call.volunteer_name}</p>
                      <p className="font-mono text-[11px] text-emerald-400">
                        {call.phone_number ?? 'No phone number'}
                      </p>
                    </td>
                    <td className="px-3 py-3">
                      <p className="font-medium text-slate-200">{call.task_title}</p>
                      <p className="text-[10px] text-slate-400">
                        {call.disaster_severity} · {call.urgency_level} ({call.confidence_score}%)
                      </p>
                    </td>
                    <td className="px-3 py-3">
                      <span
                        className="inline-block px-2 py-0.5 rounded-full text-[11px] font-semibold whitespace-nowrap"
                        style={{ background: badge.bg, color: badge.text }}
                      >
                        {badge.label}
                      </span>
                      {call.error_detail && (
                        <p className="text-[10px] text-red-400/90 mt-1 max-w-[200px] leading-snug">
                          {call.error_detail}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-3 max-w-xs">
                      <p className="text-[11px] text-slate-400 line-clamp-2">{call.script}</p>
                    </td>
                    <td className="px-3 py-3 whitespace-nowrap">
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => speakScript(call.script)}
                          className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                          title="Play voice alert script"
                          aria-label={`Play alert for ${call.volunteer_name}`}
                        >
                          <Play size={11} />
                        </button>
                        {call.phone_number && (
                          <>
                            <a
                              href={`tel:${call.phone_number}`}
                              className="p-1.5 rounded bg-navy-900 hover:bg-emerald-950 text-emerald-400 border border-navy-600"
                              title={`Call ${call.phone_number}`}
                              aria-label={`Call ${call.volunteer_name}`}
                            >
                              <PhoneCall size={11} />
                            </a>
                            <a
                              href={`sms:${call.phone_number}?body=${encodeURIComponent(call.script)}`}
                              className="p-1.5 rounded bg-navy-900 hover:bg-sky-950 text-sky-400 border border-navy-600"
                              title={`Send SMS to ${call.phone_number}`}
                              aria-label={`SMS ${call.volunteer_name}`}
                            >
                              <MessageSquare size={11} />
                            </a>
                          </>
                        )}
                        {canRespond && (
                          <>
                            <button
                              type="button"
                              onClick={async () => {
                                await acknowledgeCallById(call.call_id, 'confirmed', '1');
                                toast.success(`${call.volunteer_name} confirmed deployment`);
                              }}
                              className="p-1.5 rounded bg-emerald-950/70 hover:bg-emerald-900 text-emerald-400 border border-emerald-500/30"
                              title="Simulate DTMF 1 (Confirm Deployment)"
                              aria-label={`Confirm ${call.volunteer_name}`}
                            >
                              <CheckCircle2 size={12} />
                            </button>
                            <button
                              type="button"
                              onClick={async () => {
                                await acknowledgeCallById(call.call_id, 'declined', '2');
                                toast.warning(`${call.volunteer_name} declined deployment`);
                              }}
                              className="p-1.5 rounded bg-red-950/70 hover:bg-red-900 text-red-400 border border-red-500/30"
                              title="Simulate DTMF 2 (Decline)"
                              aria-label={`Decline ${call.volunteer_name}`}
                            >
                              <XCircle size={12} />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
