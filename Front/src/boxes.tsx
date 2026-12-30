import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { PageImage } from "./api";
import { drawBox, moveBox, resizeBox, toPoint, type Box, type Corner, type Point } from "./box";

export type Row = { id: number; label: string; kind: string; box?: Box; ai?: boolean };
type Drag = { from: Point } & ({ do: "draw" } | { do: "move"; id: number; box: Box } | { do: "resize"; id: number; box: Box; corner: Corner });

const CORNERS: Corner[] = ["nw", "ne", "sw", "se"];
const STEP = 0.002; // 방향키 한 번: 쪽의 0.2%
const ARROWS: Record<string, [number, number]> = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] };
const place = (b: Box) => ({ left: `${b.x0 * 100}%`, top: `${b.y0 * 100}%`, width: `${(b.x1 - b.x0) * 100}%`, height: `${(b.y1 - b.y0) * 100}%` });

// 쪽 이미지 위에 칸 상자를 그리고 옮기고 크기를 바꾼다. 끌기 = 그리기, 상자 끌기 = 옮기기, 모서리 끌기 = 크기, 방향키/Shift+방향키/Delete
export function BoxCanvas({ img, page, rows, selected, names, onSelect, onBox, onDraw }: {
  img: PageImage;
  page: number;
  rows: Row[];
  selected: number | null;
  names: boolean; // 모든 상자의 칸 이름을 보인다
  onSelect: (id: number) => void;
  onBox: (id: number, box?: Box) => void;
  onDraw: (box: Box) => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const on = useRef<HTMLButtonElement>(null);
  const drag = useRef<Drag | null>(null);
  const [ghost, setGhost] = useState<Box | null>(null); // 그리는 중인 상자
  useEffect(() => {
    on.current?.scrollIntoView({ block: "nearest" });
  }, [selected, page]);

  const at = (e: PointerEvent) => toPoint(e.clientX, e.clientY, root.current!.getBoundingClientRect());
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const el = e.target as HTMLElement;
    const row = rows.find((r) => String(r.id) === el.closest<HTMLElement>("[data-id]")?.dataset.id);
    const corner = el.dataset.corner as Corner | undefined;
    const from = at(e);
    drag.current = !row?.box ? { do: "draw", from } : corner ? { do: "resize", from, id: row.id, box: row.box, corner } : { do: "move", from, id: row.id, box: row.box };
    if (row) onSelect(row.id);
    root.current!.setPointerCapture(e.pointerId); // 쪽 밖으로 끌어도 이어진다
  };
  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const p = at(e);
    if (d.do === "draw") setGhost(drawBox(page, d.from, p));
    else if (d.do === "move") onBox(d.id, moveBox(d.box, p.x - d.from.x, p.y - d.from.y));
    else onBox(d.id, resizeBox(d.box, d.corner, p));
  };
  const end = (e: PointerEvent, keep: boolean) => {
    const d = drag.current;
    drag.current = null;
    setGhost(null);
    const box = keep && d?.do === "draw" ? drawBox(page, d.from, at(e)) : null;
    if (box) onDraw(box);
  };
  const key = (e: KeyboardEvent, r: Row) => {
    const step = ARROWS[e.key];
    if (e.key === "Delete") onBox(r.id, undefined);
    else if (step && e.shiftKey) onBox(r.id, resizeBox(r.box!, "se", { x: r.box!.x1 + step[0], y: r.box!.y1 + step[1] }));
    else if (step) onBox(r.id, moveBox(r.box!, ...step));
    else return;
    e.preventDefault(); // 방향키로 쪽이 같이 움직이지 않게
  };

  return (
    <div ref={root} className={`shot draw${names ? " names" : ""}`} onPointerDown={down} onPointerMove={move} onPointerUp={(e) => end(e, true)} onPointerCancel={(e) => end(e, false)}>
      <img src={`data:image/jpeg;base64,${img.src}`} alt={`${page}쪽`} draggable={false} />
      {rows.map(
        (r) =>
          r.box?.page === page && (
            <button
              key={r.id}
              ref={r.id === selected ? on : undefined}
              data-id={r.id}
              aria-label={`${r.label || "이름 없는 칸"} 상자. 방향키로 옮기고 Shift와 방향키로 크기를 바꾸고 Delete로 지워요`}
              aria-pressed={r.id === selected}
              className={[r.id === selected && "on", r.ai && "ai"].filter(Boolean).join(" ")}
              style={place(r.box)}
              onFocus={() => onSelect(r.id)}
              onKeyDown={(e) => key(e, r)}
            >
              <span>{r.ai ? "AI · " : ""}{r.label || "이름 없음"}</span>
              <b>{r.id === selected && CORNERS.map((c) => <i key={c} data-corner={c} className={c} />)}</b>
            </button>
          ),
      )}
      {ghost && <div className="ghost" style={place(ghost)} />}
    </div>
  );
}
