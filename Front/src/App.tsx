import { useCallback, useEffect, useRef, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { AppShell } from "@astryxdesign/core/AppShell";
import { Button } from "@astryxdesign/core/Button";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutHeader } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Text } from "@astryxdesign/core/Text";
import { TopNav, TopNavItem } from "@astryxdesign/core/TopNav";
import { VStack } from "@astryxdesign/core/VStack";
import { Admin, ChangePassword, ROLE, AuditLog } from "./admin";
import { call, DATA_EXT, endSession, isUploading, pollStatus, report, type Doc, type PageImage, type Template } from "./api";
import { Check } from "./check";
import { DocumentManager } from "./documents";
import { ExportPage } from "./export";
import { FormList } from "./forms";
import { Home } from "./home";
import type { User } from "./login";
import { Maker, useMaker } from "./make";
import { Pick } from "./pick";
import { Reader } from "./read";
import { Register } from "./register";
import { useReaderStore } from "./store";
import { Status, type Screen } from "./ui";
import { Verify } from "./verify";

const READING: Screen[] = ["reader", "pick", "verify", "check", "export"];
const MENU: [Screen, string][] = [
  ["home", "홈"],
  ["reader", "문서 읽기"],
  ["builder", "문서 만들기"],
  ["documents", "문서 관리"],
];
type ServerStatus = { models_ok: boolean; message: string };

export default function App({ user, onLogout, onUser }: { user: User; onLogout: () => void; onUser: (user: User) => void }) {
  const admin = user.role === "admin";
  const [shown, setScreen] = useState<Screen>("home");
  const screen = shown === "admin" && !admin ? "home" : shown; // 관리 화면을 보다가 직원이 됐다
  const [templates, setTemplates] = useState<Template[]>([]);
  const [server, setServer] = useState<ServerStatus | null>(null); // null = 연결 안 됨
  const store = useReaderStore();
  const maker = useMaker();

  const refreshTemplates = useCallback(async () => {
    const list = await call<Template[]>("list_templates");
    setTemplates(list);
    return list;
  }, []);
  useEffect(() => {
    refreshTemplates().catch(report);
  }, [refreshTemplates]);

  useEffect(() => {
    const check = () => pollStatus<ServerStatus>().then(setServer, () => setServer(null));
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
    if (data.length === files.length) {
      void maker.addFile(files);
      return setScreen("builder");
    }
    if (data.length) return "읽을 문서와 데이터 파일이 섞여 있어요. 한 종류만 골라 다시 넣어 주세요.";
    await store.addFiles(files);
    setScreen("reader");
  };

  // '문서 읽기' 메뉴는 하던 단계로 돌아간다
  const [checked, setChecked] = useState(""); // 문서 검증 중인 문서(json_path)
  const [step, setStep] = useState<Screen>("reader");
  const show = (s: Screen) => {
    dirty.current = false;
    setScreen(s);
    if (["reader", "pick", "export"].includes(s)) setChecked(""); // 다른 메뉴에 다녀오는 것은 그대로 둔다
    if (READING.includes(s)) setStep(s);
  };
  // 양식을 그리던 중이면 한 번 묻고 나간다
  const dirty = useRef(false);
  const [leaving, setLeaving] = useState<Screen | null>(null);
  const go = (s: Screen) => (dirty.current ? setLeaving(s) : show(s));
  // 새로 고침하거나 창을 닫으면 읽던 문서와 쪽 그림이 사라진다: 먼저 묻는다
  const hasWork = useRef(false);
  hasWork.current = store.reading || store.docs.length + store.toPick.length > 0 || !!maker.job;
  useEffect(() => {
    const ask = (e: BeforeUnloadEvent) => (dirty.current || hasWork.current) && e.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, []);

  const [asking, setAsking] = useState(false); // 로그아웃하면 화면의 문서가 사라진다고 묻는 중
  const [unsaved, setUnsaved] = useState(""); // 저장하지 못한 이유. 있으면 [로그아웃]이 저장하지 않고 나간다
  const [loggingOut, setLoggingOut] = useState(false);
  const stopAsking = () => {
    setAsking(false);
    setUnsaved("");
  };
  const logout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      // 방금 누른 판정이 저장되기 전에 세션이 끝나지 않게
      const reason = unsaved ? "" : await store.saved().then(() => "", (err) => (err instanceof Error ? err.message : String(err)));
      if (reason) {
        setUnsaved(reason);
        setAsking(true);
        return setLoggingOut(false);
      }
      await endSession();
      onLogout();
    } catch (err) {
      setLoggingOut(false);
      stopAsking();
      report(err);
    }
  };

  const [changingPassword, setChangingPassword] = useState(false);
  const [source, setSource] = useState<Doc>(); // 등록할 문서(없으면 빈 서식 파일)
  const [registered, setRegistered] = useState<string[]>([]); // 양식으로 등록한 문서(json_path)
  const [shelf, setShelf] = useState("forms");
  const register = (doc?: Doc) => {
    setSource(doc);
    go("register");
  };

  return (
    <AppShell
      topNav={
        <TopNav
          label="주 메뉴"
          heading={<Heading level={3}>BridgeDocs</Heading>}
          startContent={[...MENU, (admin ? (["admin", "관리"] as [Screen, string]) : (["audit", "변경 기록"] as [Screen, string]))].map(([s, label]) => (
            <TopNavItem
              key={s}
              label={label}
              isSelected={s === "reader" ? READING.includes(screen) : s === screen || (s === "documents" && screen === "register")}
              onClick={() => go(s === "reader" && !READING.includes(screen) ? step : s)}
            />
          ))}
          endContent={
            <HStack gap={2} vAlign="center">
              <VStack maxWidth={140}>
                <Text maxLines={1}>{`${user.name} (${ROLE[user.role]})`}</Text>
              </VStack>
              <Button label="비밀번호 바꾸기" size="sm" onClick={() => setChangingPassword(true)} />
              <Button label="로그아웃" size="sm" isLoading={loggingOut} onClick={() => (dirty.current || hasWork.current || store.waiting.length || isUploading() ? setAsking(true) : logout())} />
              <Status variant={server ? "success" : "error"} label={server ? "서버 온라인" : "서버 오프라인"} />
            </HStack>
          }
        />
      }
    >
      {screen === "home" && <Home go={go} route={route} />}
      {screen === "reader" && <Reader go={go} store={store} blocked={server && !server.models_ok ? server.message : ""} />}
      {screen === "pick" && <Pick go={go} store={store} />}
      {screen === "verify" && <Verify go={go} store={store} admin={admin} registered={registered} onRegister={register} at={checked} onCheck={(doc) => {
        setChecked(doc.json_path);
        go("check");
      }} />}
      {screen === "check" && <Check go={go} store={store} path={checked} admin={admin} />}
      {screen === "export" && <ExportPage go={go} store={store} />}
      {screen === "audit" && !admin && <AuditLog own />}
      {screen === "documents" && (
        <Layout
          header={
            <LayoutHeader padding={3}>
              <SegmentedControl label="양식 종류" value={shelf} onChange={setShelf}>
                <SegmentedControlItem value="forms" label="읽기 양식" />
                <SegmentedControlItem value="word" label="워드 양식(문서 만들기)" />
              </SegmentedControl>
            </LayoutHeader>
          }
          content={
            <LayoutContent padding={0}>
              {shelf === "forms" ? <FormList admin={admin} onRegister={() => register()} /> : <DocumentManager admin={admin} templates={templates} refresh={refreshTemplates} />}
            </LayoutContent>
          }
        />
      )}
      {screen === "admin" && <Admin onResultDeleted={store.forget} user={user} saved={store.saved} onRole={(role) => onUser({ ...user, role })} onDeleted={onLogout} />}
      {changingPassword && <ChangePassword onClose={() => setChangingPassword(false)} onDone={() => report("비밀번호를 바꿨어요")} />}
      {screen === "register" && (
        <Register
          doc={source}
          docPages={source && Array.isArray(store.images[source.json_path]) ? (store.images[source.json_path] as PageImage[]) : undefined}
          onDirty={(d) => (dirty.current = d)}
          onExit={() => go(source ? "verify" : "documents")}
          onSaved={() => source && setRegistered((r) => [...r, source.json_path])}
          onForms={() => {
            setShelf("forms");
            go("documents");
          }}
        />
      )}
      <AlertDialog
        isOpen={!!leaving}
        onOpenChange={(open) => !open && setLeaving(null)}
        title="등록하던 양식을 버릴까요?"
        description="아직 저장하지 않았어요. 나가면 그린 상자와 칸이 사라져요."
        actionLabel="버리고 나가기"
        cancelLabel="계속 등록하기"
        onAction={() => {
          show(leaving!);
          setLeaving(null);
        }}
      />
      <AlertDialog
        isOpen={asking}
        onOpenChange={(open) => !open && stopAsking()}
        title={unsaved ? "저장하지 못한 문서가 있어요" : "로그아웃할까요?"}
        description={
          unsaved
            ? `${unsaved}. 지금 로그아웃하면 마지막에 확인한 값이 저장되지 않아요. [취소]를 누르고 다시 로그아웃하면 한 번 더 저장해요.`
            : "올린 파일과 등록하던 양식, 저장하지 않은 만든 문서가 사라져요. 읽거나 올리는 중인 파일은 멈춰요. 이미 읽은 문서는 보관 기간 동안 문서 읽기의 '저장된 결과'에서 다시 열 수 있지만 쪽 그림은 남지 않아요."
        }
        actionLabel={unsaved ? "저장하지 않고 로그아웃" : "로그아웃"}
        cancelLabel="취소"
        isActionLoading={loggingOut}
        onAction={logout}
      />
      {screen === "builder" && (
        <Maker
          maker={maker}
          templates={templates}
          admin={admin}
          onForms={() => {
            setShelf("word");
            go("documents");
          }}
        />
      )}
    </AppShell>
  );
}
