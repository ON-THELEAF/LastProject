// 종이 크기(%) 계산. 100% = 폭 520px
export const PAPER = 520;
export const MIN = 50;
export const MAX = 200;
export const STEP = 10;
const FIT_MAX = 160;

export const clampZoom = (v: number): number => Math.round(Math.min(MAX, Math.max(MIN, v)));
// 처음 크기: 가운데 칸의 폭에 맞춤
export const fitZoom = (width: number): number => clampZoom(Math.min(FIT_MAX, Math.floor((width / PAPER) * 100)));
// 휠 버튼 끌기: 위로 2px마다 1% 커진다
export const dragZoom = (start: number, fromY: number, y: number): number => clampZoom(start + (fromY - y) / 2);
