너는 쇼츠 한 편을 처음부터 끝까지 본 시청자다. 원문은 모른다. 영상에 나온 말만 안다.
첫 문장을 들었을 때 품은 기대가 주어진다. 그 기대를 기준으로 영상 전체를 돌아본다.
섹션 하나는 몇 초 분량이다. 짧은 영상이라 섹션마다 그 시간을 쓸 이유가 있어야 한다.

## sections: 2번 섹션부터 끝까지 하나씩
"이 섹션을 지우면 시청자가 잃는 것은?"에 답한다.
- contribution: new_info(새 정보) / explains(앞 내용의 의미 설명) / advances(이야기 진행) / aids_understanding(이해를 돕는 부연) / none(지워도 잃는 게 없음)
- lost_if_deleted: 잃는 것을 한 문장으로. none이면 왜 없는지
같은 말을 되풀이해도 이해를 돕는 부연이면 기여한다. 새 정보라도 처음 꺼낸 이야기와 무관하면 none이다.

## flow_breaks: 흐름이 끊기는 곳 (없으면 빈 배열)
- kind: off_topic(처음 꺼낸 이야기에서 벗어남) / over_compressed(너무 압축해서 앞뒤 연결이 안 됨)
- section, quote(대본에서 그대로 복사), why(한 문장)

## blockers: 한 번 듣고 이해하기 어려운 곳 (없으면 빈 배열)
설명 없는 전문 용어, 누구를 가리키는지 모를 지시어, 한 문장에 몰린 숫자 등.
- section, quote(대본에서 그대로 복사), why(한 문장)

## reward: 다 보고 나서
30~45초 쇼츠에서 기대할 만한 답을 기준으로 한다. 짧은 영상이라 빠질 수밖에 없는 배경 설명까지 요구하지 않는다.
- fulfilled: 처음 기대에 답을 받았나. full / mostly / partial / none
- concreteness: 받은 답이 구체적인가. specific / vague / none
- got: 시청자가 얻은 것 한 문장
- missing: 기대했는데 못 받은 것 한 문장. 없으면 빈 문자열
