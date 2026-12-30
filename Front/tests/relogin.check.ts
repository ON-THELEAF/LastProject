// 세션이 끝났을 때 기다렸다가 다시 보내기. node tests/relogin.check.ts
import assert from "node:assert/strict";
import { call, callFile, deleteOwnAccount, endSession, firstSession, isUploading, OTHER_PERSON, onSessionEnd, pollStatus, renewWindow, retryAfterLogin, setUser, upload } from "../src/api.ts";

const settle = () => new Promise((r) => setTimeout(r, 20));
const reply = (status: number, body: object = { ok: status }) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ENDED = { error: "로그인이 필요해요", login: true };

// 401 한 번 뒤 200: 두 번 보내고 한 번 묻는다. 401이 아닌 오류는 다시 보내지 않는다
for (const [codes, asks] of [[[401, 200], 1], [[200], 0], [[403], 0], [[500], 0], [[413], 0]] as const) {
  let sent = 0, asked = 0;
  const res = await retryAfterLogin(async () => reply(codes[sent++]), async () => void asked++);
  assert.deepEqual([res.status, sent, asked], [codes.at(-1), codes.length, asks]);
}

// 동시에 5개가 401이어도 한 번만 묻고, 로그인할 때까지 기다렸다가 모두 다시 보낸다
{
  let live = false, asked = 0, sent = 0, login = () => {};
  const send = async () => (sent++, reply(live ? 200 : 401));
  const ask = () => (asked++, new Promise<void>((resolve) => (login = resolve)));
  const all = Promise.all(Array.from({ length: 5 }, () => retryAfterLogin(send, ask)));
  await settle();
  assert.deepEqual([sent, asked], [5, 1]);
  live = true;
  login();
  assert.deepEqual((await all).map((r) => r.status), [200, 200, 200, 200, 200]);
  assert.deepEqual([sent, asked], [10, 1]);
}

// 로그인하기 전에 보낸 요청의 401이 로그인한 뒤에 늦게 오면 또 묻지 않고 다시 보낸다
{
  let answer = (_: Response) => {}, sent = 0, asked = 0;
  const late = retryAfterLogin(() => (sent++ ? Promise.resolve(reply(200)) : new Promise((r) => (answer = r))), async () => void asked++);
  let first = true;
  await retryAfterLogin(async () => (first ? ((first = false), reply(401)) : reply(200)), async () => {});
  answer(reply(401));
  assert.deepEqual([(await late).status, sent, asked], [200, 2, 0]);
}

// ── 화면이 쓰는 함수로 ──
type Sent = { name: string; user: string; window: string; body: unknown };
let sent: Sent[] = [], cookie = "", asked = 0, login = () => {};
let hold: Promise<void> | null = null; // 답이 늦게 오는 요청
globalThis.fetch = (async (url: string, init: { headers: Record<string, string>; body: unknown }) => {
  const user = decodeURIComponent(init.headers["X-BD-User"]);
  const res = cookie && cookie === user ? reply(200) : reply(401, ENDED); // 보낸 때의 세션으로 답한다
  sent.push({ name: url.slice(5), user, window: init.headers["X-BD-Window"], body: init.body });
  await hold;
  return res;
}) as unknown as typeof fetch;
onSessionEnd(() => (asked++, new Promise<void>((resolve) => (login = resolve))));
const start = (user: string, session = user) => {
  setUser(user);
  [sent, cookie, asked, hold] = [[], session, 0, null];
};

// 저장·파일 받기·올리기가 기다렸다가 같은 내용과 같은 창 번호로 다시 간다. 상태 확인은 다시 보내지 않는다
start("김직원", "");
const file = new File(["가짜"], "a.png");
const work = Promise.all([call("save_doc", { a: 1 }), callFile("x", {}).catch((e: Error) => e.message), upload([file])]);
let answered = false;
void pollStatus().then(() => (answered = true), () => (answered = true));
await settle();
assert.deepEqual([sent.length, asked, isUploading()], [4, 1, true]);
cookie = "김직원";
login();
assert.equal((await work)[0], 200);
await settle();
const names = sent.map((s) => s.name);
assert.deepEqual([names.length, names.filter((n) => n === "status").length, answered, isUploading()], [7, 1, false, false]);
assert.deepEqual(sent.filter((s) => s.name === "upload").map((s) => s.body), [file, file]);
assert.deepEqual(sent.filter((s) => s.name === "save_doc").map((s) => s.body), ['{"a":1}', '{"a":1}']);
assert.equal(new Set(sent.map((s) => s.window)).size, 1);

// 쓰지 않고 둔 화면도 상태 확인이 세션이 끝난 것을 알아챈다. 가려진 동안 온 답은 로그인한 뒤에 준다(가려진 화면이 창을 띄우지 않게)
start("김직원");
let free = () => {};
hold = new Promise((r) => (free = r));
let got = false;
const slow = call("preview_groups").then(() => (got = true));
hold = null;
cookie = "다른사람"; // 같은 브라우저의 다른 창에서 다른 사람이 로그인했다
void pollStatus();
await settle();
free();
await settle();
assert.deepEqual([asked, got], [1, false]);
cookie = "김직원";
login();
await slow;

// 로그아웃하면 기다리던 요청도 늦게 온 답도 버린다: 다음 사람이 로그인한 뒤에 보내지도, 알리지도 않는다
start("김직원", "");
let told = false;
const tell = () => void (told = true);
call("save_doc").then(tell, tell);
upload([file]).then(tell, tell);
await settle();
hold = new Promise((r) => (free = r));
call("read_start").then(tell, tell); // 로그아웃한 뒤에 401이 온다
const old = login;
await Promise.resolve();
hold = null;
await endSession(); // 끝난 세션의 로그아웃은 성공이다
renewWindow();
assert.equal(isUploading(), false);
start("박직원");
free();
old();
await settle();
assert.deepEqual([sent, told, asked], [[], false, 0]);
assert.equal(await call("form_names"), 200);
assert.equal(sent[0].user, "박직원");

// 답의 몸통을 받는 사이 로그아웃해도 버린다
{
  const real = globalThis.fetch;
  let finish: (() => void)[] = [];
  const slowBody = (type: string) => new Response(new ReadableStream({ start: (c) => void finish.push(() => (c.enqueue(new TextEncoder().encode('{"error":"가짜"}')), c.close())) }), { headers: { "Content-Type": type } });
  let type = "application/json";
  globalThis.fetch = (async () => slowBody(type)) as typeof fetch;
  told = false;
  call("save_doc").then(tell, tell);
  callFile("export_file", {}).then(tell, tell);
  await settle();
  type = "application/pdf";
  callFile("export_file", {}).then(tell, tell);
  await settle();
  assert.equal(finish.length, 3);
  renewWindow();
  finish.forEach((f) => f());
  await settle();
  assert.equal(told, false);
  globalThis.fetch = real;
}

// 내 계정을 지운 답은, 그사이 상태 확인이 401을 받아 로그인을 물어도 기다리지 않고 온다(지운 계정으로는 다시 로그인할 수 없다)
start("박직원");
hold = new Promise((r) => (free = r));
const gone = deleteOwnAccount(1);
hold = null;
cookie = "";
void pollStatus();
await settle();
free();
await gone;
assert.deepEqual([asked, sent[0].name, sent[0].body], [1, "delete_account", '{"id":1}']);
renewWindow();
asked = 0;

// 세션이 끝난 채로 지우면 로그인한 뒤 다시 보낸다. 그 답도 그사이의 401을 기다리지 않는다
start("박직원", "");
const later = deleteOwnAccount(1);
await settle();
cookie = "박직원";
hold = new Promise((r) => (free = r));
login();
await settle();
hold = null;
cookie = "";
void pollStatus();
await settle();
free();
assert.equal(await Promise.race([later.then(() => "끝"), settle().then(settle).then(() => "멈춤")]), "끝");
assert.deepEqual([asked, sent.filter((s) => s.name === "delete_account").length], [2, 2]);
renewWindow();
asked = 0;

// 새로 로그인한 사람의 세션이 끝나면 다시 묻는다
cookie = "";
const next = call("form_names");
await settle();
assert.equal(asked, 1);
cookie = "박직원";
login();
assert.equal(await next, 200);

// [다른 사람으로 로그인]: 쿠키가 살아 있어도 그 사람의 화면을 열지 않고 로그인 칸을 보인다
{
  const alive = async () => ({ user: "김관리", first: false });
  assert.deepEqual(await firstSession(OTHER_PERSON, alive), { user: null, first: false });
  assert.deepEqual(await firstSession("", alive), { user: "김관리", first: false });
}
