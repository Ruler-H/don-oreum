from ninja import Field, Schema


class SavingsQuery(Schema):
    months: int = Field(12, ge=1, le=120, description="저축 기간(개월)")


class SavingOut(Schema):
    fin_co_no: str = Field(description="금융회사 코드")
    product_code: str = Field(description="금융상품 코드")
    bank_name: str
    product_name: str
    join_way: str | None = None
    special_condition: str | None = Field(None, description="우대 조건")
    max_limit: int | None = Field(None, description="최고 한도(원)")
    save_term_months: int
    rate_type: str | None = Field(None, description="저축 금리 유형(단리/복리)")
    reserve_type: str | None = Field(None, description="적립 유형(정액/자유)")
    base_rate: float | None = Field(None, description="기본 금리(%)")
    max_rate: float | None = Field(None, description="최고 우대 금리(%)")
