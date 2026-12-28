import { useEffect, useRef, useState, type DragEvent } from "react";
import { flushSync } from "react-dom";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Button } from "@astryxdesign/core/Button";
import { Dialog } from "@astryxdesign/core/Dialog";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { IconButton } from "@astryxdesign/core/IconButton";
import { Layout, LayoutContent, LayoutHeader, LayoutPanel } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { MetadataList, MetadataListItem } from "@astryxdesign/core/MetadataList";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, report, upload, type Template } from "./api";
import { Status } from "./ui";
import { clampZoom, fitScale, MAX, MIN, paperScale, STEP } from "./zoom";

// 문단 글자에서 빈칸 {{…}}만 파랗게
function Paragraph({ text }: { text: string }) {
  const parts = text.split(/(\{\{[^}]*\}\})/);
  return <p>{parts.map((p, i) => (/^\{\{/.test(p) ? <b key={i}>{p}</b> : p))}</p>;
}

// 종이 크기: 100% = 가운데 칸의 폭에 맞춘 크기. 칸의 폭이 바뀌면 같은 비율로 따라간다
function useZoom() {
  const canvas = useRef<HTMLDivElement>(null);
  const [fit, setFit] = useState(1);
  const [zoom, setZoom] = useState(100);

  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setFit(fitScale(entry.contentRect.width))); // 안쪽 여백을 뺀 폭
    watch.observe(canvas.current!);
    return () => watch.disconnect();
  }, []);

  // 크기가 바뀌어도 보던 줄과 가로 가운데가 그대로 있게 스크롤을 맞춘다
  const zoomTo = (next: number) => {
    const el = canvas.current!;
    const top = el.scrollTop / zoom;
    const middle = (el.scrollLeft + el.clientWidth / 2) / el.scrollWidth;
    flushSync(() => setZoom(next));
    el.scrollTop = top * next;
    el.scrollLeft = middle * el.scrollWidth - el.clientWidth / 2;
  };

  return { canvas, zoom, scale: paperScale(fit, zoom), zoomTo };
}

export function DocumentManager({ admin, templates, refresh }: { admin: boolean; templates: Template[]; refresh: () => Promise<Template[]> }) {
  const [selectedId, setSelectedId] = useState("");
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [justAdded, setJustAdded] = useState("");
  const { canvas, zoom, scale, zoomTo } = useZoom();
  const current = templates.find((t) => t.id === selectedId) ?? templates[0];

  const addFiles = async (files: File[]) => {
    const docx = files.filter((f) => /\.docx$/i.test(f.name));
    if (!docx.length) return report("워드 양식(.docx) 파일을 고르세요");
    try {
      let last = "";
      for (const up of await upload(docx)) last = (await call<{ id: string }>("add_template", { path: up.path })).id;
      await refresh();
      setSelectedId(last);
      setJustAdded(last);
      setAdding(false);
    } catch (err) {
      report(err);
    }
  };

  const handleDrop = (event: DragEvent) => {
    event.preventDefault();
    if (admin) addFiles(Array.from(event.dataTransfer.files));
  };

  const deleteTemplate = async () => {
    if (!current) return;
    try {
      await call("remove_template", { id: current.id });
      await refresh();
      setSelectedId("");
    } catch (err) {
      report(err);
    }
    setDeleting(false);
  };

  return (
    <div style={{ height: "100%" }} onDragOver={(event) => event.preventDefault()} onDrop={handleDrop}>
      <Layout
        header={
          <LayoutHeader hasDivider padding={3}>
            <HStack hAlign="between" vAlign="center" gap={3}>
              <VStack gap={0.5}>
                <Heading level={2}>워드 양식</Heading>
                <Text color="secondary">워드 양식(.docx)을 모아 두는 곳이에요. 문서 만들기는 준비 중이에요.</Text>
              </VStack>
              {admin && (
                <HStack gap={2}>
                  <Button label="선택 양식 삭제" onClick={() => (current ? setDeleting(true) : report("지울 양식을 고르세요"))} />
                  <Button label="문서 양식 추가" variant="primary" onClick={() => setAdding(true)} />
                </HStack>
              )}
            </HStack>
          </LayoutHeader>
        }
        start={
          <LayoutPanel width={250} hasDivider padding={2} label="문서 양식 목록">
            <VStack gap={3}>
              <List header={<Text type="label">문서 양식 {templates.length}개</Text>}>
                {templates.map((t) => (
                  <ListItem key={t.id} label={t.name} description={justAdded === t.id ? "방금 추가" : undefined} isSelected={current?.id === t.id} onClick={() => setSelectedId(t.id)} />
                ))}
              </List>
              <Text type="supporting">DOCX 파일의 {"{{빈칸}}"}을 자동으로 찾아요.</Text>
            </VStack>
          </LayoutPanel>
        }
        content={
          <LayoutContent padding={0} isScrollable={false} label="양식 미리 보기">
            <Layout
              header={
                <LayoutHeader hasDivider padding={2}>
                  <HStack hAlign="between" vAlign="center" gap={2}>
                    <Text weight="semibold">{current?.name ?? "양식이 없어요"}</Text>
                    <HStack gap={1} vAlign="center">
                      <IconButton label="종이 작게" size="sm" variant="ghost" icon={<b>−</b>} isDisabled={zoom <= MIN} onClick={() => zoomTo(clampZoom(zoom - STEP))} />
                      <output className="zoom" aria-label="종이 크기">{zoom}%</output>
                      <IconButton label="종이 크게" size="sm" variant="ghost" icon={<b>+</b>} isDisabled={zoom >= MAX} onClick={() => zoomTo(clampZoom(zoom + STEP))} />
                    </HStack>
                  </HStack>
                </LayoutHeader>
              }
              content={
                <LayoutContent padding={0} isScrollable={false}>
                  <div className="paper-view" ref={canvas}>
                    <div className="paper" style={{ zoom: scale }}>
                      {!current && <p>{admin ? "[문서 양식 추가]로 워드 양식(.docx)을 넣어 주세요." : "양식이 없어요"}</p>}
                      {current && !current.ok && <p>이 워드 파일을 읽을 수 없어요.</p>}
                      {current?.paragraphs.map((text, i) => <Paragraph key={i} text={text} />)}
                    </div>
                  </div>
                </LayoutContent>
              }
            />
          </LayoutContent>
        }
        end={
          <LayoutPanel width={260} hasDivider padding={3} label="양식 정보">
            <VStack gap={4}>
              <MetadataList title={<Heading level={3}>양식 정보</Heading>} label={{ width: 72 }}>
                <MetadataListItem label="이름">{current?.name ?? "—"}</MetadataListItem>
                <MetadataListItem label="빈칸">{current?.slots.length ?? 0}개</MetadataListItem>
                <MetadataListItem label="상태">
                  <Status variant={current?.ok ? "success" : "warning"} label={!current ? "없음" : current.ok ? "사용 가능" : "읽을 수 없음"} />
                </MetadataListItem>
                <MetadataListItem label="최근 수정">{current ? new Date(current.modified * 1000).toLocaleDateString("ko-KR") : "—"}</MetadataListItem>
                <MetadataListItem label="파일 형식">Word 문서 (.docx)</MetadataListItem>
              </MetadataList>
              <List density="compact" hasDividers listStyle="decimal" header={<Text type="label">인식된 빈칸</Text>}>
                {current?.slots.map((item, index) => <ListItem key={index} label={item || "(이름 없는 빈칸)"} />)}
              </List>
            </VStack>
          </LayoutPanel>
        }
      />
      <Dialog isOpen={adding} onOpenChange={setAdding} width={520} padding={4}>
        <VStack gap={4}>
          <VStack gap={1}>
            <Heading level={3}>문서 양식 추가</Heading>
            <Text color="secondary">문서 만들기가 준비되면 이 양식을 쓸 수 있어요. 빈칸은 {"{{이름}}"}처럼 적어 주세요.</Text>
          </VStack>
          <FileInput label="워드 양식 파일" isLabelHidden mode="dropzone" isMultiple accept=".docx" value={null} placeholder="워드 양식(.docx)을 끌어다 놓거나 눌러서 고르세요" onChange={(files) => files && addFiles([files].flat())} />
          <HStack hAlign="end">
            <Button label="닫기" onClick={() => setAdding(false)} />
          </HStack>
        </VStack>
      </Dialog>
      <AlertDialog
        isOpen={deleting && !!current}
        onOpenChange={setDeleting}
        title={`'${current?.name}' 양식을 지울까요?`}
        description="되돌릴 수 없어요. 양식 파일이 지워져요."
        actionLabel="양식 삭제"
        cancelLabel="취소"
        onAction={deleteTemplate}
      />
    </div>
  );
}
