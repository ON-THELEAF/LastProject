import { HStack } from "@astryxdesign/core/HStack";
import { StatusDot, type StatusDotVariant } from "@astryxdesign/core/StatusDot";

export type Screen =
  | "home"
  | "reader"
  | "pick"
  | "verify"
  | "check"
  | "export"
  | "documents"
  | "register"
  | "admin"
  | "audit"
  | "builder";

export type Go = (s: Screen) => void;

// 상태는 색 점과 글자로 같이 보인다(색만으로 구분하지 않는다)
export function Status({ variant, label }: { variant: StatusDotVariant; label: string }) {
  return (
    <HStack gap={1} vAlign="center" className="status">
      <StatusDot variant={variant} label={label} />
      <span aria-hidden>{label}</span>
    </HStack>
  );
}
