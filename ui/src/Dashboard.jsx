// Dashboard.jsx — Interactive analytics control panel
// Single API: GET /dashboard/central | Centralized filter state via React Context
// Click anything → filter | Click call row → drilldown modal | Sort every table
// Debounced refetch | Section highlight flash on filter change

import React, {
  useState, useEffect, useCallback, useRef, useMemo, createContext, useContext
} from 'react';
import {
  RefreshCw, X, ChevronDown, ChevronUp, ShieldAlert,
  Flame, Thermometer, Snowflake, AlertCircle, CheckCircle,
  PhoneCall, Users, Star, Clock, AlertTriangle,
  SlidersHorizontal, Search, Download, Eye,
  ArrowUpDown, ArrowUp, ArrowDown, BarChart3
} from 'lucide-react';

const API_BASE    = process.env.REACT_APP_API_URL || 'http://localhost:8000';
const DEBOUNCE_MS = 400;

// ─── Utils ───────────────────────────────────────────────────────────────────
const fmt    = (n, d = 1) => n == null ? '—' : Number(n).toFixed(d).replace(/\.0$/, '');
const fmtPct = (n) => n == null ? '—' : fmt(n) + '%';
const fmtDur = s => {
  const m = Math.floor((s || 0) / 60), ss = Math.floor((s || 0) % 60);
  return `${m}:${String(ss).padStart(2, '0')}`;
};
const clsx = (...a) => a.filter(Boolean).join(' ');

const LEAD_STYLES = {
  HOT:     { pill: 'bg-black text-white',      icon: Flame },
  WARM:    { pill: 'bg-zinc-600 text-white',    icon: Thermometer },
  COLD:    { pill: 'bg-zinc-200 text-zinc-800', icon: Snowflake },
  UNKNOWN: { pill: 'bg-zinc-100 text-zinc-500', icon: AlertCircle },
};
const leadStyle = l => LEAD_STYLES[l] || LEAD_STYLES.UNKNOWN;

const GRADE_PILL = {
  A: 'bg-black text-white',
  B: 'bg-zinc-700 text-white',
  C: 'bg-zinc-400 text-white',
  D: 'bg-zinc-200 text-zinc-800',
  F: 'border-2 border-black text-black bg-white',
};
const gradePill = g => GRADE_PILL[g] || 'bg-zinc-100 text-zinc-500';

// ─── Context ─────────────────────────────────────────────────────────────────
const DashCtx = createContext(null);
const useDash = () => useContext(DashCtx);

// ─── Shared atoms ─────────────────────────────────────────────────────────────

const Section = ({ id, title, children, action, highlight }) => (
  <section id={id} className={clsx('scroll-mt-4 transition-all duration-300',
    highlight && 'outline outline-2 outline-black outline-offset-4')}>
    <div className="flex items-center justify-between mb-5 pb-3 border-b-2 border-black">
      <h2 className="text-[10px] font-black uppercase tracking-[0.25em] text-black">{title}</h2>
      {action}
    </div>
    {children}
  </section>
);

const Bar = ({ pct, thick, onClick }) => (
  <div className={clsx('bg-zinc-100 w-full', thick ? 'h-2.5' : 'h-1.5', onClick && 'cursor-pointer hover:bg-zinc-200 transition-colors')} onClick={onClick}>
    <div className="h-full bg-black transition-all duration-500" style={{ width: `${Math.min(pct || 0, 100)}%` }} />
  </div>
);

const Chip = ({ label, onRemove }) => (
  <span className="inline-flex items-center gap-1 text-[7px] font-black uppercase tracking-[0.12em] border-2 border-black px-2 py-0.5 bg-white shrink-0">
    {label}
    {onRemove && <button onClick={onRemove} className="hover:text-zinc-500 ml-0.5"><X size={8} strokeWidth={3} /></button>}
  </span>
);

const Tooltip = ({ text, children }) => (
  <div className="group relative inline-flex w-full h-full">
    {children}
    <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 hidden group-hover:block z-50 pointer-events-none">
      <div className="bg-black text-white text-[8px] font-bold px-2 py-1 whitespace-nowrap">{text}</div>
    </div>
  </div>
);

const SortIcon = ({ active, dir }) => active
  ? (dir === 1 ? <ArrowUp size={9} strokeWidth={2.5} /> : <ArrowDown size={9} strokeWidth={2.5} />)
  : <ArrowUpDown size={9} strokeWidth={2} className="text-zinc-400" />;

const EmptyState = ({ msg = 'No data', icon: Icon = CheckCircle }) => (
  <div className="py-16 flex flex-col items-center gap-3 text-zinc-300">
    <Icon size={28} strokeWidth={1.5} />
    <p className="text-[9px] font-black uppercase tracking-widest">{msg}</p>
  </div>
);

// ─── Call Detail Modal ────────────────────────────────────────────────────────

function CallDetailModal({ call, onClose }) {
  const { data } = useDash();
  const [tab, setTab] = useState('overview');
  const engagement = data?.engagement_by_call?.[call?.call_id] || null;
  const drops = engagement?.drop_moments || [];

  const W = 500, H = 60;
  const maxT = drops.length ? Math.max(...drops.map(d => d.timestamp || 0), 1) : 1;

  useEffect(() => {
    const handler = e => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [onClose]);

  if (!call) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 md:p-8">
      <div className="absolute inset-0 bg-black/70" onClick={onClose} />
      <div className="relative bg-white w-full max-w-2xl max-h-[85vh] flex flex-col border-4 border-black">
        {/* Modal header */}
        <div className="flex items-center justify-between px-6 py-4 border-b-2 border-black bg-black text-white shrink-0">
          <div>
            <p className="font-black text-sm uppercase tracking-[0.15em]">{call.agent_name}</p>
            <p className="text-[8px] font-bold text-white/50 uppercase tracking-wider mt-0.5">
              {call.date} · {fmtDur(call.duration_seconds)} · {call.audio_filename || 'No filename'}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {call.overall_grade && (
              <span className="text-sm font-black px-3 py-1 border-2 border-white/30 text-white">
                Grade {call.overall_grade}
              </span>
            )}
            <button onClick={onClose} className="p-1.5 border border-white/20 hover:bg-white/10 transition-colors">
              <X size={16} strokeWidth={2.5} />
            </button>
          </div>
        </div>

        {/* Modal tabs */}
        <div className="flex border-b-2 border-black shrink-0">
          {[['overview','Overview'], ['engagement','Engagement'], ['downloads','Downloads']].map(([id, label]) => (
            <button key={id} onClick={() => setTab(id)}
              className={clsx('px-5 py-3 text-[9px] font-black uppercase tracking-[0.15em] border-r-2 border-black transition-all',
                tab === id ? 'bg-black text-white' : 'bg-white text-black hover:bg-zinc-50')}>
              {label}
            </button>
          ))}
        </div>

        {/* Modal body */}
        <div className="flex-1 overflow-y-auto p-6">
          {tab === 'overview' && (
            <div className="space-y-5">
              <div className="grid grid-cols-4 border-l-2 border-t-2 border-black">
                {[
                  { label: 'Score',    value: call.overall_score != null ? fmt(call.overall_score) + '%' : '—' },
                  { label: 'Lead',     value: call.lead_classification || '—' },
                  { label: 'Failures', value: call.failure_count ?? 0 },
                  { label: 'Emotion',  value: call.dominant_emotion || '—' },
                ].map(k => (
                  <div key={k.label} className="border-r-2 border-b-2 border-black p-4">
                    <p className="text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">{k.label}</p>
                    <p className="text-xl font-black text-black capitalize">{k.value}</p>
                  </div>
                ))}
              </div>
              {call.fatal_error && (
                <div className="flex items-center gap-3 p-4 border-2 border-black bg-zinc-50">
                  <ShieldAlert size={16} strokeWidth={2.5} className="text-black shrink-0" />
                  <div>
                    <p className="text-[9px] font-black uppercase tracking-wider text-black">Fatal Error Recorded</p>
                    <p className="text-[8px] font-bold text-zinc-500 mt-0.5">Project knowledge accuracy violation</p>
                  </div>
                </div>
              )}
              {call.lead_score != null && (
                <div className="p-4 border-2 border-black flex items-center gap-4">
                  <span className={clsx('text-[9px] font-black uppercase px-3 py-1.5', leadStyle(call.lead_classification).pill)}>
                    {call.lead_classification}
                  </span>
                  <span className="text-sm font-black text-black">Lead score: {fmt(call.lead_score, 2)}</span>
                </div>
              )}
              {call.analysis_id && (
                <p className="text-[8px] font-bold text-zinc-300 uppercase">
                  Analysis: {call.analysis_id.slice(0, 20)}…
                </p>
              )}
            </div>
          )}

          {tab === 'engagement' && (
            <div className="space-y-5">
              {engagement ? (
                <>
                  <p className="text-[9px] font-medium text-zinc-600 leading-[1.6]">
                    {engagement.overall_engagement_summary}
                  </p>
                  <div className="flex items-center gap-4 text-[8px] font-black uppercase tracking-wider">
                    <span>Peak stage: <strong>{engagement.peak_disengagement_stage}</strong></span>
                    <span className={clsx('px-2 py-0.5 border border-black',
                      engagement.recovery_noted ? 'bg-white text-black' : 'bg-black text-white')}>
                      {engagement.recovery_noted ? 'Recovery noted' : 'No recovery'}
                    </span>
                  </div>

                  {drops.length > 0 && (
                    <>
                      {/* Drop timeline SVG */}
                      <div className="bg-zinc-50 border-2 border-black p-4">
                        <p className="text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-3">
                          Drop Timeline ({drops.length} moments)
                        </p>
                        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-12">
                          <line x1="0" y1={H / 2} x2={W} y2={H / 2} stroke="#e4e4e7" strokeWidth="1" />
                          {drops.map((d, i) => {
                            const x = ((d.timestamp || 0) / maxT) * (W - 10) + 5;
                            const r = d.severity === 'high' ? 7 : d.severity === 'medium' ? 5 : 3.5;
                            const fill = d.severity === 'high' ? '#000' : d.severity === 'medium' ? '#52525b' : '#a1a1aa';
                            return (
                              <g key={i}>
                                <line x1={x} y1={H / 2 - r - 2} x2={x} y2={H / 2 + r + 2} stroke={fill} strokeWidth="0.5" strokeDasharray="2,2" />
                                <circle cx={x} cy={H / 2} r={r} fill={fill} />
                              </g>
                            );
                          })}
                        </svg>
                        <div className="flex gap-4 mt-2">
                          {[['High','#000'],['Medium','#52525b'],['Low','#a1a1aa']].map(([s, c]) => (
                            <div key={s} className="flex items-center gap-1">
                              <div className="w-2 h-2 rounded-full" style={{ background: c }} />
                              <span className="text-[7px] font-black uppercase text-zinc-500">{s}</span>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Drop list */}
                      <div className="space-y-3">
                        {drops.map((d, i) => (
                          <div key={i} className={clsx('border-l-2 pl-3 py-1',
                            d.severity === 'high' ? 'border-black' : d.severity === 'medium' ? 'border-zinc-500' : 'border-zinc-300')}>
                            <div className="flex items-center gap-2 mb-1.5 flex-wrap">
                              <span className={clsx('text-[7px] font-black uppercase px-1.5 py-0.5',
                                d.severity === 'high' ? 'bg-black text-white' : d.severity === 'medium' ? 'bg-zinc-600 text-white' : 'bg-zinc-200 text-zinc-700')}>
                                {d.severity}
                              </span>
                              <span className="text-[7px] font-bold text-zinc-400 uppercase">{d.stage}</span>
                              {d.timestamp != null && (
                                <span className="text-[7px] font-bold text-zinc-400">
                                  {Math.floor((d.timestamp || 0) / 60)}:{String(Math.floor((d.timestamp || 0) % 60)).padStart(2, '0')}s
                                </span>
                              )}
                              {d.emotion_shift && <span className="text-[7px] text-zinc-400 italic">{d.emotion_shift}</span>}
                            </div>
                            {d.trigger_text && <p className="text-[9px] font-black text-black italic mb-1">"{d.trigger_text}"</p>}
                            <p className="text-[8px] font-medium text-zinc-500 leading-[1.4]">{d.reason}</p>
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                  {drops.length === 0 && <p className="text-[9px] font-bold text-zinc-400 uppercase">No drop moments identified</p>}
                </>
              ) : (
                <EmptyState msg="Engagement analysis not available" icon={BarChart3} />
              )}
            </div>
          )}

          {tab === 'downloads' && (
            <div className="space-y-3">
              {[
                { url: call.pdf_report_url,   label: 'PDF Audit Report',  sub: 'Full QA audit document' },
                { url: call.excel_report_url, label: 'Excel Report',      sub: 'Scoring data spreadsheet' },
              ].map(({ url, label, sub }) => (
                url ? (
                  <a key={label} href={url} target="_blank" rel="noopener noreferrer"
                    className="flex items-center justify-between p-4 border-2 border-black hover:bg-black hover:text-white transition-all group">
                    <div>
                      <p className="text-[9px] font-black uppercase tracking-[0.15em]">{label}</p>
                      <p className="text-[7px] font-bold text-zinc-400 group-hover:text-white/60 mt-0.5">{sub}</p>
                    </div>
                    <Download size={16} strokeWidth={2.5} />
                  </a>
                ) : (
                  <div key={label} className="p-4 border-2 border-zinc-200">
                    <p className="text-[9px] font-black uppercase text-zinc-300">{label} — Not available</p>
                  </div>
                )
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── KPI Modals ───────────────────────────────────────────────────────────────

function KpiModal({ title, onClose, children }) {
  useEffect(() => {
    const handler = e => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 md:p-8">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative bg-white w-full max-w-xl max-h-[80vh] flex flex-col border-4 border-black shadow-xl">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3 border-b-2 border-black bg-black text-white shrink-0">
          <p className="text-sm font-black uppercase tracking-[0.2em]">{title}</p>
          <button onClick={onClose} className="p-1 border border-white/20 hover:bg-white/10 transition-colors">
            <X size={14} strokeWidth={2.5} />
          </button>
        </div>
        {/* Scrollable body */}
        <div className="flex-1 overflow-y-auto">
          {children}
        </div>
      </div>
    </div>
  );
}

function FailureMomentsModal({ onClose }) {
  const { data } = useDash();

  // Aggregate failure info from calls list — each call carries failure_count,
  // dominant_emotion, stage data, and agent name. We build one row per call
  // that has at least one failure moment recorded.
  const rows = useMemo(() => {
    return (data?.calls || [])
      .filter(c => (c.failure_count ?? 0) > 0)
      .sort((a, b) => (b.failure_count ?? 0) - (a.failure_count ?? 0));
  }, [data?.calls]);

  // Also pull per-call engagement drop moments as a proxy for failure context
  const engagementByCall = data?.engagement_by_call || {};

  return (
    <KpiModal title={`Failure Moments · ${data?.overview?.total_failure_moments ?? rows.reduce((s, c) => s + (c.failure_count || 0), 0)} total`} onClose={onClose}>
      {rows.length === 0 ? (
        <div className="py-16 flex flex-col items-center gap-3 text-zinc-300">
          <CheckCircle size={28} strokeWidth={1.5} />
          <p className="text-[9px] font-black uppercase tracking-widest">No failure moments recorded</p>
        </div>
      ) : (
        <div className="divide-y divide-zinc-100">
          {rows.map((c, i) => {
            const drops = engagementByCall[c.call_id]?.drop_moments || [];
            return (
              <div key={c.call_id || i} className={clsx('px-5 py-4', i % 2 === 0 ? 'bg-white' : 'bg-zinc-50/50')}>
                {/* Call header */}
                <div className="flex items-start justify-between gap-4 mb-2">
                  <div>
                    <p className="text-sm font-black text-black uppercase tracking-wider">{c.agent_name || '—'}</p>
                    <div className="flex items-center gap-2 mt-0.5 flex-wrap">
                      {c.date && <span className="text-xs font-bold text-zinc-400">{c.date}</span>}
                      {c.dominant_emotion && (
                        <span className="text-xs font-bold text-zinc-400 capitalize">· {c.dominant_emotion}</span>
                      )}
                      {c.overall_grade && (
                        <span className={clsx('text-[10px] font-black px-1.5 py-0.5', gradePill(c.overall_grade))}>
                          Grade {c.overall_grade}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <span className="text-2xl font-black text-black leading-none">{c.failure_count}</span>
                    <p className="text-[10px] font-black text-zinc-400 uppercase">failures</p>
                  </div>
                </div>

                {/* Drop moments from engagement analysis if available */}
                {drops.length > 0 && (
                  <div className="space-y-2 mt-2">
                    {drops.map((d, di) => (
                      <div key={di} className={clsx('border-l-2 pl-3 py-0.5',
                        d.severity === 'high' ? 'border-black' : d.severity === 'medium' ? 'border-zinc-400' : 'border-zinc-200')}>
                        <div className="flex items-center gap-2 flex-wrap mb-0.5">
                          <span className={clsx('text-[10px] font-black uppercase px-1.5 py-0.5',
                            d.severity === 'high' ? 'bg-black text-white'
                            : d.severity === 'medium' ? 'bg-zinc-500 text-white'
                            : 'bg-zinc-200 text-zinc-600')}>
                            {d.severity}
                          </span>
                          {d.stage && <span className="text-xs font-bold text-zinc-400 uppercase">{d.stage}</span>}
                          {d.timestamp != null && (
                            <span className="text-xs font-bold text-zinc-400">
                              {Math.floor((d.timestamp || 0) / 60)}:{String(Math.floor((d.timestamp || 0) % 60)).padStart(2, '0')}
                            </span>
                          )}
                          {d.emotion_shift && <span className="text-xs text-zinc-400 italic">{d.emotion_shift}</span>}
                        </div>
                        {d.trigger_text && (
                          <p className="text-sm font-black text-black italic mb-0.5">"{d.trigger_text}"</p>
                        )}
                        {d.reason && <p className="text-xs text-zinc-500 leading-[1.4]">{d.reason}</p>}
                      </div>
                    ))}
                  </div>
                )}

                {/* Fallback when no engagement detail */}
                {drops.length === 0 && (
                  <p className="text-xs text-zinc-400 mt-1">
                    {c.failure_count} failure moment{c.failure_count !== 1 ? 's' : ''} recorded
                    {c.audio_filename ? ` · ${c.audio_filename}` : ''}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </KpiModal>
  );
}

const SUBTYPE_LABELS_KPI = {
  wrong_project_name: 'Project Name',
  wrong_pricing:      'Pricing',
  wrong_plot_size:    'Plot Size',
  wrong_approval:     'Approval',
  wrong_location:     'Location',
};

function FatalErrorsModal({ onClose }) {
  const { data } = useDash();
  const errors = data?.fatal_errors || [];

  return (
    <KpiModal title={`Fatal Errors · ${errors.length} record${errors.length !== 1 ? 's' : ''}`} onClose={onClose}>
      {errors.length === 0 ? (
        <div className="py-16 flex flex-col items-center gap-3 text-zinc-300">
          <CheckCircle size={28} strokeWidth={1.5} />
          <p className="text-[9px] font-black uppercase tracking-widest">No fatal errors recorded</p>
        </div>
      ) : (
        <div className="divide-y divide-zinc-100">
          {errors.map((e, i) => {
            const activeSubtypes = Object.entries(e.fatal_subtypes || {}).filter(([, v]) => v > 0);
            return (
              <div key={i} className={clsx('px-5 py-4', i % 2 === 0 ? 'bg-white' : 'bg-zinc-50/50')}>
                {/* Error header */}
                <div className="flex items-start justify-between gap-4 mb-2">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <ShieldAlert size={12} strokeWidth={2.5} className="text-black shrink-0" />
                      <p className="text-sm font-black text-black uppercase tracking-wider">{e.agent_name || '—'}</p>
                    </div>
                    <div className="flex items-center gap-2 mt-1 flex-wrap">
                      {e.date && <span className="text-xs font-bold text-zinc-400">{e.date}</span>}
                      {e.call_id && (
                        <span className="text-xs font-bold text-zinc-300 font-mono">
                          {e.call_id.slice(0, 12)}…
                        </span>
                      )}
                      {e.audio_filename && (
                        <span className="text-xs font-bold text-zinc-400">{e.audio_filename}</span>
                      )}
                    </div>
                  </div>
                  {/* Subtype count badge */}
                  {activeSubtypes.length > 0 && (
                    <span className="shrink-0 text-[10px] font-black bg-black text-white px-2 py-1">
                      {activeSubtypes.length} type{activeSubtypes.length !== 1 ? 's' : ''}
                    </span>
                  )}
                </div>

                {/* Subtype pills */}
                {activeSubtypes.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 mb-2">
                    {activeSubtypes.map(([k, v]) => (
                      <span key={k} className="text-xs font-black uppercase bg-zinc-100 text-zinc-700 border border-zinc-200 px-2 py-0.5">
                        {SUBTYPE_LABELS_KPI[k] || k}{v > 1 ? ` ×${v}` : ''}
                      </span>
                    ))}
                  </div>
                )}

                {/* Validation notes */}
                {e.validation_notes && (
                  <p className="text-xs text-zinc-500 leading-[1.5] border-l-2 border-zinc-200 pl-2">
                    {e.validation_notes}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </KpiModal>
  );
}

// ─── KPI Strip ────────────────────────────────────────────────────────────────

function KpiStrip({ ov }) {
  const [openModal, setOpenModal] = useState(null); // 'failures' | 'fatals' | null

  const kpis = [
    {
      label: 'Total Calls',
      value: ov.total_calls ?? '—',
      icon: PhoneCall,
      tip: 'All calls in window',
    },
    {
      label: 'Total Agents',
      value: ov.total_agents ?? '—',
      icon: Users,
      tip: 'Unique agents',
    },
    {
      label: 'Avg Score',
      value: fmtPct(ov.avg_score),
      icon: Star,
      tip: 'Average rubric score',
    },
    {
      // HOT Rate — display only, no interaction
      label: 'HOT Rate',
      value: fmtPct(ov.hot_rate_pct),
      icon: Flame,
      tip: 'HOT lead percentage',
    },
    {
      label: 'Fatal Error Rate',
      value: fmtPct(ov.fatal_error_rate_pct),
      icon: ShieldAlert,
      tip: '% calls with fatal errors',
    },
    {
      label: 'Avg Duration',
      value: fmtDur(ov.avg_call_duration_seconds),
      icon: Clock,
      tip: 'Mean call length',
    },
    {
      label: 'Failure Moments',
      value: ov.total_failure_moments ?? '—',
      icon: AlertTriangle,
      tip: 'Click to view failure moments',
      action: () => setOpenModal('failures'),
    },
    {
      label: 'Total Fatals',
      value: ov.total_fatal_errors ?? '—',
      icon: ShieldAlert,
      tip: 'Click to view fatal errors',
      action: () => setOpenModal('fatals'),
    },
  ];

  return (
    <>
      {openModal === 'failures' && <FailureMomentsModal onClose={() => setOpenModal(null)} />}
      {openModal === 'fatals'   && <FatalErrorsModal   onClose={() => setOpenModal(null)} />}

      <div className="grid grid-cols-4 xl:grid-cols-8 border-l-2 border-t-2 border-black">
        {kpis.map(k => (
          <Tooltip key={k.label} text={k.tip}>
            <div
              onClick={k.action || undefined}
              className={clsx(
                'border-r-2 border-b-2 border-black p-4 w-full h-full transition-all duration-150 bg-white',
                k.action && 'cursor-pointer hover:bg-zinc-50 active:bg-zinc-100',
              )}
            >
              <div className="flex items-center justify-between mb-3">
                <span className="text-[7px] font-black uppercase tracking-[0.18em] text-zinc-400">
                  {k.label}
                </span>
                {k.icon && (
                  <k.icon size={12} strokeWidth={2.5} className={clsx(
                    k.action ? 'text-zinc-500' : 'text-zinc-300'
                  )} />
                )}
              </div>
              <span className="text-2xl font-black leading-none tracking-tighter text-black">
                {k.value}
              </span>
              {k.action && (
                <p className="text-[6px] font-black uppercase mt-1 text-zinc-300">
                  click to view
                </p>
              )}
            </div>
          </Tooltip>
        ))}
      </div>
    </>
  );
}

// ─── Distribution Row ─────────────────────────────────────────────────────────

function DistributionRow({ leadTotals, gradeDistribution, stageFailures }) {
  const { applyFilter, filters } = useDash();
  const totalLeads  = Object.values(leadTotals).reduce((a, b) => a + b, 0) || 1;
  const totalGrades = Object.values(gradeDistribution).reduce((a, b) => a + b, 0) || 1;
  const maxStage    = Math.max(...Object.values(stageFailures), 1);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <div className="border-2 border-black p-5">
        <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Lead Classification</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Click a row to filter</p>
        <div className="space-y-3">
          {['HOT','WARM','COLD','UNKNOWN'].map(l => {
            const count = leadTotals[l] || 0;
            const { pill } = leadStyle(l);
            const active = filters.lead === l;
            return (
              <div key={l} onClick={() => applyFilter('lead', active ? undefined : l)}
                className={clsx('flex items-center gap-3 cursor-pointer p-1.5 -mx-1.5 transition-colors',
                  active ? 'bg-zinc-100' : 'hover:bg-zinc-50')}>
                <span className={clsx('text-[7px] font-black uppercase px-2 py-0.5 w-16 text-center shrink-0 transition-all',
                  pill, active && 'ring-2 ring-black ring-offset-1')}>{l}</span>
                <Bar pct={(count / totalLeads) * 100} onClick={() => {}} />
                <span className="text-xs font-black text-black w-6 text-right shrink-0">{count}</span>
              </div>
            );
          })}
        </div>
      </div>

      <div className="border-2 border-black p-5">
        <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Grade Distribution</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Click a row to filter</p>
        <div className="space-y-3">
          {['A','B','C','D','F'].map(g => {
            const count = gradeDistribution[g] || 0;
            const active = filters.grade === g;
            return (
              <div key={g} onClick={() => applyFilter('grade', active ? undefined : g)}
                className={clsx('flex items-center gap-3 cursor-pointer p-1.5 -mx-1.5 transition-colors',
                  active ? 'bg-zinc-100' : 'hover:bg-zinc-50')}>
                <span className={clsx('text-[7px] font-black px-2 py-0.5 w-7 text-center shrink-0',
                  gradePill(g), active && 'ring-2 ring-black ring-offset-1')}>{g}</span>
                <Bar pct={(count / totalGrades) * 100} />
                <span className="text-xs font-black text-black w-6 text-right shrink-0">{count}</span>
              </div>
            );
          })}
        </div>
      </div>

      <div className="border-2 border-black p-5">
        <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Engagement Drop Stages</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Drop moment distribution</p>
        <div className="space-y-4">
          {[['Start','start'],['Mid','mid'],['Close','close']].map(([label, key]) => {
            const count = stageFailures[key] || 0;
            return (
              <div key={key}>
                <div className="flex justify-between mb-1.5">
                  <span className="text-[9px] font-black uppercase tracking-[0.15em] text-black">{label}</span>
                  <span className="text-[9px] font-black text-black">{count}</span>
                </div>
                <Bar pct={(count / maxStage) * 100} thick />
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

// ─── Lead Trend Chart ─────────────────────────────────────────────────────────

function LeadTrendChart({ trend }) {
  const [hidden, setHidden] = useState({});
  const toggle = key => setHidden(h => ({ ...h, [key]: !h[key] }));

  if (!trend || trend.length < 2) return <EmptyState msg="No trend data" />;
  const W = 600, H = 90;
  const series = [
    { key: 'HOT',  stroke: '#000',    width: 2.5, dash: undefined },
    { key: 'WARM', stroke: '#71717a', width: 1.5, dash: '5,3' },
    { key: 'COLD', stroke: '#d4d4d8', width: 1.5, dash: '2,4' },
  ].filter(s => !hidden[s.key]);

  const maxVal = Math.max(...trend.flatMap(d => series.map(s => d[s.key] || 0)), 1);
  const pts = key => trend.map((d, i) => ({
    x: (i / (trend.length - 1)) * W,
    y: H - ((d[key] || 0) / maxVal) * (H - 12) - 6,
  }));
  const pathD = ps => ps.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const labelIdxs = trend.length <= 6
    ? trend.map((_, i) => i)
    : [0,1,2,3,4].map(i => Math.round(i * (trend.length - 1) / 4));

  return (
    <div className="border-2 border-black p-6">
      <div className="flex gap-3 mb-4 flex-wrap">
        {[{ key:'HOT',stroke:'#000',dash:'solid'},{ key:'WARM',stroke:'#71717a',dash:'dashed'},{ key:'COLD',stroke:'#d4d4d8',dash:'dotted'}].map(({key,stroke,dash}) => (
          <button key={key} onClick={() => toggle(key)}
            className={clsx('flex items-center gap-1.5 px-2 py-1 border-2 transition-all text-[7px] font-black uppercase tracking-[0.1em]',
              hidden[key] ? 'border-zinc-200 text-zinc-300' : 'border-black text-black')}>
            <svg width="16" height="5">
              <line x1="0" y1="2.5" x2="16" y2="2.5" stroke={hidden[key] ? '#d4d4d8' : stroke} strokeWidth="2"
                strokeDasharray={dash==='dashed'?'5,2':dash==='dotted'?'2,3':undefined} />
            </svg>
            {key}
          </button>
        ))}
        <span className="text-[7px] font-bold text-zinc-300 uppercase self-center">Toggle series</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-28" preserveAspectRatio="none">
        {[25,50,75].map(p => {
          const y = H - (p/100)*(H-12) - 6;
          return <line key={p} x1="0" y1={y} x2={W} y2={y} stroke="#f4f4f5" strokeWidth="0.8" />;
        })}
        {series.map(s => (
          <path key={s.key} d={pathD(pts(s.key))} fill="none"
            stroke={s.stroke} strokeWidth={s.width} strokeLinecap="round" strokeDasharray={s.dash} />
        ))}
      </svg>
      <div className="flex justify-between mt-1.5">
        {labelIdxs.map(i => (
          <span key={i} className="text-[7px] font-bold text-zinc-400 uppercase">{trend[i]?.date?.slice(5) || ''}</span>
        ))}
      </div>
    </div>
  );
}

// ─── Failing Params ───────────────────────────────────────────────────────────

function FailingParams({ params }) {
  if (!params?.length) return <EmptyState msg="No failing parameters" />;
  return (
    <div className="space-y-4">
      {params.map((p, i) => (
        <div key={i}
          onClick={() => document.getElementById('calls-section')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
          className="group cursor-pointer hover:bg-zinc-50 p-2 -mx-2 transition-colors">
          <div className="flex justify-between items-baseline mb-1">
            <span className="text-[9px] font-black uppercase tracking-[0.1em] text-black group-hover:underline">
              {p.parameter_name || p.parameter_id}
            </span>
            <div className="flex items-center gap-3">
              {p.fatal_errors > 0 && (
                <span className="text-[7px] font-black uppercase bg-black text-white px-1.5 py-0.5">{p.fatal_errors} fatal</span>
              )}
              <span className="text-[9px] font-black text-black">{fmt(p.fail_rate_pct)}%</span>
            </div>
          </div>
          <Bar pct={p.fail_rate_pct} thick />
          <p className="text-[7px] font-bold text-zinc-400 uppercase mt-1">
            {p.occurrences} occurrences · {p.zero_score_count} zero scores · avg {fmt(p.avg_score_pct)}%
          </p>
        </div>
      ))}
    </div>
  );
}

// ─── Agents Grid ──────────────────────────────────────────────────────────────

function AgentsGrid({ agents }) {
  const { applyFilter, filters } = useDash();
  const [sortKey, setSortKey] = useState('avg_score');
  const [dir,     setDir]     = useState(-1);
  const [search,  setSearch]  = useState('');

  const sorted = useMemo(() => {
    let list = [...(agents || [])];
    if (search.trim()) {
      const q = search.toLowerCase();
      list = list.filter(a => a.agent_name?.toLowerCase().includes(q));
    }
    return list.sort((a, b) => dir * ((a[sortKey] ?? 0) - (b[sortKey] ?? 0)));
  }, [agents, sortKey, dir, search]);

  const toggleSort = k => { if (sortKey === k) setDir(d => -d); else { setSortKey(k); setDir(-1); } };

  const SortBtn = ({ k, label }) => (
    <button onClick={() => toggleSort(k)}
      className={clsx('text-[8px] font-black uppercase tracking-[0.12em] px-2 py-1.5 border-2 transition-all flex items-center gap-1',
        sortKey === k ? 'bg-black text-white border-black' : 'border-black/20 hover:border-black text-black')}>
      {label} <SortIcon active={sortKey === k} dir={dir} />
    </button>
  );

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-5">
        <div className="relative">
          <Search size={11} strokeWidth={2.5} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400" />
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search agents…"
            className="pl-7 pr-3 py-1.5 border-2 border-black text-[9px] font-black bg-white w-44 placeholder:text-zinc-300 placeholder:normal-case placeholder:font-normal" />
        </div>
        <SortBtn k="avg_score"            label="Score" />
        <SortBtn k="call_count"           label="Calls" />
        <SortBtn k="failure_count"        label="Failures" />
        <SortBtn k="fatal_error_count"    label="Fatal" />
        <SortBtn k="avg_duration_seconds" label="Duration" />
        {filters.agent_id && (
          <button onClick={() => applyFilter('agent_id', undefined)}
            className="text-[8px] font-black uppercase border-2 border-black px-2 py-1.5 flex items-center gap-1 bg-black text-white">
            <X size={9} strokeWidth={3} /> Clear agent
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 border-l-2 border-t-2 border-black">
        {sorted.map(a => {
          const isActive = filters.agent_id === a.agent_id;
          return (
            <div key={a.agent_id}
              onClick={() => applyFilter('agent_id', isActive ? undefined : a.agent_id)}
              className={clsx('border-r-2 border-b-2 border-black p-5 cursor-pointer transition-all duration-150 select-none',
                isActive ? 'bg-zinc-100 ring-inset ring-2 ring-black' : 'bg-white hover:bg-zinc-50')}>
              <div className="flex items-start justify-between mb-3">
                <div className="flex items-center gap-3">
                  <div className="w-9 h-9 bg-black flex items-center justify-center shrink-0">
                    <span className="text-white font-black text-xs">{(a.agent_name || '?')[0].toUpperCase()}</span>
                  </div>
                  <div>
                    <p className="font-black text-sm text-black leading-tight">{a.agent_name}</p>
                    <p className="text-[7px] text-zinc-400 font-black uppercase tracking-wider">
                      {a.call_count} calls · {fmtDur(a.avg_duration_seconds)}
                    </p>
                  </div>
                </div>
                <div className="text-right shrink-0">
                  <span className="text-2xl font-black text-black leading-none">{fmt(a.avg_score)}</span>
                  <span className="text-[8px] text-zinc-400 font-black">%</span>
                </div>
              </div>

              <div className="flex gap-1 mb-3 flex-wrap">
                {Object.entries(a.leads || {}).filter(([, v]) => v > 0).map(([l, v]) => (
                  <span key={l} className={clsx('text-[6px] font-black uppercase tracking-[0.1em] px-1.5 py-0.5', leadStyle(l).pill)}>
                    {l} {v}
                  </span>
                ))}
              </div>

              <div className="space-y-1.5 mb-3">
                {Object.entries(a.skill_summary || {}).slice(0, 4).map(([skill, s]) => (
                  <div key={skill} className="flex items-center gap-2">
                    <span className="text-[6px] font-black uppercase w-16 text-zinc-400 truncate">{skill.replace('_', ' ')}</span>
                    <div className="flex gap-px flex-1">
                      {['good','needs_improvement','poor'].map(r => (
                        <div key={r} className={clsx('h-1.5 flex-1', s.dominant === r ? 'bg-black' : 'bg-zinc-100')} title={r} />
                      ))}
                    </div>
                    <span className="text-[6px] font-black uppercase text-zinc-400 w-7 text-right">{s.dominant?.slice(0, 4)}</span>
                  </div>
                ))}
              </div>

              <div className="flex items-center justify-between pt-3 border-t border-zinc-100">
                <span className="text-[7px] font-bold text-zinc-400 uppercase">{a.failure_count} failures</span>
                {a.fatal_error_count > 0
                  ? <span className="text-[7px] font-black uppercase bg-black text-white px-2 py-0.5 flex items-center gap-1">
                      <ShieldAlert size={8} /> {a.fatal_error_count} fatal
                    </span>
                  : <span className="text-[7px] font-bold text-zinc-300 uppercase">No fatal</span>}
                <div className="flex gap-1">
                  {Object.entries(a.grades || {}).slice(0, 3).map(([g, v]) => (
                    <span key={g} className={clsx('text-[6px] font-black px-1 py-0.5', gradePill(g))}>{g}:{v}</span>
                  ))}
                </div>
              </div>

              {isActive && (
                <p className="text-[7px] font-black uppercase tracking-wider text-zinc-400 mt-2 pt-2 border-t border-zinc-200">
                  ✓ Dashboard filtered to this agent
                </p>
              )}
            </div>
          );
        })}
        {sorted.length === 0 && (
          <div className="border-r-2 border-b-2 border-black col-span-full py-12 text-center">
            <p className="text-[9px] font-black uppercase tracking-wider text-zinc-300">No agents match search</p>
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Calls Table ─────────────────────────────────────────────────────────────

function CallsTable({ calls, total, page, totalPages, onPageChange }) {
  const { applyFilter } = useDash();
  const [sortCol, setSortCol] = useState('date');
  const [sortDir, setSortDir] = useState(-1);
  const [search,  setSearch]  = useState('');
  const [selected, setSelected] = useState(null);

  const toggleSort = col => { if (sortCol === col) setSortDir(d => -d); else { setSortCol(col); setSortDir(-1); } };

  const sorted = useMemo(() => {
    let list = [...(calls || [])];
    if (search.trim()) {
      const q = search.toLowerCase();
      list = list.filter(c =>
        c.agent_name?.toLowerCase().includes(q) ||
        c.lead_classification?.toLowerCase().includes(q) ||
        c.overall_grade?.toLowerCase().includes(q) ||
        c.dominant_emotion?.toLowerCase().includes(q)
      );
    }
    return list.sort((a, b) => {
      const av = a[sortCol] ?? '', bv = b[sortCol] ?? '';
      if (typeof av === 'number') return sortDir * (av - bv);
      return sortDir * String(av).localeCompare(String(bv));
    });
  }, [calls, sortCol, sortDir, search]);

  const Th = ({ col, label }) => (
    <th className="px-3 py-2.5 text-left cursor-pointer select-none" onClick={() => toggleSort(col)}>
      <div className="flex items-center gap-1 text-[7px] font-black uppercase tracking-[0.2em] hover:text-zinc-300 transition-colors">
        {label} <SortIcon active={sortCol === col} dir={sortDir} />
      </div>
    </th>
  );

  if (!calls?.length) return <EmptyState msg="No calls match current filters" icon={PhoneCall} />;

  return (
    <>
      {selected && <CallDetailModal call={selected} onClose={() => setSelected(null)} />}

      <div className="flex items-center gap-3 mb-4">
        <div className="relative">
          <Search size={11} strokeWidth={2.5} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400" />
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search calls…"
            className="pl-7 pr-3 py-1.5 border-2 border-black text-[9px] font-black bg-white w-52 placeholder:text-zinc-300 placeholder:normal-case placeholder:font-normal" />
        </div>
        {search && <span className="text-[8px] font-bold text-zinc-400 uppercase">{sorted.length} result{sorted.length !== 1 ? 's' : ''}</span>}
      </div>

      <div className="border-2 border-black overflow-x-auto">
        <table className="w-full text-left border-collapse" style={{ tableLayout: 'fixed', minWidth: 960 }}>
          <colgroup>
            <col style={{width:'14%'}}/><col style={{width:'9%'}}/><col style={{width:'8%'}}/>
            <col style={{width:'6%'}}/><col style={{width:'8%'}}/><col style={{width:'7%'}}/>
            <col style={{width:'6%'}}/><col style={{width:'6%'}}/><col style={{width:'10%'}}/>
            <col style={{width:'26%'}}/>
          </colgroup>
          <thead>
            <tr className="bg-black text-white border-b-2 border-black">
              <Th col="agent_name"          label="Agent" />
              <Th col="date"                label="Date" />
              <Th col="overall_score"       label="Score" />
              <Th col="overall_grade"       label="Grade" />
              <Th col="lead_classification" label="Lead" />
              <Th col="duration_seconds"    label="Duration" />
              <Th col="failure_count"       label="Fails" />
              <th className="px-3 py-2.5 text-[7px] font-black uppercase tracking-[0.2em]">Fatal</th>
              <Th col="dominant_emotion"    label="Emotion" />
              <th className="px-3 py-2.5 text-[7px] font-black uppercase tracking-[0.2em]">Actions</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((c, i) => (
              <tr key={c.call_id}
                onClick={() => setSelected(c)}
                className={clsx('border-b border-zinc-100 transition-colors cursor-pointer',
                  i % 2 === 0 ? 'bg-white' : 'bg-zinc-50/40', 'hover:bg-zinc-100')}>
                <td className="px-3 py-2.5 text-[9px] font-black text-black truncate">{c.agent_name}</td>
                <td className="px-3 py-2.5 text-[9px] font-bold text-zinc-500">{c.date}</td>
                <td className="px-3 py-2.5 text-[9px] font-black text-black">{c.overall_score != null ? fmt(c.overall_score) + '%' : '—'}</td>
                <td className="px-3 py-2.5">
                  {c.overall_grade && <span className={clsx('text-[7px] font-black px-1.5 py-0.5', gradePill(c.overall_grade))}>{c.overall_grade}</span>}
                </td>
                <td className="px-3 py-2.5">
                  {c.lead_classification && <span className={clsx('text-[6px] font-black uppercase px-1.5 py-0.5', leadStyle(c.lead_classification).pill)}>{c.lead_classification}</span>}
                </td>
                <td className="px-3 py-2.5 text-[9px] font-bold text-zinc-500">{fmtDur(c.duration_seconds)}</td>
                <td className="px-3 py-2.5 text-[9px] font-black text-black">{c.failure_count ?? 0}</td>
                <td className="px-3 py-2.5">
                  {c.fatal_error && <span className="text-[6px] font-black uppercase bg-black text-white px-1.5 py-0.5 flex items-center gap-0.5 w-fit"><ShieldAlert size={8}/>!</span>}
                </td>
                <td className="px-3 py-2.5 text-[8px] font-bold text-zinc-500 capitalize truncate">{c.dominant_emotion || '—'}</td>
                <td className="px-3 py-2.5" onClick={e => e.stopPropagation()}>
                  <div className="flex gap-1">
                    <button onClick={() => setSelected(c)}
                      className="text-[7px] font-black uppercase border border-black px-2 py-1 hover:bg-black hover:text-white transition-all flex items-center gap-0.5">
                      <Eye size={9}/> View
                    </button>
                    <button onClick={() => applyFilter('agent_id', c.agent_id)}
                      className="text-[7px] font-black uppercase border border-black/30 px-2 py-1 hover:border-black transition-all flex items-center gap-0.5">
                      <Users size={9}/> Agent
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between mt-3">
        <span className="text-[8px] font-bold text-zinc-400 uppercase tracking-wider">
          {sorted.length} shown · {total} total · Page {page}/{totalPages}
        </span>
        <div className="flex gap-1">
          <button disabled={page <= 1} onClick={() => onPageChange(page - 1)}
            className="text-[8px] font-black uppercase border-2 border-black px-3 py-1.5 hover:bg-black hover:text-white transition-all disabled:opacity-30 disabled:cursor-not-allowed">
            ← Prev
          </button>
          <button disabled={page >= totalPages} onClick={() => onPageChange(page + 1)}
            className="text-[8px] font-black uppercase border-2 border-black px-3 py-1.5 hover:bg-black hover:text-white transition-all disabled:opacity-30 disabled:cursor-not-allowed">
            Next →
          </button>
        </div>
      </div>
    </>
  );
}

// ─── Fatal Errors ─────────────────────────────────────────────────────────────

const SUBTYPE_LABELS = {
  wrong_project_name: 'Project Name',
  wrong_pricing:      'Pricing',
  wrong_plot_size:    'Plot Size',
  wrong_approval:     'Approval',
  wrong_location:     'Location',
};

const SUBTYPE_COLORS = {
  wrong_pricing:      'bg-black text-white',
  wrong_plot_size:    'bg-zinc-700 text-white',
  wrong_project_name: 'bg-zinc-500 text-white',
  wrong_approval:     'bg-zinc-300 text-black',
  wrong_location:     'bg-zinc-200 text-black',
};

// Single fatal error row — collapsible validation notes
function FatalRow({ e, index }) {
  const { applyFilter } = useDash();
  const [open, setOpen] = useState(false);
  const active = Object.entries(e.fatal_subtypes || {}).filter(([, v]) => v > 0);

  return (
    <div className={clsx('border-b border-zinc-100 last:border-0', index % 2 === 0 ? 'bg-white' : 'bg-zinc-50/30')}>
      <div className="flex items-center justify-between gap-3 px-4 py-3">
        <div className="flex items-center gap-3 min-w-0">
          <ShieldAlert size={13} strokeWidth={2.5} className="text-black shrink-0" />
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-[8px] font-bold text-zinc-400 uppercase tracking-wider">{e.date}</span>
              {active.map(([k]) => (
                <span key={k} className={clsx(
                  'text-[6px] font-black uppercase px-1.5 py-0.5 shrink-0',
                  SUBTYPE_COLORS[k] || 'bg-zinc-100 text-zinc-700'
                )}>
                  {SUBTYPE_LABELS[k] || k}
                </span>
              ))}
            </div>
            {e.validation_notes && (
              <p className={clsx(
                'text-[8px] font-medium text-zinc-500 leading-[1.5] overflow-hidden transition-all duration-200',
                open ? 'mt-1.5 max-h-40' : 'max-h-0'
              )}>
                {e.validation_notes}
              </p>
            )}
          </div>
        </div>
        <button
          onClick={() => setOpen(o => !o)}
          className="shrink-0 text-zinc-300 hover:text-black transition-colors"
          title={open ? 'Hide notes' : 'Show validation notes'}
        >
          {open ? <ChevronUp size={12} strokeWidth={2.5} /> : <ChevronDown size={12} strokeWidth={2.5} />}
        </button>
      </div>
    </div>
  );
}

function FatalErrors({ errors, overview }) {
  const { applyFilter, filters } = useDash();
  const [search,   setSearch]   = useState('');
  const [view,     setView]     = useState('grouped'); // 'grouped' | 'flat'
  const [sortBy,   setSortBy]   = useState('count');   // 'count' | 'name' | 'date'
  const [expanded, setExpanded] = useState({});        // agentName → bool

  // ── Derived ──────────────────────────────────────────────────────────────
  const filtered = useMemo(() => {
    if (!errors?.length) return [];
    if (!search.trim()) return errors;
    const q = search.toLowerCase();
    return errors.filter(e =>
      e.agent_name?.toLowerCase().includes(q) ||
      e.validation_notes?.toLowerCase().includes(q) ||
      e.date?.includes(q) ||
      Object.entries(e.fatal_subtypes || {})
        .filter(([, v]) => v > 0)
        .some(([k]) => SUBTYPE_LABELS[k]?.toLowerCase().includes(q))
    );
  }, [errors, search]);

  // Subtype totals across ALL (unfiltered) errors for the summary bar
  const subtypeTotals = useMemo(() => {
    const t = {};
    (errors || []).forEach(e => {
      Object.entries(e.fatal_subtypes || {}).forEach(([k, v]) => {
        if (v > 0) t[k] = (t[k] || 0) + v;
      });
    });
    return t;
  }, [errors]);

  // Group by agent
  const grouped = useMemo(() => {
    const map = {};
    filtered.forEach(e => {
      const key = e.agent_name || 'Unknown';
      if (!map[key]) map[key] = { agent_name: key, agent_id: e.agent_id, errors: [] };
      map[key].errors.push(e);
    });
    const arr = Object.values(map);
    if (sortBy === 'count') arr.sort((a, b) => b.errors.length - a.errors.length);
    else if (sortBy === 'name') arr.sort((a, b) => a.agent_name.localeCompare(b.agent_name));
    else if (sortBy === 'date') arr.sort((a, b) =>
      (b.errors[0]?.date || '').localeCompare(a.errors[0]?.date || '')
    );
    return arr;
  }, [filtered, sortBy]);

  const toggleAgent = name => setExpanded(p => ({ ...p, [name]: !p[name] }));
  const expandAll   = () => setExpanded(Object.fromEntries(grouped.map(g => [g.agent_name, true])));
  const collapseAll = () => setExpanded({});

  if (!errors?.length) return (
    <div className="border-2 border-black p-12 text-center">
      <CheckCircle size={24} className="text-zinc-200 mx-auto mb-3" strokeWidth={1.5} />
      <p className="text-[9px] font-black uppercase tracking-widest text-zinc-300">No fatal errors recorded</p>
    </div>
  );

  const totalSubtypes = Object.values(subtypeTotals).reduce((a, b) => a + b, 0) || 1;

  return (
    <div className="space-y-4">
      {/* ── Summary bar ── */}
      <div className="border-2 border-black p-4">
        <p className="text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-3">
          Error type breakdown · {errors.length} total errors
        </p>
        <div className="flex gap-px h-3 w-full overflow-hidden mb-3">
          {Object.entries(subtypeTotals)
            .sort(([, a], [, b]) => b - a)
            .map(([k, v]) => (
              <div key={k}
                title={`${SUBTYPE_LABELS[k]}: ${v}`}
                className={clsx('h-full transition-all', SUBTYPE_COLORS[k] || 'bg-zinc-300')}
                style={{ width: `${(v / totalSubtypes) * 100}%` }}
              />
            ))}
        </div>
        <div className="flex flex-wrap gap-3">
          {Object.entries(subtypeTotals)
            .sort(([, a], [, b]) => b - a)
            .map(([k, v]) => (
              <div key={k} className="flex items-center gap-1.5">
                <div className={clsx('w-2 h-2 shrink-0', SUBTYPE_COLORS[k] || 'bg-zinc-300')} />
                <span className="text-[7px] font-black uppercase text-black">{SUBTYPE_LABELS[k]}</span>
                <span className="text-[7px] font-bold text-zinc-400">{v}</span>
              </div>
            ))}
        </div>
      </div>

      {/* ── Toolbar ── */}
      <div className="flex flex-wrap items-center gap-3">
        {/* Search */}
        <div className="relative">
          <Search size={11} strokeWidth={2.5} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400" />
          <input
            value={search} onChange={e => setSearch(e.target.value)}
            placeholder="Search agent, error type, date…"
            className="pl-7 pr-3 py-1.5 border-2 border-black text-[9px] font-black bg-white w-56 placeholder:text-zinc-300 placeholder:normal-case placeholder:font-normal"
          />
          {search && (
            <button onClick={() => setSearch('')} className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-300 hover:text-black">
              <X size={10} strokeWidth={3} />
            </button>
          )}
        </div>

        {/* View toggle */}
        <div className="flex border-2 border-black">
          {[['grouped', 'Grouped'], ['flat', 'Flat']].map(([v, l]) => (
            <button key={v} onClick={() => setView(v)}
              className={clsx('text-[8px] font-black uppercase tracking-[0.12em] px-3 py-1.5 transition-all',
                view === v ? 'bg-black text-white' : 'bg-white text-black hover:bg-zinc-50')}>
              {l}
            </button>
          ))}
        </div>

        {/* Sort — only meaningful in grouped view */}
        {view === 'grouped' && (
          <div className="flex items-center gap-2">
            <span className="text-[7px] font-black uppercase text-zinc-400 tracking-wider">Sort:</span>
            <div className="flex border-2 border-black">
              {[['count', 'Most errors'], ['name', 'Name'], ['date', 'Latest']].map(([v, l]) => (
                <button key={v} onClick={() => setSortBy(v)}
                  className={clsx('text-[7px] font-black uppercase tracking-[0.1em] px-2.5 py-1.5 transition-all border-r border-black/10 last:border-0',
                    sortBy === v ? 'bg-black text-white' : 'bg-white text-black hover:bg-zinc-50')}>
                  {l}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Expand / collapse all — grouped only */}
        {view === 'grouped' && grouped.length > 1 && (
          <div className="flex gap-1 ml-auto">
            <button onClick={expandAll}
              className="text-[7px] font-black uppercase border border-black/20 px-2 py-1.5 hover:border-black transition-all">
              Expand all
            </button>
            <button onClick={collapseAll}
              className="text-[7px] font-black uppercase border border-black/20 px-2 py-1.5 hover:border-black transition-all">
              Collapse all
            </button>
          </div>
        )}

        {/* Result count */}
        {search && (
          <span className="text-[8px] font-bold text-zinc-400 uppercase">
            {filtered.length} of {errors.length} matching
          </span>
        )}
      </div>

      {/* ── GROUPED VIEW ── */}
      {view === 'grouped' && (
        <div className="space-y-2">
          {grouped.length === 0 && (
            <div className="border-2 border-black p-8 text-center">
              <p className="text-[9px] font-black uppercase text-zinc-300 tracking-wider">No results match search</p>
            </div>
          )}
          {grouped.map(g => {
            const isOpen     = !!expanded[g.agent_name];
            const isFiltered = filters.agent_id === g.agent_id;
            // Subtype counts for this agent
            const agentSubtypes = {};
            g.errors.forEach(e => {
              Object.entries(e.fatal_subtypes || {}).forEach(([k, v]) => {
                if (v > 0) agentSubtypes[k] = (agentSubtypes[k] || 0) + v;
              });
            });

            return (
              <div key={g.agent_name}
                className={clsx('border-2 transition-all duration-150',
                  isFiltered ? 'border-black' : 'border-black/30 hover:border-black')}>
                {/* Agent header row */}
                <div className="flex items-center justify-between px-4 py-3 cursor-pointer"
                  onClick={() => toggleAgent(g.agent_name)}>
                  <div className="flex items-center gap-3">
                    {/* Avatar */}
                    <div className={clsx('w-8 h-8 flex items-center justify-center shrink-0 text-white font-black text-xs',
                      isFiltered ? 'bg-black' : 'bg-zinc-700')}>
                      {(g.agent_name || '?')[0].toUpperCase()}
                    </div>
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <button
                          onClick={ev => { ev.stopPropagation(); applyFilter('agent_id', isFiltered ? undefined : g.agent_id); }}
                          className="text-sm font-black text-black hover:underline leading-tight">
                          {g.agent_name}
                        </button>
                        <span className="text-[7px] font-black bg-black text-white px-2 py-0.5">
                          {g.errors.length} error{g.errors.length > 1 ? 's' : ''}
                        </span>
                        {isFiltered && (
                          <span className="text-[6px] font-black uppercase border-2 border-black px-1.5 py-0.5">
                            ✓ Filtering
                          </span>
                        )}
                      </div>
                      {/* Inline subtype pills */}
                      <div className="flex gap-1 mt-1 flex-wrap">
                        {Object.entries(agentSubtypes).map(([k, v]) => (
                          <span key={k} className={clsx(
                            'text-[6px] font-black uppercase px-1.5 py-0.5',
                            SUBTYPE_COLORS[k] || 'bg-zinc-200 text-black'
                          )}>
                            {SUBTYPE_LABELS[k]} ×{v}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="text-[7px] font-bold text-zinc-400 uppercase hidden sm:block">
                      {g.errors[g.errors.length - 1]?.date} – {g.errors[0]?.date}
                    </span>
                    {isOpen
                      ? <ChevronUp size={14} strokeWidth={2.5} />
                      : <ChevronDown size={14} strokeWidth={2.5} />}
                  </div>
                </div>

                {/* Expanded rows */}
                {isOpen && (
                  <div className="border-t-2 border-black/10">
                    {g.errors.map((e, i) => (
                      <FatalRow key={i} e={e} index={i} />
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* ── FLAT VIEW ── */}
      {view === 'flat' && (
        <div className="border-2 border-black">
          {/* Table header */}
          <div className="grid grid-cols-[2fr_1fr_1fr_2fr_auto] bg-black text-white">
            {['Agent','Date','Types','Notes',''].map(h => (
              <div key={h} className="px-3 py-2 text-[7px] font-black uppercase tracking-[0.2em]">{h}</div>
            ))}
          </div>
          {filtered.length === 0 && (
            <div className="p-8 text-center">
              <p className="text-[9px] font-black uppercase text-zinc-300">No results match search</p>
            </div>
          )}
          {filtered.map((e, i) => {
            const active = Object.entries(e.fatal_subtypes || {}).filter(([, v]) => v > 0);
            const isFiltered = filters.agent_id === e.agent_id;
            return (
              <div key={i}
                className={clsx('grid grid-cols-[2fr_1fr_1fr_2fr_auto] border-b border-zinc-100 last:border-0 items-start',
                  i % 2 === 0 ? 'bg-white' : 'bg-zinc-50/40',
                  'hover:bg-zinc-100 transition-colors')}>
                <div className="px-3 py-2.5">
                  <button onClick={() => applyFilter('agent_id', isFiltered ? undefined : e.agent_id)}
                    className={clsx('text-[9px] font-black text-black hover:underline text-left',
                      isFiltered && 'underline')}>
                    {e.agent_name}
                  </button>
                </div>
                <div className="px-3 py-2.5 text-[8px] font-bold text-zinc-500">{e.date}</div>
                <div className="px-3 py-2.5 flex flex-wrap gap-1">
                  {active.map(([k]) => (
                    <span key={k} className={clsx(
                      'text-[6px] font-black uppercase px-1.5 py-0.5',
                      SUBTYPE_COLORS[k] || 'bg-zinc-200 text-black'
                    )}>
                      {SUBTYPE_LABELS[k]}
                    </span>
                  ))}
                </div>
                <div className="px-3 py-2.5 text-[8px] font-medium text-zinc-500 leading-[1.5] line-clamp-2">
                  {e.validation_notes || '—'}
                </div>
                <div className="px-3 py-2.5" />
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ─── Engagement Section ───────────────────────────────────────────────────────

function EngagementSection({ engagementByCall }) {
  const [expanded, setExpanded] = useState(null);
  const entries = Object.entries(engagementByCall || {});
  if (!entries.length) return <EmptyState msg="Engagement analysis not yet available" icon={BarChart3} />;

  return (
    <div className="space-y-1.5">
      {entries.slice(0, 20).map(([callId, analysis]) => {
        const drops    = analysis.drop_moments || [];
        const isOpen   = expanded === callId;
        const highCount = drops.filter(d => d.severity === 'high').length;
        return (
          <div key={callId} className="border-2 border-black">
            <button onClick={() => setExpanded(isOpen ? null : callId)}
              className="w-full flex items-center justify-between px-4 py-3 hover:bg-zinc-50 transition-colors">
              <div className="flex items-center gap-3 flex-wrap">
                <span className="text-[8px] font-black text-black uppercase">{callId.slice(0, 8)}…</span>
                {drops.length > 0 && <span className="text-[7px] font-black bg-black text-white px-1.5 py-0.5">{drops.length} drop{drops.length > 1 ? 's' : ''}</span>}
                {highCount > 0 && <span className="text-[7px] font-black border-2 border-black px-1.5 py-0.5">{highCount} high</span>}
                <span className="text-[7px] font-bold text-zinc-400 uppercase hidden sm:inline">
                  Peak: {analysis.peak_disengagement_stage || 'none'} · {analysis.recovery_noted ? '✓ recovered' : 'no recovery'}
                </span>
              </div>
              {isOpen ? <ChevronUp size={12} strokeWidth={2.5} /> : <ChevronDown size={12} strokeWidth={2.5} />}
            </button>

            {isOpen && (
              <div className="border-t-2 border-black p-4 bg-zinc-50/40 space-y-3">
                {analysis.overall_engagement_summary && (
                  <p className="text-[9px] font-medium text-zinc-600 leading-[1.6] mb-4">{analysis.overall_engagement_summary}</p>
                )}
                {drops.map((d, di) => (
                  <div key={di} className={clsx('border-l-2 pl-3 py-1',
                    d.severity === 'high' ? 'border-black' : d.severity === 'medium' ? 'border-zinc-500' : 'border-zinc-300')}>
                    <div className="flex items-center gap-2 mb-1 flex-wrap">
                      <span className={clsx('text-[7px] font-black uppercase px-1.5 py-0.5',
                        d.severity === 'high' ? 'bg-black text-white' : d.severity === 'medium' ? 'bg-zinc-600 text-white' : 'bg-zinc-200 text-zinc-700')}>
                        {d.severity}
                      </span>
                      <span className="text-[7px] font-bold text-zinc-400 uppercase">{d.stage}</span>
                      {d.timestamp != null && (
                        <span className="text-[7px] font-bold text-zinc-400">
                          {Math.floor((d.timestamp || 0) / 60)}:{String(Math.floor((d.timestamp || 0) % 60)).padStart(2, '0')}s
                        </span>
                      )}
                      {d.emotion_shift && <span className="text-[7px] text-zinc-400 italic">{d.emotion_shift}</span>}
                    </div>
                    {d.trigger_text && <p className="text-[8px] font-black text-black italic mb-0.5">"{d.trigger_text}"</p>}
                    <p className="text-[8px] font-medium text-zinc-500 leading-[1.4]">{d.reason}</p>
                  </div>
                ))}
                {drops.length === 0 && <p className="text-[8px] font-bold text-zinc-400 uppercase">No drop moments identified</p>}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ─── Filter Sidebar ───────────────────────────────────────────────────────────

function FilterPanel({ open, onToggle }) {
  const { filters, applyFilter, resetFilters, data } = useDash();
  const fo = data?.filter_options || {};
  const activeCount = Object.values(filters).filter(v => v != null && v !== '').length;
  const set = (key, val) => applyFilter(key, val || undefined);

  return (
    <aside className={clsx('border-r-2 border-black bg-white transition-all duration-300 flex flex-col shrink-0',
      open ? 'w-60' : 'w-12')}>
      <button onClick={onToggle}
        className="flex items-center gap-2 px-3 py-3.5 border-b-2 border-black w-full hover:bg-zinc-50 transition-colors">
        <SlidersHorizontal size={14} strokeWidth={2.5} className="shrink-0 text-black" />
        {open && (
          <>
            <span className="text-[9px] font-black uppercase tracking-[0.2em] text-black flex-1 text-left">Filters</span>
            {activeCount > 0 && <span className="text-[7px] font-black bg-black text-white px-1.5 py-0.5 shrink-0">{activeCount}</span>}
          </>
        )}
      </button>

      {open && (
        <div className="flex-1 overflow-y-auto p-4 space-y-5">
          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">Agent</label>
            <select value={filters.agent_id || ''} onChange={e => set('agent_id', e.target.value)}
              className="w-full text-[8px] font-black border-2 border-black bg-white px-2 py-1.5">
              <option value="">All Agents</option>
              {(fo.agents || []).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </div>

          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">Grade</label>
            <div className="flex flex-wrap gap-1">
              {(fo.grades || ['A','B','C','D','F']).map(g => (
                <button key={g} onClick={() => set('grade', filters.grade === g ? '' : g)}
                  className={clsx('text-[8px] font-black px-2 py-1 border-2 transition-all',
                    filters.grade === g ? 'bg-black text-white border-black' : 'bg-white text-black border-black/20 hover:border-black')}>
                  {g}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">Lead</label>
            <div className="flex flex-wrap gap-1">
              {(fo.leads || ['HOT','WARM','COLD','UNKNOWN']).map(l => (
                <button key={l} onClick={() => set('lead', filters.lead === l ? '' : l)}
                  className={clsx('text-[7px] font-black px-1.5 py-1 border-2 transition-all',
                    filters.lead === l ? 'bg-black text-white border-black' : 'bg-white text-black border-black/20 hover:border-black')}>
                  {l}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">Date From</label>
            <input type="date" value={filters.date_from || ''} onChange={e => set('date_from', e.target.value)}
              className="w-full text-[8px] font-black border-2 border-black px-2 py-1.5 bg-white" />
          </div>
          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">Date To</label>
            <input type="date" value={filters.date_to || ''} onChange={e => set('date_to', e.target.value)}
              className="w-full text-[8px] font-black border-2 border-black px-2 py-1.5 bg-white" />
          </div>

          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">
              Min Score: {filters.min_score ?? 0}%
            </label>
            <input type="range" min="0" max="100" step="5"
              value={filters.min_score ?? 0}
              onChange={e => set('min_score', e.target.value === '0' ? '' : e.target.value)}
              className="w-full" />
          </div>
          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">
              Max Score: {filters.max_score ?? 100}%
            </label>
            <input type="range" min="0" max="100" step="5"
              value={filters.max_score ?? 100}
              onChange={e => set('max_score', e.target.value === '100' ? '' : e.target.value)}
              className="w-full" />
          </div>

          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">
              Trend Window: {filters.trend_days ?? 30}d
            </label>
            <input type="range" min="7" max="365" step="7"
              value={filters.trend_days ?? 30}
              onChange={e => set('trend_days', e.target.value === '30' ? '' : e.target.value)}
              className="w-full" />
          </div>

          <div>
            <label className="block text-[7px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1.5">Calls per page</label>
            <select value={filters.page_size || 50} onChange={e => set('page_size', e.target.value)}
              className="w-full text-[8px] font-black border-2 border-black bg-white px-2 py-1.5">
              {[20,50,100].map(n => <option key={n} value={n}>{n} rows</option>)}
            </select>
          </div>

          {activeCount > 0 && (
            <button onClick={resetFilters}
              className="w-full flex items-center justify-center gap-2 border-2 border-black px-3 py-2 text-[8px] font-black uppercase tracking-[0.15em] hover:bg-black hover:text-white transition-all">
              <X size={10} strokeWidth={3} /> Clear All ({activeCount})
            </button>
          )}
        </div>
      )}
    </aside>
  );
}

// ─── Skeleton ─────────────────────────────────────────────────────────────────

function Skeleton() {
  return (
    <div className="space-y-8 animate-pulse">
      <div className="grid grid-cols-8 border-l-2 border-t-2 border-black">
        {[...Array(8)].map((_, i) => <div key={i} className="border-r-2 border-b-2 border-black h-20 bg-zinc-50" />)}
      </div>
      <div className="grid grid-cols-3 gap-6">
        {[1,2,3].map(i => <div key={i} className="border-2 border-black h-44 bg-zinc-50" />)}
      </div>
      <div className="border-2 border-black h-40 bg-zinc-50" />
      <div className="grid grid-cols-3 gap-6">
        {[1,2,3].map(i => <div key={i} className="border-2 border-black h-52 bg-zinc-50" />)}
      </div>
      <div className="border-2 border-black h-64 bg-zinc-50" />
    </div>
  );
}

// ─── ROOT ────────────────────────────────────────────────────────────────────

export default function Dashboard() {
  const [data,        setData]        = useState(null);
  const [loading,     setLoading]     = useState(true);
  const [fetching,    setFetching]    = useState(false);
  const [error,       setError]       = useState(null);
  const [filters,     setFilters]     = useState({});
  const [page,        setPage]        = useState(1);
  const [filterOpen,  setFilterOpen]  = useState(true);
  const [highlight,   setHighlight]   = useState(null);
  const debounceRef = useRef(null);

  const buildUrl = useCallback((f, p) => {
    const params = new URLSearchParams();
    const merged = { page_size: 50, page: p || 1, ...f };
    Object.entries(merged).forEach(([k, v]) => { if (v != null && v !== '') params.set(k, v); });
    return `${API_BASE}/dashboard/central?${params}`;
  }, []);

  const fetchData = useCallback(async (f, p, soft = false) => {
    if (soft) setFetching(true); else setLoading(true);
    setError(null);
    try {
      const res = await fetch(buildUrl(f, p));
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
      setData(await res.json());
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
      setFetching(false);
    }
  }, [buildUrl]);

  useEffect(() => { fetchData({}, 1, false); }, []);

  const applyFilter = useCallback((key, value) => {
    setFilters(prev => {
      const next = { ...prev };
      if (value == null || value === '') delete next[key]; else next[key] = value;
      setPage(1);
      if (debounceRef.current) clearTimeout(debounceRef.current);
      debounceRef.current = setTimeout(() => fetchData(next, 1, true), DEBOUNCE_MS);
      return next;
    });
    setHighlight(null);
    setTimeout(() => setHighlight(key), 50);
    setTimeout(() => setHighlight(null), 1500);
  }, [fetchData]);

  const resetFilters = useCallback(() => {
    setFilters({});
    setPage(1);
    fetchData({}, 1, true);
  }, [fetchData]);

  const handlePageChange = useCallback((p) => {
    setPage(p);
    fetchData(filters, p, true);
    document.getElementById('calls-section')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [filters, fetchData]);

  const ctx = useMemo(() => ({
    data, filters, applyFilter, resetFilters, fetching
  }), [data, filters, applyFilter, resetFilters, fetching]);

  const ov = data?.overview || {};
  const activeFilterCount = Object.values(filters).filter(v => v != null && v !== '').length;

  if (!loading && error && !data) return (
    <div className="min-h-screen bg-white flex items-center justify-center">
      <div className="border-4 border-black p-12 text-center max-w-md">
        <AlertTriangle size={28} className="text-black mx-auto mb-4" strokeWidth={2} />
        <p className="font-black text-sm uppercase tracking-[0.15em] mb-2">Dashboard Unavailable</p>
        <p className="text-zinc-400 text-xs font-bold mb-2">{error}</p>
        <p className="text-zinc-300 text-[9px] font-bold mb-6 uppercase">Backend: {API_BASE}</p>
        <button onClick={() => fetchData({}, 1, false)}
          className="bg-black text-white px-6 py-3 font-black text-xs uppercase tracking-[0.2em] border-2 border-black hover:bg-white hover:text-black transition-all">
          Retry
        </button>
      </div>
    </div>
  );

  return (
    <DashCtx.Provider value={ctx}>
      <div className="min-h-screen bg-white font-sans flex flex-col">

        {/* ── TOP BAR ── */}
        <header className="sticky top-0 z-40 bg-white border-b-4 border-black">
          <div className="flex items-stretch h-12">
            <div className="flex items-center px-5 border-r-2 border-black gap-2 shrink-0">
              <p className="text-black font-black text-[11px] uppercase tracking-[0.2em] leading-none">apeXaudit</p>
              <span className="text-zinc-300 font-black">/</span>
              <p className="text-zinc-400 text-[9px] font-black uppercase tracking-[0.15em]">Dashboard</p>
            </div>

            {/* Active filter chips */}
            <div className="flex items-center gap-2 flex-1 px-4 overflow-x-auto min-w-0">
              {activeFilterCount === 0
                ? <span className="text-[8px] font-bold text-zinc-300 uppercase tracking-wider shrink-0">
                    Click any element to filter · All data shown
                  </span>
                : Object.entries(filters).filter(([, v]) => v != null && v !== '').map(([k, v]) => (
                    <Chip key={k} label={`${k.replace(/_/g, ' ')}: ${v}`} onRemove={() => applyFilter(k, undefined)} />
                  ))
              }
            </div>

            {/* Right controls */}
            <div className="flex items-center gap-3 px-4 border-l-2 border-black shrink-0">
              {data?.last_updated && (
                <span className="text-[7px] font-bold text-zinc-300 uppercase tracking-wider hidden xl:block">
                  {new Date(data.last_updated).toLocaleTimeString()}
                </span>
              )}
              {fetching && <RefreshCw size={12} strokeWidth={2.5} className="text-zinc-400 animate-spin" />}
              {activeFilterCount > 0 && (
                <button onClick={resetFilters}
                  className="text-[8px] font-black uppercase border-2 border-black px-3 py-1.5 hover:bg-black hover:text-white transition-all flex items-center gap-1">
                  <X size={10} strokeWidth={3} /> Reset ({activeFilterCount})
                </button>
              )}
              <button onClick={() => fetchData(filters, page, true)} disabled={fetching}
                className="flex items-center gap-1.5 border-2 border-black px-3 py-1.5 text-[8px] font-black uppercase tracking-[0.12em] hover:bg-black hover:text-white transition-all disabled:opacity-30">
                <RefreshCw size={10} strokeWidth={2.5} /> Refresh
              </button>
            </div>
          </div>
        </header>

        {/* ── BODY ── */}
        <div className="flex flex-1 overflow-hidden" style={{ height: 'calc(100vh - 48px)' }}>
          <FilterPanel open={filterOpen} onToggle={() => setFilterOpen(o => !o)} />

          <main className="flex-1 overflow-y-auto">
            <div className="max-w-[1400px] mx-auto px-6 py-8 space-y-12">
              {loading ? <Skeleton /> : (
                <>
                  <Section id="kpi-section" title="Overview KPIs" highlight={highlight === 'lead' || highlight === 'grade'}>
                    <KpiStrip ov={ov} />
                  </Section>

                  <Section id="dist-section" title="Classification · Grades · Engagement" highlight={highlight === 'lead' || highlight === 'grade'}>
                    <DistributionRow
                      leadTotals={ov.lead_totals || {}}
                      gradeDistribution={ov.grade_distribution || {}}
                      stageFailures={data?.stage_failures || {}}
                    />
                  </Section>

                  <Section id="trend-section" title={`Lead Trend · ${filters.trend_days || 30} Days`}>
                    <LeadTrendChart trend={data?.lead_trend} />
                  </Section>

                  <Section id="agents-section" title={`Agent Performance · ${data?.agents?.length || 0} Agents`} highlight={highlight === 'agent_id'}>
                    <AgentsGrid agents={data?.agents} />
                  </Section>

                  <Section id="params-section" title="Top Failing Rubric Parameters">
                    <div className="border-2 border-black p-6">
                      <FailingParams params={data?.failing_params} />
                    </div>
                  </Section>

                  <Section id="fatal-section"
                    title={`Fatal Errors · ${data?.fatal_errors?.length || 0} Records`}
                    action={<span className="text-[8px] font-black text-zinc-400 uppercase">Rate: {fmtPct(ov.fatal_error_rate_pct)}</span>}>
                    <FatalErrors errors={data?.fatal_errors} overview={ov} />
                  </Section>

                  <Section id="calls-section"
                    title={`Calls · ${data?.total_calls_returned || 0} Total`}
                    action={<span className="text-[8px] font-bold text-zinc-400 uppercase">Page {data?.page || 1} / {data?.total_pages || 1}</span>}>
                    <CallsTable
                      calls={data?.calls}
                      total={data?.total_calls_returned}
                      page={data?.page || 1}
                      totalPages={data?.total_pages || 1}
                      onPageChange={handlePageChange}
                    />
                  </Section>

                  <Section id="engagement-section" title="Engagement Drop Analysis">
                    <EngagementSection engagementByCall={data?.engagement_by_call} />
                  </Section>
                </>
              )}
            </div>
          </main>
        </div>
      </div>
    </DashCtx.Provider>
  );
}