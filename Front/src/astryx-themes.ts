import { defineTheme } from "@astryxdesign/core/theme";
import { neutralTheme } from "@astryxdesign/theme-neutral";

// 화면 글꼴은 여기 한 곳에서만 정한다(결정 87). 파일은 index.css의 @font-face가 불러온다
const FONT = '"Pretendard Variable", "Malgun Gothic", sans-serif';

const OPEN_FIELD = { backgroundColor: "var(--color-background-surface)", border: "0", borderRadius: "0" };

// Astryx neutral 테마에서 글꼴만 바꾼 것. `astryx theme add/use`를 실행하면 이 파일을 덮어쓰니 쓰지 않는다
export const theme = defineTheme({
  name: "bridgedocs",
  extends: neutralTheme,
  tokens: {
    "--font-family-body": FONT,
    "--font-family-heading": FONT,
    "--color-accent": "#24425f",
    "--color-accent-muted": "#dde6ee",
    "--color-text-accent": "#24425f",
    "--color-icon-accent": "#24425f",
    "--color-text-primary": "#1c2126",
    "--color-text-secondary": "#505962",
    "--color-background-body": "#e9ecee",
    "--color-background-muted": "#f0f2f4",
    "--color-border": "#d5dade",
    "--color-border-emphasized": "#a5afb8",
    "--radius-inner": "2px",
    "--radius-element": "2px",
    "--radius-container": "2px",
    "--radius-page": "2px",
    "--shadow-low": "none",
  },
  components: {
    "top-nav": {
      base: {
        backgroundColor: "var(--color-accent)",
        color: "var(--color-on-dark)",
        "--color-text-primary": "var(--color-on-dark)",
        "--color-text-secondary": "#d3dde6",
        "--color-neutral": "#ffffff26",
        "--color-overlay-hover": "#ffffff1a",
        "--color-icon-success": "#7fd08a",
        "--color-icon-error": "#ff9c8f",
      },
    },
    button: {
      "variant:secondary": { backgroundColor: "var(--color-background-surface)", border: "1px solid var(--color-border-emphasized)" },
    },
    badge: { base: { borderRadius: "var(--radius-inner)" } },
    // 확인 중인 칸: 상태색으로 칠하지 않는다. 상태는 글자와 값 자리 상자가 보인다
    card: { "variant:red": OPEN_FIELD, "variant:yellow": OPEN_FIELD },
    "table-header-cell": { base: { backgroundColor: "var(--color-background-muted)", color: "var(--color-text-secondary)" } },
    "table-cell": { base: { color: "var(--color-text-primary)" } },
  },
});
