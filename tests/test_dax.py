import pytest

from keystone.inference.dax_to_sql import UnsupportedDax, translate


@pytest.mark.parametrize("dax,sql", [
    ("DIVIDE(CALCULATE(SUM(fct_loan_monthly[balance]), fct_loan_monthly[days_past_due] >= 30), "
     "SUM(fct_loan_monthly[balance]))",
     "SUM(CASE WHEN days_past_due >= 30 THEN balance END) / NULLIF(SUM(balance), 0)"),
    ("CALCULATE(\n  DISTINCTCOUNT(dim_client[client_golden_id]),\n  dim_client[last_txn_date] >= TODAY() - 90\n)",
     "COUNT(DISTINCT CASE WHEN last_txn_date >= current_date() - 90 THEN client_golden_id END)"),
    ("CALCULATE(DISTINCTCOUNT(dim_client[client_golden_id]), dim_client[open_products] > 0, "
     "dim_client[last_login_date] >= EDATE(TODAY(), -12))",
     "COUNT(DISTINCT CASE WHEN open_products > 0 AND last_login_date >= add_months(current_date(), -12) "
     "THEN client_golden_id END)"),
    ("DISTINCTCOUNT(dim_client[client_golden_id])", "COUNT(DISTINCT client_golden_id)"),
    ("SUMX('Sales Lines', 'Sales Lines'[qty] * 'Sales Lines'[price]) / COUNTROWS('Sales Lines')",
     "SUM(qty * price) / COUNT(*)"),
    ("(SUM(t[a]) - SUM(t[b])) * 2", "(SUM(a) - SUM(b)) * 2"),
    ('CALCULATE(COUNTROWS(t), t[c] = "x" || t[c] = "y")', "COUNT(CASE WHEN (c = 'x' OR c = 'y') THEN 1 END)"),
    ("DIVIDE(SUM(t[a]), SUM(t[b]), 0)", "COALESCE(SUM(a) / NULLIF(SUM(b), 0), 0)"),
    ("IF(SUM(t[a]) > 0, 1, BLANK())", "CASE WHEN SUM(a) > 0 THEN 1 ELSE NULL END"),
])
def test_translate(dax, sql):
    assert translate(dax).sql == sql


def test_base_table_is_the_aggregated_one():
    r = translate('CALCULATE(SUM(fct[amount]), dim_product[type] = "mortgage")')
    assert r.sql == "SUM(CASE WHEN dim_product.type = 'mortgage' THEN amount END)"
    assert r.tables == ["dim_product", "fct"]


MEASURES = {"Sales Amount": "SUMX('Sales', 'Sales'[Quantity] * 'Sales'[Net Price])",
            "Margin": "SUMX ( Sales, Sales[Quantity] * ( Sales[Net Price] - Sales[Unit Cost] ) )"}


def test_measure_references_are_inlined():
    r = translate("DIVIDE ( [Margin], [Sales Amount] )", measures=MEASURES.get)
    assert r.sql == "(SUM(Quantity * (`Net Price` - `Unit Cost`))) / NULLIF((SUM(Quantity * `Net Price`)), 0)"
    assert r.base == "Sales"


def test_calculate_filters_reach_referenced_measures():
    """Real-world bug: the filter was dropped when the expression was a measure reference."""
    r = translate("CALCULATE([Sales Amount], 'Sales'[Channel] = \"Web\")", measures=MEASURES.get)
    assert r.sql == "(SUM(CASE WHEN Channel = 'Web' THEN Quantity * `Net Price` END))"


def test_var_return_switch_and_operators():
    dax = """VAR total = SUM(t[amount])
             VAR big = total > 1000
             RETURN SWITCH(TRUE(), big, "large", ISBLANK(total), "none", "small")"""
    assert translate(dax).sql == ("CASE WHEN SUM(amount) > 1000 THEN 'large' WHEN (SUM(amount) IS NULL) "
                                  "THEN 'none' ELSE 'small' END")
    in_list = translate('CALCULATE(COUNTROWS(t), t[c] IN {"a", "b"})')
    assert in_list.sql == "COUNT(CASE WHEN c IN ('a', 'b') THEN 1 END)"
    assert translate('CALCULATE(SUM(t[x]), t[c] == "a")').sql == "SUM(CASE WHEN c = 'a' THEN x END)"
    assert translate("MAX(SUM(t[a]), 0)").sql == "GREATEST(SUM(a), 0)"


@pytest.mark.parametrize("dax,reason", [
    ("CALCULATE([Sales Amount], SAMEPERIODLASTYEAR('Calendar'[Date]))", "time intelligence"),
    ("SELECTEDVALUE('City'[Name])", "filter context"),
    ("RANKX(ALL('City'[Name]), [Sales Amount])", "filter context"),
])
def test_refusals_name_their_reason(dax, reason):
    with pytest.raises(UnsupportedDax, match=reason):
        translate(dax, measures=MEASURES.get)


@pytest.mark.parametrize("dax", [
    "CALCULATE(SUM(t[a]), FILTER(t, t[b] > 1))",
    "SAMEPERIODLASTYEAR(t[d])",
    "[Unknown] + 1",
    "SUM(t[a]",
])
def test_unsupported_dax_is_refused(dax):
    with pytest.raises(UnsupportedDax):
        translate(dax, measures=lambda n: None)
