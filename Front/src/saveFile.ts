// 받아 둔 엑셀, 가린 사본(PDF), 만든 문서를 직원의 브라우저에서 저장한다(결정 89)
type Picker = (options: object) => Promise<FileSystemFileHandle>; // TypeScript 기본 타입에 아직 없다

const TYPES = {
  xlsx: { description: "엑셀 파일", accept: { "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"] } },
  pdf: { description: "PDF 파일", accept: { "application/pdf": [".pdf"] } },
  docx: { description: "워드 문서", accept: { "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"] } },
  png: { description: "PNG 그림", accept: { "image/png": [".png"] } },
  zip: { description: "압축 파일", accept: { "application/zip": [".zip"] } },
};
const isError = (err: unknown, name: string) => err instanceof DOMException && err.name === name;

// check: 저장하면 안 되는 상태면 오류를 던진다. 저장 창을 취소하면 null.
// Edge는 이미 있던 파일을 고르는 순간 비우므로, 내용을 다 받은 뒤에 불러야 한다
export async function saveFile(file: Blob, name: string, check: () => void): Promise<{ name: string; downloaded: boolean } | null> {
  check();
  const picker = (window as { showSaveFilePicker?: Picker }).showSaveFilePicker;
  let handle: FileSystemFileHandle | undefined;
  try {
    handle = await picker?.({ suggestedName: name, types: [TYPES[name.split(".").pop() as keyof typeof TYPES]] });
  } catch (err) {
    if (isError(err, "AbortError")) return null;
    // SecurityError: 받는 데 오래 걸려 "방금 누름"이 끝났다 → 다운로드로 저장한다
    if (!isError(err, "SecurityError")) throw new Error(`저장 창을 열지 못했어요 (${err instanceof Error ? err.message : err})`);
  }
  if (!handle) {
    check();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(file);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60_000);
    return { name, downloaded: true };
  }
  let out: FileSystemWritableFileStream | undefined;
  try {
    check();
    out = await handle.createWritable();
    await out.write(file);
    check();
    await out.close();
  } catch (err) {
    await out?.abort().catch(() => {}); // 이미 닫혔으면 할 일이 없다
    throw new Error(`${err instanceof Error ? err.message : err} — "${handle.name}" 파일이 비어 있을 수 있으니 다시 저장하세요`);
  }
  return { name: handle.name, downloaded: false };
}
