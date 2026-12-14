# PortOne V2 + KPN 카드 결제 연동

## Context
사주·운세 업종은 포트원 안내상 KG이니시스 입점불가, KPN(한국결제네트웍스)은 "심사 후 확인가능".
KPN 은 계약 전에도 포트원 **테스트 채널**(MID `merchantest6`)로 연동·개발할 수 있다.
지금 결제는 스텁이다(확인 팝업 → 바로 `paid`). 이 스텁 자리에 포트원 결제창 + 서버 검증을 끼운다.
배포는 하지 않는다(사용자 지시: "일단 배포는 중단").

## 설계
- **paymentId = 주문 id**(`uuid4().hex`, 32자 영숫자 → KPN 규칙 "영문·숫자만" 충족). DB 변경 없음.
- **모드 설정** `PAYMENT_PROVIDER`: `portone`(기본) | `stub`.
  - 기본이 `portone` 인 이유: 설정을 빠뜨린 서버가 공짜로 파는 일이 없게(키 없으면 판매 꺼짐).
  - `stub` 은 명시해야 켜진다(PG 계약 전 운영·개발용). `deploy/env.yaml` 은 계약 전까지 `stub`.
- `saju_payment_enabled` = 토큰 비밀키 AND (stub OR 포트원 4값 중 store_id·channel_key·api_secret 있음).
- **주문 생성 응답**에 `checkout: {store_id, channel_key} | null` — 프런트가 모드를 서버에서 받는다(단일 출처).
- **승인(confirm)**: 요청은 그대로 `{order_id}`. portone 모드면 서버가 `GET /payments/{order_id}` 로 확인:
  - 조회 실패(네트워크·5xx·인증 오류) → 503 `payment_verification_unavailable`, 주문은 pending 유지(재시도 가능).
  - PAID 가 아님(없음·READY·FAILED·CANCELLED 등) → 409 기존 "결제가 완료되지 않았습니다".
  - PAID 인데 금액·통화(KRW)·채널키 불일치 → `needs_attention` + 409(사람이 대조. 자동 환불 없음).
  - PAID 일치 → `mark_paid(order, payment_key=order_id)` → 기존 전달 흐름.
  - 채널키 대조 이유: 공개된 테스트 채널키로 결제해 실 상품을 받는 경로를 막는다.
- **웹훅** `POST /api/v1/payments/portone/webhook`: 공식 SDK `webhook.verify`(Standard Webhooks) →
  `Transaction.Paid` 면 같은 confirm 을 부른다(멱등). 서명 실패 400, 시크릿 미설정 503, 조회 불가 503(포트원이 재전송),
  모르는 주문·다른 이벤트 200.
- 서버 SDK: `portone-server-sdk`(공식, 의존성 httpx). 래퍼 `app/integrations/payment/portone.py` 가 결과를
  `PaymentLookup` 으로 옮기고 예외를 "미상" 으로 접는다. 서비스는 SDK 를 모른다.
- **프런트**: `@portone/browser-sdk/v2` `requestPayment({storeId, channelKey, paymentId, orderName, totalAmount,
  currency:"KRW", payMethod:"CARD", redirectUrl, forceRedirect:true})`.
  - `forceRedirect` 로 PC·모바일 모두 완료 페이지로 돌아온다 → 승인 경로가 하나.
  - 완료 페이지 `/saju/pay/complete`, `/talisman/pay/complete`: `code` 있으면 실패/취소 안내, 없으면 승인 → 리포트/다운로드.
  - 쿼리 해석은 순수 함수(`parsePaymentRedirect`)로 테스트.
  - stub 모드(`checkout` null)는 기존 팝업 흐름 유지.
  - 사주 분석 이벤트 `checkout_opened`·`payment_confirmed`·`trackRevenue` 는 **portone 모드에서만** 되살린다.
- 고객 정보(이름·전화·이메일): KPN 카드 일반결제 문서에 필수 조건 없음 → 받지 않는다.

## 손대지 않는 것
- 약관·개인정보처리방침·심사 설명서(PG 계약 확정 후 별도).
- 운영 배포, `dragongemma-back` 분리.

## 검증
- back: pytest(신규 단위 테스트 포함) + ruff. front: test, tsc, lint, build.
- 로컬 E2E: 사용자가 테스트 채널 키를 `.env` 에 넣으면 테스트 결제 → 리포트·다운로드까지. 키가 없으면 stub 모드 회귀만 확인.
- code-reviewer 리뷰.
