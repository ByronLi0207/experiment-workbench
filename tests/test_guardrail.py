"""Exercise the checkout decision through the report command."""

import csv
import json
from pathlib import Path

import pytest
from pypdf import PdfReader
from scipy import stats

from abtest_workbench.cli import main


NOTE = "Assigned Nov 23–28. Follow-up 7 days. Exported Dec 6. <Synthetic>"


def checkout_files(tmp_path, *, loss_floor=-1, missing=False, flat=False, equal_conversion=False, **plan_fields):
    data = tmp_path / "checkout-metrics.csv"
    ledger = tmp_path / "checkout-assignments.csv"
    plan = tmp_path / "checkout-plan.json"
    control = [1250] + [100] * 15 + [0] * 64
    treatment = [30] * 40 + [0] * 40
    if flat:
        control, treatment = [0] * 80, [0] * 80
    with data.open("w", encoding="utf-8-sig", newline="") as outcomes, ledger.open(
        "w", encoding="utf-8", newline=""
    ) as assignments:
        rows, roster = csv.writer(outcomes), csv.writer(assignments)
        rows.writerow([" Unit_ID ", "ARM ", " OUTCOME ", " NET_REVENUE_7D_USD ", "Exported at"])
        roster.writerow(["unit_id", "Arm", "Assigned at"])
        for arm, revenues, purchases in (
            ("control", control, 16), ("treatment", treatment, 16 if equal_conversion else 40)
        ):
            rows.writerow([])
            for index, amount in enumerate(revenues):
                key = f"shop-{arm}-{index:05}"
                roster.writerow([key, arm, "2026-11-23T10:15:00Z"])
                if not (missing and arm == "treatment" and index == 79):
                    rows.writerow([key, f" {arm.upper()} ", int(index < purchases), f"{amount:,.2f}", "12/06/2026"])
    fields = {
        "experiment": "Mobile checkout & review",
        "metric": "7-day purchase conversion",
        "baseline_rate": .20,
        "absolute_lift": .30,
        "planned_total": 160,
        "alpha": .10,
        "batch_note": NOTE,
        "revenue_guardrail": {"metric_column": "Net_Revenue_7d_USD", "loss_floor": loss_floor},
        **plan_fields,
    }
    plan.write_text(json.dumps(fields), encoding="utf-8")
    return data, ledger, plan, control, treatment


def run_checkout(tmp_path, data, ledger, plan, *extra):
    output = tmp_path / "report"
    args = ["analyze", "--input", str(data), "--config", str(plan), "--output", str(output)]
    if ledger is not None:
        args += ["--assignments", str(ledger)]
    return main([*args, *extra]), output


@pytest.mark.parametrize(
    "loss_floor,currency,status,decision",
    [(-1, None, "Hold", "Hold rollout"), (-100, " cad ", "Pass", "Rollout criteria met")],
)
def test_joined_report_shares_cohort_and_matches_scipy(tmp_path, capsys, loss_floor, currency, status, decision):
    guardrail = {"metric_column": "Net_Revenue_7d_USD", "loss_floor": loss_floor}
    if currency is not None:
        guardrail["currency"] = currency
    data, ledger, plan, control, treatment = checkout_files(tmp_path, revenue_guardrail=guardrail)
    code, output = run_checkout(tmp_path, data, ledger, plan)
    assert code == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["decision"]["status"] == decision
    assert result["config"]["batch_note"] == NOTE
    assert result["assignment_audit"]["status"] == "complete"
    assert result["srm"]["p_value"] == 1
    assert result["primary"]["effect"] == pytest.approx(.30)
    assert result["primary"]["ci_lower"] > 0
    assert result["primary"]["interval_method"] == "Newcombe"
    revenue = result["revenue_guardrail"]
    assert revenue["metric_column"] == "Net_Revenue_7d_USD"
    assert revenue["loss_floor"] == loss_floor
    currency_code = "USD" if currency is None else "CAD"
    assert result["config"]["revenue_guardrail"]["currency"] == currency_code
    assert revenue["unit"] == f"{currency_code} per assigned user"
    assert revenue["interval_method"] == "Welch"
    assert revenue["status"] == status
    assert revenue["control_mean"] == pytest.approx(sum(control) / len(control))
    assert revenue["treatment_mean"] == pytest.approx(sum(treatment) / len(treatment))
    assert revenue["effect"] == pytest.approx(-19.375)
    interval = stats.ttest_ind(treatment, control, equal_var=False).confidence_interval(confidence_level=.90)
    assert (revenue["ci_lower"], revenue["ci_upper"]) == pytest.approx(interval)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith(decision)
    assert str(output / "index.html") in lines[1]
    assert "shop-control-00000" not in (output / "results.json").read_text(encoding="utf-8")


def test_passing_revenue_cannot_override_primary_interval(tmp_path):
    data, ledger, plan, _, _ = checkout_files(tmp_path, loss_floor=-100, equal_conversion=True)
    code, output = run_checkout(tmp_path, data, ledger, plan)
    assert code == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["primary"]["ci_lower"] < 0
    assert result["revenue_guardrail"]["status"] == "Pass"
    assert result["decision"]["status"] == "Hold rollout"
    assert "7-day purchase conversion" in result["decision"]["detail"]


def test_canadian_checkout_example_keeps_currency_and_batch(tmp_path, capsys):
    examples = Path(__file__).resolve().parents[1] / "examples"
    code, output = run_checkout(
        tmp_path,
        examples / "canada-checkout-metrics-7d.csv",
        examples / "canada-checkout-assignments.csv",
        examples / "canada-checkout-plan.json",
    )
    assert code == 0
    conclusion, location = capsys.readouterr().out.splitlines()
    assert conclusion.startswith("Rollout criteria met.")
    assert location.startswith(f"Open {output / 'index.html'} ")

    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["assignment_audit"]["status"] == "complete"
    assert result["config"]["revenue_guardrail"]["metric_column"] == "net_sales_cad_7d"
    assert result["revenue_guardrail"]["metric_column"] == "net_sales_cad_7d"
    unit = "CAD per assigned user"
    assert result["revenue_guardrail"]["unit"] == unit
    assert unit in (output / "index.html").read_text(encoding="utf-8")
    assert unit in PdfReader(output / "executive-summary.pdf").pages[0].extract_text()

    with (output / "metric-results.csv").open(encoding="utf-8-sig", newline="") as file:
        conversion, revenue = csv.DictReader(file)
    for row in (conversion, revenue):
        assert row["Experiment"] == "Synthetic address autofill"
        assert "Snapshot December 7, 2026" in row["Batch note"]
        assert row["Overall decision"] == "Rollout criteria met"
        assert row["Check"] == "Pass"
    assert revenue["Arm value unit"] == revenue["Difference unit"] == unit
    assert float(revenue["Required lower bound"]) == -1
    assert float(conversion["Difference"]) == pytest.approx(100 * (26 / 48 - 12 / 48))
    # R: combine per-arm Wilson bounds, and run t.test with unequal variances on net sales.
    for row, expected in ((conversion, (9.608012, 45.821114)), (revenue, (26.207777, 148.171806))):
        bounds = (float(row["Lower bound"]), float(row["Upper bound"]))
        assert bounds == pytest.approx(expected, abs=1e-5)


@pytest.mark.parametrize(
    "missing,planned_total,decision",
    [(True, 160, "Hold for incomplete outcomes"), (False, 159, "Fixed-horizon decision unavailable")],
)
def test_joint_inference_waits_for_audit_and_horizon(tmp_path, missing, planned_total, decision):
    data, ledger, plan, _, _ = checkout_files(tmp_path, missing=missing, planned_total=planned_total, batch_note=None)
    extra = ("--reconciliation-output", str(tmp_path / "private.csv")) if missing else ()
    code, output = run_checkout(tmp_path, data, ledger, plan, *extra)
    assert code == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["decision"]["status"] == decision
    assert result["primary"]["ci_lower"] is None
    assert result["revenue_guardrail"]["status"] == "Unavailable"
    assert result["revenue_guardrail"]["ci_lower"] is None
    with (output / "metric-results.csv").open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        assert {"Batch note", "Lower bound", "Upper bound"}.isdisjoint(reader.fieldnames)
        assert "Required lower bound" in reader.fieldnames
        assert [(row["Check"], row["Overall decision"]) for row in reader] == [("Unavailable", decision)] * 2
    if missing:
        with (tmp_path / "private.csv").open(encoding="utf-8", newline="") as file:
            [difference] = list(csv.DictReader(file))
        assert difference["unit_id"] == "shop-treatment-00079"


def test_missing_welch_variation_holds_rollout(tmp_path):
    data, ledger, plan, _, _ = checkout_files(tmp_path, flat=True)
    code, output = run_checkout(tmp_path, data, ledger, plan)
    assert code == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["primary"]["ci_lower"] > 0
    assert result["revenue_guardrail"]["status"] == "Unavailable"
    assert "within-arm variation" in result["revenue_guardrail"]["detail"]
    assert result["decision"]["status"] == "Hold rollout"


def test_revenue_requires_a_roster(tmp_path, capsys):
    data, _, plan, _, _ = checkout_files(tmp_path)
    code, output = run_checkout(tmp_path, data, None, plan)
    assert code == 2 and not output.exists()
    assert "revenue_guardrail requires --assignments" in capsys.readouterr().err


def test_batch_note_also_works_in_conversion_only_reports(tmp_path):
    data, ledger, plan, _, _ = checkout_files(tmp_path, revenue_guardrail=None)
    code, output = run_checkout(tmp_path, data, ledger, plan)
    assert code == 0
    result = json.loads((output / "results.json").read_text(encoding="utf-8"))
    assert result["config"]["batch_note"] == NOTE
    assert "revenue_guardrail" not in result
    assert not (output / "metric-results.csv").exists()
    assert "Exported Dec 6. &lt;Synthetic&gt;" in (output / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({"revenue_guardrail": {"metric_column": "outcome", "loss_floor": -1}}, "metric_column"),
        ({"revenue_guardrail": {"metric_column": "net_revenue", "loss_floor": 1}}, "loss_floor"),
        ({"revenue_guardrail": {"metric_column": "net_revenue", "loss_floor": "-1"}}, "loss_floor"),
        ({"revenue_guardrail": {"metric_column": "net_revenue"}}, "loss_floor"),
        ({"revenue_guardrail": {"metric_column": "net_revenue", "loss_floor": -1, "currency": "C$"}}, "currency"),
        ({"design": "randomized_pairs", "planned_total": None}, "independent"),
        ({"batch_note": "   "}, "batch_note"),
    ],
)
def test_joint_config_errors_name_file_and_field(tmp_path, capsys, fields, expected):
    data, ledger, plan, _, _ = checkout_files(tmp_path, **fields)
    code, output = run_checkout(tmp_path, data, ledger, plan)
    assert code == 2 and not output.exists()
    message = capsys.readouterr().err
    assert "checkout-plan.json" in message and expected in message


@pytest.mark.parametrize("amount,fix", [("12,50", "thousands separators"), ("", "Restore the value")])
def test_revenue_error_names_export_physical_line_and_column(tmp_path, capsys, amount, fix):
    data, ledger, plan, _, _ = checkout_files(tmp_path)
    source = data.read_text(encoding="utf-8-sig")
    data.write_text(source.replace('"1,250.00"', f'"{amount}"'), encoding="utf-8")
    code, output = run_checkout(tmp_path, data, ledger, plan)
    assert code == 2 and not output.exists()
    message = capsys.readouterr().err
    assert "checkout-metrics.csv: CSV line 3, column net_revenue_7d_usd" in message
    assert fix in message
