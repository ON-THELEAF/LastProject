import { useState } from "react";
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
import { call, STATUS_LABEL } from "./api";
import type { ReaderStore } from "./store";
import type { Go } from "./ui";

const COLUMNS = [
  { key: "file", header: "파일" },
  { key: "type", header: "문서 종류" },
  { key: "label", header: "항목" },
  { key: "value", header: "값" },
  { key: "status", header: "상태" },
];

// 엑셀 새 파일로 저장(CSV·TXT·이어 붙이기·가리기 옵션은 다음 단계)
export function ExportPage({ go, store }: { go: Go; store: ReaderStore }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const { docs, left } = store;
  if (!docs.length) return <EmptyState title="내보낼 문서가 없어요" actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />} />;

  const rows = docs.flatMap((d) =>
    d.fields.map((f) => ({ id: `${d.json_path}|${f.key}`, file: d.source.join(", "), type: d.doc_name, label: f.label, value: f.value, status: STATUS_LABEL[f.status] })),
  );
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
              <Button label="엑셀로 저장" variant="primary" isLoading={busy} onClick={() => (left ? setAsking(true) : save())} />
            </HStack>
          </HStack>
          {result && <Banner status={result.ok ? "success" : "error"} title={result.ok ? "저장했어요" : "저장하지 못했어요"} description={result.text} />}
          <Text color="secondary">
            주민등록번호·외국인등록번호 뒷자리는 가려서 저장해요. 저장한 파일은 암호화되거나 자동으로 지워지지 않으니 직접 관리하세요.
          </Text>
          <Table data={rows} columns={COLUMNS} idKey="id" density="compact" />
        </VStack>
      </LayoutContent>
      <AlertDialog
        isOpen={asking}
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
