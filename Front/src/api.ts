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
  form_match?: { status: "matched" | "unknown" | "chosen"; title?: "same" | "different" | "unknown" }; // title: 제목이 등록 양식과 똑같이 읽혔는지(결정 135). 양식 모름과 예전 결과에는 없다
  form_ok?: boolean; // 제목이 다른 문서에서 직원이 [맞아요]를 골랐다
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
// 로그아웃한 뒤: 새 번호를 써서 다시 로그인한 화면이 앞 화면이 받지 않은 읽기 소식을 받지 않게 하고, 앞 화면의 요청은 모두 버린다
export const renewWindow = () => {
  WINDOW = newWindow();
  asking = null;
  uploading = 0;
};
// 끝나지 않는 약속: 사라진 화면이 이어서 하거나 알리지 않게 한다. 매번 새로 만들어야 기다리던 값이 메모리에 남지 않는다
const never = <T>() => new Promise<T>(() => {});

// 이 화면에 로그인한 사람. 같은 브라우저의 다른 창에서 다른 사람이 로그인하면 쿠키가 바뀌므로, 서버가 견주어 다르면 401을 준다
let user = "";
export const setUser = (login_id: string) => void (user = login_id);

// [다른 사람으로 로그인]이 여는 주소. 쿠키가 살아 있어도(다른 창에서 로그인한 사람) 그 사람의 화면을 열지 않고 로그인 칸을 보인다
export const OTHER_PERSON = "?other";
export const firstSession = async <T>(search: string, ask: () => Promise<T>) => (search === OTHER_PERSON ? { user: null, first: false } : ask());

const post = async (name: string, headers: Record<string, string>, body: BodyInit, keepalive = false): Promise<Response> => {
  const from = WINDOW;
  const res = await fetch(`/api/${name}`, { method: "POST", headers: { "X-BD": "1", "X-BD-Window": WINDOW, "X-BD-User": encodeURIComponent(user), ...headers }, body, keepalive }).catch(() => null);
  if (from !== WINDOW) return never(); // 그사이 로그아웃했다
  if (!res) throw new Error("서버와 연결되지 않았어요. 프로그램이 켜져 있는지 확인하고 다시 해 보세요");
  return res;
};

// ── 세션이 끝났을 때: 같은 사람이 다시 로그인할 때까지 기다렸다가 같은 요청을 다시 보낸다 ──
let askLogin: () => Promise<void> = never; // 화면을 가리고 로그인 칸을 띄운다. 로그인하면 끝난다
export const onSessionEnd = (ask: () => Promise<void>) => void (askLogin = ask);
let asking: Promise<void> | null = null; // 로그인을 기다리는 중. 여러 요청이 함께 기다린다
let logins = 0; // 다시 로그인한 횟수. 로그인하기 전에 보낸 요청의 401이 늦게 와도 또 묻지 않게
const loginOnce = (ask: () => Promise<void>) => {
  const from = WINDOW;
  return (asking ??= ask().then(() => {
    if (from !== WINDOW) return never(); // 기다리다 로그아웃했다: 앞사람의 요청을 다음 사람 이름으로 보내지 않는다
    logins++;
    asking = null;
  }));
};
export async function retryAfterLogin(send: () => Promise<Response>, ask: () => Promise<void>): Promise<Response> {
  for (;;) {
    const seen = logins;
    const res = await send();
    if (res.status !== 401) return res;
    if (seen === logins) await loginOnce(ask);
  }
}
const OPEN = ["session", "login", "first_admin"]; // 로그인 전에 부르는 기능: 다시 로그인하는 동안에도 기다리지 않는다
const request = async (name: string, headers: Record<string, string>, body: BodyInit) => {
  const send = () => post(name, headers, body);
  if (OPEN.includes(name)) return send();
  const res = await retryAfterLogin(send, askLogin);
  while (asking) await asking; // 가려진 화면이 그사이 창을 열면 로그인 칸이 눌리지 않는다: 답을 로그인한 뒤에 준다
  return res;
};
// 창을 닫거나 새로 고칠 때: 화면이 사라져도 요청은 끝까지 가게(keepalive) 보낸다. 알릴 화면이 없으므로 오류는 버린다
export const cancelOnLeave = () => void post("cancel_all", {}, "{}", true).catch(() => {});
// 서버(web_app.py MAX_JSON)와 같은 한도. upload의 MAX_UPLOAD처럼 보내기 전에 본다
export const MAX_JSON = 20 * 2 ** 20;
const JSON_TYPE = { "Content-Type": "application/json" };
const postJson = async (name: string, body: object) => {
  const json = JSON.stringify(body);
  if (new Blob([json]).size > MAX_JSON) throw new Error(`한 번에 보내는 내용이 너무 커요(${MAX_JSON / 2 ** 20}MB까지) — 문서를 나눠서 해 주세요`);
  return request(name, JSON_TYPE, json);
};
// 몸통을 받는 사이 로그아웃했으면 답도 오류도 버린다
async function read<T>(body: Promise<T>): Promise<T> {
  const from = WINDOW;
  try {
    return await body;
  } finally {
    if (from !== WINDOW) await never();
  }
}
async function answer<T>(res: Response): Promise<T> {
  const json = await read(res.json());
  if ("error" in json) throw new Error(json.error);
  return json.ok as T;
}

// 내보내기(export_sheets·export_file·exported)는 쪽 글자 위치를 쓰지 않는다. 몸통의 대부분이라 빼고 보낸다
export const withoutAnchors = (docs: Doc[]) => docs.map(({ page_anchors, ...doc }: Doc & { page_anchors?: unknown }) => doc);

export async function call<T>(name: string, body: object = {}): Promise<T> {
  return answer(await postJson(name, body));
}

// 10초마다 묻는 상태: 세션이 끝났으면 로그인 칸만 띄우고 답하지 않는다. 기다리게 하면 밤새 쌓였다가 한꺼번에 다시 간다
export async function pollStatus<T>(): Promise<T> {
  const seen = logins;
  const res = await post("status", JSON_TYPE, "{}");
  if (res.status !== 401) return answer(res);
  if (seen === logins) void loginOnce(askLogin);
  return never();
}

// 로그아웃. 세션이 이미 끝났으면(401) 할 일이 없다
export async function endSession(): Promise<void> {
  const res = await post("logout", JSON_TYPE, "{}");
  if (res.status !== 401) await answer(res);
}

// 내 계정 지우기. 지운 순간부터 다른 요청이 401을 받으므로, call처럼 다시 로그인하기를 기다리면 끝나지 않는다
export async function deleteOwnAccount(id: number): Promise<void> {
  await answer(await retryAfterLogin(() => post("delete_account", JSON_TYPE, JSON.stringify({ id })), askLogin));
}

// 파일 내용을 돌려주는 기능. 오류는 JSON으로 온다
export async function callFile(name: string, body: object): Promise<Blob> {
  const res = await postJson(name, body);
  if (res.headers.get("Content-Type")?.startsWith("application/json")) return answer(res);
  if (!res.ok) throw new Error(`서버 오류(${res.status})`);
  return read(res.blob());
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
  const from = WINDOW;
  uploading++;
  return Promise.all(
    files.map(async (file, i) => {
      // 이름이 같은 두 번째 파일부터는 폴더를 나눈다: 서로 다른 문서의 _p1, _p2가 한 문서로 섞이지 않게
      const twin = files.slice(0, i).filter((f) => f.name === file.name).length;
      const res = await request("upload", { "X-Batch": `${batch}x${twin}`, "X-Name": encodeURIComponent(file.name) }, file);
      return { name: file.name, path: await answer<string>(res) };
    }),
  ).finally(() => from === WINDOW && uploading--);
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

// 양식이 맞는지 직원이 아직 고르지 않은 문서. 서버(export.decide_all)도 같은 조건으로 [전체 확정]을 막는다
export const needsFormCheck = (doc: Doc) => (doc.form_match?.title ?? "same") !== "same" && !doc.form_ok;

// 읽지 않은 쪽은 늘 문서의 맨 뒤쪽에 이어져 있다: [2, 3] → "2~3쪽"
export const unreadText = (doc: Doc) => {
  const p = doc.unread_pages ?? [];
  return p.length ? `${p.length > 1 ? `${p[0]}~` : ""}${p[p.length - 1]}쪽` : "";
};

export const reasonText = (f: Field) => f.reason.replace(" — 확인하세요", "");
