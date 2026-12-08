// 跑道几何：标准体育场形（两段直道 + 两个半圆），以像素为单位。
// 所有坐标都基于 1000 × 660 的 SVG 视口。

export const TRACK = {
  cx: 500,
  cy: 330,
  width: 800,
  height: 500,
  lanes: 8,
  laneWidth: 21,
}

const L = (TRACK.width - TRACK.height) / 2 // 直道半长
const INNER_INSET = TRACK.lanes * TRACK.laneWidth

/** 内缩 inset 后的体育场轮廓路径。 */
export function stadiumPath(inset) {
  const r = TRACK.height / 2 - inset
  const { cx, cy } = TRACK
  const left = cx - L
  const right = cx + L
  return [
    `M ${left} ${cy - r}`,
    `L ${right} ${cy - r}`,
    `A ${r} ${r} 0 0 1 ${right} ${cy + r}`,
    `L ${left} ${cy + r}`,
    `A ${r} ${r} 0 0 1 ${left} ${cy - r}`,
    'Z',
  ].join(' ')
}

export const OUTER_PATH = stadiumPath(0)
export const INNER_PATH = stadiumPath(INNER_INSET)
export const INFIELD_PATH = stadiumPath(INNER_INSET + 6)

export const LANE_BOUNDARIES = Array.from(
  { length: TRACK.lanes + 1 },
  (_, index) => stadiumPath(index * TRACK.laneWidth),
)

export const OUTER_RADIUS = TRACK.height / 2
export const INNER_RADIUS = TRACK.height / 2 - INNER_INSET

/** 车道中心线的半径（lane 0 为最外道）。 */
export function laneRadius(lane) {
  return TRACK.height / 2 - TRACK.laneWidth * (lane + 0.5)
}

function lanePerimeter(radius) {
  return 4 * L + 2 * Math.PI * radius
}

/**
 * 沿逆时针方向、按弧长 s 取车道中心线上的一点。
 * 下直道向右 → 右弯向上 → 上直道向左 → 左弯向下。
 */
export function pointOnTrack(s, radius) {
  const { cx, cy } = TRACK
  const total = lanePerimeter(radius)
  let distance = ((s % total) + total) % total
  const straight = 2 * L
  const arc = Math.PI * radius

  if (distance < straight) {
    return { x: cx - L + distance, y: cy + radius }
  }
  distance -= straight
  if (distance < arc) {
    const phi = Math.PI / 2 - distance / radius
    return {
      x: cx + L + radius * Math.cos(phi),
      y: cy + radius * Math.sin(phi),
    }
  }
  distance -= arc
  if (distance < straight) {
    return { x: cx + L - distance, y: cy - radius }
  }
  distance -= straight
  const phi = -Math.PI / 2 - distance / radius
  return {
    x: cx - L + radius * Math.cos(phi),
    y: cy + radius * Math.sin(phi),
  }
}

export { lanePerimeter }

/** 稳定的小型伪随机数生成器，保证人数不变时画面不跳。 */
export function mulberry32(seed) {
  let a = seed >>> 0
  return function next() {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const JERSEYS = [
  '#f6e7c8',
  '#f3b24b',
  '#e7744f',
  '#8fd0c0',
  '#a8c66c',
  '#efd7a4',
  '#86bdd8',
  '#f0a0a0',
]

// 中间几道稍微更拥挤一些
const LANE_WEIGHTS = [0.07, 0.1, 0.14, 0.18, 0.18, 0.14, 0.11, 0.08]

function pickLane(random) {
  const roll = random()
  let sum = 0
  for (let lane = 0; lane < LANE_WEIGHTS.length; lane += 1) {
    sum += LANE_WEIGHTS[lane]
    if (roll <= sum) return lane
  }
  return LANE_WEIGHTS.length - 1
}

export const MAX_DOTS = 160

/** 根据人数生成跑步者：车道、速度、初始弧长、颜色、大小。 */
export function buildRunners(count) {
  const total = Math.max(0, Math.min(MAX_DOTS, Math.round(Number(count) || 0)))
  const random = mulberry32(1337 + total * 7919)
  const runners = []

  for (let index = 0; index < total; index += 1) {
    const lane = pickLane(random)
    const radius = laneRadius(lane)
    const perimeter = lanePerimeter(radius)
    const start = random() * perimeter
    const position = pointOnTrack(start, radius)
    // 内道稍快，外加一点个体差异
    const speed = 36 + (TRACK.lanes - 1 - lane) * 2.1 + random() * 9

    runners.push({
      id: `${total}-${index}`,
      lane,
      radius,
      perimeter,
      start,
      speed,
      x: position.x,
      y: position.y,
      r: 4.0 + random() * 1.9,
      opacity: 0.82 + random() * 0.18,
      color: JERSEYS[Math.floor(random() * JERSEYS.length)],
    })
  }
  return runners
}
