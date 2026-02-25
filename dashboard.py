"""
dashboard.py
Solara Market – Transaction Drop Detective Dashboard
Interactive Dash app with 5 analytical tabs, reading directly from DuckDB.

Run: python dashboard.py
Then open http://localhost:8050
"""

from __future__ import annotations

import json
from pathlib import Path

import dash
import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import Input, Output, dcc, html

ROOT    = Path(__file__).parent
DB_PATH = ROOT / "data" / "solara.duckdb"
HYP_JSON = ROOT / "data" / "hypotheses.json"

# ── Data loading ─────────────────────────────────────────────────────────────

def load_data() -> dict[str, pd.DataFrame]:
    """Load all mart tables from DuckDB into pandas DataFrames."""
    con = duckdb.connect(str(DB_PATH), read_only=True)
    data = {
        "psp":     con.execute("SELECT * FROM main.mart_psp_performance").df(),
        "country": con.execute("SELECT * FROM main.mart_country_metrics").df(),
        "method":  con.execute("SELECT * FROM main.mart_payment_method_metrics").df(),
        "time":    con.execute("SELECT * FROM main.mart_time_series").df(),
        "lifecycle": con.execute("""
            SELECT country, status, currency,
                   COUNT(*)       AS cnt,
                   SUM(amount)    AS total_amount
            FROM raw.transactions
            GROUP BY country, status, currency
            ORDER BY country, status
        """).df(),
    }
    con.close()
    for df in data.values():
        for col in df.columns:
            if col in ("tx_week", "tx_date"):
                df[col] = pd.to_datetime(df[col])
    return data


def load_hypotheses() -> list[dict]:
    if HYP_JSON.exists():
        with open(HYP_JSON) as f:
            return json.load(f)
    return []


def load_anomalies() -> pd.DataFrame:
    p = ROOT / "data" / "anomalies.csv"
    if p.exists():
        return pd.read_csv(p)
    return pd.DataFrame()


# ── KPI helpers ───────────────────────────────────────────────────────────────

def kpi_cards(country_df: pd.DataFrame) -> list:
    total     = int(country_df["total_attempts"].sum())
    captured  = int(country_df["success_count"].sum())
    dropped   = int(country_df["drop_count"].sum())
    conv_rate = round(100.0 * captured / total, 1) if total else 0

    def card(title: str, value: str, color: str) -> html.Div:
        return html.Div([
            html.P(title, style={"margin": "0", "fontSize": "13px", "color": "#888"}),
            html.H3(value, style={"margin": "4px 0", "color": color}),
        ], style={
            "background": "#32353D", "borderRadius": "8px",
            "padding": "16px 20px", "flex": "1", "minWidth": "160px",
        })

    return [
        card("Total Attempts",   f"{total:,}",        "#E8EAF5"),
        card("Captured",         f"{captured:,}",     "#E0ED80"),
        card("Dropped",          f"{dropped:,}",      "#e06c75"),
        card("Conversion Rate",  f"{conv_rate:.1f}%", "#3E4FE0"),
    ]


# ── Tab content builders ──────────────────────────────────────────────────────

def tab_overview(data: dict) -> html.Div:
    df = data["country"].copy()

    # Daily overall conversion rate
    daily = df.groupby("tx_date").agg(
        total=("total_attempts", "sum"),
        success=("success_count", "sum"),
    ).reset_index()
    daily["conversion_rate"] = 100.0 * daily["success"] / daily["total"]

    fig_trend = px.line(
        daily, x="tx_date", y="conversion_rate",
        title="Overall Daily Conversion Rate",
        labels={"tx_date": "Date", "conversion_rate": "Conversion Rate (%)"},
        color_discrete_sequence=["#3E4FE0"],
    )
    fig_trend.add_hline(
        y=daily["conversion_rate"].mean(), line_dash="dash",
        line_color="#e06c75",
        annotation_text=f"Avg {daily['conversion_rate'].mean():.1f}%",
    )
    fig_trend.update_layout(**_dark_layout())

    # Weekly conversion rate trend by country
    weekly_country = df.groupby(["tx_date", "country"]).agg(
        total=("total_attempts", "sum"),
        success=("success_count", "sum"),
    ).reset_index()
    weekly_country["conversion_rate"] = (
        100.0 * weekly_country["success"] / weekly_country["total"]
    )

    fig_country_trend = px.line(
        weekly_country, x="tx_date", y="conversion_rate", color="country",
        title="Conversion Rate Trend by Country",
        labels={
            "tx_date": "Date",
            "conversion_rate": "Conversion Rate (%)",
            "country": "Country",
        },
        color_discrete_sequence=["#3E4FE0", "#E0ED80", "#e06c75"],
    )
    fig_country_trend.update_layout(**_dark_layout())

    # ── Insight computations ──────────────────────────────────────────────────
    psp_df    = data["psp"].copy()
    method_df = data["method"].copy()
    time_df   = data["time"].copy()

    # 1. PSP: compare early vs late half of weeks — find biggest decliner
    weeks_sorted = sorted(psp_df["tx_week"].dropna().unique())
    mid = max(1, len(weeks_sorted) // 2)
    early_w, late_w = set(weeks_sorted[:mid]), set(weeks_sorted[mid:])
    early_agg = (
        psp_df[psp_df["tx_week"].isin(early_w)]
        .groupby("psp").agg(t=("total_attempts","sum"), a=("approved_count","sum"))
        .assign(rate=lambda x: 100.0 * x["a"] / x["t"])
    )
    late_agg = (
        psp_df[psp_df["tx_week"].isin(late_w)]
        .groupby("psp").agg(t=("total_attempts","sum"), a=("approved_count","sum"))
        .assign(rate=lambda x: 100.0 * x["a"] / x["t"])
    )
    psp_merged = early_agg[["rate"]].join(late_agg[["rate"]], lsuffix="_early", rsuffix="_late").dropna()
    psp_merged["delta"] = psp_merged["rate_late"] - psp_merged["rate_early"]
    worst_psp_row = psp_merged.sort_values("delta").iloc[0] if not psp_merged.empty else None
    psp_name  = psp_merged.sort_values("delta").index[0] if worst_psp_row is not None else "N/A"
    psp_delta = worst_psp_row["delta"] if worst_psp_row is not None else 0.0

    # 2. Payment method: lowest overall approval rate
    method_agg = method_df.groupby("payment_method").agg(
        t=("total_attempts","sum"), a=("approved_count","sum")
    ).reset_index()
    method_agg["rate"] = 100.0 * method_agg["a"] / method_agg["t"]
    worst_method_row = method_agg.sort_values("rate").iloc[0] if not method_agg.empty else None
    method_name = worst_method_row["payment_method"] if worst_method_row is not None else "N/A"
    method_rate = worst_method_row["rate"] if worst_method_row is not None else 0.0

    # 3. Geographic: country with lowest conversion rate
    country_agg = df.groupby("country").agg(
        t=("total_attempts","sum"), s=("success_count","sum")
    ).reset_index()
    country_agg["rate"] = 100.0 * country_agg["s"] / country_agg["t"]
    best_country_row  = country_agg.sort_values("rate", ascending=False).iloc[0] if not country_agg.empty else None
    worst_country_row = country_agg.sort_values("rate").iloc[0] if not country_agg.empty else None
    worst_country = worst_country_row["country"] if worst_country_row is not None else "N/A"
    worst_country_rate = worst_country_row["rate"] if worst_country_row is not None else 0.0
    best_country  = best_country_row["country"] if best_country_row is not None else "N/A"
    best_country_rate  = best_country_row["rate"] if best_country_row is not None else 0.0

    # 4. Time-of-day: hour with highest failure rate
    hourly_agg = time_df.groupby("hour_of_day").agg(
        t=("total_attempts","sum"), f=("fail_count","sum")
    ).reset_index()
    hourly_agg["failure_rate"] = 100.0 * hourly_agg["f"] / hourly_agg["t"]
    peak_row = hourly_agg.sort_values("failure_rate", ascending=False).iloc[0] if not hourly_agg.empty else None
    peak_hour = int(peak_row["hour_of_day"]) if peak_row is not None else 0
    peak_rate = peak_row["failure_rate"] if peak_row is not None else 0.0

    # ── Insight cards ─────────────────────────────────────────────────────────
    def insight_card(label: str, title: str, body: str, metric: str, color: str) -> html.Div:
        return html.Div([
            html.Div(label, style={
                "fontSize": "10px", "fontWeight": "700", "letterSpacing": "1px",
                "color": color, "marginBottom": "6px", "textTransform": "uppercase",
            }),
            html.Div(title, style={
                "fontSize": "14px", "fontWeight": "600",
                "color": "#E8EAF5", "marginBottom": "6px",
            }),
            html.Div(body, style={
                "fontSize": "12px", "color": "#A0A3AB", "lineHeight": "1.5", "marginBottom": "12px",
            }),
            html.Div(metric, style={"fontSize": "24px", "fontWeight": "700", "color": color}),
        ], style={
            "background": "#32353D", "borderRadius": "8px",
            "padding": "16px 20px", "flex": "1", "minWidth": "220px",
            "borderLeft": f"4px solid {color}",
        })

    psp_body = (
        f"{psp_name} approval rate dropped {abs(psp_delta):.1f} pp comparing the first half to the second half of the period."
        if psp_delta < 0 else
        f"No PSP shows a significant decline. {psp_name} had the smallest gain ({psp_delta:+.1f} pp)."
    )
    psp_metric = f"{psp_delta:+.1f} pp" if psp_delta >= 0 else f"{psp_delta:.1f} pp"
    psp_color  = "#e06c75" if psp_delta < -2 else "#E0ED80"

    method_body = (
        f"{method_name} is the lowest-performing payment method. "
        f"Nearly {100 - method_rate:.0f}% of its transactions are not approved."
    )

    geo_body = (
        f"{worst_country} has the weakest conversion rate while {best_country} leads at {best_country_rate:.1f}%. "
        f"A {best_country_rate - worst_country_rate:.1f} pp gap suggests country-specific routing issues."
    )

    time_body = (
        f"Failures spike at {peak_hour:02d}:00–{(peak_hour+1) % 24:02d}:00. "
        f"Consider proactive monitoring and PSP failover during this window."
    )

    insights_section = html.Div([
        html.H3("Key Findings", style={
            "color": "#E8EAF5", "margin": "28px 0 14px 0", "fontSize": "16px", "fontWeight": "600",
        }),
        html.Div([
            insight_card(
                "PSP Health",
                f"{psp_name} is declining",
                psp_body,
                psp_metric,
                psp_color,
            ),
            insight_card(
                "Payment Methods",
                f"{method_name} has issues",
                method_body,
                f"{method_rate:.1f}% approval",
                "#e06c75" if method_rate < 70 else "#E0ED80",
            ),
            insight_card(
                "Geography",
                f"{worst_country} lags behind",
                geo_body,
                f"{worst_country_rate:.1f}% conversion",
                "#e06c75" if worst_country_rate < 70 else "#E0ED80",
            ),
            insight_card(
                "Time of Day",
                f"Peak failures at {peak_hour:02d}:00",
                time_body,
                f"{peak_rate:.1f}% failure rate",
                "#e06c75" if peak_rate > 15 else "#E0ED80",
            ),
        ], style={"display": "flex", "gap": "12px", "flexWrap": "wrap"}),
    ])

    return html.Div([
        html.Div(kpi_cards(df), style={"display": "flex", "gap": "12px", "marginBottom": "24px", "flexWrap": "wrap"}),
        html.Div([
            dcc.Graph(figure=fig_trend,         style={"flex": "1"}),
            dcc.Graph(figure=fig_country_trend, style={"flex": "1"}),
        ], style={"display": "flex", "gap": "12px"}),
        insights_section,
    ])


def tab_psp(data: dict) -> html.Div:
    df = data["psp"].copy()

    # Aggregate approval rate per PSP (overall)
    agg = df.groupby("psp").agg(
        total=("total_attempts", "sum"),
        approved=("approved_count", "sum"),
        declined=("decline_count", "sum"),
        failed=("fail_count", "sum"),
    ).reset_index()
    agg["approval_rate"] = 100.0 * agg["approved"] / agg["total"]
    agg["decline_rate"]  = 100.0 * agg["declined"] / agg["total"]
    agg["failure_rate"]  = 100.0 * agg["failed"]   / agg["total"]

    fig_bar = px.bar(
        agg, x="psp", y="approval_rate", color="psp",
        title="Overall Approval Rate by PSP",
        labels={"approval_rate": "Approval Rate (%)", "psp": "PSP"},
        color_discrete_sequence=px.colors.qualitative.Safe,
    )
    fig_bar.update_layout(**_dark_layout())

    # Heatmap: PSP × country
    heat = df.groupby(["psp", "country"]).agg(
        total=("total_attempts", "sum"),
        approved=("approved_count", "sum"),
    ).reset_index()
    heat["approval_rate"] = 100.0 * heat["approved"] / heat["total"]
    pivot = heat.pivot(index="psp", columns="country", values="approval_rate")

    fig_heat = go.Figure(go.Heatmap(
        z=pivot.values,
        x=pivot.columns.tolist(),
        y=pivot.index.tolist(),
        colorscale="RdYlGn",
        zmin=40, zmax=90,
        text=[[f"{v:.1f}%" for v in row] for row in pivot.values],
        texttemplate="%{text}",
    ))
    fig_heat.update_layout(
        title="Approval Rate Heatmap: PSP × Country",
        **_dark_layout(),
    )

    # Weekly trend per PSP
    trend = df.groupby(["tx_week", "psp"]).agg(
        total=("total_attempts", "sum"),
        approved=("approved_count", "sum"),
    ).reset_index()
    trend["approval_rate"] = 100.0 * trend["approved"] / trend["total"]

    fig_trend = px.line(
        trend, x="tx_week", y="approval_rate", color="psp",
        title="Weekly Approval Rate Trend by PSP",
        labels={"tx_week": "Week", "approval_rate": "Approval Rate (%)", "psp": "PSP"},
    )
    fig_trend.update_layout(**_dark_layout())

    return html.Div([
        html.Div([
            dcc.Graph(figure=fig_bar,   style={"flex": "1"}),
            dcc.Graph(figure=fig_heat,  style={"flex": "1"}),
        ], style={"display": "flex", "gap": "12px", "marginBottom": "12px"}),
        dcc.Graph(figure=fig_trend),
    ])


def tab_payment_methods(data: dict) -> html.Div:
    df = data["method"].copy()

    # Overall approval by method
    agg = df.groupby("payment_method").agg(
        total=("total_attempts", "sum"),
        approved=("approved_count", "sum"),
    ).reset_index()
    agg["approval_rate"] = 100.0 * agg["approved"] / agg["total"]
    agg = agg.sort_values("approval_rate")

    fig_bar = px.bar(
        agg, x="approval_rate", y="payment_method", orientation="h",
        title="Approval Rate by Payment Method",
        labels={"approval_rate": "Approval Rate (%)", "payment_method": "Method"},
        color="approval_rate", color_continuous_scale="RdYlGn",
        range_color=[40, 90],
    )
    fig_bar.update_layout(**_dark_layout())

    # All payment methods weekly trend
    all_trend = df.groupby(["tx_week", "payment_method"]).agg(
        total=("total_attempts", "sum"),
        approved=("approved_count", "sum"),
    ).reset_index()
    all_trend["approval_rate"] = (
        100.0 * all_trend["approved"] / all_trend["total"]
    )

    fig_all_methods = px.line(
        all_trend, x="tx_week", y="approval_rate", color="payment_method",
        title="Weekly Approval Rate Trend by Payment Method",
        labels={
            "tx_week": "Week",
            "approval_rate": "Approval Rate (%)",
            "payment_method": "Method",
        },
    )
    fig_all_methods.update_layout(**_dark_layout())

    # Method × country heatmap
    heat = df.groupby(["payment_method", "country"]).agg(
        total=("total_attempts", "sum"),
        approved=("approved_count", "sum"),
    ).reset_index()
    heat["approval_rate"] = 100.0 * heat["approved"] / heat["total"]
    pivot = heat.pivot(index="payment_method", columns="country", values="approval_rate").fillna(0)

    fig_heat = go.Figure(go.Heatmap(
        z=pivot.values,
        x=pivot.columns.tolist(),
        y=pivot.index.tolist(),
        colorscale="RdYlGn",
        zmin=40, zmax=90,
        text=[[f"{v:.1f}%" if v > 0 else "N/A" for v in row] for row in pivot.values],
        texttemplate="%{text}",
    ))
    fig_heat.update_layout(
        title="Approval Rate: Payment Method × Country",
        **_dark_layout(),
    )

    return html.Div([
        html.Div([
            dcc.Graph(figure=fig_bar,  style={"flex": "1"}),
            dcc.Graph(figure=fig_heat, style={"flex": "1"}),
        ], style={"display": "flex", "gap": "12px", "marginBottom": "12px"}),
        dcc.Graph(figure=fig_all_methods),
    ])


def tab_time_patterns(data: dict) -> html.Div:
    df = data["time"].copy()

    # Aggregate by hour only
    hourly = df.groupby("hour_of_day").agg(
        total=("total_attempts", "sum"),
        fail=("fail_count", "sum"),
        drop=("drop_count", "sum"),
        success=("success_count", "sum"),
    ).reset_index()
    hourly["failure_rate"]    = 100.0 * hourly["fail"]    / hourly["total"]
    hourly["drop_rate"]       = 100.0 * hourly["drop"]    / hourly["total"]
    hourly["conversion_rate"] = 100.0 * hourly["success"] / hourly["total"]

    fig_hour = px.bar(
        hourly, x="hour_of_day", y="failure_rate",
        title="Failure Rate by Hour of Day",
        labels={"hour_of_day": "Hour (0–23)", "failure_rate": "Failure Rate (%)"},
        color="failure_rate", color_continuous_scale="Reds",
    )
    fig_hour.update_layout(**_dark_layout())

    # Heatmap: hour × day_of_week
    dow_map = {0: "Sun", 1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat"}
    heat_df = df.groupby(["hour_of_day", "day_of_week"]).agg(
        total=("total_attempts", "sum"),
        fail=("fail_count", "sum"),
    ).reset_index()
    heat_df["failure_rate"] = 100.0 * heat_df["fail"] / heat_df["total"]
    heat_df["dow_label"] = heat_df["day_of_week"].map(dow_map)

    pivot = heat_df.pivot(index="hour_of_day", columns="dow_label", values="failure_rate")
    col_order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    pivot = pivot.reindex(columns=[c for c in col_order if c in pivot.columns])

    fig_heat = go.Figure(go.Heatmap(
        z=pivot.values,
        x=pivot.columns.tolist(),
        y=[f"{h:02d}:00" for h in pivot.index],
        colorscale="YlOrRd",
        text=[[f"{v:.1f}%" for v in row] for row in pivot.values],
        texttemplate="%{text}",
    ))
    fig_heat.update_layout(
        title="Failure Rate Heatmap: Hour × Day of Week",
        **_dark_layout(),
    )

    return html.Div([
        html.Div([
            dcc.Graph(figure=fig_hour, style={"flex": "1"}),
            dcc.Graph(figure=fig_heat, style={"flex": "1"}),
        ], style={"display": "flex", "gap": "12px"}),
    ])


def tab_anomalies_insights(anomalies: pd.DataFrame, hypotheses: list[dict]) -> html.Div:
    sev_colors = {"HIGH": "#e06c75", "MEDIUM": "#e5c07b", "LOW": "#98c379"}

    # Anomaly table
    if anomalies.empty:
        anomaly_section = html.P("No anomalies detected. Run anomaly_detection.py first.",
                                 style={"color": "#888"})
    else:
        rows = []
        for _, row in anomalies.iterrows():
            rows.append(html.Tr([
                html.Td(row["anomaly_type"].replace("_", " ").title(),
                        style={"padding": "8px 12px"}),
                html.Td(row.get("psp", ""), style={"padding": "8px 12px"}),
                html.Td(row.get("country", ""), style={"padding": "8px 12px"}),
                html.Td(row.get("payment_method", ""), style={"padding": "8px 12px"}),
                html.Td(f"{row['delta_pp']:+.1f}pp",
                        style={"padding": "8px 12px",
                               "color": "#e06c75" if row["delta_pp"] < 0 else "#98c379"}),
                html.Td(
                    html.Span(row["severity"],
                              style={"background": sev_colors.get(row["severity"], "#888"),
                                     "borderRadius": "4px", "padding": "2px 8px",
                                     "fontSize": "12px", "color": "#32353D",
                                     "fontWeight": "bold"}),
                    style={"padding": "8px 12px"}
                ),
            ]))

        anomaly_section = html.Table([
            html.Thead(html.Tr([
                html.Th(c, style={"padding": "8px 12px", "textAlign": "left",
                                  "borderBottom": "1px solid #4A4D57", "color": "#888"})
                for c in ["Type", "PSP", "Country", "Method", "Delta", "Severity"]
            ])),
            html.Tbody(rows),
        ], style={"width": "100%", "borderCollapse": "collapse", "color": "#E8EAF5"})

    # Hypothesis cards
    if not hypotheses:
        hyp_section = html.P("No hypotheses generated. Run hypothesis_engine.py first.",
                             style={"color": "#888"})
    else:
        cards = []
        for h in sorted(hypotheses, key=lambda x: {"HIGH": 0, "MEDIUM": 1}.get(x["severity"], 2)):
            border_color = sev_colors.get(h["severity"], "#888")
            causes_list = html.Ul(
                [html.Li(c, style={"marginBottom": "4px"}) for c in h["likely_causes"]],
                style={"paddingLeft": "20px", "color": "#abb2bf"},
            )
            cards.append(html.Div([
                html.Div([
                    html.Span(h["severity"],
                              style={"background": border_color, "borderRadius": "4px",
                                     "padding": "2px 8px", "fontSize": "11px",
                                     "color": "#32353D", "fontWeight": "bold",
                                     "marginRight": "8px"}),
                    html.Strong(h["title"], style={"color": "#E8EAF5"}),
                ], style={"marginBottom": "8px"}),
                html.P(h["finding"], style={"color": "#abb2bf", "marginBottom": "8px"}),
                html.P("Likely causes:", style={"color": "#888", "marginBottom": "4px",
                                                "fontSize": "13px"}),
                causes_list,
                html.P(["Recommendation: ", html.Em(h["recommendation"])],
                       style={"color": "#98c379", "marginTop": "8px", "fontSize": "13px"}),
            ], style={
                "background": "#32353D", "borderLeft": f"4px solid {border_color}",
                "borderRadius": "6px", "padding": "16px", "marginBottom": "12px",
            }))
        hyp_section = html.Div(cards)

    return html.Div([
        html.H4("Detected Anomalies", style={"color": "#E8EAF5", "marginBottom": "12px"}),
        html.Div(anomaly_section,
                 style={"background": "#32353D", "borderRadius": "8px",
                        "padding": "12px", "marginBottom": "24px",
                        "overflowX": "auto"}),
        html.H4("Root Cause Hypotheses", style={"color": "#E8EAF5", "marginBottom": "12px"}),
        hyp_section,
    ])


# ── Transaction Lifecycle tab ─────────────────────────────────────────────────

def tab_lifecycle(data: dict) -> html.Div:
    df = data["lifecycle"].copy()

    # ── Totals ────────────────────────────────────────────────────────────────
    total      = int(df["cnt"].sum())
    captured   = int(df[df["status"] == "Captured"]["cnt"].sum())
    authorized = int(df[df["status"] == "Authorized"]["cnt"].sum())
    declined   = int(df[df["status"] == "Declined"]["cnt"].sum())
    failed     = int(df[df["status"] == "Failed"]["cnt"].sum())
    conv_rate  = round(100.0 * captured / total, 1) if total else 0

    # ── Count KPI cards ───────────────────────────────────────────────────────
    def kpi(title: str, value: str, color: str) -> html.Div:
        return html.Div([
            html.P(title, style={"margin": "0", "fontSize": "12px", "color": "#888"}),
            html.H2(value, style={"margin": "6px 0 0", "color": color, "fontSize": "30px", "fontWeight": "700"}),
        ], style={
            "background": "#32353D", "borderRadius": "8px",
            "padding": "18px 20px", "flex": "1", "minWidth": "130px", "textAlign": "center",
        })

    kpi_row = html.Div([
        kpi("Total Attempts",  f"{total:,}",        "#E8EAF5"),
        kpi("Captured",        f"{captured:,}",     "#E0ED80"),
        kpi("Authorized",      f"{authorized:,}",   "#3E4FE0"),
        kpi("Declined",        f"{declined:,}",     "#e5c07b"),
        kpi("Failed",          f"{failed:,}",       "#e06c75"),
        kpi("Conversion Rate", f"{conv_rate:.1f}%", "#3E4FE0"),
    ], style={"display": "flex", "gap": "12px", "marginBottom": "16px", "flexWrap": "wrap"})

    # ── Amount KPI cards (one per country/currency) ───────────────────────────
    amount_cards = []
    for country, currency in [("Brazil", "BRL"), ("Colombia", "COP"), ("Mexico", "MXN")]:
        cdf = df[df["country"] == country]
        cap_amt   = cdf[cdf["status"] == "Captured"]["total_amount"].sum()
        lost_amt  = cdf[cdf["status"].isin(["Declined", "Failed"])]["total_amount"].sum()
        total_amt = cdf["total_amount"].sum()
        cap_pct   = round(100.0 * cap_amt / total_amt, 1) if total_amt else 0
        amount_cards.append(html.Div([
            html.P(f"{country}  ·  {currency}",
                   style={"margin": "0 0 8px", "fontSize": "12px", "color": "#888", "letterSpacing": "0.05em"}),
            html.P("Captured volume",
                   style={"margin": "0", "fontSize": "11px", "color": "#E0ED80"}),
            html.H3(f"{cap_amt:,.0f}",
                    style={"margin": "2px 0 0", "color": "#E0ED80", "fontSize": "22px"}),
            html.Div(style={"borderTop": "1px solid #3A3D45", "margin": "10px 0"}),
            html.P("Lost to declines & failures",
                   style={"margin": "0", "fontSize": "11px", "color": "#e06c75"}),
            html.H3(f"{lost_amt:,.0f}",
                    style={"margin": "2px 0 0", "color": "#e06c75", "fontSize": "22px"}),
            html.P(f"{100 - cap_pct:.1f}% of total volume",
                   style={"margin": "4px 0 0", "fontSize": "11px", "color": "#888"}),
        ], style={
            "background": "#32353D", "borderRadius": "8px",
            "padding": "18px 20px", "flex": "1", "minWidth": "200px", "textAlign": "center",
        }))

    amount_row = html.Div(
        amount_cards,
        style={"display": "flex", "gap": "12px", "marginBottom": "16px", "flexWrap": "wrap"},
    )

    # ── Funnel chart ──────────────────────────────────────────────────────────
    fig_funnel = go.Figure(go.Funnel(
        y=["Attempted", "Approved", "Captured"],
        x=[total, authorized + captured, captured],
        textinfo="value+percent initial",
        marker={"color": ["#3E4FE0", "#E0ED80", "#A8B840"]},
        connector={"line": {"color": "#555", "width": 2}},
    ))
    fig_funnel.update_layout(title="Transaction Lifecycle Funnel", **_dark_layout())

    # ── Country × Status stacked bar (count) ──────────────────────────────────
    status_order  = ["Captured", "Authorized", "Declined", "Failed"]
    status_colors = {
        "Captured":   "#E0ED80",
        "Authorized": "#3E4FE0",
        "Declined":   "#e5c07b",
        "Failed":     "#e06c75",
    }

    fig_count = go.Figure()
    for status in status_order:
        sdf = df[df["status"] == status].sort_values("country")
        fig_count.add_trace(go.Bar(
            name=status,
            x=sdf["country"],
            y=sdf["cnt"],
            marker_color=status_colors[status],
            text=sdf["cnt"].apply(lambda v: f"{v:,}"),
            textposition="inside",
        ))
    fig_count.update_layout(
        barmode="stack",
        title="Transaction Count by Country & Status",
        xaxis_title="Country", yaxis_title="Transactions",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        **_dark_layout(),
    )

    # ── Country × Status stacked bar (% of volume) ────────────────────────────
    country_totals = df.groupby("country")["total_amount"].sum()
    df["amount_pct"] = df.apply(
        lambda r: 100.0 * r["total_amount"] / country_totals[r["country"]], axis=1
    )

    fig_amount = go.Figure()
    for status in status_order:
        sdf = df[df["status"] == status].sort_values("country")
        fig_amount.add_trace(go.Bar(
            name=status,
            x=sdf["country"],
            y=sdf["amount_pct"],
            marker_color=status_colors[status],
            text=sdf["amount_pct"].apply(lambda v: f"{v:.1f}%"),
            textposition="inside",
        ))
    fig_amount.update_layout(
        barmode="stack",
        title="Volume Distribution by Country & Status (% of total, normalized per currency)",
        xaxis_title="Country", yaxis_title="% of Volume",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        **_dark_layout(),
    )

    return html.Div([
        kpi_row,
        amount_row,
        html.Div([
            dcc.Graph(figure=fig_funnel, style={"flex": "1"}),
            dcc.Graph(figure=fig_count,  style={"flex": "1"}),
        ], style={"display": "flex", "gap": "12px", "marginBottom": "12px"}),
        dcc.Graph(figure=fig_amount),
    ])


# ── Theme ─────────────────────────────────────────────────────────────────────

def _tab_style() -> dict:
    return {
        "color": "#E8EAF5",
        "backgroundColor": "#282A30",
        "border": "1px solid #3A3D45",
        "padding": "8px 18px",
    }


def _tab_selected() -> dict:
    return {
        "color": "#E8EAF5",
        "backgroundColor": "#3E4FE0",
        "border": "1px solid #3E4FE0",
        "padding": "8px 18px",
        "fontWeight": "600",
    }


def _dark_layout() -> dict:
    return dict(
        paper_bgcolor="#32353D",
        plot_bgcolor="#32353D",
        font={"color": "#E8EAF5"},
        xaxis={"gridcolor": "#3A3D45", "linecolor": "#4A4D57"},
        yaxis={"gridcolor": "#3A3D45", "linecolor": "#4A4D57"},
        margin={"t": 50, "b": 40, "l": 50, "r": 20},
    )


# ── App assembly ──────────────────────────────────────────────────────────────

def build_app() -> dash.Dash:
    data        = load_data()
    hypotheses  = load_hypotheses()
    anomalies   = load_anomalies()

    app = dash.Dash(__name__, title="Solara Market · Transaction Drop Detective")
    app.layout = html.Div([
        # Header
        html.Div([
            html.H2("Solara Market · Transaction Drop Detective",
                    style={"margin": "0", "color": "#E8EAF5"}),
            html.P("Payment analytics pipeline powered by DuckDB + dbt",
                   style={"margin": "4px 0 0", "color": "#888", "fontSize": "13px"}),
        ], style={
            "background": "#282A30", "padding": "20px 32px",
            "borderBottom": "1px solid #3A3D45",
        }),

        # Tabs
        html.Div([
            dcc.Tabs(id="tabs", value="overview", children=[
                dcc.Tab(label="Overview",              value="overview",
                        style=_tab_style(), selected_style=_tab_selected()),
                dcc.Tab(label="Transaction Lifecycle", value="lifecycle",
                        style=_tab_style(), selected_style=_tab_selected()),
                dcc.Tab(label="PSP Analysis",          value="psp",
                        style=_tab_style(), selected_style=_tab_selected()),
                dcc.Tab(label="Payment Methods",       value="methods",
                        style=_tab_style(), selected_style=_tab_selected()),
                dcc.Tab(label="Time Patterns",         value="time",
                        style=_tab_style(), selected_style=_tab_selected()),
                dcc.Tab(label="Anomalies & Insights",  value="anomalies",
                        style=_tab_style(), selected_style=_tab_selected()),
            ],
            colors={
                "border": "#3A3D45",
                "primary": "#3E4FE0",
                "background": "#282A30",
            },
            style={"borderBottom": "1px solid #3A3D45"},
        ),

            html.Div(id="tab-content", style={"padding": "24px 32px"}),
        ]),
    ], style={"background": "#1E2026", "minHeight": "100vh", "fontFamily": "Inter, sans-serif"})

    @app.callback(Output("tab-content", "children"), Input("tabs", "value"))
    def render_tab(tab: str) -> html.Div:
        if tab == "overview":
            return tab_overview(data)
        if tab == "lifecycle":
            return tab_lifecycle(data)
        if tab == "psp":
            return tab_psp(data)
        if tab == "methods":
            return tab_payment_methods(data)
        if tab == "time":
            return tab_time_patterns(data)
        if tab == "anomalies":
            return tab_anomalies_insights(anomalies, hypotheses)
        return html.Div("Tab not found")

    return app


if __name__ == "__main__":
    if not DB_PATH.exists():
        raise SystemExit(
            f"DuckDB not found at {DB_PATH}.\n"
            "Run the full pipeline first:\n"
            "  python generate_data.py\n"
            "  python load_raw.py\n"
            "  cd dbt_project && dbt run && cd ..\n"
            "  python anomaly_detection.py\n"
            "  python hypothesis_engine.py"
        )
    app = build_app()
    app.run(debug=False, host="0.0.0.0", port=8050)
