import { memo, useEffect, useMemo, useRef } from 'react'
import {
  INNER_PATH,
  INFIELD_PATH,
  LANE_BOUNDARIES,
  OUTER_PATH,
  TRACK,
  buildRunners,
  pointOnTrack,
} from '../track'

function usePrefersReducedMotion() {
  return useMemo(
    () =>
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches,
    [],
  )
}

function TrackScene({ count, loading, error, outsideWindow }) {
  const ridersRef = useRef(null)
  const runners = useMemo(() => buildRunners(count), [count])
  const reducedMotion = usePrefersReducedMotion()

  useEffect(() => {
    const group = ridersRef.current
    if (!group) return undefined
    const nodes = group.querySelectorAll('.runner')
    const state = runners.map((runner) => ({ ...runner, distance: runner.start }))

    if (reducedMotion) {
      state.forEach((runner, index) => {
        const position = pointOnTrack(runner.distance, runner.radius)
        nodes[index]?.setAttribute('transform', `translate(${position.x} ${position.y})`)
      })
      return undefined
    }

    let frame = 0
    let previous = performance.now()

    const tick = (now) => {
      const delta = Math.min(0.05, (now - previous) / 1000)
      previous = now
      state.forEach((runner, index) => {
        runner.distance = (runner.distance + runner.speed * delta) % runner.perimeter
        const position = pointOnTrack(runner.distance, runner.radius)
        nodes[index]?.setAttribute('transform', `translate(${position.x} ${position.y})`)
      })
      frame = requestAnimationFrame(tick)
    }

    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [runners, reducedMotion])

  const { cx, cy } = TRACK
  const innerBottom = cy + TRACK.height / 2 - TRACK.lanes * TRACK.laneWidth
  const startLine = Array.from({ length: TRACK.lanes }, (_, lane) => (
    <rect
      key={lane}
      x={cx - 4}
      y={innerBottom + lane * TRACK.laneWidth}
      width={8}
      height={TRACK.laneWidth}
      fill={lane % 2 === 0 ? 'rgba(243, 232, 209, 0.7)' : 'rgba(28, 12, 8, 0.5)'}
    />
  ))

  const emptyMessage = loading
    ? '正在请求模型计算人数'
    : error
      ? '暂时取不到人数数据'
      : outsideWindow
        ? '这个时刻不在开放时段'
        : count === 0
          ? '此刻没有人在这条跑道上'
          : null

  return (
    <div className="scene">
      <svg
        className="track-svg"
        viewBox="0 0 1000 660"
        role="img"
        aria-label={`校园操场示意，${count} 人在跑道上跑步`}
      >
        <defs>
          <linearGradient id="trackSurface" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#a24936" />
            <stop offset="0.45" stopColor="#8d392b" />
            <stop offset="1" stopColor="#62241b" />
          </linearGradient>
          <radialGradient id="infield" cx="0.5" cy="0.35" r="0.85">
            <stop offset="0" stopColor="#38583f" />
            <stop offset="1" stopColor="#22382a" />
          </radialGradient>
          <clipPath id="infieldClip">
            <path d={INFIELD_PATH} />
          </clipPath>
        </defs>

        {/* 看台与树，给场地一点校园的边界 */}
        <g opacity="0.55" fill="#122e22">
          <circle cx="62" cy="128" r="26" />
          <circle cx="86" cy="158" r="18" />
          <circle cx="944" cy="520" r="30" />
          <circle cx="912" cy="556" r="18" />
          <circle cx="70" cy="560" r="22" />
          <circle cx="948" cy="132" r="20" />
        </g>

        <path d={OUTER_PATH} fill="url(#trackSurface)" stroke="#2a100b" strokeWidth="7" />
        <path d={OUTER_PATH} fill="none" stroke="rgba(243, 232, 209, 0.55)" strokeWidth="2" />

        {LANE_BOUNDARIES.slice(1, -1).map((path, index) => (
          <path
            key={path}
            d={path}
            fill="none"
            stroke="rgba(244, 232, 210, 0.42)"
            strokeWidth="1.4"
          />
        ))}

        <path d={INNER_PATH} fill="url(#infield)" stroke="rgba(243, 232, 209, 0.6)" strokeWidth="2.4" />

        <g clipPath="url(#infieldClip)" opacity="0.18">
          {Array.from({ length: 9 }, (_, index) => (
            <rect
              key={index}
              x="260"
              y={250 + index * 20}
              width="480"
              height="10"
              fill="#d7e6c6"
            />
          ))}
        </g>

        <g
          fill="none"
          stroke="rgba(236, 226, 205, 0.22)"
          strokeWidth="1.6"
          strokeLinecap="round"
        >
          <line x1="500" y1="256" x2="500" y2="404" />
          <circle cx="500" cy="330" r="34" />
          <rect x="268" y="308" width="12" height="44" rx="1" />
          <rect x="720" y="308" width="12" height="44" rx="1" />
        </g>

        <g>{startLine}</g>

        {/* 灯杆 */}
        <g stroke="rgba(236, 226, 205, 0.35)" strokeWidth="2">
          <line x1="150" y1="22" x2="150" y2="72" />
          <line x1="850" y1="22" x2="850" y2="72" />
        </g>
        <g fill="#f8d79c">
          <rect x="138" y="14" width="24" height="7" rx="3" />
          <rect x="838" y="14" width="24" height="7" rx="3" />
        </g>

        <g ref={ridersRef}>
          {runners.map((runner) => (
            <circle
              key={runner.id}
              className="runner"
              r={runner.r}
              fill={runner.color}
              opacity={runner.opacity}
              stroke="rgba(10, 8, 6, 0.45)"
              strokeWidth="1"
              transform={`translate(${runner.x} ${runner.y})`}
            />
          ))}
        </g>

      </svg>

      {emptyMessage && (
        <div className="scene-overlay" aria-live="polite">
          <p className="scene-empty">{emptyMessage}</p>
        </div>
      )}

      <div className="scene-caption" aria-hidden="true">
        <span className="scene-caption-dot" />
        逆时针 8 条跑道
      </div>
    </div>
  )
}

export default memo(TrackScene)
