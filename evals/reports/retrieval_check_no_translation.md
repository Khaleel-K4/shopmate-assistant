# Retrieval check (step 1.7)

- Embedding model: `intfloat/multilingual-e5-small`
- Arabic question translation: off (`--no-translation` baseline)
- Hit rate@4: **13/15** (required: 80%)

| # | Lang | Question | Searched as | Expected | Retrieved (best first, score) | Hit |
|---|---|---|---|---|---|---|
| 1 | en | Can I send back earbuds after I opened the box? | (same) | returns.md | returns.md (0.868), shipping.md (0.854), returns.md (0.840), cancellation.md (0.829) | yes |
| 2 | en | How long is the warranty on a TV? | (same) | warranty.md | warranty.md (0.870), returns.md (0.848), returns.md (0.846), warranty.md (0.842) | yes |
| 3 | en | How many days does delivery to Irbid take? | (same) | shipping.md | shipping.md (0.853), shipping.md (0.804), branches.md (0.788), returns.md (0.784) | yes |
| 4 | en | Is sales tax included in the prices on your website? | (same) | payment.md | payment.md (0.885), payment.md (0.847), payment.md (0.843), installments.md (0.834) | yes |
| 5 | en | My order was already shipped. Can I still cancel it? | (same) | cancellation.md | cancellation.md (0.885), cancellation.md (0.879), cancellation.md (0.876), shipping.md (0.872) | yes |
| 6 | ar | هل يمكنني الدفع نقداً عند الاستلام؟ | (same) | payment.md | installments.md (0.826), installments.md (0.813), payment.md (0.809), cancellation.md (0.800) | yes |
| 7 | ar | ما هي شروط الشراء بالتقسيط؟ | (same) | installments.md | installments.md (0.776), installments.md (0.767), payment.md (0.765), returns.md (0.764) | yes |
| 8 | ar | ما هي أوقات دوام الفروع يوم الجمعة؟ | (same) | branches.md | branches.md (0.820), shipping.md (0.794), branches.md (0.765), installments.md (0.746) | yes |
| 9 | ar | هل تشاركون بياناتي الشخصية مع جهات أخرى؟ | (same) | privacy.md | privacy.md (0.816), privacy.md (0.791), privacy.md (0.781), privacy.md (0.774) | yes |
| 10 | ar | كم يوماً لدي لإرجاع منتج لا أريده؟ | (same) | returns.md | returns.md (0.834), returns.md (0.827), returns.md (0.803), cancellation.md (0.802) | yes |
| 11 | ar | ما هي مدة الكفالة على التلفزيون؟ | (same) | warranty.md | cancellation.md (0.751), installments.md (0.747), shipping.md (0.747), privacy.md (0.745) | **no** |
| 12 | ar | كم سنة كفالة اللابتوب؟ | (same) | warranty.md | warranty.md (0.764), privacy.md (0.762), returns.md (0.747), warranty.md (0.742) | yes |
| 13 | ar | الشاشة انكسرت بعد ما وقع الجهاز، هل الكفالة بتغطي التصليح؟ | (same) | warranty.md | warranty.md (0.793), warranty.md (0.792), branches.md (0.778), returns.md (0.772) | yes |
| 14 | ar | قديش بياخد التوصيل لعمّان؟ | (same) | shipping.md | shipping.md (0.764), branches.md (0.755), shipping.md (0.748), payment.md (0.746) | yes |
| 15 | ar | طلبت امبارح، بقدر ألغي الطلب؟ | (same) | cancellation.md | branches.md (0.776), shipping.md (0.765), installments.md (0.759), returns.md (0.759) | **no** |
