from fastapi import APIRouter, HTTPException

from app.product_registry import (
    ARCHITECTURE_BLUEPRINT,
    get_product_definition,
    get_stack_summary,
    list_product_definitions,
)


router = APIRouter(tags=["products"])


@router.get("/products")
def list_products():
    return {
        "products": list_product_definitions(),
        "stack_summary": get_stack_summary(),
        "architecture": ARCHITECTURE_BLUEPRINT,
    }


@router.get("/products/stack/summary")
def get_product_stack_summary():
    return get_stack_summary()


@router.get("/products/{product_key}")
def get_product(product_key: str):
    product = get_product_definition(product_key)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@router.get("/system/architecture")
def get_architecture():
    return ARCHITECTURE_BLUEPRINT
