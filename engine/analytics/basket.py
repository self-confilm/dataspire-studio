"""Category association analysis (support / confidence / lift) at order and customer level."""

from __future__ import annotations

from collections import Counter
from itertools import combinations
from typing import Any, Dict, List

import pandas as pd

from engine.warehouse import Warehouse


def _pair_rules(baskets: pd.Series, min_count: int, top_n: int) -> Dict[str, Any]:
    n = int(len(baskets))
    item_cnt: Counter = Counter()
    pair_cnt: Counter = Counter()
    for items in baskets:
        uniq = sorted(set(items))
        item_cnt.update(uniq)
        if len(uniq) >= 2:
            pair_cnt.update(combinations(uniq, 2))
    rules: List[Dict[str, Any]] = []
    for (a, b), c in pair_cnt.items():
        if c < min_count:
            continue
        sa, sb, sab = item_cnt[a] / n, item_cnt[b] / n, c / n
        for x, y, sx in ((a, b, sa), (b, a, sb)):
            rules.append({
                "antecedent": x,
                "consequent": y,
                "pair_count": int(c),
                "support_pct": round(sab * 100, 4),
                "confidence_pct": round(sab / sx * 100, 2),
                "lift": round(sab / (sa * sb), 2),
            })
    rules.sort(key=lambda r: (-r["lift"], -r["pair_count"]))
    multi = int(sum(1 for b in baskets if len(set(b)) >= 2))
    return {
        "baskets": n,
        "multi_category_baskets": multi,
        "multi_category_share_pct": round(multi * 100.0 / max(n, 1), 2),
        "rules": rules[:top_n],
    }


def compute_category_associations(wh: Warehouse, min_count: int = 8, top_n: int = 25) -> Dict[str, Any]:
    items = wh.query_df(
        """
        SELECT order_id, customer_unique_id, category
        FROM dwd_item_fact
        WHERE order_status NOT IN ('canceled', 'unavailable') AND category IS NOT NULL
        """
    )
    order_baskets = items.groupby("order_id")["category"].apply(list)
    customer_baskets = items.groupby("customer_unique_id")["category"].apply(list)
    return {
        "order_level": _pair_rules(order_baskets, min_count, top_n),
        "customer_level": _pair_rules(customer_baskets, min_count, top_n),
        "notes": [
            "Olist is dominated by single-category orders, so order-level rules are sparse; "
            "customer-level (cross-order) baskets capture repeat cross-category behavior.",
            "lift > 1 means the pair co-occurs more often than independence would predict.",
        ],
    }
