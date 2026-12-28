// 변경 기록: 거르기를 바꾼 뒤 늦게 온 앞의 답은 버리고, [더 보기]는 이어 붙인다. node tests/audit.check.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

// admin.tsx를 그대로 부르되, 부품은 이름만 있는 가짜로 바꾼다. 상태가 바뀌면 다음 render()에서 새 값을 본다
type Slot = { value?: unknown; deps?: unknown[]; stop?: unknown };
const slots: Slot[] = [];
let at = 0, effects: (() => void)[] = [];
const slot = (first: () => Slot) => (slots[at] ??= first(), slots[at++]);
const react = {
  useState: (first: unknown) => {
    const s = slot(() => ({ value: first }));
    return [s.value, (next: unknown) => void (s.value = typeof next === "function" ? next(s.value) : next)];
  },
  useRef: (first: unknown) => slot(() => ({ value: { current: first } })).value,
  useEffect: (run: () => unknown, deps: unknown[]) => {
    const s = slot(() => ({}));
    if (s.deps?.every((x, i) => Object.is(x, deps[i]))) return;
    s.deps = deps;
    effects.push(() => {
      if (typeof s.stop === "function") s.stop();
      s.stop = run();
    });
  },
};
type Node = { type: { name: string }; props: Record<string, any> };
const jsx = (type: Node["type"], props: Node["props"]) => ({ type, props });
const parts = new Proxy({}, { get: (_, name) => ({ name }) });
const calls: { body: any; answer: (page: object) => void; fail: (err: Error) => void }[] = [];
const modules: Record<string, object> = {
  react,
  "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: { name: "Fragment" } },
  "@astryxdesign/core/Table": { Table: { name: "Table" }, pixel: () => 0, proportional: () => 0 },
  "./api": { call: (_: string, body: object) => new Promise((answer, fail) => calls.push({ body, answer, fail })) },
};
const code = ts.transpileModule(readFileSync(new URL("../src/admin.tsx", import.meta.url), "utf-8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
const page: { AuditLog?: () => Node } = {};
new Function("require", "exports", code)((name: string) => modules[name] ?? parts, page);

const all = (node: any): Node[] => (Array.isArray(node) ? node.flatMap(all) : node?.props ? [node, ...all(node.props.children)] : []);
const render = async () => {
  await new Promise((r) => setTimeout(r));
  at = 0;
  const tree = all(page.AuditLog!());
  effects.splice(0).forEach((run) => run());
  return { one: (name: string, label?: string) => tree.find((n) => n.type.name === name && (!label || n.props.label === label)) };
};
const row = (id: number, more = {}) => ({ id, at: "2026-12-29T01:02:03", login_id: "a", name: "가", kind: "양식", action: "일", target: "", before: "", after: "", ...more });
const ids = (view: Awaited<ReturnType<typeof render>>) => view.one("Table")?.props.data.map((r: { id: number }) => r.id);
const people = [{ login_id: "a", name: "가" }];

await render();
let view = await render();
assert.equal(view.one("EmptyState"), undefined); // 아직 모를 때 "없어요"라고 하지 않는다
view.one("Selector", "종류")!.props.onChange("계정");
await render();
assert.deepEqual(calls.map((c) => c.body.kind), ["", "계정"]);
calls[1].answer({ rows: [row(9), row(8)], more: true, people });
assert.deepEqual(ids(await render()), [9, 8]);
calls[0].answer({ rows: [row(1)], more: false, people }); // 앞의 늦은 답
view = await render();
assert.deepEqual(ids(view), [9, 8]);

// 더 보기: 마지막 번호부터 이어 붙인다
view.one("Button", "더 보기")!.props.onClick();
view = await render();
assert.deepEqual([calls[2].body.before_id, calls[2].body.kind, ids(view), view.one("Button", "더 보기")!.props.isLoading], [8, "계정", [9, 8], true]);
calls[2].answer({ rows: [row(7)], more: true, people });
view = await render();
assert.deepEqual(ids(view), [9, 8, 7]);

// 더 보기가 실패하면 보던 줄과 단추가 남는다
view.one("Button", "더 보기")!.props.onClick();
await render();
calls[3].fail(new Error("서버와 연결되지 않았어요"));
view = await render();
assert.deepEqual([ids(view), view.one("Banner")!.props.title, view.one("Button", "더 보기")!.props.isLoading], [[9, 8, 7], "서버와 연결되지 않았어요", false]);

// 더 보기의 답보다 먼저 거르기를 바꾸면 새 결과에 붙지 않는다
view.one("Button", "더 보기")!.props.onClick();
view = await render();
view.one("DateInput", "끝 날짜")!.props.onChange("2026-12-01");
await render();
view = await render();
assert.equal(ids(view), undefined); // 앞의 거르기로 찾은 줄을 새 거르기 아래에 두지 않는다
calls[4].answer({ rows: [row(6)], more: false, people });
calls[5].answer({ rows: [], more: false, people });
view = await render();
assert.deepEqual([calls[5].body.end, calls[5].body.before_id, ids(view), !!view.one("EmptyState"), view.one("Button", "더 보기")], ["2026-12-01", 0, undefined, true, undefined]);
