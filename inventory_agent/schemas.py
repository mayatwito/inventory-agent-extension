"""Strict, typed inputs for model-facing tools. Privileged controls are absent."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EmptyInput(StrictInput):
    pass


class SkuInput(StrictInput):
    sku: StrictStr = Field(min_length=1, max_length=80, description="Exact active product SKU.")


class SalesInput(SkuInput):
    exclude_sales_ids: list[StrictStr] = Field(
        default_factory=list,
        max_length=20,
        description="Optional annotated event IDs found in this SKU's in-window history; ordinary rows cannot be excluded.",
    )


class SupplierOptionsInput(StrictInput):
    sku: StrictStr | None = Field(default=None, description="Optional active SKU filter; omit to list the active scenario catalog.")


class SupplierSelectionInput(SkuInput):
    supplier_id: StrictStr | None = Field(default=None, description="Optional supplier ID; omit to select deterministically.")


class OrderLineInput(StrictInput):
    sku: StrictStr = Field(min_length=1, max_length=80, description="Exact active SKU offered by the selected supplier.")
    quantity: StrictInt = Field(gt=0, description="Positive integer units; must satisfy supplier and product MOQ and pack size.")


class OrderLinesInput(StrictInput):
    supplier_id: StrictStr = Field(min_length=1, max_length=80, description="Supplier identifier from the active scenario catalog.")
    lines: list[OrderLineInput] = Field(min_length=1, max_length=12, description="Unique SKU lines with positive whole-unit quantities.")


class CreateOrderInput(OrderLinesInput):
    idempotency_key: StrictStr = Field(min_length=1, max_length=120, description="Reuse only when retrying the exact same payload.")


class PurchaseOrderInput(StrictInput):
    po_id: StrictInt = Field(gt=0, description="Existing positive purchase-order identifier.")


class DecisionInput(StrictInput):
    decision_type: StrictStr = Field(min_length=1, max_length=80, description="Short type label for the inventory decision.")
    rationale: StrictStr = Field(min_length=1, max_length=2000, description="Concise explanation to record in the decision log.")
    related_po_id: StrictInt | None = Field(default=None, gt=0, description="Optional existing purchase-order identifier.")
