"""Seed clearly-labelled realistic demo datasets, starter quality rules, and a live BI dashboard."""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy.orm import Session

from app.api.datasets import _persist_new_dataset
from app.core.security import hash_password
from app.core.storage import get_storage
from app.models.entities import (
    Dashboard,
    DashboardPage,
    DashboardWidget,
    DataQualityRule,
    Dataset,
    SavedMetric,
    User,
    Workspace,
)


def _generate_demo_retail_df(seed: int = 42) -> pd.DataFrame:
    rng = random.Random(seed)
    cities = ["New York", "San Francisco", "Chicago", "Austin", "Seattle", "Boston"]
    categories = ["Electronics", "Apparel", "Home & Kitchen", "Sports", "Beauty"]
    segments = ["Consumer", "Corporate", "Enterprise"]
    channels = ["Web", "Mobile App", "Retail Store"]
    start = datetime(2025, 1, 1)

    rows = []
    for i in range(1, 301):
        order_date = start + timedelta(days=rng.randint(0, 360))
        city = rng.choice(cities)
        category = rng.choice(categories)
        qty = rng.randint(1, 6)
        unit_price = round(rng.uniform(18, 420), 2)
        revenue = round(qty * unit_price, 2)
        cost = round(revenue * rng.uniform(0.45, 0.78), 2)
        profit = round(revenue - cost, 2)
        delivery_days = rng.randint(1, 10)
        rating = rng.randint(2, 5)
        cust_id = f"CUST-{rng.randint(1001, 1080)}"
        email = f"{cust_id.lower()}@example.com"

        # Inject realistic data quality defects so profiling & cleaning engines catch real issues
        if i % 17 == 0:
            city = f"  {city.lower()}  "  # whitespace + inconsistent casing
        if i % 23 == 0:
            email = None  # missing PII email
        if i % 19 == 0:
            revenue = None  # missing numeric value
        if i % 29 == 0:
            rating = rng.choice([0, 6])  # violates 1..5 quality rule
        if i % 37 == 0:
            delivery_days = -2  # invalid negative delivery time
        if i in (55, 140, 260):
            revenue = round(revenue * 18, 2) if revenue else 18500.0  # statistical outlier

        rows.append(
            {
                "order_id": f"ORD-{10000 + i}",
                "order_date": order_date.strftime("%Y-%m-%d"),
                "customer_id": cust_id,
                "customer_email": email,
                "segment": rng.choice(segments),
                "channel": rng.choice(channels),
                "city": city,
                "category": category,
                "quantity": qty,
                "unit_price": unit_price,
                "revenue": revenue,
                "cost": cost,
                "profit": profit,
                "delivery_days": delivery_days,
                "customer_rating": rating,
            }
        )

    # Add 6 exact duplicate rows for duplicate detection demo
    for idx in (3, 12, 41, 88, 125, 200):
        rows.append(dict(rows[idx]))

    return pd.DataFrame(rows)


def _generate_demo_customers_df(seed: int = 99) -> pd.DataFrame:
    rng = random.Random(seed)
    regions = ["Northeast", "West", "Midwest", "South"]
    tiers = ["Standard", "Silver", "Gold", "Platinum"]
    rows = []
    for cid in range(1001, 1081):
        join_date = datetime(2023, 1, 1) + timedelta(days=rng.randint(0, 700))
        rows.append(
            {
                "customer_id": f"CUST-{cid}",
                "account_name": f"Account {cid}",
                "region": rng.choice(regions),
                "loyalty_tier": rng.choice(tiers),
                "signup_date": join_date.strftime("%Y-%m-%d"),
                "annual_budget": round(rng.uniform(5000, 120000), 2),
                "is_active": rng.choice([True, True, True, False]),
            }
        )
    return pd.DataFrame(rows)


def seed_demo_data(db: Session) -> None:
    """Idempotently seed demo user, clearly labelled demo datasets, rules, and live dashboard."""
    if db.query(User).count() > 0:
        return

    ws = Workspace(name="DataMend Demo Workspace", description="Preloaded sample workspace with clearly labelled demo datasets.")
    db.add(ws)
    db.flush()

    user = User(
        email="demo@datamend.io",
        full_name="Demo Analyst",
        password_hash=hash_password("DataMend2026!"),
        role="admin",
        workspace_id=ws.id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    retail_df = _generate_demo_retail_df()
    customers_df = _generate_demo_customers_df()

    # Export physical sample CSVs under repo /sample_data for user inspection/re-upload
    sample_dir = Path(__file__).resolve().parents[3] / "sample_data"
    sample_dir.mkdir(parents=True, exist_ok=True)
    retail_csv = sample_dir / "demo_retail_orders.csv"
    cust_csv = sample_dir / "demo_customers.csv"
    retail_df.to_csv(retail_csv, index=False)
    customers_df.to_csv(cust_csv, index=False)

    storage = get_storage()
    raw_retail_key = storage.save_bytes("raw", "csv", retail_csv.read_bytes())
    raw_cust_key = storage.save_bytes("raw", "csv", cust_csv.read_bytes())

    retail_ds = _persist_new_dataset(
        db,
        user,
        name="[DEMO] Retail Orders",
        description="Clearly labelled demo dataset containing realistic data quality defects (missing values, duplicates, casing/whitespace noise, outliers, and PII emails) for testing profiling, cleaning, EDA, and BI.",
        project_name="Retail Analytics Demo",
        source_filename="demo_retail_orders.csv",
        file_format="csv",
        file_size_bytes=retail_csv.stat().st_size,
        raw_key=raw_retail_key,
        df=retail_df,
        meta={"delimiter": ",", "encoding": "utf-8", "is_sample": True},
        is_demo=True,
    )

    _persist_new_dataset(
        db,
        user,
        name="[DEMO] Customer Directory",
        description="Clearly labelled demo dimension table linked to Retail Orders via customer_id for multi-dataset SQL joins and relationships.",
        project_name="Retail Analytics Demo",
        source_filename="demo_customers.csv",
        file_format="csv",
        file_size_bytes=cust_csv.stat().st_size,
        raw_key=raw_cust_key,
        df=customers_df,
        meta={"delimiter": ",", "encoding": "utf-8", "is_sample": True},
        is_demo=True,
    )

    # Starter quality rules grounded in the demo retail schema
    starter_rules = [
        DataQualityRule(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Order ID must be unique",
            description="Ensures no duplicate transaction identifiers exist.",
            dimension="uniqueness",
            rule_type="unique",
            column_name="order_id",
            config_json={},
            severity="critical",
        ),
        DataQualityRule(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Customer rating between 1 and 5",
            description="Validates rating scale integrity.",
            dimension="validity",
            rule_type="range",
            column_name="customer_rating",
            config_json={"min": 1, "max": 5},
            severity="warning",
        ),
        DataQualityRule(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Delivery time must be positive",
            description="Delivery duration cannot be zero or negative.",
            dimension="accuracy",
            rule_type="range",
            column_name="delivery_days",
            config_json={"min": 1, "max": 60},
            severity="critical",
        ),
        DataQualityRule(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Revenue must not be null",
            description="Every order should carry a valid revenue figure.",
            dimension="completeness",
            rule_type="not_null",
            column_name="revenue",
            config_json={},
            severity="warning",
        ),
    ]
    db.add_all(starter_rules)

    # Starter semantic layer metrics
    db.add_all([
        SavedMetric(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Total Revenue",
            description="Sum of order revenue across all records.",
            metric_kind="measure",
            expression="revenue",
            aggregation="sum",
            format_str="currency",
        ),
        SavedMetric(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Total Profit",
            description="Net profit across orders.",
            metric_kind="measure",
            expression="profit",
            aggregation="sum",
            format_str="currency",
        ),
        SavedMetric(
            owner_id=user.id,
            dataset_id=retail_ds.id,
            name="Average Margin %",
            description="Row-level profit margin percentage.",
            metric_kind="measure",
            expression="(profit / revenue) * 100",
            aggregation="mean",
            format_str="percent",
        ),
    ])

    # Starter Executive BI Dashboard reading REAL data from retail_ds
    dash = Dashboard(
        owner_id=user.id,
        name="[DEMO] Retail Performance Overview",
        description="Live dashboard powered by the demo Retail Orders Parquet dataset. Supports filtering, drag-and-drop editing, and multiple pages.",
        theme="slate",
    )
    db.add(dash)
    db.flush()
    page = DashboardPage(dashboard_id=dash.id, name="Executive Summary", page_order=0)
    db.add(page)
    db.flush()
    db.add_all([
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="kpi",
            title="Total Revenue",
            chart_type="kpi",
            config_json={"y_column": "revenue", "aggregation": "sum"},
            layout_json={"x": 0, "y": 0, "w": 4, "h": 2},
        ),
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="kpi",
            title="Total Profit",
            chart_type="kpi",
            config_json={"y_column": "profit", "aggregation": "sum"},
            layout_json={"x": 4, "y": 0, "w": 4, "h": 2},
        ),
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="kpi",
            title="Avg Customer Rating",
            chart_type="kpi",
            config_json={"y_column": "customer_rating", "aggregation": "mean"},
            layout_json={"x": 8, "y": 0, "w": 4, "h": 2},
        ),
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="chart",
            title="Revenue by Category",
            chart_type="bar",
            config_json={"x_column": "category", "y_column": "revenue", "aggregation": "sum"},
            layout_json={"x": 0, "y": 2, "w": 6, "h": 4},
        ),
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="chart",
            title="Monthly Revenue Trend",
            chart_type="line",
            config_json={"x_column": "order_date", "y_column": "revenue", "aggregation": "sum"},
            layout_json={"x": 6, "y": 2, "w": 6, "h": 4},
        ),
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="chart",
            title="Revenue Share by Channel",
            chart_type="donut",
            config_json={"x_column": "channel", "y_column": "revenue", "aggregation": "sum"},
            layout_json={"x": 0, "y": 6, "w": 5, "h": 4},
        ),
        DashboardWidget(
            page_id=page.id,
            dataset_id=retail_ds.id,
            widget_type="chart",
            title="Profit Pareto by City",
            chart_type="pareto",
            config_json={"x_column": "city", "y_column": "profit", "aggregation": "sum"},
            layout_json={"x": 5, "y": 6, "w": 7, "h": 4},
        ),
    ])

    db.commit()
