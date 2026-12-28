import { defineTheme } from "@astryxdesign/core/theme";
import { neutralTheme } from "@astryxdesign/theme-neutral";

// 화면 글꼴은 여기 한 곳에서만 정한다(결정 87). 파일은 index.css의 @font-face가 불러온다
const FONT = '"Pretendard Variable", "Malgun Gothic", sans-serif';

// 문서 위 상자(SPEC-001): 확인 필요 = 빨강, 확정 = 노랑. index.css가 쓴다
const REVIEW = "#d92d20";
const BOXES = { "--box-review": REVIEW, "--box-ok": "#d9a400" };

const OPEN_FIELD = { backgroundColor: "var(--color-background-surface)", border: "0", borderRadius: "0" };

// 화면의 색·글꼴·간격·모서리는 여기 한 곳에서 정한다(Astryx neutral 테마 위에 덮어쓴다). `astryx theme add/use`를 실행하면 이 파일을 덮어쓰니 쓰지 않는다
export const theme = defineTheme({
  name: "bridgedocs",
  extends: neutralTheme,
  tokens: {
    ...BOXES,
    "--color-error": REVIEW,
    "--font-family-body": FONT,
    "--font-family-heading": FONT,
    "--color-accent": "#24425f",
    "--color-accent-muted": "#dde6ee",
    "--color-text-accent": "#24425f",
    "--color-icon-accent": "#24425f",
    "--color-info-muted": "#dde6ee",
    "--color-background-blue": "#dde6ee",
    "--color-text-blue": "#24425f",
    "--color-icon-blue": "#24425f",
    "--color-text-primary": "#1c2126",
    "--color-text-secondary": "#505962",
    "--color-background-body": "#e9ecee",
    "--color-background-muted": "#f0f2f4",
    "--color-border": "#d5dade",
    "--color-border-emphasized": "#a5afb8",
    // 읽은 값은 문서 조각과 글자끼리 견주게 크게
    "--text-large-size": "18px",
    "--radius-inner": "2px",
    "--radius-element": "2px",
    "--radius-container": "2px",
    "--radius-page": "2px",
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
