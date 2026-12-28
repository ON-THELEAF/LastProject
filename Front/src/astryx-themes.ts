import { defineTheme } from "@astryxdesign/core/theme";
import { neutralTheme } from "@astryxdesign/theme-neutral";

// 화면 글꼴은 여기 한 곳에서만 정한다(결정 87). 파일은 index.css의 @font-face가 불러온다
const FONT = '"Pretendard Variable", "Malgun Gothic", sans-serif';

const OPEN_FIELD = { backgroundColor: "var(--color-background-muted)", borderBlock: "1px solid var(--color-border-emphasized)", borderRadius: "0" };

// Astryx neutral 테마에서 글꼴만 바꾼 것. `astryx theme add/use`를 실행하면 이 파일을 덮어쓰니 쓰지 않는다
export const theme = defineTheme({
  name: "bridgedocs",
  extends: neutralTheme,
  tokens: {
    "--font-family-body": FONT,
    "--font-family-heading": FONT,
    "--color-accent": "#1f5c57",
    "--color-accent-muted": "#dcebe8",
    "--color-text-accent": "#1f5c57",
    "--color-icon-accent": "#1f5c57",
    "--color-text-primary": "#1b2321",
    "--color-text-secondary": "#4d5956",
    "--color-background-body": "#f3f5f4",
    "--color-background-muted": "#eef1f0",
    "--color-border": "#dce1df",
    "--color-border-emphasized": "#aeb9b6",
    "--radius-inner": "3px",
    "--radius-element": "4px",
    "--radius-container": "4px",
    "--radius-page": "6px",
    "--shadow-low": "none",
  },
  components: {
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
