import React, { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import {
  RefreshCw, BarChart3, Users, Activity, X, Menu,
  PhoneCall, Star, Flame, ShieldAlert, Clock, AlertTriangle,
  CheckCircle, ChevronDown, ArrowLeft, TrendingUp, TrendingDown,
  Minus, ChevronRight, AlertCircle, Lightbulb, FileText,
  Target, Award, Zap, Info
} from 'lucide-react';

const API_BASE    = process.env.REACT_APP_API_URL || 'http://localhost:8000';
const DEBOUNCE_MS = 500;

// ── Utils ─────────────────────────────────────────────────────────────────────
const clsx   = (...a) => a.filter(Boolean).join(' ');
const fmt    = (n, d = 1) => n == null ? '—' : Number(n).toFixed(d).replace(/\.0$/, '');
const fmtPct = n => n == null ? '—' : fmt(n) + '%';
const fmtDur = s => {
  if (s == null) return '—';
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
};

const ALL_GRADES = ['A','B','C','D','F'];
const ALL_LEADS  = ['HOT','WARM','COLD','UNKNOWN'];
const GRADE_PILL = {
  A: 'bg-black text-white',
  B: 'bg-zinc-700 text-white',
  C: 'bg-zinc-400 text-white',
  D: 'bg-zinc-200 text-zinc-800',
  F: 'border-2 border-black text-black bg-white'
};
const LEAD_PILL = {
  HOT:     'bg-black text-white',
  WARM:    'bg-zinc-600 text-white',
  COLD:    'bg-zinc-200 text-zinc-800',
  UNKNOWN: 'bg-zinc-100 text-zinc-500'
};

// Score color — only used for avg_score in agent detail per spec
const scoreColor = s => {
  if (s == null) return 'text-black';
  if (s >= 70)   return 'text-emerald-600';
  if (s >= 45)   return 'text-amber-500';
  return 'text-red-600';
};

// ── Tiny SVG sparkline ────────────────────────────────────────────────────────
function Sparkline({ values = [], width = 120, height = 32, color = '#000' }) {
  if (!values || values.length < 2) return <span className="text-[7px] text-zinc-300 uppercase font-black">No data</span>;
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const range = max - min || 1;
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * width;
    const y = height - ((v - min) / range) * height;
    return `${x},${y}`;
  }).join(' ');
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

// ── Mini bar chart ────────────────────────────────────────────────────────────
function MiniBar({ label, value, max, color = 'bg-black' }) {
  const pct = max > 0 ? Math.min((value / max) * 100, 100) : 0;
  return (
    <div className="flex items-center gap-2">
      <span className="text-[7px] font-black uppercase text-zinc-500 w-6 shrink-0">{label}</span>
      <div className="flex-1 bg-zinc-100 h-2">
        <div className={clsx('h-full transition-all duration-700', color)} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-[8px] font-black w-6 text-right shrink-0">{value}</span>
    </div>
  );
}

// ── Tooltip ───────────────────────────────────────────────────────────────────
const Tooltip = ({ text, children }) => (
  <div className="group relative inline-flex w-full h-full">
    {children}
    <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 hidden group-hover:block z-50 pointer-events-none">
      <div className="bg-black text-white text-[8px] font-bold px-2 py-1 whitespace-nowrap">{text}</div>
    </div>
  </div>
);

// ── Score Trend ───────────────────────────────────────────────────────────────
function ScoreTrend({ score, isFatal }) {
  if (isFatal) return null;
  if (score >= 75) return <TrendingUp size={13} strokeWidth={2} className="text-emerald-500" />;
  if (score >= 45) return <Minus size={13} strokeWidth={2} className="text-amber-500" />;
  return <TrendingDown size={13} strokeWidth={2} className="text-red-400" />;
}

// ── KPI Modals ────────────────────────────────────────────────────────────────
function KpiModal({ title, onClose, children }) {
  useEffect(() => {
    const h = e => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative bg-white w-full max-w-xl max-h-[80vh] flex flex-col border-4 border-black shadow-2xl">
        <div className="flex items-center justify-between px-5 py-3 border-b-2 border-black bg-black text-white shrink-0">
          <p className="text-xs font-black uppercase tracking-[0.2em]">{title}</p>
          <button onClick={onClose} className="p-1 border border-white/20 hover:bg-white/10 transition-all">
            <X size={14} strokeWidth={2.5} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
}

function FatalErrorsModal({ data, onClose }) {
  const errors = data?.fatal_errors || [];
  return (
    <KpiModal title={`Fatal Errors · ${errors.length}`} onClose={onClose}>
      {errors.length === 0
        ? <div className="py-16 flex flex-col items-center gap-3 text-zinc-300">
            <CheckCircle size={28} strokeWidth={1.5} />
            <p className="text-[9px] font-black uppercase tracking-widest">No fatal errors</p>
          </div>
        : <div className="divide-y divide-zinc-100">
            {errors.map((e, i) => (
              <div key={i} className="px-5 py-4">
                <p className="text-sm font-black uppercase">{e.agent_name || '—'}</p>
                <p className="text-xs text-zinc-400 mt-0.5">{e.date} · {e.audio_filename}</p>
                <div className="flex gap-1 flex-wrap mt-2">
                  {Object.entries(e.fatal_subtypes || {}).filter(([, v]) => v > 0).map(([k]) => (
                    <span key={k} className="text-[6px] font-black uppercase px-1.5 py-0.5 bg-black text-white">{k.replace(/_/g, ' ')}</span>
                  ))}
                </div>
              </div>
            ))}
          </div>}
    </KpiModal>
  );
}

function FailureMomentsModal({ data, onClose }) {
  const rows = useMemo(() =>
    (data?.calls || []).filter(c => (c.failure_count ?? 0) > 0)
      .sort((a, b) => (b.failure_count ?? 0) - (a.failure_count ?? 0)),
    [data?.calls]);
  return (
    <KpiModal title={`Failure Moments · ${data?.overview?.total_failure_moments ?? 0}`} onClose={onClose}>
      {rows.length === 0
        ? <div className="py-16 flex flex-col items-center gap-3 text-zinc-300">
            <CheckCircle size={28} strokeWidth={1.5} />
            <p className="text-[9px] font-black uppercase tracking-widest">No failures</p>
          </div>
        : <div className="divide-y divide-zinc-100">
            {rows.map((c, i) => (
              <div key={i} className="px-5 py-4 flex items-center justify-between">
                <div>
                  <p className="text-sm font-black uppercase">{c.agent_name || '—'}</p>
                  <p className="text-xs text-zinc-400 mt-0.5">{c.date} · {fmtDur(c.duration_seconds)}</p>
                </div>
                <span className="text-3xl font-black">{c.failure_count}</span>
              </div>
            ))}
          </div>}
    </KpiModal>
  );
}

// ── KPI Strip ─────────────────────────────────────────────────────────────────
function KpiStrip({ ov, data }) {
  const [modal, setModal] = useState(null);
  const kpis = [
    { label: 'Total Calls',      value: ov?.total_calls                      ?? '—', icon: PhoneCall,     tip: 'All calls in dataset' },
    { label: 'Total Agents',     value: ov?.total_agents                     ?? '—', icon: Users,         tip: 'Unique agents' },
    { label: 'Avg Score',        value: fmtPct(ov?.avg_score),                        icon: Star,          tip: 'Average combined score' },
    { label: 'Hot Rate',         value: fmtPct(ov?.hot_rate_pct),                     icon: Flame,         tip: 'HOT lead %', inverted: true },
    { label: 'Fatal Error Rate', value: fmtPct(ov?.fatal_error_rate_pct),             icon: ShieldAlert,   tip: '% calls with fatal errors' },
    { label: 'Avg Duration',     value: fmtDur(ov?.avg_call_duration_seconds),        icon: Clock,         tip: 'Mean call length' },
    { label: 'Failure Moments',  value: ov?.total_failure_moments            ?? '—',  icon: AlertTriangle, tip: 'Click to view breakdown', action: () => setModal('failures') },
    { label: 'Total Fatals',     value: ov?.total_fatal_errors               ?? '—',  icon: ShieldAlert,   tip: 'Click to view fatal calls', action: () => setModal('fatals') },
  ];
  return (
    <>
      {modal === 'failures' && <FailureMomentsModal data={data} onClose={() => setModal(null)} />}
      {modal === 'fatals'   && <FatalErrorsModal   data={data} onClose={() => setModal(null)} />}
      <div className="grid grid-cols-4 xl:grid-cols-8 border-l-2 border-t-2 border-black">
        {kpis.map(k => (
          <Tooltip key={k.label} text={k.tip}>
            <div onClick={k.action} className={clsx(
              'border-r-2 border-b-2 border-black p-5 w-full h-full flex flex-col gap-3 transition-all',
              k.inverted ? 'bg-black text-white' : 'bg-white text-black',
              k.action && 'cursor-pointer hover:opacity-75'
            )}>
              <div className="flex items-center justify-between">
                <span className="text-[8px] font-black uppercase tracking-[0.15em] text-zinc-400">{k.label}</span>
                <k.icon size={13} strokeWidth={2.5} className={k.inverted ? 'text-zinc-500' : 'text-zinc-300'} />
              </div>
              <span className="text-3xl font-black leading-none">{k.value}</span>
              {k.action && <span className="text-[7px] font-bold uppercase tracking-wider text-zinc-400">Click to view</span>}
            </div>
          </Tooltip>
        ))}
      </div>
    </>
  );
}

// ── "How to Improve" box ──────────────────────────────────────────────────────
function ImprovementBox({ agent }) {
  const tips = useMemo(() => {
    const suggestions = [];
    const skills = agent.skill_summary || {};

    if (agent.fatal_error_count > 0)
      suggestions.push('Review project knowledge — pricing, plot size, and location details must be accurate on every call.');

    Object.entries(skills).forEach(([skill, d]) => {
      if (d.dominant === 'poor') {
        const map = {
          empathy:          'Work on showing empathy — acknowledge client concerns before moving forward.',
          tone:             'Maintain a consistently warm and professional tone throughout the call.',
          modulation:       'Vary voice modulation to keep the client engaged and avoid monotone delivery.',
          professionalism:  'Ensure professional language and avoid informal expressions with clients.',
          active_listening: 'Practice active listening — paraphrase client needs before responding.',
        };
        if (map[skill]) suggestions.push(map[skill]);
      } else if (d.dominant === 'needs_improvement') {
        const map = {
          empathy:          'Continue developing empathy — try mirroring client sentiment more actively.',
          modulation:       'Voice modulation can be improved with varied pacing and emphasis on key points.',
          active_listening: 'Listen more carefully — confirm understanding before presenting solutions.',
        };
        if (map[skill]) suggestions.push(map[skill]);
      }
    });

    if ((agent.failure_count || 0) > 2)
      suggestions.push('Reduce call failure moments by preparing for common objections and questions.');

    if (agent.avg_score < 45)
      suggestions.push('Overall performance needs attention — focus on rubric compliance and soft skills together.');

    if (suggestions.length === 0)
      suggestions.push('Performance is solid. Focus on converting WARM leads and maintaining consistency.');

    return suggestions.slice(0, 4);
  }, [agent]);

  return (
    <div className="border-2 border-black p-5 bg-zinc-50">
      <div className="flex items-center gap-2 mb-3">
        <Lightbulb size={13} strokeWidth={2.5} />
        <p className="text-[8px] font-black uppercase tracking-[0.2em]">How to Improve</p>
      </div>
      <ul className="space-y-2">
        {tips.map((tip, i) => (
          <li key={i} className="flex gap-2 items-start">
            <span className="text-[7px] font-black text-zinc-400 mt-0.5 shrink-0">{i + 1}.</span>
            <p className="text-[8px] font-medium text-zinc-700 leading-relaxed">{tip}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ── Call Detail Modal (from either agent or calls table) ───────────────────────
function CallDetailModal({ call, onClose }) {
  useEffect(() => {
    const h = e => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [onClose]);

  if (!call) return null;

  const wellPerformed    = call.well_performed    || [];
  const improvements     = call.areas_of_improvement || [];
  const overallAssessment = call.overall_assessment || '';

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative bg-white w-full max-w-2xl max-h-[88vh] flex flex-col border-4 border-black shadow-2xl">

        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 bg-black text-white shrink-0">
          <div>
            <p className="text-xs font-black uppercase tracking-[0.2em]">{call.audio_filename || 'Call Detail'}</p>
            <p className="text-[7px] font-bold text-zinc-400 mt-0.5 uppercase">{call.date} · {fmtDur(call.duration_seconds)} · Agent: {call.agent_name}</p>
          </div>
          <button onClick={onClose} className="p-1.5 border border-white/20 hover:bg-white/10 transition-all">
            <X size={14} strokeWidth={2.5} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">

          {/* Score strip */}
          <div className="grid grid-cols-3 border-b-2 border-black">
            <div className="p-5 border-r-2 border-black">
              <p className="text-[7px] font-black uppercase tracking-widest text-zinc-400 mb-1">Combined Score</p>
              <p className={clsx('text-4xl font-black leading-none', scoreColor(call.overall_score))}>
                {call.overall_score != null ? fmt(call.overall_score) + '%' : '—'}
              </p>
              {call.overall_grade && (
                <span className={clsx('inline-block text-[7px] font-black px-2 py-0.5 mt-2', GRADE_PILL[call.overall_grade] || '')}>{call.overall_grade}</span>
              )}
            </div>
            <div className="p-5 border-r-2 border-black">
              <p className="text-[7px] font-black uppercase tracking-widest text-zinc-400 mb-1">Soft Skill</p>
              <p className="text-4xl font-black leading-none">{fmt(call.soft_skill_score)}%</p>
              <p className="text-[7px] text-zinc-400 mt-2 font-bold uppercase">Empathy · Tone · Listening</p>
            </div>
            <div className="p-5">
              <p className="text-[7px] font-black uppercase tracking-widest text-zinc-400 mb-1">Rubric Score</p>
              <p className="text-4xl font-black leading-none">{fmt(call.rubric_avg_score)}%</p>
              <p className="text-[7px] text-zinc-400 mt-2 font-bold uppercase">Knowledge · Process</p>
            </div>
          </div>

          {/* Fatal + Lead badges */}
          <div className="flex items-center gap-3 px-6 py-3 border-b-2 border-black flex-wrap">
            {call.is_fatal && (
              <span className="inline-flex items-center gap-1.5 text-[8px] font-black uppercase px-2.5 py-1 bg-black text-white">
                <AlertCircle size={10} strokeWidth={2.5} /> Fatal Error
              </span>
            )}
            {call.lead_classification && (
              <span className={clsx('text-[7px] font-black uppercase px-2 py-1', LEAD_PILL[call.lead_classification] || '')}>{call.lead_classification}</span>
            )}
            {call.client_name && (
              <span className="text-[8px] font-bold text-zinc-500">Client: {call.client_name}</span>
            )}
            {(call.failure_count ?? 0) > 0 && (
              <span className="text-[7px] font-black uppercase px-2 py-1 border border-zinc-300 text-zinc-500">
                {call.failure_count} failure moment{call.failure_count !== 1 ? 's' : ''}
              </span>
            )}
          </div>

          {/* Assessment */}
          {overallAssessment && (
            <div className="px-6 py-5 border-b-2 border-black">
              <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-2">Call Overview</p>
              <p className="text-sm text-zinc-700 leading-relaxed font-medium">{overallAssessment}</p>
            </div>
          )}

          {/* Well performed + Areas to improve */}
          {(wellPerformed.length > 0 || improvements.length > 0) && (
            <div className="grid grid-cols-2 border-b-2 border-black">
              {wellPerformed.length > 0 && (
                <div className="p-5 border-r-2 border-black">
                  <div className="flex items-center gap-2 mb-3">
                    <CheckCircle size={12} strokeWidth={2.5} className="text-zinc-700" />
                    <p className="text-[8px] font-black uppercase tracking-[0.15em]">Went Well</p>
                  </div>
                  <ul className="space-y-1.5">
                    {wellPerformed.map((w, i) => (
                      <li key={i} className="flex gap-2 items-start">
                        <span className="text-[7px] text-zinc-400 font-black mt-0.5 shrink-0">+</span>
                        <p className="text-[8px] font-medium text-zinc-700 leading-relaxed">{w}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {improvements.length > 0 && (
                <div className="p-5">
                  <div className="flex items-center gap-2 mb-3">
                    <AlertTriangle size={12} strokeWidth={2.5} className="text-zinc-700" />
                    <p className="text-[8px] font-black uppercase tracking-[0.15em]">Needs Improvement</p>
                  </div>
                  <ul className="space-y-1.5">
                    {improvements.map((w, i) => (
                      <li key={i} className="flex gap-2 items-start">
                        <span className="text-[7px] text-zinc-400 font-black mt-0.5 shrink-0">—</span>
                        <p className="text-[8px] font-medium text-zinc-700 leading-relaxed">{w}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          {/* Score bars — rubric vs soft skill breakdown */}
          <div className="px-6 py-5 border-b-2 border-black">
            <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-4">Score Breakdown</p>
            <div className="space-y-3">
              {[
                { label: 'Soft Skill Score', value: call.soft_skill_score, color: 'bg-zinc-500' },
                { label: 'Rubric Average',   value: call.rubric_avg_score, color: 'bg-black' },
                { label: 'Combined Score',   value: call.overall_score,    color: call.is_fatal ? 'bg-red-500' : 'bg-black' },
              ].map(({ label, value, color }) => (
                <div key={label}>
                  <div className="flex justify-between mb-1">
                    <span className="text-[8px] font-black uppercase text-zinc-500">{label}</span>
                    <span className="text-[9px] font-black">{fmt(value)}%</span>
                  </div>
                  <div className="bg-zinc-100 h-2">
                    <div className={clsx('h-full transition-all duration-700', color)} style={{ width: `${Math.min(value || 0, 100)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Dominant emotion */}
          {call.dominant_emotion && (
            <div className="px-6 py-4">
              <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Dominant Emotion</p>
              <p className="text-sm font-black uppercase">{call.dominant_emotion}</p>
            </div>
          )}

        </div>
      </div>
    </div>
  );
}

// ── Agent Detail Panel ────────────────────────────────────────────────────────
function AgentDetailPanel({ agent, allCalls, allFatalErrors, onClose }) {
  const [selectedCall, setSelectedCall] = useState(null);

  const agentCalls = useMemo(() =>
    (allCalls || [])
      .filter(c => c.agent_id === agent.agent_id)
      .sort((a, b) => new Date(b.date) - new Date(a.date)),
    [allCalls, agent.agent_id]
  );

  const agentFatals = useMemo(() =>
    (allFatalErrors || []).filter(e => e.agent_id === agent.agent_id),
    [allFatalErrors, agent.agent_id]
  );

  // Score trend values for sparkline
  const scoreTrend = useMemo(() =>
    [...agentCalls].reverse().map(c => c.overall_score || 0),
    [agentCalls]
  );

  const skillColor = dominant => {
    if (dominant === 'good') return 'bg-black text-white';
    if (dominant === 'poor') return 'border-2 border-black text-black bg-white';
    return 'bg-zinc-200 text-zinc-700';
  };

  useEffect(() => {
    const h = e => { if (e.key === 'Escape') { if (selectedCall) setSelectedCall(null); else onClose(); } };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [onClose, selectedCall]);

  return (
    <>
      {selectedCall && <CallDetailModal call={selectedCall} onClose={() => setSelectedCall(null)} />}

      <div className="fixed inset-0 z-40 flex" style={{ top: 48 }}>
        <div className="absolute inset-0 bg-black/40" onClick={onClose} />
        <div className="relative ml-auto w-full max-w-3xl h-full bg-white border-l-2 border-black flex flex-col overflow-hidden shadow-2xl">

          {/* Header */}
          <div className="flex items-center justify-between px-6 py-4 border-b-2 border-black bg-black text-white shrink-0">
            <div className="flex items-center gap-4">
              <button onClick={onClose} className="p-1.5 border border-white/20 hover:bg-white/10 transition-all">
                <ArrowLeft size={14} strokeWidth={2.5} />
              </button>
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 bg-white flex items-center justify-center shrink-0">
                  <span className="text-black font-black text-sm">{(agent.agent_name || '?')[0]}</span>
                </div>
                <div>
                  <p className="font-black text-sm uppercase tracking-wider">{agent.agent_name}</p>
                  <p className="text-[7px] font-bold text-zinc-400 uppercase">{agent.call_count} call{agent.call_count !== 1 ? 's' : ''} · Agent Profile</p>
                </div>
              </div>
            </div>
            {/* Avg score — COLOR changes per spec */}
            <div className="text-right">
              <p className={clsx('text-3xl font-black leading-none', scoreColor(agent.avg_score))}
                 style={{ WebkitTextStroke: agent.avg_score == null ? undefined : '0px' }}>
                {fmt(agent.avg_score)}%
              </p>
              <p className="text-[7px] font-bold text-zinc-400 uppercase mt-0.5">avg combined score</p>
            </div>
          </div>

          {/* Scrollable body */}
          <div className="flex-1 overflow-y-auto">

            {/* Stat strip */}
            <div className="grid grid-cols-4 border-b-2 border-black">
              {[
                { label: 'Overall Score',  value: fmt(agent.avg_score) + '%' },
                { label: 'Rubric Avg',     value: fmtPct(agent.avg_rubric_score_pct) },
                { label: 'Fatal Calls',    value: agent.fatal_error_count },
                { label: 'Avg Duration',   value: fmtDur(agent.avg_duration_seconds) },
              ].map((s, i) => (
                <div key={i} className={clsx('p-4 flex flex-col gap-1', i < 3 && 'border-r-2 border-black')}>
                  <span className="text-[9px] font-black uppercase tracking-widest text-zinc-400">{s.label}</span>
                  <span className="text-3xl font-black">{s.value}</span>
                </div>
              ))}
            </div>

            {/* Score sparkline + improvement box */}
            <div className="grid grid-cols-2 border-b-2 border-black">
              <div className="p-5 border-r-2 border-black">
                <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-3">Score Trend</p>
                {scoreTrend.length >= 2 ? (
                  <div>
                    <Sparkline values={scoreTrend} width={200} height={48} color="#000" />
                    <div className="flex justify-between mt-1">
                      <span className="text-[7px] text-zinc-400 font-bold">Oldest</span>
                      <span className="text-[7px] text-zinc-400 font-bold">Latest</span>
                    </div>
                  </div>
                ) : (
                  <p className="text-[8px] text-zinc-400 font-bold">Need 2+ calls for trend</p>
                )}
              </div>
              <div className="p-5">
                <ImprovementBox agent={agent} />
              </div>
            </div>

            {/* Soft skill ratings */}
            {Object.keys(agent.skill_summary || {}).length > 0 && (
              <div className="border-b-2 border-black">
                <div className="px-6 py-3 border-b border-zinc-100">
                  <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400">Soft Skill Ratings</p>
                </div>
                <div className="grid grid-cols-5 divide-x divide-zinc-100">
                  {Object.entries(agent.skill_summary).map(([skill, d]) => (
                    <div key={skill} className="p-4 flex flex-col gap-2">
                      <p className="text-[9px] font-black uppercase text-zinc-400 capitalize leading-tight">{skill.replace('_', ' ')}</p>
                      <span className={clsx('text-[8px] font-black uppercase px-2 py-0.5 self-start', skillColor(d.dominant))}>
                        {d.dominant === 'good' ? '✓ Good' : d.dominant === 'poor' ? '✗ Poor' : '~ Needs Work'}
                      </span>
                      <div className="flex gap-1 text-[8px] font-bold text-zinc-400">
                        <span className="text-black font-black">{d.good}G</span>
                        <span>·</span>
                        <span>{d.needs_improvement}N</span>
                        <span>·</span>
                        <span>{d.poor}P</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Grade + Lead distribution */}
            <div className="grid grid-cols-2 border-b-2 border-black">
              <div className="border-r-2 border-black p-5">
                <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-3">Grade Distribution</p>
                <div className="space-y-2">
                  {ALL_GRADES.map(g => {
                    const count = agent.grades?.[g] || 0;
                    const total = Object.values(agent.grades || {}).reduce((a, b) => a + b, 0) || 1;
                    return (
                      <div key={g} className="flex items-center gap-2">
                        <span className={clsx('text-[7px] font-black px-1.5 py-0.5 w-6 text-center shrink-0', GRADE_PILL[g])}>{g}</span>
                        <div className="flex-1 bg-zinc-100 h-1.5">
                          <div className="h-full bg-black transition-all duration-700" style={{ width: `${Math.min((count / total) * 100, 100)}%` }} />
                        </div>
                        <span className="text-xs font-black w-5 text-right">{count}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
              <div className="p-5">
                <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-3">Lead Outcomes</p>
                <div className="space-y-2">
                  {ALL_LEADS.map(l => {
                    const count = agent.leads?.[l] || 0;
                    const total = Object.values(agent.leads || {}).reduce((a, b) => a + b, 0) || 1;
                    return (
                      <div key={l} className="flex items-center gap-2">
                        <span className={clsx('text-[6px] font-black uppercase px-1.5 py-0.5 w-14 text-center shrink-0', LEAD_PILL[l])}>{l}</span>
                        <div className="flex-1 bg-zinc-100 h-1.5">
                          <div className="h-full bg-black transition-all duration-700" style={{ width: `${Math.min((count / total) * 100, 100)}%` }} />
                        </div>
                        <span className="text-[9px] font-black w-4 text-right">{count}</span>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>

            {/* Fatal errors */}
            {agentFatals.length > 0 && (
              <div className="border-b-2 border-black">
                <div className="px-6 py-3 border-b border-zinc-100 flex items-center gap-2 bg-zinc-50">
                  <AlertCircle size={12} strokeWidth={2.5} />
                  <p className="text-[8px] font-black uppercase tracking-[0.2em]">Fatal Errors · {agentFatals.length}</p>
                </div>
                <div className="divide-y divide-zinc-100">
                  {agentFatals.map((e, i) => (
                    <div key={i} className="px-6 py-3 flex items-center justify-between">
                      <div>
                        <p className="text-[9px] font-black uppercase">{e.audio_filename || '—'}</p>
                        <p className="text-[7px] text-zinc-400 font-bold">{e.date}</p>
                      </div>
                      <div className="flex gap-1 flex-wrap justify-end">
                        {Object.entries(e.fatal_subtypes || {}).filter(([, v]) => v > 0).map(([k]) => (
                          <span key={k} className="text-[6px] font-black uppercase px-1.5 py-0.5 bg-black text-white">{k.replace(/_/g, ' ')}</span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Call history — clickable */}
            <div>
              <div className="px-6 py-3 border-b border-zinc-100 flex items-center justify-between">
                <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400">Call History · {agentCalls.length} Calls</p>
                <p className="text-[7px] font-bold text-zinc-400 uppercase">Click a call for full detail</p>
              </div>
              {agentCalls.length === 0 ? (
                <div className="py-12 flex flex-col items-center gap-2 text-zinc-300">
                  <PhoneCall size={24} strokeWidth={1.5} />
                  <p className="text-[9px] font-black uppercase tracking-widest">No calls found</p>
                </div>
              ) : (
                <div className="divide-y divide-zinc-100">
                  {agentCalls.map((c, i) => (
                    <div key={c.call_id}
                      onClick={() => setSelectedCall(c)}
                      className={clsx(
                        'px-6 py-4 cursor-pointer hover:bg-zinc-50 transition-all group',
                        i % 2 === 0 ? 'bg-white' : 'bg-zinc-50/30'
                      )}>
                      {/* Row top */}
                      <div className="flex items-center justify-between mb-2">
                        <div className="flex items-center gap-3">
                          <span className="text-[8px] font-black text-zinc-300 w-5 shrink-0">{i + 1}</span>
                          <div>
                            <p className="text-[9px] font-black uppercase truncate max-w-[200px] group-hover:underline">
                              {c.audio_filename || `Call ${i + 1}`}
                            </p>
                            <p className="text-[7px] text-zinc-400 font-bold">{c.date} · {fmtDur(c.duration_seconds)}</p>
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <ScoreTrend score={c.overall_score} isFatal={c.is_fatal} />
                          <span className="text-sm font-black">{c.overall_score != null ? fmt(c.overall_score) + '%' : '—'}</span>
                          {c.overall_grade && (
                            <span className={clsx('text-[7px] font-black px-1.5 py-0.5', GRADE_PILL[c.overall_grade] || '')}>{c.overall_grade}</span>
                          )}
                          <ChevronRight size={12} strokeWidth={2.5} className="text-zinc-300 group-hover:text-black transition-all" />
                        </div>
                      </div>
                      {/* Tags */}
                      <div className="flex items-center gap-2 ml-8 flex-wrap mb-2">
                        {c.lead_classification && <span className={clsx('text-[6px] font-black uppercase px-1.5 py-0.5', LEAD_PILL[c.lead_classification] || '')}>{c.lead_classification}</span>}
                        {c.client_name && <span className="text-[7px] font-bold text-zinc-400">Client: {c.client_name}</span>}
                        {(c.failure_count ?? 0) > 0 && <span className="text-[6px] font-black uppercase px-1.5 py-0.5 border border-zinc-300 text-zinc-500">{c.failure_count} failure{c.failure_count !== 1 ? 's' : ''}</span>}
                        {c.is_fatal && <span className="text-[6px] font-black uppercase px-1.5 py-0.5 bg-black text-white">Fatal Error</span>}
                      </div>
                      {/* Score mini bars */}
                      <div className="ml-8 grid grid-cols-2 gap-3">
                        <div>
                          <div className="flex justify-between mb-0.5">
                            <span className="text-[6px] font-black uppercase text-zinc-400">Soft Skill</span>
                            <span className="text-[6px] font-black">{fmt(c.soft_skill_score)}%</span>
                          </div>
                          <div className="bg-zinc-100 h-1"><div className="h-full bg-zinc-500" style={{ width: `${Math.min(c.soft_skill_score || 0, 100)}%` }} /></div>
                        </div>
                        <div>
                          <div className="flex justify-between mb-0.5">
                            <span className="text-[6px] font-black uppercase text-zinc-400">Rubric</span>
                            <span className="text-[6px] font-black">{fmt(c.rubric_avg_score)}%</span>
                          </div>
                          <div className="bg-zinc-100 h-1"><div className="h-full bg-black" style={{ width: `${Math.min(c.rubric_avg_score || 0, 100)}%` }} /></div>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

          </div>
        </div>
      </div>
    </>
  );
}

// ── Filter Sidebar ────────────────────────────────────────────────────────────
function FilterSidebar({ open, filters, agents, onChange, onReset, multiGrades, setMultiGrades, multiLeads, setMultiLeads }) {
  const activeCount = Object.values(filters).filter(v => v != null && v !== '').length + multiGrades.length + multiLeads.length;
  const set = (key, val) => onChange({ ...filters, [key]: val || undefined });
  const toggleGrade = g => setMultiGrades(prev => prev.includes(g) ? prev.filter(x => x !== g) : [...prev, g]);
  const toggleLead  = l => setMultiLeads(prev  => prev.includes(l) ? prev.filter(x => x !== l) : [...prev, l]);

  return (
    <aside className={clsx('fixed top-0 left-0 bottom-0 z-30 bg-white border-r-2 border-black flex flex-col transition-all duration-300 overflow-hidden', open ? 'w-56' : 'w-12')}>
      {!open && (
        <div className="pt-12 flex flex-col gap-1 items-center py-4">
          {[BarChart3, Users, Activity].map((Icon, i) => <div key={i} className="p-3 text-zinc-400"><Icon size={15} strokeWidth={2.5} /></div>)}
        </div>
      )}
      {open && (
        <div className="flex flex-col h-full pt-12 overflow-y-auto">

          <div className="px-4 pt-4 pb-3 border-b border-zinc-100">
            <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-2">Agent</p>
            <div className="relative">
              <select value={filters.agent_id || ''} onChange={e => set('agent_id', e.target.value)}
                className="w-full text-[9px] font-bold border-2 border-black bg-white px-2 py-2 cursor-pointer appearance-none pr-6">
                <option value="">All Agents</option>
                {agents.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
              <ChevronDown size={10} strokeWidth={2.5} className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-400 pointer-events-none" />
            </div>
          </div>

          <div className="px-4 py-3 border-b border-zinc-100">
            <div className="flex items-center justify-between mb-2">
              <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400">Grade</p>
              {multiGrades.length > 0 && <button onClick={() => setMultiGrades([])} className="text-[7px] font-black uppercase text-zinc-400 hover:text-black">Clear</button>}
            </div>
            <div className="flex gap-1">
              {ALL_GRADES.map(g => (
                <button key={g} onClick={() => toggleGrade(g)}
                  className={clsx('flex-1 py-1.5 text-[9px] font-black border-2 transition-all',
                    multiGrades.includes(g) ? GRADE_PILL[g] + ' border-transparent' : 'border-black/20 text-zinc-500 hover:border-black')}>
                  {g}
                </button>
              ))}
            </div>
          </div>

          <div className="px-4 py-3 border-b border-zinc-100">
            <div className="flex items-center justify-between mb-2">
              <p className="text-[8px] font-black uppercase tracking-[0.2em] text-zinc-400">Lead</p>
              {multiLeads.length > 0 && <button onClick={() => setMultiLeads([])} className="text-[7px] font-black uppercase text-zinc-400 hover:text-black">Clear</button>}
            </div>
            <div className="flex flex-col gap-1.5">
              {ALL_LEADS.map(l => (
                <button key={l} onClick={() => toggleLead(l)}
                  className={clsx('w-full text-left px-3 py-2 text-[9px] font-black border-2 transition-all',
                    multiLeads.includes(l) ? LEAD_PILL[l] + ' border-transparent' : 'border-black/20 text-zinc-500 hover:border-black bg-white')}>
                  {l}
                </button>
              ))}
            </div>
          </div>

          <div className="px-4 py-3 border-b border-zinc-100">
            <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-3">Score Range</p>
            <div className="space-y-3">
              {[['Min','min_score','0'],['Max','max_score','100']].map(([label, key, def]) => (
                <div key={key}>
                  <div className="flex justify-between mb-1">
                    <span className="text-[8px] font-bold text-zinc-500 uppercase">{label}</span>
                    <span className="text-[9px] font-black">{filters[key] ?? def}%</span>
                  </div>
                  <input type="range" min="0" max="100" step="5" value={filters[key] ?? def}
                    onChange={e => set(key, e.target.value === def ? '' : e.target.value)}
                    className="w-full accent-black h-1 cursor-pointer" />
                </div>
              ))}
            </div>
          </div>

          <div className="px-4 py-3 border-b border-zinc-100">
            <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-2">Date Range</p>
            <div className="space-y-1.5">
              <input type="date" value={filters.date_from || ''} onChange={e => set('date_from', e.target.value)} className="w-full text-[9px] font-bold border-2 border-black px-2 py-1.5 bg-white cursor-pointer" />
              <input type="date" value={filters.date_to || ''} onChange={e => set('date_to', e.target.value)} className="w-full text-[9px] font-bold border-2 border-black px-2 py-1.5 bg-white cursor-pointer" />
            </div>
          </div>

          <div className="px-4 py-3 border-b border-zinc-100">
            <p className="text-[10px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-2">Rows / Page</p>
            <div className="relative">
              <select value={filters.page_size || 20} onChange={e => set('page_size', e.target.value)}
                className="w-full text-[9px] font-bold border-2 border-black bg-white px-2 py-2 cursor-pointer appearance-none pr-6">
                {[20, 50, 100].map(n => <option key={n} value={n}>{n} rows</option>)}
              </select>
              <ChevronDown size={10} strokeWidth={2.5} className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-400 pointer-events-none" />
            </div>
          </div>

          <div className="flex-1" />

          {activeCount > 0 && (
            <div className="px-4 py-4">
              <button onClick={onReset}
                className="w-full flex items-center justify-center gap-2 border-2 border-black px-3 py-2.5 text-[9px] font-black uppercase hover:bg-black hover:text-white transition-all">
                <X size={11} strokeWidth={3} /> Clear All ({activeCount})
              </button>
            </div>
          )}
        </div>
      )}
    </aside>
  );
}

// ── Overview Charts ───────────────────────────────────────────────────────────
function OverviewCharts({ data, leadCounts, gradeCounts, multiLeads, setMultiLeads, multiGrades, setMultiGrades }) {
  const sf  = data?.stage_failures || {};
  const stageMax = Math.max(...Object.values(sf).map(Number), 1);

  // Score distribution buckets from calls
  const scoreDist = useMemo(() => {
    const calls = data?.calls || [];
    const buckets = { '0–20': 0, '21–40': 0, '41–60': 0, '61–80': 0, '81–100': 0 };
    calls.forEach(c => {
      const s = c.overall_score || 0;
      if (s <= 20)       buckets['0–20']++;
      else if (s <= 40)  buckets['21–40']++;
      else if (s <= 60)  buckets['41–60']++;
      else if (s <= 80)  buckets['61–80']++;
      else               buckets['81–100']++;
    });
    return buckets;
  }, [data?.calls]);
  const scoreDistMax = Math.max(...Object.values(scoreDist), 1);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">

      {/* Lead Classification */}
      <div className="border-2 border-black p-5">
        <p className="text-[9px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Lead Classification</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Click to toggle filter</p>
        <div className="space-y-3">
          {ALL_LEADS.map(l => {
            const count = leadCounts[l] || 0;
            const total = Object.values(leadCounts).reduce((a, b) => a + b, 0) || 1;
            const isActive = multiLeads.includes(l);
            return (
              <div key={l} onClick={() => setMultiLeads(prev => prev.includes(l) ? prev.filter(x => x !== l) : [...prev, l])}
                className={clsx('flex items-center gap-3 cursor-pointer p-1.5 -mx-1.5 transition-colors rounded', isActive ? 'bg-zinc-100' : 'hover:bg-zinc-50')}>
                <span className={clsx('text-[7px] font-black uppercase px-2 py-0.5 w-16 text-center shrink-0', LEAD_PILL[l], isActive && 'ring-2 ring-black ring-offset-1')}>{l}</span>
                <div className="flex-1 bg-zinc-100 h-2.5">
                  <div className="h-full bg-black transition-all duration-700" style={{ width: `${Math.min((count / total) * 100, 100)}%` }} />
                </div>
                <span className="text-sm font-black w-5 text-right shrink-0">{count}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Grade Distribution */}
      <div className="border-2 border-black p-5">
        <p className="text-[9px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Grade Distribution</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Click to toggle filter</p>
        <div className="space-y-3">
          {ALL_GRADES.map(g => {
            const count = gradeCounts[g] || 0;
            const total = Object.values(gradeCounts).reduce((a, b) => a + b, 0) || 1;
            const isActive = multiGrades.includes(g);
            return (
              <div key={g} onClick={() => setMultiGrades(prev => prev.includes(g) ? prev.filter(x => x !== g) : [...prev, g])}
                className={clsx('flex items-center gap-3 cursor-pointer p-1.5 -mx-1.5 transition-colors rounded', isActive ? 'bg-zinc-100' : 'hover:bg-zinc-50')}>
                <span className={clsx('text-[7px] font-black px-2 py-0.5 w-7 text-center shrink-0', GRADE_PILL[g], isActive && 'ring-2 ring-black ring-offset-1')}>{g}</span>
                <div className="flex-1 bg-zinc-100 h-2.5">
                  <div className="h-full bg-black transition-all duration-700" style={{ width: `${Math.min((count / total) * 100, 100)}%` }} />
                </div>
                <span className="text-sm font-black w-5 text-right shrink-0">{count}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Score distribution */}
      <div className="border-2 border-black p-5">
        <p className="text-[9px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Score Distribution</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Combined score buckets</p>
        <div className="space-y-3">
          {Object.entries(scoreDist).map(([range, count]) => (
            <MiniBar key={range} label={range} value={count} max={scoreDistMax} />
          ))}
        </div>
      </div>

      {/* Engagement Drop Stages */}
      <div className="border-2 border-black p-5">
        <p className="text-[9px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Engagement Drop Stages</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Drop moment distribution</p>
        <div className="space-y-4">
          {[['Start','start'],['Mid','mid'],['Close','close']].map(([label, key]) => {
            const count = sf[key] || 0;
            return (
              <div key={key}>
                <div className="flex justify-between mb-1.5">
                  <span className="text-[9px] font-black uppercase tracking-[0.15em]">{label}</span>
                  <span className="text-[9px] font-black">{count}</span>
                </div>
                <div className="bg-zinc-100 h-2.5">
                  <div className="h-full bg-black transition-all duration-700" style={{ width: `${Math.min((count / stageMax) * 100, 100)}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Agent performance comparison */}
      <div className="border-2 border-black p-5 lg:col-span-2">
        <p className="text-[9px] font-black uppercase tracking-[0.2em] text-zinc-400 mb-1">Agent Performance Comparison</p>
        <p className="text-[7px] font-bold text-zinc-300 uppercase mb-4">Combined avg score per agent</p>
        <div className="space-y-3">
          {(data?.agents || []).slice(0, 8).map(a => {
            const max = Math.max(...(data?.agents || []).map(x => x.avg_score || 0), 1);
            return (
              <div key={a.agent_id} className="flex items-center gap-3">
                <span className="text-[8px] font-black uppercase w-20 shrink-0 truncate">{a.agent_name}</span>
                <div className="flex-1 bg-zinc-100 h-2.5">
                  <div className={clsx('h-full transition-all duration-700', a.avg_score >= 70 ? 'bg-black' : a.avg_score >= 45 ? 'bg-zinc-500' : 'bg-zinc-300')}
                    style={{ width: `${Math.min(((a.avg_score || 0) / max) * 100, 100)}%` }} />
                </div>
                <span className="text-[8px] font-black w-10 text-right shrink-0">{fmt(a.avg_score)}%</span>
                {a.fatal_error_count > 0 && <span className="text-[6px] font-black uppercase px-1 py-0.5 bg-black text-white shrink-0">{a.fatal_error_count}F</span>}
              </div>
            );
          })}
        </div>
      </div>

    </div>
  );
}

// ── Nav ───────────────────────────────────────────────────────────────────────
const NAV = [
  { icon: BarChart3, label: 'Overview' },
  { icon: Users,     label: 'Agents'   },
  { icon: Activity,  label: 'Calls'    },
];

// ── Dashboard ─────────────────────────────────────────────────────────────────
export default function Dashboard() {
  const [sidebarOpen,   setSidebarOpen]   = useState(true);
  const [activeTab,     setActiveTab]     = useState('Overview');
  const [data,          setData]          = useState(null);
  const [loading,       setLoading]       = useState(true);
  const [fetching,      setFetching]      = useState(false);
  const [filters,       setFilters]       = useState({});
  const [selectedAgent, setSelectedAgent] = useState(null);
  const [selectedCall,  setSelectedCall]  = useState(null);
  const [multiGrades,   setMultiGrades]   = useState([]);
  const [multiLeads,    setMultiLeads]    = useState([]);

  const debounceRef = useRef(null);
  const sidebarW    = sidebarOpen ? 224 : 48;

  const buildUrl = useCallback((f = {}) => {
    const p = new URLSearchParams({ page_size: 100, page: 1, ...f });
    [...p.keys()].forEach(k => { if (!p.get(k)) p.delete(k); });
    return `${API_BASE}/dashboard/central?${p}`;
  }, []);

  const fetchData = useCallback(async (f = {}, showSpinner = true) => {
    if (showSpinner) setLoading(true); else setFetching(true);
    try {
      const res  = await fetch(buildUrl(f));
      const json = await res.json();
      setData(json);
    } catch (e) { console.error(e); }
    finally { setLoading(false); setFetching(false); }
  }, [buildUrl]);

  useEffect(() => { fetchData({}, true); }, []);

  const handleFilterChange = useCallback((newFilters) => {
    setFilters(newFilters);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => fetchData(newFilters, false), DEBOUNCE_MS);
  }, [fetchData]);

  const handleReset = useCallback(() => {
    setFilters({}); setMultiGrades([]); setMultiLeads([]);
    fetchData({}, false);
  }, [fetchData]);

  const filteredCalls = useMemo(() => {
    if (!data?.calls) return [];
    return data.calls.filter(c => {
      const gradeOk = multiGrades.length === 0 || multiGrades.includes(c.overall_grade);
      const leadOk  = multiLeads.length  === 0 || multiLeads.includes(c.lead_classification);
      return gradeOk && leadOk;
    });
  }, [data?.calls, multiGrades, multiLeads]);

  const leadCounts = useMemo(() => {
    const src = multiLeads.length === 0 ? (data?.calls || []) : (data?.calls || []).filter(c => multiLeads.includes(c.lead_classification));
    return src.reduce((acc, c) => { const l = c.lead_classification || 'UNKNOWN'; acc[l] = (acc[l] || 0) + 1; return acc; }, { HOT: 0, WARM: 0, COLD: 0, UNKNOWN: 0 });
  }, [data?.calls, multiLeads]);

  const gradeCounts = useMemo(() => {
    const src = multiGrades.length === 0 ? (data?.calls || []) : (data?.calls || []).filter(c => multiGrades.includes(c.overall_grade));
    return src.reduce((acc, c) => { if (c.overall_grade) acc[c.overall_grade] = (acc[c.overall_grade] || 0) + 1; return acc; }, { A: 0, B: 0, C: 0, D: 0, F: 0 });
  }, [data?.calls, multiGrades]);

  const agents             = data?.filter_options?.agents || [];
  const ov                 = data?.overview || {};
  const activeFilters      = Object.entries(filters).filter(([, v]) => v != null && v !== '');
  const totalActiveFilters = activeFilters.length + multiGrades.length + multiLeads.length;

  return (
    <div className="min-h-screen bg-white font-mono">

      {/* ── HEADER ── */}
      <header className="fixed inset-x-0 top-0 z-40 h-12 flex items-stretch border-b-2 border-black bg-white">
        <div className="flex items-center shrink-0 border-r-2 border-black transition-all duration-300" style={{ width: sidebarW }}>
          <button onClick={() => setSidebarOpen(o => !o)} className="h-full w-12 flex items-center justify-center border-r-2 border-black hover:bg-black hover:text-white transition-all shrink-0">
            {sidebarOpen ? <X size={14} strokeWidth={2.5} /> : <Menu size={14} strokeWidth={2.5} />}
          </button>
          {sidebarOpen && (
            <div className="flex items-center gap-2 px-3 h-full">
              <p className="text-[11px] font-black uppercase tracking-[0.2em]">apeXaudit</p>
              <span className="text-zinc-300 font-black">/</span>
              <p className="text-[9px] font-black uppercase tracking-widest text-zinc-400">Dashboard</p>
            </div>
          )}
        </div>
        <div className="flex items-center gap-2 flex-1 px-4 overflow-x-auto min-w-0">
          {totalActiveFilters === 0
            ? <span className="text-[8px] font-bold text-zinc-300 uppercase tracking-wider">All data shown · Use sidebar to filter</span>
            : <>
                {activeFilters.map(([k, v]) => (
                  <span key={k} className="inline-flex items-center gap-1 text-[7px] font-black uppercase border-2 border-black px-2 py-0.5 bg-white shrink-0">
                    {k.replace(/_/g, ' ')}: {v}
                    <button onClick={() => handleFilterChange({ ...filters, [k]: undefined })}><X size={8} strokeWidth={3} /></button>
                  </span>
                ))}
                {multiGrades.length > 0 && <span className="inline-flex items-center gap-1 text-[7px] font-black uppercase border-2 border-black px-2 py-0.5 bg-white shrink-0">Grade: {multiGrades.join(', ')}<button onClick={() => setMultiGrades([])}><X size={8} strokeWidth={3} /></button></span>}
                {multiLeads.length > 0  && <span className="inline-flex items-center gap-1 text-[7px] font-black uppercase border-2 border-black px-2 py-0.5 bg-white shrink-0">Lead: {multiLeads.join(', ')}<button onClick={() => setMultiLeads([])}><X size={8} strokeWidth={3} /></button></span>}
              </>
          }
        </div>
        <div className="flex items-center gap-3 px-4 border-l-2 border-black shrink-0">
          {data?.last_updated && <span className="text-[7px] font-bold text-zinc-300 hidden xl:block">{new Date(data.last_updated).toLocaleTimeString()}</span>}
          {fetching && <RefreshCw size={12} strokeWidth={2.5} className="text-zinc-400 animate-spin" />}
          <button onClick={() => fetchData(filters, false)} disabled={fetching} className="flex items-center gap-1.5 border-2 border-black px-3 py-1.5 text-[8px] font-black uppercase hover:bg-black hover:text-white transition-all disabled:opacity-30">
            <RefreshCw size={10} strokeWidth={2.5} /> Refresh
          </button>
        </div>
      </header>

      <FilterSidebar open={sidebarOpen} filters={filters} agents={agents} onChange={handleFilterChange} onReset={handleReset} multiGrades={multiGrades} setMultiGrades={setMultiGrades} multiLeads={multiLeads} setMultiLeads={setMultiLeads} />

      {/* Agent detail panel */}
      {selectedAgent && !selectedCall && (
        <AgentDetailPanel agent={selectedAgent} allCalls={data?.calls || []} allFatalErrors={data?.fatal_errors || []} onClose={() => setSelectedAgent(null)} />
      )}

      {/* Standalone call detail (from Calls table) */}
      {selectedCall && <CallDetailModal call={selectedCall} onClose={() => setSelectedCall(null)} />}

      {/* ── MAIN ── */}
      <main className="pt-12 min-h-screen transition-all duration-300" style={{ marginLeft: sidebarW }}>

        {/* Tabs */}
        <div className="flex border-b-2 border-black bg-white">
          {NAV.map(({ icon: Icon, label }) => (
            <button key={label} onClick={() => setActiveTab(label)}
              className={clsx('flex items-center gap-2 px-7 py-4 text-[9px] font-black uppercase tracking-wider border-r-2 border-black transition-all',
                activeTab === label ? 'bg-black text-white' : 'bg-white text-zinc-500 hover:bg-zinc-50')}>
              <Icon size={13} strokeWidth={2.5} />{label}
            </button>
          ))}
          <div className="flex-1" />
        </div>

        <div className="max-w-[1400px] mx-auto px-6 py-10 space-y-12">

          {/* ── OVERVIEW ── */}
          {activeTab === 'Overview' && (
            <>
              <section>
                <div className="flex items-center justify-between mb-6 pb-3 border-b-2 border-black">
                  <h2 className="text-[10px] font-black uppercase tracking-[0.25em]">Overview KPIs</h2>
                  {loading && <RefreshCw size={12} strokeWidth={2.5} className="text-zinc-400 animate-spin" />}
                </div>
                {loading
                  ? <div className="grid grid-cols-4 xl:grid-cols-8 border-l-2 border-t-2 border-black">
                      {[...Array(8)].map((_, i) => <div key={i} className="border-r-2 border-b-2 border-black p-5 space-y-3"><div className="h-2 w-16 bg-zinc-100 animate-pulse rounded-sm" /><div className="h-9 w-12 bg-zinc-100 animate-pulse rounded-sm" /></div>)}
                    </div>
                  : <KpiStrip ov={ov} data={data} />
                }
              </section>

              <section>
                <div className="flex items-center justify-between mb-6 pb-3 border-b-2 border-black">
                  <h2 className="text-[10px] font-black uppercase tracking-[0.25em]">Classification · Grades · Performance</h2>
                  {(multiGrades.length > 0 || multiLeads.length > 0) && <span className="text-[7px] font-bold text-zinc-400 uppercase tracking-wider">Filtered view active</span>}
                </div>
                <OverviewCharts data={data} leadCounts={leadCounts} gradeCounts={gradeCounts} multiLeads={multiLeads} setMultiLeads={setMultiLeads} multiGrades={multiGrades} setMultiGrades={setMultiGrades} />
              </section>
            </>
          )}

          {/* ── AGENTS ── */}
          {activeTab === 'Agents' && (
            <section>
              <div className="mb-6 pb-3 border-b-2 border-black flex items-center justify-between">
                <h2 className="text-[10px] font-black uppercase tracking-[0.25em]">Agent Performance · {data?.agents?.length || 0} Agents</h2>
                <span className="text-[7px] font-bold text-zinc-400 uppercase tracking-wider">Click any card to view full profile</span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
                {(data?.agents || []).map(a => (
                  <div key={a.agent_id} onClick={() => setSelectedAgent(a)}
                    className="border-2 border-black p-5 cursor-pointer hover:bg-zinc-50 transition-all group">
                    <div className="flex items-center justify-between mb-4">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 bg-black flex items-center justify-center shrink-0 group-hover:bg-zinc-700 transition-all">
                          <span className="text-white font-black text-sm">{(a.agent_name || '?')[0]}</span>
                        </div>
                        <div>
                          <p className="font-black text-sm">{a.agent_name}</p>
                          <p className="text-[7px] text-zinc-400 font-black uppercase">{a.call_count} call{a.call_count !== 1 ? 's' : ''}</p>
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {/* avg_score gets color — only here per spec */}
                        <span className={clsx('text-2xl font-black', scoreColor(a.avg_score))}>{fmt(a.avg_score)}%</span>
                        <ChevronRight size={14} strokeWidth={2.5} className="text-zinc-300 group-hover:text-black transition-all" />
                      </div>
                    </div>

                    {/* Rubric bar */}
                    <div className="mb-4">
                      <div className="flex justify-between mb-1.5">
                        <span className="text-[7px] font-black uppercase text-zinc-400">Rubric Avg</span>
                        <span className="text-[7px] font-black">{fmt(a.avg_rubric_score_pct)}%</span>
                      </div>
                      <div className="bg-zinc-100 h-1.5">
                        <div className="h-full bg-zinc-600 transition-all duration-700" style={{ width: `${Math.min(a.avg_rubric_score_pct || 0, 100)}%` }} />
                      </div>
                    </div>

                    {/* Badges */}
                    <div className="flex gap-1 flex-wrap">
                      {a.fatal_error_count > 0 && <span className="text-[6px] font-black uppercase px-1.5 py-0.5 bg-black text-white">{a.fatal_error_count} fatal{a.fatal_error_count !== 1 ? 's' : ''}</span>}
                      {Object.entries(a.grades || {}).filter(([, c]) => c > 0).map(([g, c]) => <span key={g} className={clsx('text-[6px] font-black px-1.5 py-0.5', GRADE_PILL[g] || '')}>{c}× {g}</span>)}
                      {Object.entries(a.leads || {}).filter(([, v]) => v > 0).map(([l, v]) => <span key={l} className={clsx('text-[6px] font-black uppercase px-1.5 py-0.5', LEAD_PILL[l] || 'bg-zinc-100 text-zinc-500')}>{l} {v}</span>)}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* ── CALLS ── */}
          {activeTab === 'Calls' && (
            <section>
              <div className="flex items-center justify-between mb-6 pb-3 border-b-2 border-black">
                <h2 className="text-[10px] font-black uppercase tracking-[0.25em]">
                  Calls · {filteredCalls.length} {filteredCalls.length !== data?.total_calls_returned ? `of ${data?.total_calls_returned}` : 'Total'}
                </h2>
                <span className="text-[7px] font-bold text-zinc-400 uppercase tracking-wider">Click any row for full detail</span>
              </div>
              <div className="border-2 border-black overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-black text-white">
                      {['Agent','Date','Score','Grade','Lead','Duration','Fails',''].map((h, i) => (
                        <th key={i} className="px-4 py-3 text-[8px] font-black uppercase tracking-[0.15em]">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {filteredCalls.map((c, i) => (
                      <tr key={c.call_id}
                        onClick={() => setSelectedCall(c)}
                        className={clsx('border-b border-zinc-100 cursor-pointer hover:bg-zinc-50 transition-all group',
                          i % 2 === 0 ? 'bg-white' : 'bg-zinc-50/30')}>
                        <td className="px-4 py-3 text-[9px] font-black truncate max-w-[130px]">{c.agent_name}</td>
                        <td className="px-4 py-3 text-[9px] font-bold text-zinc-500">{c.date}</td>
                        <td className="px-4 py-3 text-[9px] font-black">{c.overall_score != null ? fmt(c.overall_score) + '%' : '—'}</td>
                        <td className="px-4 py-3">
                          {c.overall_grade && (
                            <span className={clsx('text-[7px] font-black px-1.5 py-0.5', GRADE_PILL[c.overall_grade] || '', multiGrades.includes(c.overall_grade) && 'ring-2 ring-black ring-offset-1')}>{c.overall_grade}</span>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          {c.lead_classification && (
                            <span className={clsx('text-[7px] font-black uppercase px-1.5 py-0.5', LEAD_PILL[c.lead_classification] || '', multiLeads.includes(c.lead_classification) && 'ring-2 ring-black ring-offset-1')}>{c.lead_classification}</span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-[9px] font-bold text-zinc-500">{fmtDur(c.duration_seconds)}</td>
                        <td className="px-4 py-3 text-[9px] font-black">{c.failure_count ?? 0}</td>
                        <td className="px-4 py-3">
                          <ChevronRight size={12} strokeWidth={2.5} className="text-zinc-300 group-hover:text-black transition-all" />
                        </td>
                      </tr>
                    ))}
                    {filteredCalls.length === 0 && (
                      <tr><td colSpan={8} className="px-4 py-16 text-center text-[9px] font-bold text-zinc-300 uppercase">No calls match the current filters</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}

        </div>
      </main>
    </div>
  );
}