import { useEffect, useRef, useState } from "react";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Card } from "@astryxdesign/core/Card";
import { Dialog } from "@astryxdesign/core/Dialog";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutFooter, LayoutHeader, LayoutPanel } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { RadioList, RadioListItem } from "@astryxdesign/core/RadioList";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Spinner } from "@astryxdesign/core/Spinner";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { VStack } from "@astryxdesign/core/VStack";
import { call, needsFormCheck, reasonText, report, reviewCount, STATUS_LABEL, unreadText, type Doc, type Field, type PageImage } from "./api";
import { shownCandidates } from "./candidates";
import { CHECK_BLOCKED, useCheckStatus } from "./check";
import type { ReaderStore } from "./store";
import { Status, type Go } from "./ui";

const DOUBLE_CLICK_MS = 500; // 윈도의 두 번 누르기 기본 간격
const CROP_HEIGHT = 56; // 칸이 바뀌어도 [승인]이 같은 자리에 있게 조각 자리의 높이는 늘 같다(index.css .doc)
const isReview = (f: Field) => f.status === "review";
const pct = (v: number, of: number) => `${(v / of) * 100}%`;
const src = (img: PageImage) => `data:image/jpeg;base64,${img.src}`;

// from 다음부터 한 바퀴 돌며 찾은 확인 필요 칸(없으면 -1)
const nextReview = (fields: Field[], from: number) => {
  const order = fields.map((_, k) => (from + 1 + k) % fields.length);
  return order.find((i) => isReview(fields[i])) ?? -1;
};
const firstOf = (d?: Doc) => (d ? Math.max(0, nextReview(d.fields, -1)) : 0);

const FieldStatus = ({ f }: { f: Field }) => (
  <HStack gap={3} vAlign="center">
    <Text type="supporting">위치 출처 {f.source_of_box}</Text>
    <Status variant={isReview(f) ? "error" : f.status === "auto" ? "neutral" : "success"} label={STATUS_LABEL[f.status]} />
  </HStack>
);

function PageView({ doc, img, page, selected, onSelect }: { doc: Doc; img: PageImage; page: number; selected: number; onSelect: (i: number) => void }) {
  const on = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    on.current?.scrollIntoView({ block: "center" });
  }, [doc.json_path, page, selected]);
  return (
    <div className="shot">
      <img src={src(img)} alt={`${page}쪽`} />
      {doc.fields.map((f, i) => {
        const b = f.line_box;
        if (!b || (f.page ?? 1) !== page) return null;
        return (
          <button
            key={f.key}
            ref={i === selected ? on : undefined}
            aria-label={`${f.label}: ${f.value}`}
            onClick={() => onSelect(i)}
            className={`${isReview(f) ? "review" : "ok"} ${i === selected ? "on" : ""}`}
            style={{ left: pct(b[0], img.w), top: pct(b[1], img.h), width: pct(b[2] - b[0], img.w), height: pct(b[3] - b[1], img.h) }}
          />
        );
      })}
    </div>
  );
}

// 값 자리만 잘라 크게(상자 둘레를 조금 넉넉히)
export function Crop({ f, img }: { f: Field; img?: PageImage }) {
  const b = f.line_box;
  if (!b || !img) return null;
  const pad = 20;
  const w = b[2] - b[0] + pad * 2;
  const h = b[3] - b[1] + pad * 2;
  return (
    <div className="crop" style={{ aspectRatio: `${w} / ${h}`, maxWidth: `${(CROP_HEIGHT * w) / h}px` }}>
      <img src={src(img)} alt={`문서에 적힌 ${f.label}`} style={{ width: pct(img.w, w), left: pct(pad - b[0], w), top: pct(pad - b[1], h) }} />
      <i className={isReview(f) ? "" : "ok"} style={{ left: pct(pad, w), top: pct(pad, h), width: pct(w - pad * 2, w), height: pct(h - pad * 2, h) }} />
    </div>
  );
}

function FieldCard({ f, img, tooSoon, onDecided }: { f: Field; img?: PageImage; tooSoon: () => boolean; onDecided: (f: Field) => void }) {
  const [edit, setEdit] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [warn, setWarn] = useState<{ value: string; problem: string } | null>(null); // 형식이 틀린 값: 직원이 문서와 같다고 골라야 확정
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (tooSoon()) card.current?.focus(); // 저절로 넘어온 칸: 키보드로 이어서 확인하게(누른 단추가 사라져 초점을 잃는다)
  }, []);
  const candidates = isReview(f) ? shownCandidates(f) : [];

  const decide = async (value: string, asWritten = false) => {
    if (busy || tooSoon()) return;
    setBusy(true);
    try {
      const problem = asWritten ? "" : await call<string>("value_problem", { field: f, value });
      if (problem) return setWarn({ value, problem });
      const status = value === (isReview(f) ? f.value : (f.read_value ?? f.value)) ? "confirmed" : "edited";
      onDecided(await call<Field>("decide", { field: f, value, status, as_written: asWritten }));
      setWarn(null);
    } catch (err) {
      report(err);
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    if (busy || edit === null) return;
    if (edit === f.value) return setEdit(null); // 고치지 않고 닫으면 상태를 그대로 둔다(SPEC-005)
    const r = await call<{ value: string | null; error: string }>("parse_value", { kind: f.kind, value: edit }).catch(report);
    if (!r) return; // 서버 오류: 입력을 그대로 두고 알린다
    setEdit(null);
    if (r.value === null) return setWarn({ value: edit.trim(), problem: r.error }); // 막지 않고 경고를 거친다(결정 84)
    await decide(r.value);
  };
  return (
    <Card ref={card} tabIndex={-1} padding={0} variant={isReview(f) ? "red" : "yellow"}>
      {/* 관공서 서식처럼: 왼쪽은 칸 이름, 오른쪽은 값 */}
      <dl className="sheet">
        <dt>칸</dt>
        <dd>
          <HStack hAlign="between" vAlign="center">
            <Text type="label">{f.label}</Text>
            <FieldStatus f={f} />
          </HStack>
        </dd>
        <dt>문서</dt>
        <dd className="doc">{f.line_box ? <Crop f={f} img={img} /> : <Text color="secondary">문서에서 이 값의 자리를 찾지 못했어요.</Text>}</dd>
        <dt>읽은 값</dt>
        <dd className="value">
          <Text type="large" weight="semibold">
            {f.value || "(빈 값)"}
          </Text>
        </dd>
        {f.read_value !== undefined && f.read_value !== f.value && (
          <>
            <dt>처음 읽은 값</dt>
            <dd>{f.read_value || "(빈 값)"}</dd>
          </>
        )}
        {isReview(f) && (
          <>
            <dt>확인 사유</dt>
            <dd>{reasonText(f)}</dd>
          </>
        )}
      </dl>
      <VStack gap={2} className="act">
        {warn ? (
          <Banner
            status="warning"
            collapsible={false}
            title={warn.problem}
            description={`"${warn.value || "(빈 값)"}" — 문서에 정말 이렇게 적혀 있을 때만 확정하세요.`}
          >
            <HStack gap={2}>
              <Button label="문서에 이렇게 적혀 있음" size="sm" isDisabled={busy} onClick={() => decide(warn.value, true)} />
              <Button
                label="수정"
                size="sm"
                variant="primary"
                onClick={() => {
                  setEdit(warn.value);
                  setWarn(null);
                }}
              />
            </HStack>
          </Banner>
        ) : edit === null ? (
          <HStack gap={2}>
            {isReview(f) && <Button label="승인" variant="primary" isDisabled={busy} onClick={() => decide(f.value)} />}
            <Button
              label="수정"
              isDisabled={busy}
              onClick={() => {
                setEdit(f.value);
              }}
            />
          </HStack>
        ) : (
          <VStack gap={2}>
            <TextInput
              label="고칠 값"
              value={edit}
              onChange={setEdit}
              onEnter={save}
              hasAutoFocus
              width="100%"
            />
            <HStack gap={2}>
              <Button label="고친 값 저장" variant="primary" onClick={save} />
              <Button label="닫기" onClick={() => setEdit(null)} />
            </HStack>
          </VStack>
        )}
        {candidates.length > 0 && edit === null && !warn && (
          <VStack gap={1}>
            <Text type="supporting">다르게 읽은 값 — 문서와 같은 것을 누르면 그 값으로 확정돼요</Text>
            <HStack gap={2} wrap="wrap">
              {candidates.map((c) => (
                <Button key={c} label={c} size="sm" isDisabled={busy} onClick={() => decide(c)} />
              ))}
            </HStack>
          </VStack>
        )}
      </VStack>
    </Card>
  );
}

// 다시 읽을 양식 고르기(결정 42·74)
function ChangeForm({ doc, onChange }: { doc: Doc; onChange: (form: string) => void }) {
  const [forms, setForms] = useState<string[] | null>(null); // 창이 열려 있을 때만
  const now = doc.new_type ? "" : doc.doc_name;
  const [form, setForm] = useState(now);
  const open = () =>
    call<string[]>("form_names").then((names) => {
      setForm(now);
      setForms(names);
    }, report);
  return (
    <>
      <Button label="양식 바꾸기" size="sm" onClick={open} />
      <Dialog isOpen={!!forms} onOpenChange={(o) => !o && setForms(null)} width={480} padding={4}>
        <VStack gap={4}>
          <VStack gap={1}>
            <Heading level={3}>어떤 양식으로 다시 읽을까요?</Heading>
            <Text color="secondary">이 문서를 처음부터 다시 읽어요. 이 문서에서 승인·수정한 값은 새로 읽은 값으로 바뀌어요.</Text>
          </VStack>
          <RadioList label="양식" isLabelHidden value={form} onChange={setForm}>
            {[...(forms ?? []), ""].map((n) => (
              <RadioListItem key={n} value={n} label={n || "양식 없음"} description={n === now ? "지금 양식" : n ? undefined : "AI가 칸을 찾아요. 모든 칸이 확인 필요예요."} />
            ))}
          </RadioList>
          <HStack gap={2} hAlign="end">
            <Button label="닫기" onClick={() => setForms(null)} />
            <Button
              label="이 양식으로 다시 읽기"
              variant="primary"
              isDisabled={form === now}
              onClick={() => {
                setForms(null);
                onChange(form);
              }}
            />
          </HStack>
        </VStack>
      </Dialog>
    </>
  );
}

// 판별한 양식 보기·바꾸기
function FormBar({ doc, onChange }: { doc: Doc; onChange: (form: string) => void }) {
  const how = doc.new_type ? "등록된 양식과 맞지 않아 AI가 칸을 찾았어요" : doc.form_match?.status === "chosen" ? "직원이 고른 양식" : "자동으로 찾은 양식";
  return (
    <HStack gap={2} vAlign="center" wrap="wrap">
      <Text weight="semibold">양식: {doc.new_type ? `양식 모름 (${doc.doc_name})` : doc.doc_name}</Text>
      <Text type="supporting">{how}</Text>
      <ChangeForm doc={doc} onChange={onChange} />
    </HStack>
  );
}

export function Verify({ go, store, admin, registered, onRegister, at, onCheck }: { go: Go; store: ReaderStore; admin: boolean; registered: string[]; onRegister: (doc: Doc) => void; at: string; onCheck: (doc: Doc) => void }) {
  const { docs, left } = store;
  const back = docs.findIndex((d) => d.json_path === at); // 문서 검증에서 돌아오면 보던 문서부터
  const start = back >= 0 ? back : Math.max(0, docs.findIndex((d) => reviewCount(d) > 0));
  const check = useCheckStatus();
  const [current, setCurrent] = useState(start);
  const [selected, setSelected] = useState(() => firstOf(docs[start]));
  const [page, setPage] = useState(() => docs[start]?.fields[firstOf(docs[start])]?.page ?? 1);
  const [show, setShow] = useState(() => (docs[start] && reviewCount(docs[start]) ? "review" : "all"));
  const [leftover, setLeftover] = useState(false); // [전체 확정] 뒤에 직접 볼 칸이 남음
  const movedAt = useRef(0); // 저절로 다음 칸·문서로 넘어간 때
  const doc = docs[current];
  const images = doc && store.images[doc.json_path];

  useEffect(() => {
    if (doc) store.loadImages(doc);
  }, [doc?.json_path]);

  const rereading = !!doc && store.rereading.includes(doc.json_path);
  useEffect(() => {
    if (doc && !rereading) open(current); // 다시 읽으면 칸이 새로 생기므로 첫 확인 필요 칸부터
  }, [rereading]);

  if (!doc)
    return <EmptyState title="확인할 문서가 없어요" description="문서를 먼저 읽고 칸을 고르세요." actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />} />;

  function select(d: Doc, i: number) {
    setSelected(i);
    if (d.fields[i] && !isReview(d.fields[i]) && show === "review") setShow("all"); // 고른 칸이 안 보이는 탭이면 전체로
    setPage(d.fields[i]?.page ?? 1);
  }
  function open(i: number) {
    setCurrent(i);
    setLeftover(false);
    select(docs[i], firstOf(docs[i]));
    setShow(reviewCount(docs[i]) ? "review" : "all"); // 확인 필요 탭으로 연다
  }
  // 빠르게 두 번 누르면 두 번째 누름이 방금 바뀐 칸·문서에 닿는다: 보지 않은 값이 확정되지 않게 잠깐 받지 않는다
  const tooSoon = () => performance.now() - movedAt.current < DOUBLE_CLICK_MS;
  // 다음 확인 필요 칸, 없으면 다음 문서, 그것도 없으면 그대로(SPEC-002)
  const moveOn = (d: Doc, from: number) => {
    movedAt.current = performance.now();
    const n = nextReview(d.fields, from);
    if (n >= 0) return select(d, n);
    const order = docs.map((_, k) => (current + 1 + k) % docs.length);
    const other = order.find((i) => i !== current && reviewCount(docs[i]) > 0);
    if (other !== undefined) return open(other);
    setShow("all");
  };
  const confirmAll = () =>
    !tooSoon() &&
    call<Doc>("decide_all", { doc })
      .then((next) => {
        store.setDoc(next);
        setLeftover(reviewCount(next) > 0); // 빈 값·형식 오류는 확정하지 않는다(결정 72)
        moveOn(next, -1);
      })
      .catch(report);

  const need = reviewCount(doc);
  const askForm = needsFormCheck(doc) && !rereading;
  const canRegister = (d: Doc) => d.new_type && !reviewCount(d) && !registered.includes(d.json_path) && !store.rereading.includes(d.json_path);
  const rows = doc.fields.map((f, i) => [f, i] as const).filter(([f]) => show === "all" || isReview(f) === (show === "review"));
  const now = rereading ? undefined : rows.find(([, i]) => i === selected)?.[0]; // 목록 위에 붙박아 보여 줄 칸
  const img = Array.isArray(images) ? images[page - 1] : undefined;

  return (
    <Layout
      header={
        <LayoutHeader hasDivider padding={3}>
          <VStack gap={2}>
            <HStack hAlign="between" vAlign="center">
              <HStack gap={3} vAlign="center">
                <Heading level={2}>읽은 결과 확인</Heading>
                <Text color="secondary">남은 확인 {left}칸</Text>
              </HStack>
              <HStack gap={2} vAlign="center">
                {check && CHECK_BLOCKED(check) && <Text type="supporting">{CHECK_BLOCKED(check)}</Text>}
                <Button label="문서 검증" isDisabled={!check || !!CHECK_BLOCKED(check) || rereading} onClick={() => onCheck(doc)} />
                <Button label="내보내기" variant={left ? "secondary" : "primary"} onClick={() => go("export")} />
              </HStack>
            </HStack>
            {!left && <Banner status="success" title="확인할 칸이 모두 끝났어요" description="내보내기를 눌러 엑셀로 저장하세요." />}
            {canRegister(doc) && !admin && <Banner status="info" title="이 서식을 자주 읽는다면 관리자에게 양식 등록을 부탁하세요" />}
            {canRegister(doc) && admin && (
              <Banner
                status="info"
                title={
                  <HStack gap={3} vAlign="center">
                    새 양식으로 등록할까요?
                    <Button label="양식 등록" size="sm" isDisabled={!Array.isArray(images) || !images.length} onClick={() => onRegister(doc)} />
                  </HStack>
                }
                description="등록해 두면 다음부터 같은 서식의 문서를 칸 자리에서 읽어요."
              />
            )}
            {askForm && (
              <Banner
                key={doc.json_path + doc.doc_name}
                status="warning"
                title={
                  <HStack gap={2} vAlign="center">
                    이 양식이 맞나요?
                    <Button label="맞아요" size="sm" onClick={() => store.setDoc({ ...doc, form_ok: true })} />
                    <ChangeForm doc={doc} onChange={(form) => store.reread(doc, form)} />
                  </HStack>
                }
                description={
                  doc.form_match?.title === "different"
                    ? `문서의 제목이 등록된 "${doc.doc_name}" 양식과 조금 달라요. 문서의 제목을 보고 고르세요.`
                    : `등록된 "${doc.doc_name}" 양식에서 제목을 찾지 못해 견줄 수 없었어요. 문서를 보고 고르세요.`
                }
              />
            )}
            {!rereading && unreadText(doc) && (
              <Banner
                status="warning"
                title={`이 문서에 읽지 않은 쪽이 있어요: ${unreadText(doc)}`}
                description={
                  doc.new_type
                    ? `문서는 ${doc.pages}쪽인데 AI가 칸 15개를 찾은 뒤 멈췄어요. ${unreadText(doc)}에 적힌 값은 표에 없어요.`
                    : `문서는 ${doc.pages}쪽인데 이 양식은 ${doc.unread_pages![0] - 1}쪽까지만 읽어요. ${unreadText(doc)}에 적힌 값은 표에 없어요.`
                }
              />
            )}
          </VStack>
        </LayoutHeader>
      }
      start={
        <LayoutPanel width={250} hasDivider padding={2} label="문서 목록">
          <List header={<Text type="label">문서 {docs.length}건</Text>}>
            {docs.map((d, i) => (
              <ListItem
                key={d.json_path}
                label={d.source.join(", ")}
                description={reviewCount(d) ? `확인 필요 ${reviewCount(d)}칸` : admin && canRegister(d) ? "확인 완료 · 양식 등록 가능" : "확인 완료"}
                isSelected={i === current}
                onClick={() => open(i)}
              />
            ))}
          </List>
          {store.failed.length > 0 && (
            <List header={<Text type="label">읽지 못한 문서 {store.failed.length}건</Text>}>
              {store.failed.map((f, i) => (
                <ListItem key={`${f.name}-${i}`} label={f.name} description={<Text type="supporting">{f.reason}</Text>} />
              ))}
            </List>
          )}
        </LayoutPanel>
      }
      content={
        <LayoutContent padding={3} label="문서 쪽 이미지">
          <VStack gap={2}>
            <HStack hAlign="between" vAlign="center" gap={2} wrap="wrap" className="docbar">
              <FormBar key={doc.json_path + doc.doc_name} doc={doc} onChange={(form) => store.reread(doc, form)} />
              {doc.pages > 1 && (
                <HStack gap={1} vAlign="center">
                  <Text color="secondary">
                    {page}쪽 / 전체 {doc.pages}쪽
                  </Text>
                  <Button label="이전 쪽" size="sm" isDisabled={page <= 1} onClick={() => setPage(page - 1)} />
                  <Button label="다음 쪽" size="sm" isDisabled={page >= doc.pages} onClick={() => setPage(page + 1)} />
                </HStack>
              )}
            </HStack>
            {img ? (
              <PageView doc={doc} img={img} page={page} selected={selected} onSelect={(i) => select(doc, i)} />
            ) : (
              <Text color="secondary">
                {Array.isArray(images) ? "쪽 이미지를 보여 줄 수 없어요. 원본 문서를 보며 오른쪽 표에서 확인하세요." : "쪽 이미지를 불러오는 중이에요…"}
              </Text>
            )}
          </VStack>
        </LayoutContent>
      }
      end={
        <LayoutPanel className="tabular-nums" width={430} hasDivider padding={0} isScrollable={false} label="인식된 정보">
          <Layout
            header={
              <LayoutHeader hasDivider padding={0}>
                {now && (
                  <div className="now">
                    <FieldCard
                      key={`${doc.json_path}|${now.key}`}
                      f={now}
                      img={Array.isArray(images) ? images[(now.page ?? 1) - 1] : undefined}
                      tooSoon={tooSoon}
                      onDecided={(next) => moveOn(store.setField(doc.json_path, next), selected)}
                    />
                  </div>
                )}
                <div className="filter">
                <SegmentedControl label="칸 거르기" value={show} onChange={setShow} layout="fill">
                  <SegmentedControlItem value="all" label={`전체 ${doc.fields.length}`} />
                  <SegmentedControlItem value="review" label={`확인 필요 ${need}`} />
                  <SegmentedControlItem value="done" label={`확정 ${doc.fields.length - need}`} />
                </SegmentedControl>
                </div>
              </LayoutHeader>
            }
            content={
              <LayoutContent padding={0}>
                {rereading ? (
                  <Banner status="info" icon={<Spinner />} title={store.ahead ? "차례를 기다리는 중이에요" : "고른 양식으로 다시 읽는 중이에요"} description={store.progress || "잠시만 기다려 주세요"} />
                ) : (
                <>
                {leftover && need > 0 && <Banner status="warning" title={`직접 확인할 칸 ${need}개가 남았어요`} description="값이 비었거나, 형식이 맞지 않거나, 이름·주소를 다시 봐야 해서 한 번에 확정하지 않았어요." />}
                <List density="compact" hasDividers className="cells">
                  {rows.map(([f, i]) => (
                    <ListItem key={f.key} isSelected={i === selected} onClick={() => select(doc, i)} label={<span className="cell"><span>{f.label} </span><span>{f.value || "(빈 값)"}</span></span>} endContent={<FieldStatus f={f} />} />
                  ))}
                </List>
                </>
                )}
              </LayoutContent>
            }
            footer={
              <LayoutFooter hasDivider padding={3}>
                <HStack hAlign="between" vAlign="center">
                  <Text color="secondary">{need ? `확인 필요 ${need}칸 남음${askForm ? " · 위에서 양식이 맞는지 먼저 고르세요" : ""}` : "확인 필요 항목 없음"}</Text>
                  <Button label="전체 확정" isDisabled={!need || rereading || askForm} onClick={confirmAll} />
                </HStack>
              </LayoutFooter>
            }
          />
        </LayoutPanel>
      }
    />
  );
}
