import { useEffect, useState, type ReactNode } from "react";
import { AppShell } from "@astryxdesign/core/AppShell";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Heading } from "@astryxdesign/core/Heading";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { TopNav } from "@astryxdesign/core/TopNav";
import { VStack } from "@astryxdesign/core/VStack";
import { call, renewWindow } from "./api";

export type User = { login_id: string; name: string; role: "admin" | "staff" };
type Session = { user: User | null; first: boolean }; // first: 계정이 하나도 없어 첫 관리자를 만들 차례

// 로그인한 뒤에만 children(App)을 만든다. leave: 로그아웃한 뒤 App을 없애 화면의 값을 지운다
export function Gate({ children }: { children: (user: User, leave: () => void) => ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const ask = () => {
    setError("");
    call<Session>("session").then(setSession, (err) => setError(err.message));
  };
  useEffect(ask, []);
  const leave = () => {
    renewWindow();
    setSession({ user: null, first: false });
  };

  if (session?.user) return children(session.user, leave);
  return (
    <AppShell topNav={<TopNav label="주 메뉴" heading={<Heading level={3}>BridgeDocs</Heading>} />}>
      <Layout contentWidth={400}>
        <LayoutContent padding={6}>
          {session && <LoginForm first={session.first} onDone={setSession} />}
          {error && <Banner status="error" title={error} endContent={<Button label="다시 연결" onClick={ask} />} />}
        </LayoutContent>
      </Layout>
    </AppShell>
  );
}

function LoginForm({ first, onDone }: { first: boolean; onDone: (session: Session) => void }) {
  const [loginId, setLoginId] = useState("");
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
      onDone(await call<Session>(first ? "first_admin" : "login", { login_id: loginId, password, ...(first && { name }) }));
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
        <Heading level={1}>{first ? "첫 관리자 만들기" : "로그인"}</Heading>
        {first && <Text color="secondary">아직 계정이 없어요. 직원 계정과 양식을 관리할 사람의 계정을 먼저 만드세요.</Text>}
      </VStack>
      {error && <Banner status="error" title={error} />}
      <TextInput label="아이디" value={loginId} onChange={setLoginId} onEnter={submit} hasAutoFocus description={first ? "글자·숫자와 . _ - 만 쓸 수 있어요" : undefined} />
      {first && <TextInput label="이름" value={name} onChange={setName} onEnter={submit} />}
      <TextInput label="비밀번호" type="password" value={password} onChange={setPassword} onEnter={submit} description={first ? "8자 이상으로 쓰세요" : undefined} />
      {first && <TextInput label="비밀번호 다시" type="password" value={again} onChange={setAgain} onEnter={submit} />}
      <Button label={first ? "관리자 만들기" : "로그인"} variant="primary" isLoading={busy} onClick={submit} />
    </VStack>
  );
}
