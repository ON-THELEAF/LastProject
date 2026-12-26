import { useEffect, useRef, useState } from "react";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { Dialog, DialogHeader } from "@astryxdesign/core/Dialog";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutFooter } from "@astryxdesign/core/Layout";
import { Selector } from "@astryxdesign/core/Selector";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call, report, type Doc, type PageImage } from "./api";
import { saveFile } from "./saveFile";

export type Mask = { rrn: boolean; phone: boolean; account: boolean };
export const DEFAULT_MASK: Mask = { rrn: true, phone: false, account: false }; // 화면을 열 때마다 이 값으로 시작한다(기억하지 않음)
const KINDS: [keyof Mask, string][] = [
  ["rrn", "주민·외국인등록번호"],
  ["phone", "전화번호"],
  ["account", "계좌번호"],
];

export function MaskOptions({ mask, onChange, isDisabled }: { mask: Mask; onChange: (m: Mask) => void; isDisabled: boolean }) {
  return (
    <VStack gap={1}>
      <HStack gap={4} vAlign="center" wrap="wrap" role="group" aria-label="개인정보 가리기">
        <Text weight="semibold">개인정보 가리기</Text>
        {KINDS.map(([key, label]) => (
          <CheckboxInput key={key} label={label} value={mask[key]} isDisabled={isDisabled} onChange={(on) => onChange({ ...mask, [key]: on })} />
        ))}
      </HStack>
      <Text color="secondary">전화번호와 계좌번호는 모양으로 찾아요. 못 찾아서 남는 번호가 있을 수 있어요.</Text>
    </VStack>
  );
}

type Copy = { name: string; pdf: string; count: number; pages: PageImage[] };

// 가린 사본(PDF) 만들기: 만들기 → 저장할 PDF를 쪽마다 보기 → 저장(SPEC-019, 결정 95)
export function MaskedCopy({ docs, onClose }: { docs: Doc[]; onClose: () => void }) {
  const [path, setPath] = useState(docs[0].json_path);
  const [mask, setMask] = useState(DEFAULT_MASK);
  const [copy, setCopy] = useState<Copy | null>(null);
  const [busy, setBusy] = useState<"" | "make" | "save">("");
  const [result, setResult] = useState<{ ok: boolean; title: string; text: string } | null>(null);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  // 문서나 가릴 것을 바꾸면 만들어 둔 사본은 버린다
  const reset = () => {
    setCopy(null);
    setResult(null);
  };
  const run = async (kind: "make" | "save", title: string, work: () => Promise<void>) => {
    setBusy(kind);
    setResult(null);
    try {
      await work();
    } catch (err) {
      if (!here.current && kind === "save") report(err); // 저장하는 동안 창을 닫았다
      setResult({ ok: false, title, text: err instanceof Error ? err.message : String(err) });
    } finally {
      setBusy("");
    }
  };
  const make = () => {
    setCopy(null);
    return run("make", "사본을 만들지 못했어요", async () => setCopy(await call<Copy>("masked_copy", { doc: docs.find((d) => d.json_path === path), mask })));
  };
  const save = ({ pdf, name }: Copy) =>
    run("save", "저장하지 못했어요", async () => {
      const file = new Blob([Uint8Array.from(atob(pdf), (c) => c.charCodeAt(0))], { type: "application/pdf" });
      const saved = await saveFile(file, name, () => {
        if (!here.current) throw new Error("사본 창을 닫아 저장하지 않았어요");
      });
      if (saved) setResult(saved.downloaded ? { ok: true, title: "다운로드를 시작했어요", text: `${saved.name} — 다운로드 폴더를 확인하세요` } : { ok: true, title: "저장했어요", text: saved.name });
    });
  return (
    <Dialog isOpen onOpenChange={(open) => !open && onClose()} variant="fullscreen" purpose="form">
      <Layout
        header={<DialogHeader title="가린 사본 만들기" subtitle="번호를 까맣게 칠한 PDF를 새로 만들어요. 원본은 그대로예요." onOpenChange={onClose} />}
        content={
          <LayoutContent padding={4}>
            <VStack gap={3}>
              <HStack gap={4} vAlign="end" wrap="wrap">
                <Selector
                  label="문서"
                  options={docs.map((d) => ({ value: d.json_path, label: d.source.join(", ") }))}
                  value={path}
                  isDisabled={!!busy}
                  onChange={(v) => {
                    reset();
                    setPath(v!);
                  }}
                />
                <MaskOptions
                  mask={mask}
                  isDisabled={!!busy}
                  onChange={(m) => {
                    reset();
                    setMask(m);
                  }}
                />
              </HStack>
              <Banner status="warning" title="사본을 직접 확인하세요. 못 읽은 번호는 칠해지지 않아요." description="이름과 주소는 가리지 않아요." />
              {result && <Banner status={result.ok ? "success" : "error"} title={result.title} description={result.text} />}
              {copy && !copy.count && <Banner status="error" title="가릴 곳을 찾지 못했어요" description="칠한 곳이 하나도 없어요. 번호가 그대로 보이는지 쪽마다 확인하세요." />}
              {copy && (
                <Text weight="semibold">
                  저장될 사본 {copy.pages.length}쪽 · 칠한 곳 {copy.count}곳
                </Text>
              )}
              {copy?.pages.map((img, i) => (
                <img key={i} className="copy-page" src={`data:image/jpeg;base64,${img.src}`} alt={`가린 사본 ${i + 1}쪽`} />
              ))}
            </VStack>
          </LayoutContent>
        }
        footer={
          <LayoutFooter hasDivider>
            <HStack gap={2} hAlign="end" vAlign="center">
              {!Object.values(mask).some(Boolean) && <Text color="secondary">가릴 것을 하나 이상 고르세요</Text>}
              <Button
                label={copy ? "다시 만들기" : "사본 만들기"}
                variant={copy ? "secondary" : "primary"}
                isLoading={busy === "make"}
                isDisabled={!!busy || !Object.values(mask).some(Boolean)}
                onClick={make}
              />
              {copy && <Button label="PDF로 저장" variant="primary" isLoading={busy === "save"} isDisabled={!!busy} onClick={() => save(copy)} />}
            </HStack>
          </LayoutFooter>
        }
      />
    </Dialog>
  );
}
