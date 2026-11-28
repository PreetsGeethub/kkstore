export type AIProduct = {
  id: string;
  name: string;
  category: string;
  price: number;
  stock: number;
  image_url: string | null;
};

export type PendingOrderItem = {
  variant_id: string;
  quantity: number;
  product_name: string;
  color: string;
  size: string;
  unit_price: number;
  line_total: number;
  image_url: string | null;
};

export type PendingOrderAddress = {
  full_name: string;
  phone: string;
  address_line1: string;
  address_line2: string | null;
  city: string;
  state: string;
  postal_code: string;
  country: string;
};

export type PendingOrder = {
  success: true;
  items: PendingOrderItem[];
  total_items: number;
  subtotal: number;
  shipping_fee: number;
  total: number;
  shipping_address: PendingOrderAddress;
  coupon_code: string | null;
};

export type AIChatResponse = {
  conversation_id: string;
  message: string;
  products: AIProduct[];
  pending_order: PendingOrder | null;
};

const AI_URL = process.env.NEXT_PUBLIC_AI_URL;

if (!AI_URL) {
  throw new Error("NEXT_PUBLIC_AI_URL is not configured.");
}

export async function sendAIMessage(
  message: string,
  conversationId?: string
): Promise<AIChatResponse> {
  const response = await fetch(`${AI_URL}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    credentials: "include",
    body: JSON.stringify({
      message,
      conversation_id: conversationId ?? null,
    }),
  });

  if (!response.ok) {
    throw new Error(`AI request failed with status ${response.status}`);
  }

  const data: AIChatResponse = await response.json();

  return data;
}