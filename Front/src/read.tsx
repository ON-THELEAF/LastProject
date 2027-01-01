import { useState } from "react";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { Dialog } from "@astryxdesign/core/Dialog";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { Spinner } from "@astryxdesign/core/Spinner";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { report } from "./api";
import { MyResults } from "./saved";
import type { ReaderStore } from "./store";
import { Status, type Go } from "./ui";

export function Reader({ go, store, blocked }: { go: Go; store: ReaderStore; blocked: string }) {
  const todo = store.todo.length;
  const [groups, setGroups] = useState<string[][] | null>(null); // 확인받을 묶음(창이 열려 있을 때만)
  const [split, setSplit] = useState<string[]>([]); // 묶음을 푼 파일
  const [stopping, setStopping] = useState<{ path: string; name: string } | null>(null); // 취소를 물은 때 읽던 문서
  const { order } = store;
  const nameOf = (path: string) => store.waiting.find((w) => w.path === path)?.name ?? store.docs.find((d) => d.files[0] === path)?.source.join(", ") ?? "";

  const begin = async () => {
    try {
      const all = await store.previewGroups();
      if (all.every((g) => g.length === 1)) return store.start(all);
      setSplit([]);
      setGroups(all);
    } catch (err) {
      report(err);
    }
  };
  const cancel = () => (order.length > 1 ? setStopping({ path: order[0], name: nameOf(order[0]) }) : store.cancel());
  const { toPick, docs, failed, waiting, reading } = store;
  return (
    <Layout contentWidth={960}>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <HStack hAlign="between" vAlign="center">
            <Heading level={2}>문서 읽기</Heading>
            <HStack gap={2}>
              {reading && <Button label="읽기 취소" onClick={cancel} />}
              <Button
                label={todo ? `읽기 시작 (${todo}개)` : "읽기 시작"}
                variant={toPick.length && !todo ? "secondary" : "primary"}
                isDisabled={!todo || !!blocked}
                onClick={begin}
              />
            </HStack>
          </HStack>
          {blocked && <Banner status="error" title="지금은 문서를 읽을 수 없어요" description={blocked} />}
          {reading && <Banner status="info" icon={<Spinner />} title={store.ahead ? "차례를 기다리는 중이에요" : "문서를 읽는 중이에요"} description={store.progress || "잠시만 기다려 주세요"} />}
          {!reading && toPick.length > 0 && (
            <Banner
              status="success"
              title={`${toPick.length}건을 읽었어요`}
              description="필요한 칸을 고르면 확인 화면으로 넘어가요."
              endContent={<Button label="칸 고르기" variant="primary" onClick={() => go("pick")} />}
            />
          )}
          <FileInput
            label="읽을 파일 넣기"
            isLabelHidden
            mode="dropzone"
            isMultiple
            accept=".pdf,.png,.jpg,.jpeg,.docx"
            value={null}
            placeholder="PDF·PNG·JPG 파일을 끌어다 놓거나 눌러서 고르세요"
            onChange={(files) => files && store.addFiles([files].flat())}
          />
          <List hasDividers header={<Text type="label">문서 목록</Text>}>
            {waiting.map((w) => (
              <ListItem
                key={w.path}
                label={w.name}
                description={w.reading && w.group !== w.path ? `${nameOf(w.group)} 문서와 한 문서로 읽어요` : undefined}
                endContent={
                  w.reading ? (
                    <Status variant={order.indexOf(w.group) || store.ahead ? "neutral" : "accent"} label={order.indexOf(w.group) ? `대기 ${order.indexOf(w.group)}번째` : store.ahead ? "대기" : "읽는 중"} />
                  ) : (
                    <HStack gap={2} vAlign="center">
                      <Status variant="neutral" label="읽기 전" />
                      <Button label="빼기" size="sm" variant="ghost" onClick={() => store.removeWaiting(w.path)} />
                    </HStack>
                  )
                }
              />
            ))}
            {toPick.map((d) => (
              <ListItem key={d.json_path} label={d.source.join(", ")} description={d.doc_name} endContent={<Status variant="success" label="읽음" />} />
            ))}
            {docs.map((d) => (
              <ListItem key={d.json_path} label={d.source.join(", ")} description={d.doc_name} onClick={() => go("verify")} endContent={store.rereading.includes(d.json_path) ? <Status variant={store.ahead ? "neutral" : "accent"} label={store.ahead ? "다시 읽기 대기" : "다시 읽는 중"} /> : <Status variant="success" label="확인 화면에 있음" />} />
            ))}
            {failed.map((f, i) => (
              <ListItem key={`${f.name}-${i}`} label={f.name} description={<Text type="supporting">{f.reason}</Text>} endContent={<Status variant="error" label="읽지 못함" />} />
            ))}
          </List>
          {!waiting.length && !toPick.length && !docs.length && !failed.length && <Text color="secondary">아직 넣은 파일이 없어요.</Text>}
          <MyResults
            shown={toPick.length + docs.length}
            onOpen={(doc) => {
              store.reopen(doc);
              go("verify");
            }}
            onDeleted={store.forget}
          />
        </VStack>
        <Dialog isOpen={!!groups} onOpenChange={(open) => !open && setGroups(null)} width={520} padding={4}>
          <VStack gap={4}>
            <VStack gap={1}>
              <Heading level={3}>한 문서로 묶어 읽을까요?</Heading>
              <Text color="secondary">파일 이름의 쪽 번호(_p1, _p2)가 이어져요. 서로 다른 문서면 체크를 푸세요. 푼 이미지는 하나씩 따로 읽어요.</Text>
            </VStack>
            {groups
              ?.filter((g) => g.length > 1)
              .map((g) => (
                <CheckboxInput
                  key={g[0]}
                  label={`${g.length}쪽을 한 문서로 읽기`}
                  description={g.map(nameOf).join(", ")}
                  value={!split.includes(g[0])}
                  onChange={(on) => setSplit(on ? split.filter((p) => !g.includes(p)) : [...split, ...g])}
                />
              ))}
            <HStack gap={2} hAlign="end">
              <Button label="닫기" onClick={() => setGroups(null)} />
              <Button
                label="읽기 시작"
                variant="primary"
                onClick={() => {
                  store.start(groups!, split);
                  setGroups(null);
                }}
              />
            </HStack>
          </VStack>
        </Dialog>
        <Dialog isOpen={!!stopping} onOpenChange={(open) => !open && setStopping(null)} width={480} padding={4}>
          <VStack gap={4}>
            <VStack gap={1}>
              <Heading level={3}>{store.ahead ? "기다리는 문서를 모두 취소할까요?" : "대기 중인 문서도 취소할까요?"}</Heading>
              <Text>{store.ahead ? "맨 앞 문서" : "지금 읽는 문서"}: {stopping?.name}</Text>
              <Text color="secondary">대기 중인 문서 {store.ahead ? order.length : order.length - 1}건. 이미 읽은 결과는 남고, 취소한 파일은 "읽기 전"으로 돌아가요.</Text>
            </VStack>
            <HStack gap={2} hAlign="end">
              <Button label={store.ahead ? "계속 기다리기" : "계속 읽기"} variant="ghost" onClick={() => setStopping(null)} />
              <Button
                label="모두 취소"
                onClick={() => {
                  store.cancel();
                  setStopping(null);
                }}
              />
              <Button
                label={store.ahead ? "맨 앞 문서만 취소" : "지금 문서만 취소"}
                variant="primary"
                onClick={() => {
                  store.cancelOne(stopping!.path);
                  setStopping(null);
                }}
              />
            </HStack>
          </VStack>
        </Dialog>
      </LayoutContent>
    </Layout>
  );
}
