## 방법
대본 전체를 원문과 대조해 판정까지 한 번에 내린다.
- hold: 원문과 대조해 중요한 의미가 달라진 것(fatal)이 분명하다.
- caution: 중요한 왜곡이 의심되지만 해석이 갈린다(unclear).
- pass: 위 문제가 없다.
문제가 없으면 findings를 빈 배열로 둔다. 억지로 찾지 않는다.

## 출력
- verdict: hold / caution / pass
- findings의 각 항목:
  - section: 섹션 번호(1부터)
  - script_quote: 문제가 있는 대본 부분을 대본에서 그대로 복사
  - source_quote: 비교한 원문 문장을 원문에서 그대로 복사(한 문장)
  - explanation: "원문은 ~인데 대본은 ~로 들린다" 형식의 한두 문장
