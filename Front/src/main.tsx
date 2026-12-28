import "./index.css"; // 맨 먼저: CSS 층 순서를 정한다
import React from "react";
import ReactDOM from "react-dom/client";
import { InternationalizationProvider } from "@astryxdesign/core/i18n";
import koKR from "@astryxdesign/core/locales/ko-KR.generated.js";
import { Theme } from "@astryxdesign/core/theme";
import { theme } from "./astryx-themes";
import App from "./App";
import { Gate } from "./login";

// Astryx 한국어 번역에 빠져 있어 화면 읽기 프로그램이 영어로 읽던 이름
const ko = { ...koKR, "@astryx.scrollRegion.label": "내용", "@astryx.kbd.key.left": "왼쪽 화살표", "@astryx.kbd.key.right": "오른쪽 화살표" };

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <InternationalizationProvider locale="ko-KR" messages={{ "ko-KR": ko }}>
      <Theme theme={theme}>
        <Gate>{(user, leave, change) => <App user={user} onLogout={leave} onUser={change} />}</Gate>
      </Theme>
    </InternationalizationProvider>
  </React.StrictMode>,
);
