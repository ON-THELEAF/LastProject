import { defineTheme } from "@astryxdesign/core/theme";
import { neutralTheme } from "@astryxdesign/theme-neutral";

// 화면 글꼴은 여기 한 곳에서만 정한다(결정 87). 파일은 index.css의 @font-face가 불러온다
const FONT = '"Pretendard Variable", "Malgun Gothic", sans-serif';

// Astryx neutral 테마에서 글꼴만 바꾼 것. `astryx theme add/use`를 실행하면 이 파일을 덮어쓰니 쓰지 않는다
export const theme = defineTheme({
  name: "bridgedocs",
  extends: neutralTheme,
  tokens: { "--font-family-body": FONT, "--font-family-heading": FONT },
});
