import { useEffect, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutHeader, LayoutPanel } from "@astryxdesign/core/Layout";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Selector } from "@astryxdesign/core/Selector";
import { Table, proportional } from "@astryxdesign/core/Table";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, callFile, DATA_EXT, upload, type Template, type Uploaded } from "./api";
import { saveFile } from "./saveFile";
import { Status } from "./ui";

type Column = { index: number; name: string; on: boolean };
type Pair = { slot: string; column: string | null; index: number | null; value: string; same: boolean | null };
type Note = { kind: string; text: string; count: number; ask: boolean };
type Seen = {
  header: boolean;
  columns: Column[];
  count: number;
  map: Pair[];
  notes: Note[];
  problem: string;
  sheets: string[];
  sheet: number;
  paragraphs: [string, number | null][][];
  word: boolean;
  stamp: string;
};
type Job = { id: string; state: "working" | "done" | "failed"; waiting: boolean; made: number; total: number; failed: { n: number; reason: string }[]; error: string; name: string };
type Choice = { sheet: number; header: boolean | null; off: number[] | null }; // null: 서버가 정한 처음 값을 쓴다

const FIRST: Choice = { sheet: 0, header: null, off: null };
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));
const columnName = (c: { name: string | null; index: number | null }) => c.name || `${(c.index ?? 0) + 1}번째 열`;

// 다른 화면에 다녀와도 고른 것과 만드는 중인 일이 남게 App이 들고 있는다
export function useMaker() {
  const [file, setFile] = useState<Uploaded | null>(null);
  const [template, setTemplate] = useState<string | null>(null);
  const [choice, setChoice] = useState(FIRST);
  const [seen, setSeen] = useState<Seen | null>(null);
  const [kind, setKind] = useState("docx");
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(""); // upload · start · save
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  const clear = () => {
    setError("");
    setDone("");
  };
  const addFile = async (files: File[]) => {
    clear();
    if (job) return setError("만든 문서를 먼저 저장하거나 지운 뒤 다른 파일을 넣어 주세요");
    const data = files.filter((f) => DATA_EXT.test(f.name));
    if (data.length !== 1 || files.length !== 1) return setError("데이터 파일(CSV·XLSX·TXT)을 하나만 넣어 주세요");
    setBusy("upload");
    try {
      setFile((await upload(data))[0]);
      setChoice(FIRST);
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy("");
    }
  };

  useEffect(() => {
    setSeen(null);
    if (!file || !template) return;
    let stop = false; // 그사이 다른 것을 골랐으면 늦게 온 답은 버린다
    call<Seen>("make_preview", { path: file.path, template, ...choice }).then(
      (r) => !stop && setSeen(r),
      (err) => !stop && setError(message(err)),
    );
    return () => {
      stop = true;
    };
  }, [file, template, choice]);

  const id = job?.id;
  const working = job?.state === "working";
  useEffect(() => {
    if (!id || !working) return;
    let stop = false;
    const ask = async () => {
      try {
        const r = await call<Omit<Job, "id">>("make_status", { id });
        if (stop) return;
        setJob({ ...r, id });
        if (r.state === "working") setTimeout(ask, 500);
      } catch (err) {
        if (stop) return;
        setJob(null);
        setError(message(err));
      }
    };
    ask();
    return () => {
      stop = true;
    };
  }, [id, working]);

  const start = async (force: boolean) => {
    clear();
    setBusy("start");
    try {
      const id = await call<string>("make_start", { path: file!.path, template, kind, stamp: seen!.stamp, ...choice, force });
      setJob({ id, state: "working", waiting: false, made: 0, total: seen!.count, failed: [], error: "", name: "" });
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy("");
    }
  };
  const drop = async () => {
    const gone = job;
    setJob(null);
    if (gone) await call("make_drop", { id: gone.id }).catch((err) => setError(message(err)));
  };
  const save = async () => {
    clear();
    setBusy("save");
    try {
      const saved = await saveFile(await callFile("make_file", { id: job!.id }), job!.name, () => {});
      if (!saved) return; // 저장 창을 취소했다: 다시 저장할 수 있게 둔다
      setDone(saved.downloaded ? `${saved.name} — 다운로드 폴더를 확인하세요` : saved.name);
      await drop();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy("");
    }
  };
  const pick = (change: Partial<Choice>) => {
    clear();
    setChoice((c) => ({ ...c, ...change }));
  };
  const pickTemplate = (t: string | null) => {
    clear();
    setTemplate(t);
    setChoice((c) => ({ ...c, header: null, off: null }));
  };
  return { file, addFile, template, pickTemplate, choice, pick, seen, kind, setKind, job, busy, error, done, start, drop, save };
}

// 빈칸 ← 열 ← 값. 이름이 다르면 노란 바탕과 글자로 알린다
function Pairs({ map }: { map: Pair[] }) {
  const row = (p: Pair, i: number) => ({ id: i, slot: p.slot || "(이름 없는 빈칸)", column: p.column === null ? "—" : columnName({ name: p.column, index: p.index }), value: p.value, state: i });
  const say = (p: Pair) =>
    p.column === null ? <Status variant="warning" label="열 없음, 비워 둠" /> : p.same === false ? <Status variant="warning" label="이름이 달라요" /> : p.same ? <Status variant="success" label="이름 같음" /> : <Status variant="neutral" label="견줄 이름 없음" />;
  return (
    <Table
      data={map.map(row)}
      idKey="id"
      density="compact"
      columns={[
        { key: "slot", header: "빈칸 이름", width: proportional(1) },
        { key: "column", header: "← 열 이름", width: proportional(1) },
        { key: "value", header: "← 첫 문서의 값", width: proportional(1.4) },
        { key: "state", header: "이름 견주기", width: proportional(1), renderCell: (r: { id: number }) => say(map[r.id]) },
      ]}
      plugins={{
        differ: {
          transformBodyCell: (props, _column, r) =>
            map[r.id as number].same === false || map[r.id as number].column === null ? { ...props, htmlProps: { ...props.htmlProps, className: `${props.htmlProps.className ?? ""} differ` } } : props,
        },
      }}
    />
  );
}

export function Maker({ maker, templates, admin, onForms }: { maker: ReturnType<typeof useMaker>; templates: Template[]; admin: boolean; onForms: () => void }) {
  const { file, template, seen, job, busy, kind } = maker;
  const [asking, setAsking] = useState(false);
  const usable = templates.filter((t) => t.ok && t.slots.length);
  const asks = seen?.notes.filter((n) => n.ask) ?? [];
  const tells = seen?.notes.filter((n) => !n.ask) ?? [];
  const working = job?.state === "working";
  const locked = working || job?.state === "done" || !!busy;
  const off = seen?.columns.filter((c) => !c.on).map((c) => c.index) ?? [];
  const wordless = seen?.word === false;
  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={3}>
          <HStack hAlign="between" vAlign="center" gap={3}>
            <VStack gap={0.5}>
              <Heading level={2}>문서 만들기</Heading>
              <Text color="secondary">표의 한 줄로 문서 한 장을 만들어요. 값은 왼쪽 열부터 빈칸 순서대로 들어가요.</Text>
            </VStack>
            <HStack gap={2} vAlign="center">
              <SegmentedControl label="저장할 형식" value={kind} isDisabled={locked} onChange={maker.setKind}>
                <SegmentedControlItem value="docx" label="DOCX" />
                <SegmentedControlItem value="pdf" label="PDF" isDisabled={wordless} />
                <SegmentedControlItem value="png" label="PNG" isDisabled={wordless} />
              </SegmentedControl>
              {job?.state === "done" ? (
                <Button label="내 PC에 저장" variant="primary" isLoading={busy === "save"} onClick={maker.save} />
              ) : (
                <Button
                  label={seen && !seen.problem ? `${seen.count}장 만들기` : "만들기"}
                  variant="primary"
                  isLoading={working || busy === "start"}
                  isDisabled={!seen || !!seen.problem}
                  onClick={() => (asks.length ? setAsking(true) : maker.start(false))}
                />
              )}
            </HStack>
          </HStack>
        </LayoutHeader>
      }
      start={
        <LayoutPanel width={300} hasDivider padding={3} label="데이터와 양식 고르기">
          <VStack gap={5}>
            <VStack gap={2}>
              <Heading level={3}>1. 데이터 파일</Heading>
              <FileInput
                label="데이터 파일 놓는 곳"
                isLabelHidden
                mode="dropzone"
                accept=".csv,.xlsx,.txt"
                value={null}
                isDisabled={locked}
                placeholder="CSV·XLSX·TXT를 끌어다 놓거나 눌러서 고르세요"
                onChange={(f) => f && maker.addFile([f].flat())}
              />
              {file && <Text weight="semibold">{file.name}</Text>}
              {seen && seen.sheets.length > 1 && (
                <Selector label="시트" isDisabled={locked} options={seen.sheets.map((name, i) => ({ value: String(i), label: name }))} value={String(seen.sheet)} onChange={(v) => maker.pick({ sheet: Number(v), header: null, off: null })} />
              )}
              {seen && <CheckboxInput label="첫 줄은 제목이에요" description="끄면 첫 줄도 문서 한 장이 돼요" value={seen.header} isDisabled={locked} onChange={(header) => maker.pick({ header, off: null })} />}
            </VStack>
            <VStack gap={2}>
              <Heading level={3}>2. 워드 양식</Heading>
              <Selector
                label="워드 양식"
                isLabelHidden
                placeholder="양식을 고르세요"
                isDisabled={locked || !usable.length}
                options={templates.map((t) => ({ value: t.id, label: t.name, disabled: !t.ok || !t.slots.length, description: !t.ok ? "읽을 수 없어요" : t.slots.length ? `빈칸 ${t.slots.length}개` : "빈칸이 없어요" }))}
                value={template ?? undefined}
                onChange={maker.pickTemplate}
              />
              {!usable.length && (
                <>
                  <Text color="secondary">{admin ? "쓸 수 있는 양식이 없어요. 문서 관리에서 {{빈칸}}이 있는 워드 양식을 넣어 주세요." : "쓸 수 있는 양식이 없어요. 관리자에게 워드 양식을 넣어 달라고 하세요."}</Text>
                  {admin && <Button label="문서 관리로 가기" size="sm" onClick={onForms} />}
                </>
              )}
            </VStack>
            {seen && (
              <VStack gap={2}>
                <Heading level={3}>3. 쓸 열</Heading>
                {seen.columns.map((c) => (
                  <CheckboxInput
                    key={c.index}
                    label={columnName(c)}
                    value={c.on}
                    isDisabled={locked}
                    onChange={(on) => maker.pick({ header: seen.header, off: on ? off.filter((i) => i !== c.index) : [...off, c.index] })}
                  />
                ))}
              </VStack>
            )}
          </VStack>
        </LayoutPanel>
      }
      content={
        <LayoutContent padding={4}>
          <VStack gap={4}>
            {maker.error && <Banner status="error" title={maker.error} />}
            {maker.done && <Banner status="success" title="저장했어요" description={`${maker.done} — 서버에 있던 파일은 지웠어요`} />}
            {working && (
              <HStack gap={3} vAlign="end">
                <VStack gap={1} width="100%">
                  <ProgressBar label={job.waiting ? "다른 직원의 변환이 끝나기를 기다려요" : "문서를 만드는 중이에요"} value={job.made + job.failed.length} max={job.total} hasValueLabel formatValueLabel={(v, max) => `${max}장 중 ${v}장`} />
                </VStack>
                <Button label="취소" size="sm" onClick={maker.drop} />
              </HStack>
            )}
            {job?.state === "done" && (
              <Banner
                status="success"
                title={`${job.total - job.failed.length}장을 만들었어요. [내 PC에 저장]을 누르세요.`}
                description="저장하면 서버에서 바로 지워요. 저장하지 않아도 1시간 뒤나 로그아웃할 때 지워져요."
                endContent={<Button label="저장하지 않고 지우기" size="sm" onClick={maker.drop} />}
              />
            )}
            {job?.state === "failed" && <Banner status="error" title={job.error} />}
            {!!job?.failed.length && job.state === "done" && (
              <Banner status="warning" title={`${job.failed.length}장은 만들지 못했어요`} description={`${job.failed.map((f) => `${f.n}번째 문서: ${f.reason}`).join(" / ")}. 나머지는 저장할 수 있어요.`} />
            )}
            {wordless && <Banner status="info" title="이 PC에 Word가 없어 DOCX로만 만들 수 있어요" />}
            {seen?.problem && <Banner status="error" title={seen.problem} />}
            {!!asks.length && <Banner status="warning" title="만들기 전에 확인하세요" description={asks.map((n) => n.text).join(" / ")} />}
            {!!tells.length && <Banner status="info" title="알아 두세요" description={tells.map((n) => n.text).join(" / ")} />}
            {!seen && !maker.error && <Text color="secondary">{file && template ? "첫 문서를 준비하고 있어요…" : "데이터 파일과 워드 양식을 고르면 첫 문서를 여기에 보여 줘요."}</Text>}
            {seen && !!seen.map.length && (
              <>
                <VStack gap={2}>
                  <Heading level={3}>빈칸에 들어갈 값</Heading>
                  <Pairs map={seen.map} />
                </VStack>
                <VStack gap={2}>
                  <Heading level={3}>첫 문서 미리보기</Heading>
                  <Text color="secondary">글자만 보여요. 저장한 파일에는 양식의 글꼴과 표 모양이 그대로 있어요.</Text>
                  <div className="paper made">
                    {seen.paragraphs.map((p, i) => (
                      <p key={i}>{p.map(([text, n], k) => (n === null ? text : <b key={k} title={seen.map[n]?.slot}>{text}</b>))}</p>
                    ))}
                  </div>
                </VStack>
              </>
            )}
          </VStack>
          <AlertDialog
            isOpen={asking && !!asks.length}
            onOpenChange={setAsking}
            title="확인할 값이 남아 있어요"
            description={`${asks.map((n) => n.text).join(" / ")}. 그래도 만들까요?`}
            actionLabel="그대로 만들기"
            actionVariant="primary"
            cancelLabel="돌아가서 확인"
            onAction={() => {
              setAsking(false);
              maker.start(true);
            }}
          />
        </LayoutContent>
      }
    />
  );
}
