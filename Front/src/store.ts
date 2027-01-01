import { useEffect, useMemo, useRef, useState } from "react";
import { call, cancelOnLeave, DOCX_REJECT, MAX_UPLOAD, READ_EXT, report, reviewCount, TOO_BIG, upload, type Doc, type Field, type PageImage } from "./api";

type Waiting = { name: string; path: string; reading: boolean; group: string }; // group: 한 문서로 읽는 묶음의 첫 파일 경로
type Failed = { name: string; reason: string };
type ReaderEvent =
  | { type: "progress"; text: string; ahead?: number } // ahead: 차례를 기다릴 때만, 앞에 남은 문서 수
  | { type: "done"; doc: Doc }
  | { type: "failed"; name: string; reason: string; files: string[] }
  | { type: "skipped"; files: string[] }
  | { type: "finished"; ok: number; fail: number }
  | { type: "dropped" }; // 서버가 되돌린 읽기의 자리. 할 일이 없다

// 읽기·칸 고르기·확인·내보내기가 같은 문서를 본다(화면을 옮겨도 남게 App이 들고 있음).
export function useReaderStore() {
  const [waiting, setWaiting] = useState<Waiting[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [picked, setPicked] = useState<string[]>([]); // 칸을 고른 문서(json_path)
  const [failed, setFailed] = useState<Failed[]>([]);
  const [jobs, setJobs] = useState(0);
  const [progress, setProgress] = useState("");
  const [ahead, setAhead] = useState(0); // 다른 창의 문서를 기다리는 중이면 앞에 남은 수
  const [images, setImages] = useState<Record<string, PageImage[] | "loading">>({});
  const [rereading, setRereading] = useState<string[]>([]); // 양식을 바꿔 다시 읽는 문서(json_path)
  const [queue, setQueue] = useState<string[]>([]); // 읽기를 맡긴 순서(문서의 첫 파일 경로). 끝난 것도 남으므로 아래 order로 걸러 쓴다
  const [unpicked, setUnpicked] = useState<Record<string, string[]>>({}); // 양식마다 지난번에 뺀 칸(FEAT-025)
  const remembered = useRef(unpicked); // 소식을 받는 타이머 안에서도 최신 값을 보게
  const since = useRef(0);
  const starting = useRef(false);
  const latest = useRef<Doc[]>([]); // 연달아 눌러도 앞의 판정을 덮어쓰지 않게 늘 최신 문서에서 고친다
  const saving = useRef<Promise<unknown>>(Promise.resolve()); // 저장은 누른 순서대로
  const unsaved = useRef(new Set<string>()); // 마지막 저장이 실패한 문서(json_path)
  const save = async (doc: Doc) => {
    unsaved.current.add(doc.json_path);
    await call("save_doc", { doc });
    unsaved.current.delete(doc.json_path);
  };
  // 맡긴 저장이 모두 끝나면. 실패한 문서는 지금 값으로 한 번 더 모두 저장해 보고, 그래도 안 된 것이 있으면 첫 문서의 이름과 이유로 실패한다
  const saved = () => {
    const retry = saving.current.then(async () => {
      const bad: string[] = [];
      let reason = "";
      for (const doc of latest.current.filter((d) => unsaved.current.has(d.json_path)))
        await save(doc).catch((err) => {
          bad.push(doc.source.join(", "));
          reason ||= err instanceof Error ? err.message : String(err);
        });
      if (bad.length) throw new Error(`${bad[0]} ${bad.length > 1 ? `외 ${bad.length - 1}건을` : "문서를"} 저장하지 못했어요 — ${reason}`);
    });
    saving.current = retry.catch(() => {}); // 그사이 고친 값의 저장은 이 뒤에 간다: 옛 값이 덮어쓰지 않게
    return retry;
  };

  const update = (next: Doc[]) => {
    latest.current = next;
    setDocs(next);
  };

  const remember = (off: Record<string, string[]>) => {
    remembered.current = { ...remembered.current, ...off };
    setUnpicked(remembered.current);
  };
  useEffect(() => {
    call<Record<string, string[]>>("unpicked").then(remember).catch(report);
  }, []);

  const readEvents = () => call<{ events: ReaderEvent[]; next: number; gone: boolean }>("read_events", { since: since.current });
  useEffect(() => {
    if (!jobs) return;
    let stop = false;
    let timer = 0;
    // 앞 요청이 끝난 뒤에 다음을 부른다(모델을 불러오느라 늦어져도 같은 소식을 두 번 받지 않게)
    const poll = async () => {
      try {
        const res = await readEvents();
        if (stop) return;
        since.current = res.next;
        if (res.gone) {
          setJobs(0);
          return report("읽기 결과를 이어받지 못했어요. 파일을 다시 넣어 주세요");
        }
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


  // 창을 닫거나 새로 고치면 맡긴 읽기를 멈출 사람이 없다: 떠날 때 취소한다
  const reading = jobs > 0;
  useEffect(() => {
    if (!reading) return;
    window.addEventListener("pagehide", cancelOnLeave);
    return () => window.removeEventListener("pagehide", cancelOnLeave);
  }, [reading]);

  function apply(e: ReaderEvent) {
    if (e.type === "progress") {
      setProgress(e.text);
      setAhead(e.ahead ?? 0);
    }
    if (e.type === "done" && latest.current.some((d) => d.json_path === e.doc.json_path)) {
      // 양식을 바꿔 다시 읽은 문서: 그 자리에서 바꾸고, 그 양식에서 지난번에 뺀 칸은 뺀다
      const off = remembered.current[e.doc.doc_name] ?? [];
      const kept = e.doc.fields.filter((f) => !off.includes(f.label));
      change(e.doc.json_path, () => ({ ...e.doc, fields: kept.length ? kept : e.doc.fields }));
      setRereading((r) => r.filter((p) => p !== e.doc.json_path));
    } else if (e.type === "done") {
      update([...latest.current, e.doc]);
      setWaiting((w) => w.filter((x) => !e.doc.files.includes(x.path))); // 이름이 같은 다른 파일은 남긴다
    }
    if (e.type === "failed") {
      const old = latest.current.find((d) => e.files.length && d.files[0] === e.files[0]);
      if (old) {
        setRereading((r) => r.filter((p) => p !== old.json_path));
        report(`다시 읽지 못했어요 — ${e.reason}. 앞에서 읽은 결과는 그대로 있어요.`);
      } else setFailed((f) => [...f, { name: e.files.length ? e.files.map((p) => p.split(/[\\/]/).pop()).join(", ") : e.name, reason: e.reason }]);
      setWaiting((w) => w.filter((x) => (e.files.length ? !e.files.includes(x.path) : !x.reading || x.name !== e.name)));
    }
    if (e.type === "skipped") {
      const old = latest.current.find((d) => d.files[0] === e.files[0]); // 다시 읽기를 취소함: 앞에서 읽은 결과를 그대로 둔다
      if (old) setRereading((r) => r.filter((p) => p !== old.json_path));
      setWaiting((w) => w.map((x) => (e.files.includes(x.path) ? { ...x, reading: false } : x)));
    }
    if (e.type === "finished") setJobs((n) => n - 1);
  }

  // 모든 작업이 끝나면(취소 포함) 남은 파일은 다시 '읽기 대기'
  useEffect(() => {
    if (jobs) return;
    if (since.current) readEvents().catch(() => {}); // 마지막 소식까지 받았다고 알려 서버에서 문서 값을 지운다. 실패하면 다음 읽기 때 지워진다
    setProgress("");
    setAhead(0);
    setRereading([]);
    setQueue([]);
    setWaiting((w) => w.map((x) => ({ ...x, reading: false })));
  }, [jobs]);

  const addFiles = async (files: File[]) => {
    const ok = files.filter((f) => READ_EXT.test(f.name) && f.size <= MAX_UPLOAD);
    const bad = files.filter((f) => !ok.includes(f));
    setFailed((x) => [
      ...x,
      ...bad.map((f) => ({ name: f.name, reason: /\.docx$/i.test(f.name) ? DOCX_REJECT : !READ_EXT.test(f.name) ? "지원하지 않는 파일이에요(PDF·PNG·JPG만 읽어요)" : TOO_BIG })),
    ]);
    if (!ok.length) return;
    try {
      const up = await upload(ok);
      setWaiting((w) => [...w, ...up.map((u) => ({ ...u, reading: false, group: u.path }))]);
    } catch (err) {
      report(err);
    }
  };

  // 하루 넘게 쉰 창의 소식함은 서버가 지웠을 수 있다: 새 소식함의 번호에 맞춘다(안 맞추면 새 결과를 이어받지 못한다)
  const syncSince = async () => {
    if (jobs) return;
    const res = await readEvents();
    if (res.gone) since.current = res.next;
  };

  const todo = waiting.filter((w) => !w.reading);
  // 읽기 전 파일을 문서별 묶음으로(_p1, _p2 이미지는 한 문서)
  const previewGroups = () => call<string[][]>("preview_groups", { files: todo.map((w) => w.path) });

  // groups: 확인받은 묶음, split: 직원이 묶음을 푼 파일들
  const start = async (groups: string[][], split: string[] = []) => {
    if (!groups.length || starting.current) return;
    starting.current = true; // 빠르게 두 번 눌러도 한 번만 시작한다
    const first = new Map(groups.flatMap((g) => g.map((p) => [p, split.includes(p) ? p : g[0]] as const)));
    try {
      await syncSince();
      await call("read_start", { files: [...first.keys()], separate: split });
      setQueue((q) => [...q, ...new Set(first.values())]);
      // 읽는 순서대로 뒤에 붙인다(대기 순번)
      setWaiting((w) => [
        ...w.filter((x) => x.reading),
        ...[...first].flatMap(([path, group]) => w.filter((x) => x.path === path).map((x) => ({ ...x, group, reading: true }))),
        ...w.filter((x) => !x.reading && !first.has(x.path)),
      ]);
      setJobs((n) => n + 1);
    } catch (err) {
      report(err);
    } finally {
      starting.current = false;
    }
  };

  const reread = async (doc: Doc, form: string) => {
    if (rereading.includes(doc.json_path)) return;
    setRereading((r) => [...r, doc.json_path]);
    try {
      await syncSince();
      await saved(); // 앞의 저장이 다시 읽은 결과를 덮어쓰지 않고, 확정한 값이 변경 기록에서 빠지지 않게
      await call("reread", { doc, form });
      setQueue((q) => [...q.filter((p) => p !== doc.files[0]), doc.files[0]]);
      setJobs((n) => n + 1);
    } catch (err) {
      setRereading((r) => r.filter((p) => p !== doc.json_path));
      report(err);
    }
  };

  // 저장된 결과를 다시 연다. 이미 화면에 있는 문서면 화면의 것을 그대로 쓴다(아직 저장 중인 값이 있을 수 있다)
  const reopen = (doc: Doc) => {
    if (!latest.current.some((d) => d.json_path === doc.json_path)) update([...latest.current, doc]);
    setPicked((p) => (p.includes(doc.json_path) ? p : [...p, doc.json_path]));
  };

  // 저장된 결과를 지웠다: 화면에 있던 문서면 함께 뺀다
  const forget = (path: string) => {
    update(latest.current.filter((d) => d.json_path !== path));
    setPicked((p) => p.filter((x) => x !== path));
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
    saving.current = saving.current.then(() => save(next)).catch(report);
    return next;
  };
  const setField = (json_path: string, field: Field) =>
    change(json_path, (d) => ({ ...d, fields: d.fields.map((f) => (f.key === field.key ? field : f)) }));

  // 고른 칸만 남긴다(FEAT-025). keep: json_path → 남길 칸 key
  const pick = (keep: Record<string, string[]>, off: Record<string, string[]>) => {
    remember(off);
    call("save_unpicked", { off }).catch(report);
    for (const [path, keys] of Object.entries(keep)) change(path, (d) => ({ ...d, fields: d.fields.filter((f) => keys.includes(f.key)) }));
    setPicked((p) => [...p, ...Object.keys(keep)]);
  };

  // 문서나 고른 칸이 바뀔 때만 새 목록이 된다(진행 소식으로는 그대로): 내보내기 표가 이것으로 다시 부를지 정한다
  const ready = useMemo(() => docs.filter((d) => picked.includes(d.json_path)), [docs, picked]);
  const current = useRef({ docs: ready, rereading });
  current.current = { docs: ready, rereading }; // 저장하는 동안 문서가 바뀌었는지 본다(다른 화면으로 옮겨도)
  // 아직 끝나지 않은 문서를 읽는 순서대로: 맨 앞이 지금 읽는 문서(양식을 바꿔 다시 읽는 문서도 넣는다)
  const order = queue.filter((p) => waiting.some((w) => w.reading && w.group === p) || docs.some((d) => d.files[0] === p && rereading.includes(d.json_path)));
  return {
    waiting,
    order,
    failed,
    reading,
    ahead,
    progress,
    images,
    current,
    docs: ready, // 칸을 고른 문서: 확인·내보내기가 쓴다
    toPick: docs.filter((d) => !picked.includes(d.json_path)),
    left: ready.reduce((n, d) => n + reviewCount(d), 0),
    addFiles,
    removeWaiting: (path: string) => setWaiting((w) => w.filter((x) => x.path !== path || x.reading)),
    unpicked,
    rereading,
    todo,
    previewGroups,
    start,
    reread,
    reopen,
    forget,
    cancel: () => call("cancel_all").catch(report),
    cancelOne: (path: string) => call("cancel_current", { path }).catch(report),
    loadImages,
    saved,
    setField,
    setDoc: (doc: Doc) => change(doc.json_path, () => doc),
    pick,
  };
}
export type ReaderStore = ReturnType<typeof useReaderStore>;
