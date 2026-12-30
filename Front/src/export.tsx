import { useEffect, useRef, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Grid } from "@astryxdesign/core/Grid";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Table, pixel, proportional, useTableStickyColumns, type TablePlugin } from "@astryxdesign/core/Table";
import { Tab, TabList } from "@astryxdesign/core/TabList";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, callFile, report, STATUS_LABEL, unreadText, withoutAnchors, type Doc, type Sheet } from "./api";
import { DEFAULT_MASK, MaskedCopy, MaskOptions, type Mask } from "./mask";
import { saveFile } from "./saveFile";
import type { ReaderStore } from "./store";
import { Status, type Go } from "./ui";

type Row = Record<string, string | number>;
// 문서당 한 줄: 맨 뒤 "확인 필요 칸" 열에 적힌 칸 이름들로 그 칸을 칠한다
// shortcut: 칸 이름에 ", "가 있으면 다른 칸도 칠할 수 있다(빠뜨리지는 않는다), 그런 양식이 생기면 서버가 칸 번호를 보내게
const inList = (list: unknown, name: string) => `, ${list}, `.includes(`, ${name}, `);
// 칠하기: 이 표시는 화면에만 있고 저장할 표(sheets)는 건드리지 않는다
const paint = (isOpen: (row: Row, key: string) => boolean): TablePlugin<Row> => ({
  transformBodyCell: (props, column, row) => (isOpen(row, column.key) ? { ...props, htmlProps: { ...props.htmlProps, className: `${props.htmlProps.className ?? ""} open`, title: STATUS_LABEL.review } } : props),
});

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
  const { docs } = store;
  const [shape, setShape] = useState("doc"); // 문서당 한 줄(doc) · 칸당 한 줄(field), 결정 88
  const [mask, setMask] = useState(DEFAULT_MASK);
  const [copying, setCopying] = useState(false);
  const [tab, setTab] = useState("");
  const [table, setTable] = useState<{ docs: Doc[]; off: Set<string>; shape: string; mask: Mask; sheets: Sheet[] } | null>(null); // 파일에 저장될 시트 그대로(가린 값 포함, 결정 73)
  const [off, setOff] = useState(() => new Set<string>()); // 내보내지 않는 문서. 처음에는 모두 고른다
  const picked = docs.filter((d) => !off.has(d.json_path));
  const openCount = (d: Doc) => d.fields.filter((f) => f.status === "review").length;
  const left = picked.reduce((n, d) => n + openCount(d), 0);
  useEffect(() => {
    let stop = false; // 문서가 또 바뀌면 늦게 온 앞의 답은 버린다
    setResult((r) => (r?.ok ? r : null));
    if (picked.length)
      call<Sheet[]>("export_sheets", { docs: withoutAnchors(picked), shape, mask }).then(
        (sheets) => !stop && setTable({ docs, off, shape, mask, sheets }),
      (err) => !stop && setResult({ ok: false, title: "표를 불러오지 못했어요", text: String(err.message ?? err) }),
    );
    return () => {
      stop = true;
    };
  }, [docs, off, shape, mask]);
  const width = table?.sheets.find((s) => s.name === tab)?.rows[0]?.length ?? table?.sheets[0]?.rows[0]?.length ?? 1;
  const pinned = useTableStickyColumns<Row>(shape === "doc" ? { startKeys: ["c0"], endKeys: [`c${width - 1}`] } : {}); // 칸이 많아 옆으로 밀려도 파일 이름과 "확인 필요 칸"은 늘 보이게
  const sheets = picked.length && table?.docs === docs && table.off === off && table.shape === shape && table.mask === mask ? table.sheets : null; // 지금 문서·모양·가리기로 만든 표가 아니면 보여 주지도 저장하지도 않는다
  const isRereading = (paths: string[]) => docs.some((d) => paths.includes(d.json_path));
  const rereading = isRereading(store.rereading); // 곧 바뀔 옛 값을 저장하지 않게(결정 80)
  if (!docs.length) return <EmptyState title="내보낼 문서가 없어요" actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />} />;

  const sheet = sheets?.find((s) => s.name === tab) ?? sheets?.[0];
  const [head = [], ...rows] = sheet?.rows ?? [];
  const last = `c${head.length - 1}`;
  const data: Row[] = rows.map((r, i) => ({ id: i, ...Object.fromEntries(r.map((v, c) => [`c${c}`, v ?? ""])) }));
  const names = head.slice(2, -1).map((h, c): [string, string] => [`c${c + 2}`, String(h)]); // 파일·문서 종류와 맨 뒤 열을 뺀 칸들
  const openIn = (row: Row) => names.filter(([, name]) => inList(row[last], name)).map(([key]) => key);
  const state = `c${head.indexOf("상태")}`;
  const open = shape === "doc" ? data.reduce((n, r) => n + openIn(r).length, 0) : data.filter((r) => r[state] === STATUS_LABEL.review).length;
  const statusCell = (row: Row) => <Status variant={row[state] === STATUS_LABEL.review ? "error" : row[state] === STATUS_LABEL.auto ? "neutral" : "success"} label={String(row[state])} />;
  const save = async () => {
    setAsking(false);
    setBusy(true);
    setResult(null);
    try {
      await store.saved(); // 결과와 변경 기록에 없는 값이 엑셀로 나가지 않게
      const file = await callFile("export_file", { docs: withoutAnchors(picked), shape, mask, force: left > 0, seen: sheets });
      const saved = await saveFile(file, "추출 결과.xlsx", () => {
        const now = store.current.current;
        if (now.docs !== docs || isRereading(now.rereading)) throw new Error("저장하는 동안 문서가 바뀌어 저장하지 않았어요. 표를 다시 확인하세요");
      });
      if (!saved) return;
      setResult(saved.downloaded ? { ok: true, title: "다운로드를 시작했어요", text: `${saved.name} — 다운로드 폴더를 확인하세요` } : { ok: true, text: saved.name });
      await call("exported", { docs: withoutAnchors(picked) }).catch(report); // 시험 기간은 저장이 끝난 뒤에 센다
    } catch (err) {
      if (!here.current) report(err); // 저장하는 동안 다른 화면으로 옮겼다
      setResult({ ok: false, text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Layout>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <HStack hAlign="between" vAlign="center">
            <VStack gap={1}>
              <Heading level={2}>내보내기</Heading>
              <Text color="secondary">
                문서 {docs.length}건 중 {picked.length}건 고름, {picked.reduce((n, d) => n + d.fields.length, 0)}칸, 확인 필요 {left}칸
              </Text>
            </VStack>
            <HStack gap={2}>
              <Button label="확인 화면으로" onClick={() => go("verify")} />
              <Button label="가린 사본 만들기" isDisabled={busy || !picked.length} onClick={() => setCopying(true)} />
              <Button label="엑셀로 저장" variant="primary" isLoading={busy} isDisabled={!sheets || rereading} onClick={() => (left || !mask.rrn ? setAsking(true) : save())} />
            </HStack>
          </HStack>
          {rereading && <Banner status="info" title="양식을 바꿔 다시 읽는 중인 문서가 있어 아직 저장할 수 없어요. 끝나면 저장할 수 있어요." />}
          {result && <Banner status={result.ok ? "success" : "error"} title={result.title ?? (result.ok ? "저장했어요" : "저장하지 못했어요")} description={result.text} />}
          {picked.some(unreadText) && (
            <Banner
              status="warning"
              title="읽지 않은 쪽이 있는 문서가 있어요. 그 쪽에 적힌 값은 엑셀에 들어가지 않아요."
              description={picked.filter(unreadText).map((d) => `${d.source.join(", ")}: ${unreadText(d)}`).join(" / ")}
            />
          )}
          <VStack gap={2}>
            <HStack gap={2} vAlign="center" wrap="wrap">
              <Text type="label">내보낼 문서</Text>
              <Button label="전체 선택" size="sm" isDisabled={busy} onClick={() => setOff(new Set())} />
              <Button label="확인 끝난 문서만" size="sm" isDisabled={busy} onClick={() => setOff(new Set(docs.filter(openCount).map((d) => d.json_path)))} />
            </HStack>
            <Grid columns={{ minWidth: 280 }} gap={2}>
              {docs.map((d) => (
                <CheckboxInput
                  key={d.json_path}
                  label={d.source.join(", ")}
                  description={openCount(d) ? `확인 필요 ${openCount(d)}칸` : "확인 끝남"}
                  value={!off.has(d.json_path)}
                  isDisabled={busy}
                  onChange={(on) => {
                    setResult(null);
                    const next = new Set(off);
                    if (on) next.delete(d.json_path);
                    else next.add(d.json_path);
                    setOff(next);
                  }}
                />
              ))}
            </Grid>
          </VStack>
          {!picked.length && <Banner status="info" title="내보낼 문서를 하나 이상 고르세요" />}
          <Text color="secondary">
            아래 표가 그대로 저장돼요. {mask.rrn && "주민등록번호·외국인등록번호는 뒷자리를 가리고, 번호 모양이 맞지 않으면 전체를 가려요. "}저장한 파일은 암호화되거나 자동으로 지워지지 않으니 직접 관리하세요.
          </Text>
          <MaskOptions
            mask={mask}
            isDisabled={busy}
            onChange={(m) => {
              setResult(null);
              setMask(m);
            }}
          />
          {!mask.rrn && <Banner status="error" title="주민·외국인등록번호를 가리지 않아요. 번호가 그대로 저장돼요." />}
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
          {sheets && sheets.length > 1 && (
            <TabList value={sheet!.name} onChange={setTab} hasDivider aria-label="엑셀 시트">
              {sheets.map((s) => (
                <Tab key={s.name} value={s.name} label={s.name} />
              ))}
            </TabList>
          )}
          {sheet && (
            <HStack gap={3} vAlign="center" wrap="wrap">
              <Status variant={open ? "error" : "success"} label={open ? `이 표에 확인 필요 ${open}칸` : "이 표에 확인 필요 칸 없음"} />
              {open > 0 && shape === "doc" && <Text type="supporting">붉은 바탕이 확인 필요 칸이에요. 바탕색은 엑셀에는 들어가지 않아요.</Text>}
            </HStack>
          )}
          <Table<Row>
            className="tabular-nums"
            data={data}
            columns={head.map((h, c) => ({ key: `c${c}`, header: String(h), renderCell: shape === "field" && `c${c}` === state ? statusCell : undefined, width: shape === "doc" && c === head.length - 1 ? pixel(260) : proportional(1) }))}
            idKey="id"
            plugins={{ open: paint((row, key) => shape === "doc" && (openIn(row).includes(key) || (key === last && !!row[last]))), pinned }}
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
      {copying && <MaskedCopy docs={picked} onClose={() => setCopying(false)} />}
    </Layout>
  );
}
