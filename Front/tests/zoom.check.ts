// 종이 크기 계산 스스로 확인: node tests/zoom.check.ts (tests/test_front_box.py가 함께 돌린다)
import assert from "node:assert/strict";
import { clampZoom, fitScale, MAX, MIN, paperScale } from "../src/zoom.ts";

assert.equal(clampZoom(MAX + 10), MAX);
assert.equal(clampZoom(MIN - 10), MIN);
assert.equal(fitScale(520), 1);
assert.equal(fitScale(700), 1.34); // 내림: 칸보다 넓어지지 않는다
assert.equal(fitScale(5000), 1.6);
assert.equal(fitScale(0), 0.5);
// 100% = 폭에 맞춘 크기. 폭이 바뀌면 같은 비율로 따라간다
assert.equal(paperScale(1.34, 100), 1.34);
assert.equal(paperScale(1.34, MAX), 2.68);
assert.equal(paperScale(1.6, MIN), 0.8);
console.log("종이 크기 계산 확인 끝");
