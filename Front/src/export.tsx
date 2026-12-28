import { useEffect, useRef, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutHeader, LayoutPanel } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Table, pixel, proportional } from "@astryxdesign/core/Table";
import { Tab, TabList } from "@astryxdesign/core/TabList";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, callFile, report, unreadText, withoutAnchors, type Doc, type Sheet } from "./api";
import { DEFAULT_MASK, MaskedCopy, MaskOptions, type Mask } from "./mask";
import { saveFile } from "./saveFile";
import type { ReaderStore } from "./store";
import type { Go } from "./ui";

// 엑셀 새 파일로 저장(CSV·TXT·이어 붙이기는 다음 단계)
export function ExportPage({ go, store }: { go: Go; store: ReaderStore }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string; title?: string } | null>(null);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  const { docs, left } = store;
  const [shape, setShape] = useState("doc"); // 문서당 한 줄(doc) · 칸당 한 줄(field), 결정 88
  const [mask, setMask] = useState(DEFAULT_MASK);
  const [copying, setCopying] = useState(false);
  const [tab, setTab] = useState("");
  const [table, setTable] = useState<{ docs: Doc[]; shape: string; mask: Mask; sheets: Sheet[] } | null>(null); // 파일에 저장될 시트 그대로(가린 값 포함, 결정 73)
  useEffect(() => {
    let stop = false; // 문서가 또 바뀌면 늦게 온 앞의 답은 버린다
    setResult((r) => (r?.ok ? r : null));
    call<Sheet[]>("export_sheets", { docs: withoutAnchors(docs), shape, mask }).then(
      (sheets) => !stop && setTable({ docs, shape, mask, sheets }),
      (err) => !stop && setResult({ ok: false, title: "표를 불러오지 못했어요", text: String(err.message ?? err) }),
    );
    return () => {
      stop = true;
    };
  }, [docs, shape, mask]);
  const sheets = table?.docs === docs && table.shape === shape && table.mask === mask ? table.sheets : null; // 지금 문서·모양·가리기로 만든 표가 아니면 보여 주지도 저장하지도 않는다
  const isRereading = (paths: string[]) => docs.some((d) => paths.includes(d.json_path));
  const rereading = isRereading(store.rereading); // 곧 바뀔 옛 값을 저장하지 않게(결정 80)
  if (!docs.length) return <EmptyState title="내보낼 문서가 없어요" actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />} />;

  const sheet = sheets?.find((s) => s.name === tab) ?? sheets?.[0];
  const [head = [], ...rows] = sheet?.rows ?? [];
  const save = async () => {
    setAsking(false);
    setBusy(true);
    setResult(null);
    try {
      const file = await callFile("export_file", { docs: withoutAnchors(docs), shape, mask, force: left > 0, seen: sheets });
      const saved = await saveFile(file, "추출 결과.xlsx", () => {
        const now = store.current.current;
        if (now.docs !== docs || isRereading(now.rereading)) throw new Error("저장하는 동안 문서가 바뀌어 저장하지 않았어요. 표를 다시 확인하세요");
      });
      if (!saved) return;
      setResult(saved.downloaded ? { ok: true, title: "다운로드를 시작했어요", text: `${saved.name} — 다운로드 폴더를 확인하세요` } : { ok: true, text: saved.name });
      await call("exported", { docs: withoutAnchors(docs) }).catch(report); // 시험 기간은 저장이 끝난 뒤에 센다
    } catch (err) {
      if (!here.current) report(err); // 저장하는 동안 다른 화면으로 옮겼다
      setResult({ ok: false, text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={3}>
          <HStack hAlign="between" vAlign="center">
            <VStack gap={1}>
              <Heading level={2}>내보내기</Heading>
              <Text color="secondary">
                문서 {docs.length}건 · {docs.reduce((n, d) => n + d.fields.length, 0)}칸 · 확인 필요 {left}칸
              </Text>
            </VStack>
            <HStack gap={2}>
              <Button label="확인 화면으로" onClick={() => go("verify")} />
              <Button label="가린 사본 만들기" isDisabled={busy} onClick={() => setCopying(true)} />
              <Button label="엑셀로 저장" variant="primary" isLoading={busy} isDisabled={!sheets || rereading} onClick={() => (left || !mask.rrn ? setAsking(true) : save())} />
            </HStack>
          </HStack>
        </LayoutHeader>
      }
      start={
        <LayoutPanel width={280} hasDivider padding={4} label="저장 설정">
          <VStack gap={5}>
          <HStack>
            <SegmentedControl
              label="표 모양"
              value={shape}
              isDisabled={busy}
              onChange={(v) => {
                setResult(null);
                setShape(v);
              }}
            >
              <SegmentedControlItem value="doc" label="문서당 한 줄" />
              <SegmentedControlItem value="field" label="칸당 한 줄" />
            </SegmentedControl>
          </HStack>
          <MaskOptions
            mask={mask}
            isDisabled={busy}
            onChange={(m) => {
              setResult(null);
              setMask(m);
            }}
          />
          <Text color="secondary">
            오른쪽 표가 그대로 저장돼요. {mask.rrn && "주민등록번호·외국인등록번호는 뒷자리를 가리고, 번호 모양이 맞지 않으면 전체를 가려요. "}저장한 파일은 암호화되거나 자동으로 지워지지 않으니 직접 관리하세요.
          </Text>
          </VStack>
        </LayoutPanel>
      }
    >
      <LayoutContent padding={4}>
        <VStack gap={4}>
          {rereading && <Banner status="info" title="양식을 바꿔 다시 읽는 중인 문서가 있어 아직 저장할 수 없어요. 끝나면 저장할 수 있어요." />}
          {result && <Banner status={result.ok ? "success" : "error"} title={result.title ?? (result.ok ? "저장했어요" : "저장하지 못했어요")} description={result.text} />}
          {docs.some(unreadText) && (
            <Banner
              status="warning"
              title="읽지 않은 쪽이 있는 문서가 있어요. 그 쪽에 적힌 값은 엑셀에 들어가지 않아요."
              description={docs.filter(unreadText).map((d) => `${d.source.join(", ")}: ${unreadText(d)}`).join(" / ")}
            />
          )}
          {!mask.rrn && <Banner status="error" title="주민·외국인등록번호를 가리지 않아요. 번호가 그대로 저장돼요." />}
          {sheets && sheets.length > 1 && (
            <TabList value={sheet!.name} onChange={setTab} hasDivider aria-label="엑셀 시트">
              {sheets.map((s) => (
                <Tab key={s.name} value={s.name} label={s.name} />
              ))}
            </TabList>
          )}
          <Table
            className="tabular-nums"
            data={rows.map((r, i) => ({ id: i, ...Object.fromEntries(r.map((v, c) => [`c${c}`, v ?? ""])) }))}
            columns={head.map((h, c) => ({ key: `c${c}`, header: String(h), width: shape === "doc" && c === head.length - 1 ? pixel(260) : proportional(1) }))}
            idKey="id"
            density="compact"
          />
        </VStack>
      </LayoutContent>
      <AlertDialog
        isOpen={asking && !!sheets && !rereading}
        onOpenChange={setAsking}
        title={mask.rrn ? `확인 필요 ${left}칸이 남아 있어요` : "주민·외국인등록번호를 가리지 않고 저장할까요?"}
        description={`${mask.rrn ? "" : "번호가 그대로 저장돼요. "}${left ? `${mask.rrn ? "" : `확인 필요 ${left}칸도 남아 있어요. `}확인하지 않은 값도 그대로 엑셀에 들어가요. ` : ""}그래도 내보낼까요?`}
        actionLabel="그대로 내보내기"
        actionVariant={mask.rrn ? "primary" : "destructive"}
        cancelLabel={mask.rrn ? "돌아가서 확인" : "돌아가기"}
        onAction={save}
      />
      {copying && <MaskedCopy docs={docs} onClose={() => setCopying(false)} />}
    </Layout>
  );
}
