// 상자 좌표 계산 스스로 확인: node tests/box.check.ts (tests/test_front_box.py가 전체 테스트에서 함께 돌린다)
import assert from "node:assert/strict";
import { drawBox, MIN_H, MIN_W, moveBox, resizeBox, toPoint, type Box } from "../src/box.ts";

const rect = { left: 100, top: 50, width: 500, height: 1000 };
assert.deepEqual(toPoint(350, 300, rect), { x: 0.5, y: 0.25 });
assert.deepEqual(toPoint(0, 5000, rect), { x: 0, y: 1 }); // 쪽 밖

const want: Box = { page: 2, x0: 0.2, y0: 0.3, x1: 0.6, y1: 0.4 };
const [a, b] = [{ x: 0.2, y: 0.3 }, { x: 0.6, y: 0.4 }];
assert.deepEqual(drawBox(2, a, b), want);
assert.deepEqual(drawBox(2, b, a), want); // 거꾸로 끌기
assert.deepEqual(drawBox(2, { x: 0.6, y: 0.3 }, { x: 0.2, y: 0.4 }), want);
assert.equal(drawBox(1, a, a), null); // 그냥 누름
assert.equal(drawBox(1, a, { x: 0.6, y: 0.301 }), null);

assert.deepEqual(moveBox(want, 0.1, -0.1), { page: 2, x0: 0.3, y0: 0.2, x1: 0.7, y1: 0.3 });
assert.deepEqual(moveBox(want, 9, 9), { page: 2, x0: 0.6, y0: 0.9, x1: 1, y1: 1 }); // 크기는 그대로
assert.deepEqual(moveBox(want, -9, -9), { page: 2, x0: 0, y0: 0, x1: 0.4, y1: 0.1 });

assert.deepEqual(resizeBox(want, "se", { x: 0.8, y: 0.5 }), { ...want, x1: 0.8, y1: 0.5 });
assert.deepEqual(resizeBox(want, "nw", { x: 0.1, y: 0.1 }), { ...want, x0: 0.1, y0: 0.1 });
assert.deepEqual(resizeBox(want, "ne", { x: 0.7, y: 0.2 }), { ...want, x1: 0.7, y0: 0.2 });

// 아무렇게나 끌어도 늘 쪽 안이고 최소 크기 이상
for (let i = 0; i < 20000; i++) {
  const p = () => ({ x: Math.random() * 1.4 - 0.2, y: Math.random() * 1.4 - 0.2 });
  const inside = () => { const q = p(); return toPoint(q.x, q.y, { left: 0, top: 0, width: 1, height: 1 }); };
  let box = drawBox(1, inside(), inside());
  if (!box) continue;
  for (const c of ["nw", "ne", "sw", "se"] as const) {
    box = moveBox(resizeBox(box, c, p()), p().x - 0.5, p().y - 0.5);
    assert.ok(box.x0 >= 0 && box.y0 >= 0 && box.x1 <= 1 && box.y1 <= 1, JSON.stringify(box));
    assert.ok(box.x1 - box.x0 > MIN_W - 3e-4 && box.y1 - box.y0 > MIN_H - 3e-4, JSON.stringify(box));
  }
}
console.log("상자 계산 확인 끝");

// AI 제안 합치기: 상자 없는 칸·작은 값 상자는 제안한 칸 크기로, 겹치지 않는 제안은 새 칸으로
const { merge } = await import("../src/box.ts");
const big = { page: 1, x0: 0.2, y0: 0.1, x1: 0.6, y1: 0.14 };
const other = { page: 1, x0: 0.2, y0: 0.3, x1: 0.6, y1: 0.34 };
const got = merge(
  [{ id: 1, label: "성명", kind: "auto", box: { page: 1, x0: 0.25, y0: 0.11, x1: 0.3, y1: 0.13 } }, { id: 2, label: "메모", kind: "auto" }],
  [{ label: "이름", kind: "auto", box: big }, { label: "주소", kind: "auto", box: other }],
  3,
);
assert.deepEqual(got, [
  { id: 1, label: "성명", kind: "auto", box: big, ai: true },
  { id: 2, label: "메모", kind: "auto" },
  { id: 3, label: "주소", kind: "auto", box: other, ai: true },
]);
