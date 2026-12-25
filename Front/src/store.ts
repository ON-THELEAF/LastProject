import { useEffect, useRef, useState } from "react";
import { call, DOCX_REJECT, READ_EXT, report, reviewCount, upload, type Doc, type Field, type PageImage } from "./api";

type Waiting = { name: string; path: string; reading: boolean };
type Failed = { name: string; reason: string };
type ReaderEvent =
  | { type: "progress"; text: string }
  | { type: "done"; doc: Doc }
  | { type: "failed"; name: string; reason: string }
  | { type: "finished"; ok: number; fail: number };

const baseName = (name: string) => name.replace(/\.[^.]+$/, "").replace(/_p\d+$/, "");

// 읽기·칸 고르기·확인·내보내기가 같은 문서를 본다(화면을 옮겨도 남게 App이 들고 있음).
export function useReaderStore() {
  const [waiting, setWaiting] = useState<Waiting[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [picked, setPicked] = useState<string[]>([]); // 칸을 고른 문서(json_path)
  const [failed, setFailed] = useState<Failed[]>([]);
  const [jobs, setJobs] = useState(0);
  const [progress, setProgress] = useState("");
  const [images, setImages] = useState<Record<string, PageImage[] | "loading">>({});
  const since = useRef(0);
  const starting = useRef(false);
  const latest = useRef<Doc[]>([]); // 연달아 눌러도 앞의 판정을 덮어쓰지 않게 늘 최신 문서에서 고친다
  const saving = useRef<Promise<unknown>>(Promise.resolve()); // 저장은 누른 순서대로

  const update = (next: Doc[]) => {
    latest.current = next;
    setDocs(next);
  };

  useEffect(() => {
    if (!jobs) return;
    let stop = false;
    let timer = 0;
    // 앞 요청이 끝난 뒤에 다음을 부른다(모델을 불러오느라 늦어져도 같은 소식을 두 번 받지 않게)
    const poll = async () => {
      try {
        const res = await call<{ events: ReaderEvent[]; next: number }>("read_events", { since: since.current });
        if (stop) return;
        since.current = res.next;
        res.events.forEach(apply);
      } catch (err) {
        if (!stop) setProgress(err instanceof Error ? err.message : String(err));
      }
      if (!stop) timer = window.setTimeout(poll, 800);
    };
    poll();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [jobs]);


  function apply(e: ReaderEvent) {
    if (e.type === "progress") setProgress(e.text);
    if (e.type === "done") {
      update([...latest.current, e.doc]);
      setWaiting((w) => w.filter((x) => !e.doc.files.includes(x.path))); // 이름이 같은 다른 파일은 남긴다
    }
    if (e.type === "failed") {
      setFailed((f) => [...f, { name: e.name, reason: e.reason }]);
      setWaiting((w) => w.filter((x) => !x.reading || (x.name !== e.name && baseName(x.name) !== baseName(e.name))));
    }
    if (e.type === "finished") setJobs((n) => n - 1);
  }

  // 모든 작업이 끝나면(취소 포함) 남은 파일은 다시 '읽기 대기'
  useEffect(() => {
    if (jobs) return;
    setProgress("");
    setWaiting((w) => w.map((x) => ({ ...x, reading: false })));
  }, [jobs]);

  const addFiles = async (files: File[]) => {
    const ok = files.filter((f) => READ_EXT.test(f.name));
    const bad = files.filter((f) => !ok.includes(f));
    setFailed((x) => [
      ...x,
      ...bad.map((f) => ({ name: f.name, reason: /\.docx$/i.test(f.name) ? DOCX_REJECT : "지원하지 않는 파일이에요(PDF·PNG·JPG만 읽어요)" })),
    ]);
    if (!ok.length) return;
    try {
      const up = await upload(ok);
      setWaiting((w) => [...w, ...up.map((u) => ({ ...u, reading: false }))]);
    } catch (err) {
      report(err);
    }
  };

  const start = async () => {
    const todo = waiting.filter((w) => !w.reading);
    if (!todo.length || starting.current) return;
    starting.current = true; // 빠르게 두 번 눌러도 한 번만 시작한다
    try {
      // 새로 고친 뒤라면 예전 소식은 건너뛴다
      if (!jobs) since.current = (await call<{ next: number }>("read_events", { since: Number.MAX_SAFE_INTEGER })).next;
      await call("read_start", { files: todo.map((w) => w.path) });
      setWaiting((w) => w.map((x) => (todo.some((t) => t.path === x.path) ? { ...x, reading: true } : x)));
      setJobs((n) => n + 1);
    } catch (err) {
      report(err);
    } finally {
      starting.current = false;
    }
  };

  const loadImages = async (doc: Doc) => {
    if (images[doc.json_path]) return;
    setImages((m) => ({ ...m, [doc.json_path]: "loading" }));
    const pages = await call<PageImage[]>("page_images", { doc }).catch(() => []);
    setImages((m) => ({ ...m, [doc.json_path]: pages }));
  };

  // 문서를 고치고 결과 JSON에도 저장한다. 고친 문서를 돌려준다.
  const change = (json_path: string, fn: (d: Doc) => Doc) => {
    const next = fn(latest.current.find((d) => d.json_path === json_path)!);
    update(latest.current.map((d) => (d.json_path === json_path ? next : d)));
    saving.current = saving.current.then(() => call("save_doc", { doc: next })).catch(report);
    return next;
  };
  const setField = (json_path: string, field: Field) =>
    change(json_path, (d) => ({ ...d, fields: d.fields.map((f) => (f.key === field.key ? field : f)) }));

  // 고른 칸만 남긴다(FEAT-025). keep: json_path → 남길 칸 key
  const pick = (keep: Record<string, string[]>) => {
    for (const [path, keys] of Object.entries(keep)) change(path, (d) => ({ ...d, fields: d.fields.filter((f) => keys.includes(f.key)) }));
    setPicked((p) => [...p, ...Object.keys(keep)]);
  };

  const ready = docs.filter((d) => picked.includes(d.json_path));
  return {
    waiting,
    failed,
    reading: jobs > 0,
    progress,
    images,
    docs: ready, // 칸을 고른 문서: 확인·내보내기가 쓴다
    toPick: docs.filter((d) => !picked.includes(d.json_path)),
    left: ready.reduce((n, d) => n + reviewCount(d), 0),
    addFiles,
    removeWaiting: (path: string) => setWaiting((w) => w.filter((x) => x.path !== path || x.reading)),
    start,
    cancel: () => call("cancel_all").catch(report),
    loadImages,
    setField,
    setDoc: (doc: Doc) => change(doc.json_path, () => doc),
    pick,
  };
}
export type ReaderStore = ReturnType<typeof useReaderStore>;
