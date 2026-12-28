// [엑셀로 저장]: 저장하지 못한 값이 있으면 다시 저장한 뒤에만 엑셀을 만든다. node tests/export.check.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

// export.tsx를 그대로 부르되, 부품은 이름만 있는 가짜로 바꿔 단추의 onClick을 찾는다
type Node = { type: { name: string }; props: Record<string, any> };
const parts = new Proxy({}, { get: (_, name) => ({ name }) });
const log: string[] = [], results: any[] = [], docs = [{ json_path: "a", source: ["a"], fields: [] }];
let states = 0, reason = "";
const jsx = (type: Node["type"], props: Node["props"]) => ({ type, props });
const modules: Record<string, object> = {
  react: {
    // table에는 지금 문서로 만든 표를 넣는다
    useState: (first: unknown) => {
      const n = ++states;
      return [n === TABLE ? { docs, shape: "doc", mask: MASK, sheets: [{ name: "을", rows: [["파일", "문서 종류", "확인 필요 칸"]] }] } : first, (v: unknown) => n === RESULT && results.push(v)];
    },
    useRef: () => ({ current: true }),
    useEffect: () => {},
  },
  "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: { name: "Fragment" } },
  "@astryxdesign/core/Table": { Table: { name: "Table" }, pixel: () => 0, proportional: () => 0, useTableStickyColumns: () => ({}) },
  "./api": {
    call: async (name: string) => void log.push(name),
    callFile: async (name: string) => void log.push(name),
    report: () => {},
    STATUS_LABEL: {},
    unreadText: () => "",
    withoutAnchors: (d: unknown) => d,
  },
  "./saveFile": { saveFile: async () => (log.push("저장 창"), { name: "추출 결과.xlsx", downloaded: false }) },
};
const MASK = { rrn: true }, RESULT = 3, TABLE = 8;
modules["./mask"] = { DEFAULT_MASK: MASK };
const code = ts.transpileModule(readFileSync(new URL("../src/export.tsx", import.meta.url), "utf-8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText;
const page: { ExportPage?: (props: object) => Node } = {};
new Function("require", "exports", code)((name: string) => modules[name] ?? parts, page);

const find = (node: any, label: string): Node | undefined =>
  Array.isArray(node) ? node.map((n) => find(n, label)).find(Boolean) : node?.props?.label === label ? node : node?.props && find(Object.values(node.props).filter((v) => typeof v === "object"), label);
const store = {
  docs,
  left: 0,
  rereading: [],
  current: { current: { docs, rereading: [] } },
  saved: async () => {
    log.push("saved");
    if (reason) throw new Error(reason);
  },
};
const save = async () => {
  [states, log.length, results.length] = [0, 0, 0];
  find(page.ExportPage!({ go: () => {}, store }), "엑셀로 저장")!.props.onClick();
  await new Promise((r) => setTimeout(r, 20));
};

await save();
assert.deepEqual(log, ["saved", "export_file", "저장 창", "exported"]);
assert.equal(results.at(-1).ok, true);

// 저장하지 못했으면 엑셀도 저장 창도 없다: 고른 자리에 빈 파일이 생기지 않는다
reason = "저장할 수 없음";
await save();
assert.deepEqual([log, results.at(-1)], [["saved"], { ok: false, text: "저장할 수 없음" }]);
