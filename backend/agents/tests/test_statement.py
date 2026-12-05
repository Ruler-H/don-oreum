"""거래 내역 파일 읽기·분류·분석 (agents.statement, agents.categorize). Gemini 는 mock 한다."""

import csv
import io
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest

from agents import categorize, statement
from agents.llm import LLMError
from agents.schemas import CategoryInput, LeakType, StatementTx
from agents.statement import StatementError

START = datetime(2026, 9, 1)


def card_csv(rows: list[tuple[str, str, str, str]], *, title: str = "신용카드 이용내역") -> bytes:
    """카드사 내보내기 모양: 제목 줄·빈 줄 → 머리글 → 거래 → 합계 줄 (EUC-KR)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([title])
    w.writerow([])
    w.writerow(["이용일시", "가맹점명", "이용금액(원)", "승인구분"])
    for row in rows:
        w.writerow(row)
    w.writerow(["합계", "", "999,999", ""])
    return out.getvalue().encode("cp949")


def bank_csv(rows: list[tuple[str, str, str, str, str]]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["거래일자", "거래시간", "적요", "출금액", "입금액"])
    for row in rows:
        w.writerow(row)
    return out.getvalue().encode("utf-8-sig")


def month_of_card(days: int = 30) -> list[tuple[str, str, str, str]]:
    """한 달 남짓 카드 거래: 매주 심야 배달 2번, 평일 아침 카페."""
    rows = []
    for d in range(days):
        day = START + timedelta(days=d)
        if d % 7 in (1, 4):
            rows.append((f"{day:%Y.%m.%d} 23:10", "배달의민족 치킨", "24,000", "승인"))
        if d % 7 < 5:
            rows.append((f"{day:%Y.%m.%d} 08:40", "스타벅스 노형점", "4,500", "승인"))
    return rows


def read(*files: tuple[str, bytes]):
    return statement.read_files(list(files), use_llm=False)


# ---------------------------------------------------------------------------
# 분류
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("merchant", "expected"),
    [
        ("쿠팡이츠 마라탕", ("식비", "배달")),  # 쿠팡(쇼핑)보다 먼저
        ("쿠팡", ("쇼핑", "온라인")),
        ("스타벅스 노형점", ("카페", "커피")),  # 음악 '벅스' 가 아니라
        ("벅스뮤직", ("구독", "음악")),
        ("KT 통신요금", ("통신", "휴대폰")),
        ("KTX 서울-부산", ("교통", "대중교통")),  # 'KT' 가 단어 안에서 맞지 않게
        ("GS25 연동점", ("식비", "편의점")),
        ("제주항공", ("교통", "항공권")),
        ("삼성카드 결제대금", categorize.CARD_BILL),
        ("청년도약계좌 적금", categorize.SAVING),
        ("홍길동", None),
    ],
)
def test_규칙_분류(merchant, expected):
    assert categorize.by_rule(merchant) == expected


def test_규칙에_없는_가맹점만_Gemini_가_목록_안에서_고른다():
    labels = categorize.MerchantLabels(
        items=[
            categorize.MerchantLabel(merchant="한라산 소주방", label="여가/문화·여가"),
            categorize.MerchantLabel(merchant="묻지 않은 곳", label="식비/외식"),
        ]
    )
    with patch.object(categorize, "generate_json", return_value=labels) as llm:
        result, ai = categorize.classify(["넷플릭스", "한라산 소주방", "모르는 가게"])

    prompt = llm.call_args.args[0]
    assert "한라산 소주방" in prompt and "넷플릭스" not in prompt  # 규칙으로 된 것은 안 보낸다
    assert result == {
        "넷플릭스": ("구독", "OTT"),
        "한라산 소주방": ("여가", "문화·여가"),
        "모르는 가게": categorize.OTHER,  # 답이 없으면 기타
    }
    assert ai == 1


def test_Gemini_가_실패하면_기타():
    with patch.object(categorize, "generate_json", side_effect=LLMError("시간 초과")):
        result, ai = categorize.classify(["모르는 가게"])

    assert result == {"모르는 가게": categorize.OTHER}
    assert ai == 0


def test_분류_목록에_없는_값은_계약이_거부한다():
    with pytest.raises(ValueError):
        categorize.MerchantLabel(merchant="x", label="투자/주식")


# ---------------------------------------------------------------------------
# 파일 읽기
# ---------------------------------------------------------------------------


def test_카드_CSV_EUC_KR_제목_줄과_합계_줄을_건너뛰고_취소는_뺀다():
    rows = month_of_card()
    rows.append(("2026.09.10 12:00", "온라인 쇼핑몰", "30,000", "취소"))
    rows.append(("2026.09.11 12:00", "온라인 쇼핑몰", "-15,000", "승인"))  # 환불

    result = read(("카드.csv", card_csv(rows)))

    assert len(result.transactions) == len(month_of_card())
    assert result.skipped_count == 2
    assert result.period_start == date(2026, 9, 1)
    assert result.months == 1
    assert result.time_known
    tx = result.transactions[0]
    assert tx.payment_method == "신용카드"
    assert tx.tx_at == datetime(2026, 9, 1, 8, 40)
    assert (tx.category, tx.subcategory) == ("카페", "커피")


def test_제목이나_파일_이름에_체크가_있으면_체크카드():
    result = read(("내역.csv", card_csv(month_of_card(), title="체크카드 이용내역")))
    assert {t.payment_method for t in result.transactions} == {"체크카드"}


def test_통장_내역은_입금과_카드대금_저축을_빼고_자동이체를_알아본다():
    rows = [
        ("2026-09-01", "09:00:00", "급여", "0", "2,300,000"),
        ("2026-09-01", "08:10:00", "노형동 원룸 임대인", "450,000", "0"),
        ("2026-09-05", "08:20:00", "자동이체 SKT 통신요금", "75,000", "0"),
        ("2026-09-15", "10:00:00", "신한카드 결제대금", "800,000", "0"),
        ("2026-09-25", "10:00:00", "청년도약계좌 적금", "500,000", "0"),
        ("2026-10-01", "08:10:00", "노형동 원룸 임대인", "450,000", "0"),
        ("2026-10-05", "08:20:00", "자동이체 SKT 통신요금", "75,000", "0"),
    ]

    result = read(("통장.csv", bank_csv(rows)))

    merchants = [t.merchant for t in result.transactions]
    assert merchants == ["노형동 원룸 임대인", "자동이체 SKT 통신요금"] * 2
    assert result.skipped_count == 2  # 카드대금, 적금 (입금은 월 수입 찾기로)
    assert result.monthly_income == 2_300_000  # 급여
    methods = {t.merchant: t.payment_method for t in result.transactions}
    assert methods["자동이체 SKT 통신요금"] == "자동이체"
    assert methods["노형동 원룸 임대인"] == "계좌이체"
    # 두 달 같은 금액 → 정기 결제
    assert all(t.is_recurring for t in result.transactions)


def test_대출_상환_보증금_큰_일회성_출금은_지출에서_빼_두고_보여_준다():
    rows = [
        ("2026-09-01", "08:10:00", "노형동 원룸 임대인", "450,000", "0"),
        ("2026-09-03", "10:00:00", "KB주택담보대출 원리금", "3,400,000", "0"),
        ("2026-09-10", "10:00:00", "전세 보증금", "1,390,000", "0"),
        ("2026-09-15", "10:00:00", "홍길동", "2,000,000", "0"),  # 이름만 있는 큰 이체
        # 대출 이자는 원금과 달리 실제로 나가는 비용이라 지출에 넣는다 (12/5)
        ("2026-09-20", "10:00:00", "대출이자 자동이체", "120,000", "0"),
        ("2026-09-30", "12:00:00", "동네 식당", "9,000", "0"),
    ]

    result = read(("통장.csv", bank_csv(rows)))

    kept = [t.merchant for t in result.transactions]
    assert kept == ["노형동 원룸 임대인", "대출이자 자동이체", "동네 식당"]
    aside = {a.tx.merchant: a.reason for a in result.set_aside}
    assert aside == {
        "KB주택담보대출 원리금": "loan",
        "전세 보증금": "deposit",
        "홍길동": "large",
    }
    assert result.monthly_spending == 579_000  # 빼 둔 출금은 미리 보기 월평균에 없다
    assert result.period_start == date(2026, 9, 1)  # 기간은 파일 전체 기준


def test_은행_적요는_거래_종류_내용은_상대방으로_읽는다():
    """신한은행 모양: 적요(체크카드·모바일·카드결제)와 내용(상대방)이 따로 있다."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["거래일자", "거래시간", "적요", "출금(원)", "입금(원)", "내용", "잔액(원)"])
    for row in [
        ("2026-11-02", "08:26:40", "자동이체", "500000", "0", "230390333103"),  # 계좌번호뿐
        ("2026-11-03", "09:00:00", "청년미래적금", "500000", "0", "230390333103"),
        ("2026-11-02", "19:35:42", "다른은행 ATM", "50000", "0", "0111573318111"),  # 현금
        ("2026-11-09", "10:00:00", "모바일", "3408000", "0", "농협은행(주)JDC"),
        ("2026-11-12", "19:26:16", "체크카드", "149669", "0", "ANTHROPIC* CLA"),
        ("2026-11-15", "10:00:00", "오픈뱅킹 이체", "50000", "0", "탐나는전"),
        ("2026-11-24", "10:00:00", "대출이자", "24910", "0", "대출이자"),
        ("2026-11-26", "10:00:00", "카드결제", "98752", "0", "신한카드"),  # 적요로 카드값
        ("2026-12-01", "12:00:00", "체크카드", "9000", "0", "동네 식당"),
        ("2026-12-02", "13:00:00", "펌뱅킹 이체", "0", "382525", "급여"),
    ]:
        w.writerow([*row, "0"])

    result = read(("신한은행_거래내역조회.csv", out.getvalue().encode("utf-8-sig")))

    kept = {t.merchant: (t.category, t.payment_method) for t in result.transactions}
    assert kept == {
        "ANTHROPIC* CLA": ("구독", "체크카드"),
        "탐나는전": ("충전", "계좌이체"),
        "0111573318111": ("현금", "계좌이체"),
        "동네 식당": ("식비", "체크카드"),
        "대출이자": ("금융", "계좌이체"),
    }
    aside = {a.tx.merchant: a.reason for a in result.set_aside}
    assert aside == {"농협은행(주)JDC": "account"}  # '농협'이 장보기(하나로마트)로 가지 않게
    # 계좌번호로 자동이체한 만 원 단위 금액은 적금일 수 있어 따로 (사용자가 고른다)
    [candidate] = result.saving_candidates
    assert (candidate.recipient, candidate.amount, candidate.auto_debit) == (
        "230390333103",
        500_000,
        True,
    )
    assert result.skipped_count == 2  # 카드결제(카드값), 청년미래적금(저축)
    assert result.monthly_income == 382_525  # 입금 '급여'는 월 수입으로
    assert result.detected_savings == ["청년미래적금"]  # 가입 중일 수 있다고 화면이 알린다
    assert result.saving_transfers_monthly == 0  # 정책 적금 납입은 '그 밖의 적금'에 넣지 않는다


def test_적금_저축_이체는_월평균을_만_원_단위로_알려_준다():
    rows = [
        ("2026-09-01", "08:00:00", "카카오뱅크 자유적금", "305,000", "0"),
        ("2026-09-15", "08:00:00", "주택청약", "100,000", "0"),
        ("2026-09-30", "12:00:00", "동네 식당", "9,000", "0"),
    ]

    result = read(("통장.csv", bank_csv(rows)))

    assert result.saving_transfers_monthly == 400_000  # 40만 5,000원 → 만 원 단위 버림
    assert [t.merchant for t in result.transactions] == ["동네 식당"]  # 지출에서는 뺀다


def test_매달_같은_금액으로_나가는_큰_출금은_고정_지출이라_남긴다():
    rows = [
        ("2026-09-01", "08:00:00", "임대인 김제주", "1,200,000", "0"),
        ("2026-10-01", "08:00:00", "임대인 김제주", "1,200,000", "0"),
        ("2026-10-02", "12:00:00", "동네 식당", "9,000", "0"),
    ]

    result = read(("통장.csv", bank_csv(rows)))

    assert [t.merchant for t in result.transactions].count("임대인 김제주") == 2
    assert result.set_aside == []


def test_미리_보기는_고른_거래로_월평균을_다시_낸다():
    rows = month_of_card()
    base = read(("카드.csv", card_csv(rows)))
    big = tx(999, 3, 3_000_000, "홍길동", "기타", "기타", method="계좌이체")

    with_big = statement.preview([*base.transactions, big])

    assert with_big.monthly_spending == base.monthly_spending + 3_000_000
    assert with_big.categories[0].category == "기타"


def test_엑셀_xlsx_날짜_칸과_시간_칸을_합친다():
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["거래일자", "거래시간", "가맹점", "승인금액"])
    for d in range(30):
        sheet.append([START + timedelta(days=d), "21:30", "배달의민족", 20_000])
    buffer = io.BytesIO()
    book.save(buffer)

    result = read(("카드.xlsx", buffer.getvalue()))

    assert len(result.transactions) == 30
    assert result.transactions[0].tx_at == datetime(2026, 9, 1, 21, 30)
    assert result.time_known


def test_옛_엑셀_xls_날짜_칸은_엑셀_일련번호를_날짜로():
    import xlwt

    book = xlwt.Workbook()
    sheet = book.add_sheet("이용내역")
    when = xlwt.easyxf(num_format_str="yyyy-mm-dd hh:mm")
    for col, title in enumerate(["이용일시", "가맹점명", "이용금액"]):
        sheet.write(1, col, title)  # 첫 줄은 제목 줄처럼 비워 둔다
    for d in range(30):
        sheet.write(d + 2, 0, START + timedelta(days=d, hours=23), when)
        sheet.write(d + 2, 1, "배달의민족")
        sheet.write(d + 2, 2, 20_000)
    buffer = io.BytesIO()
    book.save(buffer)

    result = read(("카드.xls", buffer.getvalue()))

    assert len(result.transactions) == 30
    assert result.transactions[0].tx_at == datetime(2026, 9, 1, 23, 0)
    assert result.transactions[0].amount == 20_000


def test_HTML_표를_xls_이름으로_저장한_은행_내보내기도_읽는다():
    rows = "".join(
        f"<tr><td>{START + timedelta(days=d):%Y.%m.%d}</td><td>21:{d:02d}:00</td>"
        f"<td>체크카드 배달의민족</td><td>20,000</td><td>0</td></tr>"
        for d in range(30)
    )
    html = (
        "<html><head><meta charset='euc-kr'></head><body>"
        "<table><tr><td>계좌번호 123-45</td></tr></table>"
        "<table><tr><th>거래일자</th><th>거래시간</th><th>적요</th>"
        f"<th>출금액</th><th>입금액</th></tr>{rows}</table></body></html>"
    ).encode("cp949")

    result = read(("거래내역.xls", html))

    assert len(result.transactions) == 30
    tx = result.transactions[0]
    assert tx.payment_method == "체크카드"
    assert tx.tx_at == datetime(2026, 9, 1, 21, 0)
    assert (tx.category, tx.subcategory) == ("식비", "배달")


def test_이름은_xls_여도_내용이_xlsx_면_그대로_읽는다():
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["이용일자", "가맹점명", "이용금액"])
    for d in range(30):
        book.active.append([START + timedelta(days=d), "스타벅스", 4_500])
    buffer = io.BytesIO()
    book.save(buffer)

    assert len(read(("카드.xls", buffer.getvalue())).transactions) == 30


def test_깨진_옛_엑셀은_열지_못했다고_알린다():
    with pytest.raises(StatementError, match="엑셀 파일을 열지 못했어요"):
        read(("카드.xls", b"\xd0\xcf\x11\xe0" + b"\x00" * 100))


def test_시각이_없는_내역은_심야_배달을_판정하지_않는다():
    rows = [
        (f"{START + timedelta(days=d):%Y-%m-%d}", "배달의민족", "20,000", "") for d in range(30)
    ]

    result = read(("카드.csv", card_csv(rows)))
    leaks = statement.leaks(result.transactions)

    assert not result.time_known
    assert LeakType.DELIVERY not in {leak.leak_type for leak in leaks}


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("내역.xls", b"x", "열을 찾지 못했어요"),  # 엑셀도 HTML 도 아니면 글자로 읽어 본다
        ("내역.pdf", b"x", "CSV 파일만"),
        ("내역.csv", "이름,나이\n가,1\n".encode(), "열을 찾지 못했어요"),
    ],
)
def test_읽을_수_없는_파일은_이유를_알려_준다(name, data, message):
    with pytest.raises(StatementError, match=message):
        read((name, data))


def test_한_달보다_짧은_내역은_거절한다():
    with pytest.raises(StatementError, match="한 달"):
        read(("카드.csv", card_csv(month_of_card(days=14))))


def test_파일은_세_개까지():
    file = ("카드.csv", card_csv(month_of_card()))
    with pytest.raises(StatementError, match="3개까지"):
        statement.read_files([file] * 4, use_llm=False)


def test_최근_3개월_밖의_거래는_뺀다():
    rows = month_of_card()
    rows.append(("2026.01.05 12:00", "오래된 가게", "10,000", "승인"))

    result = read(("카드.csv", card_csv(rows)))

    assert "오래된 가게" not in {t.merchant for t in result.transactions}
    assert result.skipped_count == 1


# ---------------------------------------------------------------------------
# 분석 (페르소나와 같은 함수)
# ---------------------------------------------------------------------------


def tx(i: int, day: int, amount: int, merchant: str, cat: str, sub: str, **kw) -> StatementTx:
    return StatementTx(
        tx_id=f"s{i:04d}",
        tx_at=kw.pop("at", START + timedelta(days=day, hours=12)),
        amount=amount,
        merchant=merchant,
        category=cat,
        subcategory=sub,
        payment_method=kw.pop("method", "신용카드"),
        **kw,
    )


def test_요약은_입력한_소득과_올린_지출로_계산한다():
    txs = [
        tx(1, 0, 450_000, "임대인", "주거", "월세", method="계좌이체"),
        tx(2, 29, 100_000, "동네 식당", "식비", "외식"),
        tx(3, 15, 75_000, "SKT", "통신", "휴대폰", method="자동이체", is_recurring=True),
    ]

    summary = statement.summarize(txs, monthly_income=2_000_000)

    assert summary.months == 1
    assert summary.monthly_income == 2_000_000
    assert summary.monthly_spending == 625_000
    assert summary.savings_capacity == 1_375_000
    assert summary.monthly_card_spending == 100_000
    assert summary.auto_debit_count == 1
    assert summary.categories[0].category == "주거"


def test_탐나는전은_대형마트_프랜차이즈를_뺀다():
    txs = [
        tx(1, 0, 100_000, "동네 식당", "식비", "외식"),
        tx(2, 1, 50_000, "스타벅스 노형점", "카페", "커피"),
        tx(3, 29, 80_000, "이마트 신제주점", "생활", "장보기"),
    ]

    saving = statement.local_saving(txs, today=date(2026, 12, 7))

    assert saving.eligible_monthly_spending == 100_000
    assert saving.included_merchants == ["동네 식당"]
    assert saving.excluded_merchants == ["스타벅스 노형점", "이마트 신제주점"]


def test_항목별_지출은_0원을_빼고_큰_순으로():
    summary = statement.from_categories(
        [
            CategoryInput(category="식비", monthly_amount=400_000),
            CategoryInput(category="주거", monthly_amount=500_000),
            CategoryInput(category="쇼핑", monthly_amount=0),
        ],
        monthly_income=2_500_000,
    )

    assert [c.category for c in summary.categories] == ["주거", "식비"]
    assert summary.monthly_spending == 900_000
    assert summary.savings_capacity == 1_600_000
    assert summary.monthly_card_spending == 0


def test_기간은_올린_파일_전체_기준으로_잰다():
    txs = [
        tx(1, 10, 9_000, "동네 식당", "식비", "외식"),
        tx(2, 29, 9_000, "동네 식당", "식비", "외식"),
    ]
    bounds = (date(2026, 9, 1), date(2026, 9, 30))

    with pytest.raises(StatementError, match="20일"):
        statement.period(txs)  # 남은 거래만으로는 20일
    assert statement.period(txs, bounds) == (date(2026, 9, 1), date(2026, 9, 30), 1)
    assert statement.preview(txs, bounds).monthly_spending == 18_000


def test_거래가_파일_기간_밖이면_거절한다():
    txs = [tx(1, 0, 9_000, "동네 식당", "식비", "외식")]
    with pytest.raises(StatementError, match="기간 밖"):
        statement.period(txs, (date(2026, 9, 5), date(2026, 10, 5)))


# ---------------------------------------------------------------------------
# 항목별 입력: 줄일 곳 제안, 탐나는전 최대 추정
# ---------------------------------------------------------------------------


def _categories(income: int, **amounts: int):
    return statement.from_categories(
        [CategoryInput(category=c, monthly_amount=a) for c, a in amounts.items()],
        monthly_income=income,
    )


def test_목표까지_모자란_돈을_큰_항목에서_비율대로_나눠_줄일_곳으로_제안한다():
    # 소득 250만 - 지출 180만 = 여력 70만, 목표에 매달 82만 필요 → 12만 원 모자람
    summary = _categories(2_500_000, 주거=800_000, 식비=500_000, 쇼핑=300_000, 여가=200_000)

    cuts = statement.suggest_cuts(summary, 820_000)

    assert [(c.title, c.reducible_amount) for c in cuts] == [
        ("식비", 60_000),
        ("쇼핑", 36_000),
        ("여가", 24_000),
    ]
    assert sum(c.reducible_amount for c in cuts) == 120_000
    assert cuts[0].reason == (
        "입력한 식비 지출 월 50만 원 중 6만 원을 줄이면 목표 기간 안에 모으는 데 보탤 수 있어요."
    )
    assert all(c.leak_type == LeakType.OTHER and c.tip for c in cuts)


def test_한_항목은_20퍼센트까지만_줄이자고_하고_고정비는_건드리지_않는다():
    summary = _categories(2_000_000, 주거=1_500_000, 식비=300_000)  # 여력 20만

    cuts = statement.suggest_cuts(summary, 1_000_000)  # 80만 모자람

    assert [(c.title, c.reducible_amount) for c in cuts] == [("식비", 60_000)]  # 30만의 20%


def test_여력이_충분하면_제안하지_않는다():
    assert statement.suggest_cuts(_categories(3_000_000, 식비=500_000), 500_000) == []


def test_탐나는전은_입력한_식비_카페_전부로_잡은_최대치():
    summary = _categories(2_500_000, 주거=800_000, 식비=400_000, 카페=100_000, 쇼핑=200_000)

    saving = statement.local_estimate(summary, today=date(2026, 12, 7))  # 줄일 곳 없음

    assert saving.estimated
    assert saving.eligible_monthly_spending == 500_000
    assert saving.monthly_saving == 50_000  # 10% (12월 한도 200만 원 안)
    assert saving.included_merchants == []


def test_탐나는전은_식비_카페를_줄이자고_하면_줄인_뒤_금액으로():
    # 식비 50만·카페 10만, 줄일 곳 식비 6만·쇼핑 3.6만 → 탐나는전 대상 54만 (쇼핑은 상관없음)
    summary = _categories(2_500_000, 주거=800_000, 식비=500_000, 카페=100_000, 쇼핑=300_000)
    cuts = statement.suggest_cuts(summary, 1_000_000)
    assert {c.title: c.reducible_amount for c in cuts}["식비"] > 0

    saving = statement.local_estimate(summary, cuts, today=date(2026, 12, 7))

    reduced = sum(c.reducible_amount for c in cuts if c.category in ("식비", "카페"))
    assert saving.eligible_monthly_spending == 600_000 - reduced
    assert saving.monthly_saving == (600_000 - reduced) // 10


# ---------------------------------------------------------------------------
# 통장 입금으로 월 수입 찾기, 사람에게 보낸 이체 (12/5)
# ---------------------------------------------------------------------------


def bank_statement(rows: list[tuple[str, str, str, str, str, str]]) -> bytes:
    """신한은행 모양: 거래일자·거래시간·적요·출금·입금·내용."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["거래일자", "거래시간", "적요", "출금(원)", "입금(원)", "내용", "잔액(원)"])
    for row in rows:
        w.writerow([*row, "0"])
    return out.getvalue().encode("utf-8-sig")


INCOME_ROWS = [
    ("2026-09-30", "10:00:00", "BZ급여", "0", "2830000", "주식회사 한라"),
    ("2026-09-10", "10:00:00", "기업뱅킹 이체", "0", "400000", "주식회사 한라"),  # 같은 회사
    ("2026-09-03", "10:00:00", "타행인터넷뱅킹", "0", "456000", "제주청년센터"),  # 기관
    ("2026-09-19", "10:00:00", "이자", "0", "443", "06.20~09.18"),
    ("2026-09-22", "10:00:00", "타행환", "0", "9000000", "김목돈(보증금"),  # 목돈
    ("2026-09-10", "10:00:00", "타행인터넷뱅킹", "0", "18000", "박친구"),  # 사람 이름
    ("2026-09-10", "11:00:00", "펌뱅킹 이체", "0", "1000000", "이전달"),  # 받아서 바로 보냄
    ("2026-09-12", "10:00:00", "모바일", "1000000", "0", "이전달"),
    ("2026-09-25", "10:00:00", "체크카드", "0", "1000", "유튜브프리미엄"),  # 환불
    ("2026-09-02", "10:00:00", "펌뱅킹 이체", "0", "200000", "110234567890"),  # 계좌번호
    ("2026-09-03", "12:00:00", "모바일", "410400", "0", "최집주"),  # 사람에게 보낸 돈
    ("2026-09-29", "12:00:00", "체크카드", "9000", "0", "동네 식당"),
]


def test_통장_입금에서_급여_회사_기관_이자만_월_수입으로_찾는다():
    result = read(("신한은행_거래내역조회.csv", bank_statement(INCOME_ROWS)))

    kinds = {(i.payer, i.amount): (i.kind, i.included) for i in result.incomes}
    assert kinds == {
        ("주식회사 한라", 2_830_000): ("salary", True),
        ("주식회사 한라", 400_000): ("employer", True),
        ("제주청년센터", 456_000): ("other", True),
        ("06.20~09.18", 443): ("interest", True),
        ("김목돈(보증금", 9_000_000): ("large", False),
        ("박친구", 18_000): ("person", False),
        ("이전달", 1_000_000): ("pass_through", False),
        ("유튜브프리미엄", 1_000): ("refund", False),
        ("110234567890", 200_000): ("account", False),
    }
    assert result.months == 1
    assert result.monthly_income == 2_830_000 + 400_000 + 456_000 + 443
    assert result.incomes[0].amount == 9_000_000  # 큰 순


def test_사람_이름으로_보낸_이체는_송금으로_나누고_Gemini_로_보내지_않는다():
    unknown = ("2026-09-28", "12:00:00", "체크카드", "7000", "0", "GIROK STUDIO")
    with patch.object(categorize, "generate_json", side_effect=LLMError("x")) as llm:
        result = statement.read_files(
            [("신한은행_거래내역조회.csv", bank_statement([*INCOME_ROWS, unknown]))], use_llm=True
        )

    labels = {t.merchant: (t.category, t.subcategory) for t in result.transactions}
    assert labels["최집주"] == ("송금", "사람에게 보낸 돈")
    sent = " ".join(str(c.args[0]) for c in llm.call_args_list)
    assert "GIROK STUDIO" in sent  # 모르는 가맹점은 Gemini 로
    assert "최집주" not in sent and "이전달" not in sent


def test_카드_내역뿐이면_월_수입은_찾지_않는다():
    result = read(("카드.csv", card_csv(month_of_card())))

    assert (result.monthly_income, result.incomes) == (None, [])
    # 카드 내역뿐이라 월세·보험 같은 계좌이체 고정비가 빠져 있다고 화면이 알린다
    assert result.bank_included is False
    assert read(("bank.csv", bank_statement(INCOME_ROWS))).bank_included is True


def test_적금일_수_있는_이체는_받는_곳_금액별로_묶어_월평균을_알려_준다():
    rows = [
        # 같은 계좌로 매달 30만 원 자동이체 (기간 2개월에 3번 → 매달 넣는 적금, 월 30만)
        ("2026-07-25", "08:00:00", "자동이체", "300000", "0", "110222333444"),
        ("2026-08-25", "08:00:00", "자동이체", "300000", "0", "110222333444"),
        ("2026-09-25", "08:00:00", "자동이체", "300000", "0", "110222333444"),
        # 다른 계좌로 한 번 보낸 10만 원 (2개월 → 월 5만)
        ("2026-08-10", "12:00:00", "모바일", "100000", "0", "333301234567"),
        # 만 원 단위가 아니면 적금 후보가 아니라 빼 둔 출금
        ("2026-09-11", "12:00:00", "모바일", "123450", "0", "220333444555"),
        ("2026-09-30", "12:00:00", "체크카드", "9000", "0", "동네 식당"),
    ]

    result = read(("bank.csv", bank_statement(rows)))

    assert result.months == 2
    assert [
        (c.key, c.recipient, c.amount, c.count, c.auto_debit, c.monthly_amount)
        for c in result.saving_candidates
    ] == [
        ("c1", "110222333444", 300_000, 3, True, 300_000),
        ("c2", "333301234567", 100_000, 1, False, 50_000),
    ]
    assert [a.tx.amount for a in result.set_aside] == [123_450]
    # 적금 후보는 지출에도 '그 밖의 적금'에도 저절로 넣지 않는다 (사용자가 고른다)
    assert result.monthly_spending == 4_500  # 식당 9,000원 ÷ 2개월
    assert result.saving_transfers_monthly == 0
