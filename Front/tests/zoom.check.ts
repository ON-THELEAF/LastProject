// 종이 크기 계산 스스로 확인: node tests/zoom.check.ts (tests/test_front_box.py가 함께 돌린다)
import assert from "node:assert/strict";
import { clampZoom, dragZoom, fitZoom, MAX, MIN } from "../src/zoom.ts";

assert.equal(clampZoom(MAX + 10), MAX);
assert.equal(clampZoom(MIN - 10), MIN);
assert.equal(fitZoom(520), 100);
assert.equal(fitZoom(700), 134); // 내림: 칸보다 넓어지지 않는다
assert.equal(fitZoom(5000), 160);
assert.equal(fitZoom(0), MIN);
assert.equal(dragZoom(100, 300, 200), 150); // 위로 끌면 커짐
assert.equal(dragZoom(100, 300, 340), 80);
assert.equal(dragZoom(100, 300, -5000), MAX);
assert.equal(dragZoom(100, 300, 5000), MIN);
console.log("종이 크기 계산 확인 끝");
