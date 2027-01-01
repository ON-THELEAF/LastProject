import { useEffect, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { NumberInput } from "@astryxdesign/core/NumberInput";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, type Doc } from "./api";
import { Status } from "./ui";

type Row = { id: string; name: string; form: string; read_at: string; expires: string };
type Mine = Row & { left: number; soon: boolean };
type Anyone = Row & { owner: string; mine: boolean };
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));
// 서버가 준 이 PC의 시각(2027-01-08T09:10:00)을 그대로 읽는다
const day = (at: string) => `${+at.slice(5, 7)}월 ${+at.slice(8, 10)}일`;
const clock = (at: string) => `${day(at)} ${at.slice(11, 16)}`;

function useDelete(load: () => Promise<unknown>, setError: (text: string) => void, onDeleted: (path: string) => void) {
  const [target, setTarget] = useState<Row | null>(null);
  const [open, setOpen] = useState(false);
  const ask = (row: Row) => {
    setTarget(row);
    setOpen(true);
  };
  const remove = async () => {
    setOpen(false);
    setError("");
    await call<string>("delete_result", { id: target!.id }).then(onDeleted).catch((err) => setError(message(err)));
    await load();
  };
  const dialog = (
    <AlertDialog
      isOpen={open}
      onOpenChange={setOpen}
      title="저장된 결과를 지울까요?"
      description={`${target?.name ?? ""} — 되돌릴 수 없어요. 확인한 값과 기록된 전·후 값도 볼 수 없게 돼요. 지운 사람과 시각은 변경 기록에 남아요.`}
      actionLabel="결과 삭제"
      cancelLabel="취소"
      onAction={remove}
    />
  );
  return { ask, dialog };
}

// 문서 읽기 화면의 "저장된 결과": 내가 읽은 것만. shown: 지금 화면에 있는 문서(목록에서 뺀다)
export function MyResults({ shown, onOpen, onDeleted }: { shown: number; onOpen: (doc: Doc) => void; onDeleted: (path: string) => void }) {
  const [rows, setRows] = useState<Mine[] | null>(null);
  const [days, setDays] = useState(7);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const load = () =>
    call<{ rows: Mine[]; days: number }>("my_results").then(
      (r) => {
        setRows(r.rows);
        setDays(r.days);
      },
      (err) => setError(message(err)),
    );
  useEffect(() => {
    load();
  }, [shown]); // 문서를 다 읽으면 목록에도 나타나게
  const { ask, dialog } = useDelete(load, setError, onDeleted);
  const open = async (row: Mine) => {
    if (busy) return;
    setBusy(row.id);
    setError("");
    try {
      onOpen(await call<Doc>("open_result", { id: row.id }));
    } catch (err) {
      setError(message(err));
      load();
    } finally {
      setBusy("");
    }
  };
  return (
    <VStack gap={2}>
      <VStack gap={1}>
        <Heading level={3}>저장된 결과</Heading>
        <Text color="secondary">내가 읽은 문서를 다시 열어 확인을 이어서 해요. 읽은 날부터 {days}일이 지나면 저절로 지워져요. 쪽 그림은 남지 않아요.</Text>
      </VStack>
      {error && <Banner status="error" title={error} />}
      {rows && !rows.length && <Text color="secondary">저장된 결과가 없어요. 문서를 읽으면 여기에 남아요.</Text>}
      <List hasDividers>
        {rows?.map((r) => (
          <ListItem
            key={r.id}
            label={r.name}
            description={`${r.form ? `${r.form} · ` : ""}${clock(r.read_at)}에 읽음 · ${clock(r.expires)}에 지워져요`}
            endContent={
              <HStack gap={2} vAlign="center">
                {r.soon && <Status variant="warning" label="곧 지워져요" />}
                <Status variant={r.left ? "error" : "success"} label={r.left ? `확인 필요 ${r.left}칸` : "확인 끝남"} />
                <Button label={`${r.name} 열기`} size="sm" isLoading={busy === r.id} onClick={() => open(r)}>
                  열기
                </Button>
                <Button label={`${r.name} 삭제`} size="sm" variant="ghost" onClick={() => ask(r)}>
                  삭제
                </Button>
              </HStack>
            }
          />
        ))}
      </List>
      {dialog}
    </VStack>
  );
}

// 관리 화면의 "저장된 결과": 사무소의 모든 결과. 남의 결과는 열 수 없고 지우기만 한다
export function AllResults({ onDeleted }: { onDeleted: (path: string) => void }) {
  const [got, setGot] = useState<{ rows: Anyone[]; days: number; unreadable: number; plain: number } | null>(null);
  const [days, setDays] = useState(7);
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);
  const load = () =>
    call<NonNullable<typeof got>>("all_results").then(
      (r) => {
        setGot(r);
        setDays(r.days);
      },
      (err) => setError(message(err)),
    );
  useEffect(() => {
    load();
  }, []);
  const { ask, dialog } = useDelete(load, setError, onDeleted);
  const save = async () => {
    setAsking(false);
    setError("");
    await call("set_keep_days", { days }).catch((err) => setError(message(err)));
    await load();
  };
  return (
    <Layout contentWidth={960}>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <VStack gap={1}>
            <Heading level={2}>저장된 결과 {got ? `${got.rows.length}건` : ""}</Heading>
            <Text color="secondary">직원이 읽은 값은 관리자도 볼 수 없어요. 여기서는 목록을 보고 지울 수만 있고, 지우면 변경 기록에 남아요.</Text>
          </VStack>
          {error && <Banner status="error" title={error} />}
          {!!got?.unreadable && <Banner status="warning" title={`열 수 없는 결과 파일 ${got.unreadable}개가 있어요`} description="파일이 깨졌거나 다른 PC, 다른 Windows 계정에서 만든 결과예요. 저장 폴더에서 직접 지워 주세요." />}
          {!!got?.plain && <Banner status="warning" title={`잠그지 못한 옛 결과 파일 ${got.plain}개가 있어요`} description="저장 폴더에 글자 그대로 남아 있어요. 프로그램을 다시 켜면 한 번 더 잠가요." />}
          <HStack gap={2} vAlign="end">
            <NumberInput label="보관 기간(일)" description="문서를 읽은 날부터 세요" value={days} min={1} max={365} isIntegerOnly onChange={(v) => setDays(v ?? 7)} />
            <Button label="보관 기간 바꾸기" isDisabled={!got || days === got.days} onClick={() => setAsking(true)} />
          </HStack>
          {got && !got.rows.length && <Text color="secondary">저장된 결과가 없어요.</Text>}
          <List hasDividers>
            {got?.rows.map((r) => (
              <ListItem
                key={r.id}
                label={r.name}
                description={`${r.owner}${r.mine ? "(나)" : ""} · ${r.form} · ${clock(r.read_at)}에 읽음 · ${clock(r.expires)}에 지워져요`}
                endContent={
                  <Button label={`${r.name} 삭제`} size="sm" variant="ghost" onClick={() => ask(r)}>
                    삭제
                  </Button>
                }
              />
            ))}
          </List>
        </VStack>
        {dialog}
        <AlertDialog
          isOpen={asking}
          onOpenChange={setAsking}
          title={`보관 기간을 ${days}일로 바꿀까요?`}
          description={got && days < got.days ? `읽은 지 ${days}일이 지난 결과는 바로 지워지고 되돌릴 수 없어요.` : "이미 저장된 결과에도 바로 적용돼요."}
          actionLabel="보관 기간 바꾸기"
          cancelLabel="취소"
          onAction={save}
        />
      </LayoutContent>
    </Layout>
  );
}
