// 저장하지 못한 값: 다시 저장한 뒤에만 양식을 바꿔 다시 읽는다. node tests/store.check.ts
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

// 화면 없이 돌리는 아주 작은 react: 상태가 바뀌면 다음 render()에서 새 값을 본다
type Slot = { value?: unknown; deps?: unknown[]; stop?: unknown };
const slots: Slot[] = [];
let at = 0, effects: (() => void)[] = [];
const slot = (first: () => Slot) => (slots[at] ??= first(), slots[at++]);
const isSame = (a?: unknown[], b?: unknown[]) => !!a && !!b && a.every((x, i) => Object.is(x, b[i]));
const fake = {
  useState: (first: unknown) => {
    const s = slot(() => ({ value: first }));
    return [s.value, (next: unknown) => void (s.value = typeof next === "function" ? next(s.value) : next)];
  },
  useRef: (first: unknown) => slot(() => ({ value: { current: first } })).value,
  useMemo: (make: () => unknown, deps: unknown[]) => {
    const s = slot(() => ({}));
    if (!isSame(s.deps, deps)) Object.assign(s, { value: make(), deps });
    return s.value;
  },
  useEffect: (run: () => unknown, deps: unknown[]) => {
    const s = slot(() => ({}));
    if (isSame(s.deps, deps)) return;
    s.deps = deps;
    effects.push(() => {
      if (typeof s.stop === "function") s.stop();
      s.stop = run();
    });
  },
};
Object.assign(globalThis, { fakeReact: fake, window: Object.assign(new EventTarget(), { setTimeout: () => 0 }) });
registerHooks({
  resolve: (name, context, next) =>
    name === "react"
      ? { url: `data:text/javascript,export const { ${Object.keys(fake).join(", ")} } = globalThis.fakeReact`, shortCircuit: true }
      : next(name === "./api" ? "./api.ts" : name, context),
});
const { useReaderStore } = await import("../src/store.ts");
const render = () => {
  at = 0;
  const store = useReaderStore();
  const now = effects;
  effects = [];
  now.forEach((f) => f());
  return store;
};

const doc = (json_path: string, value: string) => ({ json_path, files: [`${json_path}.png`], source: [`${json_path}.png`], doc_name: "을", fields: [{ key: "성명", label: "성명", value, status: "review" }] });
let sent: { name: string; body: any }[] = [], alerts: string[] = [], isBroken = false, broken = ["a", "b"]; // broken: isBroken일 때 저장하지 못하는 문서
let news: object[] = [];
let hold: Promise<void> | null = null;
globalThis.alert = (text) => void alerts.push(text);
globalThis.fetch = (async (url: string, init: { body: string }) => {
  const name = url.slice(5);
  const body = JSON.parse(init.body);
  sent.push({ name, body });
  const fails = isBroken && name === "save_doc" && broken.includes(body.doc.json_path);
  if (name === "save_doc") await hold;
  const ok = name === "read_events" ? { events: news.splice(0), next: 0, gone: false } : name === "unpicked" ? {} : null;
  return new Response(JSON.stringify(fails ? { error: "저장할 수 없음" } : { ok }), { headers: { "Content-Type": "application/json" } });
}) as unknown as typeof fetch;
const settle = () => new Promise((r) => setTimeout(r, 20));
const names = () => sent.map((s) => s.name).filter((n) => n !== "read_events");

// 문서 하나를 읽고 값을 고쳤는데 저장에 실패했다
render();
await render().start([["a.png"]]);
news = [{ type: "done", doc: doc("a", "김하놀") }, { type: "finished" }];
render();
await settle();
render().pick({ a: ["성명"] }, {});
await settle();
isBroken = true;
render().setField("a", { ...render().docs[0].fields[0], value: "김하늘", status: "edited" });
await settle();
assert.deepEqual([alerts, render().docs[0].fields[0].value], [["저장할 수 없음"], "김하늘"]);

// 다시 저장하지 못하면 다시 읽기를 시작하지 않고 이유를 알린다. 화면의 값과 저장 안 됨 표시는 그대로다
[sent, alerts] = [[], []];
await render().reread(render().docs[0], "갑");
assert.deepEqual([names(), alerts, render().rereading, render().docs[0].fields[0].value], [["save_doc"], ["a.png 문서를 저장하지 못했어요 — 저장할 수 없음"], [], "김하늘"]);
await assert.rejects(render().saved(), /저장할 수 없음/); // 내보내기가 기다리는 것

// 저장되면 그 뒤에 다시 읽는다
[sent, isBroken] = [[], false];
await render().reread(render().docs[0], "갑");
assert.deepEqual([names(), sent.find((s) => s.name === "save_doc")!.body.doc.fields[0].value], [["save_doc", "reread"], "김하늘"]);

// 다시 저장하는 사이에 또 고치면 그 저장은 뒤에 간다: 옛 값이 새 값을 덮어쓰지 않는다
isBroken = true;
render().setField("a", { ...render().docs[0].fields[0], value: "하나" });
await settle();
[sent, isBroken] = [[], false];
let free = () => {};
hold = new Promise((r) => (free = r));
const saved = render().saved();
await settle();
render().setField("a", { ...render().docs[0].fields[0], value: "둘" });
await settle();
assert.deepEqual(sent.map((s) => s.body.doc.fields[0].value), ["하나"]);
free();
await saved;
await settle();
assert.deepEqual(sent.map((s) => s.body.doc.fields[0].value), ["하나", "둘"]);

// 한 문서를 저장하지 못해도 뒤의 문서는 저장하고, 어느 문서인지 알린다
hold = null;
await render().start([["b.png"]]);
news = [{ type: "done", doc: doc("b", "이하나") }, { type: "finished" }];
render();
await settle();
render().pick({ b: ["성명"] }, {});
await settle();
isBroken = true;
for (const d of render().docs) render().setField(d.json_path, { ...d.fields[0], value: "셋" });
await settle();
const saves = () => sent.filter((s) => s.name === "save_doc").map((s) => s.body.doc.json_path);
sent = [];
await assert.rejects(render().saved(), { message: "a.png 외 1건을 저장하지 못했어요 — 저장할 수 없음" });
assert.deepEqual(saves(), ["a", "b"]);
[sent, broken] = [[], ["a"]];
await assert.rejects(render().saved(), { message: "a.png 문서를 저장하지 못했어요 — 저장할 수 없음" });
assert.deepEqual(saves(), ["a", "b"]);
[sent, isBroken] = [[], false];
await render().saved();
assert.deepEqual(saves(), ["a"]); // B는 앞에서 저장됐다
