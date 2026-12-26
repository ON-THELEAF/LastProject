// 보내기 전 크기 확인과 내보내기에서 빼는 값. node tests/api.check.ts
import assert from "node:assert/strict";
import { call, callFile, MAX_JSON, withoutAnchors, type Doc } from "../src/api.ts";

const sent: string[] = [];
globalThis.fetch = (async (_url: unknown, init: { body: string }) => {
  sent.push(init.body);
  return new Response('{"ok":1}', { headers: { "Content-Type": "application/json" } });
}) as typeof fetch;

const TOO_BIG = { message: "한 번에 보내는 내용이 너무 커요(20MB까지) — 문서를 나눠서 해 주세요" };
assert.equal(MAX_JSON, 20 * 2 ** 20);
const body = (bytes: number) => ({ a: "x".repeat(bytes - '{"a":""}'.length) });
await call("save_doc", body(MAX_JSON));
assert.equal(sent.length, 1);
await assert.rejects(call("save_doc", body(MAX_JSON + 1)), TOO_BIG);
await assert.rejects(callFile("export_file", { a: "가".repeat(MAX_JSON / 3) }), TOO_BIG); // 글자 수는 한도의 1/3이지만 UTF-8로는 넘는다
assert.equal(sent.length, 1);

const doc = { doc_name: "시험", page_anchors: [{ text: "성명" }], page_sizes: [[1, 2]], fields: [] } as unknown as Doc;
assert.deepEqual(withoutAnchors([doc]), [{ doc_name: "시험", page_sizes: [[1, 2]], fields: [] }]);
assert.ok("page_anchors" in doc); // 화면이 들고 있는 문서는 그대로(양식 등록 제안이 쓴다)
