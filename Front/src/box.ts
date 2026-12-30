// 칸 상자 좌표 계산. 모두 쪽 크기에 대한 비율(0~1)이라 화면 크기가 달라도 같은 자리다.
export type Box = { page: number; x0: number; y0: number; x1: number; y1: number };
export type Point = { x: number; y: number };
export type Corner = "nw" | "ne" | "sw" | "se";

export const MIN_W = 0.01;
export const MIN_H = 0.006; // A4에서 약 2mm

const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
const round = (v: number) => Math.round(v * 1e4) / 1e4;

// 화면 좌표(px) → 쪽 비율. 쪽 밖은 가장자리로
export const toPoint = (px: number, py: number, r: { left: number; top: number; width: number; height: number }): Point => ({
  x: clamp((px - r.left) / r.width),
  y: clamp((py - r.top) / r.height),
});

// 끈 두 점 → 상자. 어느 방향으로 끌어도 같고, 너무 작으면(그냥 누름) null
export function drawBox(page: number, a: Point, b: Point): Box | null {
  const box = { page, x0: round(Math.min(a.x, b.x)), y0: round(Math.min(a.y, b.y)), x1: round(Math.max(a.x, b.x)), y1: round(Math.max(a.y, b.y)) };
  return box.x1 - box.x0 < MIN_W || box.y1 - box.y0 < MIN_H ? null : box;
}

// 크기는 그대로 두고 옮긴다. 쪽 밖으로 나가지 않는다
export function moveBox(b: Box, dx: number, dy: number): Box {
  const mx = clamp(dx, -b.x0, 1 - b.x1);
  const my = clamp(dy, -b.y0, 1 - b.y1);
  return { ...b, x0: round(b.x0 + mx), y0: round(b.y0 + my), x1: round(b.x1 + mx), y1: round(b.y1 + my) };
}

// 한 모서리를 p로. 맞은편 모서리는 그대로이고, 넘어가면 뒤집히지 않고 최소 크기에서 멈춘다
export function resizeBox(b: Box, corner: Corner, p: Point): Box {
  const next = { ...b };
  if (corner.endsWith("w")) next.x0 = round(clamp(p.x, 0, Math.max(0, b.x1 - MIN_W)));
  else next.x1 = round(clamp(p.x, Math.min(1, b.x0 + MIN_W), 1));
  if (corner.startsWith("n")) next.y0 = round(clamp(p.y, 0, Math.max(0, b.y1 - MIN_H)));
  else next.y1 = round(clamp(p.y, Math.min(1, b.y0 + MIN_H), 1));
  return next;
}

// AI가 제안한 상자를 칸 목록에 합친다. 값 크기의 작은 상자는 그 자리를 덮는 제안 상자(칸 크기)로 넓히고,
// 어느 칸과도 겹치지 않는 제안은 새 칸이 된다. ai 표시는 사람이 고치면 화면에서 지운다
export function merge<R extends { id: number; label: string; kind: string; box?: Box; ai?: boolean }>(rows: R[], proposed: { label: string; kind: string; box: Box }[], nextId: number) {
  const centerIn = (a: Box, b: Box) => a.page === b.page && (a.x0 + a.x1) / 2 >= b.x0 && (a.x0 + a.x1) / 2 <= b.x1 && (a.y0 + a.y1) / 2 >= b.y0 && (a.y0 + a.y1) / 2 <= b.y1;
  const used = new Set<number>();
  const widened = rows.map((r) => {
    const i = r.box ? proposed.findIndex((p, n) => !used.has(n) && centerIn(r.box!, p.box)) : -1;
    if (i < 0) return r;
    used.add(i);
    return { ...r, box: proposed[i].box, ai: true };
  });
  const added = proposed.filter((p, i) => !used.has(i) && !rows.some((r) => r.box && (centerIn(r.box, p.box) || centerIn(p.box, r.box))));
  return [...widened, ...added.map((p, n) => ({ ...p, id: nextId + n, ai: true }) as R)];
}
