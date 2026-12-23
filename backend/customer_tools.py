"""Reviewed customer-only corrections. Gold action calls use make_tool_call directly."""

import json
from contextvars import ContextVar
from pathlib import Path

BATCH = "retail.modify_pending_order_items.per_variant.v1"
active = ContextVar("customer_tool_corrections", default=False)


def configured(p):
    file = p / "agent_version/customer_tools.json"
    return json.loads(file.read_text(encoding="utf8")) if file.is_file() else []


def apply_corrections(names, domain):
    if not names:
        return
    if names != [BATCH] or domain != "retail":
        raise ValueError("未知客服工具策略")
    from tau2.environment.environment import Environment
    from tau2.domains.retail.tools import RetailTools

    if getattr(Environment.get_response, "_customer_variant", False):
        return
    response = Environment.get_response
    original = RetailTools.modify_pending_order_items
    from functools import wraps

    @wraps(original)
    def modify(self, order_id, item_ids, new_item_ids, payment_method_id):
        if not active.get() or len(item_ids) < 2 or len(item_ids) != len(new_item_ids):
            return original(self, order_id, item_ids, new_item_ids, payment_method_id)
        # Leave authorization, validation, payment and error behavior to the frozen tool.
        order = self._get_order(order_id)
        pool = list(order.items)
        targets = []
        for item_id in item_ids:
            target = next((item for item in pool if item.item_id == item_id), None)
            if target is None:
                return original(
                    self, order_id, item_ids, new_item_ids, payment_method_id
                )
            pool.remove(target)
            targets.append(target)
        updated = original(self, order_id, item_ids, new_item_ids, payment_method_id)
        for item, new_id in zip(targets, new_item_ids):
            variant = self._get_variant(item.product_id, new_id)
            item.item_id = new_id
            item.price = variant.price
            item.options = variant.options
        return updated

    @wraps(response)
    def wrapped(self, message):
        token = active.set(
            message.requestor == "assistant"
            and message.name == "modify_pending_order_items"
        )
        try:
            return response(self, message)
        finally:
            active.reset(token)

    wrapped._customer_variant = True
    RetailTools.modify_pending_order_items = modify
    Environment.get_response = wrapped
