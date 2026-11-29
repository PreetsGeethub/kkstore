add_to_cart_tool = {
    "name": "add_to_cart",
    "description": (
        "Adds a product variant to the authenticated customer's cart. "
        "Use this when the customer asks to add, buy, or put a product in "
        "their cart. Requires a valid variant ID — call get_product_details "
        "first to obtain the variant id from the product's variants list."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "variant_id": {
                "type": "string",
                "description": "The ID of the product variant to add.",
            },
            "quantity": {
                "type": "integer",
                "description": "Number of units to add. Defaults to 1.",
                "default": 1,
            },
        },
        "required": ["variant_id"],
    },
}

get_cart_tool = {
    "name": "get_cart",
    "description": (
        "Retrieves the authenticated customer's current cart contents, "
        "including items, quantities, and subtotal. Use this when the customer "
        "asks what is in their cart or wants to review their cart."
    ),
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
    },
}

prepare_checkout_tool = {
    "name": "prepare_checkout_order",
    "description": (
        "Validates the customer's shipping address and live cart, then returns "
        "a structured pending order summary including items, subtotal, shipping "
        "fee, and total. Does NOT place an order or charge the customer. "
        "Use this when the customer wants to review their order before checkout."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "full_name": {
                "type": "string",
                "description": "Full name of the recipient.",
            },
            "phone": {
                "type": "string",
                "description": "10-digit Indian mobile number (starts with 6–9).",
            },
            "address_line1": {
                "type": "string",
                "description": "Street address, house/flat number.",
            },
            "address_line2": {
                "type": "string",
                "description": "Apartment, floor, landmark (optional).",
            },
            "city": {"type": "string", "description": "City name."},
            "state": {"type": "string", "description": "State name."},
            "postal_code": {
                "type": "string",
                "description": "6-digit Indian postal code.",
            },
            "country": {
                "type": "string",
                "description": "Country. Defaults to India.",
                "default": "India",
            },
            "coupon_code": {
                "type": "string",
                "description": "Optional coupon or discount code.",
            },
        },
        "required": [
            "full_name",
            "phone",
            "address_line1",
            "city",
            "state",
            "postal_code",
        ],
    },
}
