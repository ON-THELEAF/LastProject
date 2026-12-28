// 화면 ↔ 이 PC의 BridgeDocs 엔진(web_api.py). 서버는 127.0.0.1에서만 열린다.

export type Status = "auto" | "review" | "confirmed" | "edited";

export type Field = {
  key: string;
  label: string;
  kind: string;
  value: string;
  status: Status;
  reason: string;
  compare: string;
  page: number | null;
  line_box: number[] | null;
  source_of_box: "상자" | "AI"; // 위치 출처
  read_value?: string;
  candidates?: string[]; // 확인 필요 칸에서 고를 값
};

export type Doc = {
  source: string[];
  files: string[];
  doc_type: string;
  doc_name: string;
  new_type: boolean;
  json_path: string;
  pages: number;
  unread_pages?: number[]; // 읽지 않은 뒤쪽 번호(결정 91). 예전 결과에는 없다
  form_match?: { status: "matched" | "unknown" | "chosen" };
  fields: Field[];
};

export type Sheet = { name: string; rows: (string | number | null)[][] }; // 엑셀 시트 하나(머리줄 포함)
export type PageImage = { src: string; w: number; h: number };

export type Template = {
  id: string;
  name: string;
  path: string;
  slots: string[];
  paragraphs: string[];
  ok: boolean;
  modified: number;
};

export type MakeDoc = { name: string; values: Record<string, string>; notes?: unknown };

export type Uploaded = { name: string; path: string };

// 화면을 열 때(새로 고침 포함) 한 번 정한다. 서버가 읽기 소식과 취소를 이 번호로 나눈다
const newWindow = () => crypto.randomUUID().replaceAll("-", "");
let WINDOW = newWindow();
// 로그아웃한 뒤: 다시 로그인한 화면이 앞 화면이 받지 않은 읽기 소식을 받지 않게 새 번호를 쓴다
export const renewWindow = () => void (WINDOW = newWindow());

const post = (name: string, headers: Record<string, string>, body: BodyInit, keepalive = false) =>
  fetch(`/api/${name}`, { method: "POST", headers: { "X-BD": "1", "X-BD-Window": WINDOW, ...headers }, body, keepalive }).catch(() => {
    throw new Error("서버와 연결되지 않았어요. 프로그램이 켜져 있는지 확인하고 다시 해 보세요");
  });
// 창을 닫거나 새로 고칠 때: 화면이 사라져도 요청은 끝까지 가게(keepalive) 보낸다. 알릴 화면이 없으므로 오류는 버린다
export const cancelOnLeave = () => void post("cancel_all", {}, "{}", true).catch(() => {});
// 서버(web_app.py MAX_JSON)와 같은 한도. upload의 MAX_UPLOAD처럼 보내기 전에 본다
export const MAX_JSON = 20 * 2 ** 20;
const postJson = async (name: string, body: object) => {
  const json = JSON.stringify(body);
  if (new Blob([json]).size > MAX_JSON) throw new Error(`한 번에 보내는 내용이 너무 커요(${MAX_JSON / 2 ** 20}MB까지) — 문서를 나눠서 해 주세요`);
  return post(name, { "Content-Type": "application/json" }, json);
};

// 내보내기(export_sheets·export_file·exported)는 쪽 글자 위치를 쓰지 않는다. 몸통의 대부분이라 빼고 보낸다
export const withoutAnchors = (docs: Doc[]) => docs.map(({ page_anchors, ...doc }: Doc & { page_anchors?: unknown }) => doc);

export async function call<T>(name: string, body: object = {}): Promise<T> {
  const res = await postJson(name, body);
  const json = await res.json();
  if ("error" in json) throw new Error(json.error);
  return json.ok as T;
}

// 파일 내용을 돌려주는 기능. 오류는 JSON으로 온다
export async function callFile(name: string, body: object): Promise<Blob> {
  const res = await postJson(name, body);
  if (res.headers.get("Content-Type")?.startsWith("application/json")) throw new Error((await res.json()).error);
  if (!res.ok) throw new Error(`서버 오류(${res.status})`);
  return res.blob();
}

// 서버(web_app.py MAX_UPLOAD)와 같은 한도. 넘는 파일을 보내면 서버가 읽지 않고 끊어 "연결되지 않았어요"로 보이므로 보내기 전에 본다
export const MAX_UPLOAD = 50 * 2 ** 20;
export const TOO_BIG = "파일이 너무 커요(50MB까지 넣을 수 있어요)";

// 브라우저는 파일 경로를 모르므로 내용을 이 PC의 작업 폴더로 보내고 그 경로를 받는다.
let uploading = 0;
export const isUploading = () => uploading > 0;
export async function upload(files: File[]): Promise<Uploaded[]> {
  const big = files.find((f) => f.size > MAX_UPLOAD);
  if (big) throw new Error(`${big.name}: ${TOO_BIG}`);
  const batch = Math.random().toString(36).slice(2) + Date.now().toString(36);
  uploading++;
  return Promise.all(
    files.map(async (file, i) => {
      // 이름이 같은 두 번째 파일부터는 폴더를 나눈다: 서로 다른 문서의 _p1, _p2가 한 문서로 섞이지 않게
      const twin = files.slice(0, i).filter((f) => f.name === file.name).length;
      const res = await post("upload", { "X-Batch": `${batch}x${twin}`, "X-Name": encodeURIComponent(file.name) }, file);
      const json = await res.json();
      if ("error" in json) throw new Error(json.error);
      return { name: file.name, path: json.ok as string };
    }),
  ).finally(() => uploading--);
}

export function pickFiles(accept: string, multiple = true): Promise<File[]> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = accept;
    input.multiple = multiple;
    input.onchange = () => resolve(Array.from(input.files ?? []));
    input.click();
  });
}

export function report(err: unknown) {
  alert(err instanceof Error ? err.message : String(err));
}

export const STATUS_LABEL: Record<Status, string> = {
  auto: "자동 확정",
  review: "확인 필요",
  confirmed: "사용자 확인",
  edited: "사용자 수정",
};

export const READ_EXT = /\.(pdf|png|jpe?g)$/i;
export const DOCX_REJECT = "이 파일은 읽을 수 없어요. Word에서 PDF로 저장한 뒤 넣어 주세요.";
export const DATA_EXT = /\.(csv|txt|xlsx|json)$/i;
export const stem = (path: string) => path.split(/[\\/]/).pop()!.replace(/\.[^.]+$/, "");
export const reviewCount = (doc: Doc) => doc.fields.filter((f) => f.status === "review").length;

// 읽지 않은 쪽은 늘 문서의 맨 뒤쪽에 이어져 있다: [2, 3] → "2~3쪽"
export const unreadText = (doc: Doc) => {
  const p = doc.unread_pages ?? [];
  return p.length ? `${p.length > 1 ? `${p[0]}~` : ""}${p[p.length - 1]}쪽` : "";
};

export const reasonText = (f: Field) => f.reason.replace(" — 확인하세요", "");
