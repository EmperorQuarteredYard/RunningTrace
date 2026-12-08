import { useCallback, useEffect, useRef, useState } from 'react'
import TrackScene from './components/TrackScene'
import {
  formatCountdown,
  formatDateCN,
  formatTimeCN,
  minutesOfDay,
  parseLocalInput,
  setDatePart,
  setMinutes,
  toLocalInput,
  weekdayCN,
} from './time'

const POLL_MS = 20 * 60 * 1000
const DEBOUNCE_MS = 500
const QUICK_TIMES = ['19:00', '20:00', '21:00']
const TIME_PATTERN = /^([01]\d|2[0-3]):[0-5]\d$/

async function fetchHeadcount(at, signal) {
  const response = await fetch(`/api/headcount?at=${encodeURIComponent(at)}`, {
    signal,
    cache: 'no-store',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`
    try {
      const body = await response.json()
      if (body?.detail) message = body.detail
    } catch {
      // 保留默认提示
    }
    throw new Error(message)
  }
  return response.json()
}

function TimeField({ value, onCommit }) {
  const [draft, setDraft] = useState(value)
  const [editing, setEditing] = useState(false)

  useEffect(() => {
    if (!editing) setDraft(value)
  }, [value, editing])

  const commit = () => {
    setEditing(false)
    if (TIME_PATTERN.test(draft)) onCommit(draft)
    else setDraft(value)
  }

  return (
    <input
      type="text"
      inputMode="numeric"
      maxLength={5}
      value={draft}
      aria-label="时刻，24 小时制"
      placeholder="HH:MM"
      onFocus={() => setEditing(true)}
      onChange={(event) => {
        const next = event.target.value
        setDraft(next)
        if (TIME_PATTERN.test(next)) onCommit(next)
      }}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === 'Enter') event.currentTarget.blur()
        if (event.key === 'Escape') {
          setDraft(value)
          setEditing(false)
          event.currentTarget.blur()
        }
      }}
    />
  )
}

function ChainRow({ label, value }) {
  if (!value) return null
  return (
    <div className="chain-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

export default function App() {
  const [live, setLive] = useState(true)
  const [selectedAt, setSelectedAt] = useState(() => toLocalInput(new Date()))
  const [now, setNow] = useState(() => new Date())
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [fetchedAt, setFetchedAt] = useState(null)
  const [tick, setTick] = useState(() => Date.now())
  const abortRef = useRef(null)

  useEffect(() => {
    const timer = setInterval(() => {
      setNow(new Date())
      setTick(Date.now())
    }, 1000)
    return () => clearInterval(timer)
  }, [])

  const request = useCallback(async (atValue) => {
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setBusy(true)
    try {
      const payload = await fetchHeadcount(atValue, controller.signal)
      setData(payload)
      setError(null)
      setFetchedAt(new Date())
    } catch (err) {
      if (err?.name !== 'AbortError') {
        setError(err?.message || '无法连接服务端')
      }
    } finally {
      if (abortRef.current === controller) setBusy(false)
    }
  }, [])

  useEffect(() => {
    const currentAt = () => (live ? toLocalInput(new Date()) : selectedAt)
    const kickoff = setTimeout(() => request(currentAt()), live ? 0 : DEBOUNCE_MS)
    const timer = setInterval(() => request(currentAt()), POLL_MS)
    return () => {
      clearTimeout(kickoff)
      clearInterval(timer)
      abortRef.current?.abort()
    }
  }, [live, selectedAt, request])

  const controlValue = live ? toLocalInput(now) : selectedAt
  const controlDate = parseLocalInput(controlValue) || new Date()
  const displayDate = live ? now : controlDate
  const predicted = data?.predicted_count ?? 0
  const minuteOfDay = minutesOfDay(displayDate)
  const outsideWindow = minuteOfDay < 15 * 60 || minuteOfDay > 22 * 60
  const secondsLeft = fetchedAt ? (fetchedAt.getTime() + POLL_MS - tick) / 1000 : POLL_MS / 1000

  const chooseTime = (timeString) => {
    const [hours, minutes] = timeString.split(':').map(Number)
    const next = new Date(controlDate)
    next.setHours(hours, minutes, 0, 0)
    setLive(false)
    setSelectedAt(toLocalInput(next))
  }

  const chooseDate = (dateString) => {
    if (!dateString) return
    const next = setDatePart(controlDate, dateString)
    setLive(false)
    setSelectedAt(toLocalInput(next))
  }

  const chooseMinutes = (value) => {
    const next = setMinutes(controlDate, Number(value))
    setLive(false)
    setSelectedAt(toLocalInput(next))
  }

  const goNow = () => {
    const at = toLocalInput(new Date())
    setSelectedAt(at)
    setLive(true)
    setNow(new Date())
    if (live) request(at)
  }

  const refresh = () => request(live ? toLocalInput(new Date()) : selectedAt)

  const training = data?.training
  const toolNames = [
    ...new Set((data?.tool_calls || []).map((call) => call.name).filter(Boolean)),
  ]
  const predictCall = [...(data?.tool_calls || [])]
    .reverse()
    .find((call) => call.name === 'predict_running_headcount')
  const toolResult = predictCall?.result ?? null

  return (
    <div className="app">
      <main className="stage">
        <header className="stage-head">
          <div className="brand">
            <svg
              className="brand-mark"
              viewBox="0 0 32 22"
              aria-hidden="true"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
            >
              <rect x="1" y="1" width="30" height="20" rx="10" />
              <rect x="6" y="5" width="20" height="12" rx="6" opacity="0.55" />
              <circle cx="22" cy="7.6" r="1.7" fill="currentColor" stroke="none" />
            </svg>
            <span className="brand-name">RunningTrace</span>
            <span className="brand-sub">校园操场人流</span>
          </div>
          <div className="head-meta">
            <span>观测窗口 17:30–22:00</span>
            <span>每 5 分钟采样</span>
          </div>
        </header>

        <TrackScene
          count={predicted}
          loading={!data && !error}
          error={!data && Boolean(error)}
          outsideWindow={Boolean(data) && outsideWindow}
        />

        <footer className="stage-foot">
          <span>数据源 datas/观测数据集.xlsx（只读）</span>
          <span>
            {training
              ? `训练区间 ${training.start_date} 至 ${training.end_date}`
              : error
                ? '模型未返回'
                : '等待模型返回'}
          </span>
        </footer>
      </main>

      <aside className="panel" aria-label="操场人流控制台" aria-busy={busy}>
        <div className="panel-top">
          <span className={`status ${live ? 'status-live' : ''}`}>
            <span className="status-dot" aria-hidden="true" />
            {live ? '实时跟随' : '回看时刻'}
          </span>
          <button type="button" className="text-btn" onClick={refresh} disabled={busy}>
            {busy ? '模型计算中' : '刷新'}
          </button>
        </div>

        <section className="clock-block">
          <p className="date-line">
            {formatDateCN(displayDate)}
            <span className="weekday">{weekdayCN(displayDate)}</span>
          </p>
          <p className="big-time" aria-label={`所选时刻 ${formatTimeCN(displayDate)}`}>
            {formatTimeCN(displayDate)}
          </p>
        </section>

        <section className={`count-block ${busy ? 'count-busy' : ''}`} aria-live="polite">
          <p className={`count-number ${data ? '' : 'count-empty'}`}>{data ? predicted : '暂无'}</p>
          <div className="count-meta">
            {data ? <span className="count-unit">人</span> : null}
            <span className="count-label">预计在场</span>
          </div>
        </section>

        {data?.summary ? (
          <section className="summary-block">
            <h2>模型说明</h2>
            <p>{data.summary}</p>
          </section>
        ) : (
          <p className="summary-placeholder">
            {data
              ? '本次模型没有附加说明'
              : error
                ? '模型暂时没有返回人数'
                : 'DeepSeek 正在调用预测工具…'}
          </p>
        )}

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button type="button" className="text-btn" onClick={refresh}>
              重试
            </button>
          </div>
        )}

        <dl className="chain">
          <ChainRow label="工具" value={toolNames.join(' → ')} />
          <ChainRow label="工具返回" value={toolResult} />
          <ChainRow label="模型" value={data?.model} />
          <ChainRow
            label="训练区间"
            value={training ? `${training.start_date} 至 ${training.end_date}` : null}
          />
          <ChainRow label="数据源" value={data?.data_source} />
        </dl>

        <section className="controls">
          <div className="control-head">
            <h2>调整时间</h2>
            <button type="button" className="text-btn" onClick={goNow}>
              回到现在
            </button>
          </div>

          <div className="inputs">
            <label>
              <span>日期</span>
              <input
                type="date"
                value={controlValue.slice(0, 10)}
                onChange={(event) => chooseDate(event.target.value)}
              />
            </label>
            <label>
              <span>时刻</span>
              <TimeField value={controlValue.slice(11, 16)} onCommit={chooseTime} />
            </label>
          </div>

          <div className="timeline">
            <input
              type="range"
              min="0"
              max="1435"
              step="5"
              value={minutesOfDay(controlDate)}
              onChange={(event) => chooseMinutes(event.target.value)}
              aria-label="选择一天中的时刻"
            />
            <div className="ticks" aria-hidden="true">
              <span>00:00</span>
              <span>06:00</span>
              <span>12:00</span>
              <span>18:00</span>
              <span>24:00</span>
            </div>
          </div>

          <div className="quick-row">
            {QUICK_TIMES.map((time) => (
              <button
                type="button"
                key={time}
                className="quick-btn"
                onClick={() => chooseTime(time)}
              >
                {time}
              </button>
            ))}
          </div>
        </section>

        <p className={`notice ${outsideWindow ? 'notice-warn' : ''}`}>
          {error
            ? '人数由 DeepSeek 调用预测工具生成；当前取数失败，原因见上方。'
            : outsideWindow
              ? '所选时刻在观测窗口之外，操场上没有人，模型返回 0。'
              : '人数由 DeepSeek 读取提示词与工具列表后调用预测工具生成；浏览器只能访问本接口。'}
        </p>

        <footer className="panel-foot">
          <div className="refresh-line">
            <span>每 20 分钟自动刷新</span>
            <span className="countdown">距下次 {formatCountdown(secondsLeft)}</span>
          </div>
          <div>
            上次更新{' '}
            {fetchedAt
              ? `${formatTimeCN(fetchedAt)}:${String(fetchedAt.getSeconds()).padStart(2, '0')}`
              : '—'}
            {data?.at ? ` · 数据对应 ${data.at.replace('T', ' ')}` : ''}
          </div>
        </footer>
      </aside>
    </div>
  )
}
