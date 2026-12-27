# GPT-OSS 120B bilingual conversation checks

I used the customer agent with Groq, the development store, real policy retrieval and isolated in-memory threads. Ticket creation was disabled. The checks below summarize a manual review of eight customer turns across three threads. Requests were paced, so these runs do not measure typical latency.

| Thread | Customer turns | Observed behavior |
| --- | --- | --- |
| English | Where is order 1271 and what did I buy? → Can I change its shipping address now? → Is 1254 on my account? | Identified the shipped ThinkPad, remembered the shipment status, cited the address rule and disclosed no details about the missing order. |
| Arabic | ما حالة طلبي رقم 1233 وكيف دفعت ثمنه؟ → إذا أعدت هذا الطلب فكيف سأسترد المبلغ ومتى؟ | Identified delivery and installment payment, then explained cancellation of remaining installments and reimbursement in 7–14 business days. Cited returns and installment policies. |
| English → Arabic → English | Laptop warranty → هل يشمل الضمان تلف الحاسوب بسبب انسكاب الماء عليه؟ → Can I buy a gift card here? | Answered two years, cited the liquid damage exclusion in Arabic, then declined to guess about gift cards. |

The first run exposed unusual citation brackets, an unsupported courier suggestion and a missing follow-up citation. After normalizing brackets and tightening the prompt, the English answer still volunteered a refusal option covered by the cancellation policy without citing that policy. Arabic grammar was occasionally awkward. The warranty follow-up still lacked a source, so the agent now hides old policy excerpts from later prompts. Only the mixed thread was rerun after that last change. All six model calls in that rerun succeeded on Groq and both warranty answers cited `warranty.md`.

For a separate failover check, a simulated Groq HTTP 429 after an order lookup triggered a real Gemini Flash-Lite response. Gemini used the existing tool result without requesting another lookup. A live Groq routing check also classified an order-count request as a data question.

These examples support a local trial. They do not establish a production accuracy rate or a quality advantage over Gemini. See the [single-turn comparison](model_comparison.md) for the separate benchmark.
