import React from 'react'
import './App.css'

const API_BASE = process.env.REACT_APP_API_BASE || 'http://localhost:8000'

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
  const [isRubricOpen, setIsRubricOpen] = React.useState(false)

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

  // Sidebar state
  const [sidebarOpen, setSidebarOpen] = React.useState(false)
  const [isDragActive, setIsDragActive] = React.useState(false)

  const audioInputRef = React.useRef(null)
  const textInputRef = React.useRef(null)

  const percent = React.useMemo(() => {
    if (!result || !result.total_points) return 0
    return Math.round((result.total_score / result.total_points) * 100)
  }, [result])

  const criteria = result?.criteria || []

  const successMessage = React.useMemo(() => {
    if (finalReport) return 'Final report ready to review'
    if (dealReview) return 'Deal review captured'
    if (stage === 'done') return 'Processing complete'
    return ''
  }, [dealReview, finalReport, stage])

  const chatMessages = React.useMemo(() => {
    return (comments || []).map((item, idx) => {
      const raw = String(item?.comment ?? '').trim()
      const lower = raw.toLowerCase()
      const explicitRole = String(item?.role ?? item?.author ?? '').toLowerCase()
      let role = explicitRole.includes('user') ? 'user' : explicitRole.includes('assistant') ? 'assistant' : 'assistant'
      let textValue = raw

      if (lower.startsWith('user:')) {
        role = 'user'
        textValue = raw.slice(5).trim()
      } else if (lower.startsWith('assistant:')) {
        role = 'assistant'
        textValue = raw.slice(10).trim()
      } else if (!explicitRole && idx % 2 === 1) {
        role = 'user'
      }

      return { ...item, role, text: textValue || raw }
    })
  }, [comments])

  const canTranscribe = !!audioFile && !isTranscribing
  const canScore = (!!transcript && !isReviewing) || (!!textFile && !isReviewing)
  const canFinalize = !!transcript && !isFinalizing

  const onChooseAudio = () => audioInputRef.current && audioInputRef.current.click()
  const onChooseText = () => textInputRef.current && textInputRef.current.click()

  const openRubricModal = () => {
    if ((result?.criteria || []).length) {
      setIsRubricOpen(true)
    }
  }

  const resetForNewInput = React.useCallback(() => {
    setTranscript('')
    setResult(null)
    setIsRubricOpen(false)
    setDealReview(null)
    setFinalReport(null)
    setSelectedDeal(null)
    setError('')
    setStage('idle')
    setUploadPct(0)
  }, [])

  const loadTextFile = React.useCallback((file) => {
    if (!file) {
      setTextFile(null)
      setAudioFile(null)
      resetForNewInput()
      return
    }
    setTextFile(file)
    setAudioFile(null)
    resetForNewInput()
    const reader = new FileReader()
    reader.onload = () => {
      setTranscript(String(reader.result || ''))
      pushToast('ok', `Text loaded: ${file.name}`)
    }
    reader.onerror = () => {
      pushToast('err', `Unable to read ${file.name}`)
    }
    reader.readAsText(file)
  }, [pushToast, resetForNewInput])

  const loadAudioFile = React.useCallback((file) => {
    if (!file) {
      setAudioFile(null)
      setTextFile(null)
      resetForNewInput()
      return
    }
    setAudioFile(file)
    setTextFile(null)
    resetForNewInput()
    pushToast('info', `Audio selected: ${file.name}`)
  }, [pushToast, resetForNewInput])

  const onAudioSelected = (e) => {
    const f = e.target.files && e.target.files[0]
    loadAudioFile(f || null)
  }

  const onTextSelected = (e) => {
    const f = e.target.files && e.target.files[0]
    loadTextFile(f || null)
  }

  const handleDragOver = (event) => {
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
    if (!isDragActive) setIsDragActive(true)
  }

  const handleDragLeave = (event) => {
    event.preventDefault()
    event.stopPropagation()
    const nextTarget = event.relatedTarget
    if (!nextTarget || !(nextTarget instanceof Node) || !event.currentTarget.contains(nextTarget)) {
      setIsDragActive(false)
    }
  }

  const handleFileDrop = (event) => {
    event.preventDefault()
    event.stopPropagation()
    setIsDragActive(false)
    const files = event.dataTransfer?.files
    if (!files || !files.length) return
    const file = files[0]
    const name = file.name || 'file'
    if ((file.type && file.type.startsWith('audio/')) || /\.(wav|mp3|m4a|aac|ogg)$/i.test(name)) {
      loadAudioFile(file)
    } else if (file.type === 'text/plain' || name.toLowerCase().endsWith('.txt')) {
      loadTextFile(file)
    } else {
      pushToast('err', `Unsupported file type: ${name}`)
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
              setIsRubricOpen(false)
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
        setIsRubricOpen(false)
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
        setIsRubricOpen(false)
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

  // reviewAudio removed Ã¢â‚¬â€ workflow: Transcribe Ã¢â€ â€™ Score Ã¢â€ â€™ Generate Report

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
            <button className="toast-x" onClick={() => removeToast(t.id)}>x</button>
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
        <div className="header-left">
          <button className="hamburger-btn" onClick={() => setSidebarOpen(!sidebarOpen)} aria-label="Toggle sidebar">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <line x1="3" y1="6" x2="21" y2="6"></line>
              <line x1="3" y1="12" x2="21" y2="12"></line>
              <line x1="3" y1="18" x2="21" y2="18"></line>
            </svg>
          </button>
          <div className="brand">
            <div className="brand-badge">G</div>
            <div className="brand-title">GSquare Deal Review Dashboard</div>
          </div>
        </div>
        <div className="controls desktop-controls">

          <input ref={audioInputRef} type="file" accept="audio/*" style={{ display: 'none' }} onChange={onAudioSelected} />
          <input ref={textInputRef} type="file" accept=".txt" style={{ display: 'none' }} onChange={onTextSelected} />

          <button className="btn ghost" onClick={onChooseAudio}>Choose Audio</button>
          <button className="btn primary" onClick={transcribeAudio} disabled={!canTranscribe}>{isTranscribing ? 'Transcribing…' : 'Transcribe Audio'}</button>
          <button className="btn ghost" onClick={onChooseText}>Choose .txt</button>

          <button className="btn primary" onClick={scoreTranscript} disabled={!canScore}>{isReviewing ? 'Scoring…' : 'Score Transcript'}</button>
          <button className="btn primary" onClick={generateFinalReport} disabled={!canFinalize}>{isFinalizing ? 'Generating…' : 'Generate Report'}</button>
        </div>
      </header>

      <main className="dash-main">
        {successMessage && (
          <div className="status-banner status-success">
            <span className="status-dot" aria-hidden="true" />
            {successMessage}
          </div>
        )}

        {error && (
          <div className="status-banner status-error" role="alert">
            <span className="status-dot status-dot-error" aria-hidden="true" />
            {error}
          </div>
        )}

        <div
          className={`drop-zone ${isDragActive ? 'drag-active' : ''}`}
          onClick={(e) => { if (e.altKey) { onChooseText() } else { onChooseAudio() } }}
          title="Click to choose Audio (Alt+Click for .txt)"
          onDragEnter={handleDragOver}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleFileDrop}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onChooseAudio() } }}
          aria-label="Upload area: click to choose audio, Alt+Click for text"
        >
          <div className="drop-icon">Upload</div>
          <div className="drop-text">Drag & drop audio or .txt files here</div>
          <div className="drop-sub">Prefer buttons above? They still work the same.</div>
        </div>

        {/* Mobile controls: show below uploader on small screens */}
        <div className="mobile-controls">
          <div className="mobile-controls-row uploaders">
            <button className="btn ghost" onClick={onChooseAudio}>Choose Audio</button>
            <button className="btn ghost" onClick={onChooseText}>Choose .txt</button>
          </div>
          <div className="mobile-controls-row actions">
            <button className="btn primary" onClick={transcribeAudio} disabled={!canTranscribe}>{isTranscribing ? 'Transcribing…' : 'Transcribe'}</button>
            <button className="btn primary" onClick={scoreTranscript} disabled={!canScore}>{isReviewing ? 'Scoring…' : 'Score'}</button>
            <button className="btn primary" onClick={generateFinalReport} disabled={!canFinalize}>{isFinalizing ? 'Generating…' : 'Report'}</button>
          </div>
        </div>

        <div className="main-grid">
          {/* Row 1: Overall Score, Transcript, Deal Info */}
          <section className="tile tile-main">
            <div className="tile-label">Overall Score</div>
            <button
              type="button"
              className="score-big score-button"
              onClick={openRubricModal}
              disabled={!result || !criteria.length}
            >
              {result ? `${result.total_score}/${result.total_points}` : '--/--'}
            </button>
            <div className="progress">
              <div className={`progress-bar ${result?.passed ? 'ok' : 'bad'}`} style={{ width: `${percent}%` }} />
            </div>
            <div className="tile-sub">
              {result ? `${percent}% | ${result.passed ? 'Pass' : 'Fail'}${criteria.length ? ' | Click for details' : ''}` : '--'}
            </div>
          </section>

          <section className="tile tile-transcript">
            <div className="tile-head">
              <div>
                <div className="tile-label">Transcript</div>
                <div className="tile-sub">{transcript ? 'Generated from audio or uploaded .txt' : 'No transcript yet'}</div>
              </div>
              <button className="btn dark" disabled={!transcript} onClick={downloadTranscript}>Download</button>
            </div>
            <div className={`transcript-box ${isBusy ? 'skeleton' : ''}`}>{transcript || '—'}</div>
          </section>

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

          {/* Row 2: Overall Summary, Agent Summary, Client Summary */}
          <section className="tile tile-summary">
            <div className="tile-label">Overall Summary</div>
            <div className="summary-content">
              {finalReport ? (
                <div>
                  <div className="review-text">{finalReport.overall_summary}</div>
                  {finalReport.call_emotion && (
                    <div className="emotion-section">
                      <div className="emotion-header">
                        <div className="emotion-label">Call Emotion:</div>
                        <div className={`emotion-badge emotion-${finalReport.call_emotion.toLowerCase().replace(/\s+/g, '-')}`}>
                          {finalReport.call_emotion}
                        </div>
                      </div>
                      {finalReport.emotion_explanation && (
                        <div className="emotion-explanation">
                          <div className="emotion-explanation-label">Analysis:</div>
                          <div className="emotion-explanation-text">{finalReport.emotion_explanation}</div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <div className="tile-sub">Generate the Final Report to see the overall summary.</div>
              )}
            </div>
          </section>

          <section className="tile tile-summary">
            <div className="tile-label">Agent Summary</div>
            <div className="summary-content">
              {finalReport ? (
                <div>
                  <div className="review-text">{finalReport.agent_summary}</div>
                  <div style={{marginTop: '12px'}}>
                    <div className="review-k">Well Performed Areas</div>
                    <ul>
                      {finalReport.well_performed_areas?.length
                        ? finalReport.well_performed_areas.map((s, i) => <li key={i}>{s}</li>)
                        : <li>No highlights captured.</li>}
                    </ul>
                    <div className="review-k" style={{marginTop: '8px'}}>Areas for Improvement</div>
                    <ul>
                      {finalReport.areas_for_improvement?.length
                        ? finalReport.areas_for_improvement.map((s, i) => <li key={i}>{s}</li>)
                        : <li>No gaps identified.</li>}
                    </ul>
                  </div>
                </div>
              ) : (
                <div className="tile-sub">Generate the Final Report to see the agent summary.</div>
              )}
            </div>
          </section>

          <section className="tile tile-summary">
            <div className="tile-label">Client Summary</div>
            <div className="summary-content">
              {finalReport ? (
                <div className="review-text">{finalReport.client_summary}</div>
              ) : (
                <div className="tile-sub">Generate the Final Report to see the client summary.</div>
              )}
            </div>
          </section>
        </div>

      </main>

      {isRubricOpen && (
        <div className="modal-backdrop" onClick={() => setIsRubricOpen(false)}>
          <div className="modal-card rubric-modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div className="modal-title">Rubric Breakdown</div>
              <button className="modal-close" onClick={() => setIsRubricOpen(false)}>x</button>
            </div>
            <div className="modal-sub">Overall: {result?.total_score}/{result?.total_points}</div>
            <div className="rubric-list">
              {criteria.map((c) => (
                <div key={c.id} className="rubric-row">
                  <div className="rubric-row-head">
                    <div className="rubric-row-name">{c.name}</div>
                    <div className="rubric-row-score">{c.points_awarded}/{c.max_points}</div>
                  </div>
                  {!!c.description && <div className="rubric-row-desc">{c.description}</div>}
                  <div className="rubric-row-body">{c.rationale || 'No summary provided.'}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {selectedDeal && (
        <div className="modal-backdrop" onClick={() => setSelectedDeal(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div className="modal-title">Deal {selectedDeal.deal_id}</div>
              <button className="modal-close" onClick={() => setSelectedDeal(null)}>x</button>
            </div>
            <div className="modal-sub">Outcome: {selectedDeal.deal_outcome} | {Math.round(selectedDeal.percentage)}%</div>
            <div className="modal-body">
              <div className="review-k">Score</div>
              <div className="review-text">{Math.round(selectedDeal.percentage)}% ({selectedDeal.overall_score}/{selectedDeal.max_score})</div>
              <div className="review-k">Key Insights</div>
              <div className="review-text">{selectedDeal.key_insights}</div>
              <div className="review-k">Next Steps</div>
              <div className="review-text">{selectedDeal.next_steps}</div>
            </div>
          </div>
        </div>
      )}

      {/* Professional Sidebar */}
      <div className={`sidebar ${sidebarOpen ? 'sidebar-open' : ''}`}>
        <div className="sidebar-header">
          <div className="sidebar-title">
            <div className="sidebar-icon" aria-hidden="true">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <rect x="3" y="12" width="4" height="8"></rect>
                <rect x="10" y="8" width="4" height="12"></rect>
                <rect x="17" y="4" width="4" height="16"></rect>
              </svg>
            </div>
            <h3>Deal History</h3>
          </div>
          <button className="sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="Close sidebar">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <line x1="18" y1="6" x2="6" y2="18"></line>
              <line x1="6" y1="6" x2="18" y2="18"></line>
            </svg>
          </button>
        </div>
        <div className="sidebar-content">
          <div className="sidebar-stats">
            <div className="stat-item">
              <div className="stat-number">{deals.length}</div>
              <div className="stat-label">Total Deals</div>
            </div>
            <div className="stat-item">
              <div className="stat-number">{deals.filter(d => d.deal_outcome === 'closed').length}</div>
              <div className="stat-label">Closed</div>
            </div>
            <div className="stat-item">
              <div className="stat-number">{Math.round(deals.reduce((acc, d) => acc + d.percentage, 0) / (deals.length || 1))}%</div>
              <div className="stat-label">Avg Score</div>
            </div>
          </div>
          <div className="sidebar-actions">
            <button className="btn btn-refresh" onClick={fetchDeals} disabled={isFetchingDeals}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="23 4 23 10 17 10"></polyline>
                <polyline points="1 20 1 14 7 14"></polyline>
                <path d="m3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path>
              </svg>
              {isFetchingDeals ? 'Refreshingâ€¦' : 'Refresh'}
            </button>
          </div>
          <div className="deals-list">
            {(deals || []).map(d => (
              <div key={d.deal_id} className="deal-row" onClick={() => openDeal(d.deal_id)}>
                <div className="deal-main">
                  <div className="deal-id">{d.deal_id}</div>
                  <div className="deal-client">{d.client_name}</div>
                  <div className="deal-rep">{d.sales_rep}</div>
                  <div className="deal-date">{new Date(d.call_date).toLocaleDateString()}</div>
                </div>
                <div className="deal-meta">
                  <div className={`badge outcome ${d.deal_outcome}`}>{d.deal_outcome}</div>
                  <div className="deal-score">{d.percentage}%</div>
                </div>
              </div>
            ))}
            {(!deals || deals.length === 0) && (
              <div className="empty-state">
                <div className="empty-icon" aria-hidden="true">
                  <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M4 19.5V5a2 2 0 0 1 2-2h8l6 6v10.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19.5z"></path>
                    <polyline points="14 3 14 8 19 8"></polyline>
                  </svg>
                </div>
                <div className="empty-text">No deals yet</div>
                <div className="empty-subtext">Start by analyzing your first call</div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Sidebar overlay */}
      {sidebarOpen && <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />}
    </div>
  )
}

export default App
