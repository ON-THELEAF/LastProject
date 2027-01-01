import { useEffect, useRef, useState } from "react";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Card } from "@astryxdesign/core/Card";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Grid } from "@astryxdesign/core/Grid";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutFooter, LayoutHeader, LayoutPanel } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { Selector } from "@astryxdesign/core/Selector";
import { Spinner } from "@astryxdesign/core/Spinner";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { VStack } from "@astryxdesign/core/VStack";
import { call, READ_EXT, upload, type Doc, type PageImage } from "./api";
import { merge, type Box } from "./box";
import { BoxCanvas, type Row } from "./boxes";

type Anchor = { text: string; page: number; x: number; y: number };
type Texts = { texts: string[]; printed: Record<string, string[]>; title: string };
type Proposal = { name: string; fields: Omit<Row, "id">[]; anchors: Anchor[] };

const AUTO = "auto"; // 종류를 고르지 않으면 서버가 칸 이름으로 정한다
const KINDS = [
  [AUTO, "칸 이름으로 자동"],
  ["name", "이름(사람·회사)"],
  ["person", "사람과 번호"],
  ["date", "날짜"],
  ["amount", "금액"],
  ["number", "숫자"],
  ["text", "글자"],
  ["flag", "있음·없음"],
  ["owners", "소유자 여러 명"],
  ["grade", "등급"],
  ["choice", "고르기"],
].map(([value, label]) => ({ value, label }));
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

// 새 양식 등록(FEAT-038·SPEC-020): 빈 서식 파일(doc 없음) 또는 확인을 끝낸 양식 모름 문서
export function Register({ doc, docPages, onDirty, onExit, onSaved, onForms }: {
  doc?: Doc;
  docPages?: PageImage[];
  onDirty: (dirty: boolean) => void;
  onExit: () => void;
  onSaved: () => void;
  onForms: () => void;
}) {
  const [name, setName] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [anchors, setAnchors] = useState<Anchor[] | null>(null); // null = 아직 서식을 읽지 않음
  const [pages, setPages] = useState<PageImage[]>(docPages ?? []);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number | null>(null);
  const [texts, setTexts] = useState<Texts | null>(null); // 있으면 글자 목록 단계
  const [title, setTitle] = useState(""); // 문서에 인쇄된 제목. 비우면 그 양식은 자동 확정이 없다
  const [removed, setRemoved] = useState<string[]>([]);
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [names, setNames] = useState(false); // 저장하기 전에 모든 상자와 칸 이름을 함께 본다
  const [done, setDone] = useState("");
  const [asking, setAsking] = useState(false); // AI가 칸 상자를 그리는 중
  const [seen, setSeen] = useState(false); // AI가 그린 상자를 [칸 이름 모두 보기]로 확인했다
  const [note, setNote] = useState("");
  const ask = useRef(0); // 마지막 제안 요청. 직접 그리기를 시작하면 늦게 온 답은 버린다
  const working = useRef(false); // 빠르게 두 번 눌러도 한 번만
  const nextId = useRef(1);

  const run = async (job: () => Promise<void>) => {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      await job();
    } catch (err) {
      setError(message(err));
    } finally {
      working.current = false;
      setBusy(false);
    }
  };
  const stopAsking = () => {
    ask.current++;
    setAsking(false);
  };
  // 실패하거나 그만둬도 직접 그릴 수 있다
  const suggest = async () => {
    const mine = ++ask.current;
    setAsking(true);
    setNote("");
    try {
      const { fields } = await call<{ fields: { label: string; kind: string; box: Box }[] }>("suggest_boxes", doc ? { doc } : {});
      if (mine !== ask.current) return;
      setRows((prev) => {
        const next = merge(prev, fields, nextId.current);
        nextId.current = Math.max(nextId.current, ...next.map((r) => r.id + 1));
        return next;
      });
      setSeen(false);
      setNames(false);
      if (!fields.length) setNote("AI가 칸을 찾지 못했어요. 직접 그려 주세요.");
      else onDirty(true);
    } catch (err) {
      if (mine !== ask.current) return;
      setNote(`AI 제안을 받지 못했어요. 직접 그려 주세요. (${message(err)})`);
    }
    setAsking(false);
  };
  useEffect(() => {
    if (!doc) return;
    run(async () => {
      const p = await call<Proposal>("propose_form", { doc });
      setName(p.name);
      setRows(p.fields.map((f) => ({ ...f, id: nextId.current++, ai: !!f.box })));
      setAnchors(p.anchors);
      suggest();
    });
  }, []);

  const readBlank = (files: File[]) =>
    run(async () => {
      if (!files.every((f) => READ_EXT.test(f.name))) throw new Error("PDF·PNG·JPG 파일만 넣을 수 있어요");
      const up = await upload(files);
      const r = await call<{ pages: PageImage[]; anchors: Anchor[] }>("blank_form", { files: up.map((u) => u.path) });
      setPages(r.pages);
      setAnchors(r.anchors);
      suggest();
    });

  const change = (next: Row[]) => {
    stopAsking();
    setRows(next);
    onDirty(true);
  };
  // 상자를 사람이 옮기거나 다시 그리면 AI가 그린 것이 아니다
  const patch = (id: number, part: Partial<Row>) => change(rows.map((r) => (r.id === id ? { ...r, ...part, ...("box" in part ? { ai: false } : null) } : r)));
  const add = (box?: Box) => {
    const id = nextId.current++;
    change([...rows, { id, label: "", kind: AUTO, box }]);
    setSelected(id);
  };
  const select = (id: number) => {
    setSelected(id);
    const at = rows.find((r) => r.id === id)?.box?.page;
    if (at) setPage(at);
  };
  const now = rows.find((r) => r.id === selected);
  // 고른 칸에 상자가 없으면 그 칸의 상자, 아니면 새 칸
  const draw = (box: Box) => (now && !now.box ? patch(now.id, { box }) : add(box));

  const fields = rows.map(({ label, kind, box }) => ({ label, kind, box }));
  const toTexts = () =>
    run(async () => {
      const next = await call<Texts>("form_texts", { fields, anchors, name });
      setTexts(next);
      setTitle((typed) => typed || next.title);
      setChecked(false); // 상자를 고치면 목록이 달라지므로 다시 확인받는다
    });
  const save = () =>
    run(async () => {
      await call("register_form", { name, fields, anchors, remove: removed, title });
      onDirty(false);
      onSaved();
      setDone(name.trim());
    });

  if (done)
    return (
      <EmptyState
        title={`'${done}' 양식을 등록했어요`}
        description="처음 5건은 자동 확정하지 않아요. 모든 칸이 확인 필요로 나와요."
        actions={
          <HStack gap={2}>
            {doc && <Button label="확인 화면으로 돌아가기" onClick={onExit} />}
            <Button label="등록한 양식 보기" variant="primary" onClick={onForms} />
          </HStack>
        }
      />
    );

  if (!anchors)
    return (
      <Layout contentWidth={720}>
        <LayoutContent padding={6}>
          <VStack gap={4}>
            <Heading level={2}>양식 등록</Heading>
            {error && <Banner status="error" title={error} />}
            {busy ? (
              <Banner status="info" icon={<Spinner />} title="서식의 글자를 읽는 중이에요" description="프로그램을 켜고 처음이면 수십 초 걸려요." />
            ) : (
              !doc && (
                <>
                  <Text>실제 개인정보가 없는 빈 양식이나 가명 문서를 올리세요. 글자를 읽은 뒤 파일은 바로 지워요.</Text>
                  <FileInput
                    label="빈 양식 파일"
                    isLabelHidden
                    mode="dropzone"
                    isMultiple
                    accept=".pdf,.png,.jpg,.jpeg"
                    value={null}
                    placeholder="빈 양식(PDF·PNG·JPG)을 끌어다 놓거나 눌러서 고르세요"
                    onChange={(files) => files && readBlank([files].flat())}
                  />
                  <Text color="secondary">여러 쪽을 이미지로 넣을 때는 쪽 순서대로 고르세요.</Text>
                </>
              )
            )}
            <HStack>
              <Button label={doc ? "확인 화면으로 돌아가기" : "취소"} onClick={onExit} />
            </HStack>
          </VStack>
        </LayoutContent>
      </Layout>
    );

  const boxed = rows.filter((r) => r.box).length;
  const unseen = !seen && rows.some((r) => r.ai && r.box);
  const img = pages[page - 1];
  const left = texts?.texts.filter((t) => !removed.includes(t)).length ?? 0;
  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={3}>
          <VStack gap={2}>
            <HStack hAlign="between" vAlign="end">
              <HStack gap={3} vAlign="end">
                <Heading level={2}>양식 등록</Heading>
                <TextInput
                  label="양식 이름"
                  value={name}
                  onChange={(v) => {
                    setName(v);
                    onDirty(true);
                  }}
                  width={280}
                />
              </HStack>
              <HStack gap={2}>
                <Button label="등록 그만두기" isDisabled={busy} onClick={onExit} />
                {texts ? (
                  <>
                    <Button label="칸 고치기로 돌아가기" isDisabled={busy} onClick={() => setTexts(null)} />
                    <Button label="양식 저장" variant="primary" isDisabled={busy || !name.trim() || (!!doc && !checked)} onClick={save} />
                  </>
                ) : (
                  <Button label="다음: 저장할 글자 보기" variant="primary" isDisabled={busy || asking || unseen || !rows.length} onClick={toTexts} />
                )}
              </HStack>
            </HStack>
            {error && <Banner status="error" title={error} />}
            {!texts && asking && (
              <Banner status="info" icon={<Spinner />} title="AI가 칸 상자를 그리는 중이에요" description="기다리지 않고 직접 그려도 돼요. 직접 그리면 AI 제안은 넣지 않아요." endContent={<Button label="직접 그리기" onClick={stopAsking} />} />
            )}
            {!texts && note && <Banner status="warning" title={note} />}
            {!texts && !asking && unseen && <Banner status="warning" title="AI가 그린 상자(점선)를 확인하세요" description="[칸 이름 모두 보기]를 켜서 자리와 이름을 확인해야 다음으로 넘어가요." />}
            {!texts && doc && !asking && (
              <Banner status="warning" title="상자를 칸 크기로 넓히세요" description="지금 상자는 이 문서에 적힌 값 크기예요. 그대로 두면 더 긴 값이 잘려 확인 필요가 늘어요." />
            )}
          </VStack>
        </LayoutHeader>
      }
      content={
        texts ? (
          <LayoutContent key="texts" padding={4} label="저장할 글자">
            <TextStep texts={texts} title={title} onTitle={(next) => { setTitle(next); onDirty(true); }} removed={removed} onRemoved={(next) => { setRemoved(next); setChecked(false); onDirty(true); }} fromDoc={!!doc} />
          </LayoutContent>
        ) : (
          <LayoutContent key="boxes" padding={3} label="서식 쪽 이미지">
            <VStack gap={2}>
              <HStack hAlign="between" vAlign="center" wrap="wrap" className="docbar">
                <Text color="secondary">
                  {now && !now.box ? `'${now.label || "이름 없는 칸"}'의 자리를 끌어서 그리세요.` : "값이 적힐 자리를 끌면 새 칸이 생겨요."} 글자보다 조금 넉넉하게(위아래·좌우로 글자 높이의 절반쯤) 그리세요.
                </Text>
                <CheckboxInput
                  label="칸 이름 모두 보기"
                  value={names}
                  onChange={(on) => {
                    setNames(on);
                    if (on && !asking) setSeen(true);
                  }}
                />
                {pages.length > 1 && (
                  <HStack gap={1} vAlign="center">
                    <Text color="secondary">
                      {page}쪽 / 전체 {pages.length}쪽
                    </Text>
                    <Button label="이전 쪽" size="sm" isDisabled={page <= 1} onClick={() => setPage(page - 1)} />
                    <Button label="다음 쪽" size="sm" isDisabled={page >= pages.length} onClick={() => setPage(page + 1)} />
                  </HStack>
                )}
              </HStack>
              {img ? (
                <BoxCanvas img={img} page={page} rows={rows} selected={selected} names={names} onSelect={setSelected} onBox={(id, box) => patch(id, { box })} onDraw={draw} />
              ) : (
                <Banner status="error" title="쪽 이미지를 보여 줄 수 없어요" description="원본 파일이 없어요. 문서를 다시 넣어 읽거나, 문서 관리에서 빈 서식으로 등록하세요." />
              )}
            </VStack>
          </LayoutContent>
        )
      }
      end={
        texts ? undefined : (
          <LayoutPanel width={360} hasDivider padding={0} isScrollable={false} label="칸 목록">
            <Layout
              content={
                <LayoutContent padding={2}>
                  <List density="compact" header={<Text type="label">상자 있는 칸 {boxed}개 / 전체 {rows.length}개</Text>}>
                    {rows.map((r) =>
                      r.id === selected ? (
                        <li key={r.id}>
                          <RowCard row={r} onPatch={(part) => patch(r.id, part)} onRemove={() => change(rows.filter((x) => x.id !== r.id))} />
                        </li>
                      ) : (
                        <ListItem
                          key={r.id}
                          label={r.label || "이름 없는 칸"}
                          description={r.box ? `${r.box.page}쪽` : "상자 없음: AI가 읽음, 늘 확인 필요"}
                          endContent={<Text type="supporting">{!r.box ? "상자 없음" : r.ai ? "AI가 그린 상자" : "직접 그린 상자"}</Text>}
                          onClick={() => select(r.id)}
                        />
                      ),
                    )}
                  </List>
                </LayoutContent>
              }
              footer={
                <LayoutFooter hasDivider padding={3}>
                  <Button label="상자 없는 칸 추가" onClick={() => add()} />
                </LayoutFooter>
              }
            />
          </LayoutPanel>
        )
      }
      footer={
        texts ? (
          <LayoutFooter hasDivider padding={3}>
            <HStack hAlign="between" vAlign="center">
              <Text color="secondary">저장할 글자 {left}개 · 뺀 글자 {texts.texts.length - left}개</Text>
              {doc && <CheckboxInput label="이름·주소 같은 값이 남지 않은 것을 확인했어요" value={checked} onChange={setChecked} />}
            </HStack>
          </LayoutFooter>
        ) : undefined
      }
    />
  );
}

function RowCard({ row, onPatch, onRemove }: { row: Row; onPatch: (part: Partial<Row>) => void; onRemove: () => void }) {
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    card.current?.scrollIntoView({ block: "nearest" }); // 새로 그린 칸은 목록 맨 아래에 생긴다
  }, []);
  return (
    <Card ref={card} padding={3} variant="blue">
      <VStack gap={2}>
        <TextInput label="칸 이름" value={row.label} onChange={(label) => onPatch({ label })} hasAutoFocus={!row.label} placeholder="예: 신청인 성명" width="100%" />
        <Selector label="칸 종류" options={KINDS} value={row.kind || AUTO} onChange={(kind) => kind && onPatch({ kind })} />
        <Text type="supporting">{row.box ? `${row.box.page}쪽 · ${row.ai ? "AI가 그린 상자(점선)" : "직접 그린 상자(실선)"}` : "상자 없음: AI가 읽음, 늘 확인 필요"}</Text>
        <HStack gap={2}>
          {row.box && <Button label="상자 지우기" size="sm" onClick={() => onPatch({ box: undefined })} />}
          <Button label="칸 삭제" size="sm" variant="destructive" onClick={onRemove} />
        </HStack>
      </VStack>
    </Card>
  );
}

// 양식 파일에 남을 글자를 모두 보여 주고 뺀다(결정 93). 목록은 서버가 저장할 것과 같다
function TextStep({ texts, title, onTitle, removed, onRemoved, fromDoc }: { texts: Texts; title: string; onTitle: (next: string) => void; removed: string[]; onRemoved: (next: string[]) => void; fromDoc: boolean }) {
  const inBox = new Set(Object.values(texts.printed).flat());
  const item = (t: string) => (
    <CheckboxInput key={t} label={t} value={!removed.includes(t)} onChange={(on) => onRemoved(on ? removed.filter((x) => x !== t) : [...removed, t])} />
  );
  return (
    <VStack gap={4}>
      {!title.trim() && (
        <Banner
          status="warning"
          title="양식의 제목을 찾지 못했어요"
          description="문서에 인쇄된 제목을 아래에 그대로 적으세요. 비워 두면 이 양식의 문서는 모든 칸이 늘 확인 필요로 나와요."
        />
      )}
      <TextInput label="문서에 인쇄된 제목" value={title} onChange={onTitle} placeholder="예: 위임장" width={480} />
      <Text color="secondary">이 제목이 똑같이 읽힌 문서만 자동 확정해요. 문서의 제목과 다르면 고치세요. 띄어쓰기는 달라도 돼요.</Text>
      <Banner
        status={fromDoc ? "warning" : "info"}
        title={fromDoc ? "이름·주소 같은 값이 있으면 빼세요" : "양식 파일에 저장할 글자예요"}
        description="체크를 끄면 그 글자는 양식 어디에도 저장하지 않아요. 서식에 원래 인쇄된 글자는 그대로 두세요. 양식을 알아보고 자리를 맞추는 데 써요."
      />
      {inBox.size > 0 && (
        <VStack gap={2}>
          <Heading level={3}>상자 안에 있는 글자</Heading>
          <Text color="secondary">읽은 값에서 늘 빼는 글자예요. (서명 또는 인)처럼 인쇄된 것만 남기고, 값이면 꼭 빼세요.</Text>
          {Object.entries(texts.printed).map(([label, list]) => (
            <VStack key={label} gap={1}>
              <Text type="label">{label}</Text>
              <Grid columns={{ minWidth: 280 }} gap={2}>
                {[...new Set(list)].map(item)}
              </Grid>
            </VStack>
          ))}
        </VStack>
      )}
      <VStack gap={2}>
        <Heading level={3}>그 밖의 글자</Heading>
        <Grid columns={{ minWidth: 280 }} gap={2}>
          {texts.texts.filter((t) => !inBox.has(t)).map(item)}
        </Grid>
      </VStack>
    </VStack>
  );
}
