import { useEffect, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { Table } from "@astryxdesign/core/Table";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, type Doc } from "./api";
import type { ReaderStore } from "./store";
import type { Go } from "./ui";

// 엑셀 새 파일로 저장(CSV·TXT·이어 붙이기·가리기 옵션은 다음 단계)
export function ExportPage({ go, store }: { go: Go; store: ReaderStore }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const { docs, left } = store;
  const [table, setTable] = useState<{ docs: Doc[]; lines: (string | number | null)[][] } | null>(null); // 파일에 저장될 줄 그대로(가린 값 포함, 결정 73)
  useEffect(() => {
    let stop = false; // 문서가 또 바뀌면 늦게 온 앞의 답은 버린다
    setResult((r) => (r?.ok ? r : null));
    call<(string | number | null)[][]>("export_rows", { docs }).then(
      (lines) => !stop && setTable({ docs, lines }),
      (err) => !stop && setResult({ ok: false, text: String(err.message ?? err) }),
    );
    return () => {
      stop = true;
    };
  }, [docs]);
  const lines = table?.docs === docs ? table.lines : null; // 지금 문서로 만든 표가 아니면 보여 주지도 저장하지도 않는다
  const rereading = docs.some((d) => store.rereading.includes(d.json_path)); // 곧 바뀔 옛 값을 저장하지 않게(결정 80)
  if (!docs.length) return <EmptyState title="내보낼 문서가 없어요" actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />} />;

  const [head = [], ...rows] = lines ?? [];
  const save = async () => {
    setAsking(false);
    setBusy(true);
    setResult(null);
    try {
      const paths = await call<string[] | null>("export", { docs, kinds: ["xlsx"], append: false, split: false, review_file: false, force: left > 0 });
      if (paths) setResult({ ok: true, text: paths.join("\n") });
    } catch (err) {
      setResult({ ok: false, text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Layout contentWidth={1100}>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <HStack hAlign="between" vAlign="center">
            <VStack gap={1}>
              <Heading level={2}>내보내기</Heading>
              <Text color="secondary">
                문서 {docs.length}건 · {rows.length}칸 · 확인 필요 {left}칸
              </Text>
            </VStack>
            <HStack gap={2}>
              <Button label="확인 화면으로" onClick={() => go("verify")} />
              <Button label="엑셀로 저장" variant="primary" isLoading={busy} isDisabled={!lines || rereading} onClick={() => (left ? setAsking(true) : save())} />
            </HStack>
          </HStack>
          {rereading && <Banner status="info" title="양식을 바꿔 다시 읽는 중인 문서가 있어 아직 저장할 수 없어요. 끝나면 저장할 수 있어요." />}
          {result && <Banner status={result.ok ? "success" : "error"} title={result.ok ? "저장했어요" : "저장하지 못했어요"} description={result.text} />}
          <Text color="secondary">
            아래 표가 그대로 저장돼요. 주민등록번호·외국인등록번호 뒷자리는 가려서 저장해요. 저장한 파일은 암호화되거나 자동으로 지워지지 않으니 직접 관리하세요.
          </Text>
          <Table
            className="tabular-nums"
            data={rows.map((r, i) => ({ id: i, ...Object.fromEntries(r.map((v, c) => [`c${c}`, v ?? ""])) }))}
            columns={head.map((h, c) => ({ key: `c${c}`, header: String(h) }))}
            idKey="id"
            density="compact"
          />
        </VStack>
      </LayoutContent>
      <AlertDialog
        isOpen={asking && !!lines && !rereading}
        onOpenChange={setAsking}
        title={`확인 필요 ${left}칸이 남아 있어요`}
        description="확인하지 않은 값도 그대로 엑셀에 들어가요. 그래도 내보낼까요?"
        actionLabel="그대로 내보내기"
        actionVariant="primary"
        cancelLabel="돌아가서 확인"
        onAction={save}
      />
    </Layout>
  );
}
