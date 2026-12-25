import { useState } from "react";
import { Button } from "@astryxdesign/core/Button";
import { CheckboxInput } from "@astryxdesign/core/CheckboxInput";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Grid } from "@astryxdesign/core/Grid";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent, LayoutFooter } from "@astryxdesign/core/Layout";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import type { Doc } from "./api";
import type { ReaderStore } from "./store";
import type { Go } from "./ui";

// 읽은 뒤 칸 고르기(FEAT-025): 같은 종류의 문서는 한 번에 고른다
export function Pick({ go, store }: { go: Go; store: ReaderStore }) {
  const [off, setOff] = useState(store.unpicked); // 문서 종류 → 뺀 칸(지난번에 뺀 칸은 미리 빼 둔다)
  const groups = new Map<string, Doc[]>();
  for (const d of store.toPick) groups.set(d.doc_name, [...(groups.get(d.doc_name) ?? []), d]);
  const offOf = (name: string) => off[name] ?? [];
  const kept = (d: Doc) => d.fields.filter((f) => !offOf(d.doc_name).includes(f.key)).map((f) => f.key);

  if (!groups.size)
    return <EmptyState title="칸을 고를 문서가 없어요" actions={<Button label="문서 읽기로 가기" onClick={() => go("reader")} />} />;

  const empty = store.toPick.some((d) => d.fields.length > 0 && !kept(d).length);
  const next = () => {
    const names = [...new Set(store.toPick.filter((d) => !d.new_type).map((d) => d.doc_name))];
    store.pick(Object.fromEntries(store.toPick.map((d) => [d.json_path, kept(d)])), Object.fromEntries(names.map((n) => [n, offOf(n)])));
    go("verify");
  };
  return (
    <Layout
      contentWidth={960}
      content={
        <LayoutContent padding={6}>
          <VStack gap={4}>
            <VStack gap={1}>
              <Heading level={2}>필요한 칸 고르기</Heading>
              <Text color="secondary">고른 칸만 결과에 남아요. 뺀 칸은 다시 읽어야 볼 수 있어요. 고른 칸은 양식마다 기억해 다음에 미리 체크해 둬요.</Text>
            </VStack>
            {[...groups].map(([name, docs]) => {
              const fields = [...new Map(docs.flatMap((d) => d.fields.map((f) => [f.key, f.label] as const)))];
              const out = offOf(name).filter((k) => fields.some(([key]) => key === k));
              return (
                <VStack key={name} gap={3}>
                    <HStack hAlign="between" vAlign="center">
                      <Heading level={3}>
                        {name} · {docs.length}건
                      </Heading>
                      <CheckboxInput
                        label={`모든 칸 (${fields.length - out.length}/${fields.length})`}
                        value={out.length === 0 ? true : out.length === fields.length ? false : "indeterminate"}
                        onChange={() => setOff({ ...off, [name]: out.length ? [] : fields.map(([k]) => k) })}
                      />
                    </HStack>
                    <Grid columns={3} gap={2}>
                      {fields.map(([key, label]) => (
                        <CheckboxInput
                          key={key}
                          label={label}
                          value={!out.includes(key)}
                          onChange={(on) => setOff({ ...off, [name]: on ? out.filter((k) => k !== key) : [...out, key] })}
                        />
                      ))}
                    </Grid>
                  </VStack>
              );
            })}
          </VStack>
        </LayoutContent>
      }
      footer={
        <LayoutFooter hasDivider padding={3}>
          <HStack hAlign="end" vAlign="center" gap={3}>
            {empty && <Text>문서 종류마다 칸을 하나 이상 고르세요.</Text>}
            <Button label="확인 화면으로" variant="primary" isDisabled={empty} onClick={next} />
          </HStack>
        </LayoutFooter>
      }
    />
  );
}
