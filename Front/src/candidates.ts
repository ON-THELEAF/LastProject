// "다르게 읽은 값" 버튼에 보일 값. 앞에 붙은 칸 이름("주소 서울시…")만 떼어 보인다: 누르면 그대로 확정되기 때문이다.
// 엔진이 만든 후보와 판정은 그대로 두고, 화면에 보일 때만 뗀다
export function shownCandidates(f: { label: string; value: string; candidates?: string[] }): string[] {
  const shown = (f.candidates ?? []).map((c) => withoutLabel(c, f.label));
  return [...new Set(shown)].filter((c) => c && c !== f.value);
}

function withoutLabel(value: string, label: string): string {
  const part = label.split("_").at(-1)!; // "후견인_주소" → "주소"
  const names = [label.replaceAll("_", " "), part, part.split(" ").at(-1)!];
  for (const name of names) {
    const letters = [...name.replace(/\s/g, "")].map((ch) => ch.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (letters.length < 2) continue; // 한 글자 이름("년")은 값의 앞 글자와 헷갈린다
    const rest = new RegExp(`^\\s*${letters.join("\\s*")}(?:\\s*[:：]|\\s)\\s*(.*\\S)\\s*$`, "s").exec(value)?.[1];
    if (rest && /[^\s:：]/.test(rest)) return rest;
  }
  return value;
}
