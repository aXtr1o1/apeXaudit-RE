import React from 'react'
import './App.css'

const API_BASE = process.env.REACT_APP_API_BASE || 'http://localhost:8000'
const THEME_KEY = 'gsq_theme' // localStorage key

function App() {
  const [audioFile, setAudioFile] = React.useState(null)
  const [textFile, setTextFile] = React.useState(null)
  const [transcript, setTranscript] = React.useState('')
  const [result, setResult] = React.useState(null)
  // Separate loading flags per action for better UX
  const [isTranscribing, setIsTranscribing] = React.useState(false)
  const [isReviewing, setIsReviewing] = React.useState(false)
  const [isFinalizing, setIsFinalizing] = React.useState(false)
  const [isFetchingDeals, setIsFetchingDeals] = React.useState(false)
  const [isAddingComment, setIsAddingComment] = React.useState(false)
  const [stage, setStage] = React.useState('idle') // idle | uploading | processing | done
  const [uploadPct, setUploadPct] = React.useState(0)
  const [error, setError] = React.useState('')
  const [selected, setSelected] = React.useState(null)

  // Deal info state and review/deals
  const [dealId, setDealId] = React.useState('')
  const [clientName, setClientName] = React.useState('')
  const [salesRep, setSalesRep] = React.useState('')
  const [callDate, setCallDate] = React.useState('')
  const [dealReview, setDealReview] = React.useState(null)
  const [deals, setDeals] = React.useState([])
  const [selectedDeal, setSelectedDeal] = React.useState(null)
  // New: Final Report
  const [finalReport, setFinalReport] = React.useState(null)
  // New: Comments
  const [comments, setComments] = React.useState([])
  const [newComment, setNewComment] = React.useState('')
  // Toasts
  const [toasts, setToasts] = React.useState([])
  const pushToast = React.useCallback((type, text) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, type, text }])
    setTimeout(() => setToasts((t) => t.filter(x => x.id !== id)), 4000)
  }, [])
  const removeToast = (id) => setToasts((t) => t.filter(x => x.id !== id))

  // ---- NEW: theme state ----
  const [theme, setTheme] = React.useState(() => {
    // initialize from localStorage; otherwise undefined (allow OS)
    const saved = typeof window !== 'undefined' ? localStorage.getItem(THEME_KEY) : null
    return saved || '' // '' means "no explicit choice" → OS decides
  })

  // Apply theme to <html> via data-theme attr
  React.useEffect(() => {
    const root = document.documentElement
    if (theme === 'light' || theme === 'dark') {
      root.setAttribute('data-theme', theme)
      localStorage.setItem(THEME_KEY, theme)
    } else {
      // Clear explicit theme to respect OS preference
      root.removeAttribute('data-theme')
      localStorage.removeItem(THEME_KEY)
    }
  }, [theme])

  const toggleTheme = () => {
    // Cycle: '' (OS) -> light -> dark -> ''
    if (theme === '') setTheme('light')
    else if (theme === 'light') setTheme('dark')
    else setTheme('')
  }

  const audioInputRef = React.useRef(null)
  const textInputRef = React.useRef(null)

  const percent = React.useMemo(() => {
    if (!result || !result.total_points) return 0
    return Math.round((result.total_score / result.total_points) * 100)
  }, [result])

  const criteria = (result?.criteria || []).slice(0, 15)

  const canTranscribe = !!audioFile && !isTranscribing
  const canScore = (!!transcript && !isReviewing) || (!!textFile && !isReviewing)
  const canFinalize = !!transcript && !isFinalizing

  const onChooseAudio = () => audioInputRef.current && audioInputRef.current.click()
  const onChooseText = () => textInputRef.current && textInputRef.current.click()

  const onAudioSelected = (e) => {
    const f = e.target.files && e.target.files[0]
    setAudioFile(f || null)
    // reset analysis state
    setTextFile(null)
    setTranscript('')
    setResult(null)
    setDealReview(null)
    setFinalReport(null)
    setSelectedDeal(null)
    setError('')
    setStage('idle')
    setUploadPct(0)
    if (f) pushToast('info', `Audio selected: ${f.name}`)
  }

  const onTextSelected = (e) => {
    const f = e.target.files && e.target.files[0]
    setTextFile(f || null)
    // reset analysis state
    setAudioFile(null)
    setTranscript('')
    setResult(null)
    setDealReview(null)
    setFinalReport(null)
    setSelectedDeal(null)
    setError('')
    setStage('idle')
    setUploadPct(0)
    if (f) {
      const reader = new FileReader()
      reader.onload = () => {
        setTranscript(String(reader.result || ''))
        pushToast('ok', `Text loaded: ${f.name}`)
      }
      reader.readAsText(f)
    }
  }

  const transcribeAudio = async () => {
    if (!audioFile) return
    setIsTranscribing(true)
    setError('')
    setStage('uploading')
    setUploadPct(0)
    try {
      await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest()
        xhr.open('POST', `${API_BASE}/transcribe-audio`)
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable) {
            setUploadPct(Math.round((e.loaded / e.total) * 100))
          }
        }
        xhr.onloadstart = () => setStage('uploading')
        xhr.upload.onload = () => setStage('processing')
        xhr.onerror = () => reject(new Error('Network error'))
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            try {
              const json = JSON.parse(xhr.responseText)
              const t = (json && (json.transcript || (json.metadata && json.metadata.transcript))) || ''
              if (t) setTranscript(t)
              setResult(null)
              setFinalReport(null)
              setStage('done')
              pushToast('ok', 'Transcription complete')
              resolve()
            } catch (err) {
              reject(err)
            }
          } else {
            reject(new Error(`${xhr.status} ${xhr.responseText}`))
          }
        }
        const form = new FormData()
        form.append('file', audioFile)
        xhr.send(form)
      })
    } catch (e) {
      setError(e?.message || 'Audio transcription failed')
      pushToast('err', e?.message || 'Audio transcription failed')
    } finally {
      setIsTranscribing(false)
    }
  }

  const scoreTranscript = async () => {
    setIsReviewing(true)
    setError('')
    try {
      if (!transcript || !transcript.trim()) {
        setError('Transcript is empty. Transcribe or upload text first.')
        return
      }
      // Prefer structured review if deal info is provided; otherwise basic score
      if (dealId && clientName && salesRep) {
        const payload = {
          text: transcript,
          deal_info: {
            deal_id: dealId,
            client_name: clientName,
            sales_rep: salesRep,
            call_date: callDate || null,
            expected_outcome: 'pending'
          }
        }
        const resp = await fetch(`${API_BASE}/review-deal`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        })
        if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
        const json = await resp.json()
        setDealReview(json)
        setResult({
          rubric_title: 'Deal Review',
          total_points: json.max_score,
          total_score: json.overall_score,
          criteria: (json.criteria_scores || []).map((c, i) => ({
            id: String(i),
            name: c.name,
            description: c.rationale || '',
            max_points: c.max_score,
            points_awarded: c.score,
            rationale: c.rationale || ''
          })),
          metadata: json.metadata || {},
          passed: (json.percentage || 0) >= 60
        })
        await fetchDeals()
        pushToast('ok', 'Deal review complete')
      } else {
        const resp = await fetch(`${API_BASE}/score`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: transcript })
        })
        if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
        const json = await resp.json()
        setResult(json)
        pushToast('ok', 'Scoring complete')
      }
    } catch (e) {
      setError(e?.message || 'Scoring failed')
      pushToast('err', e?.message || 'Scoring failed')
    } finally {
      setIsReviewing(false)
    }
  }

  // reviewTranscript merged into scoreTranscript above

  // reviewAudio removed — workflow: Transcribe → Score → Generate Report

  // Deals list helpers
  const fetchDeals = React.useCallback(async () => {
    try {
      setIsFetchingDeals(true)
      const resp = await fetch(`${API_BASE}/deals`)
      if (!resp.ok) return
      const json = await resp.json()
      setDeals(json || [])
    } catch {}
    finally { setIsFetchingDeals(false) }
  }, [])

  const openDeal = async (id) => {
    setSelectedDeal(null)
    try {
      const resp = await fetch(`${API_BASE}/deals/${encodeURIComponent(id)}`)
      if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
      const json = await resp.json()
      setSelectedDeal(json)
    } catch (e) {
      setError(e?.message || 'Failed to load deal')
      pushToast('err', e?.message || 'Failed to load deal')
    }
  }

  React.useEffect(() => { fetchDeals() }, [fetchDeals])

  // Final Report
  const generateFinalReport = async () => {
    setError('')
    setFinalReport(null)
    if (!dealId || !clientName || !salesRep) {
      setError('Please provide Deal ID, Client, and Sales Rep')
      return
    }
    if (!transcript || !transcript.trim()) {
      setError('Transcript is empty. Transcribe or upload text first.')
      return
    }
    setIsFinalizing(true)
    try {
      if (audioFile) {
        // Prefer audio-aware final report when audio is present
        setStage('uploading')
        setUploadPct(0)
        await new Promise((resolve, reject) => {
          const xhr = new XMLHttpRequest()
          const q = new URLSearchParams({
            deal_id: dealId,
            client_name: clientName,
            sales_rep: salesRep,
          })
          if (callDate) q.append('call_date', callDate)
          xhr.open('POST', `${API_BASE}/final-report-audio?${q.toString()}`)
          xhr.upload.onprogress = (e) => {
            if (e.lengthComputable) {
              setUploadPct(Math.round((e.loaded / e.total) * 100))
            }
          }
          xhr.onloadstart = () => setStage('uploading')
          xhr.upload.onload = () => setStage('processing')
          xhr.onerror = () => reject(new Error('Network error'))
          xhr.onload = () => {
            if (xhr.status >= 200 && xhr.status < 300) {
              try {
                const json = JSON.parse(xhr.responseText)
                setFinalReport(json)
                setStage('done')
                pushToast('ok', 'Final report ready')
                resolve()
              } catch (err) {
                reject(err)
              }
            } else {
              reject(new Error(`${xhr.status} ${xhr.responseText}`))
            }
          }
          const form = new FormData()
          form.append('file', audioFile)
          if (transcript && transcript.trim()) form.append('transcript', transcript)
          xhr.send(form)
        })
      } else {
        // Fallback to text-based final report
        const payload = {
          text: transcript,
          deal_info: {
            deal_id: dealId,
            client_name: clientName,
            sales_rep: salesRep,
            call_date: callDate || null,
            expected_outcome: 'pending'
          }
        }
        const resp = await fetch(`${API_BASE}/final-report`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        })
        if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
        const json = await resp.json()
        setFinalReport(json)
        pushToast('ok', 'Final report ready')
      }
    } catch (e) {
      setError(e?.message || 'Final report generation failed')
      pushToast('err', e?.message || 'Final report generation failed')
    } finally {
      setIsFinalizing(false)
    }
  }

  // validation merged into review result

  // Comments
  const fetchComments = React.useCallback(async () => {
    if (!dealId) return
    try {
      const resp = await fetch(`${API_BASE}/deals/${encodeURIComponent(dealId)}/comments`)
      if (!resp.ok) return
      const json = await resp.json()
      setComments(json || [])
    } catch {}
  }, [dealId])

  const addComment = async () => {
    if (!dealId) { setError('Set Deal ID to add a comment'); return }
    if (!newComment.trim()) return
    setIsAddingComment(true)
    try {
      const resp = await fetch(`${API_BASE}/deals/${encodeURIComponent(dealId)}/comments`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ comment: newComment.trim() })
      })
      if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
      setNewComment('')
      fetchComments()
    } catch (e) {
      setError(e?.message || 'Failed to add comment')
    } finally {
      setIsAddingComment(false)
    }
  }

  React.useEffect(() => { fetchComments() }, [fetchComments])

  const downloadTranscript = () => {
    if (!transcript) return
    const blob = new Blob([transcript], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const nameBase = (result?.metadata?.file || textFile?.name || 'transcript').replace(/\.[^./]+$/, '')
    const a = document.createElement('a')
    a.href = url
    a.download = `${nameBase}.txt`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  const themeLabel = theme === 'dark' ? 'Dark' : theme === 'light' ? 'Light' : 'Auto'
  const themeIcon = theme === 'dark' ? '🌙' : theme === 'light' ? '🌞' : '🖥️'
  const isBusy = isTranscribing || isReviewing || isFinalizing
  const busyLabel = isTranscribing ? 'Transcribing audio…' : isReviewing ? 'Scoring transcript…' : isFinalizing ? 'Generating report…' : ''
  const busySub = isTranscribing ? (stage === 'uploading' ? `Uploading… ${uploadPct}%` : stage === 'processing' ? 'Processing on server…' : '') : ''

  return (
    <div className="dash-root">
      {/* Toasts */}
      <div className="toast-wrap">
        {toasts.map(t => (
          <div key={t.id} className={`toast ${t.type}`}>
            <div className="toast-msg">{t.text}</div>
            <button className="toast-x" onClick={() => removeToast(t.id)}>×</button>
          </div>
        ))}
      </div>

      {isBusy && (
        <div className="loading-overlay">
          <div className="loading-card">
            <div className="spinner" />
            <div>{busyLabel}</div>
            {!!busySub && <div className="loading-sub">{busySub}</div>}
          </div>
        </div>
      )}
      <header className="dash-header">
        <div className="brand">
          <div className="brand-badge">G</div>
          <div className="brand-title">GSquare Deal Review Dashboard</div>
        </div>
        <div className="controls">
          {/* NEW: Theme toggle cycles Auto → Light → Dark */}
          <button className="btn dark" onClick={toggleTheme} aria-label="Toggle theme">
            {themeIcon} Theme: {themeLabel}
          </button>

          <input ref={audioInputRef} type="file" accept="audio/*" style={{ display: 'none' }} onChange={onAudioSelected} />
          <input ref={textInputRef} type="file" accept=".txt" style={{ display: 'none' }} onChange={onTextSelected} />

          <button className="btn ghost" onClick={onChooseAudio}>Choose Audio</button>
          <button className="btn primary" onClick={transcribeAudio} disabled={!canTranscribe}>{isTranscribing ? 'Transcribing…' : 'Transcribe Audio'}</button>
          <button className="btn ghost" onClick={onChooseText}>Choose .txt</button>

          <button className="btn primary" onClick={scoreTranscript} disabled={!transcript || isReviewing}>{isReviewing ? 'Scoring…' : 'Score Transcript'}</button>
          <button className="btn primary" onClick={generateFinalReport} disabled={!canFinalize}>{isFinalizing ? 'Generating…' : 'Generate Report'}</button>
        </div>
      </header>

      <main className="dash-main">
        <section className="tile tile-main">
          <div className="tile-label">Total Score</div>
          <div className="score-big">{result ? `${result.total_score}/${result.total_points}` : '--/--'}</div>
          <div className="progress">
            <div className={`progress-bar ${result?.passed ? 'ok' : 'bad'}`} style={{ width: `${percent}%` }} />
          </div>
          <div className="tile-sub">{result ? `${percent}% • ${result.passed ? 'Pass' : 'Fail'}` : '—'}</div>
        </section>

        {/* Deal metadata form */}
        <section className="tile tile-meta-form">
          <div className="tile-label">Deal Info</div>
          <div className="form-grid">
            <label>
              <span>Deal ID</span>
              <input value={dealId} onChange={(e) => setDealId(e.target.value)} placeholder="e.g. DEAL-123" />
            </label>
            <label>
              <span>Client</span>
              <input value={clientName} onChange={(e) => setClientName(e.target.value)} placeholder="Client name" />
            </label>
            <label>
              <span>Sales Rep</span>
              <input value={salesRep} onChange={(e) => setSalesRep(e.target.value)} placeholder="Rep name" />
            </label>
            <label>
              <span>Call Date</span>
              <input type="date" value={callDate} onChange={(e) => setCallDate(e.target.value)} />
            </label>
          </div>
        </section>

        <section className="tile tile-transcript">
          <div className="tile-head">
            <div>
              <div className="tile-label">Transcript Preview</div>
          <div className="tile-sub">{transcript ? 'Generated from audio or uploaded .txt' : 'No transcript yet'}</div>
          </div>
          <button className="btn dark" disabled={!transcript} onClick={downloadTranscript}>Download .txt</button>
          </div>
          <div className={`transcript-box ${isBusy ? 'skeleton' : ''}`}>{transcript || '—'}</div>
        </section>

        {criteria.map((c) => (
          <section className="tile tile-crit" key={c.id} onClick={() => setSelected(c)}>
            <div className="crit-name" title={c.description}>{c.name}</div>
            <div className="crit-score">{c.points_awarded}/{c.max_points}</div>
            <div className="mini-progress">
              <div className="mini-progress-bar" style={{ width: `${Math.round((c.points_awarded / c.max_points) * 100)}%` }} />
            </div>
          </section>
        ))}

        <section className="tile tile-meta">
          <div className="tile-label">Details</div>
          <div className="meta-grid">
            <div>
              <div className="meta-k">API</div>
              <div className="meta-v" title={API_BASE}>{API_BASE}</div>
            </div>
            <div>
              <div className="meta-k">Audio</div>
              <div className="meta-v" title={audioFile?.name || '—'}>{audioFile?.name || '—'}</div>
            </div>
            <div>
              <div className="meta-k">Text</div>
              <div className="meta-v" title={textFile?.name || '—'}>{textFile?.name || '—'}</div>
            </div>
            <div>
              <div className="meta-k">Hash</div>
              <div className="meta-v" title={result?.metadata?.transcript_hash || '—'}>{result?.metadata?.transcript_hash || '—'}</div>
            </div>
          </div>
        </section>

        {/* Deal Review Insights */}
        <section className="tile tile-review">
          <div className="tile-label">Deal Review</div>
          {!dealReview ? (
            <div className="tile-sub">Run a review to see insights.</div>
          ) : (
            <div className="review-grid">
              <div>
                <div className="review-k">Outcome</div>
                <div className={`badge outcome ${dealReview.deal_outcome}`}>{dealReview.deal_outcome}</div>
              </div>
              <div>
                <div className="review-k">Score</div>
                <div>{Math.round(dealReview.percentage)}% ({dealReview.overall_score}/{dealReview.max_score})</div>
              </div>
              {dealReview.validation && (
                <>
                  <div>
                    <div className="review-k">Validation</div>
                    <div className="review-text" style={{textTransform:'capitalize'}}>{dealReview.validation.quality} ({dealReview.validation.score_percent}%)</div>
                  </div>
                  <div className="review-col">
                    <div className="review-k">Validation Issues</div>
                    <ul>
                      {(dealReview.validation.issues || []).map((r, i) => <li key={i}>{r}</li>)}
                    </ul>
                  </div>
                </>
              )}
              <div className="review-col">
                <div className="review-k">Reasons Not Closed</div>
                <ul>
                  {(dealReview.failure_reasons || []).map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </div>
              <div className="review-col">
                <div className="review-k">Rep Mistakes</div>
                <ul>
                  {(dealReview.rep_mistakes || []).map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </div>
              <div className="review-col">
                <div className="review-k">How To Improve</div>
                <ul>
                  {(dealReview.improvement_suggestions || []).map((r, i) => <li key={i}>{r}</li>)}
                </ul>
              </div>
              <div className="review-col">
                <div className="review-k">Key Insights</div>
                <div className="review-text">{dealReview.key_insights}</div>
              </div>
              <div className="review-col">
                <div className="review-k">Next Steps</div>
                <div className="review-text">{dealReview.next_steps}</div>
              </div>
            </div>
          )}
        </section>

        {/* Final Report */}
        <section className="tile tile-review">
          <div className="tile-label">Final Report</div>
          {!finalReport ? (
            <div className="tile-sub">Generate the Final Report to see a concise summary and aspect scores.</div>
          ) : (
            <div className="review-grid">
              <div className="review-col">
                <div className="review-k">Summary</div>
                <div className="review-text">{finalReport.summary}</div>
              </div>
              <div>
                <div className="review-k">Overall</div>
                <div className="review-text">{finalReport.overall_score}%</div>
              </div>
              <div>
                <div className="review-k">Aspect Scores</div>
                <div className="review-text">
                  Rubric: {finalReport.aspect_scores?.rubric_score}% • Agent: {finalReport.aspect_scores?.agent_performance}% • Emotion: {finalReport.aspect_scores?.emotional_analysis}%
                </div>
              </div>
              {finalReport.client_report && (
                <div className="review-col">
                  <div className="review-k">Client Report</div>
                  <div className="review-text">{finalReport.client_report?.summary}</div>
                  <div className="review-k" style={{marginTop:8}}>Intent</div>
                  <div className="review-text">{finalReport.client_report?.intent || '—'}</div>
                  <div className="review-k" style={{marginTop:8}}>Needs</div>
                  <ul>
                    {(finalReport.client_report?.needs || []).map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                  <div className="review-k" style={{marginTop:8}}>Objections</div>
                  <ul>
                    {(finalReport.client_report?.objections || []).map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                  <div className="review-k" style={{marginTop:8}}>Recommended Actions</div>
                  <ul>
                    {(finalReport.client_report?.recommended_actions || []).map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                </div>
              )}
              <div className="review-col">
                <div className="review-k">Client Emotion</div>
                <div className="review-text">{finalReport.client_emotion?.label} ({Math.round((finalReport.client_emotion?.confidence || 0) * 100)}% conf) — {finalReport.client_emotion?.evidence}</div>
              </div>
              <div className="review-col">
                <div className="review-k">Agent Report</div>
                <div className="review-text">{finalReport.agent_report?.summary}</div>
                <div className="review-k" style={{marginTop:8}}>Strengths</div>
                <ul>
                  {(finalReport.agent_report?.strengths || []).map((s, i) => <li key={i}>{s}</li>)}
                </ul>
                <div className="review-k" style={{marginTop:8}}>Weaknesses</div>
                <ul>
                  {(finalReport.agent_report?.weaknesses || []).map((s, i) => <li key={i}>{s}</li>)}
                </ul>
              </div>
              {!!finalReport.audio_analysis && (
                <>
                  <div>
                    <div className="review-k">Audio Sentiment</div>
                    <div className="review-text">{finalReport.audio_analysis.audio_sentiment || '—'}</div>
                  </div>
                  <div>
                    <div className="review-k">Poor Segments</div>
                    <div className="review-text">{(finalReport.audio_analysis.poor_segments || []).length}</div>
                  </div>
                  <div className="review-col">
                    <div className="review-k">Talk-time Share</div>
                    <ul>
                      {Object.entries(finalReport.audio_analysis.audio_metrics?.talk_time_share || {}).map(([sp, pct]) => (
                        <li key={sp}>{sp}: {pct}%</li>
                      ))}
                    </ul>
                  </div>
                </>
              )}
            </div>
          )}
        </section>

        {/* Validation merged: show quality & issues inside Deal Review if present */}

        {/* Comments */}
        <section className="tile tile-meta">
          <div className="tile-label">Comments</div>
          <div className="form-grid">
            <label style={{gridColumn:'1 / -1'}}>
              <span>Add a note for this deal</span>
              <textarea value={newComment} onChange={(e)=>setNewComment(e.target.value)} placeholder="Type a comment…" rows={3} style={{width:'100%', resize:'vertical', padding:'8px 10px', borderRadius:8, border:'1px solid var(--tile-border)', background:'var(--panel)', color:'var(--text)'}}/>
            </label>
            <button className="btn" onClick={addComment} disabled={isAddingComment || !newComment.trim()}>{isAddingComment ? 'Saving…' : 'Add Comment'}</button>
            <button className="btn" onClick={fetchComments} disabled={isFetchingDeals}>Refresh</button>
          </div>
          <div className="deals-list" style={{marginTop:12}}>
            {(comments || []).map(c => (
              <div key={c.id} className="deal-row" style={{cursor: 'default'}}>
                <div className="deal-main">
                  <div className="deal-sub">{new Date(c.created_at).toLocaleString()}</div>
                </div>
                <div style={{gridColumn:'1 / -1'}} className="review-text">{c.comment}</div>
              </div>
            ))}
            {(!comments || comments.length === 0) && <div className="tile-sub">No comments yet</div>}
          </div>
        </section>

        {/* Deals list */}
        <section className="tile tile-deals">
          <div className="tile-head">
            <div>
              <div className="tile-label">Recent Deals</div>
              <div className="tile-sub">Stored in local CRM DB</div>
            </div>
            <button className="btn" onClick={fetchDeals} disabled={isFetchingDeals}>{isFetchingDeals ? 'Refreshing…' : 'Refresh'}</button>
          </div>
          <div className="deals-list">
            {(deals || []).map(d => (
              <div key={d.deal_id} className="deal-row" onClick={() => openDeal(d.deal_id)}>
                <div className="deal-main">
                  <div className="deal-id">{d.deal_id}</div>
                  <div className="deal-sub">{d.client_name} • {d.sales_rep} • {d.call_date}</div>
                </div>
                <div className={`badge outcome ${d.deal_outcome}`}>{d.deal_outcome}</div>
                <div className="deal-score">{d.percentage}%</div>
              </div>
            ))}
            {(!deals || deals.length === 0) && <div className="tile-sub">No deals yet</div>}
          </div>
        </section>
      </main>

      {selected && (
        <div className="modal-backdrop" onClick={() => setSelected(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div className="modal-title">{selected.name}</div>
              <button className="modal-close" onClick={() => setSelected(null)}>×</button>
            </div>
            <div className="modal-sub">{selected.description}</div>
            <div className="modal-score">Score: {selected.points_awarded}/{selected.max_points}</div>
            <div className="modal-body">{selected.rationale || 'No rationale provided.'}</div>
        </div>
      </div>
      )}
      {selectedDeal && (
        <div className="modal-backdrop" onClick={() => setSelectedDeal(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div className="modal-title">Deal {selectedDeal.deal_id}</div>
              <button className="modal-close" onClick={() => setSelectedDeal(null)}>×</button>
            </div>
            <div className="modal-sub">Outcome: {selectedDeal.deal_outcome} • {Math.round(selectedDeal.percentage)}%</div>
            <div className="modal-body">
              <div className="review-k">Failure Reasons</div>
              <ul>
                {(selectedDeal.failure_reasons || []).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
              <div className="review-k">Rep Mistakes</div>
              <ul>
                {(selectedDeal.rep_mistakes || []).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
              <div className="review-k">Improvements</div>
              <ul>
                {(selectedDeal.improvement_suggestions || []).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
              <div className="review-k">Key Insights</div>
              <div className="review-text">{selectedDeal.key_insights}</div>
              <div className="review-k">Next Steps</div>
              <div className="review-text">{selectedDeal.next_steps}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default App
