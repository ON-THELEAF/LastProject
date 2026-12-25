import { useEffect, useRef, useState } from "react";
import { Badge } from "@astryxdesign/core/Badge";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { Card } from "@astryxdesign/core/Card";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutFooter, LayoutHeader, LayoutPanel } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { VStack } from "@astryxdesign/core/VStack";
import { call, reasonText, report, reviewCount, STATUS_LABEL, type Doc, type Field, type PageImage } from "./api";
import type { ReaderStore } from "./store";
import type { Go } from "./ui";

const isReview = (f: Field) => f.status === "review";
const pct = (v: number, of: number) => `${(v / of) * 100}%`;
const src = (img: PageImage) => `data:image/jpeg;base64,${img.src}`;

// from 다음부터 한 바퀴 돌며 찾은 확인 필요 칸(없으면 -1)
const nextReview = (fields: Field[], from: number) => {
  const order = fields.map((_, k) => (from + 1 + k) % fields.length);
  return order.find((i) => isReview(fields[i])) ?? -1;
};
const firstOf = (d?: Doc) => (d ? Math.max(0, nextReview(d.fields, -1)) : 0);

const Badges = ({ f }: { f: Field }) => (
  <HStack gap={1}>
    <Badge variant={f.source_of_box === "AI" ? "purple" : "blue"} label={`위치 출처 ${f.source_of_box}`} />
    <Badge variant={isReview(f) ? "error" : f.status === "auto" ? "neutral" : "success"} label={STATUS_LABEL[f.status]} />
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
function Crop({ f, img }: { f: Field; img?: PageImage }) {
  const b = f.line_box;
  if (!b || !img) return null;
  const pad = 20;
  const w = b[2] - b[0] + pad * 2;
  const h = b[3] - b[1] + pad * 2;
  return (
    <div className="crop" style={{ aspectRatio: `${w} / ${h}` }}>
      <img src={src(img)} alt={`문서에 적힌 ${f.label}`} style={{ width: pct(img.w, w), left: pct(pad - b[0], w), top: pct(pad - b[1], h) }} />
      <i className={isReview(f) ? "" : "ok"} style={{ left: pct(pad, w), top: pct(pad, h), width: pct(w - pad * 2, w), height: pct(h - pad * 2, h) }} />
    </div>
  );
}

function FieldCard({ f, img, onDecided }: { f: Field; img?: PageImage; onDecided: (f: Field) => void }) {
  const [edit, setEdit] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const decide = async (value: string, status: "confirmed" | "edited") => {
    setBusy(true);
    try {
      onDecided(await call<Field>("decide", { field: f, value, status }));
    } catch (err) {
      report(err);
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    if (busy || edit === null) return;
    if (edit === f.value) return setEdit(null); // 고치지 않고 닫으면 상태를 그대로 둔다(SPEC-005)
    const r = await call<{ value: string | null; error: string }>("parse_value", { kind: f.kind, value: edit }).catch((err) => ({ value: null, error: String(err) }));
    if (r.value === null) return setError(r.error);
    setEdit(null);
    await decide(r.value, r.value === (f.read_value ?? f.value) ? "confirmed" : "edited");
  };
  return (
    <Card padding={3} variant={isReview(f) ? "red" : "yellow"}>
      <VStack gap={2}>
        <HStack hAlign="between" vAlign="center">
          <Text type="label">{f.label}</Text>
          <Badges f={f} />
        </HStack>
        <Crop f={f} img={img} />
        <Text type="large" weight="semibold">
          {f.value || "(빈 값)"}
        </Text>
        {isReview(f) && <Text>확인 사유: {reasonText(f)}</Text>}
        {f.read_value !== undefined && f.read_value !== f.value && <Text>처음 읽은 값: {f.read_value || "(빈 값)"}</Text>}
        {edit === null ? (
          <HStack gap={2}>
            {isReview(f) && <Button label="승인" variant="primary" isDisabled={busy} onClick={() => decide(f.value, "confirmed")} />}
            <Button
              label="수정"
              isDisabled={busy}
              onClick={() => {
                setError("");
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
              status={error ? { type: "error", message: error } : undefined}
              statusVariant="detached"
            />
            <HStack gap={2}>
              <Button label="고친 값 저장" variant="primary" onClick={save} />
              <Button label="닫기" onClick={() => setEdit(null)} />
            </HStack>
          </VStack>
        )}
      </VStack>
    </Card>
  );
}

export function Verify({ go, store }: { go: Go; store: ReaderStore }) {
  const { docs, left } = store;
  const start = Math.max(0, docs.findIndex((d) => reviewCount(d) > 0));
  const [current, setCurrent] = useState(start);
  const [selected, setSelected] = useState(() => firstOf(docs[start]));
  const [page, setPage] = useState(() => docs[start]?.fields[firstOf(docs[start])]?.page ?? 1);
  const [show, setShow] = useState("all");
  const doc = docs[current];
  const images = doc && store.images[doc.json_path];

  useEffect(() => {
    if (doc) store.loadImages(doc);
  }, [doc?.json_path]);

  if (!doc)
    return <EmptyState title="확인할 문서가 없어요" description="문서를 먼저 읽고 칸을 고르세요." actions={<Button label="문서 읽기로 가기" variant="primary" onClick={() => go("reader")} />} />;

  const select = (d: Doc, i: number) => {
    setSelected(i);
    setPage(d.fields[i]?.page ?? 1);
  };
  const open = (i: number) => {
    setCurrent(i);
    select(docs[i], firstOf(docs[i]));
  };
  // 다음 확인 필요 칸, 없으면 다음 문서, 그것도 없으면 그대로(SPEC-002)
  const moveOn = (d: Doc, from: number) => {
    const n = nextReview(d.fields, from);
    if (n >= 0) return select(d, n);
    const order = docs.map((_, k) => (current + 1 + k) % docs.length);
    const other = order.find((i) => i !== current && reviewCount(docs[i]) > 0);
    if (other !== undefined) open(other);
  };
  const confirmAll = () =>
    call<Doc>("decide_all", { doc })
      .then(store.setDoc)
      .catch(report);

  const need = reviewCount(doc);
  const rows = doc.fields.map((f, i) => [f, i] as const).filter(([f]) => show === "all" || isReview(f) === (show === "review"));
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
              <Button label="내보내기" variant="primary" onClick={() => go("export")} />
            </HStack>
            {!left && <Banner status="success" title="확인할 칸이 모두 끝났어요" description="내보내기를 눌러 엑셀로 저장하세요." />}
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
                description={reviewCount(d) ? `확인 필요 ${reviewCount(d)}칸` : "확인 완료"}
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
            <HStack hAlign="between" vAlign="center">
              <Text color="secondary">
                {doc.doc_name} · {page}쪽 / 전체 {doc.pages}쪽
              </Text>
              {doc.pages > 1 && (
                <HStack gap={1}>
                  <Button label="이전 쪽" size="sm" isDisabled={page <= 1} onClick={() => setPage(page - 1)} />
                  <Button label="다음 쪽" size="sm" isDisabled={page >= doc.pages} onClick={() => setPage(page + 1)} />
                </HStack>
              )}
            </HStack>
            {img ? (
              <PageView doc={doc} img={img} page={page} selected={selected} onSelect={setSelected} />
            ) : (
              <Text color="secondary">
                {Array.isArray(images) ? "쪽 이미지를 보여 줄 수 없어요. 원본 문서를 보며 오른쪽 표에서 확인하세요." : "쪽 이미지를 불러오는 중이에요…"}
              </Text>
            )}
          </VStack>
        </LayoutContent>
      }
      end={
        <LayoutPanel width={430} hasDivider padding={0} isScrollable={false} label="인식된 정보">
          <Layout
            header={
              <LayoutHeader hasDivider padding={3}>
                <SegmentedControl label="칸 거르기" value={show} onChange={setShow} layout="fill">
                  <SegmentedControlItem value="all" label={`전체 ${doc.fields.length}`} />
                  <SegmentedControlItem value="review" label={`확인 필요 ${need}`} />
                  <SegmentedControlItem value="done" label={`확정 ${doc.fields.length - need}`} />
                </SegmentedControl>
              </LayoutHeader>
            }
            content={
              <LayoutContent padding={2}>
                <List density="compact">
                  {rows.map(([f, i]) =>
                    i === selected ? (
                      <li key={f.key}>
                        <FieldCard
                          key={`${doc.json_path}|${f.key}`}
                          f={f}
                          img={Array.isArray(images) ? images[(f.page ?? 1) - 1] : undefined}
                          onDecided={(next) => moveOn(store.setField(doc.json_path, next), i)}
                        />
                      </li>
                    ) : (
                      <ListItem key={f.key} onClick={() => select(doc, i)} label={f.label} description={f.value || "(빈 값)"} endContent={<Badges f={f} />} />
                    ),
                  )}
                </List>
              </LayoutContent>
            }
            footer={
              <LayoutFooter hasDivider padding={3}>
                <HStack hAlign="between" vAlign="center">
                  <Text color="secondary">{need ? `확인 필요 ${need}칸 남음` : "확인 필요 항목 없음"}</Text>
                  <Button label="전체 확정" isDisabled={!need} onClick={confirmAll} />
                </HStack>
              </LayoutFooter>
            }
          />
        </LayoutPanel>
      }
    />
  );
}
