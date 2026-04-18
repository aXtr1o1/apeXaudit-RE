import React, { useState, useEffect, useRef } from 'react';
import {
  Check,
  X,
  FileAudio,
  BarChart3,
  ArrowRight,
  ShieldCheck,
  Activity,
  User,
  Clock,
  HardDrive,
  Waves,
  AlertCircle,
  FileText,
  Download,
  Clipboard
} from 'lucide-react';
import logoDark from './assets/logo-dark.png';
import logoLight from './assets/logo-light.png';

// --- STYLING TOKENS (aXtrLabs Creative Bible V1 - Brutalist Minimal) ---
const COLORS = {
  bgBlack: '#000000',
  bgDark: '#0F0F0F',
  cardWhite: '#FFFFFF',
  cardLight: '#F8F8F8',
  textWhite: '#FFFFFF',
  textBlack: '#000000',
  textMuted: '#4D4D4D',
  textLight: '#B3B3B3',
  accentDark: '#151515',
  border: '#E0E0E0',
};

// --- API CONFIGURATION ---
const API_BASE_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000';

// --- UTILITY FUNCTIONS ---
const parseMarkdownBold = (text) => {
  if (!text) return null;

  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      const boldText = part.slice(2, -2);
      return <strong key={index} className="font-black">{boldText}</strong>;
    }
    return <span key={index}>{part}</span>;
  });
};

// --- API FUNCTIONS ---
const transcribeAudio = async (file) => {
  if (!file) {
    throw new Error('No file provided');
  }

  const formData = new FormData();
  formData.append('file', file, file.name);

  try {
    const response = await fetch(`${API_BASE_URL}/transcribe-audio`, {
      method: 'POST',
      body: formData,
      // Don't set Content-Type header - browser will set it automatically with boundary
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: response.statusText }));
      throw new Error(errorData.detail || `Transcription failed: ${response.statusText}`);
    }

    return await response.json();
  } catch (error) {
    if (error instanceof TypeError && error.message.includes('fetch')) {
      throw new Error('Network error: Could not connect to server. Make sure the backend is running.');
    }
    throw error;
  }
};

// Silent background save to Supabase — runs parallel to streaming UI
const saveToSupabase = async (file) => {
  try {
    const formData = new FormData();
    formData.append('file', file, file.name);
    const response = await fetch(`${API_BASE_URL}/analyze-call`, {
      method: 'POST',
      body: formData,
    });
    if (!response.ok) {
      console.warn('[apeXaudit] Supabase save failed:', response.statusText);
      return null;
    }
    const result = await response.json();
    console.log('[apeXaudit] Saved to Supabase — call_id:', result.call_id);
    return result;
  } catch (err) {
    console.warn('[apeXaudit] Supabase save error (non-fatal):', err.message);
    return null;
  }
};

const scoreTranscript = async (transcriptData) => {
  const response = await fetch(`${API_BASE_URL}/score-transcript`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      ...transcriptData,
      version: 'v2',
    }),
  });

  if (!response.ok) {
    throw new Error(`Scoring failed: ${response.statusText}`);
  }

  return await response.json();
};

const generateReport = async (transcriptData, scoreData) => {
  const response = await fetch(`${API_BASE_URL}/generate-report`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      transcript_data: transcriptData,
      score_data: scoreData,
    }),
  });

  if (!response.ok) {
    throw new Error(`Report generation failed: ${response.statusText}`);
  }

  return await response.json();
};

/** Parse SSE stream and invoke callbacks by event type. */
const parseSSEStream = async (response, { onEvent }) => {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let currentEvent = null;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() ?? '';
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (line.startsWith('event: ')) {
        currentEvent = line.slice(7).trim();
      } else if (line.startsWith('data: ') && currentEvent) {
        try {
          const data = JSON.parse(line.slice(6));
          onEvent(currentEvent, data);
        } catch (_) { }
        currentEvent = null;
      }
    }
  }
};

/** Upload file → stream transcription only (starts automatically on file select). */
const runTranscribeStream = async (file, { onToken, onTranscriptComplete, onError }) => {
  const formData = new FormData();
  formData.append('file', file, file.name);
  const response = await fetch(`${API_BASE_URL}/transcribe-audio-stream`, {
    method: 'POST',
    body: formData,
  });
  if (!response.ok) {
    onError?.(response.statusText || 'Transcription failed');
    return;
  }
  await parseSSEStream(response, {
    onEvent: (event, data) => {
      if (event === 'transcript_token' || event === 'token') onToken?.(data);
      else if (event === 'transcript_complete') onTranscriptComplete?.(data);
      else if (event === 'error') onError?.(data?.message || 'Unknown error');
    },
  });
};

/** Button-triggered: stream report first, then score. */
const runReportAndScoreStream = async (transcriptData, { onScoreComplete, onReportToken, onReportComplete, onError }) => {
  const response = await fetch(`${API_BASE_URL}/report-and-score-stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(transcriptData),
  });
  if (!response.ok) {
    onError?.(response.statusText || 'Report and score failed');
    return;
  }
  await parseSSEStream(response, {
    onEvent: (event, data) => {
      if (event === 'score_complete') onScoreComplete?.(data);
      else if (event === 'report_token') onReportToken?.(data);
      else if (event === 'report_complete') onReportComplete?.(data);
      else if (event === 'error') onError?.(data?.message || 'Unknown error');
    },
  });
};

// --- SUB-COMPONENTS ---

const StepButton = ({ step, active, completed, onClick, disabled, isDark }) => (
  <button
    onClick={onClick}
    disabled={disabled}
    className={`group relative flex items-center gap-3 px-5 py-3 transition-all duration-300 border-2
      ${disabled ? 'opacity-20 cursor-not-allowed' : 'cursor-pointer'}
      ${isDark
        ? active
          ? 'bg-white text-black border-white'
          : 'bg-transparent text-white border-white/20 hover:border-white/40'
        : active
          ? 'bg-black text-white border-black'
          : 'bg-transparent text-black border-black/20 hover:border-black'
      }
    `}
  >
    <div className={`w-6 h-6 flex items-center justify-center text-[10px] font-black border
      ${isDark
        ? active
          ? 'bg-black text-white border-black'
          : completed
            ? 'bg-white text-black border-white'
            : 'bg-transparent border-white/20 text-white/40'
        : active
          ? 'bg-white text-black border-black'
          : completed
            ? 'bg-black text-white border-black'
            : 'bg-transparent border-black/20 text-black/40'
      }
    `}>
      {completed ? <Check size={12} strokeWidth={3} /> : step.id}
    </div>
    <div className="text-left">
      <span
        className={
          'block text-[10px] font-black leading-none uppercase tracking-[0.15em] ' +
          (isDark
            ? active
              ? 'text-black'
              : 'text-white/60'
            : active
              ? 'text-white'
              : 'text-black/60')
        }
      >
        {step.label}
      </span>
    </div>
  </button>
);

const Card = ({ children, title, className = '', delay = 0, badge, icon: Icon }) => {
  const [isVisible, setIsVisible] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setIsVisible(true), delay);
    return () => clearTimeout(timer);
  }, [delay]);

  return (
    <div
      className={`bg-white p-8 border-2 border-black transition-all duration-700 transform 
      ${isVisible ? 'opacity-100 translate-y-0' : 'opacity-0 translate-y-8'} ${className}`}
    >
      {(title || badge) && (
        <div className="flex justify-between items-start mb-6 pb-4 border-b-2 border-black">
          <div>
            {title && <h3 className="text-black text-sm font-black uppercase tracking-[0.15em] flex items-center gap-2">
              {Icon && <Icon size={18} className="text-black" strokeWidth={2.5} />} {title}
            </h3>}
          </div>
          {badge && <span className="bg-black text-white text-[8px] font-black px-3 py-1.5 uppercase tracking-[0.2em]">{badge}</span>}
        </div>
      )}
      {children}
    </div>
  );
};

const Modal = ({ isOpen, onClose, children }) => {
  if (!isOpen) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-6 animate-fadeIn">
      <div className="absolute inset-0 bg-black/98" onClick={onClose} />
      <div className="relative bg-white w-full max-w-6xl h-[90vh] overflow-hidden border-4 border-black flex flex-col animate-scaleIn">
        <div className="flex justify-between items-center p-8 border-b-4 border-black bg-white">
          <div>
            <h2 className="text-2xl font-black text-black uppercase tracking-[0.1em]">Technical Analysis</h2>
            <p className="text-[#4D4D4D] text-xs font-bold uppercase tracking-wider mt-1">Deep-dive into AI compliance parameters</p>
          </div>
          <button onClick={onClose} className="w-12 h-12 flex items-center justify-center hover:bg-black hover:text-white transition-all text-black border-2 border-black">
            <X size={20} strokeWidth={3} />
          </button>
        </div>
        <div className="overflow-y-auto flex-1 p-8 bg-white">
          {children}
        </div>
      </div>
    </div>
  );
};

export default function App() {
  const [activeStep, setActiveStep] = useState(1);
  const [completedSteps, setCompletedSteps] = useState([]);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);

  // Data state
  const [audioFile, setAudioFile] = useState(null);
  const [transcriptData, setTranscriptData] = useState(null);
  const [scoringData, setScoringData] = useState(null);
  const [engagementCurve, setEngagementCurve] = useState(null);
  const [reportData, setReportData] = useState(null);
  const [error, setError] = useState(null);
  const [expandedCategory, setExpandedCategory] = useState(null);
  const [expandedParam, setExpandedParam] = useState(null);
  const [isDark, setIsDark] = useState(true);
  const [reportTab, setReportTab] = useState('engagement');
  const [isHeaderHidden, setIsHeaderHidden] = useState(false);
  const [pipelineStatus, setPipelineStatus] = useState('idle'); // idle | transcribing | done | error
  const [streamingSegments, setStreamingSegments] = useState([]); // [{ speaker, start_time, end_time, text }] while streaming
  const [streamingPendingSegment, setStreamingPendingSegment] = useState(null); // { speaker, start_time, text } or null
  const streamingSpeakerMapRef = useRef({}); // raw id -> "Speaker 1" / "Speaker 2" (stable during stream)
  const [reportScoreStatus, setReportScoreStatus] = useState('idle'); // idle | scoring | reporting | done | error
  const [reportStreamingText, setReportStreamingText] = useState(''); // report text while streaming
  const [agentName, setAgentName] = useState('');
  const [clientName, setClientName] = useState('');
  const [hasNames, setHasNames] = useState(false);
  // Hide header when scrolling down, show when scrolling up / at top
  useEffect(() => {
    let lastScrollY = window.scrollY;

    const handleScroll = () => {
      const currentY = window.scrollY;
      const isScrollingDown = currentY > lastScrollY;

      if (currentY > 80 && isScrollingDown) {
        setIsHeaderHidden(true);
      } else {
        setIsHeaderHidden(false);
      }

      lastScrollY = currentY;
    };

    window.addEventListener('scroll', handleScroll);
    return () => window.removeEventListener('scroll', handleScroll);
  }, []);

  const steps = [
    { id: 1, label: 'Choose Audio' },
    { id: 2, label: 'Transcription' },
    { id: 3, label: 'Report' },
    { id: 4, label: 'AI Scoring' },
  ];

  const maxUnlockedStep = Math.max(...completedSteps, 0) + 1;
  const canNavigateToStep = (id) => {
    // Move UI along with streaming; keep Scoring locked until it is actually DONE.
    if (id === 3) return Boolean(transcriptData) && id <= maxUnlockedStep;
    if (id === 4) return Boolean(scoringData); // don't enable AI Scoring step until complete
    return id <= maxUnlockedStep;
  };

  // Word-boundary spacing when concatenating transcript tokens (matches backend for Tamil/Latin)
  const hasTamilOrIndic = (str) => {
    if (!str) return false;
    for (let i = 0; i < str.length; i++) {
      const c = str.charCodeAt(i);
      if ((c >= 0x0B80 && c <= 0x0BFF) || (c >= 0x0900 && c <= 0x097F) || (c >= 0x0980 && c <= 0x09FF)) return true;
    }
    return false;
  };
  const tokenSeparator = (prevText, nextText) => {
    if (!prevText && !nextText) return '';
    const isIndic = hasTamilOrIndic((prevText || '') + (nextText || ''));
    if (isIndic) {
      if (nextText.startsWith(' ')) return '';
      const prevRstrip = (prevText || '').replace(/\s+$/, '');
      if (prevRstrip && /[.,?!:;)]/.test(prevRstrip.slice(-1))) return ' ';
      if ((prevText || '').endsWith(' ')) return ' ';
      return '';
    }
    if (prevText && !prevText.endsWith(' ')) return ' ';
    return '';
  };

  const handleStepClick = (id) => {
    if (canNavigateToStep(id)) {
      if (id > activeStep) setCompletedSteps(prev => [...new Set([...prev, activeStep])]);
      setActiveStep(id);
    }
  };

  const handleFileSelect = (file) => {
    if (!file) return;
    setAudioFile(file);
    setError(null);
    setPipelineStatus('transcribing');
    setStreamingSegments([]);
    setStreamingPendingSegment(null);
    streamingSpeakerMapRef.current = {};
    setTranscriptData(null);
    setScoringData(null);
    setReportData(null);
    setReportStreamingText('');
    setReportScoreStatus('idle');
    setCompletedSteps([1]);
    setActiveStep(2);
      saveToSupabase(file).then(result => {
    if (result?.call_id) {
      console.log('[apeXaudit] All tables saved — call_id:', result.call_id);
    }
  });
    runTranscribeStream(file, {
      onToken: (data) => {
        const tokens = data.tokens || [];
        const msToSec = (ms) => (ms != null ? (Number(ms) >= 1000 ? Number(ms) / 1000 : Number(ms)) : 0);
        const mapRef = streamingSpeakerMapRef.current;
        tokens.forEach((t) => {
          const id = t.speaker != null ? String(t.speaker) : 'UNKNOWN';
          // Soniox may emit speaker "0" temporarily (unassigned). Do not treat it as a real speaker,
          // otherwise numbering shifts and you can end up with Speaker 1 + Speaker 3.
          if (id === '0') return;
          if (id && !mapRef[id]) {
            mapRef[id] = `Speaker ${Object.keys(mapRef).length + 1}`;
          }
        });

        const finalTokens = tokens.filter((t) => t.is_final && (t.text || '').trim());
        const pendingTokens = tokens.filter((t) => !t.is_final && (t.text || '').trim());

        setStreamingSegments((prev) => {
          if (finalTokens.length === 0) return prev;
          const next = prev.map((s) => ({ ...s, text: s.text || '' }));
          finalTokens.forEach((t) => {
            const raw = (t.text || '').replace(/<end>/g, '');
            if (!raw.trim()) return;
            const speakerIdRaw = t.speaker != null ? String(t.speaker) : 'UNKNOWN';
            const speakerId = speakerIdRaw === '0' ? 'UNKNOWN' : speakerIdRaw;
            const last = next[next.length - 1];
            const speaker = speakerId === 'UNKNOWN'
              ? (last?.speaker || 'UNKNOWN')
              : (mapRef[speakerId] || speakerId);
            const startTime = msToSec(t.start_ms ?? t.start_time);
            const endTime = msToSec(t.end_ms ?? t.end_time);
            if (last && last.speaker === speaker) {
              const sep = tokenSeparator(last.text || '', raw);
              next[next.length - 1] = {
                ...last,
                text: (last.text || '') + sep + raw,
                end_time: endTime || last.end_time,
              };
            } else {
              next.push({ speaker, start_time: startTime, end_time: endTime || startTime, text: raw });
            }
          });
          return next;
        });

        if (pendingTokens.length === 0) {
          setStreamingPendingSegment(null);
        } else {
          const t0 = pendingTokens[0];
          const speakerIdRaw = t0.speaker != null ? String(t0.speaker) : 'UNKNOWN';
          const speakerId = speakerIdRaw === '0' ? 'UNKNOWN' : speakerIdRaw;
          const pendingParts = pendingTokens.map((t) => (t.text || '').replace(/<end>/g, '')).filter((p) => p.trim());
          const pendingText = pendingParts.length === 0 ? '' : pendingParts.reduce((acc, p, i) => acc + (i === 0 ? '' : tokenSeparator(acc, p)) + p, '');
          setStreamingPendingSegment({
            speaker: speakerId === 'UNKNOWN' ? 'UNKNOWN' : (mapRef[speakerId] || speakerId),
            start_time: msToSec(t0.start_ms ?? t0.start_time),
            text: pendingText,
          });
        }
      },
      onTranscriptComplete: (data) => {
        const agent = data.agent_name || '';
        const client = data.client_name || '';
        const hasNames = Boolean(agent || client);
        setAgentName(agent);
        setClientName(client);
        setHasNames(hasNames);
        setTranscriptData({
          transcription_id: data.transcription_id || null,
          transcription: data.transcription || '',
          speaker_segments: data.speaker_segments || [],
          duration: data.duration,
          speaker_count: data.speaker_count,
          agent_name: agent,
          client_name: client,
          has_names: hasNames,
          metadata: data.metadata,
        });
        setStreamingSegments([]);
        setStreamingPendingSegment(null);
        setPipelineStatus('done');
      },
      onError: (message) => {
        setError(message || 'Transcription failed');
        setPipelineStatus('error');
      },
    });
  };

  const handleReportAndScore = async () => {
    if (!transcriptData) return;
    setError(null);
    // Report streams first, scoring runs after.
    setReportScoreStatus('reporting');
    setReportStreamingText('');
    setScoringData(null);
    setReportData(null);
    setCompletedSteps([1, 2]);
    setActiveStep(3);

    await runReportAndScoreStream(
      {
        transcription_id: transcriptData.transcription_id || null,
        transcription: transcriptData.transcription || '',
        speaker_segments: transcriptData.speaker_segments || [],
        duration: transcriptData.duration,
      },
      {
        onScoreComplete: (data) => {
          setScoringData(data);
          if (data?.engagement_curve) setEngagementCurve(data.engagement_curve);
          setReportScoreStatus('done');
          setCompletedSteps([1, 2, 3, 4]);
          setActiveStep(4);
        },
        onReportToken: (data) => {
          if (data.chunk) setReportStreamingText((prev) => prev + data.chunk);
        },
        onReportComplete: (data) => {
          setReportData(data);
          setReportStreamingText('');
          // After report completes, scoring will arrive as score_complete.
          setReportScoreStatus('scoring');
          setCompletedSteps([1, 2, 3]);
          // Keep user on Report while scoring runs; Scoring step unlocks only when complete.
          setActiveStep(3);
        },
        onError: (message) => {
          setError(message || 'Report and score failed');
          setReportScoreStatus('error');
        },
      }
    );
  };

  const handleRunScoring = async () => {
    if (!transcriptData) return;

    setIsProcessing(true);
    setError(null);

    try {
      // Step 2: Score transcript
      const scoreResult = await scoreTranscript({
        transcription: transcriptData.transcription || '',
        speaker_segments: transcriptData.speaker_segments || [],
      });

      setScoringData(scoreResult);

      // Extract engagement curve if available
      if (scoreResult.engagement_curve) {
        setEngagementCurve(scoreResult.engagement_curve);
      }

      // Generate report
      try {
        const reportResult = await generateReport(
          {
            transcription: transcriptData.transcription || '',
            speaker_segments: transcriptData.speaker_segments || [],
          },
          scoreResult
        );
        setReportData(reportResult);
      } catch (reportErr) {
        console.warn('Report generation failed:', reportErr);
        // Continue even if report generation fails
      }

      setCompletedSteps([1, 2]);
      setActiveStep(3);
    } catch (err) {
      setError(err.message || 'Failed to score transcript');
      console.error('Scoring error:', err);
    } finally {
      setIsProcessing(false);
    }
  };

  const nextStep = () => {
    if (activeStep === 1 && audioFile) {
      // Already have file, move to transcription
      setActiveStep(2);
    } else if (activeStep === 2 && transcriptData) {
      // Already have transcript, move to report
      setActiveStep(3);
    } else if (activeStep === 3 && (reportData || reportStreamingText)) {
      // Already have report, move to scoring
      setActiveStep(4);
    } else {
      // Default behavior
      setIsProcessing(true);
      setTimeout(() => {
        setIsProcessing(false);
        setCompletedSteps(prev => [...new Set([...prev, activeStep])]);
        setActiveStep(prev => Math.min(prev + 1, 4));
      }, 1200);
    }
  };

  return (
    <div
      className={
        'min-h-screen flex flex-col overflow-x-hidden font-sans selection:bg-white/20 ' +
        (isDark ? 'bg-black text-white' : 'bg-white text-black')
      }
    >
      {/* HEADER & PIPELINE TRACKER */}
      <header
        className={
          `sticky top-0 z-40 px-8 border-b-4 transition-transform duration-300 ` +
          (isHeaderHidden && activeStep !== 1 ? '-translate-y-full' : 'translate-y-0') +
          ' ' +
          (isDark ? 'bg-black border-white py-4' : 'bg-white border-black py-4')
        }
      >
        <div className="max-w-[1600px] mx-auto flex items-center justify-between">
          <div className="flex items-center gap-4">
            <div className="flex flex-col items-start">
              <div className="h-10 flex items-center">
                {isDark ? (
                  <img
                    src={logoLight}
                    alt="aXtrLabs - The AI Company"
                    className="h-10 w-auto"
                  />
                ) : (
                  <img
                    src={logoDark}
                    alt="aXtrLabs - The AI Company"
                    className="h-10 w-auto"
                  />
                )}
              </div>
              <span className="mt-2 text-[9px] font-black tracking-[0.25em]">
                apeXaudit System
              </span>
            </div>
          </div>

          <nav
            className={
              `flex items-center gap-3 p-2 border-2 ` +
              (isDark ? 'bg-black border-white/20' : 'bg-white border-black/20')
            }
          >
            {steps.map((step) => (
              <StepButton
                key={step.id}
                step={step}
                active={activeStep === step.id}
                completed={completedSteps.includes(step.id)}
                disabled={!canNavigateToStep(step.id)}
                isDark={isDark}
                onClick={() => handleStepClick(step.id)}
              />
            ))}
          </nav>

          <div className="flex items-center gap-6">
            <div className="text-right">
              <p
                className={
                  `text-[8px] font-black uppercase tracking-[0.2em] mb-2 ` +
                  (isDark ? 'text-white/40' : 'text-black/40')
                }
              >
                Session State
              </p>
              <div className="flex items-center gap-2">
                <span
                  className={
                    'px-3 py-1.5 text-[9px] font-black uppercase tracking-[0.2em] border-2 ' +
                    (isDark ? 'border-white text-white' : 'border-black text-black')
                  }
                >
                  {pipelineStatus === 'transcribing'
                    ? 'Transcribing'
                    : reportScoreStatus === 'reporting'
                      ? 'Generating Report'
                      : reportScoreStatus === 'scoring'
                        ? 'AI Scoring'
                        : reportScoreStatus === 'done'
                          ? 'Completed'
                          : pipelineStatus === 'error' || reportScoreStatus === 'error'
                            ? 'Error'
                            : 'Idle'}
                </span>
              </div>
            </div>
            <div className={isDark ? 'h-12 w-[2px] bg-white/20 hidden 2xl:block' : 'h-12 w-[2px] bg-black/20 hidden 2xl:block'} />
            <button
              onClick={() => setIsDark(prev => !prev)}
              className={
                'hidden md:inline-flex items-center px-3 py-1.5 border-2 text-[9px] font-black uppercase tracking-[0.2em] transition-all ' +
                (isDark
                  ? 'border-white text-white hover:bg-white hover:text-black'
                  : 'border-black text-black hover:bg-black hover:text-white')
              }
            >
              {isDark ? 'Light Mode' : 'Dark Mode'}
            </button>
          </div>
        </div>
      </header>

      <main className={`max-w-[1600px] mx-auto relative flex-1 flex flex-col w-full ${activeStep === 1 ? 'p-4' : 'p-8'}`}>

        {/* PROCESSING OVERLAY - only for legacy Run AI Scoring, not for pipeline stream */}
        {isProcessing && pipelineStatus === 'idle' && (
          <div className="absolute inset-0 z-30 bg-black/90 flex items-center justify-center animate-fadeIn">
            <div className="flex flex-col items-center border-4 border-white p-12 bg-black">
              <div className="w-16 h-16 border-4 border-white/20 border-t-white animate-spin mb-6" />
              <p className="text-xs font-black uppercase tracking-[0.3em] text-white">ANALYZING ENGINE DATA</p>
              <div className="w-32 h-1 bg-white/20 mt-4">
                <div className="h-full bg-white animate-pulse" style={{ width: '60%' }} />
              </div>
            </div>
          </div>
        )}

        {/* SECTION 1: TRANSCRIPTION */}
        {activeStep === 2 && (
          <div className="grid grid-cols-12 gap-8">
            <div className="col-span-4 space-y-6">
              <Card title="Source Assets" icon={HardDrive}>
                <div className="space-y-6">
                  <div className="group p-6 bg-[#F8F8F8] border-2 border-black transition-all hover:bg-white">
                    <div className="flex items-center gap-4 mb-5 pb-5 border-b-2 border-black/10">
                      <div className="w-12 h-12 bg-black text-white flex items-center justify-center">
                        <FileAudio size={24} strokeWidth={2.5} />
                      </div>
                      <div className="overflow-hidden flex-1">
                        <p className="text-black font-black text-sm truncate">{audioFile?.name || 'No file selected'}</p>
                        <p className="text-[#4D4D4D] text-[8px] font-black uppercase tracking-[0.2em]">Audio Source</p>
                      </div>
                    </div>
                    {audioFile && (
                      <div className="grid grid-cols-2 gap-3">
                        <div className="p-3 bg-white border border-black/20">
                          <p className="text-[#4D4D4D] text-[8px] font-black uppercase mb-1 tracking-wider">File Size</p>
                          <p className="text-black font-black text-sm">
                            {audioFile.size ? `${(audioFile.size / 1024 / 1024).toFixed(2)} MB` : 'N/A'}
                          </p>
                        </div>
                        <div className="p-3 bg-white border border-black/20">
                          <p className="text-[#4D4D4D] text-[8px] font-black uppercase mb-1 tracking-wider">Format</p>
                          <p className="text-black font-black text-sm">
                            {audioFile.type || audioFile.name?.split('.').pop()?.toUpperCase() || 'N/A'}
                          </p>
                        </div>
                        <div className="p-3 bg-white border border-black/20 col-span-2">
                          <p className="text-[#4D4D4D] text-[8px] font-black uppercase mb-1 tracking-wider">Audio Length</p>
                          <p className="text-black font-black text-sm">
                            {typeof transcriptData?.duration === 'number'
                              ? `${Math.floor(transcriptData.duration / 60)}:${String(Math.floor(transcriptData.duration % 60)).padStart(2, '0')}`
                              : 'N/A'}
                          </p>
                        </div>
                      </div>
                    )}
                  </div>

                  {pipelineStatus === 'transcribing' && (
                    <div className="flex items-center gap-3 text-black text-[10px] font-bold p-3 bg-[#F8F8F8] border border-black/20 animate-pulse">
                      <div className="w-3 h-3 rounded-full bg-black animate-pulse" />
                      Transcribing…
                    </div>
                  )}
                  {(reportScoreStatus === 'scoring' || reportScoreStatus === 'reporting') && (
                    <div className="flex items-center gap-3 text-black text-[10px] font-bold p-3 bg-[#F8F8F8] border border-black/20 animate-pulse">
                      <div className="w-3 h-3 rounded-full bg-black animate-pulse" />
                      {reportScoreStatus === 'scoring' && 'AI Scoring…'}
                      {reportScoreStatus === 'reporting' && 'Generating report…'}
                    </div>
                  )}
                  {transcriptData && (
                    <div className="space-y-2">
                      <h4 className="text-black text-[10px] font-black uppercase tracking-[0.15em] flex items-center gap-2 mb-3 pb-2 border-b-2 border-black">
                        <Activity size={14} className="text-black" strokeWidth={3} /> Pipeline Status
                      </h4>
                      <div className="flex items-center gap-3 text-black text-[10px] font-bold p-3 bg-[#F8F8F8] border border-black/20">
                        <Check size={14} className="text-black" strokeWidth={3} /> Transcription Complete
                      </div>
                      {transcriptData.speaker_segments && transcriptData.speaker_segments.length > 0 && (
                        <div className="flex items-center gap-3 text-black text-[10px] font-bold p-3 bg-[#F8F8F8] border border-black/20">
                          <Check size={14} className="text-black" strokeWidth={3} /> Speaker Diarization ({transcriptData.speaker_segments.length} segments)
                        </div>
                      )}
                      {transcriptData.language_code && (
                        <div className="flex items-center gap-3 text-black text-[10px] font-bold p-3 bg-[#F8F8F8] border border-black/20">
                          <Check size={14} className="text-black" strokeWidth={3} /> Language: {transcriptData.language_code.toUpperCase()}
                        </div>
                      )}
                    </div>
                  )}

                  <button
                    onClick={handleReportAndScore}
                    disabled={!transcriptData || reportScoreStatus === 'scoring' || reportScoreStatus === 'reporting'}
                    className="w-full bg-black text-white py-5 font-black text-xs tracking-[0.2em] uppercase hover:bg-white hover:text-black border-2 border-black transition-all flex items-center justify-center gap-3 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    Generate Report & Score <ArrowRight size={18} strokeWidth={3} />
                  </button>
                </div>
              </Card>
            </div>
            <div className="col-span-8">
              
              <Card title="Interactive Transcript" badge={streamingSegments.length > 0 || streamingPendingSegment ? 'LIVE' : 'SYNCED'} icon={Waves}>
              {hasNames && (
  <div className="mb-4 grid grid-cols-2 gap-3">
    <div className="border-2 border-black bg-[#F8F8F8] px-3 py-2">
      <p className="text-[9px] font-black uppercase tracking-[0.15em] text-[#4D4D4D]">Agent Name</p>
      <p className="text-xs font-black text-black mt-1">{agentName}</p>
    </div>
    <div className="border-2 border-black bg-[#F8F8F8] px-3 py-2">
      <p className="text-[9px] font-black uppercase tracking-[0.15em] text-[#4D4D4D]">Client Name</p>
      <p className="text-xs font-black text-black mt-1">{clientName}</p>
    </div>
  </div>
)}
                <div className="h-[500px] overflow-y-auto pr-4 custom-scrollbar">
                  {(streamingSegments.length > 0 || streamingPendingSegment) ? (
                    <div className="space-y-8">
                      {(() => {
                        const speakerMap = {};
                        let speakerCounter = 1;
                        const getDisplaySpeaker = (raw) => {
                          const key = raw || 'Speaker';
                          if (!speakerMap[key]) {
                            speakerMap[key] = `Speaker ${speakerCounter++}`;
                          }
                          return speakerMap[key];
                        };
                        return streamingSegments.map((segment, i) => {
                          const displaySpeaker = getDisplaySpeaker(segment.speaker);
                          const isAgent = displaySpeaker === 'Speaker 1';
                          return (
                            <div key={i} className="group">
                              <div className="flex items-center justify-between mb-3">
                                <div className="flex items-center gap-3">
                                  <div className={`w-8 h-8 flex shrink-0 items-center justify-center font-black text-xs border-2 ${isAgent ? 'bg-black text-white border-black' : 'bg-white text-black border-black'}`}>
                                    S
                                  </div>
                                  <div>
                                    <span className={`block text-[9px] font-black uppercase tracking-[0.15em] ${isAgent ? 'text-black' : 'text-[#4D4D4D]'}`}>
                                      {displaySpeaker}
                                    </span>
                                  </div>
                                </div>
                                <span className="text-[#4D4D4D] text-[9px] font-mono bg-[#F8F8F8] border border-black/10 px-2 py-1">
                                  [{Math.floor(Number(segment.start_time || 0) / 60)}:{String(Math.floor(Number(segment.start_time || 0) % 60)).padStart(2, '0')}]
                                </span>
                              </div>
                              <p className="text-black text-xs leading-[1.6] font-medium pl-11 border-l-2 border-black/10">
                                {parseMarkdownBold(segment.text || '')}
                              </p>
                            </div>
                          );
                        });
                      })()}
                      {streamingPendingSegment && (
                        <div className="group">
                          <div className="flex items-center justify-between mb-3">
                            <div className="flex items-center gap-3">
                              <div className={`w-8 h-8 flex shrink-0 items-center justify-center font-black text-xs border-2 ${streamingPendingSegment.speaker === 'Speaker 1' ? 'bg-black text-white border-black' : 'bg-white text-black border-black'}`}>
                                S
                              </div>
                              <div>
                                <span className="block text-[9px] font-black uppercase tracking-[0.15em] text-[#4D4D4D]">{streamingPendingSegment.speaker}</span>
                              </div>
                            </div>
                            <span className="text-[#4D4D4D] text-[9px] font-mono bg-[#F8F8F8] border border-black/10 px-2 py-1">
                              [{Math.floor(Number(streamingPendingSegment.start_time || 0) / 60)}:{String(Math.floor(Number(streamingPendingSegment.start_time || 0) % 60)).padStart(2, '0')}]
                            </span>
                          </div>
                          <p className="text-black text-xs leading-[1.6] font-medium pl-11 border-l-2 border-black/10">
                            {parseMarkdownBold(streamingPendingSegment.text)}
                            <span className="inline-block w-2 h-4 bg-black animate-pulse ml-0.5 align-middle" />
                          </p>
                        </div>
                      )}
                    </div>
                  ) : transcriptData && (transcriptData.speaker_segments?.length > 0 || transcriptData.transcription) ? (
                    (() => {
                      const rawSegments = transcriptData.speaker_segments?.length > 0
                        ? transcriptData.speaker_segments
                        : [{ speaker: 'Speaker 1', start_time: 0, end_time: 0, text: transcriptData.transcription || '' }];
                      const speakerMap = {};
                      let speakerCounter = 1;
                      const getDisplaySpeaker = (raw) => {
                        const key = raw || 'Speaker';
                        if (!speakerMap[key]) {
                          speakerMap[key] = `Speaker ${speakerCounter++}`;
                        }
                        return speakerMap[key];
                      };
                      const segments = rawSegments.map((seg) => ({
                        ...seg,
                        speaker: getDisplaySpeaker(seg.speaker),
                      }));
                      return (
                        <div className="space-y-8">
                          {segments.map((segment, i) => {
                            const startSec = segment.start_time != null ? Number(segment.start_time) : 0;
                            const timeStr = `${Math.floor(startSec / 60)}:${String(Math.floor(startSec % 60)).padStart(2, '0')}`;
                            const speaker = segment.speaker || 'Speaker 1';
                            const segmentText = (segment.text || segment.transcript || '').replace(/<end>/g, '').trim();
                            const isAgent = speaker.toLowerCase().includes('agent') || speaker === 'Speaker 1';
                            return (
                              <div key={i} className="group">
                                <div className="flex items-center justify-between mb-3">
                                  <div className="flex items-center gap-3">
                                    <div className={`w-8 h-8 flex shrink-0 items-center justify-center font-black text-xs border-2 ${isAgent ? 'bg-black text-white border-black' : 'bg-white text-black border-black'}`}>
                                      S
                                    </div>
                                    <div>
                                      <span className={`block text-[9px] font-black uppercase tracking-[0.15em] ${isAgent ? 'text-black' : 'text-[#4D4D4D]'}`}>
                                        {speaker}
                                      </span>
                                    </div>
                                  </div>
                                  <span className="text-[#4D4D4D] text-[9px] font-mono bg-[#F8F8F8] border border-black/10 px-2 py-1">[{timeStr}]</span>
                                </div>
                                <p className="text-black text-xs leading-[1.6] font-medium pl-11 border-l-2 border-black/10">
                                  {parseMarkdownBold(segmentText)}
                                </p>
                              </div>
                            );
                          })}
                        </div>
                      );
                    })()
                  ) : pipelineStatus === 'transcribing' && streamingSegments.length === 0 && !streamingPendingSegment ? (
                    <div className="flex flex-col items-center justify-center h-full text-[#4D4D4D]">
                      <div className="w-8 h-8 border-2 border-black/20 border-t-black rounded-full animate-spin mb-4" />
                      <p className="text-sm uppercase tracking-wide">Transcribing in real time…</p>
                      <p className="text-xs mt-2">Then click Generate Report & Score</p>
                    </div>
                  ) : (
                    <div className="flex flex-col items-center justify-center h-full text-[#4D4D4D]">
                      <p className="text-sm uppercase tracking-wide">No transcript available</p>
                      <p className="text-xs mt-2">Choose an audio file to start transcription</p>
                    </div>
                  )}
                </div>
              </Card>
            </div>
          </div>
        )}

        {/* SECTION 2: SCORING */}
        {activeStep === 4 && (
          <div className="grid grid-cols-12 gap-8">
            <div className="col-span-7">
              <Card title="Compliance Index" badge="v4.2" icon={ShieldCheck}>
                <div className="flex flex-col items-center justify-center py-6">
                  <div className="relative flex items-center justify-center mb-5 border-4 border-black p-8 bg-white">
                    <div className="flex flex-col items-center justify-center">
                      <span className="text-[72px] font-black text-black tracking-tighter leading-none">
                        {scoringData ? Math.round(scoringData.percentage || 0) : 76}
                      </span>
                      <div className="flex items-center gap-2 bg-black px-3 py-1 mt-3">
                        <Activity size={10} className="text-white" strokeWidth={3} />
                        <span className="text-white font-black text-[8px] uppercase tracking-[0.2em]">
                          Score: {scoringData ? `${scoringData.total_score || 0}/${scoringData.total_points || 100}` : 'N/A'}
                        </span>
                      </div>
                    </div>
                  </div>
                  <div className="w-full bg-black text-white px-5 py-3.5 flex items-center gap-3 border-2 border-black">
                    <div className="w-6 h-6 bg-white flex items-center justify-center text-black">
                      <Check size={14} strokeWidth={3} />
                    </div>
                    <div>
                      <p className="font-black text-[9px] uppercase leading-none mb-0.5">AUDIT PROTOCOL MET</p>
                      <p className="text-[8px] font-bold opacity-70 uppercase tracking-wider">
                        {scoringData?.rubric_title || 'High-grade resolution accuracy'}
                      </p>
                    </div>
                  </div>
                </div>
              </Card>
            </div>
            <div className="col-span-5">
              <Card title="Metric Distribution" icon={Activity} className="h-full">
                <div className="flex flex-col justify-between h-[400px]">
                  <div className="space-y-6">
                    {scoringData && scoringData.category_scores ? (
                      <div className="space-y-4">
                        {Object.values(scoringData.category_scores).map((category, i) => {
                          const percentage = category.max_points ? ((category.score || 0) / category.max_points * 100).toFixed(0) : 0;
                          return (
                            <div key={i} className="group cursor-default">
                              <div className="flex items-center justify-between mb-2">
                                <span className="text-[9px] font-black uppercase text-black tracking-[0.15em]">{category.name}</span>
                                <span className="text-xs font-black text-black">{percentage}%</span>
                              </div>
                              <div className="w-full h-2 bg-[#E0E0E0] overflow-hidden">
                                <div className="h-full bg-black transition-all duration-1000" style={{ width: `${percentage}%` }} />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    ) : scoringData && scoringData.criteria_scores && scoringData.criteria_scores.length > 0 ? (
                      <div className="space-y-4">
                        {scoringData.criteria_scores.map((param, i) => {
                          const percentage = param.max_points ? ((param.points_awarded || param.score || 0) / param.max_points * 100).toFixed(0) : 0;
                          return (
                            <div key={i} className="group cursor-default">
                              <div className="flex items-center justify-between mb-2">
                                <span className="text-[9px] font-black uppercase text-black tracking-[0.15em]">{param.name || param.id}</span>
                                <span className="text-xs font-black text-black">{percentage}%</span>
                              </div>
                              <div className="w-full h-2 bg-[#E0E0E0] overflow-hidden">
                                <div className="h-full bg-black transition-all duration-1000" style={{ width: `${percentage}%` }} />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>

                  <div className="space-y-3">
                    <button
                      onClick={() => setIsModalOpen(true)}
                      className="w-full border-2 border-black text-black py-4 font-black text-[10px] uppercase tracking-[0.2em] hover:bg-black hover:text-white transition-all flex items-center justify-center gap-3"
                    >
                      <BarChart3 size={18} strokeWidth={2.5} /> Inspect Metrics
                    </button>
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() => {
                          if (!transcriptData || !scoringData || !reportData) return;
                          const pack = {
                            transcript: transcriptData,
                            scoring: scoringData,
                            report: reportData,
                            engagement: engagementCurve || scoringData?.engagement_curve,
                          };
                          const detailedScoringHtml = (() => {
                            if (!scoringData) return '<p>No scoring data available.</p>';
                            if (scoringData.category_scores) {
                              return Object.values(scoringData.category_scores)
                                .map((cat) => {
                                  const params = (cat.parameters || [])
                                    .map(
                                      (p) =>
                                        `<li><strong>${p.name}</strong>: ${p.points_awarded || p.score || 0}/${p.max_points || 0
                                        }</li>`
                                    )
                                    .join('');
                                  return `
                                    <h3>${cat.name} (${cat.score || 0}/${cat.max_points || 0})</h3>
                                    ${params ? `<ul>${params}</ul>` : ''}
                                  `;
                                })
                                .join('');
                            }
                            if (Array.isArray(scoringData.criteria_scores) && scoringData.criteria_scores.length > 0) {
                              const items = scoringData.criteria_scores
                                .map(
                                  (p) =>
                                    `<li><strong>${p.name || p.id}</strong>: ${p.points_awarded || p.score || 0}/${p.max_points || 0
                                    }</li>`
                                )
                                .join('');
                              return `<ul>${items}</ul>`;
                            }
                            return '<p>No detailed scoring breakdown available.</p>';
                          })();
                          const win = window.open('', '_blank');
                          if (!win) return;
                          win.document.write(`
                            <html>
                              <head>
                                <title>Audit Report</title>
                                <style>
                                  body { font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; padding: 24px; line-height: 1.6; }
                                  h1, h2, h3 { margin: 0 0 8px; }
                                  .section { margin-bottom: 24px; }
                                </style>
                              </head>
                              <body>
                                <h1>Audit Report</h1>
                                <div class="section">
                                  <h2>Overall Summary</h2>
                                  <p>${(reportData.summaries?.overall_summary || '').replace(/\n/g, '<br/>')}</p>
                                </div>
                                <div class="section">
                                  <h2>Agent Summary (Logic Trace)</h2>
                                  ${reportData.summaries?.agent_summary?.overview ? `<p>${(reportData.summaries.agent_summary.overview || '').replace(/\n/g, '<br/>')}</p>` : ''}
                                  <h3>Well Performed</h3>
                                  <ul>
                                    ${(reportData.summaries?.agent_summary?.well_performed || [])
                              .map((item) => `<li>${item}</li>`)
                              .join('')}
                                  </ul>
                                  <h3>Areas of Improvement</h3>
                                  <ul>
                                    ${(reportData.summaries?.agent_summary?.areas_of_improvement || [])
                              .map((item) => `<li>${item}</li>`)
                              .join('')}
                                  </ul>
                                </div>
                                <div class="section">
                                  <h2>Client Summary</h2>
                                  <p>${(reportData.summaries?.client_summary || '').replace(/\n/g, '<br/>')}</p>
                                </div>
                                <div class="section">
                                  <h2>Scoring Snapshot</h2>
                                  <p><strong>Total:</strong> ${scoringData.total_score || 0}/${scoringData.total_points || 100} (${Math.round(scoringData.percentage || 0)}%)</p>
                                </div>
                                <div class="section">
                                  <h2>Sentiment Analysis</h2>
                                  <p><strong>Core Sentiment:</strong> ${(engagementCurve || scoringData.engagement_curve || {}).core_sentiment || 'N/A'
                            }</p>
                                  ${(engagementCurve || scoringData.engagement_curve || {}).engagement_summary
                              ? `<p>${((engagementCurve || scoringData.engagement_curve).engagement_summary || '').replace(/\n/g, '<br/>')}</p>`
                              : ''
                            }
                                </div>
                                <div class="section">
                                  <h2>Detailed Scoring</h2>
                                  ${detailedScoringHtml}
                                </div>
                              </body>
                            </html>
                          `);
                          win.document.close();
                          win.focus();
                          win.print();
                        }}
                        className="flex-1 bg-black text-white py-5 font-black text-[10px] tracking-[0.2em] uppercase hover:bg-white hover:text-black border-2 border-black transition-all flex items-center justify-center gap-3 disabled:opacity-50 disabled:cursor-not-allowed"
                        disabled={!transcriptData || !scoringData || !reportData}
                      >
                        Download Report (PDF) <FileText size={18} strokeWidth={2.5} />
                      </button>
                      <button
                        onClick={async () => {
                          if (!transcriptData || !scoringData || !reportData) return;
                          const pack = {
                            transcript: transcriptData,
                            scoring: scoringData,
                            report: reportData,
                            engagement: engagementCurve || scoringData?.engagement_curve,
                          };
                          try {
                            await navigator.clipboard.writeText(JSON.stringify(pack, null, 2));
                          } catch (err) {
                            console.error('Failed to copy JSON:', err);
                          }
                        }}
                        className="w-12 h-12 flex items-center justify-center border-2 border-black bg-white text-black hover:bg-black hover:text-white transition-all disabled:opacity-50 disabled:cursor-not-allowed"
                        disabled={!transcriptData || !scoringData || !reportData}
                        title="Copy full scoring + analysis + report as JSON"
                      >
                        <Clipboard size={18} strokeWidth={2.5} />
                      </button>
                    </div>
                  </div>
                </div>
              </Card>
            </div>
          </div>
        )}

        {/* SECTION 3: REPORT */}
        {activeStep === 3 && (
          <div className="grid grid-cols-12 gap-8">
            {/* Left: Tabs */}
            <div className="col-span-3">
              <Card title="Report Views" delay={100} icon={Activity}>
                <div className="flex flex-col gap-3">
                  {[
                    { id: 'engagement', label: 'Engagement Curve', icon: Activity },
                    { id: 'agent', label: 'Agent Scorecard', icon: User },
                    { id: 'client', label: 'Client Outcome', icon: Waves },
                  ].map((tab) => {
                    const IconCmp = tab.icon;
                    const isActive = reportTab === tab.id;
                    return (
                      <button
                        key={tab.id}
                        onClick={() => setReportTab(tab.id)}
                        className={`w-full flex items-center justify-between px-4 py-3 border-2 text-left text-[10px] font-black uppercase tracking-[0.15em] transition-all ${isActive
                          ? 'bg-black text-white border-black'
                          : 'bg-white text-black border-black/20 hover:border-black'
                          }`}
                      >
                        <span className="flex items-center gap-2">
                          <IconCmp size={14} strokeWidth={2.5} />
                          {tab.label}
                        </span>
                        {isActive && <span className="text-[8px] opacity-70">ACTIVE</span>}
                      </button>
                    );
                  })}
                </div>
              </Card>
            </div>

            {/* Right: Content */}
            <div className="col-span-9">
              {reportTab === 'engagement' && (
                <Card title="Engagement Curve" delay={100} badge="AI-GENERATED" icon={Activity}>
                  <div className="space-y-6">
                    {reportStreamingText ? (
                      <div className="p-4 bg-[#F8F8F8] border-2 border-black/20">
                        <p className="text-[9px] font-black uppercase tracking-wider text-[#4D4D4D] mb-2">Report streaming…</p>
                        <p className="text-black text-xs leading-[1.6] font-medium whitespace-pre-wrap font-mono">
                          {reportStreamingText}
                          <span className="inline-block w-2 h-4 bg-black animate-pulse ml-0.5 align-middle" />
                        </p>
                      </div>
                    ) : reportData?.summaries?.overall_summary ? (
                      <div>
                        <h4 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Overall Summary</h4>
                        <p className="text-black font-medium leading-[1.6] text-xs">
                          {reportData.summaries.overall_summary}
                        </p>
                      </div>
                    ) : engagementCurve?.engagement_summary || scoringData?.engagement_curve?.engagement_summary ? (
                      <div>
                        <h4 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Overall Summary</h4>
                        <p className="text-black font-medium leading-[1.6] text-xs">
                          {engagementCurve?.engagement_summary || scoringData?.engagement_curve?.engagement_summary}
                        </p>
                      </div>
                    ) : null}
                    <div className="p-6 bg-black border-2 border-black">
                      <div className="flex items-center justify-between mb-4">
                        <span className="text-white/60 text-[8px] font-black uppercase tracking-[0.2em]">
                          Sentiment Trace
                        </span>
                        <div className="flex gap-1">
                          <span className="w-2 h-2 bg-white animate-pulse" />
                          <span className="w-2 h-2 bg-white/30" />
                        </div>
                      </div>
                      {(() => {
                        const trace = engagementCurve?.sentiment_trace ||
                          scoringData?.engagement_curve?.sentiment_trace || [];
                        const labels = engagementCurve?.time_labels ||
                          scoringData?.engagement_curve?.time_labels || [];
                        if (trace.length === 0) {
                          return (
                            <div className="h-32 flex items-center justify-center text-white/40 text-[9px] font-black uppercase tracking-wider">
                              Awaiting analysis
                            </div>
                          );
                        }
                        const W = 400, H = 100, padX = 0, padY = 8;
                        const points = trace.map((v, i) => ({
                          x: padX + (i / Math.max(trace.length - 1, 1)) * (W - 2 * padX),
                          y: padY + ((100 - v) / 100) * (H - 2 * padY),
                        }));
                        // Build smooth cubic bezier path
                        let d = `M${points[0].x},${points[0].y}`;
                        for (let i = 0; i < points.length - 1; i++) {
                          const p0 = points[Math.max(i - 1, 0)];
                          const p1 = points[i];
                          const p2 = points[i + 1];
                          const p3 = points[Math.min(i + 2, points.length - 1)];
                          const tension = 0.3;
                          const cp1x = p1.x + (p2.x - p0.x) * tension;
                          const cp1y = p1.y + (p2.y - p0.y) * tension;
                          const cp2x = p2.x - (p3.x - p1.x) * tension;
                          const cp2y = p2.y - (p3.y - p1.y) * tension;
                          d += ` C${cp1x},${cp1y} ${cp2x},${cp2y} ${p2.x},${p2.y}`;
                        }
                        const fillD = d + ` L${points[points.length - 1].x},${H} L${points[0].x},${H} Z`;
                        // Show subset of labels to avoid clutter
                        const labelIndices = labels.length <= 5
                          ? labels.map((_, i) => i)
                          : [0, Math.floor(labels.length / 4), Math.floor(labels.length / 2), Math.floor(3 * labels.length / 4), labels.length - 1];
                        return (
                          <div>
                            <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-28" preserveAspectRatio="none">
                              <defs>
                                <linearGradient id="engGrad" x1="0" y1="0" x2="0" y2="1">
                                  <stop offset="0%" stopColor="white" stopOpacity="0.35" />
                                  <stop offset="100%" stopColor="white" stopOpacity="0.02" />
                                </linearGradient>
                              </defs>
                              {/* Grid lines */}
                              {[25, 50, 75].map((pct) => {
                                const gy = padY + ((100 - pct) / 100) * (H - 2 * padY);
                                return <line key={pct} x1={0} y1={gy} x2={W} y2={gy} stroke="rgba(255,255,255,0.08)" strokeWidth="0.5" />;
                              })}
                              {/* Fill area */}
                              <path d={fillD} fill="url(#engGrad)" />
                              {/* Line */}
                              <path d={d} fill="none" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
                                style={{ vectorEffect: 'non-scaling-stroke' }} />
                              {/* Dots */}
                              {points.map((p, i) => (
                                <g key={i}>
                                  <circle cx={p.x} cy={p.y} r="4" fill="black" stroke="white" strokeWidth="1.5"
                                    style={{ vectorEffect: 'non-scaling-stroke' }} opacity="0" className="hover:opacity-100 transition-opacity" />
                                  <circle cx={p.x} cy={p.y} r="2.5" fill="white" opacity="0.6"
                                    style={{ vectorEffect: 'non-scaling-stroke' }} />
                                </g>
                              ))}
                            </svg>
                            <div className="flex justify-between mt-2 text-[7px] font-black text-white/40 uppercase tracking-[0.2em]">
                              {labelIndices.map((idx) => (
                                <span key={idx}>{labels[idx] || ''}</span>
                              ))}
                            </div>
                          </div>
                        );
                      })()}
                    </div>
                    <div className="flex items-center justify-between pt-4 border-t-2 border-black/10">
                      <span className="text-[#4D4D4D] text-[8px] font-black uppercase tracking-[0.15em]">
                        Core Sentiment
                      </span>
                      <span className="bg-black text-white px-3 py-1.5 text-[8px] font-black border border-black uppercase tracking-wider">
                        {engagementCurve?.core_sentiment || scoringData?.engagement_curve?.core_sentiment || 'N/A'}
                      </span>
                    </div>
                  </div>
                </Card>
              )}

              {reportTab === 'agent' && (
                <Card title="Agent Scorecard" delay={100} badge="AUDIT" icon={User}>
                  <div className="space-y-6">
                    {reportData?.summaries?.agent_summary?.overview && (
                      <div className="p-4 bg-white border-2 border-black/20">
                        <h4 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2 flex items-center gap-2 border-b-2 border-black pb-2">
                          <Activity size={14} strokeWidth={3} /> Agent Overview
                        </h4>
                        <p className="text-black text-xs leading-[1.6]">
                          {reportData.summaries.agent_summary.overview}
                        </p>
                      </div>
                    )}
                    {reportData?.summaries?.agent_summary?.well_performed &&
                      reportData.summaries.agent_summary.well_performed.length > 0 && (
                        <div>
                          <h4 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-3 flex items-center gap-2 border-b-2 border-black pb-2">
                            <Check size={16} strokeWidth={3} /> Core Competencies
                          </h4>
                          <ul className="space-y-2">
                            {reportData.summaries.agent_summary.well_performed.map((item, i) => (
                              <li
                                key={i}
                                className="flex items-center gap-3 text-black text-[11px] font-bold p-3 bg-[#F8F8F8] border border-black/20"
                              >
                                <div className="w-1.5 h-1.5 bg-black" />
                                <span>{parseMarkdownBold(item)}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    {reportData?.summaries?.agent_summary?.areas_of_improvement &&
                      reportData.summaries.agent_summary.areas_of_improvement.length > 0 && (
                        <div>
                          <h4 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-3 flex items-center gap-2 border-b-2 border-black pb-2">
                            <X size={16} strokeWidth={3} /> Improvements
                          </h4>
                          <ul className="space-y-2">
                            {reportData.summaries.agent_summary.areas_of_improvement.map((item, i) => (
                              <li
                                key={i}
                                className="flex items-center gap-3 text-black text-[11px] font-bold p-3 bg-white border-2 border-black/30"
                              >
                                <div className="w-1.5 h-1.5 bg-black" />
                                <span>{parseMarkdownBold(item)}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    {(!reportData?.summaries?.agent_summary ||
                      (!reportData.summaries.agent_summary.well_performed?.length &&
                        !reportData.summaries.agent_summary.areas_of_improvement?.length)) && (
                        <div className="text-center py-10 text-[#4D4D4D] text-sm uppercase tracking-wide">
                          No agent summary available
                        </div>
                      )}
                  </div>
                </Card>
              )}

              {reportTab === 'client' && (
                <Card title="Client Outcome" delay={100} badge="RETENTION" icon={Waves}>
                  <div className="space-y-6">
                    {reportData?.summaries?.client_summary && (
                      <div className="relative p-5 bg-[#F8F8F8] border-l-4 border-black">
                        <p className="text-black text-xs leading-[1.6] font-medium relative z-10">
                          {reportData.summaries.client_summary}
                        </p>
                      </div>
                    )}
                    {scoringData && (
                      <div className="grid grid-cols-2 gap-3">
                        <div className="p-4 bg-white border-2 border-black/20 text-center">
                          <p className="text-[#4D4D4D] text-[8px] font-black uppercase tracking-wider mb-1">
                            Score
                          </p>
                          <p className="text-black font-black text-xs">
                            {scoringData.total_score || 0}/{scoringData.total_points || 100}
                          </p>
                        </div>
                        <div className="p-4 bg-white border-2 border-black/20 text-center">
                          <p className="text-[#4D4D4D] text-[8px] font-black uppercase tracking-wider mb-1">
                            Percentage
                          </p>
                          <p className="text-black font-black text-xs">
                            {Math.round(scoringData.percentage || 0)}%
                          </p>
                        </div>
                      </div>
                    )}
                    <button
                      onClick={() => {
                        const data = {
                          transcript: transcriptData,
                          scoring: scoringData,
                          report: reportData,
                          engagement: engagementCurve || scoringData?.engagement_curve,
                        };
                        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url;
                        a.download = `audit-report-${Date.now()}.json`;
                        a.click();
                        URL.revokeObjectURL(url);
                      }}
                      className="w-full bg-black text-white py-4 font-black text-[9px] uppercase tracking-[0.2em] hover:bg-white hover:text-black border-2 border-black transition-all flex items-center justify-center gap-3"
                    >
                      <Download size={16} strokeWidth={2.5} /> Export Analysis Pack
                    </button>
                  </div>
                </Card>
              )}
            </div>
          </div>
        )}

        {/* STEP 1: WELCOME SCREEN */}
        {activeStep === 1 && (
          <div className="flex flex-col items-center justify-center flex-1 py-4 lg:py-8 animate-fadeIn">
            <h1
              className={
                'text-3xl md:text-4xl lg:text-5xl font-black mb-4 tracking-tighter text-center leading-none ' +
                (isDark ? 'text-white' : 'text-black')
              }
            >
              apeXaudit <span className="block mt-1 italic opacity-80 text-2xl lg:text-3xl uppercase tracking-widest">Governance Layer</span>
            </h1>
            <p
              className={
                'mb-6 text-center max-w-2xl text-[10px] md:text-[11px] font-bold leading-relaxed uppercase tracking-wide ' +
                (isDark ? 'text-white/60' : 'text-black/60')
              }
            >
              Evidence-grade Real Estate Pre-Sales Governance auditing 100% of calls in minutes.
              <span className="block mt-1">Enforce execution. Ensure Compliance. Eliminate Revenue Leakage.</span>
            </p>

            <div className="flex flex-col items-center gap-4 mb-10">
              <label
                className={
                  'px-12 py-4 font-black text-[11px] tracking-[0.2em] uppercase border-4 transition-all flex items-center gap-4 cursor-pointer ' +
                  (isDark
                    ? 'bg-white text-black border-white hover:bg-black hover:text-white'
                    : 'bg-black text-white border-black hover:bg-white hover:text-black')
                }
              >
                <FileAudio size={18} strokeWidth={3} /> Upload Audit Assets
                <input
                  type="file"
                  accept="audio/*,.wav,.mp3,.m4a"
                  onChange={(e) => {
                    const f = e.target.files[0];
                    if (f) handleFileSelect(f);
                    setAgentName('');
                    setClientName('');
                    setHasNames(false);
                  }}
                  className="hidden"
                />
              </label>
              {audioFile && (
                <p className={'text-[10px] uppercase tracking-wide ' + (isDark ? 'text-white/60' : 'text-black/60')}>
                  Selected: {audioFile.name} — Analyzing pipeline...
                </p>
              )}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 w-full max-w-[1200px]">
              <div className={`p-6 border-2 ${isDark ? 'border-white/10' : 'border-black/5'} bg-transparent`}>
                <div className="mb-3">
                  <h3 className="font-black text-[10px] uppercase tracking-[0.15em]">100% Coverage</h3>
                </div>
                <p className={`text-[9px] leading-relaxed uppercase font-bold ${isDark ? 'text-white/50' : 'text-black/50'}`}>
                  Human QA audits 5-20% due to cost. apeXaudit audits 100% on-demand.
                  Zero blind-spots, dispute-proof evidence-grade timestamping.
                </p>
              </div>

              <div className={`p-6 border-2 ${isDark ? 'border-white/10' : 'border-black/5'} bg-transparent`}>
                <div className="mb-3">
                  <h3 className="font-black text-[10px] uppercase tracking-[0.15em]">Execution Discipline</h3>
                </div>
                <p className={`text-[9px] leading-relaxed uppercase font-bold ${isDark ? 'text-white/50' : 'text-black/50'}`}>
                  Automatic CTA enforcement and site-visit slot discipline. Classifies Hot/Warm/Cold leads
                  based on budget, timeline, and disposition.
                </p>
              </div>

              <div className={`p-6 border-2 ${isDark ? 'border-white/10' : 'border-black/5'} bg-transparent`}>
                <div className="mb-3">
                  <h3 className="font-black text-[10px] uppercase tracking-[0.15em]">Deep Integrations</h3>
                </div>
                <p className={`text-[9px] leading-relaxed uppercase font-bold ${isDark ? 'text-white/50' : 'text-black/50'}`}>
                  Bi-directional CRM sync with Sell.Do, Zoho, and Salesforce.
                  Direct data streaming to Power BI and Tableau for 100% truth reporting.
                </p>
              </div>
            </div>
          </div>
        )}

      </main>

      {/* MODAL: TECHNICAL FINDINGS */}
      <Modal isOpen={isModalOpen} onClose={() => setIsModalOpen(false)}>
        <div className="flex gap-8 mb-8 border-b-2 border-black">
          <button
            className="pb-4 font-black text-[10px] tracking-[0.2em] uppercase flex items-center gap-2 text-black border-b-4 border-black"
          >
            <BarChart3 size={16} strokeWidth={2.5} /> Neural Markers
          </button>
        </div>

        <div className="space-y-8 animate-fadeIn">
          {scoringData && scoringData.category_scores ? (
            // Use category_scores structure: main parameters with sub-parameters
            Object.values(scoringData.category_scores).map((category, i) => {
              const categoryKey = `category-${i}-${category.name}`;
              const isCategoryExpanded = expandedCategory === categoryKey;
              const hasSubParams = category.parameters && category.parameters.length > 0;

              return (
                <div key={i} className="space-y-6">
                  {/* Main Parameter Header */}
                  <div
                    className="flex items-center gap-3 border-b-2 border-black pb-3 cursor-pointer"
                    onClick={() => hasSubParams && setExpandedCategory(isCategoryExpanded ? null : categoryKey)}
                  >
                    <div className="w-1 h-6 bg-black" />
                    <div className="flex-1 flex items-center justify-between">
                      <h4 className="font-black text-black uppercase tracking-[0.2em] text-[10px]">{category.name}</h4>
                      <div className="flex items-center gap-3">
                        <div className="text-right">
                          <span className="font-black text-black text-sm leading-none">{category.score || 0}</span>
                          <span className="text-xs text-[#B3B3B3] font-bold ml-1">/{category.max_points || 0}</span>
                        </div>
                        {hasSubParams && (
                          <ArrowRight
                            size={14}
                            className={`text-black transition-transform duration-300 ${isCategoryExpanded ? 'rotate-90' : ''}`}
                            strokeWidth={2.5}
                          />
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Sub-Parameters Grid */}
                  {hasSubParams && isCategoryExpanded && (
                    <div className="grid grid-cols-2 gap-6 items-start animate-fadeIn">
                      {category.parameters.map((param, j) => {
                        const paramKey = `${categoryKey}-param-${j}-${param.id || param.name}`;
                        const isExpanded = expandedParam === paramKey;
                        return (
                          <div
                            key={j}
                            className="bg-white border-2 border-black/20 hover:border-black transition-all flex flex-col"
                          >
                            <div
                              className="p-6 cursor-pointer flex-shrink-0"
                              onClick={(e) => {
                                e.stopPropagation();
                                setExpandedParam(isExpanded ? null : paramKey);
                              }}
                            >
                              <div className="flex items-center justify-between mb-4">
                                <span className="text-black font-black text-sm">{param.name}</span>
                                <div className="flex items-center gap-2">
                                  <div className="text-right">
                                    <span className="font-black text-black text-xl leading-none">{param.points_awarded || param.score || 0}</span>
                                    <span className="text-xs text-[#B3B3B3] font-bold ml-1">/{param.max_points || 0}</span>
                                  </div>
                                  <ArrowRight
                                    size={16}
                                    className={`text-black transition-transform duration-300 ${isExpanded ? 'rotate-90' : ''}`}
                                    strokeWidth={2.5}
                                  />
                                </div>
                              </div>
                              <div className="w-full h-2 bg-[#E0E0E0] overflow-hidden">
                                <div
                                  className="bg-black h-full transition-all duration-1000 delay-500"
                                  style={{ width: `${param.max_points ? ((param.points_awarded || param.score || 0) / param.max_points * 100) : 0}%` }}
                                />
                              </div>
                            </div>
                            {isExpanded && (param.rationale || param.evidence || param.validation_notes) && (
                              <div className="border-t-2 border-black/20 p-6 space-y-4 animate-fadeIn flex-1 overflow-y-auto max-h-[400px]">
                                {param.rationale && (
                                  <div>
                                    <h5 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Rationale</h5>
                                    <p className="text-black text-xs leading-[1.7] font-medium whitespace-pre-wrap">{param.rationale}</p>
                                  </div>
                                )}
                                {param.evidence && Array.isArray(param.evidence) && param.evidence.length > 0 && (
                                  <div>
                                    <h5 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Evidence</h5>
                                    <ul className="space-y-2">
                                      {param.evidence.map((evidence, idx) => (
                                        <li key={idx} className="text-black text-xs leading-[1.6] font-medium border-l-2 border-black/20 pl-3">
                                          {evidence}
                                        </li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                {param.validation_notes && (
                                  <div>
                                    <h5 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Validation Notes</h5>
                                    <p className="text-black text-xs leading-[1.7] font-medium whitespace-pre-wrap">{param.validation_notes}</p>
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })
          ) : scoringData && scoringData.criteria_scores ? (
            // Fallback: Group by category if available, otherwise show all parameters
            (() => {
              const categories = {};
              scoringData.criteria_scores.forEach(param => {
                const categoryName = param.category || 'Parameters';
                if (!categories[categoryName]) {
                  categories[categoryName] = [];
                }
                categories[categoryName].push(param);
              });

              return Object.entries(categories).map(([categoryName, params], i) => (
                <div key={i} className="space-y-6">
                  <div className="flex items-center gap-3 border-b-2 border-black pb-3">
                    <div className="w-1 h-6 bg-black" />
                    <h4 className="font-black text-black uppercase tracking-[0.2em] text-[10px]">{categoryName}</h4>
                  </div>
                  <div className="grid grid-cols-2 gap-6 items-start">
                    {params.map((param, j) => {
                      const paramKey = `${i}-${j}-${param.id || param.name}`;
                      const isExpanded = expandedParam === paramKey;
                      return (
                        <div
                          key={j}
                          className="bg-white border-2 border-black/20 hover:border-black transition-all flex flex-col"
                        >
                          <div
                            className="p-6 cursor-pointer flex-shrink-0"
                            onClick={() => setExpandedParam(isExpanded ? null : paramKey)}
                          >
                            <div className="flex items-center justify-between mb-4">
                              <span className="text-black font-black text-sm">{param.name}</span>
                              <div className="flex items-center gap-2">
                                <div className="text-right">
                                  <span className="font-black text-black text-xl leading-none">{param.points_awarded || param.score || 0}</span>
                                  <span className="text-xs text-[#B3B3B3] font-bold ml-1">/{param.max_points || 0}</span>
                                </div>
                                <ArrowRight
                                  size={16}
                                  className={`text-black transition-transform duration-300 ${isExpanded ? 'rotate-90' : ''}`}
                                  strokeWidth={2.5}
                                />
                              </div>
                            </div>
                            <div className="w-full h-2 bg-[#E0E0E0] overflow-hidden">
                              <div
                                className="bg-black h-full transition-all duration-1000 delay-500"
                                style={{ width: `${param.max_points ? ((param.points_awarded || param.score || 0) / param.max_points * 100) : 0}%` }}
                              />
                            </div>
                          </div>
                          {isExpanded && (param.rationale || param.evidence || param.validation_notes) && (
                            <div className="border-t-2 border-black/20 p-6 space-y-4 animate-fadeIn flex-1 overflow-y-auto max-h-[400px]">
                              {param.rationale && (
                                <div>
                                  <h5 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Rationale</h5>
                                  <p className="text-black text-xs leading-[1.7] font-medium whitespace-pre-wrap">{param.rationale}</p>
                                </div>
                              )}
                              {param.evidence && Array.isArray(param.evidence) && param.evidence.length > 0 && (
                                <div>
                                  <h5 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Evidence</h5>
                                  <ul className="space-y-2">
                                    {param.evidence.map((evidence, idx) => (
                                      <li key={idx} className="text-black text-xs leading-[1.6] font-medium border-l-2 border-black/20 pl-3">
                                        {evidence}
                                      </li>
                                    ))}
                                  </ul>
                                </div>
                              )}
                              {param.validation_notes && (
                                <div>
                                  <h5 className="text-black text-[9px] font-black uppercase tracking-[0.15em] mb-2">Validation Notes</h5>
                                  <p className="text-black text-xs leading-[1.7] font-medium whitespace-pre-wrap">{param.validation_notes}</p>
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ));
            })()
          ) : (
            <div className="text-center py-8 text-[#4D4D4D] text-sm uppercase tracking-wide">
              No scoring data available. Run AI Scoring first.
            </div>
          )}
        </div>
      </Modal>

      {/* STYLES */}
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap');
        
        @keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
        @keyframes scaleIn { from { opacity: 0; transform: scale(0.98); } to { opacity: 1; transform: scale(1); } }
        @keyframes slideUp { from { opacity: 0; transform: translateY(30px); } to { opacity: 1; transform: translateY(0); } }
        @keyframes pulse-slow { 0%, 100% { opacity: 1; } 50% { opacity: 0.85; } }
        
        .animate-fadeIn { animation: fadeIn 0.3s ease-out forwards; }
        .animate-scaleIn { animation: scaleIn 0.5s cubic-bezier(0.16, 1, 0.3, 1) forwards; }
        .animate-slideUp { animation: slideUp 0.8s cubic-bezier(0.16, 1, 0.3, 1) forwards; }
        .animate-pulse-slow { animation: pulse-slow 2s ease-in-out infinite; }
        
        .custom-scrollbar::-webkit-scrollbar { width: 6px; }
        .custom-scrollbar::-webkit-scrollbar-track { background: #F8F8F8; border-left: 1px solid #E0E0E0; }
        .custom-scrollbar::-webkit-scrollbar-thumb { background: #000000; border: 1px solid #000000; }
        .custom-scrollbar::-webkit-scrollbar-thumb:hover { background: #4D4D4D; }

        body { 
          font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
          -webkit-font-smoothing: antialiased;
          -moz-osx-font-smoothing: grayscale;
        }
      `}</style>
    </div>
  );
}