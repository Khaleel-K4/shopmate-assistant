# Retrieval check (step 1.7)

- Embedding model: `intfloat/multilingual-e5-small`
- Arabic question translation: on (`gemini-3.5-flash-lite`)
- Hit rate@4: **15/15** (required: 80%)

| # | Lang | Question | Searched as | Expected | Retrieved (best first, score) | Hit |
|---|---|---|---|---|---|---|
| 1 | en | Can I send back earbuds after I opened the box? | (same) | returns.md | returns.md (0.868), shipping.md (0.854), returns.md (0.840), cancellation.md (0.829) | yes |
| 2 | en | How long is the warranty on a TV? | (same) | warranty.md | warranty.md (0.870), returns.md (0.848), returns.md (0.846), warranty.md (0.842) | yes |
| 3 | en | How many days does delivery to Irbid take? | (same) | shipping.md | shipping.md (0.853), shipping.md (0.804), branches.md (0.788), returns.md (0.784) | yes |
| 4 | en | Is sales tax included in the prices on your website? | (same) | payment.md | payment.md (0.885), payment.md (0.847), payment.md (0.843), installments.md (0.834) | yes |
| 5 | en | My order was already shipped. Can I still cancel it? | (same) | cancellation.md | cancellation.md (0.885), cancellation.md (0.879), cancellation.md (0.876), shipping.md (0.872) | yes |
| 6 | ar | هل يمكنني الدفع نقداً عند الاستلام؟ | Can I pay cash on delivery? | payment.md | payment.md (0.890), payment.md (0.865), cancellation.md (0.852), installments.md (0.846) | yes |
| 7 | ar | ما هي شروط الشراء بالتقسيط؟ | What are the conditions for purchasing in installments? | installments.md | installments.md (0.850), installments.md (0.837), installments.md (0.829), payment.md (0.829) | yes |
| 8 | ar | ما هي أوقات دوام الفروع يوم الجمعة؟ | What are the branch working hours on Friday? | branches.md | branches.md (0.851), branches.md (0.810), branches.md (0.802), branches.md (0.794) | yes |
| 9 | ar | هل تشاركون بياناتي الشخصية مع جهات أخرى؟ | Do you share my personal data with other parties? | privacy.md | privacy.md (0.875), privacy.md (0.843), privacy.md (0.843), privacy.md (0.832) | yes |
| 10 | ar | كم يوماً لدي لإرجاع منتج لا أريده؟ | How many days do I have to return a product I don't want? | returns.md | returns.md (0.895), returns.md (0.883), returns.md (0.865), cancellation.md (0.863) | yes |
| 11 | ar | ما هي مدة الكفالة على التلفزيون؟ | What is the warranty period on the television? | warranty.md | warranty.md (0.858), warranty.md (0.828), warranty.md (0.819), returns.md (0.816) | yes |
| 12 | ar | كم سنة كفالة اللابتوب؟ | How many years is the laptop warranty? | warranty.md | warranty.md (0.875), warranty.md (0.850), warranty.md (0.847), warranty.md (0.846) | yes |
| 13 | ar | الشاشة انكسرت بعد ما وقع الجهاز، هل الكفالة بتغطي التصليح؟ | The screen broke after the device dropped, does the warranty cover the repair? | warranty.md | warranty.md (0.894), warranty.md (0.876), warranty.md (0.848), warranty.md (0.844) | yes |
| 14 | ar | قديش بياخد التوصيل لعمّان؟ | How long does delivery to Amman take? | shipping.md | shipping.md (0.888), branches.md (0.847), shipping.md (0.837), shipping.md (0.797) | yes |
| 15 | ar | طلبت امبارح، بقدر ألغي الطلب؟ | I ordered yesterday, can I cancel the order? | cancellation.md | cancellation.md (0.894), cancellation.md (0.891), cancellation.md (0.878), cancellation.md (0.866) | yes |
