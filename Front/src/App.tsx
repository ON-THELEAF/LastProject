import { useCallback, useEffect, useState } from "react";
import { AppShell } from "@astryxdesign/core/AppShell";
import { Badge } from "@astryxdesign/core/Badge";
import { Button } from "@astryxdesign/core/Button";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { TopNav, TopNavItem } from "@astryxdesign/core/TopNav";
import { call, DATA_EXT, report, type Template } from "./api";
import { DocumentManager } from "./documents";
import { ExportPage } from "./export";
import { Home } from "./home";
import { Pick } from "./pick";
import { Reader } from "./read";
import { useReaderStore } from "./store";
import type { Screen } from "./ui";
import { Verify } from "./verify";

const READING: Screen[] = ["reader", "pick", "verify", "export"];
const MENU: [Screen, string][] = [
  ["home", "홈"],
  ["reader", "문서 읽기"],
  ["builder", "문서 만들기"],
  ["documents", "문서 관리"],
];
type ServerStatus = { models_ok: boolean; message: string };

export default function App() {
  const [screen, setScreen] = useState<Screen>("home");
  const [templates, setTemplates] = useState<Template[]>([]);
  const [server, setServer] = useState<ServerStatus | null>(null); // null = 연결 안 됨
  const store = useReaderStore();

  const refreshTemplates = useCallback(async () => {
    const list = await call<Template[]>("list_templates");
    setTemplates(list);
    return list;
  }, []);
  useEffect(() => {
    refreshTemplates().catch(report);
  }, [refreshTemplates]);

  useEffect(() => {
    const check = () => call<ServerStatus>("status").then(setServer, () => setServer(null));
    check();
    const timer = setInterval(check, 10000);
    // 놓는 곳 밖에 떨어뜨린 파일을 브라우저가 열어 화면(읽은 문서)이 사라지는 것을 막는다
    const block = (e: globalThis.DragEvent) => e.preventDefault();
    window.addEventListener("dragover", block);
    window.addEventListener("drop", block);
    return () => {
      clearInterval(timer);
      window.removeEventListener("dragover", block);
      window.removeEventListener("drop", block);
    };
  }, []);

  // 홈에 놓은 파일: 데이터 파일은 문서 만들기, 나머지는 문서 읽기(FEAT-002)
  const route = async (files: File[]) => {
    const data = files.filter((f) => DATA_EXT.test(f.name));
    if (data.length === files.length) return setScreen("builder");
    if (data.length) return "읽을 문서와 데이터 파일이 섞여 있어요. 한 종류만 골라 다시 넣어 주세요.";
    await store.addFiles(files);
    setScreen("reader");
  };

  // '문서 읽기' 메뉴는 하던 단계로 돌아간다
  const [step, setStep] = useState<Screen>("reader");
  const go = (s: Screen) => {
    setScreen(s);
    if (READING.includes(s)) setStep(s);
  };

  return (
    <AppShell
      topNav={
        <TopNav
          label="주 메뉴"
          heading={<Heading level={3}>BridgeDocs</Heading>}
          startContent={MENU.map(([s, label]) => (
            <TopNavItem
              key={s}
              label={label}
              isSelected={s === "reader" ? READING.includes(screen) : s === screen}
              onClick={() => go(s === "reader" && !READING.includes(screen) ? step : s)}
            />
          ))}
          endContent={<Badge variant={server ? "success" : "error"} label={server ? "서버 온라인" : "서버 오프라인"} />}
        />
      }
    >
      {screen === "home" && <Home go={go} route={route} />}
      {screen === "reader" && <Reader go={go} store={store} blocked={server && !server.models_ok ? server.message : ""} />}
      {screen === "pick" && <Pick go={go} store={store} />}
      {screen === "verify" && <Verify go={go} store={store} />}
      {screen === "export" && <ExportPage go={go} store={store} />}
      {screen === "documents" && <DocumentManager templates={templates} refresh={refreshTemplates} />}
      {screen === "builder" && (
        <EmptyState
          title="문서 만들기는 준비 중이에요"
          description="데이터로 워드 양식을 채우는 기능은 다음 버전에서 쓸 수 있어요."
          actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />}
        />
      )}
    </AppShell>
  );
}
