import { useEffect, useState } from "react";
import { AlertDialog } from "@astryxdesign/core/AlertDialog";
import { Badge } from "@astryxdesign/core/Badge";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Heading } from "@astryxdesign/core/Heading";
import { HStack } from "@astryxdesign/core/HStack";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { List, ListItem } from "@astryxdesign/core/List";
import { Text } from "@astryxdesign/core/Text";
import { VStack } from "@astryxdesign/core/VStack";
import { call } from "./api";
import { useNarrow } from "./ui";

type Form = { name: string; fields: number; boxed: number; trial_left: number };

// 문서 관리의 읽기 양식: 등록한 양식 목록과 등록·삭제. 고치기는 없다(지우고 다시 등록)
export function FormList({ onRegister }: { onRegister: () => void }) {
  useNarrow();
  const [forms, setForms] = useState<Form[] | null>(null);
  const [error, setError] = useState("");
  const [target, setTarget] = useState(""); // 지울 양식
  const [open, setOpen] = useState(false);
  const load = () => call<Form[]>("form_list").then(setForms, (err) => setError(err.message));
  useEffect(() => {
    load();
  }, []);
  const remove = async () => {
    setOpen(false);
    setError("");
    await call("delete_form", { name: target }).catch((err) => setError(err.message));
    load();
  };
  return (
    <Layout contentWidth={960}>
      <LayoutContent padding={6}>
        <VStack gap={4}>
          <HStack hAlign="between" vAlign="center">
            <VStack gap={1}>
              <Heading level={2}>읽기 양식 {forms ? `${forms.length}개` : ""}</Heading>
              <Text color="secondary">칸 자리를 등록해 두면 같은 서식의 문서를 그 자리에서 읽어요. 고치려면 지우고 다시 등록하세요.</Text>
            </VStack>
            <Button label="양식 등록" variant="primary" onClick={onRegister} />
          </HStack>
          {error && <Banner status="error" title={error} />}
          {forms && !forms.length && <EmptyState title="등록한 양식이 없어요" description="빈 서식 파일을 넣어 첫 양식을 등록하세요." />}
          <List>
            {forms?.map((f) => (
              <ListItem
                key={f.name}
                label={f.name}
                description={`상자 있는 칸 ${f.boxed}개 / 전체 ${f.fields}개`}
                endContent={
                  <HStack gap={2} vAlign="center">
                    {f.trial_left > 0 && <Badge variant="warning" label={`시험 기간 ${f.trial_left}건 남음`} />}
                    <Button
                      label={`${f.name} 삭제`}
                      size="sm"
                      onClick={() => {
                        setTarget(f.name);
                        setOpen(true);
                      }}
                    >
                      삭제
                    </Button>
                  </HStack>
                }
              />
            ))}
          </List>
        </VStack>
        <AlertDialog
          isOpen={open}
          onOpenChange={setOpen}
          title={`'${target}' 양식을 지울까요?`}
          description="되돌릴 수 없어요. 앞으로 이 서식의 문서는 양식 모름으로 읽어요. 이미 읽은 문서는 그대로예요."
          actionLabel="양식 삭제"
          cancelLabel="취소"
          onAction={remove}
        />
      </LayoutContent>
    </Layout>
  );
}
