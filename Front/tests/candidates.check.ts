// 후보 값에서 칸 이름 떼기 확인: node tests/candidates.check.ts (tests/test_front_box.py가 함께 돌린다)
import assert from "node:assert/strict";
import { shownCandidates } from "../src/candidates.ts";

// 합성 문서를 AI가 읽은 결과에서 칸 이름이 섞였던 후보 13개: [칸 이름, 지금 값, 후보]
const MIXED: [string, string, string][] = [
  ["주소", "대구광역시 수성구 달구벌대로 615", "주소 대구광역시 수성구 달구벌대로 615"],
  ["후견인_주소", "인천광역시 연수구 컨벤시아대로 396", "주소 인천광역시 연수구 컨벤시아대로 396"],
  ["주소", "충청북도 청주시 흥덕구 오송생명로 76, 25층", "주소 충청북도 청주시 흥덕구 오송생명로 76, 25층"],
  ["후견인 주소", "경기도 수원시 팔달구 효원로 112", "주소 경기도 수원시 팔달구 효원로 112"],
  ["주소", "제주특별자치도 제주시 연북로 300,14층", "주소 제주특별자치도 제주시 연복로 300, 14층"],
  ["재발급사유", "갱신", "재발급사유 □ 허순 □ 강신"],
  ["주소", "제주특별자치도 제주시 연북로 622 116동 527호", "주소 제주특별자치도 제주시 연복로 622 116동 527호"],
  ["소재지", "경기도 수원시 팔달구 효원로 453, 26층", "소재지 경기도 수원시 팔달구 효원로 453, 26층"],
  ["주소", "서울특별시 강남구 테헤란로 323", "주소 서울특별시 강남구 테헤란로 323"],
  ["생년월일", "생년월일\n1995.5.7.", "생년월일\n1995.5.7."],
  ["주소", "충청북도 청주시 흥덕구 오송생명로 482 107동 285호", "주소 충청북도 청주시 흥덕구 오송생명로 482 107동 285호"],
  ["소재지", "부산광역시 해운대구 센팀중앙로 583,28층", "소재지 부산광역시 해운대구 센텀중앙로 583, 28층"],
  ["소재지", "강원특별자치도 원주시 시청로 508, 14층", "소재지 강원특별자치도 원주시 시청로 508, 14층"],
];
assert.equal(MIXED.length, 13);
for (const [label, value, c] of MIXED) {
  const word = label.split(/[_ ]/).at(-1)!;
  const want = c.slice(word.length).trim();
  assert.deepEqual(shownCandidates({ label, value, candidates: [c] }), want === value ? [] : [want], c);
}

const shown = (label: string, value: string, ...candidates: string[]) => shownCandidates({ label, value, candidates });
assert.deepEqual(shown("신청인 성명", "김선", "신청인 성명: 김준"), ["김준"]); // 긴 이름부터 뗀다
assert.deepEqual(shown("성명", "김선", "성 명 : 김준"), ["김준"]);
assert.deepEqual(shown("주소", "", "주소지 확인", "주소", "주소 ", "주소:"), ["주소지 확인", "주소", "주소 ", "주소:"]); // 띄어쓰기·쌍점이 없거나 남는 값이 없으면 그대로
assert.deepEqual(shown("주소", "", "서울 주소 1"), ["서울 주소 1"]); // 앞에 붙은 것만
assert.deepEqual(shown("년", "", "년 월 일"), ["년 월 일"]); // 한 글자 이름은 값과 헷갈린다
assert.deepEqual(shown("금액(원)", "", "금액(원) 500"), ["500"]);
assert.deepEqual(shown("주소", "가", "주소 나", "나", "가", ""), ["나"]); // 같은 후보는 한 번, 지금 값과 빈 값은 뺀다
assert.deepEqual(shownCandidates({ label: "주소", value: "가" }), []);
console.log("후보 값 확인 끝");
