// 종이 크기 계산. 화면의 100% = 가운데 칸의 폭에 맞춘 크기
const PAPER = 520;
export const MIN = 50;
export const MAX = 200;
export const STEP = 10;
const FIT_MIN = 50;
const FIT_MAX = 160;

export const clampZoom = (v: number): number => Math.round(Math.min(MAX, Math.max(MIN, v)));
// 가운데 칸의 폭에 맞춘 배율(1 = 폭 520px)
export const fitScale = (width: number): number => Math.min(FIT_MAX, Math.max(FIT_MIN, Math.floor((width / PAPER) * 100))) / 100;
// 종이를 그리는 배율
export const paperScale = (fit: number, zoom: number): number => (fit * zoom) / 100;
