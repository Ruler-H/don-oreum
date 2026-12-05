from typing import Any

from core.bigquery import query, table_id


def list_savings_by_term(months: int) -> list[dict[str, Any]]:
    """최신 공시월의 적금 상품 중 저축 기간이 months 인 옵션을 최고 우대 금리 순으로 반환한다.

    한 상품이 적립 유형·금리 유형별로 여러 옵션을 가질 수 있어 옵션 단위로 반환한다.
    """
    products = table_id("saving_products")
    options = table_id("saving_options")
    sql = f"""
        SELECT
            p.fin_co_no,
            p.fin_prdt_cd AS product_code,
            p.kor_co_nm AS bank_name,
            p.fin_prdt_nm AS product_name,
            p.join_way,
            p.spcl_cnd AS special_condition,
            p.join_member,
            p.max_limit,
            p.etc_note,
            o.save_trm AS save_term_months,
            o.intr_rate_type_nm AS rate_type,
            o.rsrv_type_nm AS reserve_type,
            o.intr_rate AS base_rate,
            o.intr_rate2 AS max_rate,
            p.dcls_month AS disclosure_month
        FROM `{products}` AS p
        JOIN `{options}` AS o
            ON o.fin_co_no = p.fin_co_no
            AND o.fin_prdt_cd = p.fin_prdt_cd
            AND o.dcls_month = p.dcls_month
        WHERE p.dcls_month = (SELECT MAX(dcls_month) FROM `{products}`)
            AND o.save_trm = @months
        ORDER BY max_rate DESC, base_rate DESC, bank_name, product_name
    """
    return query(sql, {"months": months})
