"""거래 내역 파일(카드사·은행에서 내려받은 엑셀·CSV) → 표준 지출 줄 → 페르소나와 같은 분석.

- 파일은 요청을 처리하는 동안 메모리에서만 읽고 저장하지 않는다 (로그에도 거래를 남기지 않는다).
- 카드사·은행마다 양식이 달라 머리글 이름(COLUMNS)으로 열을 찾는다.
- 지출은 출금만 쓴다. 취소·환불, 카드대금 결제·저축 이체(겹치거나 쓴 돈이 아님),
  최근 3개월 밖은 뺀다.
- 은행 내역이면 입금으로 월 수입을 찾는다 (income_txs: 급여·회사·기관 입금·이자만 넣고
  사람 이름·목돈·환불·받아서 보낸 돈은 뺀다).
  화면이 월 소득 칸을 이 값으로 채우고 사용자가 고칠 수 있다.
- 분석은 페르소나와 같은 순수 함수(tools.summarize_spending·detect_leaks·local_currency_saving)에
  BigQuery 쿼리 결과와 같은 모양의 행을 넘겨서 한다.
"""

import csv
import io
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from html.parser import HTMLParser
from pathlib import PurePath
from typing import Any

from agents import categorize, local_currency, tools
from agents.narration import won
from agents.schemas import (
    ENROLLABLE_SAVINGS,
    INCOME_INCLUDED,
    MAX_STATEMENT_TRANSACTIONS,
    CategoryInput,
    CategorySpending,
    FixedCostInput,
    IncomeTx,
    Leak,
    LeakType,
    LocalCurrencySaving,
    SavingCandidate,
    SetAsideReason,
    SetAsideTx,
    SpendingSummary,
    Statement,
    StatementPreview,
    StatementTx,
)

MAX_FILES = 3
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000  # 파일 하나에서 읽는 줄 수
MIN_DAYS = 25  # 이보다 짧으면 월평균이 크게 틀린다
MAX_DAYS = 92  # 최근 3개월 (페르소나 분석 기간과 같다)
DAYS_PER_MONTH = 30.44
HEADER_SEARCH_ROWS = 30
EXTENSIONS = (".csv", ".xlsx", ".xls")
# 내용으로 형식을 가린다
# (카드사·은행 '.xls' 는 옛 엑셀이거나, HTML 표를 이름만 .xls 로 저장한 것이 많다)
XLSX_MAGIC = b"PK\x03\x04"
XLS_MAGIC = b"\xd0\xcf\x11\xe0"

# 열 종류 → 머리글 이름 (공백·괄호 설명을 뺀 뒤 같으면 먼저, 없으면 포함하는 것)
COLUMNS: dict[str, tuple[str, ...]] = {
    "out": ("출금액", "출금금액", "찾으신금액", "지급금액", "출금"),
    "in": ("입금액", "입금금액", "맡기신금액", "입금"),
    "amount": (
        "이용금액",
        "승인금액",
        "결제금액",
        "매출금액",
        "거래금액",
        "사용금액",
        "금액",
    ),
    "date": (
        "거래일시",
        "이용일시",
        "승인일시",
        "거래일자",
        "이용일자",
        "승인일자",
        "매출일자",
        "거래일",
        "이용일",
        "승인일",
        "매출일",
        "일자",
        "날짜",
        "일시",
    ),
    "time": ("거래시간", "이용시간", "승인시간", "승인시각", "거래시각", "시간", "시각"),
    # 은행 내역의 '적요'는 거래 종류(체크카드·모바일·자동이체)이고 상대방은 '내용'에 있다.
    # 그래서 적요는 따로 읽고(memo), 가맹점 열이 없을 때만 가맹점으로 쓴다
    "memo": ("적요",),
    "merchant": (
        "가맹점명",
        "이용가맹점",
        "이용하신곳",
        "가맹점",
        "이용처",
        "사용처",
        "거래처",
        "거래내용",
        "기재내용",
        "내용",
        "받는분",
        "메모",
    ),
    "kind": ("입출금구분", "거래구분", "승인구분", "취소여부", "구분", "상태"),
}
CANCEL_WORDS = ("취소", "환불", "거절")
AUTO_DEBIT_WORDS = ("자동이체", "CMS", "자동납부", "자동결제")
CHECK_CARD_WORDS = ("체크",)
RECURRING_AMOUNT_RATIO = 1.1
# 이 금액 이상이고 정기 결제가 아닌 출금은 '큰 일회성 출금'으로 기본 제외 (보증금·목돈 이체·가전 등)
LARGE_ONE_OFF = 1_000_000
DEPOSIT_UNIT = 10_000  # 화면 입력 단위 (만 원)  # 달마다 금액 차이가 이 비율 안이면 같은 정기 결제


# 올린 파일 전체의 (시작일, 끝일). 없으면 거래 날짜로 잰다
Bounds = tuple[date, date] | None


class StatementError(ValueError):
    """사용자에게 그대로 보여 줄 파일 오류 (422)."""


@dataclass
class _Row:
    at: datetime
    time_known: bool
    amount: int
    merchant: str
    method: str
    memo: str = ""  # 은행 적요 (거래 종류: 카드결제·대출이자 등. 분류를 덮어쓸 때 쓴다)
    incoming: bool = False  # 은행 입금 줄 (월 수입 찾기에만 쓴다)


# ---------------------------------------------------------------------------
# 파일 읽기
# ---------------------------------------------------------------------------


def read_files(files: list[tuple[str, bytes]], *, use_llm: bool = True) -> Statement:
    """(파일 이름, 내용) 목록 → 분류한 지출. 읽을 수 없으면 StatementError."""
    if not files:
        raise StatementError("거래 내역 파일을 올려 주세요.")
    if len(files) > MAX_FILES:
        raise StatementError(f"파일은 {MAX_FILES}개까지 올릴 수 있어요.")
    rows: list[_Row] = []
    skipped = 0
    for name, data in files:
        found, dropped = _read_file(name, data)
        rows += found
        skipped += dropped
    if not rows:
        raise StatementError(
            "지출 거래를 찾지 못했어요. 카드 이용 내역이나 통장 거래 내역인지 확인해 주세요."
        )

    # 최근 3개월만 (마지막 거래일 기준)
    last = max(r.at for r in rows).date()
    first_allowed = last - timedelta(days=MAX_DAYS - 1)
    deposits = [r for r in rows if r.incoming and r.at.date() >= first_allowed]
    rows = [r for r in rows if not r.incoming]
    if not rows:
        raise StatementError(
            "지출 거래를 찾지 못했어요. 카드 이용 내역이나 통장 거래 내역인지 확인해 주세요."
        )
    recent = [r for r in rows if r.at.date() >= first_allowed]
    skipped += len(rows) - len(recent)
    recent.sort(key=lambda r: r.at)
    if len(recent) > MAX_STATEMENT_TRANSACTIONS:
        skipped += len(recent) - MAX_STATEMENT_TRANSACTIONS
        recent = recent[-MAX_STATEMENT_TRANSACTIONS:]

    # 정책 적금 이름이 보이면 (예: 적요 '청년미래적금') 이미 가입 중일 수 있다고 화면에 알린다
    detected = [
        name for name in ENROLLABLE_SAVINGS if any(name in f"{r.memo} {r.merchant}" for r in recent)
    ]
    # 사람 이름으로 보낸 이체는 '사람에게 보낸 돈'으로 (이름은 Gemini 로 보내지 않는다)
    people = {id(r) for r in recent if _to_person(r)}
    merchant_labels, ai_count = categorize.classify(
        [r.merchant for r in recent if not categorize.by_memo(r.memo) and id(r) not in people],
        use_llm=use_llm,
    )
    labels = {
        id(r): categorize.by_memo(r.memo)
        or (categorize.PERSON if id(r) in people else merchant_labels[r.merchant])
        for r in recent
    }
    spending = [r for r in recent if labels[id(r)][0] not in categorize.NOT_SPENDING]
    # 적금·저축 이체 (정책 적금은 화면에서 따로 넣으므로 뺀다): 이미 넣고 있는 돈으로 미리 채운다
    saving_total = sum(
        r.amount
        for r in recent
        if labels[id(r)][0] == categorize.SAVING[0]
        and not any(name in f"{r.memo} {r.merchant}" for name in ENROLLABLE_SAVINGS)
    )
    skipped += len(recent) - len(spending)
    if not spending:
        raise StatementError("카드대금·저축 이체를 빼고 나니 지출 거래가 없어요.")

    txs = _with_recurring(
        [
            StatementTx(
                tx_id=f"s{i:04d}",
                tx_at=r.at,
                time_known=r.time_known,
                amount=r.amount,
                merchant=r.merchant[:80],
                category=labels[id(r)][0],
                subcategory=labels[id(r)][1],
                payment_method=r.method,
                is_recurring=r.method == "자동이체" or labels[id(r)][0] == "구독",
            )
            for i, r in enumerate(spending, start=1)
        ]
    )
    set_aside = [SetAsideTx(tx=t, reason=reason) for t in txs if (reason := _set_aside(t))]
    kept = [t for t in txs if not _set_aside(t)]
    # 계좌로 보낸 딱 떨어지는 금액은 적금일 수 있어 따로 보여 주고 사용자가 고른다
    maybe_saving = [a.tx for a in set_aside if _maybe_saving(a)]
    set_aside = [a for a in set_aside if not _maybe_saving(a)]
    # 기간은 파일 전체 기준: 빼 둔 출금·카드대금·저축 이체까지 모든 출금 줄의 처음~끝
    # (미리 보기 월평균은 남긴 지출만)
    file_bounds = (min(r.at for r in recent).date(), max(r.at for r in recent).date())
    start, end, months = period(txs, file_bounds)
    shown = preview(kept, (start, end)) if kept else None
    incomes = income_txs(deposits, recent)
    monthly_income = sum(i.amount for i in incomes if i.included) // months if deposits else None
    return Statement(
        files=[PurePath(name).name[:100] for name, _ in files],
        period_start=start,
        period_end=end,
        months=months,
        transactions=kept,
        time_known=all(t.time_known for t in txs),
        skipped_count=skipped,
        ai_classified_count=ai_count,
        monthly_spending=shown.monthly_spending if shown else 0,
        categories=shown.categories if shown else [],
        set_aside=set_aside[:200],
        saving_candidates=saving_candidates(maybe_saving, months)[:20],
        # 은행 내역은 적요(거래 종류) 열이나 입금 줄이 있다. 카드 내역뿐이면 월세 등 이체가 없다
        bank_included=bool(deposits) or any(r.memo for r in recent),
        monthly_income=monthly_income,
        incomes=sorted(incomes, key=lambda i: -i.amount)[:300],
        detected_savings=detected,
        saving_transfers_monthly=saving_total // months // DEPOSIT_UNIT * DEPOSIT_UNIT,
    )


def _to_person(r: _Row) -> bool:
    """사람 이름으로 보낸 계좌이체 (가맹점·기관 규칙에 맞으면 아니다)."""
    return (
        r.method == "계좌이체"
        and not categorize.by_memo(r.memo)
        and categorize.is_person(r.merchant)
    )


SALARY_WORDS = ("급여", "월급", "상여", "임금", "급료", "성과급", "PAY")
INTEREST_WORDS = ("이자", "캐시백", "결산")
REFUND_WORDS = ("체크카드", "카드", "취소", "환불")
LARGE_INCOME = 3_000_000  # 급여가 아닌데 이보다 크면 목돈(보증금 반환·대출금 등)으로 보고 뺀다
PASS_THROUGH_DAYS = 7  # 받은 돈을 이 기간 안에 같은 사람에게 같은 금액으로 보내면 '받아서 보낸 돈'


def _payer_key(name: str) -> str:
    return re.sub(r"\s+", "", name.split("(")[0]).upper()


def income_txs(deposits: list[_Row], outflows: list[_Row]) -> list[IncomeTx]:
    """통장 입금 → 월 수입에 넣을지. 급여·급여를 준 곳의 다른 입금·이자·회사·기관 입금은 넣고,
    카드 환불·사람 이름 입금(내 계좌·가족·더치페이일 수 있다)·큰 목돈·받아서 바로 보낸 돈·
    계좌번호뿐인 입금은 뺀다. 규칙만 쓴다 (입금 내역은 Gemini 로 보내지 않는다)."""

    def text(r: _Row) -> str:
        return f"{r.memo} {r.merchant}".upper()

    employers = {_payer_key(r.merchant) for r in deposits if _mentions(text(r), SALARY_WORDS)}
    sent = [(_payer_key(r.merchant), r.amount, r.at) for r in outflows]
    items = []
    for r in deposits:
        key = _payer_key(r.merchant)
        if _mentions(r.memo, REFUND_WORDS):
            kind = "refund"
        elif _mentions(text(r), SALARY_WORDS):
            kind = "salary"
        elif _mentions(text(r), INTEREST_WORDS):
            kind = "interest"
        elif key in employers:
            kind = "employer"
        elif any(
            k == key and a == r.amount and abs((at - r.at).days) <= PASS_THROUGH_DAYS
            for k, a, at in sent
        ):
            kind = "pass_through"
        elif r.amount >= LARGE_INCOME:
            kind = "large"
        elif categorize.by_rule(r.merchant) == categorize.TRANSFER:
            kind = "account"
        elif categorize.is_person(r.merchant):
            kind = "person"
        else:
            kind = "other"
        items.append(
            IncomeTx(
                tx_at=r.at,
                amount=min(r.amount, 1_000_000_000),
                payer=r.merchant[:80],
                kind=kind,
                included=kind in INCOME_INCLUDED,
            )
        )
    return items


def _set_aside(t: StatementTx) -> SetAsideReason | None:
    """기본으로 지출에서 빼 둘 출금인지 (대출 상환, 보증금, 정기 결제가 아닌 큰 출금)."""
    if t.category == categorize.LOAN[0]:
        return "loan"
    if t.category == categorize.DEPOSIT[0]:
        return "deposit"
    if t.category == categorize.TRANSFER[0]:
        return "account"
    if t.amount >= LARGE_ONE_OFF and not t.is_recurring:
        return "large"
    return None


SAVING_UNIT = 10_000  # 적금은 보통 만 원 단위로 넣는다


def _maybe_saving(a: SetAsideTx) -> bool:
    """계좌번호·은행으로 보낸 만 원 단위 금액 (적금·저축 자동이체일 수 있다)."""
    return a.reason == "account" and a.tx.amount % SAVING_UNIT == 0


def saving_candidates(txs: list[StatementTx], months: int) -> list[SavingCandidate]:
    """적금일 수 있는 이체를 받는 곳·금액별로 묶는다 (자주·많이 보낸 순)."""
    groups: dict[tuple[str, int], list[StatementTx]] = defaultdict(list)
    for t in txs:
        groups[(_payer_key(t.merchant), t.amount)].append(t)
    ordered = sorted(groups.values(), key=lambda g: (-len(g), -g[0].amount))
    return [
        SavingCandidate(
            key=f"c{i}",
            recipient=g[-1].merchant,
            amount=g[0].amount,
            count=len(g),
            last_at=max(t.tx_at for t in g).date(),
            auto_debit=any(t.payment_method == "자동이체" for t in g),
            monthly_amount=_monthly(g, months),
        )
        for i, g in enumerate(ordered, start=1)
    ]


def _monthly(group: list[StatementTx], months: int) -> int:
    """월평균. 개월 수만큼 이상 보냈으면 매달 넣는 적금으로 보고 한 번 금액 (만 원 단위 버림)."""
    amount = group[0].amount if len(group) >= months else sum(t.amount for t in group) // months
    return amount // DEPOSIT_UNIT * DEPOSIT_UNIT


def preview(txs: list[StatementTx], bounds: Bounds = None) -> StatementPreview:
    """월평균 미리 보기. 기간이 너무 짧으면 StatementError."""
    summary = summarize(txs, monthly_income=0, bounds=bounds)
    return StatementPreview(
        period_start=summary.period_start,
        period_end=summary.period_end,
        months=summary.months,
        monthly_spending=summary.monthly_spending,
        categories=summary.categories,
    )


def _read_file(name: str, data: bytes) -> tuple[list[_Row], int]:
    label = PurePath(name).name
    suffix = PurePath(name).suffix.lower()
    if suffix not in EXTENSIONS:
        raise StatementError(f"{label}: 엑셀(.xlsx·.xls)이나 CSV 파일만 올릴 수 있어요.")
    if len(data) > MAX_FILE_BYTES:
        raise StatementError(f"{label}: 파일이 너무 커요 (5MB까지).")
    try:
        table = _rows(data)
    except StatementError as exc:
        raise StatementError(f"{label}: {exc}") from exc
    try:
        return _parse_table(table, checked=_mentions(label, CHECK_CARD_WORDS))
    except StatementError as exc:
        raise StatementError(f"{label}: {exc}") from exc


def _rows(data: bytes) -> list[list[Any]]:
    """파일 내용 → 표 (확장자가 아니라 내용의 앞부분으로 형식을 가린다)."""
    if data.startswith(XLSX_MAGIC):
        return _xlsx_rows(data)
    if data.startswith(XLS_MAGIC):
        return _xls_rows(data)
    text = _decode(data)
    if re.search(r"<table", text[:20_000], re.IGNORECASE):
        return _html_rows(text)
    return _csv_rows(text)


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise StatementError("글자 인코딩을 알 수 없어요. UTF-8 이나 EUC-KR CSV 로 저장해 주세요.")


def _xls_rows(data: bytes) -> list[list[Any]]:
    """옛 엑셀(.xls, BIFF). 날짜 칸은 엑셀 일련번호라 datetime 으로 바꾼다."""
    import xlrd

    try:
        book = xlrd.open_workbook(file_contents=data, on_demand=True)
    except xlrd.XLRDError as exc:
        if "encrypt" in str(exc).lower():
            raise StatementError(
                "암호가 걸린 엑셀이에요. 엑셀에서 암호를 풀고 저장해 올려 주세요."
            ) from exc
        raise StatementError("엑셀 파일을 열지 못했어요.") from exc
    except Exception as exc:  # 손상된 파일 (xlrd 예외가 여러 종류)
        raise StatementError("엑셀 파일을 열지 못했어요.") from exc
    try:
        for index in range(book.nsheets):
            sheet = book.sheet_by_index(index)
            rows = [
                [_xls_value(cell, book.datemode) for cell in sheet.row(r)]
                for r in range(min(sheet.nrows, MAX_ROWS))
            ]
            if _find_header(rows) is not None:
                return rows
        return []
    finally:
        book.release_resources()


def _xls_value(cell: Any, datemode: int) -> Any:
    import xlrd

    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate_as_datetime(cell.value, datemode)
        except (ValueError, OverflowError):
            return None
    if cell.ctype == xlrd.XL_CELL_NUMBER and float(cell.value).is_integer():
        return int(cell.value)
    return cell.value


class _TableParser(HTMLParser):
    """HTML 의 <tr> 마다 <td>·<th> 글자를 모은다 (표가 여러 개면 이어서)."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "tr":
            self._end_row()
            self._row = []
        elif tag in ("td", "th"):
            self._end_cell()
            if self._row is None:
                self._row = []
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th"):
            self._end_cell()
        elif tag in ("tr", "table"):
            self._end_row()

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def _end_cell(self) -> None:
        if self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
        self._cell = None

    def _end_row(self) -> None:
        self._end_cell()
        if self._row and len(self.rows) < MAX_ROWS:
            self.rows.append(self._row)
        self._row = None


def _html_rows(text: str) -> list[list[Any]]:
    """HTML 표를 이름만 .xls 로 저장한 파일 (국내 은행·카드사 내보내기에 흔하다)."""
    parser = _TableParser()
    parser.feed(text)
    parser.close()
    parser._end_row()
    return parser.rows


def _csv_rows(text: str) -> list[list[Any]]:
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
    return [
        row for _, row in zip(range(MAX_ROWS), csv.reader(io.StringIO(text), dialect), strict=False)
    ]


def _xlsx_rows(data: bytes) -> list[list[Any]]:
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # 손상·암호 걸린 파일 등 (openpyxl 예외가 여러 종류)
        raise StatementError(
            "엑셀 파일을 열지 못했어요. 암호가 걸려 있다면 풀고 저장해 주세요."
        ) from exc
    try:
        # 머리글이 있는 첫 시트를 쓴다
        for sheet in book.worksheets:
            rows = [
                list(r)
                for _, r in zip(range(MAX_ROWS), sheet.iter_rows(values_only=True), strict=False)
            ]
            if _find_header(rows) is not None:
                return rows
        return []
    finally:
        book.close()


def _norm(text: Any) -> str:
    s = re.sub(r"\(.*?\)|\[.*?\]", "", str(text or ""))
    return re.sub(r"\s+", "", s)


def _find_header(rows: list[list[Any]]) -> tuple[int, dict[str, int]] | None:
    for i, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        columns = _match_columns([_norm(c) for c in row])
        if "date" in columns and "merchant" in columns and ({"amount", "out"} & columns.keys()):
            return i, columns
    return None


def _match_columns(headers: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    used: set[int] = set()
    for kind, names in COLUMNS.items():
        for exact in (True, False):
            index = next(
                (
                    i
                    for name in names
                    for i, h in enumerate(headers)
                    if i not in used
                    and h
                    and (h == name if exact else len(name) >= 2 and name in h)
                ),
                None,
            )
            if index is not None:
                found[kind] = index
                used.add(index)
                break
    if "merchant" not in found and "memo" in found:
        found["merchant"] = found.pop("memo")
    return found


def _parse_table(table: list[list[Any]], *, checked: bool) -> tuple[list[_Row], int]:
    header = _find_header(table)
    if header is None:
        raise StatementError(
            "거래일·가맹점(내용)·금액 열을 찾지 못했어요. "
            "카드사·은행에서 내려받은 원본 파일을 올려 주세요."
        )
    start, col = header
    bank = "out" in col
    # 카드 내역: 제목 줄이나 파일 이름에 '체크'가 있으면 체크카드
    checked = checked or any(_mentions(c, CHECK_CARD_WORDS) for r in table[:start] for c in r)
    rows: list[_Row] = []
    skipped = 0
    for raw in table[start + 1 :]:
        cell = _cells(raw, col)
        parsed = _when(cell("date"), cell("time"))
        memo = re.sub(r"\s+", " ", str(cell("memo") or "")).strip()
        merchant = re.sub(r"\s+", " ", str(cell("merchant") or "")).strip() or memo
        if parsed is None or not merchant:
            continue  # 합계·빈 줄
        at, time_known = parsed
        kind = str(cell("kind") or "")
        if _mentions(kind, CANCEL_WORDS):
            skipped += 1
            continue
        if bank:
            amount = _amount(cell("out"))
            if amount <= 0 or "입금" in kind:
                received = _amount(cell("in")) if "in" in col else 0
                if received > 0:  # 입금 줄: 지출은 아니고 월 수입 찾기에 쓴다
                    rows.append(_Row(at, time_known, received, merchant, "입금", memo, True))
                else:
                    skipped += 1
                continue
            text = f"{memo} {merchant}"
            method = (
                "자동이체"
                if _mentions(text, AUTO_DEBIT_WORDS)
                else "체크카드"
                if _mentions(text, CHECK_CARD_WORDS)
                else "계좌이체"
            )
        else:
            amount = _amount(cell("amount"))
            if amount <= 0:
                skipped += 1  # 환불·취소 (음수)
                continue
            method = "체크카드" if checked else "신용카드"
        rows.append(_Row(at, time_known, amount, merchant, method, memo))
    if not rows and not skipped:
        raise StatementError("거래 줄이 비어 있어요.")
    return rows, skipped


def _cells(raw: list[Any], col: dict[str, int]):
    """열 종류 → 이 줄의 칸 값 (열이 없거나 줄이 짧으면 None)."""
    return lambda kind: raw[col[kind]] if kind in col and col[kind] < len(raw) else None


def _mentions(text: Any, words: Iterable[str]) -> bool:
    upper = str(text or "").upper()
    return any(w.upper() in upper for w in words)


_DATE = re.compile(r"(\d{4}|\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_COMPACT_DATE = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_COMPACT_TIME = re.compile(r"^(\d{2})(\d{2})(\d{2})?$")


def _when(date_cell: Any, time_cell: Any) -> tuple[datetime, bool] | None:
    """날짜 칸(과 시간 칸) → (일시, 시각을 알았는지). 날짜가 아니면 None."""
    day: date | None = None
    clock: time | None = None
    if isinstance(date_cell, datetime):
        day = date_cell.date()
        if date_cell.time() != time(0, 0):
            clock = date_cell.time()
    elif isinstance(date_cell, date):
        day = date_cell
    else:
        text = str(date_cell or "").strip()
        m = _DATE.search(text) or _COMPACT_DATE.search(text)
        if m:
            year = int(m[1]) + (2000 if len(m[1]) == 2 else 0)
            try:
                day = date(year, int(m[2]), int(m[3]))
            except ValueError:
                return None
            clock = _clock(text[m.end() :])
    if day is None:
        return None
    if clock is None and time_cell is not None:
        clock = time_cell if isinstance(time_cell, time) else _clock(str(time_cell).strip())
    return datetime.combine(day, clock or time(0, 0)), clock is not None


def _clock(text: str) -> time | None:
    m = _TIME.search(text) or _COMPACT_TIME.match(text.strip())
    if not m:
        return None
    hour, minute = int(m[1]), int(m[2])
    second = int(m[3]) if m[3] else 0
    if hour > 23 or minute > 59 or second > 59:
        return None
    return time(hour, minute, second)


def _amount(value: Any) -> int:
    if isinstance(value, int | float):
        return int(value)
    text = str(value or "").replace(",", "").replace("원", "").strip()
    m = re.match(r"^-?\d+(?:\.\d+)?$", text)
    return int(float(text)) if m else 0


def _with_recurring(txs: list[StatementTx]) -> list[StatementTx]:
    """두 달 이상 비슷한 금액으로 한두 번씩 나간 가맹점은 정기 결제로 본다 (통신비·보험 등)."""
    by_merchant: dict[str, list[StatementTx]] = defaultdict(list)
    for t in txs:
        by_merchant[t.merchant].append(t)
    recurring: set[str] = set()
    for merchant, items in by_merchant.items():
        months: dict[tuple[int, int], int] = defaultdict(int)
        for t in items:
            months[(t.tx_at.year, t.tx_at.month)] += 1
        amounts = [t.amount for t in items]
        if (
            len(months) >= 2
            and max(months.values()) <= 2
            and max(amounts) <= min(amounts) * RECURRING_AMOUNT_RATIO
        ):
            recurring.add(merchant)
    return [
        t.model_copy(update={"is_recurring": True}) if t.merchant in recurring else t for t in txs
    ]


# ---------------------------------------------------------------------------
# 분석 (페르소나와 같은 순수 함수에 같은 모양의 행을 넘긴다)
# ---------------------------------------------------------------------------


def period(txs: list[StatementTx], bounds: Bounds = None) -> tuple[date, date, int]:
    """(시작일, 끝일, 월평균 개월 수). 기간이 너무 짧거나 길면 StatementError.

    bounds 는 올린 파일 전체의 기간 (Statement.period_start·end). 빼 둔 큰 출금이 첫·마지막
    거래였어도 남은 거래만으로 기간이 줄어 월평균이 커지지 않게 한다. 없으면 거래에서 잰다.
    """
    first = min(t.tx_at for t in txs).date()
    last = max(t.tx_at for t in txs).date()
    start, end = bounds or (first, last)
    if start > first or end < last:
        raise StatementError("거래 날짜가 내역 기간 밖에 있어요. 파일을 다시 올려 주세요.")
    days = (end - start).days + 1
    if days < MIN_DAYS:
        raise StatementError(
            f"내역 기간이 {days}일이에요. 월평균을 내려면 한 달({MIN_DAYS}일) 이상 내역이 필요해요."
        )
    if days > MAX_DAYS:
        raise StatementError("최근 3개월 안의 내역만 보낼 수 있어요.")
    return start, end, max(1, min(3, round(days / DAYS_PER_MONTH)))


def summarize(
    txs: list[StatementTx], *, monthly_income: int, user_id: str = "guest", bounds: Bounds = None
) -> SpendingSummary:
    """tools.get_monthly_spending 과 같은 집계 (소득은 사용자가 넣은 값)."""
    start, end, months = period(txs, bounds)
    groups: dict[tuple[str, str], list[StatementTx]] = defaultdict(list)
    for t in txs:
        groups[(t.category, t.payment_method)].append(t)
    rows = [
        {
            "start_date": start,
            "end_date": end,
            "direction": "출금",
            "category": category,
            "payment_method": method,
            "total": -sum(t.amount for t in items),
            "recurring_merchants": len({t.merchant for t in items if t.is_recurring}),
        }
        for (category, method), items in groups.items()
    ]
    rows.append(
        {
            "start_date": start,
            "end_date": end,
            "direction": "입금",
            "category": "소득",
            "payment_method": "계좌이체",
            "total": monthly_income * months,
            "recurring_merchants": 0,
        }
    )
    return tools.summarize_spending(user_id, rows, months)


def leaks(txs: list[StatementTx], bounds: Bounds = None) -> list[Leak]:
    """tools.find_leaks 와 같은 규칙 (결제 시각이 없는 거래는 심야 판정에서 빠진다)."""
    _, _, months = period(txs, bounds)
    rows = [
        {
            "tx_id": t.tx_id,
            "tx_at": t.tx_at,
            "time_known": t.time_known,
            "amount": -t.amount,
            "merchant": t.merchant,
            "category": t.category,
            "subcategory": t.subcategory,
            "is_recurring": t.is_recurring,
        }
        for t in sorted(txs, key=lambda t: t.tx_at, reverse=True)
    ]
    return tools.detect_leaks(rows, months)


def local_saving(
    txs: list[StatementTx], today: date | None = None, bounds: Bounds = None
) -> LocalCurrencySaving:
    """tools.estimate_local_currency 와 같은 계산 (대형마트·프랜차이즈 가맹점은 뺀다)."""
    _, _, months = period(txs, bounds)
    totals: dict[tuple[str, str], int] = defaultdict(int)
    for t in txs:
        if t.subcategory in local_currency.ELIGIBLE_SUBCATEGORIES:
            totals[(t.subcategory, t.merchant)] += t.amount
    rows = [
        {
            "subcategory": sub,
            "merchant": merchant,
            "total": total,
            "excluded": local_currency.is_excluded(merchant),
        }
        for (sub, merchant), total in totals.items()
    ]
    return tools.local_currency_saving(rows, months, today or date.today())


COMMITTED_CATEGORY = "가입 중인 적금"


def with_fixed(summary: SpendingSummary, items: list[FixedCostInput]) -> SpendingSummary:
    """카드 내역에 없는 계좌이체 고정비(직접 입력)를 그 항목 지출로 더한다."""
    amounts = {c.category: c.monthly_amount for c in summary.categories}
    added = 0
    for item in items:
        if item.monthly_amount > 0:
            amounts[item.category] = amounts.get(item.category, 0) + item.monthly_amount
            added += item.monthly_amount
    if added == 0:
        return summary
    spending = summary.monthly_spending + added
    return summary.model_copy(
        update={
            "monthly_spending": spending,
            "savings_capacity": summary.monthly_income - spending,
            "categories": [
                CategorySpending(
                    category=cat, monthly_amount=amount, share=round(amount / spending, 4)
                )
                for cat, amount in sorted(amounts.items(), key=lambda kv: -kv[1])
            ],
        }
    )


def with_committed(summary: SpendingSummary, monthly: int) -> SpendingSummary:
    """이미 넣고 있는 정책 적금 납입액을 매달 나가는 돈으로 더한다 (그만큼 저축 여력이 준다).

    새 적금을 같은 돈으로 또 넣으라고 계산하지 않게 한다.
    """
    if monthly <= 0:
        return summary
    amounts = {c.category: c.monthly_amount for c in summary.categories}
    amounts[COMMITTED_CATEGORY] = amounts.get(COMMITTED_CATEGORY, 0) + monthly
    spending = summary.monthly_spending + monthly
    return summary.model_copy(
        update={
            "monthly_spending": spending,
            "savings_capacity": summary.monthly_income - spending,
            "categories": [
                CategorySpending(
                    category=cat, monthly_amount=amount, share=round(amount / spending, 4)
                )
                for cat, amount in sorted(amounts.items(), key=lambda kv: -kv[1])
            ],
        }
    )


def from_categories(
    items: list[CategoryInput], *, monthly_income: int, user_id: str = "guest"
) -> SpendingSummary:
    """항목별로 넣은 한 달 지출 → 같은 요약 (카드 실적·자동이체·새는 돈은 모름)."""
    monthly: dict[str, int] = defaultdict(int)
    for item in items:
        monthly[item.category] += item.monthly_amount
    monthly = {k: v for k, v in monthly.items() if v > 0}
    spending = sum(monthly.values())
    today = date.today()
    return SpendingSummary(
        user_id=user_id,
        period_start=today,
        period_end=today,
        months=1,
        monthly_income=monthly_income,
        monthly_spending=spending,
        savings_capacity=monthly_income - spending,
        categories=[
            CategorySpending(
                category=cat,
                monthly_amount=amount,
                share=round(amount / spending, 4) if spending else 0.0,
            )
            for cat, amount in sorted(monthly.items(), key=lambda kv: -kv[1])
        ],
    )


# ---------------------------------------------------------------------------
# 항목별 입력: 목표까지 모자란 돈을 메우는 줄일 곳 제안, 탐나는전 최대 추정
# ---------------------------------------------------------------------------

# 줄일 수 있는 항목 (주거·통신·보험처럼 바로 줄이기 어려운 고정비는 뺀다)
CUTTABLE: dict[str, str] = {
    "식비": "배달 대신 장보기로 미리 준비하고, 외식은 횟수를 정해 두세요.",
    "카페": "일주일에 몇 번은 집에서 커피를 내려 가 보세요.",
    "쇼핑": "장바구니에 담고 하루 뒤에 다시 보고 결제해 보세요.",
    "여가": "모임·여가는 한 달 예산을 정해 두고 지켜 보세요.",
    "구독": "잘 쓰지 않는 구독은 해지해 보세요.",
}
CUT_RATIO = 0.2  # 한 항목에서 줄여 보자고 할 최대 비율
MAX_CUTS = 3  # 화면·계획에 쓰는 새는 돈 TOP 3 와 같다
CUT_UNIT = 1_000


def suggest_cuts(summary: SpendingSummary, needed: int) -> list[Leak]:
    """목표에 필요한 월 금액(needed)이 저축 여력보다 크면 입력한 항목에서 줄일 금액을 제안한다.

    큰 항목 세 개까지 금액 비율대로 나누고, 한 항목은 CUT_RATIO 까지만 (다 메우지 못할 수도 있다).
    새는 돈(Leak)과 같은 모양이라 계획의 '지출 줄이기'·월 납입액 근거·가드레일이 그대로 쓴다.
    """
    shortfall = needed - max(0, summary.savings_capacity)
    if shortfall <= 0:
        return []
    targets = sorted(
        (c for c in summary.categories if c.category in CUTTABLE and c.monthly_amount > 0),
        key=lambda c: -c.monthly_amount,
    )[:MAX_CUTS]
    total = sum(c.monthly_amount for c in targets)
    cuts: list[Leak] = []
    for c in targets:
        cap = int(c.monthly_amount * CUT_RATIO) // CUT_UNIT * CUT_UNIT
        share = -(-shortfall * c.monthly_amount // total // CUT_UNIT) * CUT_UNIT  # 올림
        cut = min(cap, share)
        if cut <= 0:
            continue
        cuts.append(
            Leak(
                leak_type=LeakType.OTHER,
                title=c.category,
                category=c.category,
                monthly_amount=c.monthly_amount,
                monthly_count=0,
                reducible_amount=cut,
                reason=f"입력한 {c.category} 지출 월 {won(c.monthly_amount)} 중 {won(cut)}을 "
                "줄이면 목표 기간 안에 모으는 데 보탤 수 있어요.",
                tip=CUTTABLE[c.category],
            )
        )
    return sorted(cuts, key=lambda leak: -leak.reducible_amount)


# 항목별 입력의 탐나는전 대상: 식비(외식·장보기)·카페
LOCAL_CATEGORIES = ("식비", "카페")


def local_estimate(
    summary: SpendingSummary, cuts: list[Leak] | None = None, today: date | None = None
) -> LocalCurrencySaving:
    """입력한 식비·카페를 동네 가맹점에서 탐나는전으로 결제했을 때의 최대 적립액.

    같은 화면이 식비·카페를 줄이자고 하면(suggest_cuts) 줄인 뒤 금액을 기준으로 한다.
    식비에는 배달·대형마트처럼 적립이 안 되는 돈도 섞여 있어 최대치다 (estimated=True).
    """
    reduced = {c.category: c.reducible_amount for c in cuts or []}
    rows = [
        {
            "subcategory": c.category,
            "merchant": "",
            "total": c.monthly_amount - reduced.get(c.category, 0),
            "excluded": False,
        }
        for c in summary.categories
        if c.category in LOCAL_CATEGORIES and c.monthly_amount > 0
    ]
    saving = tools.local_currency_saving(rows, 1, today or date.today())
    return saving.model_copy(
        update={"included_merchants": [], "excluded_merchants": [], "estimated": True}
    )
