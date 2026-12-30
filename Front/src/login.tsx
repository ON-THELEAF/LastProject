import { useEffect, useState, type ReactNode } from "react";
import { AppShell } from "@astryxdesign/core/AppShell";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { Dialog } from "@astryxdesign/core/Dialog";
import { Heading } from "@astryxdesign/core/Heading";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { TopNav } from "@astryxdesign/core/TopNav";
import { VStack } from "@astryxdesign/core/VStack";
import { call, firstSession, onSessionEnd, OTHER_PERSON, renewWindow, setUser } from "./api";

export type User = { login_id: string; name: string; role: "admin" | "staff" };
// [아이디 저장]: 아이디만 이 브라우저의 쿠키에 둔다. 켤 때마다 주소의 포트가 달라져 localStorage에는 남지 않는다
const SAVED_ID = /(?:^|; )bd_id=([^;]*)/;
const savedId = () => {
  try {
    return decodeURIComponent(document.cookie.match(SAVED_ID)?.[1] ?? "");
  } catch {
    return "";
  }
};
const saveId = (id: string) => void (document.cookie = `bd_id=${encodeURIComponent(id)}; Path=/; SameSite=Strict; Max-Age=${id ? 365 * 24 * 3600 : 0}`);

type Session = { user: User | null; first: boolean }; // first: 계정이 하나도 없어 첫 관리자를 만들 차례

// 로그인한 뒤에만 children(App)을 만든다. leave: 로그아웃한 뒤 App을 없애 화면의 값을 지운다. change: 내 역할이 바뀌었다.
// 세션이 끝나면 App을 없애지 않고 가린 채 다시 로그인하게 한다: 확인하던 값은 화면에만 있다
export function Gate({ children }: { children: (user: User, leave: () => void, change: (user: User) => void) => ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [resume, setResume] = useState<(() => void) | null>(null); // 세션이 끝나 기다리는 요청을 이어서 보내는 함수
  const [error, setError] = useState("");
  const enter = (next: Session) => {
    setUser(next.user?.login_id ?? ""); // App이 첫 요청을 보내기 전에
    setSession(next);
    if (next.user && location.search) history.replaceState(null, "", location.pathname); // 로그인했다: 새로 고치면 이 사람의 화면이 열리게
  };
  const ask = () => {
    setError("");
    firstSession(location.search, () => call<Session>("session")).then(enter, (err) => setError(err.message));
  };
  useEffect(ask, []);
  useEffect(() => onSessionEnd(() => new Promise((done) => setResume(() => done))), []);
  const leave = () => {
    renewWindow();
    setResume(null);
    enter({ user: null, first: false });
  };

  if (session?.user)
    return (
      <>
        <div hidden={!!resume}>{children(session.user, leave, (user) => enter({ user, first: false }))}</div>
        {/* 창(dialog)이어야 한다: 가려진 App에 열린 창이 있으면 그 창 밖은 눌리지 않아 로그인할 수 없다 */}
        {resume && (
          <Dialog isOpen onOpenChange={() => {}} variant="fullscreen" purpose="required" aria-label="다시 로그인">
            <Layout contentWidth={400}>
              <LayoutContent padding={6}>
                <LoginForm
                  first={false}
                  user={session.user}
                  onDone={(next) => {
                    enter(next);
                    setResume(null);
                    resume();
                  }}
                />
              </LayoutContent>
            </Layout>
          </Dialog>
        )}
      </>
    );
  return (
    <AppShell topNav={<TopNav label="주 메뉴" heading={<Heading level={3}>BridgeDocs</Heading>} />}>
      <Layout contentWidth={400}>
        <LayoutContent padding={6}>
          {session && <LoginForm first={session.first} onDone={enter} />}
          {error && <Banner status="error" title={error} endContent={<Button label="다시 연결" onClick={ask} />} />}
        </LayoutContent>
      </Layout>
    </AppShell>
  );
}

// user: 세션이 끝난 사람. 이 사람만 다시 로그인할 수 있다
function LoginForm({ first, user, onDone }: { first: boolean; user?: User; onDone: (session: Session) => void }) {
  const [loginId, setLoginId] = useState(user?.login_id ?? (first ? "" : savedId()));
  const [remember, setRemember] = useState(!!savedId());
  const [keep, setKeep] = useState(false);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (busy) return;
    if (!loginId.trim() || !password || (first && !name.trim())) return setError("빈 칸을 채워 주세요");
    if (first && password !== again) return setError("비밀번호 두 칸이 서로 달라요");
    setBusy(true);
    setError("");
    try {
      const next = await call<Session>(first ? "first_admin" : "login", { login_id: loginId, password, ...(first ? { name } : { keep }) });
      if (!first && !user) saveId(remember ? loginId.trim() : "");
      onDone(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
      // 그사이 다른 창에서 첫 관리자를 만들었으면 로그인 칸으로 바꾼다
      if (first) call<Session>("session").then(onDone, () => {});
    }
  };

  return (
    <VStack gap={4}>
      <VStack gap={1}>
        <Heading level={1}>{first ? "첫 관리자 만들기" : user ? "다시 로그인" : "로그인"}</Heading>
        {first && <Text color="secondary">아직 계정이 없어요. 직원 계정과 양식을 관리할 사람의 계정을 먼저 만드세요.</Text>}
        {user && <Text color="secondary">로그인이 끝나서 화면을 가렸어요. 다시 로그인하면 하던 일을 이어서 할 수 있어요.</Text>}
      </VStack>
      {error && <Banner status="error" title={error} />}
      <TextInput label="아이디" value={loginId} onChange={setLoginId} onEnter={submit} hasAutoFocus={!user && !loginId} autoComplete="off" isReadOnly={!!user} description={first ? "글자·숫자와 . _ - 만 쓸 수 있어요" : undefined} />
      {first && <TextInput label="이름" value={name} onChange={setName} onEnter={submit} />}
      <TextInput label="비밀번호" type="password" value={password} onChange={setPassword} onEnter={submit} hasAutoFocus={!!user || !!loginId} autoComplete="new-password" description={first ? "8자 이상으로 쓰세요" : undefined} />
      {first && <TextInput label="비밀번호 다시" type="password" autoComplete="new-password" value={again} onChange={setAgain} onEnter={submit} />}
      {!first && !user && (
        <VStack gap={2}>
          <CheckboxInput label="아이디 저장" value={remember} onChange={setRemember} description="아이디만 이 브라우저에 저장해요" />
          <CheckboxInput label="로그인 유지" value={keep} onChange={setKeep} description="함께 쓰는 PC에서는 켜지 마세요. 7일 동안 다시 로그인하지 않아도 돼요. 관리자 계정은 유지되지 않아요" />
        </VStack>
      )}
      <Button label={first ? "관리자 만들기" : "로그인"} variant="primary" isLoading={busy} onClick={submit} />
      {/* 화면을 새로 연다: 읽은 문서가 있으면 App의 beforeunload가 먼저 묻는다 */}
      {user && <Button label="다른 사람으로 로그인" isDisabled={busy} onClick={() => location.assign(`${location.pathname}${OTHER_PERSON}`)} />}
    </VStack>
  );
}
