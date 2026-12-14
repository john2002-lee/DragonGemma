"""v1 라우터 통합."""

from fastapi import APIRouter

from app.api.v1.endpoints import admin, payments, saju, saju_shares, talismans, visits

api_router = APIRouter()
# 접속 기록은 **일반 사용자 경로**다 — 모든 방문자가 부르고 관리자 키가 없다.
# 조회(`GET /admin/visits`)만 아래 관리자 라우터에 있다 (endpoints/visits.py 주석).
api_router.include_router(visits.router)
# 사주 라우터는 **아무것도 저장하지 않는다** — 소유자 헤더도 받지 않는다
# (endpoints/saju.py 모듈 주석). 유료 주문만 결제 확인 뒤 저장된다.
api_router.include_router(saju.router)
# **위 문장의 유일한 예외다.** 결과 공유 링크는 여덟 글자와 무료 요약을 7일간
# 저장한다 — 공유 버튼을 누른 사람의 것만, 그때만. 무료 경로의 "저장하지 않는다"
# 를 의도적으로 깨는 자리라 같은 파일에 두지 않았다
# (endpoints/saju_shares.py · models/saju_share.py 모듈 주석).
api_router.include_router(saju_shares.router)
# 디지털 부적 판매. 사주와 같은 결제 키를 쓰지만 **로직은 따로다** — 주문에
# 개인정보가 없고, 원본은 결제가 확인된 토큰으로만 나간다(endpoints/talismans.py).
api_router.include_router(talismans.router)
# 포트원 웹훅. 포트원 서버가 직접 부르고 헤더 서명으로 인증한다(endpoints/payments.py).
api_router.include_router(payments.router)
# 관리자 라우터는 **전체가 X-Admin-Key 로 잠겨 있다** (endpoints/admin.py 모듈 주석).
api_router.include_router(admin.router)
