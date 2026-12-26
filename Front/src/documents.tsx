import { useEffect, useRef, useState, type DragEvent, type MouseEvent, type PointerEvent } from "react";
import { flushSync } from "react-dom";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Button as AstryxButton } from "@astryxdesign/core/Button";
import { Dialog } from "@astryxdesign/core/Dialog";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { IconButton } from "@astryxdesign/core/IconButton";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, report, upload, type Template } from "./api";
import { Badge, Button, Icon } from "./ui";
import { clampZoom, dragZoom, fitZoom, MAX, MIN, STEP } from "./zoom";

// 문단 글자에서 빈칸 {{…}}만 파랗게
function Paragraph({ text }: { text: string }) {
  const parts = text.split(/(\{\{[^}]*\}\})/);
  return <p className="managed-copy">{parts.map((p, i) => (/^\{\{/.test(p) ? <b key={i}>{p}</b> : p))}</p>;
}

// 종이 크기: 직접 바꾸기 전에는 가운데 칸의 폭을 따라간다
function useZoom() {
  const canvas = useRef<HTMLDivElement>(null);
  const drag = useRef<{ y: number; zoom: number } | null>(null);
  const [fit, setFit] = useState(100);
  const [chosen, setChosen] = useState<number | null>(null);
  const zoom = chosen ?? fit;

  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setFit(fitZoom(entry.contentRect.width))); // 안쪽 여백을 뺀 폭
    watch.observe(canvas.current!);
    return () => watch.disconnect();
  }, []);

  // 크기가 바뀌어도 보던 줄과 가로 가운데가 그대로 있게 스크롤을 맞춘다
  const zoomTo = (next: number) => {
    const el = canvas.current!;
    const top = el.scrollTop / zoom;
    const middle = (el.scrollLeft + el.clientWidth / 2) / el.scrollWidth;
    flushSync(() => setChosen(next));
    el.scrollTop = top * next;
    el.scrollLeft = middle * el.scrollWidth - el.clientWidth / 2;
  };

  const stop = () => {
    drag.current = null;
  };
  const wheelDrag = {
    onMouseDown: (e: MouseEvent) => e.button === 1 && e.preventDefault(), // 브라우저의 자동 스크롤을 막는다
    onPointerDown: (e: PointerEvent) => {
      if (e.button !== 1) return;
      drag.current = { y: e.clientY, zoom };
      canvas.current!.setPointerCapture(e.pointerId); // 종이 밖으로 끌어도 이어진다
    },
    onPointerMove: (e: PointerEvent) => {
      if (!drag.current) return;
      const next = dragZoom(drag.current.zoom, drag.current.y, e.clientY);
      if (next !== zoom) zoomTo(next);
    },
    onPointerUp: stop,
    onLostPointerCapture: stop,
  };
  return { canvas, zoom, zoomTo, wheelDrag };
}

export function DocumentManager({ templates, refresh }: { templates: Template[]; refresh: () => Promise<Template[]> }) {
  const [selectedId, setSelectedId] = useState("");
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [justAdded, setJustAdded] = useState("");
  const { canvas, zoom, zoomTo, wheelDrag } = useZoom();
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
    addFiles(Array.from(event.dataTransfer.files));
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
    <main className="document-manager" onDragOver={(event) => event.preventDefault()} onDrop={handleDrop}>
      <div className="manager-toolbar">
        <div>
          <h1>문서 관리</h1>
          <p>워드 양식(.docx)을 모아 두는 곳이에요. 문서 만들기는 준비 중이에요.</p>
        </div>
        <div>
          <Button onClick={() => (current ? setDeleting(true) : report("지울 양식을 고르세요"))} danger>
            <Icon name="trash" size={15} /> 선택 양식 삭제
          </Button>
          <Button primary onClick={() => setAdding(true)}>
            <Icon name="plus" size={15} /> 문서 양식 추가
          </Button>
        </div>
      </div>
      <div className="manager-shell">
        <aside className="manager-rail">
          <div className="rail-icon active">
            <Icon name="file" size={20} />
          </div>
          <div className="rail-icon">
            <Icon name="settings" size={20} />
          </div>
        </aside>
        <aside className="template-explorer">
          <div className="explorer-title">
            <span>문서 양식</span>
            <Badge type="info">{templates.length}개</Badge>
          </div>
          <div className="folder-row">
            <span>⌄</span>
            <Icon name="folder" size={14} />
            <b>BRIDGEDOCS 양식</b>
          </div>
          <div className="explorer-files">
            {templates.map((t) => (
              <button key={t.id} className={current?.id === t.id ? "active" : ""} onClick={() => setSelectedId(t.id)}>
                <Icon name="file" size={15} />
                <span>
                  {t.name}
                  {justAdded === t.id && " · 방금 추가"}
                </span>
              </button>
            ))}
          </div>
          <div className="explorer-help">
            <Icon name="info" size={14} />
            DOCX 파일의 {"{{빈칸}}"}을 자동으로 찾아요.
          </div>
        </aside>
        <section className="template-editor">
          <div className="editor-tabs">
            <div className="active">
              <Icon name="file" size={14} />
              {current?.name ?? "양식이 없어요"}
            </div>
          </div>
          <div className="editor-breadcrumb">
            <p>
              문서 양식 <span>›</span> {current?.name}
            </p>
            <IconButton label="종이 작게" size="sm" variant="ghost" icon={<b>−</b>} isDisabled={zoom <= MIN} onClick={() => zoomTo(clampZoom(zoom - STEP))} />
            <output aria-label="종이 크기">{zoom}%</output>
            <IconButton label="종이 크게" size="sm" variant="ghost" icon={<b>+</b>} isDisabled={zoom >= MAX} onClick={() => zoomTo(clampZoom(zoom + STEP))} />
          </div>
          <div className="template-canvas" ref={canvas} {...wheelDrag}>
            <div className="managed-paper" style={{ zoom: zoom / 100 }}>
              <div className="doc-watermark">B</div>
              {!current && <p className="managed-copy">[문서 양식 추가]로 워드 양식(.docx)을 넣어 주세요.</p>}
              {current && !current.ok && <p className="managed-copy">이 워드 파일을 읽을 수 없어요.</p>}
              {current?.paragraphs.map((text, i) => <Paragraph key={i} text={text} />)}
            </div>
          </div>
        </section>
        <aside className="template-inspector">
          <h3>양식 정보</h3>
          <div className="inspector-file">
            <Icon name="file" size={27} />
            <p>
              <b>{current?.name ?? "—"}</b>
              <span>워드 양식 · 빈칸 {current?.slots.length ?? 0}개</span>
            </p>
          </div>
          <dl>
            <div>
              <dt>상태</dt>
              <dd>
                <Badge type={current?.ok ? "ok" : "warn"}>{!current ? "없음" : current.ok ? "사용 가능" : "읽을 수 없음"}</Badge>
              </dd>
            </div>
            <div>
              <dt>최근 수정</dt>
              <dd>{current ? new Date(current.modified * 1000).toLocaleDateString("ko-KR") : "—"}</dd>
            </div>
            <div>
              <dt>파일 형식</dt>
              <dd>Word 문서 (.docx)</dd>
            </div>
          </dl>
          <h3>인식된 빈칸</h3>
          <div className="placeholder-list">
            {current?.slots.map((item, index) => (
              <div key={index}>
                <span>{index + 1}</span>
                <b>{item || "(이름 없는 빈칸)"}</b>
              </div>
            ))}
          </div>
        </aside>
      </div>
      <Dialog isOpen={adding} onOpenChange={setAdding} width={520} padding={4}>
        <VStack gap={4}>
          <VStack gap={1}>
            <Heading level={3}>문서 양식 추가</Heading>
            <Text color="secondary">문서 만들기가 준비되면 이 양식을 쓸 수 있어요. 빈칸은 {"{{이름}}"}처럼 적어 주세요.</Text>
          </VStack>
          <FileInput label="워드 양식 파일" isLabelHidden mode="dropzone" isMultiple accept=".docx" value={null} placeholder="워드 양식(.docx)을 끌어다 놓거나 눌러서 고르세요" onChange={(files) => files && addFiles([files].flat())} />
          <HStack hAlign="end">
            <AstryxButton label="닫기" onClick={() => setAdding(false)} />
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
    </main>
  );
}
