import io
import json
from pathlib import Path
import zipfile

import pandas as pd
import pytest

from evaluate import evaluate_frame, estimate_cost, parse_ivv, parse_spy


def config():
    return json.loads((Path(__file__).parent/"protocol.json").read_text(encoding="utf-8"))


def frame(spy_price=100, spy_nav=101, ivv_price=100, ivv_nav=99):
    return pd.DataFrame(dict(spy_close=[spy_price], spy_nav=[spy_nav], ivv_close=[ivv_price], ivv_nav=[ivv_nav]), index=pd.to_datetime(["2026-11-05"]))


def test_fair_value_cashflow_and_direction():
    out=evaluate_frame(frame(),config(),1).iloc[0]
    # 50 shares long at 100 -> NAV 101, 50 short at 100 -> NAV 99.
    assert out.conditional_gross_convergence_usd == pytest.approx(100)
    assert out.illustrative_long == "SPY"
    assert out.illustrative_short == "IVV"
    assert out.conditional_net_convergence_usd == pytest.approx(100-estimate_cost(config(),1))
    assert bool(out.valuation_candidate_only)
    # Even a large theoretical edge cannot enable execution with unverified inputs.
    assert not bool(out.actionable)
    assert not bool(out.executed)


def test_price_level_does_not_create_fake_discount():
    out=evaluate_frame(frame(500,500,200,200),config(),1).iloc[0]
    assert out.conditional_gross_convergence_usd == 0
    assert not bool(out.valuation_candidate_only)


def test_costs_and_stress_are_not_profits():
    cfg=config()
    expected=3+5000*.03*3/365
    assert estimate_cost(cfg,1) == pytest.approx(expected)
    assert estimate_cost(cfg,2) == pytest.approx(2*expected)
    out=evaluate_frame(frame(100,100.01,100,100),cfg,1).iloc[0]
    assert out.conditional_gross_convergence_usd == pytest.approx(.5)
    assert out.conditional_net_convergence_usd < 0
    assert not bool(out.valuation_candidate_only)


@pytest.mark.parametrize("value", [float("nan"),0,-1,float("inf")])
def test_bad_nav_is_rejected(value):
    with pytest.raises(ValueError):
        evaluate_frame(frame(spy_nav=value),config(),1)


def test_xml_repair_preserves_nav_and_distribution_precision():
    xml='''<ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><ss:Worksheet ss:Name="Holdings"><ss:Table><ss:Row><ss:Cell><ss:Data>iShares Core S&amp;P 500 ETF</ss:Data></ss:Cell></ss:Row></ss:Table></ss:Worksheet><ss:Worksheet ss:Name="Historical"><ss:Table><ss:Row><ss:Cell><ss:Data>As Of</ss:Data></ss:Cell><ss:Cell><ss:Data>NAV per Share</ss:Data></ss:Cell></ss:Row><ss:Row><ss:Cell><ss:Data>Nov 05, 2026</ss:Data></ss:Cell><ss:Cell><ss:Data>736.328527</ss:Data></ss:Cell></ss:Row></ss:Table></ss:Worksheet><ss:Worksheet ss:Name="Distributions"><ss:Table><ss:Row><ss:Cell><ss:Data>Record Date</ss:Data></ss:Cell><ss:Cell><ss:Data>Ex-Date</ss:Data></ss:Cell><ss:Cell><ss:Data>Payable Date</ss:Data></ss:Cell><ss:Cell><ss:Data>Total Distribution</ss:Data></ss:Cell></ss:Row><ss:Row><ss:Cell ss:HRef="https://example.test?a=1&b=2"><ss:Data>Sep 15, 2026</ss:Data></ss:Cell><ss:Cell><ss:Data>Sep 15, 2026</ss:Data></ss:Cell><ss:Cell><ss:Data>Sep 18, 2026</ss:Data></ss:Cell><ss:Cell><ss:Data>2.202607</ss:Data></ss:Cell></ss:Row></ss:Table></ss:Worksheet></ss:Workbook>'''
    nav,div,repairs=parse_ivv(xml.encode())
    assert repairs==1
    assert nav.iloc[0]==736.328527
    assert div.iloc[0]==2.202607


def test_xlsx_reader_handles_shared_strings_and_identity():
    ns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    xml=f'''<worksheet xmlns="{ns}"><sheetData><row><c r="A2" t="s"><v>0</v></c><c r="B2" t="s"><v>1</v></c></row><row><c r="A4" t="s"><v>2</v></c><c r="B4" t="s"><v>3</v></c></row><row><c r="A5" t="s"><v>4</v></c><c r="B5"><v>733.080722</v></c></row></sheetData></worksheet>'''
    ss=f'<sst xmlns="{ns}">'+''.join(f'<si><t>{v}</t></si>' for v in ["Ticker Symbol:","SPY","Date","NAV","05-Nov-2026"])+"</sst>"
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("xl/sharedStrings.xml",ss)
        z.writestr("xl/workbook.xml",f'<workbook xmlns="{ns}"><sheets><sheet name="SPY"/></sheets></workbook>')
        z.writestr("xl/worksheets/sheet1.xml",xml)
    assert parse_spy(buf.getvalue(),"NAV").iloc[0] == 733.080722
    with pytest.raises(ValueError):
        parse_spy(buf.getvalue(),"Wrong schema")
