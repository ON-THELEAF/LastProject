import { useState } from "react";
import { ClickableCard } from "@astryxdesign/core/ClickableCard";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Grid } from "@astryxdesign/core/Grid";
import { Heading } from "@astryxdesign/core/Heading";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import type { Go } from "./ui";

const STEPS = [
  ["01 파일 넣기", "PDF나 이미지를 끌어다 놓아요"],
  ["02 확인", "확인 필요 칸만 문서와 견줘 봐요"],
  ["03 내보내기", "엑셀 파일로 저장해요"],
];

export function Home({ go, route }: { go: Go; route: (files: File[]) => Promise<string | void> }) {
  const [error, setError] = useState("");
  return (
    <Layout contentWidth={960}>
      <LayoutContent padding={6}>
        <VStack gap={6}>
          <VStack gap={1}>
            <Heading level={1}>어떤 문서를 읽을까요?</Heading>
            <Text color="secondary">파일은 인터넷으로 보내지 않고 사무실 안에서만 처리해요.</Text>
          </VStack>
          <FileInput
            label="파일 놓는 곳"
            isLabelHidden
            mode="dropzone"
            isMultiple
            value={null}
            placeholder="파일을 끌어다 놓거나 눌러서 고르세요"
            status={error ? { type: "error", message: error } : undefined}
            onChange={async (files) => files && setError((await route([files].flat())) ?? "")}
          />
          <Text color="secondary">PDF·PNG·JPG를 넣으면 문서 읽기로, CSV·TXT·XLSX를 넣으면 문서 만들기로 이동해요.</Text>
          <Grid columns={2} gap={4}>
            <ClickableCard label="문서 읽기" onClick={() => go("reader")}>
              <VStack gap={1}>
                <Heading level={3}>문서 읽기</Heading>
                <Text color="secondary">문서에서 필요한 값을 읽고 확인해 엑셀로 내보내요.</Text>
              </VStack>
            </ClickableCard>
            <ClickableCard label="문서 만들기" onClick={() => go("builder")}>
              <VStack gap={1}>
                <Heading level={3}>문서 만들기</Heading>
                <Text color="secondary">표 데이터로 워드 양식을 채워 한 번에 여러 장 만들어요.</Text>
              </VStack>
            </ClickableCard>
          </Grid>
          <Grid columns={3} gap={4}>
            {STEPS.map(([title, text]) => (
              <VStack key={title} gap={0.5}>
                <Text type="label">{title}</Text>
                <Text color="secondary">{text}</Text>
              </VStack>
            ))}
          </Grid>
        </VStack>
      </LayoutContent>
    </Layout>
  );
}
