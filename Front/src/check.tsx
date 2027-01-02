import { useEffect, useRef, useState } from "react";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutHeader } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Selector } from "@astryxdesign/core/Selector";
import { Text } from "@astryxdesign/core/Text";
import { TextInput } from "@astryxdesign/core/TextInput";
import { VStack } from "@astryxdesign/core/VStack";
import { call, type Doc } from "./api";
import type { ReaderStore } from "./store";
import { Status, type Go } from "./ui";
import { Crop } from "./verify";

// 문서 검증(결정 155~158). 온라인 전용. 판정하지 않고 확인할 점과 근거만 보인다
type CheckStatus = { on: boolean; online: boolean };
type State = "확인할 점 있음" | "찾은 문제 없음" | "확인할 수 없음";
type Nts = { id: string; label: string; kind: "validate" | "status"; values: [string, string][]; problem: string; result: { state: State; title: string; why: string; at: string; by: string } | null };
type Site = { id: string; name: string; url: string; how: string; period: string; checked: string; numbers: { key: string; label: string; value: string; problem: string }[]; marks: Record<string, string>; state: State | ""; at: string; by: string };
type View = { key: boolean; nts: Nts[]; sites: Site[]; rows: { key: string; label: string; value: string }[] };
type Local = { name: string; state: State; lines: string[] };

const POLL_MS = 5000;
const DOT = { "확인할 점 있음": "warning", "찾은 문제 없음": "success", "확인할 수 없음": "neutral" } as const;
const message = (err: unknown) => (err instanceof Error ? err.message : String(err));
const when = (at: string) => at.replace("T", " ");
// 지금 쓸 수 없는 이유. 쓸 수 있으면 ""
export const CHECK_BLOCKED = (s: CheckStatus) => (!s.on ? "문서 검증은 관리자가 설정에서 켜야 쓸 수 있어요" : !s.online ? "인터넷에 연결하면 쓸 수 있어요" : "");

// 켜져 있는지와 인터넷이 되는지. 앞의 답이 온 뒤에 다시 묻는다(세션이 끝나 기다리는 동안 쌓이지 않게)
export function useCheckStatus() {
  const [status, setStatus] = useState<CheckStatus | null>(null);
  useEffect(() => {
    let stop = false;
    let timer = 0;
    const ask = async () => {
      const now = await call<CheckStatus>("check_status").catch(() => null); // 서버와 끊긴 것은 맨 위 상태에 보인다
      if (stop) return;
      setStatus(now);
      timer = window.setTimeout(ask, POLL_MS);
    };
    ask();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, []);
  return status;
}

function NtsCard({ item, hasKey, busy, onAsk }: { item: Nts; hasKey: boolean; busy: boolean; onAsk: () => void }) {
  const r = item.result;
  return (
    <VStack gap={2}>
      <Heading level={4}>{item.label}</Heading>
      {item.problem ? (
        <Status variant="neutral" label={`확인할 수 없음 — ${item.problem}`} />
      ) : (
        <>
          <Text>
            [조회]를 누르면 <b>국세청(공공데이터포털 api.odcloud.kr)</b>에 아래 값만 보내요.
          </Text>
          <dl className="sheet">
            {item.values.flatMap(([name, value]) => [<dt key={name}>{name}</dt>, <dd key={`${name}-값`}>{value}</dd>])}
          </dl>
          <Text type="supporting">{item.kind === "validate" ? "번호, 개업일자, 대표자명이 국세청 정보와 같은지 봐요." : "개업일자와 대표자명을 함께 읽지 못해 번호만 조회해요. 영업 상태만 보여 줘요."}</Text>
          <HStack gap={3} vAlign="center">
            <Button label={r ? "다시 조회" : "조회"} isLoading={busy} isDisabled={!hasKey} onClick={onAsk} />
            {!hasKey && <Text type="supporting">국세청 인증키가 없어 조회할 수 없어요.</Text>}
          </HStack>
        </>
      )}
      {r && (
        <VStack gap={1}>
          <HStack gap={3} vAlign="center" wrap="wrap">
            <Text weight="semibold">{r.title}</Text>
            <Status variant={DOT[r.state]} label={r.state} />
          </HStack>
          <Text>{r.why}</Text>
          <Text type="supporting">
            {when(r.at)}에 {r.by} 님이 조회
          </Text>
        </VStack>
      )}
    </VStack>
  );
}

function SiteCard({ site, rows, doc, store, busy, onOpen, onMark, onError }: { site: Site; rows: View["rows"]; doc: Doc; store: ReaderStore; busy: boolean; onOpen: () => void; onMark: (key: string, mark: string) => void; onError: (text: string) => void }) {
  const [copied, setCopied] = useState("");
  const images = store.images[doc.json_path];
  const wait = site.numbers.find((n) => n.problem)?.problem;
  const copy = (n: Site["numbers"][number]) =>
    navigator.clipboard.writeText(n.value).then(
      () => setCopied(n.key),
      () => onError("복사하지 못했어요. 번호를 직접 선택해 복사하세요"),
    );
  return (
    <VStack gap={3}>
      <VStack gap={1}>
        <Text>{site.how}</Text>
        {site.period && <Text>{site.period}</Text>}
        <Text type="supporting">{site.checked}에 공식 사이트에서 확인한 안내예요. 사이트가 바뀌었으면 사이트의 안내를 따르세요.</Text>
      </VStack>
      {!site.numbers.length && <Text color="secondary">이 문서에서 읽은 번호 칸이 없어요. 문서를 보고 사이트에 직접 넣으세요.</Text>}
      {site.numbers.map((n) => {
        const f = doc.fields.find((x) => x.key === n.key);
        return (
          <VStack key={n.key} gap={1}>
            <HStack gap={3} vAlign="center" wrap="wrap">
              <Text color="secondary">{n.label}</Text>
              <Text type="large" weight="semibold">
                {n.value}
              </Text>
              <Button label={`${n.label} 복사`} size="sm" isDisabled={!!n.problem} onClick={() => copy(n)}>
                번호 복사
              </Button>
              <Text type="supporting" role="status">
                {copied === n.key ? "복사했어요" : n.problem}
              </Text>
            </HStack>
            {f?.line_box && Array.isArray(images) && images.length ? <Crop f={f} img={images[(f.page ?? 1) - 1]} /> : <Text type="supporting">문서의 그 부분 그림을 보여 줄 수 없어요. 원본 문서와 견주세요.</Text>}
          </VStack>
        );
      })}
      <HStack gap={3} vAlign="center">
        <Button label="공식 조회 화면 열기" isLoading={busy} isDisabled={!!wait} onClick={onOpen} />
        <Text type="supporting">{wait || "이 PC의 브라우저로 열어요. 번호는 직접 넣으세요."}</Text>
      </HStack>
      <VStack gap={2}>
        <Heading level={4}>공식 화면과 한 줄씩 견주기</Heading>
        <Text>번호가 조회돼도 문서의 내용은 바뀌었을 수 있어요. 공식 화면을 보며 한 줄씩 고르세요. 조회되지 않는다고 거짓 문서라는 뜻은 아니에요.</Text>
        {!rows.length && <Text color="secondary">견줄 이름, 번호, 금액, 날짜 칸이 없어요.</Text>}
        {rows.map((r) => (
          <div key={r.key} className="compare">
            <Text color="secondary">{r.label}</Text>
            <Text>{r.value}</Text>
            <SegmentedControl label={`${r.label} 견주기`} value={site.marks[r.key] ?? ""} onChange={(mark) => onMark(r.key, mark)}>
              <SegmentedControlItem value="같음" label="같음" />
              <SegmentedControlItem value="다름" label="다름" />
            </SegmentedControl>
          </div>
        ))}
        {site.state && (
          <HStack gap={3} vAlign="center" wrap="wrap">
            <Status variant={DOT[site.state]} label={site.state} />
            <Text>{site.state === "확인할 점 있음" ? `다른 줄: ${rows.filter((r) => site.marks[r.key] === "다름").map((r) => r.label).join(", ")}` : site.state === "확인할 수 없음" ? `아직 고르지 않은 줄 ${rows.length - Object.keys(site.marks).length}개` : "모든 줄이 공식 화면과 같다고 골랐어요."}</Text>
            <Text type="supporting">
              {when(site.at)} {site.by} 님
            </Text>
          </HStack>
        )}
      </VStack>
    </VStack>
  );
}

export function Check({ go, store, path, admin }: { go: Go; store: ReaderStore; path: string; admin: boolean }) {
  const doc = store.docs.find((d) => d.json_path === path);
  const status = useCheckStatus();
  const [view, setView] = useState<View | null>(null);
  const [local, setLocal] = useState<Local[]>([]);
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(""); // 조회 중인 번호 칸이나 여는 중인 사이트
  const [error, setError] = useState("");
  const turn = useRef(0); // 마지막으로 보낸 요청. 늦게 온 앞의 답은 버린다
  const blocked = status ? CHECK_BLOCKED(status) : "";
  const usable = !!status && !blocked;

  useEffect(() => {
    if (!doc || !usable) return;
    const mine = ++turn.current;
    store.loadImages(doc);
    store
      .saved() // 방금 확인한 값까지 저장한 뒤에 본다
      .then(() => call<View & { local: Local[] }>("check_doc", { path }))
      .then(
        (r) => {
          if (mine !== turn.current) return;
          setView(r);
          setLocal(r.local);
          setError("");
        },
        (err) => mine === turn.current && setError(message(err)),
      );
    return () => void turn.current++;
  }, [path, usable]);

  if (!doc) return <EmptyState title="검증할 문서가 없어요" description="확인 화면에서 문서를 고르고 [문서 검증]을 누르세요." actions={<Button label="확인 화면으로" variant="primary" onClick={() => go("verify")} />} />;

  const run = async (name: string, body: object, what: string) => {
    const mine = ++turn.current;
    setBusy(what);
    setError("");
    try {
      const next = await call<View | null>(name, { path, ...body });
      if (next && mine === turn.current) setView(next);
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy("");
    }
  };
  const site = view?.sites.find((s) => s.id === picked) ?? view?.sites.find((s) => s.state || s.numbers.length) ?? view?.sites[0];
  return (
    <Layout
      contentWidth={960}
      header={
        <LayoutHeader hasDivider padding={3}>
          <VStack gap={2}>
            <HStack hAlign="between" vAlign="center">
              <VStack gap={1}>
                <Heading level={2}>문서 검증</Heading>
                <Text color="secondary">{doc.source.join(", ")}</Text>
              </VStack>
              <Button label="확인 화면으로" onClick={() => go("verify")} />
            </HStack>
            <Banner status="info" title="찾은 문제가 없다고 진짜 문서라는 뜻은 아니에요. 마지막 판단은 사람이 해요." />
            {blocked && <Banner status="warning" title={blocked} description="문서 읽기, 확인, 내보내기, 문서 만들기는 그대로 쓸 수 있어요." />}
            {error && <Banner status="error" title={error} />}
          </VStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={6}>
          {usable && !view && !error && <Text color="secondary">문서를 살펴보는 중이에요…</Text>}
          {usable && view && site && (
            <VStack gap={8} className="tabular-nums">
              <VStack gap={4}>
                <Heading level={3}>국세청 조회</Heading>
                {!view.nts.length && <Text color="secondary">이 문서에는 사업자등록번호 칸이 없어요.</Text>}
                {view.nts.length > 0 && !view.key && (
                  <Banner status="info" title="국세청 인증키가 아직 없어요" description={admin ? "관리 → 문서 검증에 신청 방법과 인증키 넣는 칸이 있어요." : "관리자에게 관리 → 문서 검증에서 인증키를 넣어 달라고 하세요."} />
                )}
                {view.nts.map((item) => (
                  <NtsCard key={item.id} item={item} hasKey={view.key} busy={busy === item.id} onAsk={() => !busy && run("check_ask", { id: item.id, values: item.values }, item.id)} />
                ))}
              </VStack>
              <VStack gap={4}>
                <Heading level={3}>공식 사이트에서 확인</Heading>
                <Selector label="발급한 곳" width={320} options={view.sites.map((s) => ({ value: s.id, label: s.name }))} value={site.id} onChange={(id) => setPicked(id ?? "")} />
                <SiteCard key={site.id} site={site} rows={view.rows} doc={doc} store={store} busy={busy === site.id} onError={setError} onOpen={() => !busy && run("check_open", { site: site.id }, site.id)} onMark={(key, mark) => run("check_mark", { site: site.id, marks: { [key]: mark } }, "")} />
              </VStack>
              <VStack gap={4}>
                <VStack gap={1}>
                  <Heading level={3}>이 PC에서 하는 검사</Heading>
                  <Text color="secondary">값을 밖으로 보내지 않아요.</Text>
                </VStack>
                {local.map((c, i) => (
                  <VStack key={i} gap={1}>
                    <HStack gap={3} vAlign="center" wrap="wrap">
                      <Text weight="semibold">{c.name}</Text>
                      <Status variant={DOT[c.state]} label={c.state} />
                    </HStack>
                    {c.lines.map((line, k) => (
                      <Text key={k} wordBreak="break-word">
                        {line}
                      </Text>
                    ))}
                  </VStack>
                ))}
              </VStack>
            </VStack>
          )}
        </LayoutContent>
      }
    />
  );
}

// 관리 → 문서 검증: 켜기와 국세청 인증키. 저장한 키는 다시 보이지 않는다
export function CheckSettings() {
  const [now, setNow] = useState<{ on: boolean; key: boolean; broken: boolean } | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = () => call<{ on: boolean; key: boolean; broken: boolean }>("check_settings").then(setNow, (err) => setError(message(err)));
  useEffect(() => {
    load();
  }, []);
  const act = async (name: string, body: object, text: string) => {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await call(name, body);
      setKey("");
      setNotice(text);
      await load();
    } catch (err) {
      setError(message(err));
    }
    setBusy(false);
  };
  const saveKey = () => (key.trim() ? act("set_check_key", { key }, "인증키를 잠가서 저장했어요") : setError("인증키를 붙여 넣으세요"));
  return (
    <Layout contentWidth={960}>
      <LayoutContent padding={6}>
        <VStack gap={6}>
          <VStack gap={1}>
            <Heading level={2}>문서 검증</Heading>
            <Text color="secondary">인터넷이 연결됐을 때만 쓰는 기능이에요. 켜도 저절로 보내는 것은 없고, 직원이 [조회]를 누를 때만 사업자등록번호, 개업일자, 대표자명을 국세청에 보내요. 문서 그림, 파일, 주민등록번호는 보내지 않아요.</Text>
          </VStack>
          {error && <Banner status="error" title={error} />}
          {notice && <Banner status="success" title={notice} />}
          {now?.broken && <Banner status="warning" title="저장된 설정을 열 수 없어 꺼 두었어요" description="파일이 깨졌거나 다른 PC에서 만든 설정이에요. 다시 켜고 인증키를 다시 넣으세요." />}
          {now && (
            <HStack gap={3} vAlign="center">
              <Status variant={now.on ? "success" : "neutral"} label={now.on ? "켜져 있어요" : "꺼져 있어요"} />
              <Button label={now.on ? "문서 검증 끄기" : "문서 검증 켜기"} variant={now.on ? "secondary" : "primary"} isDisabled={busy} onClick={() => act("set_check", { on: !now.on }, now.on ? "문서 검증을 껐어요" : "문서 검증을 켰어요")} />
            </HStack>
          )}
          <VStack gap={3}>
            <Heading level={3}>국세청 인증키</Heading>
            {now && <Status variant={now.key ? "success" : "neutral"} label={now.key ? "인증키가 저장돼 있어요" : "인증키가 없어요"} />}
            <VStack gap={1}>
              <Text>1. 인터넷이 되는 브라우저에서 공공데이터포털(www.data.go.kr)에 로그인하세요.</Text>
              <Text>2. "국세청_사업자등록정보 진위확인 및 상태조회 서비스"를 찾아 [활용신청]을 누르세요. 무료이고 자동으로 승인돼요.</Text>
              <Text>3. 발급된 일반 인증키를 복사해 아래에 붙여 넣으세요.</Text>
              <Text type="supporting">2027-01-02에 공공데이터포털에서 확인한 안내예요. 다른 공식 사이트 확인은 인증키 없이 쓸 수 있어요.</Text>
            </VStack>
            <TextInput label={now?.key ? "새 인증키" : "인증키"} type="password" autoComplete="new-password" value={key} onChange={setKey} onEnter={saveKey} description="이 PC에서만 열리게 잠가서 저장하고, 저장한 뒤에는 다시 보이지 않아요" />
            <HStack gap={2}>
              <Button label="인증키 저장" isDisabled={busy} onClick={saveKey} />
              {now?.key && <Button label="인증키 삭제" isDisabled={busy} onClick={() => act("set_check_key", { key: "" }, "인증키를 지웠어요")} />}
            </HStack>
          </VStack>
        </VStack>
      </LayoutContent>
    </Layout>
  );
}
