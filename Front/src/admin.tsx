import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { DateInput } from "@astryxdesign/core/DateInput";
import { Dialog } from "@astryxdesign/core/Dialog";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutHeader } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Selector } from "@astryxdesign/core/Selector";
import { Table, pixel, proportional } from "@astryxdesign/core/Table";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { VStack } from "@astryxdesign/core/VStack";
import { call, deleteOwnAccount } from "./api";
import type { User } from "./login";

type Account = User & { id: number };
type Role = User["role"];
export const ROLE: Record<Role, string> = { admin: "관리자", staff: "직원" };
const TO: Record<Role, string> = { admin: "관리자로", staff: "직원으로" };
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

// 입력 창 하나. submit이 실패하면 그 문구를 보이고 창을 그대로 둔다. children은 Enter로 보낼 함수를 받는다
function FormDialog({ title, description, action, submit, onClose, children }: { title: string; description?: string; action: string; submit: () => Promise<unknown>; onClose: () => void; children: (enter: () => void) => ReactNode }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await submit();
      onClose();
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  };
  return (
    <Dialog isOpen onOpenChange={(open) => !open && !busy && onClose()} width={440} padding={4} purpose="form" aria-label={title}>
      <VStack gap={4}>
        <VStack gap={1}>
          <Heading level={3}>{title}</Heading>
          {description && <Text color="secondary">{description}</Text>}
        </VStack>
        {error && <Banner status="error" title={error} />}
        {children(run)}
        <HStack hAlign="end" gap={2}>
          <Button label="취소" isDisabled={busy} onClick={onClose} />
          <Button label={action} variant="primary" isLoading={busy} onClick={run} />
        </HStack>
      </VStack>
    </Dialog>
  );
}

// 새 비밀번호 두 칸. 브라우저가 저장해 둔 내 비밀번호를 채우지 않게 new-password로 알린다
function NewPassword({ value, again, onChange, onAgain, onEnter }: { value: string; again: string; onChange: (v: string) => void; onAgain: (v: string) => void; onEnter: () => void }) {
  return (
    <>
      <TextInput label="새 비밀번호" type="password" autoComplete="new-password" value={value} onChange={onChange} onEnter={onEnter} description="8자 이상으로 쓰세요" />
      <TextInput label="새 비밀번호 다시" type="password" autoComplete="new-password" value={again} onChange={onAgain} onEnter={onEnter} />
    </>
  );
}
const checkNew = (password: string, again: string) => {
  if (!password) throw new Error("빈 칸을 채워 주세요");
  if (password !== again) throw new Error("새 비밀번호 두 칸이 서로 달라요");
};

// 위쪽 메뉴의 [비밀번호 바꾸기]: 로그인한 사람 모두
export function ChangePassword({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [old, setOld] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const submit = async () => {
    if (!old) throw new Error("빈 칸을 채워 주세요");
    checkNew(password, again);
    await call("change_password", { old, new: password });
    onDone();
  };
  return (
    <FormDialog title="비밀번호 바꾸기" description="바꾸면 이 브라우저 말고 다른 곳에서 한 내 로그인은 모두 끝나요." action="비밀번호 바꾸기" submit={submit} onClose={onClose}>
      {(enter) => (
        <>
          <TextInput label="지금 비밀번호" type="password" autoComplete="current-password" value={old} onChange={setOld} onEnter={enter} hasAutoFocus />
          <NewPassword value={password} again={again} onChange={setPassword} onAgain={setAgain} onEnter={enter} />
        </>
      )}
    </FormDialog>
  );
}

function ResetPassword({ account, onClose, onDone }: { account: Account; onClose: () => void; onDone: () => void }) {
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const submit = async () => {
    checkNew(password, again);
    await call("reset_password", { id: account.id, password });
    onDone();
  };
  return (
    <FormDialog title={`${account.name}(${account.login_id}) 비밀번호 재설정`} description="이 사람의 로그인이 모두 끝나고, 잠긴 로그인도 풀려요. 새 비밀번호를 직접 알려 주세요." action="재설정" submit={submit} onClose={onClose}>
      {(enter) => <NewPassword value={password} again={again} onChange={setPassword} onAgain={setAgain} onEnter={enter} />}
    </FormDialog>
  );
}

function AddAccount({ onClose, onDone }: { onClose: () => void; onDone: (name: string) => void }) {
  const [loginId, setLoginId] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("staff");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const submit = async () => {
    if (!loginId.trim() || !name.trim()) throw new Error("빈 칸을 채워 주세요");
    checkNew(password, again);
    await call("add_account", { login_id: loginId, name, role, password });
    onDone(name.trim());
  };
  return (
    <FormDialog title="계정 만들기" action="계정 만들기" submit={submit} onClose={onClose}>
      {(enter) => (
        <>
          <TextInput label="아이디" autoComplete="off" value={loginId} onChange={setLoginId} onEnter={enter} hasAutoFocus description="글자·숫자와 . _ - 만 쓸 수 있어요" />
          <TextInput label="이름" autoComplete="off" value={name} onChange={setName} onEnter={enter} />
          <Selector label="역할" options={Object.entries(ROLE).map(([value, label]) => ({ value, label }))} value={role} onChange={setRole} description="관리자는 양식과 계정을 관리할 수 있어요" />
          <NewPassword value={password} again={again} onChange={setPassword} onAgain={setAgain} onEnter={enter} />
        </>
      )}
    </FormDialog>
  );
}

// 계정 목록. saved: 내 계정을 지우기 전에 맡긴 저장을 끝낸다. onRole·onDeleted: 내 계정이 바뀌었다
function AccountManager({ user, saved, onRole, onDeleted }: { user: User; saved: () => Promise<void>; onRole: (role: Role) => void; onDeleted: () => void }) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [resetting, setResetting] = useState<Account | null>(null);
  const [ask, setAsk] = useState<{ what: "delete" | "demote"; account: Account } | null>(null); // 물어볼 일. 창이 닫히는 동안 글자가 남게 open과 나눈다
  const [open, setOpen] = useState(false);
  const isMe = (a: Account) => a.login_id === user.login_id;

  const load = () => call<Account[]>("accounts").then(setAccounts, (err) => setError(message(err)));
  useEffect(() => {
    load();
  }, []);
  const done = (text: string) => {
    setError("");
    setNotice(text);
    load();
  };
  const act = async (work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
    } catch (err) {
      setError(message(err));
      load(); // 그사이 다른 관리자가 바꿨을 수 있다
    }
    setBusy(false);
    setOpen(false);
  };
  // 내 것을 바꾼 뒤에는 목록을 다시 부르지 않는다: 이제 볼 수 없는 화면이다
  const setRole = (a: Account, role: Role) =>
    act(async () => {
      await call("set_role", { id: a.id, role });
      if (isMe(a)) onRole(role);
      else done(`${a.name}의 역할을 ${TO[role]} 바꿨어요`);
    });
  const remove = (a: Account) =>
    act(async () => {
      if (isMe(a)) {
        await saved();
        await deleteOwnAccount(a.id);
        return onDeleted();
      }
      await call("delete_account", { id: a.id });
      done(`${a.name}의 계정을 지웠어요`);
    });
  const question = (what: "delete" | "demote", account: Account) => {
    setAsk({ what, account });
    setOpen(true);
  };

  return (
    <Layout contentWidth={960}>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <HStack hAlign="between" vAlign="center">
            <VStack gap={1}>
              <Heading level={2}>계정 {accounts.length ? `${accounts.length}개` : ""}</Heading>
              <Text color="secondary">직원은 문서를 읽고 내보내요. 관리자는 양식과 계정도 관리해요.</Text>
            </VStack>
            <Button label="계정 만들기" variant="primary" onClick={() => setAdding(true)} />
          </HStack>
          {error && <Banner status="error" title={error} />}
          {notice && <Banner status="success" title={notice} />}
          <List hasDividers>
            {accounts.map((a) => {
              const other: Role = a.role === "admin" ? "staff" : "admin";
              const change = `${TO[other]} 바꾸기`;
              return (
                <ListItem
                  key={a.id}
                  label={`${a.name}${isMe(a) ? " (나)" : ""}`}
                  description={`${a.login_id} · ${ROLE[a.role]}`}
                  endContent={
                    <HStack gap={2} vAlign="center">
                      <Button label={`${a.name} ${change}`} size="sm" isDisabled={busy} onClick={() => (isMe(a) ? question("demote", a) : setRole(a, other))}>
                        {change}
                      </Button>
                      {!isMe(a) && (
                        <Button label={`${a.name} 비밀번호 재설정`} size="sm" isDisabled={busy} onClick={() => setResetting(a)}>
                          비밀번호 재설정
                        </Button>
                      )}
                      <Button label={`${a.name} 계정 삭제`} size="sm" isDisabled={busy} onClick={() => question("delete", a)}>
                        삭제
                      </Button>
                    </HStack>
                  }
                />
              );
            })}
          </List>
        </VStack>
        {adding && <AddAccount onClose={() => setAdding(false)} onDone={(name) => done(`${name}의 계정을 만들었어요`)} />}
        {resetting && <ResetPassword account={resetting} onClose={() => setResetting(null)} onDone={() => done(`${resetting.name}의 비밀번호를 재설정했어요`)} />}
        {ask && (
          <AlertDialog
            isOpen={open}
            onOpenChange={(next) => !busy && setOpen(next)}
            title={ask.what === "demote" ? "내 역할을 직원으로 바꿀까요?" : isMe(ask.account) ? "내 계정을 지울까요?" : `${ask.account.name}(${ask.account.login_id})의 계정을 지울까요?`}
            description={
              ask.what === "demote"
                ? "바로 관리 화면에서 나가고 양식과 계정을 관리할 수 없어요. 되돌리려면 다른 관리자가 바꿔 줘야 해요."
                : isMe(ask.account)
                  ? "바로 로그아웃되고 이 계정으로 다시 로그인할 수 없어요. 화면의 문서와 올린 파일이 사라지고, 읽던 문서는 멈춰요. 엑셀로 저장하지 않은 문서가 있으면 먼저 저장하세요."
                  : "되돌릴 수 없고, 지운 아이디는 다시 쓸 수 없어요. 이 사람은 바로 로그아웃되고, 읽던 문서는 멈추고, 올린 파일은 지워져요."
            }
            actionLabel={ask.what === "demote" ? "직원으로 바꾸기" : "계정 삭제"}
            cancelLabel="취소"
            isActionLoading={busy}
            onAction={() => (ask.what === "demote" ? setRole(ask.account, "staff") : remove(ask.account))}
          />
        )}
      </LayoutContent>
    </Layout>
  );
}

type LogRow = { id: number; at: string; login_id: string; name: string; kind: string; action: string; target: string; before: string; after: string };
type Person = Pick<User, "login_id" | "name">;
type LogPage = { rows: LogRow[]; more: boolean; people: Person[] };
type Day = ComponentProps<typeof DateInput>["value"];
const personText = (p: Person) => (p.name === p.login_id ? p.name : `${p.name} (${p.login_id})`); // "서버 PC 명령"은 이름과 아이디가 같다
// 결과 값의 전·후는 서버 DB에 없다. 양식을 바꿔 다시 읽은 줄에는 양식 이름이 있어 그대로 보인다
const change = (key: "before" | "after") => (r: LogRow) => (r.kind === "결과 값" && !r.before && !r.after ? <Text type="supporting">값은 결과 파일에만 있어요</Text> : r[key]);
const LOG_COLUMNS = [
  { key: "at", header: "시각", width: pixel(128), renderCell: (r: LogRow) => r.at.replace("T", " ") },
  { key: "name", header: "사용자", width: pixel(130), renderCell: personText },
  { key: "kind", header: "종류", width: pixel(80) },
  { key: "action", header: "한 일", width: pixel(130) },
  { key: "target", header: "대상", width: proportional(3) },
  { key: "before", header: "전", width: proportional(2), renderCell: change("before") },
  { key: "after", header: "후", width: proportional(2), renderCell: change("after") },
];

// 변경 기록: 새것부터 100줄씩. 날짜·사용자·종류로 거른다
export function AuditLog() {
  const [filter, setFilter] = useState<{ start?: Day; end?: Day; account: string | null; kind: string | null }>({ account: null, kind: null });
  const [page, setPage] = useState<Omit<LogPage, "people"> | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const more = useRef<HTMLButtonElement>(null);
  const count = useRef<HTMLElement>(null);
  const turn = useRef(0); // 마지막으로 보낸 요청. 거르기를 바꾼 뒤 늦게 온 앞의 답은 버린다

  const load = async (shown: LogRow[]) => {
    const mine = ++turn.current;
    setBusy(true);
    setError("");
    try {
      const { start = "", end = "", account, kind } = filter;
      const next = await call<LogPage>("audit_list", { start, end, account: account ?? "", kind: kind ?? "", before_id: shown.at(-1)?.id ?? 0 });
      if (mine !== turn.current) return;
      if (!next.more && document.activeElement === more.current) count.current?.focus({ preventScroll: true }); // 단추가 사라져도 초점을 잃지 않게
      setPage({ rows: [...shown, ...next.rows], more: next.more });
      setPeople(next.people);
    } catch (err) {
      if (mine !== turn.current) return;
      setError(message(err));
    }
    setBusy(false);
  };
  useEffect(() => {
    setPage(null);
    load([]);
  }, [filter.start, filter.end, filter.account, filter.kind]);

  return (
    <Layout>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <VStack gap={1}>
            <Heading level={2}>변경 기록</Heading>
            <Text color="secondary">양식, 계정, 결과 값을 누가 언제 바꿨는지 보여요. 기록은 고치거나 지울 수 없어요.</Text>
          </VStack>
          <HStack gap={3} vAlign="start" wrap="wrap">
            <DateInput label="시작 날짜" width={190} hasClear value={filter.start} onChange={(start) => setFilter({ ...filter, start })} />
            <DateInput label="끝 날짜" width={190} hasClear value={filter.end} onChange={(end) => setFilter({ ...filter, end })} />
            <Selector label="사용자" width={220} hasClear placeholder="모두" options={people.map((p) => ({ value: p.login_id, label: personText(p) }))} value={filter.account} onChange={(account) => setFilter({ ...filter, account })} />
            <Selector label="종류" width={150} hasClear placeholder="모두" options={["양식", "계정", "결과 값"]} value={filter.kind} onChange={(kind) => setFilter({ ...filter, kind })} />
          </HStack>
          {error && <Banner status="error" title={error} />}
          {page && !page.rows.length && <EmptyState title="변경 기록이 없어요" description={Object.values(filter).some(Boolean) ? "날짜, 사용자, 종류를 바꿔 보세요." : undefined} />}
          {page && page.rows.length > 0 && <Table<LogRow> aria-label="변경 기록" className="tabular-nums" data={page.rows} columns={LOG_COLUMNS} idKey="id" density="compact" verticalAlign="top" />}
          <Text ref={count} role="status" tabIndex={-1} type="supporting">
            {!page ? "" : !page.rows.length ? "기록 0줄" : page.more ? `기록 ${page.rows.length}줄까지 보여요. 뒤에 더 있어요.` : `기록 ${page.rows.length}줄을 모두 보여요.`}
          </Text>
          {page?.more && (
            <HStack hAlign="center">
              <Button ref={more} label="더 보기" isLoading={busy} onClick={() => load(page.rows)} />
            </HStack>
          )}
        </VStack>
      </LayoutContent>
    </Layout>
  );
}

// 관리(관리자만): 문서 관리처럼 두 칸으로 나눈다
export function Admin(props: ComponentProps<typeof AccountManager>) {
  const [tab, setTab] = useState("accounts");
  return (
    <Layout
      header={
        <LayoutHeader padding={3}>
          <SegmentedControl label="관리 종류" value={tab} onChange={setTab}>
            <SegmentedControlItem value="accounts" label="계정" />
            <SegmentedControlItem value="log" label="변경 기록" />
          </SegmentedControl>
        </LayoutHeader>
      }
      content={<LayoutContent padding={0}>{tab === "accounts" ? <AccountManager {...props} /> : <AuditLog />}</LayoutContent>}
    />
  );
}
