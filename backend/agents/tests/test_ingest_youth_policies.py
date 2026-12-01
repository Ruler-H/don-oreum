"""온통청년 정책 수집 배치 테스트. API·BigQuery 는 mock 한다."""

from datetime import date, timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.core.management import CommandError, call_command

from agents.management.commands import ingest_youth_policies as cmd

NATIONAL_ZIPS = ",".join(f"{11000 + i}" for i in range(250))
TOMORROW = (date.today() + timedelta(days=1)).strftime("%Y%m%d")


def policy(name, zips, large="주거", middle="전월세 및 주거급여 지원", end=TOMORROW, **extra):
    return {
        "plcyNo": f"P-{name}",
        "plcyNm": name,
        "zipCd": zips,
        "lclsfNm": large,
        "mclsfNm": middle,
        "bizPrdBgngYmd": "20260101",
        "bizPrdEndYmd": end,
        "sprtTrgtAgeLmtYn": "Y",
        "sprtTrgtMinAge": "19",
        "sprtTrgtMaxAge": "39",
        "plcySprtCn": "월 20만 원\r\n최대 12개월",
        **extra,
    }


@pytest.mark.parametrize(
    ("p", "scope"),
    [
        (policy("제주 월세", "50110,50130"), "jeju"),
        (policy("제주시만", "50110", large="일자리", middle="취업"), "jeju"),  # 제주는 분야 무관
        (
            policy("청년도약계좌", NATIONAL_ZIPS, large="복지문화", middle="취약계층 및 금융지원"),
            "national",
        ),
        (policy("전국 전세", NATIONAL_ZIPS), "national"),
    ],
)
def test_제주_정책과_전국_금융_주거_정책을_고른다(p, scope):
    assert cmd.to_row(p)["scope"] == scope


@pytest.mark.parametrize(
    "p",
    [
        # 전국이지만 금융·주거가 아님 (대분류 이름에 '금융'이 들어 있어도 중분류가 건강)
        policy("금연", NATIONAL_ZIPS, large="금융･복지･문화", middle="건강"),
        policy("광주 주거", "29110,29140"),  # 다른 지역 일부
        policy("지역 없음", ""),
    ],
)
def test_그_밖의_정책은_뺀다(p):
    assert cmd.to_row(p) is None


def test_행은_나이_기간_진행_여부를_정리한다():
    row = cmd.to_row(policy("제주 월세", "50110,50130"))

    assert (row["min_age"], row["max_age"]) == (19, 39)
    assert row["biz_end"] == date.today().isoformat() or row["biz_end"] > date.today().isoformat()
    assert row["is_active"] is True
    assert row["support"] == "월 20만 원\n최대 12개월"
    assert row["region_count"] == 2

    ended = cmd.to_row(policy("끝남", "50110", end="20250101"))
    assert ended["is_active"] is False

    no_limit = cmd.to_row(policy("나이 무관", "50110", sprtTrgtAgeLmtYn="N"))
    assert (no_limit["min_age"], no_limit["max_age"]) == (None, None)


def test_RAG_문서는_비어_있지_않은_항목만_쓴다():
    text = cmd.to_markdown(cmd.to_row(policy("제주 월세", "50110,50130")))

    assert text.startswith("# 제주 월세\n")
    assert "## 대상 지역\n제주특별자치도 (제주시·서귀포시)" in text
    assert "## 지원 나이\n만 19~39세" in text
    assert "## 신청 방법" not in text


def response(items, total):
    r = MagicMock(status_code=200)
    r.json.return_value = {"result": {"pagging": {"totCount": total}, "youthPolicyList": items}}
    return r


def test_모든_페이지를_받는다():
    pages = [
        response([policy("a", "50110")] * 100, 150),
        response([policy("b", "50110")] * 50, 150),
    ]
    with patch.object(cmd.requests, "get", side_effect=pages) as get:
        result = cmd.fetch_all("KEY")

    assert len(result) == 150
    assert [c.kwargs["params"]["pageNum"] for c in get.call_args_list] == [1, 2]
    assert get.call_args.kwargs["params"]["zipCd"] == "50110,50130"


def test_오류_메시지에_인증키를_남기지_않는다():
    error = requests.ConnectionError("https://www.youthcenter.go.kr/...?apiKeyNm=SECRET-KEY")
    with patch.object(cmd.requests, "get", side_effect=error), pytest.raises(CommandError) as exc:
        cmd.fetch_all("SECRET-KEY")

    assert "SECRET-KEY" not in str(exc.value)

    with patch.object(cmd.requests, "get", return_value=MagicMock(status_code=401)):
        with pytest.raises(CommandError, match="HTTP 401"):
            cmd.fetch_all("SECRET-KEY")


def test_키가_없으면_실행하지_않는다(settings):
    settings.YOUTH_API_KEY = ""

    with pytest.raises(CommandError, match="YOUTH_API_KEY"):
        call_command("ingest_youth_policies", "--dry-run")


def test_문서를_내보내고_적재한다(settings, tmp_path):
    settings.YOUTH_API_KEY = "KEY"
    items = [policy("제주 월세", "50110,50130"), policy("광주", "29110")]
    out = StringIO()
    with (
        patch.object(cmd, "fetch_all", return_value=items),
        patch.object(cmd, "load") as load,
    ):
        call_command("ingest_youth_policies", "--export-dir", str(tmp_path), stdout=out)

    assert "받은 정책 2개 → 선택 1개 (제주 1, 전국 금융·주거 0)" in out.getvalue()
    assert (tmp_path / "P-제주 월세.md").exists()
    [rows] = load.call_args.args
    assert [r["name"] for r in rows] == ["제주 월세"]
