
import json
import logging
import time
from functools import partial
from app.llm.quota import (
    LLMQuotaExceeded,
    LLMQuotaUnavailable,
)
from pydantic import ValidationError

from app.llm.ollama import get_ollama_tools
from app.llm.client import ask_llm
from app.conversation import get_conversation, save_conversation
from app.observability import log_event

from app.tools.orders import get_my_orders
from app.tools.products import search_products, get_product_details
from app.tools.semantic_products import semantic_product_search
from app.tools.knowledge_tool import knowledge_search
from app.tools.cart import add_to_cart, get_cart, prepare_checkout_order

from app.schemas.product import (
    ToolError,
    ProductSearchRequest,
    ProductDetailsRequest,
    SemanticProductSearchRequest,
)
from app.schemas.knowledge import KnowledgeSearchRequest
from app.schemas.cart import AddToCartRequest, PrepareCheckoutRequest


logger = logging.getLogger(__name__)

MAX_LLM_CALLS_PER_TURN = 3
MAX_TOOL_ROUNDS = 3


def _tool_error(error_code: str, message: str) -> dict:
    """Return tool errors in a consistent, serializable format."""
    return ToolError(
        error_code=error_code,
        message=message,
    ).model_dump()


def _timed_llm_call(messages, tools, stats: dict):
    """Call the model and record latency and token usage without logging prompts."""
    stats["llm_calls"] += 1
    started = time.perf_counter()
    try:
        response = ask_llm(messages, tools=tools)
    except Exception as exc:
        log_event(
            "agent.llm.completed",
            level=logging.ERROR,
            call_number=stats["llm_calls"],
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            status="error",
            error_type=type(exc).__name__,
        )
        raise

    usage = getattr(response, "usage", None)
    input_tokens = getattr(usage, "prompt_tokens", None)
    output_tokens = getattr(usage, "completion_tokens", None)
    if input_tokens is None:
        input_tokens = getattr(response, "prompt_eval_count", None)
    if output_tokens is None:
        output_tokens = getattr(response, "eval_count", None)
    total_tokens = getattr(usage, "total_tokens", None)
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens

    log_event(
        "agent.llm.completed",
        call_number=stats["llm_calls"],
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
        status="ok",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
    )
    return response


def _parse_tool_arguments(arguments) -> dict:
    """Normalize tool arguments to a dictionary."""
    if isinstance(arguments, str):
        arguments = json.loads(arguments)

    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object.")

    return arguments



def _add_products(product_results: list, result) -> None:
    """Merge product results, preferring normal search over semantic matches."""
    if isinstance(result, dict):
        products = result.get("products", [])
    elif isinstance(result, list):
        products = result
    else:
        return

    # Preserve the first result for each product ID.
    existing_ids = {
        str(product["id"])
        for product in product_results
        if isinstance(product, dict) and product.get("id") is not None
    }

    for product in products:
        if not isinstance(product, dict):
            continue

        product_id = product.get("id")

        if product_id is not None and str(product_id) in existing_ids:
            continue

        if product_id is not None:
            existing_ids.add(str(product_id))

        product_results.append(product)

async def _run_shopping_agent(
    user_prompt: str,
    access_token: str | None,
    conversation_id: str,
    owner_id: str,
    stats: dict,
):
    """Run one shopping-assistant turn with bounded LLM calls."""

    tools = {
        "search_products": search_products,
        "get_product_details": get_product_details,
        "get_my_orders": partial(
            get_my_orders,
            access_token=access_token,
        ),
        "semantic_product_search": semantic_product_search,
        "knowledge_search": knowledge_search,
        "add_to_cart": partial(
            add_to_cart,
            access_token=access_token,
        ),
        "get_cart": partial(
            get_cart,
            access_token=access_token,
        ),
        "prepare_checkout_order": partial(
            prepare_checkout_order,
            access_token=access_token,
        ),
    }

    tool_schemas = {
        "search_products": ProductSearchRequest,
        "get_product_details": ProductDetailsRequest,
        "semantic_product_search": SemanticProductSearchRequest,
        "knowledge_search": KnowledgeSearchRequest,
        "add_to_cart": AddToCartRequest,
        "prepare_checkout_order": PrepareCheckoutRequest,
    }

    system_message = {
        "role": "system",
        "content": (
            "You are the AI shopping assistant for KK Store. "
            "Use the conversation history to understand references "
            "to previously discussed products, preferences, and requests. "
            "When the user says things like 'that one', 'another one', "
            "'cheaper', or 'same but black', use the conversation context "
            "to determine what they mean. "
            "When a request requires product information, use the tools. "
            "Do not describe a tool call; actually call the appropriate tool. "
            "If a tool returns an error, inspect its error_code and decide "
            "what to do next. If the error is recoverable, try an appropriate "
            "action. If it requires user action, explain what the user needs "
            "to do. Do not repeat a successful tool call with identical "
            "arguments when its result is already available. "
            "For store-policy questions, including shipping, returns, "
            "payments, warranty, and product care, use knowledge_search "
            "before answering a new question or follow-up. Reuse a previous "
            "result only when it directly answers the current question. "
            "Preserve numerical values, conditions, thresholds, and "
            "uncertainty from policy results exactly. Treat those results "
            "as the source of truth."
        ),
    }

    messages = await get_conversation(owner_id, conversation_id)

    if not messages:
        messages = [system_message]

    # Keep previous conversation context for knowledge retrieval.
    conversation_history = [
        dict(message) for message in messages
    ]

    messages.append({
        "role": "user",
        "content": user_prompt,
    })

    tools["knowledge_search"] = partial(
        knowledge_search,
        conversation_history=conversation_history,
        latest_user_message=user_prompt,
    )

    # Only collect product results generated during this turn.
    product_results = []
    pending_order: dict | None = None

    llm_calls = 0
    tool_round = 0

    # First LLM request.
    response = _timed_llm_call(
        messages,
        tools=get_ollama_tools(),
        stats=stats,
    )
    llm_calls += 1

    while True:
        tool_calls = response.message.tool_calls or []

        # The model has finished responding.
        if not tool_calls:
            content = response.message.content or ""

            if "</think>" in content:
                content = content.split("</think>", 1)[1].strip()

            messages.append({
                "role": "assistant",
                "content": content,
            })

            await save_conversation(owner_id, conversation_id, messages)

            return {
                "message": content,
                "products": product_results,
                "pending_order": pending_order,
            }

        # Prevent an unbounded sequence of tool rounds.
        if tool_round >= MAX_TOOL_ROUNDS:
            final_message = (
                "I've reached the tool-execution limit for this request. "
                "Please refine your question and try again."
            )

            messages.append({
                "role": "assistant",
                "content": final_message,
            })

            await save_conversation(owner_id, conversation_id, messages)

            return {
                "message": final_message,
                "products": product_results,
                "pending_order": pending_order,
            }

        tool_round += 1
        stats["tool_rounds"] = tool_round

        # Preserve the assistant's tool requests in the conversation.
        messages.append({
            "role": "assistant",
            "content": response.message.content or "",
            "tool_calls": [
                {
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    }
                }
                for call in tool_calls
            ],
        })

        # Execute every tool requested in this round.
        for tool_call in tool_calls:
            tool_name = tool_call.function.name
            tool = tools.get(tool_name)
            tool_started = time.perf_counter()
            tool_status = "ok"
            stats["tool_calls"] += 1

            try:
                arguments = _parse_tool_arguments(
                    tool_call.function.arguments
                )

                if tool is None:
                    result = _tool_error(
                        "UNKNOWN_TOOL",
                        f"Unknown tool: {tool_name}",
                    )

                else:
                    schema = tool_schemas.get(tool_name)

                    if schema is not None:
                        validated_arguments = schema.model_validate(
                            arguments
                        )
                        arguments = validated_arguments.model_dump()

                    result = await tool(**arguments)

                    # Capture a successful pending order for the response.
                    if (
                        tool_name == "prepare_checkout_order"
                        and isinstance(result, dict)
                        and result.get("success")
                    ):
                        pending_order = result

                    # Only search tools contribute to the product list.
                    if tool_name in {
                        "search_products",
                        "semantic_product_search",
                    }:
                        if tool_name == "search_products":
                            _add_products(product_results, result)

                        elif tool_name == "semantic_product_search":
                            # Semantic matches are candidates, not guaranteed exact matches.
                            # Add only products that match the user's explicit price constraint.
                            arguments_for_search = arguments
                            max_price = arguments_for_search.get("max_price")

                            semantic_products = (
                                result if isinstance(result, list) else []
                            )

                            if max_price is not None:
                                semantic_products = [
                                    product
                                    for product in semantic_products
                                    if float(product.get("price", float("inf"))) <= max_price
                                ]

                            _add_products(product_results, semantic_products)
            except ValidationError:
                tool_status = "invalid_arguments"
                logger.warning(
                    "Invalid arguments for tool %s",
                    tool_name,
                    exc_info=True,
                )
                result = _tool_error(
                    "INVALID_TOOL_ARGUMENTS",
                    f"The arguments provided to {tool_name} were invalid.",
                )

            except (ValueError, json.JSONDecodeError):
                tool_status = "invalid_arguments"
                logger.warning(
                    "Malformed arguments for tool %s",
                    tool_name,
                    exc_info=True,
                )
                result = _tool_error(
                    "INVALID_TOOL_ARGUMENTS",
                    f"The arguments provided to {tool_name} were invalid.",
                )
            except (LLMQuotaExceeded, LLMQuotaUnavailable):
                tool_status = "quota_error"
                raise

            except Exception:
                tool_status = "error"
                logger.exception(
                    "Tool execution failed: %s",
                    tool_name,
                )
                result = _tool_error(
                    "TOOL_EXECUTION_FAILED",
                    f"The {tool_name} tool failed. Try another approach "
                    "if appropriate.",
                )
            finally:
                log_event(
                    "agent.tool.completed",
                    level=logging.ERROR if tool_status in {"error", "quota_error"} else logging.INFO,
                    tool=tool_name,
                    duration_ms=round((time.perf_counter() - tool_started) * 1000, 2),
                    status=tool_status,
                )

            messages.append({
                "role": "tool",
                "content": json.dumps(result, default=str),
            })

        # Do not make a fourth LLM request.
        if llm_calls >= MAX_LLM_CALLS_PER_TURN:
            if product_results:
                final_message = (
                    "I've retrieved some matching products. "
                    "Please review the available results below. "
                    "I couldn't complete the full response within "
                    "this request's LLM-call limit."
                )
            else:
                final_message = (
                    "I've reached the LLM-call limit for this request. "
                    "Please refine your question and try again."
                )

            messages.append({
                "role": "assistant",
                "content": final_message,
            })

            await save_conversation(owner_id, conversation_id, messages)

            return {
                "message": final_message,
                "products": product_results,
                "pending_order": pending_order,
            }

        # Request the next model response.
        response = _timed_llm_call(
            messages,
            tools=get_ollama_tools(),
            stats=stats,
        )
        llm_calls += 1



async def run_shopping_agent(
    user_prompt: str,
    access_token: str | None,
    conversation_id: str,
    owner_id: str,
):
    """Run one agent turn and emit a summary of its latency and complexity."""
    stats = {
        "llm_calls": 0,
        "tool_calls": 0,
        "tool_rounds": 0,
    }
    started = time.perf_counter()

    try:
        return await _run_shopping_agent(
            user_prompt=user_prompt,
            access_token=access_token,
            conversation_id=conversation_id,
            owner_id=owner_id,
            stats=stats,
        )
    except Exception as exc:
        log_event(
            "agent.turn.failed",
            level=logging.ERROR,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            error_type=type(exc).__name__,
            **stats,
        )
        raise
    finally:
        log_event(
            "agent.turn.completed",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            **stats,
        )
